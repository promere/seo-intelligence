import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy import case, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.metrics import (
    aggregate_ctr,
    calculate_period_delta,
    calculate_period_pct_change,
)
from app.models.gsc import (
    GSCCountryDaily,
    GSCDeviceDaily,
    GSCKeywordDaily,
    GSCPageDaily,
    GSCPropertyDaily,
    SyncPartition,
)
from app.models.jobs import SyncJob
from app.core.config import settings
from app.services.gsc_sync_service import PHASE1_DATASET_ORDER, finalized_cutoff


async def get_dashboard_kpis(
    session: AsyncSession,
    project_id: uuid.UUID,
    start_date: date,
    end_date: date,
    compare_start: Optional[date] = None,
    compare_end: Optional[date] = None,
) -> Dict[str, Any]:
    """Returns site-level KPIs for the period.

    SOURCE: gsc_property_daily ONLY. Never reconstruct from keyword/page tables.
    """
    cutoff = finalized_cutoff()

    async def _fetch_slice(s_date: date, e_date: date) -> Dict[str, Any]:
        # Aggregate totals from gsc_property_daily
        prop_query = (
            select(
                func.coalesce(func.sum(GSCPropertyDaily.clicks), 0).label("clicks"),
                func.count(GSCPropertyDaily.id).label("observed_days"),
                func.coalesce(func.sum(GSCPropertyDaily.impressions), 0).label("impressions"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                GSCPropertyDaily.position.is_not(None),
                                GSCPropertyDaily.position * GSCPropertyDaily.impressions,
                            ),
                            else_=0.0,
                        )
                    ),
                    0.0,
                ).label("weighted_position_sum"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                GSCPropertyDaily.position.is_not(None),
                                GSCPropertyDaily.impressions,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("position_impressions_sum"),
            )
            .where(
                GSCPropertyDaily.project_id == project_id,
                GSCPropertyDaily.search_type == 'web',
                GSCPropertyDaily.aggregation_type == 'byProperty',
                GSCPropertyDaily.date >= s_date,
                GSCPropertyDaily.date <= e_date,
            )
        )
        prop_result = (await session.execute(prop_query)).first()

        total_clicks = int(prop_result.clicks) if prop_result else 0
        total_impressions = int(prop_result.impressions) if prop_result else 0
        weighted_pos_sum = float(prop_result.weighted_position_sum) if prop_result else 0.0
        pos_impr_sum = int(prop_result.position_impressions_sum) if prop_result else 0

        ctr = aggregate_ctr(total_clicks, total_impressions)
        position = (weighted_pos_sum / pos_impr_sum) if pos_impr_sum > 0 else None

        # Distinct keyword count from gsc_keyword_daily
        kw_query = (
            select(func.count(distinct(GSCKeywordDaily.query)), func.sum(GSCKeywordDaily.clicks))
            .where(
                GSCKeywordDaily.project_id == project_id,
                GSCKeywordDaily.search_type == 'web',
                GSCKeywordDaily.date >= s_date,
                GSCKeywordDaily.date <= e_date,
            )
        )
        keyword_count, disclosed_clicks = (await session.execute(kw_query)).one()

        # Distinct page count from gsc_page_daily
        page_query = (
            select(func.count(distinct(GSCPageDaily.page)))
            .where(
                GSCPageDaily.project_id == project_id,
                GSCPageDaily.search_type == 'web',
                GSCPageDaily.date >= s_date,
                GSCPageDaily.date <= e_date,
            )
        )
        page_count = (await session.execute(page_query)).scalar() or 0

        covered_days = await session.scalar(select(func.count()).select_from(SyncPartition).where(
            SyncPartition.project_id == project_id,
            SyncPartition.dataset_type == "property",
            SyncPartition.search_type == "web",
            SyncPartition.aggregation_type == "byProperty",
            SyncPartition.fetched_at.is_not(None),
            SyncPartition.date.between(s_date, e_date),
        ))
        covered_days = max(covered_days or 0, prop_result.observed_days)
        is_finalized = e_date <= cutoff or covered_days == (e_date - s_date).days + 1

        return {
            "clicks": total_clicks if covered_days else None,
            "impressions": total_impressions if covered_days else None,
            "disclosed_query_clicks": disclosed_clicks,
            "ctr": ctr,
            "position": position,
            "keyword_count": keyword_count,
            "page_count": page_count,
            "start_date": str(s_date),
            "end_date": str(e_date),
            "finalized": is_finalized,
            "covered_days": covered_days or 0,
            "requested_days": (e_date - s_date).days + 1,
        }

    period_data = await _fetch_slice(start_date, end_date)

    comparison_data: Optional[Dict[str, Any]] = None
    deltas: Optional[Dict[str, Any]] = None

    if compare_start and compare_end:
        comparison_data = await _fetch_slice(compare_start, compare_end)
        if all(item["covered_days"] == item["requested_days"] for item in (period_data, comparison_data)):
            deltas = {
                "clicks": calculate_period_delta(
                    float(period_data["clicks"]), float(comparison_data["clicks"])
                ),
                "impressions": calculate_period_delta(
                    float(period_data["impressions"]), float(comparison_data["impressions"])
                ),
                "ctr_pct": calculate_period_pct_change(
                    period_data["ctr"], comparison_data["ctr"]
                ),
                # In SEO rankings, negative position delta indicates improvement (e.g. 5.0 -> 3.0 is -2.0)
                "position": calculate_period_delta(
                    period_data["position"], comparison_data["position"]
                ),
                "keyword_count": calculate_period_delta(
                    float(period_data["keyword_count"]), float(comparison_data["keyword_count"])
                ),
                "page_count": calculate_period_delta(
                    float(period_data["page_count"]), float(comparison_data["page_count"])
                ),
            }

    return {
        "period": period_data,
        "comparison": comparison_data,
        "deltas": deltas,
    }


async def get_clicks_impressions_trend(
    session: AsyncSession,
    project_id: uuid.UUID,
    start_date: date,
    end_date: date,
    granularity: str = "day",
) -> List[Dict[str, Any]]:
    """Returns list of {date, clicks, impressions, ctr, position} from gsc_property_daily."""
    if granularity in ("week", "month"):
        modifiers = ("start of month",) if granularity == "month" else ("-6 days", "weekday 1")
        bucket_col = func.date(GSCPropertyDaily.date, *modifiers).label("trend_bucket")
        query = (
            select(
                bucket_col,
                func.coalesce(func.sum(GSCPropertyDaily.clicks), 0).label("clicks"),
                func.coalesce(func.sum(GSCPropertyDaily.impressions), 0).label("impressions"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                GSCPropertyDaily.position.is_not(None),
                                GSCPropertyDaily.position * GSCPropertyDaily.impressions,
                            ),
                            else_=0.0,
                        )
                    ),
                    0.0,
                ).label("weighted_pos_sum"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                GSCPropertyDaily.position.is_not(None),
                                GSCPropertyDaily.impressions,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("pos_impr_sum"),
            )
            .where(
                GSCPropertyDaily.project_id == project_id,
                GSCPropertyDaily.search_type == 'web',
                GSCPropertyDaily.aggregation_type == 'byProperty',
                GSCPropertyDaily.date >= start_date,
                GSCPropertyDaily.date <= end_date,
            )
            .group_by(bucket_col)
            .order_by(bucket_col.asc())
        )
        result = await session.execute(query)
        items = []
        for row in result.all():
            clks = int(row.clicks)
            impr = int(row.impressions)
            pos_sum = float(row.weighted_pos_sum)
            pos_impr = int(row.pos_impr_sum)
            d_val = row.trend_bucket.date() if isinstance(row.trend_bucket, datetime) else row.trend_bucket
            items.append({
                "date": str(d_val),
                "clicks": clks,
                "impressions": impr,
                "ctr": aggregate_ctr(clks, impr),
                "position": (pos_sum / pos_impr) if pos_impr > 0 else None,
            })
        return items
    else:
        # Default daily
        query = (
            select(
                GSCPropertyDaily.date,
                GSCPropertyDaily.clicks,
                GSCPropertyDaily.impressions,
                GSCPropertyDaily.ctr,
                GSCPropertyDaily.position,
            )
            .where(
                GSCPropertyDaily.project_id == project_id,
                GSCPropertyDaily.search_type == 'web',
                GSCPropertyDaily.aggregation_type == 'byProperty',
                GSCPropertyDaily.date >= start_date,
                GSCPropertyDaily.date <= end_date,
            )
            .order_by(GSCPropertyDaily.date.asc())
        )
        result = await session.execute(query)
        return [
            {
                "date": str(row.date),
                "clicks": row.clicks,
                "impressions": row.impressions,
                "ctr": row.ctr,
                "position": row.position,
            }
            for row in result.all()
        ]


