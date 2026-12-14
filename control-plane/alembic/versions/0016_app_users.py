"""Dashboard app_users for Settings RBAC

Revision ID: 0016_app_users
Revises: 0015_merge_heads
Create Date: 2026-10-28

"""
from alembic import op
import sqlalchemy as sa


revision = "0016_app_users"
down_revision = "0015_merge_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_users",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("username", sa.String(length=128), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("auth_source", sa.String(length=32), nullable=False, server_default="password"),
        sa.Column("access_mode", sa.String(length=16), nullable=False, server_default="full"),
        sa.Column("allowed_menus", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("is_builtin", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_app_users_username", "app_users", ["username"], unique=True)
    op.create_index("ix_app_users_email", "app_users", ["email"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_app_users_email", table_name="app_users")
    op.drop_index("ix_app_users_username", table_name="app_users")
    op.drop_table("app_users")
