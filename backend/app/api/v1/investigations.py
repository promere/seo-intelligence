"""Consolidated project investigation queue with source-specific priorities."""

from datetime import timedelta
from hashlib import sha256
from typing import Literal
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert

from app.api.v1.content import completed
from app.api.v1.indexing import linking_report, overview
from app.api.v1.intelligence import Db, project_or_404
from app.api.v1.trends import enqueue
from app.models.analysis import AnalysisJob
from app.models.audit import AuditFinding, CrawlRun
from app.models.content import InvestigationReview, WebsiteChange, now
from app.models.indexing import Inspection
from app.models.opportunities import OpportunityAnalysis

router=APIRouter(prefix="/projects/{project_id}/investigations",tags=["investigation queue"])


class Decision(BaseModel):
    status:Literal["Open","Investigating","Planned","Accepted exception","Resolved"]
    notes:str=Field("",max_length=5000)


def compose(records):
    result={}
    seen={}
    for record in records:
        target=record["target"]
        family=record["family"]
        origin=record["source"]
        identity=(target,family)
        if identity in seen:
            row=result[seen[identity]]
            if origin not in row["sources"]:
                row["sources"].append(origin)
            if len(row["findings"])<10:
                row["findings"].append(record)
            continue
        key=sha256(f"{target}\0{family}".encode()).hexdigest()
        seen[identity]=key
        result[key]={"id":key,"target":target,"family":family,"sources":[origin],"findings":[record]}
    return list(result.values())[:350]


@router.post("/refresh")
async def refresh(project_id:uuid.UUID,db:Db):
    await project_or_404(db,project_id)
    job=await completed(db,project_id)
    version=[job.id if job else None,
             str(await db.scalar(select(func.max(CrawlRun.ended_at)).where(CrawlRun.project_id==project_id))),
             await db.scalar(select(func.max(Inspection.id)).where(Inspection.project_id==project_id)),
             str(await db.scalar(select(func.max(WebsiteChange.observed_at)).where(WebsiteChange.project_id==project_id))),
             str(await db.scalar(select(func.max(OpportunityAnalysis.created_at)).where(OpportunityAnalysis.project_id==project_id))),
             str(await db.scalar(select(func.max(AnalysisJob.created_at)).where(AnalysisJob.project_id==project_id,AnalysisJob.kind=="cannibalization")))]
    return await enqueue(db,project_id,"investigations",{},[1,version])


@router.get("")
async def investigations(project_id:uuid.UUID,db:Db):
    await project_or_404(db,project_id)
    job=await db.scalar(select(AnalysisJob).where(AnalysisJob.project_id==project_id,
        AnalysisJob.kind=="investigations",AnalysisJob.status=="completed").order_by(AnalysisJob.created_at.desc()).limit(1))
    reviews={item.key:item for item in await db.scalars(select(InvestigationReview)
                                                      .where(InvestigationReview.project_id==project_id))}
    items=[] if not job else job.result["items"]
    return {"items":[{**item,"status":reviews[item["id"]].status if item["id"] in reviews else "Open",
                     "notes":reviews[item["id"]].notes if item["id"] in reviews else ""} for item in items],
            "snapshot":job.created_at if job else None}


@router.put("/{key}")
async def review(project_id:uuid.UUID,key:str,body:Decision,db:Db):
    await project_or_404(db,project_id)
    if (len(key)!=64 or any(char not in "0123456789abcdef" for char in key)):
        from fastapi import HTTPException
        raise HTTPException(422,"Invalid investigation identifier.")
    values={**body.model_dump(),"changed_at":now()}
    statement=insert(InvestigationReview).values(project_id=project_id,key=key,**values)
    await db.execute(statement.on_conflict_do_update(index_elements=["project_id","key"],set_=values))
    await db.commit()
    return body


async def collect(db,project_id):
    records=[]
    def add(source,target,family,reason,quality,priority=None,evidence=None):
        records.append({"source":source,"target":target,"family":family,"reason":reason,
                        "quality":quality,"priority":priority,"evidence":evidence})
    latest=await db.scalar(select(CrawlRun).where(CrawlRun.project_id==project_id,CrawlRun.status=="completed",
        func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(),False).is_(False)).order_by(CrawlRun.created_at.desc()).limit(1))
    if latest:
        for finding in await db.scalars(select(AuditFinding).where(AuditFinding.run_id==latest.id,
                       AuditFinding.severity.in_(("Critical","Warning"))).order_by(AuditFinding.url).limit(100)):
            family="Canonical" if "canonical" in finding.rule else finding.category
            add("Site Audit",finding.url,family,finding.evidence.get("recommendation") or finding.rule,
                "Observed crawl evidence",finding.severity,{"run":str(latest.id),"issue":finding.issue_id})
    index=await overview(project_id,db,q="",page=1)
    for item in index["priorities"]:
        add("Indexing",item["url"],"Canonical" if "canonical" in item["reason"] else "Indexing",
            item["reason"],"Dated Google and crawl evidence",evidence=item)
    reports=await completed(db,project_id)
    if reports:
        for item in reports.result["opportunities"][:75]:
            add("Content Intelligence",item["url"],item["kind"],item["reason"],"Local text and disclosed search evidence",
                item["score"],{"query":item["query"],"analysis":reports.id})
    opportunity=await db.scalar(select(OpportunityAnalysis).where(OpportunityAnalysis.project_id==project_id)
        .order_by(OpportunityAnalysis.created_at.desc()).limit(1))
    if opportunity:
        for item in opportunity.payload.get("pages",[])[:30]:
            add("Opportunities",item["page"],"Search performance",item["investigation"],"Observed Search Console metrics",
                item["score"],{"hypothetical_clicks":item["additional_clicks"]})
    cannibalization=await db.scalar(select(AnalysisJob).where(AnalysisJob.project_id==project_id,AnalysisJob.status=="completed",
        AnalysisJob.kind=="cannibalization").order_by(AnalysisJob.created_at.desc()).limit(1))
    if cannibalization and cannibalization.result:
        for item in cannibalization.result["findings"][:30]:
            if item.get("competing_pages",0)>=2:
                add("Cannibalization",item["query"],"Preferred landing page",item["investigation"],
                    "Disclosed query and landing-page observations",item.get("score"),{"preferred":item.get("preferred")})
    for change in await db.scalars(select(WebsiteChange).where(WebsiteChange.project_id==project_id,
        WebsiteChange.severity=="Warning",WebsiteChange.observed_at>=now()-timedelta(days=90),
        WebsiteChange.status.not_in(("Accepted exception","Resolved"))).order_by(WebsiteChange.observed_at.desc()).limit(50)):
        add("Change History",change.url,"Canonical" if "canonical" in change.evidence["label"].lower() else change.category,
            change.evidence["label"],"Comparable snapshots",change.severity,{"change":change.id})
    links=await linking_report(project_id,db)
    for suggestion in links["suggestions"][:35]:
        add("Internal links",suggestion["target"],"Internal links",suggestion["reason"],"Local link graph and relevant terms",
            suggestion["relevance"],{"source_url":suggestion["source"],"anchor":suggestion["anchor"]})
    return {"items":compose(records)}
