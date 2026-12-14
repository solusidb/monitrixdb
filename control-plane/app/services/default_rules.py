"""
Default Analysis Rules

Pre-configured rules for common database health checks.
These rules are seeded into the database on first startup.
"""

from typing import List, Dict, Any

# PostgreSQL Default Rules
POSTGRESQL_RULES: List[Dict[str, Any]] = [
    # ==========================================================================
    # PERFORMANCE RULES
    # ==========================================================================
    {
        "name": "High Cache Miss Rate",
        "description": "Database cache hit ratio is below optimal threshold, causing more disk I/O",
        "category": "performance",
        "severity": "warning",
        "engine": "postgresql",
        "metric_name": "pg_stat_database_blks_hit",
        "metric_query": "100 * (avg(dbone:pg:cache_hit_ratio) or (sum(rate(pg_stat_database_blks_hit[5m])) / (sum(rate(pg_stat_database_blks_hit[5m])) + sum(rate(pg_stat_database_blks_read[5m])) + 1e-9)))",
        "condition_operator": "<",
        "threshold_value": 95.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Cache hit ratio is {current_value}% (should be > {threshold}%). Consider increasing shared_buffers from current value to {recommended}.",
        "recommended_formula": "min({current_value} * 1.5, 99)",
        "action_items": [
            "Review shared_buffers setting",
            "Check work_mem for complex queries",
            "Analyze query patterns for optimization"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Go to Configuration → PostgreSQL Settings",
            "Increase shared_buffers parameter",
            "Apply changes during maintenance window"
        ],
        "priority": 10
    },
    {
        "name": "Low Cache Hit Ratio Critical",
        "description": "Cache hit ratio is critically low, severe performance impact expected",
        "category": "performance",
        "severity": "critical",
        "engine": "postgresql",
        "metric_name": "pg_stat_database_blks_hit",
        "metric_query": "100 * (avg(dbone:pg:cache_hit_ratio) or (sum(rate(pg_stat_database_blks_hit[5m])) / (sum(rate(pg_stat_database_blks_hit[5m])) + sum(rate(pg_stat_database_blks_read[5m])) + 1e-9)))",
        "condition_operator": "<",
        "threshold_value": 85.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "⚠️ CRITICAL: Cache hit ratio is only {current_value}%. Immediate action required to prevent severe performance degradation.",
        "recommended_formula": None,
        "action_items": [
            "Immediately increase shared_buffers",
            "Review and optimize high-impact queries",
            "Consider adding memory to server"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Go to Configuration → PostgreSQL Settings",
            "Double shared_buffers value",
            "Apply changes immediately (requires restart)"
        ],
        "priority": 1
    },
    
    # ==========================================================================
    # CONNECTION RULES
    # ==========================================================================
    {
        "name": "High Connection Usage",
        "description": "Connection pool usage is high, may cause connection exhaustion",
        "category": "connections",
        "severity": "warning",
        "engine": "postgresql",
        "metric_name": "pg_stat_activity_count",
        "metric_query": "100 * sum(pg_stat_activity_count) / pg_settings_max_connections",
        "condition_operator": ">",
        "threshold_value": 80.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Connection usage is at {current_value}% of max_connections. Consider increasing max_connections or implementing connection pooling.",
        "recommended_formula": "{current_value} * 1.5",
        "action_items": [
            "Review current max_connections setting",
            "Implement PgBouncer if not already",
            "Identify connection-leaking applications"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check current connections in Metrics tab",
            "Go to Actions → Add PgBouncer",
            "Or increase max_connections in Configuration"
        ],
        "priority": 20
    },
    {
        "name": "Connection Near Exhaustion",
        "description": "Connection pool is nearly exhausted, new connections may fail",
        "category": "connections",
        "severity": "critical",
        "engine": "postgresql",
        "metric_name": "pg_stat_activity_count",
        "metric_query": "100 * sum(pg_stat_activity_count) / pg_settings_max_connections",
        "condition_operator": ">",
        "threshold_value": 95.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "⚠️ CRITICAL: {current_value}% of connections used! Applications may fail to connect.",
        "recommended_formula": None,
        "action_items": [
            "Immediately identify and terminate idle connections",
            "Scale up max_connections if possible",
            "Deploy connection pooler urgently"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Go to Connections tab → Terminate idle connections",
            "Add PgBouncer via Actions menu"
        ],
        "priority": 2
    },
    {
        "name": "Too Many Idle Connections",
        "description": "High number of idle connections wasting resources",
        "category": "connections",
        "severity": "info",
        "engine": "postgresql",
        "metric_name": "pg_stat_activity_count",
        "metric_query": "pg_stat_activity_count{state='idle'}",
        "condition_operator": ">",
        "threshold_value": 50.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "{current_value} idle connections detected. Consider implementing connection pooling or setting idle_session_timeout.",
        "recommended_formula": None,
        "action_items": [
            "Review application connection pooling settings",
            "Consider adding idle_session_timeout",
            "Implement PgBouncer for connection pooling"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Review Connections tab for idle sessions",
            "Configure idle_session_timeout in Settings"
        ],
        "priority": 50
    },
    
    # ==========================================================================
    # REPLICATION RULES
    # ==========================================================================
    {
        "name": "High Replication Lag",
        "description": "Replication lag is too high, replicas may serve stale data",
        "category": "replication",
        "severity": "warning",
        "engine": "postgresql",
        "metric_name": "pg_replication_lag_seconds",
        "metric_query": "(max(dbone:pg:replication_lag_seconds) or max(pg_replication_lag_seconds) or max(pg_replication_lag))",
        "condition_operator": ">",
        "threshold_value": 30.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Replication lag is {current_value}s (threshold: {threshold}s). Investigate network, disk I/O, or heavy write load.",
        "recommended_formula": None,
        "action_items": [
            "Check network latency between primary and replica",
            "Review disk I/O on replica",
            "Check for long-running transactions on primary"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Replication tab for lag details",
            "Review Metrics for I/O bottlenecks"
        ],
        "priority": 15
    },
    {
        "name": "Critical Replication Lag",
        "description": "Replication lag is critically high, data consistency at risk",
        "category": "replication",
        "severity": "critical",
        "engine": "postgresql",
        "metric_name": "pg_replication_lag_seconds",
        "metric_query": "(max(dbone:pg:replication_lag_seconds) or max(pg_replication_lag_seconds) or max(pg_replication_lag))",
        "condition_operator": ">",
        "threshold_value": 300.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "⚠️ CRITICAL: Replication lag is {current_value}s! Data consistency at risk. Immediate investigation required.",
        "recommended_formula": None,
        "action_items": [
            "Check if replica is still connected",
            "Review WAL shipping status",
            "Consider rebuilding replica if lag doesn't recover"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Nodes tab for replica status",
            "Review Replication tab for WAL position"
        ],
        "priority": 3
    },
    
    # ==========================================================================
    # STORAGE RULES
    # ==========================================================================
    {
        "name": "High Disk Usage",
        "description": "Disk usage is high, may run out of space soon",
        "category": "storage",
        "severity": "warning",
        "engine": "postgresql",
        "metric_name": "node_filesystem_avail_bytes",
        "metric_query": "100 - (100 * node_filesystem_avail_bytes{mountpoint='/var/lib/postgresql'} / node_filesystem_size_bytes{mountpoint='/var/lib/postgresql'})",
        "condition_operator": ">",
        "threshold_value": 80.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Disk usage is at {current_value}%. Plan for storage expansion or cleanup.",
        "recommended_formula": None,
        "action_items": [
            "Review and archive old data",
            "Run VACUUM FULL on bloated tables",
            "Plan storage expansion"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Metrics → Storage",
            "Go to Maintenance → Run VACUUM",
            "Or Actions → Resize Storage"
        ],
        "priority": 25
    },
    {
        "name": "Critical Disk Space",
        "description": "Disk space is critically low, database may halt",
        "category": "storage",
        "severity": "critical",
        "engine": "postgresql",
        "metric_name": "node_filesystem_avail_bytes",
        "metric_query": "100 - (100 * node_filesystem_avail_bytes{mountpoint='/var/lib/postgresql'} / node_filesystem_size_bytes{mountpoint='/var/lib/postgresql'})",
        "condition_operator": ">",
        "threshold_value": 95.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "⚠️ CRITICAL: Disk usage at {current_value}%! Database may halt if storage is exhausted.",
        "recommended_formula": None,
        "action_items": [
            "Immediately free up space",
            "Delete old backups if safe",
            "Emergency storage expansion"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Backups → Delete old backups",
            "Actions → Resize Storage (urgent)"
        ],
        "priority": 4
    },
    
    # ==========================================================================
    # MAINTENANCE RULES
    # ==========================================================================
    {
        "name": "High Dead Tuple Ratio",
        "description": "Too many dead tuples, vacuum not keeping up",
        "category": "maintenance",
        "severity": "warning",
        "engine": "postgresql",
        "metric_name": "pg_stat_user_tables_n_dead_tup",
        "metric_query": "100 * sum(pg_stat_user_tables_n_dead_tup) / (sum(pg_stat_user_tables_n_live_tup) + sum(pg_stat_user_tables_n_dead_tup) + 1)",
        "condition_operator": ">",
        "threshold_value": 10.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Dead tuple ratio is {current_value}% (threshold: {threshold}%). Autovacuum may need tuning.",
        "recommended_formula": None,
        "action_items": [
            "Review autovacuum settings",
            "Consider manual VACUUM on bloated tables",
            "Check for long-running transactions blocking vacuum"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Go to Maintenance → Table Health",
            "Run VACUUM ANALYZE on affected tables"
        ],
        "priority": 30
    },
    {
        "name": "Transaction Wraparound Risk",
        "description": "Transaction ID usage is high, wraparound protection may kick in",
        "category": "maintenance",
        "severity": "critical",
        "engine": "postgresql",
        "metric_name": "pg_stat_database_xact_commit",
        "metric_query": "age(pg_database.datfrozenxid)",
        "condition_operator": ">",
        "threshold_value": 1500000000.0,
        "time_window": "5m",
        "aggregation": "max",
        "recommendation_template": "⚠️ CRITICAL: Transaction ID age is {current_value}. Aggressive VACUUM needed to prevent wraparound shutdown.",
        "recommended_formula": None,
        "action_items": [
            "Run VACUUM FREEZE on all databases",
            "Check for tables preventing vacuum progress",
            "Review prepared transactions"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Go to Maintenance → Run VACUUM FREEZE",
            "Monitor progress in Tasks"
        ],
        "priority": 5
    },
    
    # ==========================================================================
    # MEMORY RULES
    # ==========================================================================
    {
        "name": "High Memory Usage",
        "description": "Memory usage is high on the database server",
        "category": "memory",
        "severity": "warning",
        "engine": "postgresql",
        "metric_name": "node_memory_MemAvailable_bytes",
        "metric_query": "100 - (100 * node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)",
        "condition_operator": ">",
        "threshold_value": 85.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Memory usage is at {current_value}%. Consider reducing work_mem or adding more RAM.",
        "recommended_formula": None,
        "action_items": [
            "Review work_mem and maintenance_work_mem settings",
            "Check for memory-intensive queries",
            "Consider adding RAM to server"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Metrics → Memory",
            "Review Configuration → Memory settings"
        ],
        "priority": 35
    },
    {
        "name": "OOM Risk",
        "description": "Memory usage is critically high, OOM killer may trigger",
        "category": "memory",
        "severity": "critical",
        "engine": "postgresql",
        "metric_name": "node_memory_MemAvailable_bytes",
        "metric_query": "100 - (100 * node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)",
        "condition_operator": ">",
        "threshold_value": 95.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "⚠️ CRITICAL: Memory usage at {current_value}%! Risk of OOM killer terminating PostgreSQL.",
        "recommended_formula": None,
        "action_items": [
            "Identify and terminate memory-heavy queries",
            "Reduce work_mem immediately",
            "Consider emergency restart with lower memory settings"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Go to Query Monitor → Kill heavy queries",
            "Reduce memory parameters in Configuration"
        ],
        "priority": 6
    }
]


