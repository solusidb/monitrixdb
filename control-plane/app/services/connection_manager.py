"""
Connection Management Service for PostgreSQL
Supports multiple PostgreSQL versions (12, 13, 14, 15, 16+)
"""
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime, timedelta
from decimal import Decimal
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.errors import OperationalError, InsufficientPrivilege, ProgrammingError
import logging
import re
import os

logger = logging.getLogger(__name__)


def as_libpq_postgres_uri(conn_string: str) -> str:
    """Normalize SQLAlchemy-style URLs to a libpq/psycopg URI.

    ``postgresql+psycopg://…`` is valid for SQLAlchemy but libpq treats an
    unrecognized scheme as a key=value conninfo string, which yields errors like
    ``missing "=" after "postgresql+psycopg://…"``.
    """
    if not conn_string:
        return conn_string
    s = conn_string.strip()
    if "://" not in s:
        return s
    scheme, rest = s.split("://", 1)
    scheme_l = scheme.lower()
    if scheme_l.startswith("postgresql+") or scheme_l.startswith("postgres+"):
        return f"postgresql://{rest}"
    if scheme_l == "postgres":
        return f"postgresql://{rest}"
    return s


_LABEL_PASSWORD_KEYS = (
    "db_password",
    "postgres_password",
    "mysql_password",
    "mysql_root_password",
    "mysql_monitoring_password",
    "mysql_management_password",
    "mysql_advisor_password",
    "mysql_exporter_password",
    "mysql_backup_password",
    "clickhouse_password",
    "mongodb_password",
    "redis_password",
    "mssql_password",
    "mssql_sa_password",
)


