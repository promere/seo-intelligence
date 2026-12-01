import uuid
from datetime import date
from unittest.mock import patch
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gsc import GSCKeywordDaily, SyncPartition
from app.models.project import Project
from app.models.jobs import SyncJob
from app.repositories.gsc_repo import GSCRepository
from app.services.gsc_sync_service import sync_partition


@pytest.mark.asyncio
async def test_atomic_partition_replacement_success(
    db_session: AsyncSession, sample_project: Project
):
    target_date = date(2025, 1, 15)
    dataset_type = "keyword"
    search_type = "web"
    job_id = uuid.uuid4()
    db_session.add(SyncJob(id=job_id, project_id=sample_project.id, job_type="historical", status="running"))
    await db_session.commit()

    mock_rows = [
        {"query": "seo software", "clicks": 10, "impressions": 100, "ctr": 0.1, "position": 2.5},
        {"query": "best rank tracker", "clicks": 5, "impressions": 50, "ctr": 0.1, "position": 4.0},
    ]

    with patch("app.services.gsc_sync_service.fetch_partition_from_gsc") as mock_fetch:
        mock_fetch.return_value = (mock_rows, 1)

        imported, reqs = await sync_partition(
            session=db_session,
            project_id=sample_project.id,
            dataset_type=dataset_type,
            search_type=search_type,
            target_date=target_date,
            sync_job_id=job_id,
            gsc_client=None,
            site_url=sample_project.gsc_property_id,
        )

        assert imported == 2
        assert reqs == 1

    # Verify rows in DB
    query = select(GSCKeywordDaily).where(
        GSCKeywordDaily.project_id == sample_project.id,
        GSCKeywordDaily.date == target_date,
    )
    rows = list((await db_session.execute(query)).scalars().all())
    assert len(rows) == 2
    assert {r.query for r in rows} == {"seo software", "best rank tracker"}

    # Verify partition status is complete
    part_query = select(SyncPartition).where(
        SyncPartition.project_id == sample_project.id,
        SyncPartition.dataset_type == dataset_type,
        SyncPartition.date == target_date,
    )
    partition = (await db_session.execute(part_query)).scalar_one()
    assert partition.status == "complete"
    assert partition.row_count == 2


@pytest.mark.asyncio
async def test_atomic_partition_replacement_preserves_on_failure(
    db_session: AsyncSession, sample_project: Project
):
    target_date = date(2025, 1, 16)
    dataset_type = "keyword"
    search_type = "web"
    job_id = uuid.uuid4()
    db_session.add(SyncJob(id=job_id, project_id=sample_project.id, job_type="historical", status="running"))
    await db_session.commit()

    # Pre-populate existing rows
    await GSCRepository.insert_partition_rows(
        session=db_session,
        project_id=sample_project.id,
        dataset_type=dataset_type,
        search_type=search_type,
        target_date=target_date,
        rows=[{"query": "original query", "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 1.0}],
    )
    await GSCRepository.mark_partition_complete(
        session=db_session,
        project_id=sample_project.id,
        dataset_type=dataset_type,
        search_type=search_type,
        target_date=target_date,
        row_count=1,
    )
    await db_session.commit()

    # Attempt replacement with an error
    with patch("app.services.gsc_sync_service.fetch_partition_from_gsc") as mock_fetch:
        mock_fetch.side_effect = ConnectionError("Search Console API Timeout")

        with pytest.raises(ConnectionError):
            await sync_partition(
                session=db_session,
                project_id=sample_project.id,
                dataset_type=dataset_type,
                search_type=search_type,
                target_date=target_date,
                sync_job_id=job_id,
                gsc_client=None,
                site_url=sample_project.gsc_property_id,
            )

    # Verify existing data was PRESERVED
    query = select(GSCKeywordDaily).where(
        GSCKeywordDaily.project_id == sample_project.id,
        GSCKeywordDaily.date == target_date,
    )
    rows = list((await db_session.execute(query)).scalars().all())
    assert len(rows) == 1
    assert rows[0].query == "original query"

    # Verify partition marked failed
    part_query = select(SyncPartition).where(
        SyncPartition.project_id == sample_project.id,
        SyncPartition.dataset_type == dataset_type,
        SyncPartition.date == target_date,
    )
    partition = (await db_session.execute(part_query)).scalar_one()
    assert partition.status == "failed"
    assert "Search Console API Timeout" in partition.error_message


@pytest.mark.asyncio
async def test_resumability_check(
    db_session: AsyncSession, sample_project: Project
):
    target_date = date(2025, 1, 10)
    await GSCRepository.mark_partition_complete(
        session=db_session,
        project_id=sample_project.id,
        dataset_type="keyword",
        search_type="web",
        target_date=target_date,
        row_count=10,
    )
    await db_session.commit()

    completed = await GSCRepository.get_completed_partition_dates(
        session=db_session,
        project_id=sample_project.id,
        dataset_type="keyword",
        search_type="web",
        start_date=date(2025, 1, 1),
        end_date=date(2025, 1, 31),
    )
    assert target_date in completed
    assert date(2025, 1, 11) not in completed
