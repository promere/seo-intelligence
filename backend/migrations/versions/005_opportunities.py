"""Add persistent opportunity workflow, report history, and manual actions."""

from alembic import op
import sqlalchemy as sa

revision = "005_opportunities"
down_revision = "004_keyword_foundation"
branch_labels = None
depends_on = None


def project_key(*, primary_key=False):
    return sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"),
                     primary_key=primary_key, nullable=False)


def upgrade():
    op.create_table(
        "opportunity_reviews", project_key(primary_key=True),
        sa.Column("target_type", sa.Text(), primary_key=True),
        sa.Column("target", sa.Text(), primary_key=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "opportunity_analyses", project_key(primary_key=True),
        sa.Column("digest", sa.Text(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index("ix_opportunity_analyses_project_created", "opportunity_analyses", ["project_id", "created_at"])
    op.create_table(
        "optimization_actions", sa.Column("id", sa.Uuid(), primary_key=True), project_key(),
        sa.Column("action_date", sa.Date(), nullable=False),
        sa.Column("target_type", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("expected_outcome", sa.Text(), nullable=False),
        sa.Column("follow_up_date", sa.Date()),
    )
    op.create_index("ix_optimization_actions_project_date", "optimization_actions", ["project_id", "action_date"])


def downgrade():
    op.drop_table("optimization_actions")
    op.drop_table("opportunity_analyses")
    op.drop_table("opportunity_reviews")
