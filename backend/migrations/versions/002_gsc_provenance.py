"""Record Search Console request budgets and partition provenance."""

import sqlalchemy as sa
from alembic import op

revision = "002_gsc_provenance"
down_revision = "001_phase1_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sync_partitions", sa.Column("aggregation_type", sa.String(), nullable=True))
    op.add_column("sync_partitions", sa.Column("completeness", sa.String(), nullable=True))
    op.create_table(
        "gsc_request_budget",
        sa.Column("date", sa.Date(), primary_key=True),
        sa.Column("requests", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("gsc_request_budget")
    op.drop_column("sync_partitions", "completeness")
    op.drop_column("sync_partitions", "aggregation_type")
