"""Portfolio summaries, operational activity and non-composite priority ranking."""

from collections import Counter
from datetime import timedelta, timezone
from hashlib import sha256
import json
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert

from app.analytics.dashboard import get_clicks_impressions_trend, get_dashboard_kpis
from app.api.v1.indexing import worker_health
from app.api.v1.intelligence import Db, project_or_404
from app.api.v1.investigations import investigations
from app.models.analysis import AnalysisJob
from app.models.audit import AuditFinding, AuditReview, CrawlRun
from app.models.content import ActionEvaluation, ActionLifecycle, WebsiteChange
from app.models.gsc import GSCPageDaily, SyncPartition
from app.models.cannibalization import PreferredLandingPage
from app.models.indexing import Inspection
from app.models.jobs import SyncJob
from app.models.opportunities import OptimizationAction, OpportunityAnalysis
from app.models.project import Project
from app.models.reporting import CommandDecision, now
from app.services.gsc_sync_service import finalized_cutoff

router=APIRouter(prefix="/command",tags=["command center"])
Severity={"Critical":0,"Warning":1,"Notice":3,"Informational":4}


class Decision(BaseModel):
    status:Literal["Acknowledged","Deferred","Dismissed","Planned","Open"]
    days:int=Field(7,ge=1,le=90)
    notes:str=Field("",max_length=3000)


class Preferences(BaseModel):
    shortlist:int=Field(7,ge=3,le=15)


def priority_order(item):
    # Keep source scores in their own evidence. These tiers are explainable and comparable.
    value=item.get("severity")
    tier=Severity.get(value,2 if item.get("action_due") else 3)
    importance=2 if item.get("action_due") else 1 if item.get("important") else 0
    return (tier,-importance,-item.get("impressions",0),item["target"],item["family"])


def stable_identity(target,family):
    return sha256(f"{target}\0{family}".encode()).hexdigest()


def snapshot_key(item):
    def material(value):
        if isinstance(value,dict):
            return {key:material(nested) for key,nested in value.items() if key not in
                    {"run","analysis","change","detected","timestamp","created_at","checked_at","date"}}
        if isinstance(value,list):
            return [material(nested) for nested in value]
        return value
    selected=material([item["family"],item["target"],item.get("severity"),item.get("findings"),item.get("evidence")])
    return sha256(json.dumps(jsonable_encoder(selected),sort_keys=True).encode()).hexdigest()


def suppressed(decision,key,clock):
    return decision and decision.fingerprint==key and (
        decision.status in {"Acknowledged","Dismissed","Planned"} or
        decision.status=="Deferred" and decision.until and clock<decision.until)


