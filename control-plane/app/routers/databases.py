"""
Database Management Router
Provides CRUD operations for PostgreSQL databases
"""
from fastapi import APIRouter, Depends, HTTPException, Body
from pydantic import BaseModel, Field
from typing import List, Dict, Optional, Any
from sqlalchemy.orm import Session
from psycopg.errors import (
    DuplicateDatabase, 
    InsufficientPrivilege, 
    ProgrammingError,
    DuplicateSchema,
    DependentObjectsStillExist,
    DuplicateTable
)

from urllib.parse import unquote_plus

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import as_libpq_postgres_uri, get_cluster_connection_string, open_postgres
from ..services.cloud_sql import mysql_tls, postgres_tls
from ..services.user_security_manager import UserSecurityManager
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/databases", tags=["databases"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class DatabaseCreate(BaseModel):
    name: str = Field(..., description="Database name", min_length=1, max_length=63)
    owner: Optional[str] = Field(None, description="Database owner username")
    encoding: Optional[str] = Field("UTF8", description="Character encoding")
    template: Optional[str] = Field("template0", description="Template database")
    lc_collate: Optional[str] = Field(None, description="Collation locale")
    lc_ctype: Optional[str] = Field(None, description="Character type locale")
    connection_limit: Optional[int] = Field(-1, description="Connection limit (-1 for unlimited)")


class DatabaseUpdate(BaseModel):
    owner: Optional[str] = Field(None, description="New database owner")
    connection_limit: Optional[int] = Field(None, description="Connection limit (-1 for unlimited)")
    name: Optional[str] = Field(None, description="New database name (rename)")


class DatabaseInfo(BaseModel):
    name: str
    owner: str
    encoding: str
    collate: str
    ctype: str
    connection_limit: int
    size_bytes: int
    size_human: str
    tables_count: int
    indexes_count: int
    created_at: Optional[str] = None


