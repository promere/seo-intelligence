import uuid
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, ForeignKey, Index, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class PreferredLandingPage(Base):
    __tablename__ = "preferred_landing_pages"
    __table_args__ = (Index("ix_preferred_landing_pages_lookup", "project_id","scope","target","effective_date"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id",ondelete="CASCADE"), nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[str] = mapped_column(Text, nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda:datetime.now(timezone.utc))


class CannibalizationReview(Base):
    __tablename__ = "cannibalization_reviews"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id",ondelete="CASCADE"), primary_key=True)
    query: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    follow_up: Mapped[date | None] = mapped_column(Date)
