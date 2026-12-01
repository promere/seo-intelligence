import uuid
from datetime import datetime, timezone
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from app.models.jobs import SyncJob
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.repositories.jobs_repo import JobsRepository
from app.schemas.jobs import JobDetailResponse, JobResponse, SyncJobResponse
from app.schemas.project import PaginatedResponse

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=PaginatedResponse[JobResponse])
async def list_jobs(
    project_id: Optional[uuid.UUID] = Query(None, description="Optional project filter"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Page size"),
    session: AsyncSession = Depends(get_db),
):
    """List background sync jobs with pagination."""
    offset = (page - 1) * page_size
    jobs, total = await JobsRepository.list_sync_jobs(
        session=session,
        project_id=project_id,
        limit=page_size,
        offset=offset,
    )
    items = [JobResponse.model_validate(j) for j in jobs]
    return PaginatedResponse.create(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{job_id}", response_model=JobDetailResponse)
async def get_job_detail(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
):
    """Get detailed status and partition summary for a sync job."""
    job = await JobsRepository.get_sync_job_by_id(session, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found.",
        )

    summary = await JobsRepository.get_partition_summary(
        session=session,
        project_id=job.project_id,
        sync_job_id=job.id,
    )

    return JobDetailResponse(
        sync_job=SyncJobResponse.model_validate(job),
        partition_summary=summary,
    )


@router.delete("/{job_id}")
async def cancel_job(
    job_id: uuid.UUID,
    session: AsyncSession = Depends(get_db),
):
    """Cancel a pending or running sync job."""
    job = await JobsRepository.get_sync_job_by_id(session, job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job '{job_id}' not found.",
        )

    result = await session.execute(update(SyncJob).where(
        SyncJob.id == job_id, SyncJob.status.in_(("pending", "running")),
    ).values(status="cancelled", completed_at=datetime.now(timezone.utc)))
    await session.commit()
    return {"cancelled": result.rowcount == 1}


@router.post("/{job_id}/retry", response_model=SyncJobResponse)
async def retry_job(job_id: uuid.UUID, session: AsyncSession = Depends(get_db)):
    job = await JobsRepository.get_sync_job_by_id(session, job_id)
    if job is None:
        raise HTTPException(404, "Job not found.")
    try:
        result = await session.execute(update(SyncJob).where(
            SyncJob.id == job_id, SyncJob.status.in_(("failed", "cancelled")),
        ).values(status="pending", completed_at=None, error_message=None))
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "A sync of this type is already active for the project.") from exc
    if result.rowcount != 1:
        raise HTTPException(409, "Only failed or cancelled jobs can be retried.")
    await session.commit()
    await session.refresh(job)
    return SyncJobResponse.model_validate(job)