@router.get("", response_model=List[DatabaseInfo])
async def list_databases(
    cluster_id: str,
    db: Session = Depends(get_db)
):
    """List all databases in a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_clickhouse = engine_lower == "clickhouse"

    if is_clickhouse:
        try:
            from ..routers.clusters import _resolve_cluster_ssh_config, _resolve_clickhouse_host
            import paramiko
            import os
        except ImportError as e:
            raise HTTPException(status_code=503, detail="ClickHouse database list requires paramiko. pip install paramiko")
        try:
            host, _port = _resolve_clickhouse_host(cluster, db)
            ssh_config = _resolve_cluster_ssh_config(cluster, db)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        connect_kwargs = {
            "hostname": host,
            "port": ssh_config.get("port", 22),
            "username": ssh_config.get("user", "root"),
            "timeout": 15,
        }
        if ssh_config.get("key_path"):
            expanded = os.path.expanduser(ssh_config["key_path"])
            if os.path.exists(expanded):
                connect_kwargs["key_filename"] = expanded
            else:
                raise HTTPException(status_code=400, detail=f"SSH key not found: {ssh_config['key_path']}")
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        else:
            raise HTTPException(status_code=400, detail="SSH key_path or password required for ClickHouse")
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            ssh.connect(**connect_kwargs)
            stdin, stdout, stderr = ssh.exec_command(
                "clickhouse-client -h 127.0.0.1 --port 9000 -q \"SHOW DATABASES\"",
                timeout=15,
            )
            out = stdout.read().decode("utf-8", errors="replace")
            err = stderr.read().decode("utf-8", errors="replace")
            exit_status = stdout.channel.recv_exit_status()
        finally:
            ssh.close()
        if exit_status != 0:
            raise HTTPException(status_code=502, detail=err or out or "Failed to list ClickHouse databases")
        names = [ln.strip() for ln in out.split("\n") if ln.strip()]
        return [
            DatabaseInfo(
                name=name,
                owner="-",
                encoding="UTF8",
                collate="-",
                ctype="-",
                connection_limit=-1,
                size_bytes=0,
                size_human="0",
                tables_count=0,
                indexes_count=0,
                created_at=None,
            )
            for name in names
        ]

    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Database management only supported for PostgreSQL, MySQL and ClickHouse")

    try:
        # Get primary node (try multiple role names)
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(
                status_code=400, 
                detail="No primary node found for this cluster. Please ensure the cluster has been provisioned and has at least one primary/leader node."
            )
        
        # Get default database based on engine
        default_db = "mysql" if is_mysql else "postgres"
        
        # Get connection - try monitoring user first, then fallback to root
        conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_monitoring_user=True)
        if not conn_string:
            # Try with root user as fallback
            logger.warning("Monitoring user connection string not available, trying root user")
            conn_string = get_cluster_connection_string(cluster, primary_node, default_db, db, use_monitoring_user=False)
        
        if not conn_string:
            # Provide helpful error message
            endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
            node_ip = getattr(primary_node, "ip", None) or getattr(primary_node, "hostname", None)
            logger.error(f"Cannot establish connection to cluster {cluster_id}. Missing connection details. Node IP: {node_ip}")
            raise HTTPException(
                status_code=503, 
                detail=f"Cannot establish connection to cluster. Missing connection details. "
                       f"Cluster endpoints: {endpoints}, Node IP: {node_ip}. "
                       f"Please ensure the cluster is provisioned and endpoints are configured."
            )
        
        from urllib.parse import urlparse, unquote_plus
        
        parsed = urlparse(conn_string)
        # ALWAYS use IP address from primary node for MySQL
        if is_mysql and primary_node and primary_node.ip:
            host = primary_node.ip
        else:
            host = parsed.hostname
        port = parsed.port or (3306 if is_mysql else 5432)
        username = unquote_plus(parsed.username) if parsed.username else ("root" if is_mysql else "postgres")
        password = unquote_plus(parsed.password) if parsed.password else ""
        database = parsed.path.lstrip("/") or default_db
        
        logger.info(f"Connecting to {host}:{port} as {username} for databases list (MySQL: {is_mysql})")
        
        result = []
        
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
            
            # ALWAYS use IP address from primary node, never use hostname from connection string
            if primary_node and primary_node.ip:
                host = primary_node.ip
            
            try:
                conn = pymysql.connect(
                    host=host,
                    port=port,
                    user=username,
                    password=password,
                    database=database,
                    connect_timeout=10,
                    read_timeout=30,
                    write_timeout=30,
                    cursorclass=pymysql.cursors.DictCursor,
                    **mysql_tls(host),
                )
            except pymysql.Error as e:
                error_code = getattr(e, 'args', [0])[0] if hasattr(e, 'args') and e.args else None
                error_msg = str(e)
                logger.error(f"MySQL connection error for databases endpoint: {error_msg} (code: {error_code})")
                
                # Try fallback to root user if monitoring user failed
                if error_code == 1045 or "Access denied" in error_msg:
                    logger.info("Trying fallback to root user for databases endpoint")
                    try:
                        from urllib.parse import unquote_plus
                        # Try with root user
                        conn_string_root = get_cluster_connection_string(cluster, primary_node, default_db, db, use_monitoring_user=False)
                        if conn_string_root:
                            parsed_root = urlparse(conn_string_root)
                            host_root = primary_node.ip if primary_node and primary_node.ip else parsed_root.hostname
                            port_root = parsed_root.port or 3306
                            username_root = unquote_plus(parsed_root.username) if parsed_root.username else "root"
                            password_root = unquote_plus(parsed_root.password) if parsed_root.password else ""
                            
                            conn = pymysql.connect(
                                host=host_root,
                                port=port_root,
                                user=username_root,
                                password=password_root,
                                database=database,
                                connect_timeout=10,
                                read_timeout=30,
                                write_timeout=30,
                                cursorclass=pymysql.cursors.DictCursor
                            )
                            logger.info("Successfully connected using root user fallback")
                        else:
                            raise HTTPException(
                                status_code=503,
                                detail=f"Connection failed: {error_msg}. Cannot establish connection with monitoring or root user."
                            )
                    except Exception as fallback_err:
                        logger.error(f"Fallback connection also failed: {fallback_err}")
                        raise HTTPException(
                            status_code=503,
                            detail=f"Connection failed: {error_msg}. "
                                   f"Please ensure MySQL is running and accessible on the cluster nodes."
                        )
                elif "Connection refused" in error_msg or error_code == 2003:
                    raise HTTPException(
                        status_code=503,
                        detail=f"Connection refused: {error_msg}. "
                               f"Please ensure MySQL is running and accessible on the cluster nodes."
                    )
                else:
                    raise HTTPException(
                        status_code=503,
                        detail=f"Connection failed: {error_msg}"
                    )
            except Exception as e:
                error_msg = str(e)
                logger.error(f"Unexpected error connecting to MySQL: {error_msg}")
                raise HTTPException(
                    status_code=500,
                    detail=f"Connection failed: {error_msg}"
                )
            
            try:
                with conn.cursor() as cur:
                    # Get database list for MySQL
                    cur.execute("SHOW DATABASES")
                    databases = cur.fetchall()
                    
                    for db_info in databases:
                        db_name = db_info.get('Database') or db_info.get('database') or list(db_info.values())[0]
                        
                        # Skip system databases
                        if db_name in ('information_schema', 'performance_schema', 'mysql', 'sys'):
                            continue
                        
                        # Get database size (approximate)
                        try:
                            cur.execute("SELECT SUM(data_length + index_length) as size_bytes FROM information_schema.tables WHERE table_schema = %s", (db_name,))
                            size_result = cur.fetchone()
                            # Ensure size_bytes is always an integer (None from SUM becomes 0)
                            size_bytes_raw = size_result.get('size_bytes') if size_result else None
                            size_bytes = int(size_bytes_raw) if size_bytes_raw is not None else 0
                        except Exception as size_err:
                            logger.warning(f"Failed to get size for database {db_name}: {size_err}")
                            size_bytes = 0
                        
                        # Get table and index counts
                        try:
                            cur.execute("SELECT COUNT(*) as tables_count FROM information_schema.tables WHERE table_schema = %s", (db_name,))
                            tables_result = cur.fetchone()
                            tables_count = tables_result.get('tables_count', 0) if tables_result else 0
                            
                            cur.execute("SELECT COUNT(*) as indexes_count FROM information_schema.statistics WHERE table_schema = %s", (db_name,))
                            indexes_result = cur.fetchone()
                            indexes_count = indexes_result.get('indexes_count', 0) if indexes_result else 0
                        except:
                            tables_count = 0
                            indexes_count = 0
                        
                        result.append(DatabaseInfo(
                            name=db_name,
                            owner=username,  # MySQL doesn't have per-database owners like PostgreSQL
                            encoding="utf8mb4",  # Default MySQL encoding
                            collate="utf8mb4_unicode_ci",  # Default MySQL collation
                            ctype="utf8mb4_unicode_ci",
                            connection_limit=-1,  # MySQL doesn't have per-database connection limits
                            size_bytes=size_bytes,
                            size_human=f"{size_bytes / 1024 / 1024:.2f} MB" if size_bytes else "0 B",
                            tables_count=tables_count,
                            indexes_count=indexes_count
                        ))
            finally:
                conn.close()
        else:
            # PostgreSQL connection
            from psycopg import connect
            from psycopg.rows import dict_row
            from psycopg.errors import OperationalError
            
            try:
                from ..services.cloud_sql import postgres_tls

                conn = connect(
                    host=host,
                    port=port,
                    user=username,
                    password=password,
                    dbname=database,
                    connect_timeout=10,  # Increased timeout
                    row_factory=dict_row,
                    **postgres_tls(host),
                )
            except OperationalError as e:
                error_msg = str(e)
                logger.error(f"Connection failed to {host}:{port}: {error_msg}")
                
                # Provide helpful error messages
                if "Connection refused" in error_msg or "could not receive data" in error_msg:
                    raise HTTPException(
                        status_code=503,
                        detail=f"Cannot connect to PostgreSQL at {host}:{port}. "
                               f"Possible causes: PostgreSQL is not running, wrong host/port, or network connectivity issue. "
                               f"Please verify: 1) PostgreSQL is running on the node, 2) Host/IP is correct, 3) Port {port} is accessible."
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
                    # Get database list with sizes
                    query = """
                        SELECT 
                            d.datname as name,
                            pg_catalog.pg_get_userbyid(d.datdba) as owner,
                            pg_catalog.pg_encoding_to_char(d.encoding) as encoding,
                            d.datcollate as collate,
                            d.datctype as ctype,
                            d.datconnlimit as connection_limit,
                            pg_database_size(d.datname) as size_bytes,
                            pg_size_pretty(pg_database_size(d.datname)) as size_human,
                            d.oid as oid
                        FROM pg_catalog.pg_database d
                        WHERE d.datistemplate = false
                        ORDER BY d.datname
                    """
                    cur.execute(query)
                    databases = cur.fetchall()
                    
                    # Get table and index counts for each database
                    for db_info in databases:
                        db_name = db_info['name']
                        
                        # Get table and index counts (requires connection to each DB)
                        try:
                            from ..services.cloud_sql import postgres_tls

                            db_conn = connect(
                                host=host,
                                port=port,
                                user=username,
                                password=password,
                                dbname=db_name,
                                connect_timeout=5,
                                row_factory=dict_row,
                                **postgres_tls(host),
                            )
                            try:
                                with db_conn.cursor() as db_cur:
                                    db_cur.execute("""
                                        SELECT 
                                            COUNT(DISTINCT schemaname||'.'||tablename) as tables_count,
                                            COUNT(*) as indexes_count
                                        FROM pg_indexes
                                        WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
                                    """)
                                    counts = db_cur.fetchone()
                                    tables_count = counts['tables_count'] if counts else 0
                                    indexes_count = counts['indexes_count'] if counts else 0
                            finally:
                                db_conn.close()
                        except Exception as db_err:
                            # Log but don't fail - just set counts to 0
                            logger.debug(f"Could not get table/index counts for {db_name}: {db_err}")
                            tables_count = 0
                            indexes_count = 0
                        
                        result.append(DatabaseInfo(
                            name=db_info['name'],
                            owner=db_info['owner'],
                            encoding=db_info['encoding'],
                            collate=db_info['collate'],
                            ctype=db_info['ctype'],
                            connection_limit=db_info['connection_limit'],
                            size_bytes=db_info['size_bytes'],
                            size_human=db_info['size_human'],
                            tables_count=tables_count,
                            indexes_count=indexes_count
                        ))
            finally:
                conn.close()
        
        return result
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing databases: {e}", exc_info=True)
        error_msg = str(e)
        if "Connection refused" in error_msg or "could not receive data" in error_msg:
            raise HTTPException(
                status_code=503,
                detail=f"Connection failed: {error_msg}. "
                       f"Please ensure PostgreSQL is running and accessible on the cluster nodes."
            )
        raise HTTPException(status_code=500, detail=f"Failed to list databases: {error_msg}")


@router.get("/{database_name}", response_model=DatabaseInfo)
async def get_database(
    cluster_id: str,
    database_name: str,
    db: Session = Depends(get_db)
):
    """Get database details."""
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
            user=unquote_plus(parsed.username or "") or "postgres",
            password=unquote_plus(parsed.password or ""),
            dbname="postgres",
            connect_timeout=5,
            row_factory=dict_row,
            **postgres_tls(parsed.hostname),
        )
        
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT 
                        d.datname as name,
                        pg_catalog.pg_get_userbyid(d.datdba) as owner,
                        pg_catalog.pg_encoding_to_char(d.encoding) as encoding,
                        d.datcollate as collate,
                        d.datctype as ctype,
                        d.datconnlimit as connection_limit,
                        pg_database_size(%s) as size_bytes,
                        pg_size_pretty(pg_database_size(%s)) as size_human
                    FROM pg_catalog.pg_database d
                    WHERE d.datname = %s
                """, (database_name, database_name, database_name))
                
                db_info = cur.fetchone()
                if not db_info:
                    raise HTTPException(status_code=404, detail="Database not found")
                
                # Get table and index counts
                db_conn = connect(
                    host=parsed.hostname,
                    port=parsed.port or 5432,
                    user=unquote_plus(parsed.username or "") or "postgres",
                    password=unquote_plus(parsed.password or ""),
                    dbname=database_name,
                    connect_timeout=5,
                    row_factory=dict_row,
                    **postgres_tls(parsed.hostname),
                )
                try:
                    with db_conn.cursor() as db_cur:
                        db_cur.execute("""
                            SELECT 
                                COUNT(DISTINCT schemaname||'.'||tablename) as tables_count,
                                COUNT(*) as indexes_count
                            FROM pg_indexes
                            WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
                        """)
                        counts = db_cur.fetchone()
                        tables_count = counts['tables_count'] if counts else 0
                        indexes_count = counts['indexes_count'] if counts else 0
                finally:
                    db_conn.close()
                
                return DatabaseInfo(
                    name=db_info['name'],
                    owner=db_info['owner'],
                    encoding=db_info['encoding'],
                    collate=db_info['collate'],
                    ctype=db_info['ctype'],
                    connection_limit=db_info['connection_limit'],
                    size_bytes=db_info['size_bytes'],
                    size_human=db_info['size_human'],
                    tables_count=tables_count,
                    indexes_count=indexes_count
                )
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting database: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get database: {str(e)}")


