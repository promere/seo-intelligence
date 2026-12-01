import asyncio
import gzip
import socket
import uuid

import pytest

from app.crawler.extract import robots_allowed, robots_rules, sitemap
from app.crawler.network import CrawlBlocked, CrawlConfig, normalize, public_addresses
from app.crawler.worker import Fetcher, crawl
from app.models.audit import CrawlRun
from app.workers.process_lock import process_lock


def test_url_normalization_and_dns_rebinding_protection():
    assert normalize("HTTPS://EXAMPLE.com:443/a%2fb/?b=2&utm_source=x&a=1#top") == (
        "https://example.com/a%2Fb/?b=2&a=1"
    )
    for url in ("file:///secret", "http://u:p@example.com", "http://example.com:8080/", "http://127.0.0.1/"):
        with pytest.raises(CrawlBlocked):
            normalize(url)
    def resolver(*_args, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
                for ip in ("8.8.8.8", "127.0.0.1")]
    with pytest.raises(CrawlBlocked):
        public_addresses("example.com", 443, resolver)


def test_robots_sitemaps_and_worker_exclusion(tmp_path):
    rules, docs = robots_rules("User-agent: *\nDisallow: /private\nAllow: /private/public\nSitemap: https://example.com/map.xml", "PromereSEO")
    assert not robots_allowed("/private/file", rules)
    assert robots_allowed("/private/public", rules)
    assert docs == ["https://example.com/map.xml"]
    xml = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/</loc></url></urlset>'
    assert "https://example.com/" in str(sitemap(gzip.compress(xml)))
    with pytest.raises((CrawlBlocked, ValueError)):
        sitemap(b'<!DOCTYPE urlset [<!ENTITY a "unsafe">]><urlset/>')
    with process_lock(tmp_path / "worker.lock") as first:
        with process_lock(tmp_path / "worker.lock") as second:
            assert first and not second
    with process_lock(tmp_path / "worker.lock") as recovered:
        assert recovered


@pytest.mark.asyncio
async def test_external_redirect_is_never_requested(monkeypatch):
    requested = []
    def transport(url, _config, _limit):
        requested.append(url)
        return 302, {"location": "https://elsewhere.example.net/"}, b"", 1, 0
    fetcher = Fetcher(CrawlConfig(allowed_hosts=["example.com"], obey_robots=False), transport)
    result, _ = await fetcher.fetch("https://example.com/")
    assert result["outcome"] == "excluded"
    assert requested == ["https://example.com/"]


@pytest.mark.asyncio
async def test_persistent_crawl_reports_reviews_and_exports(client, db_session, sample_project, monkeypatch):
    async def without_wait(self, url, limit):
        return self.request(url, self.config, limit)
    monkeypatch.setattr(Fetcher, "hop", without_wait)
    root = f"/api/v1/projects/{sample_project.id}/audit"
    config = (await client.get(root + "/config")).json()
    config.update(sitemaps=False, max_urls=8, requests_per_second=2, retries=0)
    created = await client.post(root + "/runs", json=config)
    assert created.status_code == 200, created.text
    run_id = created.json()["id"]
    assert (await client.post(root + "/runs", json=config)).status_code == 409
    await db_session.rollback()
    base = root + "/runs/" + run_id
    assert (await client.post(base + "/pause")).json()["status"] == "paused"
    assert (await client.post(base + "/resume")).json()["status"] == "queued"
    run = await db_session.get(CrawlRun, uuid.UUID(run_id))
    run.status = "running"
    await db_session.commit()
    def transport(url, _config, _limit):
        if url.endswith("/robots.txt"):
            return 200, {}, b"User-agent: *\nDisallow: /private", 1, 0
        if url.endswith("/redirect"):
            return 301, {"location": "/article"}, b"", 1, 0
        if url.endswith("/missing"):
            return 404, {}, b"", 1, 0
        body = (b'<html lang="tr"><head><title>Example</title></head><body><h1>Overview</h1>'
                b'<main><a href="/article">Article</a><a href="/redirect">Old Article</a>'
                b'<a href="/missing">Missing</a><a href="/private">Private</a></main></body></html>'
                if url.endswith("com/") else b'<html lang="tr"><title>Article</title><h1>Article</h1></html>')
        return 200, {"content-type": "text/html"}, body, 1, len(body)
    await crawl(db_session, run, asyncio.Event(), transport)
    progress = (await client.get(base)).json()
    assert progress["status"] == "completed"
    assert progress["counts"]["robots"] == 1
    assert progress["statuses"]["404"] == 1
    graph = (await client.get(base + "/graph")).json()
    assert graph["edges"] and sum(node["pagerank"] for node in graph["nodes"]) == pytest.approx(1, abs=0.002)
    pages = (await client.get(base + "/pages", params={"kind": "redirect"})).json()
    assert pages["total"] == 1
    detail = (await client.get(base + "/page", params={"url": "https://example.com/article"})).json()
    assert detail["evidence"]["html"]["language"] == "tr"
    assert detail["incoming"]
    issues = (await client.get(base + "/issues")).json()
    finding = issues["items"][0]
    review = await client.put(root + "/reviews/" + finding["issue_id"], json={"status": "Reviewing", "notes": "=local note"})
    assert review.status_code == 200
    for report, header in [("pages", "Indexability"), ("issues", "Recommended action"), ("links", "Destination")]:
        response = await client.get(base + "/export/" + report)
        assert response.status_code == 200 and header in response.text
        if report == "issues":
            assert "\t=local note" in response.text
        if report == "links":
            assert "https://example.com/article" in response.text


