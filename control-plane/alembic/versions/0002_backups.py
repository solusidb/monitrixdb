from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0002_backups'
down_revision = '0001_initial'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'backup_plans',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('cluster_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('clusters.id'), nullable=False),
        sa.Column('schedule', sa.Text(), nullable=False),
        sa.Column('retention', sa.Text(), nullable=False),
        sa.Column('encryption_policy', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_table(
        'backup_runs',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('cluster_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('clusters.id'), nullable=False),
        sa.Column('plan_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('backup_plans.id'), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('completed_at', sa.DateTime(timezone=True)),
        sa.Column('status', sa.Text(), server_default='running', nullable=False),
        sa.Column('artifact_uri', sa.Text()),
        sa.Column('checksum', sa.Text()),
        sa.Column('size_bytes', sa.Integer()),
        sa.Column('metadata', sa.JSON(), server_default='{}', nullable=False),
    )


def downgrade():
    op.drop_table('backup_runs')
    op.drop_table('backup_plans')