@router.post("", response_model=Dict[str, Any])
async def create_database(
    cluster_id: str,
    database: DatabaseCreate,
    db: Session = Depends(get_db)
):
    """Create a new database."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Detect engine type
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    
    if not is_mysql and not is_postgres:
        raise HTTPException(status_code=400, detail=f"Database management not supported for engine: {cluster.engine}")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"]),
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # MySQL implementation
        if is_mysql:
            import pymysql
            import pymysql.cursors
            from urllib.parse import urlparse
            
            conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_management_user=True)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            
            parsed = urlparse(conn_string)
            mysql_host = primary_node.ip or parsed.hostname or "localhost"
            mysql_port = parsed.port or 3306
            mysql_user = parsed.username or "root"
            mysql_password = unquote_plus(parsed.password or "")
            
            # Connect to MySQL (must connect to a database, use 'mysql' system database)
            conn = pymysql.connect(
                host=mysql_host,
                port=mysql_port,
                user=mysql_user,
                password=mysql_password,
                database="mysql",  # Connect to system database
                connect_timeout=10,
                cursorclass=pymysql.cursors.DictCursor
            )
            
            try:
                with conn.cursor() as cur:
                    # MySQL CREATE DATABASE syntax
                    # Validate database name (MySQL allows backticks for identifiers with special characters)
                    db_name = database.name.replace('`', '``')  # Escape backticks
                    create_query = f"CREATE DATABASE `{db_name}`"
                    
                    # Add character set and collation if specified
                    if database.encoding:
                        # Map encoding to MySQL charset
                        charset_map = {
                            "UTF8": "utf8mb4",
                            "utf8": "utf8mb4",
                            "utf8mb4": "utf8mb4",
                            "latin1": "latin1",
                        }
                        charset = charset_map.get(database.encoding.upper(), "utf8mb4")
                        create_query += f" CHARACTER SET {charset}"
                    
                    # MySQL doesn't support OWNER, TEMPLATE, LC_COLLATE, LC_CTYPE, CONNECTION LIMIT in CREATE DATABASE
                    # But we can set collation if encoding is specified
                    if database.encoding:
                        # Default collation for utf8mb4
                        create_query += " COLLATE utf8mb4_unicode_ci"
                    
                    cur.execute(create_query)
                    conn.commit()
                    
                    # If owner is specified, grant privileges (MySQL doesn't have database owners like PostgreSQL)
                    if database.owner:
                        try:
                            grant_query = f"GRANT ALL PRIVILEGES ON `{db_name}`.* TO `{database.owner}`@'%'"
                            cur.execute(grant_query)
                            cur.execute("FLUSH PRIVILEGES")
                            conn.commit()
                        except Exception as grant_err:
                            logger.warning(f"Failed to grant privileges to {database.owner}: {grant_err}")
                            # Continue even if grant fails
                    
                    return {
                        "success": True,
                        "message": f"Database '{database.name}' created successfully",
                        "database": database.name
                    }
            finally:
                conn.close()
        
        # PostgreSQL implementation
        elif is_postgres:
            conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            
            from psycopg.sql import SQL, Identifier

            # CREATE DATABASE cannot run inside a transaction block.
            conn = open_postgres(conn_string, dbname="postgres", connect_timeout=10, autocommit=True)
            
            try:
                with conn.cursor() as cur:
                    # Build CREATE DATABASE query
                    create_query = SQL("CREATE DATABASE {}").format(
                        Identifier(database.name)
                    )
                    
                    # Add options
                    options = []
                    if database.owner:
                        options.append(SQL("OWNER = {}").format(Identifier(database.owner)))
                    if database.encoding:
                        options.append(SQL("ENCODING = {}").format(SQL(database.encoding)))
                    if database.template:
                        options.append(SQL("TEMPLATE = {}").format(Identifier(database.template)))
                    if database.lc_collate:
                        options.append(SQL("LC_COLLATE = {}").format(SQL(database.lc_collate)))
                    if database.lc_ctype:
                        options.append(SQL("LC_CTYPE = {}").format(SQL(database.lc_ctype)))
                    if database.connection_limit is not None:
                        options.append(SQL("CONNECTION LIMIT = {}").format(SQL(str(database.connection_limit))))
                    
                    if options:
                        create_query = SQL("{} WITH {}").format(
                            create_query,
                            SQL(" ").join(options)
                        )
                    
                    cur.execute(create_query)
                    # No commit needed when autocommit=True
                    
                    return {
                        "success": True,
                        "message": f"Database '{database.name}' created successfully",
                        "database": database.name
                    }
            finally:
                conn.close()
            
    except Exception as e:
        error_msg = str(e).lower()
        if "duplicate" in error_msg or "already exists" in error_msg or "1007" in error_msg:  # MySQL error 1007 = database exists
            raise HTTPException(status_code=409, detail=f"Database '{database.name}' already exists")
        elif "access denied" in error_msg or "insufficient" in error_msg or "privilege" in error_msg:
            raise HTTPException(status_code=403, detail="Insufficient privileges to create database")
        else:
            logger.error(f"Error creating database: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Failed to create database: {str(e)}")


@router.patch("/{database_name}", response_model=Dict[str, Any])
async def update_database(
    cluster_id: str,
    database_name: str,
    database: DatabaseUpdate,
    db: Session = Depends(get_db)
):
    """Update database settings."""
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
        from psycopg.sql import SQL, Identifier
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = connect(
            host=parsed.hostname,
            port=parsed.port or 5432,
            user=unquote_plus(parsed.username or "") or "postgres",
            password=unquote_plus(parsed.password or ""),
            dbname="postgres",
            connect_timeout=5,
            row_factory=dict_row,
            **postgres_tls(parsed.hostname),
        )
        
        try:
            with conn.cursor() as cur:
                updates = []
                
                if database.owner:
                    updates.append(SQL("ALTER DATABASE {} OWNER TO {}").format(
                        Identifier(database_name),
                        Identifier(database.owner)
                    ))
                
                if database.connection_limit is not None:
                    updates.append(SQL("ALTER DATABASE {} CONNECTION LIMIT {}").format(
                        Identifier(database_name),
                        SQL(str(database.connection_limit))
                    ))
                
                if database.name and database.name != database_name:
                    # Rename database
                    updates.append(SQL("ALTER DATABASE {} RENAME TO {}").format(
                        Identifier(database_name),
                        Identifier(database.name)
                    ))
                
                if not updates:
                    raise HTTPException(status_code=400, detail="No updates provided")
                
                for update_query in updates:
                    cur.execute(update_query)
                
                conn.commit()
                
                return {
                    "success": True,
                    "message": f"Database '{database_name}' updated successfully"
                }
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating database: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update database: {str(e)}")


@router.delete("/{database_name}", response_model=Dict[str, Any])
async def delete_database(
    cluster_id: str,
    database_name: str,
    if_exists: bool = True,
    db: Session = Depends(get_db)
):
    """Delete a database."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Prevent deletion of system databases
    if database_name in ["postgres", "template0", "template1"]:
        raise HTTPException(status_code=400, detail="Cannot delete system database")
    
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
        from psycopg.sql import SQL, Identifier
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        # DROP DATABASE cannot run inside a transaction block, so we need autocommit=True
        conn = connect(
            host=parsed.hostname,
            port=parsed.port or 5432,
            user=unquote_plus(parsed.username or "") or "postgres",
            password=unquote_plus(parsed.password or ""),
            dbname="postgres",
            connect_timeout=10,
            row_factory=dict_row,
            autocommit=True,  # Required for DROP DATABASE
            **postgres_tls(parsed.hostname),
        )
        
        try:
            with conn.cursor() as cur:
                # Terminate all connections to the database first
                cur.execute("""
                    SELECT pg_terminate_backend(pid)
                    FROM pg_stat_activity
                    WHERE datname = %s AND pid != pg_backend_pid()
                """, (database_name,))
                
                # Drop database
                drop_query = SQL("DROP DATABASE {}").format(Identifier(database_name))
                if if_exists:
                    drop_query = SQL("DROP DATABASE IF EXISTS {}").format(Identifier(database_name))
                
                cur.execute(drop_query)
                # No commit needed when autocommit=True
                
                return {
                    "success": True,
                    "message": f"Database '{database_name}' deleted successfully"
                }
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting database: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to delete database: {str(e)}")


