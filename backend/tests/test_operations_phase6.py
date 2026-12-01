from datetime import date,datetime,timedelta,timezone
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile
import xml.etree.ElementTree as ET

import pytest

from app.analytics.report_artifacts import html_report, workbook
from app.workers.notifications import AlertPolicy,observe,performance_alerts
from app.workers.operations import due_slot,next_slot


@pytest.fixture
def istanbul_schedule(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "operations_timezone", "Europe/Istanbul")


def fixture_report():
    return {"title":"SEO İstanbul <script>unsafe</script>","created":"2026-12-01","start":"2026-11-01","end":"2026-11-07",
            "prior":"2026-10-25","prior_end":"2026-10-31","limitations":["Some observed days unavailable"],
            "projects":[{"name":"=1+2","property":"sc-domain:example.com","freshness":None,"priorities":[],
            "organic":{"coverage":{"days":5,"requested":7},"metrics":{},
            "comparison":{"coverage":{"days":7,"requested":7}},"context":[{"end":"2026-11-07","metrics":{"clicks":50}}]}}]}


def test_html_is_safe_and_printable_xlsx_preserves_text_as_data():
    report=fixture_report()
    document=html_report(report,True).decode()
    assert "İstanbul" in document and "<script>" not in document and "<details" in document
    assert "<details" not in html_report(report).decode()
    with ZipFile(BytesIO(workbook(report))) as archive:
        for path in archive.namelist():
            ET.fromstring(archive.read(path))
        sheet=archive.read("xl/worksheets/sheet2.xml").decode()
        assert 't="inlineStr"' in sheet and "=1+2" in sheet and "<f>" not in sheet
        assert "Covered days" in sheet


def test_alerts_need_weekly_coverage_and_persistence():
    old=[SimpleNamespace(impressions=200,clicks=20,position=5)]*7
    new=[SimpleNamespace(impressions=100,clicks=5,position=8)]*7
    assert set(performance_alerts(new,old,AlertPolicy()))=={"clicks","impressions","ctr","position"}
    assert performance_alerts(new[:6],old,AlertPolicy())=={}
    assert performance_alerts(new[:1]+old[:6],old,AlertPolicy())=={}


@pytest.mark.asyncio
async def test_alert_acknowledgement_suppresses_duplicates_and_reopens(client,db_session,sample_project):
    clock=datetime(2026,12,1,tzinfo=timezone.utc)
    async def record(value):
        await observe(db_session,sample_project.id,"technical","page","Error observed",{"status":value},clock,AlertPolicy())
        await db_session.commit()
    await record(404)
    base="/api/v1/notifications"
    entry=(await client.get(base)).json()[0]
    assert (await client.put(base+"/"+entry["key"]+"/decision",json={"status":"Acknowledged"})).status_code==200
    await record(404)
    assert (await client.get(base)).json()[0]["status"]=="Acknowledged"
    await record(410)
    assert (await client.get(base)).json()[0]["status"]=="Open"
    assert len((await client.get(base+"/"+entry["key"]+"/history")).json())==3


def test_weekly_scheduler_uses_latest_due_istanbul_slot(istanbul_schedule):
    clock=datetime(2026,12,1,0,0,tzinfo=timezone.utc)
    config={"cadence":"weekly","hour":3,"minute":30,"weekday":0}
    assert due_slot(clock,config).isoformat()=="2026-11-30T03:30:00+03:00"
    assert next_slot(clock,config).isoformat()=="2026-12-07T03:30:00+03:00"


@pytest.mark.asyncio
async def test_database_backup_is_consistent_and_retention_protects_text(client,db_session,sample_project,tmp_path):
    import sqlite3
    from app.models.audit import CrawlRun,CrawlURL
    from app.workers.storage import make_backup,verify
    from app.workers.retention import Retention,apply,preview
    from app.workers.text_retention import hydrate
    source=tmp_path/"origin.db"
    with sqlite3.connect(source) as con:
        con.execute("CREATE TABLE alembic_version(version_num)")
        con.execute("INSERT INTO alembic_version VALUES ('test')")
        for table in ("projects","sync_jobs","gsc_property_daily"):
            con.execute(f"CREATE TABLE {table}(id)")
    snapshot=make_backup(tmp_path/"backup",source)
    from pathlib import Path
    assert verify(Path(snapshot["file"]))["integrity"]=="ok"
    body="Uzun İstanbul verisi ve değişiklik kaydı. "*150
    when=datetime(2026,10,1,tzinfo=timezone.utc)
    crawl=CrawlRun(project_id=sample_project.id,status="completed",config={},summary={})
    db_session.add(crawl)
    await db_session.flush()
    url="https://example.com/"
    page=CrawlURL(run_id=crawl.id,url=url,original=url,source="start",depth=0,state="fetched",fetched_at=when,
                  evidence={"html":{"text":body,"title":"Test"}})
    db_session.add(page)
    await db_session.commit()
    now=datetime(2026,12,1,tzinfo=timezone.utc)
    policy=Retention(extracted_days=30)
    estimate=await preview(db_session,policy,now)
    assert estimate["estimated_bytes"]>0 and "text" in page.evidence["html"]
    await apply(db_session,policy.model_copy(update={"enabled":True}),now)
    await db_session.refresh(page)
    assert "text" not in page.evidence["html"]
    assert (await hydrate(db_session,page.evidence))["html"]["text"]==body
    assert (await client.post("/api/v1/operations/retention/apply")).status_code==409


