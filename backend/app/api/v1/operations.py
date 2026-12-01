"""Local schedules, health, backups, storage, and retention controls."""

import asyncio
import sqlite3
import uuid
from datetime import datetime,timedelta,timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import func,select,text
from sqlalchemy.dialects.sqlite import insert

from app.analytics.report_artifacts import artifact_directory
from app.api.v1.intelligence import Db
from app.core.config import PROJECT_ROOT
from app.models.analysis import AnalysisJob
from app.models.audit import CrawlRun
from app.models.gsc import GSCRequestBudget,SyncPartition
from app.models.indexing import Inspection,InspectionJob
from app.models.jobs import SyncJob
from app.models.operations import LocalTask,OperationsSetting,ReportArtifact,utcnow
from app.models.project import Project
from app.workers import storage
from app.workers.heartbeat import heartbeat_path,heartbeat_state
from app.core.config import settings
from app.workers.operations import NATIVE,TASKS,config_for,next_slot,storage_policy
from app.workers.retention import Retention,apply,preview

router=APIRouter(prefix="/operations",tags=["operations"])


class Schedule(BaseModel):
    enabled:bool
    cadence:Literal["hourly","daily","weekly"]
    hour:int=Field(0,ge=0,le=23)
    minute:int=Field(0,ge=0,le=59)
    weekday:int=Field(0,ge=0,le=6)


async def edit(db,key,values=None,manual=False):
    if key not in TASKS:
        raise HTTPException(404,"Scheduled task unavailable.")
    row=await db.get(LocalTask,key)
    if not row:
        row=LocalTask(key=key,config={},state={})
        db.add(row)
    if values is not None:
        row.config=values
        row.state={key:value for key,value in row.state.items() if key not in {"slot","retry_at"}}
    if manual:
        row.state={**row.state,"requested":True}
    await db.commit()


@router.get("/tasks")
async def tasks(db:Db):
    records={row.key:row for row in await db.scalars(select(LocalTask))}
    output=[]
    clock=utcnow()
    for key in TASKS:
        row=records.get(key)
        config=config_for(key,row.config if row else {})
        state=dict(row.state) if row else {}
        native=key in NATIVE and (not row or not row.config)
        due=next_slot(clock,config) if config["enabled"] else None
        if native:
            state.setdefault("status","Native schedule")
            if key=="sitemaps":
                latest=select(func.max(CrawlRun.created_at)).where(CrawlRun.project_id==Project.id).scalar_subquery()
                dates=list(await db.scalars(select(latest).where(Project.status=="active",
                         Project.settings["sitemap_monitoring"].as_boolean().is_(True)).select_from(Project)))
                if dates:
                    due=min((value.replace(tzinfo=timezone.utc)+timedelta(days=7) if value else clock) for value in dates)
                    due=max(clock,due).astimezone(settings.local_timezone)
                else:
                    due=None
                done=await db.scalar(select(func.max(CrawlRun.ended_at)).where(CrawlRun.status=="completed",
                      CrawlRun.config["sitemap_only"].as_boolean().is_(True)))
                if done: state.setdefault("success",done)
            elif key in {"content","changes","reports","clustering"}:
                mode={"content":"content","changes":"website_changes","reports":"executive_report","clustering":"cluster_rebuild"}[key]
                previous=await db.scalar(select(AnalysisJob).where(AnalysisJob.kind==mode)
                                         .order_by(AnalysisJob.created_at.desc()).limit(1))
                if previous:
                    state|={"status":previous.status,"started":previous.created_at,"error":previous.error,
                            "duration_ms":(previous.result or {}).get("duration_ms")}
                    if previous.status=="completed": state["success"]=previous.created_at
            elif key in {"search_console","historical"}:
                selected="historical" if key=="historical" else "incremental"
                previous=await db.scalar(select(SyncJob).where(SyncJob.job_type==selected)
                     .order_by((SyncJob.status=="running").desc(),SyncJob.created_at.desc()).limit(1))
                if previous:
                    deferred=previous.metadata_.get("resume_on")
                    state|={"status":"Quota deferred" if previous.status=="pending" and deferred and
                             deferred>clock.astimezone(__import__("zoneinfo").ZoneInfo("America/Los_Angeles")).date().isoformat()
                             else previous.status,"started":previous.started_at or previous.created_at}
                    if previous.status=="completed": state["success"]=previous.completed_at
            elif key=="inspection":
                checked=await db.scalar(select(func.max(Inspection.checked_at)))
                if checked: state.setdefault("success",checked)
        related=state.get("result",{}).get("jobs",[])
        job_states=await db.execute(select(AnalysisJob.id,AnalysisJob.status,AnalysisJob.progress,AnalysisJob.error)
                                   .where(AnalysisJob.id.in_(related))) if related else None
        jobs=[dict(item) for item in job_states.mappings()] if job_states else []
        crawl_ids=[]
        if key in {"crawl","sitemaps"}:
            for identifier in related:
                try: crawl_ids.append(uuid.UUID(identifier))
                except ValueError: continue
        if crawl_ids:
            for run in await db.scalars(select(CrawlRun).where(CrawlRun.id.in_(crawl_ids))):
                jobs.append({"id":str(run.id),"status":run.status,"progress":100 if run.status=="completed" else 0,
                             "url_states":run.summary.get("counts")})
        entry={"key":key,"config":config,"state":state,"next":due,"jobs":jobs}
        output.append(entry)
    return output