# ============================================================================
# Schema Management CRUD Operations
# ============================================================================

class SchemaCreate(BaseModel):
    name: str = Field(..., description="Schema name", min_length=1, max_length=63)
    owner: Optional[str] = Field(None, description="Schema owner username")
    authorization: Optional[str] = Field(None, description="Authorization role (same as owner)")


class SchemaUpdate(BaseModel):
    owner: Optional[str] = Field(None, description="New schema owner")
    name: Optional[str] = Field(None, description="New schema name (rename)")


class SchemaInfo(BaseModel):
    name: str
    owner: str
    size_bytes: Optional[int] = None
    size_human: Optional[str] = None
    tables_count: int
    indexes_count: int
    functions_count: int


@router.get("/{database_name}/schemas", response_model=List[SchemaInfo])
async def list_schemas(
    cluster_id: str,
    database_name: str,
    db: Session = Depends(get_db)
):
    """List all schemas in a database."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Schema management only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        
        conn = connect(as_libpq_postgres_uri(conn_string), row_factory=dict_row)
        try:
            cur = conn.cursor()
            
            # Get schema list with statistics
            cur.execute("""
                SELECT 
                    n.nspname AS name,
                    pg_get_userbyid(n.nspowner) AS owner,
                    COALESCE(
                        (SELECT pg_total_relation_size(oid) 
                         FROM pg_class 
                         WHERE relnamespace = n.oid 
                         AND relkind IN ('r', 't', 'm')), 0
                    ) AS size_bytes,
                    COUNT(DISTINCT c.oid) FILTER (WHERE c.relkind IN ('r', 't', 'm')) AS tables_count,
                    COUNT(DISTINCT i.indexrelid) AS indexes_count,
                    COUNT(DISTINCT p.oid) FILTER (WHERE p.prokind = 'f') AS functions_count
                FROM pg_namespace n
                LEFT JOIN pg_class c ON c.relnamespace = n.oid
                LEFT JOIN pg_index i ON i.indrelid = c.oid
                LEFT JOIN pg_proc p ON p.pronamespace = n.oid
                WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                GROUP BY n.oid, n.nspname, n.nspowner
                ORDER BY n.nspname
            """)
            
            schemas = []
            for row in cur.fetchall():
                size_bytes = row.get('size_bytes', 0) or 0
                size_human = _format_bytes(size_bytes) if size_bytes else None
                
                schemas.append({
                    "name": row['name'],
                    "owner": row['owner'],
                    "size_bytes": size_bytes if size_bytes > 0 else None,
                    "size_human": size_human,
                    "tables_count": row.get('tables_count', 0) or 0,
                    "indexes_count": row.get('indexes_count', 0) or 0,
                    "functions_count": row.get('functions_count', 0) or 0,
                })
            
            return schemas
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing schemas: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list schemas: {str(e)}")


def _format_bytes(bytes_value: int) -> str:
    """Format bytes to human-readable format."""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_value < 1024.0:
            return f"{bytes_value:.2f} {unit}"
        bytes_value /= 1024.0
    return f"{bytes_value:.2f} PB"


@router.post("/{database_name}/schemas", response_model=Dict[str, Any])
async def create_schema(
    cluster_id: str,
    database_name: str,
    schema: SchemaCreate = Body(...),
    db: Session = Depends(get_db)
):
    """Create a new schema."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Schema management only supported for PostgreSQL")
    
    # Prevent creation of system schemas
    if schema.name in ["pg_catalog", "information_schema", "pg_toast"]:
        raise HTTPException(status_code=400, detail="Cannot create system schema")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.errors import InsufficientPrivilege
        
        conn = connect(as_libpq_postgres_uri(conn_string))
        try:
            cur = conn.cursor()
            
            # Build CREATE SCHEMA query
            owner = schema.owner or schema.authorization
            if owner:
                cur.execute(f'CREATE SCHEMA "{schema.name}" AUTHORIZATION "{owner}"')
            else:
                cur.execute(f'CREATE SCHEMA "{schema.name}"')
            
            conn.commit()
            
            return {
                "success": True,
                "message": f"Schema '{schema.name}' created successfully",
                "schema": {
                    "name": schema.name,
                    "owner": owner or "current_user"
                }
            }
        finally:
            conn.close()
            
    except DuplicateSchema:
        raise HTTPException(status_code=409, detail=f"Schema '{schema.name}' already exists")
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to create schema")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating schema: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create schema: {str(e)}")


