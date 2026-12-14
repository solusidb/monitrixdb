"""
Query Performance Insights Router
Provides query fingerprinting, historical trends, and optimization suggestions
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
import logging
import hashlib
import re

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string, open_postgres

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/queries", tags=["query-performance-insights"])


def _cloud_managed(cluster) -> bool:
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    return labels.get("cluster_type") == "cloud_managed"


def _postgres_conn(cluster, conn_string):
    """Cloud imports store the application database. pg_stat_statements is created there."""
    dbname = None if _cloud_managed(cluster) else "postgres"
    return open_postgres(conn_string, dbname=dbname, connect_timeout=8)


def _pgss_preload_detail(cluster) -> str:
    if _cloud_managed(cluster):
        return (
            "pg_stat_statements must be in shared_preload_libraries. "
            "Set it from Manage → Operations → Parameter group, then reboot the instance from AWS operations."
        )
    return (
        "pg_stat_statements must be loaded via shared_preload_libraries. "
        "Add 'pg_stat_statements' to shared_preload_libraries in postgresql.conf on each node, "
        "then restart PostgreSQL (or Patroni) to enable Query Performance Insights."
    )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class QueryFingerprint(BaseModel):
    fingerprint: str
    normalized_query: str
    original_query: str
    parameters_count: int


class QueryFingerprintListResponse(BaseModel):
    items: List[QueryFingerprint]
    total: int
    limit: int
    offset: int


class QueryTrend(BaseModel):
    fingerprint: str
    timestamp: str
    calls: int
    total_time: float
    mean_time: float
    max_time: float
    min_time: float


class QueryOptimizationSuggestion(BaseModel):
    fingerprint: str
    normalized_query: str
    issue: str
    recommendation: str
    priority: str  # "high", "medium", "low"
    estimated_impact: str


class QueryPerformanceInsightsResponse(BaseModel):
    cluster_id: str
    fingerprints: List[QueryFingerprint]
    trends: List[QueryTrend]
    suggestions: List[QueryOptimizationSuggestion]
    summary: Dict[str, Any]
    timestamp: str


def normalize_query(query: str) -> str:
    """Normalize SQL query by replacing literals with placeholders"""
    if not query:
        return ""
    
    # Remove comments
    query = re.sub(r'--.*$', '', query, flags=re.MULTILINE)
    query = re.sub(r'/\*.*?\*/', '', query, flags=re.DOTALL)
    
    # Replace string literals
    query = re.sub(r"'([^']|'')*'", "'?'", query)
    query = re.sub(r'"([^"]|"")*"', '"?"', query)
    
    # Replace numeric literals
    query = re.sub(r'\b\d+\.?\d*\b', '?', query)
    
    # Normalize whitespace
    query = ' '.join(query.split())
    
    return query.strip()


def generate_fingerprint(query: str) -> str:
    """Generate fingerprint hash for a query"""
    normalized = normalize_query(query)
    return hashlib.md5(normalized.encode()).hexdigest()


async def _get_query_fingerprints_internal(
    cluster_id: str,
    limit: int,
    offset: int,
    db: Session
) -> QueryFingerprintListResponse:
    """
    Get query fingerprints from pg_stat_statements.
    Fingerprints are normalized versions of queries that group similar queries together.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Query fingerprints only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # Get default database based on engine
        default_db = "mysql" if is_mysql else "postgres"
        # Use monitoring user for MySQL Performance tab endpoints (for reading performance_schema)
        # If monitoring user fails, fallback to management user or root user
        conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_monitoring_user=is_mysql)
        if not conn_string and is_mysql:
            # Try with management user as fallback
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=True)
        if not conn_string and is_mysql:
            # Try with root user as last fallback
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=False)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from urllib.parse import urlparse, unquote_plus
        parsed = urlparse(conn_string)
        
        if is_mysql:
            # MySQL connection using pymysql
            try:
                import pymysql
                import pymysql.cursors
            except ImportError:
                raise HTTPException(
                    status_code=500,
                    detail="pymysql is not installed. Please install it: pip install pymysql"
                )
            
            # ALWAYS use IP address from primary node, never use hostname from connection string
            if primary_node and primary_node.ip:
                host = primary_node.ip
                logger.info(f"Using primary node IP {host} for MySQL connection")
            elif cluster.endpoints and isinstance(cluster.endpoints, dict):
                # Extract IP from endpoint as fallback
                read_write = cluster.endpoints.get('read_write', '')
                if read_write and ':' in read_write:
                    host = read_write.split(':')[0]
                    logger.info(f"Using IP {host} from cluster endpoint for MySQL connection")
            else:
                # Last resort: use parsed hostname, but log warning
                host = parsed.hostname
                logger.warning(f"Using parsed hostname {host} as last resort - connection may fail")
            
            # Decode username and password from URL
            mysql_user = unquote_plus(parsed.username) if parsed.username else "monitoring"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            
            conn = pymysql.connect(
                host=host,
                port=parsed.port or 3306,
                user=mysql_user,
                password=mysql_password,
                database=parsed.path.lstrip("/") or "mysql",
                connect_timeout=5,
                cursorclass=pymysql.cursors.DictCursor
            )
            
            try:
                with conn.cursor() as cur:
                    # Check if performance_schema is enabled
                    cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
                    perf_check = cur.fetchone()
                    if not perf_check or perf_check.get('Value', '').upper() != 'ON':
                        raise HTTPException(
                            status_code=400,
                            detail="Performance Schema is not enabled. Please enable it in MySQL configuration."
                        )
                    
                    # Get query fingerprints from performance_schema
                    # First, get total count
                    cur.execute("""
                        SELECT COUNT(DISTINCT DIGEST) as total
                        FROM performance_schema.events_statements_summary_by_digest
                        WHERE DIGEST IS NOT NULL
                          AND DIGEST_TEXT IS NOT NULL
                          AND DIGEST_TEXT NOT LIKE 'SHOW%%'
                          AND DIGEST_TEXT NOT LIKE 'SELECT%%performance_schema%%'
                          AND DIGEST_TEXT NOT LIKE 'SELECT%%information_schema%%'
                          AND DIGEST_TEXT NOT LIKE 'SELECT%%mysql%%'
                    """)
                    total_result = cur.fetchone()
                    total = total_result.get('total', 0) if total_result else 0
                    
                    # Get query fingerprints with pagination
                    cur.execute("""
                        SELECT DISTINCT
                            DIGEST_TEXT as query,
                            DIGEST as queryid,
                            (SUM_TIMER_WAIT / NULLIF(COUNT_STAR, 0)) / 1000000000000 as avg_exec_time,
                            SCHEMA_NAME as database_name
                        FROM performance_schema.events_statements_summary_by_digest
                        WHERE DIGEST IS NOT NULL
                          AND DIGEST_TEXT IS NOT NULL
                          AND DIGEST_TEXT NOT LIKE 'SHOW%%'
                          AND DIGEST_TEXT NOT LIKE 'SELECT%%performance_schema%%'
                          AND DIGEST_TEXT NOT LIKE 'SELECT%%information_schema%%'
                          AND DIGEST_TEXT NOT LIKE 'SELECT%%mysql%%'
                        GROUP BY DIGEST, DIGEST_TEXT, SCHEMA_NAME
                        ORDER BY avg_exec_time DESC
                        LIMIT %s OFFSET %s
                    """, (limit, offset))
                    
                    results = cur.fetchall()
                    fingerprints = []
                    seen_fingerprints = set()
                    
                    for row in results:
                        query_text = row.get('query', '')
                        if not query_text:
                            continue
                        
                        normalized = normalize_query(query_text)
                        fingerprint_hash = generate_fingerprint(query_text)
                        
                        # Avoid duplicates
                        if fingerprint_hash in seen_fingerprints:
                            continue
                        seen_fingerprints.add(fingerprint_hash)
                        
                        # Count parameters (placeholders)
                        param_count = normalized.count('?')
                        
                        fingerprints.append(QueryFingerprint(
                            fingerprint=fingerprint_hash,
                            normalized_query=normalized,
                            original_query=query_text[:500],  # Truncate for display
                            parameters_count=param_count
                        ))
                    
                    return QueryFingerprintListResponse(
                        items=fingerprints,
                        total=total,
                        limit=limit,
                        offset=offset
                    )
            finally:
                conn.close()
        else:
            # PostgreSQL connection
            from psycopg import connect
            from psycopg.rows import dict_row
            
            conn = _postgres_conn(cluster, conn_string)
            
            try:
                with conn.cursor() as cur:
                    # Check if pg_stat_statements extension is available
                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'
                        ) as extension_exists
                    """)
                    ext_check = cur.fetchone()
                    if not ext_check or not ext_check.get('extension_exists'):
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                "pg_stat_statements is not created yet. After shared_preload_libraries includes it, create the extension in the SQL editor."
                                if _cloud_managed(cluster)
                                else "pg_stat_statements extension is not installed. Please install it first."
                            ),
                        )
                    
                    # First, get total count
                    cur.execute("""
                        SELECT COUNT(DISTINCT s.queryid) as total
                        FROM pg_stat_statements s
                        JOIN pg_database d ON d.oid = s.dbid
                        WHERE s.calls > 0
                          AND d.datname NOT IN ('template0', 'template1')
                          AND s.query NOT LIKE 'SELECT%%pg_stat%%'
                          AND s.query NOT LIKE 'SELECT%%pg_catalog%%'
                          AND s.query NOT LIKE 'SELECT%%information_schema%%'
                          AND s.query NOT LIKE '%%pg_stat_statements%%'
                          AND s.query NOT LIKE '%%pg_stat_activity%%'
                          AND s.query NOT LIKE '%%pg_stat_database%%'
                          AND s.query NOT LIKE '%%pg_stat_user_tables%%'
                          AND s.query NOT LIKE '%%pg_stat_user_indexes%%'
                          AND s.query NOT LIKE '%%pg_ls_waldir%%'
                          AND s.query NOT LIKE '%%pg_stat_archiver%%'
                          AND s.query NOT LIKE 'VACUUM%%'
                          AND s.query NOT LIKE 'ANALYZE%%'
                          AND s.query NOT LIKE 'REINDEX%%'
                          AND s.query NOT LIKE 'CLUSTER%%'
                    """)
                    total_result = cur.fetchone()
                    total = total_result.get('total', 0) if total_result else 0
                    
                    # Get query fingerprints with pagination
                    # Filter out internal PostgreSQL queries
                    # Note: Using DISTINCT with ORDER BY requires all ORDER BY expressions in SELECT
                    # Use %% to escape % in LIKE patterns for psycopg3
                    cur.execute("""
                        SELECT DISTINCT
                            s.query,
                            s.queryid,
                            (s.total_exec_time / NULLIF(s.calls, 0)) as avg_exec_time,
                            d.datname as database_name
                        FROM pg_stat_statements s
                        JOIN pg_database d ON d.oid = s.dbid
                        WHERE s.calls > 0
                          AND d.datname NOT IN ('template0', 'template1')
                          AND s.query NOT LIKE 'SELECT%%pg_stat%%'
                          AND s.query NOT LIKE 'SELECT%%pg_catalog%%'
                          AND s.query NOT LIKE 'SELECT%%information_schema%%'
                          AND s.query NOT LIKE '%%pg_stat_statements%%'
                          AND s.query NOT LIKE '%%pg_stat_activity%%'
                          AND s.query NOT LIKE '%%pg_stat_database%%'
                          AND s.query NOT LIKE '%%pg_stat_user_tables%%'
                          AND s.query NOT LIKE '%%pg_stat_user_indexes%%'
                          AND s.query NOT LIKE '%%pg_ls_waldir%%'
                          AND s.query NOT LIKE '%%pg_stat_archiver%%'
                          AND s.query NOT LIKE 'VACUUM%%'
                          AND s.query NOT LIKE 'ANALYZE%%'
                          AND s.query NOT LIKE 'REINDEX%%'
                          AND s.query NOT LIKE 'CLUSTER%%'
                        ORDER BY avg_exec_time DESC
                        LIMIT %s OFFSET %s
                    """, (limit, offset))
                    
                    results = cur.fetchall()
                    fingerprints = []
                    seen_fingerprints = set()
                    
                    for row in results:
                        query_text = row.get('query', '')
                        if not query_text:
                            continue
                        
                        normalized = normalize_query(query_text)
                        fingerprint_hash = generate_fingerprint(query_text)
                        
                        # Avoid duplicates
                        if fingerprint_hash in seen_fingerprints:
                            continue
                        seen_fingerprints.add(fingerprint_hash)
                        
                        # Count parameters (placeholders)
                        param_count = normalized.count('?')
                        
                        fingerprints.append(QueryFingerprint(
                            fingerprint=fingerprint_hash,
                            normalized_query=normalized,
                            original_query=query_text[:500],  # Truncate for display
                            parameters_count=param_count
                        ))
                    
                    return QueryFingerprintListResponse(
                        items=fingerprints,
                        total=total,
                        limit=limit,
                        offset=offset
                    )
            finally:
                conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        err_msg = str(e)
        if "pg_stat_statements" in err_msg and "shared_preload_libraries" in err_msg:
            raise HTTPException(status_code=428, detail=_pgss_preload_detail(cluster))
        logger.error(f"Error getting query fingerprints for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get query fingerprints: {err_msg}")


@router.get("/fingerprints", response_model=QueryFingerprintListResponse)
async def get_query_fingerprints(
    cluster_id: str,
    limit: int = Query(20, ge=1, le=200, description="Number of fingerprints per page"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    db: Session = Depends(get_db)
) -> QueryFingerprintListResponse:
    """
    Get query fingerprints from pg_stat_statements.
    Fingerprints are normalized versions of queries that group similar queries together.
    """
    return await _get_query_fingerprints_internal(cluster_id, limit, offset, db)


async def _get_query_trends_internal(
    cluster_id: str,
    fingerprint: Optional[str],
    hours: int,
    db: Session
) -> List[QueryTrend]:
    """
    Get historical query performance trends.
    Note: This requires pg_stat_statements to be reset periodically or using a time-series database.
    For now, returns current snapshot with timestamp.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Query trends only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # Get default database based on engine
        default_db = "mysql" if is_mysql else "postgres"
        # Use monitoring user for MySQL Performance tab endpoints (for reading performance_schema)
        # If monitoring user fails, fallback to management user or root user
        conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_monitoring_user=is_mysql)
        if not conn_string and is_mysql:
            # Try with management user as fallback
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=True)
        if not conn_string and is_mysql:
            # Try with root user as last fallback
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=False)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from urllib.parse import urlparse, unquote_plus
        parsed = urlparse(conn_string)
        
        if is_mysql:
            # MySQL connection using pymysql
            try:
                import pymysql
                import pymysql.cursors
            except ImportError:
                raise HTTPException(
                    status_code=500,
                    detail="pymysql is not installed. Please install it: pip install pymysql"
                )
            
            # ALWAYS use IP address from primary node, never use hostname from connection string
            if primary_node and primary_node.ip:
                host = primary_node.ip
            elif cluster.endpoints and isinstance(cluster.endpoints, dict):
                # Extract IP from endpoint as fallback
                read_write = cluster.endpoints.get('read_write', '')
                if read_write and ':' in read_write:
                    host = read_write.split(':')[0]
            else:
                # Last resort: use parsed hostname, but log warning
                host = parsed.hostname
                logger.warning(f"Using parsed hostname {host} as last resort - connection may fail")
            
            # Decode username and password from URL
            mysql_user = unquote_plus(parsed.username) if parsed.username else "monitoring"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            
            conn = pymysql.connect(
                host=host,
                port=parsed.port or 3306,
                user=mysql_user,
                password=mysql_password,
                database=parsed.path.lstrip("/") or "mysql",
                connect_timeout=5,
                cursorclass=pymysql.cursors.DictCursor
            )
            
            try:
                with conn.cursor() as cur:
                    # Get current query statistics from performance_schema
                    # For MySQL, we use events_statements_summary_by_digest
                    fingerprint_str = None
                    if fingerprint is not None:
                        fingerprint_str = str(fingerprint).strip()
                        if not fingerprint_str:
                            fingerprint_str = None
                    
                    if fingerprint_str:
                        # Get trends for specific fingerprint
                        cur.execute("""
                            SELECT
                                DIGEST as fingerprint,
                                COUNT_STAR as calls,
                                SUM_TIMER_WAIT / 1000000000000 as total_time,
                                (SUM_TIMER_WAIT / NULLIF(COUNT_STAR, 0)) / 1000000000000 as mean_time,
                                MAX_TIMER_WAIT / 1000000000000 as max_time,
                                MIN_TIMER_WAIT / 1000000000000 as min_time
                            FROM performance_schema.events_statements_summary_by_digest
                            WHERE DIGEST IS NOT NULL
                              AND DIGEST_TEXT IS NOT NULL
                              AND DIGEST_TEXT NOT LIKE 'SHOW%%'
                              AND DIGEST_TEXT NOT LIKE 'SELECT%%performance_schema%%'
                              AND DIGEST_TEXT NOT LIKE 'SELECT%%information_schema%%'
                              AND DIGEST_TEXT NOT LIKE 'SELECT%%mysql%%'
                              AND (DIGEST = %s OR DIGEST_TEXT LIKE %s)
                            GROUP BY DIGEST
                            ORDER BY total_time DESC
                            LIMIT 50
                        """, (fingerprint_str, f"%{fingerprint_str}%"))
                    else:
                        # Get trends for all queries
                        cur.execute("""
                            SELECT
                                DIGEST as fingerprint,
                                COUNT_STAR as calls,
                                SUM_TIMER_WAIT / 1000000000000 as total_time,
                                (SUM_TIMER_WAIT / NULLIF(COUNT_STAR, 0)) / 1000000000000 as mean_time,
                                MAX_TIMER_WAIT / 1000000000000 as max_time,
                                MIN_TIMER_WAIT / 1000000000000 as min_time
                            FROM performance_schema.events_statements_summary_by_digest
                            WHERE DIGEST IS NOT NULL
                              AND DIGEST_TEXT IS NOT NULL
                              AND DIGEST_TEXT NOT LIKE 'SHOW%%'
                              AND DIGEST_TEXT NOT LIKE 'SELECT%%performance_schema%%'
                              AND DIGEST_TEXT NOT LIKE 'SELECT%%information_schema%%'
                              AND DIGEST_TEXT NOT LIKE 'SELECT%%mysql%%'
                            GROUP BY DIGEST
                            ORDER BY total_time DESC
                            LIMIT 50
                        """)
                    
                    results = cur.fetchall()
                    trends = []
                    current_time = datetime.now(timezone.utc)
                    
                    for row in results:
                        trends.append(QueryTrend(
                            fingerprint=row.get('fingerprint', ''),
                            timestamp=current_time.isoformat(),
                            calls=int(row.get('calls', 0)),
                            total_time=float(row.get('total_time', 0)),
                            mean_time=float(row.get('mean_time', 0)),
                            max_time=float(row.get('max_time', 0)),
                            min_time=float(row.get('min_time', 0))
                        ))
                    
                    return trends
            finally:
                conn.close()
        else:
            # PostgreSQL connection
            from psycopg import connect
            from psycopg.rows import dict_row
            
            conn = _postgres_conn(cluster, conn_string)
            
            try:
                with conn.cursor() as cur:
                    # Get current query statistics
                    # Convert fingerprint to string and check if it's not empty
                    fingerprint_str = None
                    if fingerprint is not None:
                        fingerprint_str = str(fingerprint).strip()
                        if not fingerprint_str:
                            fingerprint_str = None
                    
                    if fingerprint_str:
                        # Try to match by queryid or normalized query
                        # Filter out internal PostgreSQL queries
                        # Use %% to escape % in LIKE patterns for psycopg3
                        query = """
                            SELECT
                                s.queryid::text as fingerprint,
                                s.calls,
                                s.total_exec_time as total_time,
                                s.mean_exec_time as mean_time,
                                s.max_exec_time as max_time,
                                s.min_exec_time as min_time
                            FROM pg_stat_statements s
                            JOIN pg_database d ON d.oid = s.dbid
                            WHERE s.calls > 0
                              AND d.datname NOT IN ('template0', 'template1')
                              AND s.query NOT LIKE 'SELECT%%pg_stat%%'
                              AND s.query NOT LIKE 'SELECT%%pg_catalog%%'
                              AND s.query NOT LIKE 'SELECT%%information_schema%%'
                              AND s.query NOT LIKE '%%pg_stat_statements%%'
                              AND s.query NOT LIKE '%%pg_stat_activity%%'
                              AND s.query NOT LIKE '%%pg_stat_database%%'
                              AND s.query NOT LIKE '%%pg_stat_user_tables%%'
                              AND s.query NOT LIKE '%%pg_stat_user_indexes%%'
                              AND s.query NOT LIKE '%%pg_ls_waldir%%'
                              AND s.query NOT LIKE '%%pg_stat_archiver%%'
                              AND s.query NOT LIKE 'VACUUM%%'
                              AND s.query NOT LIKE 'ANALYZE%%'
                              AND s.query NOT LIKE 'REINDEX%%'
                              AND s.query NOT LIKE 'CLUSTER%%'
                              AND (s.queryid::text = %s OR s.query LIKE %s)
                            ORDER BY s.total_exec_time DESC
                            LIMIT 50
                        """
                        cur.execute(query, (fingerprint_str, f"%{fingerprint_str}%"))
                    else:
                        # Filter out internal PostgreSQL queries
                        # Use %% to escape % in LIKE patterns for psycopg3
                        query = """
                            SELECT
                                s.queryid::text as fingerprint,
                                s.calls,
                                s.total_exec_time as total_time,
                                s.mean_exec_time as mean_time,
                                s.max_exec_time as max_time,
                                s.min_exec_time as min_time
                            FROM pg_stat_statements s
                            JOIN pg_database d ON d.oid = s.dbid
                            WHERE s.calls > 0
                              AND d.datname NOT IN ('template0', 'template1')
                              AND s.query NOT LIKE 'SELECT%%pg_stat%%'
                              AND s.query NOT LIKE 'SELECT%%pg_catalog%%'
                              AND s.query NOT LIKE 'SELECT%%information_schema%%'
                              AND s.query NOT LIKE '%%pg_stat_statements%%'
                              AND s.query NOT LIKE '%%pg_stat_activity%%'
                              AND s.query NOT LIKE '%%pg_stat_database%%'
                              AND s.query NOT LIKE '%%pg_stat_user_tables%%'
                              AND s.query NOT LIKE '%%pg_stat_user_indexes%%'
                              AND s.query NOT LIKE '%%pg_ls_waldir%%'
                              AND s.query NOT LIKE '%%pg_stat_archiver%%'
                              AND s.query NOT LIKE 'VACUUM%%'
                              AND s.query NOT LIKE 'ANALYZE%%'
                              AND s.query NOT LIKE 'REINDEX%%'
                              AND s.query NOT LIKE 'CLUSTER%%'
                            ORDER BY s.total_exec_time DESC
                            LIMIT 50
                        """
                        cur.execute(query)
                    results = cur.fetchall()
                    
                    trends = []
                    timestamp = datetime.now(timezone.utc).isoformat()
                    
                    for row in results:
                        trends.append(QueryTrend(
                            fingerprint=row.get('fingerprint', ''),
                            timestamp=timestamp,
                            calls=int(row.get('calls', 0)),
                            total_time=float(row.get('total_time', 0)),
                            mean_time=float(row.get('mean_time', 0)),
                            max_time=float(row.get('max_time', 0)),
                            min_time=float(row.get('min_time', 0))
                        ))
                    
                    return trends
            finally:
                conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        err_msg = str(e)
        if "pg_stat_statements" in err_msg and "shared_preload_libraries" in err_msg:
            raise HTTPException(status_code=428, detail=_pgss_preload_detail(cluster))
        logger.error(f"Error getting query trends for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get query trends: {err_msg}")


