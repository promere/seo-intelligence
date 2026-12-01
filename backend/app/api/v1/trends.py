"""Trend reports and project-local analysis queue endpoints."""

import asyncio
import csv
import hashlib
import io
import json
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.sqlite import insert

from app.analytics.keywords import classify, group_matches, metrics
from app.analytics.trends import METRICS, TrendConfig, compare, daily_series, diagnostics
from app.api.v1.intelligence import Db, groups, profiles, project_or_404
from app.api.v1.keywords import _sanitize_csv_cell
from app.models.analysis import AnalysisJob
from app.models.gsc import GSCKeywordDaily, GSCPageDaily, GSCPropertyDaily, SyncPartition
from app.models.opportunities import OptimizationAction

router = APIRouter(prefix="/projects/{project_id}/trends", tags=["trends"])
MODELS = {"keyword": (GSCKeywordDaily, "keyword", "query"), "page": (GSCPageDaily, "page", "page"),
          "group": (GSCKeywordDaily, "keyword", "query"), "property": (GSCPropertyDaily, "property", None)}


class TrendRequest(BaseModel):
    level: Literal["keyword", "page", "group", "property"]
    target: str = Field("", max_length=2048)
    start: date
    end: date
    compare_start: date | None = None
    compare_end: date | None = None
    rolling: Literal[7, 14, 28] = 7
    average: bool = False
    action_id: uuid.UUID | None = None
    action_days: int = Field(14, ge=2, le=90)
    delay: int = Field(2, ge=0, le=56)

    @model_validator(mode="after")
    def ranges(self):
        length = (self.end - self.start).days + 1
        if not 1 <= length <= 366:
            raise ValueError("Choose an ordered period up to 366 days.")
        if self.compare_start or self.compare_end:
            if not self.compare_start or not self.compare_end or (self.compare_end - self.compare_start).days + 1 != length:
                raise ValueError("Comparison periods must have the same length.")
        return self


async def fingerprint(db, project_id, datasets, start, end):
    r = (await db.execute(select(func.max(SyncPartition.fetched_at), func.count(), func.max(SyncPartition.id)).where(
        SyncPartition.project_id == project_id, SyncPartition.search_type == "web",
        SyncPartition.dataset_type.in_(datasets), SyncPartition.date.between(start, end),
        SyncPartition.fetched_at.is_not(None)))).one()
    return [str(item) for item in r]


async def enqueue(db, project_id, kind, parameters, version):
    serialized = jsonable_encoder(parameters)
    identity = json.dumps([str(project_id), kind, version, serialized], sort_keys=True, ensure_ascii=False)
    identifier = hashlib.sha256(identity.encode()).hexdigest()
    stmt = insert(AnalysisJob.__table__).values(id=identifier, project_id=project_id, kind=kind, status="queued", parameters=serialized)
    await db.execute(stmt.on_conflict_do_nothing())
    await db.commit()
    return {"id": identifier}


@router.get("/config")
async def config(project_id: uuid.UUID, db: Db):
    p = await project_or_404(db, project_id)
    return TrendConfig.model_validate(p.settings.get("trend_config", {}))


@router.put("/config")
async def update_config(project_id: uuid.UUID, body: TrendConfig, db: Db):
    p = await project_or_404(db, project_id)
    p.settings = {**p.settings, "trend_config": body.model_dump()}
    await db.commit()
    return body


@router.get("/revision")
async def report_revision(project_id: uuid.UUID, db: Db, start: date, end: date):
    if not 0 <= (end-start).days <= 366:
        raise HTTPException(422, "Invalid analysis dates.")
    return {"revision": await fingerprint(db,project_id,["property","page","keyword","keyword_page"],
                                           start-timedelta(days=366),end)}


