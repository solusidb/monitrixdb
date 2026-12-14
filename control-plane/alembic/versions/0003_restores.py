from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0003_restores'
down_revision = '0002_backups'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'restore_runs',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('cluster_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('clusters.id'), nullable=False),
        sa.Column('source_run_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('backup_runs.id'), nullable=True),
        sa.Column('target_timestamp', sa.DateTime(timezone=True)),
        sa.Column('status', sa.Text(), server_default='running', nullable=False),
        sa.Column('sandbox_endpoint', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )


def downgrade():
    op.drop_table('restore_runs')
































