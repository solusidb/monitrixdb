from sqlalchemy import Column, String, Text, Integer, ForeignKey, JSON, DateTime, Float, UniqueConstraint, Boolean, Enum as SQLEnum
from sqlalchemy.sql import func
from sqlalchemy.orm import backref, relationship
import uuid
import enum

from .database import Base

# Use String for SQLite compatibility instead of PostgreSQL UUID type
try:
    from sqlalchemy.dialects.postgresql import UUID
    UUIDType = UUID(as_uuid=False)
except ImportError:
    UUIDType = String(36)

def gen_uuid():
    return str(uuid.uuid4())


class Organization(Base):
    """Company / tenant that uses MonitrixDB (not cloud infra credentials)."""
    __tablename__ = "organizations"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    name = Column(Text, nullable=False)
    legal_name = Column(Text, nullable=True)
    website = Column(Text, nullable=True)
    primary_domain = Column(Text, nullable=True)
    industry = Column(Text, nullable=True)
    country = Column(Text, nullable=True)
    timezone = Column(Text, nullable=True)
    support_email = Column(Text, nullable=True)
    contact_name = Column(Text, nullable=True)
    contact_email = Column(Text, nullable=True)
    contact_phone = Column(Text, nullable=True)
    address = Column(Text, nullable=True)
    logo_url = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    # JSON list of technology family ids (postgresql, mysql, …). NULL = unrestricted.
    allowed_technologies = Column(JSON, nullable=True)
    # Signed license from Tenant Admin (DS1.…); product-feature source of truth when synced
    license_key = Column(Text, nullable=True)
    # JSON list of feature ids (ai, backup, …). NULL = all features allowed.
    license_features = Column(JSON, nullable=True)
    # AI token quota (synced from Tenant Admin)
    token_limit = Column(Integer, nullable=True)
    tokens_used = Column(Integer, nullable=False, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    projects = relationship("Project", back_populates="organization")


class Project(Base):
    __tablename__ = "projects"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    organization_id = Column(UUIDType, ForeignKey("organizations.id"), nullable=False)
    name = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    organization = relationship("Organization", back_populates="projects")
    clusters = relationship("Cluster", back_populates="project")


class Cluster(Base):
    __tablename__ = "clusters"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    project_id = Column(UUIDType, ForeignKey("projects.id"), nullable=False)
    profile_id = Column(UUIDType, ForeignKey("infrastructure_profiles.id"), nullable=True)
    name = Column(Text, nullable=False)
    engine = Column(Text, nullable=False)
    version = Column(Text, nullable=False)
    topology = Column(Text, nullable=False)
    environment = Column(Text, nullable=False)
    region = Column(Text, nullable=False)
    endpoints = Column(JSON, nullable=False, server_default='{}')
    labels = Column(JSON, nullable=False, server_default='{}')
    status = Column(Text, nullable=False, server_default='provisioning')
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    project = relationship("Project", back_populates="clusters")
    nodes = relationship("Node", back_populates="cluster")
    backup_plans = relationship("BackupPlan", back_populates="cluster")


class Node(Base):
    __tablename__ = "nodes"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    hostname = Column(Text)
    ip = Column(Text)
    zone = Column(Text)
    role = Column(Text)
    machine_type = Column(Text)
    storage_gb = Column(Integer)
    state = Column(Text, server_default='provisioning')
    labels = Column(JSON, nullable=False, server_default='{}')
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    cluster = relationship("Cluster", back_populates="nodes")


class Job(Base):
    __tablename__ = "jobs"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    type = Column(Text, nullable=False)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=True)
    payload = Column(JSON, nullable=False, server_default='{}')
    status = Column(Text, nullable=False, server_default='queued')
    started_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    logs_uri = Column(Text)
    error_message = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class BackupPlan(Base):
    __tablename__ = "backup_plans"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    schedule = Column(Text, nullable=False)
    retention = Column(Text, nullable=False)
    encryption_policy = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    enabled = Column(Boolean, nullable=False, server_default='1')
    next_run_at = Column(DateTime(timezone=True))
    last_run_at = Column(DateTime(timezone=True))
    last_success_at = Column(DateTime(timezone=True))
    last_status = Column(Text)
    last_error = Column(Text)

    cluster = relationship("Cluster", back_populates="backup_plans")
    runs = relationship("BackupRun", back_populates="plan")