@router.post("/jobs")
async def schedule(project_id: uuid.UUID, body: TrendRequest, db: Db):
    project = await project_or_404(db, project_id)
    if body.action_id:
        action = await db.get(OptimizationAction, body.action_id)
        if not action or action.project_id != project_id:
            raise HTTPException(404, "Optimization action not found.")
        body.level, body.target = action.target_type, action.target
        body.start = action.action_date + timedelta(days=body.delay)
        body.end = body.start + timedelta(days=body.action_days - 1)
        body.compare_end = action.action_date - timedelta(days=1)
        body.compare_start = action.action_date - timedelta(days=body.action_days)
    if body.compare_start is None:
        length = body.end - body.start
        body.compare_end = body.start - timedelta(days=1)
        body.compare_start = body.compare_end - length
    since = min(body.start - timedelta(days=body.rolling-1), body.compare_start)
    dataset = MODELS[body.level][1]
    version = await fingerprint(db, project_id, [dataset], since, max(body.end,body.compare_end))
    group_state=[]
    if body.level == "group":
        group_state=[(item.name,item.rules,item.members) for item in await groups(db,project_id)]
        group_state.extend((query,item.language,item.brand) for query,item in (await profiles(db,project_id)).items()
                           if item.language or item.brand)
    return await enqueue(db, project_id, "trends", body, [1, version, project.settings, group_state])


@router.get("/jobs/{job_id}")
async def job_state(project_id: uuid.UUID, job_id: str, db: Db):
    job = await db.get(AnalysisJob, job_id)
    if not job or job.project_id != project_id:
        raise HTTPException(404, "Analysis not found.")
    return {"status": job.status, "progress": job.progress, "result": job.result, "error": job.error}


@router.post("/jobs/{job_id}/{operation}")
async def job_control(project_id: uuid.UUID, job_id: str, operation: Literal["cancel","retry"], db: Db):
    expected = ("queued","running") if operation == "cancel" else ("failed","cancelled")
    result = await db.execute(update(AnalysisJob).where(AnalysisJob.id == job_id,
        AnalysisJob.project_id == project_id, AnalysisJob.status.in_(expected)).values(
        status="cancelled" if operation == "cancel" else "queued", progress=0, error=None))
    await db.commit()
    if result.rowcount != 1:
        raise HTTPException(409, "Analysis state has changed.")
    return {"id": job_id}


async def run_trends(db, project_id, parameters):
    request = TrendRequest.model_validate(parameters)
    model, dataset, dimension = MODELS[request.level]
    start, end, comp_start, comp_end = request.start, request.end, request.compare_start, request.compare_end
    first = min(start-timedelta(days=request.rolling-1),comp_start)
    last = max(end,comp_end)
    await db.execute(text("BEGIN"))
    project = await project_or_404(db, project_id)
    cfg = TrendConfig.model_validate(project.settings.get("trend_config", {}))
    conditions = [model.project_id == project_id, model.search_type == "web"]
    if dataset == "property":
        conditions.append(model.aggregation_type == "byProperty")
    label = getattr(model, dimension) if dimension else None
    if label is not None and request.target and request.level != "group":
        conditions.append(label == request.target)
    columns = [model.date, model.clicks, model.impressions, model.position]
    if label is not None:
        columns.append(label.label("target"))
    rows = (await db.execute(select(*columns).where(*conditions, model.date.between(first,last)))).all()
    earliest = {}
    if label is not None:
        earliest = dict((await db.execute(select(label,func.min(model.date)).where(*conditions).group_by(label))).all())
    parts = (await db.execute(select(SyncPartition.date,SyncPartition.status,SyncPartition.fetched_at,SyncPartition.completeness,
                                      SyncPartition.row_count).where(
        SyncPartition.project_id == project_id, SyncPartition.search_type == "web",
        SyncPartition.dataset_type == dataset, SyncPartition.date.between(first,last)))).all()
    group_rows = await groups(db,project_id) if request.level == "group" else []
    profile_rows = await profiles(db,project_id) if request.level == "group" else {}
    actions = (await db.scalars(select(OptimizationAction).where(OptimizationAction.project_id == project_id,
                     OptimizationAction.action_date.between(first,last)))).all()
    terms = project.settings.get("brand_terms", [])
    await db.commit()
    return await asyncio.to_thread(summarize,request,rows,earliest,parts,group_rows,profile_rows,terms,actions,cfg)


