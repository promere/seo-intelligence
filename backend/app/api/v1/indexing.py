"""Indexing evidence, workflow, and inventory reports."""

import asyncio
import csv
import io
import json
import uuid
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from functools import lru_cache

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import distinct, func, select, update
from sqlalchemy.dialects.sqlite import insert

from app.api.v1.intelligence import Db, project_or_404
from app.api.v1.keywords import _sanitize_csv_cell
from app.crawler.audit import indexability
from app.crawler.network import CrawlBlocked
from app.core.config import PACIFIC
from app.models.analysis import AnalysisJob
from app.models.audit import AuditFinding, CrawlRun, CrawlURL
from app.models.cannibalization import PreferredLandingPage
from app.models.opportunities import OpportunityAnalysis, OptimizationAction
from app.models.intelligence import KeywordGroup, KeywordProfile
from app.models.topics import TopicCluster, TopicOverride
from app.models.gsc import GSCKeywordPageDaily, GSCPageDaily
from app.models.indexing import Inspection, InspectionBudget, InspectionJob, InspectionReview, InspectionReviewEvent, InventorySource, utcnow
from app.workers.inspection import BUDGET, STALE_DAYS, enqueue, property_url

router = APIRouter(prefix="/projects/{project_id}/indexing", tags=["indexing"])


class QueueBody(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=200)


class ReviewBody(BaseModel):
    status: str = Field(pattern="^(Open|Investigating|Accepted exception|Resolved)$")
    notes: str = Field(default="", max_length=5000)


async def inventory(db, project):
    items = {}
    @lru_cache(maxsize=12000)
    def validated(raw):
        try:
            return property_url(raw, project.gsc_property_id)
        except CrawlBlocked:
            return None

    def add(raw, source, original=None):
        url = validated(raw)
        if url is None:
            return None
        item = items.setdefault(url, {"url": url, "sources": set(), "originals": set()})
        item["sources"].add(source)
        item["originals"].add(original or raw)
        return item

    for url, source, original in (await db.execute(select(InventorySource.url, InventorySource.source, InventorySource.original)
                                                  .where(InventorySource.project_id == project.id))).all():
        add(url, source, original)
    for page in await db.scalars(select(distinct(GSCPageDaily.page)).where(GSCPageDaily.project_id == project.id)):
        add(page, "search_console")
    snapshots = await db.scalars(select(CrawlRun.summary).where(CrawlRun.project_id == project.id, CrawlRun.status == "completed")
                                 .order_by(CrawlRun.created_at.desc()).limit(12))
    for summary in snapshots:
        for document in summary.get("sitemaps", []):
            if not document.get("error"):
                for entry in document.get("entries", []):
                    add(entry["url"], "sitemap")
    crawl_rows = await db.stream(select(CrawlURL.url, CrawlURL.original, CrawlURL.source, CrawlURL.state,
        CrawlURL.fetched_at, CrawlURL.evidence, CrawlRun.id).join(CrawlRun).where(CrawlRun.project_id == project.id)
        .order_by(CrawlRun.created_at.desc(), CrawlURL.url).execution_options(yield_per=32))
    async for url, original, source, state, fetched, evidence, run_id in crawl_rows:
        item = add(url, source, original)
        if item is None:
            continue
        for provenance in evidence.get("sources", []):
            add(url, provenance, original)
        if fetched:
            add(url, "crawl", original)
            item.setdefault("technical", {"date": fetched, "status": evidence.get("status"), "run": run_id,
                "indexability": indexability({"url": url, "state": state, "evidence": evidence}),
                "canonical": (evidence.get("html") or {}).get("canonical", [])})
        for link in (evidence.get("html") or {}).get("links", []):
            if link.get("url"):
                add(link["url"], "internal_link", link.get("original"))
    ranked = select(Inspection.id, func.row_number().over(
        partition_by=Inspection.url, order_by=Inspection.id.desc()).label("rank")
    ).where(Inspection.project_id == project.id).subquery()
    for recorded in await db.scalars(select(Inspection).join(ranked, ranked.c.id == Inspection.id).where(ranked.c.rank == 1)):
        item = add(recorded.url, "inspection")
        if item is not None:
            item["inspection"] = {"category": recorded.category, "checked_at": recorded.checked_at,
                                  "fields": recorded.response.get("indexStatusResult") or {},
                                  "stale": recorded.checked_at <= utcnow() - timedelta(days=STALE_DAYS)}
    for item in items.values():
        item["sources"] = sorted(item["sources"])
        item["originals"] = sorted(item["originals"])
        item["comparison"] = comparison(item.get("technical"), item.get("inspection"))
    return items


