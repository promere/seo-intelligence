"""Cannibalization reports and durable manual decisions."""

import asyncio
import csv
import io
import uuid
from collections import defaultdict
from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, text
from sqlalchemy.dialects.sqlite import insert

from app.analytics.cannibalization import CannibalizationConfig, finding, preferred_for
from app.analytics.keywords import classify, coverage, facts, group_matches
from app.api.v1.intelligence import Db, groups, profiles, project_or_404
from app.api.v1.keywords import _sanitize_csv_cell
from app.api.v1.trends import enqueue, fingerprint, job_control, job_state
from app.models.analysis import AnalysisJob
from app.models.cannibalization import CannibalizationReview, PreferredLandingPage
from app.models.gsc import GSCKeywordPageDaily

router = APIRouter(prefix="/projects/{project_id}/cannibalization", tags=["cannibalization"])
router.add_api_route("/jobs/{job_id}",job_state,methods=["GET"])
router.add_api_route("/jobs/{job_id}/{operation}",job_control,methods=["POST"])


class Request(BaseModel):
    start: date
    end: date
    query: str = Field("",max_length=500)
    granularity: Literal["day","week","month"] = "day"
    mode: Literal["impressions","clicks","position"] = "impressions"

    @model_validator(mode="after")
    def check_dates(self):
        if not 0 <= (self.end-self.start).days <= 182:
            raise ValueError("Choose an ordered range of up to 183 dates.")
        return self


class Assignment(BaseModel):
    scope: Literal["keyword","group"]
    target: str = Field(min_length=1,max_length=500)
    page: str = Field("",max_length=2048)
    effective_date: date
    notes: str = Field("",max_length=5000)

    @field_validator("page")
    @classmethod
    def validate_page(cls,value):
        value=value.strip()
        parsed=urlsplit(value)
        if value and (parsed.scheme not in {"http","https"} or not parsed.hostname or parsed.username or parsed.fragment):
            raise ValueError("Use a complete HTTP(S) landing page URL.")
        return value


class Review(BaseModel):
    query: str = Field(min_length=1,max_length=500)
    status: Literal["New","Under investigation","Accepted normal behavior","Action planned","In progress","Resolved","Dismissed"]
    notes: str = Field("",max_length=5000)
    follow_up: date | None = None


@router.get("/config")
async def config(project_id: uuid.UUID, db: Db):
    project=await project_or_404(db,project_id)
    return CannibalizationConfig.model_validate(project.settings.get("cannibalization_config",{}))


@router.put("/config")
async def save_config(project_id: uuid.UUID, body: CannibalizationConfig, db: Db):
    if not sum(body.weights.model_dump().values()):
        raise HTTPException(422,"Choose positive scoring weights.")
    project=await project_or_404(db,project_id)
    project.settings={**project.settings,"cannibalization_config":body.model_dump()}
    await db.commit()
    return body


@router.get("/assignments")
async def assignments(project_id: uuid.UUID, db: Db):
    rows=await db.scalars(select(PreferredLandingPage).where(PreferredLandingPage.project_id==project_id)
                         .order_by(PreferredLandingPage.effective_date.desc(),PreferredLandingPage.created_at.desc()))
    return [{"id":row.id,**{key:getattr(row,key) for key in Assignment.model_fields}} for row in rows]


@router.post("/assignments")
async def assign(project_id: uuid.UUID, body: Assignment, db: Db):
    await project_or_404(db,project_id)
    if body.scope=="group" and body.target not in {group.name for group in await groups(db,project_id)}:
        raise HTTPException(404,"Keyword group not found.")
    row=PreferredLandingPage(project_id=project_id,**body.model_dump())
    db.add(row)
    await db.flush()
    identifier=row.id
    await db.commit()
    return {"id":identifier}


@router.get("/reviews")
async def reviews(project_id: uuid.UUID, db: Db):
    rows=await db.scalars(select(CannibalizationReview).where(CannibalizationReview.project_id==project_id))
    return [{key:getattr(row,key) for key in Review.model_fields} for row in rows]


@router.put("/reviews")
async def review(project_id: uuid.UUID, body: Review, db: Db):
    await project_or_404(db,project_id)
    table=CannibalizationReview.__table__
    stmt=insert(table).values(project_id=project_id,**body.model_dump())
    await db.execute(stmt.on_conflict_do_update(index_elements=[table.c.project_id,table.c.query],
                    set_={"status":body.status,"notes":body.notes,"follow_up":body.follow_up}))
    await db.commit()
    return body


