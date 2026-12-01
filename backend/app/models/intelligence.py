import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class KeywordProfile(Base):
    __tablename__ = "keyword_profiles"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    query: Mapped[str] = mapped_column(Text, primary_key=True)
    tracked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    importance: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    brand: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)


class KeywordGroup(Base):
    __tablename__ = "keyword_groups"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    rules: Mapped[list] = mapped_column(JSON, nullable=False)
    members: Mapped[list] = mapped_column(JSON, nullable=False)
