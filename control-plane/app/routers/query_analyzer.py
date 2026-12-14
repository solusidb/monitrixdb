"""
Query Analyzer Router
Provides slow query detection and analysis
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import List, Dict, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from urllib.parse import unquote
import logging
import re

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.cloud_sql import postgres_tls
from ..services.connection_manager import get_cluster_connection_string, open_postgres
from ..services.ai_recommendations import (
    is_ai_enabled,
    generate_postgres_query_tuning_recommendations,
    generate_postgres_explain_assistant,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/queries", tags=["query-analyzer"])

_EXPLAIN_PARAM = re.compile(r"\$\d+\b")
_EXPLAIN_MYSQL_PARAM = re.compile(r"\?")


def _prepare_explain_sql(query: str, analyze: bool) -> tuple[str, bool, List[str]]:
    """Fingerprints use $1/$2. Replace them with NULL so EXPLAIN can parse the statement."""
    sql = (query or "").strip().rstrip(";")
    warnings: List[str] = []
    if not _EXPLAIN_PARAM.search(sql):
        return sql, analyze, warnings
    sql = _EXPLAIN_PARAM.sub("NULL", sql)
    warnings.append(
        "Parameter placeholders ($1, $2, …) were replaced with NULL so EXPLAIN can run. "
        "Edit the SQL with real values for a more accurate plan."
    )
    if analyze:
        analyze = False
        warnings.append("ANALYZE was turned off because placeholders were substituted.")
    return sql, analyze, warnings


def _prepare_mysql_explain_sql(query: str, analyze: bool) -> tuple[str, bool, List[str]]:
    """QAN digests use ? placeholders. Replace with 1 so EXPLAIN can parse.

    NULL/0 often yield "Impossible WHERE" on auto-increment PKs; 1 usually exists
    after load and still shows the intended access path. Users can edit literals.
    """
    sql = (query or "").strip().rstrip(";")
    warnings: List[str] = []
    if not _EXPLAIN_MYSQL_PARAM.search(sql):
        return sql, analyze, warnings
    sql = _EXPLAIN_MYSQL_PARAM.sub("1", sql)
    warnings.append(
        "Parameter placeholders (?) were replaced with 1 so EXPLAIN can run. "
        "Edit the SQL with real values for a more accurate plan."
    )
    if analyze:
        analyze = False
        warnings.append("ANALYZE was turned off because placeholders were substituted.")
    return sql, analyze, warnings


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _open_statement_db(cluster, conn_string: str, database: Optional[str]):
    """Open the database that has pg_stat_statements. Cloud imports keep it in the Vault database."""
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    if labels.get("cluster_type") == "cloud_managed":
        return open_postgres(conn_string, dbname=None, connect_timeout=8, autocommit=True)
    return open_postgres(conn_string, dbname=database or "postgres", connect_timeout=8, autocommit=True)


class SlowQuery(BaseModel):
    pid: int
    username: Optional[str] = None
    database: Optional[str] = None
    application_name: Optional[str] = None
    client_addr: Optional[str] = None
    state: Optional[str] = None
    query: Optional[str] = None
    query_start: Optional[str] = None
    query_duration_seconds: Optional[float] = None
    wait_event_type: Optional[str] = None
    wait_event: Optional[str] = None
    backend_type: Optional[str] = None
    category: Optional[str] = None


class QueryStats(BaseModel):
    query_text: str
    normalized_query: str
    calls: int
    total_time: float
    mean_time: float
    min_time: float
    max_time: float
    stddev_time: Optional[float]
    rows: int
    database: str
    last_executed: Optional[str]


class QueryCategorySummary(BaseModel):
    """Aggregated statistics per query workload category (e.g. OLTP/OLAP/reporting/batch)."""
    category: str
    count: int
    max_duration_seconds: Optional[float] = None
    avg_duration_seconds: Optional[float] = None


class QueryAnalysis(BaseModel):
    slow_queries: List[SlowQuery]
    total_active: int
    total_idle: int
    total_idle_in_transaction: int
    longest_running_query: Optional[SlowQuery]
    top_queries_by_duration: List[SlowQuery]
    categories: List[QueryCategorySummary] = []


@router.get("/slow", response_model=QueryAnalysis)
async def get_slow_queries(
    cluster_id: str,
    min_duration: float = Query(1.0, description="Minimum query duration in seconds"),
    limit: int = Query(50, description="Maximum number of queries to return"),
    db: Session = Depends(get_db)
):
    """Get slow running queries."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Query analyzer only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from psycopg.errors import OperationalError
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        host = parsed.hostname
        port = parsed.port or 5432
        username = unquote(parsed.username or "") or "postgres"
        
        try:
            conn = connect(
                host=host,
                port=port,
                user=username,
                password=unquote(parsed.password or ""),
                dbname="postgres",
                connect_timeout=10,
                row_factory=dict_row,
                **postgres_tls(host),
            )
        except OperationalError as e:
            error_msg = str(e)
            logger.error(f"Connection failed to {host}:{port}: {error_msg}")
            
            if "Connection refused" in error_msg or "could not receive data" in error_msg:
                raise HTTPException(
                    status_code=503,
                    detail=f"Cannot connect to PostgreSQL at {host}:{port}. "
                           f"Possible causes: PostgreSQL is not running, wrong host/port, or network connectivity issue. "
                           f"Please verify: 1) PostgreSQL is running on the node, 2) Host/IP is correct, 3) Port {port} is accessible, 4) listen_addresses is set to '*'."
                )
            elif "timeout" in error_msg.lower():
                raise HTTPException(
                    status_code=504,
                    detail=f"Connection timeout to {host}:{port}. "
                           f"Please check network connectivity and firewall rules."
                )
            elif "password" in error_msg.lower() or "authentication" in error_msg.lower():
                raise HTTPException(
                    status_code=403,
                    detail=f"Authentication failed for user '{username}' at {host}:{port}. "
                           f"Please check database credentials."
                )
            else:
                raise HTTPException(
                    status_code=503,
                    detail=f"Connection failed: {error_msg}"
                )
        
        try:
            with conn.cursor() as cur:
                # Get slow queries
                query = """
                    SELECT 
                        pid,
                        usename as username,
                        datname as database,
                        application_name,
                        client_addr::text as client_addr,
                        state,
                        CASE 
                            WHEN state = 'active' THEN query
                            WHEN state = 'idle in transaction' THEN query
                            ELSE NULL
                        END as query,
                        query_start,
                        CASE 
                            WHEN state = 'active' THEN 
                                EXTRACT(EPOCH FROM (NOW() - query_start))
                            ELSE NULL
                        END as query_duration_seconds,
                        wait_event_type,
                        wait_event,
                        backend_type
                    FROM pg_stat_activity
                    WHERE pid != pg_backend_pid()
                        AND state IN ('active', 'idle in transaction')
                        AND (
                            CASE 
                                WHEN state = 'active' THEN 
                                    EXTRACT(EPOCH FROM (NOW() - query_start))
                                WHEN state = 'idle in transaction' THEN 
                                    EXTRACT(EPOCH FROM (NOW() - xact_start))
                                ELSE 0
                            END >= %s
                        )
                    ORDER BY query_duration_seconds DESC NULLS LAST
                    LIMIT %s
                """
                
                cur.execute(query, (min_duration, limit))
                slow_queries = cur.fetchall()
                
                # Get connection statistics
                stats_query = """
                    SELECT 
                        COUNT(*) FILTER (WHERE state = 'active') as total_active,
                        COUNT(*) FILTER (WHERE state = 'idle') as total_idle,
                        COUNT(*) FILTER (WHERE state = 'idle in transaction') as total_idle_in_transaction
                    FROM pg_stat_activity
                    WHERE pid != pg_backend_pid()
                """
                cur.execute(stats_query)
                stats = cur.fetchone()
                
                # Helper: classify query into workload category
                def _classify_query_category(sql: Optional[str]) -> str:
                    if not sql:
                        return "other"
                    text = sql.lower()
                    has_agg = (
                        " group by " in text
                        or " having " in text
                        or " window " in text
                        or " over (" in text
                        or " rollup" in text
                        or " cube" in text
                    )
                    has_join = " join " in text
                    is_write = text.strip().startswith(
                        ("insert", "update", "delete", "merge")
                    ) or (text.strip().startswith("with ") and "insert" in text)
                    is_copy = text.strip().startswith("copy ") or " copy " in text

                    if is_write:
                        return "oltp"
                    if is_copy or has_agg or has_join:
                        return "olap"
                    # Long-running simple selects are often reporting-style
                    return "reporting"
                
                # Convert to models
                slow_query_list: List[SlowQuery] = []
                longest_query: Optional[Dict[str, Any]] = None
                max_duration = 0.0
                
                for q in slow_queries:
                    duration = float(q.get('query_duration_seconds') or 0.0)
                    if duration > max_duration:
                        max_duration = duration
                        longest_query = q
                    
                    category = _classify_query_category(q.get('query'))

                    # Handle None values safely
                    slow_query_list.append(SlowQuery(
                        pid=q.get('pid', 0),
                        username=q.get('username'),
                        database=q.get('database'),
                        application_name=q.get('application_name'),
                        client_addr=q.get('client_addr'),
                        state=q.get('state', 'unknown'),
                        query=q.get('query'),
                        query_start=q['query_start'].isoformat() if q.get('query_start') and isinstance(q.get('query_start'), datetime) else (q.get('query_start') if isinstance(q.get('query_start'), str) else None),
                        query_duration_seconds=q.get('query_duration_seconds'),
                        wait_event_type=q.get('wait_event_type'),
                        wait_event=q.get('wait_event'),
                        backend_type=q.get('backend_type', 'client backend'),
                        category=category,
                    ))
                
                longest_slow_query: Optional[SlowQuery] = None
                if longest_query:
                    longest_slow_query = SlowQuery(
                        pid=longest_query.get('pid', 0),
                        username=longest_query.get('username'),
                        database=longest_query.get('database'),
                        application_name=longest_query.get('application_name'),
                        client_addr=longest_query.get('client_addr'),
                        state=longest_query.get('state', 'unknown'),
                        query=longest_query.get('query'),
                        query_start=longest_query['query_start'].isoformat() if longest_query.get('query_start') and isinstance(longest_query.get('query_start'), datetime) else (longest_query.get('query_start') if isinstance(longest_query.get('query_start'), str) else None),
                        query_duration_seconds=longest_query.get('query_duration_seconds'),
                        wait_event_type=longest_query.get('wait_event_type'),
                        wait_event=longest_query.get('wait_event'),
                        backend_type=longest_query.get('backend_type', 'client backend'),
                        category=_classify_query_category(longest_query.get('query')),
                    )
                # Build per-category summaries
                category_buckets: Dict[str, Dict[str, Any]] = {}
                for sq in slow_query_list:
                    cat = (sq.category or "other").lower()
                    bucket = category_buckets.setdefault(
                        cat, {"count": 0, "total_duration": 0.0, "max_duration": 0.0}
                    )
                    bucket["count"] += 1
                    d = float(sq.query_duration_seconds or 0.0)
                    bucket["total_duration"] += d
                    if d > bucket["max_duration"]:
                        bucket["max_duration"] = d

                categories: List[QueryCategorySummary] = []
                for cat, vals in category_buckets.items():
                    count = vals["count"] or 0
                    avg = (vals["total_duration"] / count) if count > 0 else None
                    categories.append(
                        QueryCategorySummary(
                            category=cat,
                            count=count,
                            max_duration_seconds=vals["max_duration"] or None,
                            avg_duration_seconds=avg,
                        )
                    )
                
                return QueryAnalysis(
                    slow_queries=slow_query_list,
                    total_active=stats['total_active'] or 0,
                    total_idle=stats['total_idle'] or 0,
                    total_idle_in_transaction=stats['total_idle_in_transaction'] or 0,
                    longest_running_query=longest_slow_query,
                    top_queries_by_duration=slow_query_list[:10],  # Top 10
                    categories=categories,
                )
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error analyzing queries: {e}", exc_info=True)
        error_msg = str(e)
        if "validation error" in error_msg.lower() or "pydantic" in error_msg.lower():
            raise HTTPException(
                status_code=500,
                detail=f"Data validation error: {error_msg}. This may indicate a schema mismatch."
            )
        raise HTTPException(status_code=500, detail=f"Failed to analyze queries: {error_msg}")


