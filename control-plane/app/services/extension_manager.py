"""
Extension Management Service for PostgreSQL
Supports multiple PostgreSQL versions (12, 13, 14, 15, 16+)
"""
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.errors import OperationalError, InsufficientPrivilege, ProgrammingError, DuplicateObject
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


def _get_available_extensions_query(pg_major: int) -> str:
    """
    Get query to list available extensions.
    Works for PostgreSQL 12+.
    """
    return """
        SELECT 
            name,
            default_version,
            comment,
            installed_version
        FROM pg_available_extensions
        ORDER BY name
    """


def _get_installed_extensions_query(pg_major: int) -> str:
    """
    Get query to list installed extensions in a database.
    Works for PostgreSQL 12+.
    """
    return """
        SELECT 
            extname as name,
            extversion as version,
            n.nspname as schema,
            extrelocatable as relocatable,
            extconfig as config_tables,
            extcondition as conditions
        FROM pg_extension e
        JOIN pg_namespace n ON e.extnamespace = n.oid
        ORDER BY extname
    """


def _get_extension_versions_query(extension_name: str, pg_major: int) -> str:
    """
    Get query to list available versions for an extension.
    """
    return """
        SELECT 
            name,
            version,
            superuser,
            trusted,
            relocatable,
            schema,
            requires,
            comment
        FROM pg_available_extension_versions
        WHERE name = %s
        ORDER BY version
    """