@router.put("/tasks/{key}")
async def set_task(key:str,body:Schedule,db:Db):
    await edit(db,key,body.model_dump())
    return body


@router.post("/tasks/{key}/run")
async def run_task(key:str,db:Db):
    if key=="retention":
        raise HTTPException(409,"Use the dry-run preview and explicit confirmation.")
    await edit(db,key,manual=True)
    return {"queued":True}


@router.get("/storage/settings")
async def retention_settings(db:Db):
    return await storage_policy(db)


@router.put("/storage/settings")
async def set_retention(body:Retention,db:Db):
    if body.destination:
        normalized=Path(body.destination).expanduser()
        if not normalized.is_absolute() or str(normalized).startswith(("\\","//")):
            raise HTTPException(422,"Use an absolute local Windows backup directory.")
        if normalized.resolve()==storage.database_path():
            raise HTTPException(422,"Choose a backup directory separate from the database file.")
    stmt=insert(OperationsSetting).values(key="storage",value=body.model_dump())
    await db.execute(stmt.on_conflict_do_update(index_elements=["key"],set_={"value":body.model_dump()}))
    await db.commit()
    return body


@router.get("/retention/preview")
async def preview_retention(db:Db):
    return await preview(db,await storage_policy(db),utcnow())


@router.post("/retention/apply")
async def apply_retention(db:Db,confirm:bool=False):
    if not confirm:
        raise HTTPException(409,"Run the preview and explicitly confirm retention.")
    policy=await storage_policy(db)
    if not policy.enabled:
        raise HTTPException(409,"Enable retention explicitly before deleting eligible items.")
    return await apply(db,policy,utcnow())


@router.get("/backups")
async def backups(db:Db):
    directory=storage.backup_directory((await storage_policy(db)).model_dump())
    def files():
        return [{"name":item.name,"bytes":item.stat().st_size,"date":datetime.fromtimestamp(item.stat().st_mtime,timezone.utc)}
                for item in storage.backup_paths(directory)]
    return await asyncio.to_thread(files)


@router.post("/backups/{name}/verify")
async def check_backup(name:str,db:Db):
    if not storage.BACKUP_NAME.fullmatch(name):
        raise HTTPException(422,"Invalid backup name.")
    directory=storage.backup_directory((await storage_policy(db)).model_dump())
    path=directory/name
    if not path.is_file() or path.is_symlink():
        raise HTTPException(404,"Backup unavailable.")
    try:
        return await asyncio.to_thread(storage.verify,path)
    except Exception as error:
        raise HTTPException(409,"Backup verification failed.") from error