@router.get("/stats", response_model=List[QueryStats])
async def get_query_statistics(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database name"),
    username: Optional[str] = Query(None, description="Filter by username"),
    limit: int = Query(20, description="Maximum number of queries to return"),
    min_calls: int = Query(0, description="Minimum number of calls (0 to include all queries)"),
    db: Session = Depends(get_db)
):
    """Get query statistics from pg_stat_statements (PostgreSQL) or performance_schema (MySQL)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Query analyzer only supported for PostgreSQL and MySQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"]),
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        if is_postgres:
            # PostgreSQL: Use pg_stat_statements
            conn_string = get_cluster_connection_string(cluster, primary_node, database or "postgres", db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            conn = _open_statement_db(cluster, conn_string, database)
            
            try:
                with conn.cursor() as cur:
                    # Check if pg_stat_statements is available
                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'
                        ) as extension_exists
                    """)
                    ext_check = cur.fetchone()
                    
                    if not ext_check or not ext_check['extension_exists']:
                        raise HTTPException(
                            status_code=400,
                            detail="pg_stat_statements extension is not installed. Please install it first."
                        )
                    
                    # Get query statistics
                    query = """
                        SELECT 
                            query as query_text,
                            regexp_replace(query, '\\s+', ' ', 'g') as normalized_query,
                            calls,
                            total_exec_time as total_time,
                            mean_exec_time as mean_time,
                            min_exec_time as min_time,
                            max_exec_time as max_time,
                            stddev_exec_time as stddev_time,
                            rows,
                            dbid,
                            (SELECT datname FROM pg_database WHERE oid = dbid) as database,
                            queryid
                        FROM pg_stat_statements
                        WHERE calls >= %s
                    """
                    
                    params = [min_calls]
                    if database:
                        query += " AND dbid = (SELECT oid FROM pg_database WHERE datname = %s)"
                        params.append(database)
                    
                    query += " ORDER BY mean_exec_time DESC LIMIT %s"
                    params.append(limit)
                    
                    cur.execute(query, params)
                    results = cur.fetchall()
                    
                    # Get last execution time (requires PostgreSQL 13+)
                    query_stats = []
                    for r in results:
                        # Try to get last execution time if available
                        last_executed = None
                        try:
                            cur.execute("""
                                SELECT max(mean_exec_time) as last_time
                                FROM pg_stat_statements
                                WHERE queryid = %s
                            """, (r['queryid'],))
                            # This is a simplified approach - actual last execution would need more complex query
                        except Exception:
                            pass
                        
                        query_stats.append(QueryStats(
                            query_text=r['query_text'][:500],  # Truncate long queries
                            normalized_query=r['normalized_query'][:500],
                            calls=r['calls'],
                            total_time=r['total_time'],
                            mean_time=r['mean_time'],
                            min_time=r['min_time'],
                            max_time=r['max_time'],
                            stddev_time=r.get('stddev_time'),
                            rows=r['rows'],
                            database=r['database'],
                            last_executed=last_executed
                        ))
                    
                    return query_stats
            finally:
                conn.close()
        else:
            # MySQL: Use performance_schema.events_statements_summary_by_digest
            import pymysql
            from urllib.parse import urlparse, unquote_plus
            
            conn_string = get_cluster_connection_string(cluster, primary_node, database or "mysql", db, use_monitoring_user=True)
            if not conn_string:
                # Try with root user as fallback
                conn_string = get_cluster_connection_string(cluster, primary_node, database or "mysql", db, use_monitoring_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")
            
            parsed = urlparse(conn_string)
            mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
            mysql_port = parsed.port or 3306
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            mysql_database = parsed.path.lstrip("/") or "mysql"
            
            try:
                conn = pymysql.connect(
                    host=mysql_host,
                    port=mysql_port,
                    user=mysql_user,
                    password=mysql_password,
                    database=mysql_database,
                    connect_timeout=10,
                    read_timeout=30,
                    write_timeout=30,
                    cursorclass=pymysql.cursors.DictCursor
                )
                
                try:
                    with conn.cursor() as cur:
                        # Check if performance_schema is enabled
                        cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
                        perf_schema = cur.fetchone()
                        perf_schema_enabled = perf_schema and perf_schema.get('Value', '').upper() == 'ON'
                        logger.info(f"performance_schema enabled: {perf_schema_enabled}")
                        
                        if not perf_schema_enabled:
                            logger.warning("performance_schema is not enabled, using SHOW PROCESSLIST as fallback")
                            # Fallback to SHOW PROCESSLIST for basic query info
                            cur.execute("SHOW PROCESSLIST")
                            process_list = cur.fetchall()
                            logger.info(f"SHOW PROCESSLIST returned {len(process_list)} processes")
                            
                            query_stats = []
                            for proc in process_list:
                                proc_command = proc.get('Command', '')
                                proc_info = proc.get('Info', '')
                                
                                # Only process Query commands with actual query text
                                if proc_command == 'Query' and proc_info:
                                    query_text = proc_info.strip()
                                    if query_text and len(query_text) > 0:
                                        # Skip internal MySQL queries
                                        query_upper = query_text.upper()
                                        if any(skip in query_upper for skip in ['SHOW PROCESSLIST', 'SHOW VARIABLES', 'SELECT @@', 'SHOW STATUS']):
                                            continue
                                        
                                        proc_time = proc.get('Time', 0)
                                        # Only include queries that have been running or have some time
                                        if proc_time > 0 or query_text:
                                            query_stats.append(QueryStats(
                                                query_text=query_text[:500],
                                                normalized_query=query_text[:500],
                                                calls=1,
                                                total_time=proc_time / 1000.0,  # Convert to seconds
                                                mean_time=proc_time / 1000.0,
                                                min_time=proc_time / 1000.0,
                                                max_time=proc_time / 1000.0,
                                                stddev_time=None,
                                                rows=proc.get('Rows_examined', 0) or proc.get('Rows', 0) or 0,
                                                database=proc.get('db') or database or 'mysql',
                                                last_executed=None
                                            ))
                            
                            # Sort by mean_time descending and limit
                            query_stats.sort(key=lambda x: x.mean_time, reverse=True)
                            logger.info(f"Returning {len(query_stats[:limit])} queries from SHOW PROCESSLIST (out of {len(query_stats)} found)")
                            return query_stats[:limit]
                        
                        # Use performance_schema.events_statements_summary_by_digest
                        # Note: 'rows' and 'database' are reserved keywords in MySQL, so we use aliases
                        # First, check if table exists and has data
                        # Use min_calls of 0 to check if there's any data at all
                        cur.execute("""
                            SELECT COUNT(*) as count 
                            FROM performance_schema.events_statements_summary_by_digest
                            WHERE COUNT_STAR >= %s
                        """, (max(0, min_calls),))
                        count_result = cur.fetchone()
                        total_count = count_result.get('count', 0) if count_result else 0
                        logger.info(f"performance_schema.events_statements_summary_by_digest has {total_count} entries with COUNT_STAR >= {min_calls}")
                        
                        if total_count == 0:
                            # If no data in performance_schema, try SHOW PROCESSLIST as fallback
                            logger.warning("No data in performance_schema, falling back to SHOW PROCESSLIST")
                            cur.execute("SHOW PROCESSLIST")
                            process_list = cur.fetchall()
                            logger.info(f"SHOW PROCESSLIST returned {len(process_list)} processes")
                            
                            query_stats = []
                            for proc in process_list:
                                proc_command = proc.get('Command', '')
                                proc_info = proc.get('Info', '')
                                
                                if proc_command == 'Query' and proc_info:
                                    query_text = proc_info.strip()
                                    if query_text and len(query_text) > 0:
                                        query_upper = query_text.upper()
                                        if any(skip in query_upper for skip in ['SHOW PROCESSLIST', 'SHOW VARIABLES', 'SELECT @@', 'SHOW STATUS']):
                                            continue
                                        
                                        proc_time = proc.get('Time', 0)
                                        if proc_time > 0 or query_text:
                                            query_stats.append(QueryStats(
                                                query_text=query_text[:500],
                                                normalized_query=query_text[:500],
                                                calls=1,
                                                total_time=proc_time / 1000.0,
                                                mean_time=proc_time / 1000.0,
                                                min_time=proc_time / 1000.0,
                                                max_time=proc_time / 1000.0,
                                                stddev_time=None,
                                                rows=proc.get('Rows_examined', 0) or proc.get('Rows', 0) or 0,
                                                database=proc.get('db') or database or 'mysql',
                                                last_executed=None
                                            ))
                            
                            query_stats.sort(key=lambda x: x.mean_time, reverse=True)
                            logger.info(f"Returning {len(query_stats[:limit])} queries from SHOW PROCESSLIST fallback")
                            return query_stats[:limit]
                        
                        # Check MySQL version to determine if STDDEV_TIMER_WAIT is available
                        # STDDEV_TIMER_WAIT is only available in MySQL 8.0.3+
                        has_stddev = False
                        mysql_version = ''
                        try:
                            cur.execute("SELECT VERSION() as version")
                            version_result = cur.fetchone()
                            mysql_version = version_result.get('version', '') if version_result else ''
                            if mysql_version:
                                try:
                                    # Extract major.minor version
                                    version_parts = mysql_version.split('.')
                                    if len(version_parts) >= 2:
                                        major = int(version_parts[0])
                                        minor = int(version_parts[1])
                                        # STDDEV_TIMER_WAIT available in MySQL 8.0.3+
                                        has_stddev = (major > 8) or (major == 8 and minor >= 3)
                                except (ValueError, IndexError):
                                    pass
                        except Exception as ver_err:
                            logger.warning(f"Could not check MySQL version: {ver_err}")
                        
                        # Build query with or without STDDEV_TIMER_WAIT
                        # Try with STDDEV first, if it fails, fallback to query without it
                        if has_stddev:
                            query = """
                                SELECT 
                                    DIGEST_TEXT as query_text,
                                    DIGEST_TEXT as normalized_query,
                                    COUNT_STAR as calls,
                                    SUM_TIMER_WAIT / 1000000000000 as total_time,
                                    AVG_TIMER_WAIT / 1000000000000 as mean_time,
                                    MIN_TIMER_WAIT / 1000000000000 as min_time,
                                    MAX_TIMER_WAIT / 1000000000000 as max_time,
                                    STDDEV_TIMER_WAIT / 1000000000000 as stddev_time,
                                    SUM_ROWS_EXAMINED as rows_count,
                                    SCHEMA_NAME as db_name
                                FROM performance_schema.events_statements_summary_by_digest
                                WHERE COUNT_STAR >= %s
                            """
                        else:
                            logger.info(f"MySQL version {mysql_version} does not support STDDEV_TIMER_WAIT, using query without stddev")
                            query = """
                                SELECT 
                                    DIGEST_TEXT as query_text,
                                    DIGEST_TEXT as normalized_query,
                                    COUNT_STAR as calls,
                                    SUM_TIMER_WAIT / 1000000000000 as total_time,
                                    AVG_TIMER_WAIT / 1000000000000 as mean_time,
                                    MIN_TIMER_WAIT / 1000000000000 as min_time,
                                    MAX_TIMER_WAIT / 1000000000000 as max_time,
                                    NULL as stddev_time,
                                    SUM_ROWS_EXAMINED as rows_count,
                                    SCHEMA_NAME as db_name
                                FROM performance_schema.events_statements_summary_by_digest
                                WHERE COUNT_STAR >= %s
                            """
                        
                        params = [max(0, min_calls)]  # Ensure min_calls is at least 0
                        if database:
                            query += " AND SCHEMA_NAME = %s"
                            params.append(database)
                        
                        query += " ORDER BY mean_time DESC LIMIT %s"
                        params.append(limit)
                        
                        logger.debug(f"Executing query: {query[:200]}... with params: {params}")
                        try:
                            cur.execute(query, params)
                            results = cur.fetchall()
                            logger.info(f"Query returned {len(results)} results from performance_schema")
                        except pymysql.Error as query_err:
                            error_code = getattr(query_err, 'args', [0])[0] if hasattr(query_err, 'args') and query_err.args else None
                            error_msg = str(query_err)
                            # If STDDEV_TIMER_WAIT error and we tried with stddev, retry without it
                            if error_code == 1054 and 'STDDEV_TIMER_WAIT' in error_msg and has_stddev:
                                logger.warning(f"STDDEV_TIMER_WAIT not available, retrying without it: {error_msg}")
                                query = """
                                    SELECT 
                                        DIGEST_TEXT as query_text,
                                        DIGEST_TEXT as normalized_query,
                                        COUNT_STAR as calls,
                                        SUM_TIMER_WAIT / 1000000000000 as total_time,
                                        AVG_TIMER_WAIT / 1000000000000 as mean_time,
                                        MIN_TIMER_WAIT / 1000000000000 as min_time,
                                        MAX_TIMER_WAIT / 1000000000000 as max_time,
                                        NULL as stddev_time,
                                        SUM_ROWS_EXAMINED as rows_count,
                                        SCHEMA_NAME as db_name
                                    FROM performance_schema.events_statements_summary_by_digest
                                    WHERE COUNT_STAR >= %s
                                """
                                if database:
                                    query += " AND SCHEMA_NAME = %s"
                                query += " ORDER BY mean_time DESC LIMIT %s"
                                cur.execute(query, params)
                                results = cur.fetchall()
                                logger.info(f"Query returned {len(results)} results from performance_schema (without stddev)")
                            else:
                                raise
                        
                        query_stats = []
                        for r in results:
                            query_text = r.get('query_text', '') or ''
                            if not query_text or query_text.strip() == '':
                                continue
                            
                            # Skip NULL or empty queries
                            if query_text.upper() in ('NULL', ''):
                                continue
                            
                            # Get rows value - use the alias we defined in query
                            rows_value = r.get('rows_count') or r.get('SUM_ROWS_EXAMINED') or 0
                            db_name = r.get('db_name') or r.get('SCHEMA_NAME') or database or 'mysql'
                            
                            query_stats.append(QueryStats(
                                query_text=query_text[:500],
                                normalized_query=query_text[:500],
                                calls=int(r.get('calls', 0)) or 0,
                                total_time=float(r.get('total_time', 0)) or 0.0,
                                mean_time=float(r.get('mean_time', 0)) or 0.0,
                                min_time=float(r.get('min_time', 0)) or 0.0,
                                max_time=float(r.get('max_time', 0)) or 0.0,
                                stddev_time=float(r.get('stddev_time', 0)) if r.get('stddev_time') is not None else None,
                                rows=int(rows_value) or 0,
                                database=db_name,
                                last_executed=None
                            ))
                        
                        logger.info(f"Returning {len(query_stats)} queries from performance_schema")
                        
                        # If no queries found from performance_schema, try SHOW PROCESSLIST as fallback
                        if len(query_stats) == 0:
                            logger.warning("No queries found in performance_schema, trying SHOW PROCESSLIST as fallback")
                            cur.execute("SHOW PROCESSLIST")
                            process_list = cur.fetchall()
                            logger.info(f"SHOW PROCESSLIST returned {len(process_list)} processes")
                            
                            for proc in process_list:
                                proc_command = proc.get('Command', '')
                                proc_info = proc.get('Info', '')
                                
                                if proc_command == 'Query' and proc_info:
                                    query_text = proc_info.strip()
                                    if query_text and len(query_text) > 0:
                                        query_upper = query_text.upper()
                                        if any(skip in query_upper for skip in ['SHOW PROCESSLIST', 'SHOW VARIABLES', 'SELECT @@', 'SHOW STATUS']):
                                            continue
                                        
                                        proc_time = proc.get('Time', 0)
                                        if proc_time > 0 or query_text:
                                            query_stats.append(QueryStats(
                                                query_text=query_text[:500],
                                                normalized_query=query_text[:500],
                                                calls=1,
                                                total_time=proc_time / 1000.0,
                                                mean_time=proc_time / 1000.0,
                                                min_time=proc_time / 1000.0,
                                                max_time=proc_time / 1000.0,
                                                stddev_time=None,
                                                rows=proc.get('Rows_examined', 0) or proc.get('Rows', 0) or 0,
                                                database=proc.get('db') or database or 'mysql',
                                                last_executed=None
                                            ))
                            
                            query_stats.sort(key=lambda x: x.mean_time, reverse=True)
                            logger.info(f"Returning {len(query_stats[:limit])} queries from SHOW PROCESSLIST fallback")
                            return query_stats[:limit]
                        
                        return query_stats
                finally:
                    conn.close()
            except pymysql.Error as e:
                error_code = getattr(e, 'args', [0])[0] if hasattr(e, 'args') and e.args else None
                error_msg = str(e)
                logger.error(f"MySQL connection error for query stats: {error_msg} (code: {error_code})")
                # Return empty list instead of raising error
                logger.warning(f"Returning empty query stats list due to MySQL connection error")
                return []
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting query statistics: {type(e).__name__}", exc_info=True)
        if is_postgres:
            raise HTTPException(status_code=500, detail=f"Failed to load query statistics: {e}")
        return []


@router.get("/long-running", response_model=List[SlowQuery])
async def get_long_running_queries(
    cluster_id: str,
    min_duration: float = Query(60.0, description="Minimum query duration in seconds"),
    limit: int = Query(50, description="Maximum number of queries to return"),
    database: Optional[str] = Query(None, description="Filter by database name"),
    db: Session = Depends(get_db)
):
    """Get long running queries."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Long running queries only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = connect(
            host=parsed.hostname,
            port=parsed.port or 5432,
            user=unquote(parsed.username or "") or "postgres",
            password=unquote(parsed.password or ""),
            dbname="postgres",
            connect_timeout=5,
            row_factory=dict_row,
            **postgres_tls(parsed.hostname),
        )
        
        try:
            with conn.cursor() as cur:
                query = """
                    SELECT 
                        pid,
                        usename as username,
                        datname as database,
                        application_name,
                        client_addr::text as client_addr,
                        state,
                        query,
                        query_start,
                        EXTRACT(EPOCH FROM (now() - query_start)) as query_duration_seconds,
                        wait_event_type,
                        wait_event,
                        backend_type
                    FROM pg_stat_activity
                    WHERE pid <> pg_backend_pid()
                      AND state = 'active'
                      AND query_start IS NOT NULL
                      AND EXTRACT(EPOCH FROM (now() - query_start)) >= %s
                """
                params = [min_duration]
                
                if database:
                    query += " AND datname = %s"
                    params.append(database)
                
                query += " ORDER BY query_duration_seconds DESC LIMIT %s"
                params.append(limit)
                
                cur.execute(query, params)
                rows = cur.fetchall() or []
                
                long_running = []
                for row in rows:
                    query_info = SlowQuery(
                        pid=int(row.get("pid", 0)),
                        username=row.get("username"),
                        database=row.get("database"),
                        application_name=row.get("application_name"),
                        client_addr=row.get("client_addr"),
                        state=row.get("state"),
                        query=row.get("query"),
                        query_start=row.get("query_start").isoformat() if row.get("query_start") else None,
                        query_duration_seconds=float(row.get("query_duration_seconds", 0)),
                        wait_event_type=row.get("wait_event_type"),
                        wait_event=row.get("wait_event"),
                        backend_type=row.get("backend_type")
                    )
                    long_running.append(query_info)
                
                return long_running
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting long running queries: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get long running queries: {str(e)}")


@router.get("/blocking", response_model=List[Dict[str, Any]])
async def get_blocking_queries(
    cluster_id: str,
    db: Session = Depends(get_db)
):
    """Get blocking queries and their blockers."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Blocking queries only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = connect(
            host=parsed.hostname,
            port=parsed.port or 5432,
            user=unquote(parsed.username or "") or "postgres",
            password=unquote(parsed.password or ""),
            dbname="postgres",
            connect_timeout=5,
            row_factory=dict_row,
            **postgres_tls(parsed.hostname),
        )
        
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT 
                        blocked_locks.pid AS blocked_pid,
                        blocked_activity.usename AS blocked_user,
                        blocking_locks.pid AS blocking_pid,
                        blocking_activity.usename AS blocking_user,
                        blocked_activity.query AS blocked_statement,
                        blocking_activity.query AS blocking_statement,
                        blocked_activity.application_name AS blocked_app,
                        blocking_activity.application_name AS blocking_app
                    FROM pg_catalog.pg_locks blocked_locks
                    JOIN pg_catalog.pg_stat_activity blocked_activity ON blocked_activity.pid = blocked_locks.pid
                    JOIN pg_catalog.pg_locks blocking_locks 
                        ON blocking_locks.locktype = blocked_locks.locktype
                        AND blocking_locks.database IS NOT DISTINCT FROM blocked_locks.database
                        AND blocking_locks.relation IS NOT DISTINCT FROM blocked_locks.relation
                        AND blocking_locks.page IS NOT DISTINCT FROM blocked_locks.page
                        AND blocking_locks.tuple IS NOT DISTINCT FROM blocked_locks.tuple
                        AND blocking_locks.virtualxid IS NOT DISTINCT FROM blocked_locks.virtualxid
                        AND blocking_locks.transactionid IS NOT DISTINCT FROM blocked_locks.transactionid
                        AND blocking_locks.classid IS NOT DISTINCT FROM blocked_locks.classid
                        AND blocking_locks.objid IS NOT DISTINCT FROM blocked_locks.objid
                        AND blocking_locks.objsubid IS NOT DISTINCT FROM blocked_locks.objsubid
                        AND blocking_locks.pid != blocked_locks.pid
                    JOIN pg_catalog.pg_stat_activity blocking_activity ON blocking_activity.pid = blocking_locks.pid
                    WHERE NOT blocked_locks.granted
                """)
                
                rows = cur.fetchall() or []
                blocking = [dict(row) for row in rows]
                
                return blocking
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting blocking queries: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get blocking queries: {str(e)}")


@router.post("/kill/{pid}", response_model=Dict[str, Any])
async def kill_query(
    cluster_id: str,
    pid: int,
    force: bool = Query(False, description="Force terminate (TERMINATE) instead of cancel (CANCEL)"),
    db: Session = Depends(get_db)
):
    """Terminate or cancel a running query."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = connect(
            host=parsed.hostname,
            port=parsed.port or 5432,
            user=unquote(parsed.username or "") or "postgres",
            password=unquote(parsed.password or ""),
            dbname="postgres",
            connect_timeout=5,
            row_factory=dict_row,
            **postgres_tls(parsed.hostname),
        )
        
        try:
            with conn.cursor() as cur:
                # Check if process exists
                cur.execute("SELECT pid FROM pg_stat_activity WHERE pid = %s", (pid,))
                if not cur.fetchone():
                    raise HTTPException(status_code=404, detail="Query process not found")
                
                # Terminate or cancel the query
                if force:
                    cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
                    method = "TERMINATE"
                    action = "terminated"
                else:
                    cur.execute("SELECT pg_cancel_backend(%s)", (pid,))
                    method = "CANCEL"
                    action = "cancelled"
                
                result = cur.fetchone()
                
                if result and result[0]:
                    return {
                        "success": True,
                        "pid": pid,
                        "method": method,
                        "message": f"Query {pid} {action} successfully"
                    }
                else:
                    raise HTTPException(status_code=500, detail=f"Failed to {action} query")
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error killing query: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to kill query: {str(e)}")


