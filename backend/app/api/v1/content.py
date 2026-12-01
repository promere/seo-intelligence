"""Content dashboard, durable reporting and editable local briefs."""

import csv
from datetime import date, timedelta
import io
import uuid

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.analytics.content import ContentConfig
from app.api.v1.intelligence import Db, project_or_404
from app.api.v1.keywords import _sanitize_csv_cell
from app.api.v1.trends import enqueue, fingerprint
from app.models.analysis import AnalysisJob
from app.models.audit import CrawlRun, CrawlURL
from app.models.content import ContentBrief
from app.models.indexing import Inspection
from app.models.topics import TopicEvent
from app.services.gsc_sync_service import finalized_cutoff

router = APIRouter(prefix="/projects/{project_id}/content", tags=["content intelligence"])


class BriefInput(BaseModel):
    id: uuid.UUID | None = None
    url: str = Field(max_length=4096)
    title: str = Field(min_length=1,max_length=300)
    body: str = Field(min_length=1,max_length=20000)
    evidence: dict = Field(default_factory=dict,max_length=30)


@router.get("/settings")
async def config(project_id: uuid.UUID, db: Db):
    project=await project_or_404(db,project_id)
    return ContentConfig.model_validate(project.settings.get("content_config",{}))


@router.put("/settings")
async def configure(project_id: uuid.UUID, body: ContentConfig, db: Db):
    project=await project_or_404(db,project_id)
    project.settings={**project.settings,"content_config":body.model_dump()}
    await db.commit()
    return body


@router.post("/analyses")
async def schedule(project_id: uuid.UUID, db: Db, crawl_id: uuid.UUID | None=None):
    project=await project_or_404(db,project_id)
    latest=await db.scalar(select(CrawlRun.id).where(CrawlRun.project_id==project_id,CrawlRun.status=="completed",
        func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(),False).is_(False)).order_by(CrawlRun.created_at.desc()).limit(1))
    if crawl_id:
        explicit=await db.get(CrawlRun,crawl_id)
        if not explicit or explicit.project_id!=project_id or explicit.status!="completed" or explicit.config.get("sitemap_only"):
            raise HTTPException(404,"Comparable technical crawl unavailable.")
        latest=crawl_id
    if not latest:
        raise HTTPException(409,"Complete a technical crawl first.")
    end=finalized_cutoff()
    start=end-timedelta(days=27)
    revision=await fingerprint(db,project_id,["page","keyword_page"],start-timedelta(days=28),end)
    revision += [str(await db.scalar(select(func.max(Inspection.id)).where(Inspection.project_id==project_id))),
                 str(await db.scalar(select(func.max(TopicEvent.created_at)).where(TopicEvent.project_id==project_id))),
                 project.settings]
    return await enqueue(db,project_id,"content",{"run_id":str(latest),"start":start,"end":end,
        "config":ContentConfig.model_validate(project.settings.get("content_config",{})).model_dump()},[4,revision])


@router.get("/analyses")
async def runs(project_id: uuid.UUID, db: Db):
    await project_or_404(db,project_id)
    items=(await db.execute(select(AnalysisJob.id,AnalysisJob.status,AnalysisJob.progress,AnalysisJob.created_at)
        .where(AnalysisJob.project_id==project_id,AnalysisJob.kind=="content").order_by(AnalysisJob.created_at.desc()).limit(20))).mappings().all()
    return [dict(item) for item in items]


async def completed(db,project_id,run_id=None):
    query=select(AnalysisJob).where(AnalysisJob.project_id==project_id,AnalysisJob.kind=="content",AnalysisJob.status=="completed")
    if run_id:
        query=query.where(AnalysisJob.id==run_id)
    return await db.scalar(query.order_by(AnalysisJob.created_at.desc()).limit(1))


def filtered(result,q,page_type,language,sort):
    rows=[row for row in result["pages"] if
          q.casefold() in (row["url"]+" "+(row.get("title") or "")).casefold() and
          (not page_type or row["page_type"]==page_type) and
          (not language or row["language"]==language)]
    if sort=="url":
        return sorted(rows,key=lambda row:row["url"])
    if sort in {"words","overlap","inbound","pagerank"}:
        return sorted(rows,key=lambda row:(-(row.get(sort) or 0),row["url"]))
    return sorted(rows,key=lambda row:(-(row["metrics"].get(sort) or 0),row["url"]))


@router.get("/report")
async def report(project_id: uuid.UUID,db:Db,run_id:str="",q:str="",page_type:str="",language:str="",
                 sort:str="impressions",page:int=Query(1,ge=1)):
    await project_or_404(db,project_id)
    job=await completed(db,project_id,run_id)
    if not job:
        return {"status":"No completed content analysis.","items":[],"total":0}
    result=job.result
    rows=filtered(result,q,page_type,language,sort)
    return {key:result.get(key) for key in ("summary","config","start","end","crawl_coverage","duration_ms","page_coverage","query_coverage","similarity_reused")} | {
        "run":job.id,"total":len(rows),"items":rows[(page-1)*40:page*40],
        "types":sorted({row["page_type"] for row in result["pages"]}),
        "languages":sorted({row["language"] for row in result["pages"] if row.get("language")})}


