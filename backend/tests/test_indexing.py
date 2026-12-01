import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.api.v1.indexing import comparison, linking_candidates
from app.core.config import PROJECT_ROOT, absolute_database_url
from app.models.indexing import InspectionBudget, InspectionJob, utcnow
from app.workers import inspection


def test_url_identity_and_database_location(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert absolute_database_url("sqlite+aiosqlite:///data/seo_intelligence.db").endswith(
        (PROJECT_ROOT / "data/seo_intelligence.db").as_posix())
    url = "https://example.com/a/?utm_source=somewhere&b=2&a=1"
    assert inspection.property_url(url, "sc-domain:example.com") == url
    with pytest.raises(ValueError):
        inspection.property_url("https://untrusted.example/", "sc-domain:example.com")


def test_google_request_and_missing_data(monkeypatch):
    service = Mock()
    method = service.urlInspection.return_value.index.return_value.inspect
    method.return_value.execute.return_value = {"inspectionResult": {"indexStatusResult": {"verdict": "PASS"}}}
    monkeypatch.setattr(inspection, "get_gsc_service", lambda _: service)
    response = inspection.inspect_url("https://example.com/", "sc-domain:example.com")
    assert inspection.classify(response) == "Indexed"
    assert method.call_args.kwargs["body"]["siteUrl"] == "sc-domain:example.com"
    assert inspection.classify({}) == "Unknown"
    assert inspection.classify({"indexStatusResult":{"indexingState":"BLOCKED_BY_HTTP_HEADER"}}) == "Excluded by noindex"
    assert comparison({"indexability": "Technically indexable"}, {"stale": True}) == "Outdated Google evidence"


@pytest.mark.asyncio
async def test_atomic_quota_queue_and_inventory(client, db_session, sample_project):
    endpoint = f"/api/v1/projects/{sample_project.id}/indexing"
    url = "https://example.com/"
    assert (await client.post(endpoint + "/queue", json={"urls": [url]})).json()["queued"] == 1
    assert (await client.post(endpoint + "/queue", json={"urls": [url]})).json()["queued"] == 0
    now = utcnow()
    db_session.add(InspectionBudget(property=sample_project.gsc_property_id, day=now.astimezone(inspection.PACIFIC).date(), used=199))
    await db_session.commit()
    assert (await inspection.claim(db_session, now))[1] == url
    job = await db_session.get(InspectionJob, (sample_project.id, url))
    assert job.status == "running"
    assert (await client.post(endpoint + "/queue", json={"urls": [url + "other"]})).json()["queued"] == 1
    assert await inspection.claim(db_session, now) is None
    report = (await client.get(endpoint)).json()
    assert report["known"] == 2 and report["inspected"] == 0 and report["budget"]["used"] == 200
    assert "Google indexing status" in (await client.get(endpoint + "/export")).text


def test_link_recommendation_suppresses_direct_links():
    target, source = "https://example.com/en/target", "https://example.com/en/source"
    pages = {target: {"title":"Digital Transformation Strategy","language":"en","links":[]},
             source: {"title":"Digital Transformation Guide","language":"en","links":[]}}
    assert linking_candidates(pages, {target: 50}, {})[0]["source"] == source
    pages[source]["links"] = [{"url": target}]
    assert linking_candidates(pages, {target: 50}, {}) == []

def test_heartbeat_stall(tmp_path):
    from app.workers.heartbeat import heartbeat_state
    path = tmp_path / "worker.heartbeat"
    assert heartbeat_state(path)["status"] == "Unknown"
    path.touch()
    before = path.stat().st_mtime
    assert heartbeat_state(path, before + 10)["status"] == "Running"
    assert heartbeat_state(path, before + 151)["status"] == "Stalled"


@pytest.mark.asyncio
async def test_sitemap_history_only_compares_complete_documents(client, db_session, sample_project):
    from app.models.audit import CrawlRun
    root = "https://example.com/"
    doc = {"url":root+"sitemap.xml","kind":"urlset","status":200}
    for path in ("old","new"):
        db_session.add(CrawlRun(project_id=sample_project.id,status="completed",config={},
                               summary={"sitemaps":[{**doc,"entries":[{"url":root+path,"lastmod":None}]}]}))
        await db_session.commit()
    rows = (await client.get(f"/api/v1/projects/{sample_project.id}/indexing/sitemaps")).json()
    assert rows[0]["comparable"]
    assert rows[0]["added"] == [root+"new"] and rows[0]["removed"] == [root+"old"]

@pytest.mark.asyncio
async def test_indexing_transition_and_canonical_conflict(client, db_session, sample_project):
    from app.models.indexing import Inspection
    url = "https://example.com/"
    endpoint = f"/api/v1/projects/{sample_project.id}/indexing"
    for verdict, canonical in (("PASS",url),("NEUTRAL",url+"other")):
        response = {"indexStatusResult":{"verdict":verdict,"userCanonical":url,"googleCanonical":canonical}}
        db_session.add(Inspection(project_id=sample_project.id,url=url,response=response,category=inspection.classify(response)))
        await db_session.commit()
    detail = (await client.get(endpoint+"/url",params={"url":url})).json()
    assert len(detail["history"]) == 2
    assert detail["transitions"][0]["changes"]["verdict"] == {"before":"PASS","after":"NEUTRAL"}
    report = (await client.get(endpoint,params={"canonical_only":True})).json()
    assert report["canonical_conflicts"] == 1 and report["total"] == 1

@pytest.mark.asyncio
async def test_interrupted_inspection_recovers_checkpoint(db_session, sample_project, tmp_path, monkeypatch):
    import asyncio
    from sqlalchemy.ext.asyncio import async_sessionmaker

    url = "https://example.com/"
    now = utcnow()
    await inspection.enqueue(db_session, sample_project, [url])
    assert await inspection.claim(db_session, now + inspection.timedelta(seconds=1))
    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    stop = asyncio.Event()

    async def check_recovered():
        async with sessions() as db:
            job = await db.get(InspectionJob, (sample_project.id, url))
            assert job.status == "queued" and job.attempts == 1
        stop.set()

    monkeypatch.setattr(inspection.settings, "gsc_service_account_path", "mock-test-path")
    monkeypatch.setattr(inspection, "worker_lock_path", lambda: tmp_path / "worker.lock")
    monkeypatch.setattr(inspection, "async_session_factory", sessions)
    monkeypatch.setattr(inspection, "process_one", check_recovered)
    await asyncio.wait_for(inspection.inspection_worker(stop), timeout=2)

@pytest.mark.asyncio
async def test_automatic_inspection_schedules_sitemap_before_landing_page(db_session, sample_project):
    from app.models.audit import CrawlRun
    from app.models.gsc import GSCPageDaily

    sample_project.settings = {**sample_project.settings, "automatic_inspection": True}
    root = "https://example.com/"
    db_session.add(CrawlRun(project_id=sample_project.id,status="completed",config={"sitemap_only":True},
        summary={"sitemaps":[{"url":root+"sitemap.xml","entries":[{"url":root+"from-sitemap","lastmod":None}]}]}))
    db_session.add(GSCPageDaily(project_id=sample_project.id,date=utcnow().date(),page=root,search_type="web",clicks=2,impressions=120))
    await db_session.commit()
    await inspection.schedule_automatic(db_session, utcnow())
    assert (await inspection.claim(db_session, utcnow()))[1] == root+"from-sitemap"
