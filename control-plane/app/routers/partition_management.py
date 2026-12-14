"""
Partition Management Router
Provides comprehensive partition management including create, drop, attach, detach, and analysis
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

router = APIRouter(prefix="/clusters/{cluster_id}/partitions", tags=["partition-management"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class PartitionInfo(BaseModel):
    parent_table: str
    parent_schema: str
    partition_name: str
    partition_schema: str
    partition_type: str  # RANGE, LIST, HASH
    partition_key: str
    partition_expression: Optional[str] = None
    size_bytes: int
    size_mb: float
    row_count: Optional[int] = None
    is_default: bool = False
    constraint_name: Optional[str] = None


class PartitionTree(BaseModel):
    table_name: str
    schema_name: str
    partition_type: str
    partition_key: str
    partition_count: int
    total_size_bytes: int
    total_size_mb: float
    partitions: List[PartitionInfo]


class CreatePartitionRequest(BaseModel):
    database: str
    schema_name: str
    table_name: str
    partition_name: str
    partition_type: str  # RANGE, LIST, HASH
    partition_expression: str  # e.g., "FOR VALUES FROM ('2024-01-01') TO ('2024-02-01')"
    tablespace: Optional[str] = None


class AttachPartitionRequest(BaseModel):
    database: str
    schema_name: str
    table_name: str
    partition_name: str
    partition_expression: str


class DetachPartitionRequest(BaseModel):
    database: str
    schema_name: str
    table_name: str
    partition_name: str
    concurrently: bool = False


class PartitionPruningAnalysis(BaseModel):
    query: str
    partitions_scanned: int
    partitions_pruned: int
    pruning_efficiency: float
    scanned_partitions: List[str]
    pruned_partitions: List[str]
    recommendation: Optional[str] = None


@router.get("/list", response_model=List[PartitionTree])
async def list_partitions(
    cluster_id: str,
    database: str = Query(..., description="Database name"),
    schema_name: Optional[str] = Query(None, description="Filter by schema"),
    table_name: Optional[str] = Query(None, description="Filter by table"),
    db: Session = Depends(get_db)
):
    """List all partitioned tables and their partitions."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower == "postgresql"
    
    if not is_mysql and not is_postgres:
        raise HTTPException(status_code=400, detail=f"Partition management only supported for PostgreSQL and MySQL. Current engine: {cluster.engine}")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        if is_mysql:
            # MySQL partition management - try with fallback chain
            import pymysql
            from urllib.parse import urlparse, unquote_plus
            
            # Try with management user first (has more privileges for partition operations)
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=True)
            if not conn_string:
                # Fallback to monitoring user
                conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_monitoring_user=True)
            if not conn_string:
                # Last fallback to root user
                conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection - no valid credentials found")
            
            parsed = urlparse(conn_string)
            
            # ALWAYS use IP address from primary node, never use hostname from connection string
            if primary_node and primary_node.ip:
                host = primary_node.ip
                logger.info(f"Using primary node IP {host} for MySQL connection")
            else:
                host = parsed.hostname or primary_node.ip
                logger.warning(f"Using parsed hostname {host} - connection may fail")
            
            # Decode username and password from URL
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            
            conn = pymysql.connect(
                host=host,
                port=parsed.port or 3306,
                user=mysql_user,
                password=mysql_password,
                database=database,
                connect_timeout=5,
                cursorclass=pymysql.cursors.DictCursor,
                ssl_disabled=True  # Disable SSL
            )
            
            try:
                with conn.cursor() as cur:
                    # Get partitioned tables from INFORMATION_SCHEMA.PARTITIONS
                    query = """
                        SELECT DISTINCT
                            TABLE_SCHEMA as schema_name,
                            TABLE_NAME as table_name,
                            PARTITION_METHOD as partition_type,
                            PARTITION_EXPRESSION as partition_key
                        FROM INFORMATION_SCHEMA.PARTITIONS
                        WHERE TABLE_SCHEMA = %s
                            AND PARTITION_NAME IS NOT NULL
                    """
                    
                    params = [database]
                    if schema_name:
                        query += " AND TABLE_SCHEMA = %s"
                        params.append(schema_name)
                    if table_name:
                        query += " AND TABLE_NAME = %s"
                        params.append(table_name)
                    
                    query += " ORDER BY TABLE_SCHEMA, TABLE_NAME"
                    
                    cur.execute(query, params)
                    partitioned_tables = cur.fetchall()
                    
                    result = []
                    
                    for table in partitioned_tables:
                        schema = table['schema_name']
                        table_name_val = table['table_name']
                        partition_method = table['partition_type'] or 'UNKNOWN'
                        partition_key = table['partition_key'] or 'unknown'
                        
                        # Get all partitions for this table
                        cur.execute("""
                            SELECT 
                                PARTITION_NAME as partition_name,
                                TABLE_SCHEMA as partition_schema,
                                PARTITION_DESCRIPTION as partition_expression,
                                PARTITION_METHOD as partition_type,
                                TABLE_ROWS as row_count,
                                DATA_LENGTH + INDEX_LENGTH as size_bytes
                            FROM INFORMATION_SCHEMA.PARTITIONS
                            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
                                AND PARTITION_NAME IS NOT NULL
                            ORDER BY PARTITION_ORDINAL_POSITION
                        """, (schema, table_name_val))
                        
                        partitions = cur.fetchall()
                        
                        partition_list = []
                        total_size = 0
                        
                        for part in partitions:
                            size_bytes = part['size_bytes'] or 0
                            total_size += size_bytes
                            
                            partition_list.append(PartitionInfo(
                                parent_table=table_name_val,
                                parent_schema=schema,
                                partition_name=part['partition_name'],
                                partition_schema=part['partition_schema'],
                                partition_type=part['partition_type'] or partition_method,
                                partition_key=partition_key,
                                partition_expression=part['partition_expression'],
                                size_bytes=size_bytes,
                                size_mb=round(size_bytes / (1024 * 1024), 2),
                                row_count=part['row_count'],
                                is_default=part['partition_name'] == 'p_default' if part.get('partition_name') else False,
                                constraint_name=None
                            ))
                        
                        result.append(PartitionTree(
                            table_name=table_name_val,
                            schema_name=schema,
                            partition_type=partition_method,
                            partition_key=partition_key,
                            partition_count=len(partition_list),
                            total_size_bytes=total_size,
                            total_size_mb=round(total_size / (1024 * 1024), 2),
                            partitions=partition_list
                        ))
                    
                    return result
                    
            finally:
                conn.close()
        
        else:
            # PostgreSQL partition management
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            
            conn = open_postgres(conn_string, dbname=database, connect_timeout=8)
            
            try:
                with conn.cursor() as cur:
                    # Get partitioned tables
                    query = """
                        SELECT DISTINCT
                            n.nspname as schema_name,
                            c.relname as table_name,
                            CASE 
                                WHEN c.relkind = 'p' THEN 'PARTITIONED'
                                ELSE 'INHERITED'
                            END as partition_type,
                            pg_get_expr(c.relpartbound, c.oid) as partition_expression
                        FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE c.relkind IN ('p', 'r')
                            AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                    """
                    
                    if schema_name:
                        query += f" AND n.nspname = %s"
                    if table_name:
                        query += f" AND c.relname = %s"
                    
                    query += " ORDER BY n.nspname, c.relname"
                    
                    params = []
                    if schema_name:
                        params.append(schema_name)
                    if table_name:
                        params.append(table_name)
                    
                    cur.execute(query, params)
                    partitioned_tables = cur.fetchall()
                    
                    result = []
                    
                    for table in partitioned_tables:
                        schema = table['schema_name']
                        table_name_val = table['table_name']
                        
                        # Get partition key
                        cur.execute("""
                            SELECT a.attname, t.typname
                            FROM pg_attribute a
                            JOIN pg_type t ON a.atttypid = t.oid
                            JOIN pg_class c ON c.oid = a.attrelid
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                            WHERE c.relname = %s AND n.nspname = %s
                                AND a.attnum > 0 AND NOT a.attisdropped
                            ORDER BY a.attnum
                            LIMIT 1
                        """, (table_name_val, schema))
                        
                        partition_key_row = cur.fetchone()
                        partition_key = partition_key_row['attname'] if partition_key_row else "unknown"
                        
                        # Get all partitions
                        cur.execute("""
                            SELECT 
                                c.relname as partition_name,
                                n.nspname as partition_schema,
                                pg_get_expr(c.relpartbound, c.oid) as partition_expression,
                                pg_size_pretty(pg_total_relation_size(c.oid::regclass)) as size_pretty,
                                pg_total_relation_size(c.oid::regclass) as size_bytes,
                                (SELECT n_live_tup FROM pg_stat_user_tables WHERE schemaname = n.nspname AND relname = c.relname) as row_count
                            FROM pg_inherits i
                            JOIN pg_class c ON c.oid = i.inhrelid
                            JOIN pg_namespace n ON n.oid = c.relnamespace
                            JOIN pg_class p ON p.oid = i.inhparent
                            JOIN pg_namespace pn ON pn.oid = p.relnamespace
                            WHERE p.relname = %s AND pn.nspname = %s
                            ORDER BY c.relname
                        """, (table_name_val, schema))
                        
                        partitions = cur.fetchall()
                        
                        partition_list = []
                        total_size = 0
                        
                        for part in partitions:
                            size_bytes = part['size_bytes'] or 0
                            total_size += size_bytes
                            
                            # Determine partition type from expression
                            expr = part['partition_expression'] or ''
                            if 'FOR VALUES FROM' in expr or 'FOR VALUES' in expr:
                                if 'TO' in expr:
                                    part_type = 'RANGE'
                                else:
                                    part_type = 'LIST'
                            else:
                                part_type = 'HASH'
                            
                            partition_list.append(PartitionInfo(
                                parent_table=table_name_val,
                                parent_schema=schema,
                                partition_name=part['partition_name'],
                                partition_schema=part['partition_schema'],
                                partition_type=part_type,
                                partition_key=partition_key,
                                partition_expression=expr,
                                size_bytes=size_bytes,
                                size_mb=round(size_bytes / (1024 * 1024), 2),
                                row_count=part['row_count'],
                                is_default='DEFAULT' in expr.upper(),
                                constraint_name=None
                            ))
                        
                        result.append(PartitionTree(
                            table_name=table_name_val,
                            schema_name=schema,
                            partition_type=table['partition_type'],
                            partition_key=partition_key,
                            partition_count=len(partition_list),
                            total_size_bytes=total_size,
                            total_size_mb=round(total_size / (1024 * 1024), 2),
                            partitions=partition_list
                        ))
                    
                    return result
                    
            finally:
                conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to list partitions: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to list partitions: {error_msg}")


