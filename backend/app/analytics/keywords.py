"""Coverage and classification for keyword intelligence."""

from collections import defaultdict
from datetime import date, timedelta
import re
import unicodedata

from sqlalchemy import select

from app.models.gsc import GSCKeywordDaily, GSCKeywordPageDaily, SyncPartition

TURKISH = set("ve için nasıl nedir türkiye eğitim kursu kursları eğitimleri danışmanlık hizmetleri fiyatları en ile dönüşüm kurumsal".split())
ENGLISH = set("the and for how what course courses training consulting services online with from language learn strategy business".split())


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", value).translate(str.maketrans({"I": "ı", "İ": "i"})).casefold().split())


def classify(query, brand_terms, profile=None):
    normalized = normalize(query)
    tokens = set(re.findall(r"[^\W\d_]+", normalized))
    english_tokens = set(re.findall(r"[^\W\d_]+", query.casefold()))
    tr, en = len(tokens & TURKISH), len(english_tokens & ENGLISH)
    if re.search("[çğıöşü]", normalized) and re.search("[çğıöşü]", query.casefold()):
        tr += 1
    language = "tr" if tr > en else "en" if en > tr else "unknown"
    terms = [normalize(term) for term in brand_terms if normalize(term)]
    brand = "unclassified"
    if terms:
        brand = "branded" if any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", normalized)
                                 for term in terms) else "non-branded"
    return {"brand": (profile.brand if profile else None) or brand,
            "language": (profile.language if profile else None) or language}


def validate_regex(expression):
    # A bounded flat regex subset prevents catastrophic nested backtracking.
    if any(char in expression for char in "(){}") or re.search(r"\\[1-9]", expression):
        raise ValueError("Regex rules support character classes, anchors and alternation, with no groups or backreferences.")
    if len(re.findall(r"(?<!\\)[+*?]", expression)) > 1:
        raise ValueError("Use at most one regex quantifier.")
    re.compile(expression, re.IGNORECASE)


def group_matches(query, group, classification):
    normalized = normalize(query)

    def matches(rule):
        field = rule["field"]
        text = classification[field] if field != "query" else normalized
        if rule["mode"] == "regex":
            return re.search(rule["value"], text, re.IGNORECASE) is not None
        return normalize(rule["value"]) in text if field == "query" else rule["value"] == text

    if any(matches(rule) for rule in group.rules if rule["exclude"]):
        return False
    return query in group.members or any(matches(rule) for rule in group.rules if not rule["exclude"])


def days(start, end):
    return (start + timedelta(days=offset) for offset in range((end - start).days + 1))


def bucket(day, granularity):
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    return day.replace(day=1) if granularity == "month" else day


def metrics(rows):
    if not rows:
        return {"clicks": None, "impressions": None, "ctr": None, "position": None}
    clicks = sum(row.clicks for row in rows)
    impressions = sum(row.impressions for row in rows)
    positioned = [row for row in rows if row.position is not None]
    weight = sum(row.impressions for row in positioned)
    return {"clicks": clicks, "impressions": impressions, "ctr": clicks / impressions if impressions else None,
            "position": sum(row.position * row.impressions for row in positioned) / weight if weight else None}


async def coverage(session, project_id, dataset, start, end):
    partitions = (await session.execute(select(SyncPartition.date, SyncPartition.completeness).where(
        SyncPartition.project_id == project_id, SyncPartition.search_type == "web",
        SyncPartition.dataset_type == dataset, SyncPartition.date.between(start, end),
        SyncPartition.fetched_at.is_not(None), SyncPartition.aggregation_type.is_not(None),
    ))).all()
    observed = {row.date for row in partitions}
    requested = (end - start).days + 1
    return {"days": len(observed), "requested": requested, "complete": len(observed) == requested,
            "first": min(observed, default=None), "last": max(observed, default=None),
            "exposure_limited_days": sum(row.completeness == "exposure_limit" for row in partitions)}


async def facts(session, model, project_id, start, end, query=None, queries=None):
    columns = [model.date, model.query, model.clicks, model.impressions, model.position]
    if model is GSCKeywordPageDaily:
        columns.append(model.page)
    stmt = select(*columns).where(model.project_id == project_id, model.search_type == "web",
                                  model.date.between(start, end))
    if query is not None:
        stmt = stmt.where(model.query == query)
    if queries is not None:
        if not queries:
            return []
        stmt = stmt.where(model.query.in_(queries))
    return (await session.execute(stmt)).all()


def series(rows, start, end, granularity):
    buckets = defaultdict(list)
    for day in days(start, end):
        buckets[bucket(day, granularity)]
    for row in rows:
        buckets[bucket(row.date, granularity)].append(row)
    return [{"date": day, **metrics(values)} for day, values in buckets.items()]


def landing_pages(rows, start, end, granularity):
    per_page, per_day = defaultdict(list), defaultdict(lambda: defaultdict(int))
    for row in rows:
        per_page[row.page].append(row)
        per_day[row.date][row.page] += row.impressions
    total = sum(row.impressions for row in rows)
    ordered = sorted(per_page.items(), key=lambda item: (-sum(row.impressions for row in item[1]), item[0]))
    pages = [{"page": page, **metrics(values), "share": sum(row.impressions for row in values) / total if total else None,
              "history": series(values, start, end, granularity) if index < 10 else []}
             for index, (page, values) in enumerate(ordered)]
    changes = []
    for day, values in sorted(per_day.items()):
        ranked = sorted(values, key=lambda page: (-values[page], page))
        if values[ranked[0]] and (len(ranked) == 1 or values[ranked[0]] != values[ranked[1]]):
            if not changes or changes[-1]["page"] != ranked[0]:
                changes.append({"date": day, "page": ranked[0]})
    return pages, changes
