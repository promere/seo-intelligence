"""Coverage-aware trend statistics on compatible daily Search Console facts."""
from collections import defaultdict
from datetime import date, timedelta
from math import sqrt
from statistics import mean

from pydantic import BaseModel, Field

from app.analytics.keywords import days, metrics

METRICS = ("clicks", "impressions", "ctr", "position")


class TrendConfig(BaseModel):
    minimum_observations: int = Field(4, ge=2, le=90)
    minimum_impressions: int = Field(100, ge=1)
    minimum_click_baseline: int = Field(5, ge=1)
    relative_change: float = Field(.15, gt=0, le=1)
    position_change: float = Field(1, gt=0, le=50)
    ctr_change: float = Field(.005, gt=0, le=1)
    volatile_residual: float = Field(.55, gt=0, le=3)
    minimum_persistence: float = Field(.55, ge=.5, le=1)


def regression(points):
    if len(points) < 3:
        return None
    x, y = zip(*points)
    x_mean, y_mean = mean(x), mean(y)
    denominator = sum((value - x_mean) ** 2 for value in x)
    if not denominator:
        return None
    slope = sum((a - x_mean) * (b - y_mean) for a, b in points) / denominator
    intercept = y_mean - slope * x_mean
    residual = sum((b - (intercept + slope * a)) ** 2 for a, b in points)
    variation = sum((b - y_mean) ** 2 for b in y)
    deviations = [b - a for a, b in zip(y, y[1:]) if b != a]
    persistence = (sum((d > 0) == (slope > 0) for d in deviations) / len(deviations)) if deviations and slope else .5
    magnitude = abs(y_mean)
    return {"slope": slope, "intercept": intercept, "normalized_slope": slope / magnitude if magnitude else None,
            "r_squared": max(0, 1 - residual / variation) if variation else 0,
            "persistence": persistence, "residual": sqrt(residual / len(y)),
            "relative_residual": sqrt(residual / len(y)) / magnitude if magnitude else None,
            "cv": sqrt(variation / len(y)) / magnitude if magnitude else None}


def decomposition(current, previous):
    if any(period[key] is None for period in (current, previous) for key in ("impressions", "ctr", "clicks")):
        return None
    a, b = current, previous
    impression = (a["impressions"] - b["impressions"]) * (a["ctr"] + b["ctr"]) / 2
    ctr = (a["ctr"] - b["ctr"]) * (a["impressions"] + b["impressions"]) / 2
    return {"impressions": impression, "ctr": ctr, "net": a["clicks"] - b["clicks"]}


def daily_series(rows, start, end, rolling, average, available):
    at_date = defaultdict(list)
    for row in rows:
        at_date[row.date].append(row)
    result = []
    for day in days(start, end):
        window = list(days(day - timedelta(days=rolling - 1), day))
        rolling_value = metrics([row for d in window for row in at_date[d]]) if all(d in available for d in window) else metrics([])
        if average:
            for key in ("clicks", "impressions"):
                if rolling_value[key] is not None:
                    # Use observed days so undisclosed daily observations do not become zeros.
                    rolling_value[key] /= sum(bool(at_date[d]) for d in window)
        result.append({"date": day, "raw": metrics(at_date[day]), "rolling": rolling_value, "covered": day in available})
    return result


def compare(current, previous, current_days, previous_days, complete, first, start, cfg):
    now, before = metrics(current), metrics(previous)
    sufficient = (complete and min(len(current_days),len(previous_days)) >= cfg.minimum_observations
                  and min(now["impressions"] or 0,before["impressions"] or 0) >= cfg.minimum_impressions)
    result = {}
    for key in METRICS:
        stat = regression([((day-start).days, values[key]) for day,values in sorted(current_days.items()) if values[key] is not None])
        delta = now[key]-before[key] if sufficient and now[key] is not None and before[key] is not None else None
        floor = {"clicks":cfg.minimum_click_baseline,"impressions":cfg.minimum_impressions,"ctr":.001,"position":1}[key]
        relative = delta/before[key] if delta is not None and before[key] >= floor else None
        label, strength = "Insufficient data", None
        if complete and not current and previous:
            label = "No recent observations"
        elif (complete and first and first >= start and not previous and len(current_days) >= cfg.minimum_observations
              and (now["impressions"] or 0) >= cfg.minimum_impressions):
            label = "Newly observed"
        elif delta is not None:
            signed = -delta if key == "position" else delta
            threshold = cfg.position_change if key == "position" else cfg.ctr_change if key == "ctr" else max(floor, before[key]*cfg.relative_change)
            strength = min(100, round(abs(signed)/threshold*35))
            if stat and (stat["relative_residual"] or 0) >= cfg.volatile_residual and stat["persistence"] < cfg.minimum_persistence:
                label = "Volatile"
            elif abs(signed) < threshold:
                label = "Stable"
            elif signed > 0:
                if key == "impressions" and stat and stat["slope"] > 0 and stat["persistence"] >= cfg.minimum_persistence and stat["r_squared"] >= .25 and signed >= 2*threshold:
                    label = "Emerging"
                else:
                    label = "Strongly improving" if signed >= 2*threshold else "Improving"
            else:
                label = "Strongly declining" if -signed >= 2*threshold else "Declining"
        result[key] = {"current":now[key],"previous":before[key],"change":delta,"relative":relative,
                       "classification":label,"strength":strength,"regression":stat,
                       "reliable":delta is not None}
    return result, decomposition(now,before) if sufficient else None


def diagnostics(comparison, effects):
    c, i, r, p = [comparison[key]["change"] for key in METRICS]
    if any(value is None for value in (c,i,r,p)):
        return []
    patterns = [
        (i>0 and r<0, "Impressions increased while CTR declined", "Review changes in the disclosed query mix and result snippets."),
        (p<0 and c<0, "Observed position improved while clicks declined", "Compare the impression and CTR effects before drawing conclusions."),
        (p>0 and i>0, "Observed position worsened while impressions increased", "Check whether new queries account for a larger share of observations."),
        (comparison["impressions"]["classification"]=="Stable" and r>0, "CTR improved while impressions remained stable", "Review the query mix and recorded snippet changes."),
        (c<0 and p>0, "Clicks declined alongside worsening observed position", "Review which disclosed queries and pages contributed to the changes."),
        (c<0 and comparison["position"]["classification"]=="Stable", "Clicks declined while observed position remained stable", "Compare impression and CTR effects."),
        (i>0 and c<=0,"Visibility increased without click growth","Review whether CTR fell for the highest-impression observations."),
    ]
    if effects and c>0:
        key=max(("ctr","impressions"),key=effects.get)
        patterns.append((True,f"Click growth had a larger arithmetic {key} effect","Inspect the corresponding metric for query and page changes."))
    return [{"evidence":label,"investigate":suggestion} for match,label,suggestion in patterns if match]