@router.post("/create")
async def create_partition(
    cluster_id: str,
    request: CreatePartitionRequest = Body(...),
    db: Session = Depends(get_db)
):
    """Create a new partition for a partitioned table."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower == "postgresql"
    
    if not is_mysql and not is_postgres:
        raise HTTPException(status_code=400, detail=f"Partition management only supported for PostgreSQL and MySQL. Current engine: {cluster.engine}")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        if is_mysql:
            # MySQL partition creation - try with fallback chain
            import pymysql
            from urllib.parse import urlparse, unquote_plus
            
            # Try with management user first (has more privileges for partition operations)
            conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db, use_management_user=True)
            if not conn_string:
                # Fallback to monitoring user
                conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db, use_monitoring_user=True)
            if not conn_string:
                # Last fallback to root user
                conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db, use_management_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection - no valid credentials found")
            
            parsed = urlparse(conn_string)
            
            # ALWAYS use IP address from primary node
            if primary_node and primary_node.ip:
                host = primary_node.ip
            else:
                host = parsed.hostname or primary_node.ip
            
            # Decode username and password from URL
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            
            conn = pymysql.connect(
                host=host,
                port=parsed.port or 3306,
                user=mysql_user,
                password=mysql_password,
                database=request.database,
                connect_timeout=5,
                ssl_disabled=True  # Disable SSL
            )
            
            try:
                with conn.cursor() as cur:
                    # MySQL uses ALTER TABLE ... ADD PARTITION
                    # For MySQL, partition_expression should be like: VALUES LESS THAN (value) or VALUES IN (value1, value2, ...)
                    sql = f"""
                        ALTER TABLE `{request.schema_name}`.`{request.table_name}`
                        ADD PARTITION ({request.partition_expression})
                    """
                    
                    cur.execute(sql)
                    conn.commit()
                    
                    return {
                        "success": True,
                        "message": f"Partition added to {request.table_name} successfully",
                        "sql": sql
                    }
                    
            finally:
                conn.close()
        else:
            # PostgreSQL partition creation
            conn_string = get_cluster_connection_string(cluster, primary_node, request.database, db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            
            conn = open_postgres(conn_string, dbname=request.database, connect_timeout=8)
            
            try:
                with conn.cursor() as cur:
                    # Build CREATE TABLE statement
                    tablespace_clause = f" TABLESPACE {request.tablespace}" if request.tablespace else ""
                    
                    sql = f"""
                        CREATE TABLE {request.schema_name}.{request.partition_name}
                        PARTITION OF {request.schema_name}.{request.table_name}
                        {request.partition_expression}{tablespace_clause}
                    """
                    
                    cur.execute(sql)
                    conn.commit()
                    
                    return {
                        "success": True,
                        "message": f"Partition {request.partition_name} created successfully",
                        "sql": sql
                    }
                    
            finally:
                conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to create partition: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to create partition: {error_msg}")


@router.post("/drop")
async def drop_partition(
    cluster_id: str,
    database: str = Body(..., embed=True),
    schema_name: str = Body(..., embed=True),
    partition_name: str = Body(..., embed=True),
    db: Session = Depends(get_db)
):
    """Drop a partition."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower == "postgresql"
    
    if not is_mysql and not is_postgres:
        raise HTTPException(status_code=400, detail=f"Partition management only supported for PostgreSQL and MySQL. Current engine: {cluster.engine}")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        if is_mysql:
            # MySQL partition drop - try with fallback chain
            import pymysql
            from urllib.parse import urlparse, unquote_plus
            
            # Try with management user first (has more privileges for partition operations)
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=True)
            if not conn_string:
                # Fallback to monitoring user
                conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_monitoring_user=True)
            if not conn_string:
                # Last fallback to root user
                conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection - no valid credentials found")
            
            parsed = urlparse(conn_string)
            
            # ALWAYS use IP address from primary node
            if primary_node and primary_node.ip:
                host = primary_node.ip
            else:
                host = parsed.hostname or primary_node.ip
            
            # Decode username and password from URL
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            
            conn = pymysql.connect(
                host=host,
                port=parsed.port or 3306,
                user=mysql_user,
                password=mysql_password,
                database=database,
                connect_timeout=5,
                cursorclass=pymysql.cursors.DictCursor,
                ssl_disabled=True  # Disable SSL
            )
            
            try:
                with conn.cursor() as cur:
                    # Get parent table name from INFORMATION_SCHEMA.PARTITIONS
                    cur.execute("""
                        SELECT TABLE_NAME as parent_table
                        FROM INFORMATION_SCHEMA.PARTITIONS
                        WHERE TABLE_SCHEMA = %s AND PARTITION_NAME = %s
                        LIMIT 1
                    """, (schema_name, partition_name))
                    
                    parent_info = cur.fetchone()
                    if not parent_info:
                        raise HTTPException(status_code=404, detail=f"Partition {partition_name} not found")
                    
                    parent_table = parent_info['parent_table']
                    
                    # MySQL uses ALTER TABLE ... DROP PARTITION
                    sql = f"ALTER TABLE `{schema_name}`.`{parent_table}` DROP PARTITION `{partition_name}`"
                    
                    cur.execute(sql)
                    conn.commit()
                    
                    return {
                        "success": True,
                        "message": f"Partition {partition_name} dropped successfully",
                        "sql": sql
                    }
                    
            finally:
                conn.close()
        else:
            # PostgreSQL partition drop
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            
            conn = open_postgres(conn_string, dbname=database, connect_timeout=8)
            
            try:
                with conn.cursor() as cur:
                    sql = f"DROP TABLE {schema_name}.{partition_name}"
                    cur.execute(sql)
                    conn.commit()
                    
                    return {
                        "success": True,
                        "message": f"Partition {partition_name} dropped successfully",
                        "sql": sql
                    }
                    
            finally:
                conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to drop partition: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to drop partition: {error_msg}")


