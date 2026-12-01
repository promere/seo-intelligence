"""Project keyword profiles, groups, and historical analysis."""

import asyncio
import csv
import io
import re
import uuid
from collections import defaultdict
from datetime import date, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints, ValidationError, field_validator
from fastapi.responses import Response
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.keywords import _sanitize_csv_cell
from app.analytics.keywords import (
    classify, coverage, facts, group_matches, landing_pages, metrics, normalize, series, validate_regex,
)
from app.core.database import get_db
from app.models.gsc import GSCKeywordDaily, GSCKeywordPageDaily
from app.models.intelligence import KeywordGroup, KeywordProfile
from app.models.project import Project

router = APIRouter(prefix="/projects/{project_id}/intelligence", tags=["keyword intelligence"])
Db = Annotated[AsyncSession, Depends(get_db)]
QueryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
GroupName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Granularity = Literal["day", "week", "month"]


class ProfileInput(BaseModel):
    query: QueryText
    tracked: bool = True
    importance: int = Field(3, ge=1, le=5)
    tags: list[Tag] = Field(default_factory=list, max_length=30)
    notes: str = Field("", max_length=5000)
    brand: Literal["branded", "non-branded", "unclassified"] | None = None
    language: Literal["tr", "en", "unknown"] | None = None


class Rule(BaseModel):
    field: Literal["query", "brand", "language"] = "query"
    mode: Literal["contains", "regex"] = "contains"
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    exclude: bool = False


class GroupInput(BaseModel):
    name: GroupName
    rules: list[Rule] = Field(default_factory=list, max_length=30)
    members: list[QueryText] = Field(default_factory=list, max_length=1000)

    @field_validator("rules")
    @classmethod
    def validate_rules(cls, rules):
        for rule in rules:
            if rule.mode == "regex":
                try:
                    validate_regex(rule.value)
                except re.error as exc:
                    raise ValueError("Invalid regular expression.") from exc
        return rules


class BrandInput(BaseModel):
    terms: list[Tag] = Field(default_factory=list, max_length=100)
    group_suggestions: list[GroupName] = Field(default_factory=list, max_length=50)


class CSVInput(BaseModel):
    csv: str = Field(max_length=250_000)


async def project_or_404(db, project_id):
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Project not found.")
    return project


def check_range(start, end):
    if not 0 <= (end - start).days <= 730:
        raise HTTPException(422, "Choose an ordered date range of up to 731 days.")


def profile_dict(profile):
    return {key: getattr(profile, key) for key in ProfileInput.model_fields} if profile else None


def group_dict(group):
    return {key: getattr(group, key) for key in GroupInput.model_fields}


async def profiles(db, project_id):
    result = await db.scalars(select(KeywordProfile).where(KeywordProfile.project_id == project_id))
    return {row.query: row for row in result}


async def groups(db, project_id):
    result = await db.scalars(select(KeywordGroup).where(KeywordGroup.project_id == project_id).order_by(KeywordGroup.name))
    return list(result)


def overview_rows(rows, profile_map, brand_terms, group_list=(), tracked_only=False):
    by_query = defaultdict(list)
    for row in rows:
        by_query[row.query].append(row)
    for query, profile in profile_map.items():
        if profile.tracked:
            by_query[query]
    for group in group_list:
        for query in group.members:
            by_query[query]
    output = []
    for query, values in by_query.items():
        profile = profile_map.get(query)
        tracked = profile is not None and profile.tracked
        if tracked_only and not tracked:
            continue
        classification = classify(query, brand_terms, profile)
        output.append({"query": query, **metrics(values), **classification, "tracked": tracked,
                       "groups": [group.name for group in group_list if group_matches(query, group, classification)]})
    return output


@router.get("/config")
async def config(project_id: uuid.UUID, db: Db):
    project = await project_or_404(db, project_id)
    return {"brand_terms": project.settings.get("brand_terms", []),
            "group_suggestions": project.settings.get("group_suggestions", [])}


@router.put("/config")
async def set_config(project_id: uuid.UUID, body: BrandInput, db: Db):
    project = await project_or_404(db, project_id)
    project.settings = {**project.settings, "brand_terms": list(dict.fromkeys(body.terms)),
                        "group_suggestions": list(dict.fromkeys(body.group_suggestions))}
    await db.commit()
    return {"brand_terms": body.terms, "group_suggestions": body.group_suggestions}


async def save_profile(db, project_id, body, fields=None):
    values = body.model_dump()
    table = KeywordProfile.__table__
    stmt = insert(table).values(project_id=project_id, **values)
    updates = fields if fields is not None else values.keys() - {"query"}
    await db.execute(stmt.on_conflict_do_update(
        index_elements=[table.c.project_id, table.c.query],
        set_={key: getattr(stmt.excluded, key) for key in updates},
    ))


@router.put("/profile")
async def put_profile(project_id: uuid.UUID, body: ProfileInput, db: Db):
    await project_or_404(db, project_id)
    await save_profile(db, project_id, body)
    await db.commit()
    return body


