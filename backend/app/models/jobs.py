import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from sqlalchemy import BigInteger, ForeignKey, Index, Integer, Text, text
from sqlalchemy import JSON, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, UtcTimestamp

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.gsc import SyncPartition


class SyncJob(Base):
    __tablename__ = "sync_jobs"
    __table_args__ = (
        Index("ix_sync_jobs_project_id", "project_id"),
        Index("ix_sync_jobs_status", "status"),
        Index("ix_sync_jobs_queue", "status", "created_at"),
        Index("uq_sync_jobs_active", "project_id", "job_type", unique=True,
              sqlite_where=text("status IN ('pending', 'running')"),
              postgresql_where=text("status IN ('pending', 'running')")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        primary_key=True,
        default=uuid.uuid4,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_type: Mapped[str] = mapped_column(Text, nullable=False)  # 'historical' or 'incremental'
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default="pending"
    )  # pending/running/completed/failed/cancelled
    started_at: Mapped[Optional[datetime]] = mapped_column(UtcTimestamp(), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(UtcTimestamp(), nullable=True)
    records_imported: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    api_requests: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_: Mapped[Dict[str, Any]] = mapped_column(
        "metadata",
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        UtcTimestamp(),
        nullable=False,
        server_default=func.current_timestamp(),
        default=lambda: datetime.now(timezone.utc),
    )

    project: Mapped["Project"] = relationship("Project", back_populates="sync_jobs")
    partitions: Mapped[List["SyncPartition"]] = relationship(
        "SyncPartition",
        back_populates="sync_job",
    )


class JobRun(Base):
    __tablename__ = "job_runs"
    __table_args__ = (
        Index("ix_job_runs_job_name", "job_name", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        primary_key=True,
        default=uuid.uuid4,
    )
    job_name: Mapped[str] = mapped_column(Text, nullable=False)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    lock_key: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="running", server_default="running"
    )  # running/completed/failed
    started_at: Mapped[datetime] = mapped_column(
        UtcTimestamp(),
        nullable=False,
        server_default=func.current_timestamp(),
        default=lambda: datetime.now(timezone.utc),
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(UtcTimestamp(), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    output_summary: Mapped[Dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )

    project: Mapped[Optional["Project"]] = relationship("Project", back_populates="job_runs")
