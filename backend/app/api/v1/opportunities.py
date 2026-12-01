"""Empirical CTR reports and manual opportunity workflow."""

import asyncio
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import func, select, text
from sqlalchemy.dialects.sqlite import insert

from app.analytics.keywords import coverage, facts
from app.analytics.opportunities import OpportunityConfig, calculate_opportunities
from app.api.v1.intelligence import Db, groups, profiles, project_or_404
from app.models.gsc import GSCKeywordDaily, GSCKeywordPageDaily, SyncPartition
from app.models.opportunities import OpportunityAnalysis, OpportunityReview, OptimizationAction

router = APIRouter(prefix="/projects/{project_id}/opportunities", tags=["opportunities"])
TargetType = Literal["keyword", "page"]
Target = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
ReviewStatus = Literal["new", "under review", "planned", "in progress", "completed", "dismissed"]
Category = Literal[
    "Improve page title", "Improve meta description", "Expand content", "Improve internal linking",
    "Review search intent", "Create dedicated landing page", "Investigate performance decline", "Investigate unexpected non-indexing", "Review canonical declaration", "Review sitemap membership", "Investigate orphan page", "Fix broken internal link", "Review redirect chain", "Other",
]


class ReviewInput(BaseModel):
    target_type: TargetType
    target: Target
    status: ReviewStatus
    notes: str = Field("", max_length=5000)


class ActionInput(BaseModel):
    target_type: TargetType
    target: Target
    action_date: date
    category: Category
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    expected_outcome: str = Field("", max_length=5000)
    follow_up_date: date | None = None

    @model_validator(mode="after")
    def validate_follow_up(self):
        if self.follow_up_date and self.follow_up_date < self.action_date:
            raise ValueError("Follow-up date must be on or after the action date.")
        return self


def settings_for(project):
    return OpportunityConfig.model_validate(project.settings.get("opportunity_config", {}))


@router.get("/config")
async def configuration(project_id: uuid.UUID, db: Db):
    return settings_for(await project_or_404(db, project_id))


@router.put("/config")
async def save_configuration(project_id: uuid.UUID, db: Db, body: OpportunityConfig):
    if (body.first_page_min > body.first_page_max or body.top_three_min > body.top_three_max
            or body.minimum_benchmark_days > body.benchmark_days or not sum(body.weights.model_dump().values())):
        raise HTTPException(422, "Use ordered position ranges, a feasible benchmark period and positive scoring weights.")
    project = await project_or_404(db, project_id)
    project.settings = {**project.settings, "opportunity_config": body.model_dump()}
    await db.commit()
    return body


async def build_report(db, project_id, start, end, benchmark_days=None):
    if not 0 <= (end - start).days <= 182:
        raise HTTPException(422, "Choose an ordered opportunity period of up to 183 days.")
    period_length = (end - start).days + 1
    # Capture settings, partition metadata and facts from one SQLite WAL read snapshot.
    await db.execute(text("BEGIN"))
    project = await project_or_404(db, project_id)
    cfg = settings_for(project)
    if benchmark_days is not None:
        cfg = cfg.model_copy(update={"benchmark_days": benchmark_days})
    benchmark_period = (start - timedelta(days=cfg.benchmark_days), start - timedelta(days=1))
    comparison_period = (start - timedelta(days=period_length), start - timedelta(days=1))
    current = (start, end)
    partitions = {}
    facts_by_window = {}
    for name, model, dataset, window in (
        ("evaluation", GSCKeywordDaily, "keyword", current),
        ("comparison", GSCKeywordDaily, "keyword", comparison_period),
        ("benchmark", GSCKeywordDaily, "keyword", benchmark_period),
        ("pages", GSCKeywordPageDaily, "keyword_page", current),
        ("page_benchmark", GSCKeywordPageDaily, "keyword_page", benchmark_period),
    ):
        partitions[name] = await coverage(db, project_id, dataset, *window)
        facts_by_window[name] = await facts(db, model, project_id, *window)
    profile_rows = await profiles(db, project_id)
    group_rows = await groups(db, project_id)
    terms = project.settings.get("brand_terms", [])
    await db.commit()
    return await asyncio.to_thread(
        calculate_opportunities, period=current, previous_period=comparison_period, training=benchmark_period,
        coverage=partitions, rows=facts_by_window["evaluation"], previous=facts_by_window["comparison"],
        history=facts_by_window["benchmark"], page_rows=facts_by_window["pages"],
        page_history=facts_by_window["page_benchmark"], profiles=profile_rows, groups=group_rows,
        brand_terms=terms, config=cfg,
    )


