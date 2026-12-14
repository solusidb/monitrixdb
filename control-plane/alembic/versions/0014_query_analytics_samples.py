"""Add query_analytics_samples for Postgres QAN history

Revision ID: 0014_query_analytics_samples
Revises: 0013_reports
Create Date: 2026-10-15

"""
from alembic import op
import sqlalchemy as sa


revision = "0014_query_analytics_samples"
down_revision = "0013_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "query_analytics_samples",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("cluster_id", sa.String(length=36), sa.ForeignKey("clusters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("queryid", sa.String(length=64), nullable=False),
        sa.Column("query_text", sa.Text(), nullable=True),
        sa.Column("database", sa.String(length=255), nullable=True),
        sa.Column("username", sa.String(length=255), nullable=True),
        sa.Column("calls", sa.Float(), nullable=False, server_default="0"),
        sa.Column("total_exec_time_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("mean_exec_time_ms", sa.Float(), nullable=False, server_default="0"),
        sa.Column("rows", sa.Float(), nullable=False, server_default="0"),
        sa.Column("shared_blks_hit", sa.Float(), nullable=False, server_default="0"),
        sa.Column("shared_blks_read", sa.Float(), nullable=False, server_default="0"),
        sa.Column("temp_blks_read", sa.Float(), nullable=False, server_default="0"),
        sa.Column("temp_blks_written", sa.Float(), nullable=False, server_default="0"),
        sa.Column("wal_bytes", sa.Float(), nullable=False, server_default="0"),
        sa.Column("delta_calls", sa.Float(), nullable=True),
        sa.Column("delta_total_exec_time_ms", sa.Float(), nullable=True),
        sa.Column("delta_rows", sa.Float(), nullable=True),
        sa.Column("delta_shared_blks_hit", sa.Float(), nullable=True),
        sa.Column("delta_shared_blks_read", sa.Float(), nullable=True),
        sa.Column("delta_temp_blks_written", sa.Float(), nullable=True),
        sa.Column("delta_wal_bytes", sa.Float(), nullable=True),
        sa.Column("interval_seconds", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "ix_qan_samples_cluster_captured",
        "query_analytics_samples",
        ["cluster_id", "captured_at"],
    )
    op.create_index(
        "ix_qan_samples_cluster_queryid_captured",
        "query_analytics_samples",
        ["cluster_id", "queryid", "captured_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_qan_samples_cluster_queryid_captured", table_name="query_analytics_samples")
    op.drop_index("ix_qan_samples_cluster_captured", table_name="query_analytics_samples")
    op.drop_table("query_analytics_samples")
