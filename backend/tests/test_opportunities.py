from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.analytics.opportunities import OpportunityConfig, PeerBenchmarks, calculate_opportunities, position_bucket
from app.models.opportunities import OpportunityAnalysis
from app.repositories.gsc_repo import GSCRepository

START = date(2025, 2, 1)


def row(query, day, impressions=100, clicks=10, position=8, page=None):
    return SimpleNamespace(query=query, date=START + timedelta(days=day), impressions=impressions,
                           clicks=clicks, position=position, page=page)


def covered(days=14):
    return {"days": days, "requested": days, "complete": True, "exposure_limited_days": 0}


def config(**settings):
    return OpportunityConfig(benchmark_days=14, minimum_benchmark_days=7, benchmark_impressions=100,
                             benchmark_observations=3, benchmark_queries=3, **settings)


@pytest.mark.parametrize(("value", "expected"), [(1.49, "1"), (1.5, "2"), (3.49, "3"), (3.5, "4–5"),
                                                   (5.5, "6–10"), (50.5, "51+"), (None, None)])
def test_fractional_positions(value, expected):
    assert position_bucket(value) == expected


def test_ctr_is_impression_weighted_excludes_candidate_and_limits_concentration():
    history = [row("target", -1, 500, 500), row("one", -1, 100, 10),
               row("two", -1, 95, 20), row("three", -1, 105, 30), row("four", -2, 100, 40)]
    brands = {"one": "non-branded", "two": "non-branded", "three": "unclassified"}
    samples = PeerBenchmarks(history, brands, covered(), config())
    assert not samples.sample("6–10", "all")["reliable"]
    candidate = samples.candidate(8, "non-branded", "target")
    assert candidate["impressions"] == 400
    assert candidate["ctr"] == pytest.approx(100 / 400)
    assert candidate["queries"] == 4
    assert candidate["excluded_observations"] == 1
    assert candidate["segment"] == "all"
    assert candidate["fallback"]
    assert samples.sample("6–10", "non-branded")["queries"] == 2


def test_low_traffic_or_incomplete_benchmark_withholds_estimates():
    samples = PeerBenchmarks([row("one", -1, 1500, 200)], {}, covered(), config())
    assert samples.sample("6–10", "all")["ctr"] is None
    samples = PeerBenchmarks([row(str(i), -1) for i in range(10)], {},
                             {**covered(), "exposure_limited_days": 1}, config())
    assert not samples.sample("6–10", "all")["reliable"]


def test_rankings_workflow_inputs_and_page_estimates_are_separate():
    settings = config(minimum_impressions=40, minimum_observations=2, zero_click_impressions=60,
                      minimum_impression_change=30)
    profiles = {"target": SimpleNamespace(brand=None, language=None, tracked=True, importance=5)}
    history = [row(str(i), -1, 100, 20) for i in range(5)]
    now = [row("target", 0, 80, 0), row("target", 3, 80, 0),
           row("declined", 0, 25, 1), row("declined", 3, 25, 1)]
    previous = [row("target", -4, 40, 1), row("target", -1, 40, 1),
                row("declined", -4, 90, 5), row("declined", -1, 90, 5)]
    page_facts = [row("target", 0, 30, 0, page="https://example.test/one"),
                  row("other", 0, 70, 10, page="https://example.test/one")]
    page_history = [row(str(i), -1, 100, 10, page="https://example.test/other") for i in range(5)]
    report = calculate_opportunities(
        period=(START, START + timedelta(days=3)), previous_period=(START - timedelta(days=4), START - timedelta(days=1)),
        training=(START - timedelta(days=14), START - timedelta(days=1)),
        coverage={key: covered() for key in ("evaluation","comparison","benchmark","pages","page_benchmark")},
        rows=now, previous=previous, history=history, page_rows=page_facts, page_history=page_history,
        profiles=profiles, groups=[], brand_terms=[], config=settings,
    )
    by_query = {item["query"]: item for item in report["keywords"]}
    target = by_query["target"]
    assert set(target["categories"]) == {"low_ctr","first_page","top_three","zero_click","growing","strategic"}
    assert "declining" in by_query["declined"]["categories"]
    assert target["additional_clicks"] == pytest.approx(32)
    assert sum(target["score_components"].values()) == pytest.approx(target["score"], abs=.01)
    assert 0 <= target["score"] <= 100
    page = report["pages"][0]
    assert page["impressions"] == 100
    assert page["clicks"] == 10
    assert page["additional_clicks"] == pytest.approx(3)
    assert page["ctr_lift"] == pytest.approx(.03)


async def test_report_prior_window_and_idempotent_history(client, db_session, sample_project):
    project = sample_project.id
    path = f"/api/v1/projects/{project}/opportunities"
    params = {"start":str(START),"end":str(START+timedelta(days=1))}
    assert (await client.put(path+"/config",json=config(minimum_impressions=1,minimum_observations=2).model_dump())).status_code == 200
    for offset in range(-14, 2):
        day = START+timedelta(days=offset)
        queries = ["target"] if offset >= 0 else [f"peer {i}" for i in range(4)]
        await GSCRepository.insert_partition_rows(db_session, project, "keyword", "web", day,
            [{"query":q,"clicks":95 if offset>=0 else 20,"impressions":100,"position":8} for q in queries])
        await GSCRepository.mark_partition_complete(db_session, project, "keyword", "web", day, len(queries))
    await db_session.commit()
    report = await client.get(path,params=params)
    assert report.status_code == 200, report.text
    payload = report.json()
    assert payload["benchmark_period"][-1] == str(START-timedelta(days=1))
    assert payload["keywords"][0]["benchmark"]["ctr"] == pytest.approx(.2)
    first = await client.post(path+"/history",params=params)
    second = await client.post(path+"/history",params=params)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert len((await db_session.scalars(select(OpportunityAnalysis))).all()) == 1
    history = (await client.get(path+"/history")).json()
    assert history[0]["period"] == list(params.values())
    assert (await client.get(path+"/history/"+history[0]["id"])).json() == payload


async def test_review_and_manual_action_preserve_follow_up(client, sample_project):
    path = f"/api/v1/projects/{sample_project.id}/opportunities"
    target = {"target_type":"page","target":"https://example.test/one"}
    assert (await client.put(path+"/reviews",json={**target,"status":"planned","notes":"Review intent"})).status_code == 200
    assert (await client.get(path+"/reviews")).json()[0]["status"] == "planned"
    action = {**target,"action_date":"2025-02-01","category":"Review search intent",
              "description":"Review the observed result","expected_outcome":"More relevant snippet","follow_up_date":"2025-02-15"}
    assert (await client.post(path+"/actions",json=action)).status_code == 200
    assert (await client.get(path+"/actions")).json()[0]["follow_up_date"] == "2025-02-15"
    action["follow_up_date"] = "2025-01-01"
    assert (await client.post(path+"/actions",json=action)).status_code == 422


async def test_new_partition_advances_report_revision(client, db_session, sample_project):
    project = sample_project.id
    url = f"/api/v1/projects/{project}/opportunities/revision?start=2025-02-01&end=2025-02-03"
    before = (await client.get(url)).json()["revision"]
    await GSCRepository.mark_partition_complete(db_session, project, "keyword", "web", START, 0)
    await db_session.commit()
    after = (await client.get(url)).json()["revision"]
    assert before != after
