"""001_phase1_initial

Revision ID: 001_phase1_initial
Revises:
Create Date: 2026-11-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "001_phase1_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. projects table
    op.create_table(
        "projects",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("primary_domain", sa.Text(), nullable=False),
        sa.Column("gsc_property_id", sa.Text(), nullable=False),
        sa.Column("gsc_property_type", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text(), server_default="other", nullable=False),
        sa.Column("timezone", sa.Text(), server_default="Europe/Istanbul", nullable=False),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column(
            "settings",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "gsc_property_type IN ('domain', 'url-prefix')",
            name="ck_projects_gsc_property_type",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'archived')",
            name="ck_projects_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("gsc_property_id"),
    )

    # 2. sync_jobs table
    op.create_table(
        "sync_jobs",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("records_imported", sa.Integer(), server_default="0", nullable=False),
        sa.Column("api_requests", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sync_jobs_project_id", "sync_jobs", ["project_id"])
    op.create_index("ix_sync_jobs_status", "sync_jobs", ["status"])

    # 3. gsc_property_daily table
    op.create_table(
        "gsc_property_daily",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("clicks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("impressions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ctr", sa.Float(), nullable=True),
        sa.Column("position", sa.Float(), nullable=True),
        sa.Column("search_type", sa.Text(), server_default="web", nullable=False),
        sa.Column("aggregation_type", sa.Text(), server_default="byPage", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "date", "search_type", name="uq_gsc_property_daily"),
    )
    op.create_index(
        "ix_gsc_property_daily_project_date",
        "gsc_property_daily",
        ["project_id", "date"],
    )

    # 4. gsc_keyword_daily table
    op.create_table(
        "gsc_keyword_daily",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("clicks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("impressions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ctr", sa.Float(), nullable=True),
        sa.Column("position", sa.Float(), nullable=True),
        sa.Column("search_type", sa.Text(), server_default="web", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id", "date", "query", "search_type", name="uq_gsc_keyword_daily"
        ),
    )
    op.create_index(
        "ix_gsc_keyword_daily_project_date",
        "gsc_keyword_daily",
        ["project_id", "date"],
    )
    op.create_index(
        "ix_gsc_keyword_daily_query",
        "gsc_keyword_daily",
        ["project_id", "query"],
    )

    # 5. gsc_page_daily table
    op.create_table(
        "gsc_page_daily",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("page", sa.Text(), nullable=False),
        sa.Column("clicks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("impressions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ctr", sa.Float(), nullable=True),
        sa.Column("position", sa.Float(), nullable=True),
        sa.Column("search_type", sa.Text(), server_default="web", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "date", "page", "search_type", name="uq_gsc_page_daily"),
    )
    op.create_index(
        "ix_gsc_page_daily_project_date",
        "gsc_page_daily",
        ["project_id", "date"],
    )

    # 6. gsc_keyword_page_daily table
    op.create_table(
        "gsc_keyword_page_daily",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("page", sa.Text(), nullable=False),
        sa.Column("clicks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("impressions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ctr", sa.Float(), nullable=True),
        sa.Column("position", sa.Float(), nullable=True),
        sa.Column("search_type", sa.Text(), server_default="web", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id", "date", "query", "page", "search_type", name="uq_gsc_kp_daily"
        ),
    )
    op.create_index(
        "ix_gsc_kp_daily_project_date",
        "gsc_keyword_page_daily",
        ["project_id", "date"],
    )

    # 7. gsc_country_daily table
    op.create_table(
        "gsc_country_daily",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("country", sa.Text(), nullable=False),
        sa.Column("clicks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("impressions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ctr", sa.Float(), nullable=True),
        sa.Column("position", sa.Float(), nullable=True),
        sa.Column("search_type", sa.Text(), server_default="web", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id", "date", "country", "search_type", name="uq_gsc_country_daily"
        ),
    )
    op.create_index(
        "ix_gsc_country_daily_project_date",
        "gsc_country_daily",
        ["project_id", "date"],
    )

    # 8. gsc_device_daily table
    op.create_table(
        "gsc_device_daily",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("device", sa.Text(), nullable=False),
        sa.Column("clicks", sa.Integer(), server_default="0", nullable=False),
        sa.Column("impressions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ctr", sa.Float(), nullable=True),
        sa.Column("position", sa.Float(), nullable=True),
        sa.Column("search_type", sa.Text(), server_default="web", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id", "date", "device", "search_type", name="uq_gsc_device_daily"
        ),
    )
    op.create_index(
        "ix_gsc_device_daily_project_date",
        "gsc_device_daily",
        ["project_id", "date"],
    )

    # 9. sync_partitions table
    op.create_table(
        "sync_partitions",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_type", sa.Text(), nullable=False),
        sa.Column("search_type", sa.Text(), server_default="web", nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), server_default="pending", nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_job_id", sa.Uuid(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sync_job_id"], ["sync_jobs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id",
            "dataset_type",
            "search_type",
            "date",
            name="uq_sync_partitions_composite",
        ),
    )
    op.create_index(
        "ix_sync_partitions_project_status",
        "sync_partitions",
        ["project_id", "status"],
    )

    # 10. job_runs table
    op.create_table(
        "job_runs",
        sa.Column(
            "id",
            sa.Uuid(),
            nullable=False,
        ),
        sa.Column("job_name", sa.Text(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("lock_key", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.Text(), server_default="running", nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.current_timestamp(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "output_summary",
            sa.JSON(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_job_runs_job_name",
        "job_runs",
        ["job_name", sa.text("started_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("ix_job_runs_job_name", table_name="job_runs")
    op.drop_table("job_runs")

    op.drop_index("ix_sync_partitions_project_status", table_name="sync_partitions")
    op.drop_table("sync_partitions")

    op.drop_index("ix_gsc_device_daily_project_date", table_name="gsc_device_daily")
    op.drop_table("gsc_device_daily")

    op.drop_index("ix_gsc_country_daily_project_date", table_name="gsc_country_daily")
    op.drop_table("gsc_country_daily")

    op.drop_index("ix_gsc_kp_daily_project_date", table_name="gsc_keyword_page_daily")
    op.drop_table("gsc_keyword_page_daily")

    op.drop_index("ix_gsc_page_daily_project_date", table_name="gsc_page_daily")
    op.drop_table("gsc_page_daily")

    op.drop_index("ix_gsc_keyword_daily_query", table_name="gsc_keyword_daily")
    op.drop_index("ix_gsc_keyword_daily_project_date", table_name="gsc_keyword_daily")
    op.drop_table("gsc_keyword_daily")

    op.drop_index("ix_gsc_property_daily_project_date", table_name="gsc_property_daily")
    op.drop_table("gsc_property_daily")

    op.drop_index("ix_sync_jobs_status", table_name="sync_jobs")
    op.drop_index("ix_sync_jobs_project_id", table_name="sync_jobs")
    op.drop_table("sync_jobs")

    op.drop_table("projects")
