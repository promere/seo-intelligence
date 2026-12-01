"""Conservative retention planner. Personal records and evidence stay protected."""

import asyncio
from datetime import timedelta
from pathlib import Path

from pydantic import BaseModel,Field
from sqlalchemy import func,select

from app.analytics.report_artifacts import artifact_path
from app.core.config import PROJECT_ROOT
from app.models.analysis import AnalysisJob
from app.models.jobs import JobRun
from app.models.operations import ReportArtifact
from app.workers.storage import backup_directory,backup_paths,database_path,verify


class Retention(BaseModel):
    enabled:bool=False
    artifacts_days:int=Field(0,ge=0,le=3650)
    analytical_days:int=Field(0,ge=0,le=3650)
    jobs_days:int=Field(0,ge=0,le=3650)
    logs_days:int=Field(0,ge=0,le=3650)
    backups_days:int=Field(0,ge=0,le=3650)
    minimum_backups:int=Field(3,ge=2,le=30)
    unchanged_days:int=Field(0,ge=0,le=3650)
    extracted_days:int=Field(0,ge=0,le=3650)
    destination:str=Field("",max_length=800)
    storage_warn_mb:int=Field(1024,ge=10,le=100000)


async def candidates(db,policy,clock):
    items=[]
    def add(category,key,date,bytes,record=None,path=None):
        items.append(({"category":category,"key":key,"date":date,"estimated_bytes":max(0,bytes)},record,path))
    if policy.artifacts_days:
        old=await db.scalars(select(ReportArtifact).where(ReportArtifact.created_at<clock-timedelta(days=policy.artifacts_days)).limit(400))
        for row in old:
            add("Report artifact",row.id,row.created_at,row.size,row,artifact_path(row.id,row.format))
    if policy.backups_days:
        directory=backup_directory(policy.model_dump())
        backups=backup_paths(directory)
        def recent_verified():
            count=0
            for path in backups[:policy.minimum_backups]:
                try:
                    verify(path)
                    count+=1
                except (OSError,RuntimeError):
                    return False
            return count>=policy.minimum_backups
        eligible=backups[policy.minimum_backups:] if await asyncio.to_thread(recent_verified) else []
        for path in eligible:
            if path.resolve()==database_path():
                continue
            at=clock.fromtimestamp(path.stat().st_mtime,clock.tzinfo)
            if at<clock-timedelta(days=policy.backups_days):
                add("Backup",path.name,at,path.stat().st_size,path=path)
    if policy.logs_days:
        for root in (PROJECT_ROOT/".seo-run",):
            for path in root.glob("*.log.*"):
                if path.is_symlink() or not path.is_file() or not path.name.rsplit(".",1)[-1].isdigit():
                    continue
                at=clock.fromtimestamp(path.stat().st_mtime,clock.tzinfo)
                if at<clock-timedelta(days=policy.logs_days):
                    add("Rotated log",str(path.relative_to(PROJECT_ROOT)),at,path.stat().st_size,path=path)
    if policy.analytical_days or policy.jobs_days:
        allowed=("content","cluster_report","investigations","website_changes","trends")
        # Retain report and evaluation results, audit trails and the newest analysis of every kind.
        rows=(await db.execute(select(AnalysisJob,func.length(AnalysisJob.result)).where(
            AnalysisJob.kind.in_(allowed),
            AnalysisJob.status.in_(("cancelled","failed","completed"))).order_by(AnalysisJob.created_at.desc()).limit(600))).all()
        seen=set()
        for row,size in rows:
            key=(row.project_id,row.kind)
            days=policy.analytical_days if row.status=="completed" else policy.jobs_days
            if key in seen and days and row.created_at.replace(tzinfo=clock.tzinfo)<clock-timedelta(days=days):
                add("Generated analysis" if row.status=="completed" else "Finished job",row.id,row.created_at,size or 0,row)
            seen.add(key)
    if policy.jobs_days:
        for event,length in (await db.execute(select(JobRun,func.length(JobRun.output_summary)).where(
                JobRun.status.in_(("completed","failed")),JobRun.started_at<clock-timedelta(days=policy.jobs_days)).limit(300))).all():
            add("Completed worker log record",str(event.id),event.started_at,length or 0,event)
    return items


async def preview(db,policy,clock):
    items=await candidates(db,policy,clock)
    from app.workers.text_retention import plan
    compacted=await plan(db,policy,clock)
    details=[{"category":"Lossless extracted text compaction","key":row.url,"date":row.fetched_at,"estimated_bytes":size} for row,_,_,size in compacted]
    return {"enabled":policy.enabled,"items":[item for item,_,_ in items]+details,
            "estimated_bytes":sum(item["estimated_bytes"] for item,_,_ in items)+sum(item["estimated_bytes"] for item in details),
            "protected":["Crawl snapshots referenced by comparisons and evaluations","Search Console observations",
                         "Inspection history","Changes and personal decisions","Original saved reports","Active logs","Newest backups"],
            "snapshot_expiration":"Crawl text is retained. Unchanged text can be compacted with the lossless policy."}


async def apply(db,policy,clock):
    if not policy.enabled:
        return await preview(db,policy,clock)
    items=await candidates(db,policy,clock)
    for item,record,path in items:
        if path:
            path.unlink(missing_ok=True)
        if record:
            await db.delete(record)
    await db.commit()
    from app.workers.text_retention import compact,plan
    planned=await plan(db,policy,clock)
    await compact(db,planned)
    return {"removed":len(items),"compacted":len(planned),"estimated_bytes":sum(item["estimated_bytes"] for item,_,_ in items)+sum(row[3] for row in planned)}