class TrackInput(BaseModel):
    query: QueryText


@router.post("/watchlist")
async def quick_track(project_id: uuid.UUID, body: TrackInput, db: Db):
    await project_or_404(db, project_id)
    await save_profile(db, project_id, ProfileInput(query=body.query), {"tracked"})
    await db.commit()
    return {"tracked": True}


@router.post("/watchlist/import")
async def import_watchlist(project_id: uuid.UUID, body: CSVInput, db: Db):
    await project_or_404(db, project_id)
    reader = csv.DictReader(io.StringIO(body.csv.lstrip("\ufeff")))
    if not reader.fieldnames or "query" not in reader.fieldnames:
        raise HTTPException(422, "CSV must contain a query column.")
    entries = {}
    try:
        for index, row in enumerate(reader, 2):
            if index > 1001:
                raise HTTPException(422, "Import at most 1,000 keywords at a time.")
            values = {"query": row["query"]}
            for field in ("importance", "notes"):
                if row.get(field):
                    values[field] = row[field]
            if row.get("tags"):
                values["tags"] = [tag.strip() for tag in row["tags"].split(";") if tag.strip()]
            profile = ProfileInput.model_validate(values)
            entries[profile.query] = (profile, set(values) - {"query"} | {"tracked"})
    except (ValidationError, csv.Error) as exc:
        raise HTTPException(422, f"Invalid watchlist CSV at line {reader.line_num}.") from exc
    for profile, fields in entries.values():
        await save_profile(db, project_id, profile, fields)
    await db.commit()
    return {"imported": len(entries)}


@router.get("/groups")
async def list_groups(project_id: uuid.UUID, db: Db):
    await project_or_404(db, project_id)
    return [group_dict(group) for group in await groups(db, project_id)]


@router.put("/groups")
async def put_group(project_id: uuid.UUID, body: GroupInput, db: Db):
    await project_or_404(db, project_id)
    table = KeywordGroup.__table__
    stmt = insert(table).values(project_id=project_id, **body.model_dump())
    await db.execute(stmt.on_conflict_do_update(index_elements=[table.c.project_id, table.c.name],
                     set_={"rules": stmt.excluded.rules, "members": stmt.excluded.members}))
    await db.commit()
    return body


@router.delete("/groups")
async def delete_group(project_id: uuid.UUID, name: str, db: Db):
    await db.execute(delete(KeywordGroup).where(KeywordGroup.project_id == project_id, KeywordGroup.name == name))
    await db.commit()
    return {"deleted": True}


@router.get("/keyword")
async def keyword_detail(project_id: uuid.UUID, db: Db, query: QueryText, start: date, end: date,
                         granularity: Granularity = "day", compare_start: date | None = None,
                         compare_end: date | None = None):
    check_range(start, end)
    project = await project_or_404(db, project_id)
    model = GSCKeywordDaily
    first, last = (await db.execute(select(func.min(model.date), func.max(model.date)).where(
        model.project_id == project_id, model.query == query, model.search_type == "web",
    ))).one()
    profile = await db.get(KeywordProfile, (project_id, query))
    classification = classify(query, project.settings.get("brand_terms", []), profile)
    member_groups = [group.name for group in await groups(db, project_id) if group_matches(query, group, classification)]
    rows = await facts(db, model, project_id, start, end, query)
    page_rows = await facts(db, GSCKeywordPageDaily, project_id, start, end, query)
    pages, changes = landing_pages(page_rows, start, end, granularity)
    available = await coverage(db, project_id, "keyword", start, end)
    comparison = None
    if compare_start and compare_end:
        check_range(compare_start, compare_end)
        previous_coverage = await coverage(db, project_id, "keyword", compare_start, compare_end)
        previous = await facts(db, model, project_id, compare_start, compare_end, query)
        comparable = (available["complete"] and previous_coverage["complete"] and rows and previous
                      and not available["exposure_limited_days"] and not previous_coverage["exposure_limited_days"])
        comparison = {"coverage": previous_coverage, "metrics": metrics(previous) if comparable else None,
                      "trend": series(previous, compare_start, compare_end, granularity) if comparable else []}
    urls = [page["page"] for page in pages[:10]]
    related = []
    if urls:
        pair = GSCKeywordPageDaily
        related = list(await db.scalars(select(pair.query).where(
            pair.project_id == project_id, pair.search_type == "web", pair.date.between(start, end),
            pair.page.in_(urls), pair.query != query,
        ).group_by(pair.query).order_by(func.sum(pair.impressions).desc(), pair.query).limit(12)))
    return {"query": query, "profile": profile_dict(profile), **classification,
            "first_observed": first, "last_observed": last, "coverage": available,
            "page_coverage": await coverage(db, project_id, "keyword_page", start, end),
            "metrics": metrics(rows), "trend": series(rows, start, end, granularity), "comparison": comparison,
            "pages": pages, "dominant_pages": changes, "related": related, "groups": member_groups}