@router.get("/health")
async def health(db:Db):
    from app.core.config import settings
    from zoneinfo import ZoneInfo
    day=utcnow().astimezone(ZoneInfo("America/Los_Angeles")).date()
    clock=utcnow()
    worker={name:heartbeat_state(heartbeat_path(name)) for name in ("analysis","crawler","inspection","operations")}
    next_tick=None
    if await db.scalar(text("SELECT 1 FROM sqlite_master WHERE name='apscheduler_jobs' AND type='table'")):
        next_tick=await db.scalar(text("SELECT next_run_time FROM apscheduler_jobs WHERE id='sync_queue'"))
    worker["search_console_scheduler"]={"status":"Unavailable" if next_tick is None else
          "Stalled" if clock.timestamp()-next_tick>150 else "Running",
          "seconds_since_beat":max(0,round(clock.timestamp()-next_tick)) if next_tick else None}
    queues={}
    for name,model in (("search_console",SyncJob),("crawl",CrawlRun),("inspection",InspectionJob),("analysis",AnalysisJob)):
        queues[name]=dict((await db.execute(select(model.status,func.count()).group_by(model.status))).all())
    historical=[]
    for job,project in (await db.execute(select(SyncJob,Project).join(Project).where(
            SyncJob.job_type=="historical").order_by(SyncJob.created_at.desc()).limit(20))).all():
        first,last=job.metadata_.get("start_date"),job.metadata_.get("end_date")
        counts={}
        expected=None
        if first and last:
            begin,end=datetime.fromisoformat(first).date(),datetime.fromisoformat(last).date()
            counts=dict((await db.execute(select(SyncPartition.dataset_type,func.count()).where(
                SyncPartition.project_id==project.id,SyncPartition.date.between(begin,end),
                SyncPartition.fetched_at.is_not(None)).group_by(SyncPartition.dataset_type))).all())
            expected=((end-begin).days+1)*6*len(settings.gsc_sync_search_types)
        historical.append({"project":project.name,"status":job.status,"requests":job.api_requests,
            "records":job.records_imported,"quota_deferred":job.status=="pending" and (job.metadata_.get("resume_on") or "")>day.isoformat(),
            "next_pacific":job.metadata_.get("resume_on"),"partitions":counts,"expected":expected,
            "remaining":max(0,expected-sum(counts.values())) if expected is not None else None,
            "last_progress":await db.scalar(select(func.max(SyncPartition.fetched_at)).where(SyncPartition.sync_job_id==job.id))})
    amounts=await db.get(GSCRequestBudget,day)
    policy=await storage_policy(db)
    reporting_bytes=await db.scalar(select(func.coalesce(func.sum(ReportArtifact.size),0)))
    last={}
    for name,expr in (("sync",select(func.max(SyncJob.completed_at)).where(SyncJob.status=="completed")),
       ("crawl",select(func.max(CrawlRun.ended_at)).where(CrawlRun.status=="completed")),
       ("inspection",select(func.max(Inspection.checked_at))),
       ("report",select(func.max(AnalysisJob.created_at)).where(AnalysisJob.kind=="executive_report",AnalysisJob.status=="completed"))):
        last[name]=await db.scalar(expr)
    state={row.key:row.state for row in await db.scalars(select(LocalTask).where(LocalTask.key.in_(("backup","integrity"))))}
    await db.commit()
    try:
        stats=await asyncio.to_thread(storage.stats)
        paths=await asyncio.to_thread(storage.backup_paths,storage.backup_directory(policy.model_dump()))
    except (OSError,sqlite3.Error):
        stats,paths={},[]
    return {"version":"0.1.0","frontend":"Available through local proxy","backend":"Available","process":storage.native_process(),
            "supervisor":storage.supervisor_state(),
            "workers":worker,"queues":queues,"last":last,"backup":state.get("backup"),"integrity":state.get("integrity"),
            "database":stats,"backup_bytes":sum(path.stat().st_size for path in paths if path.exists()),"report_bytes":reporting_bytes,
            "historical":historical,"analytics_budget":{"day":day,"used":amounts.requests if amounts else 0,
            "limit":settings.gsc_daily_quota_limit}}
