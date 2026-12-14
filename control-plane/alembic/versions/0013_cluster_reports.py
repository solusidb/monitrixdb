"""Add cluster_reports table for persisted cluster reports

Revision ID: 0013_cluster_reports
Revises: 0012_alert_instances_node_id
Create Date: 2026-07-13

"""
from alembic import op
import sqlalchemy as sa


revision = "0013_reports"
down_revision = "0012_alert_instances_node_id"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cluster_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("cluster_id", sa.Uuid(), sa.ForeignKey("clusters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("report_type", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="completed"),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_cluster_reports_cluster_id", "cluster_reports", ["cluster_id"])


def downgrade():
    op.drop_index("ix_cluster_reports_cluster_id", table_name="cluster_reports")
    op.drop_table("cluster_reports")
