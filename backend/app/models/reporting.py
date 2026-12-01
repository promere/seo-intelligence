"""Local priority decisions and reusable operational report definitions."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, JSON, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base, UtcTimestamp


def now():
    return datetime.now(timezone.utc)


class CommandDecision(Base):
    __tablename__ = "command_decisions"
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid,ForeignKey("projects.id",ondelete="CASCADE"),primary_key=True)
    key: Mapped[str] = mapped_column(Text,primary_key=True)
    fingerprint: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    until: Mapped[datetime | None] = mapped_column(UtcTimestamp)
    notes: Mapped[str] = mapped_column(Text)


class ReportDefinition(Base):
    __tablename__ = "report_definitions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid,primary_key=True,default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid,ForeignKey("projects.id",ondelete="CASCADE"),nullable=False)
    name: Mapped[str] = mapped_column(Text)
    config: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UtcTimestamp,default=now)
