"""Multi-tenant: app_settings + user org binding

Revision ID: 0018_multi_tenant
Revises: 0017_org_company_profile
Create Date: 2026-10-28

"""
from alembic import op
import sqlalchemy as sa


revision = "0018_multi_tenant"
down_revision = "0017_org_company_profile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(length=128), primary_key=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.add_column("app_users", sa.Column("organization_id", sa.String(length=36), nullable=True))
    op.add_column(
        "app_users",
        sa.Column("is_platform_admin", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.create_index("ix_app_users_organization_id", "app_users", ["organization_id"])
    # Built-in admin becomes platform admin by default (boolean literals for Postgres)
    op.execute("UPDATE app_users SET is_platform_admin = TRUE WHERE is_builtin = TRUE")


def downgrade() -> None:
    op.drop_index("ix_app_users_organization_id", table_name="app_users")
    op.drop_column("app_users", "is_platform_admin")
    op.drop_column("app_users", "organization_id")
    op.drop_table("app_settings")
