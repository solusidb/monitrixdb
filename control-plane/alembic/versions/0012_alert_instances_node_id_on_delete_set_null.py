"""Set alert_instances.node_id FK to ON DELETE SET NULL

When a node is deleted, any alert_instances referencing it will have node_id
set to NULL instead of blocking the delete. Fixes FK violation during cluster deletion.

Revision ID: 0012_alert_instances_node_id
Revises: 0011_cluster_slo_config
Create Date: 2026-02-18

"""
from alembic import op
from sqlalchemy import text


revision = "0012_alert_instances_node_id"
down_revision = "0011_cluster_slo_config"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    # Drop and recreate alert_instances.node_id FK with ON DELETE SET NULL
    op.execute(text("ALTER TABLE alert_instances DROP CONSTRAINT IF EXISTS alert_instances_node_id_fkey"))
    op.execute(
        text(
            "ALTER TABLE alert_instances ADD CONSTRAINT alert_instances_node_id_fkey "
            "FOREIGN KEY (node_id) REFERENCES nodes(id) ON DELETE SET NULL"
        )
    )


def downgrade():
    op.execute(text("ALTER TABLE alert_instances DROP CONSTRAINT IF EXISTS alert_instances_node_id_fkey"))
    op.execute(
        text(
            "ALTER TABLE alert_instances ADD CONSTRAINT alert_instances_node_id_fkey "
            "FOREIGN KEY (node_id) REFERENCES nodes(id)"
        )
    )
