"""
Smart Index Advisor Router
AI-powered index recommendations based on pg_stat_statements analysis
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging
import re
import hashlib

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import as_libpq_postgres_uri, get_cluster_connection_string

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/smart-index-advisor", tags=["smart-index-advisor"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _connect_postgres(conn_string: str, database: Optional[str] = None, *, connect_timeout: int = 25):
    """Open Postgres using the full URI so sslmode / URL-encoded passwords are preserved.

    Re-building connect() kwargs from urlparse previously dropped ``?sslmode=require``
    (required by Aurora/RDS) and left passwords percent-encoded, which caused
    authentication / pg_hba "no encryption" failures on cloud clusters.
    Retries briefly on Aurora-style connection timeouts.
    """
    import time
    from urllib.parse import parse_qs, urlparse

    from psycopg import connect
    from psycopg.rows import dict_row

    from ..services.cloud_sql import sslmode_for_host

    # SQLAlchemy dialect URLs (postgresql+psycopg://) are not valid libpq URIs
    conn_string = as_libpq_postgres_uri(conn_string)

    parsed = urlparse(conn_string)
    qs = parse_qs(parsed.query or "")
    sslmode = (qs.get("sslmode") or qs.get("ssl_mode") or [None])[0]
    if not sslmode:
        sslmode = sslmode_for_host(parsed.hostname)

    kwargs: Dict[str, Any] = {
        "connect_timeout": connect_timeout,
        "row_factory": dict_row,
    }
    if database:
        kwargs["dbname"] = database
    if sslmode and "sslmode=" not in (conn_string or "").lower():
        kwargs["sslmode"] = sslmode

    last_exc: Optional[Exception] = None
    for attempt in range(1, 4):
        try:
            return connect(conn_string, **kwargs)
        except Exception as exc:
            last_exc = exc
            if attempt < 3:
                time.sleep(min(2 * attempt, 5))
    raise last_exc  # type: ignore[misc]


def _connect_mysql(conn_string: str, primary_node: Optional[Any] = None, database: Optional[str] = None, *, connect_timeout: int = 10, read_timeout: int = 30, write_timeout: int = 30):
    """Open MySQL; enable TLS when the URI or host indicates a cloud endpoint."""
    import pymysql
    from urllib.parse import urlparse, unquote_plus, parse_qs

    from ..services.cloud_sql import mysql_tls, sslmode_for_host

    parsed = urlparse(conn_string)
    host = primary_node.ip if primary_node and getattr(primary_node, "ip", None) else parsed.hostname
    # Prefer cloud endpoint hostname from URI when node.ip is a DNS name for RDS/Aurora
    if parsed.hostname and sslmode_for_host(parsed.hostname):
        host = parsed.hostname
    port = parsed.port or 3306
    user = unquote_plus(parsed.username) if parsed.username else "root"
    password = unquote_plus(parsed.password) if parsed.password else ""
    dbname = database or (unquote_plus(parsed.path.lstrip("/")) if parsed.path else "mysql") or "mysql"
    qs = parse_qs(parsed.query or "")
    force_ssl = bool(qs.get("ssl-mode") or qs.get("sslmode") or sslmode_for_host(host) or sslmode_for_host(parsed.hostname))
    kwargs: Dict[str, Any] = {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "database": dbname,
        "connect_timeout": connect_timeout,
        "read_timeout": read_timeout,
        "write_timeout": write_timeout,
        "cursorclass": pymysql.cursors.DictCursor,
    }
    if force_ssl:
        kwargs.update(mysql_tls(host) or {"ssl": {"ssl": True}})
    return pymysql.connect(**kwargs)


# ============================================================================
# Pydantic Models
# ============================================================================

class ColumnUsagePattern(BaseModel):
    """Column usage pattern from query analysis"""
    schema_name: str
    table_name: str
    column_name: str
    usage_type: str  # "where", "join", "order_by", "group_by"
    frequency: int
    query_samples: List[str] = []


class MissingIndexRecommendation(BaseModel):
    """Recommendation for a missing index"""
    schema_name: str
    table_name: str
    columns: List[str]
    index_type: str  # "btree", "hash", "gin", "gist"
    is_composite: bool
    estimated_improvement: str  # "high", "medium", "low"
    affected_queries: int
    total_calls: int
    total_time_ms: float
    avg_time_ms: float
    create_statement: str
    reason: str
    priority_score: float  # 0-100


class QueryPatternAnalysis(BaseModel):
    """Analysis of query patterns"""
    total_queries_analyzed: int
    unique_tables: int
    unique_columns: int
    column_patterns: List[ColumnUsagePattern]
    slow_query_patterns: List[Dict[str, Any]]


class IndexImpactSimulation(BaseModel):
    """Simulated impact of creating an index"""
    index_name: str
    columns: List[str]
    estimated_size_mb: float
    estimated_creation_time: str
    affected_queries: int
    estimated_improvement_pct: float
    trade_offs: List[str]


class SmartIndexAdvisorResponse(BaseModel):
    """Full response from smart index advisor"""
    cluster_id: str
    database: str
    analyzed_at: str
    query_patterns: QueryPatternAnalysis
    recommendations: List[MissingIndexRecommendation]
    existing_coverage: Dict[str, Any]
    health_score: float  # 0-100


# ============================================================================
# Helper Functions
# ============================================================================

def _extract_table_columns_from_query(query: str) -> Dict[str, List[Dict[str, str]]]:
    """
    Extract table and column usage from a normalized SQL query.
    Returns: {"table_name": [{"column": "col", "usage": "where|join|order"}]}
    """
    result = {}
    query_upper = query.upper()
    query_lower = query.lower()
    
    # Extract WHERE clause columns
    where_match = re.search(r'\bWHERE\b(.+?)(?:\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|\bHAVING\b|$)', query_upper, re.DOTALL)
    if where_match:
        where_clause = where_match.group(1)
        # Find column references like table.column or just column
        col_patterns = re.findall(r'(\w+)\.(\w+)\s*[=<>!]|(\w+)\s*[=<>!]', where_clause, re.IGNORECASE)
        for match in col_patterns:
            if match[0] and match[1]:  # table.column
                table = match[0].lower()
                col = match[1].lower()
            elif match[2]:  # just column
                table = "__unknown__"
                col = match[2].lower()
            else:
                continue
            
            if table not in result:
                result[table] = []
            result[table].append({"column": col, "usage": "where"})
    
    # Extract JOIN columns
    join_patterns = re.findall(r'\bJOIN\s+(\w+)(?:\s+\w+)?\s+ON\s+(.+?)(?=\bJOIN\b|\bWHERE\b|\bGROUP\b|\bORDER\b|$)', 
                               query_upper, re.DOTALL | re.IGNORECASE)
    for table, on_clause in join_patterns:
        table = table.lower()
        col_refs = re.findall(r'(\w+)\.(\w+)', on_clause)
        for t, c in col_refs:
            t = t.lower()
            c = c.lower()
            if t not in result:
                result[t] = []
            result[t].append({"column": c, "usage": "join"})
    
    # Extract ORDER BY columns
    order_match = re.search(r'\bORDER\s+BY\b(.+?)(?:\bLIMIT\b|\bOFFSET\b|$)', query_upper, re.DOTALL)
    if order_match:
        order_clause = order_match.group(1)
        col_refs = re.findall(r'(\w+)\.(\w+)|(\w+)\s*(?:ASC|DESC)?', order_clause, re.IGNORECASE)
        for match in col_refs:
            if match[0] and match[1]:
                table = match[0].lower()
                col = match[1].lower()
            elif match[2] and match[2].upper() not in ('ASC', 'DESC', 'NULLS', 'FIRST', 'LAST'):
                table = "__unknown__"
                col = match[2].lower()
            else:
                continue
            
            if table not in result:
                result[table] = []
            result[table].append({"column": col, "usage": "order_by"})
    
    # Extract GROUP BY columns
    group_match = re.search(r'\bGROUP\s+BY\b(.+?)(?:\bHAVING\b|\bORDER\b|\bLIMIT\b|$)', query_upper, re.DOTALL)
    if group_match:
        group_clause = group_match.group(1)
        col_refs = re.findall(r'(\w+)\.(\w+)|(\w+)', group_clause, re.IGNORECASE)
        for match in col_refs:
            if match[0] and match[1]:
                table = match[0].lower()
                col = match[1].lower()
            elif match[2]:
                table = "__unknown__"
                col = match[2].lower()
            else:
                continue
            
            if table not in result:
                result[table] = []
            result[table].append({"column": col, "usage": "group_by"})
    
    return result


def _calculate_priority_score(calls: int, total_time_ms: float, columns: List[str]) -> float:
    """Calculate priority score (0-100) for an index recommendation"""
    # Base score from frequency
    freq_score = min(calls / 100, 30)  # Max 30 points from frequency
    
    # Time impact score
    time_score = min(total_time_ms / 1000, 40)  # Max 40 points from time
    
    # Column complexity score (simpler is often better)
    col_score = 30 - (len(columns) - 1) * 5  # -5 points per extra column
    col_score = max(10, col_score)
    
    return min(100, freq_score + time_score + col_score)


def _generate_index_name(schema: str, table: str, columns: List[str]) -> str:
    """Generate a descriptive index name"""
    cols_part = "_".join(columns[:3])  # Max 3 columns in name
    if len(columns) > 3:
        cols_part += "_etc"
    
    base_name = f"idx_{table}_{cols_part}"
    if len(base_name) > 63:  # PostgreSQL identifier limit
        hash_suffix = hashlib.md5(cols_part.encode()).hexdigest()[:8]
        base_name = f"idx_{table}_{hash_suffix}"
    
    return base_name


def _estimate_index_size(row_count: int, columns: int, avg_col_width: int = 8) -> float:
    """Estimate index size in MB (rough approximation)"""
    # B-tree index overhead: ~30 bytes per entry + column data
    entry_size = 30 + (columns * avg_col_width)
    # Account for B-tree fill factor (typically 90%)
    total_bytes = row_count * entry_size * 1.1
    return round(total_bytes / (1024 * 1024), 2)


# ============================================================================
# API Endpoints
# ============================================================================

@router.get("/analyze", response_model=SmartIndexAdvisorResponse)
async def analyze_query_patterns(
    cluster_id: str,
    database: str = Query("postgres", description="Database to analyze"),
    min_calls: int = Query(10, description="Minimum query calls to consider"),
    min_total_time_ms: float = Query(100, description="Minimum total time in ms to consider"),
    limit: int = Query(50, description="Maximum number of recommendations"),
    db: Session = Depends(get_db)
) -> SmartIndexAdvisorResponse:
    """
    Analyze query statistics to find missing indexes based on actual query patterns.
    
    This endpoint:
    1. Analyzes query patterns from pg_stat_statements (PostgreSQL) or performance_schema (MySQL)
    2. Identifies columns used in WHERE, JOIN, ORDER BY clauses
    3. Cross-references with existing indexes
    4. Generates prioritized index recommendations
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Smart Index Advisor only available for PostgreSQL and MySQL clusters")

    # FE historically defaulted to "postgres"; reject clearly wrong engine/db pairs early.
    db_name = (database or "").strip()
    if is_mysql and db_name.lower() in ("", "postgres"):
        raise HTTPException(
            status_code=400,
            detail="Provide a MySQL database name (not 'postgres'). Pick a user database from the cluster.",
        )
    if is_postgres and db_name.lower() in ("", "mysql"):
        # Empty falls back below; bare "mysql" on Postgres is almost always a FE default bug
        if db_name.lower() == "mysql":
            raise HTTPException(
                status_code=400,
                detail="Provide a PostgreSQL database name (not 'mysql').",
            )
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # For applying index, use management user for MySQL, regular connection for PostgreSQL
        conn_string = get_cluster_connection_string(
            cluster, primary_node, database, db,
            use_management_user=is_mysql
        )
        if not conn_string:
            raise HTTPException(
                status_code=500,
                detail="Cannot establish connection (missing DB credentials for this cluster)",
            )

        mysql_database = database or "mysql"
        if is_mysql:
            from urllib.parse import urlparse, unquote_plus as _unquote

            _parsed = urlparse(conn_string)
            mysql_database = database or (_unquote(_parsed.path.lstrip("/")) if _parsed.path else "mysql") or "mysql"
            try:
                conn = _connect_mysql(conn_string, primary_node, mysql_database)
            except Exception as conn_exc:
                err = str(conn_exc)
                # pymysql 1049: Unknown database
                if "1049" in err or "unknown database" in err.lower():
                    raise HTTPException(
                        status_code=400,
                        detail=f"Database '{mysql_database}' does not exist on this MySQL cluster.",
                    ) from conn_exc
                raise
        else:
            try:
                conn = _connect_postgres(conn_string, database)
            except Exception as conn_exc:
                err = str(conn_exc).lower()
                if "does not exist" in err or "invalidcatalogname" in err:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Database '{database}' does not exist on this PostgreSQL cluster.",
                    ) from conn_exc
                raise

        try:
            column_patterns: Dict[str, Dict[str, Dict[str, int]]] = {}  # table -> column -> usage_type -> count
            slow_patterns: List[Dict[str, Any]] = []
            query_samples: Dict[str, List[str]] = {}  # (table, column, usage) -> queries
            
            with conn.cursor() as cur:
                if is_mysql:
                    # MySQL: Check if performance_schema is enabled
                    cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
                    perf_schema = cur.fetchone()
                    if not perf_schema or perf_schema.get('Value', '').upper() != 'ON':
                        raise HTTPException(
                            status_code=400,
                            detail="performance_schema is not enabled. Please enable it in MySQL configuration."
                        )
                    
                    # Get slow queries from performance_schema
                    # Convert min_total_time_ms to picoseconds (MySQL uses picoseconds)
                    min_total_time_ps = int(min_total_time_ms * 1000000000)
                    
                    query = """
                        SELECT 
                            DIGEST_TEXT as query,
                            COUNT_STAR as calls,
                            SUM_TIMER_WAIT / 1000000000000 as total_time_ms,
                            AVG_TIMER_WAIT / 1000000000000 as mean_time_ms,
                            SUM_ROWS_EXAMINED as rows_count,
                            SCHEMA_NAME as db_name
                        FROM performance_schema.events_statements_summary_by_digest
                        WHERE DIGEST_TEXT IS NOT NULL
                        AND DIGEST_TEXT != ''
                        AND COUNT_STAR >= %s
                        AND SUM_TIMER_WAIT >= %s
                        AND SCHEMA_NAME = %s
                        AND DIGEST_TEXT NOT REGEXP '^(COMMIT|BEGIN|SET|SHOW|VACUUM|ANALYZE|REINDEX|CREATE INDEX|DROP INDEX)'
                        AND DIGEST_TEXT NOT REGEXP 'information_schema|performance_schema|mysql'
                        ORDER BY SUM_TIMER_WAIT DESC
                        LIMIT 500
                    """
                    cur.execute(query, (min_calls, min_total_time_ps, mysql_database))
                else:
                    # PostgreSQL: Check / create pg_stat_statements (Aurora often has preload already)
                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'
                        ) as has_extension
                    """)
                    if not cur.fetchone().get('has_extension', False):
                        try:
                            cur.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
                        except Exception as ext_exc:
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    "pg_stat_statements is not installed. "
                                    "Open Advisors → Smart Index and click Ensure pg_stat_statements, "
                                    "or run CREATE EXTENSION pg_stat_statements; on the writer. "
                                    f"({ext_exc})"
                                ),
                            ) from ext_exc
                        cur.execute("""
                            SELECT EXISTS (
                                SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'
                            ) as has_extension
                        """)
                        if not cur.fetchone().get('has_extension', False):
                            raise HTTPException(
                                status_code=400,
                                detail=(
                                    "pg_stat_statements extension is not installed. "
                                    "On Aurora, confirm shared_preload_libraries includes pg_stat_statements "
                                    "(reboot if recently changed), then CREATE EXTENSION."
                                ),
                            )
                    
                    # Get slow queries with table access patterns
                    cur.execute("""
                        SELECT 
                            query,
                            calls,
                            total_exec_time as total_time_ms,
                            mean_exec_time as mean_time_ms,
                            rows,
                            shared_blks_read,
                            shared_blks_hit
                        FROM pg_stat_statements
                        WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
                          AND calls >= %s
                          AND total_exec_time >= %s
                          AND query !~* '^(COMMIT|BEGIN|SET|SHOW|VACUUM|ANALYZE|REINDEX|CREATE INDEX|DROP INDEX)'
                          AND query !~* 'pg_stat|pg_catalog|information_schema'
                        ORDER BY total_exec_time DESC
                        LIMIT 500
                    """, (min_calls, min_total_time_ms))
                
                total_queries = 0
                for row in cur.fetchall():
                    total_queries += 1
                    query = row.get('query', '')
                    calls = row.get('calls', 0)
                    total_time = row.get('total_time_ms', 0)
                    mean_time = row.get('mean_time_ms', 0)
                    
                    # Extract table/column usage
                    usage_map = _extract_table_columns_from_query(query)
                    
                    for table, cols in usage_map.items():
                        if table == "__unknown__":
                            continue
                        
                        if table not in column_patterns:
                            column_patterns[table] = {}
                        
                        for col_info in cols:
                            col = col_info['column']
                            usage = col_info['usage']
                            
                            if col not in column_patterns[table]:
                                column_patterns[table][col] = {'where': 0, 'join': 0, 'order_by': 0, 'group_by': 0}
                            
                            column_patterns[table][col][usage] += calls
                            
                            # Store query samples
                            key = f"{table}.{col}.{usage}"
                            if key not in query_samples:
                                query_samples[key] = []
                            if len(query_samples[key]) < 3:  # Keep max 3 samples
                                query_samples[key].append(query[:200])
                    
                    # Track slow patterns
                    if mean_time > 100:  # > 100ms average
                        slow_patterns.append({
                            "query": query[:300],
                            "calls": calls,
                            "mean_time_ms": round(mean_time, 2),
                            "total_time_ms": round(total_time, 2),
                            "tables": list(usage_map.keys())
                        })
                
                # Get existing indexes
                if is_mysql:
                    # MySQL: Get indexes from INFORMATION_SCHEMA
                    cur.execute("""
                        SELECT 
                            TABLE_SCHEMA as schema_name,
                            TABLE_NAME as table_name,
                            INDEX_NAME as index_name,
                            GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) as columns
                        FROM INFORMATION_SCHEMA.STATISTICS
                        WHERE TABLE_SCHEMA = %s
                        AND INDEX_NAME != 'PRIMARY'
                        GROUP BY TABLE_SCHEMA, TABLE_NAME, INDEX_NAME
                        ORDER BY TABLE_NAME, INDEX_NAME
                    """, (mysql_database,))
                    
                    existing_indexes: Dict[str, List[Dict[str, Any]]] = {}
                    for row in cur.fetchall():
                        table = row.get('table_name', '')
                        if table not in existing_indexes:
                            existing_indexes[table] = []
                        columns_str = row.get('columns', '')
                        columns = columns_str.split(',') if columns_str else []
                        existing_indexes[table].append({
                            "index_name": row.get('index_name', ''),
                            "columns": columns,
                            "schema_name": row.get('schema_name', mysql_database)
                        })
                    
                    # Get table row counts for size estimation
                    cur.execute("""
                        SELECT 
                            TABLE_SCHEMA as schema_name,
                            TABLE_NAME as table_name,
                            TABLE_ROWS as row_estimate
                        FROM INFORMATION_SCHEMA.TABLES
                        WHERE TABLE_SCHEMA = %s
                        AND TABLE_TYPE = 'BASE TABLE'
                    """, (mysql_database,))
                    table_rows = {row['table_name']: row.get('row_estimate', 0) for row in cur.fetchall()}
                else:
                    # PostgreSQL: Get indexes from pg_catalog
                    cur.execute("""
                        SELECT 
                            n.nspname as schema_name,
                            t.relname as table_name,
                            i.relname as index_name,
                            array_agg(a.attname ORDER BY array_position(ix.indkey, a.attnum)) as columns
                        FROM pg_index ix
                        JOIN pg_class i ON i.oid = ix.indexrelid
                        JOIN pg_class t ON t.oid = ix.indrelid
                        JOIN pg_namespace n ON n.oid = t.relnamespace
                        JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(ix.indkey)
                        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                        GROUP BY n.nspname, t.relname, i.relname, ix.indkey
                        ORDER BY t.relname, i.relname
                    """)
                    
                    existing_indexes: Dict[str, List[Dict[str, Any]]] = {}
                    for row in cur.fetchall():
                        table = row.get('table_name', '')
                        if table not in existing_indexes:
                            existing_indexes[table] = []
                        existing_indexes[table].append({
                            "index_name": row.get('index_name', ''),
                            "columns": row.get('columns', []),
                            "schema_name": row.get('schema_name', 'public')
                        })
                    
                    # Get table row counts for size estimation
                    cur.execute("""
                        SELECT 
                            n.nspname as schema_name,
                            c.relname as table_name,
                            c.reltuples::bigint as row_estimate
                        FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE c.relkind = 'r'
                          AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                    """)
                    table_rows = {row['table_name']: row.get('row_estimate', 0) for row in cur.fetchall()}
                
                # Build column usage patterns list
                column_patterns_list: List[ColumnUsagePattern] = []
                for table, cols in column_patterns.items():
                    for col, usages in cols.items():
                        for usage_type, freq in usages.items():
                            if freq > 0:
                                key = f"{table}.{col}.{usage_type}"
                                schema_name = mysql_database if is_mysql else "public"
                                column_patterns_list.append(ColumnUsagePattern(
                                    schema_name=schema_name,
                                    table_name=table,
                                    column_name=col,
                                    usage_type=usage_type,
                                    frequency=freq,
                                    query_samples=query_samples.get(key, [])
                                ))
                
                # Sort by frequency
                column_patterns_list.sort(key=lambda x: x.frequency, reverse=True)
                
                # Generate missing index recommendations
                recommendations: List[MissingIndexRecommendation] = []
                
                for table, cols in column_patterns.items():
                    existing = existing_indexes.get(table, [])
                    existing_col_sets = [set(idx['columns']) for idx in existing]
                    
                    # Find high-frequency WHERE/JOIN columns not covered
                    high_freq_cols = []
                    for col, usages in cols.items():
                        total_freq = usages['where'] + usages['join']
                        if total_freq >= min_calls:
                            high_freq_cols.append((col, total_freq, usages))
                    
                    high_freq_cols.sort(key=lambda x: x[1], reverse=True)
                    
                    for col, freq, usages in high_freq_cols[:5]:  # Top 5 per table
                        # Check if already covered by existing index
                        col_set = {col}
                        is_covered = any(col_set.issubset(existing_cols) for existing_cols in existing_col_sets)
                        
                        if not is_covered:
                            row_count = table_rows.get(table, 10000)
                            est_size = _estimate_index_size(row_count, 1)
                            
                            # Determine index type
                            index_type = "btree"
                            
                            # Calculate total time from queries using this column
                            total_time = freq * 0.1  # Rough estimate
                            avg_time = total_time / max(freq, 1)
                            
                            priority = _calculate_priority_score(freq, total_time, [col])
                            schema_name = mysql_database if is_mysql else "public"
                            index_name = _generate_index_name(schema_name, table, [col])
                            
                            # Determine reason
                            if usages['where'] > usages['join']:
                                reason = f"Column '{col}' is frequently used in WHERE clauses ({usages['where']} uses)"
                            else:
                                reason = f"Column '{col}' is frequently used in JOIN conditions ({usages['join']} uses)"
                            
                            # MySQL doesn't support CONCURRENTLY
                            if is_mysql:
                                create_stmt = f'CREATE INDEX `{index_name}` ON `{schema_name}`.`{table}` (`{col}`);'
                            else:
                                create_stmt = f'CREATE INDEX CONCURRENTLY "{index_name}" ON "{schema_name}"."{table}" ("{col}");'
                            
                            recommendations.append(MissingIndexRecommendation(
                                schema_name=schema_name,
                                table_name=table,
                                columns=[col],
                                index_type=index_type,
                                is_composite=False,
                                estimated_improvement="high" if priority > 70 else "medium" if priority > 40 else "low",
                                affected_queries=freq,
                                total_calls=freq,
                                total_time_ms=total_time,
                                avg_time_ms=avg_time,
                                create_statement=create_stmt,
                                reason=reason,
                                priority_score=priority
                            ))
                    
                    # Look for composite index opportunities (frequently used together)
                    if len(high_freq_cols) >= 2:
                        # Check if top 2 columns are often used together
                        col1, freq1, _ = high_freq_cols[0]
                        col2, freq2, _ = high_freq_cols[1]
                        
                        # If both have significant frequency, suggest composite
                        if freq2 >= min_calls * 0.5:
                            col_set = {col1, col2}
                            is_covered = any(col_set.issubset(existing_cols) for existing_cols in existing_col_sets)
                            
                            if not is_covered:
                                row_count = table_rows.get(table, 10000)
                                est_size = _estimate_index_size(row_count, 2)
                                combined_freq = (freq1 + freq2) // 2
                                total_time = combined_freq * 0.15
                                priority = _calculate_priority_score(combined_freq, total_time, [col1, col2])
                                schema_name = mysql_database if is_mysql else "public"
                                index_name = _generate_index_name(schema_name, table, [col1, col2])
                                
                                # MySQL doesn't support CONCURRENTLY
                                if is_mysql:
                                    create_stmt = f'CREATE INDEX `{index_name}` ON `{schema_name}`.`{table}` (`{col1}`, `{col2}`);'
                                else:
                                    create_stmt = f'CREATE INDEX CONCURRENTLY "{index_name}" ON "{schema_name}"."{table}" ("{col1}", "{col2}");'
                                
                                recommendations.append(MissingIndexRecommendation(
                                    schema_name=schema_name,
                                    table_name=table,
                                    columns=[col1, col2],
                                    index_type="btree",
                                    is_composite=True,
                                    estimated_improvement="high" if priority > 60 else "medium",
                                    affected_queries=combined_freq,
                                    total_calls=combined_freq,
                                    total_time_ms=total_time,
                                    avg_time_ms=total_time / max(combined_freq, 1),
                                    create_statement=create_stmt,
                                    reason=f"Columns '{col1}' and '{col2}' are frequently used together",
                                    priority_score=priority
                                ))
                
                # Sort recommendations by priority
                recommendations.sort(key=lambda x: x.priority_score, reverse=True)
                recommendations = recommendations[:limit]
                
                # Calculate health score
                total_tables = len(column_patterns)
                covered_tables = len([t for t in column_patterns if t in existing_indexes])
                coverage_ratio = covered_tables / max(total_tables, 1)
                
                high_priority_missing = len([r for r in recommendations if r.priority_score > 70])
                health_penalty = high_priority_missing * 5
                
                health_score = max(0, min(100, coverage_ratio * 100 - health_penalty))
                
                return SmartIndexAdvisorResponse(
                    cluster_id=cluster_id,
                    database=database,
                    analyzed_at=datetime.now(timezone.utc).isoformat(),
                    query_patterns=QueryPatternAnalysis(
                        total_queries_analyzed=total_queries,
                        unique_tables=len(column_patterns),
                        unique_columns=len(column_patterns_list),
                        column_patterns=column_patterns_list[:50],  # Top 50
                        slow_query_patterns=slow_patterns[:20]
                    ),
                    recommendations=recommendations,
                    existing_coverage={
                        "total_tables_with_queries": total_tables,
                        "tables_with_indexes": covered_tables,
                        "coverage_percentage": round(coverage_ratio * 100, 1),
                        "total_existing_indexes": sum(len(idxs) for idxs in existing_indexes.values())
                    },
                    health_score=round(health_score, 1)
                )
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in smart index advisor for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Smart index analysis failed: {str(e)}")


@router.get("/simulate/{recommendation_hash}")
async def simulate_index_impact(
    cluster_id: str,
    recommendation_hash: str,
    database: str = Query("postgres", description="Database name"),
    table_name: str = Query(None, description="Table name for the index"),
    columns: str = Query(None, description="Comma-separated column names"),
    index_type: str = Query("btree", description="Index type (btree, hash, gin, gist)"),
    db: Session = Depends(get_db)
) -> IndexImpactSimulation:
    """
    Simulate the impact of creating a recommended index.
    
    This uses table statistics to estimate:
    - Index size based on row count and column data types
    - Creation time based on table size
    - Number of queries that would benefit
    - Expected performance improvement
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Parse columns
    column_list = [c.strip() for c in (columns or "id").split(",")] if columns else ["id"]
    table = table_name or "unknown_table"
    
    # Default values
    estimated_size_mb = 10.0
    estimated_creation_time = "~30 seconds"
    affected_queries = 0
    estimated_improvement_pct = 30.0
    trade_offs = []
    
    # Try to get actual table statistics
    try:
        from ..services.connection_manager import get_cluster_connection_string
        
        primary_node = None
        for node in cluster.nodes or []:
            if (node.role or "").lower() in ["primary", "master", "leader"]:
                primary_node = node
                break
        if not primary_node and cluster.nodes:
            primary_node = cluster.nodes[0]
        
        if primary_node:
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
            
            if conn_string:
                with _connect_postgres(conn_string, database) as conn:
                    with conn.cursor() as cur:
                        # Get table statistics
                        cur.execute("""
                            SELECT 
                                reltuples::bigint as row_count,
                                pg_relation_size(c.oid) as table_size_bytes,
                                pg_indexes_size(c.oid) as indexes_size_bytes
                            FROM pg_class c
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                            WHERE c.relname = %s
                            AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                            LIMIT 1
                        """, (table,))
                        
                        table_stats = cur.fetchone()
                        
                        if table_stats:
                            row_count = table_stats.get("row_count", 0) or 0
                            table_size_bytes = table_stats.get("table_size_bytes", 0) or 0
                            
                            # Estimate index size based on columns
                            # B-tree index overhead is roughly 8 bytes per row + column data
                            # Average column size estimate: 16 bytes
                            avg_column_size = 16  # bytes
                            index_overhead = 8  # bytes per row
                            estimated_row_size = (len(column_list) * avg_column_size) + index_overhead
                            estimated_size_bytes = row_count * estimated_row_size
                            estimated_size_mb = estimated_size_bytes / (1024 * 1024)
                            
                            # Estimate creation time based on table size
                            # Rough estimate: ~1MB/s for index creation
                            if estimated_size_mb < 10:
                                estimated_creation_time = "< 10 seconds"
                            elif estimated_size_mb < 100:
                                estimated_creation_time = f"~{int(estimated_size_mb)} seconds"
                            elif estimated_size_mb < 1000:
                                estimated_creation_time = f"~{int(estimated_size_mb / 60)} minutes"
                            else:
                                estimated_creation_time = f"~{int(estimated_size_mb / 3600)} hours"
                        
                        # Count affected queries from pg_stat_statements
                        cur.execute("""
                            SELECT COUNT(*) as query_count
                            FROM pg_stat_statements pss
                            JOIN pg_database pd ON pd.oid = pss.dbid
                            WHERE pd.datname = %s
                            AND (
                                pss.query ILIKE %s
                                OR pss.query ILIKE %s
                            )
                            AND pss.calls > 10
                        """, (database, f'%{table}%', f'%{column_list[0]}%'))
                        
                        query_stats = cur.fetchone()
                        if query_stats:
                            affected_queries = query_stats.get("query_count", 0) or 0
                        
                        # Estimate improvement based on query patterns
                        # If we find queries doing sequential scans on this table, estimate higher improvement
                        cur.execute("""
                            SELECT 
                                seq_scan,
                                idx_scan,
                                CASE 
                                    WHEN seq_scan > 0 AND idx_scan = 0 THEN 80
                                    WHEN seq_scan > idx_scan THEN 50
                                    WHEN seq_scan > 0 THEN 30
                                    ELSE 15
                                END as improvement_estimate
                            FROM pg_stat_user_tables
                            WHERE relname = %s
                        """, (table,))
                        
                        scan_stats = cur.fetchone()
                        if scan_stats:
                            estimated_improvement_pct = float(scan_stats.get("improvement_estimate", 30))
                            
                            # Add trade-offs based on analysis
                            seq_scan = scan_stats.get("seq_scan", 0) or 0
                            idx_scan = scan_stats.get("idx_scan", 0) or 0
                            
                            if seq_scan > 0 and idx_scan == 0:
                                trade_offs.append(f"High impact: Table currently has {seq_scan} sequential scans and no index scans")
                            elif seq_scan > idx_scan:
                                trade_offs.append(f"Moderate impact: Table has {seq_scan} seq scans vs {idx_scan} index scans")
    
    except Exception as e:
        logger.warning(f"Failed to get table statistics for simulation: {e}")
    
    # Add standard trade-offs
    if estimated_size_mb > 0:
        trade_offs.append(f"Estimated index size: {estimated_size_mb:.1f} MB")
    
    if len(column_list) > 3:
        trade_offs.append("Wide indexes (>3 columns) may have diminishing returns")
        estimated_improvement_pct = min(estimated_improvement_pct, 40)
    
    trade_offs.append("Index will increase write latency by ~5-10%")
    trade_offs.append("May affect autovacuum performance on high-write tables")
    
    if index_type.lower() == "gin":
        trade_offs.append("GIN indexes are slower to update but faster for containment queries")
    elif index_type.lower() == "gist":
        trade_offs.append("GiST indexes support geometric and range queries")
    
    # Generate index name
    index_name = f"idx_{table}_{'_'.join(column_list[:3])}"
    if len(column_list) > 3:
        index_name += f"_plus{len(column_list)-3}"
    
    return IndexImpactSimulation(
        index_name=index_name,
        columns=column_list,
        estimated_size_mb=round(estimated_size_mb, 2),
        estimated_creation_time=estimated_creation_time,
        affected_queries=affected_queries,
        estimated_improvement_pct=round(estimated_improvement_pct, 1),
        trade_offs=trade_offs
    )