async def priorities(db,project,limit=None,include_reviewed=False):
    persisted=await investigations(project.id,db)
    candidates={}
    for row in persisted["items"]:
        if row["status"] in {"Accepted exception","Resolved","Planned"}:
            continue
        findings=row["findings"]
        severity=next((f["priority"] for f in findings if f.get("priority") in ("Critical","Warning")),None)
        candidates[row["id"]]={**row,"severity":severity,"detected":persisted["snapshot"],
                               "sources":row["sources"],"impressions":0}
    latest=await db.scalar(select(CrawlRun).where(CrawlRun.project_id==project.id,CrawlRun.status=="completed",
        func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(),False).is_(False)).order_by(CrawlRun.created_at.desc()).limit(1))
    if latest:
        statements=select(AuditFinding,AuditReview.status).outerjoin(AuditReview,
            (AuditReview.project_id==project.id)&(AuditReview.issue_id==AuditFinding.issue_id)).where(
            AuditFinding.run_id==latest.id,AuditFinding.severity.in_(("Critical","Warning"))).limit(150)
        for finding,review in (await db.execute(statements)).all():
            if review in {"Resolved","Accepted exception","Ignored"}:
                continue
            family="Canonical" if "canonical" in finding.rule else finding.category
            key=stable_identity(finding.url,family)
            entry={"source":"Site Audit","target":finding.url,"reason":finding.evidence["recommendation"],
                   "quality":"Observed technical evidence","priority":finding.severity,"evidence":{"rule":finding.rule,"observations":finding.evidence.get("observations",[])}}
            item=candidates.setdefault(key,{"id":key,"target":finding.url,"family":family,"sources":["Site Audit"],
                           "findings":[entry],"severity":finding.severity,"detected":latest.ended_at,"impressions":0})
            if priority_order({"target":"","family":"","severity":finding.severity})<priority_order(item):
                item["severity"]=finding.severity
    recent_trends=await db.scalar(select(AnalysisJob).where(AnalysisJob.project_id==project.id,AnalysisJob.kind=="trends",
        AnalysisJob.status=="completed",AnalysisJob.created_at>=now()-timedelta(days=28),
        AnalysisJob.parameters["level"].as_string().in_(("keyword","page")))
        .order_by(AnalysisJob.created_at.desc()).limit(1))
    if recent_trends and recent_trends.result:
        for finding in recent_trends.result["findings"][:100]:
            metric=finding["metrics"]["clicks"]
            if metric["classification"] not in {"Declining","Strongly declining"} or metric["change"] is None:
                continue
            target=finding["target"]
            family="Traffic decline"
            key=stable_identity(target,family)
            candidates.setdefault(key,{"id":key,"target":target,"family":family,"sources":["Trends"],
                "findings":[{"source":"Trends","target":target,"reason":"Review the recorded click decline in comparable periods.",
                    "quality":"Coverage-qualified Search Console trend","priority":metric["classification"],
                    "evidence":{"click_change":metric["change"],"period":recent_trends.result.get("period")}}],
                "severity":"Warning" if metric["classification"]=="Strongly declining" else None,
                "detected":recent_trends.created_at,"impressions":finding["metrics"]["impressions"]["current"] or 0})
    actions=(await db.execute(select(OptimizationAction,ActionLifecycle.details).outerjoin(ActionLifecycle)
                             .where(OptimizationAction.project_id==project.id).order_by(OptimizationAction.action_date.desc()).limit(100))).all()
    for action,state in actions:
        if state and state["status"] in {"Evaluated","Abandoned"}:
            continue
        due=action.follow_up_date
        if due is None or due>now().date()+timedelta(days=7):
            continue
        family="Action follow-up"
        key=stable_identity(str(action.id),family)
        candidates[key]={"id":key,"target":action.target,"family":family,"sources":["Optimization Actions"],
           "findings":[{"source":"Optimization Actions","target":action.target,"reason":"Review the recorded action and its follow-up.",
                        "quality":"User-recorded action","evidence":{"due":str(due),"action":str(action.id)}}],
           "detected":action.action_date,"action_due":True,"impressions":0}
    page_targets={item["target"] for item in candidates.values() if item["target"].startswith(("http://","https://"))}
    if page_targets:
        recent_end=finalized_cutoff()
        impressions=dict((await db.execute(select(GSCPageDaily.page,func.sum(GSCPageDaily.impressions)).where(
            GSCPageDaily.project_id==project.id,GSCPageDaily.search_type=="web",GSCPageDaily.page.in_(page_targets),
            GSCPageDaily.date.between(recent_end-timedelta(days=27),recent_end)).group_by(GSCPageDaily.page))).all())
        preferred=set(await db.scalars(select(PreferredLandingPage.page).where(PreferredLandingPage.project_id==project.id,
                     PreferredLandingPage.page.in_(page_targets),PreferredLandingPage.effective_date<=recent_end)))
        for item in candidates.values():
            if item["target"] in page_targets:
                item["impressions"]=impressions.get(item["target"],0)
                item["important"]=item["target"] in preferred
    reviewed={row.key:row for row in await db.scalars(select(CommandDecision).where(CommandDecision.project_id==project.id))}
    result=[]
    for item in sorted(candidates.values(),key=priority_order):
        fingerprint=snapshot_key(item)
        decision=reviewed.get(item["id"])
        if not include_reviewed and suppressed(decision,fingerprint,now()):
            continue
        status=decision.status if decision and decision.fingerprint==fingerprint else "Open"
        result.append({**item,"fingerprint":fingerprint,"status":status,"project":str(project.id),"website":project.name,
                       "notes":decision.notes if decision and status!="Open" else ""})
    return result[:limit or project.settings.get("command_shortlist",7)]


async def project_card(db,project):
    end=finalized_cutoff()
    start=end-timedelta(days=27)
    prior=start-timedelta(days=28)
    performance=await get_dashboard_kpis(db,project.id,start,end,prior,start-timedelta(days=1))
    latest_crawl=await db.scalar(select(func.max(CrawlRun.ended_at)).where(CrawlRun.project_id==project.id,
        CrawlRun.status=="completed",func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(),False).is_(False)))
    latest_index=await db.scalar(select(func.max(Inspection.checked_at)).where(Inspection.project_id==project.id))
    last_sync=await db.scalar(select(func.max(SyncPartition.fetched_at)).where(SyncPartition.project_id==project.id))
    original_status=await worker_health(project.id,db)
    trend=await get_clicks_impressions_trend(db,project.id,start,end,granularity="week")
    content=await db.scalar(select(AnalysisJob.result).where(AnalysisJob.project_id==project.id,
        AnalysisJob.kind=="content",AnalysisJob.status=="completed").order_by(AnalysisJob.created_at.desc()).limit(1))
    pending=await db.scalar(select(func.count()).select_from(OptimizationAction).join(ActionLifecycle).where(
        OptimizationAction.project_id==project.id,ActionLifecycle.details["status"].as_string().in_(
        ("Planned","In progress","Implemented","Awaiting observations","Ready for evaluation"))))
    items=await priorities(db,project)
    return {"id":str(project.id),"name":project.name,"domain":project.primary_domain,"property":project.gsc_property_id,
            "period":[start,end],"performance":performance,"crawl":latest_crawl,"inspection":latest_index,"sync":last_sync,
            "trend":trend,"content_investigations":(content or {}).get("summary",{}).get("investigations",{}),
            "pending_actions":pending,"priority_count":len(items),"shortlist":items,"workers":original_status}


