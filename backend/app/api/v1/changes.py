"""Website change timeline and point-in-time comparison."""

import uuid
from datetime import date, datetime, time, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.analytics.website_changes import observed_snapshot, stored, version_diff
from app.api.v1.intelligence import Db, project_or_404
from app.api.v1.trends import enqueue
from app.models.audit import CrawlRun, CrawlURL
from app.models.content import WebsiteChange
from app.models.indexing import Inspection
from app.models.opportunities import OptimizationAction

router=APIRouter(prefix="/projects/{project_id}/changes",tags=["website changes"])


class Review(BaseModel):
    status: Literal["Open","Acknowledged","Investigating","Accepted exception","Resolved"]
    notes: str=Field(default="",max_length=5000)
    action_id: uuid.UUID | None=None


class ManualChange(BaseModel):
    url: str=Field(min_length=1,max_length=4096)
    description: str=Field(min_length=1,max_length=5000)
    date: date


@router.post("/refresh")
async def refresh(project_id:uuid.UUID,db:Db):
    p=await project_or_404(db,project_id)
    chronology=(await db.execute(select(func.max(CrawlRun.ended_at),func.count()).where(
        CrawlRun.project_id==project_id,CrawlRun.status=="completed"))).one()
    inspection=await db.scalar(select(func.max(Inspection.id)).where(Inspection.project_id==project_id))
    return await enqueue(db,project_id,"website_changes",{"config":p.settings.get("content_config",{})},
                         [2,str(chronology[0]),chronology[1],inspection])


@router.get("")
async def timeline(project_id:uuid.UUID,db:Db,url:str="",category:str="",severity:str="",status:str="",language:str="",
    page_type:str="",action_id:uuid.UUID|None=None,start:date|None=None,end:date|None=None,page:int=Query(1,ge=1)):
    await project_or_404(db,project_id)
    cond=[WebsiteChange.project_id==project_id]
    if url: cond.append(WebsiteChange.url.icontains(url,autoescape=True))
    if category: cond.append(WebsiteChange.category==category)
    if severity: cond.append(WebsiteChange.severity==severity)
    if status: cond.append(WebsiteChange.status==status)
    if language: cond.append(WebsiteChange.evidence["language"].as_string()==language)
    if page_type: cond.append(WebsiteChange.evidence["page_type"].as_string()==page_type)
    if action_id: cond.append(WebsiteChange.action_id==action_id)
    if start: cond.append(WebsiteChange.observed_at>=datetime.combine(start,time.min,timezone.utc))
    if end: cond.append(WebsiteChange.observed_at<=datetime.combine(end,time.max,timezone.utc))
    table=WebsiteChange
    groups=dict((await db.execute(select(table.category,func.count()).where(*cond).group_by(table.category))).all())
    pages=await db.scalar(select(func.count(func.distinct(table.url))).where(*cond))
    items=list(await db.scalars(select(table).where(*cond).order_by(table.observed_at.desc(),table.id).limit(50).offset((page-1)*50)))
    return {"items":items,"categories":groups,"pages_changed":pages,"total":sum(groups.values())}


@router.post("/manual")
async def manual(project_id:uuid.UUID,db:Db,body:ManualChange):
    await project_or_404(db,project_id)
    record=stored(project_id,body.url,datetime.combine(body.date,time.min,timezone.utc),"Manual",
        {"label":body.description,"category":"Manual","severity":"Notice"},uuid.uuid4())
    db.add(WebsiteChange(**record))
    await db.commit()
    return {"id":record["id"]}


@router.put("/{change_id}/review")
async def review(project_id:uuid.UUID,change_id:str,body:Review,db:Db):
    row=await db.get(WebsiteChange,(project_id,change_id))
    if not row:
        raise HTTPException(404,"Change unavailable.")
    if body.action_id:
        action=await db.get(OptimizationAction,body.action_id)
        if not action or action.project_id!=project_id:
            raise HTTPException(422,"Choose an action from this project.")
    row.status,row.notes,row.action_id=body.status,body.notes,body.action_id
    await db.commit()
    return row


@router.get("/versions")
async def versions(project_id:uuid.UUID,db:Db,url:str):
    values=(await db.execute(select(CrawlRun.id,CrawlURL.state,CrawlURL.fetched_at,
        func.json_extract(CrawlURL.evidence,"$.status"),func.json_extract(CrawlURL.evidence,"$.html.fingerprint"))
        .join(CrawlURL).where(CrawlRun.project_id==project_id,CrawlRun.status=="completed",CrawlURL.url==url,
        (CrawlURL.fetched_at.is_not(None))).order_by(CrawlURL.fetched_at.desc()).limit(100))).all()
    return [{"run":run,"state":state,"at":at,"http":http,"fingerprint":fingerprint} for run,state,at,http,fingerprint in values]


@router.get("/compare")
async def compare_versions(project_id:uuid.UUID,db:Db,url:str,before:uuid.UUID,after:uuid.UUID):
    snapshots=[]
    for run_id in (before,after):
        run=await db.get(CrawlRun,run_id)
        row=await db.get(CrawlURL,(run_id,url)) if run and run.project_id==project_id and run.status=="completed" else None
        if not row or not row.fetched_at:
            raise HTTPException(404,"Requested crawl observation is unavailable.")
        from app.workers.text_retention import hydrate
        evidence=observed_snapshot(url,row.state,await hydrate(db,row.evidence),run.summary.get("indexability",{}).get(url),run.config.get("allowed_hosts"))
        snapshots.append((evidence,row.fetched_at))
    import asyncio
    result=await asyncio.to_thread(version_diff,snapshots[0][0],snapshots[1][0])
    return {**result,"dates":[value[1] for value in snapshots],
            "comparable":all(value[0] for value in snapshots)}
