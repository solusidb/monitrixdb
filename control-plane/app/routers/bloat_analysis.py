"""
Table Bloat Analysis Router
Provides table and index bloat analysis
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string, open_postgres
from psycopg import connect
from psycopg.rows import dict_row
from urllib.parse import urlparse
from psycopg.errors import OperationalError, InsufficientPrivilege, ProgrammingError
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/bloat", tags=["bloat-analysis"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/tables")
def get_table_bloat(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database name"),
    schema: Optional[str] = Query(None, description="Filter by schema name"),
    min_dead_ratio: float = Query(5.0, description="Minimum dead tuple ratio percentage"),
    limit: int = Query(50, description="Maximum number of tables to return"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get table bloat analysis."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Bloat analysis only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database or "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to cluster")
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=database or "postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                query = """
                    SELECT 
                        schemaname,
                        relname as table_name,
                        COALESCE(n_live_tup, 0) AS live_tuples,
                        COALESCE(n_dead_tup, 0) AS dead_tuples,
                        CASE
                            WHEN COALESCE(n_live_tup, 0) + COALESCE(n_dead_tup, 0) > 0
                            THEN (COALESCE(n_dead_tup, 0)::float
                                  / (COALESCE(n_live_tup, 0) + COALESCE(n_dead_tup, 0))
                                  * 100.0)
                            ELSE 0
                        END AS dead_ratio_pct,
                        pg_size_pretty(pg_total_relation_size(schemaname||'.'||relname)) as total_size,
                        pg_total_relation_size(schemaname||'.'||relname) as total_size_bytes,
                        last_vacuum,
                        last_autovacuum,
                        last_analyze,
                        last_autoanalyze
                    FROM pg_stat_user_tables
                    WHERE 1=1
                """
                params = []
                
                if schema:
                    query += " AND schemaname = %s"
                    params.append(schema)
                
                # Use WHERE clause with subquery to filter by dead ratio
                query += """
                    AND (COALESCE(n_dead_tup, 0)::float / NULLIF(COALESCE(n_live_tup, 0) + COALESCE(n_dead_tup, 0), 0) * 100.0) >= %s
                """
                params.append(min_dead_ratio)
                
                query += " ORDER BY dead_ratio_pct DESC LIMIT %s"
                params.append(limit)
                
                cur.execute(query, params)
                rows = cur.fetchall() or []
                
                tables = []
                for row in rows:
                    table = dict(row)
                    table['dead_ratio_pct'] = round(float(table.get('dead_ratio_pct', 0)), 2)
                    table['live_tuples'] = int(table.get('live_tuples', 0))
                    table['dead_tuples'] = int(table.get('dead_tuples', 0))
                    table['total_size_bytes'] = int(table.get('total_size_bytes', 0))
                    if table.get('last_vacuum'):
                        table['last_vacuum'] = table['last_vacuum'].isoformat()
                    if table.get('last_autovacuum'):
                        table['last_autovacuum'] = table['last_autovacuum'].isoformat()
                    if table.get('last_analyze'):
                        table['last_analyze'] = table['last_analyze'].isoformat()
                    if table.get('last_autoanalyze'):
                        table['last_autoanalyze'] = table['last_autoanalyze'].isoformat()
                    tables.append(table)
                
                return {
                    "cluster_id": cluster_id,
                    "database": database or "postgres",
                    "tables": tables,
                    "count": len(tables)
                }
        finally:
            conn.close()
            
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to view table bloat")
    except Exception as e:
        logger.error(f"Error getting table bloat: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get table bloat: {str(e)}")


@router.get("/tables/{schema}/{table_name}")
def get_table_bloat_detail(
    cluster_id: str,
    schema: str,
    table_name: str,
    database: Optional[str] = Query(None, description="Database name"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get detailed bloat analysis for a specific table."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Bloat analysis only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database or "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to cluster")
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=database or "postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                # Get table statistics
                cur.execute("""
                    SELECT 
                        schemaname,
                        relname as table_name,
                        COALESCE(n_live_tup, 0) AS live_tuples,
                        COALESCE(n_dead_tup, 0) AS dead_tuples,
                        CASE
                            WHEN COALESCE(n_live_tup, 0) + COALESCE(n_dead_tup, 0) > 0
                            THEN (COALESCE(n_dead_tup, 0)::float
                                  / (COALESCE(n_live_tup, 0) + COALESCE(n_dead_tup, 0))
                                  * 100.0)
                            ELSE 0
                        END AS dead_ratio_pct,
                        pg_size_pretty(pg_total_relation_size(schemaname||'.'||relname)) as total_size,
                        pg_total_relation_size(schemaname||'.'||relname) as total_size_bytes,
                        pg_size_pretty(pg_relation_size(schemaname||'.'||relname)) as table_size,
                        pg_relation_size(schemaname||'.'||relname) as table_size_bytes,
                        pg_size_pretty(pg_indexes_size(schemaname||'.'||relname)) as indexes_size,
                        pg_indexes_size(schemaname||'.'||relname) as indexes_size_bytes,
                        last_vacuum,
                        last_autovacuum,
                        last_analyze,
                        last_autoanalyze,
                        vacuum_count,
                        autovacuum_count,
                        analyze_count,
                        autoanalyze_count
                    FROM pg_stat_user_tables
                    WHERE schemaname = %s AND relname = %s
                """, (schema, table_name))
                
                result = cur.fetchone()
                if not result:
                    raise HTTPException(status_code=404, detail=f"Table '{schema}.{table_name}' not found")
                
                table = dict(result)
                table['dead_ratio_pct'] = round(float(table.get('dead_ratio_pct', 0)), 2)
                table['live_tuples'] = int(table.get('live_tuples', 0))
                table['dead_tuples'] = int(table.get('dead_tuples', 0))
                table['total_size_bytes'] = int(table.get('total_size_bytes', 0))
                table['table_size_bytes'] = int(table.get('table_size_bytes', 0))
                table['indexes_size_bytes'] = int(table.get('indexes_size_bytes', 0))
                
                if table.get('last_vacuum'):
                    table['last_vacuum'] = table['last_vacuum'].isoformat()
                if table.get('last_autovacuum'):
                    table['last_autovacuum'] = table['last_autovacuum'].isoformat()
                if table.get('last_analyze'):
                    table['last_analyze'] = table['last_analyze'].isoformat()
                if table.get('last_autoanalyze'):
                    table['last_autoanalyze'] = table['last_autoanalyze'].isoformat()
                
                # Get index bloat if pgstattuple extension is available
                try:
                    cur.execute("""
                        SELECT EXISTS (
                            SELECT 1 FROM pg_extension WHERE extname = 'pgstattuple'
                        ) as extension_exists
                    """)
                    has_pgstattuple = cur.fetchone()[0]
                    
                    if has_pgstattuple:
                        cur.execute(f"""
                            SELECT * FROM pgstattuple('{schema}.{table_name}')
                        """)
                        pgstattuple_result = cur.fetchone()
                        if pgstattuple_result:
                            table['pgstattuple'] = dict(pgstattuple_result)
                except Exception as e:
                    logger.debug(f"pgstattuple not available: {e}")
                
                return table
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to view table bloat")
    except Exception as e:
        logger.error(f"Error getting table bloat detail: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get table bloat detail: {str(e)}")


@router.get("/indexes")
def get_index_bloat(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database name"),
    schema: Optional[str] = Query(None, description="Filter by schema name"),
    limit: int = Query(50, description="Maximum number of indexes to return"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get index bloat analysis."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Bloat analysis only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database or "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to cluster")
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=database or "postgres", connect_timeout=5)
        
        try:
            with conn.cursor() as cur:
                query = """
                    SELECT 
                        schemaname,
                        tablename,
                        indexname,
                        pg_size_pretty(pg_relation_size(indexrelid)) as index_size,
                        pg_relation_size(indexrelid) as index_size_bytes,
                        idx_scan as index_scans,
                        idx_tup_read as tuples_read,
                        idx_tup_fetch as tuples_fetched
                    FROM pg_stat_user_indexes
                    WHERE 1=1
                """
                params = []
                
                if schema:
                    query += " AND schemaname = %s"
                    params.append(schema)
                
                query += " ORDER BY pg_relation_size(indexrelid) DESC LIMIT %s"
                params.append(limit)
                
                cur.execute(query, params)
                rows = cur.fetchall() or []
                
                indexes = []
                for row in rows:
                    index = dict(row)
                    index['index_size_bytes'] = int(index.get('index_size_bytes', 0))
                    indexes.append(index)
                
                return {
                    "cluster_id": cluster_id,
                    "database": database or "postgres",
                    "indexes": indexes,
                    "count": len(indexes)
                }
        finally:
            conn.close()
            
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to view index bloat")
    except Exception as e:
        logger.error(f"Error getting index bloat: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get index bloat: {str(e)}")

