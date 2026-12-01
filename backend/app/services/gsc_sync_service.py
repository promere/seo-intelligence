import asyncio
from calendar import monthrange
import uuid
from zoneinfo import ZoneInfo

from app.integrations.base import GSCQuotaExceededError
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import logger
from app.integrations.google_search_console.auth import get_gsc_service
from app.integrations.google_search_console.client import fetch_all_search_analytics
from app.models.jobs import SyncJob
from app.repositories.gsc_repo import GSCRepository
from app.repositories.jobs_repo import JobsRepository
from app.repositories.project_repo import ProjectRepository

def finalized_cutoff() -> date:
    return datetime.now(ZoneInfo('America/Los_Angeles')).date() - timedelta(days=3)


def historical_floor(cutoff: date) -> date:
    absolute_month = cutoff.year * 12 + cutoff.month - 1 - settings.gsc_max_history_months
    year, month_index = divmod(absolute_month, 12)
    month = month_index + 1
    return date(year, month, min(cutoff.day, monthrange(year, month)[1]))


DATASET_DIMENSION_MAP = {
    "property": [],
    "keyword": ["query"],
    "page": ["page"],
    "keyword_page": ["query", "page"],
    "country": ["country"],
    "device": ["device"],
}

PHASE1_DATASET_ORDER = [
    "property",
    "keyword",
    "page",
    "country",
    "device",
    "keyword_page",
]


async def fetch_partition_from_gsc(
    gsc_client: Any,
    site_url: str,
    dataset_type: str,
    search_type: str,
    target_date: date,
) -> Tuple[List[Dict[str, Any]], int]:
    """Runs synchronous GSC client call in a thread pool executor to avoid blocking the event loop."""
    dimensions = DATASET_DIMENSION_MAP.get(dataset_type, [])
    date_str = str(target_date)

    return await asyncio.to_thread(
        fetch_all_search_analytics,
        gsc_client,
        site_url,
        date_str,
        date_str,
        dimensions,
        search_type,
    )


async def sync_partition(
    session: AsyncSession,
    project_id: uuid.UUID,
    dataset_type: str,
    search_type: str,
    target_date: date,
    sync_job_id: Optional[uuid.UUID],
    gsc_client: Any,
    site_url: Optional[str] = None,
) -> Tuple[int, int]:
    """Atomically replace one day's data for one dataset type.

    Never commits partial data. Preserves existing data on failure.
    Returns:
        (records_imported, api_requests_made)
    """
    # 1. Mark partition as in_progress
    await GSCRepository.mark_partition_in_progress(
        session=session,
        project_id=project_id,
        dataset_type=dataset_type,
        search_type=search_type,
        target_date=target_date,
        sync_job_id=sync_job_id,
    )
    await session.commit()

    try:
        if not site_url:
            project = await ProjectRepository.get_by_id(session, project_id)
            if not project:
                raise ValueError(f"Project {project_id} not found")
            site_url = project.gsc_property_id
            await session.commit()

        rows, requests = await fetch_partition_from_gsc(
            gsc_client, site_url, dataset_type, search_type, target_date,
        )
        if sync_job_id:
            active = await session.execute(update(SyncJob).where(
                SyncJob.id == sync_job_id, SyncJob.status == "running",
            ).values(api_requests=SyncJob.api_requests + requests))
            if active.rowcount != 1:
                await session.rollback()
                return 0, requests
        await GSCRepository.delete_partition_rows(
            session, project_id, dataset_type, search_type, target_date,
        )
        await GSCRepository.insert_partition_rows(
            session, project_id, dataset_type, search_type, target_date, rows,
        )
        await GSCRepository.mark_partition_complete(
            session, project_id, dataset_type, search_type, target_date, len(rows),
        )
        if sync_job_id:
            await session.execute(update(SyncJob).where(SyncJob.id == sync_job_id).values(
                records_imported=SyncJob.records_imported + len(rows),
            ))
        await session.commit()
    except Exception as error:
        await session.rollback()
        logger.warning("Partition sync failed", project_id=str(project_id), dataset=dataset_type,
                       date=str(target_date), error=type(error).__name__)
        await GSCRepository.mark_partition_failed(
            session, project_id, dataset_type, search_type, target_date, str(error),
        )
        await session.commit()
        raise

    return len(rows), requests



class GSCSyncService:
    @staticmethod
    async def run_historical_sync(
        session: AsyncSession,
        project_id: uuid.UUID,
        start_date: date,
        end_date: date,
        sync_job_id: uuid.UUID,
    ) -> None:
        await GSCSyncService._run(session, project_id, sync_job_id, start_date, end_date, historical=True)

    @staticmethod
    async def run_incremental_sync(
        session: AsyncSession,
        project_id: uuid.UUID,
        sync_job_id: uuid.UUID,
        lookback_days: Optional[int] = None,
    ) -> None:
        end_date = finalized_cutoff()
        start_date = end_date - timedelta(days=(lookback_days or settings.gsc_sync_lookback_days) - 1)
        await GSCSyncService._run(session, project_id, sync_job_id, start_date, end_date, historical=False)

    @staticmethod
    async def _run(
        session: AsyncSession,
        project_id: uuid.UUID,
        sync_job_id: uuid.UUID,
        start_date: date,
        end_date: date,
        *,
        historical: bool,
    ) -> None:
        project = await ProjectRepository.get_by_id(session, project_id)
        if project is None:
            raise ValueError("Project not found.")
        site_url = project.gsc_property_id
        job = await JobsRepository.get_sync_job_by_id(session, sync_job_id)
        if job is None:
            raise ValueError("Sync job not found.")

        # Keep the same range when resuming an interrupted incremental sync.
        metadata = dict(job.metadata_)
        if not historical and "start_date" in metadata:
            start_date = date.fromisoformat(metadata["start_date"])
            end_date = date.fromisoformat(metadata["end_date"])
        metadata.update(start_date=str(start_date), end_date=str(end_date))
        active_job = update(SyncJob).where(
            SyncJob.id == sync_job_id, SyncJob.status == "running",
        )
        claimed = await session.execute(active_job.values(
            status="running",
            started_at=job.started_at or datetime.now(timezone.utc),
            metadata_=metadata,
        ))
        await session.commit()
        if claimed.rowcount != 1:
            return

        client = await asyncio.to_thread(get_gsc_service, settings.gsc_service_account_path)
        search_types = settings.gsc_sync_search_types
        completed = {
            (search_type, dataset): await GSCRepository.get_completed_partition_dates(
                session, project_id, dataset, search_type, start_date, end_date,
                sync_job_id=None if historical else sync_job_id,
            )
            for search_type in search_types for dataset in PHASE1_DATASET_ORDER
        }
        await session.commit()

        failed = 0
        current_date = start_date
        while current_date <= end_date:
            for search_type in search_types:
                for dataset in PHASE1_DATASET_ORDER:
                    if current_date in completed[search_type, dataset]:
                        continue
                    await session.refresh(job)
                    if job.status != "running":
                        return
                    try:
                        await sync_partition(
                            session, project_id, dataset, search_type, current_date,
                            sync_job_id, client, site_url,
                        )
                    except GSCQuotaExceededError:
                        raise
                    except Exception:
                        failed += 1
                    await asyncio.sleep(0.1)
            current_date += timedelta(days=1)

        await session.execute(active_job.values(
            status="failed" if failed else "completed",
            error_message=f"{failed} partitions failed." if failed else None,
            completed_at=datetime.now(timezone.utc),
        ))
        await session.commit()