class BackupRun(Base):
    __tablename__ = "backup_runs"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    plan_id = Column(UUIDType, ForeignKey("backup_plans.id"), nullable=True)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True))
    status = Column(Text, nullable=False, server_default='running')
    artifact_uri = Column(Text)
    checksum = Column(Text)
    size_bytes = Column(Integer)
    meta_data = Column("metadata", JSON, nullable=False, server_default='{}')

    plan = relationship("BackupPlan", back_populates="runs")


class RestoreRun(Base):
    __tablename__ = "restore_runs"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    source_run_id = Column(UUIDType, ForeignKey("backup_runs.id"), nullable=True)
    target_timestamp = Column(DateTime(timezone=True))
    status = Column(Text, nullable=False, server_default='running')
    sandbox_endpoint = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ClusterReport(Base):
    """Persisted cluster reports (operational / performance / backup / clickhouse)."""
    __tablename__ = "cluster_reports"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False, index=True)
    report_type = Column(Text, nullable=False)
    name = Column(Text, nullable=False)
    status = Column(Text, nullable=False, server_default='completed')
    start_date = Column(DateTime(timezone=True))
    end_date = Column(DateTime(timezone=True))
    content = Column(JSON, nullable=False, server_default='{}')
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    cluster = relationship(
        "Cluster",
        backref=backref("reports", cascade="all, delete-orphan", passive_deletes=True),
    )


class InfrastructureProfile(Base):
    __tablename__ = "infrastructure_profiles"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    project_id = Column(UUIDType, ForeignKey("projects.id"), nullable=False)
    name = Column(Text, nullable=False)
    provider_type = Column(Text, nullable=False)  # gcp|aws|azure|onprem|k8s
    is_default = Column(Integer, nullable=False, server_default='0')  # 0/1
    status = Column(Text, nullable=False, server_default='draft')  # draft|valid|invalid
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ProfileConfig(Base):
    __tablename__ = "profile_configs"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    profile_id = Column(UUIDType, ForeignKey("infrastructure_profiles.id"), nullable=False)
    key = Column(Text, nullable=False)
    value = Column(Text, nullable=False)


class CredentialRef(Base):
    __tablename__ = "credential_refs"
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    profile_id = Column(UUIDType, ForeignKey("infrastructure_profiles.id"), nullable=False)
    vault_path = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class QueryPerformanceBaseline(Base):
    __tablename__ = "query_performance_baselines"
    __table_args__ = (
        UniqueConstraint("cluster_id", "queryid", name="uq_query_performance_baseline"),
    )

    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    queryid = Column(String(64), nullable=False)
    query = Column(Text, nullable=True)
    sample_count = Column(Integer, nullable=False, server_default="0")
    mean_exec_time_ms = Column(Float, nullable=False, server_default="0")
    m2_exec_time = Column(Float, nullable=False, server_default="0")
    last_calls = Column(Float, nullable=False, server_default="0")
    last_total_exec_time_ms = Column(Float, nullable=False, server_default="0")
    last_captured_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class QueryAnalyticsSample(Base):
    """Periodic pg_stat_statements snapshots for PMM-style Query Analytics history."""
    __tablename__ = "query_analytics_samples"

    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id", ondelete="CASCADE"), nullable=False, index=True)
    captured_at = Column(DateTime(timezone=True), nullable=False, index=True)
    queryid = Column(String(64), nullable=False, index=True)
    query_text = Column(Text, nullable=True)
    database = Column(String(255), nullable=True)
    username = Column(String(255), nullable=True)
    # Absolute counters from pg_stat_statements at capture time
    calls = Column(Float, nullable=False, server_default="0")
    total_exec_time_ms = Column(Float, nullable=False, server_default="0")
    mean_exec_time_ms = Column(Float, nullable=False, server_default="0")
    rows = Column(Float, nullable=False, server_default="0")
    shared_blks_hit = Column(Float, nullable=False, server_default="0")
    shared_blks_read = Column(Float, nullable=False, server_default="0")
    temp_blks_read = Column(Float, nullable=False, server_default="0")
    temp_blks_written = Column(Float, nullable=False, server_default="0")
    wal_bytes = Column(Float, nullable=False, server_default="0")
    # Deltas vs previous sample (NULL on first sample or after stats reset)
    delta_calls = Column(Float, nullable=True)
    delta_total_exec_time_ms = Column(Float, nullable=True)
    delta_rows = Column(Float, nullable=True)
    delta_shared_blks_hit = Column(Float, nullable=True)
    delta_shared_blks_read = Column(Float, nullable=True)
    delta_temp_blks_written = Column(Float, nullable=True)
    delta_wal_bytes = Column(Float, nullable=True)
    interval_seconds = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ============================================================================
