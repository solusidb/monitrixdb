"""
Maintenance Operations Service for PostgreSQL
Supports Vacuum Management and WAL Management
"""
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timedelta
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.errors import OperationalError, InsufficientPrivilege, ProgrammingError
from psycopg.sql import SQL, Identifier, Literal
import logging

logger = logging.getLogger(__name__)


def _extract_major_version(version: Optional[str]) -> int:
    """Extract major version number from version string."""
    if not version:
        return 14
    try:
        cleaned = "".join(ch for ch in str(version) if ch.isdigit() or ch == ".")
        if not cleaned:
            return 14
        major = int(cleaned.split(".")[0])
        return major if major >= 12 else 14
    except (ValueError, AttributeError):
        return 14


class MaintenanceManager:
    """Manages PostgreSQL maintenance operations: Vacuum and WAL."""
    
    def __init__(self, cluster: Any, node: Optional[Any] = None, db_session: Optional[Any] = None):
        self.cluster = cluster
        self.node = node
        self.db_session = db_session
        self.pg_major = _extract_major_version(cluster.version if hasattr(cluster, 'version') else None)
    
    def _get_connection(self, database: str = "postgres") -> Any:
        """Get database connection."""
        from .connection_manager import get_cluster_connection_string
        
        conn_string = get_cluster_connection_string(
            self.cluster, 
            self.node, 
            database,
            self.db_session
        )
        
        if not conn_string:
            raise ValueError("Cannot establish connection to cluster. Missing credentials or endpoint.")
        
        try:
            from urllib.parse import unquote, urlparse
            parsed = urlparse(conn_string)
            
            host = parsed.hostname
            port = parsed.port or 5432
            username = unquote(parsed.username or "") or "postgres"
            password = unquote(parsed.password or "")
            dbname = parsed.path.lstrip("/") or database
            
            if not host:
                raise ValueError("No host specified in connection string")
            
            logger.debug(f"Connecting to PostgreSQL at {host}:{port} as {username} to database {dbname}")
            
            from .cloud_sql import postgres_tls

            conn = connect(
                host=host,
                port=port,
                user=username,
                password=password,
                dbname=dbname,
                connect_timeout=8,
                row_factory=dict_row,
                **postgres_tls(host),
            )
            
            logger.debug(f"Successfully connected to cluster {getattr(self.cluster, 'id', 'unknown')}")
            return conn
        except ValueError as e:
            logger.error(f"ValueError connecting to database: {e}")
            raise
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Failed to connect to database: {error_msg}", exc_info=True)
            if "connection" in error_msg.lower() or "refused" in error_msg.lower():
                raise ConnectionError(f"Connection refused. Check if PostgreSQL is running and accessible at {host}:{port}")
            elif "timeout" in error_msg.lower():
                raise ConnectionError(f"Connection timeout. Check network connectivity to {host}:{port}")
            elif "password" in error_msg.lower() or "authentication" in error_msg.lower():
                raise ConnectionError(f"Authentication failed. Check username and password for {username}")
            else:
                raise ConnectionError(f"Failed to connect to database: {error_msg}")
    
    # ============================================================================
    # Vacuum Management
    # ============================================================================
    
    def get_vacuum_status(self, database: str = "postgres") -> Dict[str, Any]:
        """
        Get current vacuum status and statistics.
        """
        conn = None
        try:
            logger.debug(f"Getting vacuum status for database: {database}")
            conn = self._get_connection(database)
            logger.debug(f"Connection established successfully")
            
            # Get current vacuum operations
            vacuum_query = """
                SELECT 
                    pid,
                    datname,
                    usename,
                    state,
                    query,
                    query_start,
                    state_change,
                    wait_event_type,
                    wait_event
                FROM pg_stat_activity
                WHERE query ILIKE '%VACUUM%'
                ORDER BY query_start
            """
            
            # Get table vacuum statistics
            table_stats_query = """
                SELECT 
                    schemaname,
                    tablename,
                    n_dead_tup,
                    n_live_tup,
                    last_vacuum,
                    last_autovacuum,
                    last_analyze,
                    last_autoanalyze,
                    vacuum_count,
                    autovacuum_count,
                    analyze_count,
                    autoanalyze_count,
                    CASE 
                        WHEN n_live_tup > 0 
                        THEN (n_dead_tup::numeric / (n_live_tup + n_dead_tup)) * 100 
                        ELSE 0 
                    END as dead_tuple_pct
                FROM pg_stat_user_tables
                ORDER BY dead_tuple_pct DESC NULLS LAST
            """
            
            # Get autovacuum settings
            autovacuum_settings_query = """
                SELECT 
                    name,
                    setting,
                    unit,
                    context,
                    short_desc
                FROM pg_settings
                WHERE name LIKE 'autovacuum%'
                ORDER BY name
            """
            
            # Use cursor with dict_row factory (inherited from connection)
            with conn.cursor() as cur:
                logger.debug("Executing vacuum query...")
                cur.execute(vacuum_query)
                vacuum_rows = cur.fetchall()
                logger.debug(f"Fetched {len(vacuum_rows)} vacuum operations")
                # dict_row already returns dict objects, but handle edge cases
                vacuum_ops = []
                for row in vacuum_rows:
                    if isinstance(row, dict):
                        vacuum_ops.append(row)
                    else:
                        # Fallback: try to convert to dict
                        try:
                            vacuum_ops.append(dict(row))
                        except (TypeError, ValueError) as e:
                            logger.warning(f"Could not convert row to dict: {e}, row type: {type(row)}")
                            vacuum_ops.append({})
                
                cur.execute(table_stats_query)
                table_stats_rows = cur.fetchall()
                logger.debug(f"Fetched {len(table_stats_rows)} table statistics")
                table_stats = []
                for row in table_stats_rows:
                    if isinstance(row, dict):
                        table_stats.append(row)
                    else:
                        try:
                            table_stats.append(dict(row))
                        except (TypeError, ValueError) as e:
                            logger.warning(f"Could not convert table stat row to dict: {e}")
                            table_stats.append({})
                
                cur.execute(autovacuum_settings_query)
                autovacuum_settings_rows = cur.fetchall()
                logger.debug(f"Fetched {len(autovacuum_settings_rows)} autovacuum settings")
                autovacuum_settings = []
                for row in autovacuum_settings_rows:
                    if isinstance(row, dict):
                        autovacuum_settings.append(row)
                    else:
                        try:
                            autovacuum_settings.append(dict(row))
                        except (TypeError, ValueError) as e:
                            logger.warning(f"Could not convert autovacuum setting row to dict: {e}")
                            autovacuum_settings.append({})
            
            # Convert datetime objects to strings for JSON serialization
            for op in vacuum_ops:
                if isinstance(op, dict):
                    for key in ['query_start', 'state_change']:
                        if op.get(key) and isinstance(op[key], datetime):
                            op[key] = op[key].isoformat()
                        elif op.get(key) and hasattr(op[key], 'isoformat'):
                            # Handle other datetime-like objects
                            try:
                                op[key] = op[key].isoformat()
                            except Exception:
                                op[key] = str(op[key])
            
            for stat in table_stats:
                if isinstance(stat, dict):
                    for key in ['last_vacuum', 'last_autovacuum', 'last_analyze', 'last_autoanalyze']:
                        if stat.get(key) and isinstance(stat[key], datetime):
                            stat[key] = stat[key].isoformat()
                        elif stat.get(key) and hasattr(stat[key], 'isoformat'):
                            # Handle other datetime-like objects
                            try:
                                stat[key] = stat[key].isoformat()
                            except Exception:
                                stat[key] = str(stat[key])
            
            logger.debug("Preparing response data...")
            # Ensure all data structures are valid
            if not isinstance(vacuum_ops, list):
                vacuum_ops = []
            if not isinstance(table_stats, list):
                table_stats = []
            if not isinstance(autovacuum_settings, dict):
                autovacuum_settings = {}
            
            response_data = {
                "database": database,
                "active_vacuum_operations": vacuum_ops,
                "table_statistics": table_stats,
                "autovacuum_settings": autovacuum_settings,
                "summary": {
                    "active_vacuum_count": len(vacuum_ops),
                    "tables_with_dead_tuples": sum(1 for t in table_stats if isinstance(t, dict) and t.get('n_dead_tup', 0) > 0),
                    "total_dead_tuples": sum(t.get('n_dead_tup', 0) or 0 for t in table_stats if isinstance(t, dict)),
                    "total_live_tuples": sum(t.get('n_live_tup', 0) or 0 for t in table_stats if isinstance(t, dict)),
                }
            }
            logger.debug("Vacuum status retrieved successfully")
            return response_data
        
        except ValueError as e:
            logger.error(f"ValueError getting vacuum status: {e}", exc_info=True)
            raise
        except ConnectionError as e:
            logger.error(f"ConnectionError getting vacuum status: {e}", exc_info=True)
            raise
        except Exception as e:
            error_msg = str(e) if str(e) else f"{type(e).__name__}"
            logger.error(f"Error getting vacuum status: {error_msg}", exc_info=True)
            raise Exception(f"Failed to retrieve vacuum status: {error_msg}")
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def run_vacuum(
        self,
        database: str = "postgres",
        table: Optional[str] = None,
        schema: Optional[str] = None,
        full: bool = False,
        analyze: bool = False,
        verbose: bool = False,
        freeze: bool = False,
        disable_page_skipping: bool = False
    ) -> Dict[str, Any]:
        """
        Run manual VACUUM operation.
        
        Args:
            database: Target database
            table: Specific table to vacuum (optional)
            schema: Schema name if table is specified
            full: Run VACUUM FULL (requires exclusive lock)
            analyze: Run ANALYZE after vacuum
            verbose: Verbose output
            freeze: Freeze tuple ages
            disable_page_skipping: Disable page skipping
        """
        conn = None
        try:
            conn = self._get_connection(database)
            
            # Build VACUUM statement
            sql_parts = ["VACUUM"]
            
            if full:
                sql_parts.append("FULL")
            
            if verbose:
                sql_parts.append("VERBOSE")
            
            if freeze:
                sql_parts.append("FREEZE")
            
            if disable_page_skipping:
                sql_parts.append("DISABLE_PAGE_SKIPPING")
            
            if table:
                if schema:
                    sql_parts.append(f"{schema}.{table}")
                else:
                    sql_parts.append(table)
            
            if analyze:
                sql_parts.append("ANALYZE")
            
            sql = " ".join(sql_parts)
            
            logger.info(f"Running VACUUM on {database}: {sql}")
            
            start_time = datetime.now()
            
            with conn.cursor() as cur:
                cur.execute(sql)
                conn.commit()
            
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds()
            
            return {
                "success": True,
                "database": database,
                "table": table,
                "schema": schema,
                "operation": sql,
                "duration_seconds": duration,
                "started_at": start_time.isoformat(),
                "completed_at": end_time.isoformat(),
                "message": f"VACUUM completed successfully in {duration:.2f} seconds"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to run VACUUM. Requires table owner or superuser.",
                "database": database,
                "table": table,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error running VACUUM: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "database": database,
                "table": table,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_autovacuum_config(self) -> Dict[str, Any]:
        """
        Get autovacuum configuration settings.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            query = """
                SELECT 
                    name,
                    setting,
                    unit,
                    context,
                    vartype,
                    min_val,
                    max_val,
                    enumvals,
                    boot_val,
                    reset_val,
                    source,
                    short_desc
                FROM pg_settings
                WHERE name LIKE 'autovacuum%' OR name IN (
                    'vacuum_cost_delay',
                    'vacuum_cost_limit',
                    'vacuum_cost_page_dirty',
                    'vacuum_cost_page_hit',
                    'vacuum_cost_page_miss'
                )
                ORDER BY name
            """
            
            with conn.cursor() as cur:
                cur.execute(query)
                settings = [dict(row) for row in cur.fetchall()]
            
            # Group settings by category
            autovacuum_settings = [s for s in settings if s['name'].startswith('autovacuum')]
            vacuum_cost_settings = [s for s in settings if s['name'].startswith('vacuum_cost')]
            
            return {
                "autovacuum_settings": autovacuum_settings,
                "vacuum_cost_settings": vacuum_cost_settings,
                "all_settings": settings
            }
        
        except Exception as e:
            logger.error(f"Error getting autovacuum config: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def update_autovacuum_config(
        self,
        settings: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Update autovacuum configuration settings.
        Note: This requires superuser privileges and may require server restart for some settings.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            # ALTER SYSTEM cannot run inside a transaction block
            # We need to set autocommit mode
            conn.autocommit = True
            
            updated_settings = []
            errors = []
            
            for setting_name, setting_value in settings.items():
                try:
                    # Validate setting name
                    if not (setting_name.startswith('autovacuum') or setting_name.startswith('vacuum_cost')):
                        errors.append(f"Invalid setting name: {setting_name}")
                        continue
                    
                    # Validate and convert setting value
                    # Some settings might need specific types (boolean, integer, etc.)
                    # For now, we'll pass as string and let PostgreSQL handle conversion
                    setting_value_str = str(setting_value).strip()
                    
                    # Build ALTER SYSTEM statement
                    # Use Identifier for setting name and Literal for value to prevent SQL injection
                    # Note: We use Literal for the value because ALTER SYSTEM expects a literal value
                    sql = SQL("ALTER SYSTEM SET {} = {}").format(
                        Identifier(setting_name),
                        Literal(setting_value_str)
                    )
                    
                    logger.info(f"Updating setting {setting_name} = {setting_value_str}")
                    
                    with conn.cursor() as cur:
                        # ALTER SYSTEM writes to postgresql.auto.conf file
                        # It cannot run inside a transaction block, so we use autocommit mode
                        cur.execute(sql)
                    
                    updated_settings.append({
                        "name": setting_name,
                        "value": setting_value_str,
                        "status": "updated"
                    })
                
                except InsufficientPrivilege as e:
                    error_msg = str(e)
                    logger.error(f"Insufficient privilege for setting {setting_name}: {error_msg}")
                    errors.append(f"{setting_name}: Insufficient privileges. Requires superuser.")
                    updated_settings.append({
                        "name": setting_name,
                        "value": setting_value,
                        "status": "error",
                        "error": "Insufficient privileges. Requires superuser."
                    })
                except ProgrammingError as e:
                    error_msg = str(e)
                    logger.error(f"Programming error for setting {setting_name}: {error_msg}")
                    errors.append(f"{setting_name}: {error_msg}")
                    updated_settings.append({
                        "name": setting_name,
                        "value": setting_value,
                        "status": "error",
                        "error": error_msg
                    })
                except Exception as e:
                    error_msg = str(e)
                    logger.error(f"Error updating setting {setting_name}: {error_msg}", exc_info=True)
                    errors.append(f"{setting_name}: {error_msg}")
                    updated_settings.append({
                        "name": setting_name,
                        "value": setting_value,
                        "status": "error",
                        "error": error_msg
                    })
            
            return {
                "success": len(errors) == 0,
                "updated_settings": updated_settings,
                "errors": errors,
                "message": f"Updated {len([s for s in updated_settings if s['status'] == 'updated'])} settings. {len(errors)} errors."
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to update autovacuum settings. Requires superuser.",
                "updated_settings": [],
                "errors": ["Insufficient privileges"]
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error updating autovacuum config: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "updated_settings": [],
                "errors": [error_msg]
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    # ============================================================================
    # WAL Management
    # ============================================================================
    
    def get_wal_status(self) -> Dict[str, Any]:
        """
        Get WAL (Write-Ahead Log) status and statistics.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            # Get WAL size and location
            wal_size_query = """
                SELECT 
                    pg_current_wal_lsn() as current_wal_lsn,
                    pg_walfile_name(pg_current_wal_lsn()) as current_wal_file
            """
            
            # Get WAL statistics
            wal_stats_query = """
                SELECT 
                    pg_size_pretty(sum(size)) as total_size,
                    count(*) as file_count,
                    min(modification) as oldest_file,
                    max(modification) as newest_file
                FROM pg_ls_waldir()
            """
            
            # Get archive statistics (PostgreSQL 13+)
            # Note: pg_stat_archiver doesn't have a 'status' column
            # All archive information comes from archive_stats_query below
            if self.pg_major >= 13:
                archive_stats_query = """
                    SELECT 
                        archived_count,
                        last_archived_wal,
                        last_archived_time,
                        failed_count,
                        last_failed_wal,
                        last_failed_time,
                        stats_reset
                    FROM pg_stat_archiver
                """
            else:
                archive_stats_query = """
                    SELECT 
                        archived_count,
                        last_archived_wal,
                        last_archived_time,
                        failed_count,
                        last_failed_wal,
                        last_failed_time
                    FROM pg_stat_archiver
                """
            
            # Get WAL settings
            wal_settings_query = """
                SELECT 
                    name,
                    setting,
                    unit,
                    context,
                    short_desc
                FROM pg_settings
                WHERE name IN (
                    'wal_level',
                    'max_wal_size',
                    'min_wal_size',
                    'wal_keep_segments',
                    'wal_keep_size',
                    'wal_compression',
                    'archive_mode',
                    'archive_command',
                    'archive_timeout'
                )
                ORDER BY name
            """
            
            with conn.cursor() as cur:
                cur.execute(wal_size_query)
                wal_size = dict(cur.fetchone())
                
                # Try to get WAL statistics, but handle permission errors gracefully
                try:
                    cur.execute(wal_stats_query)
                    wal_stats = dict(cur.fetchone())
                except (InsufficientPrivilege, ProgrammingError) as e:
                    logger.warning(f"Insufficient privileges to query pg_ls_waldir(): {e}")
                    # Return empty stats if we don't have permission
                    wal_stats = {
                        'total_size': None,
                        'file_count': None,
                        'oldest_file': None,
                        'newest_file': None
                    }
                
                # Execute archive statistics query
                cur.execute(archive_stats_query)
                archive_stats_result = cur.fetchone()
                archive_stats = dict(archive_stats_result) if archive_stats_result else {}
                
                cur.execute(wal_settings_query)
                wal_settings = [dict(row) for row in cur.fetchall()]
            
            # Convert datetime objects
            for key in ['oldest_file', 'newest_file', 'last_archived_time', 'last_failed_time', 'stats_reset']:
                if archive_stats.get(key) and isinstance(archive_stats[key], datetime):
                    archive_stats[key] = archive_stats[key].isoformat()
                if wal_stats.get(key) and isinstance(wal_stats[key], datetime):
                    wal_stats[key] = wal_stats[key].isoformat()
            
            return {
                "wal_size": wal_size,
                "wal_statistics": wal_stats,
                "archive_statistics": archive_stats,
                "wal_settings": wal_settings,
                "summary": {
                    "current_wal_file": wal_size.get('current_wal_file'),
                    "current_wal_lsn": str(wal_size.get('current_wal_lsn', '')),
                    "total_wal_size": wal_stats.get('total_size'),
                    "wal_file_count": wal_stats.get('file_count', 0),
                    "archive_mode": next((s['setting'] for s in wal_settings if s['name'] == 'archive_mode'), 'off'),
                }
            }
        
        except Exception as e:
            logger.error(f"Error getting WAL status: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_wal_files(self, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Get list of WAL files with details.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            query = """
                SELECT 
                    name,
                    size,
                    pg_size_pretty(size) as size_pretty,
                    modification
                FROM pg_ls_waldir()
                ORDER BY modification DESC
                LIMIT %s
            """
            
            with conn.cursor() as cur:
                cur.execute(query, (limit,))
                files = [dict(row) for row in cur.fetchall()]
            
            # Convert datetime objects
            for file in files:
                if file.get('modification') and isinstance(file['modification'], datetime):
                    file['modification'] = file['modification'].isoformat()
            
            return files
        
        except Exception as e:
            logger.error(f"Error getting WAL files: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_archive_status(self) -> Dict[str, Any]:
        """
        Get detailed archive status.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            # Get archive statistics
            if self.pg_major >= 13:
                query = """
                    SELECT 
                        archived_count,
                        last_archived_wal,
                        last_archived_time,
                        failed_count,
                        last_failed_wal,
                        last_failed_time,
                        stats_reset
                    FROM pg_stat_archiver
                """
            else:
                query = """
                    SELECT 
                        archived_count,
                        last_archived_wal,
                        last_archived_time,
                        failed_count,
                        last_failed_wal,
                        last_failed_time
                    FROM pg_stat_archiver
                """
            
            # Get archive settings
            settings_query = """
                SELECT 
                    name,
                    setting,
                    unit,
                    context,
                    short_desc
                FROM pg_settings
                WHERE name IN (
                    'archive_mode',
                    'archive_command',
                    'archive_timeout'
                )
                ORDER BY name
            """
            
            with conn.cursor() as cur:
                cur.execute(query)
                stats_result = cur.fetchone()
                stats = dict(stats_result) if stats_result else {}
                
                cur.execute(settings_query)
                settings = [dict(row) for row in cur.fetchall()]
            
            # Convert datetime objects
            for key in ['last_archived_time', 'last_failed_time', 'stats_reset']:
                if stats.get(key) and isinstance(stats[key], datetime):
                    stats[key] = stats[key].isoformat()
            
            return {
                "archive_statistics": stats,
                "archive_settings": settings,
                "archive_enabled": next((s['setting'] for s in settings if s['name'] == 'archive_mode'), 'off') == 'on'
            }
        
        except Exception as e:
            logger.error(f"Error getting archive status: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_wal_retention_policy(self) -> Dict[str, Any]:
        """
        Get WAL retention policy configuration.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            query = """
                SELECT 
                    name,
                    setting,
                    unit,
                    context,
                    short_desc
                FROM pg_settings
                WHERE name IN (
                    'wal_keep_segments',
                    'wal_keep_size',
                    'max_wal_size',
                    'min_wal_size',
                    'archive_timeout'
                )
                ORDER BY name
            """
            
            with conn.cursor() as cur:
                cur.execute(query)
                settings = [dict(row) for row in cur.fetchall()]
            
            return {
                "retention_settings": settings,
                "summary": {
                    "wal_keep_size": next((s['setting'] for s in settings if s['name'] == 'wal_keep_size'), None),
                    "wal_keep_segments": next((s['setting'] for s in settings if s['name'] == 'wal_keep_segments'), None),
                    "max_wal_size": next((s['setting'] for s in settings if s['name'] == 'max_wal_size'), None),
                    "min_wal_size": next((s['setting'] for s in settings if s['name'] == 'min_wal_size'), None),
                }
            }
        
        except Exception as e:
            logger.error(f"Error getting WAL retention policy: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def update_wal_retention_policy(
        self,
        settings: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Update WAL retention policy settings.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            # ALTER SYSTEM cannot run inside a transaction block
            # We need to set autocommit mode
            conn.autocommit = True
            
            valid_settings = ['wal_keep_segments', 'wal_keep_size', 'max_wal_size', 'min_wal_size', 'archive_timeout']
            
            updated_settings = []
            errors = []
            
            for setting_name, setting_value in settings.items():
                try:
                    if setting_name not in valid_settings:
                        errors.append(f"Invalid setting name: {setting_name}")
                        continue
                    
                    # Build ALTER SYSTEM statement
                    # Use Identifier for setting name and Literal for value to prevent SQL injection
                    setting_value_str = str(setting_value).strip()
                    sql = SQL("ALTER SYSTEM SET {} = {}").format(
                        Identifier(setting_name),
                        Literal(setting_value_str)
                    )
                    
                    logger.info(f"Updating WAL retention setting {setting_name} = {setting_value_str}")
                    
                    with conn.cursor() as cur:
                        # ALTER SYSTEM writes to postgresql.auto.conf file
                        # It cannot run inside a transaction block, so we use autocommit mode
                        cur.execute(sql)
                    
                    updated_settings.append({
                        "name": setting_name,
                        "value": setting_value,
                        "status": "updated"
                    })
                
                except Exception as e:
                    error_msg = str(e)
                    logger.error(f"Error updating setting {setting_name}: {error_msg}")
                    errors.append(f"{setting_name}: {error_msg}")
                    updated_settings.append({
                        "name": setting_name,
                        "value": setting_value,
                        "status": "error",
                        "error": error_msg
                    })
            
            return {
                "success": len(errors) == 0,
                "updated_settings": updated_settings,
                "errors": errors,
                "message": f"Updated {len([s for s in updated_settings if s['status'] == 'updated'])} settings. {len(errors)} errors."
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to update WAL retention settings. Requires superuser.",
                "updated_settings": [],
                "errors": ["Insufficient privileges"]
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error updating WAL retention policy: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "updated_settings": [],
                "errors": [error_msg]
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

