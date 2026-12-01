"""Optimization lifecycle and coverage-aware before/after assessments."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Literal
import uuid

from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert

from app.analytics.keywords import metrics
from app.analytics.trends import TrendConfig, compare
from app.api.v1.intelligence import Db, project_or_404
from app.api.v1.trends import TrendRequest, enqueue, fingerprint, run_trends
from app.models.analysis import AnalysisJob
from app.models.content import ActionEvaluation, ActionLifecycle, WebsiteChange
from app.models.gsc import GSCKeywordDaily, GSCKeywordPageDaily, SyncPartition
from app.models.opportunities import OptimizationAction
from app.models.topics import TopicCluster, TopicOverride

router=APIRouter(prefix="/projects/{project_id}/evaluation",tags=["optimization evaluation"])

Status = Literal["Proposed","Planned","In progress","Implemented","Awaiting observations","Ready for evaluation","Evaluated","Abandoned"]
Outcome = Literal["Positive outcome","Negative outcome","Mixed outcome","No meaningful observed change","Insufficient data","Further observation required"]


class Lifecycle(BaseModel):
    status:Status="Proposed"
    planned:date|None=None
    implemented:date|None=None
    evaluation_date:date|None=None
    delay:int=Field(2,ge=0,le=90)
    notes:str=Field("",max_length=5000)
    scope:Literal["page","keyword","group","topic"]|None=None
    topic_or_group:str=Field("",max_length=300)
    related:list[str]=Field(default_factory=list,max_length=50)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.status in {"Implemented","Awaiting observations","Ready for evaluation","Evaluated"} and not self.implemented:
            raise ValueError("Record an implementation date for this status.")
        if self.implemented and self.evaluation_date and self.evaluation_date<self.implemented:
            raise ValueError("Evaluation cannot precede implementation.")
        return self


class EvaluationRequest(BaseModel):
    days:int=Field(28,ge=2,le=90)
    delay:int|None=Field(None,ge=0,le=90)


class Conclusion(BaseModel):
    job_id:str=Field(max_length=64)
    outcome:Outcome
    notes:str=Field("",max_length=5000)


def dates(implemented,days,delay):
    after=implemented+timedelta(days=max(1,delay))
    return {"start":after,"end":after+timedelta(days=days-1),
            "compare_start":implemented-timedelta(days=days),"compare_end":implemented-timedelta(days=1)}


async def action_for(db,project_id,action_id):
    result=await db.get(OptimizationAction,action_id)
    if not result or result.project_id!=project_id:
        raise HTTPException(404,"Optimization action unavailable.")
    return result


@router.get("")
async def dashboard(project_id:uuid.UUID,db:Db):
    await project_or_404(db,project_id)
    actions=list(await db.scalars(select(OptimizationAction).where(OptimizationAction.project_id==project_id)
                                  .order_by(OptimizationAction.action_date.desc()).limit(300)))
    ids=[action.id for action in actions]
    state={row.action_id:row.details for row in await db.scalars(select(ActionLifecycle).where(ActionLifecycle.action_id.in_(ids)))}
    history=list(await db.scalars(select(ActionEvaluation).where(ActionEvaluation.action_id.in_(ids))
                                  .order_by(ActionEvaluation.created_at.desc()).limit(500)))
    recent={}
    for row in history:
        recent.setdefault(row.action_id,row)
    rows=[{"action":action,"state":state.get(action.id),"outcome":recent.get(action.id)} for action in actions]
    return {"items":rows,"statuses":Counter(row["state"]["status"] if row["state"] else "Unclassified legacy action" for row in rows),
            "categories":Counter(action.category for action in actions),"outcomes":Counter(row.outcome for row in recent.values())}


@router.put("/{action_id}")
async def update_lifecycle(project_id:uuid.UUID,action_id:uuid.UUID,body:Lifecycle,db:Db):
    await action_for(db,project_id,action_id)
    values=jsonable_encoder(body)
    query=insert(ActionLifecycle).values(action_id=action_id,details=values)
    await db.execute(query.on_conflict_do_update(index_elements=["action_id"],set_={"details":values}))
    await db.commit()
    return values


@router.post("/{action_id}/jobs")
async def schedule(project_id:uuid.UUID,action_id:uuid.UUID,body:EvaluationRequest,db:Db):
    action=await action_for(db,project_id,action_id)
    lifecycle=await db.get(ActionLifecycle,action_id)
    details=lifecycle.details if lifecycle else {}
    value=details.get("implemented")
    if not value:
        raise HTTPException(409,"Record the actual implementation date first.")
    implementation=date.fromisoformat(value)
    delay=body.delay if body.delay is not None else details.get("delay",2)
    window=dates(implementation,body.days,delay)
    level=details.get("scope") or action.target_type
    target=details.get("topic_or_group") if level in {"group","topic"} else action.target
    if not target:
        raise HTTPException(422,"Select a topic or keyword group to evaluate.")
    revision=await fingerprint(db,project_id,["page","property","keyword","keyword_page"],window["compare_start"],window["end"])
    members=[]
    if level=="topic":
        try:
            topic_id=uuid.UUID(target)
        except ValueError as error:
            raise HTTPException(422,"Choose a valid keyword cluster.") from error
        topic=await db.get(TopicCluster,topic_id)
        if not topic or topic.project_id!=project_id:
            raise HTTPException(404,"Topic unavailable.")
        overrides=dict((await db.execute(select(TopicOverride.query,TopicOverride.cluster_id)
                       .where(TopicOverride.project_id==project_id))).all())
        members=sorted((set(topic.automatic)-overrides.keys())|{query for query,item in overrides.items() if item==topic.id})
    return await enqueue(db,project_id,"action_evaluation",
        {**window,"action_id":str(action_id),"level":level,"target":target,"members":members},[1,revision,details])


@router.get("/{action_id}/history")
async def history(project_id:uuid.UUID,action_id:uuid.UUID,db:Db):
    await action_for(db,project_id,action_id)
    outputs=list(await db.scalars(select(ActionEvaluation).where(ActionEvaluation.action_id==action_id)
                                   .order_by(ActionEvaluation.created_at.desc()).limit(100)))
    jobs=(await db.execute(select(AnalysisJob.id,AnalysisJob.created_at,AnalysisJob.status).where(
        AnalysisJob.project_id==project_id,AnalysisJob.kind=="action_evaluation",
        AnalysisJob.parameters["action_id"].as_string()==str(action_id)).order_by(AnalysisJob.created_at.desc()).limit(30))).mappings().all()
    return {"conclusions":outputs,"jobs":[dict(row) for row in jobs]}


@router.post("/{action_id}/conclusions")
async def conclude(project_id:uuid.UUID,action_id:uuid.UUID,body:Conclusion,db:Db):
    await action_for(db,project_id,action_id)
    job=await db.get(AnalysisJob,body.job_id)
    if not job or job.project_id!=project_id or job.kind!="action_evaluation" or job.status!="completed" or job.parameters.get("action_id")!=str(action_id):
        raise HTTPException(422,"Choose a completed evaluation for this action.")
    current=await db.get(ActionLifecycle,action_id)
    if current:
        current.details={**current.details,"status":"Evaluated"}
    result=ActionEvaluation(action_id=action_id,**body.model_dump())
    db.add(result)
    await db.commit()
    return result


async def period_coverage(db,project_id,dataset,window):
    parts=(await db.execute(select(SyncPartition.date,SyncPartition.completeness).where(
        SyncPartition.project_id==project_id,SyncPartition.dataset_type==dataset,SyncPartition.search_type=="web",
        SyncPartition.fetched_at.is_not(None),SyncPartition.date.between(window["compare_start"],window["end"])))).all()
    def summarize(first,last):
        relevant=[item for item in parts if first<=item.date<=last]
        expected=(last-first).days+1
        return {"days":len(relevant),"requested":expected,
                "complete":len(relevant)==expected and not any(item.completeness=="exposure_limit" for item in relevant)}
    return summarize(window["start"],window["end"]),summarize(window["compare_start"],window["compare_end"])


async def run_evaluation(db,project_id,params):
    window={key:date.fromisoformat(params[key]) for key in ("start","end","compare_start","compare_end")}
    level=params["level"]
    target=params["target"]
    common={**window,"rolling":7}
    baseline=await run_trends(db,project_id,TrendRequest(level="property",**common).model_dump())
    if level!="topic":
        target_report=await run_trends(db,project_id,TrendRequest(level=level,target=target,**common).model_dump())
    else:
        project=await project_or_404(db,project_id)
        cfg=TrendConfig.model_validate(project.settings.get("trend_config",{}))
        keyword=GSCKeywordDaily
        rows=(await db.execute(select(keyword.date,keyword.clicks,keyword.impressions,keyword.position)
             .where(keyword.project_id==project_id,keyword.search_type=="web",keyword.query.in_(params["members"]),
                    keyword.date.between(window["compare_start"],window["end"])))).all()
        current,previous=await period_coverage(db,project_id,"keyword",window)
        groups=[]
        for start,end in ((window["start"],window["end"]),(window["compare_start"],window["compare_end"])):
            collected=[row for row in rows if start<=row.date<=end]
            daily=defaultdict(list)
            for row in collected:
                daily[row.date].append(row)
            groups.append((collected,{day:metrics(values) for day,values in daily.items()}))
        stats,effects=compare(groups[0][0],groups[1][0],groups[0][1],groups[1][1],
            current["complete"] and previous["complete"],None,window["start"],cfg)
        target_report={"findings":[{"target":target,"metrics":stats,"effects":effects}],
                       "coverage":current,"comparison_coverage":previous}
    changes=[]
    keyword_changes=[]
    if level=="page":
        rows=await db.scalars(select(WebsiteChange).where(WebsiteChange.project_id==project_id,WebsiteChange.url==target,
           func.date(WebsiteChange.observed_at).between(window["compare_start"],window["end"]))
           .order_by(WebsiteChange.observed_at.desc()).limit(50))
        changes=[{"id":row.id,"label":row.evidence["label"],"date":row.observed_at,"status":row.status} for row in rows]
        current,previous=await period_coverage(db,project_id,"keyword_page",window)
        if current["complete"] and previous["complete"]:
            kp=GSCKeywordPageDaily
            periods=[]
            for start,end in ((window["start"],window["end"]),(window["compare_start"],window["compare_end"])):
                periods.append(dict((await db.execute(select(kp.query,func.sum(kp.impressions)).where(
                    kp.project_id==project_id,kp.page==target,kp.search_type=="web",kp.date.between(start,end))
                    .group_by(kp.query))).all()))
            first,second=periods
            keyword_changes=[{"query":q,"before":second.get(q),"after":first.get(q),
                "change":first[q]-second[q] if q in first and q in second else None}
                for q in sorted(first.keys()|second.keys(),key=lambda q:-max(first.get(q,0),second.get(q,0)))[:30]]
    await db.commit()
    return {"windows":window,"target":target_report,"property":baseline,"changes":changes,"keywords":keyword_changes,
        "interpretation":"This is an observational comparison. Demand, seasonality, competing changes and query mix can affect results."}