# SSL/TLS Certificate Management
# ============================================================================
class SSLCertificate(Base):
    """SSL/TLS certificates for cluster encryption."""
    __tablename__ = "ssl_certificates"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    cert_type = Column(Text, nullable=False)  # ca, server, client
    common_name = Column(Text, nullable=False)
    subject = Column(Text)
    issuer = Column(Text)
    serial_number = Column(Text)
    not_before = Column(DateTime(timezone=True))
    not_after = Column(DateTime(timezone=True))
    fingerprint_sha256 = Column(Text)
    certificate_pem = Column(Text)  # Stored encrypted or in Vault
    private_key_vault_path = Column(Text)  # Reference to Vault
    status = Column(Text, nullable=False, server_default='active')  # active, expired, revoked
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SSLConfiguration(Base):
    """SSL configuration for a cluster."""
    __tablename__ = "ssl_configurations"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False, unique=True)
    ssl_enabled = Column(Boolean, nullable=False, server_default='0')
    ssl_mode = Column(Text, nullable=False, server_default='prefer')  # disable, allow, prefer, require, verify-ca, verify-full
    require_client_cert = Column(Boolean, nullable=False, server_default='0')
    ca_cert_id = Column(UUIDType, ForeignKey("ssl_certificates.id"), nullable=True)
    server_cert_id = Column(UUIDType, ForeignKey("ssl_certificates.id"), nullable=True)
    min_tls_version = Column(Text, server_default='TLSv1.2')  # TLSv1.2, TLSv1.3
    cipher_suites = Column(Text)  # Comma-separated list
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ============================================================================
# Alert & Webhook Integration
# ============================================================================
class AlertRule(Base):
    """Alert rules for monitoring thresholds."""
    __tablename__ = "alert_rules"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=True)  # NULL = global rule
    name = Column(Text, nullable=False)
    description = Column(Text)
    metric = Column(Text, nullable=False)  # cpu_usage, memory_usage, disk_usage, replication_lag, etc.
    condition = Column(Text, nullable=False)  # gt, lt, eq, gte, lte
    threshold = Column(Float, nullable=False)
    duration_seconds = Column(Integer, nullable=False, server_default='60')  # How long condition must be true
    severity = Column(Text, nullable=False, server_default='warning')  # info, warning, critical
    enabled = Column(Boolean, nullable=False, server_default='1')
    labels = Column(JSON, nullable=False, server_default='{}')
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AlertInstance(Base):
    """Active or historical alert instances."""
    __tablename__ = "alert_instances"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    rule_id = Column(UUIDType, ForeignKey("alert_rules.id"), nullable=False)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=True)
    node_id = Column(UUIDType, ForeignKey("nodes.id"), nullable=True)
    status = Column(Text, nullable=False, server_default='firing')  # firing, resolved
    current_value = Column(Float)
    message = Column(Text)
    fired_at = Column(DateTime(timezone=True), server_default=func.now())
    resolved_at = Column(DateTime(timezone=True))
    acknowledged_at = Column(DateTime(timezone=True))
    acknowledged_by = Column(Text)
    notification_sent = Column(Boolean, server_default='0')
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class WebhookEndpoint(Base):
    """Webhook endpoints for notifications."""
    __tablename__ = "webhook_endpoints"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    project_id = Column(UUIDType, ForeignKey("projects.id"), nullable=True)  # NULL = global
    name = Column(Text, nullable=False)
    endpoint_type = Column(Text, nullable=False)  # slack, teams, pagerduty, email, generic
    url = Column(Text, nullable=False)
    headers = Column(JSON, server_default='{}')  # Custom headers (encrypted)
    auth_type = Column(Text)  # none, bearer, basic, api_key
    auth_secret_vault_path = Column(Text)  # Reference to Vault for secrets
    enabled = Column(Boolean, nullable=False, server_default='1')
    events = Column(JSON, nullable=False, server_default='["alert"]')  # alert, backup, failover, etc.
    retry_count = Column(Integer, server_default='3')
    timeout_seconds = Column(Integer, server_default='30')
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ClusterSLOConfig(Base):
    """Per-cluster SLO configuration (targets only; status is computed at runtime)."""
    __tablename__ = "cluster_slo_configs"

    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False, unique=True)
    # objectives is a JSON dict, e.g.:
    # {
    #   "latency_p99_ms": 200.0,
    #   "error_rate_pct": 1.0,
    #   "replication_lag_s": 5.0
    # }
    objectives = Column(JSON, nullable=False, server_default="{}")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class WebhookDelivery(Base):
    """Webhook delivery history."""
    __tablename__ = "webhook_deliveries"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    webhook_id = Column(UUIDType, ForeignKey("webhook_endpoints.id"), nullable=False)
    event_type = Column(Text, nullable=False)
    payload = Column(JSON, nullable=False)
    status = Column(Text, nullable=False)  # pending, success, failed
    response_code = Column(Integer)
    response_body = Column(Text)
    error_message = Column(Text)
    attempts = Column(Integer, server_default='0')
    delivered_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ============================================================================
