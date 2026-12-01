import asyncio
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler, run_in_event_loop
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_engine, get_sync_engine
from app.core.logging import logger, setup_logging
from app.integrations.base import GSCQuotaExceededError
from app.integrations.google_search_console.client import reserve_search_request
from app.models.jobs import JobRun, SyncJob
from app.models.project import Project
from app.repositories.jobs_repo import JobsRepository
from app.services.gsc_sync_service import GSCSyncService, finalized_cutoff, historical_floor
from app.workers.gsc_budget import DailyBudgetExhausted, reserve_request
from app.workers.process_lock import process_lock


class SQLiteScheduler(AsyncIOScheduler):
    @run_in_event_loop
    def wakeup(self):
        self._stop_timer()
        try:
            next_delay = self._process_jobs()
        except OperationalError as error:
            if "database is locked" not in str(error.orig).lower():
                raise
            # A transient SQLite lock must not leave the scheduler without a wakeup.
            logger.warning("Scheduler store busy; retrying")
            next_delay = 2
        self._start_timer(next_delay)


def worker_lock_path():
    return Path(async_engine.url.database).with_suffix(".worker.lock")


async def recover_running_jobs():
    # Called only after acquiring the worker process lock.
    async with async_engine.begin() as connection:
        await connection.execute(update(SyncJob).where(
            SyncJob.status == "running",
        ).values(status="pending"))


async def enqueue_scheduled(session, now, cutoff, central=False):
    from app.models.operations import LocalTask
    task=await session.get(LocalTask,"search_console")
    if task and task.config and not central:
        return
    scheduled_day = now.date() - timedelta(days=int(now.hour < settings.gsc_schedule_hour))
    projects = (await session.scalars(select(Project.id).where(Project.status == "active"))).all()
    for project_id in projects:
        jobs = select(SyncJob).where(
            SyncJob.project_id == project_id,
            SyncJob.metadata_["schedule_date"].as_string().is_not(None),
        )
        if await session.scalar(jobs.where(
            SyncJob.metadata_["schedule_date"].as_string() == scheduled_day.isoformat(),
        ).limit(1)):
            continue

        last = await session.scalar(jobs.where(SyncJob.status == "completed").order_by(
            SyncJob.metadata_["schedule_date"].as_string().desc(),
        ).limit(1))
        start = cutoff - timedelta(days=settings.gsc_sync_lookback_days - 1)
        if last and last.metadata_.get("end_date"):
            last_end = date.fromisoformat(last.metadata_["end_date"])
            start = max(historical_floor(cutoff), min(start, last_end + timedelta(days=1)))
        await JobsRepository.enqueue(session, project_id, "incremental", {
            "schedule_date": scheduled_day.isoformat(), "start_date": start.isoformat(),
            "end_date": cutoff.isoformat(),
        })
        await session.commit()


async def claim_next_job(session, reporting_day):
    from app.models.operations import LocalTask
    task=await session.get(LocalTask,"historical")
    historical_allowed=not task or task.config.get("enabled",True)
    candidate = select(SyncJob.id).where(
        SyncJob.status == "pending",
        SyncJob.job_type.in_(("incremental","historical") if historical_allowed else ("incremental",)),
        func.coalesce(SyncJob.metadata_["resume_on"].as_string(), "") <= reporting_day.isoformat(),
    ).order_by(
        case((SyncJob.job_type == "incremental", 0), else_=1), SyncJob.created_at, SyncJob.id,
    ).limit(1).scalar_subquery()
    job_id = await session.scalar(update(SyncJob).where(
        SyncJob.id == candidate, SyncJob.status == "pending",
    ).values(status="running", started_at=func.coalesce(
        SyncJob.started_at, datetime.now(timezone.utc),
    )).returning(SyncJob.id))
    await session.commit()
    return job_id


async def process_queue():
    now = datetime.now(settings.local_timezone)
    reporting_day = now.astimezone(ZoneInfo("America/Los_Angeles")).date()
    async with AsyncSession(async_engine, expire_on_commit=False) as session:
        if settings.gsc_configured:
            await enqueue_scheduled(session, now, finalized_cutoff())
        job_id = await claim_next_job(session, reporting_day)
        if job_id is None:
            return
        job = await session.get(SyncJob, job_id)
        if job is None:
            return
        project_id, job_type, metadata = job.project_id, job.job_type, dict(job.metadata_)
        await session.commit()

        loop = asyncio.get_running_loop()

        def reserve():
            asyncio.run_coroutine_threadsafe(reserve_request(historical=job_type=="historical"), loop).result(timeout=30)

        token = reserve_search_request.set(reserve)
        try:
            if job_type == "historical":
                await GSCSyncService.run_historical_sync(
                    session, project_id, date.fromisoformat(metadata["start_date"]),
                    date.fromisoformat(metadata["end_date"]), job_id,
                )
            else:
                await GSCSyncService.run_incremental_sync(session, project_id, job_id)
        except DailyBudgetExhausted as exc:
            await session.rollback()
            current = await session.get(SyncJob, job_id)
            if current and current.status == "running":
                metadata = {**current.metadata_, "resume_on": (reporting_day + timedelta(days=1)).isoformat()}
                await session.execute(update(SyncJob).where(
                    SyncJob.id == job_id, SyncJob.status == "running",
                ).values(status="pending", metadata_=metadata, error_message=str(exc)))
                await session.commit()
        except Exception as exc:
            await session.rollback()
            message = str(exc) if isinstance(exc, GSCQuotaExceededError) else (
                "Synchronization failed. See worker logs."
            )
            await session.execute(update(SyncJob).where(
                SyncJob.id == job_id, SyncJob.status == "running",
            ).values(status="failed", error_message=message,
                     completed_at=datetime.now(timezone.utc)))
            await session.commit()
            logger.error("Synchronization failed", job_id=str(job_id), error=type(exc).__name__)
        finally:
            reserve_search_request.reset(token)


async def retain_job_history():
    from app.models.operations import OperationsSetting
    async with AsyncSession(async_engine) as session:
        row=await session.get(OperationsSetting,"storage")
        days=row.value.get("jobs_days",0) if row and row.value.get("enabled") else 0
        if days:
            cutoff=datetime.now(timezone.utc)-timedelta(days=days)
            await session.execute(delete(JobRun).where(JobRun.started_at<cutoff,JobRun.status!="running"))
            await session.commit()

async def run_scheduler(stop_event=None, on_start=None):
    with process_lock(worker_lock_path()) as acquired:
        if not acquired:
            raise RuntimeError("A synchronization worker already owns this database.")
        await recover_running_jobs()
        engine = get_sync_engine()
        scheduler = SQLiteScheduler(
            jobstores={"default": SQLAlchemyJobStore(engine=engine)}, timezone="UTC",
        )
        scheduler.add_job(process_queue, "interval", seconds=10, id="sync_queue",
                          next_run_time=datetime.now(timezone.utc),
                          max_instances=1, coalesce=True, replace_existing=True)
        scheduler.add_job(retain_job_history, "cron", day_of_week="sun", hour=3,
                          id="job_history_retention", replace_existing=True)
        scheduler.start()
        logger.info("Synchronization worker started")
        if on_start is not None:
            on_start()
        try:
            await (stop_event or asyncio.Event()).wait()
        finally:
            scheduler.shutdown()
            await asyncio.sleep(0)
            # Keep the worker lock until any in-flight Google thread has stopped.
            await asyncio.get_running_loop().shutdown_default_executor()
            await async_engine.dispose()


if __name__ == "__main__":
    setup_logging()
    asyncio.run(run_scheduler())