class ApplyIndexRequest(BaseModel):
    """Request model for applying index recommendation"""
    create_statement: str
    concurrent: bool = True
    database: Optional[str] = "postgres"


@router.post("/apply")
async def apply_index_recommendation(
    cluster_id: str,
    request: ApplyIndexRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Apply a recommended index creation statement.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    create_statement = request.create_statement.strip()
    concurrent = request.concurrent
    database = request.database or "postgres"
    
    logger.info(f"Applying index recommendation for cluster {cluster_id}, database {database}, concurrent={concurrent}")
    logger.debug(f"Original statement: {create_statement[:200]}...")  # Log first 200 chars
    
    # Validate the statement is not empty
    if not create_statement:
        raise HTTPException(status_code=400, detail="create_statement cannot be empty")
    
    # Validate the statement is a CREATE INDEX
    create_statement_upper = create_statement.upper()
    if not create_statement_upper.startswith("CREATE INDEX"):
        raise HTTPException(status_code=400, detail="Only CREATE INDEX statements are allowed")
    
    # Security: Ensure no dangerous SQL keywords are present (but allow CREATE INDEX)
    # Check for dangerous SQL statements, not just keywords (to avoid false positives)
    dangerous_patterns = [
        r"\bDROP\s+",  # DROP statement
        r"\bDELETE\s+FROM\s+",  # DELETE statement
        r"\bTRUNCATE\s+",  # TRUNCATE statement
        r"\bUPDATE\s+",  # UPDATE statement
        r"\bINSERT\s+INTO\s+",  # INSERT statement
        r"\bGRANT\s+",  # GRANT statement
        r"\bREVOKE\s+",  # REVOKE statement
        r"\bALTER\s+TABLE\s+",  # ALTER TABLE (not allowed, only CREATE INDEX)
    ]
    
    for pattern in dangerous_patterns:
        if re.search(pattern, create_statement_upper):
            raise HTTPException(status_code=400, detail=f"Statement contains forbidden SQL operation: {pattern.strip()}")
    
    # Check if this is MySQL (doesn't support CONCURRENTLY)
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    # Ensure CONCURRENTLY is present if requested (PostgreSQL only)
    if not is_mysql and concurrent and "CONCURRENTLY" not in create_statement_upper:
        # Insert CONCURRENTLY after CREATE INDEX
        create_statement = re.sub(
            r"CREATE\s+INDEX\s+",
            "CREATE INDEX CONCURRENTLY ",
            create_statement,
            count=1,
            flags=re.IGNORECASE
        )
        logger.debug(f"Added CONCURRENTLY to statement")
    elif is_mysql and "CONCURRENTLY" in create_statement_upper:
        # Remove CONCURRENTLY for MySQL (not supported)
        create_statement = re.sub(
            r"\s+CONCURRENTLY\s+",
            " ",
            create_statement,
            count=1,
            flags=re.IGNORECASE
        )
        logger.debug(f"Removed CONCURRENTLY from statement (MySQL doesn't support it)")
    
    logger.debug(f"Final statement: {create_statement[:200]}...")  # Log first 200 chars
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # For applying index, use management user for MySQL, regular connection for PostgreSQL
        is_mysql = (cluster.engine or "").lower() in ("mysql", "mariadb", "percona")
        conn_string = get_cluster_connection_string(
            cluster, primary_node, database, db,
            use_management_user=is_mysql
        )
        if not conn_string:
            raise HTTPException(
                status_code=500,
                detail="Cannot establish connection (missing DB credentials for this cluster)",
            )

        import time

        mysql_database = database or "mysql"
        if is_mysql:
            from urllib.parse import urlparse, unquote_plus as _unquote

            _parsed = urlparse(conn_string)
            mysql_database = database or (_unquote(_parsed.path.lstrip("/")) if _parsed.path else "mysql") or "mysql"
            conn = _connect_mysql(
                conn_string,
                primary_node,
                mysql_database,
                connect_timeout=10,
                read_timeout=300,
                write_timeout=300,
            )
        else:
            conn = _connect_postgres(conn_string, database)
        
        try:
            if is_mysql:
                # MySQL doesn't need autocommit for CREATE INDEX
                logger.info(f"Executing CREATE INDEX statement on MySQL database {mysql_database}")
            else:
                # For CONCURRENTLY, we need autocommit (PostgreSQL)
                conn.autocommit = True
                logger.info(f"Executing CREATE INDEX statement on PostgreSQL database {database}")
            
            logger.debug(f"Full statement: {create_statement}")
            
            start_time = time.time()
            with conn.cursor() as cur:
                cur.execute(create_statement)
                if is_mysql:
                    conn.commit()  # MySQL needs explicit commit
            
            elapsed = time.time() - start_time
            logger.info(f"Index created successfully in {elapsed:.2f} seconds")
            
            return {
                "success": True,
                "message": "Index created successfully",
                "statement": create_statement,
                "elapsed_seconds": round(elapsed, 2),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
            
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Error applying index for cluster {cluster_id}: {error_msg}", exc_info=True)
        
        # Provide more specific error messages
        if "already exists" in error_msg.lower() or "duplicate" in error_msg.lower():
            raise HTTPException(status_code=400, detail=f"Index already exists: {error_msg}")
        elif "syntax error" in error_msg.lower() or "invalid" in error_msg.lower():
            raise HTTPException(status_code=400, detail=f"Invalid SQL statement: {error_msg}")
        elif "permission" in error_msg.lower() or "denied" in error_msg.lower():
            raise HTTPException(status_code=403, detail=f"Permission denied: {error_msg}")
        elif "relation" in error_msg.lower() and "does not exist" in error_msg.lower():
            raise HTTPException(status_code=404, detail=f"Table or schema not found: {error_msg}")
        else:
            raise HTTPException(status_code=500, detail=f"Failed to create index: {error_msg}")


@router.get("/coverage-report")
async def get_index_coverage_report(
    cluster_id: str,
    database: str = Query("postgres", description="Database name"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Generate an index coverage report showing which tables/columns are well-indexed
    and which need attention.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index coverage report only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # For applying index, use management user for MySQL, regular connection for PostgreSQL
        conn_string = get_cluster_connection_string(
            cluster, primary_node, database, db,
            use_management_user=is_mysql
        )
        if not conn_string:
            raise HTTPException(
                status_code=500,
                detail="Cannot establish connection (missing DB credentials for this cluster)",
            )

        mysql_database = database or "mysql"
        if is_mysql:
            from urllib.parse import urlparse, unquote_plus as _unquote

            _parsed = urlparse(conn_string)
            mysql_database = database or (_unquote(_parsed.path.lstrip("/")) if _parsed.path else "mysql") or "mysql"
            conn = _connect_mysql(conn_string, primary_node, mysql_database)
        else:
            conn = _connect_postgres(conn_string, database)
        
        try:
            with conn.cursor() as cur:
                if is_mysql:
                    # MySQL: Get tables with their index coverage from INFORMATION_SCHEMA and performance_schema
                    cur.execute("""
                        SELECT 
                            t.TABLE_SCHEMA as schema_name,
                            t.TABLE_NAME as table_name,
                            t.TABLE_ROWS as row_count,
                            COALESCE(SUM(CASE WHEN s.INDEX_NAME = 'PRIMARY' THEN 0 ELSE 1 END), 0) as index_count,
                            COALESCE(SUM(t.DATA_LENGTH + t.INDEX_LENGTH), 0) as total_index_size_bytes
                        FROM INFORMATION_SCHEMA.TABLES t
                        LEFT JOIN INFORMATION_SCHEMA.STATISTICS s 
                            ON t.TABLE_SCHEMA = s.TABLE_SCHEMA 
                            AND t.TABLE_NAME = s.TABLE_NAME
                        WHERE t.TABLE_SCHEMA = %s
                        AND t.TABLE_TYPE = 'BASE TABLE'
                        GROUP BY t.TABLE_SCHEMA, t.TABLE_NAME, t.TABLE_ROWS
                        ORDER BY t.TABLE_ROWS DESC
                    """, (mysql_database,))
                    
                    tables = []
                    summary = {"excellent": 0, "good": 0, "needs_improvement": 0, "poor": 0}
                    total_seq_scans = 0
                    total_idx_scans = 0
                    
                    for row in cur.fetchall():
                        index_count = row.get('index_count', 0)
                        row_count = row.get('row_count', 0)
                        
                        # For MySQL, we estimate index usage based on index count
                        # Tables with indexes are considered "good" or better
                        if index_count >= 3:
                            status = 'excellent'
                        elif index_count >= 2:
                            status = 'good'
                        elif index_count >= 1:
                            status = 'needs_improvement'
                        else:
                            status = 'poor'
                        
                        summary[status] = summary.get(status, 0) + 1
                        
                        tables.append({
                            "schema_name": row.get('schema_name'),
                            "table_name": row.get('table_name'),
                            "row_count": row_count,
                            "seq_scans": 0,  # MySQL doesn't track this easily
                            "index_scans": 0,  # MySQL doesn't track this easily
                            "index_usage_pct": 100.0 if index_count > 0 else 0.0,
                            "index_count": index_count,
                            "total_index_size_mb": round(row.get('total_index_size_bytes', 0) / (1024 * 1024), 2),
                            "coverage_status": status
                        })
                    
                    overall_pct = 100.0 if len(tables) > 0 and sum(t['index_count'] for t in tables) > 0 else 0.0
                else:
                    # PostgreSQL: Get tables with their index coverage
                    cur.execute("""
                        WITH table_stats AS (
                            SELECT 
                                schemaname,
                                relname as table_name,
                                seq_scan,
                                idx_scan,
                                n_live_tup as row_count,
                                CASE 
                                    WHEN (seq_scan + idx_scan) > 0 
                                    THEN round((idx_scan::numeric / (seq_scan + idx_scan)) * 100, 2)
                                    ELSE 100
                                END as index_usage_pct
                            FROM pg_stat_user_tables
                            WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                        ),
                        index_counts AS (
                            SELECT 
                                schemaname,
                                tablename as table_name,
                                COUNT(*) as index_count,
                                SUM(pg_relation_size(indexrelid)) as total_index_size
                            FROM pg_stat_user_indexes
                            GROUP BY schemaname, tablename
                        )
                        SELECT 
                            ts.schemaname as schema_name,
                            ts.table_name,
                            ts.row_count,
                            ts.seq_scan,
                            ts.idx_scan,
                            ts.index_usage_pct,
                            COALESCE(ic.index_count, 0) as index_count,
                            COALESCE(ic.total_index_size, 0) as total_index_size_bytes,
                            CASE 
                                WHEN ts.index_usage_pct >= 95 THEN 'excellent'
                                WHEN ts.index_usage_pct >= 80 THEN 'good'
                                WHEN ts.index_usage_pct >= 50 THEN 'needs_improvement'
                                ELSE 'poor'
                            END as coverage_status
                        FROM table_stats ts
                        LEFT JOIN index_counts ic ON ts.schemaname = ic.schemaname AND ts.table_name = ic.table_name
                        ORDER BY ts.row_count DESC
                    """)
                    
                    tables = []
                    summary = {"excellent": 0, "good": 0, "needs_improvement": 0, "poor": 0}
                    total_seq_scans = 0
                    total_idx_scans = 0
                    
                    for row in cur.fetchall():
                        status = row.get('coverage_status', 'unknown')
                        summary[status] = summary.get(status, 0) + 1
                        total_seq_scans += row.get('seq_scan', 0)
                        total_idx_scans += row.get('idx_scan', 0)
                        
                        tables.append({
                            "schema_name": row.get('schema_name'),
                            "table_name": row.get('table_name'),
                            "row_count": row.get('row_count', 0),
                            "seq_scans": row.get('seq_scan', 0),
                            "index_scans": row.get('idx_scan', 0),
                            "index_usage_pct": float(row.get('index_usage_pct', 0)),
                            "index_count": row.get('index_count', 0),
                            "total_index_size_mb": round(row.get('total_index_size_bytes', 0) / (1024 * 1024), 2),
                            "coverage_status": status
                        })
                    
                    overall_pct = 0
                    if total_seq_scans + total_idx_scans > 0:
                        overall_pct = round((total_idx_scans / (total_seq_scans + total_idx_scans)) * 100, 2)
                
                return {
                    "database": database,
                    "analyzed_at": datetime.now(timezone.utc).isoformat(),
                    "overall_index_usage_pct": overall_pct,
                    "summary": summary,
                    "tables": tables,
                    "recommendations": [
                        f"Tables with poor index coverage: {summary.get('poor', 0)}",
                        f"Tables needing improvement: {summary.get('needs_improvement', 0)}",
                        f"Overall index hit ratio: {overall_pct}%"
                    ]
                }
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating coverage report for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to generate coverage report: {str(e)}")

