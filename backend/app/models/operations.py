"""Persistent local operations records."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, Integer, JSON, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UtcTimestamp


def utcnow():
    return datetime.now(timezone.utc)


class ReportArtifact(Base):
    __tablename__ = "report_artifacts"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    job_id: Mapped[str] = mapped_column(Text, ForeignKey("analysis_jobs.id", ondelete="CASCADE"), index=True)
    format: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcTimestamp, default=utcnow)


class OperationsSetting(Base):
    __tablename__ = "operations_settings"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class LocalTask(Base):
    __tablename__ = "local_tasks"
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    state: Mapped[dict] = mapped_column(JSON, default=dict)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_project_updated", "project_id", "updated_at"),)
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"))
    fingerprint: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UtcTimestamp, default=utcnow)
    until: Mapped[datetime | None] = mapped_column(UtcTimestamp)


class NotificationEvent(Base):
    __tablename__ = "notification_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notification_key: Mapped[str] = mapped_column(Text,ForeignKey("notifications.key",ondelete="CASCADE"),index=True)
    status: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UtcTimestamp, default=utcnow)


class SavedView(Base):
    __tablename__ = "saved_views"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("projects.id",ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    config: Mapped[dict] = mapped_column(JSON)

from sqlalchemy import LargeBinary


class CrawlText(Base):
    __tablename__ = "retained_crawl_text"
    key: Mapped[str] = mapped_column(Text,primary_key=True)
    payload: Mapped[bytes] = mapped_column(LargeBinary)