# Backup Verification
# ============================================================================
class BackupVerification(Base):
    """Backup verification results."""
    __tablename__ = "backup_verifications"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    backup_run_id = Column(UUIDType, ForeignKey("backup_runs.id"), nullable=False)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    verification_type = Column(Text, nullable=False)  # integrity, restore_test, pitr_test
    status = Column(Text, nullable=False, server_default='pending')  # pending, running, success, failed
    started_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    sandbox_endpoint = Column(Text)  # Temporary restore endpoint if applicable
    checks_passed = Column(Integer, server_default='0')
    checks_failed = Column(Integer, server_default='0')
    checks_total = Column(Integer, server_default='0')
    results = Column(JSON, server_default='{}')  # Detailed verification results
    error_message = Column(Text)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ============================================================================
# Point-in-Time Recovery (PITR)
# ============================================================================
class PITRConfiguration(Base):
    """PITR/WAL archiving configuration for a cluster."""
    __tablename__ = "pitr_configurations"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False, unique=True)
    enabled = Column(Boolean, nullable=False, server_default='0')
    archive_mode = Column(Text, server_default='on')  # on, off, always
    archive_command = Column(Text)  # Custom archive command
    archive_timeout = Column(Integer, server_default='60')  # seconds
    wal_keep_size = Column(Text, server_default='1GB')
    max_wal_senders = Column(Integer, server_default='10')
    storage_type = Column(Text, server_default='local')  # local, s3, gcs, azure
    storage_path = Column(Text)  # Path or bucket URL
    storage_credentials_vault_path = Column(Text)
    retention_days = Column(Integer, server_default='7')
    earliest_recoverable_time = Column(DateTime(timezone=True))
    latest_recoverable_time = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class PITRRestorePoint(Base):
    """Available restore points for PITR."""
    __tablename__ = "pitr_restore_points"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=False)
    restore_type = Column(Text, nullable=False)  # backup, wal, named
    name = Column(Text)  # Named restore point
    backup_run_id = Column(UUIDType, ForeignKey("backup_runs.id"), nullable=True)
    wal_segment = Column(Text)  # WAL segment name
    timeline_id = Column(Integer)
    lsn = Column(Text)  # Log Sequence Number
    restore_timestamp = Column(DateTime(timezone=True))
    size_bytes = Column(Integer)
    is_consistent = Column(Boolean, server_default='1')
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ============================================================================
# Resource Usage Metrics & Alerts
# ============================================================================
class ResourceThreshold(Base):
    """Resource usage thresholds for alerting."""
    __tablename__ = "resource_thresholds"
    
    id = Column(UUIDType, primary_key=True, default=gen_uuid)
    cluster_id = Column(UUIDType, ForeignKey("clusters.id"), nullable=True)  # NULL = default
    resource_type = Column(Text, nullable=False)  # cpu, memory, disk, connections, replication_lag
    warning_threshold = Column(Float, nullable=False)
    critical_threshold = Column(Float, nullable=False)
    enabled = Column(Boolean, nullable=False, server_default='1')
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# ============================================================================
# Audit Logging
# ============================================================================
class AuditLog(Base):
    """Audit log entries for tracking user actions and system events."""
    __tablename__ = "audit_logs"
    
    id = Column(String(36), primary_key=True, default=gen_uuid)
    action = Column(Text, nullable=False)  # e.g., "login", "create_cluster", "delete_key"
    user_id = Column(Text, nullable=True)  # User identifier
    user_email = Column(Text, nullable=True)  # User email
    username = Column(Text, nullable=True)  # Username
    ip_address = Column(Text, nullable=True)  # Client IP address
    user_agent = Column(Text, nullable=True)  # User agent string
    method = Column(Text, nullable=True)  # HTTP method (GET, POST, etc.)
    path = Column(Text, nullable=True)  # Request path
    status = Column(Text, nullable=False, server_default='success')  # success, failure, error
    details = Column(JSON, nullable=False, server_default='{}')  # Additional details
    error_message = Column(Text, nullable=True)  # Error message if status is failure/error
    timestamp = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


