import asyncio
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import importlib.util
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, make_async_engine
from app.main import app
from app.models.gsc import SyncPartition
from app.models.jobs import SyncJob
from app.models.project import Project
from app.repositories.gsc_repo import GSCRepository
from app.repositories.jobs_repo import JobsRepository
from app.services import gsc_sync_service
from app.workers import gsc_budget, scheduler
from app.workers.process_lock import process_lock

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
async def file_db(tmp_path):
    path = tmp_path / "seo.db"
    url = f"sqlite+aiosqlite:///{path.as_posix()}"
    args = [sys.executable, "-m", "alembic", "-c", str(ROOT / "backend" / "alembic.ini")]
    env = {**os.environ, "DATABASE_URL": url}
    subprocess.run([*args, "upgrade", "head"], cwd=ROOT, env=env, check=True, capture_output=True)
    engine = make_async_engine(url)
    yield path, engine
    await engine.dispose()


async def seed(engine):
    day = date(2025, 1, 13)
    async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
        project = Project(name="SQLite test", primary_domain="example.com",
                          gsc_property_id="sc-domain:example.com", gsc_property_type="domain")
        session.add(project)
        await session.flush()
        await GSCRepository.insert_partition_rows(
            session, project.id, "property", "web", day,
            [{"clicks": 10, "impressions": 100, "position": 4}],
        )
        await GSCRepository.mark_partition_complete(session, project.id, "property", "web", day, 1)
    return project.id, day


async def test_wal_dashboard_reads_during_atomic_replacement(file_db, monkeypatch):
    _, engine = file_db
    project_id, day = await seed(engine)
    fetching, allow_write = asyncio.Event(), asyncio.Event()
    deleted, allow_commit = asyncio.Event(), asyncio.Event()
    insert_rows = GSCRepository.insert_partition_rows

    async def fetch(*args):
        fetching.set()
        await allow_write.wait()
        return [{"clicks": 21, "impressions": 140, "position": 2}], 1

    async def insert(*args):
        deleted.set()
        await allow_commit.wait()
        return await insert_rows(*args)

    async def sync():
        async with AsyncSession(engine) as session:
            await gsc_sync_service.sync_partition(
                session, project_id, "property", "web", day, None, None, "sc-domain:example.com"
            )

    async def override_db():
        async with AsyncSession(engine) as session:
            yield session

    monkeypatch.setattr(gsc_sync_service, "fetch_partition_from_gsc", fetch)
    monkeypatch.setattr(GSCRepository, "insert_partition_rows", staticmethod(insert))
    app.dependency_overrides[get_db] = override_db
    job = asyncio.create_task(sync())
    try:
        await asyncio.wait_for(fetching.wait(), 5)
        # Another writer can commit while the external API request is in flight.
        async with engine.begin() as connection:
            await connection.execute(text("UPDATE projects SET name='Changed during fetch'"))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            url = f"/api/v1/projects/{project_id}/dashboard?start={day}&end={day}&granularity=week"
            allow_write.set()
            await asyncio.wait_for(deleted.wait(), 5)
            previous = await asyncio.wait_for(client.get(url), 3)
            assert previous.json()["kpis"]["period"]["clicks"] == 10
            allow_commit.set()
            await job
            latest = (await client.get(url)).json()
            assert latest["kpis"]["period"]["ctr"] == .15
            assert latest["trend"][0]["position"] == 2
    finally:
        allow_write.set()
        allow_commit.set()
        await job
        app.dependency_overrides.pop(get_db, None)


