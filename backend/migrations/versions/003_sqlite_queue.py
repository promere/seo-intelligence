"""Add SQLite report and queue indexes."""

from alembic import op
import sqlalchemy as sa

revision = "003_sqlite_queue"
down_revision = "002_gsc_provenance"
branch_labels = None
depends_on = None

DATASETS = ("property", "keyword", "page", "keyword_page", "country", "device")


def upgrade():
    # Preserve completed history and close duplicate legacy queue entries before adding the constraint.
    op.execute(sa.text("""
        UPDATE sync_jobs SET status = 'cancelled', completed_at = CURRENT_TIMESTAMP,
            error_message = 'Duplicate active job replaced during queue migration.'
        WHERE id IN (
            SELECT id FROM (
                SELECT id, ROW_NUMBER() OVER (
                    PARTITION BY project_id, job_type
                    ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END, created_at, id
                ) AS sequence
                FROM sync_jobs WHERE status IN ('pending', 'running')
            ) WHERE sequence > 1
        )
    """))
    op.create_index("ix_sync_jobs_queue", "sync_jobs", ["status", "created_at"])
    op.create_index(
        "uq_sync_jobs_active", "sync_jobs", ["project_id", "job_type"], unique=True,
        sqlite_where=sa.text("status IN ('pending', 'running')"),
    )
    for dataset in DATASETS:
        op.create_index(f"ix_gsc_{dataset}_report_range", f"gsc_{dataset}_daily", ["project_id", "search_type", "date"])


def downgrade():
    for dataset in DATASETS:
        op.drop_index(f"ix_gsc_{dataset}_report_range", table_name=f"gsc_{dataset}_daily")
    op.drop_index("uq_sync_jobs_active", table_name="sync_jobs")
    op.drop_index("ix_sync_jobs_queue", table_name="sync_jobs")
