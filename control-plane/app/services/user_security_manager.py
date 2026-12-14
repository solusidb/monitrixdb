"""
User & Security Management Service for PostgreSQL
Supports User Management, Permissions, and Role Membership
"""
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timedelta
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.errors import OperationalError, InsufficientPrivilege, ProgrammingError, DuplicateObject
from psycopg.sql import SQL, Identifier, Literal
import logging
import json
import re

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


def re_safe_plugin_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_]+", name or ""))


class UserSecurityManager:
    """Manages PostgreSQL and MySQL users, roles, and permissions."""
    
    def __init__(self, cluster: Any, node: Optional[Any] = None, db_session: Optional[Any] = None):
        self.cluster = cluster
        self.node = node
        self.db_session = db_session
        self.pg_major = _extract_major_version(cluster.version if hasattr(cluster, 'version') else None)
        
        # Detect engine type
        engine_lower = (cluster.engine or "").lower()
        self.is_mysql = engine_lower in ("mysql", "mariadb", "percona")
        self.is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")

    def _is_cloud(self) -> bool:
        labels = self.cluster.labels if isinstance(getattr(self.cluster, "labels", None), dict) else {}
        return labels.get("cluster_type") == "cloud_managed"

    def _valid_until(self, value: Any) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.isoformat()
        text = str(value).strip()
        return text or None
    
    def _get_connection(self, database: str = "postgres") -> Any:
        """Get database connection (PostgreSQL or MySQL)."""
        from .connection_manager import get_cluster_connection_string
        
        # Determine default database based on engine
        default_db = "mysql" if self.is_mysql else "postgres"
        if database == "postgres" and self.is_mysql:
            database = "mysql"
        
        # For MySQL, use management user for DDL/DML operations (create user, grant, revoke)
        # If management user is not available, fallback to root user
        conn_string = get_cluster_connection_string(
            self.cluster, 
            self.node, 
            database,
            self.db_session,
            use_management_user=self.is_mysql
        )
        
        # If management user connection string is None for MySQL, try with root user as fallback
        if not conn_string and self.is_mysql:
            logger.warning("Management user connection string not available, trying root user as fallback")
            conn_string = get_cluster_connection_string(
                self.cluster, 
                self.node, 
                database,
                self.db_session,
                use_management_user=False
            )
        
        if not conn_string:
            # Check if this is an imported cluster
            labels = self.cluster.labels if isinstance(self.cluster.labels, dict) else {}
            is_imported = labels.get("imported", False) or labels.get("cluster_type") in ["self_managed", "cloud_managed"]
            
            if is_imported:
                raise ValueError(
                    "Database credentials are not configured for this imported cluster. "
                    f"Please configure credentials using POST /clusters/{getattr(self.cluster, 'id', 'unknown')}/credentials endpoint. "
                    "You need to provide database username and password to connect to the cluster."
                )
            else:
                raise ValueError("Cannot establish connection to cluster. Missing credentials or endpoint.")
        
        try:
            from urllib.parse import unquote, urlparse
            from .cloud_sql import sslmode_for_host

            parsed = urlparse(conn_string)
            url_host = parsed.hostname
            # Managed cloud endpoints must use the hostname from Vault. The stored node IP
            # can be a public address that does not match the database account.
            if url_host and sslmode_for_host(url_host):
                host = url_host
            else:
                host = self.node.ip if self.node and self.node.ip else url_host
            port = parsed.port or (3306 if self.is_mysql else 5432)
            username = unquote(parsed.username or "") or ("root" if self.is_mysql else "postgres")
            password = unquote(parsed.password or "")
            dbname = unquote((parsed.path or "").lstrip("/")) or database
            
            if not host:
                raise ValueError("No host specified in connection string")
            
            # MySQL connection
            if self.is_mysql:
                try:
                    import pymysql
                    import pymysql.cursors
                except ImportError:
                    raise ValueError("pymysql is not installed. Please install it: pip install pymysql")
                
                logger.debug(f"Connecting to MySQL at {host}:{port} as {username} to database {dbname}")
                
                from .cloud_sql import mysql_tls

                conn = pymysql.connect(
                    host=host,
                    port=port,
                    user=username,
                    password=password,
                    database=dbname,
                    connect_timeout=8,
                    cursorclass=pymysql.cursors.DictCursor,
                    **mysql_tls(host),
                )
                
                logger.debug(f"Successfully connected to MySQL cluster {getattr(self.cluster, 'id', 'unknown')}")
                return conn
            
            # PostgreSQL connection
            else:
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
                
                logger.debug(f"Successfully connected to PostgreSQL cluster {getattr(self.cluster, 'id', 'unknown')}")
                return conn
        except ValueError as e:
            logger.error(f"ValueError connecting to database: {e}")
            raise
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Failed to connect to database: {error_msg}", exc_info=True)
            el = error_msg.lower()
            # psycopg: "connection timeout expired" contains "connection" — check timeout before generic "connection"
            if "password" in el or "authentication" in el or "access denied" in el:
                raise ConnectionError("Authentication failed for the database account stored for this cluster.")
            if "timeout" in el:
                raise ConnectionError(
                    f"Connection timeout to {host}:{port}. "
                    f"The control-plane cannot reach PostgreSQL (firewall/security group may block TCP 5432 from this host, "
                    f"or use VPN/bastion). Verify: open 5432 from control-plane to DB nodes, and pg_hba allows your source IP."
                )
            if "refused" in el or (
                "could not connect" in el
            ):
                db_type = "MySQL" if self.is_mysql else "PostgreSQL"
                raise ConnectionError(f"Connection refused. Check if {db_type} is running and accessible at {host}:{port}")
            elif "password" in error_msg.lower() or "authentication" in error_msg.lower() or "access denied" in error_msg.lower():
                if self.is_mysql:
                    # For MySQL, provide more helpful error message
                    # Try to determine which user type was attempted
                    parsed_username = parsed.username if 'parsed' in locals() else username
                    if parsed_username == "management":
                        user_type = "management"
                    elif parsed_username == "monitoring":
                        user_type = "monitoring"
                    else:
                        user_type = "root"
                    
                    raise ConnectionError(
                        f"Authentication failed. Check username and password for {user_type} user. "
                        f"For MySQL, ensure 'mysql_{user_type}_password' is stored in Vault or cluster labels. "
                        f"Also verify that user '{parsed_username}'@'%' or '{parsed_username}'@'<backend-hostname>' exists in MySQL with proper grants."
                    )
                else:
                    raise ConnectionError(f"Authentication failed. Check username and password for {username}")
            else:
                raise ConnectionError(f"Failed to connect to database: {error_msg}")
    
    # ============================================================================
    # User Management
    # ============================================================================
    
    def _mysql_quote_ident(self, name: str) -> str:
        return "`" + name.replace("`", "``") + "`"

    def _mysql_quote_literal(self, value: str) -> str:
        return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"

    def list_users(self) -> List[Dict[str, Any]]:
        """
        List all database users/roles.
        """
        if self.is_mysql:
            return self._list_mysql_users()
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            query = """
                SELECT 
                    r.rolname as username,
                    r.rolsuper as is_superuser,
                    r.rolinherit as can_inherit,
                    r.rolcreaterole as can_create_role,
                    r.rolcreatedb as can_create_db,
                    r.rolcanlogin as can_login,
                    r.rolreplication as can_replicate,
                    r.rolbypassrls as bypass_rls,
                    r.rolconnlimit as connection_limit,
                    CASE WHEN r.rolvaliduntil = 'infinity' THEN NULL ELSE r.rolvaliduntil::text END as password_expires_at,
                    CASE 
                        WHEN r.rolvaliduntil IS NULL THEN false
                        WHEN r.rolvaliduntil < NOW() THEN true
                        ELSE false
                    END as password_expired,
                    r.oid as role_oid,
                    EXISTS (
                        SELECT 1 FROM pg_auth_members am
                        JOIN pg_roles g ON g.oid = am.roleid
                        WHERE am.member = r.oid AND g.rolname = 'rds_superuser'
                    ) as member_rds_superuser,
                    EXISTS (
                        SELECT 1 FROM pg_auth_members am
                        JOIN pg_roles g ON g.oid = am.roleid
                        WHERE am.member = r.oid AND g.rolname = 'rds_replication'
                    ) as member_rds_replication
                FROM pg_roles r
                WHERE r.rolname NOT IN ('pg_signal_backend', 'pg_read_all_settings', 'pg_read_all_stats', 'pg_stat_scan_tables', 'pg_monitor', 'pg_read_server_files', 'pg_write_server_files', 'pg_execute_server_program')
                  AND r.rolname NOT LIKE 'pg_%'
                ORDER BY r.rolname
            """
            
            with conn.cursor() as cur:
                cur.execute(query)
                users = [dict(row) for row in cur.fetchall()]
            
            # Convert datetime objects
            for user in users:
                if user.get('password_expires_at') and isinstance(user['password_expires_at'], datetime):
                    user['password_expires_at'] = user['password_expires_at'].isoformat()
                if user.pop("member_rds_superuser", False):
                    user["is_superuser"] = True
                if user.pop("member_rds_replication", False):
                    user["can_replicate"] = True
            
            return users
        
        except Exception as e:
            logger.error(f"Error listing users: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def _list_mysql_users(self) -> List[Dict[str, Any]]:
        conn = None
        try:
            conn = self._get_connection("mysql")
            query = """
                SELECT
                    User AS username,
                    Host AS host,
                    Super_priv AS is_superuser,
                    Create_priv AS can_create_db,
                    Create_user_priv AS can_create_role,
                    Repl_slave_priv AS can_replicate
                FROM mysql.user
                WHERE User NOT IN ('mysql.sys', 'mysql.session', 'mysql.infoschema', 'debian-sys-maint')
                  AND User NOT LIKE 'mysql.%'
                ORDER BY User, Host
            """
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
            users: List[Dict[str, Any]] = []
            seen = set()
            for row in rows:
                username = row.get("username") or row.get("User")
                if not username or username in seen:
                    continue
                seen.add(username)

                def _yes(val: Any) -> bool:
                    return str(val or "").upper() in ("Y", "1", "TRUE")

                users.append({
                    "username": username,
                    "host": row.get("host") or row.get("Host") or "%",
                    "is_superuser": _yes(row.get("is_superuser")),
                    "can_inherit": True,
                    "can_create_role": _yes(row.get("can_create_role")),
                    "can_create_db": _yes(row.get("can_create_db")),
                    "can_login": True,
                    "can_replicate": _yes(row.get("can_replicate")),
                    "bypass_rls": False,
                    "connection_limit": None,
                    "password_expires_at": None,
                    "password_expired": False,
                })
            return users
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def get_user_details(self, username: str) -> Dict[str, Any]:
        """
        Get detailed information about a user.
        """
        if self.is_mysql:
            users = self._list_mysql_users()
            user = next((u for u in users if u.get("username") == username), None)
            if not user:
                raise ValueError(f"User {username} not found")
            user["member_of"] = []
            return user
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            # Get user basic info
            user_query = """
                SELECT 
                    r.rolname as username,
                    r.rolsuper as is_superuser,
                    r.rolinherit as can_inherit,
                    r.rolcreaterole as can_create_role,
                    r.rolcreatedb as can_create_db,
                    r.rolcanlogin as can_login,
                    r.rolreplication as can_replicate,
                    r.rolbypassrls as bypass_rls,
                    r.rolconnlimit as connection_limit,
                    CASE WHEN r.rolvaliduntil = 'infinity' THEN NULL ELSE r.rolvaliduntil::text END as password_expires_at,
                    CASE 
                        WHEN r.rolvaliduntil IS NULL THEN false
                        WHEN r.rolvaliduntil < NOW() THEN true
                        ELSE false
                    END as password_expired,
                    r.oid as role_oid
                FROM pg_roles r
                WHERE r.rolname = %s
            """
            
            # Get role memberships
            membership_query = """
                SELECT 
                    rm.rolname as role_name,
                    r.rolname as member_name,
                    r.rolsuper as is_superuser,
                    r.rolcanlogin as can_login
                FROM pg_roles r
                JOIN pg_auth_members am ON r.oid = am.member
                JOIN pg_roles rm ON am.roleid = rm.oid
                WHERE r.rolname = %s
            """
            
            # Get database privileges
            db_privileges_query = """
                SELECT 
                    d.datname as database,
                    has_database_privilege(%s, d.oid, 'CONNECT') as can_connect,
                    has_database_privilege(%s, d.oid, 'CREATE') as can_create,
                    has_database_privilege(%s, d.oid, 'TEMPORARY') as can_create_temp
                FROM pg_database d
                WHERE d.datistemplate = false
                ORDER BY d.datname
            """
            
            with conn.cursor() as cur:
                cur.execute(user_query, (username,))
                user_result = cur.fetchone()
                if not user_result:
                    raise ValueError(f"User {username} not found")
                
                user_info = dict(user_result)
                
                cur.execute(membership_query, (username,))
                memberships = [dict(row) for row in cur.fetchall()]
                
                cur.execute(db_privileges_query, (username, username, username))
                db_privileges = [dict(row) for row in cur.fetchall()]
            
            # Convert datetime objects
            if user_info.get('password_expires_at') and isinstance(user_info['password_expires_at'], datetime):
                user_info['password_expires_at'] = user_info['password_expires_at'].isoformat()
            
            return {
                **user_info,
                "role_memberships": memberships,
                "database_privileges": db_privileges
            }
        
        except Exception as e:
            logger.error(f"Error getting user details: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def create_user(
        self,
        username: str,
        password: Optional[str] = None,
        is_superuser: bool = False,
        can_create_db: bool = False,
        can_create_role: bool = False,
        can_login: bool = True,
        can_replicate: bool = False,
        connection_limit: Optional[int] = None,
        password_expires_at: Optional[datetime] = None,
        bypass_rls: bool = False
    ) -> Dict[str, Any]:
        """
        Create a new database user.
        """
        conn = None
        try:
            default_db = "mysql" if self.is_mysql else "postgres"
            conn = self._get_connection(default_db)
            
            # MySQL implementation
            if self.is_mysql:
                if not password:
                    return {
                        "success": False,
                        "error": "Password is required for MySQL users",
                        "username": username,
                    }
                
                # MariaDB rejects MySQL-8 form: IDENTIFIED WITH mysql_native_password BY '...'
                # Use portable: CREATE USER 'user'@'%' IDENTIFIED BY 'password'
                # (MariaDB → mysql_native_password; MySQL 8 → server default auth plugin)
                ident = self._mysql_quote_ident(username)
                password_sql = self._mysql_quote_literal(password)
                
                with conn.cursor() as cur:
                    create_user_sql = f"CREATE USER {ident}@'%' IDENTIFIED BY {password_sql}"
                    
                    logger.info(f"Creating MySQL/MariaDB user {username}")
                    cur.execute(create_user_sql)
                    
                    # Only GRANT privileges that were explicitly requested.
                    # Do NOT auto-grant SELECT/INSERT/UPDATE/DELETE on *.* — the
                    # management account often lacks WITH GRANT OPTION, and MariaDB
                    # reports that as ERROR 1045 ("Access denied").
                    privileges = []
                    if is_superuser:
                        privileges.append("ALL PRIVILEGES")
                    else:
                        if can_create_db:
                            privileges.append("CREATE")
                        if can_create_role:
                            privileges.append("CREATE USER")
                        if can_replicate:
                            privileges.append("REPLICATION SLAVE")
                    
                    grant_warning = None
                    if privileges:
                        grant_sql = f"GRANT {', '.join(privileges)} ON *.* TO {ident}@'%'"
                        try:
                            cur.execute(grant_sql)
                        except Exception as grant_err:
                            # User was created; privilege assignment can be done later in UI
                            grant_warning = str(grant_err)
                            logger.warning(
                                "User %s created but GRANT failed (missing GRANT OPTION?): %s",
                                username,
                                grant_err,
                            )
                    
                    try:
                        cur.execute("FLUSH PRIVILEGES")
                    except Exception:
                        pass
                    conn.commit()
                
                # Get created user info
                try:
                    user_info = self.get_user_details(username)
                except Exception:
                    # If get_user_details fails, return basic info
                    user_info = {
                        "username": username,
                        "is_superuser": is_superuser,
                        "can_create_db": can_create_db,
                        "can_create_role": can_create_role,
                        "can_login": can_login,
                        "can_replicate": can_replicate,
                    }
                
                result = {
                    "success": True,
                    "username": username,
                    "message": f"User {username} created successfully",
                    "user": user_info,
                }
                if grant_warning:
                    result["warning"] = (
                        "User created, but privileges could not be granted automatically. "
                        "Assign privileges from the Permissions UI (management user needs GRANT OPTION)."
                    )
                return result
            
            # PostgreSQL implementation
            else:
                conn.autocommit = True
                
                # Build CREATE ROLE statement using SQL composition
                # Start with CREATE ROLE username
                sql_parts = [SQL("CREATE ROLE {}").format(Identifier(username))]
                
                # Collect all options
                options = []
                if password:
                    options.append(SQL("PASSWORD {}").format(Literal(password)))
                
                cloud = self._is_cloud()
                # Aurora has no real superuser. Admin access is membership in rds_superuser.
                options.append(SQL("SUPERUSER" if is_superuser and not cloud else "NOSUPERUSER"))
                
                if can_create_db:
                    options.append(SQL("CREATEDB"))
                else:
                    options.append(SQL("NOCREATEDB"))
                
                if can_create_role:
                    options.append(SQL("CREATEROLE"))
                else:
                    options.append(SQL("NOCREATEROLE"))
                
                if can_login:
                    options.append(SQL("LOGIN"))
                else:
                    options.append(SQL("NOLOGIN"))
                
                if not cloud:
                    options.append(SQL("REPLICATION" if can_replicate else "NOREPLICATION"))
                    options.append(SQL("BYPASSRLS" if bypass_rls else "NOBYPASSRLS"))
                
                if connection_limit is not None:
                    # CONNECTION LIMIT must be numeric, not quoted string
                    # Format directly in SQL string to avoid quotes around numeric value
                    # connection_limit is already validated as int, so safe to format directly
                    options.append(SQL("CONNECTION LIMIT " + str(int(connection_limit))))
                
                valid_until = self._valid_until(password_expires_at)
                if valid_until:
                    options.append(SQL("VALID UNTIL {}").format(Literal(valid_until)))
                
                # Combine all parts
                if options:
                    sql_parts.append(SQL("WITH"))
                    sql_parts.extend(options)
                
                sql = SQL(" ").join(sql_parts)
                
                logger.info(f"Creating PostgreSQL user {username}")
                
                with conn.cursor() as cur:
                    cur.execute(sql)
                    if cloud and is_superuser:
                        cur.execute(SQL("GRANT rds_superuser TO {}").format(Identifier(username)))
                    if cloud and can_replicate:
                        cur.execute(SQL("GRANT rds_replication TO {}").format(Identifier(username)))
                
                # Get created user info
                user_info = self.get_user_details(username)
                
                return {
                    "success": True,
                    "username": username,
                    "message": f"User {username} created successfully",
                    "user": user_info
                }
        
        except Exception as e:
            error_msg = str(e).lower()
            logger.error(f"Failed to create user: {e}", exc_info=True)
            
            if "duplicate" in error_msg or "already exists" in error_msg:
                return {
                    "success": False,
                    "error": f"User {username} already exists",
                    "username": username,
                }
            # MariaDB 1396 is a catch-all for CREATE USER failures (not only "exists")
            if "1396" in error_msg:
                return {
                    "success": False,
                    "error": (
                        f"CREATE USER failed for '{username}'@'%'. "
                        "The account may already exist, or the connected user lacks CREATE USER privilege."
                    ),
                    "username": username,
                }
            elif "access denied" in error_msg or "insufficient" in error_msg or "privilege" in error_msg:
                if self.is_mysql:
                    return {
                        "success": False,
                        "error": (
                            "Insufficient privileges or bad credentials for CREATE USER. "
                            "Ensure the management user can connect and has CREATE USER privilege."
                        ),
                        "username": username,
                    }
                return {
                    "success": False,
                    "error": "Insufficient privileges to create user. Requires superuser or CREATEROLE privilege.",
                    "username": username,
                }
            else:
                return {
                    "success": False,
                    "error": str(e),
                    "username": username,
                }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def alter_user(
        self,
        username: str,
        password: Optional[str] = None,
        is_superuser: Optional[bool] = None,
        can_create_db: Optional[bool] = None,
        can_create_role: Optional[bool] = None,
        can_login: Optional[bool] = None,
        can_replicate: Optional[bool] = None,
        connection_limit: Optional[int] = None,
        password_expires_at: Optional[datetime] = None,
        bypass_rls: Optional[bool] = None,
        rename_to: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Alter an existing user.
        """
        if self.is_mysql:
            return self._alter_mysql_user(
                username,
                password=password,
                is_superuser=is_superuser,
                can_create_db=can_create_db,
                can_create_role=can_create_role,
                can_replicate=can_replicate,
                rename_to=rename_to,
            )
        conn = None
        try:
            conn = self._get_connection("postgres")
            conn.autocommit = True
            
            changes = []
            
            # Handle rename first if specified
            if rename_to:
                sql = SQL("ALTER ROLE {} RENAME TO {}").format(
                    Identifier(username),
                    Identifier(rename_to)
                )
                logger.info(f"Renaming user {username} to {rename_to}")
                with conn.cursor() as cur:
                    cur.execute(sql)
                username = rename_to
                changes.append("renamed")
            
            # Build ALTER ROLE statements for other changes
            if password is not None:
                sql = SQL("ALTER ROLE {} WITH PASSWORD {}").format(
                    Identifier(username),
                    Literal(password)
                )
                logger.info(f"Changing password for user {username}")
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("password")
            
            cloud = self._is_cloud()
            if is_superuser is not None:
                if cloud:
                    sql = SQL("GRANT rds_superuser TO {}" if is_superuser else "REVOKE rds_superuser FROM {}").format(
                        Identifier(username)
                    )
                else:
                    sql = SQL("ALTER ROLE {} {}").format(
                        Identifier(username),
                        SQL("SUPERUSER" if is_superuser else "NOSUPERUSER")
                    )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("superuser")
            
            if can_create_db is not None:
                sql = SQL("ALTER ROLE {} {}").format(
                    Identifier(username),
                    SQL("CREATEDB" if can_create_db else "NOCREATEDB")
                )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("create_db")
            
            if can_create_role is not None:
                sql = SQL("ALTER ROLE {} {}").format(
                    Identifier(username),
                    SQL("CREATEROLE" if can_create_role else "NOCREATEROLE")
                )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("create_role")
            
            if can_login is not None:
                sql = SQL("ALTER ROLE {} {}").format(
                    Identifier(username),
                    SQL("LOGIN" if can_login else "NOLOGIN")
                )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("login")
            
            if can_replicate is not None:
                if cloud:
                    sql = SQL("GRANT rds_replication TO {}" if can_replicate else "REVOKE rds_replication FROM {}").format(
                        Identifier(username)
                    )
                else:
                    sql = SQL("ALTER ROLE {} {}").format(
                        Identifier(username),
                        SQL("REPLICATION" if can_replicate else "NOREPLICATION")
                    )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("replication")
            
            if connection_limit is not None:
                # CONNECTION LIMIT must be numeric, not quoted string
                # Format directly in SQL string to avoid quotes around numeric value
                # connection_limit is already validated as int, so safe to format directly
                sql = SQL("ALTER ROLE {} CONNECTION LIMIT " + str(connection_limit)).format(
                    Identifier(username)
                )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("connection_limit")
            
            if password_expires_at is not None:
                if password_expires_at:
                    sql = SQL("ALTER ROLE {} VALID UNTIL {}").format(
                        Identifier(username),
                        Literal(password_expires_at.isoformat())
                    )
                else:
                    sql = SQL("ALTER ROLE {} VALID UNTIL 'infinity'").format(
                        Identifier(username)
                    )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("password_expires_at")
            
            if bypass_rls is not None and not cloud:
                sql = SQL("ALTER ROLE {} {}").format(
                    Identifier(username),
                    SQL("BYPASSRLS" if bypass_rls else "NOBYPASSRLS")
                )
                with conn.cursor() as cur:
                    cur.execute(sql)
                changes.append("bypass_rls")
            
            if not changes:
                return {
                    "success": False,
                    "error": "No changes specified",
                    "username": username,
                }
            
            # Get updated user info
            user_info = self.get_user_details(username)
            
            return {
                "success": True,
                "username": username,
                "changes": changes,
                "message": f"User {username} updated successfully",
                "user": user_info
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to alter user. Requires superuser or role owner.",
                "username": username,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error altering user {username}: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "username": username,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def drop_user(self, username: str, if_exists: bool = True) -> Dict[str, Any]:
        """
        Drop a database user (PostgreSQL or MySQL).
        """
        conn = None
        try:
            default_db = "mysql" if self.is_mysql else "postgres"
            conn = self._get_connection(default_db)
            
            # MySQL implementation
            if self.is_mysql:
                with conn.cursor() as cur:
                    # MySQL DROP USER syntax
                    username_escaped = username.replace("'", "''").replace("`", "``")
                    if if_exists:
                        drop_sql = f"DROP USER IF EXISTS `{username_escaped}`@'%'"
                    else:
                        drop_sql = f"DROP USER `{username_escaped}`@'%'"
                    
                    logger.info(f"Dropping MySQL user {username}")
                    cur.execute(drop_sql)
                    cur.execute("FLUSH PRIVILEGES")
                    conn.commit()
                
                return {
                    "success": True,
                    "username": username,
                    "message": f"User {username} dropped successfully"
                }
            
            # PostgreSQL implementation
            else:
                conn.autocommit = True
                
                sql_parts = [SQL("DROP ROLE")]
                if if_exists:
                    sql_parts.append(SQL("IF EXISTS"))
                sql_parts.append(Identifier(username))
                
                sql = SQL(" ").join(sql_parts)
                
                logger.info(f"Dropping PostgreSQL user {username}")
                
                with conn.cursor() as cur:
                    cur.execute(sql)
                
                return {
                    "success": True,
                    "username": username,
                    "message": f"User {username} dropped successfully"
                }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to drop user. Requires superuser or role owner.",
                "username": username,
            }
        except ProgrammingError as e:
            error_msg = str(e)
            if "does not exist" in error_msg.lower():
                return {
                    "success": False,
                    "error": f"User {username} does not exist",
                    "username": username,
                }
            raise
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error dropping user {username}: {error_msg}", exc_info=True)
            # Check for MySQL user not exists error
            if "1396" in error_msg:  # MySQL error 1396 = user does not exist
                return {
                    "success": False,
                    "error": f"User {username} does not exist",
                    "username": username,
                }
            return {
                "success": False,
                "error": error_msg,
                "username": username,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    # ============================================================================
    # Permission Management
    # ============================================================================
    
    def grant_privilege(
        self,
        username: str,
        privilege_type: str,
        object_type: str,
        object_name: str,
        database: Optional[str] = None,
        schema: Optional[str] = None,
        column_name: Optional[str] = None,
        with_grant_option: bool = False
    ) -> Dict[str, Any]:
        """
        Grant privilege to a user.
        
        Args:
            username: User to grant privilege to
            privilege_type: Type of privilege (SELECT, INSERT, UPDATE, DELETE, ALL, etc.)
            object_type: Type of object (DATABASE, SCHEMA, TABLE, SEQUENCE, FUNCTION, COLUMN, etc.)
            object_name: Name of the object
            database: Database name (for table/sequence/function)
            schema: Schema name (for table/sequence/function)
            column_name: Column name (for column-level privileges)
            with_grant_option: Allow user to grant this privilege to others
        """
        conn = None
        try:
            target_db = database or "postgres"
            conn = self._get_connection(target_db)
            conn.autocommit = True
            
            # Build GRANT statement using SQL composition
            grant_parts = [SQL("GRANT {}").format(SQL(privilege_type))]
            
            if with_grant_option:
                grant_parts.append(SQL("WITH GRANT OPTION"))
            
            grant_parts.append(SQL("ON"))
            
            # Handle different object types
            if object_type.upper() == "DATABASE":
                grant_parts.append(SQL("DATABASE {}").format(Identifier(object_name)))
            elif object_type.upper() == "SCHEMA":
                grant_parts.append(SQL("SCHEMA {}").format(Identifier(object_name)))
            elif object_type.upper() == "COLUMN":
                # Column-level privilege
                if not schema or not object_name:
                    raise ValueError("Schema and table name required for column privileges")
                if not column_name:
                    raise ValueError("Column name required for column-level privileges")
                grant_parts.append(SQL("({}) ON TABLE {}.{}").format(
                    Identifier(column_name),
                    Identifier(schema),
                    Identifier(object_name)
                ))
            elif object_type.upper() in ("TABLE", "SEQUENCE", "FUNCTION"):
                if schema:
                    grant_parts.append(SQL("{} {}.{}").format(
                        SQL(object_type.upper()),
                        Identifier(schema),
                        Identifier(object_name)
                    ))
                else:
                    grant_parts.append(SQL("{} {}").format(
                        SQL(object_type.upper()),
                        Identifier(object_name)
                    ))
            else:
                raise ValueError(f"Unsupported object type: {object_type}")
            
            grant_parts.append(SQL("TO {}").format(Identifier(username)))
            
            sql = SQL(" ").join(grant_parts)
            
            log_msg = f"Granting privilege {privilege_type} on {object_type} {object_name}"
            if column_name:
                log_msg += f" (column: {column_name})"
            log_msg += f" to {username}"
            logger.info(log_msg)
            
            # Log to audit trail
            self._log_permission_change(
                action="GRANT",
                username=username,
                privilege_type=privilege_type,
                object_type=object_type,
                object_name=object_name,
                database=target_db,
                schema=schema,
                column_name=column_name,
                with_grant_option=with_grant_option
            )
            
            with conn.cursor() as cur:
                cur.execute(sql)
            
            return {
                "success": True,
                "username": username,
                "privilege_type": privilege_type,
                "object_type": object_type,
                "object_name": object_name,
                "column_name": column_name,
                "message": f"Privilege {privilege_type} granted successfully"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to grant. Requires object owner or superuser.",
                "username": username,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error granting privilege: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "username": username,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def revoke_privilege(
        self,
        username: str,
        privilege_type: str,
        object_type: str,
        object_name: str,
        database: Optional[str] = None,
        schema: Optional[str] = None,
        column_name: Optional[str] = None,
        cascade: bool = False
    ) -> Dict[str, Any]:
        """
        Revoke privilege from a user.
        """
        conn = None
        try:
            target_db = database or "postgres"
            conn = self._get_connection(target_db)
            conn.autocommit = True
            
            # Build REVOKE statement using SQL composition
            revoke_parts = [SQL("REVOKE {}").format(SQL(privilege_type))]
            
            revoke_parts.append(SQL("ON"))
            
            # Handle different object types
            if object_type.upper() == "DATABASE":
                revoke_parts.append(SQL("DATABASE {}").format(Identifier(object_name)))
            elif object_type.upper() == "SCHEMA":
                revoke_parts.append(SQL("SCHEMA {}").format(Identifier(object_name)))
            elif object_type.upper() == "COLUMN":
                # Column-level privilege
                if not schema or not object_name:
                    raise ValueError("Schema and table name required for column privileges")
                if not column_name:
                    raise ValueError("Column name required for column-level privileges")
                revoke_parts.append(SQL("({}) ON TABLE {}.{}").format(
                    Identifier(column_name),
                    Identifier(schema),
                    Identifier(object_name)
                ))
            elif object_type.upper() in ("TABLE", "SEQUENCE", "FUNCTION"):
                if schema:
                    revoke_parts.append(SQL("{} {}.{}").format(
                        SQL(object_type.upper()),
                        Identifier(schema),
                        Identifier(object_name)
                    ))
                else:
                    revoke_parts.append(SQL("{} {}").format(
                        SQL(object_type.upper()),
                        Identifier(object_name)
                    ))
            else:
                raise ValueError(f"Unsupported object type: {object_type}")
            
            revoke_parts.append(SQL("FROM {}").format(Identifier(username)))
            
            if cascade:
                revoke_parts.append(SQL("CASCADE"))
            
            sql = SQL(" ").join(revoke_parts)
            
            log_msg = f"Revoking privilege {privilege_type} on {object_type} {object_name}"
            if column_name:
                log_msg += f" (column: {column_name})"
            log_msg += f" from {username}"
            logger.info(log_msg)
            
            # Log to audit trail
            self._log_permission_change(
                action="REVOKE",
                username=username,
                privilege_type=privilege_type,
                object_type=object_type,
                object_name=object_name,
                database=target_db,
                schema=schema,
                column_name=column_name,
                cascade=cascade
            )
            
            with conn.cursor() as cur:
                cur.execute(sql)
            
            return {
                "success": True,
                "username": username,
                "privilege_type": privilege_type,
                "object_type": object_type,
                "object_name": object_name,
                "column_name": column_name,
                "message": f"Privilege {privilege_type} revoked successfully"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to revoke. Requires object owner or superuser.",
                "username": username,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error revoking privilege: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "username": username,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_user_privileges(self, username: str, database: Optional[str] = None) -> Dict[str, Any]:
        """
        Get all privileges for a user.
        """
        conn = None
        try:
            target_db = database or "postgres"
            conn = self._get_connection(target_db)
            
            # Get database privileges
            db_privileges_query = """
                SELECT 
                    d.datname as database,
                    has_database_privilege(%s, d.oid, 'CONNECT') as can_connect,
                    has_database_privilege(%s, d.oid, 'CREATE') as can_create,
                    has_database_privilege(%s, d.oid, 'TEMPORARY') as can_create_temp
                FROM pg_database d
                WHERE d.datistemplate = false
                ORDER BY d.datname
            """
            
            # Get schema privileges
            schema_privileges_query = """
                SELECT 
                    n.nspname as schema,
                    has_schema_privilege(%s, n.oid, 'USAGE') as can_usage,
                    has_schema_privilege(%s, n.oid, 'CREATE') as can_create
                FROM pg_namespace n
                WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                ORDER BY n.nspname
            """
            
            # Get table privileges
            table_privileges_query = """
                SELECT 
                    n.nspname as schema,
                    c.relname as table,
                    has_table_privilege(%s, c.oid, 'SELECT') as can_select,
                    has_table_privilege(%s, c.oid, 'INSERT') as can_insert,
                    has_table_privilege(%s, c.oid, 'UPDATE') as can_update,
                    has_table_privilege(%s, c.oid, 'DELETE') as can_delete,
                    has_table_privilege(%s, c.oid, 'TRUNCATE') as can_truncate,
                    has_table_privilege(%s, c.oid, 'REFERENCES') as can_references,
                    has_table_privilege(%s, c.oid, 'TRIGGER') as can_trigger
                FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE c.relkind = 'r'
                AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                ORDER BY n.nspname, c.relname
                LIMIT 1000
            """
            
            with conn.cursor() as cur:
                cur.execute(db_privileges_query, (username, username, username))
                db_privileges = [dict(row) for row in cur.fetchall()]
                
                cur.execute(schema_privileges_query, (username, username))
                schema_privileges = [dict(row) for row in cur.fetchall()]
                
                cur.execute(table_privileges_query, (username, username, username, username, username, username, username))
                table_privileges = [dict(row) for row in cur.fetchall()]
            
            return {
                "username": username,
                "database": target_db,
                "database_privileges": db_privileges,
                "schema_privileges": schema_privileges,
                "table_privileges": table_privileges
            }
        
        except Exception as e:
            logger.error(f"Error getting user privileges: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    # ============================================================================
    # Role Membership
    # ============================================================================
    
    def _alter_mysql_user(
        self,
        username: str,
        password: Optional[str] = None,
        is_superuser: Optional[bool] = None,
        can_create_db: Optional[bool] = None,
        can_create_role: Optional[bool] = None,
        can_replicate: Optional[bool] = None,
        rename_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        conn = None
        try:
            conn = self._get_connection("mysql")
            ident = self._mysql_quote_ident(username)
            changes: List[str] = []
            with conn.cursor() as cur:
                if password:
                    cur.execute(
                        f"ALTER USER {ident}@'%' IDENTIFIED BY {self._mysql_quote_literal(password)}"
                    )
                    changes.append("password")
                if rename_to:
                    cur.execute(
                        f"RENAME USER {ident}@'%' TO {self._mysql_quote_ident(rename_to)}@'%'"
                    )
                    username = rename_to
                    ident = self._mysql_quote_ident(username)
                    changes.append("renamed")
                grants = []
                if is_superuser:
                    grants.append("ALL PRIVILEGES")
                if can_create_db:
                    grants.append("CREATE")
                if can_create_role:
                    grants.append("CREATE USER")
                if can_replicate:
                    grants.append("REPLICATION SLAVE")
                if grants:
                    cur.execute(f"GRANT {', '.join(grants)} ON *.* TO {ident}@'%'")
                    changes.append("privileges")
                cur.execute("FLUSH PRIVILEGES")
                conn.commit()
            return {
                "success": True,
                "username": username,
                "changes": changes,
                "message": f"User {username} updated",
            }
        except Exception as e:
            logger.error("Error altering MySQL user %s: %s", username, e, exc_info=True)
            return {"success": False, "error": str(e), "username": username}
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def grant_role_membership(self, username: str, role_name: str, with_admin_option: bool = False) -> Dict[str, Any]:
        """
        Grant role membership to a user.
        """
        if self.is_mysql:
            conn = None
            try:
                conn = self._get_connection("mysql")
                admin = " WITH ADMIN OPTION" if with_admin_option else ""
                sql = (
                    f"GRANT {self._mysql_quote_ident(role_name)} TO "
                    f"{self._mysql_quote_ident(username)}@'%'{admin}"
                )
                with conn.cursor() as cur:
                    cur.execute(sql)
                    cur.execute("FLUSH PRIVILEGES")
                    conn.commit()
                return {
                    "success": True,
                    "username": username,
                    "role_name": role_name,
                    "message": f"Role {role_name} granted to {username}",
                }
            except Exception as e:
                return {"success": False, "error": str(e), "username": username}
            finally:
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
        conn = None
        try:
            conn = self._get_connection("postgres")
            conn.autocommit = True
            
            sql_parts = [SQL("GRANT {}").format(Identifier(role_name))]
            
            if with_admin_option:
                sql_parts.append(SQL("WITH ADMIN OPTION"))
            
            sql_parts.append(SQL("TO {}").format(Identifier(username)))
            
            sql = SQL(" ").join(sql_parts)
            
            logger.info(f"Granting role {role_name} to {username}")
            
            # Log to audit trail
            self._log_permission_change(
                action="GRANT_ROLE",
                username=username,
                role_name=role_name,
                with_grant_option=with_admin_option
            )
            
            with conn.cursor() as cur:
                cur.execute(sql)
            
            return {
                "success": True,
                "username": username,
                "role_name": role_name,
                "message": f"Role {role_name} granted to {username} successfully"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to grant role. Requires superuser or role admin.",
                "username": username,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error granting role membership: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "username": username,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def list_plugins(self) -> List[Dict[str, Any]]:
        if not self.is_mysql:
            raise ValueError("Plugin listing is only available for MySQL, MariaDB, and Percona")
        conn = None
        try:
            conn = self._get_connection("mysql")
            with conn.cursor() as cur:
                cur.execute("SHOW PLUGINS")
                rows = cur.fetchall()
            plugins = []
            for row in rows:
                plugins.append({
                    "name": row.get("Name"),
                    "status": row.get("Status"),
                    "type": row.get("Type"),
                    "library": row.get("Library"),
                    "license": row.get("License"),
                })
            return plugins
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def install_plugin(self, name: str, library: Optional[str] = None) -> Dict[str, Any]:
        if not self.is_mysql:
            return {"success": False, "error": "Plugins are only supported on MySQL-family engines"}
        if not name or not re_safe_plugin_name(name):
            return {"success": False, "error": "Invalid plugin name"}
        lib = library or f"{name}.so"
        if not re_safe_plugin_name(lib.replace(".so", "")) and not lib.endswith(".so"):
            return {"success": False, "error": "Invalid plugin library"}
        conn = None
        try:
            conn = self._get_connection("mysql")
            with conn.cursor() as cur:
                cur.execute(
                    f"INSTALL PLUGIN {self._mysql_quote_ident(name)} SONAME {self._mysql_quote_literal(lib)}"
                )
                conn.commit()
            return {"success": True, "name": name, "library": lib}
        except Exception as e:
            return {"success": False, "error": str(e)}
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def uninstall_plugin(self, name: str) -> Dict[str, Any]:
        if not self.is_mysql:
            return {"success": False, "error": "Plugins are only supported on MySQL-family engines"}
        if not name or not re_safe_plugin_name(name):
            return {"success": False, "error": "Invalid plugin name"}
        conn = None
        try:
            conn = self._get_connection("mysql")
            with conn.cursor() as cur:
                cur.execute(f"UNINSTALL PLUGIN {self._mysql_quote_ident(name)}")
                conn.commit()
            return {"success": True, "name": name}
        except Exception as e:
            return {"success": False, "error": str(e)}
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def revoke_role_membership(self, username: str, role_name: str) -> Dict[str, Any]:
        """
        Revoke role membership from a user.
        """
        if self.is_mysql:
            conn = None
            try:
                conn = self._get_connection("mysql")
                sql = (
                    f"REVOKE {self._mysql_quote_ident(role_name)} FROM "
                    f"{self._mysql_quote_ident(username)}@'%'"
                )
                with conn.cursor() as cur:
                    cur.execute(sql)
                    cur.execute("FLUSH PRIVILEGES")
                    conn.commit()
                return {
                    "success": True,
                    "username": username,
                    "role_name": role_name,
                    "message": f"Role {role_name} revoked from {username}",
                }
            except Exception as e:
                return {"success": False, "error": str(e), "username": username}
            finally:
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
        conn = None
        try:
            conn = self._get_connection("postgres")
            conn.autocommit = True
            
            sql = SQL("REVOKE {} FROM {}").format(
                Identifier(role_name),
                Identifier(username)
            )
            
            logger.info(f"Revoking role {role_name} from {username}")
            
            # Log to audit trail
            self._log_permission_change(
                action="REVOKE_ROLE",
                username=username,
                role_name=role_name
            )
            
            with conn.cursor() as cur:
                cur.execute(sql)
            
            return {
                "success": True,
                "username": username,
                "role_name": role_name,
                "message": f"Role {role_name} revoked from {username} successfully"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to revoke role. Requires superuser or role admin.",
                "username": username,
            }
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Error revoking role membership: {error_msg}", exc_info=True)
            return {
                "success": False,
                "error": error_msg,
                "username": username,
            }
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def list_roles(self) -> List[Dict[str, Any]]:
        """
        List all roles (users and groups) in the database.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            query = """
                SELECT 
                    r.rolname as role_name,
                    r.rolsuper as is_superuser,
                    r.rolinherit as can_inherit,
                    r.rolcreaterole as can_create_role,
                    r.rolcreatedb as can_create_db,
                    r.rolcanlogin as can_login,
                    r.rolreplication as can_replicate,
                    r.rolbypassrls as bypass_rls,
                    r.rolconnlimit as connection_limit,
                    CASE WHEN r.rolvaliduntil = 'infinity' THEN NULL ELSE r.rolvaliduntil::text END as password_expires_at,
                    CASE 
                        WHEN r.rolcanlogin THEN 'user'
                        ELSE 'role'
                    END as role_type,
                    (
                        SELECT COUNT(*)
                        FROM pg_auth_members am
                        WHERE am.roleid = r.oid
                    ) as member_count
                FROM pg_roles r
                WHERE r.rolname NOT IN ('pg_signal_backend', 'pg_read_all_settings', 'pg_read_all_stats', 
                                        'pg_stat_scan_tables', 'pg_monitor', 'pg_read_server_files', 
                                        'pg_write_server_files', 'pg_execute_server_program')
                ORDER BY r.rolname
            """
            
            with conn.cursor() as cur:
                cur.execute(query)
                roles = [dict(row) for row in cur.fetchall()]
            
            # Convert datetime objects
            for role in roles:
                if role.get('password_expires_at') and isinstance(role['password_expires_at'], datetime):
                    role['password_expires_at'] = role['password_expires_at'].isoformat()
            
            return roles
        
        except Exception as e:
            logger.error(f"Error listing roles: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def get_role_members(self, role_name: str) -> List[Dict[str, Any]]:
        """
        Get all members of a role.
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            query = """
                SELECT 
                    r.rolname as member_name,
                    r.rolsuper as is_superuser,
                    r.rolcanlogin as can_login,
                    am.admin_option as has_admin_option
                FROM pg_roles r
                JOIN pg_auth_members am ON r.oid = am.member
                JOIN pg_roles rm ON am.roleid = rm.oid
                WHERE rm.rolname = %s
                ORDER BY r.rolname
            """
            
            with conn.cursor() as cur:
                cur.execute(query, (role_name,))
                members = [dict(row) for row in cur.fetchall()]
            
            return members
        
        except Exception as e:
            logger.error(f"Error getting role members: {e}", exc_info=True)
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def _log_permission_change(
        self,
        action: str,
        username: str,
        privilege_type: Optional[str] = None,
        object_type: Optional[str] = None,
        object_name: Optional[str] = None,
        database: Optional[str] = None,
        schema: Optional[str] = None,
        column_name: Optional[str] = None,
        role_name: Optional[str] = None,
        with_grant_option: bool = False,
        cascade: bool = False
    ) -> None:
        """
        Log permission changes to audit trail.
        This logs to application logs. For production, consider storing in database table.
        """
        try:
            cluster_id = getattr(self.cluster, 'id', 'unknown')
            timestamp = datetime.now().isoformat()
            
            # Build audit log message
            log_data = {
                "timestamp": timestamp,
                "cluster_id": cluster_id,
                "action": action,
                "username": username,
            }
            
            if role_name:
                log_data["role_name"] = role_name
            else:
                log_data.update({
                    "privilege_type": privilege_type,
                    "object_type": object_type,
                    "object_name": object_name,
                    "database": database,
                    "schema": schema,
                    "column_name": column_name,
                    "with_grant_option": with_grant_option,
                    "cascade": cascade,
                })
            
            # Log as structured JSON for easy parsing
            logger.info(f"PERMISSION_AUDIT: {json.dumps(log_data)}")
            
            # TODO: Store in database audit table for production use
            # Example:
            # audit_table.insert().values(
            #     cluster_id=cluster_id,
            #     action=action,
            #     username=username,
            #     ...
            # )
            
        except Exception as e:
            # Don't fail the operation if audit logging fails
            logger.warning(f"Failed to log permission change to audit trail: {e}")

