import uuid
from pathlib import Path
from typing import List, Optional, Tuple
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.project import Project
from app.models.jobs import SyncJob
from app.services.gsc_sync_service import finalized_cutoff, historical_floor
from app.repositories.project_repo import ProjectRepository
from app.schemas.project import ProjectCreate, ProjectResponse, ProjectUpdate


class ProjectService:
    @staticmethod
    def _project_to_response(project: Project) -> ProjectResponse:
        has_creds = settings.gsc_configured and Path(settings.gsc_service_account_path).is_file()
        return ProjectResponse(
            id=project.id,
            name=project.name,
            primary_domain=project.primary_domain,
            gsc_property_id=project.gsc_property_id,
            gsc_property_type=project.gsc_property_type,  # type: ignore[arg-type]
            platform=project.platform,
            timezone=project.timezone,
            status=project.status,  # type: ignore[arg-type]
            settings=project.settings,
            created_at=project.created_at,
            updated_at=project.updated_at,
            has_credentials=has_creds,
        )

    @classmethod
    async def create_project(
        cls, session: AsyncSession, project_in: ProjectCreate
    ) -> ProjectResponse:
        existing = await ProjectRepository.get_by_gsc_property_id(
            session, project_in.gsc_property_id
        )
        if existing:
            raise ValueError(
                f"A project with GSC property ID '{project_in.gsc_property_id}' already exists."
            )

        project = Project(
            name=project_in.name,
            primary_domain=project_in.primary_domain,
            gsc_property_id=project_in.gsc_property_id,
            gsc_property_type=project_in.gsc_property_type,
            platform=project_in.platform,
            timezone=project_in.timezone,
            status=project_in.status,
            settings=project_in.settings,
        )
        try:
            created = await ProjectRepository.create(session, project)
        except IntegrityError as exc:
            await session.rollback()
            raise ValueError("This Search Console property is already configured.") from exc
        if project.status == "active" and settings.gsc_configured and Path(settings.gsc_service_account_path).is_file():
            end_date = finalized_cutoff()
            session.add(SyncJob(
                project_id=created.id, job_type="historical",
                metadata_={"start_date": str(historical_floor(end_date)), "end_date": str(end_date)},
            ))
        await session.commit()
        await session.refresh(created)
        return cls._project_to_response(created)

    @classmethod
    async def get_project(
        cls, session: AsyncSession, project_id: uuid.UUID
    ) -> Optional[ProjectResponse]:
        project = await ProjectRepository.get_by_id(session, project_id)
        if not project:
            return None
        return cls._project_to_response(project)

    @classmethod
    async def list_projects(
        cls, session: AsyncSession, page: int = 1, page_size: int = 50
    ) -> Tuple[List[ProjectResponse], int]:
        offset = (page - 1) * page_size
        projects, total = await ProjectRepository.list_projects(
            session, limit=page_size, offset=offset
        )
        items = [cls._project_to_response(p) for p in projects]
        return items, total

    @classmethod
    async def update_project(
        cls, session: AsyncSession, project_id: uuid.UUID, project_in: ProjectUpdate
    ) -> Optional[ProjectResponse]:
        project = await ProjectRepository.get_by_id(session, project_id)
        if not project:
            return None

        update_data = project_in.model_dump(exclude_unset=True)
        if any(update_data.get(field) not in (None, getattr(project, field))
               for field in ("gsc_property_id", "gsc_property_type")):
            raise ValueError("Create a separate project to use a different Search Console property.")
        for field, value in update_data.items():
            if value is not None:
                setattr(project, field, value)

        updated = await ProjectRepository.update(session, project)
        await session.commit()
        await session.refresh(updated)
        return cls._project_to_response(updated)

    @classmethod
    async def delete_project(cls, session: AsyncSession, project_id: uuid.UUID) -> bool:
        project = await ProjectRepository.get_by_id(session, project_id)
        if not project:
            return False
        await ProjectRepository.delete(session, project)
        await session.commit()
        return True
