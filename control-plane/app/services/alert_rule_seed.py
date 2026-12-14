"""Write default alert rules into alert_rules for each cluster."""

from typing import List, Tuple

from sqlalchemy.orm import Session

from ..models import AlertRule, Cluster

# name, metric, condition, threshold, severity, duration_seconds
RuleSpec = Tuple[str, str, str, float, str, int]

# Severities/thresholds aligned with monitoring/prometheus/alerts.yml
HOST_RULES: List[RuleSpec] = [
    ("High CPU", "cpu_usage", "gt", 80.0, "info", 900),          # PostgresHighCPU: info, 80%, 15m
    ("Critical CPU", "cpu_usage", "gt", 90.0, "critical", 180),  # CriticalCPU: critical, 90%, 3m
    ("High memory", "memory_usage", "gt", 90.0, "warning", 300), # HighMemoryUsage: warning, 90%, 5m
    ("Critical memory", "memory_usage", "gt", 95.0, "critical", 180),
    ("High disk", "disk_usage", "gt", 90.0, "warning", 300),     # DiskSpaceLow / PostgresHighDiskUsage
]

POSTGRES_RULES: List[RuleSpec] = [
    ("PostgreSQL connection pressure", "connections", "gt", 80.0, "warning", 300),
    ("PostgreSQL connections critical", "connections", "gt", 200.0, "critical", 180),
    ("PostgreSQL replication lag", "replication_lag", "gt", 10.0, "warning", 300),
    ("PostgreSQL replication lag critical", "replication_lag", "gt", 60.0, "critical", 300),
    ("PostgreSQL cache hit ratio", "cache_hit_ratio", "lt", 95.0, "info", 900),  # PostgresCacheHitRatioLow
    ("PostgreSQL deadlocks", "deadlocks", "gt", 0.0, "warning", 60),
]

# Measured from CloudWatch on Aurora and RDS. Host disk percent is not the Aurora volume.
CLOUD_DATABASE_RULES: List[RuleSpec] = [
    ("Low freeable memory", "freeable_memory_mb", "lt", 512.0, "warning", 300),
    ("Critical freeable memory", "freeable_memory_mb", "lt", 256.0, "critical", 180),
    ("High read latency", "read_latency_ms", "gt", 100.0, "warning", 300),
    ("High write latency", "write_latency_ms", "gt", 100.0, "warning", 300),
    ("High commit latency", "commit_latency_ms", "gt", 100.0, "warning", 300),
    ("High disk queue", "disk_queue_depth", "gt", 10.0, "warning", 300),
    ("Low local storage", "free_local_storage_gb", "lt", 5.0, "warning", 300),
    ("Swap in use", "swap_mb", "gt", 1024.0, "warning", 300),
    ("Transaction ID age", "transaction_id_age", "gt", 1000000000.0, "warning", 900),
    ("Transaction ID wraparound", "transaction_id_age", "gt", 1500000000.0, "critical", 300),
]

MYSQL_RULES: List[RuleSpec] = [
    # Instance / Galera availability (covers stop_node — NodeDown only watches node_exporter)
    ("MySQL instance down", "mysql_up", "lt", 1.0, "critical", 60),
    ("Galera node not ready", "mysql_galera_wsrep_ready", "lt", 1.0, "critical", 60),
    ("Galera node not synced", "mysql_galera_local_state", "ne", 4.0, "warning", 120),
    ("Galera cluster size low", "mysql_galera_cluster_size", "lt", 3.0, "warning", 120),
    ("MySQL connection pressure", "mysql_connections", "gt", 80.0, "warning", 300),
    ("MySQL connections critical", "mysql_connections", "gt", 90.0, "critical", 180),
    ("MySQL replication lag", "mysql_replication_lag", "gt", 10.0, "warning", 300),
    ("MySQL replication lag critical", "mysql_replication_lag", "gt", 60.0, "critical", 180),
    ("MySQL slow queries", "mysql_slow_queries", "gt", 1.0, "warning", 300),
    ("MySQL buffer pool hit", "mysql_buffer_pool_hit", "lt", 95.0, "info", 900),
    ("MySQL deadlocks", "mysql_deadlocks", "gt", 0.0, "warning", 60),
    ("MySQL aborted connections", "mysql_aborted_connects", "gt", 1.0, "warning", 300),
]

