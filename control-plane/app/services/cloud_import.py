"""Cloud database import. Passwords stay in Vault, never in cluster labels or jobs."""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote_plus, urlparse

from app.services.vault_client import get_vault_client

logger = logging.getLogger(__name__)

_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,252}$")
_SECRET_KEYS = {
    "password",
    "db_password",
    "connection_string",
    "replica_connections",
    "aws_secret_access_key",
    "aws_access_key_id",
    "gcp_service_account_json",
    "azure_client_secret",
    "azure_client_id",
    "azure_tenant_id",
    "cloud_api",
    "cloud_database",
}


def discovery_secret_path(discovery_id: str) -> str:
    return f"clusters/discovery/{discovery_id}/database"


def cluster_db_secret_path(cluster_id: str) -> str:
    return f"clusters/{cluster_id}/database"


def cluster_api_secret_path(cluster_id: str) -> str:
    return f"clusters/{cluster_id}/cloud-api"


def _require_vault():
    client = get_vault_client()
    if client is None or not client.authenticate():
        raise RuntimeError(
            "Vault is required for cloud import and is not available. "
            "Database passwords are not stored in the control plane database."
        )
    return client


def store_secret(path: str, data: Dict[str, Any]) -> None:
    client = _require_vault()
    if not client.put_secret(path, data):
        raise RuntimeError("Failed to store the cloud secret in Vault")


def load_secret(path: str) -> Optional[Dict[str, Any]]:
    client = get_vault_client()
    if client is None:
        return None
    data = client.get_secret(path)
    return data if isinstance(data, dict) and data else None


def delete_secret(path: str) -> None:
    client = get_vault_client()
    if client is not None:
        client.delete_secret(path)


def cluster_secret_paths(cluster_id: str, labels: Optional[Dict[str, Any]] = None) -> list:
    """Vault paths that hold this cluster's database password and cloud key."""
    labels = labels or {}
    paths = []
    custom = labels.get("db_secret_path")
    if isinstance(custom, str) and custom.strip():
        paths.append(custom.strip().strip("/"))
    paths.append(cluster_db_secret_path(str(cluster_id)))
    paths.append(cluster_api_secret_path(str(cluster_id)))
    unique = []
    for path in paths:
        if path not in unique:
            unique.append(path)
    return unique


def forget_cluster_secrets(cluster: Any) -> Dict[str, Any]:
    """Delete Vault copies of the database password and cloud key.

    A missing secret counts as already removed. If Vault still returns data,
    the caller must leave the cluster row in place.
    """
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    paths = cluster_secret_paths(str(cluster.id), labels)
    client = get_vault_client()
    if client is None or not client.authenticate():
        raise RuntimeError(
            "Vault is not available. The cloud database was not changed. "
            "Retry when Vault is up so the stored password and cloud key are removed."
        )
    for path in paths:
        client.delete_secret(path)
        leftover = client.get_secret(path)
        if isinstance(leftover, dict) and leftover:
            raise RuntimeError(
                "Vault still has a secret for this cluster. The cloud database was not changed."
            )
    return {"removed": len(paths)}


def scrub(value: Any) -> Any:
    """Drop secret fields before a payload is written to Postgres."""
    if isinstance(value, dict):
        return {
            key: scrub(item)
            for key, item in value.items()
            if str(key).lower() not in _SECRET_KEYS
        }
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value


def safe_error(exc: Exception, secret: str = "") -> str:
    text = str(exc) or exc.__class__.__name__
    if secret:
        text = text.replace(secret, "***")
    return text[:300]


def _check_host(host: str) -> str:
    host = (host or "").strip().rstrip(".")
    if not host or "://" in host or "@" in host or "/" in host or not _HOST_RE.match(host):
        raise ValueError("Database host must be a hostname such as an RDS or Aurora endpoint")
    return host


def _default_port(engine: str) -> int:
    return 3306 if engine == "mysql" else 5432


