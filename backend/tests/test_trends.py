from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.analytics.trends import TrendConfig, compare, daily_series, decomposition, regression
from app.models.analysis import AnalysisJob
from app.repositories.gsc_repo import GSCRepository

START = date(2025, 1, 1)


def test_rolling_weighting_and_missing_days():
    rows = [
        SimpleNamespace(date=START, clicks=2, impressions=10, position=2),
        SimpleNamespace(date=START + timedelta(days=1), clicks=9, impressions=90, position=6),
    ]
    complete = {row.date for row in rows}
    points = daily_series(rows, START, START + timedelta(days=2), 2, False, complete)
    assert points[1]["rolling"]["ctr"] == .11
    assert points[1]["rolling"]["position"] == 5.6
    assert points[2]["raw"]["clicks"] is None
    assert points[2]["rolling"]["clicks"] is None


def test_regression_and_exact_click_decomposition():
    result = regression([(0, 2), (2, 6), (3, 8)])
    assert result["slope"] == 2
    assert result["r_squared"] == 1
    assert result["persistence"] == 1
    effects = decomposition({"clicks":225,"impressions":15000,"ctr":.015},
                            {"clicks":200,"impressions":10000,"ctr":.02})
    assert effects == pytest.approx({"impressions":87.5,"ctr":-62.5,"net":25})
    assert decomposition({"clicks":0,"impressions":0,"ctr":None},
                         {"clicks":200,"impressions":10000,"ctr":.02}) is None


def test_comparison_rejects_missing_or_small_data_and_fraction_at_zero_baseline():
    cfg=TrendConfig(minimum_impressions=10,minimum_observations=2)
    days={START:{"clicks":0,"impressions":10,"ctr":0,"position":4},
          START+timedelta(days=1):{"clicks":2,"impressions":20,"ctr":.10,"position":3}}
    current=[SimpleNamespace(clicks=v["clicks"],impressions=v["impressions"],position=v["position"]) for v in days.values()]
    before=[SimpleNamespace(clicks=0,impressions=20,position=5) for _ in range(2)]
    result,_=compare(current,before,days,days,True,START-timedelta(days=9),START,cfg)
    assert result["clicks"]["change"]==2
    assert result["clicks"]["relative"] is None
    assert result["position"]["classification"]=="Improving"
    for valid,minimum in [(False,10),(True,100)]:
        result,_=compare(current,before,days,days,valid,None,START,cfg.model_copy(update={"minimum_impressions":minimum}))
        assert not result["clicks"]["reliable"]


async def test_trend_job_coverage_export_and_revisions(client, db_session, sample_project):
    project=sample_project.id
    root=f"/api/v1/projects/{project}/trends"
    body={"level":"keyword","target":"ışık","start":"2025-01-01","end":"2025-01-07"}
    id1=(await client.post(root+"/jobs",json=body)).json()["id"]
    assert (await client.post(root+"/jobs",json=body)).json()["id"]==id1
    await GSCRepository.insert_partition_rows(db_session,project,"keyword","web",START,
       [{"query":"ışık","clicks":5,"impressions":200,"position":4}])
    await GSCRepository.mark_partition_complete(db_session,project,"keyword","web",START,1)
    await db_session.commit()
    id2=(await client.post(root+"/jobs",json=body)).json()["id"]
    assert id1!=id2
    from app.api.v1.trends import run_trends
    from fastapi.encoders import jsonable_encoder
    from sqlalchemy import update
    job=await db_session.get(AnalysisJob,id2)
    result=await run_trends(db_session,project,job.parameters)
    assert result["coverage"]["days"]==1
    assert result["findings"][0]["series"][1]["raw"]["clicks"] is None
    await db_session.execute(update(AnalysisJob).where(AnalysisJob.id==id2).values(result=jsonable_encoder(result),status="completed"))
    await db_session.commit()
    export=await client.get(root+f"/jobs/{id2}/export",params={"q":"ışık"})
    assert export.status_code==200 and "ışık" in export.text