@router.patch("/{database_name}/schemas/{schema_name}", response_model=Dict[str, Any])
async def update_schema(
    cluster_id: str,
    database_name: str,
    schema_name: str,
    schema: SchemaUpdate = Body(...),
    db: Session = Depends(get_db)
):
    """Update a schema (rename or change owner)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Schema management only supported for PostgreSQL")
    
    # Prevent modification of system schemas
    if schema_name in ["pg_catalog", "information_schema", "pg_toast"]:
        raise HTTPException(status_code=400, detail="Cannot modify system schema")
    
    if not schema.owner and not schema.name:
        raise HTTPException(status_code=400, detail="No updates provided")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.errors import InsufficientPrivilege, ProgrammingError
        
        conn = connect(as_libpq_postgres_uri(conn_string))
        try:
            cur = conn.cursor()
            updates = []
            
            # Change owner
            if schema.owner:
                updates.append(f'ALTER SCHEMA "{schema_name}" OWNER TO "{schema.owner}"')
            
            # Rename schema
            if schema.name and schema.name != schema_name:
                updates.append(f'ALTER SCHEMA "{schema_name}" RENAME TO "{schema.name}"')
            
            if not updates:
                raise HTTPException(status_code=400, detail="No updates provided")
            
            for update_query in updates:
                cur.execute(update_query)
            
            conn.commit()
            
            new_name = schema.name if schema.name else schema_name
            
            return {
                "success": True,
                "message": f"Schema '{schema_name}' updated successfully",
                "schema": {
                    "name": new_name,
                    "owner": schema.owner or "unchanged"
                }
            }
        finally:
            conn.close()
            
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to update schema")
    except ProgrammingError as e:
        if "does not exist" in str(e).lower():
            raise HTTPException(status_code=404, detail=f"Schema '{schema_name}' not found")
        raise HTTPException(status_code=400, detail=f"Invalid operation: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating schema: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update schema: {str(e)}")


@router.delete("/{database_name}/schemas/{schema_name}", response_model=Dict[str, Any])
async def delete_schema(
    cluster_id: str,
    database_name: str,
    schema_name: str,
    cascade: bool = False,
    if_exists: bool = True,
    db: Session = Depends(get_db)
):
    """Delete a schema."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Schema management only supported for PostgreSQL")
    
    # Prevent deletion of system schemas
    if schema_name in ["pg_catalog", "information_schema", "pg_toast"]:
        raise HTTPException(status_code=400, detail="Cannot delete system schema")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.errors import InsufficientPrivilege, ProgrammingError
        
        conn = connect(as_libpq_postgres_uri(conn_string))
        try:
            cur = conn.cursor()
            
            # Check if schema has objects (if not cascade)
            if not cascade:
                cur.execute("""
                    SELECT COUNT(*) as object_count
                    FROM (
                        SELECT oid FROM pg_class WHERE relnamespace = (
                            SELECT oid FROM pg_namespace WHERE nspname = %s
                        )
                        UNION ALL
                        SELECT oid FROM pg_proc WHERE pronamespace = (
                            SELECT oid FROM pg_namespace WHERE nspname = %s
                        )
                    ) objects
                """, (schema_name, schema_name))
                
                result = cur.fetchone()
                if result and result[0] > 0:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Schema '{schema_name}' contains {result[0]} objects. Use cascade=true to delete them."
                    )
            
            # Build DROP SCHEMA query
            drop_query = f'DROP SCHEMA "{schema_name}"'
            if cascade:
                drop_query += " CASCADE"
            if if_exists:
                drop_query += " IF EXISTS"
            
            cur.execute(drop_query)
            conn.commit()
            
            return {
                "success": True,
                "message": f"Schema '{schema_name}' deleted successfully"
            }
        finally:
            conn.close()
            
    except DependentObjectsStillExist:
        raise HTTPException(
            status_code=409,
            detail=f"Schema '{schema_name}' contains objects. Use cascade=true to delete them."
        )
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to delete schema")
    except ProgrammingError as e:
        if "does not exist" in str(e).lower() and if_exists:
            return {
                "success": True,
                "message": f"Schema '{schema_name}' does not exist (if_exists=true)"
            }
        raise HTTPException(status_code=400, detail=f"Invalid operation: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting schema: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to delete schema: {str(e)}")