@router.get("/trends", response_model=List[QueryTrend])
async def get_query_trends(
    cluster_id: str,
    fingerprint: Optional[str] = Query(None, description="Filter by query fingerprint"),
    hours: int = Query(24, description="Hours of historical data"),
    db: Session = Depends(get_db)
) -> List[QueryTrend]:
    """
    Get historical query performance trends.
    Note: This requires pg_stat_statements to be reset periodically or using a time-series database.
    For now, returns current snapshot with timestamp.
    """
    return await _get_query_trends_internal(cluster_id, fingerprint, hours, db)


@router.get("/insights", response_model=QueryPerformanceInsightsResponse)
async def get_query_performance_insights(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> QueryPerformanceInsightsResponse:
    """
    Get comprehensive query performance insights including fingerprints, trends, and optimization suggestions.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Query insights only available for PostgreSQL and MySQL clusters")
    
    try:
        # Get fingerprints
        fingerprints_list = []
        try:
            fingerprints_response = await _get_query_fingerprints_internal(cluster_id, limit=50, offset=0, db=db)
            fingerprints_list = fingerprints_response.items if fingerprints_response else []
        except HTTPException:
            # Re-raise HTTP exceptions (404, 400, etc.)
            raise
        except Exception as e:
            logger.warning(f"Failed to get fingerprints: {e}")
            fingerprints_list = []
        
        # Get trends
        trends_list = []
        try:
            trends_list = await _get_query_trends_internal(cluster_id, fingerprint=None, hours=24, db=db)
        except HTTPException:
            # Re-raise HTTP exceptions (404, 400, etc.)
            raise
        except Exception as e:
            logger.warning(f"Failed to get trends: {e}")
            trends_list = []
        
        # Generate optimization suggestions
        suggestions = []
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if primary_node:
            # Get default database based on engine
            default_db = "mysql" if is_mysql else "postgres"
            # Use monitoring user for MySQL Performance tab endpoints (for reading performance_schema)
            # If monitoring user fails, fallback to management user or root user
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_monitoring_user=is_mysql)
            if not conn_string and is_mysql:
                # Try with management user as fallback
                conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=True)
            if not conn_string and is_mysql:
                # Try with root user as last fallback
                conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=False)
            if conn_string:
                from urllib.parse import urlparse, unquote_plus
                parsed = urlparse(conn_string)
                
                if is_mysql:
                    # MySQL connection using pymysql
                    try:
                        import pymysql
                        import pymysql.cursors
                    except ImportError:
                        logger.warning("pymysql is not installed. Skipping MySQL query suggestions.")
                    else:
                        # ALWAYS use IP address from primary node, never use hostname from connection string
                        if primary_node and primary_node.ip:
                            host = primary_node.ip
                        elif cluster.endpoints and isinstance(cluster.endpoints, dict):
                            # Extract IP from endpoint as fallback
                            read_write = cluster.endpoints.get('read_write', '')
                            if read_write and ':' in read_write:
                                host = read_write.split(':')[0]
                        else:
                            # Last resort: use parsed hostname, but log warning
                            host = parsed.hostname
                            logger.warning(f"Using parsed hostname {host} as last resort - connection may fail")
                        
                        # Decode username and password from URL
                        mysql_user = unquote_plus(parsed.username) if parsed.username else "monitoring"
                        mysql_password = unquote_plus(parsed.password) if parsed.password else ""
                        
                        conn = pymysql.connect(
                            host=host,
                            port=parsed.port or 3306,
                            user=mysql_user,
                            password=mysql_password,
                            database=parsed.path.lstrip("/") or "mysql",
                            connect_timeout=5,
                            cursorclass=pymysql.cursors.DictCursor
                        )
                        
                        try:
                            with conn.cursor() as cur:
                                # Get slow queries for suggestions from performance_schema
                                cur.execute("""
                                    SELECT
                                        DIGEST as fingerprint,
                                        DIGEST_TEXT as query,
                                        COUNT_STAR as calls,
                                        (SUM_TIMER_WAIT / NULLIF(COUNT_STAR, 0)) / 1000000000000 as mean_exec_time,
                                        MAX_TIMER_WAIT / 1000000000000 as max_exec_time,
                                        SUM_TIMER_WAIT / 1000000000000 as total_exec_time
                                    FROM performance_schema.events_statements_summary_by_digest
                                    WHERE DIGEST IS NOT NULL
                                      AND DIGEST_TEXT IS NOT NULL
                                      AND DIGEST_TEXT NOT LIKE 'SHOW%%'
                                      AND DIGEST_TEXT NOT LIKE 'SELECT%%performance_schema%%'
                                      AND DIGEST_TEXT NOT LIKE 'SELECT%%information_schema%%'
                                      AND DIGEST_TEXT NOT LIKE 'SELECT%%mysql%%'
                                      AND COUNT_STAR > 10
                                    GROUP BY DIGEST, DIGEST_TEXT
                                    ORDER BY mean_exec_time DESC
                                    LIMIT 20
                                """)
                                
                                slow_queries = cur.fetchall()
                                
                                for row in slow_queries:
                                    query_text = row.get('query', '')
                                    normalized = normalize_query(query_text)
                                    fingerprint = row.get('fingerprint', '')
                                    mean_time = float(row.get('mean_exec_time', 0)) * 1000  # Convert to ms
                                    max_time = float(row.get('max_exec_time', 0)) * 1000  # Convert to ms
                                    calls = int(row.get('calls', 0))
                                    
                                    # Generate suggestions based on query characteristics
                                    issue = ""
                                    recommendation = ""
                                    priority = "low"
                                    
                                    if mean_time > 1000:  # > 1 second
                                        issue = f"Slow query: average execution time {mean_time:.2f}ms"
                                        recommendation = "Consider adding indexes, optimizing query structure, or reviewing table statistics"
                                        priority = "high"
                                    elif "SELECT *" in query_text.upper():
                                        issue = "Query selects all columns"
                                        recommendation = "Select only required columns to reduce data transfer and improve performance"
                                        priority = "medium"
                                    elif "LIKE '%" in query_text.upper():
                                        issue = "Query uses leading wildcard in LIKE pattern"
                                        recommendation = "Leading wildcards prevent index usage. Consider full-text search or pattern changes"
                                        priority = "medium"
                                    elif calls > 10000 and mean_time > 100:
                                        issue = f"High-frequency slow query: {calls} calls with {mean_time:.2f}ms average"
                                        recommendation = "This query is executed frequently and is slow. Consider query optimization or caching"
                                        priority = "high"
                                    
                                    if issue:
                                        suggestions.append(QueryOptimizationSuggestion(
                                            fingerprint=fingerprint,
                                            normalized_query=normalized[:200],
                                            issue=issue,
                                            recommendation=recommendation,
                                            priority=priority,
                                            estimated_impact=f"Could reduce average query time by {mean_time * 0.3:.2f}ms"
                                        ))
                        finally:
                            conn.close()
                else:
                    # PostgreSQL connection
                    from psycopg import connect
                    from psycopg.rows import dict_row
                    
                    conn = _postgres_conn(cluster, conn_string)
                    
                    try:
                        with conn.cursor() as cur:
                            # Get slow queries for suggestions
                            # Filter out internal PostgreSQL queries
                            # Use %% to escape % in LIKE patterns for psycopg3
                            cur.execute("""
                                SELECT
                                    s.queryid::text as fingerprint,
                                    s.query,
                                    s.calls,
                                    s.mean_exec_time,
                                    s.max_exec_time,
                                    s.total_exec_time
                                FROM pg_stat_statements s
                                JOIN pg_database d ON d.oid = s.dbid
                                WHERE s.calls > 10
                                  AND d.datname NOT IN ('template0', 'template1')
                                  AND s.query NOT LIKE 'SELECT%%pg_stat%%'
                                  AND s.query NOT LIKE 'SELECT%%pg_catalog%%'
                                  AND s.query NOT LIKE 'SELECT%%information_schema%%'
                                  AND s.query NOT LIKE '%%pg_stat_statements%%'
                                  AND s.query NOT LIKE '%%pg_stat_activity%%'
                                  AND s.query NOT LIKE '%%pg_stat_database%%'
                                  AND s.query NOT LIKE '%%pg_stat_user_tables%%'
                                  AND s.query NOT LIKE '%%pg_stat_user_indexes%%'
                                  AND s.query NOT LIKE '%%pg_ls_waldir%%'
                                  AND s.query NOT LIKE '%%pg_stat_archiver%%'
                                  AND s.query NOT LIKE 'VACUUM%%'
                                  AND s.query NOT LIKE 'ANALYZE%%'
                                  AND s.query NOT LIKE 'REINDEX%%'
                                  AND s.query NOT LIKE 'CLUSTER%%'
                                ORDER BY s.mean_exec_time DESC
                                LIMIT 20
                            """)
                            
                            slow_queries = cur.fetchall()
                            
                            for row in slow_queries:
                                query_text = row.get('query', '')
                                normalized = normalize_query(query_text)
                                fingerprint = row.get('fingerprint', '')
                                mean_time = float(row.get('mean_exec_time', 0))
                                max_time = float(row.get('max_exec_time', 0))
                                calls = int(row.get('calls', 0))
                                
                                # Generate suggestions based on query characteristics
                                issue = ""
                                recommendation = ""
                                priority = "low"
                                
                                if mean_time > 1000:  # > 1 second
                                    issue = f"Slow query: average execution time {mean_time:.2f}ms"
                                    recommendation = "Consider adding indexes, optimizing query structure, or reviewing table statistics"
                                    priority = "high"
                                elif "SELECT *" in query_text.upper():
                                    issue = "Query selects all columns"
                                    recommendation = "Select only required columns to reduce data transfer and improve performance"
                                    priority = "medium"
                                elif "LIKE '%" in query_text.upper() or "ILIKE '%" in query_text.upper():
                                    issue = "Query uses leading wildcard in LIKE pattern"
                                    recommendation = "Leading wildcards prevent index usage. Consider full-text search or pattern changes"
                                    priority = "medium"
                                elif calls > 10000 and mean_time > 100:
                                    issue = f"High-frequency slow query: {calls} calls with {mean_time:.2f}ms average"
                                    recommendation = "This query is executed frequently and is slow. Consider query optimization or caching"
                                    priority = "high"
                                
                                if issue:
                                    suggestions.append(QueryOptimizationSuggestion(
                                        fingerprint=fingerprint,
                                        normalized_query=normalized[:200],
                                        issue=issue,
                                        recommendation=recommendation,
                                        priority=priority,
                                        estimated_impact=f"Could reduce average query time by {mean_time * 0.3:.2f}ms"
                                    ))
                    finally:
                        conn.close()
        
        # Calculate summary
        total_queries = len(fingerprints_list) if fingerprints_list else 0
        slow_queries_count = len([t for t in (trends_list or []) if t.mean_time > 1000])
        high_priority_suggestions = len([s for s in suggestions if s.priority == "high"])
        
        summary = {
            "total_fingerprints": total_queries,
            "slow_queries": slow_queries_count,
            "optimization_suggestions": len(suggestions),
            "high_priority_suggestions": high_priority_suggestions,
            "avg_query_time_ms": sum([t.mean_time for t in (trends_list or [])]) / len(trends_list) if trends_list and len(trends_list) > 0 else 0
        }
        
        # Ensure all lists are not None
        fingerprints_list = fingerprints_list or []
        trends_list = trends_list or []
        suggestions = suggestions or []
        
        return QueryPerformanceInsightsResponse(
            cluster_id=cluster_id,
            fingerprints=fingerprints_list,
            trends=trends_list,
            suggestions=suggestions,
            summary=summary,
            timestamp=datetime.now(timezone.utc).isoformat()
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting query performance insights for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get query performance insights: {str(e)}")

