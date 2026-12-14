"""
AI-Powered Anomaly Detection Router
Detects anomalies in database metrics using statistical analysis and AI.
Supports PostgreSQL, MySQL, Redis, and ClickHouse clusters.

Features:
- Real-time anomaly detection from Prometheus metrics
- Historical trend analysis
- AI-powered root cause analysis
- Proactive alerting before issues occur
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any, Tuple
from sqlalchemy.orm import Session
from datetime import datetime, timezone, timedelta
from enum import Enum
import asyncio
import logging
import math
import statistics
import os
import httpx

from ..database import SessionLocal
from ..models import Cluster, Node, Job
from ..services.prometheus_client import PrometheusClient
from sqlalchemy import desc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/anomaly-detection", tags=["anomaly-detection"])


def _promql_instance_regex(s: str) -> str:
    """Escape IP/hostname for Prometheus instance=~ regex. RE2 does not support \\. ; use [.] for literal dot."""
    return (s or "").replace(".", "[.]")


def _instance_matches_node(instance: str, node_ip: str, node_hostname: Optional[str] = None) -> bool:
    """True if Prometheus instance label refers to this node (by IP or hostname)."""
    if not instance:
        return False
    if instance == node_ip or instance.startswith(node_ip + ":"):
        return True
    if ":" in instance and instance.split(":")[0] == node_ip:
        return True
    if node_hostname and (instance == node_hostname or instance.startswith(node_hostname + ":")):
        return True
    if node_hostname and ":" in instance and instance.split(":")[0] == node_hostname:
        return True
    return False


def _db_listen_port(engine: Optional[str]) -> Optional[int]:
    """Default DB listen port for TCP reachability fallback when exporters are absent."""
    e = (engine or "").lower()
    if "postgres" in e or "timescale" in e:
        return 5432
    if "mysql" in e or "mariadb" in e or "percona" in e:
        return 3306
    if "redis" in e or "valkey" in e:
        return 6379
    if "mongo" in e:
        return 27017
    if "clickhouse" in e:
        return 9000
    return None


async def _tcp_port_open(host: str, port: int, timeout: float = 2.0) -> bool:
    """Return True if TCP connect to host:port succeeds within timeout."""
    if not host or not port:
        return False
    try:
        conn = asyncio.open_connection(host, port)
        reader, writer = await asyncio.wait_for(conn, timeout=timeout)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# =============================================================================
# Enums and Models
# =============================================================================

class AnomalyType(str, Enum):
    NODE_DOWN = "node_down"  # Database service is down
    NODE_UNREACHABLE = "node_unreachable"  # Node/exporter is unreachable
    MONITORING_GAP = "monitoring_gap"  # DB reachable but exporters/metrics missing
    REPLICATION_BROKEN = "replication_broken"  # Replica disconnected from primary
    CPU_SPIKE = "cpu_spike"
    MEMORY_LEAK = "memory_leak"
    CONNECTION_SURGE = "connection_surge"
    DISK_PRESSURE = "disk_pressure"
    REPLICATION_LAG = "replication_lag"
    SLOW_QUERIES = "slow_queries"
    LOCK_CONTENTION = "lock_contention"
    CACHE_MISS = "cache_miss"
    IO_BOTTLENECK = "io_bottleneck"
    NETWORK_LATENCY = "network_latency"
    OOM_RISK = "oom_risk"
    DEADLOCK = "deadlock"
    BUFFER_POOL = "buffer_pool"
    QUERY_RATE_SPIKE = "query_rate_spike"


class Severity(str, Enum):
    CRITICAL = "critical"
    WARNING = "warning"
    INFO = "info"


class Anomaly(BaseModel):
    """Detected anomaly"""
    id: str
    type: AnomalyType
    severity: Severity
    metric_name: str
    current_value: float
    threshold: float
    baseline_value: float
    deviation_percent: float
    node: Optional[str] = None
    database: Optional[str] = None
    detected_at: str
    description: str
    impact: str
    trend: str  # "increasing", "decreasing", "stable", "volatile"


class RootCause(BaseModel):
    """Root cause analysis result"""
    cause: str
    confidence: float  # 0-1
    evidence: List[str]
    related_metrics: List[str]


class Recommendation(BaseModel):
    """Recommended action"""
    action: str
    priority: str  # "immediate", "soon", "scheduled"
    command: Optional[str] = None
    impact: str
    risk_level: str  # "safe", "moderate", "careful"


class AnomalyReport(BaseModel):
    """Complete anomaly detection report"""
    cluster_id: str
    cluster_name: str
    engine: str
    analyzed_at: str
    analysis_period_hours: int
    total_anomalies: int
    critical_count: int
    warning_count: int
    anomalies: List[Anomaly]
    root_causes: List[RootCause]
    recommendations: List[Recommendation]
    health_score: float  # 0-100
    ai_summary: str
    metrics_analyzed: int


class MetricStats(BaseModel):
    """Statistical analysis of a metric"""
    metric_name: str
    current: float
    mean: float
    std_dev: float
    min: float
    max: float
    p95: float
    trend: str
    z_score: float
    is_anomaly: bool


# =============================================================================
# Anomaly Detection Algorithms
# =============================================================================

def calculate_z_score(value: float, mean: float, std_dev: float) -> float:
    """Calculate Z-score for anomaly detection"""
    if std_dev == 0:
        return 0
    return (value - mean) / std_dev


def calculate_iqr_bounds(values: List[float]) -> Tuple[float, float]:
    """Calculate IQR-based bounds for outlier detection"""
    if len(values) < 4:
        return min(values) if values else 0, max(values) if values else 100
    
    sorted_values = sorted(values)
    n = len(sorted_values)
    q1 = sorted_values[n // 4]
    q3 = sorted_values[3 * n // 4]
    iqr = q3 - q1
    
    lower_bound = q1 - 1.5 * iqr
    upper_bound = q3 + 1.5 * iqr
    
    return lower_bound, upper_bound


def detect_trend(values: List[float]) -> str:
    """Detect trend in time series data"""
    if len(values) < 3:
        return "stable"
    
    # Simple linear regression
    n = len(values)
    x_mean = (n - 1) / 2
    y_mean = sum(values) / n
    
    numerator = sum((i - x_mean) * (values[i] - y_mean) for i in range(n))
    denominator = sum((i - x_mean) ** 2 for i in range(n))
    
    if denominator == 0:
        return "stable"
    
    slope = numerator / denominator
    
    # Calculate coefficient of variation for volatility
    if y_mean != 0:
        cv = statistics.stdev(values) / abs(y_mean) if len(values) > 1 else 0
        if cv > 0.5:
            return "volatile"
    
    # Determine trend based on slope relative to mean
    if y_mean != 0:
        relative_slope = slope / abs(y_mean)
        if relative_slope > 0.01:
            return "increasing"
        elif relative_slope < -0.01:
            return "decreasing"
    
    return "stable"


def calculate_percentile(values: List[float], percentile: float) -> float:
    """Calculate percentile value"""
    if not values:
        return 0
    sorted_values = sorted(values)
    index = int(len(sorted_values) * percentile / 100)
    return sorted_values[min(index, len(sorted_values) - 1)]


# =============================================================================
# Prometheus Metrics Queries
# =============================================================================

# PostgreSQL metrics
POSTGRES_METRICS = {
    "cpu_usage": 'avg by (instance) (rate(process_cpu_seconds_total{{job=~".*postgres.*"}}[5m])) * 100',
    "memory_usage": '(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100',
    "connections": 'pg_stat_activity_count',
    "connection_utilization": '(pg_stat_activity_count / pg_settings_max_connections) * 100',
    "replication_lag": 'pg_replication_lag',
    "transactions_per_sec": 'rate(pg_stat_database_xact_commit[5m])',
    "cache_hit_ratio": 'pg_stat_database_blks_hit / (pg_stat_database_blks_hit + pg_stat_database_blks_read + 0.001) * 100',
    "deadlocks": 'rate(pg_stat_database_deadlocks[5m])',
    "lock_waiting": 'pg_locks_count{mode="ExclusiveLock"}',
    "disk_usage": '(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100',
    "io_read": 'rate(node_disk_read_bytes_total[5m])',
    "io_write": 'rate(node_disk_written_bytes_total[5m])',
    "temp_files": 'pg_stat_database_temp_bytes',
    "long_running_queries": 'pg_stat_activity_max_tx_duration',
}

# Availability metrics - checked separately for each node
# Note: mysql_up is provided by mysqld_exporter and indicates if MySQL database is accessible
AVAILABILITY_METRICS = {
    "postgresql": {
        "db_up": "pg_up",  # 1 = up, 0 = down
        "exporter_up": "up{job=\"postgres_exporter\"}",
        "node_up": "up{job=\"node_exporter\"}",
    },
    "mysql": {
        "db_up": "mysql_up",  # MySQL database up metric (1 = up, 0 = down, from mysqld_exporter)
        "exporter_up": "up{job=\"mysqld_exporter\"}",
        "node_up": "up{job=\"node_exporter\"}",
    },
    "mariadb": {
        "db_up": "mysql_up",
        "exporter_up": "up{job=\"mysqld_exporter\"}",
        "node_up": "up{job=\"node_exporter\"}",
    },
    "percona": {
        "db_up": "mysql_up",
        "exporter_up": "up{job=\"mysqld_exporter\"}",
        "node_up": "up{job=\"node_exporter\"}",
    },
    "redis": {
        "db_up": "redis_up",
        "exporter_up": "up{job=\"redis_exporter\"}",
        "node_up": "up{job=\"node_exporter\"}",
    },
    "clickhouse": {
        "db_up": "up{job=\"clickhouse_exporter\"}",  # exporter up = ClickHouse reachable (exporter scrapes CH)
        "exporter_up": "up{job=\"clickhouse_exporter\"}",
        "node_up": "up{job=\"node_exporter\"}",
    },
    "mongodb": {
        "db_up": "mongodb_up",  # Percona mongodb_exporter (1 = up, 0 = down)
        "exporter_up": "up{job=\"mongodb_exporter\"}",
        "node_up": "up{job=\"node_exporter\"}",
    },
}

# MySQL metrics
MYSQL_METRICS = {
    "cpu_usage": 'avg by (instance) (rate(process_cpu_seconds_total{{job=~".*mysql.*"}}[5m])) * 100',
    "memory_usage": '(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100',
    "connections": 'mysql_global_status_threads_connected',
    "connection_utilization": '(mysql_global_status_threads_connected / mysql_global_variables_max_connections) * 100',
    "replication_lag": 'mysql_slave_status_seconds_behind_master',
    "queries_per_sec": 'rate(mysql_global_status_queries[5m])',
    "slow_queries": 'rate(mysql_global_status_slow_queries[5m])',
    "buffer_pool_hit_ratio": '(mysql_global_status_innodb_buffer_pool_read_requests - mysql_global_status_innodb_buffer_pool_reads) / mysql_global_status_innodb_buffer_pool_read_requests * 100',
    "deadlocks": 'rate(mysql_global_status_innodb_deadlocks[5m])',
    "lock_waits": 'mysql_global_status_innodb_row_lock_waits',
    "disk_usage": '(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100',
    "io_read": 'rate(node_disk_read_bytes_total[5m])',
    "io_write": 'rate(node_disk_written_bytes_total[5m])',
    "table_locks_waited": 'rate(mysql_global_status_table_locks_waited[5m])',
    "aborted_connections": 'rate(mysql_global_status_aborted_connects[5m])',
}

# ClickHouse metrics (node_exporter + generic host-level; clickhouse_exporter on 9363)
CLICKHOUSE_METRICS = {
    "cpu_usage": '(1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))) * 100',
    "memory_usage": '(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100',
    "disk_usage": '(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100',
    "io_read": 'rate(node_disk_read_bytes_total[5m])',
    "io_write": 'rate(node_disk_written_bytes_total[5m])',
    "connections": 'ClickHouseMetrics_TCPConnection{}',
    "replication_lag": 'max(ClickHouseAsyncMetrics_ReplicasMaxAbsoluteDelay{})',
}

# MongoDB metrics (node_exporter for host; mongodb_exporter for DB - job mongodb_exporter, port 9216)
MONGODB_METRICS = {
    "cpu_usage": '(1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))) * 100',
    "memory_usage": '(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100',
    "disk_usage": '(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100',
    "io_read": 'rate(node_disk_read_bytes_total[5m])',
    "io_write": 'rate(node_disk_written_bytes_total[5m])',
    "connections": 'mongodb_ss_connections{conn_type="current"}',
    "connection_utilization": '100 * mongodb_ss_connections{conn_type="current"} / (mongodb_ss_connections{conn_type="current"} + mongodb_ss_connections{conn_type="available"} + 0.001)',
    "wiredtiger_cache_pct": '100 * mongodb_ss_wt_cache_bytes_currently_in_the_cache{} / (mongodb_ss_wt_cache_maximum_bytes_configured{} + 0.001)',
    "replication_lag": 'max(mongodb_mongod_replset_member_replication_lag{})',
    "operations": 'rate(mongodb_opcounters_total[5m])',
}

# Redis metrics
REDIS_METRICS = {
    "cpu_usage": 'rate(redis_cpu_user_seconds_total[5m]) * 100',
    "memory_usage": 'redis_memory_used_bytes / redis_memory_max_bytes * 100',
    "memory_fragmentation": 'redis_memory_fragmentation_ratio',
    "connections": 'redis_connected_clients',
    "blocked_clients": 'redis_blocked_clients',
    "commands_per_sec": 'rate(redis_commands_processed_total[5m])',
    "cache_hit_ratio": 'redis_keyspace_hits_total / (redis_keyspace_hits_total + redis_keyspace_misses_total + 0.001) * 100',
    "evicted_keys": 'rate(redis_evicted_keys_total[5m])',
    "rejected_connections": 'rate(redis_rejected_connections_total[5m])',
    "replication_lag": 'redis_connected_slaves',
    "aof_rewrite_duration": 'redis_aof_last_rewrite_duration_sec',
    "rdb_changes_since_save": 'redis_rdb_changes_since_last_save',
    "expired_keys": 'rate(redis_expired_keys_total[5m])',
    "pubsub_channels": 'redis_pubsub_channels',
}

# Thresholds for anomaly detection
THRESHOLDS = {
    "cpu_usage": {"warning": 70, "critical": 90},
    "memory_usage": {"warning": 80, "critical": 95},
    "connections": {"warning": 80, "critical": 95},  # percentage of max
    "connection_utilization": {"warning": 70, "critical": 90},
    "replication_lag": {"warning": 10, "critical": 60},  # seconds
    "cache_hit_ratio": {"warning": 90, "critical": 80},  # below this is bad
    "disk_usage": {"warning": 80, "critical": 90},
    "deadlocks": {"warning": 0.1, "critical": 1},  # per second
    "slow_queries": {"warning": 1, "critical": 10},  # per second
    "memory_fragmentation": {"warning": 1.5, "critical": 2.0},
    "wiredtiger_cache_pct": {"warning": 85, "critical": 95},
    "blocked_clients": {"warning": 5, "critical": 20},
    "evicted_keys": {"warning": 100, "critical": 1000},  # per second
    "long_running_queries": {"warning": 60, "critical": 300},  # seconds
}


async def fetch_metric_history(
    prom_client: PrometheusClient,
    query: str,
    hours: int = 24,
    step: str = "5m"
) -> List[Tuple[datetime, float]]:
    """Fetch historical metric data from Prometheus"""
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)
    
    try:
        result = await prom_client.query_range(query, start, end, step)
        
        if result.get("status") != "success":
            return []
        
        data = result.get("data", {}).get("result", [])
        if not data:
            return []
        
        # Get first result series
        values = data[0].get("values", [])
        return [(datetime.fromtimestamp(ts, tz=timezone.utc), float(val)) for ts, val in values]
    
    except Exception as e:
        logger.warning(f"Failed to fetch metric history: {e}")
        return []


async def analyze_metric(
    prom_client: PrometheusClient,
    metric_name: str,
    query: str,
    node_filter: str = "",
    hours: int = 24
) -> Optional[MetricStats]:
    """Analyze a single metric for anomalies"""
    try:
        # Add node filter if provided
        if node_filter and "{" in query:
            query = query.replace("{", f'{{instance=~"{node_filter}",')
        elif node_filter:
            query = f'{query}{{instance=~"{node_filter}"}}'
        
        # Fetch historical data
        history = await fetch_metric_history(prom_client, query, hours)
        
        if not history or len(history) < 3:
            return None
        
        values = [v for _, v in history]
        current = values[-1] if values else 0
        
        # Calculate statistics
        mean = statistics.mean(values)
        std_dev = statistics.stdev(values) if len(values) > 1 else 0
        min_val = min(values)
        max_val = max(values)
        p95 = calculate_percentile(values, 95)
        trend = detect_trend(values)
        z_score = calculate_z_score(current, mean, std_dev)
        
        # Determine if anomaly (Z-score > 2 or outside IQR bounds)
        lower_bound, upper_bound = calculate_iqr_bounds(values)
        is_anomaly = abs(z_score) > 2 or current < lower_bound or current > upper_bound
        
        return MetricStats(
            metric_name=metric_name,
            current=current,
            mean=mean,
            std_dev=std_dev,
            min=min_val,
            max=max_val,
            p95=p95,
            trend=trend,
            z_score=z_score,
            is_anomaly=is_anomaly
        )
    
    except Exception as e:
        logger.warning(f"Failed to analyze metric {metric_name}: {e}")
        return None


def create_anomaly(
    anomaly_type: AnomalyType,
    metric_stats: MetricStats,
    threshold: Dict[str, float],
    node: Optional[str] = None
) -> Optional[Anomaly]:
    """Create an anomaly object if thresholds are exceeded"""
    current = metric_stats.current
    
    # Determine severity
    severity = None
    threshold_value = 0
    
    # For metrics where lower is worse (like cache hit ratio)
    if anomaly_type in [AnomalyType.CACHE_MISS]:
        if current < threshold.get("critical", 0):
            severity = Severity.CRITICAL
            threshold_value = threshold["critical"]
        elif current < threshold.get("warning", 0):
            severity = Severity.WARNING
            threshold_value = threshold["warning"]
    else:
        # For metrics where higher is worse
        if current > threshold.get("critical", float('inf')):
            severity = Severity.CRITICAL
            threshold_value = threshold["critical"]
        elif current > threshold.get("warning", float('inf')):
            severity = Severity.WARNING
            threshold_value = threshold["warning"]
    
    # Also flag as anomaly if Z-score is very high
    if severity is None and metric_stats.is_anomaly and abs(metric_stats.z_score) > 3:
        severity = Severity.WARNING
        threshold_value = metric_stats.mean + 2 * metric_stats.std_dev
    
    if severity is None:
        return None
    
    # Calculate deviation
    deviation = ((current - metric_stats.mean) / metric_stats.mean * 100) if metric_stats.mean != 0 else 0
    
    # Generate description and impact
    descriptions = {
        AnomalyType.NODE_DOWN: f"Database service is DOWN on node",
        AnomalyType.NODE_UNREACHABLE: f"Node is unreachable - exporter not responding",
        AnomalyType.REPLICATION_BROKEN: f"Replication is broken - replica disconnected from primary",
        AnomalyType.CPU_SPIKE: f"CPU usage at {current:.1f}% exceeds normal baseline of {metric_stats.mean:.1f}%",
        AnomalyType.MEMORY_LEAK: f"Memory usage at {current:.1f}% with {metric_stats.trend} trend",
        AnomalyType.CONNECTION_SURGE: f"Connection count at {current:.0f}, {abs(deviation):.1f}% above normal",
        AnomalyType.DISK_PRESSURE: f"Disk usage at {current:.1f}%, approaching capacity",
        AnomalyType.REPLICATION_LAG: f"Replication lag at {current:.1f}s, data may be stale",
        AnomalyType.SLOW_QUERIES: f"Slow query rate at {current:.2f}/s, performance degraded",
        AnomalyType.LOCK_CONTENTION: f"Lock contention detected with {current:.0f} waiting locks",
        AnomalyType.CACHE_MISS: f"Cache hit ratio at {current:.1f}%, below optimal {threshold_value}%",
        AnomalyType.IO_BOTTLENECK: f"I/O throughput at {current/1024/1024:.1f} MB/s, potential bottleneck",
        AnomalyType.OOM_RISK: f"Memory at {current:.1f}% with increasing trend, OOM risk",
        AnomalyType.DEADLOCK: f"Deadlock rate at {current:.2f}/s detected",
        AnomalyType.BUFFER_POOL: f"Buffer pool efficiency at {current:.1f}%",
        AnomalyType.QUERY_RATE_SPIKE: f"Query rate spike: {current:.0f} qps vs baseline {metric_stats.mean:.0f}",
    }
    
    impacts = {
        AnomalyType.NODE_DOWN: "Service unavailable, failover may be needed, data loss risk if primary",
        AnomalyType.NODE_UNREACHABLE: "Cannot monitor node health, potential undetected issues",
        AnomalyType.REPLICATION_BROKEN: "No redundancy, data loss risk if primary fails",
        AnomalyType.CPU_SPIKE: "Query latency increase, potential timeouts",
        AnomalyType.MEMORY_LEAK: "Risk of OOM killer, service crash",
        AnomalyType.CONNECTION_SURGE: "Connection pool exhaustion, new connections rejected",
        AnomalyType.DISK_PRESSURE: "Write failures, database corruption risk",
        AnomalyType.REPLICATION_LAG: "Read replicas serving stale data",
        AnomalyType.SLOW_QUERIES: "User-facing latency, poor UX",
        AnomalyType.LOCK_CONTENTION: "Transaction timeouts, deadlocks",
        AnomalyType.CACHE_MISS: "Increased disk I/O, slower queries",
        AnomalyType.IO_BOTTLENECK: "Query latency, checkpoint delays",
        AnomalyType.OOM_RISK: "Service termination, data loss risk",
        AnomalyType.DEADLOCK: "Transaction failures, retry storms",
        AnomalyType.BUFFER_POOL: "Increased disk reads, slower performance",
        AnomalyType.QUERY_RATE_SPIKE: "Resource exhaustion, cascading failures",
    }
    
    return Anomaly(
        id=f"{anomaly_type.value}_{node or 'cluster'}_{datetime.now().timestamp()}",
        type=anomaly_type,
        severity=severity,
        metric_name=metric_stats.metric_name,
        current_value=current,
        threshold=threshold_value,
        baseline_value=metric_stats.mean,
        deviation_percent=deviation,
        node=node,
        detected_at=datetime.now(timezone.utc).isoformat(),
        description=descriptions.get(anomaly_type, f"Anomaly detected in {metric_stats.metric_name}"),
        impact=impacts.get(anomaly_type, "Potential performance degradation"),
        trend=metric_stats.trend
    )


def generate_root_causes(anomalies: List[Anomaly], engine: str) -> List[RootCause]:
    """Generate root cause analysis based on detected anomalies"""
    root_causes = []
    
    # Analyze patterns
    has_node_down = any(a.type == AnomalyType.NODE_DOWN for a in anomalies)
    has_node_unreachable = any(a.type == AnomalyType.NODE_UNREACHABLE for a in anomalies)
    has_replication_broken = any(a.type == AnomalyType.REPLICATION_BROKEN for a in anomalies)
    has_cpu_spike = any(a.type == AnomalyType.CPU_SPIKE for a in anomalies)
    has_memory_issue = any(a.type in [AnomalyType.MEMORY_LEAK, AnomalyType.OOM_RISK] for a in anomalies)
    has_connection_issue = any(a.type == AnomalyType.CONNECTION_SURGE for a in anomalies)
    has_disk_issue = any(a.type in [AnomalyType.DISK_PRESSURE, AnomalyType.IO_BOTTLENECK] for a in anomalies)
    has_replication_issue = any(a.type == AnomalyType.REPLICATION_LAG for a in anomalies)
    has_lock_issue = any(a.type in [AnomalyType.LOCK_CONTENTION, AnomalyType.DEADLOCK] for a in anomalies)
    has_cache_issue = any(a.type in [AnomalyType.CACHE_MISS, AnomalyType.BUFFER_POOL] for a in anomalies)
    has_query_spike = any(a.type == AnomalyType.QUERY_RATE_SPIKE for a in anomalies)
    
    # Pattern: Node is down
    if has_node_down:
        down_nodes = [a.node for a in anomalies if a.type == AnomalyType.NODE_DOWN]
        related = (
            ["pg_up", "mysql_up", "redis_up"] if engine not in ("clickhouse", "mongodb")
            else ["up{job=\"clickhouse_exporter\"}"] if engine == "clickhouse"
            else ["mongodb_up"]
        )
        root_causes.append(RootCause(
            cause=f"Database service failure on node(s): {', '.join(down_nodes)}",
            confidence=0.95,
            evidence=[
                "Database process is not running",
                "Service may have crashed or been stopped",
                "Immediate attention required"
            ],
            related_metrics=related
        ))
    
    # Pattern: Node unreachable
    if has_node_unreachable:
        unreachable_nodes = [a.node for a in anomalies if a.type == AnomalyType.NODE_UNREACHABLE]
        root_causes.append(RootCause(
            cause=f"Node(s) unreachable: {', '.join(unreachable_nodes)}",
            confidence=0.90,
            evidence=[
                "Exporter not responding",
                "Possible network issue or node crash",
                "Cannot determine actual database status"
            ],
            related_metrics=["up"]
        ))
    
    # Pattern: Replication broken
    if has_replication_broken:
        broken_replicas = [a.node for a in anomalies if a.type == AnomalyType.REPLICATION_BROKEN]
        root_causes.append(RootCause(
            cause=f"Replication broken on replica(s): {', '.join(broken_replicas)}",
            confidence=0.90,
            evidence=[
                "Replica disconnected from primary",
                "WAL streaming interrupted",
                "Data divergence possible"
            ],
            related_metrics=["pg_replication_lag", "pg_in_recovery", "mysql_slave_status"]
        ))
    
    # Pattern: Traffic spike causing resource exhaustion
    if has_query_spike and (has_cpu_spike or has_connection_issue):
        root_causes.append(RootCause(
            cause="Traffic spike causing resource exhaustion",
            confidence=0.85,
            evidence=[
                "Query rate significantly above baseline",
                "CPU/connection resources under pressure",
                "Correlated timing of anomalies"
            ],
            related_metrics=["queries_per_sec", "cpu_usage", "connections"]
        ))
    
    # Pattern: Memory pressure from workload
    if has_memory_issue and has_cache_issue:
        root_causes.append(RootCause(
            cause="Insufficient memory for workload",
            confidence=0.80,
            evidence=[
                "Memory usage approaching limits",
                "Cache efficiency degraded",
                "Possible memory fragmentation"
            ],
            related_metrics=["memory_usage", "cache_hit_ratio", "buffer_pool_hit_ratio"]
        ))
    
    # Pattern: Disk I/O bottleneck
    if has_disk_issue and has_cache_issue:
        root_causes.append(RootCause(
            cause="Disk I/O bottleneck due to cache misses",
            confidence=0.75,
            evidence=[
                "High disk utilization",
                "Low cache hit ratio forcing disk reads",
                "I/O wait times elevated"
            ],
            related_metrics=["disk_usage", "io_read", "io_write", "cache_hit_ratio"]
        ))
    
    # Pattern: Replication issues
    if has_replication_issue:
        causes = []
        if has_disk_issue:
            causes.append("Disk I/O on replica cannot keep up")
        if has_cpu_spike:
            causes.append("Replica CPU overloaded")
        
        root_causes.append(RootCause(
            cause="Replication lag due to " + (causes[0] if causes else "network or replica performance"),
            confidence=0.70,
            evidence=[
                "Replication lag exceeds threshold",
                *causes
            ],
            related_metrics=["replication_lag", "io_write", "cpu_usage"]
        ))
    
    # Pattern: Lock contention
    if has_lock_issue:
        root_causes.append(RootCause(
            cause="Lock contention from concurrent transactions",
            confidence=0.75,
            evidence=[
                "High lock wait times",
                "Possible long-running transactions",
                "Deadlock occurrences"
            ],
            related_metrics=["lock_waiting", "deadlocks", "long_running_queries"]
        ))
    
    # Pattern: Connection pool exhaustion
    if has_connection_issue and not has_query_spike:
        root_causes.append(RootCause(
            cause="Connection leak or improper connection pooling",
            confidence=0.70,
            evidence=[
                "Connection count high without traffic increase",
                "Possible connection leak in application",
                "Connection pool may be misconfigured"
            ],
            related_metrics=["connections", "connection_utilization"]
        ))
    
    return root_causes


def generate_recommendations(anomalies: List[Anomaly], root_causes: List[RootCause], engine: str) -> List[Recommendation]:
    """Generate actionable recommendations based on anomalies and root causes"""
    recommendations = []
    
    for anomaly in anomalies:
        if anomaly.type == AnomalyType.NODE_DOWN:
            node_ip = anomaly.node or "unknown"
            if engine == "postgresql":
                recommendations.append(Recommendation(
                    action=f"CRITICAL: Restart PostgreSQL service on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo systemctl start postgresql' # or 'sudo systemctl start patroni'",
                    impact="Restore database service availability",
                    risk_level="safe"
                ))
                recommendations.append(Recommendation(
                    action=f"Check PostgreSQL logs on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo journalctl -u postgresql -n 100' # or 'sudo tail -100 /var/log/postgresql/*.log'",
                    impact="Identify root cause of service failure",
                    risk_level="safe"
                ))
            elif engine == "mysql":
                recommendations.append(Recommendation(
                    action=f"CRITICAL: Restart MySQL service on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo systemctl start mysql'",
                    impact="Restore database service availability",
                    risk_level="safe"
                ))
            elif engine == "redis":
                recommendations.append(Recommendation(
                    action=f"CRITICAL: Restart Redis service on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo systemctl start redis'",
                    impact="Restore database service availability",
                    risk_level="safe"
                ))
            elif engine == "clickhouse":
                recommendations.append(Recommendation(
                    action=f"CRITICAL: Restart ClickHouse service on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo systemctl start clickhouse-server'",
                    impact="Restore database service availability",
                    risk_level="safe"
                ))
                recommendations.append(Recommendation(
                    action=f"Check ClickHouse logs on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo journalctl -u clickhouse-server -n 100'",
                    impact="Identify root cause of service failure",
                    risk_level="safe"
                ))
            elif engine == "mongodb":
                recommendations.append(Recommendation(
                    action=f"CRITICAL: Restart MongoDB service on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo systemctl start mongod'",
                    impact="Restore database service availability",
                    risk_level="safe"
                ))
                recommendations.append(Recommendation(
                    action=f"Check MongoDB logs on {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo journalctl -u mongod -n 100'",
                    impact="Identify root cause of service failure",
                    risk_level="safe"
                ))
        
        elif anomaly.type == AnomalyType.NODE_UNREACHABLE:
            node_ip = anomaly.node or "unknown"
            recommendations.append(Recommendation(
                action=f"Check network connectivity to {node_ip}",
                priority="immediate",
                command=f"ping -c 3 {node_ip} && ssh {node_ip} 'uptime'",
                impact="Verify node is reachable",
                risk_level="safe"
            ))
            exporter_services = (
                "node_exporter postgres_exporter" if engine == "postgresql"
                else "node_exporter mysqld_exporter" if engine == "mysql"
                else "node_exporter redis_exporter" if engine == "redis"
                else "node_exporter clickhouse_exporter" if engine == "clickhouse"
                else "prometheus-node-exporter mongodb_exporter"
            )
            recommendations.append(Recommendation(
                action=f"Restart monitoring exporters on {node_ip}",
                priority="immediate",
                command=f"ssh {node_ip} 'sudo systemctl restart {exporter_services}'",
                impact="Restore monitoring capability",
                risk_level="safe"
            ))
        
        elif anomaly.type == AnomalyType.REPLICATION_BROKEN:
            node_ip = anomaly.node or "unknown"
            if engine == "postgresql":
                recommendations.append(Recommendation(
                    action=f"Check replication status and reinitialize replica {node_ip}",
                    priority="immediate",
                    command=f"ssh {node_ip} 'sudo patronictl list' # Check Patroni cluster status",
                    impact="Restore replication and data redundancy",
                    risk_level="moderate"
                ))
                recommendations.append(Recommendation(
                    action=f"Reinitialize replica from primary if needed",
                    priority="soon",
                    command=f"ssh {node_ip} 'sudo patronictl reinit <cluster-name> {node_ip}'",
                    impact="Full replica rebuild from primary",
                    risk_level="careful"
                ))
            elif engine == "mysql":
                recommendations.append(Recommendation(
                    action=f"Check and restart MySQL replication on {node_ip}",
                    priority="immediate",
                    command=f"mysql -e 'SHOW SLAVE STATUS\\G' # Then: START SLAVE;",
                    impact="Restore replication",
                    risk_level="moderate"
                ))
        
        elif anomaly.type == AnomalyType.CPU_SPIKE:
            recommendations.append(Recommendation(
                action="Identify and optimize CPU-intensive queries",
                priority="immediate" if anomaly.severity == Severity.CRITICAL else "soon",
                command=f"SELECT pid, query, state, wait_event_type FROM pg_stat_activity WHERE state = 'active' ORDER BY backend_start;" if engine == "postgresql" else "SHOW PROCESSLIST;",
                impact="Reduce CPU load and improve query latency",
                risk_level="safe"
            ))
        
        elif anomaly.type == AnomalyType.MEMORY_LEAK or anomaly.type == AnomalyType.OOM_RISK:
            if engine == "postgresql":
                recommendations.append(Recommendation(
                    action="Review and reduce work_mem and shared_buffers if needed",
                    priority="immediate" if anomaly.severity == Severity.CRITICAL else "soon",
                    command="SHOW work_mem; SHOW shared_buffers; SHOW maintenance_work_mem;",
                    impact="Free memory and prevent OOM",
                    risk_level="moderate"
                ))
            elif engine == "redis":
                recommendations.append(Recommendation(
                    action="Review maxmemory policy and eviction settings",
                    priority="immediate",
                    command="CONFIG GET maxmemory; CONFIG GET maxmemory-policy;",
                    impact="Prevent memory exhaustion",
                    risk_level="safe"
                ))
        
        elif anomaly.type == AnomalyType.CONNECTION_SURGE:
            recommendations.append(Recommendation(
                action="Review connection pooling configuration",
                priority="soon",
                command="SHOW max_connections;" if engine == "postgresql" else "SHOW VARIABLES LIKE 'max_connections';",
                impact="Prevent connection exhaustion",
                risk_level="safe"
            ))
            recommendations.append(Recommendation(
                action="Consider implementing PgBouncer for connection pooling" if engine == "postgresql" else "Consider ProxySQL for connection pooling",
                priority="scheduled",
                command=None,
                impact="Better connection management and scalability",
                risk_level="moderate"
            ))
        
        elif anomaly.type == AnomalyType.DISK_PRESSURE:
            recommendations.append(Recommendation(
                action="Clean up old data, logs, and temporary files",
                priority="immediate" if anomaly.severity == Severity.CRITICAL else "soon",
                command="SELECT pg_size_pretty(pg_database_size(current_database()));" if engine == "postgresql" else None,
                impact="Free disk space and prevent write failures",
                risk_level="safe"
            ))
            if engine == "postgresql":
                recommendations.append(Recommendation(
                    action="Run VACUUM FULL on bloated tables",
                    priority="scheduled",
                    command="SELECT schemaname, relname, n_dead_tup FROM pg_stat_user_tables ORDER BY n_dead_tup DESC LIMIT 10;",
                    impact="Reclaim disk space from dead tuples",
                    risk_level="careful"
                ))
        
        elif anomaly.type == AnomalyType.REPLICATION_LAG:
            recommendations.append(Recommendation(
                action="Check replica performance and network connectivity",
                priority="immediate",
                command="SELECT * FROM pg_stat_replication;" if engine == "postgresql" else "SHOW SLAVE STATUS\\G",
                impact="Ensure data consistency across replicas",
                risk_level="safe"
            ))
        
        elif anomaly.type == AnomalyType.CACHE_MISS or anomaly.type == AnomalyType.BUFFER_POOL:
            if engine == "postgresql":
                recommendations.append(Recommendation(
                    action="Increase shared_buffers if memory allows",
                    priority="soon",
                    command="SHOW shared_buffers; SELECT pg_size_pretty(pg_database_size(current_database()));",
                    impact="Improve cache hit ratio and reduce disk I/O",
                    risk_level="moderate"
                ))
            elif engine == "mysql":
                recommendations.append(Recommendation(
                    action="Increase innodb_buffer_pool_size",
                    priority="soon",
                    command="SHOW VARIABLES LIKE 'innodb_buffer_pool_size';",
                    impact="Improve buffer pool efficiency",
                    risk_level="moderate"
                ))
            elif engine == "redis":
                recommendations.append(Recommendation(
                    action="Review key expiration policies and memory allocation",
                    priority="soon",
                    command="INFO memory; INFO stats;",
                    impact="Optimize memory usage and hit ratio",
                    risk_level="safe"
                ))
        
        elif anomaly.type == AnomalyType.LOCK_CONTENTION or anomaly.type == AnomalyType.DEADLOCK:
            recommendations.append(Recommendation(
                action="Identify and terminate long-running blocking queries",
                priority="immediate",
                command="SELECT * FROM pg_locks WHERE NOT granted;" if engine == "postgresql" else "SHOW ENGINE INNODB STATUS;",
                impact="Resolve lock contention and prevent deadlocks",
                risk_level="moderate"
            ))
    
    # Deduplicate recommendations
    seen_actions = set()
    unique_recommendations = []
    for rec in recommendations:
        if rec.action not in seen_actions:
            seen_actions.add(rec.action)
            unique_recommendations.append(rec)
    
    return unique_recommendations


async def generate_ai_summary(
    anomalies: List[Anomaly],
    root_causes: List[RootCause],
    recommendations: List[Recommendation],
    engine: str,
    health_score: float
) -> str:
    """Generate AI-powered summary of the anomaly report"""
    openrouter_api_key = os.getenv("OPENROUTER_API_KEY")
    
    if not openrouter_api_key:
        # Fallback to rule-based summary with numbered format
        if not anomalies:
            return f"1. No anomalies detected. The {engine} cluster is operating normally with a health score of {health_score:.0f}/100.\n\n2. All systems are functioning within expected parameters.\n\n3. No immediate action required.\n\n4. Continue monitoring for proactive issue detection."
        
        critical_count = sum(1 for a in anomalies if a.severity == Severity.CRITICAL)
        warning_count = sum(1 for a in anomalies if a.severity == Severity.WARNING)
        
        # Build numbered summary
        summary_parts = []
        
        # 1. Health assessment
        if health_score >= 80:
            health_status = "healthy"
        elif health_score >= 60:
            health_status = "suboptimal"
        else:
            health_status = "critical"
        
        summary_parts.append(f"1. The cluster health is {health_status}, with a health score of {health_score:.0f}/100, indicating the presence of {'significant' if health_score < 60 else 'minor' if health_score < 80 else 'no'} issues.")
        
        # 2. Most critical issue
        if anomalies:
            critical_anomalies = [a for a in anomalies if a.severity == Severity.CRITICAL]
            if critical_anomalies:
                top_anomaly = critical_anomalies[0]
                node_info = f" on {top_anomaly.node}" if top_anomaly.node else ""
                summary_parts.append(f"2. The most critical issue is {top_anomaly.description.lower()}{node_info}, which has been identified as a {top_anomaly.severity.value} severity anomaly.")
            else:
                top_anomaly = anomalies[0]
                node_info = f" on {top_anomaly.node}" if top_anomaly.node else ""
                summary_parts.append(f"2. The most significant issue is {top_anomaly.description.lower()}{node_info}, which has been identified as a {top_anomaly.severity.value} severity anomaly.")
        else:
            summary_parts.append("2. No critical issues detected at this time.")
        
        # 3. Expected impact
        if root_causes:
            top_root_cause = root_causes[0]
            if "replication" in top_root_cause.cause.lower():
                summary_parts.append("3. If the replication issue is not addressed, the replica server will become out of sync with the primary, leading to potential data inconsistencies and availability concerns.")
            elif "node" in top_root_cause.cause.lower() and "down" in top_root_cause.cause.lower():
                summary_parts.append("3. If the node down issue is not addressed, service availability will be compromised, potentially leading to data loss and service disruption.")
            else:
                summary_parts.append(f"3. If not addressed, this issue may lead to performance degradation, service disruption, or data consistency problems.")
        else:
            summary_parts.append("3. Continued monitoring is recommended to prevent potential issues from escalating.")
        
        # 4. Recommended action
        if recommendations:
            top_recommendation = recommendations[0]
            action_text = top_recommendation.action
            # Remove "CRITICAL:" prefix if present for cleaner display
            if action_text.startswith("CRITICAL: "):
                action_text = action_text[10:]
            summary_parts.append(f"4. The recommended immediate action is to {action_text.lower()} to ensure data consistency and high availability across the cluster.")
        else:
            summary_parts.append("4. Continue monitoring the cluster and review metrics regularly for proactive issue detection.")
        
        return "\n\n".join(summary_parts)
    
    # Build AI prompt
    anomaly_summary = "\n".join([
        f"- {a.type.value}: {a.description} (severity: {a.severity.value})"
        for a in anomalies[:5]  # Limit to top 5
    ])
    
    root_cause_summary = "\n".join([
        f"- {rc.cause} (confidence: {rc.confidence:.0%})"
        for rc in root_causes[:3]
    ])
    
    prompt = f"""Analyze this {engine.upper()} database anomaly report and provide a concise summary in exactly 4 numbered points (format: "1. ...\n\n2. ...\n\n3. ...\n\n4. ..."):

