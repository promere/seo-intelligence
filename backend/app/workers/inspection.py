"""Stored Google observations and quota-aware inspection processing."""

import asyncio
from datetime import timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from googleapiclient.errors import HttpError
from sqlalchemy import func, select, tuple_, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.logging import logger
from app.crawler.network import CrawlBlocked, exclusion, normalize
from app.integrations.google_search_console.auth import get_gsc_service
from app.integrations.google_search_console.client import _is_quota_error
from app.models.audit import CrawlRun, CrawlURL
from app.models.gsc import GSCPageDaily
from app.models.indexing import Inspection, InspectionBudget, InspectionJob, InspectionReview, InventorySource, utcnow
from app.models.project import Project
from app.workers.heartbeat import heartbeat
from app.workers.process_lock import process_lock
from app.workers.scheduler import worker_lock_path

BUDGET = 200
PACIFIC = ZoneInfo("America/Los_Angeles")
STALE_DAYS = 30


def property_url(value, property_id):
    url = normalize(value, strip_tracking=False)
    host = urlsplit(url).hostname
    if property_id.startswith("sc-domain:"):
        domain = property_id.removeprefix("sc-domain:").lower()
        allowed = host == domain or host.endswith("." + domain)
    else:
        prefix = normalize(property_id, strip_tracking=False)
        allowed = url.startswith(prefix)
    if not allowed:
        raise CrawlBlocked("URL is outside the configured Search Console property.")
    return url


def classify(response):
    result = response.get("indexStatusResult") or {}
    coverage = (result.get("coverageState") or "").casefold()
    verdict = result.get("verdict")
    if verdict == "PASS":
        return "Indexed"
    checks = (
        ("crawled", "Crawled but currently not indexed"),
        ("discovered", "Discovered but currently not indexed"),
        ("noindex", "Excluded by noindex"),
        ("duplicate", "Duplicate or alternate canonical"),
        ("alternate page", "Duplicate or alternate canonical"),
        ("redirect", "Redirected"),
        ("robots.txt", "Blocked by robots.txt"),
        ("not found", "Not found"),
    )
    for marker, classification in checks:
        if marker in coverage and (marker not in {"crawled", "discovered"} or "not indexed" in coverage):
            return classification
    if result.get("indexingState") in {"BLOCKED_BY_META_TAG", "BLOCKED_BY_HTTP_HEADER"}:
        return "Excluded by noindex"
    if result.get("robotsTxtState") == "DISALLOWED":
        return "Blocked by robots.txt"
    if result.get("pageFetchState") in {"NOT_FOUND", "SOFT_404"}:
        return "Not found"
    return "Other" if verdict in {"FAIL", "NEUTRAL"} else "Unknown"


def inspect_url(url, property_id):
    service = get_gsc_service(settings.gsc_service_account_path)
    try:
        result = service.urlInspection().index().inspect(
            body={"inspectionUrl": url, "siteUrl": property_id, "languageCode": "en-US"}
        ).execute(num_retries=0).get("inspectionResult")
    finally:
        service.close()
    if not isinstance(result, dict):
        raise ValueError("Google omitted the inspection result.")
    return result


async def enqueue(session, project, urls, priority=0, source="manual"):
    count = 0
    for original in dict.fromkeys(urls):
        url = property_url(original, project.gsc_property_id)
        await session.execute(insert(InventorySource).values(project_id=project.id, url=url, original=original, source=source).on_conflict_do_nothing())
        statement = insert(InspectionJob).values(project_id=project.id, url=url, priority=priority)
        result = await session.execute(statement.on_conflict_do_update(
            index_elements=["project_id", "url"],
            set_={"status": "queued", "priority": priority, "attempts": 0, "available": utcnow(), "error": None},
            where=InspectionJob.status.not_in(("running", "queued")),
        ))
        count += result.rowcount
    return count


