from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0006_query_performance_baseline"
down_revision = "0005_add_cluster_profile_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "query_performance_baselines",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("cluster_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("queryid", sa.String(length=64), nullable=False),
        sa.Column("query", sa.Text(), nullable=True),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mean_exec_time_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("m2_exec_time", sa.Float(), nullable=False, server_default="0"),
        sa.Column("last_calls", sa.Float(), nullable=False, server_default="0"),
        sa.Column("last_total_exec_time_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("last_captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            onupdate=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], name="fk_query_baseline_cluster"),
    )
    op.create_unique_constraint(
        "uq_query_performance_baseline",
        "query_performance_baselines",
        ["cluster_id", "queryid"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_query_performance_baseline", "query_performance_baselines", type_="unique")
    op.drop_table("query_performance_baselines")



