@router.get("/report")
async def report(project_id: uuid.UUID, db: Db, start: date, end: date, granularity: Granularity = "day",
                 tracked: bool = False, group: str | None = None, q: str = Query("", max_length=500),
                 brand: str | None = None, language: str | None = None, tag: str | None = None,
                 min_impressions: int | None = Query(None, ge=0), max_position: float | None = Query(None, gt=0),
                 sort: Literal["impressions", "clicks", "ctr", "position", "query"] = "impressions",
                 page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500),
                 compare_start: date | None = None, compare_end: date | None = None):
    check_range(start, end)
    project = await project_or_404(db, project_id)
    profiles_by_query = await profiles(db, project_id)
    group_list = await groups(db, project_id)
    if group and group not in {item.name for item in group_list}:
        raise HTTPException(404, "Keyword group not found.")
    available = await coverage(db, project_id, "keyword", start, end)
    tracked_queries = {query for query, profile in profiles_by_query.items() if profile.tracked} if tracked else None
    rows = await facts(db, GSCKeywordDaily, project_id, start, end, queries=tracked_queries)
    previous = []
    previous_coverage = None
    if compare_start and compare_end:
        check_range(compare_start, compare_end)
        previous_coverage = await coverage(db, project_id, "keyword", compare_start, compare_end)
        if (available["complete"] and previous_coverage["complete"] and not available["exposure_limited_days"]
                and not previous_coverage["exposure_limited_days"]):
            previous = await facts(db, GSCKeywordDaily, project_id, compare_start, compare_end, queries=tracked_queries)
    missing_queries = set(profiles_by_query) | {query for item in group_list for query in item.members}
    missing_queries.difference_update(row.query for row in rows)
    ever_observed = set()
    if missing_queries:
        ever_observed = set(await db.scalars(select(GSCKeywordDaily.query).where(
            GSCKeywordDaily.project_id == project_id, GSCKeywordDaily.search_type == "web",
            GSCKeywordDaily.query.in_(missing_queries),
        ).distinct()))
    terms = project.settings.get("brand_terms", [])
    await db.commit()

    def summarize():
        items = overview_rows(rows, profiles_by_query, terms, group_list, tracked)
        items = [item for item in items if
                 (not group or group in item["groups"]) and (not q or normalize(q) in normalize(item["query"]))
                 and (not brand or item["brand"] == brand) and (not language or item["language"] == language)
                 and (not tag or tag in getattr(profiles_by_query.get(item["query"]), "tags", []))
                 and (min_impressions is None or item["impressions"] is not None and item["impressions"] >= min_impressions)
                 and (max_position is None or item["position"] is not None and item["position"] <= max_position)]
        for item in items:
            item["ever_observed"] = item["impressions"] is not None or item["query"] in ever_observed
        items.sort(key=lambda item: item["query"])
        if sort != "query":
            sign = 1 if sort == "position" else -1
            items.sort(key=lambda item: (item[sort] is None, sign * (item[sort] or 0)))
        included = {item["query"] for item in items}
        chart_rows = [row for row in rows if row.query in included]
        # Compare the same disclosed cohort, only when coverage and observations allow it.
        previous_rows = [row for row in previous if row.query in included]
        comparison = None
        if previous_coverage:
            comparison = {"coverage": previous_coverage, "metrics": metrics(previous_rows) if chart_rows and previous_rows else None,
                          "trend": series(previous_rows, compare_start, compare_end, granularity) if chart_rows and previous_rows else []}
        distribution = defaultdict(int)
        for item in items:
            value = item["position"]
            label = next((label for max_position, label in [(3, "1–3"), (10, "4–10"), (20, "11–20"),
                          (50, "21–50"), (100, "51–100")] if value and value <= max_position), "101+" if value else "No observations")
            distribution[label] += 1
        return {"items": items[(page - 1) * page_size:page * page_size], "total": len(items),
                "observed_keywords": len({row.query for row in chart_rows}), "coverage": available,
                "trend": series(chart_rows, start, end, granularity), "metrics": metrics(chart_rows),
                "distribution": dict(distribution), "comparison": comparison}

    return await asyncio.to_thread(summarize)


@router.get("/report/export")
async def report_export(project_id: uuid.UUID, db: Db, start: date, end: date,
                        tracked: bool = False, group: str | None = None, q: str = Query("", max_length=500),
                        brand: str | None = None, language: str | None = None, tag: str | None = None,
                        min_impressions: int | None = Query(None, ge=0), max_position: float | None = Query(None, gt=0),
                        sort: Literal["impressions", "clicks", "ctr", "position", "query"] = "impressions"):
    result = await report(project_id, db, start, end, "day", tracked, group, q, brand, language, tag,
                          min_impressions, max_position, sort, 1, 1_000_000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Query", "Clicks", "Impressions", "CTR", "Average observed position", "Brand", "Language", "Groups"])
    for item in result["items"]:
        writer.writerow([_sanitize_csv_cell(item["query"]), item["clicks"], item["impressions"], item["ctr"],
                         item["position"], item["brand"], item["language"], _sanitize_csv_cell(", ".join(item["groups"]))])
    return Response(buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="keyword-intelligence.csv"'})