@router.get("")
async def overview(db:Db,project_id:uuid.UUID|None=None):
    query=select(Project).order_by(Project.name)
    if project_id:
        query=query.where(Project.id==project_id)
    return [await project_card(db,item) for item in await db.scalars(query)]


@router.get("/priorities")
async def list_priorities(db:Db,project_id:uuid.UUID|None=None,reviewed:bool=False):
    query=select(Project).order_by(Project.name)
    if project_id:
        query=query.where(Project.id==project_id)
    return [entry for project in await db.scalars(query) for entry in await priorities(db,project,100,reviewed)]


@router.put("/projects/{project_id}/settings")
async def preferences(project_id:uuid.UUID,body:Preferences,db:Db):
    project=await project_or_404(db,project_id)
    project.settings={**project.settings,"command_shortlist":body.shortlist}
    await db.commit()
    return body


@router.put("/projects/{project_id}/priorities/{key}")
async def decide(project_id:uuid.UUID,key:str,body:Decision,db:Db):
    project=await project_or_404(db,project_id)
    item=next((row for row in await priorities(db,project,500,True) if row["id"]==key),None)
    if item is None:
        raise HTTPException(404,"Priority unavailable.")
    values={"fingerprint":item["fingerprint"],"status":body.status,"notes":body.notes,
            "until":now()+timedelta(days=body.days) if body.status=="Deferred" else None}
    command=insert(CommandDecision).values(project_id=project_id,key=key,**values)
    await db.execute(command.on_conflict_do_update(index_elements=["project_id","key"],set_=values))
    await db.commit()
    return body


@router.get("/activity")
async def activity(db:Db,project_id:uuid.UUID|None=None,category:str="",since:str="",limit:int=Query(60,ge=1,le=200)):
    events=[]
    def add(project,at,category,summary,target=None):
        if at:
            if not at.tzinfo: at=at.replace(tzinfo=timezone.utc)
            events.append({"project":str(project),"at":at,"category":category,"summary":summary,"target":target})
    def scoped(model):
        return select(model).where(model.project_id==project_id) if project_id else select(model)
    for item in await db.scalars(scoped(SyncJob).where(SyncJob.status.in_(("completed","failed"))).order_by(SyncJob.completed_at.desc()).limit(limit)):
        add(item.project_id,item.completed_at or item.started_at,"Synchronization",f"{item.job_type.title()} synchronization {item.status}")
    for item in await db.scalars(scoped(CrawlRun).where(CrawlRun.status.in_(("completed","failed"))).order_by(CrawlRun.ended_at.desc()).limit(limit)):
        add(item.project_id,item.ended_at or item.created_at,"Site Audit",f"Crawl {item.status}")
    for item in await db.scalars(scoped(WebsiteChange).where(WebsiteChange.category!="Discovery").order_by(WebsiteChange.observed_at.desc()).limit(limit)):
        add(item.project_id,item.observed_at,"Indexing" if item.category=="Indexing" else "Change History",item.evidence["label"],item.url)
    for item in await db.scalars(scoped(OptimizationAction).order_by(OptimizationAction.action_date.desc()).limit(limit)):
        from datetime import datetime,time
        add(item.project_id,datetime.combine(item.action_date,time.min,timezone.utc),"Optimization Actions",item.category,item.target)
    for item in await db.scalars(scoped(AnalysisJob).where(AnalysisJob.kind=="executive_report",AnalysisJob.status=="completed")
                                 .order_by(AnalysisJob.created_at.desc()).limit(limit)):
        add(item.project_id,item.created_at,"Reports","Generated "+item.parameters.get("title","SEO report"))
    for item in await db.scalars(scoped(AnalysisJob).where(AnalysisJob.status=="failed").order_by(AnalysisJob.created_at.desc()).limit(limit)):
        add(item.project_id,item.created_at,"Background jobs",f"{item.kind.replace('_',' ').title()} failed")
    for item in await db.scalars(scoped(OpportunityAnalysis).order_by(OpportunityAnalysis.created_at.desc()).limit(limit)):
        add(item.project_id,item.created_at,"Opportunities","Saved search opportunity analysis")
    evaluations=select(ActionEvaluation,OptimizationAction).join(OptimizationAction)
    if project_id: evaluations=evaluations.where(OptimizationAction.project_id==project_id)
    for item,action in (await db.execute(evaluations.order_by(ActionEvaluation.created_at.desc()).limit(limit))).all():
        add(action.project_id,item.created_at,"Optimization Actions",item.outcome,action.target)
    output=[item for item in events if (not category or item["category"]==category) and (not since or item["at"].isoformat()>=since)]
    return sorted(output,key=lambda item:item["at"],reverse=True)[:limit]