# MySQL/MariaDB Default Rules
MYSQL_RULES: List[Dict[str, Any]] = [
    {
        "name": "MySQL High Buffer Pool Miss Rate",
        "description": "InnoDB buffer pool hit ratio is low",
        "category": "performance",
        "severity": "warning",
        "engine": "mysql",
        "metric_name": "mysql_global_status_innodb_buffer_pool_read_requests",
        "metric_query": "100 * mysql_global_status_innodb_buffer_pool_reads / mysql_global_status_innodb_buffer_pool_read_requests",
        "condition_operator": ">",
        "threshold_value": 5.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Buffer pool miss rate is {current_value}%. Consider increasing innodb_buffer_pool_size.",
        "recommended_formula": None,
        "action_items": [
            "Increase innodb_buffer_pool_size",
            "Review query patterns",
            "Check for table scans"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Go to Configuration → MySQL Settings",
            "Increase innodb_buffer_pool_size"
        ],
        "priority": 10
    },
    {
        "name": "MySQL High Connection Usage",
        "description": "MySQL connection usage is high",
        "category": "connections",
        "severity": "warning",
        "engine": "mysql",
        "metric_name": "mysql_global_status_threads_connected",
        "metric_query": "100 * mysql_global_status_threads_connected / mysql_global_variables_max_connections",
        "condition_operator": ">",
        "threshold_value": 80.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Connection usage is at {current_value}% of max_connections.",
        "recommended_formula": "{current_value} * 1.5",
        "action_items": [
            "Review max_connections setting",
            "Implement connection pooling",
            "Check for connection leaks"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Connections in Metrics tab",
            "Adjust max_connections in Configuration"
        ],
        "priority": 20
    },
    {
        "name": "Galera Cluster Not Synced",
        "description": "Galera node is not in synced state",
        "category": "replication",
        "severity": "critical",
        "engine": "mysql",
        "metric_name": "mysql_galera_variables_wsrep_ready",
        "metric_query": "mysql_galera_variables_wsrep_ready",
        "condition_operator": "<",
        "threshold_value": 1.0,
        "time_window": "1m",
        "aggregation": "min",
        "recommendation_template": "⚠️ CRITICAL: Galera node is not ready (wsrep_ready={current_value}). Node may be desynced.",
        "recommended_formula": None,
        "action_items": [
            "Check Galera cluster status",
            "Review node logs for SST issues",
            "Consider rejoining node to cluster"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Nodes tab for cluster status",
            "Review node logs in Logs tab"
        ],
        "priority": 1
    }
]


