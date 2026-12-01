import uuid
from datetime import datetime
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.dashboard import (
    get_clicks_impressions_trend,
    get_country_distribution,
    get_dashboard_kpis,
    get_data_freshness,
    get_device_distribution,
    get_position_distribution,
)
from app.core.database import get_db
from app.repositories.project_repo import ProjectRepository
from app.schemas.dashboard import (
    ComparisonDeltas,
    CountryDistributionItem,
    DashboardResponse,
    DataFreshness,
    DeviceDistributionItem,
    HistoricalProgress,
    KpisData,
    PeriodKpi,
    TrendItem,
)

router = APIRouter(prefix="/projects/{project_id}/dashboard", tags=["dashboard"])

DASHBOARD_DISCLAIMER = (
    "Search Console reports performance metrics aggregated by Google in Pacific Time (PT). "
    "Reports use finalized web search data. Detailed datasets can omit anonymized queries and capped rows. "
    "Average position is the impression-weighted position observed by Search Console."
)


@router.get("", response_model=DashboardResponse)
async def get_project_dashboard(
    project_id: uuid.UUID,
    start: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end: str = Query(..., description="End date (YYYY-MM-DD)"),
    compare_start: Optional[str] = Query(None, description="Comparison start date (YYYY-MM-DD)"),
    compare_end: Optional[str] = Query(None, description="Comparison end date (YYYY-MM-DD)"),
    granularity: Literal["day", "week", "month"] = Query("day", description="Trend granularity"),
    session: AsyncSession = Depends(get_db),
):
    """Retrieve full dashboard overview with site-level KPIs, trends, and distributions."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    try:
        start_date = datetime.strptime(start, "%Y-%m-%d").date()
        end_date = datetime.strptime(end, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dates must be in 'YYYY-MM-DD' format.",
        )

    if not 0 <= (end_date - start_date).days <= 731:
        raise HTTPException(422, "Choose an ordered date range of up to two years.")
    if bool(compare_start) != bool(compare_end):
        raise HTTPException(422, "Provide both comparison dates.")

    comp_start_date = None
    comp_end_date = None
    if compare_start and compare_end:
        try:
            comp_start_date = datetime.strptime(compare_start, "%Y-%m-%d").date()
            comp_end_date = datetime.strptime(compare_end, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Comparison dates must be in 'YYYY-MM-DD' format.",
            )

    if comp_start_date and not 0 <= (comp_end_date - comp_start_date).days <= 731:
        raise HTTPException(422, "Choose an ordered comparison range of up to two years.")

    # 1. KPIs
    kpi_dict = await get_dashboard_kpis(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
        compare_start=comp_start_date,
        compare_end=comp_end_date,
    )
    period_kpi = PeriodKpi(**kpi_dict["period"])
    comp_kpi = PeriodKpi(**kpi_dict["comparison"]) if kpi_dict.get("comparison") else None
    deltas = ComparisonDeltas(**kpi_dict["deltas"]) if kpi_dict.get("deltas") else None
    kpis_data = KpisData(period=period_kpi, comparison=comp_kpi, deltas=deltas)

    # 2. Trend
    trend_raw = await get_clicks_impressions_trend(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
        granularity=granularity,
    )
    trend_items = [TrendItem(**t) for t in trend_raw]

    # 3. Device distribution
    device_raw = await get_device_distribution(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
    )
    device_items = [DeviceDistributionItem(**d) for d in device_raw]

    # 4. Country distribution
    country_raw = await get_country_distribution(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
        limit=10,
    )
    country_items = [CountryDistributionItem(**c) for c in country_raw]

    # 5. Position distribution
    position_dist = await get_position_distribution(
        session=session,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
    )

    # 6. Freshness
    freshness_raw = await get_data_freshness(session=session, project_id=project_id)
    hist_prog = None
    if freshness_raw.get("historical_sync_progress"):
        p = freshness_raw["historical_sync_progress"]
        hist_prog = HistoricalProgress(
            total=p["total_partitions"],
            complete=p["complete_partitions"],
            pct=p["pct_complete"],
            is_running=p["is_running"],
        )

    freshness = DataFreshness(
        latest_data_date=freshness_raw.get("latest_data_date"),
        finalized_through=freshness_raw.get("finalized_through"),
        last_sync_at=freshness_raw.get("last_sync_at"),
        has_preliminary_data=freshness_raw.get("has_preliminary_data", False),
        historical_sync_progress=hist_prog,
    )

    has_data = period_kpi.clicks is not None

    return DashboardResponse(
        kpis=kpis_data,
        trend=trend_items,
        device_distribution=device_items,
        country_distribution=country_items,
        position_distribution=position_dist,
        data_freshness=freshness,
        has_data=has_data,
        disclaimer=DASHBOARD_DISCLAIMER,
    )