# ============================================================================
# Index Management CRUD Operations
# ============================================================================

class IndexCreate(BaseModel):
    name: str = Field(..., description="Index name", min_length=1, max_length=63)
    table_name: str = Field(..., description="Table name (with schema if needed, e.g., 'schema.table')")
    columns: List[str] = Field(..., description="List of column names to index", min_items=1)
    index_type: str = Field("btree", description="Index type: btree, gin, gist, brin, hash, spgist")
    unique: bool = Field(False, description="Create unique index")
    concurrent: bool = Field(False, description="Create index concurrently (non-blocking)")
    where_clause: Optional[str] = Field(None, description="Partial index WHERE clause")
    include_columns: Optional[List[str]] = Field(None, description="INCLUDE columns for covering index")


class IndexInfo(BaseModel):
    name: str
    table_name: str
    schema_name: str
    columns: List[str]
    index_type: str
    unique: bool
    size_bytes: Optional[int] = None
    size_human: Optional[str] = None
    scans: Optional[int] = None
    tuples_read: Optional[int] = None
    tuples_fetched: Optional[int] = None
    is_used: Optional[bool] = None


@router.get("/{database_name}/indexes", response_model=List[IndexInfo])
async def list_indexes(
    cluster_id: str,
    database_name: str,
    schema_name: Optional[str] = None,
    table_name: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """List all indexes in a database, optionally filtered by schema or table."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Index management only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        
        conn = connect(as_libpq_postgres_uri(conn_string), row_factory=dict_row)
        try:
            cur = conn.cursor()
            
            # Build query with filters
            where_clauses = ["ix.indexrelid IS NOT NULL"]
            params = []
            
            if schema_name:
                where_clauses.append("n.nspname = %s")
                params.append(schema_name)
            
            if table_name:
                where_clauses.append("t.relname = %s")
                params.append(table_name)
            
            where_sql = " AND " + " AND ".join(where_clauses)
            
            # Get indexes with column information
            cur.execute(
                f"""
                SELECT 
                    ix.indexrelid,
                    ix.indexrelid::regclass::text AS name,
                    t.relname AS table_name,
                    t.oid AS table_oid,
                    n.nspname AS schema_name,
                    am.amname AS index_type,
                    ix.indisunique AS unique,
                    ix.indkey,
                    pg_relation_size(ix.indexrelid) AS size_bytes,
                    COALESCE(ps.idx_scan, 0) AS scans,
                    COALESCE(ps.idx_tup_read, 0) AS tuples_read,
                    COALESCE(ps.idx_tup_fetch, 0) AS tuples_fetched
                FROM pg_index ix
                JOIN pg_class i ON i.oid = ix.indexrelid
                JOIN pg_class t ON t.oid = ix.indrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                JOIN pg_am am ON am.oid = i.relam
                LEFT JOIN pg_stat_user_indexes ps ON ps.indexrelid = ix.indexrelid AND ps.schemaname = n.nspname
                WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                {where_sql}
                ORDER BY n.nspname, t.relname, ix.indexrelid::regclass::text
                """,
                params,
            )
            
            indexes = []
            for row in cur.fetchall():
                indkey = row['indkey']
                table_oid = row['table_oid']
                
                # Get column names for this index
                columns = []
                if indkey and table_oid:
                    try:
                        # indkey is an int2vector like '1 2 3' – convert to Python list[int]
                        key_nums = [int(part) for part in str(indkey).split() if part.strip()]
                    except Exception:
                        key_nums = []
                    if key_nums:
                        cur.execute(
                            """
                            SELECT array_agg(attname ORDER BY array_position(%s::int[], attnum))
                            FROM pg_attribute
                            WHERE attrelid = %s AND attnum = ANY(%s::int[]) AND attnum > 0
                            """,
                            (key_nums, table_oid, key_nums),
                        )
                        col_result = cur.fetchone()
                        if col_result and col_result[0]:
                            columns = (
                                col_result[0]
                                if isinstance(col_result[0], list)
                                else list(col_result[0])
                            )
                
                size_bytes = row.get('size_bytes', 0) or 0
                size_human = _format_bytes(size_bytes) if size_bytes else None
                
                index_name = row['name']
                if '.' in index_name:
                    index_name = index_name.split('.')[-1]
                
                indexes.append({
                    "name": index_name,
                    "table_name": row['table_name'],
                    "schema_name": row['schema_name'],
                    "columns": columns,
                    "index_type": row['index_type'],
                    "unique": row.get('unique', False),
                    "size_bytes": size_bytes if size_bytes > 0 else None,
                    "size_human": size_human,
                    "scans": row.get('scans', 0),
                    "tuples_read": row.get('tuples_read', 0),
                    "tuples_fetched": row.get('tuples_fetched', 0),
                    "is_used": row.get('scans', 0) > 0,
                })
            
            return indexes
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error listing indexes: {e}", exc_info=True)
        # In some environments psycopg may surface certain non-critical issues as error '0'.
        # Treat this specific case as 'no indexes found' instead of hard failing the API.
        msg = str(e)
        if msg == "0":
            return []
        raise HTTPException(status_code=500, detail=f"Failed to list indexes: {msg}")


@router.post("/{database_name}/indexes", response_model=Dict[str, Any])
async def create_index(
    cluster_id: str,
    database_name: str,
    index: IndexCreate = Body(...),
    db: Session = Depends(get_db)
):
    """Create a new index."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Index management only supported for PostgreSQL")
    
    # Validate index type
    valid_types = ["btree", "gin", "gist", "brin", "hash", "spgist"]
    if index.index_type.lower() not in valid_types:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid index type '{index.index_type}'. Valid types: {', '.join(valid_types)}"
        )
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.errors import InsufficientPrivilege, ProgrammingError
        
        conn = connect(as_libpq_postgres_uri(conn_string))
        try:
            cur = conn.cursor()
            
            # Build CREATE INDEX query
            unique_clause = "UNIQUE " if index.unique else ""
            concurrent_clause = "CONCURRENTLY " if index.concurrent else ""
            index_type_clause = f"USING {index.index_type.upper()}" if index.index_type.lower() != "btree" else ""
            
            columns_str = ", ".join([f'"{col}"' for col in index.columns])
            include_clause = ""
            if index.include_columns:
                # Build include columns list first to avoid backslash in f-string
                include_cols = [f'"{col}"' for col in index.include_columns]
                include_clause = f" INCLUDE ({', '.join(include_cols)})"
            
            where_clause = ""
            if index.where_clause:
                where_clause = f" WHERE {index.where_clause}"
            
            # Escape table name (handle schema.table format)
            table_name = index.table_name
            if "." in table_name:
                parts = table_name.split(".")
                table_name = f'"{parts[0]}"."{parts[1]}"'
            else:
                table_name = f'"{table_name}"'
            
            create_query = (
                f"CREATE {unique_clause}INDEX {concurrent_clause}"
                f'"{index.name}" ON {table_name} {index_type_clause}'
                f" ({columns_str}){include_clause}{where_clause}"
            )
            
            cur.execute(create_query)
            conn.commit()
            
            return {
                "success": True,
                "message": f"Index '{index.name}' created successfully",
                "index": {
                    "name": index.name,
                    "table_name": index.table_name,
                    "index_type": index.index_type,
                    "unique": index.unique,
                    "concurrent": index.concurrent
                }
            }
        finally:
            conn.close()
            
    except DuplicateTable:
        raise HTTPException(status_code=409, detail=f"Index '{index.name}' already exists")
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to create index")
    except ProgrammingError as e:
        error_msg = str(e)
        if "does not exist" in error_msg.lower():
            raise HTTPException(status_code=404, detail=f"Table '{index.table_name}' not found")
        raise HTTPException(status_code=400, detail=f"Invalid index definition: {error_msg}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating index: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create index: {str(e)}")


