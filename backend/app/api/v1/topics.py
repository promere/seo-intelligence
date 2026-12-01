"""Topic clustering jobs, manual identity decisions, and coverage-aware topic reports."""
import asyncio
import csv
import io
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.sqlite import insert

from app.analytics.cannibalization import CannibalizationConfig, finding
from app.analytics.keywords import classify, coverage, facts, metrics, series
from app.analytics.topics import ClusterConfig, cluster, content_evidence, match_identity
from app.analytics.trends import TrendConfig, compare
from app.api.v1.intelligence import Db, profiles, project_or_404
from app.api.v1.keywords import _sanitize_csv_cell
from app.api.v1.opportunities import build_report
from app.api.v1.trends import enqueue, fingerprint, job_control, job_state
from app.models.analysis import AnalysisJob
from app.models.gsc import GSCKeywordDaily, GSCKeywordPageDaily
from app.models.opportunities import OptimizationAction
from app.models.topics import TopicCluster, TopicEvent, TopicOverride

router=APIRouter(prefix="/projects/{project_id}/topics",tags=["topics"])
router.add_api_route("/jobs/{job_id}",job_state,methods=["GET"])
router.add_api_route("/jobs/{job_id}/{operation}",job_control,methods=["POST"])


class Period(BaseModel):
    start: date
    end: date
    cluster_id: uuid.UUID | None = None
    granularity: Literal["day","week","month"] = "day"

    @model_validator(mode="after")
    def dates(self):
        if not 0<=(self.end-self.start).days<=182:
            raise ValueError("Choose an ordered range of up to 183 dates.")
        return self


class TopicInput(BaseModel):
    name: str = Field(min_length=1,max_length=150)
    description: str = Field("",max_length=5000)
    notes: str = Field("",max_length=5000)
    preferred_page: str = Field("",max_length=2048)
    importance: int = Field(3,ge=1,le=5)
    archived: bool = False


class Membership(BaseModel):
    query: str = Field(min_length=1,max_length=500)
    cluster_id: uuid.UUID | None = None
    automatic: bool = False


class Merge(BaseModel):
    source: uuid.UUID
    destination: uuid.UUID


class Split(BaseModel):
    source: uuid.UUID
    name: str = Field(min_length=1,max_length=150)
    queries: list[str] = Field(min_length=1,max_length=1000)


async def list_clusters(db,project_id):
    return list(await db.scalars(select(TopicCluster).where(TopicCluster.project_id==project_id).order_by(TopicCluster.id)))


async def overrides(db,project_id):
    values=(await db.execute(select(TopicOverride.query,TopicOverride.cluster_id).where(TopicOverride.project_id==project_id))).all()
    return dict(values)


def resolved(clusters,manual):
    eligible={item.id for item in clusters if not item.archived}
    result=dict.fromkeys(eligible)
    for item in clusters:
        if item.id in eligible:
            result[item.id]={query for query in item.automatic if query not in manual}
    for query,identifier in manual.items():
        if identifier in eligible:
            result[identifier].add(query)
    return result


def as_dict(item,members):
    return {"id":item.id,**{key:getattr(item,key) for key in TopicInput.model_fields},
            "automatic":item.automatic,"members":sorted(members)}


async def require_cluster(db,project_id,cluster_id):
    item=await db.get(TopicCluster,cluster_id)
    if not item or item.project_id!=project_id:
        raise HTTPException(404,"Topic not found.")
    return item


async def lock_member(db,project_id,query,cluster_id):
    table=TopicOverride.__table__
    stmt=insert(table).values(project_id=project_id,query=query,cluster_id=cluster_id)
    await db.execute(stmt.on_conflict_do_update(index_elements=[table.c.project_id,table.c.query],
                     set_={"cluster_id":cluster_id}))


@router.get("/config")
async def config(project_id: uuid.UUID,db: Db):
    project=await project_or_404(db,project_id)
    return ClusterConfig.model_validate(project.settings.get("cluster_config",{}))