@router.post("/clear", response_model=Dict[str, Any])
async def clear_query_statistics(
    cluster_id: str,
    db: Session = Depends(get_db)
):
    """Clear/reset query statistics for PostgreSQL (pg_stat_statements) or MySQL (performance_schema)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Query statistics clearing only supported for PostgreSQL and MySQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        if is_postgres:
            # PostgreSQL: Clear pg_stat_statements
            conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            conn = _open_statement_db(cluster, conn_string, None)
            
            try:
                with conn.cursor() as cur:
                    # Check if pg_stat_statements extension exists
                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'
                        ) as extension_exists
                    """)
                    ext_check = cur.fetchone()
                    
                    if not ext_check or not ext_check['extension_exists']:
                        raise HTTPException(
                            status_code=400,
                            detail="pg_stat_statements extension is not installed. Please install it first."
                        )
                    
                    # Reset pg_stat_statements
                    cur.execute("SELECT pg_stat_statements_reset()")
                    result = cur.fetchone()
                    
                    if result:
                        return {
                            "success": True,
                            "message": "Query statistics cleared successfully"
                        }
                    else:
                        raise HTTPException(status_code=500, detail="Failed to clear query statistics")
            finally:
                conn.close()
        else:
            # MySQL: Clear performance_schema.events_statements_summary_by_digest
            import pymysql
            from urllib.parse import urlparse, unquote_plus
            
            # Try with monitoring user first, then fallback to root if permission denied
            conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=True)
            if not conn_string:
                # Try with root user as fallback
                conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")
            
            parsed = urlparse(conn_string)
            mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
            mysql_port = parsed.port or 3306
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            mysql_database = parsed.path.lstrip("/") or "mysql"
            
            logger.info(f"Connecting to MySQL as {mysql_user} to clear query statistics")
            
            conn = None
            try:
                conn = pymysql.connect(
                    host=mysql_host,
                    port=mysql_port,
                    user=mysql_user,
                    password=mysql_password,
                    database=mysql_database,
                    connect_timeout=10,
                    read_timeout=30,
                    write_timeout=30,
                    cursorclass=pymysql.cursors.DictCursor
                )
                
                with conn.cursor() as cur:
                    # Check if performance_schema is enabled
                    cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
                    perf_schema = cur.fetchone()
                    if not perf_schema or perf_schema.get('Value', '').upper() != 'ON':
                        raise HTTPException(
                            status_code=400,
                            detail="performance_schema is not enabled. Cannot clear query statistics. Please enable performance_schema first."
                        )
                    
                    # Try TRUNCATE first (requires DROP privilege)
                    try:
                        cur.execute("TRUNCATE TABLE performance_schema.events_statements_summary_by_digest")
                        conn.commit()
                        logger.info(f"Successfully cleared MySQL query statistics using TRUNCATE for cluster {cluster_id}")
                        return {
                            "success": True,
                            "message": "Query statistics cleared successfully"
                        }
                    except pymysql.Error as truncate_err:
                        error_code = getattr(truncate_err, 'args', [0])[0] if hasattr(truncate_err, 'args') and truncate_err.args else None
                        # If TRUNCATE fails due to permission (1142), try with root user or DELETE
                        if error_code == 1142:
                            logger.warning(f"TRUNCATE permission denied (error {error_code}), trying with root user or DELETE")
                            conn.close()
                            
                            # Try with root user if we're not already using it
                            if mysql_user != "root":
                                try:
                                    conn_string_root = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
                                    if conn_string_root:
                                        parsed_root = urlparse(conn_string_root)
                                        mysql_host_root = primary_node.ip if primary_node and primary_node.ip else parsed_root.hostname
                                        mysql_port_root = parsed_root.port or 3306
                                        mysql_user_root = unquote_plus(parsed_root.username) if parsed_root.username else "root"
                                        mysql_password_root = unquote_plus(parsed_root.password) if parsed_root.password else ""
                                        
                                        conn = pymysql.connect(
                                            host=mysql_host_root,
                                            port=mysql_port_root,
                                            user=mysql_user_root,
                                            password=mysql_password_root,
                                            database=mysql_database,
                                            connect_timeout=10,
                                            read_timeout=30,
                                            write_timeout=30,
                                            cursorclass=pymysql.cursors.DictCursor
                                        )
                                        
                                        with conn.cursor() as cur_root:
                                            cur_root.execute("TRUNCATE TABLE performance_schema.events_statements_summary_by_digest")
                                            conn.commit()
                                            logger.info(f"Successfully cleared MySQL query statistics using root user for cluster {cluster_id}")
                                            return {
                                                "success": True,
                                                "message": "Query statistics cleared successfully"
                                            }
                                except Exception as root_err:
                                    logger.warning(f"Root user TRUNCATE failed: {root_err}, trying DELETE with root user first")
                                    
                                    # Try DELETE with root user first (before trying management user)
                                    try:
                                        if conn and conn.open:
                                            conn.close()
                                        
                                        conn_string_root_del = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
                                        if conn_string_root_del:
                                            parsed_root_del = urlparse(conn_string_root_del)
                                            mysql_host_root_del = primary_node.ip if primary_node and primary_node.ip else parsed_root_del.hostname
                                            mysql_port_root_del = parsed_root_del.port or 3306
                                            mysql_user_root_del = unquote_plus(parsed_root_del.username) if parsed_root_del.username else "root"
                                            mysql_password_root_del = unquote_plus(parsed_root_del.password) if parsed_root_del.password else ""
                                            
                                            if mysql_password_root_del:
                                                conn = pymysql.connect(
                                                    host=mysql_host_root_del,
                                                    port=mysql_port_root_del,
                                                    user=mysql_user_root_del,
                                                    password=mysql_password_root_del,
                                                    database=mysql_database,
                                                    connect_timeout=10,
                                                    read_timeout=30,
                                                    write_timeout=30,
                                                    cursorclass=pymysql.cursors.DictCursor
                                                )
                                                
                                                with conn.cursor() as cur_root_del:
                                                    cur_root_del.execute("DELETE FROM performance_schema.events_statements_summary_by_digest")
                                                    conn.commit()
                                                    logger.info(f"Successfully cleared MySQL query statistics using DELETE with root user for cluster {cluster_id}")
                                                    return {
                                                        "success": True,
                                                        "message": "Query statistics cleared successfully (using DELETE method with root user)"
                                                    }
                                    except Exception as root_del_err:
                                        logger.warning(f"Root user DELETE also failed: {root_del_err}, trying management user")
                            
                            # Fallback to DELETE (doesn't require DROP privilege, only DELETE privilege)
                            # Use management user ("management") which has DELETE privilege
                            # Try to get management password directly from labels/Vault
                            labels = cluster.labels if isinstance(cluster.labels, dict) else {}
                            manage_password = None
                            password_source = None
                            
                            # Try Vault first
                            try:
                                from ..services.vault_client import get_vault_client
                                vault = get_vault_client()
                                if vault:
                                    vault_path = f"clusters/{cluster_id}/mysql/passwords"
                                    vault_secrets = vault.get_secret(vault_path)
                                    if vault_secrets:
                                        manage_password = vault_secrets.get("mysql_management_password")
                                        if manage_password:
                                            password_source = "Vault"
                                            logger.info(f"Found mysql_management_password in Vault for cluster {cluster_id}")
                            except Exception as vault_error:
                                logger.debug(f"Could not get management password from Vault: {vault_error}")
                            
                            # Fallback to labels
                            if not manage_password:
                                manage_password = labels.get("mysql_management_password")
                                if manage_password:
                                    password_source = "cluster labels"
                                    logger.info(f"Found mysql_management_password in cluster labels for cluster {cluster_id}")
                            
                            # Try to get from provision job if still not found
                            if not manage_password:
                                try:
                                    from ..models import Job
                                    provision_job = (
                                        db.query(Job)
                                        .filter(
                                            Job.cluster_id == cluster_id,
                                            Job.type == "provision_cluster"
                                        )
                                        .order_by(Job.started_at.desc().nullslast())
                                        .first()
                                    )
                                    
                                    if provision_job:
                                        logger.info(f"Found provision job {provision_job.id} for cluster {cluster_id}")
                                        if isinstance(provision_job.payload, dict):
                                            logger.info(f"Provision job payload keys: {list(provision_job.payload.keys())}")
                                            
                                            # Try ansible_vars first (where it's stored during provisioning)
                                            ansible_vars = provision_job.payload.get("ansible_vars", {})
                                            if isinstance(ansible_vars, dict):
                                                logger.info(f"Ansible vars keys: {list(ansible_vars.keys())[:20]}...")  # Log first 20 keys
                                                manage_password = ansible_vars.get("mysql_management_password")
                                                if manage_password:
                                                    password_source = "provision job ansible_vars"
                                                    logger.info(f"✅ Found mysql_management_password in provision job ansible_vars for cluster {cluster_id}")
                                                    # Try to store it to Vault and labels for future use
                                                    try:
                                                        from ..services.vault_client import get_vault_client
                                                        vault = get_vault_client()
                                                        if vault:
                                                            vault_path = f"clusters/{cluster_id}/mysql/passwords"
                                                            # Get existing secrets first
                                                            existing_secrets = vault.get_secret(vault_path) or {}
                                                            existing_secrets["mysql_management_password"] = manage_password
                                                            if vault.put_secret(vault_path, existing_secrets):
                                                                logger.info(f"✅ Stored mysql_management_password to Vault for future use")
                                                    except Exception as vault_store_err:
                                                        logger.warning(f"Could not store management password to Vault: {vault_store_err}")
                                                    
                                                    # Also store to cluster labels as fallback
                                                    try:
                                                        if not isinstance(cluster.labels, dict):
                                                            cluster.labels = {}
                                                        cluster.labels["mysql_management_password"] = manage_password
                                                        db.commit()
                                                        logger.info(f"✅ Stored mysql_management_password to cluster labels for future use")
                                                    except Exception as label_store_err:
                                                        logger.warning(f"Could not store management password to cluster labels: {label_store_err}")
                                                else:
                                                    logger.warning(f"mysql_management_password not found in ansible_vars. Available keys: {list(ansible_vars.keys())}")
                                            else:
                                                logger.warning(f"ansible_vars is not a dict, type: {type(ansible_vars)}")
                                            
                                            # Fallback to node_config if not in ansible_vars
                                            if not manage_password:
                                                node_config = provision_job.payload.get("node_config", {})
                                                if isinstance(node_config, dict):
                                                    logger.info(f"Checking node_config for mysql_management_password")
                                                    manage_password = node_config.get("mysql_management_password")
                                                    if manage_password:
                                                        password_source = "provision job node_config"
                                                        logger.info(f"✅ Found mysql_management_password in provision job node_config for cluster {cluster_id}")
                                                else:
                                                    logger.warning(f"node_config is not a dict, type: {type(node_config)}")
                                        else:
                                            logger.warning(f"Provision job payload is not a dict, type: {type(provision_job.payload)}")
                                    else:
                                        logger.warning(f"No provision job found for cluster {cluster_id}")
                                except Exception as e:
                                    logger.error(f"Could not get management password from job: {e}", exc_info=True)
                            
                            if not manage_password:
                                logger.warning(f"mysql_management_password not found in Vault, labels, or provision job for cluster {cluster_id}")
                                logger.warning(f"Available label keys: {list(labels.keys())}")
                            
                            if manage_password:
                                # Use "management" as username
                                mysql_host_manage = primary_node.ip if primary_node and primary_node.ip else None
                                mysql_port_manage = 3306
                                mysql_user_manage = "management"
                                
                                logger.info(f"Attempting to clear query statistics using DELETE with management user (password from {password_source})")
                                
                                conn = pymysql.connect(
                                    host=mysql_host_manage,
                                    port=mysql_port_manage,
                                    user=mysql_user_manage,
                                    password=manage_password,
                                    database=mysql_database,
                                    connect_timeout=10,
                                    read_timeout=30,
                                    write_timeout=30,
                                    cursorclass=pymysql.cursors.DictCursor
                                )
                                
                                with conn.cursor() as cur_del:
                                    # DELETE requires DELETE privilege which management user has
                                    cur_del.execute("DELETE FROM performance_schema.events_statements_summary_by_digest")
                                    conn.commit()
                                    logger.info(f"Successfully cleared MySQL query statistics using DELETE with management user for cluster {cluster_id}")
                                    return {
                                        "success": True,
                                        "message": "Query statistics cleared successfully (using DELETE method)"
                                    }
                            else:
                                # Last resort: try using get_cluster_connection_string to see if it can find the password
                                logger.warning(f"Trying get_cluster_connection_string as last resort for management user")
                                conn_string_manage = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_management_user=True)
                                if conn_string_manage:
                                    parsed_manage = urlparse(conn_string_manage)
                                    mysql_user_from_conn = unquote_plus(parsed_manage.username) if parsed_manage.username else None
                                    mysql_password_from_conn = unquote_plus(parsed_manage.password) if parsed_manage.password else None
                                    
                                    # Only use if username is "management" (not exporter fallback)
                                    if mysql_user_from_conn == "management" and mysql_password_from_conn:
                                        mysql_host_manage = primary_node.ip if primary_node and primary_node.ip else parsed_manage.hostname
                                        mysql_port_manage = parsed_manage.port or 3306
                                        
                                        logger.info(f"Using management user from get_cluster_connection_string")
                                        conn = pymysql.connect(
                                            host=mysql_host_manage,
                                            port=mysql_port_manage,
                                            user=mysql_user_from_conn,
                                            password=mysql_password_from_conn,
                                            database=mysql_database,
                                            connect_timeout=10,
                                            read_timeout=30,
                                            write_timeout=30,
                                            cursorclass=pymysql.cursors.DictCursor
                                        )
                                        
                                        with conn.cursor() as cur_del:
                                            cur_del.execute("DELETE FROM performance_schema.events_statements_summary_by_digest")
                                            conn.commit()
                                            logger.info(f"Successfully cleared MySQL query statistics using DELETE with management user (from connection string) for cluster {cluster_id}")
                                            return {
                                                "success": True,
                                                "message": "Query statistics cleared successfully (using DELETE method)"
                                            }
                                
                                # Last resort: try using root user for DELETE (if root can connect)
                                logger.warning(f"Management password not found, trying root user for DELETE as last resort")
                                root_delete_success = False
                                root_delete_error = None
                                try:
                                    conn_string_root = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
                                    if conn_string_root:
                                        parsed_root = urlparse(conn_string_root)
                                        mysql_host_root = primary_node.ip if primary_node and primary_node.ip else parsed_root.hostname
                                        mysql_port_root = parsed_root.port or 3306
                                        mysql_user_root = unquote_plus(parsed_root.username) if parsed_root.username else "root"
                                        mysql_password_root = unquote_plus(parsed_root.password) if parsed_root.password else ""
                                        
                                        logger.info(f"Attempting root user DELETE: host={mysql_host_root}, port={mysql_port_root}, user={mysql_user_root}, has_password={bool(mysql_password_root)}")
                                        
                                        if mysql_password_root:
                                            try:
                                                conn = pymysql.connect(
                                                    host=mysql_host_root,
                                                    port=mysql_port_root,
                                                    user=mysql_user_root,
                                                    password=mysql_password_root,
                                                    database=mysql_database,
                                                    connect_timeout=10,
                                                    read_timeout=30,
                                                    write_timeout=30,
                                                    cursorclass=pymysql.cursors.DictCursor
                                                )
                                                
                                                with conn.cursor() as cur_root:
                                                    cur_root.execute("DELETE FROM performance_schema.events_statements_summary_by_digest")
                                                    conn.commit()
                                                    logger.info(f"Successfully cleared MySQL query statistics using DELETE with root user (fallback) for cluster {cluster_id}")
                                                    root_delete_success = True
                                                    return {
                                                        "success": True,
                                                        "message": "Query statistics cleared successfully (using DELETE method with root user)"
                                                    }
                                            except pymysql.Error as root_conn_err:
                                                error_code = getattr(root_conn_err, 'args', [0])[0] if hasattr(root_conn_err, 'args') and root_conn_err.args else None
                                                error_msg = str(root_conn_err)
                                                root_delete_error = f"MySQL error {error_code}: {error_msg}"
                                                logger.error(f"Root user DELETE failed: {root_delete_error}")
                                            except Exception as root_conn_ex:
                                                root_delete_error = f"Connection error: {str(root_conn_ex)}"
                                                logger.error(f"Root user DELETE connection exception: {root_delete_error}", exc_info=True)
                                        else:
                                            root_delete_error = "Root password not found in connection string"
                                            logger.warning(root_delete_error)
                                    else:
                                        root_delete_error = "Could not get root user connection string"
                                        logger.warning(root_delete_error)
                                except Exception as root_err:
                                    root_delete_error = f"Exception: {str(root_err)}"
                                    logger.error(f"Root user DELETE exception: {root_delete_error}", exc_info=True)
                                
                                if not root_delete_success:
                                    error_detail = f"Cannot clear query statistics: mysql_management_password not found in Vault/cluster labels"
                                    if root_delete_error:
                                        error_detail += f", and root user DELETE failed ({root_delete_error})"
                                    error_detail += f".\n\n"
                                    error_detail += f"SOLUTION: Please store mysql_management_password in one of these locations:\n"
                                    error_detail += f"1. Vault: vault kv put clusters/{cluster_id}/mysql/passwords mysql_management_password='<password>'\n"
                                    error_detail += f"2. Cluster labels: Update cluster labels with key 'mysql_management_password'\n\n"
                                    error_detail += f"Note: User 'management' exists in MySQL but password is not configured in the system."
                                    
                                    raise HTTPException(
                                        status_code=500,
                                        detail=error_detail
                                    )
                        else:
                            raise
            except HTTPException:
                raise
            except pymysql.Error as e:
                error_code = getattr(e, 'args', [0])[0] if hasattr(e, 'args') and e.args else None
                error_msg = str(e)
                logger.error(f"MySQL error clearing query statistics: {error_msg} (code: {error_code})")
                raise HTTPException(status_code=500, detail=f"Failed to clear query statistics: {error_msg}")
            finally:
                if conn and conn.open:
                    conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error clearing query statistics: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to clear query statistics: {str(e)}")


