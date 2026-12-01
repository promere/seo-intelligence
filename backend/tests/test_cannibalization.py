from datetime import date, timedelta
from types import SimpleNamespace

from app.analytics.cannibalization import CannibalizationConfig, dominant, finding, preferred_for

DAY=date(2025,1,1)

def row(offset, page, impressions, clicks=1, position=8):
    return SimpleNamespace(date=DAY+timedelta(days=offset),page=page,impressions=impressions,clicks=clicks,position=position)


def test_ties_and_normal_multi_page_visibility():
    assert dominant({"one":[row(0,"one",20)],"two":[row(0,"two",20)]},"impressions")== (None,"tie")
    cfg=CannibalizationConfig()
    rows=[row(day,"one",50) for day in range(6)]+[row(day,"two",20) for day in range(6)]
    result=finding("query",rows,DAY,DAY+timedelta(days=5),"day","impressions",cfg,True)
    assert result["status"]=="Normal multi-page visibility"
    assert result["overlap_days"]==6 and result["switches"]==0
    assert result["pages"][0]["impression_share"]==300/420
    assert result["pages"][0]["click_share"]==.5


def test_persistent_switches_and_coverage_guard():
    rows=[row(day,page,70 if (day+index)%2==0 else 20) for day in range(8) for index,page in enumerate(["one","two"])]
    rows[0].impressions += 1
    cfg=CannibalizationConfig()
    result=finding("query",rows,DAY,DAY+timedelta(days=7),"day","impressions",cfg,True,preferred="other",detail=True)
    assert result["status"] in {"Potential cannibalization","Stronger evidence"}
    assert result["switches"]==7 and len(result["timeline"])==8
    assert result["overlap_days"]==8 and result["preferred_conflict"]
    assert abs(sum(result["contributions"].values())-result["score"])<.01
    invalid=finding("query",rows,DAY,DAY+timedelta(days=7),"day","impressions",cfg,False)
    assert invalid["score"] is None and invalid["status"]=="Insufficient evidence"


async def test_preferred_history_review_and_durable_job(client,sample_project):
    root=f"/api/v1/projects/{sample_project.id}/cannibalization"
    data={"scope":"keyword","target":"İtalya","effective_date":"2025-01-01","page":"https://example.com/one"}
    assert (await client.post(root+"/assignments",json=data)).status_code==200
    data.update(effective_date="2025-02-01",page="https://example.com/two")
    assert (await client.post(root+"/assignments",json=data)).status_code==200
    values=(await client.get(root+"/assignments")).json()
    assignments=[SimpleNamespace(**{**value,"effective_date":date.fromisoformat(value["effective_date"]),"created_at":DAY}) for value in values]
    assert preferred_for(assignments,"İtalya",[],DAY)=="https://example.com/one"
    assert (await client.put(root+"/reviews",json={"query":"İtalya","status":"Accepted normal behavior","notes":"Separate intent"})).status_code==200
    assert (await client.get(root+"/reviews")).json()[0]["notes"]=="Separate intent"
    job=(await client.post(root+"/jobs",json={"query":"İtalya","start":"2025-01-01","end":"2025-01-14"})).json()
    assert (await client.get(root+"/jobs/"+job["id"])).json()["status"]=="queued"
