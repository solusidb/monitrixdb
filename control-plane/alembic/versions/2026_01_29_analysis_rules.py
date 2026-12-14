"""Add analysis rules tables for rule-based expert system

Revision ID: 2026012901
Revises: 0014_query_analytics_samples
Create Date: 2026-01-29

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import sqlite

# revision identifiers, used by Alembic.
revision = '2026012901'
# Must run after clusters exist (0001_initial → … → 0014).
down_revision = '0014_query_analytics_samples'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create analysis_rules table
    op.create_table(
        'analysis_rules',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False, unique=True),
        sa.Column('description', sa.Text, nullable=True),
        sa.Column('category', sa.String(50), nullable=False, default='performance'),
        sa.Column('severity', sa.String(20), nullable=False, default='warning'),
        sa.Column('engine', sa.String(50), nullable=False, default='postgresql'),
        sa.Column('metric_name', sa.String(255), nullable=False),
        sa.Column('metric_query', sa.Text, nullable=True),
        sa.Column('condition_operator', sa.String(20), nullable=False, default='>'),
        sa.Column('threshold_value', sa.Float, nullable=False),
        sa.Column('threshold_value_max', sa.Float, nullable=True),
        sa.Column('time_window', sa.String(20), default='5m'),
        sa.Column('aggregation', sa.String(20), default='avg'),
        sa.Column('recommendation_template', sa.Text, nullable=False),
        sa.Column('recommended_formula', sa.Text, nullable=True),
        sa.Column('action_items', sa.JSON, nullable=True),
        sa.Column('dbone_steps', sa.JSON, nullable=True),
        sa.Column('enabled', sa.Boolean, default=True),
        sa.Column('priority', sa.Integer, default=100),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
        sa.Column('created_by', sa.String(255), nullable=True),
    )
    
    # Create rule_overrides table
    op.create_table(
        'rule_overrides',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('rule_id', sa.String(36), sa.ForeignKey('analysis_rules.id', ondelete='CASCADE'), nullable=False),
        sa.Column('cluster_id', sa.String(36), sa.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False),
        sa.Column('threshold_value', sa.Float, nullable=True),
        sa.Column('threshold_value_max', sa.Float, nullable=True),
        sa.Column('severity', sa.String(20), nullable=True),
        sa.Column('enabled', sa.Boolean, nullable=True),
        sa.Column('custom_recommendation', sa.Text, nullable=True),
        sa.Column('created_at', sa.DateTime, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime, server_default=sa.func.now(), onupdate=sa.func.now()),
    )
    
    # Create analysis_history table
    op.create_table(
        'analysis_history',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('cluster_id', sa.String(36), sa.ForeignKey('clusters.id', ondelete='CASCADE'), nullable=False),
        sa.Column('analysis_type', sa.String(50), nullable=False),
        sa.Column('topic', sa.String(50), nullable=True),
        sa.Column('triggered_rules', sa.JSON, nullable=True),
        sa.Column('metrics_snapshot', sa.JSON, nullable=True),
        sa.Column('recommendations', sa.JSON, nullable=True),
        sa.Column('health_score', sa.Float, nullable=True),
        sa.Column('llm_used', sa.Boolean, default=False),
        sa.Column('llm_tokens_used', sa.Integer, nullable=True),
        sa.Column('llm_cost', sa.Float, nullable=True),
        sa.Column('summary', sa.Text, nullable=True),
        sa.Column('analyzed_at', sa.DateTime, server_default=sa.func.now()),
        sa.Column('analysis_duration_ms', sa.Integer, nullable=True),
    )
    
    # Create indexes
    op.create_index('ix_analysis_rules_engine', 'analysis_rules', ['engine'])
    op.create_index('ix_analysis_rules_category', 'analysis_rules', ['category'])
    op.create_index('ix_analysis_rules_enabled', 'analysis_rules', ['enabled'])
    op.create_index('ix_rule_overrides_rule_id', 'rule_overrides', ['rule_id'])
    op.create_index('ix_rule_overrides_cluster_id', 'rule_overrides', ['cluster_id'])
    op.create_index('ix_analysis_history_cluster_id', 'analysis_history', ['cluster_id'])
    op.create_index('ix_analysis_history_analyzed_at', 'analysis_history', ['analyzed_at'])


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_analysis_history_analyzed_at')
    op.drop_index('ix_analysis_history_cluster_id')
    op.drop_index('ix_rule_overrides_cluster_id')
    op.drop_index('ix_rule_overrides_rule_id')
    op.drop_index('ix_analysis_rules_enabled')
    op.drop_index('ix_analysis_rules_category')
    op.drop_index('ix_analysis_rules_engine')
    
    # Drop tables
    op.drop_table('analysis_history')
    op.drop_table('rule_overrides')
    op.drop_table('analysis_rules')