@router.post("/attach")
async def attach_partition(
    cluster_id: str,
    request: AttachPartitionRequest = Body(...),
    db: Session = Depends(get_db)
):
    """Attach an existing table as a partition."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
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
        
        conn = open_postgres(conn_string, dbname=request.database, connect_timeout=8)
        
        try:
            with conn.cursor() as cur:
                sql = f"""
                    ALTER TABLE {request.schema_name}.{request.table_name}
                    ATTACH PARTITION {request.schema_name}.{request.partition_name}
                    {request.partition_expression}
                """
                
                cur.execute(sql)
                conn.commit()
                
                return {
                    "success": True,
                    "message": f"Partition {request.partition_name} attached successfully",
                    "sql": sql
                }
                
        finally:
            conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to attach partition: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to attach partition: {error_msg}")


@router.post("/detach")
async def detach_partition(
    cluster_id: str,
    request: DetachPartitionRequest = Body(...),
    db: Session = Depends(get_db)
):
    """Detach a partition from a partitioned table."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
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
        
        conn = open_postgres(conn_string, dbname=request.database, connect_timeout=8)
        
        try:
            with conn.cursor() as cur:
                concurrently = "CONCURRENTLY" if request.concurrently else ""
                sql = f"""
                    ALTER TABLE {request.schema_name}.{request.table_name}
                    DETACH PARTITION {concurrently} {request.schema_name}.{request.partition_name}
                """
                
                cur.execute(sql)
                conn.commit()
                
                return {
                    "success": True,
                    "message": f"Partition {request.partition_name} detached successfully",
                    "sql": sql
                }
                
        finally:
            conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to detach partition: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to detach partition: {error_msg}")