@router.post("/jobs")
async def schedule(project_id: uuid.UUID, body: Request, db: Db):
    project=await project_or_404(db,project_id)
    assignments_id=await db.scalar(select(PreferredLandingPage.id).where(PreferredLandingPage.project_id==project_id)
                                   .order_by(PreferredLandingPage.created_at.desc()).limit(1))
    group_data=await groups(db,project_id)
    profile_data=await profiles(db,project_id)
    classified={key:(row.brand,row.language) for key,row in profile_data.items() if row.brand or row.language}
    return await enqueue(db,project_id,"cannibalization",body,[
        1, await fingerprint(db,project_id,["keyword_page"],body.start,body.end),project.settings,str(assignments_id),
        [(group.name,group.members,group.rules) for group in group_data], classified,
    ])


async def run_cannibalization(db, project_id, parameters):
    request=Request.model_validate(parameters)
    await db.execute(text("BEGIN"))
    project=await project_or_404(db,project_id)
    available=await coverage(db,project_id,"keyword_page",request.start,request.end)
    rows=await facts(db,GSCKeywordPageDaily,project_id,request.start,request.end,query=request.query or None)
    profile_map=await profiles(db,project_id)
    group_list=await groups(db,project_id)
    preferred=list(await db.scalars(select(PreferredLandingPage).where(PreferredLandingPage.project_id==project_id)))
    terms=project.settings.get("brand_terms",[])
    cfg=CannibalizationConfig.model_validate(project.settings.get("cannibalization_config",{}))
    await db.commit()

    def calculate():
        indexed=defaultdict(list)
        for row in rows:
            indexed[row.query].append(row)
        if request.query:
            indexed.setdefault(request.query,[])
        output=[]
        for query, values in indexed.items():
            if not request.query and len({row.page for row in values})<2:
                continue
            classification=classify(query,terms,profile_map.get(query))
            member_groups=[group.name for group in group_list if group_matches(query,group,classification)]
            output.append(finding(query,values,request.start,request.end,request.granularity,request.mode,cfg,
                available["complete"] and not available["exposure_limited_days"],
                preferred_for(preferred,query,member_groups,request.end),member_groups,bool(request.query)))
        output.sort(key=lambda item:(-(item["score"] or 0),-(item["totals"]["impressions"] or 0),item["query"]))
        return {"findings":output,"period":[request.start,request.end],"coverage":available,"config":cfg.model_dump()}
    return await asyncio.to_thread(calculate)


@router.get("/history")
async def history(project_id: uuid.UUID, db: Db):
    records=(await db.execute(select(AnalysisJob.id,AnalysisJob.created_at,AnalysisJob.parameters).where(
        AnalysisJob.project_id==project_id,AnalysisJob.kind=="cannibalization",AnalysisJob.status=="completed"
    ).order_by(AnalysisJob.created_at.desc()).limit(25))).all()
    return [{"id":row.id,"created_at":row.created_at,"parameters":row.parameters} for row in records]


@router.get("/jobs/{job_id}/export")
async def export(project_id: uuid.UUID, job_id: str, db: Db, q: str = Query("",max_length=500), status: str = "",
                 minimum: float = Query(0,ge=0,le=100), sort: Literal["score","switches","impressions"]="score"):
    job=await db.get(AnalysisJob,job_id)
    if not job or job.kind!="cannibalization" or job.project_id!=project_id or not job.result:
        raise HTTPException(404,"Cannibalization report unavailable.")
    stream=io.StringIO()
    writer=csv.writer(stream)
    writer.writerow(["Query","Evidence","Confidence","Disclosed impressions","Switches","Preferred landing page"])
    ordered=sorted(job.result["findings"],key=lambda item:-((item["totals"]["impressions"] if sort=="impressions" else item[sort]) or 0))
    for item in ordered:
        if q.casefold() not in item["query"].casefold() or status and item["status"]!=status or (item["score"] or 0)<minimum:
            continue
        writer.writerow([_sanitize_csv_cell(item["query"]),item["status"],item["score"],item["totals"]["impressions"],
                         item["switches"],_sanitize_csv_cell(item["preferred"])])
    return Response("\ufeff"+stream.getvalue(),media_type="text/csv",headers={"Content-Disposition":'attachment; filename="cannibalization.csv"'})