@router.put("/config")
async def save_config(project_id: uuid.UUID,body: ClusterConfig,db: Db):
    project=await project_or_404(db,project_id)
    project.settings={**project.settings,"cluster_config":body.model_dump()}
    await db.commit()
    return body


@router.get("/clusters")
async def clusters(project_id: uuid.UUID,db: Db):
    values=await list_clusters(db,project_id)
    memberships=resolved(values,await overrides(db,project_id))
    return [as_dict(item,memberships.get(item.id,())) for item in values]


@router.get("/events")
async def events(project_id: uuid.UUID,db: Db):
    records=await db.scalars(select(TopicEvent).where(TopicEvent.project_id==project_id).order_by(TopicEvent.created_at.desc()).limit(50))
    return [{"date":item.created_at,"action":item.action,"detail":item.payload} for item in records]


@router.post("/clusters")
async def create_cluster(project_id: uuid.UUID,body: TopicInput,db: Db):
    await project_or_404(db,project_id)
    item=TopicCluster(project_id=project_id,manual_name=True,**body.model_dump())
    db.add(item)
    await db.flush()
    identifier=item.id
    db.add(TopicEvent(project_id=project_id,action="Created topic",payload={"id":str(identifier),"name":item.name}))
    await db.commit()
    return {"id":identifier}


@router.put("/clusters/{cluster_id}")
async def update_cluster(project_id: uuid.UUID,cluster_id: uuid.UUID,body: TopicInput,db: Db):
    item=await require_cluster(db,project_id,cluster_id)
    if item.name!=body.name:
        item.manual_name=True
    if body.archived and not item.archived:
        current=resolved(await list_clusters(db,project_id),await overrides(db,project_id))
        for query in sorted(current.get(item.id,())):
            await lock_member(db,project_id,query,None)
    for key,value in body.model_dump().items():
        setattr(item,key,value)
    db.add(TopicEvent(project_id=project_id,action="Updated topic",payload={"id":str(cluster_id),"name":body.name,"archived":body.archived}))
    await db.commit()
    return {"id":cluster_id}


@router.put("/membership")
async def change_membership(project_id: uuid.UUID,body: Membership,db: Db):
    await project_or_404(db,project_id)
    if body.cluster_id:
        item=await require_cluster(db,project_id,body.cluster_id)
        if item.archived:
            raise HTTPException(409,"Choose an active topic.")
    if body.automatic:
        await db.execute(delete(TopicOverride).where(TopicOverride.project_id==project_id,TopicOverride.query==body.query))
    else:
        await lock_member(db,project_id,body.query,body.cluster_id)
    db.add(TopicEvent(project_id=project_id,action="Changed membership",payload={"query":body.query,"automatic":body.automatic,
                     "cluster":str(body.cluster_id) if body.cluster_id else None}))
    await db.commit()
    return {"saved":True}


@router.post("/merge")
async def merge(project_id: uuid.UUID,body: Merge,db: Db):
    source=await require_cluster(db,project_id,body.source)
    dest=await require_cluster(db,project_id,body.destination)
    if source.id==dest.id or source.archived or dest.archived:
        raise HTTPException(422,"Choose two different active topics.")
    memberships=resolved(await list_clusters(db,project_id),await overrides(db,project_id))
    for query in sorted(memberships.get(source.id,())):
        await lock_member(db,project_id,query,dest.id)
    source.archived=True
    db.add(TopicEvent(project_id=project_id,action="Merged topics",payload={"source":source.name,"destination":dest.name}))
    await db.commit()
    return {"id":dest.id}


@router.post("/split")
async def split(project_id: uuid.UUID,body: Split,db: Db):
    source=await require_cluster(db,project_id,body.source)
    active=resolved(await list_clusters(db,project_id),await overrides(db,project_id)).get(source.id,set())
    selected={query for query in body.queries if query in active}
    if not selected or selected==active:
        raise HTTPException(422,"Select a nonempty subset of the original topic.")
    item=TopicCluster(project_id=project_id,name=body.name,manual_name=True)
    db.add(item)
    await db.flush()
    identifier=item.id
    for query in sorted(selected):
        await lock_member(db,project_id,query,identifier)
    db.add(TopicEvent(project_id=project_id,action="Split topic",payload={"source":source.name,"new":body.name,"moved":len(selected)}))
    await db.commit()
    return {"id":identifier}