class ExplainRequest(BaseModel):
    query: str = Field(..., description="SQL query to explain")
    database: Optional[str] = Field("postgres", description="Database name to execute query against")
    analyze: bool = Field(True, description="Run EXPLAIN ANALYZE instead of EXPLAIN")
    verbose: bool = Field(False, description="Include verbose output")
    buffers: bool = Field(False, description="Include buffer usage statistics")
    format: str = Field("json", description="Output format: json, text, or xml")


class QueryPlanNode(BaseModel):
    """Represents a node in the query execution plan tree"""
    node_type: str
    relation_name: Optional[str] = None
    alias: Optional[str] = None
    startup_cost: Optional[float] = None
    total_cost: Optional[float] = None
    plan_rows: Optional[int] = None
    plan_width: Optional[int] = None
    actual_startup_time: Optional[float] = None
    actual_total_time: Optional[float] = None
    actual_rows: Optional[int] = None
    actual_loops: Optional[int] = None
    shared_hit_blocks: Optional[int] = None
    shared_read_blocks: Optional[int] = None
    shared_dirtied_blocks: Optional[int] = None
    shared_written_blocks: Optional[int] = None
    local_hit_blocks: Optional[int] = None
    local_read_blocks: Optional[int] = None
    local_dirtied_blocks: Optional[int] = None
    local_written_blocks: Optional[int] = None
    temp_read_blocks: Optional[int] = None
    temp_written_blocks: Optional[int] = None
    filter: Optional[str] = None
    join_type: Optional[str] = None
    index_name: Optional[str] = None
    index_condition: Optional[str] = None
    hash_condition: Optional[str] = None
    merge_condition: Optional[str] = None
    sort_key: Optional[str] = None
    sort_method: Optional[str] = None
    sort_space_used: Optional[int] = None
    group_key: Optional[str] = None
    strategy: Optional[str] = None
    children: List["QueryPlanNode"] = Field(default_factory=list)

    class Config:
        # Allow recursive models
        json_encoders = {
            'QueryPlanNode': lambda v: v.dict() if hasattr(v, 'dict') else v
        }


