"""
Query-Based Monitoring Service for Cloud-Managed Databases
Provides monitoring metrics by directly querying PostgreSQL statistics views
instead of relying on Prometheus exporters.
"""
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta, timezone
from psycopg import connect
from psycopg.rows import dict_row
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


class QueryBasedMonitoringService:
    """Service for query-based monitoring of cloud-managed PostgreSQL databases"""
    
    def __init__(self, connection_string: str):
        """
        Initialize with database connection string.
        
        Args:
            connection_string: PostgreSQL connection string
        """
        self.connection_string = connection_string
        parsed = urlparse(connection_string)
        self.host = parsed.hostname
        self.port = parsed.port or 5432
        self.user = parsed.username or "postgres"
        self.password = parsed.password or ""
        self.database = parsed.path.lstrip("/") or "postgres"
    
    def _get_connection(self):
        """Get database connection"""
        return connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            dbname=self.database,
            connect_timeout=5,
            row_factory=dict_row
        )
    
    def get_connections_metric(self, start_time: datetime, end_time: datetime, step_seconds: int = 60) -> List[Dict[str, Any]]:
        """
        Get connections metric over time.
        Since we can't get historical data, we return current value as a single point.
        
        Returns:
            List of data points with timestamp and value
        """
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                # Get current connections count
                cur.execute("""
                    SELECT 
                        COUNT(*) as total_connections,
                        COUNT(*) FILTER (WHERE state = 'active') as active_connections,
                        COUNT(*) FILTER (WHERE state = 'idle') as idle_connections,
                        COUNT(*) FILTER (WHERE state = 'idle in transaction') as idle_in_transaction
                    FROM pg_stat_activity
                    WHERE pid != pg_backend_pid()
                """)
                result = cur.fetchone()
                
                if result:
                    # For query-based monitoring, we can only return current snapshot
                    # To get time series, we'd need to:
                    # 1. Store periodic snapshots in a time-series database
                    # 2. Query historical snapshots for the time range
                    # For now, return current value as a single point
                    total_conn = result.get("total_connections", 0)
                    
                    # Generate multiple points with same value to simulate time series
                    # This allows frontend to display the metric
                    points = []
                    current_time = start_time
                    while current_time <= end_time:
                        points.append({
                            "timestamp": current_time.timestamp(),
                            "value": total_conn
                        })
                        current_time += timedelta(seconds=step_seconds)
                    
                    return points if points else [{
                        "timestamp": end_time.timestamp(),
                        "value": total_conn
                    }]
                return []
        except Exception as e:
            logger.error(f"Error getting connections metric: {e}", exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_tps_metric(self, start_time: datetime, end_time: datetime, step_seconds: int = 60) -> List[Dict[str, Any]]:
        """
        Get Transactions Per Second (TPS) metric.
        Calculated from pg_stat_database xact_commit and xact_rollback.
        
        Note: For query-based monitoring, we can only get current snapshot.
        TPS requires rate calculation which needs historical data points.
        We return current transaction count as approximation.
        """
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                # Get current transaction stats
                # Note: TPS requires rate calculation (transactions per second)
                # Without historical data, we can't calculate accurate TPS
                # We'll return 0 and log a note
                cur.execute("""
                    SELECT 
                        SUM(xact_commit) as total_commits,
                        SUM(xact_rollback) as total_rollbacks,
                        SUM(xact_commit + xact_rollback) as total_transactions
                    FROM pg_stat_database
                    WHERE datname NOT IN ('template0', 'template1')
                """)
                result = cur.fetchone()
                
                if result:
                    # For query-based monitoring, TPS requires historical data
                    # Return 0 as placeholder - in production, you'd want to:
                    # 1. Store periodic snapshots in a time-series database
                    # 2. Calculate rate from stored snapshots
                    # 3. Or use pg_stat_statements for query-level stats
                    logger.debug("TPS metric requested for query-based monitoring - requires historical data for accurate calculation")
                    return [{
                        "timestamp": end_time.timestamp(),
                        "value": 0.0  # TPS requires rate calculation with historical data
                    }]
                return []
        except Exception as e:
            logger.error(f"Error getting TPS metric: {e}", exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_cache_hit_ratio_metric(self, start_time: datetime, end_time: datetime, step_seconds: int = 60) -> List[Dict[str, Any]]:
        """Get cache hit ratio metric from pg_stat_database"""
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT 
                        SUM(blks_hit) as total_hits,
                        SUM(blks_read) as total_reads,
                        CASE 
                            WHEN SUM(blks_hit + blks_read) > 0 
                            THEN (SUM(blks_hit)::float / SUM(blks_hit + blks_read)::float * 100)
                            ELSE 0
                        END as cache_hit_ratio
                    FROM pg_stat_database
                    WHERE datname NOT IN ('template0', 'template1')
                """)
                result = cur.fetchone()
                
                if result:
                    ratio = result.get("cache_hit_ratio", 0.0)
                    
                    # Generate multiple points with same value to simulate time series
                    points = []
                    current_time = start_time
                    while current_time <= end_time:
                        points.append({
                            "timestamp": current_time.timestamp(),
                            "value": float(ratio)
                        })
                        current_time += timedelta(seconds=step_seconds)
                    
                    return points if points else [{
                        "timestamp": end_time.timestamp(),
                        "value": float(ratio)
                    }]
                return []
        except Exception as e:
            logger.error(f"Error getting cache hit ratio metric: {e}", exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_replication_lag_metric(
        self, start_time: datetime, end_time: datetime, step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """Get replication lag metric (only works on replicas)"""
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                # Check if this is a replica
                cur.execute("SELECT pg_is_in_recovery()")
                row = cur.fetchone()
                is_replica = row[0] if row else False
                
                if not is_replica:
                    # Not a replica, return 0 lag for all time points
                    points = []
                    current_time = start_time
                    while current_time <= end_time:
                        points.append({
                            "timestamp": current_time.timestamp(),
                            "value": 0.0
                        })
                        current_time += timedelta(seconds=step_seconds)
                    return points if points else [{
                        "timestamp": end_time.timestamp(),
                        "value": 0.0
                    }]
                
                # Get replication lag
                cur.execute("""
                    SELECT 
                        EXTRACT(EPOCH FROM (NOW() - pg_last_xact_replay_timestamp())) as lag_seconds
                """)
                result = cur.fetchone()
                
                if result:
                    lag = result.get("lag_seconds", 0.0) or 0.0
                    
                    # Generate multiple points with same value to simulate time series
                    points = []
                    current_time = start_time
                    while current_time <= end_time:
                        points.append({
                            "timestamp": current_time.timestamp(),
                            "value": float(lag)
                        })
                        current_time += timedelta(seconds=step_seconds)
                    
                    return points if points else [{
                        "timestamp": end_time.timestamp(),
                        "value": float(lag)
                    }]
                return []
        except Exception as e:
            logger.error(f"Error getting replication lag metric: {e}", exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_max_connections_metric(
        self, start_time: datetime, end_time: datetime, step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """Get max_connections setting"""
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                cur.execute("SHOW max_connections")
                result = cur.fetchone()
                
                if result:
                    max_conn = int(result[0]) if result[0] else 100
                    
                    # Generate multiple points with same value to simulate time series
                    points = []
                    current_time = start_time
                    while current_time <= end_time:
                        points.append({
                            "timestamp": current_time.timestamp(),
                            "value": max_conn
                        })
                        current_time += timedelta(seconds=step_seconds)
                    
                    return points if points else [{
                        "timestamp": end_time.timestamp(),
                        "value": max_conn
                    }]
                return []
        except Exception as e:
            logger.error(f"Error getting max_connections metric: {e}", exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_shared_buffers_metric(
        self, start_time: datetime, end_time: datetime, step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """Get shared_buffers setting"""
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                # Get setting with unit
                cur.execute("""
                    SELECT setting, unit
                    FROM pg_settings
                    WHERE name = 'shared_buffers'
                """)
                result = cur.fetchone()
                
                if result:
                    setting_str = result.get("setting", "0")
                    unit = result.get("unit", "")
                    
                    # Parse setting value
                    import re
                    match = re.match(r'(\d+)', str(setting_str))
                    if match:
                        value = int(match.group(1))
                        # Convert to bytes based on unit
                        if unit == '8kB' or unit == 'kB':
                            bytes_value = value * 8192  # PostgreSQL uses 8kB pages
                        elif unit == 'MB':
                            bytes_value = value * (1024**2)
                        elif unit == 'GB':
                            bytes_value = value * (1024**3)
                        else:
                            # Default: assume it's already in bytes or use as-is
                            bytes_value = value
                        
                        # Generate multiple points with same value to simulate time series
                        points = []
                        current_time = start_time
                        while current_time <= end_time:
                            points.append({
                                "timestamp": current_time.timestamp(),
                                "value": bytes_value
                            })
                            current_time += timedelta(seconds=step_seconds)
                        
                        return points if points else [{
                            "timestamp": end_time.timestamp(),
                            "value": bytes_value
                        }]
                return []
        except Exception as e:
            logger.error(f"Error getting shared_buffers metric: {e}", exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_autovacuum_workers_metric(
        self, start_time: datetime, end_time: datetime, step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Get number of active autovacuum workers.
        
        Uses pg_stat_activity to count backend processes whose query starts with 'autovacuum:'.
        Returns the current snapshot value repeated over the requested window.
        """
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT 
                        COUNT(*) FILTER (WHERE query LIKE 'autovacuum:%') AS autovacuum_workers
                    FROM pg_stat_activity
                    WHERE datname NOT IN ('template0', 'template1')
                    """
                )
                result = cur.fetchone()
                workers = int(result.get("autovacuum_workers", 0)) if result else 0

                points: List[Dict[str, Any]] = []
                current_time = start_time
                while current_time <= end_time:
                    points.append(
                        {
                            "timestamp": current_time.timestamp(),
                            "value": float(workers),
                        }
                    )
                    current_time += timedelta(seconds=step_seconds)

                if not points:
                    return [
                        {
                            "timestamp": end_time.timestamp(),
                            "value": float(workers),
                        }
                    ]
                return points
        except Exception as e:
            logger.error("Error getting autovacuum workers metric: %s", e, exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_dead_tuples_ratio_metric(
        self, start_time: datetime, end_time: datetime, step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Approximate table bloat via global dead-tuple ratio.
        
        Uses pg_stat_user_tables to compute:
            dead_tuples / (dead_tuples + live_tuples) * 100
        across all user tables.
        """
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT 
                        COALESCE(SUM(n_dead_tup), 0) AS dead_tuples,
                        COALESCE(SUM(n_live_tup), 0) AS live_tuples
                    FROM pg_stat_user_tables
                    """
                )
                result = cur.fetchone()
                if result:
                    dead = float(result.get("dead_tuples", 0.0) or 0.0)
                    live = float(result.get("live_tuples", 0.0) or 0.0)
                    total = dead + live
                    ratio = (dead / total * 100.0) if total > 0 else 0.0
                else:
                    ratio = 0.0

                points: List[Dict[str, Any]] = []
                current_time = start_time
                while current_time <= end_time:
                    points.append(
                        {
                            "timestamp": current_time.timestamp(),
                            "value": float(ratio),
                        }
                    )
                    current_time += timedelta(seconds=step_seconds)

                if not points:
                    return [
                        {
                            "timestamp": end_time.timestamp(),
                            "value": float(ratio),
                        }
                    ]
                return points
        except Exception as e:
            logger.error("Error getting dead tuples ratio metric: %s", e, exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def get_rollback_error_pct_metric(
        self, start_time: datetime, end_time: datetime, step_seconds: int = 60
    ) -> List[Dict[str, Any]]:
        """
        Approximate error rate via transaction rollbacks percentage.
        
        Uses pg_stat_database to compute:
            xact_rollback / (xact_commit + xact_rollback) * 100
        across non-template databases.
        """
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT 
                        COALESCE(SUM(xact_commit), 0)   AS total_commits,
                        COALESCE(SUM(xact_rollback), 0) AS total_rollbacks
                    FROM pg_stat_database
                    WHERE datname NOT IN ('template0', 'template1')
                    """
                )
                result = cur.fetchone()
                if result:
                    commits = float(result.get("total_commits", 0.0) or 0.0)
                    rollbacks = float(result.get("total_rollbacks", 0.0) or 0.0)
                    total = commits + rollbacks
                    error_pct = (rollbacks / total * 100.0) if total > 0 else 0.0
                else:
                    error_pct = 0.0

                points: List[Dict[str, Any]] = []
                current_time = start_time
                while current_time <= end_time:
                    points.append(
                        {
                            "timestamp": current_time.timestamp(),
                            "value": float(error_pct),
                        }
                    )
                    current_time += timedelta(seconds=step_seconds)

                if not points:
                    return [
                        {
                            "timestamp": end_time.timestamp(),
                            "value": float(error_pct),
                        }
                    ]
                return points
        except Exception as e:
            logger.error("Error getting rollback error percentage metric: %s", e, exc_info=True)
            return []
        finally:
            if conn:
                conn.close()

    def get_top_slow_queries(self, limit: int = 5) -> List[Dict[str, Any]]:
        """
        Return a small list of slowest queries from pg_stat_statements (if available).

        This is intended for AI/workload summaries, NOT for full query analysis.
        Fields are truncated/rounded to keep context compact.
        """
        conn = None
        results: List[Dict[str, Any]] = []
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                # Try to detect pg_stat_statements; if not available, this will raise
                cur.execute(
                    """
                    SELECT
                        query,
                        total_exec_time,
                        calls,
                        mean_exec_time,
                        rows
                    FROM pg_stat_statements
                    ORDER BY mean_exec_time DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                rows = cur.fetchall() or []
                for row in rows:
                    query_text = row.get("query", "") or ""
                    # Truncate very long queries to keep token usage under control
                    if len(query_text) > 400:
                        query_text = query_text[:400] + " ... (truncated)"
                    results.append(
                        {
                            "query": query_text,
                            "total_exec_time_ms": float(row.get("total_exec_time", 0.0) or 0.0),
                            "calls": int(row.get("calls", 0) or 0),
                            "mean_exec_time_ms": float(row.get("mean_exec_time", 0.0) or 0.0),
                            "rows": int(row.get("rows", 0) or 0),
                        }
                    )
        except Exception as e:
            logger.debug("pg_stat_statements not available or slow query fetch failed: %s", e)
        finally:
            if conn:
                conn.close()
        return results

    def get_top_bloat_tables(self, limit: int = 5) -> List[Dict[str, Any]]:
        """
        Return a small list of tables with highest dead-tuple ratio (bloat proxy).

        Uses pg_stat_user_tables as an approximation; full bloat analysis would
        require relpages/pg_class / pgstattuple, which is out of scope here.
        """
        conn = None
        results: List[Dict[str, Any]] = []
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        schemaname,
                        relname,
                        COALESCE(n_live_tup, 0) AS live_tuples,
                        COALESCE(n_dead_tup, 0) AS dead_tuples,
                        CASE
                            WHEN COALESCE(n_live_tup, 0) + COALESCE(n_dead_tup, 0) > 0
                            THEN (COALESCE(n_dead_tup, 0)::float
                                  / (COALESCE(n_live_tup, 0) + COALESCE(n_dead_tup, 0))
                                  * 100.0)
                            ELSE 0
                        END AS dead_ratio
                    FROM pg_stat_user_tables
                    ORDER BY dead_ratio DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                rows = cur.fetchall() or []
                for row in rows:
                    dead_ratio = float(row.get("dead_ratio", 0.0) or 0.0)
                    # Skip tables with effectively no dead tuples
                    if dead_ratio <= 0.0:
                        continue
                    results.append(
                        {
                            "schema": row.get("schemaname", "public"),
                            "table": row.get("relname", ""),
                            "live_tuples": int(row.get("live_tuples", 0) or 0),
                            "dead_tuples": int(row.get("dead_tuples", 0) or 0),
                            "dead_ratio_pct": round(dead_ratio, 2),
                        }
                    )
        except Exception as e:
            logger.debug("Top bloat tables query failed: %s", e)
        finally:
            if conn:
                conn.close()
        return results
    
    def get_metric(self, metric_type: str, start_time: datetime, end_time: datetime, step_seconds: int = 60) -> List[Dict[str, Any]]:
        """
        Get metric by type.
        
        Args:
            metric_type: Type of metric (connections, tps, cache_hit_ratio, replication_lag, max_connections, shared_buffers)
            start_time: Start time for time range
            end_time: End time for time range
            step_seconds: Step size in seconds (not used for query-based, but kept for API compatibility)
        
        Returns:
            List of data points with timestamp and value
        """
        metric_type_lower = metric_type.lower()
        
        if metric_type_lower == "connections":
            return self.get_connections_metric(start_time, end_time, step_seconds)
        elif metric_type_lower == "tps":
            return self.get_tps_metric(start_time, end_time, step_seconds)
        elif metric_type_lower == "cache_hit_ratio":
            return self.get_cache_hit_ratio_metric(start_time, end_time, step_seconds)
        elif metric_type_lower == "replication_lag":
            return self.get_replication_lag_metric(start_time, end_time, step_seconds)
        elif metric_type_lower == "max_connections":
            return self.get_max_connections_metric(start_time, end_time, step_seconds)
        elif metric_type_lower == "shared_buffers":
            return self.get_shared_buffers_metric(start_time, end_time, step_seconds)
        elif metric_type_lower == "autovacuum_workers":
            return self.get_autovacuum_workers_metric(start_time, end_time, step_seconds)
        elif metric_type_lower in ("dead_tuples_ratio", "dead_tuples_pct", "bloat_ratio"):
            # Accept a few aliases for the same underlying metric
            return self.get_dead_tuples_ratio_metric(start_time, end_time, step_seconds)
        elif metric_type_lower in ("rollback_error_pct", "error_rate"):
            return self.get_rollback_error_pct_metric(start_time, end_time, step_seconds)
        elif metric_type_lower in ("latency_p99", "latency_p99_ms", "query_latency"):
            return self.get_latency_p99_metric(start_time, end_time, step_seconds)
        else:
            logger.warning(f"Unknown metric type: {metric_type}")
            return []
    
    def get_latency_p99_metric(self, start_time: datetime, end_time: datetime, step_seconds: int = 60) -> List[Dict[str, Any]]:
        """
        Get query latency p99 metric from pg_stat_statements.
        
        Returns approximate p99 latency in milliseconds calculated from pg_stat_statements.
        Since pg_stat_statements doesn't provide percentiles directly, we estimate p99 
        by looking at the slowest queries excluding top 1%.
        
        Returns:
            List of data points with timestamp and value (latency in ms)
        """
        conn = None
        try:
            conn = self._get_connection()
            with conn.cursor() as cur:
                # First check if pg_stat_statements extension is available
                cur.execute("""
                    SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'
                """)
                if not cur.fetchone():
                    logger.debug("pg_stat_statements extension not installed")
                    return []
                
                # Calculate p99 latency from pg_stat_statements
                # We use PERCENTILE_CONT to estimate p99 based on mean_exec_time * calls distribution
                # For PostgreSQL 13+, mean_exec_time is in milliseconds
                cur.execute("""
                    WITH query_stats AS (
                        SELECT 
                            mean_exec_time,
                            calls,
                            total_exec_time
                        FROM pg_stat_statements
                        WHERE calls > 0
                        AND query NOT LIKE '%pg_stat%'
                        AND query NOT LIKE '%pg_catalog%'
                    ),
                    weighted_latencies AS (
                        SELECT 
                            mean_exec_time,
                            calls,
                            -- Calculate running sum for percentile estimation
                            SUM(calls) OVER (ORDER BY mean_exec_time) as cumulative_calls,
                            SUM(calls) OVER () as total_calls
                        FROM query_stats
                    )
                    SELECT 
                        -- P99: find the mean_exec_time where we cross 99% of total calls
                        MAX(CASE WHEN cumulative_calls::float / NULLIF(total_calls, 0) <= 0.99 
                            THEN mean_exec_time ELSE NULL END) as p99_latency_ms,
                        -- Also get p95 for reference
                        MAX(CASE WHEN cumulative_calls::float / NULLIF(total_calls, 0) <= 0.95 
                            THEN mean_exec_time ELSE NULL END) as p95_latency_ms,
                        -- And average
                        AVG(mean_exec_time) as avg_latency_ms,
                        -- Max for reference
                        MAX(mean_exec_time) as max_latency_ms,
                        -- Total query count
                        SUM(total_calls) as total_queries
                    FROM weighted_latencies
                """)
                result = cur.fetchone()
                
                if result:
                    p99_latency = result.get("p99_latency_ms")
                    
                    # If p99 is None (no queries matched), try alternative calculation
                    if p99_latency is None:
                        # Fallback: use max * 0.99 as rough estimate
                        max_latency = result.get("max_latency_ms")
                        if max_latency:
                            p99_latency = max_latency * 0.95  # Conservative estimate
                    
                    if p99_latency is not None:
                        # Generate points for time series
                        points = []
                        current_time = start_time
                        while current_time <= end_time:
                            points.append({
                                "timestamp": current_time.timestamp(),
                                "value": round(float(p99_latency), 2)
                            })
                            current_time += timedelta(seconds=step_seconds)
                        
                        return points if points else [{
                            "timestamp": end_time.timestamp(),
                            "value": round(float(p99_latency), 2)
                        }]
                
                return []
        except Exception as e:
            logger.error(f"Error getting latency p99 metric: {e}", exc_info=True)
            return []
        finally:
            if conn:
                conn.close()
    
    def format_as_prometheus_response(self, data_points: List[Dict[str, Any]], metric_name: str = "metric") -> Dict[str, Any]:
        """
        Format query-based data points to match Prometheus response format.
        
        Args:
            data_points: List of {timestamp, value} dictionaries
            metric_name: Name for the metric series
        
        Returns:
            Dictionary in Prometheus response format
        """
        if not data_points:
            return {
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": []
                }
            }
        
        # Format as Prometheus matrix response
        values = [[int(point["timestamp"]), str(point["value"])] for point in data_points]
        
        return {
            "status": "success",
            "data": {
                "resultType": "matrix",
                "result": [
                    {
                        "metric": {
                            "__name__": metric_name,
                            "instance": f"{self.host}:{self.port}",
                        },
                        "values": values
                    }
                ]
            }
        }