@router.post("/pruning-analysis", response_model=PartitionPruningAnalysis)
async def analyze_partition_pruning(
    cluster_id: str,
    database: str = Body(..., embed=True),
    query: str = Body(..., embed=True),
    db: Session = Depends(get_db)
):
    """Analyze partition pruning for a given query."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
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
        
        conn = open_postgres(conn_string, dbname=database, connect_timeout=8)
        
        try:
            with conn.cursor() as cur:
                # Use EXPLAIN to analyze partition pruning
                explain_query = f"EXPLAIN (FORMAT JSON) {query}"
                cur.execute(explain_query)
                plan = cur.fetchone()
                
                # Parse plan to find partition pruning info
                # This is a simplified version - actual implementation would need more parsing
                scanned_partitions = []
                pruned_partitions = []
                
                # For now, return basic analysis
                # In production, you'd parse the EXPLAIN output more thoroughly
                
                return PartitionPruningAnalysis(
                    query=query,
                    partitions_scanned=len(scanned_partitions),
                    partitions_pruned=len(pruned_partitions),
                    pruning_efficiency=0.0 if (len(scanned_partitions) + len(pruned_partitions)) == 0 
                                      else len(pruned_partitions) / (len(scanned_partitions) + len(pruned_partitions)),
                    scanned_partitions=scanned_partitions,
                    pruned_partitions=pruned_partitions,
                    recommendation="Partition pruning analysis requires detailed EXPLAIN parsing"
                )
                
        finally:
            conn.close()
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Failed to analyze partition pruning: {error_msg}")
        raise HTTPException(status_code=500, detail=f"Failed to analyze partition pruning: {error_msg}")


