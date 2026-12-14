"""Add scheduling metadata to backup plans

Revision ID: 0007_backup_plan_state
Revises: 0006_query_performance_baseline
Create Date: 2025-11-13 11:40:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0007_backup_plan_state"
down_revision: Union[str, None] = "0006_query_performance_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "backup_plans",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
    )
    op.add_column(
        "backup_plans",
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "backup_plans",
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "backup_plans",
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "backup_plans",
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "backup_plans",
        sa.Column("last_status", sa.Text(), nullable=True),
    )
    op.add_column(
        "backup_plans",
        sa.Column("last_error", sa.Text(), nullable=True),
    )

    op.create_index(
        "ix_backup_plans_next_run_at",
        "backup_plans",
        ["next_run_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_backup_plans_next_run_at", table_name="backup_plans")
    op.drop_column("backup_plans", "last_error")
    op.drop_column("backup_plans", "last_status")
    op.drop_column("backup_plans", "last_success_at")
    op.drop_column("backup_plans", "last_run_at")
    op.drop_column("backup_plans", "next_run_at")
    op.drop_column("backup_plans", "enabled")
    op.drop_column("backup_plans", "updated_at")