def summarize(request, rows, earliest, partitions, group_rows, profile_rows, terms, actions, cfg):
    per_target = defaultdict(list)
    membership = {}
    for row in rows:
        if request.level == "group":
            if row.target not in membership:
                classification = classify(row.target, terms, profile_rows.get(row.target))
                membership[row.target] = [item.name for item in group_rows
                                          if (not request.target or request.target == item.name) and group_matches(row.target,item,classification)]
            for name in membership[row.target]:
                per_target[name].append(row)
        else:
            per_target[getattr(row,"target","Entire property")].append(row)
    start,end,before,previous_end = request.start,request.end,request.compare_start,request.compare_end
    available = {row.date for row in partitions if row.fetched_at is not None}
    capped = {row.date for row in partitions if row.completeness == "exposure_limit"}
    failed = {row.date for row in partitions if row.status == "failed" and row.fetched_at is None}
    empty = {row.date for row in partitions if row.fetched_at and row.row_count == 0}

    def window(first,last):
        requested = (last-first).days+1
        matching = sorted(day for day in available if first <= day <= last)
        count = len(matching)
        limited = sum(first <= day <= last for day in capped)
        return {"days":count,"requested":requested,"first":matching[0] if matching else None,
                "last":matching[-1] if matching else None,"complete":count==requested and not limited,
                "failed":sum(first<=day<=last for day in failed),"empty":sum(first<=day<=last for day in empty),
                "exposure_limited":limited}

    coverage = window(start,end)
    comparison = window(before,previous_end)
    if request.target:
        per_target.setdefault(request.target,[])
    if request.level == "property":
        per_target.setdefault("Entire property",[])
    findings = []
    weekly = defaultdict(lambda: {key:{"improving":0,"declining":0} for key in METRICS})
    for target, raw in per_target.items():
        current = [row for row in raw if start <= row.date <= end]
        previous = [row for row in raw if before <= row.date <= previous_end]
        if not current and not previous and not request.target:
            continue
        def by_date(values):
            grouped = defaultdict(list)
            for row in values:
                grouped[row.date].append(row)
            return {day:metrics(facts) for day,facts in grouped.items()}
        first_seen = earliest.get(target)
        stats,effects = compare(current,previous,by_date(current),by_date(previous),
                               coverage["complete"] and comparison["complete"],first_seen,start,cfg)
        if request.level=="keyword" and not request.target:
            for offset in range(0,(end-start).days-5,7):
                point=start+timedelta(days=offset)
                ordered=[point+timedelta(days=index) for index in range(-7,7)]
                if any(day not in available or day in capped for day in ordered):
                    continue
                earlier=[row for row in raw if ordered[0]<=row.date<point]
                later=[row for row in raw if point<=row.date<=ordered[-1]]
                compare_week,_=compare(later,earlier,by_date(later),by_date(earlier),True,first_seen,point,cfg)
                for key,value in compare_week.items():
                    label=value["classification"]
                    if label in {"Improving","Strongly improving","Emerging"}:
                        weekly[point][key]["improving"]+=1
                    if label in {"Declining","Strongly declining"}:
                        weekly[point][key]["declining"]+=1
        detail = request.target or request.level == "property"
        findings.append({"target":target,"metrics":stats,"effects":effects,
                         "diagnostics":diagnostics(stats,effects),"first":first_seen,
                         "last":max((row.date for row in raw),default=None),
                         "series":daily_series(raw,start,end,request.rolling,request.average,available) if detail else [],
                         "actions":[{"date":a.action_date,"description":a.description,"id":a.id} for a in actions
                                    if a.target_type == request.level and a.target == target] if detail else []})
    return {"findings":findings,"coverage":coverage,"comparison_coverage":comparison,
            "period":[start,end],"comparison_period":[before,previous_end],"level":request.level,
            "config":cfg.model_dump(),"weekly":[{"date":day,"counts":counts} for day,counts in sorted(weekly.items())]}