def normalize_cloud_database(raw: Dict[str, Any]) -> Dict[str, Any]:
    engine = (raw.get("engine") or "").strip().lower()
    if engine in ("postgres", "postgresql", "aurora-postgresql"):
        engine = "postgresql"
    elif engine in ("mysql", "mariadb", "aurora-mysql"):
        engine = "mysql"
    else:
        raise ValueError("Cloud engine must be postgresql or mysql")
    host = _check_host(raw.get("host") or "")
    reader = (raw.get("reader_host") or "").strip()
    if reader:
        reader = _check_host(reader)
    try:
        port = int(raw.get("port") or _default_port(engine))
    except (TypeError, ValueError):
        raise ValueError("Database port is invalid")
    if port < 1 or port > 65535:
        raise ValueError("Database port is invalid")
    reader_port = raw.get("reader_port") or (port if reader else None)
    if reader_port is not None:
        try:
            reader_port = int(reader_port)
        except (TypeError, ValueError):
            raise ValueError("Reader port is invalid")
        if reader_port < 1 or reader_port > 65535:
            raise ValueError("Reader port is invalid")
    database = (raw.get("database") or "").strip()
    username = (raw.get("username") or "").strip()
    password = raw.get("password") or ""
    if not database or not username or not password:
        raise ValueError("Database name, username, and password are required")
    if any(ch in database for ch in " /\\"):
        raise ValueError("Database name is invalid")
    return {
        "engine": engine,
        "host": host,
        "port": port,
        "database": database,
        "username": username,
        "password": password,
        "sslmode": "require",
        "reader_host": reader or None,
        "reader_port": reader_port,
    }


def from_connection_url(url: str, engine_hint: Optional[str] = None) -> Dict[str, Any]:
    parsed = urlparse((url or "").strip())
    scheme = (parsed.scheme or "").split("+")[0].lower()
    if scheme in ("postgres", "postgresql"):
        engine = "postgresql"
    elif scheme in ("mysql", "mariadb"):
        engine = "mysql"
    elif engine_hint:
        engine = engine_hint
    else:
        raise ValueError("Connection URL must start with postgresql:// or mysql://")
    database = (parsed.path or "").lstrip("/")
    return normalize_cloud_database({
        "engine": engine,
        "host": parsed.hostname,
        "port": parsed.port,
        "database": database,
        "username": parsed.username,
        "password": parsed.password,
    })


def _probe_postgres(secret: Dict[str, Any]) -> Tuple[str, bool, int]:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise ValueError("psycopg is required to discover PostgreSQL") from exc
    try:
        with psycopg.connect(
            host=secret["host"],
            port=secret["port"],
            dbname=secret["database"],
            user=secret["username"],
            password=secret["password"],
            sslmode="require",
            connect_timeout=8,
        ) as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SELECT version()")
                version_row = cur.fetchone() or {}
                cur.execute("SELECT pg_is_in_recovery() AS recovering")
                recovery = cur.fetchone() or {}
                cur.execute("SELECT count(*) AS replica_count FROM pg_stat_replication")
                replicas = cur.fetchone() or {}
    except Exception as exc:
        raise ValueError(safe_error(exc, secret["password"])) from exc
    version_str = str(version_row.get("version") or "")
    match = re.search(r"PostgreSQL (\d+(?:\.\d+)?)", version_str)
    version = match.group(1) if match else "unknown"
    return version, bool(recovery.get("recovering")), int(replicas.get("replica_count") or 0)


