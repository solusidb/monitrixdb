"""organizations license_key, license_features, AI token quota

Revision ID: 0020_org_license_ai_tokens
Revises: 0019_org_allowed_technologies
Create Date: 2026-10-28

"""
from alembic import op
import sqlalchemy as sa


revision = "0020_org_license_ai_tokens"
down_revision = "0019_org_allowed_technologies"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Idempotent: datasphere_provision may already have added these via ALTER TABLE.
    op.execute("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS license_key TEXT")
    op.execute("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS license_features JSON")
    op.execute("ALTER TABLE organizations ADD COLUMN IF NOT EXISTS token_limit INTEGER")
    op.execute(
        "ALTER TABLE organizations ADD COLUMN IF NOT EXISTS tokens_used INTEGER NOT NULL DEFAULT 0"
    )


def downgrade() -> None:
    op.drop_column("organizations", "tokens_used")
    op.drop_column("organizations", "token_limit")
    op.drop_column("organizations", "license_features")
    op.drop_column("organizations", "license_key")
