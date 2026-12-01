"""Canonical metric calculations for Search Console data.

Calculations implemented here follow canonical search analytics invariants:
1. Never average individual CTR values. Always sum clicks and impressions across
   the entire slice and calculate total_clicks / total_impressions.
2. Never take simple arithmetic averages of positions across keywords or dates.
   Positions must be weighted by impressions to reflect actual visibility.
"""

from dataclasses import dataclass
from typing import List, Optional


@dataclass
class MetricRow:
    clicks: int
    impressions: int
    ctr: Optional[float] = None
    position: Optional[float] = None


def aggregate_ctr(total_clicks: int, total_impressions: int) -> Optional[float]:
    """Calculate CTR as clicks / impressions.

    IMPORTANT: Never average individual CTR values. Averaging per-row CTRs
    gives incorrect results because rows have different impression volumes.
    Always sum clicks and impressions first, then divide.

    Returns None if impressions is 0 (undefined, not zero CTR).
    """
    if not total_impressions or total_impressions <= 0:
        return None
    return total_clicks / total_impressions


def impression_weighted_position(rows: List[MetricRow]) -> Optional[float]:
    """Calculate average position weighted by impressions.

    IMPORTANT: Arithmetic average of positions is incorrect because it gives
    equal weight to keywords with 1 impression and keywords with 10,000.
    Use impression-weighted average to reflect actual search performance.

    Only valid for non-overlapping, comparable rows from the same aggregation.
    Returns None if total impressions is 0.
    """
    valid_rows = [r for r in rows if r.position is not None and r.impressions > 0]
    total_impressions = sum(r.impressions for r in valid_rows)
    if not total_impressions:
        return None

    weighted_sum = sum(r.position * r.impressions for r in valid_rows)
    return weighted_sum / total_impressions


def calculate_period_delta(
    current: Optional[float],
    previous: Optional[float],
) -> Optional[float]:
    """Calculate absolute change between periods.

    Returns None if either value is None (can't compare).
    """
    if current is None or previous is None:
        return None
    return current - previous


def calculate_period_pct_change(
    current: Optional[float],
    previous: Optional[float],
) -> Optional[float]:
    """Calculate percentage change between periods.

    Returns None if either is None or previous is 0 (undefined).
    """
    if current is None or previous is None or previous == 0:
        return None
    return (current - previous) / previous * 100.0


def position_bucket(position: Optional[float]) -> str:
    """Classify a Search Console average position into a display bucket.

    These are Search Console average-position categories, NOT independently
    verified Google rankings. A keyword can be in bucket '1-3' because its
    average observed position across the period was between 1 and 3.
    """
    if position is None or position <= 0:
        return "no_data"
    if position <= 3.0:
        return "1-3"
    if position <= 10.0:
        return "4-10"
    if position <= 20.0:
        return "11-20"
    if position <= 50.0:
        return "21-50"
    if position <= 100.0:
        return "51-100"
    return "100+"
