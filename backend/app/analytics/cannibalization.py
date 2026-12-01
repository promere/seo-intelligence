"""Conservative evidence scoring using only disclosed query/page facts."""
from collections import defaultdict
from urllib.parse import urlsplit

from pydantic import BaseModel, Field

from app.analytics.keywords import bucket, days, metrics


class ConfidenceWeights(BaseModel):
    pages: float = Field(10, ge=0, le=100)
    fragmentation: float = Field(20, ge=0, le=100)
    switches: float = Field(20, ge=0, le=100)
    overlap: float = Field(15, ge=0, le=100)
    sample: float = Field(10, ge=0, le=100)
    deterioration: float = Field(10, ge=0, le=100)
    preferred: float = Field(10, ge=0, le=100)
    url_similarity: float = Field(5, ge=0, le=100)


class CannibalizationConfig(BaseModel):
    min_query_impressions: int = Field(150, ge=2)
    min_page_impressions: int = Field(25, ge=1)
    min_page_share: float = Field(.15, gt=0, le=.5)
    min_observed_days: int = Field(5, ge=2, le=183)
    min_switches: int = Field(2, ge=1)
    min_overlap_days: int = Field(3, ge=1)
    stronger_score: int = Field(70, ge=1, le=100)
    weights: ConfidenceWeights = Field(default_factory=ConfidenceWeights)


def preferred_for(assignments, query, groups, end):
    eligible = [item for item in assignments if item.effective_date <= end and
                (item.scope == "keyword" and item.target == query or item.scope == "group" and item.target in groups)]
    if not eligible:
        return None
    return max(eligible, key=lambda item: (item.scope == "keyword",item.effective_date,item.created_at,str(item.id))).page or None


def dominant(by_page, mode):
    values = {}
    for page, entries in by_page.items():
        total = metrics(entries)
        value = total[mode]
        if value is not None and value > 0:
            values[page] = -value if mode == "position" else value
    if not values:
        return None, "no evidence"
    peak = max(values.values())
    winners = [page for page, value in values.items() if abs(value-peak)<1e-9]
    return (winners[0], "dominant") if len(winners)==1 else (None, "tie")


def url_pattern(first,second):
    a,b=urlsplit(first),urlsplit(second)
    segments=[path.strip("/").split("/") for path in (a.path,b.path)]
    return a.hostname==b.hostname and bool(segments[0][0]) and len(segments[0])>1 and segments[0][0]==segments[1][0]


def finding(query, rows, start, end, granularity, mode, cfg, complete, preferred=None, group_names=(), detail=False):
    pages, windows, daily = defaultdict(list), defaultdict(lambda: defaultdict(list)), defaultdict(set)
    for row in rows:
        pages[row.page].append(row)
        windows[bucket(row.date,granularity)][row.page].append(row)
        if row.impressions:
            daily[row.date].add(row.page)
    total=metrics(rows)
    volume=total["impressions"] or 0
    impressions=[]
    for page, items in pages.items():
        values=metrics(items)
        impressions.append({"page":page, **values, "impression_share":values["impressions"]/volume if volume else None,
                            "click_share":values["clicks"]/total["clicks"] if total["clicks"] else None,
                            "days":len({row.date for row in items})})
    impressions.sort(key=lambda item:(-item["impressions"],item["page"]))
    competing=[item for item in impressions if item["impressions"]>=cfg.min_page_impressions
               and (item["impression_share"] or 0)>=cfg.min_page_share]
    rivals={item["page"] for item in competing}
    overlap=sum(len(active & rivals)>=2 for active in daily.values())
    timeline=[]
    switches, settled, switched_rates, stable_rates=0,None,[],[]
    for day in sorted({bucket(day,granularity) for day in days(start,end)}):
        entries=windows.get(day,{})
        lead, state=dominant(entries,mode)
        qualified, _=dominant({key:items for key,items in entries.items() if key in rivals},mode)
        changed=settled is not None and qualified is not None and settled!=qualified
        if changed:
            switches+=1
        if qualified:
            settled=qualified
        all_metrics=metrics([row for values in entries.values() for row in values])
        if all_metrics["ctr"] is not None and qualified:
            (switched_rates if changed else stable_rates).append((all_metrics["clicks"],all_metrics["impressions"]))
        timeline.append({"date":day,"dominant":lead,"state":state,"changed":changed,"totals":all_metrics,
                         "pages":{name:metrics(values) for name,values in entries.items()} if detail else {}})
    dominant_page,_=dominant(pages,mode)
    decisive=[item["dominant"] for item in timeline if item["dominant"]]
    persistence=max((decisive.count(name) for name in set(decisive)),default=0)/len(decisive) if decisive else None
    conflict=bool(preferred and dominant_page and dominant_page!=preferred)
    fragmentation=1-(impressions[0]["impression_share"] or 0) if volume else 0
    click_fragmentation=1-max(item["click_share"] or 0 for item in impressions) if total["clicks"] else None
    deterioration=None
    if len(switched_rates)>=2 and len(stable_rates)>=2:
        def rate(values):
            return sum(item[0] for item in values)/sum(item[1] for item in values)
        deterioration=rate(switched_rates)-rate(stable_rates)
    similar=any(url_pattern(competing[0]["page"],item["page"]) for item in competing[1:]) if competing else False
    sample=complete and volume>=cfg.min_query_impressions and len(daily)>=cfg.min_observed_days
    evidence=len(competing)>=2 and overlap>=cfg.min_overlap_days and (switches>=cfg.min_switches or conflict)
    components={"pages":min(1,max(0,len(competing)-1)/2),"fragmentation":min(1,fragmentation*2),
        "switches":min(1,switches/(cfg.min_switches*2)),"overlap":min(1,overlap/(cfg.min_overlap_days*2)),
        "sample":min(1,volume/(cfg.min_query_impressions*3)),"deterioration":min(1,max(0,-(deterioration or 0))/.02),
        "preferred":int(conflict),"url_similarity":int(similar)}
    weights=cfg.weights.model_dump()
    denominator=sum(weights.values()) or 1
    scores={key:round(value*weights[key]/denominator*100,3) for key,value in components.items()}
    score=round(sum(scores.values()),2) if sample else None
    status="Insufficient evidence" if not sample else "Normal multi-page visibility"
    if sample and evidence:
        status="Stronger evidence" if score>=cfg.stronger_score else "Potential cannibalization"
    return {"query":query,"totals":total,"pages":impressions,"groups":group_names,"dominant":dominant_page,
            "preferred":preferred,"preferred_conflict":conflict,"overlap_days":overlap,"observed_days":len(daily),
            "switches":switches,"persistence":persistence,"fragmentation":fragmentation,"click_fragmentation":click_fragmentation,
            "status":status,"score":score,"contributions":scores,"timeline":timeline if detail else [],
            "switch_ctr_difference":deterioration,"similar_url_patterns":similar,"competing_pages":len(competing),
            "investigation":"Review whether the disclosed landing pages serve distinct audiences or search intents and whether a primary destination should be preferred."}
