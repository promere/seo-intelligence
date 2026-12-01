"""Persistent crawl frontier, historical evidence and stable finding reviews."""

from alembic import op
import sqlalchemy as sa

revision = "009_site_audit"
down_revision = "008_topics"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("crawl_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.Text(), nullable=False), sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("ended_at", sa.DateTime(timezone=True)))
    op.create_index("ix_crawl_runs_project", "crawl_runs", ["project_id", "created_at"])
    op.create_table("crawl_urls",
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("crawl_runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("url", sa.Text(), primary_key=True), sa.Column("original", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False), sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False), sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True)), sa.Column("evidence", sa.JSON(), nullable=False))
    op.create_index("ix_crawl_urls_queue", "crawl_urls", ["run_id", "state", "depth", "url"])
    op.create_table("audit_findings",
        sa.Column("run_id", sa.Uuid(), sa.ForeignKey("crawl_runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("issue_id", sa.Text(), primary_key=True), sa.Column("url", sa.Text(), nullable=False),
        sa.Column("rule", sa.Text(), nullable=False), sa.Column("category", sa.Text(), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False), sa.Column("evidence", sa.JSON(), nullable=False))
    op.create_index("ix_audit_findings_filters", "audit_findings", ["run_id", "severity", "category"])
    op.create_table("audit_reviews",
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("issue_id", sa.Text(), primary_key=True), sa.Column("status", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False))


def downgrade():
    for name in ("audit_reviews", "audit_findings", "crawl_urls", "crawl_runs"):
        op.drop_table(name)