# ClickHouse Default Rules (node_exporter + up{job="clickhouse_exporter"})
CLICKHOUSE_RULES: List[Dict[str, Any]] = [
    {
        "name": "ClickHouse Node High CPU",
        "description": "Node CPU usage is high (affects ClickHouse performance)",
        "category": "performance",
        "severity": "warning",
        "engine": "clickhouse",
        "metric_name": "node_cpu_seconds_total",
        "metric_query": "(1 - avg(rate(node_cpu_seconds_total{mode=\"idle\"}[5m])) by (instance)) * 100",
        "condition_operator": ">",
        "threshold_value": 80.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Node CPU usage is at {current_value}%. Consider optimizing heavy queries or adding nodes.",
        "recommended_formula": None,
        "action_items": [
            "Review slow queries in system.query_log",
            "Consider scaling out or optimizing workload",
            "Check for background merges (system.merges)"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your ClickHouse cluster",
            "Go to Query Monitor to identify heavy queries",
            "Use Tuning panel to review merge and memory settings"
        ],
        "priority": 15
    },
    {
        "name": "ClickHouse Node High Memory",
        "description": "Node memory usage is high (OOM risk for ClickHouse)",
        "category": "memory",
        "severity": "warning",
        "engine": "clickhouse",
        "metric_name": "node_memory_MemAvailable_bytes",
        "metric_query": "100 - (100 * node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)",
        "condition_operator": ">",
        "threshold_value": 85.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Node memory usage is at {current_value}%. ClickHouse may be at OOM risk.",
        "recommended_formula": None,
        "action_items": [
            "Review max_server_memory_usage and related settings",
            "Check system.merges and system.mutations",
            "Consider reducing query concurrency or adding memory"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your ClickHouse cluster",
            "Go to Tuning panel → review memory settings",
            "Check Operations for running merges/mutations"
        ],
        "priority": 10
    },
    {
        "name": "ClickHouse Node Disk Space Low",
        "description": "Node disk space is low (risk of write failures)",
        "category": "storage",
        "severity": "warning",
        "engine": "clickhouse",
        "metric_name": "node_filesystem_avail_bytes",
        "metric_query": "100 * (node_filesystem_avail_bytes{mountpoint=\"/\"} / node_filesystem_size_bytes{mountpoint=\"/\"})",
        "condition_operator": "<",
        "threshold_value": 20.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Free disk space is {current_value}%. Below 20% risks write failures and merge issues.",
        "recommended_formula": None,
        "action_items": [
            "Free disk space or extend volume",
            "Consider TTL/compression to reduce data size",
            "Review system.parts for large parts"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your ClickHouse cluster",
            "Go to Tuning → table storage (system.parts)",
            "Add TTL or drop old data; extend disk if needed"
        ],
        "priority": 5
    },
    {
        "name": "ClickHouse Exporter Down",
        "description": "At least one ClickHouse exporter is not reachable (cluster-wide)",
        "category": "maintenance",
        "severity": "critical",
        "engine": "clickhouse",
        "metric_name": "up",
        "metric_query": "min(up{job=\"clickhouse_exporter\"})",
        "condition_operator": "<",
        "threshold_value": 1.0,
        "time_window": "2m",
        "aggregation": "min",
        "recommendation_template": "ClickHouse exporter is down (value={current_value}). Monitoring and health score will be affected.",
        "recommended_formula": None,
        "action_items": [
            "Restart clickhouse_exporter: sudo systemctl restart clickhouse_exporter",
            "Ensure ClickHouse HTTP port (8123) is reachable from exporter",
            "Sync Prometheus targets after fixing"
        ],
        "dbone_steps": [
            "SSH to node and run: sudo systemctl status clickhouse_exporter clickhouse-server",
            "Restart clickhouse_exporter; use Sync Prometheus Targets in cluster page"
        ],
        "priority": 1
    },
    {
        "name": "ClickHouse High Connection Count",
        "description": "ClickHouse has many open TCP connections",
        "category": "connections",
        "severity": "warning",
        "engine": "clickhouse",
        "metric_name": "ClickHouseMetrics_TCPConnection",
        "metric_query": "ClickHouseMetrics_TCPConnection",
        "condition_operator": ">",
        "threshold_value": 500.0,
        "time_window": "5m",
        "aggregation": "max",
        "recommendation_template": "ClickHouse has {current_value} TCP connections.",
        "recommended_formula": None,
        "action_items": ["Review client pooling", "Check max_connections and query concurrency"],
        "dbone_steps": ["Open the cluster Query Monitor", "Review connection settings"],
        "priority": 12
    },
    {
        "name": "ClickHouse Replica Delay",
        "description": "A ClickHouse replica is behind",
        "category": "replication",
        "severity": "warning",
        "engine": "clickhouse",
        "metric_name": "ClickHouseAsyncMetrics_ReplicasMaxAbsoluteDelay",
        "metric_query": "max(ClickHouseAsyncMetrics_ReplicasMaxAbsoluteDelay)",
        "condition_operator": ">",
        "threshold_value": 30.0,
        "time_window": "5m",
        "aggregation": "max",
        "recommendation_template": "Replica delay is {current_value} seconds.",
        "recommended_formula": None,
        "action_items": ["Check system.replicas", "Look for stuck fetches or disk saturation"],
        "dbone_steps": ["Open Nodes", "Review replication delay"],
        "priority": 8
    },
]

