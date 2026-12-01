"""Persistent native analysis queue."""

from alembic import op
import sqlalchemy as sa

revision = "006_analysis_queue"
down_revision = "005_opportunities"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("analysis_jobs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.Text()),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_analysis_jobs_queue", "analysis_jobs", ["status", "created_at"])


def downgrade():
    op.drop_table("analysis_jobs")