# ============================================================================
# Analysis Rules for Rule-Based Expert System
# ============================================================================

class RuleSeverity(str, enum.Enum):
    """Severity levels for rules"""
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class RuleCategory(str, enum.Enum):
    """Categories for rules"""
    PERFORMANCE = "performance"
    CONNECTIONS = "connections"
    MEMORY = "memory"
    STORAGE = "storage"
    REPLICATION = "replication"
    MAINTENANCE = "maintenance"
    SECURITY = "security"


class ConditionOperator(str, enum.Enum):
    """Operators for rule conditions"""
    GT = ">"           # Greater than
    GTE = ">="         # Greater than or equal
    LT = "<"           # Less than
    LTE = "<="         # Less than or equal
    EQ = "=="          # Equal
    NEQ = "!="         # Not equal
    BETWEEN = "between"  # Between two values
    TREND_UP = "trend_up"  # Trending upward
    TREND_DOWN = "trend_down"  # Trending downward


class AnalysisRule(Base):
    """
    Stores analysis rules for the expert system.
    Rules are evaluated against Prometheus metrics.
    """
    __tablename__ = "analysis_rules"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    
    # Rule identification
    name = Column(String(255), nullable=False, unique=True)
    description = Column(Text, nullable=True)
    category = Column(SQLEnum(RuleCategory), nullable=False, default=RuleCategory.PERFORMANCE)
    severity = Column(SQLEnum(RuleSeverity), nullable=False, default=RuleSeverity.WARNING)
    
    # Database engine (postgresql, mysql, redis, or "all")
    engine = Column(String(50), nullable=False, default="postgresql")
    
    # Metric configuration
    metric_name = Column(String(255), nullable=False)  # Prometheus metric name
    metric_query = Column(Text, nullable=True)  # Custom PromQL query (optional)
    
    # Condition
    condition_operator = Column(SQLEnum(ConditionOperator), nullable=False, default=ConditionOperator.GT)
    threshold_value = Column(Float, nullable=False)
    threshold_value_max = Column(Float, nullable=True)  # For BETWEEN operator
    
    # Time window for analysis
    time_window = Column(String(20), default="5m")  # e.g., "5m", "1h", "24h"
    aggregation = Column(String(20), default="avg")  # avg, max, min, p95, p99, rate
    
    # Recommendation template (supports variables like {current_value}, {threshold}, {recommended})
    recommendation_template = Column(Text, nullable=False)
    
    # Formula for calculating recommended value (optional)
    # e.g., "{current_value} * 1.5" or "min({current_value} + 100, 500)"
    recommended_formula = Column(Text, nullable=True)
    
    # Action items template (JSON array of action strings)
    action_items = Column(JSON, nullable=True)
    
    # dbOne UI steps template (JSON array of step strings)
    dbone_steps = Column(JSON, nullable=True)
    
    # Rule metadata
    enabled = Column(Boolean, default=True)
    priority = Column(Integer, default=100)  # Lower = higher priority
    
    # Timestamps
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())
    created_by = Column(String(255), nullable=True)
    
    # Relationships
    overrides = relationship("RuleOverride", back_populates="rule", cascade="all, delete-orphan")
    
    def __repr__(self):
        return f"<AnalysisRule(name='{self.name}', metric='{self.metric_name}', severity='{self.severity}')>"