def comparison(technical, inspection):
    if inspection and inspection["stale"]:
        return "Outdated Google evidence"
    if not technical or technical["indexability"] == "Unknown":
        return "Unknown technical evidence"
    eligible = technical["indexability"] == "Technically indexable"
    category = inspection["category"] if inspection else "Unknown"
    if category == "Unknown":
        return "Indexable, Google status unknown" if eligible else "Non-indexable, Google status unknown"
    indexed = category == "Indexed"
    return {
        (True, True): "Indexable and indexed",
        (True, False): "Indexable and not indexed",
        (False, True): "Non-indexable, recorded indexed",
        (False, False): "Non-indexable and not indexed",
    }[eligible, indexed]


@router.get("")
async def overview(project_id: uuid.UUID, db: Db, q: str = Query("", max_length=250),
                   category: str = "", matrix_status: str = "", canonical_only: bool = False, source: str = "", page: int = Query(1, ge=1)):
    project = await project_or_404(db, project_id)
    items = await inventory(db, project)
    categories = Counter(row.get("inspection", {}).get("category", "Never inspected") for row in items.values())
    matrix = Counter(row["comparison"] for row in items.values())
    def canonical_conflict(item):
        fields = item.get("inspection", {}).get("fields", {})
        return bool(fields.get("googleCanonical") and fields.get("userCanonical") and fields["googleCanonical"] != fields["userCanonical"])

    rows = sorted((row for row in items.values() if q.casefold() in row["url"].casefold() and
                   (not matrix_status or row["comparison"] == matrix_status) and (not canonical_only or canonical_conflict(row)) and
                   (not source or source in row["sources"]) and
                   (not category or row.get("inspection", {}).get("category", "Never inspected") == category)), key=lambda row: row["url"])
    count = len(items) - categories["Never inspected"]
    queue = dict((await db.execute(select(InspectionJob.status, func.count()).where(InspectionJob.project_id == project_id)
                                  .group_by(InspectionJob.status))).all())
    budget = await db.get(InspectionBudget, (project.gsc_property_id, utcnow().astimezone(PACIFIC).date()))
    prior_reviews = {review.url: review for review in await db.scalars(select(InspectionReview).where(InspectionReview.project_id == project_id))}
    priorities = []
    for item in items.values():
        technical = item.get("technical") or {}
        google = item.get("inspection") or {}
        if canonical_conflict(item):
            reason = "Review canonical declaration"
        elif google.get("stale"):
            continue
        elif item["comparison"] == "Indexable and not indexed" and "sitemap" in item["sources"]:
            reason = "Investigate unexpected non-indexing"
        elif item["comparison"] == "Non-indexable, recorded indexed":
            reason = "Compare dated evidence and inspect again"
        elif "sitemap" in item["sources"] and technical.get("status") in {404, 410}:
            reason = "Review sitemap membership"
        else:
            continue
        previous = prior_reviews.get(item["url"])
        if previous and previous.status in {"Accepted exception", "Resolved"} and previous.evidence_key == evidence_key(item):
            continue
        priorities.append({"url": item["url"], "reason": reason, "comparison": item["comparison"]})
    google_conflicts = sum(map(canonical_conflict, items.values()))
    timeline = (await db.execute(select(func.date(Inspection.checked_at), Inspection.category, func.count()).where(
        Inspection.project_id == project_id, Inspection.checked_at >= utcnow() - timedelta(days=90)
    ).group_by(func.date(Inspection.checked_at), Inspection.category).order_by(func.date(Inspection.checked_at)))).all()
    first = select(func.min(Inspection.checked_at).label("first")).where(Inspection.project_id == project_id).group_by(Inspection.url).subquery()
    coverage_history = (await db.execute(select(func.date(first.c.first), func.count()).group_by(func.date(first.c.first)).order_by(func.date(first.c.first)))).all()
    cumulative = 0
    history = []
    for checked, observed in coverage_history:
        cumulative += observed
        history.append([checked, cumulative])
    sitemap_status = Counter(item.get("inspection", {}).get("category", "Never inspected")
                             for item in items.values() if "sitemap" in item["sources"])
    return {"priorities": sorted(priorities, key=lambda row: (row["reason"], row["url"]))[:100], "coverage_history": history, "sitemap_status": sitemap_status, "canonical_conflicts": google_conflicts, "timeline": [tuple(row) for row in timeline], "automatic": bool(project.settings.get("automatic_inspection")), "known": len(items), "inspected": count, "coverage": count / len(items) if items else 0,
            "categories": categories, "matrix": matrix, "queue": queue, "budget": {"used": budget.used if budget else 0, "limit": BUDGET},
            "stale": sum(row.get("inspection", {}).get("stale", False) for row in items.values()), "total": len(rows),
            "items": rows[(page-1)*50:page*50]}


