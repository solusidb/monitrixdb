"""Add company profile fields to organizations

Revision ID: 0017_org_company_profile
Revises: 0016_app_users
Create Date: 2026-10-28

"""
from alembic import op
import sqlalchemy as sa


revision = "0017_org_company_profile"
down_revision = "0016_app_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("legal_name", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("website", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("primary_domain", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("industry", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("country", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("timezone", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("support_email", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("contact_name", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("contact_email", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("contact_phone", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("address", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("logo_url", sa.Text(), nullable=True))
    op.add_column("organizations", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "organizations",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    for col in (
        "updated_at",
        "description",
        "logo_url",
        "address",
        "contact_phone",
        "contact_email",
        "contact_name",
        "support_email",
        "timezone",
        "country",
        "industry",
        "primary_domain",
        "website",
        "legal_name",
    ):
        op.drop_column("organizations", col)
