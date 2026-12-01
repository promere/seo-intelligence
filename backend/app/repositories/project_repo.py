import uuid
from typing import List, Optional, Tuple
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project


class ProjectRepository:
    @staticmethod
    async def get_by_id(session: AsyncSession, project_id: uuid.UUID) -> Optional[Project]:
        query = select(Project).where(Project.id == project_id)
        result = await session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_domain(session: AsyncSession, domain: str) -> Optional[Project]:
        query = select(Project).where(Project.primary_domain == domain)
        result = await session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_gsc_property_id(session: AsyncSession, gsc_property_id: str) -> Optional[Project]:
        query = select(Project).where(Project.gsc_property_id == gsc_property_id)
        result = await session.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def list_projects(
        session: AsyncSession, limit: int = 50, offset: int = 0
    ) -> Tuple[List[Project], int]:
        count_query = select(func.count(Project.id))
        total = (await session.execute(count_query)).scalar() or 0

        query = (
            select(Project)
            .order_by(Project.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await session.execute(query)
        return list(result.scalars().all()), total

    @staticmethod
    async def create(session: AsyncSession, project: Project) -> Project:
        session.add(project)
        await session.flush()
        return project

    @staticmethod
    async def update(session: AsyncSession, project: Project) -> Project:
        await session.flush()
        return project

    @staticmethod
    async def delete(session: AsyncSession, project: Project) -> None:
        await session.delete(project)
        await session.flush()