@router.get("/insights")
async def insights(project_id:uuid.UUID,db:Db,run_id:str=""):
    job=await completed(db,project_id,run_id)
    if not job:
        return {"pairs":[],"topics":[],"opportunities":[],"scatter":[]}
    result=job.result
    return {key:result[key][:100] for key in ("pairs","topics","opportunities")} | {
        "scatter":[{"url":row["url"],"words":row["words"],"impressions":row["metrics"].get("impressions"),
                    "position":row["metrics"].get("position"),"queries":row["queries"][:2]} for row in result["pages"][:500]]}


@router.get("/page")
async def page_detail(project_id:uuid.UUID,db:Db,url:str,run_id:str=""):
    job=await completed(db,project_id,run_id)
    if not job:
        raise HTTPException(404,"Content analysis unavailable.")
    result=job.result
    row=next((item for item in result["pages"] if item["url"]==url),None)
    if not row:
        raise HTTPException(404,"This page was outside the content snapshot.")
    crawl=await db.get(CrawlURL,(uuid.UUID(result["run"]),url))
    from app.workers.text_retention import hydrate
    html=(await hydrate(db,crawl.evidence)).get("html") if crawl else None
    return {"page":row,"crawl":result["run"],"content":html,
            "related":[pair for pair in result["pairs"] if url in (pair["a"],pair["b"])][:30],
            "opportunities":[item for item in result["opportunities"] if item["url"]==url]}


@router.get("/export")
async def export(project_id:uuid.UUID,db:Db,q:str="",page_type:str="",language:str="",sort:str="impressions",run_id:str=""):
    job=await completed(db,project_id,run_id)
    stream=io.StringIO(); writer=csv.writer(stream)
    columns=("url","page_type","language","title","main_heading","words","crawl","last_change","clicks","impressions","ctr","position","technical","inbound","pagerank","overlap")
    writer.writerow(columns)
    if job:
        for row in filtered(job.result,q,page_type,language,sort):
            values={**row,**row["metrics"]}
            writer.writerow([_sanitize_csv_cell(values.get(key)) for key in columns])
    return Response("\ufeff"+stream.getvalue(),media_type="text/csv",headers={"Content-Disposition":'attachment; filename="content-inventory.csv"'})


@router.get("/briefs")
async def briefs(project_id:uuid.UUID,db:Db):
    return list(await db.scalars(select(ContentBrief).where(ContentBrief.project_id==project_id)
        .order_by(ContentBrief.updated_at.desc()).limit(100)))


@router.post("/briefs/draft")
async def draft(project_id:uuid.UUID,db:Db,url:str,topic:str=Query("",max_length=300),language:str="en"):
    await project_or_404(db,project_id)
    job=await completed(db,project_id)
    result=job.result if job else {}
    rows=result.get("pages",[])
    page=next((row for row in rows if row["url"]==url),{})
    if not page and not topic:
        raise HTTPException(422,"Enter a proposed topic for a URL outside the report.")
    title=topic or page.get("title") or url
    queries=[item["query"] for item in page.get("queries",[])[:8]]
    tr=language=="tr"
    labels=("Gözlenen sorgular","Mevcut içerik","Araştırılacak başlıklar","İç bağlantılar ve indeksleme") if tr else (
            "Observed queries","Existing content","Suggested editorial outline","Internal links and indexing")
    outline=["Konu ve hedef kitle","Temel gereksinimler","Sık sorulan sorular"] if tr else ["Topic and intended audience","Key considerations","Questions to explore"]
    body="\n\n".join([f"## {labels[0]}\n"+ "\n".join(f"- {query}" for query in queries),
        f"## {labels[1]}\n"+(page.get("excerpt") or ""),
        f"## {labels[2]}\n"+"\n".join(f"- {heading}" for heading in outline),
        f"## {labels[3]}\n"+(page.get("technical") or "")])
    related=[item for item in result.get("pairs",[]) if url in (item["a"],item["b"])][:8]
    return {"url":url,"title":title,"body":body,"evidence":{"queries":queries,"metrics":page.get("metrics"),"topics":page.get("topics"),
            "related":related,"indexing":page.get("inspection"),"technical":page.get("technical")}, "id":None}


@router.put("/briefs")
async def save_brief(project_id:uuid.UUID,body:BriefInput,db:Db):
    await project_or_404(db,project_id)
    values=body.model_dump(exclude={"id"})
    if body.id:
        brief=await db.get(ContentBrief,body.id)
        if not brief or brief.project_id!=project_id:
            raise HTTPException(404,"Brief unavailable.")
        for key,value in values.items():
            setattr(brief,key,value)
    else:
        brief=ContentBrief(project_id=project_id,**values)
        db.add(brief)
    await db.commit()
    return {"id":brief.id}


@router.get("/briefs/{brief_id}/export")
async def export_brief(project_id:uuid.UUID,brief_id:uuid.UUID,db:Db):
    brief=await db.get(ContentBrief,brief_id)
    if not brief or brief.project_id!=project_id:
        raise HTTPException(404,"Brief unavailable.")
    return Response("# "+brief.title+"\n\n"+brief.body,media_type="text/markdown",
                    headers={"Content-Disposition":'attachment; filename="content-brief.md"'})
