from datetime import date, datetime, timedelta, timezone

import pytest

from app.api.v1.command import snapshot_key, suppressed
from app.api.v1.reports import Definition, build_report, windows


def test_period_boundaries():
    weekly=windows(Definition(name="Weekly"),date(2026,12,1))
    assert weekly==(date(2026,11,23),date(2026,11,29),date(2026,11,16),date(2026,11,22))
    monthly=windows(Definition(name="Monthly",kind="monthly"),date(2026,12,1))
    assert monthly==(date(2026,11,1),date(2026,11,30),date(2026,10,1),date(2026,10,31))


def test_dismissal_reopens_only_for_material_evidence():
    from types import SimpleNamespace
    clock=datetime(2026,11,30,tzinfo=timezone.utc)
    item={"target":"https://example.com/","family":"HTTP","severity":"Warning","detected":"2026-11-28",
          "evidence":{"status":404},"findings":[]}
    key=snapshot_key(item)
    old=SimpleNamespace(status="Dismissed",fingerprint=key,until=None)
    assert suppressed(old,snapshot_key({**item,"detected":"2026-11-30"}),clock)
    assert not suppressed(old,snapshot_key({**item,"evidence":{"status":500}}),clock)
    future=SimpleNamespace(status="Deferred",fingerprint=key,until=clock+timedelta(days=1))
    assert suppressed(future,key,clock)
    assert not suppressed(future,key,clock+timedelta(days=2))


@pytest.mark.asyncio
async def test_command_and_portfolio_report_preserve_property_coverage(client,db_session,sample_project):
    from fastapi.encoders import jsonable_encoder
    from app.models.analysis import AnalysisJob
    from app.models.project import Project

    second=Project(name="Second",primary_domain="second.example.net",gsc_property_id="sc-domain:second.example.net",
                 gsc_property_type="domain",platform="custom",timezone="Europe/Istanbul",status="active",settings={})
    db_session.add(second)
    await db_session.commit()
    command=await client.get("/api/v1/command")
    assert command.status_code==200,command.text
    assert len(command.json())==2
    saved=await client.put("/api/v1/reports/definitions",json={"name":"Portfolio fixture","kind":"technical"})
    assert saved.status_code==200,saved.text
    generated=await client.post("/api/v1/reports/definitions/"+saved.json()["id"]+"/generate")
    assert generated.status_code==200,generated.text
    job=await db_session.get(AnalysisJob,generated.json()["id"])
    job.result=jsonable_encoder(await build_report(db_session,job.parameters))
    job.status="completed"
    await db_session.commit()
    assert len(job.result["projects"])==2 and all(not item["organic"]["metrics"] for item in job.result["projects"])
    markdown=await client.get("/api/v1/reports/jobs/"+job.id+"/export")
    assert "Second" in markdown.text and "Unavailable" in markdown.text
    csv=await client.get("/api/v1/reports/jobs/"+job.id+"/export",params={"format":"csv"})
    assert "sc-domain:second.example.net" in csv.text


@pytest.mark.asyncio
async def test_automatic_report_coalesces_completed_periods(client,db_session,sample_project):
    from app.api.v1.reports import run_scheduled_reports
    from app.models.analysis import AnalysisJob
    from sqlalchemy import select,func
    saved=await client.put("/api/v1/reports/definitions",json={"name":"Weekly","kind":"weekly","automatic":True,
                           "project_id":str(sample_project.id)})
    assert saved.status_code==200
    for _ in range(2):
        await run_scheduled_reports(db_session)
    assert await db_session.scalar(select(func.count()).select_from(AnalysisJob).where(AnalysisJob.kind=="executive_report"))==1