class IndexRecommendation(BaseModel):
    """Index recommendation based on query plan analysis"""
    table_name: str
    columns: List[str]
    index_type: str = "btree"
    reason: str
    estimated_benefit: Optional[str] = None
    priority: str = "medium"  # low, medium, high


class CostAnalysis(BaseModel):
    """Cost analysis of the query plan"""
    total_cost: float
    total_time: Optional[float] = None
    total_rows: Optional[int] = None
    buffer_hit_ratio: Optional[float] = None
    sequential_scans: int = 0
    index_scans: int = 0
    expensive_operations: List[str] = []
    warnings: List[str] = []


class ExplainResponse(BaseModel):
    """Response from EXPLAIN query"""
    query: str
    plan: QueryPlanNode
    raw_plan: Dict[str, Any]
    cost_analysis: CostAnalysis
    index_recommendations: List[IndexRecommendation] = []
    execution_time_ms: Optional[float] = None
    format: str = "json"


def _parse_plan_node(plan_data: Dict[str, Any]) -> QueryPlanNode:
    """Parse a plan node from PostgreSQL EXPLAIN JSON output"""
    node = QueryPlanNode(
        node_type=plan_data.get("Node Type", "Unknown"),
        relation_name=plan_data.get("Relation Name"),
        alias=plan_data.get("Alias"),
        startup_cost=plan_data.get("Startup Cost"),
        total_cost=plan_data.get("Total Cost"),
        plan_rows=plan_data.get("Plan Rows"),
        plan_width=plan_data.get("Plan Width"),
        actual_startup_time=plan_data.get("Actual Startup Time"),
        actual_total_time=plan_data.get("Actual Total Time"),
        actual_rows=plan_data.get("Actual Rows"),
        actual_loops=plan_data.get("Actual Loops"),
        shared_hit_blocks=plan_data.get("Shared Hit Blocks"),
        shared_read_blocks=plan_data.get("Shared Read Blocks"),
        shared_dirtied_blocks=plan_data.get("Shared Dirtied Blocks"),
        shared_written_blocks=plan_data.get("Shared Written Blocks"),
        local_hit_blocks=plan_data.get("Local Hit Blocks"),
        local_read_blocks=plan_data.get("Local Read Blocks"),
        local_dirtied_blocks=plan_data.get("Local Dirtied Blocks"),
        local_written_blocks=plan_data.get("Local Written Blocks"),
        temp_read_blocks=plan_data.get("Temp Read Blocks"),
        temp_written_blocks=plan_data.get("Temp Written Blocks"),
        filter=plan_data.get("Filter"),
        join_type=plan_data.get("Join Type"),
        index_name=plan_data.get("Index Name"),
        index_condition=plan_data.get("Index Condition"),
        hash_condition=plan_data.get("Hash Condition"),
        merge_condition=plan_data.get("Merge Condition"),
        sort_key=plan_data.get("Sort Key"),
        sort_method=plan_data.get("Sort Method"),
        sort_space_used=plan_data.get("Sort Space Used"),
        group_key=plan_data.get("Group Key"),
        strategy=plan_data.get("Strategy"),
        children=[]
    )
    
    # Recursively parse children
    if "Plans" in plan_data:
        for child_plan in plan_data["Plans"]:
            node.children.append(_parse_plan_node(child_plan))
    
    return node


