from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'organizations',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_table(
        'projects',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('organization_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('organizations.id'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_table(
        'clusters',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('project_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('projects.id'), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('engine', sa.Text(), nullable=False),
        sa.Column('version', sa.Text(), nullable=False),
        sa.Column('topology', sa.Text(), nullable=False),
        sa.Column('environment', sa.Text(), nullable=False),
        sa.Column('region', sa.Text(), nullable=False),
        sa.Column('endpoints', sa.JSON(), server_default='{}', nullable=False),
        sa.Column('labels', sa.JSON(), server_default='{}', nullable=False),
        sa.Column('status', sa.Text(), server_default='provisioning', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_table(
        'nodes',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('cluster_id', postgresql.UUID(as_uuid=False), sa.ForeignKey('clusters.id'), nullable=False),
        sa.Column('hostname', sa.Text()),
        sa.Column('ip', sa.Text()),
        sa.Column('zone', sa.Text()),
        sa.Column('role', sa.Text()),
        sa.Column('machine_type', sa.Text()),
        sa.Column('storage_gb', sa.Integer()),
        sa.Column('state', sa.Text(), server_default='provisioning'),
        sa.Column('labels', sa.JSON(), server_default='{}', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_table(
        'jobs',
        sa.Column('id', postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column('type', sa.Text(), nullable=False),
        sa.Column('cluster_id', postgresql.UUID(as_uuid=False), nullable=True),
        sa.Column('payload', sa.JSON(), server_default='{}', nullable=False),
        sa.Column('status', sa.Text(), server_default='queued', nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True)),
        sa.Column('completed_at', sa.DateTime(timezone=True)),
        sa.Column('logs_uri', sa.Text()),
    )


def downgrade():
    op.drop_table('jobs')
    op.drop_table('nodes')
    op.drop_table('clusters')
    op.drop_table('projects')
    op.drop_table('organizations')