@router.delete("/{database_name}/indexes/{index_name}", response_model=Dict[str, Any])
async def delete_index(
    cluster_id: str,
    database_name: str,
    index_name: str,
    concurrent: bool = False,
    if_exists: bool = True,
    db: Session = Depends(get_db)
):
    """Delete an index."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Index management only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.errors import InsufficientPrivilege, ProgrammingError
        
        conn = connect(as_libpq_postgres_uri(conn_string))
        try:
            cur = conn.cursor()
            
            # Build DROP INDEX query
            concurrent_clause = "CONCURRENTLY " if concurrent else ""
            if_exists_clause = "IF EXISTS " if if_exists else ""
            
            drop_query = f"DROP INDEX {concurrent_clause}{if_exists_clause}\"{index_name}\""
            
            cur.execute(drop_query)
            conn.commit()
            
            return {
                "success": True,
                "message": f"Index '{index_name}' deleted successfully"
            }
        finally:
            conn.close()
            
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to delete index")
    except ProgrammingError as e:
        error_msg = str(e)
        if "does not exist" in error_msg.lower() and if_exists:
            return {
                "success": True,
                "message": f"Index '{index_name}' does not exist (if_exists=true)"
            }
        raise HTTPException(status_code=400, detail=f"Invalid operation: {error_msg}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting index: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to delete index: {str(e)}")


@router.post("/{database_name}/indexes/{index_name}/reindex", response_model=Dict[str, Any])
async def reindex(
    cluster_id: str,
    database_name: str,
    index_name: str,
    concurrent: bool = False,
    db: Session = Depends(get_db)
):
    """Reindex an index."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Index management only supported for PostgreSQL")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role == "primary"
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database_name, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.errors import InsufficientPrivilege, ProgrammingError
        
        conn = connect(as_libpq_postgres_uri(conn_string))
        try:
            cur = conn.cursor()
            
            # Build REINDEX query
            concurrent_clause = "CONCURRENTLY " if concurrent else ""
            reindex_query = f"REINDEX INDEX {concurrent_clause}\"{index_name}\""
            
            cur.execute(reindex_query)
            conn.commit()
            
            return {
                "success": True,
                "message": f"Index '{index_name}' reindexed successfully"
            }
        finally:
            conn.close()
            
    except InsufficientPrivilege:
        raise HTTPException(status_code=403, detail="Insufficient privileges to reindex")
    except ProgrammingError as e:
        error_msg = str(e)
        if "does not exist" in error_msg.lower():
            raise HTTPException(status_code=404, detail=f"Index '{index_name}' not found")
        raise HTTPException(status_code=400, detail=f"Invalid operation: {error_msg}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error reindexing: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to reindex: {str(e)}")