@router.post("/queue")
async def queue_urls(project_id: uuid.UUID, db: Db, body: QueueBody):
    project = await project_or_404(db, project_id)
    try:
        queued = await enqueue(db, project, body.urls)
    except CrawlBlocked as error:
        raise HTTPException(422, str(error)) from error
    await db.commit()
    return {"queued": queued}


@router.post("/cancel")
async def cancel(project_id: uuid.UUID, db: Db, body: QueueBody):
    result = await db.execute(update(InspectionJob).where(InspectionJob.project_id == project_id,
        InspectionJob.url.in_(body.urls), InspectionJob.status.in_(("queued", "running"))).values(status="cancelled"))
    await db.commit()
    return {"cancelled": result.rowcount}


@router.get("/url")
async def inspect_detail(project_id: uuid.UUID, db: Db, url: str):
    project = await project_or_404(db, project_id)
    items = await inventory(db, project)
    if url not in items:
        raise HTTPException(404, "URL is absent from this inventory.")
    row = items[url]
    history = list(await db.scalars(select(Inspection).where(Inspection.project_id == project_id, Inspection.url == url)
                                   .order_by(Inspection.id.desc()).limit(50)))
    technical = row.get("technical")
    crawl = await db.get(CrawlURL, (technical["run"], url)) if technical else None
    run = await db.get(CrawlRun, technical["run"]) if technical else None
    review = await db.get(InspectionReview, (project_id, url))
    review_history = list(await db.scalars(select(InspectionReviewEvent).where(InspectionReviewEvent.project_id == project_id,
        InspectionReviewEvent.url == url).order_by(InspectionReviewEvent.created_at.desc()).limit(50)))
    fingerprint = evidence_key(row)
    findings = list(await db.scalars(select(AuditFinding).where(AuditFinding.run_id == technical["run"],
                        AuditFinding.url == url))) if technical else []
    metrics = (await db.execute(select(func.sum(GSCPageDaily.clicks), func.sum(GSCPageDaily.impressions),
        func.sum(GSCPageDaily.position * GSCPageDaily.impressions) / func.nullif(func.sum(GSCPageDaily.impressions), 0))
        .where(GSCPageDaily.project_id == project_id, GSCPageDaily.page == url, GSCPageDaily.search_type == "web",
               GSCPageDaily.date >= date.today() - timedelta(days=31)))).one()
    keywords = (await db.execute(select(GSCKeywordPageDaily.query, func.sum(GSCKeywordPageDaily.impressions).label("impressions"))
        .where(GSCKeywordPageDaily.project_id == project_id, GSCKeywordPageDaily.page == url,
               GSCKeywordPageDaily.search_type == "web", GSCKeywordPageDaily.date >= date.today() - timedelta(days=31))
        .group_by(GSCKeywordPageDaily.query).order_by(func.sum(GSCKeywordPageDaily.impressions).desc()).limit(20))).mappings().all()
    actions = list(await db.scalars(select(OptimizationAction).where(OptimizationAction.project_id == project_id,
        OptimizationAction.target_type == "page", OptimizationAction.target == url).order_by(OptimizationAction.action_date.desc()).limit(30)))
    preferred = list(await db.scalars(select(PreferredLandingPage).where(PreferredLandingPage.project_id == project_id,
        PreferredLandingPage.page == url).order_by(PreferredLandingPage.effective_date.desc()).limit(30)))
    cannibalization = []
    latest_report = await db.scalar(select(AnalysisJob.result).where(AnalysisJob.project_id == project_id,
        AnalysisJob.kind == "cannibalization", AnalysisJob.status == "completed"
    ).order_by(AnalysisJob.created_at.desc()).limit(1))
    if latest_report:
        for finding in latest_report.get("findings", []):
            if any(page["page"] == url for page in finding.get("pages", [])):
                cannibalization.append({"query": finding["query"], "status": finding.get("status"), "score": finding.get("score"),
                                        "competing_pages": finding.get("competing_pages"), "period": latest_report.get("period")})
            if len(cannibalization) >= 20:
                break
    sitemap_history = [{"sitemap": document["url"], "checked": run.ended_at,
                        "lastmod": entry["lastmod"]} for run in await db.scalars(
        select(CrawlRun).where(CrawlRun.project_id == project_id, CrawlRun.status == "completed")
        .order_by(CrawlRun.created_at.desc()).limit(12)
    ) for document in run.summary.get("sitemaps", []) for entry in document.get("entries", []) if entry["url"] == url]
    transitions = []
    for newer, older in zip(history, history[1:]):
        changes = {}
        for name in ("verdict", "coverageState", "googleCanonical", "pageFetchState", "robotsTxtState", "indexingState"):
            before = (older.response.get("indexStatusResult") or {}).get(name)
            after = (newer.response.get("indexStatusResult") or {}).get(name)
            if before != after:
                changes[name] = {"before": before, "after": after}
        if changes:
            transitions.append({"before": older.checked_at, "after": newer.checked_at, "changes": changes})
    investigation = []
    if row.get("inspection", {}).get("category") == "Crawled but currently not indexed":
        investigation = ["Compare content uniqueness and usefulness with related pages.",
                         "Review observed internal links, canonical consistency and sitemap membership.",
                         "Check recorded page changes around the last Google crawl."]
    incoming = []
    if technical:
        edges = func.json_each(CrawlURL.evidence, "$.html.links").table_valued("value", joins_implicitly=True)
        incoming = [dict(json.loads(link), source=source) for source, link in (await db.execute(
            select(CrawlURL.url, edges.c.value).select_from(CrawlURL, edges).where(
                CrawlURL.run_id == technical["run"], func.json_extract(edges.c.value, "$.url") == url
            ).limit(100))).all()]
    return {"transitions": transitions, "investigation": investigation, "inbound": incoming,
            "cannibalization": cannibalization, "sitemap_history": sitemap_history,
            "keywords": [dict(keyword) for keyword in keywords], "actions": actions, "preferred": preferred,
            "item": row, "history": history, "review": review, "review_history": review_history, "review_current": bool(review and review.evidence_key == fingerprint),
            "crawl": crawl.evidence if crawl else None, "graph": run.summary.get("graph", {}).get(url) if run else None,
            "findings": findings, "search": {"clicks": metrics[0], "impressions": metrics[1], "position": metrics[2]}}