@router.post("/jobs/{kind}")
async def schedule(project_id: uuid.UUID,kind: Literal["rebuild","report"],body: Period,db: Db):
    project=await project_or_404(db,project_id)
    last_event=await db.scalar(select(TopicEvent.id).where(TopicEvent.project_id==project_id,TopicEvent.action!="Rebuilt clusters").order_by(TopicEvent.created_at.desc()).limit(1))
    first=body.start if kind=="rebuild" else body.start-timedelta(days=(body.end-body.start).days+91)
    configuration=ClusterConfig.model_validate(project.settings.get("cluster_config",{}))
    profile_map=await profiles(db,project_id)
    overrides_snapshot=[(key,value.language) for key,value in sorted(profile_map.items()) if value.language]
    return await enqueue(db,project_id,"cluster_"+kind,body,[1,configuration.model_dump(),str(last_event),
        await fingerprint(db,project_id,["keyword","keyword_page"],first,body.end),overrides_snapshot])


@router.get("/projection")
async def latest_projection(project_id: uuid.UUID,db: Db):
    row=await db.scalar(select(AnalysisJob).where(AnalysisJob.project_id==project_id,AnalysisJob.kind=="cluster_rebuild",
                          AnalysisJob.status=="completed").order_by(AnalysisJob.created_at.desc()).limit(1))
    return row.result if row else None


async def rebuild(db,project_id,parameters,identifier):
    period=Period.model_validate(parameters)
    project=await project_or_404(db,project_id)
    cfg=ClusterConfig.model_validate(project.settings.get("cluster_config",{}))
    q=GSCKeywordDaily
    totals=func.sum(q.impressions)
    values=(await db.execute(select(q.query,totals.label("impressions")).where(
        q.project_id==project_id,q.search_type=="web",q.date.between(period.start,period.end)
    ).group_by(q.query).having(totals>=cfg.minimum_impressions).order_by(totals.desc(),q.query).limit(cfg.maximum_queries))).all()
    profile_map=await profiles(db,project_id)
    manual=await overrides(db,project_id)
    terms=project.settings.get("brand_terms",[])
    await db.commit()
    records=[{"query":row.query,"impressions":row.impressions,"language":classify(row.query,terms,profile_map.get(row.query))["language"]}
             for row in values if len(row.query)<=500]
    found,points=await asyncio.to_thread(cluster,records,cfg,frozenset(manual))
    claimed=await db.execute(update(AnalysisJob).where(AnalysisJob.id==identifier,AnalysisJob.status=="running").values(progress=80))
    if claimed.rowcount!=1:
        await db.rollback()
        return None
    existing=await list_clusters(db,project_id)
    current_manual=await overrides(db,project_id)
    remaining=[item for item in existing if not item.archived and item.automatic]
    new,changed=0,0
    for group in found:
        queries=[query for query in group["members"] if query not in current_manual]
        if len(queries)<cfg.minimum_members:
            continue
        match=match_identity(queries,remaining,cfg.identity_overlap)
        if match:
            remaining.remove(match)
            if set(match.automatic)!=set(queries):
                match.automatic=queries
                changed+=1
        else:
            match=TopicCluster(project_id=project_id,name=group["name"],automatic=queries)
            db.add(match)
            new+=1
    for item in remaining:
        if item.automatic:
            item.automatic=[]
            changed+=1
    if new or changed:
        db.add(TopicEvent(project_id=project_id,action="Rebuilt clusters",payload={"created":new,"changed":changed}))
    await db.flush()
    clusters=await list_clusters(db,project_id)
    effective=resolved(clusters,current_manual)
    assigned={query:str(key) for key,queries in effective.items() for query in queries}
    return {"version":1,"configuration":cfg.model_dump(),"points":[{**item,"cluster_id":assigned.get(item["query"])} for item in points],
            "period":[period.start,period.end],"created":new,"changed":changed,"evaluated":len(records),
            "unclustered":sum(item["query"] not in assigned for item in points)}


