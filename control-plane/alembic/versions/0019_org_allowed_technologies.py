"""organizations.allowed_technologies

Revision ID: 0019_org_allowed_technologies
Revises: 0018_multi_tenant
Create Date: 2026-10-28

"""
from alembic import op
import sqlalchemy as sa


revision = "0019_org_allowed_technologies"
down_revision = "0018_multi_tenant"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("allowed_technologies", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("organizations", "allowed_technologies")
