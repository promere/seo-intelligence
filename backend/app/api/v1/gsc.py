import asyncio
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.dashboard import get_data_freshness
from app.core.config import settings
from app.core.database import get_db
from app.core.logging import logger
from app.integrations.google_search_console.auth import get_gsc_service
from app.integrations.google_search_console.sites import get_site, list_sites
from app.models.gsc import (
    GSCCountryDaily,
    GSCDeviceDaily,
    GSCKeywordDaily,
    GSCKeywordPageDaily,
    GSCPageDaily,
    GSCPropertyDaily,
)
from app.models.project import Project
from app.repositories.jobs_repo import JobsRepository
from app.repositories.project_repo import ProjectRepository
from app.schemas.gsc import (
    GSCPropertyItem,
    HistoricalProgress,
    HistoricalSyncRequest,
    SyncStatusResponse,
    TestConnectionResponse,
)
from app.schemas.jobs import SyncJobResponse
from app.services.gsc_sync_service import finalized_cutoff, historical_floor

properties_router = APIRouter(prefix="/gsc", tags=["gsc"])

router = APIRouter(prefix="/projects/{project_id}/gsc", tags=["gsc"])


@properties_router.get("/properties", response_model=List[GSCPropertyItem])
async def discover_gsc_properties():
    """List properties accessible to the configured service account."""
    if not settings.gsc_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Search Console credentials are not configured. Please supply a valid service account JSON path.",
        )

    try:
        gsc_service = await asyncio.to_thread(get_gsc_service, settings.gsc_service_account_path)
        loop = asyncio.get_event_loop()
        sites_data = await loop.run_in_executor(None, list_sites, gsc_service)
        return [GSCPropertyItem(**item) for item in sites_data]
    except Exception as exc:
        logger.error("Failed to query GSC properties", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not list Search Console properties. Check the configured service account.",
        )


@router.get("/properties", response_model=List[GSCPropertyItem])
async def get_gsc_properties(project_id: uuid.UUID, session: AsyncSession = Depends(get_db)):
    if not await ProjectRepository.get_by_id(session, project_id):
        raise HTTPException(404, "Project not found.")
    return await discover_gsc_properties()


@router.post("/test-connection", response_model=TestConnectionResponse)
async def test_connection(
    project_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
):
    """Test API connection to Google Search Console for the project's property."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    if not settings.gsc_configured:
        return TestConnectionResponse(
            ok=False,
            property_accessible=False,
            message="Search Console service account credentials are not configured on the server.",
        )

    try:
        gsc_service = await asyncio.to_thread(get_gsc_service, settings.gsc_service_account_path)
        loop = asyncio.get_event_loop()
        site_details = await loop.run_in_executor(
            None, get_site, gsc_service, project.gsc_property_id
        )
        is_verified = site_details.get("is_verified", False)
        perm = site_details.get("permission_level", "unknown")
        return TestConnectionResponse(
            ok=True,
            property_accessible=is_verified,
            message=f"Property '{project.gsc_property_id}' is accessible with permission level: {perm}.",
        )
    except Exception as exc:
        logger.warning("Connection test failed for project", project_id=str(project_id), error=str(exc))
        return TestConnectionResponse(
            ok=False,
            property_accessible=False,
            message="Could not access the property. Check the property identifier and service account permissions.",
        )


@router.get("/sync/status", response_model=SyncStatusResponse)
async def get_sync_status(
    project_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
):
    """Get current sync status, freshness info, and historical sync progress."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    latest_job = await JobsRepository.get_latest_sync_job(session, project_id)
    freshness = await get_data_freshness(session, project_id)

    # Compute total records imported across all daily tables
    q_prop = select(func.count(GSCPropertyDaily.id)).where(GSCPropertyDaily.project_id == project_id)
    q_kw = select(func.count(GSCKeywordDaily.id)).where(GSCKeywordDaily.project_id == project_id)
    q_pg = select(func.count(GSCPageDaily.id)).where(GSCPageDaily.project_id == project_id)
    q_kp = select(func.count(GSCKeywordPageDaily.id)).where(GSCKeywordPageDaily.project_id == project_id)
    q_ct = select(func.count(GSCCountryDaily.id)).where(GSCCountryDaily.project_id == project_id)
    q_dv = select(func.count(GSCDeviceDaily.id)).where(GSCDeviceDaily.project_id == project_id)

    total_records = (
        (await session.execute(q_prop)).scalar() or 0
    ) + (
        (await session.execute(q_kw)).scalar() or 0
    ) + (
        (await session.execute(q_pg)).scalar() or 0
    ) + (
        (await session.execute(q_kp)).scalar() or 0
    ) + (
        (await session.execute(q_ct)).scalar() or 0
    ) + (
        (await session.execute(q_dv)).scalar() or 0
    )

    hist_prog = None
    if freshness.get("historical_sync_progress"):
        p = freshness["historical_sync_progress"]
        hist_prog = HistoricalProgress(
            total=p["total_partitions"],
            complete=p["complete_partitions"],
            pct=p["pct_complete"],
            is_running=p["is_running"],
        )

    latest_job_resp = None
    if latest_job:
        latest_job_resp = SyncJobResponse.model_validate(latest_job)

    return SyncStatusResponse(
        latest_sync_job=latest_job_resp,
        historical_progress=hist_prog,
        latest_data_date=freshness.get("latest_data_date"),
        finalized_through=freshness.get("finalized_through"),
        total_records=total_records,
    )