async def report(db,project_id,parameters):
    period=Period.model_validate(parameters)
    count=(period.end-period.start).days+1
    previous=(period.start-timedelta(days=count),period.start-timedelta(days=1))
    project=await project_or_404(db,project_id)
    cfg=ClusterConfig.model_validate(project.settings.get("cluster_config",{}))
    trend_cfg=TrendConfig.model_validate(project.settings.get("trend_config",{}))
    cannibalization_cfg=CannibalizationConfig.model_validate(project.settings.get("cannibalization_config",{}))
    clusters=await list_clusters(db,project_id)
    membership=resolved(clusters,await overrides(db,project_id))
    if period.cluster_id:
        membership={key:value for key,value in membership.items() if key==period.cluster_id}
    queries=set().union(*membership.values()) if membership else set()
    rows=await facts(db,GSCKeywordDaily,project_id,previous[0],period.end,queries=queries)
    page_rows=await facts(db,GSCKeywordPageDaily,project_id,period.start,period.end,queries=queries)
    available=await coverage(db,project_id,"keyword",period.start,period.end)
    before_coverage=await coverage(db,project_id,"keyword",*previous)
    page_coverage=await coverage(db,project_id,"keyword_page",period.start,period.end)
    model=GSCKeywordDaily
    first_seen=dict((await db.execute(select(model.query,func.min(model.date)).where(model.project_id==project_id,
        model.search_type=="web",model.query.in_(queries)).group_by(model.query))).all()) if queries else {}
    actions=list(await db.scalars(select(OptimizationAction).where(OptimizationAction.project_id==project_id)))
    await db.commit()
    ranking=await build_report(db,project_id,period.start,period.end) if queries else {"keywords":[]}
    peers={item["query"]:item for item in ranking["keywords"]}
    can_compare=all(item["complete"] and not item["exposure_limited_days"] for item in (available,before_coverage))

    def summarize():
        by_query=defaultdict(list)
        by_page_query=defaultdict(list)
        for row in rows: by_query[row.query].append(row)
        for row in page_rows: by_page_query[row.query].append(row)
        output=[]
        for item in clusters:
            if item.id not in membership:
                continue
            members=membership[item.id]
            all_facts=[row for query in members for row in by_query[query]]
            current=[row for row in all_facts if period.start<=row.date<=period.end]
            before=[row for row in all_facts if previous[0]<=row.date<=previous[1]]
            values,previous_values=metrics(current),metrics(before)
            comparable=can_compare and min(len({row.date for row in current}),len({row.date for row in before}))>=trend_cfg.minimum_observations and min(values["impressions"] or 0,previous_values["impressions"] or 0)>=trend_cfg.minimum_impressions
            growth=(values["impressions"]-previous_values["impressions"])/previous_values["impressions"] if comparable else None
            new=sorted(query for query in members if first_seen.get(query) and period.start<=first_seen[query]<=period.end)
            midpoint=period.start+timedelta(days=count//2)
            previous_midpoint=previous[0]+timedelta(days=count//2)
            sustained=bool(comparable and sum(r.impressions for r in current if r.date<midpoint)>sum(r.impressions for r in before if r.date<previous_midpoint)
                            and sum(r.impressions for r in current if r.date>=midpoint)>sum(r.impressions for r in before if r.date>=previous_midpoint))
            urls=defaultdict(list)
            for query in members:
                for row in by_page_query[query]:
                    urls[row.page].append(row)
            pages=[{"page":url,**metrics(listings)} for url,listings in urls.items()]
            pages.sort(key=lambda page:(-page["impressions"],page["page"]))
            share=sum(page["impressions"] for page in pages)
            shares=[page["impressions"]/share for page in pages if page["impressions"]>0] if share else []
            opportunity=[peers[query] for query in sorted(members & peers.keys())]
            estimates=[value["additional_clicks"] for value in opportunity if value["additional_clicks"] is not None]
            reliable_gap=sum(estimates)/(values["impressions"] or 1) if estimates else None
            content=content_evidence(values,growth,new,shares,item.importance,sustained,cfg,reliable_gap)
            conflicts=[]
            improving,declining=[],[]
            member_data=[]
            if period.cluster_id:
                for query in sorted(members):
                    observed=[r for r in by_query[query] if period.start<=r.date<=period.end]
                    past=[r for r in by_query[query] if previous[0]<=r.date<=previous[1]]
                    current_days={r.date:metrics([r]) for r in observed}
                    prior_days={r.date:metrics([r]) for r in past}
                    stats,_=compare(observed,past,current_days,prior_days,can_compare,first_seen.get(query),period.start,trend_cfg)
                    label=stats["impressions"]["classification"]
                    if label in {"Improving","Strongly improving","Emerging"}: improving.append(query)
                    if label in {"Declining","Strongly declining"}: declining.append(query)
                    member_data.append({"query":query,**metrics(observed),"trend":label})
                    facts_for_query=by_page_query[query]
                    if len({r.page for r in facts_for_query})>1:
                        result=finding(query,facts_for_query,period.start,period.end,"day","impressions",cannibalization_cfg,
                            page_coverage["complete"] and not page_coverage["exposure_limited_days"],item.preferred_page or None)
                        if result["status"] in {"Potential cannibalization","Stronger evidence"}:
                            conflicts.append({"query":query,"status":result["status"],"score":result["score"]})
            representative=sorted(members,key=lambda q:(-sum(r.impressions for r in by_query[q]),q))[:8]
            output.append({**as_dict(item,members),"values":values,"previous":previous_values if comparable else None,
                "observed":len({row.query for row in current}),"growth":growth,"new":new,"sustained":sustained,
                "representative":representative,"pages":pages[:30],"dominant_page":pages[0]["page"] if pages else None,
                "opportunity_count":len(opportunity),"opportunities":[{"query":value["query"],"score":value["score"]} for value in opportunity],
                "hypothetical_clicks":sum(estimates) if estimates else None,
                "opportunity_priority":max((value["score"] for value in opportunity),default=None),"cannibalization":conflicts,
                "content":content,"series":series(current,period.start,period.end,period.granularity) if period.cluster_id else [],
                "member_data":member_data,"improving":improving,"declining":declining,
                "actions":[{"date":action.action_date,"target":action.target,"category":action.category,"description":action.description}
                          for action in actions if action.target in members or action.target in urls],
            })
        output.sort(key=lambda entry:(-(entry["values"]["impressions"] or 0),entry["name"]))
        return {"topics":output,"period":[period.start,period.end],"comparison_period":previous,"coverage":available,
                "comparison_coverage":before_coverage,"page_coverage":page_coverage,"config":cfg.model_dump()}
    return await asyncio.to_thread(summarize)


@router.get("/jobs/{job_id}/export")
async def export(project_id: uuid.UUID,job_id: str,db: Db,q: str=Query("",max_length=500),
                 order: Literal["impressions","growth","score"]="impressions"):
    job=await db.get(AnalysisJob,job_id)
    if not job or job.project_id!=project_id or job.kind!="cluster_report" or not job.result:
        raise HTTPException(404,"Topic report unavailable.")
    stream=io.StringIO()
    writer=csv.writer(stream)
    writer.writerow(["Topic","Keywords","Observed keywords","Clicks","Impressions","CTR","Average observed position","Impression change"])
    def sort_value(item):
        value=item["values"]["impressions"] if order=="impressions" else item["growth"] if order=="growth" else (item["content"] or {}).get("score")
        return value if value is not None else -float("inf")
    for item in sorted(job.result["topics"],key=sort_value,reverse=True):
        if q.casefold() not in item["name"].casefold():
            continue
        value=item["values"]
        writer.writerow([_sanitize_csv_cell(item["name"]),len(item["members"]),item["observed"],value["clicks"],value["impressions"],
                         value["ctr"],value["position"],item["growth"]])
    return Response("\ufeff"+stream.getvalue(),media_type="text/csv",headers={"Content-Disposition":'attachment; filename="topics.csv"'})
