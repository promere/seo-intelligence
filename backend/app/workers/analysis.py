"""Bounded, durable analysis jobs independent of the Search Console queue."""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, func, select, update

from app.core.database import async_session_factory
from app.core.config import settings
from app.core.logging import logger
from app.models.analysis import AnalysisJob
from sqlalchemy.exc import OperationalError
from app.workers.heartbeat import heartbeat
from app.workers.process_lock import process_lock


async def claim(db):
    first = select(AnalysisJob.id).where(AnalysisJob.status == "queued").order_by(
        AnalysisJob.created_at, AnalysisJob.id).limit(1).scalar_subquery()
    identifier = await db.scalar(update(AnalysisJob).where(AnalysisJob.id == first, AnalysisJob.status == "queued")
                                 .values(status="running", progress=10).returning(AnalysisJob.id))
    await db.commit()
    return identifier


async def process_one():
    async with async_session_factory() as db:
        identifier = await claim(db)
        if identifier is None:
            return
        job = await db.get(AnalysisJob, identifier)
        kind, project_id, parameters = job.kind, job.project_id, job.parameters
        await db.commit()
        try:
            started = perf_counter()
            if kind == "trends":
                from app.api.v1.trends import run_trends
                result = await run_trends(db, project_id, parameters)
            elif kind == "scheduled_opportunities":
                from datetime import date
                from app.api.v1.opportunities import save_analysis
                result = await save_analysis(project_id, db, date.fromisoformat(parameters["start"]), date.fromisoformat(parameters["end"]),None)
            elif kind == "report_artifact":
                from app.api.v1.reports import make_artifact
                result = await make_artifact(db, parameters, identifier)
            elif kind == "executive_report":
                from app.api.v1.reports import build_report
                result = await build_report(db, parameters)
            elif kind == "investigations":
                from app.api.v1.investigations import collect
                result = await collect(db, project_id)
            elif kind == "action_evaluation":
                from app.api.v1.evaluation import run_evaluation
                result = await run_evaluation(db, project_id, parameters)
            elif kind == "website_changes":
                from app.analytics.website_changes import detect
                result = await detect(db, project_id, {**parameters, "job_id": identifier})
            elif kind == "content":
                from app.analytics.content_report import run_content
                result = await run_content(db, project_id, parameters)
            elif kind == "cannibalization":
                from app.api.v1.cannibalization import run_cannibalization
                result = await run_cannibalization(db, project_id, parameters)
            elif kind in {"cluster_rebuild", "cluster_report"}:
                from app.api.v1.topics import rebuild, report
                result = await rebuild(db, project_id, parameters, identifier) if kind == "cluster_rebuild" else await report(db, project_id, parameters)
            else:
                raise ValueError("Unknown analysis job.")
            if result is None:
                return
            result["duration_ms"] = round((perf_counter() - started)*1000, 2)
            statement = update(AnalysisJob).where(AnalysisJob.id == identifier, AnalysisJob.status == "running")
            await db.execute(statement.values(status="completed", progress=100, result=jsonable_encoder(result), error=None))
            await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.error("Analysis job failed", job_id=identifier, error=type(exc).__name__)
            await db.execute(update(AnalysisJob).where(AnalysisJob.id == identifier, AnalysisJob.status == "running")
                             .values(status="failed", error="Analysis failed. Check the native analysis log."))
            await db.commit()