class RuleOverride(Base):
    """
    Cluster-specific threshold overrides for rules.
    Allows different thresholds per cluster/environment.
    """
    __tablename__ = "rule_overrides"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    
    rule_id = Column(String(36), ForeignKey("analysis_rules.id", ondelete="CASCADE"), nullable=False)
    cluster_id = Column(String(36), nullable=False)  # Reference to clusters.id (no FK constraint for flexibility)
    
    # Override values
    threshold_value = Column(Float, nullable=True)
    threshold_value_max = Column(Float, nullable=True)
    severity = Column(SQLEnum(RuleSeverity), nullable=True)
    enabled = Column(Boolean, nullable=True)
    
    # Custom recommendation (overrides template)
    custom_recommendation = Column(Text, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())
    
    # Relationships
    rule = relationship("AnalysisRule", back_populates="overrides")
    
    def __repr__(self):
        return f"<RuleOverride(rule_id='{self.rule_id}', cluster_id='{self.cluster_id}')>"


class AppSetting(Base):
    """Platform key/value settings (e.g. multi_tenant_enabled)."""
    __tablename__ = "app_settings"

    key = Column(String(128), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AppUser(Base):
    """Dashboard operator account (not database engine users)."""
    __tablename__ = "app_users"

    id = Column(String(36), primary_key=True, default=gen_uuid)
    username = Column(String(128), nullable=False, unique=True, index=True)
    email = Column(String(255), nullable=True, unique=True, index=True)
    password_hash = Column(Text, nullable=True)  # null = Google-only / no local password
    auth_source = Column(String(32), nullable=False, server_default="password")  # password|google|both
    # full = all menus + mutate; view = all menus read-only; menu = selected menus (mutate unless view-like)
    access_mode = Column(String(16), nullable=False, server_default="full")
    allowed_menus = Column(JSON, nullable=False, server_default="[]")  # used when access_mode == menu
    # Role preset key: admin|viewer|operator|dba|custom (see rbac_catalog.ROLE_TEMPLATES)
    role_key = Column(String(64), nullable=False, server_default="custom")
    # Function-level capabilities (JSON list of keys); empty = no gated writes beyond menu scope
    capabilities = Column(JSON, nullable=False, server_default="[]")
    is_active = Column(Boolean, nullable=False, server_default="1")
    is_builtin = Column(Boolean, nullable=False, server_default="0")  # seed local admin
    display_name = Column(String(255), nullable=True)
    # Multi-tenant: nullable when MT off or platform admin; tenant users belong to one org
    organization_id = Column(UUIDType, ForeignKey("organizations.id"), nullable=True, index=True)
    is_platform_admin = Column(Boolean, nullable=False, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AnalysisHistory(Base):
    """
    Stores analysis results for audit trail and trending.
    """
    __tablename__ = "analysis_history"
    
    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    
    cluster_id = Column(String(36), nullable=False)  # Reference to clusters.id (no FK constraint for flexibility)
    
    # Analysis metadata
    analysis_type = Column(String(50), nullable=False)  # "rule_based", "hybrid", "llm_only"
    topic = Column(String(50), nullable=True)  # "performance", "connections", etc.
    
    # Analysis results
    triggered_rules = Column(JSON, nullable=True)  # List of triggered rule IDs with details
    metrics_snapshot = Column(JSON, nullable=True)  # Snapshot of metrics at analysis time
    recommendations = Column(JSON, nullable=True)  # Generated recommendations
    health_score = Column(Float, nullable=True)
    
    # LLM usage (if hybrid mode)
    llm_used = Column(Boolean, default=False)
    llm_tokens_used = Column(Integer, nullable=True)
    llm_cost = Column(Float, nullable=True)
    
    # Summary
    summary = Column(Text, nullable=True)
    
    # Timestamps
    analyzed_at = Column(DateTime, default=func.now())
    analysis_duration_ms = Column(Integer, nullable=True)
    
    def __repr__(self):
        return f"<AnalysisHistory(cluster_id='{self.cluster_id}', analyzed_at='{self.analyzed_at}')>"