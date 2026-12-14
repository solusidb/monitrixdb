"""
Index Management & Recommendations Router
Provides comprehensive index management including create, drop, analysis, and recommendations
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string, open_postgres

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/indexes", tags=["index-management"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class IndexCreateRequest(BaseModel):
    database: str
    schema_name: Optional[str] = None  # Optional for MySQL (MySQL doesn't use schemas)
    table_name: str
    index_name: str
    columns: List[str]
    unique: bool = False
    concurrent: bool = False
    method: Optional[str] = "btree"  # btree, hash, gist, gin, etc. For MySQL: BTREE, HASH, FULLTEXT, SPATIAL
    where_clause: Optional[str] = None  # Partial index
    include_columns: Optional[List[str]] = None  # INCLUDE columns (PostgreSQL only) - note: frontend sends as include_columns


class IndexDropRequest(BaseModel):
    database: str
    schema_name: str
    index_name: str
    concurrent: bool = False
    if_exists: bool = True


class IndexInfo(BaseModel):
    index_name: str
    schema_name: str
    table_name: str
    database_name: str
    index_type: str
    columns: List[str]
    unique: bool
    primary: bool
    size_bytes: int
    size_mb: float
    scans: int
    tuples_read: int
    tuples_fetched: int
    last_scan: Optional[str] = None
    is_used: bool
    definition: str


class UnusedIndexRecommendation(BaseModel):
    index_name: str
    schema_name: str
    table_name: str
    database_name: str
    size_bytes: int
    size_mb: float
    last_scan: Optional[str]
    days_unused: Optional[int]
    recommendation: str
    impact: str  # "low", "medium", "high"


class DuplicateIndex(BaseModel):
    indexes: List[str]  # List of duplicate index names
    schema_name: str
    table_name: str
    database_name: str
    columns: List[str]  # Common columns
    total_size_bytes: int
    total_size_mb: float
    recommendation: str


class IndexSizeAnalysis(BaseModel):
    total_indexes: int
    total_size_bytes: int
    total_size_mb: float
    largest_indexes: List[Dict[str, Any]]
    by_table: List[Dict[str, Any]]
    by_schema: List[Dict[str, Any]]


@router.get("/list", response_model=List[IndexInfo])
async def list_indexes(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Database name"),
    schema_name: Optional[str] = Query(None, description="Filter by schema"),
    table_name: Optional[str] = Query(None, description="Filter by table"),
    db: Session = Depends(get_db)
) -> List[IndexInfo]:
    """List all indexes with usage statistics."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index management only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # Get default database based on engine if not provided
        if not database:
            database = "mysql" if is_mysql else "postgres"
        
        # Get default database based on engine
        default_db = "mysql" if is_mysql else database
        # For MySQL, try management user first (has proper privileges for INFORMATION_SCHEMA)
        # Then fallback to monitoring user, then root user
        if is_mysql:
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=True)
            if not conn_string:
                # Try with monitoring user as fallback
                conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_monitoring_user=True)
            if not conn_string:
                # Try with root user as last fallback
                conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_management_user=False)
        else:
            # PostgreSQL: use default connection
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db)
        
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from urllib.parse import urlparse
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
            from urllib.parse import unquote_plus
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            
            conn = pymysql.connect(
                host=host,
                port=parsed.port or 3306,
                user=mysql_user,
                password=mysql_password,
                database=database,
                connect_timeout=5,
                cursorclass=pymysql.cursors.DictCursor
            )
            
            try:
                with conn.cursor() as cur:
                    # Build WHERE clause for MySQL
                    where_clauses = ["TABLE_SCHEMA NOT IN ('information_schema', 'performance_schema', 'mysql', 'sys')"]
                    params = []
                    
                    if schema_name:
                        where_clauses.append("TABLE_SCHEMA = %s")
                        params.append(schema_name)
                    
                    if table_name:
                        where_clauses.append("TABLE_NAME = %s")
                        params.append(table_name)
                    
                    where_sql = " AND ".join(where_clauses)
                    
                    # Get indexes from INFORMATION_SCHEMA for MySQL
                    # Note: MySQL doesn't have index usage statistics like PostgreSQL
                    # Note: 'unique' and 'primary' are reserved keywords, so we use aliases
                    cur.execute(f"""
                        SELECT
                            TABLE_SCHEMA AS database_name,
                            TABLE_SCHEMA AS schema_name,
                            TABLE_NAME AS table_name,
                            INDEX_NAME AS index_name,
                            INDEX_TYPE AS index_type,
                            GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) AS columns_str,
                            CASE WHEN NON_UNIQUE = 0 THEN 1 ELSE 0 END AS is_unique,
                            CASE WHEN INDEX_NAME = 'PRIMARY' THEN 1 ELSE 0 END AS is_primary,
                            NULL AS size_bytes,
                            0 AS scans,
                            0 AS tuples_read,
                            0 AS tuples_fetched,
                            'unknown' AS usage_status,
                            CONCAT(
                                CASE WHEN NON_UNIQUE = 0 THEN 'UNIQUE ' ELSE '' END,
                                INDEX_TYPE, ' INDEX ',
                                INDEX_NAME, ' ON ',
                                TABLE_SCHEMA, '.', TABLE_NAME,
                                ' (', GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX), ')'
                            ) AS definition
                        FROM INFORMATION_SCHEMA.STATISTICS
                        WHERE {where_sql}
                        GROUP BY TABLE_SCHEMA, TABLE_NAME, INDEX_NAME, INDEX_TYPE, NON_UNIQUE
                        ORDER BY TABLE_SCHEMA, TABLE_NAME, INDEX_NAME
                    """, params)
                    
                    indexes = []
                    for row in cur.fetchall():
                        columns_str = row.get('columns_str', '')
                        columns = columns_str.split(',') if columns_str else []
                        indexes.append(IndexInfo(
                            index_name=row.get('index_name', ''),
                            schema_name=row.get('schema_name', ''),
                            table_name=row.get('table_name', ''),
                            database_name=row.get('database_name', database),
                            index_type=row.get('index_type', 'BTREE'),
                            columns=columns,
                            unique=bool(row.get('is_unique', 0)),
                            primary=bool(row.get('is_primary', 0)),
                            size_bytes=row.get('size_bytes', 0) or 0,
                            size_mb=0.0,  # MySQL doesn't provide index size easily
                            scans=0,  # MySQL doesn't track index scans in INFORMATION_SCHEMA
                            tuples_read=0,
                            tuples_fetched=0,
                            is_used=True,  # Assume used since we can't determine from INFORMATION_SCHEMA
                            definition=row.get('definition', '')
                        ))
                    
                    return indexes
            finally:
                conn.close()
        else:
            # PostgreSQL connection
            from psycopg import connect
            from psycopg.rows import dict_row
            
            conn = open_postgres(conn_string, dbname=database, connect_timeout=5)
            
            try:
                with conn.cursor() as cur:
                    # Build WHERE clause
                    where_clauses = ["n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')"]
                    params = []
                    
                    if schema_name:
                        where_clauses.append("n.nspname = %s")
                        params.append(schema_name)
                    
                    if table_name:
                        where_clauses.append("t.relname = %s")
                        params.append(table_name)
                    
                    where_sql = " AND ".join(where_clauses)
                    
                    # Get indexes with usage statistics
                    cur.execute(f"""
                        WITH index_columns AS (
                            SELECT
                                i.indexrelid,
                                array_agg(att.attname ORDER BY cols.ordinality) FILTER (WHERE att.attname IS NOT NULL) AS column_names
                            FROM pg_index i
                            JOIN pg_class tbl ON tbl.oid = i.indrelid
                            JOIN pg_namespace ns ON ns.oid = tbl.relnamespace
                            LEFT JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS cols(attnum, ordinality) ON true
                            LEFT JOIN pg_attribute att ON att.attrelid = tbl.oid AND att.attnum = cols.attnum
                            WHERE ns.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                              AND tbl.relkind = 'r'
                            GROUP BY i.indexrelid
                        )
                        SELECT
                            current_database() AS database_name,
                            n.nspname AS schema_name,
                            t.relname AS table_name,
                            idx.relname AS index_name,
                            am.amname AS index_type,
                            COALESCE(ic.column_names, ARRAY[]::text[]) AS columns,
                            i.indisunique AS unique,
                            i.indisprimary AS primary,
                            pg_relation_size(idx.oid) AS size_bytes,
                            COALESCE(st.idx_scan, 0) AS scans,
                            COALESCE(st.idx_tup_read, 0) AS tuples_read,
                            COALESCE(st.idx_tup_fetch, 0) AS tuples_fetched,
                            CASE 
                                WHEN st.idx_scan > 0 THEN 'used'
                                ELSE 'unused'
                            END AS usage_status,
                            pg_get_indexdef(idx.oid) AS definition
                        FROM pg_index i
                        JOIN pg_class idx ON idx.oid = i.indexrelid
                        JOIN pg_class t ON t.oid = i.indrelid
                        JOIN pg_namespace n ON n.oid = t.relnamespace
                        JOIN pg_am am ON am.oid = idx.relam
                        LEFT JOIN index_columns ic ON ic.indexrelid = i.indexrelid
                        LEFT JOIN pg_stat_user_indexes st ON st.indexrelid = idx.oid AND st.schemaname = n.nspname
                        WHERE {where_sql}
                        ORDER BY n.nspname, t.relname, idx.relname
                    """, params)
                    
                    indexes = []
                    for row in cur.fetchall():
                        size_mb = row.get('size_bytes', 0) / (1024 * 1024)
                        indexes.append(IndexInfo(
                            index_name=row.get('index_name', ''),
                            schema_name=row.get('schema_name', ''),
                            table_name=row.get('table_name', ''),
                            database_name=row.get('database_name', database),
                            index_type=row.get('index_type', 'btree'),
                            columns=row.get('columns', []),
                            unique=row.get('unique', False),
                            primary=row.get('primary', False),
                            size_bytes=row.get('size_bytes', 0),
                            size_mb=round(size_mb, 2),
                            scans=row.get('scans', 0),
                            tuples_read=row.get('tuples_read', 0),
                            tuples_fetched=row.get('tuples_fetched', 0),
                            is_used=row.get('scans', 0) > 0,
                            definition=row.get('definition', '')
                        ))
                    
                    return indexes
            finally:
                conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing indexes for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list indexes: {str(e)}")