@pytest.mark.asyncio
async def test_scoped_search_and_saved_views(client,db_session,sample_project):
    from app.models.content import ContentBrief
    db_session.add(ContentBrief(project_id=sample_project.id,url="https://example.com/",title="İstanbul SEO",body="test",evidence={}))
    await db_session.commit()
    result=await client.get("/api/v1/search",params={"q":"SEO","project_id":str(sample_project.id)})
    assert result.status_code==200,result.text
    assert result.json()[0]["label"]=="İstanbul SEO"
    response=await client.put("/api/v1/views",json={"name":"Fixed November","project_id":str(sample_project.id),
                                                       "config":{"preset":"custom","start":"2026-11-01","end":"2026-11-07"}})
    identifier=response.json()["id"]
    assert (await client.delete("/api/v1/views/"+identifier)).status_code==409
    assert (await client.delete("/api/v1/views/"+identifier+"?confirm=true")).status_code==200

@pytest.mark.asyncio
async def test_sitemap_recovery_spawns_one_job_and_retains_next_week(db_session,sample_project,istanbul_schedule):
    from app.models.audit import CrawlRun
    from app.models.operations import LocalTask
    from app.workers.operations import TASKS,tick
    from sqlalchemy import func,select
    sample_project.settings={**sample_project.settings,"sitemap_monitoring":True}
    for key in TASKS:
        db_session.add(LocalTask(key=key,config={"enabled":key=="sitemaps","cadence":"weekly","hour":3,"minute":0,"weekday":0},state={}))
    await db_session.commit()
    clock=datetime(2026,12,1,tzinfo=timezone.utc)
    await tick(db_session,clock)
    await tick(db_session,clock+timedelta(minutes=2))
    jobs=list(await db_session.scalars(select(CrawlRun)))
    task=await db_session.get(LocalTask,"sitemaps")
    assert len(jobs)==1 and jobs[0].config["sitemap_only"]
    import asyncio
    from app.crawler.worker import crawl
    run=jobs[0]
    run.status="running"
    await db_session.commit()
    def request(url,_config,_limit):
        if url.endswith("robots.txt"):
            body=b"User-agent: *\nSitemap: https://example.com/sitemap.xml"
            return 200,{"content-type":"text/plain"},body,1,len(body)
        body=b"<urlset><url><loc>https://example.com/</loc></url></urlset>"
        return 200,{"content-type":"application/xml"},body,1,len(body)
    await crawl(db_session,run,asyncio.Event(),request)
    assert run.status=="completed" and run.summary["sitemaps"][0]["entries"][0]["url"]=="https://example.com/"
    assert task.state["status"]=="Completed"
    assert next_slot(clock,task.config).isoformat()=="2026-12-07T03:00:00+03:00"


def test_pdf_renderer_on_supported_native_installation():
    import os,shutil
    from pathlib import Path
    from app.analytics.report_artifacts import pdf_report
    from app.core.config import PROJECT_ROOT
    if os.name!="nt" or not shutil.which("node.exe") or not (PROJECT_ROOT/"frontend"/"node_modules"/"playwright").exists():
        pytest.skip("Native Edge renderer is unavailable.")
    data=pdf_report(fixture_report())
    assert data.startswith(b"%PDF-") and b"/Type /Page" in data


@pytest.mark.asyncio
async def test_artifact_confirmation_preserves_original_snapshot(client,db_session,sample_project,tmp_path,monkeypatch):
    from app.analytics import report_artifacts
    from app.models.analysis import AnalysisJob
    from app.models.operations import ReportArtifact
    monkeypatch.setattr(report_artifacts,"artifact_directory",lambda:tmp_path)
    job=AnalysisJob(id="weekly",project_id=sample_project.id,kind="executive_report",status="completed",parameters={},result=fixture_report())
    db_session.add(job)
    await db_session.flush()
    artifact="a"*64
    file=report_artifacts.artifact_path(artifact,"printable")
    file.write_text("saved")
    db_session.add(ReportArtifact(id=artifact,job_id=job.id,format="printable",size=5))
    await db_session.commit()
    route="/api/v1/reports/artifacts/"+artifact
    assert (await client.delete(route)).status_code==409 and file.exists()
    assert (await client.delete(route+"?confirm=true")).status_code==200 and not file.exists()
    assert await db_session.get(AnalysisJob,job.id) is not None


@pytest.mark.asyncio
async def test_quota_deferral_is_healthy_and_due_action_is_reminded(client,db_session,sample_project,monkeypatch):
    from app.models.jobs import SyncJob
    from app.models.opportunities import OptimizationAction
    from app.workers.notifications import evaluate_alerts
    from app.models.operations import Notification
    from app.workers import notifications
    from sqlalchemy import select
    now=datetime(2026,12,1,6,tzinfo=timezone.utc)
    monkeypatch.setattr(notifications,"utcnow",lambda:now)
    db_session.add(SyncJob(project_id=sample_project.id,job_type="historical",status="pending",metadata_={"resume_on":"2026-12-01"}))
    db_session.add(OptimizationAction(project_id=sample_project.id,action_date=date(2026,11,20),follow_up_date=date(2026,11,30),
        target_type="page",target="https://example.com/",category="Other",description="Check this",expected_outcome=""))
    await db_session.commit()
    await evaluate_alerts(db_session)
    rows=list(await db_session.scalars(select(Notification)))
    assert any(item.data["title"]=="Follow-up due" for item in rows)
    assert all(item.data["category"]!="job_failure" for item in rows)