def allow_label_db_passwords() -> bool:
    """Legacy lab escape: read DB passwords from cluster.labels / job payloads.

    Default false — credentials must come from Vault (db_secret_path or
    clusters/{id}/mysql/passwords). Set ALLOW_LABEL_DB_PASSWORDS=true only for
    unmigrated local labs.
    """
    return (os.getenv("ALLOW_LABEL_DB_PASSWORDS") or "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def password_from_labels(labels: Any, *keys: str) -> Optional[Any]:
    if not allow_label_db_passwords() or not isinstance(labels, dict):
        return None
    for key in keys:
        val = labels.get(key)
        if val is not None and val != "":
            return val
    return None


def load_cluster_db_secret(cluster: Any, labels: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Load DB credentials from Vault (canonical + engine-specific provision paths)."""
    labels = labels if isinstance(labels, dict) else (
        cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    )
    cluster_id = getattr(cluster, "id", None)
    if not cluster_id and not labels.get("db_secret_path"):
        return None
    try:
        from .cloud_import import cluster_db_secret_path, load_secret

        engine = str(getattr(cluster, "engine", "") or "").lower()
        paths: list = []
        custom = labels.get("db_secret_path")
        if isinstance(custom, str) and custom.strip():
            paths.append(custom.strip().strip("/"))
        if cluster_id:
            paths.append(cluster_db_secret_path(str(cluster_id)))
            if "postgres" in engine or engine in ("timescaledb", "pgedge", "pgsql"):
                paths.append(f"clusters/{cluster_id}/postgresql/passwords")
            if any(x in engine for x in ("mysql", "mariadb", "percona", "galera")):
                paths.append(f"clusters/{cluster_id}/mysql/passwords")

        for path in paths:
            secret = load_secret(path)
            if not isinstance(secret, dict) or not secret:
                continue
            # Normalize engine-specific keys → password / username
            password = (
                secret.get("password")
                or secret.get("db_password")
                or secret.get("postgres_password")
                or secret.get("postgres_root_password")
                or secret.get("mysql_root_password")
                or secret.get("mysql_password")
                or secret.get("mysql_management_password")
                or secret.get("mysql_monitoring_password")
            )
            if not password:
                continue
            username = (
                secret.get("username")
                or secret.get("db_user")
                or secret.get("postgres_user")
                or secret.get("mysql_user")
                or secret.get("mysql_management_user")
                or secret.get("mysql_monitoring_user")
            )
            out = dict(secret)
            out["password"] = password
            if username:
                out.setdefault("username", username)
            return out
    except Exception as exc:
        logger.debug("Vault DB secret lookup failed for cluster %s: %s", cluster_id, exc)
    return None


def resolve_db_password(
    cluster: Any,
    payload: Optional[Dict[str, Any]] = None,
    *extra_label_keys: str,
) -> Optional[str]:
    """Resolve DB password: Vault first, then optional payload, then labels (if allowed)."""
    secret = load_cluster_db_secret(cluster)
    if secret and secret.get("password"):
        return str(secret["password"])
    if isinstance(payload, dict):
        for key in ("db_password", "password", "postgres_password", "mysql_password", "mysql_root_password"):
            val = payload.get(key)
            if val:
                return str(val)
        node_config = payload.get("node_config") if isinstance(payload.get("node_config"), dict) else {}
        for key in ("db_password", "password"):
            val = node_config.get(key)
            if val:
                return str(val)
    labels = getattr(cluster, "labels", None)
    keys = extra_label_keys or (
        "db_password",
        "postgres_password",
        "mysql_password",
        "mysql_root_password",
    )
    return password_from_labels(labels, *keys)


def strip_password_labels(labels: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of labels without password-bearing keys."""
    out = dict(labels or {})
    for key in list(out.keys()):
        if key in _LABEL_PASSWORD_KEYS or str(key).endswith("_password"):
            out.pop(key, None)
    return out


def open_postgres(conn_string: str, dbname: Optional[str] = None, connect_timeout: int = 10, autocommit: bool = False):
    """Open PostgreSQL from a stored URL. Cloud hosts use TLS and decoded credentials."""
    from urllib.parse import unquote, urlparse
    from .cloud_sql import postgres_tls

    parsed = urlparse(as_libpq_postgres_uri(conn_string))
    host = parsed.hostname
    if not host:
        raise ValueError("No host specified in connection string")
    return connect(
        host=host,
        port=parsed.port or 5432,
        user=unquote(parsed.username or "") or "postgres",
        password=unquote(parsed.password or ""),
        dbname=dbname or unquote((parsed.path or "").lstrip("/")) or "postgres",
        connect_timeout=connect_timeout,
        row_factory=dict_row,
        autocommit=autocommit,
        **postgres_tls(host),
    )


def _extract_major_version(version: Optional[str]) -> int:
    """Extract major version number from version string."""
    if not version:
        return 14
    try:
        # Handle formats like "16.2", "16", "postgresql-16", etc.
        cleaned = "".join(ch for ch in str(version) if ch.isdigit() or ch == ".")
        if not cleaned:
            return 14
        major = int(cleaned.split(".")[0])
        return major if major >= 12 else 14
    except (ValueError, AttributeError):
        return 14


def _get_connection_query(pg_major: int) -> str:
    """
    Get version-appropriate query for active connections.
    PostgreSQL 12+ uses pg_stat_activity with consistent columns.
    """
    # Base query works for PostgreSQL 12+
    # For older versions, we'd need different queries, but we support 12+
    return """
        SELECT 
            pid,
            usename as username,
            datname as database,
            application_name,
            client_addr::text as client_addr,
            client_port,
            state,
            state_change,
            query_start,
            xact_start,
            backend_start,
            wait_event_type,
            wait_event,
            CASE 
                WHEN state = 'active' THEN query
                WHEN state = 'idle in transaction' THEN query
                ELSE NULL
            END as query,
            CASE 
                WHEN state = 'active' THEN 
                    EXTRACT(EPOCH FROM (NOW() - query_start))
                ELSE NULL
            END as query_duration_seconds,
            CASE 
                WHEN state = 'idle in transaction' THEN 
                    EXTRACT(EPOCH FROM (NOW() - xact_start))
                ELSE NULL
            END as transaction_duration_seconds,
            backend_type,
            CASE 
                WHEN backend_type = 'client backend' THEN true
                ELSE false
            END as is_user_connection
        FROM pg_stat_activity
        WHERE pid != pg_backend_pid()
        ORDER BY backend_start
    """


def _get_connection_stats_query(pg_major: int) -> str:
    """Get version-appropriate query for connection statistics."""
    return """
        SELECT 
            datname as database,
            COUNT(*) as total_connections,
            COUNT(*) FILTER (WHERE state = 'active') as active_connections,
            COUNT(*) FILTER (WHERE state = 'idle') as idle_connections,
            COUNT(*) FILTER (WHERE state = 'idle in transaction') as idle_in_transaction,
            COUNT(*) FILTER (WHERE state = 'idle in transaction (aborted)') as idle_in_transaction_aborted,
            COUNT(*) FILTER (WHERE backend_type = 'client backend') as user_connections,
            COUNT(*) FILTER (WHERE backend_type != 'client backend') as system_connections,
            MAX(EXTRACT(EPOCH FROM (NOW() - query_start))) FILTER (WHERE state = 'active') as max_query_duration,
            MAX(EXTRACT(EPOCH FROM (NOW() - xact_start))) FILTER (WHERE state = 'idle in transaction') as max_transaction_duration
        FROM pg_stat_activity
        WHERE pid != pg_backend_pid()
        GROUP BY datname
        ORDER BY total_connections DESC
    """


def _get_max_connections_query() -> str:
    """Get max_connections setting."""
    return "SHOW max_connections"


def _is_safe_to_kill(conn_info: Dict[str, Any], pg_major: int) -> Tuple[bool, str]:
    """
    Determine if a connection is safe to kill.
    Returns (is_safe, reason_if_not_safe)
    """
    pid = conn_info.get("pid")
    backend_type = conn_info.get("backend_type", "")
    state = conn_info.get("state", "")
    username = conn_info.get("username", "")
    application_name = conn_info.get("application_name", "")
    
    # Never kill system processes
    if backend_type != "client backend":
        return False, f"Cannot kill system process (backend_type: {backend_type})"
    
    # Never kill replication connections
    if username in ("replicator", "replication", "postgres") and "replication" in application_name.lower():
        return False, "Cannot kill replication connection"
    
    # Never kill connections from system users in certain states
    if username in ("postgres", "patroni") and state in ("active", "idle in transaction"):
        # Allow if explicitly requested, but warn
        if application_name and "patroni" in application_name.lower():
            return False, "Cannot kill Patroni management connection"
    
    # Generally safe to kill user connections
    return True, ""


def is_ip_address(value: str) -> bool:
    """Check if a string is a valid IP address"""
    if not value:
        return False
    # IPv4 pattern
    ipv4_pattern = r'^(\d{1,3}\.){3}\d{1,3}$'
    if re.match(ipv4_pattern, value):
        parts = value.split('.')
        return all(0 <= int(part) <= 255 for part in parts)
    return False


def get_cluster_connection_string(
    cluster: Any,
    node: Optional[Any] = None,
    database: str = "postgres",
    db_session: Optional[Any] = None,
    use_monitoring_user: bool = False,
    use_advisor_user: bool = False,
    use_management_user: bool = False
) -> Optional[str]:
    """
    Get database connection string for a cluster.
    
    IMPORTANT: If db_session is provided, this function will refresh the cluster object
    to ensure we have the latest labels from the database.
    """
    """
    Build connection string for cluster.
    Returns None if connection cannot be established.
    """
    try:
        labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
        if labels.get("cluster_type") == "cloud_managed":
            from .cloud_import import connection_url, load_secret
            path = labels.get("db_secret_path") or f"clusters/{getattr(cluster, 'id', '')}/database"
            secret = load_secret(path)
            if not secret or not secret.get("password"):
                return None
            return connection_url(secret, database=database)

        # Self-managed / imported: prefer Vault password when migrated off labels
        vault_db_secret = load_cluster_db_secret(cluster, labels)

        # Try to get connection from endpoints
        endpoints = cluster.endpoints
        if isinstance(endpoints, str):
            import json
            try:
                endpoints = json.loads(endpoints)
            except (json.JSONDecodeError, TypeError):
                endpoints = {}
        
        # Prefer read_write endpoint, fallback to primary
        host = None
        # Determine default port based on engine
        engine_lower = (cluster.engine or "").lower()
        if engine_lower in ("mysql", "mariadb", "percona"):
            port = 3306
        elif engine_lower == "clickhouse":
            port = 8123  # HTTP interface; native is 9000
        else:
            port = 5432
        
        # ALWAYS prefer node IP over endpoint to avoid hostname issues
        if node and getattr(node, "ip", None) and is_ip_address(node.ip):
            host = node.ip
            logger.info(f"Using node IP {host} as primary host (node.role={getattr(node, 'role', 'unknown')})")
            # Per-node port for MySQL (e.g. Galera nodes may have mysql_port in labels)
            if engine_lower in ("mysql", "mariadb", "percona") and isinstance(getattr(node, "labels", None), dict):
                node_port = node.labels.get("mysql_port") or node.labels.get("port") or node.labels.get("server_port")
                if node_port is not None:
                    try:
                        port = int(node_port)
                        logger.debug(f"Using MySQL port {port} from node labels for {host}")
                    except (ValueError, TypeError):
                        pass
            # Else get port from endpoint if available
            if isinstance(endpoints, dict) and engine_lower not in ("mysql", "mariadb", "percona"):
                for key in ("read_write", "primary", "write", "rw", "endpoint"):
                    endpoint = endpoints.get(key)
                    if endpoint:
                        if isinstance(endpoint, str):
                            if ":" in endpoint:
                                _, port_str = endpoint.rsplit(":", 1)
                                try:
                                    port = int(port_str)
                                except ValueError:
                                    pass
                        break
            else:
                _nl = getattr(node, "labels", None) or {}
                _has_node_port = (
                    engine_lower in ("mysql", "mariadb", "percona")
                    and isinstance(_nl, dict)
                    and (_nl.get("mysql_port") or _nl.get("port") or _nl.get("server_port"))
                )
                if isinstance(endpoints, dict) and not _has_node_port:
                    for key in ("read_write", "primary", "write", "rw", "endpoint"):
                        endpoint = endpoints.get(key)
                        if endpoint and isinstance(endpoint, str) and ":" in endpoint:
                            _, port_str = endpoint.rsplit(":", 1)
                            try:
                                port = int(port_str)
                            except ValueError:
                                pass
                            break
        elif isinstance(endpoints, dict):
            # Fallback to endpoint if node IP is not available
            for key in ("read_write", "primary", "write", "rw", "endpoint"):
                endpoint = endpoints.get(key)
                if endpoint:
                    if isinstance(endpoint, str):
                        if ":" in endpoint:
                            host, port_str = endpoint.rsplit(":", 1)
                            try:
                                port = int(port_str)
                            except ValueError:
                                pass
                        else:
                            host = endpoint
                    break
            
            # If host from endpoint looks like internal GCP hostname, try to get IP from node
            if host and ('.internal' in host.lower() or '.c.' in host.lower()):
                logger.debug(f"Detected internal hostname in endpoint: {host}, trying to use node IP")
                if node and getattr(node, "ip", None):
                    host = node.ip
                    logger.debug(f"Using node IP {host} instead of endpoint hostname")
        
        # Fallback to node IP if no endpoint
        if not host and node:
            # ALWAYS prefer IP address over hostname to avoid DNS resolution issues
            host = getattr(node, "ip", None)
            if not host:
                hostname = getattr(node, "hostname", None)
                # If hostname looks like an internal GCP hostname, try to extract IP from endpoint
                if hostname and ('.internal' in hostname.lower() or '.c.' in hostname.lower()):
                    logger.debug(f"Detected internal hostname {hostname}, trying to use cluster endpoint or node IP")
                    # Try to get from cluster endpoints first
                    if hasattr(cluster, 'endpoints') and isinstance(cluster.endpoints, dict):
                        read_write = cluster.endpoints.get('read_write', '')
                        if read_write:
                            # Extract IP from endpoint (format: IP:PORT)
                            endpoint_parts = read_write.split(':')
                            if endpoint_parts:
                                host = endpoint_parts[0]
                                logger.debug(f"Using IP from cluster endpoint: {host}")
                # Only use hostname if it's not an internal GCP hostname
                if not host and hostname and not ('.internal' in hostname.lower() or '.c.' in hostname.lower()):
                    host = hostname
                elif not host:
                    # Last resort: use hostname even if internal (will likely fail, but better than None)
                    host = hostname
                    logger.warning(f"Using internal hostname {hostname} as last resort - connection may fail")
        
        if not host:
            logger.warning(f"No host found for cluster {getattr(cluster, 'id', 'unknown')}")
            return None
        
        # Get credentials from cluster labels or node
        # Determine default username based on engine
        if engine_lower in ("mysql", "mariadb", "percona"):
            username = "root"
        elif engine_lower == "clickhouse":
            username = "default"
        else:
            username = "postgres"
        password = None
        
        # CRITICAL: Refresh cluster object if db_session is provided to ensure we have latest labels
        if db_session:
            try:
                db_session.refresh(cluster)
                logger.info(f"✅ Refreshed cluster {getattr(cluster, 'id', 'unknown')} object to get latest labels")
            except Exception as refresh_error:
                logger.warning(f"Could not refresh cluster object: {refresh_error}")
        
        # CRITICAL: Also read labels directly from database using SQL to ensure we get the latest data
        # This is a fallback in case ORM object is stale or has JSON deserialization issues
        labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        if db_session:
            try:
                from sqlalchemy import text
                import json as json_lib
                result = db_session.execute(
                    text("SELECT labels FROM clusters WHERE id = :id"),
                    {"id": getattr(cluster, 'id', None)}
                ).fetchone()
                
                if result and result[0]:
                    labels_from_sql = {}
                    if isinstance(result[0], str):
                        try:
                            labels_from_sql = json_lib.loads(result[0])
                        except (json_lib.JSONDecodeError, TypeError):
                            labels_from_sql = {}
                    elif isinstance(result[0], dict):
                        labels_from_sql = result[0]
                    
                    # Use SQL result if it has more keys or if ORM labels is empty
                    if labels_from_sql and (len(labels_from_sql) > len(labels) or not labels):
                        logger.info(f"✅ Using labels from direct SQL query (keys: {len(labels_from_sql)})")
                        labels = labels_from_sql
                    elif labels:
                        logger.info(f"✅ Using labels from ORM object (keys: {len(labels)})")
                    else:
                        logger.warning(f"⚠️  Both ORM and SQL labels are empty")
            except Exception as sql_error:
                logger.warning(f"Could not read labels from direct SQL: {sql_error}, using ORM labels")
        
        # Debug: Log what we found in labels (use INFO level so it appears in logs)
        if use_monitoring_user or use_advisor_user or use_management_user:
            logger.info(f"🔍 DEBUG get_cluster_connection_string: cluster_id={getattr(cluster, 'id', 'unknown')}")
            logger.info(f"   Labels type: {type(labels)}, Is dict: {isinstance(labels, dict)}")
            logger.info(f"   Labels keys: {list(labels.keys())[:20] if isinstance(labels, dict) else []}")
            logger.info(f"   use_monitoring_user={use_monitoring_user}, use_advisor_user={use_advisor_user}, use_management_user={use_management_user}")
            if isinstance(labels, dict):
                password_key_to_check = f"mysql_{('monitoring' if use_monitoring_user else 'advisor' if use_advisor_user else 'management')}_password"
                logger.info(f"   Checking for: {password_key_to_check}")
                logger.info(f"   {password_key_to_check} in labels: {password_key_to_check in labels}")
                if password_key_to_check in labels:
                    pw_val = labels[password_key_to_check]
                    logger.info(f"   {password_key_to_check} value type: {type(pw_val)}")
                    logger.info(f"   {password_key_to_check} value length: {len(str(pw_val)) if pw_val else 0}")
                    logger.info(f"   {password_key_to_check} is None: {pw_val is None}")
                    logger.info(f"   {password_key_to_check} == '': {pw_val == ''}")
                    logger.info(f"   {password_key_to_check} bool: {bool(pw_val)}")
        
        # For MySQL, check which user to use (monitoring, advisor, or management)
        # Priority: management > advisor > monitoring > root
        user_type = None
        if use_management_user:
            user_type = "management"
        elif use_advisor_user:
            user_type = "advisor"
        elif use_monitoring_user:
            user_type = "monitoring"
        
        if engine_lower in ("mysql", "mariadb", "percona") and user_type:
            # Try to get passwords from Vault first, then fallback to labels/job
            user_password = None
            exporter_password = None
            
            # Determine which password to retrieve based on user_type
            password_key = f"mysql_{user_type}_password"
            
            # Try Vault first
            try:
                from ..services.vault_client import get_vault_client
                vault = get_vault_client()
                if vault:
                    vault_path = f"clusters/{getattr(cluster, 'id', 'unknown')}/mysql/passwords"
                    logger.debug(f"🔍 Trying to get {password_key} from Vault at {vault_path}")
                    vault_secrets = vault.get_secret(vault_path)
                    if vault_secrets:
                        user_password = vault_secrets.get(password_key)
                        exporter_password = vault_secrets.get("mysql_exporter_password")
                        if user_password:
                            logger.info(f"✅ Found {password_key} in Vault (length: {len(str(user_password))})")
                        else:
                            logger.info(f"⚠️  {password_key} not found in Vault secrets. Available keys: {list(vault_secrets.keys())[:10]}")
                    else:
                        logger.info(f"⚠️  No secrets found in Vault at {vault_path}, will fallback to labels")
                else:
                    logger.info(f"⚠️  Vault client not available, will fallback to labels")
            except Exception as vault_error:
                logger.warning(f"⚠️  Could not get passwords from Vault: {vault_error}, will fallback to labels")
            
            # Fallback to labels only when ALLOW_LABEL_DB_PASSWORDS=true (lab legacy)
            if not user_password:
                user_password = password_from_labels(labels, password_key)
                if user_password:
                    logger.info("Using %s from cluster labels (ALLOW_LABEL_DB_PASSWORDS=true)", password_key)
                elif isinstance(labels, dict) and labels.get(password_key):
                    logger.warning(
                        "%s present in labels but ignored (set ALLOW_LABEL_DB_PASSWORDS=true for lab, or migrate to Vault)",
                        password_key,
                    )

            if not exporter_password:
                exporter_password = password_from_labels(
                    labels,
                    "mysql_exporter_password",
                    "mysql_password",
                    "mysql_root_password",
                    "db_password",
                )
                logger.debug(f"Exporter password from labels: {'found' if exporter_password else 'not found'}")

            # Provision-job plaintext fallback only when label passwords are allowed
            if not user_password and db_session and allow_label_db_passwords():
                try:
                    from ..models import Job
                    provision_job = (
                        db_session.query(Job)
                        .filter(
                            Job.cluster_id == getattr(cluster, 'id', None),
                            Job.type == "provision_cluster"
                        )
                        .order_by(Job.started_at.desc().nullslast())
                        .first()
                    )
                    
                    if provision_job and isinstance(provision_job.payload, dict):
                        # Try to get from ansible_vars first (where it's stored during provisioning)
                        ansible_vars = provision_job.payload.get("ansible_vars", {})
                        if isinstance(ansible_vars, dict):
                            user_password = ansible_vars.get(password_key)
                            if user_password:
                                logger.info(f"✅ Found {password_key} in provision job ansible_vars")
                            else:
                                logger.debug(f"⚠️  {password_key} not found in ansible_vars. Available keys: {list(ansible_vars.keys())[:20]}")
                        
                        # Fallback to node_config if not in ansible_vars
                        if not user_password:
                            node_config = provision_job.payload.get("node_config", {})
                            if isinstance(node_config, dict):
                                user_password = node_config.get(password_key)
                                if user_password:
                                    logger.info(f"✅ Found {password_key} in provision job node_config")
                                else:
                                    logger.debug(f"⚠️  {password_key} not found in node_config. Available keys: {list(node_config.keys())[:20]}")
                        
                        # Also check direct payload keys as last resort
                        if not user_password:
                            payload = provision_job.payload
                            user_password = payload.get(password_key)
                            if user_password:
                                logger.info(f"✅ Found {password_key} in provision job payload")
                except Exception as e:
                    logger.debug(f"Could not get {user_type} password from job: {e}")
            
            # If exporter password not in labels/Vault, try to get from latest provision job
            if not exporter_password and db_session:
                try:
                    from ..models import Job
                    provision_job = (
                        db_session.query(Job)
                        .filter(
                            Job.cluster_id == getattr(cluster, 'id', None),
                            Job.type == "provision_cluster"
                        )
                        .order_by(Job.started_at.desc().nullslast())
                        .first()
                    )
                    
                    if provision_job and isinstance(provision_job.payload, dict):
                        # Try to get from ansible_vars first
                        ansible_vars = provision_job.payload.get("ansible_vars", {})
                        if isinstance(ansible_vars, dict):
                            exporter_password = ansible_vars.get("mysql_exporter_password")
                        
                        # Fallback to node_config if not in ansible_vars
                        if not exporter_password:
                            node_config = provision_job.payload.get("node_config", {})
                            exporter_password = (
                                node_config.get("exporter_password") or
                                node_config.get("mysql_exporter_password") or
                                node_config.get("db_password") or
                                node_config.get("mysql_root_password") or
                                node_config.get("mysql_password")
                            )
                except Exception as e:
                    logger.debug(f"Could not get exporter password from job: {e}")
            
            logger.info(f"🔍 FINAL CHECK: user_password before if statement: {repr(user_password)[:50] if user_password else None} (type: {type(user_password)}, bool: {bool(user_password) if user_password is not None else 'N/A'})")
            
            if user_password:
                username = user_type
                password = user_password
                # Get backend IP from env or use node IP
                from app.config import BACKEND_SERVER_IP
                backend_ip = BACKEND_SERVER_IP or ""
                # Note: The host should already be set to node.ip, which should match the grant
                logger.info(
                    "Using %s user for MySQL connection (host: %s, user: %s)",
                    user_type,
                    host,
                    username,
                )
            else:
                # Skip exporter user fallback for remote connections
                # Exporter user is typically only allowed from localhost, so it will fail for remote connections
                # Instead, fallback directly to root or management user
                logger.error(f"❌❌❌❌❌ FAILED: user_password is None/empty/False, entering else block")
                logger.error(f"   user_password value: {repr(user_password)}")
                logger.error(f"   user_password type: {type(user_password)}")
                logger.error(f"   This means password was NOT found or is invalid")
                logger.warning(f"⚠️  {user_type.capitalize()} user password not found in Vault/labels/job")
                logger.warning(f"   Skipping exporter user fallback (exporter is typically localhost-only)")
                logger.warning(f"   Falling back to root/management user instead")
                logger.warning(f"   Please ensure {password_key} is stored in Vault (clusters/{getattr(cluster, 'id', 'unknown')}/mysql/passwords) or cluster labels")
                
                # Try management user as fallback if we were trying to use monitoring/advisor
                if user_type in ("monitoring", "advisor") and not use_management_user:
                    # Try to get management user password
                    management_password = None
                    try:
                        from ..services.vault_client import get_vault_client
                        vault = get_vault_client()
                        if vault:
                            vault_path = f"clusters/{getattr(cluster, 'id', 'unknown')}/mysql/passwords"
                            vault_secrets = vault.get_secret(vault_path)
                            if vault_secrets:
                                management_password = vault_secrets.get("mysql_management_password")
                                if management_password:
                                    logger.info(f"✅ Found mysql_management_password in Vault")
                    except Exception as e:
                        logger.debug(f"Could not get management password from Vault: {e}")
                    
                    if not management_password:
                        management_password = password_from_labels(labels, "mysql_management_password")
                        if management_password:
                            logger.info("Found mysql_management_password in cluster labels (ALLOW_LABEL_DB_PASSWORDS=true)")

                    # Also try from provision job if still not found
                    if not management_password and db_session and allow_label_db_passwords():
                        try:
                            from ..models import Job
                            provision_job = (
                                db_session.query(Job)
                                .filter(
                                    Job.cluster_id == getattr(cluster, 'id', None),
                                    Job.type == "provision_cluster"
                                )
                                .order_by(Job.started_at.desc().nullslast())
                                .first()
                            )
                            
                            if provision_job and isinstance(provision_job.payload, dict):
                                ansible_vars = provision_job.payload.get("ansible_vars", {})
                                if isinstance(ansible_vars, dict):
                                    management_password = ansible_vars.get("mysql_management_password")
                                    if management_password:
                                        logger.info(f"✅ Found mysql_management_password in provision job ansible_vars")
                                
                                if not management_password:
                                    node_config = provision_job.payload.get("node_config", {})
                                    if isinstance(node_config, dict):
                                        management_password = node_config.get("mysql_management_password")
                                        if management_password:
                                            logger.info(f"✅ Found mysql_management_password in provision job node_config")
                        except Exception as e:
                            logger.debug(f"Could not get management password from job: {e}")
                    
                    if management_password:
                        username = "management"
                        password = management_password
                        logger.info(f"✅ Using management user as fallback for {user_type} user (host: {host}, user: {username})")
                    else:
                        # Last resort: fallback to root (labels/jobs only when allowed)
                        root_password = password_from_labels(
                            labels, "db_password", "mysql_password", "mysql_root_password"
                        )
                        if not root_password and db_session and allow_label_db_passwords():
                            # Try to get from provision job
                            try:
                                from ..models import Job
                                provision_job = (
                                    db_session.query(Job)
                                    .filter(
                                        Job.cluster_id == getattr(cluster, 'id', None),
                                        Job.type == "provision_cluster"
                                    )
                                    .order_by(Job.started_at.desc().nullslast())
                                    .first()
                                )
                                
                                if provision_job and isinstance(provision_job.payload, dict):
                                    ansible_vars = provision_job.payload.get("ansible_vars", {})
                                    if isinstance(ansible_vars, dict):
                                        root_password = ansible_vars.get("mysql_root_password") or ansible_vars.get("db_password")
                                    if not root_password:
                                        node_config = provision_job.payload.get("node_config", {})
                                        if isinstance(node_config, dict):
                                            root_password = node_config.get("mysql_root_password") or node_config.get("db_password")
                            except Exception:
                                pass
                        
                        # Don't fallback to root for remote connections - root user is typically localhost-only
                        # Instead, return None to indicate that proper credentials are not available
                        logger.error(f"❌ No password found for {user_type} or management user. Cannot establish connection.")
                        logger.error(f"   Root user is typically localhost-only and will fail for remote connections.")
                        logger.error(f"   Please ensure {password_key} or mysql_management_password is stored in Vault (clusters/{getattr(cluster, 'id', 'unknown')}/mysql/passwords) or cluster labels.")
                        username = None
                        password = None
                else:
                    # Last resort: root from labels/jobs only when allowed
                    root_password = password_from_labels(
                        labels, "db_password", "mysql_password", "mysql_root_password"
                    )
                    if not root_password and db_session and allow_label_db_passwords():
                        try:
                            from ..models import Job
                            provision_job = (
                                db_session.query(Job)
                                .filter(
                                    Job.cluster_id == getattr(cluster, 'id', None),
                                    Job.type == "provision_cluster"
                                )
                                .order_by(Job.started_at.desc().nullslast())
                                .first()
                            )
                            if provision_job and isinstance(provision_job.payload, dict):
                                ansible_vars = provision_job.payload.get("ansible_vars", {})
                                if isinstance(ansible_vars, dict):
                                    root_password = ansible_vars.get("mysql_root_password") or ansible_vars.get("db_password")
                                if not root_password:
                                    node_config = provision_job.payload.get("node_config", {})
                                    if isinstance(node_config, dict):
                                        root_password = node_config.get("mysql_root_password") or node_config.get("db_password")
                        except Exception:
                            pass

                    logger.error(
                        "No password found for %s user in Vault. "
                        "Migrate credentials to Vault or set ALLOW_LABEL_DB_PASSWORDS=true for lab.",
                        user_type,
                    )
                    username = None
                    password = None
        elif engine_lower in ("mysql", "mariadb", "percona"):
            username = labels.get("db_user", labels.get("mysql_user", username))
            password = password_from_labels(labels, "db_password", "mysql_password", "mysql_root_password")
        elif engine_lower == "clickhouse":
            username = labels.get("db_user") or labels.get("clickhouse_user", username)
            password = password_from_labels(labels, "db_password", "clickhouse_password")
        else:
            username = labels.get("db_user", labels.get("postgres_user", username))
            password = password_from_labels(labels, "db_password", "postgres_password")

        # Prefer Vault DB secret over labels / jobs (labels should not hold passwords).
        # Do not override MySQL monitoring/advisor/management users resolved above.
        if vault_db_secret and not user_type:
            if vault_db_secret.get("username"):
                username = vault_db_secret.get("username") or username
            if vault_db_secret.get("password"):
                password = vault_db_secret.get("password")

        # If username is None (meaning we couldn't find proper credentials), return None early
        if username is None:
            logger.error(f"❌ Cannot establish connection: proper credentials not found")
            return None

        if not password and node and allow_label_db_passwords():
            node_labels = node.labels if isinstance(node.labels, dict) else {}
            if engine_lower in ("mysql", "mariadb", "percona"):
                password = password_from_labels(node_labels, "db_password", "mysql_password")
            else:
                password = password_from_labels(node_labels, "db_password", "postgres_password")

        # Try to get from import/provision job payloads only when label passwords allowed
        if not password and db_session and allow_label_db_passwords():
            try:
                from ..models import Job
                import_job = (
                    db_session.query(Job)
                    .filter(
                        Job.cluster_id == getattr(cluster, 'id', None),
                        Job.type == "import_cluster"
                    )
                    .order_by(Job.started_at.desc().nullslast())
                    .first()
                )
                
                if import_job and isinstance(import_job.payload, dict):
                    payload = import_job.payload
                    # Check for credentials in import payload
                    if not password:
                        if engine_lower in ("mysql", "mariadb", "percona"):
                            password = payload.get("db_password") or payload.get("mysql_password") or payload.get("mysql_root_password")
                        else:
                            password = payload.get("db_password") or payload.get("postgres_password")
                    if not username or (username == "postgres" and engine_lower not in ("mysql", "mariadb", "percona")):
                        if engine_lower in ("mysql", "mariadb", "percona"):
                            username = payload.get("db_user") or payload.get("mysql_user", username)
                        else:
                            username = payload.get("db_user") or payload.get("postgres_user", username)
                
                # Try provision job if still not found
                if not password:
                    provision_job = (
                        db_session.query(Job)
                        .filter(
                            Job.cluster_id == getattr(cluster, 'id', None),
                            Job.type == "provision_cluster"
                        )
                        .order_by(Job.started_at.desc().nullslast())
                        .first()
                    )
                    
                    if provision_job and isinstance(provision_job.payload, dict):
                        payload = provision_job.payload
                        # Check node_config in payload
                        node_config = payload.get("node_config")
                        if isinstance(node_config, dict):
                            if not password:
                                if engine_lower in ("mysql", "mariadb", "percona"):
                                    password = node_config.get("db_password") or node_config.get("mysql_root_password")
                                else:
                                    password = node_config.get("db_password")
                            if not username or (username == "postgres" and engine_lower not in ("mysql", "mariadb", "percona")):
                                username = node_config.get("db_user", username)
                        
                        # Also check direct payload keys
                        if not password:
                            if engine_lower in ("mysql", "mariadb", "percona"):
                                password = payload.get("db_password") or payload.get("mysql_password") or payload.get("mysql_root_password")
                            else:
                                password = payload.get("db_password") or payload.get("postgres_password")
                        if not username or (username == "postgres" and engine_lower not in ("mysql", "mariadb", "percona")):
                            if engine_lower in ("mysql", "mariadb", "percona"):
                                username = payload.get("db_user") or payload.get("mysql_user", username)
                            else:
                                username = payload.get("db_user") or payload.get("postgres_user", username)
            except Exception as e:
                logger.debug(f"Could not get credentials from jobs: {e}")
        
        # Check if this is an imported cluster (more reliable check)
        # Only treat as imported if:
        # 1. Has explicit "imported" label set to True, OR
        # 2. Has "cluster_type" label set to "self_managed" or "cloud_managed", AND
        # 3. Has import_cluster job (not provision_cluster job)
        is_imported = False
        if db_session:
            try:
                from ..models import Job
                # Check for import job
                import_job_exists = (
                    db_session.query(Job)
                    .filter(
                        Job.cluster_id == getattr(cluster, 'id', None),
                        Job.type == "import_cluster"
                    )
                    .first() is not None
                )
                
                # Check for provision job
                provision_job_exists = (
                    db_session.query(Job)
                    .filter(
                        Job.cluster_id == getattr(cluster, 'id', None),
                        Job.type == "provision_cluster"
                    )
                    .first() is not None
                )
                
                # If has import job but no provision job, it's imported
                if import_job_exists and not provision_job_exists:
                    is_imported = True
                # Also check labels as fallback
                elif labels.get("imported", False) or labels.get("cluster_type") in ["self_managed", "cloud_managed"]:
                    is_imported = True
            except Exception as e:
                logger.debug(f"Could not check job types: {e}")
                # Fallback to label check only
                is_imported = labels.get("imported", False) or labels.get("cluster_type") in ["self_managed", "cloud_managed"]
        else:
            # No db_session, use label check only
            is_imported = labels.get("imported", False) or labels.get("cluster_type") in ["self_managed", "cloud_managed"]
        
        # Final fallback: try common defaults (for development/testing)
        # BUT: For imported clusters, don't use default password - require explicit credential
        if not password:
            if is_imported:
                # For imported clusters, return None to indicate credentials are missing
                logger.warning(f"Database credentials not found for imported cluster {getattr(cluster, 'id', 'unknown')}. Please configure credentials using POST /clusters/{getattr(cluster, 'id', 'unknown')}/credentials")
                return None
            else:
                # For provisioned clusters or clusters without clear import status, use default (development/testing only)
                if engine_lower in ("mysql", "mariadb", "percona"):
                    password = "root"  # MySQL default, but should be set during provisioning
                else:
                    password = "postgres"
                logger.debug("Using default password for provisioned cluster (development/testing)")
        
        if not username:
            if engine_lower in ("mysql", "mariadb", "percona"):
                username = "root"
            else:
                username = "postgres"
        
        # Determine connection string format based on engine
        # Note: engine_lower was already determined earlier, but we check again for clarity
        if engine_lower in ("mysql", "mariadb", "percona"):
            # URL-encode username and password to handle special characters
            from urllib.parse import quote_plus
            encoded_username = quote_plus(username) if username else ""
            encoded_password = quote_plus(password) if password else ""
            
            # Handle IPv6 addresses - wrap in brackets if needed
            # IPv6 addresses contain colons, so we need to detect and wrap them
            if host and ":" in host and not host.startswith("[") and not host.endswith("]"):
                # Check if it's an IPv6 address (has multiple colons)
                if host.count(":") > 1:
                    host = f"[{host}]"
            
            # MySQL connection string (use mysql+pymysql:// for SQLAlchemy compatibility)
            # But for direct pymysql connections, we'll use mysql://
            conn_string = f"mysql+pymysql://{encoded_username}:{encoded_password}@{host}:{port}/{database}"
            logger.info(f"✅✅✅ Built MySQL connection string for cluster {getattr(cluster, 'id', 'unknown')}: mysql+pymysql://{encoded_username}:***@{host}:{port}/{database}")
            logger.info(f"   Connection string length: {len(conn_string)}")
            logger.info(f"   Username: {username}, Password length: {len(str(password)) if password else 0}")
            logger.info(f"   Host: {host}, Port: {port}, Database: {database}")
        elif engine_lower.startswith("redis") or engine_lower == "valkey":
            # Redis connection string
            conn_string = f"redis://{username}:{password}@{host}:{port}/{database}"
            logger.debug(f"Built Redis connection string for cluster {getattr(cluster, 'id', 'unknown')}: redis://{username}:***@{host}:{port}/{database}")
        elif engine_lower == "clickhouse":
            # ClickHouse: HTTP interface (8123) or native (9000). Default HTTP for compatibility.
            from urllib.parse import quote_plus
            encoded_user = quote_plus(username) if username else ""
            encoded_pass = quote_plus(password) if password else ""
            conn_string = f"http://{encoded_user}:{encoded_pass}@{host}:{port}/{database}"
            logger.debug(f"Built ClickHouse HTTP connection string for cluster {getattr(cluster, 'id', 'unknown')}: http://{encoded_user}:***@{host}:{port}/{database}")
        else:
            # PostgreSQL connection string (default)
            conn_string = f"postgresql+psycopg://{username}:{password}@{host}:{port}/{database}"
            logger.debug(f"Built PostgreSQL connection string for cluster {getattr(cluster, 'id', 'unknown')}: postgresql+psycopg://{username}:***@{host}:{port}/{database}")
        logger.info(f"✅✅✅ FINAL: Returning connection string (length: {len(conn_string) if conn_string else 0})")
        return conn_string
    
    except Exception as e:
        logger.error(f"❌ ERROR building connection string: {e}", exc_info=True)
        logger.error(f"   Cluster ID: {getattr(cluster, 'id', 'unknown')}")
        logger.error(f"   Engine: {getattr(cluster, 'engine', 'unknown')}")
        logger.error(f"   use_monitoring_user: {use_monitoring_user}")
        logger.error(f"   use_management_user: {use_management_user}")
        logger.error(f"   use_advisor_user: {use_advisor_user}")
        import traceback
        logger.error(f"   Traceback: {traceback.format_exc()}")
        return None


class ConnectionManager:
    """Manages PostgreSQL connections with version-aware queries."""
    
    def __init__(self, cluster: Any, node: Optional[Any] = None, db_session: Optional[Any] = None):
        self.cluster = cluster
        self.node = node
        self.db_session = db_session
        self.pg_major = _extract_major_version(cluster.version if hasattr(cluster, 'version') else None)
        self.conn_string = None
    
    def _get_connection(self, database: str = "postgres") -> Any:
        """Get database connection."""
        # Try to get connection details
        conn_string = get_cluster_connection_string(
            self.cluster, 
            self.node, 
            database,
            self.db_session
        )
        
        if not conn_string:
            raise ValueError("Cannot establish connection to cluster. Missing credentials or endpoint.")
        
        try:
            # Parse connection string to get individual components
            from urllib.parse import urlparse
            parsed = urlparse(conn_string)
            
            host = parsed.hostname
            port = parsed.port or 5432
            username = parsed.username or "postgres"
            requested = (database or "").strip()
            
            if not host:
                raise ValueError("No host specified in connection string")
            
            logger.debug(f"Connecting to PostgreSQL at {host}:{port} as {username} to database {requested or 'default'}")
            # The editor's database wins. Cloud URLs always point at the imported database.
            conn = open_postgres(conn_string, dbname=requested or None, connect_timeout=8)
            
            logger.debug(f"Successfully connected to cluster {getattr(self.cluster, 'id', 'unknown')}")
            return conn
        except ValueError as e:
            logger.error(f"ValueError connecting to database: {e}")
            raise
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Failed to connect to database: {type(e).__name__}", exc_info=True)
            lower = error_msg.lower()
            if "password" in lower or "authentication" in lower:
                raise ConnectionError(f"Authentication failed. Check username and password for {username}")
            elif "timeout" in lower:
                raise ConnectionError(f"Connection timeout. Check network connectivity to {host}:{port}")
            elif "refused" in lower or "could not connect" in lower:
                raise ConnectionError(f"Connection refused. Check if PostgreSQL is running and accessible at {host}:{port}")
            else:
                raise ConnectionError(f"Failed to connect to database: {error_msg}")
    
    def get_active_connections(
        self,
        database: Optional[str] = None,
        username: Optional[str] = None,
        state: Optional[str] = None,
        min_duration_seconds: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """
        Get active connections with optional filters.
        
        Args:
            database: Filter by database name
            username: Filter by username
            state: Filter by state (active, idle, idle in transaction, etc.)
            min_duration_seconds: Filter connections with query/transaction duration >= this value
        """
        conn = None
        try:
            conn = self._get_connection(database or "postgres")
            query = _get_connection_query(self.pg_major)
            
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
            
            connections = []
            for row in rows:
                conn_dict = dict(row)
                
                # Apply filters
                if database and conn_dict.get("database") != database:
                    continue
                if username and conn_dict.get("username") != username:
                    continue
                if state and conn_dict.get("state") != state:
                    continue
                if min_duration_seconds:
                    duration = conn_dict.get("query_duration_seconds") or conn_dict.get("transaction_duration_seconds") or 0
                    if duration < min_duration_seconds:
                        continue
                
                # Convert datetime objects to ISO strings
                for key in ("state_change", "query_start", "xact_start", "backend_start"):
                    if conn_dict.get(key) and isinstance(conn_dict[key], datetime):
                        conn_dict[key] = conn_dict[key].isoformat()
                
                # Convert IP address objects to strings (psycopg returns ipaddress.IPv4Address/IPv6Address)
                # Even with ::text in SQL, psycopg might still return IP objects, so we convert here too
                if conn_dict.get("client_addr") is not None:
                    client_addr = conn_dict["client_addr"]
                    # Handle ipaddress.IPv4Address, IPv6Address, or other IP types
                    if not isinstance(client_addr, str):
                        try:
                            conn_dict["client_addr"] = str(client_addr)
                        except Exception:
                            conn_dict["client_addr"] = None
                
                # Ensure all values are JSON-serializable
                serializable_dict = {}
                for key, value in conn_dict.items():
                    if value is None:
                        serializable_dict[key] = None
                    elif isinstance(value, (str, int, float, bool)):
                        serializable_dict[key] = value
                    elif isinstance(value, datetime):
                        serializable_dict[key] = value.isoformat()
                    elif isinstance(value, Decimal):
                        # Convert Decimal to float for JSON serialization
                        serializable_dict[key] = float(value)
                    else:
                        # Convert any other type to string (handles ipaddress objects, etc.)
                        try:
                            # Try to convert to string first
                            str_value = str(value)
                            # If it's an IP address-like object, use the string representation
                            serializable_dict[key] = str_value
                        except Exception:
                            serializable_dict[key] = None
                
                connections.append(serializable_dict)
            
            return connections
        
        except Exception as e:
            logger.error(f"Error getting active connections: {e}")
            raise
        finally:
            if conn:
                conn.close()
    
    def get_connection_statistics(self) -> Dict[str, Any]:
        """Get connection statistics grouped by database."""
        conn = None
        try:
            logger.info(f"Getting connection statistics for cluster {getattr(self.cluster, 'id', 'unknown')}")
            conn = self._get_connection("postgres")
            
            logger.debug("Executing connection statistics queries")
            with conn.cursor() as cur:
                # Get per-database stats
                try:
                    stats_query = _get_connection_stats_query(self.pg_major)
                    logger.debug(f"Executing stats query for PostgreSQL {self.pg_major}")
                    cur.execute(stats_query)
                    db_stats = cur.fetchall()
                    logger.debug(f"Retrieved {len(db_stats) if db_stats else 0} database statistics")
                except Exception as query_error:
                    logger.error(f"Error executing stats query: {query_error}", exc_info=True)
                    db_stats = []
                
                # Get max_connections setting
                max_connections = 100
                try:
                    cur.execute(_get_max_connections_query())
                    max_conns_row = cur.fetchone()
                    if max_conns_row and len(max_conns_row) > 0:
                        try:
                            max_connections = int(max_conns_row[0]) if max_conns_row[0] is not None else 100
                            logger.debug(f"Max connections: {max_connections}")
                        except (ValueError, TypeError) as e:
                            logger.warning(f"Could not parse max_connections: {e}, using default 100")
                            max_connections = 100
                    else:
                        logger.warning("No max_connections row returned, using default 100")
                except Exception as e:
                    logger.error(f"Error getting max_connections: {e}", exc_info=True)
                    max_connections = 100
                
                # Get total connections and state counts
                total_connections = 0
                active_connections = 0
                idle_connections = 0
                idle_in_transaction_connections = 0
                try:
                    cur.execute("""
                        SELECT 
                            COUNT(*) as total,
                            COUNT(*) FILTER (WHERE state = 'active') as active,
                            COUNT(*) FILTER (WHERE state = 'idle') as idle,
                            COUNT(*) FILTER (WHERE state = 'idle in transaction') as idle_in_transaction
                        FROM pg_stat_activity
                        WHERE pid != pg_backend_pid()
                    """)
                    stats_row = cur.fetchone()
                    if stats_row:
                        total_connections = int(stats_row[0]) if stats_row[0] is not None else 0
                        active_connections = int(stats_row[1]) if stats_row[1] is not None else 0
                        idle_connections = int(stats_row[2]) if stats_row[2] is not None else 0
                        idle_in_transaction_connections = int(stats_row[3]) if stats_row[3] is not None else 0
                        logger.debug(f"Total: {total_connections}, Active: {active_connections}, Idle: {idle_connections}, Idle in TX: {idle_in_transaction_connections}")
                except Exception as e:
                    logger.error(f"Error getting connection counts: {e}", exc_info=True)
                
                # Get per-user statistics
                user_stats = []
                try:
                    cur.execute("""
                        SELECT 
                            usename as username,
                            COUNT(*) as total_connections,
                            COUNT(*) FILTER (WHERE state = 'active') as active_connections,
                            COUNT(*) FILTER (WHERE state = 'idle') as idle_connections,
                            COUNT(*) FILTER (WHERE state = 'idle in transaction') as idle_in_transaction
                        FROM pg_stat_activity
                        WHERE pid != pg_backend_pid()
                        GROUP BY usename
                        ORDER BY total_connections DESC
                    """)
                    user_stats = cur.fetchall()
                    logger.debug(f"Retrieved {len(user_stats)} user statistics")
                except Exception as e:
                    logger.error(f"Error getting user statistics: {e}", exc_info=True)
                    user_stats = []
            
            result = {
                "max_connections": max_connections,
                "total_connections": total_connections,
                "active_connections": active_connections,
                "idle_connections": idle_connections,
                "idle_in_transaction_connections": idle_in_transaction_connections,
                "available_connections": max_connections - total_connections,
                "connection_utilization_percent": round((total_connections / max_connections) * 100, 2) if max_connections > 0 else 0,
                "database_statistics": [dict(row) for row in db_stats] if db_stats else [],
                "user_statistics": [dict(row) for row in user_stats] if user_stats else [],
                "postgresql_version": self.pg_major,
            }
            
            logger.info(f"Successfully retrieved connection statistics: {total_connections} connections of {max_connections} max")
            return result
        
        except ValueError as e:
            # Connection string issues
            error_msg = str(e)
            logger.error(f"ValueError getting connection statistics: {error_msg}", exc_info=True)
            raise ValueError(f"Cannot connect to database: {error_msg}")
        except ConnectionError as e:
            # Connection failed
            error_msg = str(e)
            logger.error(f"ConnectionError getting connection statistics: {error_msg}", exc_info=True)
            raise ConnectionError(f"Failed to connect to database: {error_msg}")
        except Exception as e:
            # Other errors
            error_msg = str(e) if str(e) else f"{type(e).__name__}"
            logger.error(f"Unexpected error getting connection statistics: {error_msg}", exc_info=True)
            raise RuntimeError(f"Error retrieving connection statistics: {error_msg}")
        finally:
            if conn:
                try:
                    conn.close()
                    logger.debug("Connection closed")
                except Exception as close_error:
                    logger.warning(f"Error closing connection: {close_error}")
    
    def execute_sql(
        self,
        database: str,
        sql: str,
        timeout_seconds: int = 30,
        max_rows: int = 10_000,
        params: Optional[List[Any]] = None,
    ) -> Tuple[List[Dict[str, Any]], List[str], Optional[str]]:
        """
        Execute a single SQL statement (read-only safe: SELECT, SHOW, etc.).
        Returns (rows, column_names, command_type) or raises.
        For SELECT-like: column_names and rows; for other: rowcount in first row.
        """
        conn = None
        try:
            conn = self._get_connection(database)
            # SET does not accept bind parameters. The timeout is an int we computed.
            conn.autocommit = True
            with conn.cursor() as cur:
                timeout_ms = min(max(1000, int(timeout_seconds) * 1000), 300_000)
                cur.execute(f"SET statement_timeout = {timeout_ms}")
                if params is None:
                    cur.execute(sql)
                else:
                    cur.execute(sql, params)
                if cur.description:
                    columns = [d[0] for d in cur.description]
                    rows = cur.fetchmany(max_rows)
                    out = []
                    for row in rows:
                        d = dict(row)
                        for k, v in d.items():
                            if isinstance(v, (datetime, timedelta)):
                                d[k] = v.isoformat() if hasattr(v, "isoformat") else str(v)
                            elif isinstance(v, Decimal):
                                d[k] = float(v)
                            elif hasattr(v, "__iter__") and not isinstance(v, (str, bytes, dict)):
                                try:
                                    d[k] = list(v)
                                except Exception:
                                    d[k] = str(v)
                        out.append(d)
                    return (out, columns, "SELECT")
                else:
                    return ([{"rowcount": cur.rowcount}], ["rowcount"], "OTHER")
        except Exception as e:
            logger.error(f"execute_sql failed: {e}")
            raise
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
    
    def kill_connection(
        self,
        pid: int,
        force: bool = False,
        safety_check: bool = True
    ) -> Dict[str, Any]:
        """
        Kill a connection by PID.
        
        Args:
            pid: Process ID to kill
            force: If True, use TERMINATE instead of CANCEL (more forceful)
            safety_check: If True, perform safety checks before killing
        
        Returns:
            Dict with result information
        """
        conn = None
        try:
            conn = self._get_connection("postgres")
            
            # First, get connection info for safety check
            if safety_check:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT pid, usename, datname, application_name, state, backend_type FROM pg_stat_activity WHERE pid = %s",
                        (pid,)
                    )
                    conn_info = cur.fetchone()
                    
                    if not conn_info:
                        return {
                            "success": False,
                            "error": f"Connection with PID {pid} not found",
                            "pid": pid
                        }
                    
                    conn_dict = dict(conn_info)
                    is_safe, reason = _is_safe_to_kill(conn_dict, self.pg_major)
                    
                    if not is_safe:
                        return {
                            "success": False,
                            "error": reason,
                            "pid": pid,
                            "connection_info": conn_dict
                        }
            
            # Perform the kill
            with conn.cursor() as cur:
                if force:
                    # TERMINATE - more forceful, kills the connection
                    cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
                else:
                    # CANCEL - cancels the query but keeps the connection
                    cur.execute("SELECT pg_cancel_backend(%s)", (pid,))
                
                result = cur.fetchone()[0]
            
            return {
                "success": bool(result),
                "pid": pid,
                "method": "TERMINATE" if force else "CANCEL",
                "message": f"Connection {pid} {'terminated' if force else 'cancelled'} successfully"
            }
        
        except InsufficientPrivilege:
            return {
                "success": False,
                "error": "Insufficient privileges to kill connection. Requires superuser or connection owner.",
                "pid": pid
            }
        except Exception as e:
            logger.error(f"Error killing connection {pid}: {e}")
            return {
                "success": False,
                "error": str(e),
                "pid": pid
            }
        finally:
            if conn:
                conn.close()
    
    def kill_connections(
        self,
        pids: List[int],
        force: bool = False,
        safety_check: bool = True
    ) -> Dict[str, Any]:
        """
        Kill multiple connections.
        
        Returns:
            Dict with results for each PID
        """
        results = {
            "total": len(pids),
            "successful": 0,
            "failed": 0,
            "results": []
        }
        
        for pid in pids:
            result = self.kill_connection(pid, force=force, safety_check=safety_check)
            results["results"].append(result)
            if result.get("success"):
                results["successful"] += 1
            else:
                results["failed"] += 1
        
        return results