def _analyze_costs(plan_node: QueryPlanNode, analysis: CostAnalysis) -> None:
    """Recursively analyze costs in the plan tree"""
    if plan_node.total_cost:
        if plan_node.total_cost > analysis.total_cost:
            analysis.total_cost = plan_node.total_cost
    
    if plan_node.actual_total_time:
        if analysis.total_time is None:
            analysis.total_time = 0
        analysis.total_time += plan_node.actual_total_time * (plan_node.actual_loops or 1)
    
    if plan_node.actual_rows:
        if analysis.total_rows is None:
            analysis.total_rows = 0
        analysis.total_rows += plan_node.actual_rows * (plan_node.actual_loops or 1)
    
    # Count scan types
    node_type_lower = plan_node.node_type.lower()
    if "seq scan" in node_type_lower:
        analysis.sequential_scans += 1
        if plan_node.relation_name:
            analysis.warnings.append(f"Sequential scan on {plan_node.relation_name} (cost: {plan_node.total_cost})")
    elif "index" in node_type_lower and "scan" in node_type_lower:
        analysis.index_scans += 1
    
    # Detect expensive operations
    if plan_node.total_cost and plan_node.total_cost > 1000:
        analysis.expensive_operations.append(
            f"{plan_node.node_type} on {plan_node.relation_name or 'unknown'} (cost: {plan_node.total_cost:.2f})"
        )
    
    # Calculate buffer hit ratio
    if plan_node.shared_hit_blocks is not None and plan_node.shared_read_blocks is not None:
        total_blocks = plan_node.shared_hit_blocks + plan_node.shared_read_blocks
        if total_blocks > 0:
            hit_ratio = plan_node.shared_hit_blocks / total_blocks
            if analysis.buffer_hit_ratio is None:
                analysis.buffer_hit_ratio = hit_ratio
            else:
                # Average buffer hit ratios
                analysis.buffer_hit_ratio = (analysis.buffer_hit_ratio + hit_ratio) / 2
    
    # Recursively analyze children
    for child in plan_node.children:
        _analyze_costs(child, analysis)


def _generate_index_recommendations(plan_node: QueryPlanNode, recommendations: List[IndexRecommendation]) -> None:
    """Generate index recommendations based on plan analysis"""
    node_type_lower = plan_node.node_type.lower()
    
    # Sequential scan recommendation
    if "seq scan" in node_type_lower and plan_node.relation_name and plan_node.filter:
        # Extract column names from filter
        filter_str = plan_node.filter or ""
        # Simple heuristic: look for column patterns in filter
        import re
        # Match patterns like "column_name = ..." or "column_name > ..."
        column_matches = re.findall(r'\(?([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)\)?\s*[<>=!]', filter_str)
        
        if column_matches:
            # Remove table prefix if present
            columns = [col.split('.')[-1] for col in column_matches if col]
            if columns:
                recommendations.append(IndexRecommendation(
                    table_name=plan_node.relation_name,
                    columns=columns[:3],  # Limit to 3 columns
                    index_type="btree",
                    reason=f"Sequential scan detected with filter on {', '.join(columns)}",
                    estimated_benefit=f"May reduce cost from {plan_node.total_cost:.2f}",
                    priority="high" if plan_node.total_cost and plan_node.total_cost > 100 else "medium"
                ))
    
    # Missing index on join condition
    if plan_node.join_type and plan_node.merge_condition:
        # Extract table and column from merge condition
        import re
        matches = re.findall(r'\(?([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*)?)\)?\s*=', plan_node.merge_condition)
        if matches and len(matches) >= 2:
            # This is a simplified approach - in production, would need better parsing
            pass
    
    # Recursively check children
    for child in plan_node.children:
        _generate_index_recommendations(child, recommendations)