@router.get("/revision")
async def analysis_revision(project_id: uuid.UUID, db: Db, start: date, end: date):
    project = await project_or_404(db, project_id)
    cfg = settings_for(project)
    if not 0 <= (end - start).days <= 182:
        raise HTTPException(422, "Choose an ordered opportunity period of up to 183 days.")
    first = start - timedelta(days=max(cfg.benchmark_days, (end - start).days + 1))
    latest, count = (await db.execute(select(func.max(SyncPartition.fetched_at), func.count()).where(
        SyncPartition.project_id == project_id,
        SyncPartition.search_type == "web",
        SyncPartition.dataset_type.in_(("keyword", "keyword_page")),
        SyncPartition.date.between(first, end),
        SyncPartition.fetched_at.is_not(None),
    ))).one()
    return {"revision": f"{latest}:{count}:{project.updated_at}"}


@router.get("")
async def analysis(project_id: uuid.UUID, db: Db, start: date, end: date,
                   benchmark_days: int | None = Query(None, ge=7, le=365)):
    return await build_report(db, project_id, start, end, benchmark_days)


@router.post("/history")
async def save_analysis(project_id: uuid.UUID, db: Db, start: date, end: date,
                        benchmark_days: int | None = Query(None, ge=7, le=365)):
    report = jsonable_encoder(await build_report(db, project_id, start, end, benchmark_days))
    canonical = json.dumps(report, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    stmt = insert(OpportunityAnalysis.__table__).values(project_id=project_id, digest=digest, payload=report)
    await db.execute(stmt.on_conflict_do_nothing())
    await db.commit()
    return {"id": digest}


@router.get("/history")
async def list_history(project_id: uuid.UUID, db: Db, offset: int = Query(0, ge=0)):
    await project_or_404(db, project_id)
    # Pull only history summaries; the larger saved reports are opened individually.
    table = OpportunityAnalysis
    rows = (await db.execute(select(table.digest, table.created_at, table.payload["period"].label("period"))
                            .where(table.project_id == project_id)
                            .order_by(table.created_at.desc()).offset(offset).limit(25))).all()
    return [{"id": row.digest, "created_at": row.created_at, "period": row.period} for row in rows]


@router.get("/history/{digest}")
async def saved_analysis(project_id: uuid.UUID, digest: str, db: Db):
    record = await db.get(OpportunityAnalysis, (project_id, digest))
    if record is None:
        raise HTTPException(404, "Saved analysis not found.")
    return record.payload


@router.get("/reviews")
async def list_reviews(project_id: uuid.UUID, db: Db):
    await project_or_404(db, project_id)
    rows = await db.scalars(select(OpportunityReview).where(OpportunityReview.project_id == project_id))
    return [{key: getattr(row, key) for key in ReviewInput.model_fields} for row in rows]


@router.put("/reviews")
async def update_review(project_id: uuid.UUID, db: Db, body: ReviewInput):
    await project_or_404(db, project_id)
    table = OpportunityReview.__table__
    stmt = insert(table).values(project_id=project_id, **body.model_dump())
    await db.execute(stmt.on_conflict_do_update(
        index_elements=[table.c.project_id, table.c.target_type, table.c.target],
        set_={"status": body.status, "notes": body.notes, "updated_at": datetime.now(timezone.utc)},
    ))
    await db.commit()
    return body


@router.get("/actions")
async def list_actions(project_id: uuid.UUID, db: Db, offset: int = Query(0, ge=0)):
    await project_or_404(db, project_id)
    rows = await db.scalars(select(OptimizationAction).where(OptimizationAction.project_id == project_id)
                           .order_by(OptimizationAction.action_date.desc(), OptimizationAction.id).offset(offset).limit(100))
    return [{"id": row.id, **{key: getattr(row, key) for key in ActionInput.model_fields}} for row in rows]


@router.post("/actions")
async def add_action(project_id: uuid.UUID, db: Db, body: ActionInput):
    await project_or_404(db, project_id)
    record = OptimizationAction(project_id=project_id, **body.model_dump())
    db.add(record)
    await db.flush()
    await db.commit()
    return {"id": record.id}