async def claim(session, now):
    day = now.astimezone(PACIFIC).date()
    job = InspectionJob
    used = select(InspectionBudget.used).where(InspectionBudget.property == Project.gsc_property_id, InspectionBudget.day == day).scalar_subquery()
    candidate = select(job.project_id, job.url).join(Project, Project.id == job.project_id).where(
        job.status == "queued", job.available <= now, func.coalesce(used, 0) < BUDGET,
    ).order_by(job.priority, job.available, job.url).limit(1)
    record = (await session.execute(update(job).where(tuple_(job.project_id, job.url).in_(candidate), job.status == "queued")
        .values(status="running", attempts=job.attempts + 1).returning(job.project_id, job.url, job.attempts))).first()
    if record:
        project_id, url, attempts = record
        property_id = await session.scalar(select(Project.gsc_property_id).where(Project.id == project_id))
        statement = insert(InspectionBudget).values(property=property_id, day=day, used=1)
        await session.execute(statement.on_conflict_do_update(index_elements=["property", "day"],
                              set_={"used": InspectionBudget.used + 1}))
    await session.commit()
    return (project_id, url, property_id, attempts) if record else None


async def process_one():
    async with async_session_factory() as session:
        claimed = await claim(session, utcnow())
    if not claimed:
        return
    project_id, url, property_id, attempts = claimed
    values = {"status": "completed", "error": None}
    response = None
    try:
        response = await asyncio.to_thread(inspect_url, url, property_id)
    except Exception as error:
        code = error.resp.status if isinstance(error, HttpError) else None
        quota = isinstance(error, HttpError) and (code == 429 or _is_quota_error(error))
        transient = quota or code in {500, 502, 503, 504} or isinstance(error, OSError)
        delayed = transient and attempts < 5
        delay = 900 if quota else min(300, 10 * 2 ** attempts)
        values = {"status": "queued" if delayed else "failed",
                  "available": utcnow() + timedelta(seconds=delay),
                  "error": f"Google HTTP {code}" if code else f"Inspection failed ({type(error).__name__})"}
    async with async_session_factory() as session:
        changed = await session.execute(update(InspectionJob).where(
            InspectionJob.project_id == project_id, InspectionJob.url == url, InspectionJob.status == "running"
        ).values(**values))
        if changed.rowcount and response is not None:
            session.add(Inspection(project_id=project_id, url=url, response=response, category=classify(response)))
        await session.commit()