class QueryTuneRequest(BaseModel):
    """Request payload for query tuning AI endpoint"""
    query: str = Field(..., description="SQL query text to analyze and tune")
    database: Optional[str] = Field(None, description="Database name where the query runs")
    username: Optional[str] = Field(None, description="Database user executing the query")
    application_name: Optional[str] = Field(None, description="Application name from pg_stat_activity")
    duration_seconds: Optional[float] = Field(None, description="Observed query duration in seconds")
    calls: Optional[int] = Field(None, description="Number of times the query was executed")
    mean_time_ms: Optional[float] = Field(None, description="Average execution time in milliseconds")
    rows: Optional[int] = Field(None, description="Average or total rows processed")
    category: Optional[str] = Field(
        None,
        description="Optional workload category hint (e.g. 'oltp', 'olap', 'reporting', 'batch')",
    )


@router.post("/tune", response_model=Dict[str, Any])
async def tune_query(
    cluster_id: str,
    payload: QueryTuneRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Ask the AI engine for tuning recommendations for a single slow query.

    The payload should include at least the SQL text, and optionally execution
    statistics (duration, calls, rows) and category hints.
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration is not configured. Set OPENROUTER_API_KEY in control-plane .env to enable AI recommendations.",
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if not engine_lower.startswith("postgres"):
        raise HTTPException(
            status_code=400,
            detail="Query tuning AI is only supported for PostgreSQL clusters",
        )

    try:
        stats: Dict[str, Any] = {
            "database": payload.database,
            "username": payload.username,
            "application_name": payload.application_name,
            "duration_seconds": payload.duration_seconds,
            "calls": payload.calls,
            "mean_time_ms": payload.mean_time_ms,
            "rows": payload.rows,
            "category": payload.category,
        }

        result = generate_postgres_query_tuning_recommendations(
            cluster=cluster,
            query=payload.query,
            stats={k: v for k, v in stats.items() if v is not None},
        )

        if not result.get("success"):
            raise HTTPException(
                status_code=502,
                detail=result.get("error", "Failed to generate query tuning recommendations"),
            )

        record_ai_usage(db, org, result)
        return result
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error in query tuning endpoint: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate query tuning recommendations: {str(e)}",
        )


@router.post("/explain/ai", response_model=Dict[str, Any])
async def explain_query_with_ai(
    cluster_id: str,
    request: ExplainRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Execute EXPLAIN/EXPLAIN ANALYZE for a query and ask the AI engine
    to provide a human-friendly explanation and recommendations.
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration is not configured. Set OPENROUTER_API_KEY in control-plane .env to enable AI recommendations.",
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if "postgres" not in engine_lower:
        raise HTTPException(
            status_code=400,
            detail="AI explain assistant is only supported for PostgreSQL clusters",
        )

    # Reuse existing explain_query logic to get the plan summary when possible.
    # For parameterized queries (placeholders like $1) EXPLAIN may fail; in that
    # case we fall back to an AI-only explanation based on the raw SQL text.
    explain_dict: Dict[str, Any]
    try:
        explain_response = await explain_query(cluster_id, request, db)
        if hasattr(explain_response, "dict"):
            explain_dict = explain_response.dict()
        else:
            explain_dict = explain_response  # type: ignore[assignment]
    except HTTPException as http_exc:
        detail = str(getattr(http_exc, "detail", http_exc))
        if "there is no parameter $" in detail or "there is no parameter " in detail:
            # Fallback: parameter placeholders ($1, $2, ...) present and not bound.
            # Build a minimal context so AI can still reason about the query text.
            explain_dict = {
                "query": request.query,
                "cost_analysis": {
                    "warnings": [
                        "Query contains PostgreSQL parameter placeholders like $1/$2. "
                        "EXPLAIN plan could not be executed without parameter values. "
                        "Please reason from the SQL text and known patterns.",
                    ],
                    "expensive_operations": [],
                    "sequential_scans": 0,
                    "index_scans": 0,
                },
                "index_recommendations": [],
            }
        else:
            # Propagate other EXPLAIN errors as-is
            raise
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error executing EXPLAIN before AI explain: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to execute EXPLAIN: {str(e)}",
        )

    try:
        ai_result = generate_postgres_explain_assistant(cluster=cluster, explain=explain_dict)
        if not ai_result.get("success"):
            raise HTTPException(
                status_code=502,
                detail=ai_result.get(
                    "error",
                    "Failed to generate AI explanation for query plan",
                ),
            )

        record_ai_usage(db, org, ai_result)
        return {
            "success": True,
            "cluster_id": ai_result.get("cluster_id"),
            "engine": ai_result.get("engine"),
            "version": ai_result.get("version"),
            "generated_at": ai_result.get("generated_at"),
            "explanation": ai_result.get("explanation"),
            "model": ai_result.get("model"),
            "usage": ai_result.get("usage"),
            "explain": explain_dict,
        }
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error in AI explain endpoint: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate AI explanation for query plan: {str(e)}",
        )


def _parse_mysql_explain_node(data: Any) -> QueryPlanNode:
    """Best-effort map of MySQL/MariaDB EXPLAIN FORMAT=JSON into QueryPlanNode."""
    if data is None:
        return QueryPlanNode(node_type="Empty", children=[])
    if isinstance(data, list):
        return QueryPlanNode(
            node_type="list",
            children=[_parse_mysql_explain_node(item) for item in data],
        )
    if not isinstance(data, dict):
        return QueryPlanNode(node_type=str(data), children=[])

    if "query_block" in data:
        qb = data["query_block"] or {}
        children: List[QueryPlanNode] = []
        if isinstance(qb, dict):
            if "nested_loop" in qb:
                nl = qb["nested_loop"]
                if isinstance(nl, list):
                    children.append(
                        QueryPlanNode(
                            node_type="nested_loop",
                            children=[_parse_mysql_explain_node(item) for item in nl],
                        )
                    )
                else:
                    children.append(_parse_mysql_explain_node(nl))
            if "table" in qb:
                children.append(_parse_mysql_explain_node(qb["table"]))
            if "ordering_operation" in qb:
                children.append(_parse_mysql_explain_node(qb["ordering_operation"]))
            if "grouping_operation" in qb:
                children.append(_parse_mysql_explain_node(qb["grouping_operation"]))
            if "duplicates_removal" in qb:
                children.append(_parse_mysql_explain_node(qb["duplicates_removal"]))
            if "query_block" in qb:
                children.append(_parse_mysql_explain_node({"query_block": qb["query_block"]}))
        return QueryPlanNode(
            node_type="query_block",
            plan_rows=_safe_int(qb.get("rows") if isinstance(qb, dict) else None),
            children=children,
        )

    if "nested_loop" in data and isinstance(data["nested_loop"], list):
        return QueryPlanNode(
            node_type="nested_loop",
            children=[_parse_mysql_explain_node(item) for item in data["nested_loop"]],
        )

    # MariaDB wraps table nodes as {"table": {...}} inside nested_loop entries
    if "table" in data and isinstance(data["table"], dict) and "access_type" not in data:
        return _parse_mysql_explain_node(data["table"])

    # table / access node
    if data.get("message") and not data.get("access_type") and not data.get("table_name"):
        return QueryPlanNode(node_type="note", filter=str(data.get("message")), children=[])

    access = data.get("access_type") or data.get("table_type")
    node_type = str(access or data.get("operation") or "table")
    table_name = data.get("table_name") or data.get("table")
    if isinstance(table_name, dict):
        table_name = table_name.get("table_name") or table_name.get("name")
    key = data.get("key") or data.get("key_name")
    used_columns = data.get("used_columns") or data.get("used_key_parts")
    filter_text = None
    if data.get("attached_condition"):
        filter_text = str(data.get("attached_condition"))
    elif data.get("ref"):
        filter_text = f"ref={data.get('ref')}"

    children = []
    for nested_key in ("nested_loop", "materialized_from_subquery", "ordering_operation"):
        if nested_key in data:
            children.append(_parse_mysql_explain_node(data[nested_key]))

    return QueryPlanNode(
        node_type=node_type,
        relation_name=str(table_name) if table_name else None,
        index_name=str(key) if key else None,
        index_condition=", ".join(map(str, used_columns)) if isinstance(used_columns, list) else (
            str(used_columns) if used_columns else None
        ),
        plan_rows=_safe_int(data.get("rows")),
        filter=filter_text,
        children=children,
    )


def _safe_int(value: Any) -> Optional[int]:
    try:
        if value is None:
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _run_mysql_explain(cluster_id: str, request: ExplainRequest, db: Session) -> ExplainResponse:
    """Run MySQL/MariaDB EXPLAIN [ANALYZE] FORMAT=JSON and map into ExplainResponse."""
    import json
    import time
    from urllib.parse import unquote_plus, urlparse

    import pymysql

    start_time = time.time()
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    primary_node = (
        db.query(Node)
        .filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"]),
        )
        .first()
    )
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    if not primary_node or not primary_node.ip:
        raise HTTPException(status_code=400, detail="No MySQL/MariaDB node found")

    database = (request.database or "mysql").strip() or "mysql"
    conn_string = get_cluster_connection_string(
        cluster, primary_node, database, db, use_monitoring_user=True
    )
    if not conn_string:
        conn_string = get_cluster_connection_string(
            cluster, primary_node, database, db, use_monitoring_user=False
        )
    if not conn_string:
        raise HTTPException(status_code=500, detail="Cannot establish MySQL connection")

    parsed = urlparse(conn_string.replace("mysql+pymysql://", "mysql://"))
    host = primary_node.ip or parsed.hostname
    port = int(parsed.port or 3306)
    user = unquote_plus(parsed.username) if parsed.username else "root"
    password = unquote_plus(parsed.password) if parsed.password else ""

    sql, use_analyze, warnings = _prepare_mysql_explain_sql(request.query, bool(request.analyze))
    # Prefer FORMAT=JSON. ANALYZE when requested and no placeholders were substituted away.
    if use_analyze:
        explain_sql = f"EXPLAIN ANALYZE FORMAT=JSON {sql}"
    else:
        explain_sql = f"EXPLAIN FORMAT=JSON {sql}"

    try:
        conn = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            connect_timeout=8,
            read_timeout=30,
            write_timeout=30,
            cursorclass=pymysql.cursors.DictCursor,
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Cannot connect to MySQL: {e}")

    plan_data: Any = None
    plan_text = ""
    try:
        with conn.cursor() as cur:
            try:
                cur.execute(explain_sql)
            except Exception as first_err:
                # Fallback: plain EXPLAIN FORMAT=JSON (no ANALYZE) or classic tabular EXPLAIN
                if use_analyze:
                    warnings.append(f"EXPLAIN ANALYZE unsupported ({first_err}); fell back to EXPLAIN FORMAT=JSON.")
                    try:
                        cur.execute(f"EXPLAIN FORMAT=JSON {sql}")
                    except Exception as second_err:
                        warnings.append(f"FORMAT=JSON failed ({second_err}); fell back to tabular EXPLAIN.")
                        cur.execute(f"EXPLAIN {sql}")
                        rows = cur.fetchall() or []
                        plan_text = "\n".join(str(r) for r in rows)
                        plan_data = {"text": plan_text, "rows": rows}
                else:
                    warnings.append(f"FORMAT=JSON failed ({first_err}); fell back to tabular EXPLAIN.")
                    cur.execute(f"EXPLAIN {sql}")
                    rows = cur.fetchall() or []
                    plan_text = "\n".join(str(r) for r in rows)
                    plan_data = {"text": plan_text, "rows": rows}

            if plan_data is None:
                row = cur.fetchone() or {}
                # MySQL returns {"EXPLAIN": "<json string>"}; MariaDB may return JSON directly
                raw = None
                for key in ("EXPLAIN", "explain", "JSON", "json"):
                    if key in row:
                        raw = row[key]
                        break
                if raw is None and len(row) == 1:
                    raw = next(iter(row.values()))
                if isinstance(raw, (bytes, bytearray)):
                    raw = raw.decode("utf-8", errors="replace")
                if isinstance(raw, str):
                    try:
                        plan_data = json.loads(raw)
                    except json.JSONDecodeError:
                        plan_data = {"text": raw}
                        plan_text = raw
                elif isinstance(raw, (dict, list)):
                    plan_data = raw
                else:
                    plan_data = {"raw": row}
    finally:
        conn.close()

    if isinstance(plan_data, dict) and "text" in plan_data and "query_block" not in plan_data:
        plan_node = QueryPlanNode(node_type="Text Format", children=[])
    else:
        plan_node = _parse_mysql_explain_node(plan_data)

    # Simple cost heuristic from estimated rows on root/children
    est_rows = plan_node.plan_rows or 0
    cost_analysis = CostAnalysis(
        total_cost=float(est_rows or 0),
        sequential_scans=1 if (plan_node.node_type or "").lower() in ("all", "index") else 0,
        index_scans=1 if plan_node.index_name else 0,
        warnings=warnings,
    )

    return ExplainResponse(
        query=request.query,
        plan=plan_node,
        raw_plan=plan_data if isinstance(plan_data, dict) else {"plan": plan_data},
        cost_analysis=cost_analysis,
        index_recommendations=[],
        execution_time_ms=(time.time() - start_time) * 1000,
        format=request.format or "json",
    )


def _run_clickhouse_explain(cluster_id: str, request: ExplainRequest, db: Session) -> ExplainResponse:
    """Run ClickHouse EXPLAIN SYNTAX / PLAN / PIPELINE via SSH and return ExplainResponse."""
    from ..routers.clusters import _resolve_clickhouse_host, _resolve_cluster_ssh_config
    import time
    import shlex
    start_time = time.time()
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    try:
        host, port = _resolve_clickhouse_host(cluster, db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    try:
        import paramiko
    except ImportError:
        raise HTTPException(status_code=503, detail="paramiko required for ClickHouse EXPLAIN. pip install paramiko")
    db_name = (request.database or "default").strip() or "default"
    q = request.query.strip()
    out = {"syntax": "", "plan": "", "pipeline": ""}
    for key, explain_type in [("syntax", "EXPLAIN SYNTAX"), ("plan", "EXPLAIN PLAN"), ("pipeline", "EXPLAIN PIPELINE")]:
        cmd = f"clickhouse-client -h 127.0.0.1 --port {port} --database={shlex.quote(db_name)} --query={shlex.quote(explain_type + ' ' + q)} 2>&1"
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            connect_kwargs = {"hostname": host, "port": ssh_config.get("port", 22), "username": ssh_config.get("user", "root"), "timeout": 15}
            if ssh_config.get("key_path"):
                connect_kwargs["key_filename"] = ssh_config["key_path"]
            elif ssh_config.get("password"):
                connect_kwargs["password"] = ssh_config["password"]
            ssh.connect(**connect_kwargs)
            _, stdout, stderr = ssh.exec_command(cmd, timeout=30)
            out[key] = (stdout.read().decode("utf-8", errors="replace") or "").strip()
            err = (stderr.read().decode("utf-8", errors="replace") or "").strip()
            if err and not out[key]:
                out[key] = f"(error: {err})"
            ssh.close()
        except Exception as e:
            out[key] = f"(error: {str(e)})"
    execution_time_ms = (time.time() - start_time) * 1000
    return ExplainResponse(
        query=request.query,
        plan=QueryPlanNode(node_type="ClickHouse", children=[]),
        raw_plan=out,
        cost_analysis=CostAnalysis(total_cost=0),
        index_recommendations=[],
        execution_time_ms=execution_time_ms,
        format="text"
    )


@router.post("/explain", response_model=ExplainResponse)
async def explain_query(
    cluster_id: str,
    request: ExplainRequest,
    db: Session = Depends(get_db)
):
    """Execute EXPLAIN or EXPLAIN ANALYZE on a query and return the execution plan.

    Supports PostgreSQL, MySQL/MariaDB/Percona, and ClickHouse.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    if engine_lower == "clickhouse":
        return _run_clickhouse_explain(cluster_id, request, db)
    if (
        engine_lower in ("mysql", "mariadb", "percona")
        or "mysql" in engine_lower
        or "mariadb" in engine_lower
        or "galera" in engine_lower
    ):
        return _run_mysql_explain(cluster_id, request, db)
    if cluster.engine != "postgresql" and not (engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")):
        raise HTTPException(
            status_code=400,
            detail="Query explain supported for PostgreSQL, MySQL/MariaDB, and ClickHouse only",
        )
    
    import time
    start_time = time.time()
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from psycopg.errors import OperationalError, SyntaxError as PGSyntaxError
        from urllib.parse import urlparse
        import json
        
        parsed = urlparse(conn_string)
        
        try:
            from ..services.cloud_sql import postgres_tls

            conn = connect(
                host=parsed.hostname,
                port=parsed.port or 5432,
                user=unquote(parsed.username or "") or "postgres",
                password=unquote(parsed.password or ""),
                dbname=request.database,
                connect_timeout=10,
                row_factory=dict_row,
                **postgres_tls(parsed.hostname),
            )
        except OperationalError as e:
            error_msg = str(e)
            logger.error(f"Connection failed: {error_msg}")
            raise HTTPException(
                status_code=503,
                detail=f"Cannot connect to PostgreSQL: {error_msg}"
            )
        
        try:
            with conn.cursor() as cur:
                sql, use_analyze, placeholder_warnings = _prepare_explain_sql(
                    request.query, bool(request.analyze),
                )
                # Build EXPLAIN query
                explain_options = []
                if use_analyze:
                    explain_options.append("ANALYZE")
                if request.verbose:
                    explain_options.append("VERBOSE")
                if request.buffers:
                    explain_options.append("BUFFERS")
                
                format_option = request.format.upper()
                if format_option not in ["JSON", "TEXT", "XML", "YAML"]:
                    format_option = "JSON"
                
                explain_options.append(f"FORMAT {format_option}")
                
                explain_query_str = f"EXPLAIN ({', '.join(explain_options)}) {sql}"
                
                try:
                    cur.execute(explain_query_str)
                    
                    if format_option == "JSON":
                        result = cur.fetchone()
                        if not result or "QUERY PLAN" not in result:
                            raise HTTPException(status_code=500, detail="Unexpected EXPLAIN output format")
                        
                        plan_json = result["QUERY PLAN"]
                        if isinstance(plan_json, str):
                            plan_data = json.loads(plan_json)
                        else:
                            plan_data = plan_json
                        
                        # Extract the plan from the response
                        if isinstance(plan_data, list) and len(plan_data) > 0:
                            plan_data = plan_data[0]
                        
                        if "Plan" not in plan_data:
                            raise HTTPException(status_code=500, detail="Invalid EXPLAIN JSON format")
                        
                        raw_plan = plan_data["Plan"]
                        plan_node = _parse_plan_node(raw_plan)
                        
                        # Analyze costs
                        cost_analysis = CostAnalysis(
                            total_cost=raw_plan.get("Total Cost", 0),
                            sequential_scans=0,
                            index_scans=0,
                            expensive_operations=[],
                            warnings=list(placeholder_warnings),
                        )
                        _analyze_costs(plan_node, cost_analysis)
                        
                        # Generate index recommendations
                        index_recommendations = []
                        _generate_index_recommendations(plan_node, index_recommendations)
                        
                        # Remove duplicates from recommendations
                        seen = set()
                        unique_recommendations = []
                        for rec in index_recommendations:
                            key = (rec.table_name, tuple(rec.columns))
                            if key not in seen:
                                seen.add(key)
                                unique_recommendations.append(rec)
                        
                        execution_time = (time.time() - start_time) * 1000  # Convert to ms
                        
                        return ExplainResponse(
                            query=request.query,
                            plan=plan_node,
                            raw_plan=plan_data,
                            cost_analysis=cost_analysis,
                            index_recommendations=unique_recommendations,
                            execution_time_ms=execution_time,
                            format=request.format
                        )
                    else:
                        # For TEXT format, return as-is
                        result = cur.fetchall()
                        plan_text = "\n".join([row["QUERY PLAN"] for row in result])
                        
                        return ExplainResponse(
                            query=request.query,
                            plan=QueryPlanNode(node_type="Text Format", children=[]),
                            raw_plan={"text": plan_text},
                            cost_analysis=CostAnalysis(total_cost=0),
                            execution_time_ms=(time.time() - start_time) * 1000,
                            format=request.format
                        )
                        
                except PGSyntaxError as e:
                    raise HTTPException(
                        status_code=400,
                        detail=f"SQL syntax error: {str(e)}"
                    )
                except Exception as e:
                    error_msg = str(e)
                    if "timeout" in error_msg.lower():
                        raise HTTPException(
                            status_code=504,
                            detail="Query execution timeout. The query may be too complex or the database is overloaded."
                        )
                    raise HTTPException(
                        status_code=500,
                        detail=f"Failed to execute EXPLAIN: {error_msg}"
                    )
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error explaining query: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to explain query: {str(e)}")

