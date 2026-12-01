import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TopicCluster(Base):
    __tablename__ = "topic_clusters"
    __table_args__ = (Index("ix_topic_clusters_project", "project_id", "archived"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id",ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    preferred_page: Mapped[str] = mapped_column(Text, nullable=False, default="")
    importance: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    manual_name: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    automatic: Mapped[list] = mapped_column(JSON, nullable=False, default=list)


class TopicOverride(Base):
    __tablename__ = "topic_overrides"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id",ondelete="CASCADE"), primary_key=True)
    query: Mapped[str] = mapped_column(Text, primary_key=True)
    cluster_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(), ForeignKey("topic_clusters.id",ondelete="SET NULL"))


class TopicEvent(Base):
    __tablename__ = "topic_events"
    __table_args__ = (Index("ix_topic_events_project_date", "project_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id",ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda:datetime.now(timezone.utc))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
