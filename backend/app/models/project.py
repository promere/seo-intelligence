import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List
from sqlalchemy import CheckConstraint, Text, text
from sqlalchemy import JSON, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, UtcTimestamp

if TYPE_CHECKING:
    from app.models.gsc import (
        GSCCountryDaily,
        GSCDeviceDaily,
        GSCKeywordDaily,
        GSCKeywordPageDaily,
        GSCPageDaily,
        GSCPropertyDaily,
        SyncPartition,
    )
    from app.models.jobs import JobRun, SyncJob


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "gsc_property_type IN ('domain', 'url-prefix')",
            name="ck_projects_gsc_property_type",
        ),
        CheckConstraint(
            "status IN ('active', 'paused', 'archived')",
            name="ck_projects_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        primary_key=True,
        default=uuid.uuid4,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    primary_domain: Mapped[str] = mapped_column(Text, nullable=False)
    gsc_property_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    gsc_property_type: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[str] = mapped_column(
        Text, nullable=False, default="other", server_default="other"
    )
    timezone: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="Etc/UTC",
        server_default="Etc/UTC",
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default="active"
    )
    settings: Mapped[Dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = mapped_column(
        UtcTimestamp(),
        nullable=False,
        server_default=func.current_timestamp(),
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        UtcTimestamp(),
        nullable=False,
        server_default=func.current_timestamp(),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    property_daily: Mapped[List["GSCPropertyDaily"]] = relationship(
        "GSCPropertyDaily",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    keyword_daily: Mapped[List["GSCKeywordDaily"]] = relationship(
        "GSCKeywordDaily",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    page_daily: Mapped[List["GSCPageDaily"]] = relationship(
        "GSCPageDaily",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    keyword_page_daily: Mapped[List["GSCKeywordPageDaily"]] = relationship(
        "GSCKeywordPageDaily",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    country_daily: Mapped[List["GSCCountryDaily"]] = relationship(
        "GSCCountryDaily",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    device_daily: Mapped[List["GSCDeviceDaily"]] = relationship(
        "GSCDeviceDaily",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    sync_jobs: Mapped[List["SyncJob"]] = relationship(
        "SyncJob",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    sync_partitions: Mapped[List["SyncPartition"]] = relationship(
        "SyncPartition",
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    job_runs: Mapped[List["JobRun"]] = relationship(
        "JobRun",
        back_populates="project",
        passive_deletes=True,
    )
