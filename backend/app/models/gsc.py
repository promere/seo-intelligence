import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING, Optional
from sqlalchemy import (
    BigInteger,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base, UtcTimestamp

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.jobs import SyncJob


class GSCPropertyDaily(Base):
    """Source of truth for site-level KPIs. NEVER reconstruct from sub-tables."""
    __tablename__ = "gsc_property_daily"
    __table_args__ = (
        Index("ix_gsc_property_report_range", "project_id", "search_type", "date"),
        UniqueConstraint(
            "project_id", "date", "search_type", name="uq_gsc_property_daily"
        ),
        Index("ix_gsc_property_daily_project_date", "project_id", "date"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    ctr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    position: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    search_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="web", server_default="web"
    )
    aggregation_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="byPage", server_default="byPage"
    )

    project: Mapped["Project"] = relationship("Project", back_populates="property_daily")


class GSCKeywordDaily(Base):
    __tablename__ = "gsc_keyword_daily"
    __table_args__ = (
        Index("ix_keyword_detail", "project_id", "query", "search_type", "date"),
        Index("ix_gsc_keyword_report_range", "project_id", "search_type", "date"),
        UniqueConstraint(
            "project_id", "date", "query", "search_type", name="uq_gsc_keyword_daily"
        ),
        Index("ix_gsc_keyword_daily_project_date", "project_id", "date"),
        Index("ix_gsc_keyword_daily_query", "project_id", "query"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    ctr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    position: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    search_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="web", server_default="web"
    )

    project: Mapped["Project"] = relationship("Project", back_populates="keyword_daily")


class GSCPageDaily(Base):
    __tablename__ = "gsc_page_daily"
    __table_args__ = (
        Index("ix_gsc_page_report_range", "project_id", "search_type", "date"),
        UniqueConstraint(
            "project_id", "date", "page", "search_type", name="uq_gsc_page_daily"
        ),
        Index("ix_gsc_page_daily_project_date", "project_id", "date"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    page: Mapped[str] = mapped_column(Text, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    ctr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    position: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    search_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="web", server_default="web"
    )

    project: Mapped["Project"] = relationship("Project", back_populates="page_daily")


class GSCKeywordPageDaily(Base):
    __tablename__ = "gsc_keyword_page_daily"
    __table_args__ = (
        Index("ix_keyword_page_detail", "project_id", "query", "search_type", "date"),
        Index("ix_gsc_keyword_page_report_range", "project_id", "search_type", "date"),
        UniqueConstraint(
            "project_id", "date", "query", "page", "search_type", name="uq_gsc_kp_daily"
        ),
        Index("ix_gsc_kp_daily_project_date", "project_id", "date"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[str] = mapped_column(Text, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    ctr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    position: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    search_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="web", server_default="web"
    )

    project: Mapped["Project"] = relationship("Project", back_populates="keyword_page_daily")


class GSCCountryDaily(Base):
    __tablename__ = "gsc_country_daily"
    __table_args__ = (
        Index("ix_gsc_country_report_range", "project_id", "search_type", "date"),
        UniqueConstraint(
            "project_id", "date", "country", "search_type", name="uq_gsc_country_daily"
        ),
        Index("ix_gsc_country_daily_project_date", "project_id", "date"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    country: Mapped[str] = mapped_column(Text, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    ctr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    position: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    search_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="web", server_default="web"
    )

    project: Mapped["Project"] = relationship("Project", back_populates="country_daily")


class GSCDeviceDaily(Base):
    __tablename__ = "gsc_device_daily"
    __table_args__ = (
        Index("ix_gsc_device_report_range", "project_id", "search_type", "date"),
        UniqueConstraint(
            "project_id", "date", "device", "search_type", name="uq_gsc_device_daily"
        ),
        Index("ix_gsc_device_daily_project_date", "project_id", "date"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    device: Mapped[str] = mapped_column(Text, nullable=False)
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    ctr: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    position: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    search_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="web", server_default="web"
    )

    project: Mapped["Project"] = relationship("Project", back_populates="device_daily")


class SyncPartition(Base):
    aggregation_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    completeness: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    """Tracks atomic replacement and status per (project, dataset_type, search_type, date) partition."""
    __tablename__ = "sync_partitions"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "dataset_type",
            "search_type",
            "date",
            name="uq_sync_partitions_composite",
        ),
        Index("ix_sync_partitions_project_status", "project_id", "status"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    dataset_type: Mapped[str] = mapped_column(Text, nullable=False)
    search_type: Mapped[str] = mapped_column(
        Text, nullable=False, default="web", server_default="web"
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="pending", server_default="pending"
    )  # pending/in_progress/complete/failed
    row_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fetched_at: Mapped[Optional[datetime]] = mapped_column(UtcTimestamp(), nullable=True)
    sync_job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(),
        ForeignKey("sync_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship("Project", back_populates="sync_partitions")
    sync_job: Mapped[Optional["SyncJob"]] = relationship("SyncJob", back_populates="partitions")



class GSCRequestBudget(Base):
    __tablename__ = "gsc_request_budget"

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    requests: Mapped[int] = mapped_column(Integer, nullable=False)