class ExtensionManager:
    """Manages PostgreSQL extensions with version-aware queries."""
    
    def __init__(self, cluster: Any, node: Optional[Any] = None, db_session: Optional[Any] = None):
        self.cluster = cluster
        self.node = node
        self.db_session = db_session
        self.pg_major = _extract_major_version(cluster.version if hasattr(cluster, 'version') else None)
        self.conn_string = None
    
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
            from urllib.parse import urlparse
            parsed = urlparse(conn_string)
            
            host = parsed.hostname
            port = parsed.port or 5432
            username = parsed.username or "postgres"
            password = parsed.password or ""
            dbname = parsed.path.lstrip("/") or database
            
            if not host:
                raise ValueError("No host specified in connection string")
            
            logger.debug(f"Connecting to PostgreSQL at {host}:{port} as {username} to database {dbname}")
            from .connection_manager import open_postgres
            conn = open_postgres(conn_string, dbname=dbname, connect_timeout=8)
            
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
    
    def get_available_extensions(self) -> List[Dict[str, Any]]:
        """
        Get list of available extensions.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            query = _get_available_extensions_query(self.pg_major)
            
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
            
            extensions = []
            for row in rows:
                ext_dict = dict(row)
                # Ensure all values are JSON-serializable
                serializable_dict = {}
                for key, value in ext_dict.items():
                    if value is None:
                        serializable_dict[key] = None
                    elif isinstance(value, (str, int, float, bool)):
                        serializable_dict[key] = value
                    else:
                        serializable_dict[key] = str(value) if value is not None else None
                
                extensions.append(serializable_dict)
            
            return extensions
        
        except Exception as e:
            logger.error(f"Error getting available extensions: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_installed_extensions(self, database: str = "postgres") -> List[Dict[str, Any]]:
        """
        Get list of installed extensions in a database.
        """
        conn = None
        try:
            conn = self._get_connection(database)
            query = _get_installed_extensions_query(self.pg_major)
            
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
            
            extensions = []
            for row in rows:
                ext_dict = dict(row)
                
                # Convert config_tables array to list if present
                if ext_dict.get("config_tables") is not None:
                    if isinstance(ext_dict["config_tables"], (list, tuple)):
                        ext_dict["config_tables"] = list(ext_dict["config_tables"])
                    else:
                        ext_dict["config_tables"] = None
                
                # Ensure all values are JSON-serializable
                serializable_dict = {}
                for key, value in ext_dict.items():
                    if value is None:
                        serializable_dict[key] = None
                    elif isinstance(value, (str, int, float, bool)):
                        serializable_dict[key] = value
                    elif isinstance(value, (list, tuple)):
                        serializable_dict[key] = list(value)
                    else:
                        serializable_dict[key] = str(value) if value is not None else None
                
                extensions.append(serializable_dict)
            
            return extensions
        
        except Exception as e:
            logger.error(f"Error getting installed extensions: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_extension_versions(self, extension_name: str) -> List[Dict[str, Any]]:
        """
        Get available versions for an extension.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            query = _get_extension_versions_query(extension_name, self.pg_major)
            
            with conn.cursor() as cur:
                cur.execute(query, (extension_name,))
                rows = cur.fetchall()
            
            versions = []
            for row in rows:
                version_dict = dict(row)
                
                # Convert requires array to list if present
                if version_dict.get("requires") is not None:
                    if isinstance(version_dict["requires"], (list, tuple)):
                        version_dict["requires"] = list(version_dict["requires"])
                    else:
                        version_dict["requires"] = None
                
                # Ensure all values are JSON-serializable
                serializable_dict = {}
                for key, value in version_dict.items():
                    if value is None:
                        serializable_dict[key] = None
                    elif isinstance(value, (str, int, float, bool)):
                        serializable_dict[key] = value
                    elif isinstance(value, (list, tuple)):
                        serializable_dict[key] = list(value)
                    else:
                        serializable_dict[key] = str(value) if value is not None else None
                
                versions.append(serializable_dict)
            
            return versions
        
        except Exception as e:
            logger.error(f"Error getting extension versions: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def install_extension(
        self,
        extension_name: str,
        database: str = "postgres",
        version: Optional[str] = None,
        schema: Optional[str] = None,
        cascade: bool = False
    ) -> Dict[str, Any]:
        """
        Install an extension.
        
        Args:
            extension_name: Name of extension to install
            database: Target database
            version: Specific version to install (default: latest)
            schema: Schema to install in (for relocatable extensions)
            cascade: Install dependencies automatically
        """
        conn = None
        try:
            conn = self._get_connection(database)
            
            # Build CREATE EXTENSION statement
            sql_parts = [f"CREATE EXTENSION IF NOT EXISTS {extension_name}"]
            
            if version:
                sql_parts.append(f"VERSION '{version}'")
            
            if schema:
                sql_parts.append(f"SCHEMA {schema}")
            
            if cascade:
                sql_parts.append("CASCADE")
            
            sql = " ".join(sql_parts)
            
            logger.info(f"Installing extension {extension_name} in database {database}: {sql}")
            
            with conn.cursor() as cur:
                cur.execute(sql)
                conn.commit()
            
            # Get installed extension info
            installed = self.get_installed_extensions(database)
            extension_info = next((ext for ext in installed if ext["name"] == extension_name), None)
            
            return {
                "success": True,
                "extension_name": extension_name,
                "database": database,
                "version": version or "default",
                "installed_version": extension_info["version"] if extension_info else None,
                "message": f"Extension {extension_name} installed successfully"
            }
        
        except DuplicateObject:
            return {
                "success": False,
                "error": f"Extension {extension_name} is already installed",
                "extension_name": extension_name,
                "database": database,
            }
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to install extension. Requires superuser or database owner.",
                "extension_name": extension_name,
                "database": database,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error installing extension {extension_name}: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "extension_name": extension_name,
                "database": database,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def uninstall_extension(
        self,
        extension_name: str,
        database: str = "postgres",
        cascade: bool = False,
        if_exists: bool = True
    ) -> Dict[str, Any]:
        """
        Uninstall an extension.
        
        Args:
            extension_name: Name of extension to uninstall
            database: Target database
            cascade: Also drop dependent objects
            if_exists: Don't error if extension doesn't exist
        """
        conn = None
        try:
            conn = self._get_connection(database)
            
            # Build DROP EXTENSION statement
            sql_parts = ["DROP EXTENSION"]
            
            if if_exists:
                sql_parts.append("IF EXISTS")
            
            sql_parts.append(extension_name)
            
            if cascade:
                sql_parts.append("CASCADE")
            
            sql = " ".join(sql_parts)
            
            logger.info(f"Uninstalling extension {extension_name} from database {database}: {sql}")
            
            with conn.cursor() as cur:
                cur.execute(sql)
                conn.commit()
            
            return {
                "success": True,
                "extension_name": extension_name,
                "database": database,
                "message": f"Extension {extension_name} uninstalled successfully"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to uninstall extension. Requires superuser or extension owner.",
                "extension_name": extension_name,
                "database": database,
            }
        except ProgrammingError as e:
            error_msg = str(e)
            if "does not exist" in error_msg.lower():
                return {
                    "success": False,
                    "error": f"Extension {extension_name} is not installed",
                    "extension_name": extension_name,
                    "database": database,
                }
            raise
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error uninstalling extension {extension_name}: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "extension_name": extension_name,
                "database": database,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def update_extension(
        self,
        extension_name: str,
        database: str = "postgres",
        version: Optional[str] = None,
        from_version: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Update an extension to a new version.
        
        Args:
            extension_name: Name of extension to update
            database: Target database
            version: Target version (default: latest)
            from_version: Current version (for validation)
        """
        conn = None
        try:
            conn = self._get_connection(database)
            
            # Build ALTER EXTENSION statement
            sql_parts = [f"ALTER EXTENSION {extension_name}"]
            
            if version:
                sql_parts.append(f"UPDATE TO '{version}'")
            else:
                sql_parts.append("UPDATE")
            
            sql = " ".join(sql_parts)
            
            logger.info(f"Updating extension {extension_name} in database {database}: {sql}")
            
            with conn.cursor() as cur:
                cur.execute(sql)
                conn.commit()
            
            # Get updated extension info
            installed = self.get_installed_extensions(database)
            extension_info = next((ext for ext in installed if ext["name"] == extension_name), None)
            
            return {
                "success": True,
                "extension_name": extension_name,
                "database": database,
                "new_version": extension_info["version"] if extension_info else None,
                "message": f"Extension {extension_name} updated successfully"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to update extension. Requires superuser or extension owner.",
                "extension_name": extension_name,
                "database": database,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error updating extension {extension_name}: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "extension_name": extension_name,
                "database": database,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass


