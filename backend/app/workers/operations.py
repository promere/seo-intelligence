"""Central native scheduler. Each due slot is durably recorded before work begins."""

import asyncio
from datetime import datetime,timedelta
from time import perf_counter

from sqlalchemy import func,select

from app.core.database import async_session_factory
from app.core.logging import logger
from app.core.config import settings
from app.models.operations import LocalTask,OperationsSetting,utcnow
from app.models.project import Project

NATIVE={"search_console","historical","sitemaps","inspection","content","changes","reports","clustering"}
# (cadence, hour in the configured operations time zone, enabled, dependency)
TASKS={
 "search_console":("daily",7,True,"Search Console worker"),
 "historical":("daily",7,True,"Search Console worker and Pacific quota"),
 "opportunities":("daily",8,True,"Finalized Search Console data"),
 "trends":("daily",8,True,"Finalized Search Console data"),
 "cannibalization":("weekly",8,True,"Keyword/page observations"),
 "clustering":("weekly",8,True,"Keyword observations"),
 "crawl":("weekly",2,False,"Crawler and authorized host configuration"),
 "sitemaps":("weekly",3,True,"Crawler and enabled project sitemap configuration"),
 "inspection":("daily",8,True,"Inspection worker and Pacific quota"),
 "content":("daily",8,True,"Completed technical crawl"),
 "changes":("daily",8,True,"Completed crawl, sitemap or Google snapshots"),
 "reports":("daily",8,True,"Enabled report definitions and finalized reporting periods"),
 "alerts":("hourly",0,True,"Stored observations and worker health"),
 "backup":("daily",4,True,"SQLite and writable backup destination"),
 "integrity":("weekly",5,True,"SQLite"),
 "retention":("weekly",5,False,"Explicit retention authorization"),
}


def due_slot(clock,config):
    local=clock.astimezone(settings.local_timezone)
    mode=config["cadence"]
    if mode=="hourly":
        value=local.replace(minute=config.get("minute",0),second=0,microsecond=0)
        return value if value<=local else value-timedelta(hours=1)
    value=local.replace(hour=config["hour"],minute=config.get("minute",0),second=0,microsecond=0)
    if mode=="weekly":
        value-=timedelta(days=(value.weekday()-config.get("weekday",0))%7)
        if value>local:
            value-=timedelta(days=7)
        return value
    return value if value<=local else value-timedelta(days=1)


def config_for(key,overrides):
    cadence,hour,enabled,dependency=TASKS[key]
    return {"cadence":cadence,"hour":hour,"minute":0,"weekday":0,"enabled":enabled,**overrides,"dependency":dependency}


def next_slot(clock,config):
    return due_slot(clock,config)+timedelta(hours=1 if config["cadence"]=="hourly" else 168 if config["cadence"]=="weekly" else 24)


async def storage_policy(db):
    from app.workers.retention import Retention
    row=await db.get(OperationsSetting,"storage")
    return Retention.model_validate(row.value if row else {})


