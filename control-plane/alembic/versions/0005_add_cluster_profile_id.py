from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '0005_add_cluster_profile_id'
down_revision = '0004_profiles'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add profile_id column to clusters table
    op.add_column(
        'clusters',
        sa.Column('profile_id', postgresql.UUID(as_uuid=False), nullable=True)
    )
    # Add foreign key constraint
    op.create_foreign_key(
        'fk_clusters_profile_id',
        'clusters',
        'infrastructure_profiles',
        ['profile_id'],
        ['id']
    )


def downgrade() -> None:
    op.drop_constraint('fk_clusters_profile_id', 'clusters')
    op.drop_column('clusters', 'profile_id')