# Redis Default Rules
REDIS_RULES: List[Dict[str, Any]] = [
    {
        "name": "Redis High Memory Usage",
        "description": "Redis memory usage is high",
        "category": "memory",
        "severity": "warning",
        "engine": "redis",
        "metric_name": "redis_memory_used_bytes",
        "metric_query": "100 * redis_memory_used_bytes / redis_config_maxmemory",
        "condition_operator": ">",
        "threshold_value": 80.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Redis memory usage is at {current_value}%. May trigger eviction policy.",
        "recommended_formula": None,
        "action_items": [
            "Review maxmemory setting",
            "Check eviction policy",
            "Consider scaling Redis"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Memory in Metrics tab",
            "Adjust maxmemory in Configuration"
        ],
        "priority": 15
    },
    {
        "name": "Redis High Connection Count",
        "description": "Redis connection count is high",
        "category": "connections",
        "severity": "warning",
        "engine": "redis",
        "metric_name": "redis_connected_clients",
        "metric_query": "redis_connected_clients",
        "condition_operator": ">",
        "threshold_value": 1000.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "Redis has {current_value} connected clients. May impact performance.",
        "recommended_formula": None,
        "action_items": [
            "Review client connection patterns",
            "Check maxclients setting",
            "Implement connection pooling in clients"
        ],
        "dbone_steps": [
            "Navigate to Clusters → Select your cluster",
            "Check Connections in Metrics tab",
            "Review client applications"
        ],
        "priority": 25
    }
]


