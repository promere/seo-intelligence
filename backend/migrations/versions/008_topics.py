"""Stable topic identities with separate manual keyword assignments."""
from alembic import op
import sqlalchemy as sa

revision = "008_topics"
down_revision = "007_cannibalization"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("topic_clusters",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("project_id",sa.Uuid(),sa.ForeignKey("projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("name",sa.Text(),nullable=False),sa.Column("description",sa.Text(),nullable=False),
        sa.Column("notes",sa.Text(),nullable=False),sa.Column("preferred_page",sa.Text(),nullable=False),
        sa.Column("importance",sa.Integer(),nullable=False),sa.Column("archived",sa.Boolean(),nullable=False),
        sa.Column("manual_name",sa.Boolean(),nullable=False),sa.Column("automatic",sa.JSON(),nullable=False),
    )
    op.create_index("ix_topic_clusters_project","topic_clusters",["project_id","archived"])
    op.create_table("topic_overrides",
        sa.Column("project_id",sa.Uuid(),sa.ForeignKey("projects.id",ondelete="CASCADE"),primary_key=True),
        sa.Column("query",sa.Text(),primary_key=True),
        sa.Column("cluster_id",sa.Uuid(),sa.ForeignKey("topic_clusters.id",ondelete="SET NULL")),
    )
    op.create_table("topic_events",
        sa.Column("id",sa.Uuid(),primary_key=True),
        sa.Column("project_id",sa.Uuid(),sa.ForeignKey("projects.id",ondelete="CASCADE"),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("action",sa.Text(),nullable=False),sa.Column("payload",sa.JSON(),nullable=False),
    )
    op.create_index("ix_topic_events_project_date","topic_events",["project_id","created_at"])


def downgrade():
    op.drop_table("topic_events")
    op.drop_table("topic_overrides")
    op.drop_table("topic_clusters")