Health Score: {health_score:.0f}/100

Detected Anomalies:
{anomaly_summary if anomalies else "None"}

Root Causes:
{root_cause_summary if root_causes else "None identified"}

Provide exactly 4 numbered points:
1. Brief assessment of cluster health (mention health score and overall status)
2. Most critical issue to address (describe the top anomaly with node info if applicable)
3. Expected impact if not addressed (describe consequences)
4. Recommended immediate action (describe the top recommendation)

Format your response as:
1. [assessment]
2. [critical issue]
3. [expected impact]
4. [recommended action]

Keep each point concise (1-2 sentences)."""

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {openrouter_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "anthropic/claude-3-haiku",
                    "messages": [
                        {"role": "system", "content": "You are a database reliability engineer providing concise anomaly analysis."},
                        {"role": "user", "content": prompt}
                    ],
                    "max_tokens": 300,
                    "temperature": 0.3
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return data.get("choices", [{}])[0].get("message", {}).get("content", "Analysis unavailable.")
            else:
                logger.error(f"AI API error: {response.status_code}")
                return f"Detected {len(anomalies)} anomalies. Health score: {health_score:.0f}/100."
    
    except Exception as e:
        logger.error(f"AI summary error: {e}")
        return f"Detected {len(anomalies)} anomalies. Health score: {health_score:.0f}/100."


# =============================================================================
# Node Availability Check
# =============================================================================

async def check_node_availability(
    prom_client: PrometheusClient,
    engine: str,
    nodes: List,
    cluster_id: str
) -> List[Anomaly]:
    """
    Check if database nodes are up and reachable.
    This is the most critical check - detects node down/offline situations.
    """
    anomalies = []
    availability_metrics = AVAILABILITY_METRICS.get(engine, {})
    
    if not availability_metrics:
        return anomalies
    
    db_up_metric_base = availability_metrics.get("db_up", "")
    
    for node in nodes:
        node_ip = node.ip or node.hostname
        if not node_ip:
            continue
        
        # Skip non-database nodes (like pgbouncer, haproxy)
        node_role = (node.role or "").lower()
        if node_role in ["pgbouncer", "haproxy", "proxy", "load_balancer", "lb"]:
            continue
        
        try:
            # Build query based on metric type
            # For metrics like pg_up, redis_up - simple metric name
            # For metrics like up{job="mysqld_exporter"} - already has labels
            # Use more flexible pattern matching: exact IP, IP with port, or IP as prefix
            node_ip_re = _promql_instance_regex(node_ip)
            if "{" in db_up_metric_base:
                # Metric already has labels (e.g., up{job="mysqld_exporter"})
                # Insert instance filter - match IP with or without port. RE2: use [.] not \.
                query = db_up_metric_base.replace("{", f'{{instance=~"{node_ip_re}(:.*)?",')
            else:
                # Simple metric name (e.g., pg_up). No trailing comma inside {} (valid PromQL).
                query = f'{db_up_metric_base}{{instance=~"{node_ip_re}(:.*)?"}}'
            
            logger.debug(f"Checking node {node_ip} (role: {node_role}) with query: {query}")
            result = await prom_client.query(query)
            
            if result.get("status") == "success":
                data = result.get("data", {}).get("result", [])
                
                if data:
                    # Found metric for this node
                    value = float(data[0].get("value", [0, "1"])[1])
                    instance_name = data[0].get("metric", {}).get("instance", "unknown")
                    logger.debug(f"Node {node_ip} metric found: instance={instance_name}, value={value}")
                    
                    if value == 0:
                        # Database/Exporter is DOWN!
                        # For MySQL, exporter down means we can't confirm DB status
                        # but it's still a critical issue
                        anomaly = Anomaly(
                            id=f"node_down_{node_ip}_{datetime.now().timestamp()}",
                            type=AnomalyType.NODE_DOWN,
                            severity=Severity.CRITICAL,
                            metric_name=db_up_metric_base.split("{")[0],  # Get base metric name
                            current_value=0,
                            threshold=1,
                            baseline_value=1,
                            deviation_percent=-100,
                            node=node_ip,
                            database=None,
                            detected_at=datetime.now(timezone.utc).isoformat(),
                            description=f"Database service is DOWN on node {node_ip} (role: {node_role})",
                            impact="Service unavailable on this node. If primary, failover needed. Data loss risk.",
                            trend="down"
                        )
                        anomalies.append(anomaly)
                        logger.warning(f"Node DOWN detected: {node_ip} (instance: {instance_name}, value: {value})")
                else:
                    # No metric found - this is critical!
                    # For MySQL, if mysqld_exporter has no data, the node is likely down
                    # For PostgreSQL/Redis, we have pg_up/redis_up metrics that should exist
                    logger.warning(f"No {db_up_metric_base} metric found for node {node_ip} (role: {node_role}) with query: {query}")
                    
                    # Fallback for PostgreSQL: query by cluster_id (service discovery adds this label)
                    # and match instance to this node IP (handles different instance label formats)
                    resolved_by_fallback = False
                    if (engine == "postgresql" or engine == "postgres") and "{" not in db_up_metric_base and cluster_id:
                        cluster_query = f'pg_up{{cluster_id="{cluster_id}"}}'
                        cluster_result = await prom_client.query(cluster_query)
                        if cluster_result.get("status") == "success":
                            cluster_data = cluster_result.get("data", {}).get("result", [])
                            for item in cluster_data:
                                inst = (item.get("metric") or {}).get("instance", "")
                                # Match instance "ip" or "ip:port" (e.g. 76.13.22.84:9187), avoid substring false matches
                                if inst == node_ip or inst.startswith(node_ip + ":") or (":" in inst and inst.split(":")[0] == node_ip):
                                    val = float(item.get("value", [0, "1"])[1])
                                    resolved_by_fallback = True
                                    if val == 0:
                                        anomaly = Anomaly(
                                            id=f"node_down_{node_ip}_{datetime.now().timestamp()}",
                                            type=AnomalyType.NODE_DOWN,
                                            severity=Severity.CRITICAL,
                                            metric_name="pg_up",
                                            current_value=0,
                                            threshold=1,
                                            baseline_value=1,
                                            deviation_percent=-100,
                                            node=node_ip,
                                            database=None,
                                            detected_at=datetime.now(timezone.utc).isoformat(),
                                            description=f"Database service is DOWN on node {node_ip} (role: {node_role})",
                                            impact="Service unavailable on this node. If primary, failover needed. Data loss risk.",
                                            trend="down"
                                        )
                                        anomalies.append(anomaly)
                                        logger.warning(f"Node DOWN (cluster_id fallback): {node_ip} instance={inst} value={val}")
                                    else:
                                        logger.debug(f"Node UP via cluster_id fallback: {node_ip} instance={inst} value={val}")
                                    break
                    
                    # MySQL fallback: query mysql_up by cluster_id or all, then match instance to this node
                    # (Prometheus may use different instance format or cluster_id label)
                    if not resolved_by_fallback and (engine == "mysql" or "mariadb" in (engine or "") or "percona" in (engine or "")):
                        node_hostname = (getattr(node, "hostname", None) or "").strip() or None
                        for fallback_query in (
                            [f'mysql_up{{cluster_id="{cluster_id}"}}'] if cluster_id else [],
                            ["mysql_up"],
                        ):
                            if resolved_by_fallback:
                                break
                            for q in fallback_query:
                                cr = await prom_client.query(q)
                                if cr.get("status") != "success":
                                    continue
                                for item in (cr.get("data") or {}).get("result") or []:
                                    inst = (item.get("metric") or {}).get("instance", "")
                                    if not _instance_matches_node(inst, node_ip, node_hostname):
                                        continue
                                    val = float(item.get("value", [0, "0"])[1])
                                    resolved_by_fallback = True
                                    if val == 1:
                                        logger.debug(f"Node UP via mysql_up fallback: {node_ip} instance={inst}")
                                        break
                                    # mysql_up=0: exporter can reach node but cannot connect to MySQL
                                    anomaly = Anomaly(
                                        id=f"node_down_{node_ip}_{datetime.now().timestamp()}",
                                        type=AnomalyType.NODE_DOWN,
                                        severity=Severity.CRITICAL,
                                        metric_name="mysql_up",
                                        current_value=0,
                                        threshold=1,
                                        baseline_value=1,
                                        deviation_percent=-100,
                                        node=node_ip,
                                        database=None,
                                        detected_at=datetime.now(timezone.utc).isoformat(),
                                        description=f"MySQL service is DOWN on node {node_ip} (role: {node_role}) - mysqld_exporter cannot connect",
                                        impact="Service unavailable on this node. If primary, failover needed. Data loss risk.",
                                        trend="down"
                                    )
                                    anomalies.append(anomaly)
                                    logger.warning(f"Node DOWN (mysql_up=0): {node_ip} instance={inst}")
                                    break
                                if resolved_by_fallback:
                                    break
                    
                    if resolved_by_fallback:
                        pass  # already handled above
                    else:
                        # Try alternative query patterns to see if node exists in Prometheus at all
                        # Check if any exporter exists for this IP (no trailing comma - valid PromQL)
                        alt_query = f'up{{instance=~"{_promql_instance_regex(node_ip)}(:.*)?"}}'
                        alt_result = await prom_client.query(alt_query)
                        alt_data = []
                        if alt_result.get("status") == "success":
                            alt_data = alt_result.get("data", {}).get("result", [])
                            if alt_data:
                                logger.debug(f"Found {len(alt_data)} alternative metrics for {node_ip}: {[d.get('metric', {}).get('instance') for d in alt_data]}")
                        
                        # No DB-up series: confirm via TCP before declaring Database DOWN.
                        # Register-only imports often have no exporters while PostgreSQL/MySQL still listen.
                        db_port = _db_listen_port(engine)
                        tcp_ok = bool(db_port and await _tcp_port_open(node_ip, db_port))
                        metric_base = (db_up_metric_base or "up").split("{")[0]

                        if tcp_ok:
                            anomaly = Anomaly(
                                id=f"monitoring_gap_{node_ip}_{datetime.now().timestamp()}",
                                type=AnomalyType.MONITORING_GAP,
                                severity=Severity.WARNING,
                                metric_name=metric_base,
                                current_value=0,
                                threshold=1,
                                baseline_value=1,
                                deviation_percent=-100,
                                node=node_ip,
                                database=None,
                                detected_at=datetime.now(timezone.utc).isoformat(),
                                description=(
                                    f"No {metric_base} metrics for {node_ip} (role: {node_role}), "
                                    f"but database port {db_port} is open — monitoring not configured"
                                ),
                                impact="Database appears reachable; health/alerts are incomplete until exporters are installed and scraped.",
                                trend="stable",
                            )
                            anomalies.append(anomaly)
                            logger.info(
                                "Monitoring gap (TCP %s:%s open, no %s): %s",
                                node_ip, db_port, metric_base, node_ip,
                            )
                        elif engine == "mysql" or "mariadb" in (engine or "") or "percona" in (engine or ""):
                            anomaly = Anomaly(
                                id=f"node_down_{node_ip}_{datetime.now().timestamp()}",
                                type=AnomalyType.NODE_DOWN,
                                severity=Severity.CRITICAL,
                                metric_name="mysql_up",
                                current_value=0,
                                threshold=1,
                                baseline_value=1,
                                deviation_percent=-100,
                                node=node_ip,
                                database=None,
                                detected_at=datetime.now(timezone.utc).isoformat(),
                                description=(
                                    f"MySQL service appears DOWN on node {node_ip} (role: {node_role}) "
                                    f"— no mysql_up and port {db_port or 3306} not reachable"
                                ),
                                impact="Service unavailable on this node. If primary, failover needed. Data loss risk.",
                                trend="down",
                            )
                            anomalies.append(anomaly)
                            logger.warning(f"MySQL node DOWN (no metrics, TCP closed): {node_ip}")
                        else:
                            # PostgreSQL/Redis (and others): no metrics and TCP closed → critical
                            anomaly = Anomaly(
                                id=f"node_down_{node_ip}_{datetime.now().timestamp()}",
                                type=AnomalyType.NODE_DOWN,
                                severity=Severity.CRITICAL,
                                metric_name=metric_base,
                                current_value=0,
                                threshold=1,
                                baseline_value=1,
                                deviation_percent=-100,
                                node=node_ip,
                                database=None,
                                detected_at=datetime.now(timezone.utc).isoformat(),
                                description=(
                                    f"Database appears DOWN on node {node_ip} (role: {node_role}) "
                                    f"— no {metric_base} and port {db_port or '?'} not reachable"
                                ),
                                impact="Service unavailable on this node. If primary, failover needed. Data loss risk.",
                                trend="down",
                            )
                            anomalies.append(anomaly)
                            logger.warning(
                                "Node DOWN (no metrics, TCP closed): %s metric=%s",
                                node_ip, metric_base,
                            )
        
        except Exception as e:
            logger.error(f"Error checking availability for node {node_ip}: {e}")
    
    return anomalies


async def check_replication_status(
    prom_client: PrometheusClient,
    engine: str,
    nodes: List,
    cluster_id: str
) -> List[Anomaly]:
    """
    Check if replication is working properly.
    Detects broken replication where replica is disconnected from primary.
    """
    anomalies = []
    
    # Get replica nodes
    replica_nodes = [n for n in nodes if (n.role or "").lower() in ["replica", "standby", "slave", "secondary"]]
    
    if not replica_nodes:
        return anomalies
    
    for node in replica_nodes:
        node_ip = node.ip or node.hostname
        if not node_ip:
            continue
        
        try:
            if engine == "postgresql":
                # Check pg_stat_replication on primary or pg_stat_wal_receiver on replica
                # If replica is in recovery but not receiving WAL, replication is broken
                query = f'pg_replication_lag{{instance=~"{_promql_instance_regex(node_ip)}.*"}}'
                result = await prom_client.query(query)
                
                # Also check if replica is in recovery
                recovery_query = f'pg_in_recovery{{instance=~"{_promql_instance_regex(node_ip)}.*"}}'
                recovery_result = await prom_client.query(recovery_query)
                
                if recovery_result.get("status") == "success":
                    recovery_data = recovery_result.get("data", {}).get("result", [])
                    if recovery_data:
                        in_recovery = float(recovery_data[0].get("value", [0, "0"])[1])
                        
                        # If not in recovery but should be a replica, replication might be broken
                        if in_recovery == 0:
                            # This could mean the replica was promoted or replication is broken
                            # Check if there's replication lag metric
                            if result.get("status") == "success":
                                lag_data = result.get("data", {}).get("result", [])
                                if not lag_data:
                                    # No replication lag metric and not in recovery = broken
                                    anomaly = Anomaly(
                                        id=f"replication_broken_{node_ip}_{datetime.now().timestamp()}",
                                        type=AnomalyType.REPLICATION_BROKEN,
                                        severity=Severity.CRITICAL,
                                        metric_name="pg_in_recovery",
                                        current_value=0,
                                        threshold=1,
                                        baseline_value=1,
                                        deviation_percent=-100,
                                        node=node_ip,
                                        database=None,
                                        detected_at=datetime.now(timezone.utc).isoformat(),
                                        description=f"Replica {node_ip} is not in recovery mode - replication may be broken",
                                        impact="No redundancy. Data loss risk if primary fails.",
                                        trend="down"
                                    )
                                    anomalies.append(anomaly)
            
            elif engine == "mysql":
                # Check Seconds_Behind_Master - if NULL, replication is broken
                query = f'mysql_slave_status_slave_io_running{{instance=~"{_promql_instance_regex(node_ip)}.*"}}'
                result = await prom_client.query(query)
                
                if result.get("status") == "success":
                    data = result.get("data", {}).get("result", [])
                    if data:
                        io_running = float(data[0].get("value", [0, "1"])[1])
                        if io_running == 0:
                            anomaly = Anomaly(
                                id=f"replication_broken_{node_ip}_{datetime.now().timestamp()}",
                                type=AnomalyType.REPLICATION_BROKEN,
                                severity=Severity.CRITICAL,
                                metric_name="mysql_slave_status_slave_io_running",
                                current_value=0,
                                threshold=1,
                                baseline_value=1,
                                deviation_percent=-100,
                                node=node_ip,
                                database=None,
                                detected_at=datetime.now(timezone.utc).isoformat(),
                                description=f"MySQL replication IO thread stopped on {node_ip}",
                                impact="Replica not receiving updates. Data divergence.",
                                trend="down"
                            )
                            anomalies.append(anomaly)
        
        except Exception as e:
            logger.error(f"Error checking replication for node {node_ip}: {e}")
    
    return anomalies


# =============================================================================
# API Endpoints
# =============================================================================

@router.get("/analyze", response_model=AnomalyReport)
async def analyze_cluster_anomalies(
    cluster_id: str,
    hours: int = Query(24, ge=1, le=168, description="Hours of historical data to analyze"),
    db: Session = Depends(get_db)
) -> AnomalyReport:
    """
    Perform comprehensive anomaly detection on a cluster.
    
    Analyzes metrics from Prometheus, detects anomalies using statistical methods,
    performs root cause analysis, and generates AI-powered recommendations.
    """
    # Get cluster info
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine = cluster.engine.lower()
    if "postgres" in engine or "timescale" in engine:
        engine = "postgresql"
    elif "mysql" in engine or "mariadb" in engine or "percona" in engine:
        engine = "mysql"
    elif "redis" in engine:
        engine = "redis"
    elif "clickhouse" in engine:
        engine = "clickhouse"
    elif "mongodb" in engine:
        engine = "mongodb"
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported engine: {cluster.engine}")
    
    # Get nodes
    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    node_ips = [n.ip or n.hostname for n in nodes if n.ip or n.hostname]
    
    if not node_ips:
        raise HTTPException(status_code=400, detail="No nodes found for cluster")
    
    # Initialize Prometheus client
    from app.config import get_prometheus_url
    prometheus_url = get_prometheus_url()
    prom_client = PrometheusClient(prometheus_url)
    
    # Select metrics based on engine
    if engine == "postgresql":
        metrics = POSTGRES_METRICS
    elif engine == "mysql":
        metrics = MYSQL_METRICS
    elif engine == "clickhouse":
        metrics = CLICKHOUSE_METRICS
    elif engine == "mongodb":
        metrics = MONGODB_METRICS
    else:
        metrics = REDIS_METRICS
    
    # Analyze each metric
    anomalies = []
    metrics_analyzed = 0
    
    # Build node filter regex (RE2: use [.] not \\. for literal dot)
    node_filter = "|".join([_promql_instance_regex(ip) for ip in node_ips])
    
    # ==========================================================================
    # CRITICAL: First check node availability (most important check)
    # Cloud databases have no node exporter. Reachability is SELECT 1.
    # ==========================================================================
    cluster_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if cluster_labels.get("cluster_type") == "cloud_managed":
        from app.services.cloud_import import cloud_reachability
        reachable, cloud_message = await asyncio.to_thread(cloud_reachability, cluster)
        if not reachable:
            anomalies.append(Anomaly(
                id=f"cloud_down_{cluster_id}_{datetime.now().timestamp()}",
                type=AnomalyType.NODE_DOWN,
                severity=Severity.CRITICAL,
                metric_name="cloud_database",
                current_value=0,
                threshold=1,
                baseline_value=1,
                deviation_percent=-100,
                node=node_ips[0] if node_ips else None,
                database=None,
                detected_at=datetime.now(timezone.utc).isoformat(),
                description=cloud_message,
                impact="The managed database did not answer SELECT 1 from this control plane.",
                trend="down",
            ))
        metrics_analyzed += 1
    else:
        try:
            availability_anomalies = await check_node_availability(prom_client, engine, nodes, cluster_id)
            anomalies.extend(availability_anomalies)
            metrics_analyzed += len(availability_anomalies) if availability_anomalies else 1
            logger.info(f"Availability check: {len(availability_anomalies)} issues found")
        except Exception as e:
            logger.error(f"Failed to check node availability: {e}")

        try:
            replication_anomalies = await check_replication_status(prom_client, engine, nodes, cluster_id)
            anomalies.extend(replication_anomalies)
            metrics_analyzed += len(replication_anomalies) if replication_anomalies else 1
            logger.info(f"Replication check: {len(replication_anomalies)} issues found")
        except Exception as e:
            logger.error(f"Failed to check replication status: {e}")
    
    # ==========================================================================
    # Analyze performance metrics
    # ==========================================================================
    for metric_name, query in metrics.items():
        try:
            stats = await analyze_metric(prom_client, metric_name, query, node_filter, hours)
            
            if stats:
                metrics_analyzed += 1
                
                # Map metric to anomaly type
                type_mapping = {
                    "cpu_usage": AnomalyType.CPU_SPIKE,
                    "memory_usage": AnomalyType.MEMORY_LEAK,
                    "connections": AnomalyType.CONNECTION_SURGE,
                    "connection_utilization": AnomalyType.CONNECTION_SURGE,
                    "disk_usage": AnomalyType.DISK_PRESSURE,
                    "replication_lag": AnomalyType.REPLICATION_LAG,
                    "slow_queries": AnomalyType.SLOW_QUERIES,
                    "deadlocks": AnomalyType.DEADLOCK,
                    "lock_waiting": AnomalyType.LOCK_CONTENTION,
                    "lock_waits": AnomalyType.LOCK_CONTENTION,
                    "cache_hit_ratio": AnomalyType.CACHE_MISS,
                    "buffer_pool_hit_ratio": AnomalyType.BUFFER_POOL,
                    "wiredtiger_cache_pct": AnomalyType.BUFFER_POOL,
                    "io_read": AnomalyType.IO_BOTTLENECK,
                    "io_write": AnomalyType.IO_BOTTLENECK,
                    "memory_fragmentation": AnomalyType.MEMORY_LEAK,
                    "blocked_clients": AnomalyType.LOCK_CONTENTION,
                    "evicted_keys": AnomalyType.OOM_RISK,
                    "transactions_per_sec": AnomalyType.QUERY_RATE_SPIKE,
                    "queries_per_sec": AnomalyType.QUERY_RATE_SPIKE,
                    "commands_per_sec": AnomalyType.QUERY_RATE_SPIKE,
                    "long_running_queries": AnomalyType.SLOW_QUERIES,
                }
                
                anomaly_type = type_mapping.get(metric_name)
                threshold = THRESHOLDS.get(metric_name, {"warning": 80, "critical": 95})
                
                if anomaly_type:
                    anomaly = create_anomaly(anomaly_type, stats, threshold)
                    if anomaly:
                        anomalies.append(anomaly)
        
        except Exception as e:
            logger.warning(f"Failed to analyze metric {metric_name}: {e}")
    
    # Sort anomalies by severity
    severity_order = {Severity.CRITICAL: 0, Severity.WARNING: 1, Severity.INFO: 2}
    anomalies.sort(key=lambda a: severity_order.get(a.severity, 3))
    
    # Generate root cause analysis
    root_causes = generate_root_causes(anomalies, engine)
    
    # Generate recommendations
    recommendations = generate_recommendations(anomalies, root_causes, engine)
    
    # Calculate health score
    # Node down is extremely critical - each down node reduces score by 40
    node_down_count = sum(1 for a in anomalies if a.type in [AnomalyType.NODE_DOWN, AnomalyType.REPLICATION_BROKEN])
    # Critical count should include ALL critical anomalies (including node_down and replication_broken)
    critical_count = sum(1 for a in anomalies if a.severity == Severity.CRITICAL)
    warning_count = sum(1 for a in anomalies if a.severity == Severity.WARNING)
    # For health score calculation, we weight node_down/replication_broken more heavily
    other_critical_count = sum(1 for a in anomalies if a.severity == Severity.CRITICAL and a.type not in [AnomalyType.NODE_DOWN, AnomalyType.REPLICATION_BROKEN])
    health_score = max(0, 100 - (node_down_count * 40) - (other_critical_count * 25) - (warning_count * 10))
    
    # Generate AI summary
    ai_summary = await generate_ai_summary(anomalies, root_causes, recommendations, engine, health_score)
    
    return AnomalyReport(
        cluster_id=cluster_id,
        cluster_name=cluster.name,
        engine=engine,
        analyzed_at=datetime.now(timezone.utc).isoformat(),
        analysis_period_hours=hours,
        total_anomalies=len(anomalies),
        critical_count=critical_count,
        warning_count=warning_count,
        anomalies=anomalies,
        root_causes=root_causes,
        recommendations=recommendations,
        health_score=health_score,
        ai_summary=ai_summary,
        metrics_analyzed=metrics_analyzed
    )


@router.get("/health-score")
async def get_health_score(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get quick health score for a cluster without full analysis.
    Includes critical node availability check.
    Reflects cluster status (failed/provisioning) and Prometheus real-time data.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    cluster_status = (cluster.status or "").lower()
    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    db_nodes = [n for n in nodes if (n.role or "").lower() not in ["pgbouncer", "haproxy", "proxy", "load_balancer", "lb"]]
    node_ips = [n.ip or n.hostname for n in nodes if n.ip or n.hostname]

    # If the most recent provisioning-related job for this cluster failed, treat as failed (even if cluster.status wasn't updated)
    provisioning_job_types = ("provision", "add_replica", "add_load_balancer", "repair", "provision_replica", "add_pgbouncer")
    latest_job = (
        db.query(Job)
        .filter(Job.cluster_id == cluster_id, Job.type.in_(provisioning_job_types))
        .order_by(desc(Job.completed_at), desc(Job.created_at))
        .first()
    )
    if latest_job and latest_job.status == "failed":
        zero_components = {"cpu": 0, "memory": 0, "disk": 0, "connections": 0, "replication": 0, "availability": 0}
        return {
            "cluster_id": cluster_id,
            "cluster_name": cluster.name,
            "health_score": 0,
            "status": "critical",
            "components": zero_components,
            "down_nodes": [n.ip or n.hostname for n in db_nodes if (n.ip or n.hostname)],
            "cluster_status": "failed",
            "message": (latest_job.error_message or "Provisioning or configuration failed.")[:500],
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }

    # Real-time: reflect cluster lifecycle (no mock 100% when failed/provisioning)
    if cluster_status in ("failed", "error"):
        engine_lower = (cluster.engine or "").lower()
        # For MongoDB/ClickHouse, don't short-circuit to 0 immediately.
        # Continue to realtime Prometheus checks so Health Score can recover when exporters are already healthy.
        if not (engine_lower == "clickhouse" or "mongodb" in engine_lower):
            zero_components = {"cpu": 0, "memory": 0, "disk": 0, "connections": 0, "replication": 0, "availability": 0}
            return {
                "cluster_id": cluster_id,
                "cluster_name": cluster.name,
                "health_score": 0,
                "status": "critical",
                "components": zero_components,
                "down_nodes": [n.ip or n.hostname for n in db_nodes if (n.ip or n.hostname)],
                "cluster_status": "failed",
                "message": "Cluster provisioning failed or in error state.",
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
    if cluster_status in ("provisioning", "deleting") or not db_nodes:
        zero_components = {"cpu": 0, "memory": 0, "disk": 0, "connections": 0, "replication": 0, "availability": 0}
        return {
            "cluster_id": cluster_id,
            "cluster_name": cluster.name,
            "health_score": 0,
            "status": "provisioning" if cluster_status == "provisioning" else "pending" if not db_nodes else "deleting",
            "components": zero_components,
            "down_nodes": [],
            "cluster_status": cluster_status or "pending",
            "message": "Provisioning..." if cluster_status == "provisioning" else "No database nodes yet." if not db_nodes else "Cluster is being deleted.",
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }

    from app.services.cloud_import import cloud_reachability
    from app.services.cloud_host_metrics import node_usage, snapshot_for_cluster
    cloud_state = await asyncio.to_thread(cloud_reachability, cluster)
    if cloud_state is not None:
        reachable, cloud_message = cloud_state
        host_metrics = {"cpu": False, "memory": False, "disk": False}
        checked_at = datetime.now(timezone.utc).isoformat()
        if not reachable:
            return {
                "cluster_id": cluster_id,
                "cluster_name": cluster.name,
                "health_score": 0,
                "status": "critical",
                "components": {"cpu": 0, "memory": 0, "disk": 0, "connections": 0, "replication": 0, "availability": 0},
                "components_has_data": host_metrics,
                "down_nodes": [n.ip or n.hostname for n in db_nodes if (n.ip or n.hostname)],
                "node_count": len(db_nodes),
                "cluster_status": "failed",
                "cloud_managed": True,
                "message": cloud_message,
                "checked_at": checked_at,
            }
        primary = next(
            (n for n in db_nodes if (n.role or "").lower() in ("primary", "master", "writer")),
            db_nodes[0] if db_nodes else None,
        )
        host = (primary.hostname or primary.ip) if primary else ""
        role = (primary.role or "primary") if primary else "primary"
        snap = await asyncio.to_thread(snapshot_for_cluster, cluster, host, role)
        components = {"cpu": 0, "memory": 0, "disk": 0, "connections": 100, "replication": 100, "availability": 100}
        score = 100.0
        health_status = "healthy"
        message = cloud_message
        if snap.get("status") == "ok" and snap.get("identity"):
            rows = [
                node_usage(snap["identity"], n.hostname or n.ip or "", n.role or "")
                for n in db_nodes
            ] or [snap]
            def _avg(key: str):
                values = [row.get(key) for row in rows if row.get(key) is not None]
                return sum(values) / len(values) if values else None
            for key, headroom_key in (("cpu", "cpu_headroom"), ("memory", "memory_headroom"), ("disk", "disk_headroom")):
                headroom = _avg(headroom_key)
                if headroom is not None:
                    components[key] = round(headroom, 1)
                    host_metrics[key] = True
            scored = [100.0, 100.0, 100.0] + [components[key] for key in ("cpu", "memory", "disk") if host_metrics[key]]
            score = sum(scored) / len(scored)
            worst = min((components[key] for key in ("cpu", "memory", "disk") if host_metrics[key]), default=100)
            if worst < 5:
                health_status = "critical"
            elif worst < 20 or score < 80:
                health_status = "warning" if score >= 60 or worst >= 5 else "critical"
            message = f"{cloud_message} {snap.get('message') or ''}".strip()
            if not any(host_metrics.values()):
                message = f"{message} CloudWatch returned no recent samples."
        elif snap.get("message"):
            message = f"{cloud_message} {snap['message']}".strip()
        return {
            "cluster_id": cluster_id,
            "cluster_name": cluster.name,
            "health_score": round(score, 1),
            "status": health_status,
            "components": components,
            "components_has_data": host_metrics,
            "down_nodes": [],
            "node_count": len(db_nodes),
            "message": message,
            "host_metrics": snap.get("status") or "error",
            "cloud_managed": True,
            "cloud_provider": snap.get("cloud_provider") or (cluster.labels or {}).get("cloud_provider"),
            "checked_at": checked_at,
        }

    engine = cluster.engine.lower()
    if "postgres" in engine or "timescale" in engine:
        engine_type = "postgresql"
        db_up_metric = "pg_up"
    elif "mysql" in engine or "mariadb" in engine or "percona" in engine:
        engine_type = "mysql"
        db_up_metric = "mysql_up"  # MySQL/MariaDB/Percona: from mysqld_exporter
    elif "redis" in engine:
        engine_type = "redis"
        db_up_metric = "redis_up"
    elif "clickhouse" in engine:
        engine_type = "clickhouse"
        db_up_metric = 'up{job="clickhouse_exporter"}'  # exporter up = ClickHouse reachable
    else:
        engine_type = "unknown"
        db_up_metric = None

    from app.config import get_prometheus_url
    prometheus_url = get_prometheus_url()
    prom_client = PrometheusClient(prometheus_url)
    
    # Probe Prometheus connectivity once (so we can report "Prometheus unreachable" when score is 0)
    prometheus_reachable = False
    try:
        r = await prom_client.query("up")
        if r.get("status") == "success":
            prometheus_reachable = True
    except Exception as e:
        logger.debug(f"Prometheus connectivity probe failed: {e}")
    
    # Start with 0 so "no Prometheus data" does not show as 100%
    health_metrics = {
        "cpu": 0,
        "memory": 0,
        "disk": 0,
        "connections": 0,
        "replication": 0,
        "availability": 0
    }
    components_has_data = {"cpu": False, "memory": False, "disk": False}
    
    # Node metrics filter: try instance first (ip:9100), then cluster_id. Instance is reliable when Prometheus doesn't attach cluster_id to targets.
    cluster_id_filter = f'cluster_id="{cluster_id}"'
    # Escape dots for Prometheus RE2 (use [.] not \\.)
    node_exporter_instance_pattern = "|".join([f"{_promql_instance_regex(ip)}:9100" for ip in node_ips]) if node_ips else ""
    node_filter = "|".join([_promql_instance_regex(ip) for ip in node_ips]) if node_ips else ""
    
    down_nodes = []
    got_any_prometheus_data = False
    mysql_up_all_zero = False  # set True when targets exist but all mysql_up=0 (exporter cannot log in)
    cluster_up_data: List[Any] = []
    
    try:
        # ==========================================================================
        # CRITICAL: Check node availability first (pg_up, mysql exporter up, redis_up)
        # ==========================================================================
        if db_up_metric:
            # Prefer single cluster_id query when available (matches file_sd; works when instance query is empty)
            if cluster_id and "{" not in (db_up_metric or ""):
                try:
                    cluster_query = f'{db_up_metric}{{cluster_id="{cluster_id}"}}'
                    logger.debug(f"Health score availability: query by cluster_id: {cluster_query}")
                    cr = await prom_client.query(cluster_query)
                    if cr.get("status") == "success":
                        cluster_up_data = cr.get("data", {}).get("result", [])
                        if cluster_up_data:
                            got_any_prometheus_data = True
                except Exception as e:
                    logger.debug(f"Health score cluster_id query failed: {e}")

            # Fallback for MySQL/MariaDB/Percona: if cluster_id query returned nothing (e.g. SD not synced or different label),
            # query mysql_up without filter and match by node IPs so we still detect up nodes (same behaviour as MariaDB when SD uses cluster_id).
            if (
                db_up_metric == "mysql_up"
                and not cluster_up_data
                and node_ips
            ):
                try:
                    cr_any = await prom_client.query(db_up_metric)
                    if cr_any.get("status") == "success":
                        all_results = cr_any.get("data", {}).get("result", [])
                        # Keep only series whose instance matches one of our node IPs (or hostnames)
                        for item in all_results:
                            inst = (item.get("metric") or {}).get("instance", "")
                            base = (inst.split(":")[0] if ":" in inst else inst).strip()
                            for n in db_nodes:
                                nip = n.ip or n.hostname
                                if not nip:
                                    continue
                                if base == nip or (n.hostname and base == (n.hostname or "").strip()):
                                    cluster_up_data.append(item)
                                    got_any_prometheus_data = True
                                    break
                        if cluster_up_data:
                            logger.debug(f"Health score: using mysql_up fallback (no cluster_id), matched {len(cluster_up_data)} series by node IP/hostname")
                except Exception as e:
                    logger.debug(f"Health score mysql_up fallback query failed: {e}")

            # Fallback for ClickHouse: up{job="clickhouse_exporter"} has no cluster_id; query and match by instance (ip:9363).
            if (
                engine_type == "clickhouse"
                and not cluster_up_data
                and node_ips
            ):
                try:
                    cr_any = await prom_client.query('up{job="clickhouse_exporter"}')
                    if cr_any.get("status") == "success":
                        all_results = cr_any.get("data", {}).get("result", [])
                        for item in all_results:
                            inst = (item.get("metric") or {}).get("instance", "")
                            base = (inst.split(":")[0] if ":" in inst else inst).strip()
                            for n in db_nodes:
                                nip = n.ip or n.hostname
                                if not nip:
                                    continue
                                if base == nip or (n.hostname and base == (n.hostname or "").strip()):
                                    cluster_up_data.append(item)
                                    got_any_prometheus_data = True
                                    break
                        if cluster_up_data:
                            logger.debug(f"Health score: using clickhouse_exporter fallback, matched {len(cluster_up_data)} series by node IP/hostname")
                except Exception as e:
                    logger.debug(f"Health score clickhouse_exporter fallback query failed: {e}")

            # Detect: targets exist for this cluster_id but all mysql_up=0 (exporter cannot log in to MySQL)
            mysql_up_all_zero = (
                db_up_metric == "mysql_up"
                and cluster_up_data
                and all(
                    float((item.get("value") or [0, "0"])[1]) == 0
                    for item in cluster_up_data
                )
            )

            def _instance_matches_node(inst: str, node_ip: str, node_hostname: Optional[str]) -> bool:
                """True if Prometheus instance label refers to this node (by IP or hostname)."""
                if not inst:
                    return False
                base = inst.split(":")[0] if ":" in inst else inst
                if base == node_ip:
                    return True
                if node_hostname and (base == node_hostname or inst.startswith(node_hostname + ":")):
                    return True
                return inst == node_ip or inst.startswith(node_ip + ":")

            for node in db_nodes:
                node_ip = node.ip or node.hostname
                if not node_ip:
                    continue
                node_hostname = (node.hostname or "").strip() or None
                node_up = False
                try:
                    # 1) Use pre-fetched cluster_id result if we have it
                    if cluster_up_data:
                        for item in cluster_up_data:
                            inst = (item.get("metric") or {}).get("instance", "")
                            if _instance_matches_node(inst, node_ip, node_hostname):
                                try:
                                    val = float((item.get("value") or [0, "0"])[1])
                                except (TypeError, ValueError, IndexError):
                                    val = 0.0
                                if val == 1:
                                    node_up = True
                                break
                    # 2) Else query by instance regex (IP or hostname); RE2 uses [.] not \.
                    if not node_up:
                        ip_re = _promql_instance_regex(node_ip)
                        pattern = ip_re
                        if node_hostname:
                            hostname_re = _promql_instance_regex(node_hostname)
                            pattern = f"{ip_re}|{hostname_re}"
                        instance_part = f'instance=~"{pattern}(:.*)?"'
                        if "{" in (db_up_metric or ""):
                            # Metric already has labels (e.g. up{job="clickhouse_exporter"}): add instance to same block
                            up_query = (db_up_metric or "").rstrip("}") + f",{instance_part}}}"
                        else:
                            up_query = f'{db_up_metric}{{{instance_part}}}'
                        logger.debug(f"Health score check for {node_ip}: {up_query}")
                        up_result = await prom_client.query(up_query)
                        if up_result.get("status") == "success":
                            got_any_prometheus_data = True
                            data = up_result.get("data", {}).get("result", [])
                            for item in data:
                                inst = (item.get("metric") or {}).get("instance", "")
                                if _instance_matches_node(inst, node_ip, node_hostname):
                                    try:
                                        val = float((item.get("value") or [0, "0"])[1])
                                    except (TypeError, ValueError, IndexError):
                                        val = 0.0
                                    if val == 1:
                                        node_up = True
                                    break
                    if not node_up:
                        # Missing/zero exporter metric ≠ DB down for register-only imports.
                        # Confirm via TCP before marking the node CRITICAL.
                        db_port = _db_listen_port(engine)
                        if db_port and await _tcp_port_open(node_ip, db_port):
                            logger.info(
                                "Health score: %s has no %s=1 but TCP %s:%s open — treating as up",
                                node_ip, db_up_metric, node_ip, db_port,
                            )
                        else:
                            down_nodes.append(node_ip)
                except Exception as e:
                    logger.warning(f"Failed to check {db_up_metric} for {node_ip}: {e}")
                    db_port = _db_listen_port(engine)
                    if db_port and await _tcp_port_open(node_ip, db_port):
                        logger.info(
                            "Health score: %s metric check failed but TCP %s:%s open — treating as up",
                            node_ip, node_ip, db_port,
                        )
                    else:
                        down_nodes.append(node_ip)
            
            # Calculate availability score
            if db_nodes:
                total_db_nodes = len(db_nodes)
                up_nodes = total_db_nodes - len(down_nodes)
                health_metrics["availability"] = (up_nodes / total_db_nodes) * 100
        # No Prometheus DB-up series: fall back to TCP instead of forcing all nodes DOWN
        if db_nodes and db_up_metric and not got_any_prometheus_data:
            down_nodes = []
            db_port = _db_listen_port(engine)
            for n in db_nodes:
                nip = n.ip or n.hostname
                if not nip:
                    continue
                if db_port and await _tcp_port_open(nip, db_port):
                    continue
                down_nodes.append(nip)
            total_db_nodes = len([n for n in db_nodes if (n.ip or n.hostname)])
            if total_db_nodes > 0:
                health_metrics["availability"] = ((total_db_nodes - len(down_nodes)) / total_db_nodes) * 100
            else:
                health_metrics["availability"] = 0

        # Engines without dedicated db_up metric (e.g. MongoDB):
        # infer availability from node_exporter up status.
        if db_nodes and not db_up_metric:
            node_up_by_ip: Dict[str, bool] = {}
            try:
                cluster_up_query = f'up{{job=~"node_exporter|prometheus-node-exporter",{cluster_id_filter}}}'
                cluster_up_result = await prom_client.query(cluster_up_query)
                cluster_up_data = []
                if cluster_up_result.get("status") == "success":
                    cluster_up_data = cluster_up_result.get("data", {}).get("result", [])
                    if cluster_up_data:
                        got_any_prometheus_data = True

                def _instance_matches_node(inst: str, node_ip: str, node_hostname: Optional[str]) -> bool:
                    if not inst:
                        return False
                    base = inst.split(":")[0] if ":" in inst else inst
                    if base == node_ip:
                        return True
                    if node_hostname and (base == node_hostname or inst.startswith(node_hostname + ":")):
                        return True
                    return inst == node_ip or inst.startswith(node_ip + ":")

                for node in db_nodes:
                    node_ip = node.ip or node.hostname
                    if not node_ip:
                        continue
                    node_hostname = (node.hostname or "").strip() or None
                    node_is_up = False

                    # Try cluster_id-scoped result first
                    for item in cluster_up_data:
                        inst = (item.get("metric") or {}).get("instance", "")
                        if _instance_matches_node(inst, node_ip, node_hostname):
                            try:
                                node_is_up = float((item.get("value") or [0, "0"])[1]) == 1.0
                            except (TypeError, ValueError, IndexError):
                                node_is_up = False
                            break

                    # Fallback: query by instance regex
                    if not node_is_up:
                        ip_re = _promql_instance_regex(node_ip)
                        pattern = ip_re
                        if node_hostname:
                            hostname_re = _promql_instance_regex(node_hostname)
                            pattern = f"{ip_re}|{hostname_re}"
                        up_query = f'up{{job=~"node_exporter|prometheus-node-exporter",instance=~"{pattern}(:.*)?"}}'
                        up_result = await prom_client.query(up_query)
                        if up_result.get("status") == "success":
                            got_any_prometheus_data = True
                            data = up_result.get("data", {}).get("result", [])
                            for item in data:
                                inst = (item.get("metric") or {}).get("instance", "")
                                if _instance_matches_node(inst, node_ip, node_hostname):
                                    try:
                                        node_is_up = float((item.get("value") or [0, "0"])[1]) == 1.0
                                    except (TypeError, ValueError, IndexError):
                                        node_is_up = False
                                    break

                    node_up_by_ip[node_ip] = node_is_up

                down_nodes = [ip for ip, is_up in node_up_by_ip.items() if not is_up]
                total_db_nodes = len([n for n in db_nodes if (n.ip or n.hostname)])
                if total_db_nodes > 0:
                    up_nodes = total_db_nodes - len(down_nodes)
                    health_metrics["availability"] = (up_nodes / total_db_nodes) * 100
            except Exception as e:
                logger.warning(f"Failed node_exporter availability check for no-db-up-metric engine: {e}")

        # CPU / memory / disk: use cluster_id first (matches Prometheus UI), then instance, then query_range.
        cluster_id_queries = [
            ("cpu", f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle",{cluster_id_filter}}}[5m]))) * 100'),
            ("memory", f'avg((1 - (node_memory_MemAvailable_bytes{{{cluster_id_filter}}} / node_memory_MemTotal_bytes{{{cluster_id_filter}}})) * 100)'),
            ("disk", f'avg((1 - (node_filesystem_avail_bytes{{mountpoint="/",{cluster_id_filter}}} / node_filesystem_size_bytes{{mountpoint="/",{cluster_id_filter}}})) * 100)'),
        ]
        instance_queries = []
        if node_ips:
            instance_filter = f'instance=~"{node_exporter_instance_pattern}"'
            logger.debug("Health score node metrics: node_ips=%s instance_pattern=%s", node_ips, node_exporter_instance_pattern)
            instance_queries = [
                ("cpu", f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle",{instance_filter}}}[5m]))) * 100'),
                ("memory", f'avg((1 - (node_memory_MemAvailable_bytes{{{instance_filter}}} / node_memory_MemTotal_bytes{{{instance_filter}}})) * 100)'),
                ("disk", f'avg((1 - (node_filesystem_avail_bytes{{mountpoint="/",{instance_filter}}} / node_filesystem_size_bytes{{mountpoint="/",{instance_filter}}})) * 100)'),
            ]
        # Try cluster_id first (same query that works in Prometheus UI), then instance.
        def _parse_prom_value(res: Dict[str, Any]) -> Optional[float]:
            if not res or res.get("status") != "success":
                return None
            data = res.get("data", {}).get("result", [])
            if not data:
                return None
            r0 = data[0]
            # Instant: value = [ts, "num"]
            val = r0.get("value")
            if not val and "values" in r0:
                vals = r0.get("values") or []
                if vals:
                    val = vals[-1]
            if not val or len(val) < 2:
                return None
            try:
                v = float(val[1])
                return None if math.isnan(v) else v
            except (TypeError, ValueError, IndexError):
                return None

        for metric_name, query_tpl in cluster_id_queries:
            result = await prom_client.query(query_tpl)
            raw = _parse_prom_value(result)
            if raw is not None:
                got_any_prometheus_data = True
                if raw <= 0:
                    health_metrics[metric_name] = 100.0
                elif raw <= 1:
                    health_metrics[metric_name] = max(0.0, min(100.0, (1.0 - raw) * 100.0))
                else:
                    health_metrics[metric_name] = max(0.0, min(100.0, 100.0 - raw))
                components_has_data[metric_name] = True
                continue
            if instance_queries:
                inst_query = next((q for n, q in instance_queries if n == metric_name), None)
                if inst_query:
                    result = await prom_client.query(inst_query)
                    raw = _parse_prom_value(result)
                    if raw is not None:
                        got_any_prometheus_data = True
                        if raw <= 0:
                            health_metrics[metric_name] = 100.0
                        elif raw <= 1:
                            health_metrics[metric_name] = max(0.0, min(100.0, (1.0 - raw) * 100.0))
                        else:
                            health_metrics[metric_name] = max(0.0, min(100.0, 100.0 - raw))
                        components_has_data[metric_name] = True
                        continue
            # Fallback 2: instant kadang kosong; coba query_range (cluster_id lalu instance).
            logger.debug(
                "Health score %s: no instant result; trying query_range",
                metric_name,
            )
            end_ts = datetime.now(timezone.utc)
            start_ts = end_ts - timedelta(minutes=5)
            range_queries_to_try = [next(q for n, q in cluster_id_queries if n == metric_name)]
            if instance_queries:
                iq = next((q for n, q in instance_queries if n == metric_name), None)
                if iq:
                    range_queries_to_try.append(iq)
            for range_query in range_queries_to_try:
                try:
                    range_result = await prom_client.query_range(
                        range_query, start_ts, end_ts, step="1m"
                    )
                    if range_result.get("status") == "success":
                        res = range_result.get("data", {}).get("result", [])
                        if res and res[0].get("values"):
                            last_point = res[0]["values"][-1]
                            try:
                                raw = float(last_point[1])
                            except (TypeError, ValueError, IndexError):
                                raw = math.nan
                            if not math.isnan(raw):
                                got_any_prometheus_data = True
                                if raw <= 0:
                                    health_metrics[metric_name] = 100.0
                                elif raw <= 1:
                                    health_metrics[metric_name] = max(0.0, min(100.0, (1.0 - raw) * 100.0))
                                else:
                                    health_metrics[metric_name] = max(0.0, min(100.0, 100.0 - raw))
                                components_has_data[metric_name] = True
                                break
                except Exception as range_err:
                    logger.debug(f"Health score query_range for {metric_name}: {range_err}")
            else:
                logger.debug(f"Health score %s: query_range returned no data", metric_name)

    except Exception as e:
        logger.warning(f"Health score calculation error: {e}")
        # Prometheus unreachable or error: treat as no data so we don't show 100%
        if db_nodes and not got_any_prometheus_data:
            down_nodes = [n.ip or n.hostname for n in db_nodes if (n.ip or n.hostname)]
            health_metrics["availability"] = 0

    # Honest scoring: never invent Connections/Replication = 100.
    # Those components stay 0 (UI shows N/A) until real PromQL is wired via components_has_data.
    # Standalone / single-node clusters especially must not get a free Replication=100.

    # When all nodes are down or no data, force score 0 so we never show 100% for a failed cluster
    # "Monitoring not configured" when DB-up metric has no series for THIS cluster (common after register-only import)
    all_down = bool(db_nodes and len(down_nodes) >= len([n for n in db_nodes if (n.ip or n.hostname)]))
    monitoring_not_configured = bool(
        db_nodes
        and db_up_metric in ("mysql_up", "pg_up", "redis_up")
        and not cluster_up_data
    )
    exporter_hint = {
        "mysql_up": "mysqld_exporter (9104)",
        "pg_up": "postgres_exporter (9187)",
        "redis_up": "redis_exporter (9121)",
    }.get(db_up_metric or "", "DB exporter")

    if monitoring_not_configured and not all_down and health_metrics["availability"] > 0:
        # DB reachable (TCP / partial metrics) but exporters not scraped — amber, not "Cluster failed"
        response_cluster_status = "metrics_unavailable"
        response_message = (
            f"Monitoring not configured. Database ports are reachable but {exporter_hint} "
            "is not reporting. Install exporters (or re-import with exporters enabled) and "
            "use Sync Prometheus Targets."
        )
        overall_score = float(health_metrics["availability"])
        status = "warning"
    elif all_down or health_metrics["availability"] == 0:
        for k in health_metrics:
            health_metrics[k] = 0
        overall_score = 0.0
        status = "critical"
        # For engines without a DB up metric (MongoDB, etc.) or ClickHouse, show metrics_unavailable (amber) so
        # UI does not show red "Cluster failed" — user is guided to fix Prometheus/targets.
        no_db_up_metric = db_up_metric is None
        is_clickhouse = engine_type == "clickhouse"
        is_mongodb = "mongodb" in (cluster.engine or "").lower()
        if no_db_up_metric or is_clickhouse or monitoring_not_configured:
            response_cluster_status = "metrics_unavailable"
            if is_clickhouse:
                exporter_text = "clickhouse_exporter (9363)"
            elif is_mongodb:
                exporter_text = "mongodb_exporter (9216)"
            elif monitoring_not_configured:
                exporter_text = exporter_hint
            else:
                exporter_text = "exporter"
            response_message = (
                "Metrics unavailable. Ensure Prometheus can scrape node_exporter (9100) and "
                + exporter_text
                + " on cluster nodes. Use 'Sync Prometheus Targets' and check firewall."
            )
            if monitoring_not_configured and all_down:
                response_message = (
                    f"No {db_up_metric} metrics and database ports are not reachable from the control plane. "
                    f"Check the database service and {exporter_hint}."
                )
                response_cluster_status = "failed"
        else:
            response_cluster_status = "failed"
            if not prometheus_reachable:
                response_message = (
                    f"Backend cannot reach Prometheus at {prometheus_url}. Set PROMETHEUS_URL in control-plane .env to a URL reachable from the backend (e.g. http://127.0.0.1:9090 if Prometheus runs on the same host). See docs/PROMETHEUS_CONNECTION.md."
                )
            elif mysql_up_all_zero:
                response_message = (
                    "mysqld_exporter cannot log in to MySQL (mysql_up=0 on all nodes). Create user monitoring@localhost with the same password as in /var/lib/prometheus/.my.cnf, then restart mysqld_exporter on all nodes. See docs/GALERA_FIX_MONITORING_USER.md or run scripts/fix_galera_monitoring_user.sh."
                )
            else:
                response_message = "All nodes are down or metrics unavailable."
    else:
        # Overall score from real signals only (availability + cpu/memory/disk with data).
        # Exclude connections/replication placeholders so they cannot inflate or drag the score.
        scored_metrics = {"availability": float(health_metrics["availability"])}
        for k in ("cpu", "memory", "disk", "connections", "replication"):
            if components_has_data.get(k):
                scored_metrics[k] = float(health_metrics[k])
        if down_nodes:
            availability_weight = 0.4
            other_weight = 0.6
            other_metrics = [v for k, v in scored_metrics.items() if k != "availability"]
            other_avg = sum(other_metrics) / len(other_metrics) if other_metrics else float(health_metrics["availability"])
            overall_score = (scored_metrics["availability"] * availability_weight) + (other_avg * other_weight)
        else:
            overall_score = sum(scored_metrics.values()) / len(scored_metrics)
        # Determine status
        if down_nodes:
            status = "critical"
        elif overall_score >= 80:
            status = "healthy"
        elif overall_score >= 60:
            status = "warning"
        else:
            status = "critical"
        response_cluster_status = None
        response_message = None
        if monitoring_not_configured:
            response_cluster_status = "metrics_unavailable"
            response_message = (
                f"Monitoring not configured. Database appears up but {exporter_hint} "
                "is not reporting. Install exporters and Sync Prometheus Targets."
            )
            if not down_nodes:
                overall_score = float(health_metrics["availability"])
                status = "warning"

    # When Health Score is 0, add actionable fix hints for the UI (MySQL/Galera or ClickHouse)
    fix_hints = []
    if round(overall_score, 1) == 0 and down_nodes and ("mysql" in (cluster.engine or "").lower() or "mariadb" in (cluster.engine or "").lower() or "percona" in (cluster.engine or "").lower()):
        cid = str(cluster.id)
        fix_hints = [
            "1. Backend must reach Prometheus: set PROMETHEUS_URL in control-plane .env (e.g. http://127.0.0.1:9090). See docs/PROMETHEUS_CONNECTION.md.",
            f"2. Sync Prometheus Targets FOR THIS CLUSTER: use the 'Sync Prometheus Targets' button on this page. This writes targets with cluster_id={cid}. In Prometheus you should then see mysql_up{{cluster_id=\"{cid}\"}}.",
            "3. Ensure mysqld_exporter can log in: create user monitoring@localhost (see docs/GALERA_FIX_MONITORING_USER.md or run scripts/fix_galera_monitoring_user.sh), then restart mysqld_exporter on all nodes.",
        ]
        if mysql_up_all_zero:
            fix_hints.insert(0, "0. mysql_up=0 on all nodes: mysqld_exporter cannot log in. Run: bash scripts/fix_galera_monitoring_user.sh root@<bootstrap_ip> then restart mysqld_exporter on ALL nodes (see docs/GALERA_FIX_MONITORING_USER.md).")
        if not prometheus_reachable:
            fix_hints.insert(0, f"0. Prometheus unreachable at {prometheus_url}. Fix PROMETHEUS_URL in .env (only one line; remove duplicates) and ensure backend can reach that host:port.")
    elif round(overall_score, 1) == 0 and down_nodes and "clickhouse" in (cluster.engine or "").lower():
        fix_hints = [
            "1. Backend must reach Prometheus: set PROMETHEUS_URL in control-plane .env (e.g. http://127.0.0.1:9090).",
            "2. Sync Prometheus Targets: use the 'Sync Prometheus Targets' button so Prometheus scrapes node_exporter (9100) and clickhouse_exporter (9363) on each node.",
            "3. On each node ensure services: sudo systemctl status node_exporter clickhouse_exporter clickhouse-server.",
        ]
        if not prometheus_reachable:
            fix_hints.insert(0, f"0. Prometheus unreachable at {prometheus_url}. Set PROMETHEUS_URL in .env and ensure backend can reach it.")
    elif round(overall_score, 1) == 0 and down_nodes and "mongodb" in (cluster.engine or "").lower():
        fix_hints = [
            "1. Backend must reach Prometheus: set PROMETHEUS_URL in control-plane .env (e.g. http://127.0.0.1:9090).",
            "2. Sync Prometheus Targets: use the 'Sync Prometheus Targets' button so Prometheus scrapes node_exporter (9100) and mongodb_exporter (9216) on each node.",
            "3. On each node ensure services: sudo systemctl status prometheus-node-exporter mongodb_exporter mongod.",
        ]
        if not prometheus_reachable:
            fix_hints.insert(0, f"0. Prometheus unreachable at {prometheus_url}. Set PROMETHEUS_URL in .env and ensure backend can reach it.")

    out = {
        "cluster_id": cluster_id,
        "cluster_name": cluster.name,
        "health_score": round(overall_score, 1),
        "status": status,
        "components": health_metrics,
        "components_has_data": components_has_data,
        "down_nodes": down_nodes,
        "node_count": len(node_ips),  # CPU/Memory/Disk are avg across these nodes
        **({"cluster_status": response_cluster_status} if response_cluster_status else {}),
        **({"message": response_message} if response_message else {}),
        **({"fix_hints": fix_hints} if fix_hints else {}),
        "checked_at": datetime.now(timezone.utc).isoformat()
    }
    if round(overall_score, 1) == 0:
        out["prometheus_reachable"] = prometheus_reachable
        out["prometheus_url"] = prometheus_url
    return out


@router.get("/prometheus-check")
async def prometheus_mysql_check(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Diagnostic: check if Prometheus has mysql_up (or pg_up/redis_up) for this cluster.
    Use this to verify backend can reach Prometheus and targets are scraped.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine = (cluster.engine or "").lower()
    if "mysql" in engine or "mariadb" in engine or "percona" in engine:
        metric = "mysql_up"
    elif "postgres" in engine:
        metric = "pg_up"
    elif "redis" in engine:
        metric = "redis_up"
    elif "mongodb" in engine:
        metric = "mongodb_up"
    elif "clickhouse" in engine:
        metric = 'up{job="clickhouse_exporter"}'
    else:
        return {"cluster_id": cluster_id, "engine": engine, "message": "Unsupported engine for this check"}

    from app.config import get_prometheus_url
    prometheus_url = get_prometheus_url()
    client = PrometheusClient(prometheus_url)
    out = {"cluster_id": cluster_id, "engine": engine, "prometheus_url": prometheus_url, "metric": metric}

    try:
        # Query by cluster_id first (how file_sd labels targets)
        r = await client.query(f'{metric}{{cluster_id="{cluster_id}"}}')
        if r.get("status") == "success":
            data = r.get("data", {}).get("result", [])
            # Include value (1=up, 0=down) per instance for debugging
            instances_with_value = [{"instance": (x.get("metric") or {}).get("instance", ""), "value": float(x.get("value", [0, "0"])[1])} for x in data]
            out["by_cluster_id"] = {"status": "success", "series_count": len(data), "instances": [(x.get("metric") or {}).get("instance", "") for x in data], "instances_with_value": instances_with_value}
        else:
            out["by_cluster_id"] = {"status": r.get("status"), "error": r.get("error")}
        # Raw metric (all series)
        r2 = await client.query(metric)
        if r2.get("status") == "success":
            data2 = r2.get("data", {}).get("result", [])
            out["all_series_count"] = len(data2)
        else:
            out["all_series_count"] = 0
            out["query_error"] = r2.get("error", "unknown")
    except Exception as e:
        out["error"] = str(e)
    return out


@router.get("/realtime")
async def get_realtime_anomalies(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get real-time anomaly indicators (last 5 minutes).
    Lightweight endpoint for dashboard widgets.
    Includes critical node availability check.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine = cluster.engine.lower()
    if "postgres" in engine or "timescale" in engine:
        db_up_metric = "pg_up"
    elif "mysql" in engine or "mariadb" in engine or "percona" in engine:
        db_up_metric = "mysql_up"  # MySQL/MariaDB/Percona (from mysqld_exporter)
    elif "redis" in engine:
        db_up_metric = "redis_up"
    else:
        db_up_metric = None
    
    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    node_ips = [n.ip or n.hostname for n in nodes if n.ip or n.hostname]
    
    # Filter out non-database nodes
    db_nodes = [n for n in nodes if (n.role or "").lower() not in ["pgbouncer", "haproxy", "proxy", "load_balancer", "lb"]]
    
    from app.config import get_prometheus_url
    prometheus_url = get_prometheus_url()
    prom_client = PrometheusClient(prometheus_url)
    
    node_filter = "|".join([_promql_instance_regex(ip) for ip in node_ips]) if node_ips else ""
    
    alerts = []

    from app.services.cloud_import import cloud_reachability
    from app.services.cloud_host_metrics import snapshot_for_cluster
    cloud_state = await asyncio.to_thread(cloud_reachability, cluster)
    if cloud_state is not None:
        reachable, cloud_message = cloud_state
        if not reachable:
            alerts.append({
                "type": "node_down",
                "description": cloud_message,
                "severity": "critical",
                "node": node_ips[0] if node_ips else None,
                "role": "PRIMARY",
            })
        else:
            primary = next(
                (n for n in db_nodes if (n.role or "").lower() in ("primary", "master", "writer")),
                db_nodes[0] if db_nodes else None,
            )
            host = (primary.hostname or primary.ip) if primary else ""
            role = (primary.role or "primary") if primary else "primary"
            snap = await asyncio.to_thread(snapshot_for_cluster, cluster, host, role)
            if snap.get("status") == "ok":
                checks = (
                    ("cpu_used", "cpu_spike", "CPU"),
                    ("memory_used", "memory_leak", "Memory"),
                )
                if snap.get("storage_kind") == "rds_allocated":
                    checks = checks + (("disk_used", "disk_pressure", "Disk"),)
                for key, alert_type, label in checks:
                    used = snap.get(key)
                    if used is None:
                        continue
                    if used >= 95:
                        severity = "critical"
                    elif used >= 80:
                        severity = "warning"
                    else:
                        continue
                    alerts.append({
                        "type": alert_type,
                        "description": f"CloudWatch {label} is {used:.0f}% used.",
                        "severity": severity,
                        "node": host or None,
                        "role": role,
                    })
                lags = [
                    float(item["replica_lag_ms"])
                    for item in (snap.get("identity") or {}).get("instances") or []
                    if item.get("replica_lag_ms") is not None and not item.get("writer")
                ]
                if lags:
                    lag_ms = max(lags)
                    if lag_ms >= 5000:
                        alerts.append({
                            "type": "replication_lag",
                            "description": f"Replica lag is {lag_ms:.0f} ms.",
                            "severity": "critical",
                            "node": host or None,
                            "role": "replica",
                        })
                    elif lag_ms >= 1000:
                        alerts.append({
                            "type": "replication_lag",
                            "description": f"Replica lag is {lag_ms:.0f} ms.",
                            "severity": "warning",
                            "node": host or None,
                            "role": "replica",
                        })
            elif snap.get("status") == "error" and snap.get("message"):
                alerts.append({
                    "type": "monitoring_gap",
                    "description": snap["message"],
                    "severity": "warning",
                    "node": host or None,
                    "role": role,
                })
        return {
            "cluster_id": cluster_id,
            "alerts": alerts,
            "alert_count": len(alerts),
            "has_critical": any(item.get("severity") == "critical" for item in alerts),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
    
    # ==========================================================================
    # CRITICAL: Check node availability first (most important)
    # ==========================================================================
    if db_up_metric:
        # Prefer single cluster_id query (same as health score; works when instance query is empty)
        cluster_up_data = []
        if cluster_id and "{" not in (db_up_metric or ""):
            try:
                cr = await prom_client.query(f'{db_up_metric}{{cluster_id="{cluster_id}"}}')
                if cr.get("status") == "success":
                    cluster_up_data = cr.get("data", {}).get("result", [])
            except Exception:
                pass

        # Fallback for MySQL/MariaDB/Percona: if no series with cluster_id, query mysql_up and match by node IP (same as health-score)
        if db_up_metric == "mysql_up" and not cluster_up_data and db_nodes:
            try:
                cr_any = await prom_client.query(db_up_metric)
                if cr_any.get("status") == "success":
                    all_results = cr_any.get("data", {}).get("result", [])
                    for item in all_results:
                        inst = (item.get("metric") or {}).get("instance", "")
                        base = (inst.split(":")[0] if ":" in inst else inst).strip()
                        for n in db_nodes:
                            nip = n.ip or n.hostname
                            if not nip:
                                continue
                            if base == nip or (n.hostname and base == (n.hostname or "").strip()):
                                cluster_up_data.append(item)
                                break
            except Exception:
                pass

        # MySQL/MariaDB/Percona with zero mysql_up series: monitoring not configured
        monitoring_not_configured = (
            ("mysql" in engine or "mariadb" in engine or "percona" in engine)
            and not cluster_up_data
            and db_up_metric == "mysql_up"
        )
        if monitoring_not_configured:
            alerts.append({
                "type": "monitoring_not_configured",
                "description": "Monitoring not configured. Install mysqld_exporter on all nodes and sync Prometheus service discovery (re-run provision or use Sync Prometheus SD).",
                "severity": "critical",
                "node": None,
                "role": None
            })

        def _inst_matches(inst: str, n_ip: str, n_host: Optional[str]) -> bool:
            if not inst:
                return False
            base = inst.split(":")[0] if ":" in inst else inst
            if base == n_ip or inst.startswith(n_ip + ":"):
                return True
            if n_host and (base == n_host or inst.startswith(n_host + ":")):
                return True
            return False

        def _parse_value(item: Dict[str, Any]) -> Optional[float]:
            """Safely parse Prometheus instant value from result item. Returns None on any error."""
            try:
                val = item.get("value")
                if not val or not isinstance(val, (list, tuple)) or len(val) < 2:
                    return None
                return float(val[1])
            except (TypeError, ValueError, IndexError):
                return None

        for node in db_nodes:
            node_ip = node.ip or node.hostname
            if not node_ip:
                continue
            node_hostname = (node.hostname or "").strip() or None
            node_up = False
            err_msg: Optional[str] = None
            try:
                if cluster_up_data:
                    for item in cluster_up_data:
                        inst = (item.get("metric") or {}).get("instance", "")
                        if _inst_matches(inst, node_ip, node_hostname):
                            v = _parse_value(item)
                            if v is not None and v == 1:
                                node_up = True
                            break
                if not node_up:
                    ip_re = _promql_instance_regex(node_ip)
                    pattern = ip_re
                    if node_hostname and node_hostname != node_ip:
                        hostname_re = _promql_instance_regex(node_hostname)
                        pattern = f"{ip_re}|{hostname_re}"
                    up_query = f'{db_up_metric}{{instance=~"{pattern}(:.*)?"}}'
                    up_result = await prom_client.query(up_query)
                    if up_result.get("status") == "success":
                        data = up_result.get("data", {}).get("result", [])
                        for item in data:
                            inst = (item.get("metric") or {}).get("instance", "")
                            if _inst_matches(inst, node_ip, node_hostname):
                                v = _parse_value(item)
                                if v is not None and v == 1:
                                    node_up = True
                                break
                if not node_up and not monitoring_not_configured:
                    node_role = (node.role or "unknown").upper()
                    db_port = _db_listen_port(engine)
                    tcp_ok = bool(db_port and await _tcp_port_open(node_ip, db_port))
                    if tcp_ok:
                        alerts.append({
                            "type": "monitoring_gap",
                            "description": (
                                f"No healthy {db_up_metric} for {node_ip} ({node_role}), "
                                f"but port {db_port} is open — exporter cannot see the database"
                            ),
                            "severity": "warning",
                            "node": node_ip,
                            "role": node_role,
                        })
                    else:
                        desc = f"CRITICAL: MySQL service DOWN on {node_ip} ({node_role}) - mysql_up metric not available" if ("mysql" in engine or "mariadb" in engine or "percona" in engine) else f"CRITICAL: Database DOWN on {node_ip} ({node_role})"
                        alerts.append({
                            "type": "node_down",
                            "description": desc,
                            "severity": "critical",
                            "node": node_ip,
                            "role": node_role
                        })
            except Exception as e:
                err_msg = str(e)[:220]
                logger.warning(f"Node availability check failed for {node_ip}: {e}")
                node_role = (node.role or "unknown").upper()
                desc = f"CRITICAL: Database check failed on {node_ip} ({node_role})"
                if err_msg:
                    desc += f" — {err_msg}"
                alerts.append({
                    "type": "node_down",
                    "description": desc,
                    "severity": "critical",
                    "node": node_ip,
                    "role": node_role
                })
    
    # Quick anomaly checks for resource usage.
    # For rate-based (CPU): only show alert if *current* (1m) is still high, so status updates when CPU drops.
    # For instant (memory/disk): show when above threshold.
    checks = [
        ("cpu_high", f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle",instance=~"{node_filter}.*"}}[5m]))) * 100 > 80', "High CPU usage", f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle",instance=~"{node_filter}.*"}}[1m]))) * 100 > 80'),
        ("memory_high", f'(1 - (node_memory_MemAvailable_bytes{{instance=~"{node_filter}.*"}} / node_memory_MemTotal_bytes{{instance=~"{node_filter}.*"}})) * 100 > 85', "High memory usage", None),
        ("disk_high", f'(1 - (node_filesystem_avail_bytes{{mountpoint="/",instance=~"{node_filter}.*"}} / node_filesystem_size_bytes{{mountpoint="/",instance=~"{node_filter}.*"}})) * 100 > 85', "High disk usage", None),
    ]
    
    for item in checks:
        check_name = item[0]
        query = item[1]
        description = item[2]
        resolved_query = item[3] if len(item) > 3 else None  # if current (1m) below threshold, don't show
        try:
            result = await prom_client.query(query)
            if result.get("status") != "success" or not result.get("data", {}).get("result"):
                continue
            value = float(result["data"]["result"][0]["value"][1])
            if value <= 0:
                continue
            # For CPU: only show if "current" (1m) is still high, so alert clears when CPU drops
            if resolved_query:
                try:
                    res = await prom_client.query(resolved_query)
                    if res.get("status") == "success" and res.get("data", {}).get("result"):
                        current_val = float(res["data"]["result"][0]["value"][1])
                        if current_val <= 0:  # 1m rate already below threshold
                            continue
                except Exception:
                    pass
            alerts.append({
                "type": check_name,
                "description": description,
                "severity": "warning" if "85" in query else "critical"
            })
        except Exception as e:
            logger.debug(f"Realtime check {check_name} failed: {e}")
    
    # Sort alerts by severity (critical first)
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    alerts.sort(key=lambda a: severity_order.get(a.get("severity", "info"), 3))
    
    return {
        "cluster_id": cluster_id,
        "alerts": alerts,
        "alert_count": len(alerts),
        "has_critical": any(a.get("severity") == "critical" for a in alerts),
        "checked_at": datetime.now(timezone.utc).isoformat()
    }


@router.post("/acknowledge/{anomaly_id}")
async def acknowledge_anomaly(
    cluster_id: str,
    anomaly_id: str,
    note: str = Body(None, description="Optional note for acknowledgment"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Acknowledge an anomaly (for tracking purposes).
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # In a production system, this would store the acknowledgment in the database
    # For now, we just return success
    return {
        "success": True,
        "anomaly_id": anomaly_id,
        "acknowledged_at": datetime.now(timezone.utc).isoformat(),
        "note": note,
        "message": "Anomaly acknowledged"
    }