def test_html_canonicals_hreflang_and_partial_orphans():
    from app.crawler.audit import audit
    from app.crawler.extract import extract

    root, alternate = "https://example.com/", "https://example.com/en/"
    def page(url, html, source):
        body = extract(html.encode(), url, {"x-robots-tag": "otherbot: noindex"})
        return {"url": url, "source": source, "state": "fetched", "evidence": {"status": 200, "html": body}}
    rows = [
        page(root, '<html lang="tr"><link rel="canonical" href="/"><link rel="alternate" hreflang="en" href="/en/"><h1>Türkçe</h1></html>', "start"),
        page(alternate, '<html lang="en"><link rel="canonical" href="/"><h1>English</h1></html>', "sitemap"),
    ]
    issues, states, graph, _ = audit(rows, CrawlConfig(allowed_hosts=["example.com"]), [root])
    assert states == {root: "Technically indexable", alternate: "Canonicalized"}
    assert {item["rule"] for item in issues} >= {"hreflang_reciprocal", "hreflang_canonical"}
    assert graph[alternate]["potential_orphan"]


@pytest.mark.asyncio
async def test_redirect_loop_retains_hops(monkeypatch):
    async def redirect(_self, url, _limit):
        return 301, {"location": "/again" if url.endswith(".com/") else "/"}, b"", 1, 0
    monkeypatch.setattr(Fetcher, "hop", redirect)
    result, _ = await Fetcher(CrawlConfig(allowed_hosts=["example.com"], obey_robots=False)).fetch("https://example.com/")
    assert result["error"] == "Redirect loop"
    assert len(result["redirects"]) == 2

@pytest.mark.asyncio
async def test_scheduler_rearms_after_sqlite_lock(monkeypatch):
    from sqlite3 import OperationalError as SQLiteError
    from sqlalchemy.exc import OperationalError
    from app.workers.scheduler import SQLiteScheduler

    scheduler = SQLiteScheduler()
    scheduler._eventloop = asyncio.get_running_loop()
    timers = []
    def locked():
        raise OperationalError("UPDATE apscheduler_jobs", {}, SQLiteError("database is locked"))

    monkeypatch.setattr(scheduler, "_start_timer", timers.append)
    monkeypatch.setattr(scheduler, "_process_jobs", locked)
    scheduler.wakeup()
    await asyncio.sleep(0)
    assert timers == [2]

@pytest.mark.asyncio
async def test_worker_recovers_running_crawl_without_discarding_progress(sample_project, db_session, tmp_path, monkeypatch):
    from app.crawler import worker as crawler
    from app.models.audit import CrawlURL
    from sqlalchemy.ext.asyncio import async_sessionmaker

    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)

    url = "https://example.com/"
    run = CrawlRun(
        project_id=sample_project.id, status="running",
        config=CrawlConfig(start_urls=[url], allowed_hosts=["example.com"]).model_dump(),
        summary={"initialized": True, "requests": 2},
    )
    db_session.add(run)
    await db_session.flush()
    run_id = run.id
    db_session.add(CrawlURL(run_id=run_id, url=url, original=url, source="start", depth=0,
                            state="fetched", evidence={"status": 200}))
    await db_session.commit()
    stop = asyncio.Event()

    async def inspect_checkpoint(session, claimed, stop_event):
        assert claimed.id == run_id and claimed.status == "running"
        assert claimed.summary["requests"] == 2
        checkpoint = await session.get(CrawlURL, (run_id, url))
        assert checkpoint.state == "fetched" and checkpoint.evidence["status"] == 200
        claimed.status = "completed"
        await session.commit()
        stop_event.set()

    monkeypatch.setattr(crawler.settings, "database_url", f"sqlite+aiosqlite:///{(tmp_path / 'crawl.db').as_posix()}")
    monkeypatch.setattr(crawler, "async_session_factory", sessions)
    monkeypatch.setattr(crawler, "crawl", inspect_checkpoint)
    await asyncio.wait_for(crawler.worker(stop), timeout=3)
    await db_session.refresh(run)
    assert run.status == "completed"
