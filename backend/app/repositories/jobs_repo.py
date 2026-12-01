import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import case, func, select, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gsc import SyncPartition
from app.models.jobs import JobRun, SyncJob
from app.schemas.jobs import PartitionSummary


class JobsRepository:
    @staticmethod
    async def create_sync_job(session: AsyncSession, sync_job: SyncJob) -> SyncJob:
        session.add(sync_job)
        await session.flush()
        return sync_job

    @staticmethod
    async def enqueue(session: AsyncSession, project_id: uuid.UUID, job_type: str, metadata: dict) -> SyncJob:
        table = SyncJob.__table__
        statement = insert(table).values(
            project_id=project_id, job_type=job_type, status="pending", metadata=metadata,
        ).on_conflict_do_nothing(
            index_elements=[table.c.project_id, table.c.job_type],
            index_where=text("status IN ('pending', 'running')"),
        ).returning(table.c.id)
        job_id = await session.scalar(statement)
        if job_id is not None:
            return await session.get(SyncJob, job_id)
        return (await session.scalars(select(SyncJob).where(
            SyncJob.project_id == project_id, SyncJob.job_type == job_type,
            SyncJob.status.in_(("pending", "running")),
        ))).one()

    @staticmethod
    async def get_sync_job_by_id(session: AsyncSession, job_id: uuid.UUID) -> Optional[SyncJob]:
        query = select(SyncJob).where(SyncJob.id == job_id)
        result = await session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_latest_sync_job(
        session: AsyncSession, project_id: uuid.UUID
    ) -> Optional[SyncJob]:
        query = (
            select(SyncJob)
            .where(SyncJob.project_id == project_id)
            .order_by(SyncJob.created_at.desc())
            .limit(1)
        )
        result = await session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def list_sync_jobs(
        session: AsyncSession,
        project_id: Optional[uuid.UUID] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Tuple[List[SyncJob], int]:
        count_query = select(func.count(SyncJob.id))
        if project_id:
            count_query = count_query.where(SyncJob.project_id == project_id)
        total = (await session.execute(count_query)).scalar() or 0

        query = select(SyncJob)
        if project_id:
            query = query.where(SyncJob.project_id == project_id)
        query = query.order_by(SyncJob.created_at.desc()).limit(limit).offset(offset)
        result = await session.execute(query)
        return list(result.scalars().all()), total

    @staticmethod
    async def update_sync_job(session: AsyncSession, sync_job: SyncJob) -> SyncJob:
        await session.flush()
        return sync_job

    @staticmethod
    async def get_partition_summary(
        session: AsyncSession,
        project_id: uuid.UUID,
        sync_job_id: Optional[uuid.UUID] = None,
    ) -> PartitionSummary:
        query = select(
            func.count(SyncPartition.id).label("total"),
            func.count(case((SyncPartition.status == "complete", 1))).label("complete"),
            func.count(case((SyncPartition.status == "failed", 1))).label("failed"),
            func.count(case((SyncPartition.status == "in_progress", 1))).label("in_progress"),
            func.count(case((SyncPartition.status == "pending", 1))).label("pending"),
        ).where(SyncPartition.project_id == project_id)

        if sync_job_id:
            query = query.where(SyncPartition.sync_job_id == sync_job_id)

        result = (await session.execute(query)).first()
        if not result:
            return PartitionSummary()

        return PartitionSummary(
            total=int(result.total or 0),
            complete=int(result.complete or 0),
            failed=int(result.failed or 0),
            in_progress=int(result.in_progress or 0),
            pending=int(result.pending or 0),
        )

    # -------------------------------------------------------------------------
    # JobRun operations (scheduler job executions)
    # -------------------------------------------------------------------------
    @staticmethod
    async def record_job_run_start(
        session: AsyncSession,
        job_name: str,
        project_id: Optional[uuid.UUID] = None,
        lock_key: Optional[int] = None,
    ) -> JobRun:
        job_run = JobRun(
            job_name=job_name,
            project_id=project_id,
            lock_key=lock_key,
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        session.add(job_run)
        await session.flush()
        return job_run

    @staticmethod
    async def record_job_run_end(
        session: AsyncSession,
        job_run_id: uuid.UUID,
        status: str,
        error_message: Optional[str] = None,
        output_summary: Optional[Dict[str, Any]] = None,
    ) -> Optional[JobRun]:
        query = select(JobRun).where(JobRun.id == job_run_id)
        job_run = (await session.execute(query)).scalar_one_or_none()
        if job_run:
            job_run.status = status
            job_run.completed_at = datetime.now(timezone.utc)
            job_run.error_message = error_message
            if output_summary is not None:
                job_run.output_summary = output_summary
            await session.flush()
        return job_run