def get_all_default_rules() -> List[Dict[str, Any]]:
    """Get all default rules for seeding"""
    return POSTGRESQL_RULES + MYSQL_RULES + REDIS_RULES + CLICKHOUSE_RULES + MONGODB_RULES


def get_rules_by_engine(engine: str) -> List[Dict[str, Any]]:
    """Get default rules for a specific engine"""
    if engine == "postgresql":
        return POSTGRESQL_RULES
    elif engine in ["mysql", "mariadb"]:
        return MYSQL_RULES
    elif engine == "redis":
        return REDIS_RULES
    elif engine == "clickhouse":
        return CLICKHOUSE_RULES
    elif "mongo" in (engine or ""):
        return MONGODB_RULES
    else:
        return []


MONGODB_RULES: List[Dict[str, Any]] = [
    {
        "name": "MongoDB Connection Saturation",
        "description": "Current connections are a large share of the connection budget",
        "category": "connections",
        "severity": "warning",
        "engine": "mongodb",
        "metric_name": "mongodb_ss_connections",
        "metric_query": '100 * mongodb_ss_connections{conn_type="current"} / (mongodb_ss_connections{conn_type="current"} + mongodb_ss_connections{conn_type="available"} + 0.001)',
        "condition_operator": ">",
        "threshold_value": 70.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "MongoDB is using {current_value}% of its connection budget.",
        "recommended_formula": None,
        "action_items": ["Review client pools", "Check maxIncomingConnections"],
        "dbone_steps": ["Open the cluster", "Review current versus available connections"],
        "priority": 12,
    },
    {
        "name": "MongoDB WiredTiger Cache Pressure",
        "description": "WiredTiger cache is close to its configured maximum",
        "category": "memory",
        "severity": "warning",
        "engine": "mongodb",
        "metric_name": "mongodb_ss_wt_cache_bytes_currently_in_the_cache",
        "metric_query": "100 * mongodb_ss_wt_cache_bytes_currently_in_the_cache / (mongodb_ss_wt_cache_maximum_bytes_configured + 0.001)",
        "condition_operator": ">",
        "threshold_value": 85.0,
        "time_window": "5m",
        "aggregation": "avg",
        "recommendation_template": "WiredTiger cache is {current_value}% full.",
        "recommended_formula": None,
        "action_items": ["Review cacheSizeGB against free RAM", "Check page faults"],
        "dbone_steps": ["Open Auto Tune", "Size the WiredTiger cache from free RAM"],
        "priority": 8,
    },
    {
        "name": "MongoDB Replication Lag",
        "description": "A replica set member is behind the primary",
        "category": "replication",
        "severity": "warning",
        "engine": "mongodb",
        "metric_name": "mongodb_mongod_replset_member_replication_lag",
        "metric_query": "max(mongodb_mongod_replset_member_replication_lag)",
        "condition_operator": ">",
        "threshold_value": 10.0,
        "time_window": "5m",
        "aggregation": "max",
        "recommendation_template": "Replication lag is {current_value} seconds.",
        "recommended_formula": None,
        "action_items": ["Check secondary disk and network", "Look for long operations on the primary"],
        "dbone_steps": ["Open Nodes", "Compare replica lag"],
        "priority": 6,
    },
]
