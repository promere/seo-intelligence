"""Google inspection queue, inventory provenance and historical evidence."""

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Date, ForeignKey, Index, Integer, JSON, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UtcTimestamp


def utcnow():
    return datetime.now(timezone.utc)


class InventorySource(Base):
    __tablename__ = "index_inventory_sources"
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    url: Mapped[str] = mapped_column(Text, primary_key=True)
    source: Mapped[str] = mapped_column(Text, primary_key=True)
    original: Mapped[str] = mapped_column(Text, primary_key=True)


class InspectionJob(Base):
    __tablename__ = "index_inspection_jobs"
    __table_args__ = (Index("ix_inspection_queue", "status", "available", "priority"),)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    url: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=100)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available: Mapped[datetime] = mapped_column(UtcTimestamp, default=utcnow)
    error: Mapped[str | None] = mapped_column(Text)


class Inspection(Base):
    __tablename__ = "index_inspections"
    __table_args__ = (Index("ix_inspection_history", "project_id", "url", "checked_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    url: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(UtcTimestamp, default=utcnow)
    category: Mapped[str] = mapped_column(Text)
    response: Mapped[dict] = mapped_column(JSON)


class InspectionBudget(Base):
    __tablename__ = "index_inspection_budget"
    property: Mapped[str] = mapped_column(Text, primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    used: Mapped[int] = mapped_column(Integer)


class InspectionReview(Base):
    __tablename__ = "index_inspection_reviews"
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    url: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text)
    evidence_key: Mapped[str] = mapped_column(Text)

class InspectionReviewEvent(Base):
    __tablename__ = "index_inspection_review_events"
    __table_args__ = (Index("ix_inspection_review_history", "project_id", "url", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    url: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcTimestamp, default=utcnow)
    status: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text)
    evidence_key: Mapped[str] = mapped_column(Text)
