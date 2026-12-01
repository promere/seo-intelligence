import os
import uuid
from typing import AsyncGenerator
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# Keep the development database and credentials out of test runs.
os.environ["ENVIRONMENT"] = "testing"
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["GSC_SERVICE_ACCOUNT_PATH"] = ""
os.environ["ALLOWED_ORIGINS"] = '["http://localhost:3000", "http://testserver"]'

from app.core.database import Base, get_db, make_async_engine
from app.main import app
from app.models.project import Project

test_async_engine = make_async_engine("sqlite+aiosqlite:///:memory:")

TestingSessionLocal = async_sessionmaker(
    bind=test_async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


@pytest.fixture(autouse=True)
async def setup_test_db():
    async with test_async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    async with TestingSessionLocal() as session:
        yield session


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://localhost:3000",
        headers={
            "Origin": "http://localhost:3000",
            "X-Requested-With": "XMLHttpRequest",
        },
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.fixture
async def sample_project(db_session: AsyncSession) -> Project:
    project = Project(
        id=uuid.uuid4(),
        name="Test SEO Project",
        primary_domain="example.com",
        gsc_property_id="sc-domain:example.com",
        gsc_property_type="domain",
        platform="custom",
        timezone="Europe/Istanbul",
        status="active",
        settings={"test": True},
    )
    db_session.add(project)
    await db_session.commit()
    await db_session.refresh(project)
    return project
