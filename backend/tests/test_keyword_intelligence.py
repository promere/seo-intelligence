from datetime import date
from types import SimpleNamespace

from app.analytics.keywords import classify, group_matches, normalize, validate_regex
from app.repositories.gsc_repo import GSCRepository


def test_turkish_classification_group_overlap_and_regex():
    assert normalize("  IŞIK   İNGİLİZCE ") == "ışık ingilizce"
    assert classify("İngilizce kursu", ["promere"]) == {"brand": "non-branded", "language": "tr"}
    assert classify("promere strategy consulting", ["PROMERE"]) == {"brand": "branded", "language": "en"}
    assert classify("erp", []) == {"brand": "unclassified", "language": "unknown"}
    group = SimpleNamespace(members=["ERP"], rules=[
        {"field":"query", "mode":"regex", "value":"^ingilizce", "exclude":False},
        {"field":"query", "mode":"contains", "value":"ücretsiz", "exclude":True},
    ])
    validate_regex("^ingilizce")
    assert group_matches("İNGİLİZCE kursu", group, {})
    assert group_matches("ERP", group, {})
    assert not group_matches("İngilizce ücretsiz", group, {})
    assert group_matches("ERP", SimpleNamespace(members=["ERP"],rules=[]), {})


async def test_keyword_history_gaps_coverage_and_manual_overrides(client, db_session, sample_project):
    project = sample_project.id
    path = f"/api/v1/projects/{project}/intelligence"
    first, empty, last = (date(2025, 1, day) for day in (1, 2, 4))
    for day, clicks, impressions, position in [(first, 2, 10, 2), (last, 3, 30, 6)]:
        await GSCRepository.insert_partition_rows(
            db_session, project, "keyword", "web", day,
            [{"query":"English course","clicks":clicks,"impressions":impressions,"position":position}],
        )
        await GSCRepository.mark_partition_complete(db_session, project, "keyword", "web", day, 1)
    await GSCRepository.mark_partition_complete(db_session, project, "keyword", "web", empty, 0)
    await GSCRepository.insert_partition_rows(db_session, project, "keyword_page", "web", first,
        [{"query":"English course", "page":"https://example.com/course", "clicks":2, "impressions":10,"position":2}])
    await db_session.commit()
    response = await client.put(path + "/profile", json={"query":"English course","tracked":True,"language":"tr","notes":"Manual"})
    assert response.status_code == 200
    response = await client.get(path + "/keyword", params={"query":"English course","start":str(first),"end":str(last),
                                                          "compare_start":"2024-12-28","compare_end":"2024-12-31"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["language"] == "tr"
    assert data["coverage"]["days"] == 3
    assert data["metrics"] == {"clicks":5,"impressions":40,"ctr":.125,"position":5.0}
    assert [row["position"] for row in data["trend"]] == [2,None,None,6]
    assert data["comparison"]["metrics"] is None
    assert data["pages"][0]["history"][0]["clicks"] == 2


async def test_watchlist_group_and_export_without_observations(client, sample_project):
    path = f"/api/v1/projects/{sample_project.id}/intelligence"
    payload = {"csv":"query,importance,notes,tags\nStrateji,5,Review,critical;erp\n"}
    assert (await client.post(path + "/watchlist/import",json=payload)).json() == {"imported":1}
    await client.post(path + "/watchlist",json={"query":"Strateji"})
    for group in ["Strategy","Enterprise"]:
        assert (await client.put(path+"/groups",json={"name":group,"members":["Strateji"]})).status_code == 200
    params = {"start":"2025-01-01","end":"2025-01-07","tracked":True,"tag":"critical"}
    result = await client.get(path+"/report",params=params)
    assert result.status_code == 200, result.text
    row = result.json()["items"][0]
    assert row["groups"] == ["Enterprise","Strategy"]
    assert row["position"] is None
    assert not row["ever_observed"]
    assert (await client.get(path+"/report/export",params=params)).text.count("Strateji") == 1
    detail = await client.get(path+"/keyword",params={**params,"query":"Strateji"})
    assert detail.json()["profile"]["importance"] == 5
    assert detail.json()["profile"]["notes"] == "Review"
