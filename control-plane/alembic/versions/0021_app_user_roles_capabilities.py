"""Add role_key and capabilities to app_users

Revision ID: 0021_app_user_rbac_caps
Revises: 0020_org_license_ai_tokens
Create Date: 2026-11-02

"""
from alembic import op
import sqlalchemy as sa


revision = "0021_app_user_rbac_caps"
down_revision = "0020_org_license_ai_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "app_users",
        sa.Column("role_key", sa.String(length=64), nullable=False, server_default="custom"),
    )
    op.add_column(
        "app_users",
        sa.Column("capabilities", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("app_users", "capabilities")
    op.drop_column("app_users", "role_key")
