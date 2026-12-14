"""Add cluster_slo_configs table

Revision ID: 0011_cluster_slo_config
Revises: 0010_alert_rules_on_delete_cascade
Create Date: 2025-12-17
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSON


# revision identifiers, used by Alembic.
revision = "0011_cluster_slo_config"
down_revision = "0010_alert_rules_on_delete_cascade"
branch_labels = None
depends_on = None


def upgrade() -> None:
  op.create_table(
      "cluster_slo_configs",
      sa.Column("id", sa.String(length=36), primary_key=True),
      sa.Column("cluster_id", sa.String(length=36), sa.ForeignKey("clusters.id"), nullable=False, unique=True),
      sa.Column("objectives", JSON, nullable=False, server_default="{}"),
      sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
      sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
  )


def downgrade() -> None:
  op.drop_table("cluster_slo_configs")