async def get_device_distribution(
    session: AsyncSession,
    project_id: uuid.UUID,
    start_date: date,
    end_date: date,
) -> List[Dict[str, Any]]:
    """Returns list of {device, clicks, impressions} from gsc_device_daily."""
    query = (
        select(
            GSCDeviceDaily.device,
            func.coalesce(func.sum(GSCDeviceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(GSCDeviceDaily.impressions), 0).label("impressions"),
        )
        .where(
            GSCDeviceDaily.project_id == project_id,
                GSCDeviceDaily.search_type == 'web',
            GSCDeviceDaily.date >= start_date,
            GSCDeviceDaily.date <= end_date,
        )
        .group_by(GSCDeviceDaily.device)
        .order_by(func.sum(GSCDeviceDaily.clicks).desc())
    )
    result = await session.execute(query)
    return [
        {
            "device": row.device,
            "clicks": int(row.clicks),
            "impressions": int(row.impressions),
        }
        for row in result.all()
    ]


async def get_country_distribution(
    session: AsyncSession,
    project_id: uuid.UUID,
    start_date: date,
    end_date: date,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Returns top N countries by clicks from gsc_country_daily."""
    query = (
        select(
            GSCCountryDaily.country,
            func.coalesce(func.sum(GSCCountryDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(GSCCountryDaily.impressions), 0).label("impressions"),
        )
        .where(
            GSCCountryDaily.project_id == project_id,
                GSCCountryDaily.search_type == 'web',
            GSCCountryDaily.date >= start_date,
            GSCCountryDaily.date <= end_date,
        )
        .group_by(GSCCountryDaily.country)
        .order_by(func.sum(GSCCountryDaily.clicks).desc(), func.sum(GSCCountryDaily.impressions).desc())
        .limit(limit)
    )
    result = await session.execute(query)
    return [
        {
            "country": row.country,
            "clicks": int(row.clicks),
            "impressions": int(row.impressions),
        }
        for row in result.all()
    ]


async def get_position_distribution(
    session: AsyncSession,
    project_id: uuid.UUID,
    start_date: date,
    end_date: date,
) -> Dict[str, int]:
    """Returns keyword counts by position bucket over the period.

    Uses impression-weighted average position per keyword over the period.
    Returns: {'1-3': N, '4-10': N, '11-20': N, '21-50': N, '51-100': N, '100+': N}
    Labelled as Search Console average-position categories.
    """
    # CTE to compute average position per keyword across the period
    keyword_avg_subquery = (
        select(
            GSCKeywordDaily.query,
            case(
                (
                    func.sum(
                        case(
                            (GSCKeywordDaily.position.is_not(None), GSCKeywordDaily.impressions),
                            else_=0,
                        )
                    ) > 0,
                    func.sum(
                        case(
                            (
                                GSCKeywordDaily.position.is_not(None),
                                GSCKeywordDaily.position * GSCKeywordDaily.impressions,
                            ),
                            else_=0.0,
                        )
                    )
                    / func.sum(
                        case(
                            (GSCKeywordDaily.position.is_not(None), GSCKeywordDaily.impressions),
                            else_=0,
                        )
                    ),
                ),
                else_=None,
            ).label("avg_pos"),
        )
        .where(
            GSCKeywordDaily.project_id == project_id,
                GSCKeywordDaily.search_type == 'web',
            GSCKeywordDaily.date >= start_date,
            GSCKeywordDaily.date <= end_date,
        )
        .group_by(GSCKeywordDaily.query)
        .subquery()
    )

    bucket_query = select(
        func.count(
            case((keyword_avg_subquery.c.avg_pos <= 3.0, 1))
        ).label("b_1_3"),
        func.count(
            case(
                (
                    (keyword_avg_subquery.c.avg_pos > 3.0)
                    & (keyword_avg_subquery.c.avg_pos <= 10.0),
                    1,
                )
            )
        ).label("b_4_10"),
        func.count(
            case(
                (
                    (keyword_avg_subquery.c.avg_pos > 10.0)
                    & (keyword_avg_subquery.c.avg_pos <= 20.0),
                    1,
                )
            )
        ).label("b_11_20"),
        func.count(
            case(
                (
                    (keyword_avg_subquery.c.avg_pos > 20.0)
                    & (keyword_avg_subquery.c.avg_pos <= 50.0),
                    1,
                )
            )
        ).label("b_21_50"),
        func.count(
            case(
                (
                    (keyword_avg_subquery.c.avg_pos > 50.0)
                    & (keyword_avg_subquery.c.avg_pos <= 100.0),
                    1,
                )
            )
        ).label("b_51_100"),
        func.count(
            case((keyword_avg_subquery.c.avg_pos > 100.0, 1))
        ).label("b_100_plus"),
    )

    result = (await session.execute(bucket_query)).first()

    return {
        "1-3": int(result.b_1_3) if result else 0,
        "4-10": int(result.b_4_10) if result else 0,
        "11-20": int(result.b_11_20) if result else 0,
        "21-50": int(result.b_21_50) if result else 0,
        "51-100": int(result.b_51_100) if result else 0,
        "100+": int(result.b_100_plus) if result else 0,
    }


async def get_data_freshness(
    session: AsyncSession,
    project_id: uuid.UUID,
) -> Dict[str, Any]:
    """Returns sync status info:

    {
        'latest_data_date': 'YYYY-MM-DD' | None,
        'finalized_through': 'YYYY-MM-DD' | None,  # 3 days before today
        'last_sync_at': datetime | None,
        'has_preliminary_data': bool,
        'historical_sync_progress': {
            'total_partitions': int,
            'complete_partitions': int,
            'pct_complete': float,
            'is_running': bool,
        } | None
    }
    """
    cutoff = finalized_cutoff()

    # 1. Latest data date from gsc_property_daily
    max_date_query = select(func.max(GSCPropertyDaily.date)).where(
        GSCPropertyDaily.project_id == project_id,
        GSCPropertyDaily.search_type == "web",
        GSCPropertyDaily.aggregation_type == "byProperty",
    )
    latest_date_val = (await session.execute(max_date_query)).scalar()

    # 2. Last successful sync timestamp
    last_sync_query = (
        select(func.max(SyncJob.completed_at))
        .where(
            SyncJob.project_id == project_id,
            SyncJob.status == "completed",
        )
    )
    last_sync_at = (await session.execute(last_sync_query)).scalar()

    has_preliminary = False

    # Historical progress uses the requested date range, including untouched dates.
    historical = await session.scalar(select(SyncJob).where(
        SyncJob.project_id == project_id,
        SyncJob.job_type == "historical",
    ).order_by(SyncJob.created_at.desc()).limit(1))

    historical_progress: Optional[Dict[str, Any]] = None
    if historical and {"start_date", "end_date"} <= historical.metadata_.keys():
        first = date.fromisoformat(historical.metadata_["start_date"])
        last = date.fromisoformat(historical.metadata_["end_date"])
        search_types = settings.gsc_sync_search_types
        total = ((last - first).days + 1) * len(search_types) * len(PHASE1_DATASET_ORDER)
        complete = await session.scalar(select(func.count()).select_from(SyncPartition).where(
            SyncPartition.project_id == project_id,
            SyncPartition.date.between(first, last),
            SyncPartition.dataset_type.in_(PHASE1_DATASET_ORDER),
            SyncPartition.search_type.in_(search_types),
            SyncPartition.status == "complete",
            SyncPartition.aggregation_type.is_not(None),
        ))
        historical_progress = {
            "total_partitions": total,
            "complete_partitions": complete,
            "pct_complete": round(100 * complete / total, 2) if total > 0 else 0.0,
            "is_running": historical.status in {"running", "pending"},
        }

    return {
        "latest_data_date": str(latest_date_val) if latest_date_val else None,
        "finalized_through": str(max(cutoff, latest_date_val or cutoff)),
        "last_sync_at": last_sync_at.isoformat() if last_sync_at else None,
        "has_preliminary_data": has_preliminary,
        "historical_sync_progress": historical_progress,
    }
