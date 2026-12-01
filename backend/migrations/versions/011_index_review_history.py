"""Append indexing review events."""

from alembic import op
import sqlalchemy as sa

revision = "011_index_review_history"
down_revision = "010_indexing"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "index_inspection_review_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("project_id", sa.Uuid, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("notes", sa.Text, nullable=False),
        sa.Column("evidence_key", sa.Text, nullable=False),
    )
    op.create_index("ix_inspection_review_history", "index_inspection_review_events", ["project_id", "url", "created_at"])


def downgrade():
    op.drop_table("index_inspection_review_events")
