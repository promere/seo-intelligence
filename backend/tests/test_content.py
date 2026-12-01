import pytest

from app.analytics.content import ContentConfig, normalized, page_type, relevance, similarities
from app.crawler.extract import extract


def test_main_extraction_excludes_visible_boilerplate():
    result=extract(b'''<html lang="en"><head><title>Course</title></head><body><nav>Nav block</nav>
        <main><div class="cookie-banner"><p>Cookie block</p></div><h1>Course evidence</h1>
        <p>Learn about the course here.</p><aside>Interest rates</aside>
        <script type="application/ld+json">{"@type":"Course"}</script>
        </main><footer>Footer block</footer></body></html>''', "https://example.com/",{})
    assert result["intro"]==["Learn about the course here."]
    assert result["schema_types"]==["Course"]
    assert result["extraction"]=="main landmarks"
    assert all(block not in result["text"] for block in ("Nav block","Cookie block","Interest rates","Footer block"))


def test_turkish_similarity_and_relevance_are_explainable():
    assert normalized("ISPARTA İZMİR","tr")=="ısparta izmir"
    a,b,c=[f"https://example.com/{x}" for x in "abc"]
    text="İzmir İngilizce kursu başlangıç yetişkin ders programı örnek çalışma konuşma destek grup çevrim eğitim kayıt"
    pages={a:{"url":a,"language":"tr","text":text,"heading":[{"level":1,"text":"İzmir İngilizce Kursu"}],"title":"İzmir İngilizce Kursu"},
           b:{"language":"tr","text":text+" plan uygulama","title":"İzmir İngilizce Kursu"},
           c:{"language":"en","text":text,"title":"İzmir İngilizce Kursu"}}
    result=similarities(pages,.55)
    assert {result[0]["a"],result[0]["b"]}=={a,b} and all(c not in (item["a"],item["b"]) for item in result)
    details=relevance("İZMİR İNGİLİZCE",pages[a])
    assert details["components"]["h1"]["score"]==1
    assert page_type(a,pages[a],ContentConfig(classified_urls={a:"Manual course"}))=="Manual course"


@pytest.mark.asyncio
async def test_content_job_produces_snapshot_and_csv(client,db_session,sample_project):
    from app.analytics.content_report import run_content
    from app.models.analysis import AnalysisJob
    from app.models.audit import CrawlRun,CrawlURL
    url="https://example.com/"
    run=CrawlRun(project_id=sample_project.id,status="completed",config={},summary={"reason":"Frontier exhausted"})
    db_session.add(run)
    await db_session.flush()
    html=extract(b"<title>Example</title><main><h1>Example</h1><p>Test text and evidence</p></main>",url,{})
    db_session.add(CrawlURL(run_id=run.id,url=url,original=url,source="start",depth=0,state="fetched",evidence={"html":html}))
    await db_session.commit()
    root=f"/api/v1/projects/{sample_project.id}/content"
    response=await client.post(root+"/analyses")
    assert response.status_code==200,response.text
    job=await db_session.get(AnalysisJob,response.json()["id"])
    from fastapi.encoders import jsonable_encoder
    job.result=jsonable_encoder(await run_content(db_session,sample_project.id,job.parameters))
    job.status="completed"
    await db_session.commit()
    report=(await client.get(root+"/report")).json()
    assert report["total"]==1 and report["items"][0]["main_heading"]=="Example"
    assert "Example" in (await client.get(root+"/export")).text
    draft=(await client.post(root+"/briefs/draft",params={"url":url,"language":"tr"})).json()
    assert "Gözlenen sorgular" in draft["body"]
    saved=await client.put(root+"/briefs",json=draft)
    assert saved.status_code==200,saved.text

def test_change_evidence_ignores_missing_and_temporary_failures():
    from app.analytics.website_changes import compare,observed_snapshot,version_diff
    url="https://example.com/"
    def observe(title,body,**fields):
        return observed_snapshot(url,"fetched",{"status":200,"html":{"title":title,"text":body,
                                  "words":len(body.split()),"fingerprint":body,**fields}})
    first=observe("Initial title","word evidence")
    changed=observe("Updated title","a revised and expanded example")
    assert compare(first,None)==[]
    assert observed_snapshot(url,"fetched",{"status":503}) is None
    assert {row["label"] for row in compare(first,changed)}=={"Title changed","Main content replaced"}
    assert compare(first,first)==[]
    diff=version_diff(first,changed)
    assert "-word" in diff["text_diff"] and "+revised" in diff["text_diff"]
    assert version_diff(first,observe("Updated title","new words",extractor=2))["text_diff"] is None


