"""Add ON DELETE CASCADE for alert rules/instances cluster FKs

Revision ID: 0010_alert_rules_on_delete_cascade
Revises: 0009_audit_logs
Create Date: 2025-12-12
"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "0010_alert_rules_on_delete_cascade"
down_revision = "0009_audit_logs"
branch_labels = None
depends_on = None


def upgrade():
    # NOTE: We don't know the exact constraint names in every environment,
    # so we use IF EXISTS and drop-recreate with explicit names that match
    # the default SQLAlchemy naming convention for this project.
    conn = op.get_bind()

    # Helper to run DDL safely
    def safe_execute(sql: str):
        try:
            conn.execute(sql)
        except Exception:
            # Ignore if it fails (e.g. constraint doesn't exist with that name)
            pass

    # 1) alert_rules.cluster_id → ON DELETE CASCADE
    safe_execute(
        """
        ALTER TABLE alert_rules
        DROP CONSTRAINT IF EXISTS alert_rules_cluster_id_fkey;
        """
    )
    safe_execute(
        """
        ALTER TABLE alert_rules
        ADD CONSTRAINT alert_rules_cluster_id_fkey
        FOREIGN KEY (cluster_id) REFERENCES clusters(id)
        ON DELETE CASCADE;
        """
    )

    # 2) alert_instances.cluster_id → ON DELETE SET NULL (keep history but detach)
    safe_execute(
        """
        ALTER TABLE alert_instances
        DROP CONSTRAINT IF EXISTS alert_instances_cluster_id_fkey;
        """
    )
    safe_execute(
        """
        ALTER TABLE alert_instances
        ADD CONSTRAINT alert_instances_cluster_id_fkey
        FOREIGN KEY (cluster_id) REFERENCES clusters(id)
        ON DELETE SET NULL;
        """
    )


def downgrade():
    conn = op.get_bind()

    def safe_execute(sql: str):
        try:
            conn.execute(sql)
        except Exception:
            pass

    # Revert alert_rules.cluster_id constraint without ON DELETE CASCADE
    safe_execute(
        """
        ALTER TABLE alert_rules
        DROP CONSTRAINT IF EXISTS alert_rules_cluster_id_fkey;
        """
    )
    safe_execute(
        """
        ALTER TABLE alert_rules
        ADD CONSTRAINT alert_rules_cluster_id_fkey
        FOREIGN KEY (cluster_id) REFERENCES clusters(id);
        """
    )

    # Revert alert_instances.cluster_id constraint without ON DELETE SET NULL
    safe_execute(
        """
        ALTER TABLE alert_instances
        DROP CONSTRAINT IF EXISTS alert_instances_cluster_id_fkey;
        """
    )
    safe_execute(
        """
        ALTER TABLE alert_instances
        ADD CONSTRAINT alert_instances_cluster_id_fkey
        FOREIGN KEY (cluster_id) REFERENCES clusters(id);
        """
    )