def evidence_key(item):
    tech = item.get("technical", {})
    google = item.get("inspection", {}).get("fields", {})
    values = [tech.get("indexability"), tech.get("canonical"), google.get("verdict"), google.get("coverageState"),
              google.get("googleCanonical"), google.get("robotsTxtState"), google.get("pageFetchState")]
    return sha256(json.dumps(values).encode()).hexdigest()


@router.put("/review")
async def save_review(project_id: uuid.UUID, db: Db, url: str, body: ReviewBody):
    project = await project_or_404(db, project_id)
    item = (await inventory(db, project)).get(url)
    if item is None:
        raise HTTPException(404, "URL is absent from this inventory.")
    values = {**body.model_dump(), "evidence_key": evidence_key(item)}
    statement = insert(InspectionReview).values(project_id=project_id, url=url, **values)
    await db.execute(statement.on_conflict_do_update(index_elements=["project_id", "url"], set_=values))
    db.add(InspectionReviewEvent(project_id=project_id, url=url, **values))
    await db.commit()
    return body


@router.get("/export")
async def export(project_id: uuid.UUID, db: Db):
    project = await project_or_404(db, project_id)
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(["URL", "Sources", "Google indexing status", "Inspected at", "Technical indexability", "Crawled at"])
    for item in (await inventory(db, project)).values():
        observed = item.get("inspection", {})
        technical = item.get("technical", {})
        writer.writerow(list(map(_sanitize_csv_cell, [item["url"], ", ".join(item["sources"]), observed.get("category"),
                       observed.get("checked_at"), technical.get("indexability"), technical.get("date")])))
    return Response("\ufeff" + stream.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="indexing.csv"'})

@router.get("/sitemaps")
async def sitemap_report(project_id: uuid.UUID, db: Db):
    await project_or_404(db, project_id)
    runs = list(await db.scalars(select(CrawlRun).where(CrawlRun.project_id == project_id, CrawlRun.status == "completed")
                                 .order_by(CrawlRun.created_at.desc()).limit(12)))
    documents = {}
    for run in runs:
        for document in run.summary.get("sitemaps", []):
            snapshots = documents.setdefault(document["url"], [])
            if len(snapshots) < 2:
                snapshots.append({"checked": run.ended_at, **document})
    result = []
    for url, snapshots in documents.items():
        latest = snapshots[0]
        previous = snapshots[1] if len(snapshots) > 1 else {}
        current_entries = {row["url"]: row["lastmod"] for row in latest.get("entries", [])}
        previous_entries = {row["url"]: row["lastmod"] for row in previous.get("entries", [])}
        comparable = all(snapshot.get("kind") == "urlset" and not snapshot.get("error")
                         and "entries" in snapshot for snapshot in (latest, previous))
        result.append({"url": url, "latest": {key: value for key, value in latest.items() if key != "entries"},
                       "previous_checked": previous.get("checked"), "comparable": comparable,
                       "added": sorted(current_entries.keys() - previous_entries.keys())[:100] if comparable else [],
                       "removed": sorted(previous_entries.keys() - current_entries.keys())[:100] if comparable else [],
                       "lastmod_changes": [{"url": page, "before": previous_entries[page], "after": value}
                            for page, value in current_entries.items() if page in previous_entries and
                            value != previous_entries[page]][:100] if comparable else []})
    return result


def linking_candidates(pages, impressions, metrics, limit=50, queries=None, preferred=None, blocked=None, groups=None, business=None, aliases=None, opportunities=None):
    import re
    from collections import defaultdict
    stop_words = {"this", "that", "with", "your", "from", "will", "have", "about", "olan", "için", "veya"}
    def words(text):
        return {word for word in re.findall(r"[^\W\d_]{4,}", text.casefold()) if word not in stop_words}

    queries, preferred, blocked = queries or {}, preferred or {}, blocked or set()
    groups, business = groups or {}, business or {}
    aliases, opportunities = aliases or {}, opportunities or {}
    lookup = defaultdict(set)
    named = {}
    for url, page in pages.items():
        tokens = words(" ".join([page.get("title") or "", *(heading["text"] for heading in page.get("heading", [])[:4])]))
        tokens |= words(" ".join(queries.get(url, [])))
        named[url] = tokens
        for token in tokens:
            lookup[token].add(url)
    suggestions = []
    targets = sorted(pages, key=lambda url: (-business.get(url, 0), url not in preferred, -opportunities.get(url, 0), -impressions.get(url, 0),
                                             metrics.get(url, {}).get("linking_pages", 0), url))[:100]
    for target in targets:
        if target in blocked or (not impressions.get(target) and target not in preferred and not business.get(target)) or not named[target]:
            continue
        possible = set().union(*(lookup[word] for word in named[target] if len(lookup[word]) <= 100))
        best = []
        for source in sorted(possible):
            source_page = pages[source]
            current = {aliases.get(link["url"], link["url"]) for link in source_page.get("links", [])}
            if source == target or target in current or source_page.get("language", "").split("-")[0] != pages[target].get("language", "").split("-")[0]:
                continue
            overlap = named[source] & named[target]
            shared_groups = groups.get(source, set()) & groups.get(target, set())
            if len(overlap) >= 2 or (overlap and shared_groups):
                source_rank = metrics.get(source, {}).get("pagerank", 0)
                score = min(1, len(overlap) / len(named[target]) + (0.15 if shared_groups else 0)
                            + min(.05, source_rank * 2))
                best.append((round(score, 3), source, sorted(overlap | shared_groups)))
        for relevance, source, overlap in sorted(best, key=lambda item: (-item[0], item[1]))[:2]:
            suggestions.append({"source": source, "target": target, "anchor": preferred.get(target) or pages[target].get("title") or "Review target heading",
                                "context": overlap, "relevance": relevance, "impressions": impressions[target],
                                "linking_pages": metrics.get(target, {}).get("linking_pages", 0),
                                "existing": "No direct or resolved equivalent hyperlink observed", "indexability": "Technically indexable",
                                "reason": "Same-language pages share terms from titles, headings or observed search queries. Review the surrounding content before adding a link."})
    return suggestions[:limit]


@router.get("/links")
async def linking_report(project_id: uuid.UUID, db: Db):
    await project_or_404(db, project_id)
    run = await db.scalar(select(CrawlRun).where(CrawlRun.project_id == project_id, CrawlRun.status == "completed",
        func.coalesce(CrawlRun.config["sitemap_only"].as_boolean(), False).is_(False))
                          .order_by(CrawlRun.created_at.desc()).limit(1))
    if not run:
        return {"suggestions": [], "pages": []}
    technical = run.summary.get("indexability", {})
    metrics = run.summary.get("graph", {})
    traffic = (await db.execute(select(GSCPageDaily.page, func.sum(GSCPageDaily.impressions),
        func.sum(GSCPageDaily.position * GSCPageDaily.impressions) / func.nullif(func.sum(GSCPageDaily.impressions), 0))
        .where(GSCPageDaily.project_id == project_id, GSCPageDaily.search_type == "web",
               GSCPageDaily.date >= date.today() - timedelta(days=31)).group_by(GSCPageDaily.page))).all()
    impressions = {url: views for url, views, _ in traffic}
    positions = {url: position for url, _, position in traffic}
    pages, aliases = {}, {}
    observed = await db.stream_scalars(select(CrawlURL).where(CrawlURL.run_id == run.id).execution_options(yield_per=24))
    async for row in observed:
        html = row.evidence.get("html")
        final = row.evidence.get("final")
        if final and final != row.url and technical.get(final) == "Technically indexable":
            aliases[row.url] = final
        if html and technical.get(row.url) == "Canonicalized" and len(html["canonical"]) == 1:
            aliases[row.url] = html["canonical"][0]
        if technical.get(row.url) == "Technically indexable" and html:
            pages[row.url] = {key: html[key] for key in ("title", "heading", "language", "links")}
    snapshot = await db.scalar(select(OpportunityAnalysis.payload).where(OpportunityAnalysis.project_id == project_id,
        OpportunityAnalysis.created_at >= utcnow() - timedelta(days=30)).order_by(OpportunityAnalysis.created_at.desc()).limit(1))
    opportunities = {item["page"]: item["score"] for item in snapshot.get("pages", [])} if snapshot else {}
    preferred = dict((await db.execute(select(PreferredLandingPage.page, PreferredLandingPage.target).where(
        PreferredLandingPage.project_id == project_id, PreferredLandingPage.effective_date <= date.today(),
        PreferredLandingPage.scope == "keyword").order_by(PreferredLandingPage.effective_date))).all())
    observed_queries = (await db.execute(select(GSCKeywordPageDaily.page, GSCKeywordPageDaily.query, func.sum(GSCKeywordPageDaily.impressions))
        .where(GSCKeywordPageDaily.project_id == project_id, GSCKeywordPageDaily.search_type == "web",
               GSCKeywordPageDaily.date >= date.today() - timedelta(days=31))
        .group_by(GSCKeywordPageDaily.page, GSCKeywordPageDaily.query)
        .order_by(func.sum(GSCKeywordPageDaily.impressions).desc()).limit(3000))).all()
    queries = {}
    for url, keyword, _ in observed_queries:
        bucket = queries.setdefault(url, [])
        if len(bucket) < 10:
            bucket.append(keyword)
    memberships = {}
    for record in await db.scalars(select(KeywordGroup).where(KeywordGroup.project_id == project_id)):
        for keyword in record.members:
            memberships.setdefault(keyword, set()).add(record.name)
    overrides = {record.query: record.cluster_id for record in await db.scalars(
        select(TopicOverride).where(TopicOverride.project_id == project_id))}
    business = {}
    for record in await db.scalars(select(TopicCluster).where(TopicCluster.project_id == project_id, TopicCluster.archived.is_(False))):
        members = (set(record.automatic) - overrides.keys()) | {keyword for keyword, cluster in overrides.items() if cluster == record.id}
        for keyword in members:
            memberships.setdefault(keyword, set()).add(record.name)
        if record.preferred_page:
            business[record.preferred_page] = max(record.importance, business.get(record.preferred_page, 0))
    profile_weight = dict((await db.execute(select(KeywordProfile.query, KeywordProfile.importance).where(
        KeywordProfile.project_id == project_id, KeywordProfile.importance >= 4))).all())
    page_groups = {}
    for page, observed in queries.items():
        page_groups[page] = set().union(*(memberships.get(keyword, set()) for keyword in observed))
        business[page] = max(business.get(page, 0), *(profile_weight.get(keyword, 0) for keyword in observed))
    ranked = select(Inspection.id, func.row_number().over(partition_by=Inspection.url, order_by=Inspection.id.desc()).label("rank")
                    ).where(Inspection.project_id == project_id).subquery()
    blocked = set(await db.scalars(select(Inspection.url).join(ranked, ranked.c.id == Inspection.id)
        .where(ranked.c.rank == 1, Inspection.checked_at > utcnow() - timedelta(days=STALE_DAYS),
               Inspection.category.in_(("Excluded by noindex", "Blocked by robots.txt", "Redirected", "Not found")))))
    crawl_date, coverage = run.ended_at, run.summary.get("reason")
    await db.commit()
    suggestions = await asyncio.to_thread(linking_candidates, pages, impressions, metrics, queries=queries, preferred=preferred, blocked=blocked, groups=page_groups, business=business, aliases=aliases, opportunities=opportunities)
    def flags(url, item):
        important = url in preferred or impressions.get(url, 0) >= 100
        checks = {"Weak support for important page": important and item["linking_pages"] <= 2,
                  "Deep important page": important and (item.get("reachable_depth") or 0) >= 4,
                  "Potential orphan": item.get("potential_orphan"),
                  "Links to broken URLs": item.get("broken_outgoing", 0) > 0,
                  "Links to redirected URLs": item.get("redirecting_outgoing", 0) > 0,
                  "Disproportionate link concentration": len(metrics) > 5 and item["pagerank"] >= 4 / len(metrics),
                  "Links to non-indexable or canonicalized URLs": any(
                    technical.get(link.get("url")) in {"Noindex", "Canonicalized", "Robots-blocked"}
                    for link in pages.get(url, {}).get("links", []))}
        return [finding for finding, present in checks.items() if present]
    return {"suggestions": suggestions, "crawl": crawl_date, "coverage": coverage,
            "pages": [{"url": url, "impressions": impressions.get(url, 0), "position": positions.get(url), "flags": flags(url, entry), **entry} for url, entry in metrics.items()]}

@router.put("/automatic")
async def automatic(project_id: uuid.UUID, db: Db, enabled: bool):
    project = await project_or_404(db, project_id)
    project.settings = {**project.settings, "automatic_inspection": enabled}
    await db.commit()
    return {"enabled": enabled}



@router.put("/sitemaps/schedule")
async def schedule_sitemaps(project_id: uuid.UUID, db: Db, enabled: bool):
    project = await project_or_404(db, project_id)
    project.settings = {**project.settings, "sitemap_monitoring": enabled}
    await db.commit()
    return {"enabled": enabled}

@router.get("/health")
async def worker_health(project_id: uuid.UUID, db: Db):
    from sqlalchemy import text
    from app.workers.heartbeat import heartbeat_path, heartbeat_state
    await project_or_404(db, project_id)
    status = {name: heartbeat_state(heartbeat_path(name)) for name in ("analysis", "crawler", "inspection")}
    if await db.scalar(text("SELECT 1 FROM sqlite_master WHERE type='table' AND name='apscheduler_jobs'")):
        next_tick = await db.scalar(text("SELECT next_run_time FROM apscheduler_jobs WHERE id='sync_queue'"))
        if next_tick is not None:
            age = round(utcnow().timestamp() - next_tick)
            status["search_console_scheduler"] = {"status": "Stalled" if age > 150 else "Running",
                                                  "seconds_past_scheduled_tick": max(0, age)}
    return status




@router.post("/sitemaps/refresh")
async def refresh_sitemaps(project_id: uuid.UUID, db: Db):
    from app.api.v1.audit import project_config, start
    project = await project_or_404(db, project_id)
    cfg = project_config(project).model_copy(update={"sitemaps": True, "sitemap_only": True, "max_urls": 1, "max_sitemaps": 40})
    return await start(project_id, db, cfg)



@router.get("/sitemaps/entries")
async def sitemap_entries(project_id: uuid.UUID, db: Db, sitemap_url: str, page: int = Query(1, ge=1)):
    project = await project_or_404(db, project_id)
    results = await db.scalars(select(CrawlRun.summary).where(CrawlRun.project_id == project_id, CrawlRun.status == "completed")
                               .order_by(CrawlRun.created_at.desc()).limit(12))
    document = next((document for summary in results for document in summary.get("sitemaps", [])
                     if document["url"] == sitemap_url and not document.get("error") and "entries" in document), None)
    if not document:
        return {"items": [], "total": 0}
    known = await inventory(db, project)
    distinct_entries = {part["url"]: part["lastmod"] for part in document["entries"]}
    ordered = sorted(distinct_entries)
    rows = []
    for url in ordered[(page-1)*50:page*50]:
        try:
            normalized = property_url(url, project.gsc_property_id)
        except CrawlBlocked:
            normalized = None
        row = known.get(normalized, {})
        rows.append({"url": normalized or url, "lastmod": distinct_entries[url], "sources": row.get("sources", []),
                     "technical": row.get("technical"), "inspection": row.get("inspection")})
    return {"items": rows, "total": len(ordered)}

@router.get("/jobs")
async def job_status(project_id: uuid.UUID, db: Db):
    await project_or_404(db, project_id)
    return list(await db.scalars(select(InspectionJob).where(InspectionJob.project_id == project_id)
                                 .order_by(InspectionJob.available.desc()).limit(100)))