@router.get("/jobs/{job_id}/export")
async def export(project_id: uuid.UUID, job_id: str, db: Db, q: str = Query("", max_length=500),
                 metric: Literal["clicks","impressions","ctr","position"] = "clicks",
                 classification: str = "", order: Literal["absolute","relative"] = "absolute", descending: bool = True):
    job = await db.get(AnalysisJob,job_id)
    if not job or job.project_id != project_id or job.kind != "trends" or not job.result:
        raise HTTPException(404,"Trend analysis not available.")
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["Target","Metric","Current","Previous","Change","Relative change","Classification"])
    key = "relative" if order == "relative" else "change"
    rows = [item for item in job.result["findings"] if q.casefold() in item["target"].casefold()
            and (not classification or item["metrics"][metric]["classification"] == classification)]
    rows.sort(key=lambda item: item["metrics"][metric][key] if item["metrics"][metric][key] is not None
              else (-float("inf") if descending else float("inf")), reverse=descending)
    for item in rows:
        value = item["metrics"][metric]
        writer.writerow([_sanitize_csv_cell(item["target"]),metric,value["current"],value["previous"],value["change"],value["relative"],value["classification"]])
    return Response("\ufeff"+stream.getvalue(),media_type="text/csv",headers={"Content-Disposition":'attachment; filename="trends.csv"'})

@router.get("/relations")
async def relations(project_id: uuid.UUID, db: Db, level: Literal["keyword","page"], target: str,
                    start: date, end: date):
    """A bounded navigation view of related records for keyword and page detail."""
    from app.models.cannibalization import PreferredLandingPage
    from app.models.gsc import GSCKeywordPageDaily
    from app.models.topics import TopicCluster, TopicOverride
    from app.api.v1.topics import resolved
    project=await project_or_404(db,project_id)
    if not 0<=(end-start).days<=366:
        raise HTTPException(422,"Choose an ordered relation period of up to 366 days.")
    pair=GSCKeywordPageDaily
    filters=[pair.project_id==project_id,pair.search_type=="web",pair.date.between(start,end)]
    dimension=pair.page if level=="keyword" else pair.query
    filters.append((pair.query if level=="keyword" else pair.page)==target)
    rows=(await db.execute(select(dimension.label("value"),func.sum(pair.impressions).label("impressions")).where(*filters)
                          .group_by(dimension).order_by(func.sum(pair.impressions).desc(),dimension).limit(20))).all()
    keywords={target} if level=="keyword" else {row.value for row in rows}
    group_list=await groups(db,project_id)
    profile_map=await profiles(db,project_id)
    terms=project.settings.get("brand_terms",[])
    matched={group.name for keyword in keywords for group in group_list
             if group_matches(keyword,group,classify(keyword,terms,profile_map.get(keyword)))}
    clusters=list(await db.scalars(select(TopicCluster).where(TopicCluster.project_id==project_id)))
    overrides=dict((await db.execute(select(TopicOverride.query,TopicOverride.cluster_id).where(TopicOverride.project_id==project_id))).all())
    membership=resolved(clusters,overrides)
    related=[{"id":item.id,"name":item.name} for item in clusters if keywords & membership.get(item.id,set())]
    preferences=(await db.execute(select(PreferredLandingPage).where(PreferredLandingPage.project_id==project_id,
        PreferredLandingPage.effective_date<=end).order_by(PreferredLandingPage.effective_date.desc(),
                                                           PreferredLandingPage.created_at.desc()))).scalars().all()
    current={}
    for record in preferences:
        current.setdefault((record.scope,record.target),record)
    preferred=[{"scope":record.scope,"target":record.target,"page":record.page,"effective":record.effective_date}
               for record in current.values() if record.page and (
                   level=="keyword" and (record.scope=="keyword" and record.target==target or
                                         record.scope=="group" and record.target in matched) or
                   level=="page" and record.page==target)]
    actions=(await db.scalars(select(OptimizationAction).where(OptimizationAction.project_id==project_id,
                         OptimizationAction.target_type==level,OptimizationAction.target==target)
                         .order_by(OptimizationAction.action_date.desc()).limit(25))).all()
    return {"related":[{"value":row.value,"impressions":row.impressions} for row in rows],
            "groups":sorted(matched),"topics":related,"preferred":preferred,
            "actions":[{"date":item.action_date,"category":item.category,"description":item.description,
                        "follow_up":item.follow_up_date} for item in actions]}