MONGODB_RULES: List[RuleSpec] = [
    ("MongoDB connection saturation", "mongodb_connections", "gt", 70.0, "warning", 300),
    ("MongoDB connections critical", "mongodb_connections", "gt", 90.0, "critical", 180),
    ("MongoDB WiredTiger cache pressure", "mongodb_wiredtiger_cache", "gt", 85.0, "warning", 300),
    ("MongoDB WiredTiger cache critical", "mongodb_wiredtiger_cache", "gt", 95.0, "critical", 180),
    ("MongoDB replication lag", "mongodb_replication_lag", "gt", 10.0, "warning", 300),
    ("MongoDB replication lag critical", "mongodb_replication_lag", "gt", 60.0, "critical", 180),
    ("MongoDB queued operations", "mongodb_queued_ops", "gt", 10.0, "warning", 300),
]

CLICKHOUSE_RULES: List[RuleSpec] = [
    ("ClickHouse TCP connections", "clickhouse_connections", "gt", 500.0, "warning", 300),
    ("ClickHouse replica delay", "clickhouse_replication_lag", "gt", 30.0, "warning", 300),
]

REDIS_RULES: List[RuleSpec] = [
    ("Redis memory pressure", "redis_memory", "gt", 80.0, "warning", 300),
    ("Redis memory critical", "redis_memory", "gt", 95.0, "critical", 180),
    ("Redis clients", "redis_clients", "gt", 80.0, "warning", 300),
    ("Redis clients critical", "redis_clients", "gt", 95.0, "critical", 180),
    ("Redis evicted keys", "redis_evicted_keys", "gt", 10.0, "warning", 300),
    ("Redis rejected connections", "redis_rejected_connections", "gt", 0.0, "warning", 60),
    ("Redis memory fragmentation", "redis_fragmentation", "gt", 1.5, "warning", 300),
    ("Redis keyspace hit ratio", "redis_hit_ratio", "lt", 80.0, "info", 900),
    ("Redis replica lag", "redis_replica_lag", "gt", 10.0, "warning", 300),
    ("Redis replica lag critical", "redis_replica_lag", "gt", 60.0, "critical", 180),
]


def rules_for_engine(engine: str) -> List[RuleSpec]:
    name = (engine or "").lower()
    extra: List[RuleSpec] = []
    if "mongo" in name:
        extra = MONGODB_RULES
    elif name == "clickhouse":
        extra = CLICKHOUSE_RULES
    elif name in ("mysql", "mariadb", "percona") or name.startswith("mysql"):
        extra = MYSQL_RULES
    elif "redis" in name or "valkey" in name:
        extra = REDIS_RULES
    elif name.startswith("postgres") or name in ("timescaledb", "pgedge"):
        extra = POSTGRES_RULES
    return HOST_RULES + extra


def rules_for_cluster(cluster) -> List[RuleSpec]:
    specs = rules_for_engine(getattr(cluster, "engine", "") or "")
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    engine = (getattr(cluster, "engine", "") or "").lower()
    if labels.get("cluster_type") == "cloud_managed" and engine.startswith("postgres"):
        return specs + CLOUD_DATABASE_RULES
    return specs


def ensure_default_alert_rules(db: Session) -> int:
    """Insert missing default rules; realign severity/thresholds for source=default rules."""
    created = 0
    updated = 0
    clusters = db.query(Cluster).all()
    for cluster in clusters:
        existing_by_name = {
            row.name: row
            for row in db.query(AlertRule).filter(AlertRule.cluster_id == cluster.id).all()
        }
        for spec in rules_for_cluster(cluster):
            name, metric, condition, threshold, severity, duration = spec
            row = existing_by_name.get(name)
            if row is None:
                db.add(AlertRule(
                    cluster_id=cluster.id,
                    name=name,
                    description=f"Default {name} rule",
                    metric=metric,
                    condition=condition,
                    threshold=threshold,
                    duration_seconds=duration,
                    severity=severity,
                    enabled=True,
                    labels={"source": "default", "engine": (cluster.engine or "").lower()},
                ))
                created += 1
                continue
            labels = row.labels if isinstance(row.labels, dict) else {}
            if labels.get("source") != "default":
                continue
            dirty = False
            if row.metric != metric:
                row.metric = metric
                dirty = True
            if row.condition != condition:
                row.condition = condition
                dirty = True
            if float(row.threshold or 0) != float(threshold):
                row.threshold = threshold
                dirty = True
            if int(row.duration_seconds or 0) != int(duration):
                row.duration_seconds = duration
                dirty = True
            if row.severity != severity:
                row.severity = severity
                dirty = True
            if dirty:
                updated += 1
    if created or updated:
        db.commit()
    return created + updated