async def execute(db,key):
    from app.workers import storage
    from app.models.audit import CrawlRun
    from app.models.gsc import GSCKeywordDaily
    from datetime import timedelta
    if key in {"backup","integrity","retention"}:
        policy=await storage_policy(db)
        if key=="retention":
            from app.workers.retention import apply
            return await apply(db,policy,utcnow())
        await db.commit()
        if key=="backup":
            return await asyncio.to_thread(storage.make_backup,storage.backup_directory(policy.model_dump()))
        result=await asyncio.to_thread(storage.verify,storage.database_path())
        return {**result,"checkpoint":await asyncio.to_thread(storage.checkpoint)}
    if key=="alerts":
        from app.workers.notifications import evaluate_alerts
        await evaluate_alerts(db)
        return {"evaluated":True}
    if key=="reports":
        from app.api.v1.reports import run_scheduled_reports
        await run_scheduled_reports(db,central=True)
        return {"checked":True}
    if key=="historical":
        from app.models.jobs import SyncJob
        pending=await db.scalar(select(func.count()).select_from(SyncJob).where(SyncJob.job_type=="historical",SyncJob.status.in_(("pending","running"))))
        return {"active_checkpoints":pending}
    if key=="search_console":
        from app.services.gsc_sync_service import finalized_cutoff
        from app.workers.scheduler import enqueue_scheduled
        if not settings.gsc_configured:
            return {"skipped":"Google credentials are unavailable."}
        await enqueue_scheduled(db,utcnow().astimezone(settings.local_timezone),finalized_cutoff(),central=True)
        return {"checked":True}
    projects=list(await db.scalars(select(Project).where(Project.status=="active")))
    if key=="inspection":
        from app.workers.inspection import schedule_automatic
        await schedule_automatic(db,utcnow(),central=True)
        return {"checked":True}
    jobs=[]
    for project in projects:
        if key in {"crawl","sitemaps"}:
            from app.api.v1.audit import project_config,start
            from fastapi import HTTPException
            if key=="sitemaps" and not project.settings.get("sitemap_monitoring"):
                continue
            cfg=project_config(project)
            if key=="sitemaps":
                cfg=cfg.model_copy(update={"sitemap_only":True,"sitemaps":True,"max_urls":1,"max_sitemaps":40})
            try:
                jobs.append((await start(project.id,db,cfg))["id"])
            except HTTPException as error:
                if error.status_code!=409:
                    raise
                raise TaskDependency("An active crawl already owns this project.") from error
        elif key in {"content","changes"}:
            available=await db.scalar(select(CrawlRun.id).where(CrawlRun.project_id==project.id,
                CrawlRun.status=="completed",func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(),False).is_(False)).limit(1))
            if not available: continue
            if key=="content":
                from app.api.v1.content import schedule
            else:
                from app.api.v1.changes import refresh as schedule
            jobs.append((await schedule(project.id,db))["id"])
        elif key in {"trends","opportunities","cannibalization","clustering"}:
            end=await db.scalar(select(func.max(GSCKeywordDaily.date)).where(GSCKeywordDaily.project_id==project.id,GSCKeywordDaily.search_type=="web"))
            if not end: continue
            start=end-timedelta(days=27)
            if key=="trends":
                from app.api.v1.trends import TrendRequest,schedule
                jobs.append((await schedule(project.id,TrendRequest(level="keyword",start=start,end=end),db))["id"])
            elif key in {"cannibalization","clustering"}:
                if key=="cannibalization":
                    from app.api.v1.cannibalization import Request,schedule
                    jobs.append((await schedule(project.id,Request(start=start,end=end),db))["id"])
                else:
                    from app.api.v1.topics import Period,schedule
                    jobs.append((await schedule(project.id,"rebuild",Period(start=start,end=end),db))["id"])
            else:
                from app.api.v1.trends import enqueue,fingerprint
                revision=await fingerprint(db,project.id,["keyword","keyword_page"],start-timedelta(days=90),end)
                jobs.append((await enqueue(db,project.id,"scheduled_opportunities",{"start":start,"end":end},revision))["id"])
    await db.commit()
    return {"jobs":[str(job) for job in jobs]}


class TaskDependency(Exception):
    pass


async def tick(db,clock):
    for key in TASKS:
        row=await db.get(LocalTask,key)
        if not row:
            row=LocalTask(key=key,config={},state={})
            db.add(row)
            await db.commit()
        configured=config_for(key,row.config)
        slot=due_slot(clock,configured).isoformat()
        previous=dict(row.state)
        manual=previous.get("requested",False)
        if key in NATIVE and not row.config and not manual:
            continue
        if not manual and (not configured["enabled"] or previous.get("slot")==slot and previous.get("status")!="Interrupted"):
            continue
        retry=previous.get("retry_at")
        if not manual and retry and datetime.fromisoformat(retry)>clock:
            continue
        row.state={**previous,"status":"Running","started":clock.isoformat(),"requested":False,"slot":slot}
        await db.commit()
        started=perf_counter()
        result={}
        error=None
        try:
            result=await execute(db,key)
            status="Completed"
        except TaskDependency as exc:
            await db.rollback()
            status,error="Waiting",str(exc)
        except Exception as exc:
            await db.rollback()
            status,error="Failed",type(exc).__name__
            logger.warning("Local scheduled task failed",task=key,error=error)
        row=await db.get(LocalTask,key)
        state={**row.state,"status":status,"duration_ms":round((perf_counter()-started)*1000,1),"error":error,
               "finished":utcnow().isoformat(),"result":result}
        if status=="Completed":
            state.update(success=state["finished"],retry_at=None)
        elif status=="Waiting":
            state.update(retry_at=(clock+timedelta(minutes=10)).isoformat(),slot=None)
        await db.refresh(row)
        if row.state.get("requested"):
            state["requested"]=True
        row.state=state
        await db.commit()


async def operations_worker(stop_event):
    from app.workers.heartbeat import heartbeat
    from app.workers.process_lock import process_lock
    from app.workers.storage import database_path
    with process_lock(database_path().with_suffix(".operations.lock")) as owned:
        if not owned: return
        recovered=False
        while not stop_event.is_set():
            heartbeat("operations")
            try:
                async with async_session_factory() as db:
                    if not recovered:
                        for row in await db.scalars(select(LocalTask)):
                            if row.state.get("status")=="Running":
                                row.state={**row.state,"status":"Interrupted"}
                        await db.commit()
                        recovered=True
                    await tick(db,utcnow())
            except Exception as error:
                logger.warning("Operations scheduler deferred",error=type(error).__name__)
            try:
                await asyncio.wait_for(stop_event.wait(),timeout=30)
            except TimeoutError:
                pass
