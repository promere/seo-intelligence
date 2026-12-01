"""Generate a small offline demo in the explicitly selected demo profile."""

import os
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func,select
from sqlalchemy.engine import make_url

from app.core.config import PROJECT_ROOT,settings
from app.core.database import async_session_factory
from app.crawler.audit import audit
from app.crawler.extract import extract
from app.crawler.network import CrawlConfig
from app.models import Project
from app.models.audit import AuditFinding,CrawlRun,CrawlURL
from app.models.gsc import GSCKeywordDaily,GSCKeywordPageDaily,GSCPageDaily,GSCPropertyDaily,SyncPartition
from app.models.indexing import Inspection
from app.models.intelligence import KeywordGroup,KeywordProfile
from app.models.operations import OperationsSetting
from app.models.opportunities import OptimizationAction
from app.models.reporting import ReportDefinition
from app.models.topics import TopicCluster
from app.services.gsc_sync_service import finalized_cutoff

ID=UUID("1b8f6338-316c-4b31-9d3c-a195e9134901")
ROOT="https://example.com/"
PAGES=[
    ("","Example Workshop","A fictional studio for practical design workshops.","Creative training for teams."),
    ("courses/","Design Workshops","Design workshops and user research courses for creative teams.","Hands-on design workshops and exercises."),
    ("courses/research/","User Research Course","Learn user research interviews, field notes and synthesis.","Practice qualitative research and customer interviews."),
    ("insights/interviews/","Customer Interview Guide","A guide to planning qualitative customer interviews and summarizing feedback.","Prepare effective customer interview questions."),
]
QUERIES=[("design workshops",1,2),("user research course",2,1),("customer interview questions",3,2),
         ("creative training",0,1),("qualitative research",2,3),("design workshops for teams",1,0)]


