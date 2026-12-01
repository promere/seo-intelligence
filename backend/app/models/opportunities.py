"""Persistent opportunity analysis, workflow, and manual optimization actions."""

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Date, ForeignKey, Index, JSON, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UtcTimestamp


class OpportunityReview(Base):
    __tablename__ = "opportunity_reviews"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    target_type: Mapped[str] = mapped_column(Text, primary_key=True)
    target: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcTimestamp(), default=lambda: datetime.now(timezone.utc))


class OpportunityAnalysis(Base):
    __tablename__ = "opportunity_analyses"
    __table_args__ = (Index("ix_opportunity_analyses_project_created", "project_id", "created_at"),)

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    digest: Mapped[str] = mapped_column(Text, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UtcTimestamp(), default=lambda: datetime.now(timezone.utc))
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)


class OptimizationAction(Base):
    __tablename__ = "optimization_actions"
    __table_args__ = (Index("ix_optimization_actions_project_date", "project_id", "action_date"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    action_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_type: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    expected_outcome: Mapped[str] = mapped_column(Text, nullable=False)
    follow_up_date: Mapped[date | None] = mapped_column(Date)