@pytest.mark.asyncio
async def test_change_refresh_is_idempotent_and_preserves_manual_notes(client,db_session,sample_project):
    from app.analytics.website_changes import detect
    from app.models.audit import CrawlRun,CrawlURL
    url="https://example.com/"
    root=f"/api/v1/projects/{sample_project.id}/changes"
    for title in ("First","Second"):
        crawl=CrawlRun(project_id=sample_project.id,status="completed",config={},summary={})
        db_session.add(crawl)
        await db_session.flush()
        db_session.add(CrawlURL(run_id=crawl.id,url=url,original=url,source="start",depth=0,state="fetched",
                                evidence={"status":200,"html":{"title":title}}))
        await db_session.commit()
    for _ in range(2):
        await detect(db_session,sample_project.id,{})
    data=(await client.get(root)).json()
    assert data["total"]==2
    change=next(item for item in data["items"] if item["category"]=="Content")
    review=await client.put(root+"/"+change["id"]+"/review",json={"status":"Acknowledged","notes":"Observed locally"})
    assert review.status_code==200
    await detect(db_session,sample_project.id,{})
    assert (await client.get(root,params={"status":"Acknowledged"})).json()["items"][0]["notes"]=="Observed locally"

@pytest.mark.asyncio
async def test_evaluation_workflow_and_missing_coverage(client,db_session,sample_project):
    from datetime import date
    from fastapi.encoders import jsonable_encoder
    from app.api.v1.evaluation import dates,run_evaluation
    from app.models.analysis import AnalysisJob
    from app.models.opportunities import OptimizationAction

    assert dates(date(2026,6,15),7,2)["compare_start"]==date(2026,6,8)
    action=OptimizationAction(project_id=sample_project.id,action_date=date(2026,6,15),target_type="page",
        target="https://example.com/",category="Improve page title",description="Manual change",expected_outcome="")
    db_session.add(action)
    await db_session.commit()
    root=f"/api/v1/projects/{sample_project.id}/evaluation/{action.id}"
    assert (await client.post(root+"/jobs",json={"days":7})).status_code==409
    saved=await client.put(root,json={"status":"Implemented","implemented":"2026-06-15","delay":2})
    assert saved.status_code==200
    queued=await client.post(root+"/jobs",json={"days":7})
    job=await db_session.get(AnalysisJob,queued.json()["id"])
    result=await run_evaluation(db_session,sample_project.id,job.parameters)
    assert not result["target"]["coverage"]["complete"]
    assert result["target"]["findings"][0]["metrics"]["clicks"]["change"] is None
    job.result=jsonable_encoder(result)
    job.status="completed"
    await db_session.commit()
    conclusion=await client.post(root+"/conclusions",json={"job_id":job.id,"outcome":"Insufficient data"})
    assert conclusion.status_code==200
    assert len((await client.get(root+"/history")).json()["conclusions"])==1

def test_investigation_deduplication_preserves_source_priority():
    from app.api.v1.investigations import compose
    grouped=compose([
        {"target":"https://example.com/","family":"Canonical","source":"Site Audit","priority":"Warning"},
        {"target":"https://example.com/","family":"Canonical","source":"Indexing","priority":None},
        {"target":"https://example.com/","family":"Content expansion","source":"Content Intelligence","priority":68},
    ])
    assert len(grouped)==2 and grouped[0]["sources"]==["Site Audit","Indexing"]
    assert grouped[0]["findings"][0]["priority"]=="Warning"
    assert grouped[1]["findings"][0]["priority"]==68

@pytest.mark.asyncio
async def test_covered_evaluation_decomposes_click_change(db_session,sample_project):
    from datetime import date,datetime,timedelta,timezone
    from app.api.v1.evaluation import run_evaluation
    from app.models.gsc import GSCPageDaily,SyncPartition
    start=date(2026,6,1)
    url="https://example.com/"
    for offset in range(14):
        day=start+timedelta(days=offset)
        db_session.add(GSCPageDaily(project_id=sample_project.id,date=day,page=url,search_type="web",
            clicks=10 if offset<7 else 20,impressions=200 if offset<7 else 300,position=5.0 if offset<7 else 4.0))
        db_session.add(SyncPartition(project_id=sample_project.id,date=day,dataset_type="page",search_type="web",status="complete",
            fetched_at=datetime(2026,6,20,tzinfo=timezone.utc),row_count=1,completeness="complete"))
    await db_session.commit()
    result=await run_evaluation(db_session,sample_project.id,{"level":"page","target":url,"start":"2026-06-08","end":"2026-06-14",
        "compare_start":"2026-06-01","compare_end":"2026-06-07","members":[]})
    finding=result["target"]["findings"][0]
    assert finding["metrics"]["clicks"]["change"]==70
    assert finding["metrics"]["position"]["change"]==-1
    assert finding["effects"]["impressions"]+finding["effects"]["ctr"]==pytest.approx(70)

def test_heading_parser_revision_is_not_a_site_content_change():
    from app.analytics.website_changes import compare,observed_snapshot
    url="https://example.com/"
    before=observed_snapshot(url,"fetched",{"status":200,"html":{"heading":[{"level":2,"text":"Cookie dialogue"}]}})
    after=observed_snapshot(url,"fetched",{"status":200,"html":{"extractor":2,"heading":[]}})
    assert [item["category"] for item in compare(before,after)]==["Extraction"]