async def seed():
    database=Path(make_url(settings.database_url).database).resolve()
    if os.environ.get("SEO_DEMO")!="1" or database!=(PROJECT_ROOT/"data"/"demo.db").resolve() or settings.gsc_configured:
        raise RuntimeError("Demo seeding is restricted to the isolated demo database.")
    now=datetime.now(timezone.utc)
    end=finalized_cutoff()
    cfg=CrawlConfig(start_urls=[ROOT],allowed_hosts=["example.com"],max_urls=30)
    async with async_session_factory() as db:
        marker=await db.get(OperationsSetting,"synthetic_demo")
        project=await db.get(Project,ID)
        if not marker:
            if await db.scalar(select(func.count()).select_from(Project)):
                raise RuntimeError("The demo database contains other projects.")
            db.add(OperationsSetting(key="synthetic_demo",value={"generated":True}))
            project=Project(id=ID,name="Example Workshop · SYNTHETIC DEMO",primary_domain="example.com",
                gsc_property_id="sc-domain:example.com",gsc_property_type="domain",platform="custom",timezone="UTC",status="active",
                settings={"automatic_inspection":False,"sitemap_monitoring":False,"brand_terms":["example workshop"],
                          "opportunity_config":{"minimum_impressions":10}})
            db.add(project)
            await db.flush()
            for day_index in range(100):
                day=end-timedelta(days=99-day_index)
                clicks,impressions,weighted=0,0,0
                page_totals=[[0,0,0] for _ in PAGES]
                for index,(query,main,other) in enumerate(QUERIES):
                    views=24+8*index+(day_index%7)*3+(day_index//14)*(index%3)
                    selected=main if (day_index+index)%5 else other
                    hits=(views*(2+index+day_index//25))//100
                    position=4.1+index*2-(day_index//30)*.35
                    amounts={"project_id":ID,"date":day,"search_type":"web","clicks":hits,"impressions":views,
                             "ctr":hits/views,"position":position}
                    db.add(GSCKeywordDaily(query=query,**amounts))
                    db.add(GSCKeywordPageDaily(query=query,page=ROOT+PAGES[selected][0],**amounts))
                    clicks+=hits
                    impressions+=views
                    weighted+=position*views
                    per_page=page_totals[selected]
                    per_page[0]+=hits
                    per_page[1]+=views
                    per_page[2]+=position*views
                db.add(GSCPropertyDaily(project_id=ID,date=day,search_type="web",aggregation_type="byProperty",
                    clicks=clicks,impressions=impressions,ctr=clicks/impressions,position=weighted/impressions))
                for item,(hits,views,weight) in zip(PAGES,page_totals):
                    if views:
                        db.add(GSCPageDaily(project_id=ID,date=day,page=ROOT+item[0],search_type="web",
                            clicks=hits,impressions=views,ctr=hits/views,position=weight/views))
                for dataset in ("property","keyword","keyword_page","page"):
                    db.add(SyncPartition(project_id=ID,date=day,dataset_type=dataset,search_type="web",
                        fetched_at=now,status="complete",completeness="complete",aggregation_type="byPage" if "page" in dataset else "byProperty",
                        row_count=1 if dataset=="property" else sum(bool(x[1]) for x in page_totals) if dataset=="page" else len(QUERIES)))
            db.add(KeywordGroup(project_id=ID,name="Research courses",rules=[],members=["user research course","qualitative research"]))
            db.add(KeywordProfile(project_id=ID,query="user research course",tracked=True,importance=5))
            db.add(TopicCluster(project_id=ID,name="Customer research",description="Synthetic topic group",
                preferred_page=ROOT+"courses/research/",automatic=["user research course","customer interview questions","qualitative research"]))
            db.add(OptimizationAction(project_id=ID,action_date=end-timedelta(days=30),target_type="page",target=ROOT+"courses/research/",
                category="Improve page title",description="Synthetic example of a manually recorded action.",expected_outcome="Demonstrate evaluation workflow",
                follow_up_date=end+timedelta(days=7)))
            run=CrawlRun(project_id=ID,status="completed",config=cfg.model_dump(),summary={},started_at=now,ended_at=now)
            db.add(run)
            await db.flush()
            evidence=[]
            for index,(path,title,heading,body) in enumerate(PAGES):
                url=ROOT+path
                anchor=ROOT+PAGES[(index+1)%len(PAGES)][0]
                source=f'<html lang="en"><head><title>{title}</title><link rel="canonical" href="{url}"></head><main><h1>{heading}</h1><p>{body}</p><p>All observations are fictional examples for a local demonstration.</p><a href="{anchor}">Related topic</a><a href="/missing/">Example broken reference</a></main></html>'
                html=extract(source.encode(),url,{"content-type":"text/html"})
                evidence.append({"url":url,"depth":0 if not path else 1,"source":"start","state":"fetched",
                                 "evidence":{"status":200,"final":url,"html":html,"redirects":[],"sources":["start"]}})
                db.add(Inspection(project_id=ID,url=url,checked_at=now,category="Indexed" if index!=3 else "Excluded by noindex",
                    response={"indexStatusResult":{"coverageState":"Synthetic example","verdict":"PASS" if index!=3 else "NEUTRAL","googleCanonical":url}}))
            evidence.append({"url":ROOT+"missing/","depth":2,"source":"link","state":"fetched","evidence":{"status":404,"final":ROOT+"missing/","redirects":[]}})
            for row in evidence:
                db.add(CrawlURL(run_id=run.id,original=row["url"],fetched_at=now,**row))
            findings,indexability,graph,measure=audit(evidence,cfg,[ROOT])
            for finding in findings:
                db.add(AuditFinding(run_id=run.id,**finding))
            run.summary={"reason":"Synthetic offline fixture","counts":{"fetched":5},"statuses":{"200":4,"404":1},
                         "indexability":indexability,"graph":graph,"severity":{"Warning":1},"active_seconds":0,**measure}
            definition=ReportDefinition(project_id=ID,name="Synthetic demonstration report",config={
                "name":"Synthetic demonstration report","project_id":str(ID),"kind":"technical","automatic":False})
            db.add(definition)
            await db.commit()
        else:
            definition=await db.scalar(select(ReportDefinition).where(ReportDefinition.project_id==ID))
        from app.api.v1.content import schedule as content
        from app.api.v1.opportunities import save_analysis
        from app.api.v1.reports import enqueue_definition
        from app.api.v1.trends import TrendRequest,schedule as trend
        from app.api.v1.cannibalization import Request,schedule as cannibalization
        start=end-timedelta(days=27)
        await content(ID,db)
        await save_analysis(ID,db,start,end,None)
        await trend(ID,TrendRequest(level="page",target=ROOT+"courses/research/",start=start,end=end),db)
        await cannibalization(ID,Request(start=start,end=end),db)
        if definition:
            await enqueue_definition(db,definition)
