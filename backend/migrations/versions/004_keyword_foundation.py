"""Add keyword profiles and configurable groups."""

from alembic import op
import sqlalchemy as sa

revision = "004_keyword_foundation"
down_revision = "003_sqlite_queue"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "keyword_profiles",
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("query", sa.Text(), primary_key=True),
        sa.Column("tracked", sa.Boolean(), nullable=False),
        sa.Column("importance", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("brand", sa.Text()),
        sa.Column("language", sa.Text()),
    )
    op.create_table(
        "keyword_groups",
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("name", sa.Text(), primary_key=True),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("members", sa.JSON(), nullable=False),
    )
    op.create_index("ix_keyword_detail", "gsc_keyword_daily", ["project_id", "query", "search_type", "date"])
    op.create_index("ix_keyword_page_detail", "gsc_keyword_page_daily", ["project_id", "query", "search_type", "date"])


def downgrade():
    op.drop_index("ix_keyword_page_detail", table_name="gsc_keyword_page_daily")
    op.drop_index("ix_keyword_detail", table_name="gsc_keyword_daily")
    op.drop_table("keyword_groups")
    op.drop_table("keyword_profiles")
