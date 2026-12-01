import uuid
from datetime import date
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.jobs import SyncJob
from app.models.project import Project
from app.repositories.gsc_repo import GSCRepository
from app.repositories.jobs_repo import JobsRepository


@pytest.mark.asyncio
async def test_jobs_api_crud_and_cancellation(
    client: AsyncClient, sample_project: Project, db_session: AsyncSession
):
    # Create a job
    job = SyncJob(
        project_id=sample_project.id,
        job_type="historical",
        status="running",
    )
    created = await JobsRepository.create_sync_job(db_session, job)
    await db_session.commit()
    await db_session.refresh(created)

    # Add a partition linked to this job
    await GSCRepository.mark_partition_complete(
        session=db_session,
        project_id=sample_project.id,
        dataset_type="keyword",
        search_type="web",
        target_date=date(2025, 1, 1),
        row_count=50,
    )
    # Update partition's sync_job_id
    part = await GSCRepository.mark_partition_in_progress(
        session=db_session,
        project_id=sample_project.id,
        dataset_type="page",
        search_type="web",
        target_date=date(2025, 1, 2),
        sync_job_id=created.id,
    )
    await db_session.commit()

    # List jobs
    list_res = await client.get(f"/api/v1/jobs?project_id={sample_project.id}")
    assert list_res.status_code == 200
    list_data = list_res.json()
    assert list_data["total"] >= 1
    assert any(j["id"] == str(created.id) for j in list_data["items"])

    # Get job detail
    detail_res = await client.get(f"/api/v1/jobs/{created.id}")
    assert detail_res.status_code == 200
    detail_data = detail_res.json()
    assert detail_data["sync_job"]["id"] == str(created.id)
    assert detail_data["partition_summary"]["in_progress"] >= 1

    # Cancel job
    cancel_res = await client.delete(f"/api/v1/jobs/{created.id}")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["cancelled"] is True

    # Check updated status
    detail_res2 = await client.get(f"/api/v1/jobs/{created.id}")
    assert detail_res2.json()["sync_job"]["status"] == "cancelled"