async def schedule_automatic(session, now, central=False):
    from app.models.operations import LocalTask
    task=await session.get(LocalTask,"inspection")
    if task and task.config and not central:
        return
    projects = list(await session.scalars(select(Project).where(Project.status == "active")))
    for project in projects:
        if not project.settings.get("automatic_inspection"):
            continue
        budget = await session.get(InspectionBudget, (project.gsc_property_id, now.astimezone(PACIFIC).date()))
        remaining = BUDGET - (budget.used if budget else 0)
        if remaining <= 0:
            continue
        latest = await session.scalar(select(CrawlRun).where(CrawlRun.project_id == project.id, CrawlRun.status == "completed",
            func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(), False).is_(False))
                                      .order_by(CrawlRun.created_at.desc()).limit(1))
        landing = (await session.execute(select(GSCPageDaily.page, func.sum(GSCPageDaily.impressions)).where(
            GSCPageDaily.project_id == project.id, GSCPageDaily.search_type == "web",
            GSCPageDaily.date >= now.date() - timedelta(days=31)).group_by(GSCPageDaily.page).order_by(
            func.sum(GSCPageDaily.impressions).desc()).limit(400))).all()
        opportunities = {url: (20 if views >= 100 else 70, "search_console") for url, views in landing if views}
        monitored = await session.scalar(select(CrawlRun.summary).where(CrawlRun.project_id == project.id,
            CrawlRun.status == "completed", CrawlRun.config["sitemap_only"].as_boolean().is_(True))
            .order_by(CrawlRun.created_at.desc()).limit(1))
        if monitored:
            for document in monitored.get("sitemaps", []):
                if not document.get("error"):
                    for entry in document.get("entries", []):
                        opportunities[entry["url"]] = (10, "sitemap")
        changed = set()
        if latest:
            technical = latest.summary.get("indexability", {})
            previous = await session.scalar(select(CrawlRun.summary).where(CrawlRun.project_id == project.id,
                CrawlRun.id != latest.id, CrawlRun.status == "completed",
                func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(), False).is_(False))
                .order_by(CrawlRun.created_at.desc()).limit(1))
            if previous:
                old = previous.get("indexability", {})
                changed = {url for url, state in technical.items() if url in old and old[url] != state}
            rows = (await session.execute(select(CrawlURL.url, CrawlURL.source).where(CrawlURL.run_id == latest.id))).all()
            for url, source in rows:
                priority = 10 if source == "sitemap" else {"Noindex": 30, "Canonicalized": 40}.get(technical.get(url), 60 if url in changed else 90)
                if priority < opportunities.get(url, (100, ""))[0]:
                    opportunities[url] = (priority, source)
        stale = now - timedelta(days=STALE_DAYS)
        ranked = select(Inspection.url, Inspection.category, Inspection.checked_at, func.row_number().over(
            partition_by=Inspection.url, order_by=Inspection.id.desc()).label("rank")
        ).where(Inspection.project_id == project.id).subquery()
        observations = {url: (category, checked) for url, category, checked in (await session.execute(
            select(ranked.c.url, ranked.c.category, ranked.c.checked_at).where(ranked.c.rank == 1))).all()}
        for url, (category, checked) in observations.items():
            if checked <= stale:
                priority, source = opportunities.get(url, (80, "inspection"))
                if category not in {"Indexed", "Unknown"}:
                    priority = min(priority, 50)
                opportunities[url] = (priority, source)
        jobs = dict((await session.execute(select(InspectionJob.url, InspectionJob.status).where(
            InspectionJob.project_id == project.id))).all())
        remaining -= sum(status in {"queued", "running"} for status in jobs.values())
        from app.api.v1.audit import project_config
        crawl_config = project_config(project)
        exceptions = set(await session.scalars(select(InspectionReview.url).where(
            InspectionReview.project_id == project.id, InspectionReview.status == "Accepted exception")))
        selected = []
        for url, (priority, source) in sorted(opportunities.items(), key=lambda item: (item[1][0], item[0])):
            if len(selected) >= remaining:
                break
            prior = observations.get(url)
            recent = prior and (prior[1] > stale and (url not in changed or prior[1] > now - timedelta(days=7)))
            if url in exceptions or recent or jobs.get(url) in {"queued", "running", "cancelled", "failed"}:
                continue
            try:
                normalized = property_url(url, project.gsc_property_id)
                if exclusion(normalized, crawl_config, 0):
                    continue
            except CrawlBlocked:
                continue
            selected.append((url, priority, source))
        await session.commit()
        for offset in range(0, len(selected), 25):
            for url, priority, source in selected[offset:offset+25]:
                await enqueue(session, project, [url], priority, source)
            await session.commit()


async def inspection_worker(stop):
    with process_lock(worker_lock_path().with_suffix(".inspection.lock")) as owned:
        if not owned or not settings.gsc_configured:
            return
        recovered = False
        next_schedule = 0.0
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            heartbeat("inspection")
            try:
                if not recovered:
                    async with async_session_factory() as session:
                        await session.execute(update(InspectionJob).where(InspectionJob.status == "running").values(status="queued"))
                        await session.commit()
                    recovered = True
                if loop.time() >= next_schedule:
                    async with async_session_factory() as session:
                        await schedule_automatic(session, utcnow())
                    next_schedule = loop.time() + 120
                await process_one()
            except Exception as error:
                if isinstance(error, OperationalError) and "database is locked" in str(error.orig).lower():
                    recovered = False
                logger.warning("Inspection queue iteration failed", error=type(error).__name__)
                if loop.time() >= next_schedule:
                    next_schedule = loop.time() + 10
            try:
                await asyncio.wait_for(stop.wait(), timeout=2)
            except TimeoutError:
                pass