async def test_exclusive_worker_claim_recovery_and_quota(file_db, monkeypatch):
    path, engine = file_db
    project_id, day = await seed(engine)
    monkeypatch.setattr(scheduler, "async_engine", engine)
    monkeypatch.setattr(gsc_budget, "async_engine", engine)
    monkeypatch.setattr(scheduler.settings, "gsc_daily_quota_limit", 1)
    await gsc_budget.reserve_request()
    with pytest.raises(gsc_budget.DailyBudgetExhausted):
        await gsc_budget.reserve_request()

    async def enqueue():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            job = await JobsRepository.enqueue(session, project_id, "historical", {
                "start_date": str(day), "end_date": str(day),
            })
            await session.commit()
            return job.id

    first, duplicate = await asyncio.gather(enqueue(), enqueue())
    assert first == duplicate

    async def claim():
        async with AsyncSession(engine) as session:
            return await scheduler.claim_next_job(session, date.today())

    assert set(await asyncio.gather(claim(), claim())) == {first, None}
    lock_path = path.with_suffix(".worker.lock")
    with process_lock(lock_path) as acquired:
        assert acquired
        # An independent process must fail to claim the same lock.
        probe = subprocess.run([sys.executable, "-c",
            "from pathlib import Path; import sys; from app.workers.process_lock import process_lock\n"
            "with process_lock(Path(sys.argv[1])) as acquired: sys.exit(0 if acquired else 1)",
            str(lock_path)], cwd=ROOT / "backend")
        assert probe.returncode == 1
        await scheduler.recover_running_jobs()

    datasets = []

    async def fetch(_, __, dataset, *_args):
        datasets.append(dataset)
        return [], 1

    monkeypatch.setattr(gsc_sync_service, "fetch_partition_from_gsc", fetch)
    monkeypatch.setattr(gsc_sync_service, "get_gsc_service", lambda _: object())
    await scheduler.process_queue()
    await scheduler.process_queue()
    assert datasets == ["keyword", "page", "country", "device", "keyword_page"]
    async with AsyncSession(engine) as session:
        job = await session.get(SyncJob, first)
        assert job.status == "completed" and job.api_requests == 5
        assert len((await session.scalars(select(SyncPartition))).all()) == 6


async def test_missed_daily_window_catches_up(file_db):
    _, engine = file_db
    project_id, _ = await seed(engine)
    end_date = date(2025, 2, 1)
    async with AsyncSession(engine) as session, session.begin():
        session.add(SyncJob(project_id=project_id, job_type="incremental", status="completed",
                            metadata_={"schedule_date": "2025-02-04", "end_date": str(end_date)}))
    async with AsyncSession(engine) as session:
        now = datetime(2025, 2, 20, 4, tzinfo=timezone.utc)
        await scheduler.enqueue_scheduled(session, now, date(2025, 2, 17))
        await scheduler.enqueue_scheduled(session, now, date(2025, 2, 17))
        pending = (await session.scalars(select(SyncJob).where(SyncJob.status == "pending"))).one()
        assert pending.metadata_["start_date"] == "2025-02-02"
        assert pending.metadata_["end_date"] == "2025-02-17"


async def test_wal_lock_foreign_keys_indexes_and_online_restore(file_db, monkeypatch, tmp_path):
    path, engine = file_db
    await seed(engine)
    async with engine.connect() as connection:
        assert await connection.scalar(text("PRAGMA journal_mode")) == "wal"
        assert await connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert await connection.scalar(text("PRAGMA busy_timeout")) == 5000
        plan = (await connection.execute(text(
            "EXPLAIN QUERY PLAN SELECT clicks FROM gsc_property_daily "
            "WHERE project_id=:id AND search_type='web' AND date BETWEEN '2025-01-01' AND '2025-02-01'"
        ), {"id": uuid.uuid4().hex})).all()
        assert any("ix_gsc_property_report_range" in str(row) for row in plan)
    spec = importlib.util.spec_from_file_location("local_operations", ROOT / "scripts" / "local.py")
    operations = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(operations)
    snapshot = tmp_path / "saved.db"
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE projects SET name='Uncommitted'")
        operations.online_backup(path, snapshot)
        with closing(sqlite3.connect(path, timeout=.05)) as other:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                other.execute("BEGIN IMMEDIATE")
        writer.commit()

    monkeypatch.setattr(operations, "ROOT", tmp_path)
    monkeypatch.setattr(operations, "RUN_DIR", tmp_path / "run")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{path.as_posix()}")
    await engine.dispose()
    operations.restore(type("Arguments", (), {"source": snapshot})())
    with closing(operations.open_database(path)) as restored:
        assert restored.execute("SELECT name FROM projects").fetchone()[0] == "SQLite test"
        assert restored.execute("SELECT clicks FROM gsc_property_daily").fetchone()[0] == 10
        assert restored.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


async def test_analysis_worker_requeues_interrupted_job(file_db, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models.analysis import AnalysisJob
    from app.workers import analysis
    path, engine = file_db
    project_id, _ = await seed(engine)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(analysis, "async_session_factory", session_factory)
    monkeypatch.setattr(analysis.settings, "database_url", f"sqlite+aiosqlite:///{path.as_posix()}")
    async with session_factory() as session:
        session.add(AnalysisJob(id="interrupted", project_id=project_id, kind="cluster_rebuild",
                                status="running", progress=80, parameters={}))
        await session.commit()
    stop = asyncio.Event()
    stop.set()
    await analysis.run_analysis_worker(stop)
    async with session_factory() as session:
        job = await session.get(AnalysisJob, "interrupted")
        assert job.status == "queued" and job.progress == 0
