"""Empirical peer CTR and auditable opportunity calculations."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from math import floor, log1p

from pydantic import BaseModel, Field

from app.analytics.keywords import classify, group_matches, metrics

BUCKETS = ((1, "1"), (2, "2"), (3, "3"), (5, "4–5"), (10, "6–10"), (15, "11–15"),
           (20, "16–20"), (30, "21–30"), (50, "31–50"), (float("inf"), "51+"))
BRANDS = ("branded", "non-branded")
INVESTIGATIONS = {
    "low_ctr": "Review the title and snippet for relevance to the disclosed query.",
    "first_page": "Review the page’s relevance, content coverage and internal links.",
    "top_three": "Review page relevance and internal links for this query.",
    "zero_click": "Check whether the result and its snippet address the query.",
    "growing": "Review whether additional content or optimization serves the growing query.",
    "declining": "Investigate the observed change before making page changes.",
    "strategic": "Review the query against the priority recorded in the watchlist.",
}


class Weights(BaseModel):
    volume: float = Field(25, ge=0, le=100)
    ctr_gap: float = Field(30, ge=0, le=100)
    position: float = Field(15, ge=0, le=100)
    movement: float = Field(15, ge=0, le=100)
    importance: float = Field(15, ge=0, le=100)


class OpportunityConfig(BaseModel):
    benchmark_days: int = Field(90, ge=7, le=365)
    minimum_benchmark_days: int = Field(14, ge=1, le=365)
    minimum_coverage: float = Field(.75, gt=0, le=1)
    benchmark_impressions: int = Field(500, ge=1)
    benchmark_observations: int = Field(25, ge=2)
    benchmark_queries: int = Field(10, ge=3)
    max_query_share: float = Field(.35, ge=.05, le=.5)
    minimum_impressions: int = Field(100, ge=1)
    minimum_observations: int = Field(3, ge=2)
    low_ctr_gap: float = Field(.01, gt=0, le=1)
    first_page_min: float = Field(8, ge=1)
    first_page_max: float = Field(20, ge=1)
    top_three_min: float = Field(4, ge=1)
    top_three_max: float = Field(10, ge=1)
    zero_click_impressions: int = Field(200, ge=1)
    minimum_impression_change: int = Field(30, ge=1)
    minimum_click_change: int = Field(3, ge=1)
    movement_fraction: float = Field(.25, gt=0, le=1)
    decline_ctr_points: float = Field(.01, gt=0, le=1)
    decline_position: float = Field(2, gt=0)
    strategic_importance: int = Field(4, ge=1, le=5)
    high_priority: int = Field(65, ge=0, le=100)
    weights: Weights = Field(default_factory=Weights)


def position_bucket(position):
    if position is None or position < 1:
        return None
    index = floor(position + .5)
    return next(name for upper, name in BUCKETS if index <= upper)


@dataclass
class Count:
    clicks: int = 0
    impressions: int = 0
    observations: int = 0

    def add(self, row):
        self.clicks += row.clicks
        self.impressions += row.impressions
        self.observations += 1


class PeerBenchmarks:
    """Weighted CTR after excluding the target and testing peer concentration."""

    def __init__(self, rows, brands, coverage, config):
        self.config = config
        self.coverage = coverage
        pools = defaultdict(lambda: defaultdict(Count))
        for row in rows:
            label = position_bucket(row.position)
            if label is None or row.impressions <= 0:
                continue
            pools[(label, "all")][row.query].add(row)
            brand = brands.get(row.query)
            if brand in BRANDS:
                pools[(label, brand)][row.query].add(row)
        self.pools = {}
        for key, queries in pools.items():
            total = Count()
            for value in queries.values():
                total.clicks += value.clicks
                total.impressions += value.impressions
                total.observations += value.observations
            largest = sorted(queries, key=lambda name: queries[name].impressions, reverse=True)[:2]
            self.pools[key] = (queries, total, largest)

    def sample(self, label, segment, exclude=None):
        queries, total, largest = self.pools.get((label, segment), ({}, Count(), []))
        removed = queries.get(exclude, Count())
        impressions = total.impressions - removed.impressions
        observations = total.observations - removed.observations
        distinct = len(queries) - int(exclude in queries)
        largest_remaining = next((queries[name].impressions for name in largest if name != exclude), 0)
        concentration = largest_remaining / impressions if impressions else None
        cfg = self.config
        if (self.coverage["days"] < cfg.minimum_benchmark_days or
                self.coverage["days"] < self.coverage["requested"] * cfg.minimum_coverage or
                self.coverage["exposure_limited_days"]):
            reason = "Insufficient finalized benchmark coverage."
        elif impressions < cfg.benchmark_impressions or observations < cfg.benchmark_observations or distinct < cfg.benchmark_queries:
            reason = "Insufficient peer impressions, observations, or distinct queries."
        elif concentration is not None and concentration > cfg.max_query_share:
            reason = "One query accounts for too much of the peer sample."
        else:
            reason = None
        return {
            "bucket": label, "segment": segment, "ctr": (total.clicks - removed.clicks) / impressions if reason is None else None,
            "impressions": impressions, "observations": observations, "queries": distinct,
            "largest_query_share": concentration, "reliable": reason is None, "reason": reason,
            "excluded_observations": removed.observations,
        }

    def candidate(self, position, brand, query):
        label = position_bucket(position)
        if brand in BRANDS:
            segmented = self.sample(label, brand, query)
            if segmented["reliable"]:
                return segmented
        result = self.sample(label, "all", query)
        if brand in BRANDS:
            result["fallback"] = segmented["reason"]
        return result

    def curve(self):
        return {segment: [self.sample(label, segment) for _, label in BUCKETS] for segment in ("all", *BRANDS)}


def has_coverage(coverage):
    return coverage["complete"] and not coverage["exposure_limited_days"]


def by_query(rows):
    result = defaultdict(list)
    for row in rows:
        result[row.query].append(row)
    return result


def opportunity_score(components, weights):
    possible = sum(weights.values())
    contributions = {key: round(components[key] * weight * 100 / possible, 3)
                     if possible else 0 for key, weight in weights.items()}
    return round(sum(contributions.values()), 2), contributions


def movement(current, previous, current_start, previous_start, period_days, cfg):
    """Require coherent impression direction in both halves for growth."""
    if len(current) < cfg.minimum_observations or len(previous) < cfg.minimum_observations:
        return {}, False, False
    now, before = metrics(current), metrics(previous)
    if min(now["impressions"], before["impressions"]) < cfg.minimum_impressions:
        return {}, False, False
    delta = {name: now[name] - before[name] if now[name] is not None and before[name] is not None else None
             for name in ("impressions", "clicks", "ctr", "position")}
    half = timedelta(days=period_days // 2)
    gain = delta["impressions"] / before["impressions"]
    first_now = sum(row.impressions for row in current if row.date < current_start + half)
    first_before = sum(row.impressions for row in previous if row.date < previous_start + half)
    sustained = first_now > first_before and now["impressions"] - first_now > before["impressions"] - first_before
    growing = gain >= cfg.movement_fraction and delta["impressions"] >= cfg.minimum_impression_change and sustained
    declining = (gain <= -cfg.movement_fraction and delta["impressions"] <= -cfg.minimum_impression_change or
                 delta["clicks"] <= -cfg.minimum_click_change and before["clicks"] > 0
                 and -delta["clicks"] / before["clicks"] >= cfg.movement_fraction or
                 delta["ctr"] is not None and before["clicks"] >= cfg.minimum_click_change
                 and delta["ctr"] <= -cfg.decline_ctr_points or
                 delta["position"] is not None and delta["position"] >= cfg.decline_position)
    return delta, growing, declining


def calculate_opportunities(*, period, previous_period, training, coverage, rows, previous, history,
                            page_rows, page_history, profiles, groups, brand_terms, config):
    cfg = config
    classifications = {query: classify(query, brand_terms, profiles.get(query))
                       for query in {row.query for dataset in (rows, history, page_history) for row in dataset}}
    brands = {query: value["brand"] for query, value in classifications.items()}
    benchmark = PeerBenchmarks(history, brands, coverage["benchmark"], cfg)
    page_benchmark = PeerBenchmarks(page_history, brands, coverage["page_benchmark"], cfg)
    current_groups, previous_groups = by_query(rows), by_query(previous)
    keywords = []
    for query, observations in current_groups.items():
        values = metrics(observations)
        if values["impressions"] < cfg.minimum_impressions or len(observations) < cfg.minimum_observations:
            continue
        position = values["position"]
        peer = benchmark.candidate(position, brands[query], query)
        usable_estimate = has_coverage(coverage["evaluation"]) and peer["reliable"]
        gap = max(0, peer["ctr"] - values["ctr"]) if peer["reliable"] else None
        reasons = []
        if usable_estimate and gap >= cfg.low_ctr_gap:
            reasons.append("low_ctr")
        if position is not None:
            if cfg.first_page_min <= position <= cfg.first_page_max:
                reasons.append("first_page")
            if cfg.top_three_min <= position <= cfg.top_three_max:
                reasons.append("top_three")
        if has_coverage(coverage["evaluation"]) and values["clicks"] == 0 and values["impressions"] >= cfg.zero_click_impressions:
            reasons.append("zero_click")
        delta = {}
        if has_coverage(coverage["evaluation"]) and has_coverage(coverage["comparison"]):
            delta, growing, declining = movement(observations, previous_groups.get(query, []), period[0],
                                                 previous_period[0], (period[1] - period[0]).days + 1, cfg)
            if growing:
                reasons.append("growing")
            if declining:
                reasons.append("declining")
        profile = profiles.get(query)
        importance = profile.importance if profile and profile.tracked else 0
        if importance >= cfg.strategic_importance:
            reasons.append("strategic")
        if not reasons:
            continue
        components = {
            "volume": min(1, log1p(values["impressions"] / cfg.minimum_impressions) / log1p(20)),
            "ctr_gap": min(1, gap / (3 * cfg.low_ctr_gap)) if usable_estimate else 0,
            "position": max(0, 1 - abs(position - 8) / 15) if position is not None else 0,
            "movement": 1 if "growing" in reasons or "declining" in reasons else 0,
            "importance": importance / 5,
        }
        score, contributions = opportunity_score(components, cfg.weights.model_dump())
        matched = [group.name for group in groups if group_matches(query, group, classifications[query])]
        keywords.append({
            "query": query, **values, "observations": len(observations), "brand": brands[query], "score": score,
            "score_components": contributions, "categories": reasons, "comparison_delta": delta,
            "benchmark": peer, "additional_clicks": round(values["impressions"] * gap, 6) if usable_estimate else None,
            "groups": matched, "investigations": [INVESTIGATIONS[item] for item in reasons],
        })
    keywords.sort(key=lambda item: (-item["score"], -item["impressions"], item["query"]))
    opportunities = {item["query"]: item for item in keywords}
    pages = page_opportunities(page_rows, opportunities, page_benchmark, brands, coverage["pages"], cfg)
    return {
        "version": 1, "period": period, "comparison_period": previous_period, "benchmark_period": training,
        "coverage": coverage, "config": cfg.model_dump(), "curve": benchmark.curve(),
        "keywords": keywords, "pages": pages,
    }


def page_opportunities(rows, opportunities, benchmark, brands, coverage, cfg):
    per_page = defaultdict(lambda: defaultdict(list))
    for row in rows:
        per_page[row.page][row.query].append(row)
    pages = []
    for page, queries in per_page.items():
        associated = []
        group_impressions = defaultdict(int)
        for query, facts in queries.items():
            if query not in opportunities:
                continue
            item = opportunities[query]
            values = metrics(facts)
            peer = benchmark.candidate(values["position"], brands.get(query), query)
            reliable = peer["reliable"] and has_coverage(coverage) and values["ctr"] is not None
            additional = max(0, peer["ctr"] - values["ctr"]) * values["impressions"] if reliable else None
            associated.append({"query": query, **values, "additional_clicks": additional,
                               "benchmark": peer, "keyword_score": item["score"]})
            for group in item["groups"]:
                group_impressions[group] += values["impressions"]
        if not associated:
            continue
        estimates = [item["additional_clicks"] for item in associated if item["additional_clicks"] is not None]
        impressions = sum(item["impressions"] for item in associated)
        score = sum(item["keyword_score"] * item["impressions"] for item in associated) / impressions if impressions else 0
        totals = metrics([row for values in queries.values() for row in values])
        pages.append({
            "page": page, **totals,
            "keywords": sorted(associated, key=lambda item: (-item["impressions"], item["query"])),
            "estimated_keywords": len(estimates), "additional_clicks": round(sum(estimates), 6) if estimates else None,
            "ctr_lift": sum(estimates) / totals["impressions"] if estimates and totals["impressions"] else None,
            "score": round(score, 2), "high_priority_keywords": sum(item["keyword_score"] >= cfg.high_priority for item in associated),
            "dominant_group": min(group_impressions, key=lambda group: (-group_impressions[group], group)) if group_impressions else None,
            "investigation": "Review this landing page against its disclosed opportunity queries and compare its observed result snippet.",
        })
    return sorted(pages, key=lambda item: (-item["score"], item["page"]))
