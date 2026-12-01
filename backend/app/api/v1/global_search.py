"""Project-aware lightweight search and reusable view settings."""

import uuid

from fastapi import APIRouter,HTTPException,Query
from pydantic import BaseModel,Field
from sqlalchemy import func,select

from app.api.v1.intelligence import Db,project_or_404
from app.models.analysis import AnalysisJob
from app.models.audit import AuditFinding,CrawlRun,CrawlURL
from app.models.content import ContentBrief
from app.models.gsc import GSCKeywordDaily,GSCPageDaily
from app.models.intelligence import KeywordGroup
from app.models.operations import SavedView
from app.models.opportunities import OptimizationAction,OpportunityAnalysis
from app.models.topics import TopicCluster

router=APIRouter(tags=["search and saved views"])


@router.get("/search")
async def search(db:Db,q:str=Query(min_length=2,max_length=150),project_id:uuid.UUID|None=None):
    results=[]
    def scoped(column,project):
        return [column.icontains(q,autoescape=True),*([project==project_id] if project_id else [])]
    def add(project,kind,target,label,identifier=None):
        results.append({"project":str(project),"module":kind,"target":target,"label":label,"id":str(identifier) if identifier else None})
    for model,column,kind in ((GSCKeywordDaily,GSCKeywordDaily.query,"Keywords"),(GSCPageDaily,GSCPageDaily.page,"Trends"),
                              (KeywordGroup,KeywordGroup.name,"Keyword Groups"),(TopicCluster,TopicCluster.name,"Keyword Clusters")):
        fields=[model.project_id,column] if model is not TopicCluster else [model.project_id,column,model.id]
        for result in (await db.execute(select(*fields).where(*scoped(column,model.project_id)).distinct().limit(10))).all():
            add(result[0],kind,result[1],result[1],result[2] if len(result)>2 else None)
    for project,url,run in (await db.execute(select(CrawlRun.project_id,CrawlURL.url,CrawlRun.id).join(CrawlURL)
                              .where(*scoped(CrawlURL.url,CrawlRun.project_id),CrawlRun.status=="completed")
                              .group_by(CrawlRun.project_id,CrawlURL.url).limit(10))).all():
        add(project,"Site Audit",url,url,run)
    for model,column,kind in ((ContentBrief,ContentBrief.title,"Content Intelligence"),(OptimizationAction,OptimizationAction.description,"Optimization Actions")):
        for row in await db.scalars(select(model).where(*scoped(column,model.project_id)).limit(10)):
            add(row.project_id,kind,row.url if model is ContentBrief else row.target,getattr(row,column.key),row.id)
    for project,url,rule,run in (await db.execute(select(CrawlRun.project_id,AuditFinding.url,AuditFinding.rule,CrawlRun.id)
                    .join(AuditFinding).where(*scoped(AuditFinding.rule,CrawlRun.project_id)).limit(10))).all():
        add(project,"Site Audit",url,rule.replace("_"," "),run)
    for job in await db.scalars(select(AnalysisJob).where(AnalysisJob.kind=="executive_report",
        *scoped(AnalysisJob.parameters["title"].as_string(),AnalysisJob.project_id)).limit(10)):
        add(job.project_id,"Reports",job.id,job.parameters["title"],job.id)
    latest=select(OpportunityAnalysis.project_id,func.max(OpportunityAnalysis.created_at).label("latest")).group_by(
        OpportunityAnalysis.project_id).subquery()
    records=await db.scalars(select(OpportunityAnalysis).join(latest,(OpportunityAnalysis.project_id==latest.c.project_id)&
                                                (OpportunityAnalysis.created_at==latest.c.latest)).limit(15))
    for row in records:
        if project_id and row.project_id!=project_id:
            continue
        for key,target in (("keywords","query"),("pages","page")):
            for finding in [item for item in row.payload.get(key,[]) if q.casefold() in str(item.get(target,"")).casefold()][:5]:
                add(row.project_id,"Opportunities",finding[target],finding[target])
    return results[:80]


class View(BaseModel):
    name:str=Field(min_length=1,max_length=150)
    project_id:uuid.UUID|None=None
    config:dict=Field(max_length=20)


@router.get("/views")
async def views(db:Db):
    return list(await db.scalars(select(SavedView).order_by(SavedView.name).limit(100)))


@router.put("/views")
async def store(db:Db,body:View,view_id:uuid.UUID|None=None):
    if body.project_id:
        await project_or_404(db,body.project_id)
    if view_id:
        row=await db.get(SavedView,view_id)
        if not row:
            raise HTTPException(404,"Saved view unavailable.")
        row.name,row.project_id,row.config=body.name,body.project_id,body.config
    else:
        row=SavedView(**body.model_dump())
        db.add(row)
    await db.commit()
    return row


@router.delete("/views/{view_id}")
async def remove(db:Db,view_id:uuid.UUID,confirm:bool=False):
    if not confirm:
        raise HTTPException(409,"Confirm saved view deletion.")
    row=await db.get(SavedView,view_id)
    if not row:
        raise HTTPException(404,"Saved view unavailable.")
    await db.delete(row)
    await db.commit()
    return {"deleted":True}