def _probe_mysql(secret: Dict[str, Any]) -> Tuple[str, bool, int]:
    try:
        import pymysql
    except ImportError as exc:
        raise ValueError("pymysql is required to discover MySQL or Aurora MySQL") from exc
    try:
        conn = pymysql.connect(
            host=secret["host"],
            port=secret["port"],
            user=secret["username"],
            password=secret["password"],
            database=secret["database"],
            ssl={"ssl": True},
            connect_timeout=8,
            read_timeout=8,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT VERSION() AS version")
                version_row = cur.fetchone() or {}
                cur.execute("SHOW REPLICA STATUS")
                replica = cur.fetchone()
                if replica is None:
                    cur.execute("SHOW SLAVE STATUS")
                    replica = cur.fetchone()
        finally:
            conn.close()
    except Exception as exc:
        raise ValueError(safe_error(exc, secret["password"])) from exc
    version = str(version_row.get("version") or "unknown").split("-")[0]
    return version, replica is not None, 0


def discover_cloud(secret: Dict[str, Any], cloud_provider: Optional[str]) -> Dict[str, Any]:
    """Connect once and return cluster info that contains no password."""
    if secret["engine"] == "postgresql":
        version, is_replica, replica_count = _probe_postgres(secret)
    else:
        version, is_replica, replica_count = _probe_mysql(secret)
    nodes = [{
        "hostname": secret["host"],
        "ip": secret["host"],
        "port": secret["port"],
        "role": "replica" if is_replica else "primary",
    }]
    if secret.get("reader_host"):
        nodes.append({
            "hostname": secret["reader_host"],
            "ip": secret["reader_host"],
            "port": secret.get("reader_port") or secret["port"],
            "role": "replica",
        })
    return {
        "cluster_type": "cloud_managed",
        "engine": secret["engine"],
        "version": version,
        "cloud_provider": (cloud_provider or "").lower() or None,
        "database": secret["database"],
        "username": secret["username"],
        "sslmode": "require",
        "nodes": nodes,
        "replication": {
            "type": "cloud",
            "replicas": replica_count,
        },
        "warnings": [
            "Cloud database registered by endpoint. The control plane does not manage the instance.",
        ],
        "recommendations": [
            "Database password is stored in Vault. Allow this control plane through the database firewall.",
        ],
    }


def connection_url(secret: Dict[str, Any], database: Optional[str] = None) -> str:
    """Build a client URL from a Vault secret. Callers must not log the result."""
    user = quote_plus(str(secret.get("username") or ""))
    password = quote_plus(str(secret.get("password") or ""))
    dbname = quote_plus(str(database or secret.get("database") or ""))
    host = secret.get("host")
    port = secret.get("port")
    if secret.get("engine") == "mysql":
        return f"mysql://{user}:{password}@{host}:{port}/{dbname}?ssl-mode=REQUIRED"
    return f"postgresql://{user}:{password}@{host}:{port}/{dbname}?sslmode=require"


def ping_database(secret: Dict[str, Any]) -> None:
    """Run SELECT 1. Raises ValueError with the password removed from the message."""
    password = str(secret.get("password") or "")
    try:
        if secret.get("engine") == "mysql":
            import pymysql
            conn = pymysql.connect(
                host=secret["host"],
                port=int(secret["port"]),
                user=secret["username"],
                password=password,
                database=secret["database"],
                ssl={"ssl": True},
                connect_timeout=8,
                read_timeout=8,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            finally:
                conn.close()
            return
        import psycopg
        with psycopg.connect(
            host=secret["host"],
            port=int(secret["port"]),
            dbname=secret["database"],
            user=secret["username"],
            password=password,
            sslmode="require",
            connect_timeout=8,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
    except Exception as exc:
        raise ValueError(safe_error(exc, password)) from exc


def cloud_reachability(cluster: Any) -> Optional[Tuple[bool, str]]:
    """None when the cluster is not cloud-managed. Otherwise SELECT 1 via Vault."""
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    if labels.get("cluster_type") != "cloud_managed":
        return None
    path = labels.get("db_secret_path") or f"clusters/{getattr(cluster, 'id', '')}/database"
    secret = load_secret(path)
    if not secret or not secret.get("password"):
        return False, "Cloud database credentials are not in Vault. Discover the endpoint again."
    try:
        ping_database(secret)
    except ValueError as exc:
        return False, str(exc)
    return True, "Cloud database is reachable over TLS."


def public_endpoint(secret: Dict[str, Any]) -> Dict[str, Any]:
    """Metadata safe to keep on the cluster and in the job payload."""
    return {
        "engine": secret["engine"],
        "host": secret["host"],
        "port": secret["port"],
        "database": secret["database"],
        "username": secret["username"],
        "sslmode": "require",
        "reader_host": secret.get("reader_host"),
        "reader_port": secret.get("reader_port"),
    }


def normalize_cloud_api(raw: Optional[Dict[str, Any]], provider: str) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    provider = (provider or "").lower()
    if provider == "aws":
        key_id = (raw.get("aws_access_key_id") or "").strip()
        secret = raw.get("aws_secret_access_key") or ""
        if not key_id and not secret:
            return None
        if not key_id or not secret:
            raise ValueError("AWS access key id and secret access key are both required")
        from app.services.cloud_host_metrics import valid_region
        return {
            "provider": "aws",
            "aws_access_key_id": key_id,
            "aws_secret_access_key": secret,
            "aws_region": valid_region(raw.get("aws_region")),
        }
    if provider == "gcp":
        blob = (raw.get("gcp_service_account_json") or "").strip()
        if not blob:
            return None
        if not blob.startswith("{"):
            raise ValueError("GCP credentials must be a service account JSON key")
        return {"provider": "gcp", "gcp_service_account_json": blob}
    if provider == "azure":
        tenant = (raw.get("azure_tenant_id") or "").strip()
        client = (raw.get("azure_client_id") or "").strip()
        secret = raw.get("azure_client_secret") or ""
        if not tenant and not client and not secret:
            return None
        if not tenant or not client or not secret:
            raise ValueError("Azure tenant id, client id, and client secret are all required")
        return {
            "provider": "azure",
            "azure_tenant_id": tenant,
            "azure_client_id": client,
            "azure_client_secret": secret,
        }
    if any(raw.get(key) for key in (
        "aws_secret_access_key", "gcp_service_account_json", "azure_client_secret"
    )):
        raise ValueError("Select a cloud provider before storing API credentials")
    return None