@router.post("/create", response_model=Dict[str, Any])
async def create_index(
    cluster_id: str,
    request: IndexCreateRequest = Body(...),
    preview: bool = Query(False, description="Preview impact without creating"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Create a new index with optional preview."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index management only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        host = parsed.hostname
        port = parsed.port or (3306 if is_mysql else 5432)
        username = parsed.username or ("root" if is_mysql else "postgres")
        password = parsed.password or ""
        database = parsed.path.lstrip("/") or request.database
        
        # ALWAYS use IP address from primary node for MySQL, never use hostname from connection string
        if is_mysql and primary_node and primary_node.ip:
            host = primary_node.ip
        
        if is_mysql:
            # MySQL connection
            try:
                import pymysql
                import pymysql.cursors
            except ImportError:
                raise HTTPException(
                    status_code=500,
                    detail="pymysql is not installed. Please install it: pip install pymysql"
                )
            
            try:
                conn = pymysql.connect(
                    host=host,
                    port=port,
                    user=username,
                    password=password,
                    database=database,
                    connect_timeout=5,
                    cursorclass=pymysql.cursors.DictCursor
                )
            except Exception as e:
                error_msg = str(e)
                if "Connection refused" in error_msg or "Access denied" in error_msg:
                    raise HTTPException(
                        status_code=503,
                        detail=f"Connection failed: {error_msg}. "
                               f"Please ensure MySQL is running and accessible on the cluster nodes."
                    )
                raise HTTPException(
                    status_code=500,
                    detail=f"Connection failed: {error_msg}"
                )
            
            try:
                with conn.cursor() as cur:
                    # Build CREATE INDEX statement for MySQL
                    unique_clause = "UNIQUE " if request.unique else ""
                    # MySQL doesn't support CONCURRENTLY
                    # MySQL index type: BTREE, HASH, FULLTEXT, SPATIAL
                    method_upper = request.method.upper() if request.method else "BTREE"
                    if method_upper not in ["BTREE", "HASH", "FULLTEXT", "SPATIAL"]:
                        method_upper = "BTREE"
                    method_clause = f"USING {method_upper} " if method_upper != "BTREE" else ""
                    where_clause = f" WHERE {request.where_clause}" if request.where_clause else ""
                    # MySQL doesn't support INCLUDE
                    
                    # MySQL uses backticks for identifiers, no schema
                    columns_str = ", ".join([f"`{col}`" for col in request.columns])
                    index_name = f"`{request.index_name}`"
                    table_name = f"`{request.table_name}`"
                    
                    create_sql = (
                        f"CREATE {unique_clause}INDEX {index_name} ON {table_name} "
                        f"({columns_str}) {method_clause}{where_clause}".strip()
                    )
                    
                    if preview:
                        # Get table size and row count for impact preview (MySQL)
                        try:
                            cur.execute(f"""
                                SELECT 
                                    ROUND(SUM(data_length + index_length) / 1024 / 1024, 2) AS table_size_mb,
                                    table_rows AS estimated_rows
                                FROM information_schema.tables
                                WHERE table_schema = %s AND table_name = %s
                            """, (database, request.table_name))
                            preview_data = cur.fetchone()
                            
                            cur.execute("""
                                SELECT COUNT(*) AS current_index_count
                                FROM information_schema.statistics
                                WHERE table_schema = %s AND table_name = %s
                            """, (database, request.table_name))
                            index_count_data = cur.fetchone()
                            
                            return {
                                "preview": True,
                                "sql": create_sql,
                                "estimated_impact": {
                                    "table_size_mb": preview_data.get('table_size_mb', 0) if preview_data else 0,
                                    "estimated_rows": preview_data.get('estimated_rows', 0) if preview_data else 0,
                                    "current_index_count": index_count_data.get('current_index_count', 0) if index_count_data else 0,
                                    "note": "Index creation may take time depending on table size."
                                }
                            }
                        except Exception as e:
                            logger.warning(f"Could not get preview data: {e}")
                            return {
                                "preview": True,
                                "sql": create_sql,
                                "estimated_impact": {
                                    "note": "Could not estimate impact. SQL will be executed as shown."
                                }
                            }
                    else:
                        # Execute CREATE INDEX
                        cur.execute(create_sql)
                        conn.commit()
                        
                        # Get created index info (MySQL)
                        try:
                            cur.execute("""
                                SELECT 
                                    ROUND(SUM(stat_value * @@innodb_page_size) / 1024 / 1024, 2) AS size_mb
                                FROM mysql.innodb_index_stats
                                WHERE database_name = %s AND table_name = %s AND index_name = %s
                            """, (database, request.table_name, request.index_name))
                            index_info = cur.fetchone()
                            size_mb = index_info.get('size_mb', 0) if index_info else 0
                        except:
                            size_mb = 0
                        
                        return {
                            "success": True,
                            "message": f"Index '{request.index_name}' created successfully",
                            "index_name": request.index_name,
                            "size_mb": size_mb,
                            "definition": create_sql
                        }
            finally:
                conn.close()
        else:
            # PostgreSQL connection
            from psycopg import connect
            from psycopg.rows import dict_row
            
            try:
                conn = connect(
                    host=host,
                    port=port,
                    user=username,
                    password=password,
                    dbname=database,
                    connect_timeout=5,
                    row_factory=dict_row
                )
            except Exception as e:
                error_msg = str(e)
                if "Connection refused" in error_msg or "could not receive data" in error_msg:
                    raise HTTPException(
                        status_code=503,
                        detail=f"Connection failed: {error_msg}. "
                               f"Please ensure PostgreSQL is running and accessible on the cluster nodes."
                    )
                raise HTTPException(
                    status_code=500,
                    detail=f"Connection failed: {error_msg}"
                )
            
            try:
                with conn.cursor() as cur:
                    # Build CREATE INDEX statement for PostgreSQL
                    unique_clause = "UNIQUE " if request.unique else ""
                    concurrent_clause = "CONCURRENTLY " if request.concurrent else ""
                    method_clause = f"USING {request.method} " if request.method else ""
                    where_clause = f" WHERE {request.where_clause}" if request.where_clause else ""
                    include_clause = f" INCLUDE ({', '.join(request.include_columns)})" if request.include_columns else ""
                    
                    columns_str = ", ".join([f'"{col}"' for col in request.columns])
                    # PostgreSQL requires schema_name
                    if not request.schema_name:
                        raise HTTPException(status_code=400, detail="schema_name is required for PostgreSQL")
                    index_name = f'"{request.schema_name}"."{request.index_name}"'
                    table_name = f'"{request.schema_name}"."{request.table_name}"'
                    
                    create_sql = (
                        f"CREATE {unique_clause}INDEX {concurrent_clause}{method_clause}"
                        f"{index_name} ON {table_name} ({columns_str}){include_clause}{where_clause}"
                    )
                    
                    if preview:
                        # Get table size and row count for impact preview
                        cur.execute(f"""
                            SELECT 
                                pg_total_relation_size({table_name}::regclass) AS table_size_bytes,
                                pg_relation_size({table_name}::regclass) AS table_size_bytes_no_indexes,
                                (SELECT reltuples::bigint FROM pg_class WHERE oid = {table_name}::regclass) AS estimated_rows,
                                (SELECT COUNT(*) FROM pg_indexes WHERE schemaname = %s AND tablename = %s) AS current_index_count
                        """, (request.schema_name, request.table_name))
                        
                        preview_data = cur.fetchone()
                        
                        return {
                            "preview": True,
                            "sql": create_sql,
                            "estimated_impact": {
                                "table_size_bytes": preview_data.get('table_size_bytes', 0) if preview_data else 0,
                                "estimated_rows": preview_data.get('estimated_rows', 0) if preview_data else 0,
                                "current_index_count": preview_data.get('current_index_count', 0) if preview_data else 0,
                                "note": "Index creation may take time depending on table size. Concurrent creation is recommended for production."
                            }
                        }
                    else:
                        # Execute CREATE INDEX
                        cur.execute(create_sql)
                        conn.commit()
                        
                        # Get created index info
                        cur.execute(f"""
                            SELECT 
                                pg_relation_size({index_name}::regclass) AS size_bytes,
                                pg_get_indexdef({index_name}::regclass) AS definition
                        """)
                        index_info = cur.fetchone()
                        
                        return {
                            "success": True,
                            "message": f"Index '{request.index_name}' created successfully",
                            "index_name": request.index_name,
                            "size_bytes": index_info.get('size_bytes', 0) if index_info else 0,
                            "definition": index_info.get('definition', '') if index_info else ''
                        }
            finally:
                conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating index for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create index: {str(e)}")


@router.post("/drop", response_model=Dict[str, Any])
async def drop_index(
    cluster_id: str,
    request: IndexDropRequest = Body(...),
    preview: bool = Query(False, description="Preview impact without dropping"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Drop an index with optional preview."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index management only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=request.database, connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                if_exists_clause = "IF EXISTS " if request.if_exists else ""
                concurrent_clause = "CONCURRENTLY " if request.concurrent else ""
                index_name = f'"{request.schema_name}"."{request.index_name}"'
                
                drop_sql = f"DROP INDEX {if_exists_clause}{concurrent_clause}{index_name}"
                
                if preview:
                    # Get index info for impact preview
                    cur.execute(f"""
                        SELECT 
                            pg_relation_size({index_name}::regclass) AS size_bytes,
                            pg_get_indexdef({index_name}::regclass) AS definition,
                            (SELECT idx_scan FROM pg_stat_user_indexes 
                             WHERE schemaname = %s AND indexrelname = %s) AS scans,
                            (SELECT indisprimary FROM pg_index i 
                             JOIN pg_class c ON c.oid = i.indexrelid 
                             WHERE c.relname = %s) AS is_primary
                    """, (request.schema_name, request.index_name, request.index_name))
                    
                    preview_data = cur.fetchone()
                    
                    is_primary = preview_data.get('is_primary', False) if preview_data else False
                    if is_primary:
                        raise HTTPException(
                            status_code=400, 
                            detail="Cannot drop primary key index. Drop the primary key constraint instead."
                        )
                    
                    return {
                        "preview": True,
                        "sql": drop_sql,
                        "estimated_impact": {
                            "size_bytes": preview_data.get('size_bytes', 0) if preview_data else 0,
                            "scans": preview_data.get('scans', 0) if preview_data else 0,
                            "warning": "Dropping this index may impact query performance. Ensure no queries depend on it."
                        }
                    }
                else:
                    # Execute DROP INDEX
                    cur.execute(drop_sql)
                    conn.commit()
                    
                    return {
                        "success": True,
                        "message": f"Index '{request.index_name}' dropped successfully"
                    }
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error dropping index for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to drop index: {str(e)}")


@router.get("/unused", response_model=List[UnusedIndexRecommendation])
async def get_unused_indexes(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Database name"),
    min_size_mb: float = Query(1.0, description="Minimum index size in MB to consider"),
    days_unused: int = Query(7, description="Days without scans to consider unused"),
    db: Session = Depends(get_db)
) -> List[UnusedIndexRecommendation]:
    """Detect unused indexes and provide recommendations."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index management only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=database, connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                min_size_bytes = int(min_size_mb * 1024 * 1024)
                
                cur.execute("""
                    SELECT
                        current_database() AS database_name,
                        schemaname AS schema_name,
                        tablename AS table_name,
                        indexrelname AS index_name,
                        pg_relation_size(indexrelid) AS size_bytes,
                        idx_scan AS scans,
                        idx_tup_read AS tuples_read,
                        CASE 
                            WHEN idx_scan = 0 THEN 'never_used'
                            ELSE 'rarely_used'
                        END AS usage_status
                    FROM pg_stat_user_indexes
                    WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                      AND pg_relation_size(indexrelid) >= %s
                      AND idx_scan = 0
                    ORDER BY pg_relation_size(indexrelid) DESC
                """, (min_size_bytes,))
                
                unused = []
                for row in cur.fetchall():
                    size_mb = row.get('size_bytes', 0) / (1024 * 1024)
                    
                    # Determine impact
                    if size_mb > 100:
                        impact = "high"
                    elif size_mb > 10:
                        impact = "medium"
                    else:
                        impact = "low"
                    
                    unused.append(UnusedIndexRecommendation(
                        index_name=row.get('index_name', ''),
                        schema_name=row.get('schema_name', ''),
                        table_name=row.get('table_name', ''),
                        database_name=row.get('database_name', database),
                        size_bytes=row.get('size_bytes', 0),
                        size_mb=round(size_mb, 2),
                        last_scan=None,
                        days_unused=None,
                        recommendation=f"Consider dropping this unused index to free up {round(size_mb, 2)} MB of space.",
                        impact=impact
                    ))
                
                return unused
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error detecting unused indexes for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to detect unused indexes: {str(e)}")


@router.get("/duplicates", response_model=List[DuplicateIndex])
async def get_duplicate_indexes(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Database name"),
    db: Session = Depends(get_db)
) -> List[DuplicateIndex]:
    """Detect duplicate indexes (indexes on same columns)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index management only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=database, connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                # Find duplicate indexes (same table, same columns)
                cur.execute("""
                    WITH index_columns AS (
                        SELECT
                            i.indexrelid,
                            i.indrelid,
                            t.relname AS table_name,
                            n.nspname AS schema_name,
                            array_agg(att.attname ORDER BY cols.ordinality) FILTER (WHERE att.attname IS NOT NULL) AS column_names,
                            array_agg(idx.relname) AS index_names
                        FROM pg_index i
                        JOIN pg_class idx ON idx.oid = i.indexrelid
                        JOIN pg_class t ON t.oid = i.indrelid
                        JOIN pg_namespace n ON n.oid = t.relnamespace
                        LEFT JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS cols(attnum, ordinality) ON true
                        LEFT JOIN pg_attribute att ON att.attrelid = t.oid AND att.attnum = cols.attnum
                        WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                          AND t.relkind = 'r'
                          AND NOT i.indisprimary
                        GROUP BY i.indexrelid, i.indrelid, t.relname, n.nspname
                    ),
                    duplicate_groups AS (
                        SELECT
                            schema_name,
                            table_name,
                            column_names,
                            array_agg(indexrelid) AS index_ids,
                            array_agg(index_names[1]) AS index_names_list
                        FROM index_columns
                        GROUP BY schema_name, table_name, column_names
                        HAVING COUNT(*) > 1
                    )
                    SELECT
                        current_database() AS database_name,
                        dg.schema_name,
                        dg.table_name,
                        dg.index_names_list AS indexes,
                        dg.column_names AS columns,
                        SUM(pg_relation_size(idx_id)) AS total_size_bytes
                    FROM duplicate_groups dg
                    CROSS JOIN LATERAL unnest(dg.index_ids) AS idx_id
                    GROUP BY dg.schema_name, dg.table_name, dg.column_names, dg.index_names_list
                    ORDER BY total_size_bytes DESC
                """)
                
                duplicates = []
                for row in cur.fetchall():
                    total_size_mb = row.get('total_size_bytes', 0) / (1024 * 1024)
                    index_names = row.get('indexes', [])
                    
                    duplicates.append(DuplicateIndex(
                        indexes=index_names,
                        schema_name=row.get('schema_name', ''),
                        table_name=row.get('table_name', ''),
                        database_name=row.get('database_name', database),
                        columns=row.get('columns', []),
                        total_size_bytes=row.get('total_size_bytes', 0),
                        total_size_mb=round(total_size_mb, 2),
                        recommendation=f"Keep the most used index and drop the others to save {round(total_size_mb, 2)} MB."
                    ))
                
                return duplicates
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error detecting duplicate indexes for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to detect duplicate indexes: {str(e)}")


@router.get("/size-analysis", response_model=IndexSizeAnalysis)
async def get_index_size_analysis(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Database name"),
    limit: int = Query(20, description="Number of largest indexes to return"),
    db: Session = Depends(get_db)
) -> IndexSizeAnalysis:
    """Analyze index sizes by various dimensions."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index management only available for PostgreSQL and MySQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=database, connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                # Total statistics
                cur.execute("""
                    SELECT 
                        COUNT(*) AS total_indexes,
                        SUM(pg_relation_size(indexrelid)) AS total_size_bytes
                    FROM pg_stat_user_indexes
                    WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                """)
                totals = cur.fetchone()
                total_indexes = totals.get('total_indexes', 0) if totals else 0
                total_size_bytes = totals.get('total_size_bytes', 0) if totals else 0
                total_size_mb = total_size_bytes / (1024 * 1024)
                
                # Largest indexes
                cur.execute(f"""
                    SELECT
                        schemaname AS schema_name,
                        tablename AS table_name,
                        indexrelname AS index_name,
                        pg_relation_size(indexrelid) AS size_bytes,
                        idx_scan AS scans
                    FROM pg_stat_user_indexes
                    WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                    ORDER BY pg_relation_size(indexrelid) DESC
                    LIMIT %s
                """, (limit,))
                
                largest = []
                for row in cur.fetchall():
                    largest.append({
                        "schema_name": row.get('schema_name', ''),
                        "table_name": row.get('table_name', ''),
                        "index_name": row.get('index_name', ''),
                        "size_bytes": row.get('size_bytes', 0),
                        "size_mb": round(row.get('size_bytes', 0) / (1024 * 1024), 2),
                        "scans": row.get('scans', 0)
                    })
                
                # By table
                cur.execute("""
                    SELECT
                        schemaname AS schema_name,
                        tablename AS table_name,
                        COUNT(*) AS index_count,
                        SUM(pg_relation_size(indexrelid)) AS total_size_bytes
                    FROM pg_stat_user_indexes
                    WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                    GROUP BY schemaname, tablename
                    ORDER BY total_size_bytes DESC
                    LIMIT 20
                """)
                
                by_table = []
                for row in cur.fetchall():
                    by_table.append({
                        "schema_name": row.get('schema_name', ''),
                        "table_name": row.get('table_name', ''),
                        "index_count": row.get('index_count', 0),
                        "total_size_bytes": row.get('total_size_bytes', 0),
                        "total_size_mb": round(row.get('total_size_bytes', 0) / (1024 * 1024), 2)
                    })
                
                # By schema
                cur.execute("""
                    SELECT
                        schemaname AS schema_name,
                        COUNT(*) AS index_count,
                        SUM(pg_relation_size(indexrelid)) AS total_size_bytes
                    FROM pg_stat_user_indexes
                    WHERE schemaname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                    GROUP BY schemaname
                    ORDER BY total_size_bytes DESC
                """)
                
                by_schema = []
                for row in cur.fetchall():
                    by_schema.append({
                        "schema_name": row.get('schema_name', ''),
                        "index_count": row.get('index_count', 0),
                        "total_size_bytes": row.get('total_size_bytes', 0),
                        "total_size_mb": round(row.get('total_size_bytes', 0) / (1024 * 1024), 2)
                    })
                
                return IndexSizeAnalysis(
                    total_indexes=total_indexes,
                    total_size_bytes=total_size_bytes,
                    total_size_mb=round(total_size_mb, 2),
                    largest_indexes=largest,
                    by_table=by_table,
                    by_schema=by_schema
                )
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error analyzing index sizes for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to analyze index sizes: {str(e)}")


class IndexMaintenanceRequest(BaseModel):
    database: str
    schema_name: Optional[str] = None
    table_name: Optional[str] = None
    index_name: Optional[str] = None
    maintenance_type: str  # "reindex", "vacuum", "analyze"
    concurrent: bool = False


@router.post("/maintenance", response_model=Dict[str, Any])
async def schedule_index_maintenance(
    cluster_id: str,
    request: IndexMaintenanceRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Schedule index maintenance (REINDEX, VACUUM, ANALYZE)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Index management only available for PostgreSQL and MySQL clusters")
    
    if request.maintenance_type not in ["reindex", "vacuum", "analyze"]:
        raise HTTPException(status_code=400, detail="maintenance_type must be 'reindex', 'vacuum', or 'analyze'")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=request.database, connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                concurrent_clause = "CONCURRENTLY " if request.concurrent else ""
                
                if request.maintenance_type == "reindex":
                    if request.index_name:
                        target = f'"{request.schema_name}"."{request.index_name}"' if request.schema_name else f'"{request.index_name}"'
                        sql = f"REINDEX INDEX {concurrent_clause}{target}"
                    elif request.table_name:
                        target = f'"{request.schema_name}"."{request.table_name}"' if request.schema_name else f'"{request.table_name}"'
                        sql = f"REINDEX TABLE {concurrent_clause}{target}"
                    else:
                        sql = f"REINDEX DATABASE {request.database}"
                    
                elif request.maintenance_type == "vacuum":
                    if request.table_name:
                        target = f'"{request.schema_name}"."{request.table_name}"' if request.schema_name else f'"{request.table_name}"'
                        sql = f"VACUUM ANALYZE {target}"
                    else:
                        sql = f"VACUUM ANALYZE"
                    
                elif request.maintenance_type == "analyze":
                    if request.table_name:
                        target = f'"{request.schema_name}"."{request.table_name}"' if request.schema_name else f'"{request.table_name}"'
                        sql = f"ANALYZE {target}"
                    else:
                        sql = "ANALYZE"
                
                # Execute maintenance
                cur.execute(sql)
                conn.commit()
                
                return {
                    "success": True,
                    "message": f"Index maintenance '{request.maintenance_type}' completed successfully",
                    "sql": sql,
                    "timestamp": datetime.now(timezone.utc).isoformat()
                }
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error performing index maintenance for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to perform index maintenance: {str(e)}")

