"""Preferred-page history and cannibalization reviews."""
from alembic import op
import sqlalchemy as sa

revision = "007_cannibalization"
down_revision = "006_analysis_queue"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("preferred_landing_pages",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("project_id",sa.Uuid(),sa.ForeignKey("projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("scope",sa.Text(),nullable=False), sa.Column("target",sa.Text(),nullable=False),
        sa.Column("page",sa.Text(),nullable=False), sa.Column("notes",sa.Text(),nullable=False),
        sa.Column("effective_date",sa.Date(),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
    )
    op.create_index("ix_preferred_landing_pages_lookup","preferred_landing_pages",["project_id","scope","target","effective_date"])
    op.create_table("cannibalization_reviews",
        sa.Column("project_id",sa.Uuid(),sa.ForeignKey("projects.id",ondelete="CASCADE"),primary_key=True),
        sa.Column("query",sa.Text(),primary_key=True),sa.Column("status",sa.Text(),nullable=False),
        sa.Column("notes",sa.Text(),nullable=False),sa.Column("follow_up",sa.Date()),
    )


def downgrade():
    op.drop_table("cannibalization_reviews")
    op.drop_table("preferred_landing_pages")
