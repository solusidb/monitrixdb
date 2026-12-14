from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0004_profiles'
down_revision = '0003_restores'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'infrastructure_profiles',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('project_id', postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('provider_type', sa.Text(), nullable=False),
        sa.Column('is_default', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('status', sa.Text(), nullable=False, server_default='draft'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_table(
        'profile_configs',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('profile_id', postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column('key', sa.Text(), nullable=False),
        sa.Column('value', sa.Text(), nullable=False),
    )
    op.create_table(
        'credential_refs',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('profile_id', postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column('vault_path', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )


def downgrade() -> None:
    op.drop_table('credential_refs')
    op.drop_table('profile_configs')
    op.drop_table('infrastructure_profiles')































