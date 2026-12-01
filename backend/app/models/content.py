"""Editorial work and immutable evidence kept separate from crawler data."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, Index, JSON, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UtcTimestamp


def now():
    return datetime.now(timezone.utc)


class ContentBrief(Base):
    __tablename__ = "content_briefs"
    __table_args__ = (Index("ix_content_brief_project", "project_id", "updated_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UtcTimestamp, default=now, onupdate=now)

class WebsiteChange(Base):
    __tablename__ = "website_changes"
    __table_args__ = (Index("ix_website_change_timeline", "project_id", "observed_at"),)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(UtcTimestamp)
    evidence: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(Text, default="Open")
    notes: Mapped[str] = mapped_column(Text, default="")
    action_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("optimization_actions.id", ondelete="SET NULL"))

class ActionLifecycle(Base):
    __tablename__ = "action_lifecycle"
    action_id: Mapped[uuid.UUID] = mapped_column(Uuid,ForeignKey("optimization_actions.id",ondelete="CASCADE"),primary_key=True)
    details: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(UtcTimestamp,default=now,onupdate=now)


class ActionEvaluation(Base):
    __tablename__ = "action_evaluations"
    __table_args__ = (Index("ix_action_evaluation_history","action_id","created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid,primary_key=True,default=uuid.uuid4)
    action_id: Mapped[uuid.UUID] = mapped_column(Uuid,ForeignKey("optimization_actions.id",ondelete="CASCADE"))
    job_id: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcTimestamp,default=now)

class InvestigationReview(Base):
    __tablename__ = "investigation_reviews"
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid,ForeignKey("projects.id",ondelete="CASCADE"),primary_key=True)
    key: Mapped[str] = mapped_column(Text,primary_key=True)
    status: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(UtcTimestamp, default=now, onupdate=now)