@router.post("/sync/incremental", response_model=SyncJobResponse)
async def trigger_incremental_sync(
    project_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
):
    """Trigger an incremental sync for recent window."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    created_job = await JobsRepository.enqueue(
        session, project_id, "incremental", {"triggered_by": "api_manual_trigger"},
    )
    await session.commit()
    await session.refresh(created_job)

    return SyncJobResponse.model_validate(created_job)


@router.post("/sync/historical", response_model=SyncJobResponse)
async def trigger_historical_sync(
    project_id: uuid.UUID,
    request: HistoricalSyncRequest = HistoricalSyncRequest(),
    session: AsyncSession = Depends(get_db),
):
    """Trigger or resume a historical backfill sync (default 16 months)."""
    project = await ProjectRepository.get_by_id(session, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project '{project_id}' not found.",
        )

    # Calculate dates
    cutoff = finalized_cutoff()
    if request.end_date and request.end_date > cutoff:
        today = datetime.now(ZoneInfo("America/Los_Angeles")).date()

        def query_finalized_boundary():
            client = get_gsc_service(settings.gsc_service_account_path)
            return client.searchanalytics().query(siteUrl=project.gsc_property_id, body={
                "startDate": str(today - timedelta(days=10)), "endDate": str(today),
                "dimensions": ["date"], "type": "web", "dataState": "all",
                "aggregationType": "byProperty",
            }).execute().get("metadata", {}).get("firstIncompleteDate")

        await session.commit()
        try:
            first_incomplete = await asyncio.to_thread(query_finalized_boundary)
            if first_incomplete:
                cutoff = min(today - timedelta(days=1), date.fromisoformat(first_incomplete) - timedelta(days=1))
        except Exception as exc:
            logger.warning("Could not verify recent Search Console reporting boundary", error=type(exc).__name__)
    if request.end_date:
        end_date = request.end_date
    else:
        end_date = cutoff

    if request.start_date:
        start_date = request.start_date
    else:
        start_date = historical_floor(cutoff)

    if not historical_floor(cutoff) <= start_date <= end_date <= cutoff:
        raise HTTPException(422, "Choose an ordered date range within available finalized history.")

    metadata = {"start_date": str(start_date), "end_date": str(end_date),
                "triggered_by": "api_manual_trigger"}
    created_job = await JobsRepository.enqueue(session, project_id, "historical", metadata)
    if any(created_job.metadata_.get(key) != metadata[key] for key in ("start_date", "end_date")):
        raise HTTPException(409, "A historical import is already active for another range.")
    await session.commit()
    await session.refresh(created_job)

    return SyncJobResponse.model_validate(created_job)