async def schedule_optional_rebuilds():
    """A local schedule for enabled projects, using only already imported data."""
    from app.analytics.topics import ClusterConfig
    from app.api.v1.topics import Period, schedule
    from app.api.v1.reports import run_scheduled_reports
    from app.api.v1.changes import refresh as refresh_changes
    from app.api.v1.content import schedule as schedule_content
    from app.models.audit import CrawlRun
    from app.models.operations import LocalTask
    from app.models.gsc import GSCKeywordDaily
    from app.models.project import Project

    async with async_session_factory() as db:
        now = datetime.now(timezone.utc)
        await run_scheduled_reports(db)
        configured={item.key for item in await db.scalars(select(LocalTask)) if item.config}
        projects = (await db.scalars(select(Project).where(Project.status == "active"))).all()
        for project in projects:
            latest_full = await db.scalar(select(CrawlRun.id).where(CrawlRun.project_id == project.id,
                CrawlRun.status == "completed",
                func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(),False).is_(False)
            ).order_by(CrawlRun.created_at.desc()).limit(1))
            if latest_full:
                outstanding = await db.scalar(select(AnalysisJob.id).where(AnalysisJob.project_id == project.id,
                    AnalysisJob.kind == "content", AnalysisJob.parameters["run_id"].as_string() == str(latest_full)).limit(1))
                if not outstanding and "content" not in configured:
                    await schedule_content(project.id, db, latest_full)
                last_change = await db.scalar(select(func.max(AnalysisJob.created_at)).where(
                    AnalysisJob.project_id == project.id, AnalysisJob.kind == "website_changes"))
                newest_crawl = await db.scalar(select(func.max(CrawlRun.ended_at)).where(
                    CrawlRun.project_id == project.id, CrawlRun.status == "completed"))
                if "changes" not in configured and (not last_change or (newest_crawl and newest_crawl > last_change) or now - last_change.replace(tzinfo=timezone.utc) >= timedelta(hours=6)):
                    await refresh_changes(project.id, db)
            retention = project.settings.get("content_config", {}).get("retention_days", 0)
            if isinstance(retention, int) and retention > 0:
                latest_content = select(AnalysisJob.id).where(AnalysisJob.project_id == project.id,
                    AnalysisJob.kind == "content", AnalysisJob.status == "completed"
                ).order_by(AnalysisJob.created_at.desc()).limit(2)
                await db.execute(delete(AnalysisJob).where(AnalysisJob.project_id == project.id,
                    AnalysisJob.kind == "content", AnalysisJob.status == "completed",
                    AnalysisJob.created_at < now-timedelta(days=retention),AnalysisJob.id.not_in(latest_content)))
                await db.commit()
            cfg = ClusterConfig.model_validate(project.settings.get("cluster_config", {}))
            if not cfg.scheduled_rebuild_days or "clustering" in configured:
                continue
            previous = await db.scalar(select(AnalysisJob.created_at).where(
                AnalysisJob.project_id == project.id, AnalysisJob.kind == "cluster_rebuild",
            ).order_by(AnalysisJob.created_at.desc()).limit(1))
            if previous and now - previous.replace(tzinfo=timezone.utc) < timedelta(days=cfg.scheduled_rebuild_days):
                continue
            latest = await db.scalar(select(func.max(GSCKeywordDaily.date)).where(
                GSCKeywordDaily.project_id == project.id, GSCKeywordDaily.search_type == "web",
            ))
            if latest:
                await schedule(project.id, "rebuild", Period(
                    start=latest-timedelta(days=cfg.scheduled_window_days-1), end=latest,
                ), db)


async def run_analysis_worker(stop_event, on_start=None):
    from sqlalchemy.engine import make_url

    lock = Path(make_url(settings.database_url).database).with_suffix(".analysis.lock")
    with process_lock(lock) as acquired:
        if not acquired:
            raise RuntimeError("An analysis worker already owns this database.")
        next_schedule_check = 0
        recover = True
        delay = 1.5
        while recover or not stop_event.is_set():
            heartbeat("analysis")
            try:
                if recover:
                    async with async_session_factory() as db:
                        await db.execute(update(AnalysisJob).where(AnalysisJob.status == "running")
                                         .values(status="queued", progress=0))
                        await db.commit()
                    recover = False
                    if on_start:
                        on_start()
                        on_start = None
                if stop_event.is_set():
                    return
                if perf_counter() >= next_schedule_check:
                    next_schedule_check = perf_counter() + 60
                    await schedule_optional_rebuilds()
                await process_one()
                delay = 1.5
            except Exception as error:
                if isinstance(error, OperationalError) and "database is locked" in str(error.orig).lower():
                    recover = True
                    delay = min(delay * 2, 30)
                logger.warning("Analysis queue temporarily unavailable", error=type(error).__name__)
                if stop_event.is_set():
                    return
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=delay)
            except TimeoutError:
                pass
