"""SQL reads for a managed cloud database.

Query monitoring reads pg_stat_database, pg_settings, and information_schema
over the database port. The password stays in Vault. This module does not
log the URL.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
logger = logging.getLogger(__name__)


def _secret(cluster: Any) -> Optional[Dict[str, Any]]:
    labels = getattr(cluster, "labels", None)
    if not isinstance(labels, dict) or labels.get("cluster_type") != "cloud_managed":
        return None
    from app.services.cloud_import import cluster_db_secret_path, load_secret

    path = labels.get("db_secret_path") or cluster_db_secret_path(str(cluster.id))
    secret = load_secret(path)
    if not isinstance(secret, dict) or not secret.get("password") or not secret.get("host"):
        return None
    return secret


def _engine(cluster: Any, secret: Dict[str, Any]) -> str:
    return str(secret.get("engine") or getattr(cluster, "engine", "") or "").lower()


def postgres_credentials(cluster: Any) -> Optional[Dict[str, str]]:
    secret = _secret(cluster)
    if secret is None:
        return None
    return {
        "username": str(secret.get("username") or "postgres"),
        "password": str(secret.get("password") or ""),
        "database": str(secret.get("database") or "postgres"),
    }


def _postgres(secret: Dict[str, Any], database: Optional[str] = None):
    from psycopg import connect
    from psycopg.rows import dict_row

    return connect(
        host=secret["host"],
        port=int(secret.get("port") or 5432),
        user=secret.get("username") or "postgres",
        password=secret.get("password") or "",
        dbname=database or secret.get("database") or "postgres",
        sslmode="require",
        connect_timeout=8,
        row_factory=dict_row,
    )


def _mysql(secret: Dict[str, Any]):
    import pymysql
    from pymysql.cursors import DictCursor

    return pymysql.connect(
        host=secret["host"],
        port=int(secret.get("port") or 3306),
        user=secret.get("username") or "",
        password=secret.get("password") or "",
        database=secret.get("database") or None,
        ssl={"ssl": True},
        connect_timeout=8,
        cursorclass=DictCursor,
    )


def sql_activity(cluster: Any) -> Dict[str, Optional[float]]:
    """Current connections and buffer-cache ratio from the database."""
    secret = _secret(cluster)
    if secret is None:
        return {}
    engine = _engine(cluster, secret)
    try:
        if "mysql" in engine or "maria" in engine:
            conn = _mysql(secret)
            try:
                with conn.cursor() as cur:
                    cur.execute("SHOW GLOBAL STATUS WHERE Variable_name IN ('Threads_connected', 'Threads_running')")
                    rows = {row["Variable_name"]: row["Value"] for row in cur.fetchall()}
                active = rows.get("Threads_running")
                return {"active_connections": float(active) if active is not None else None, "cache_hit": None}
            finally:
                conn.close()
        conn = _postgres(secret)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE state = 'active') AS active_connections
                    FROM pg_stat_activity
                    WHERE pid <> pg_backend_pid()
                    """
                )
                activity = cur.fetchone() or {}
                cur.execute(
                    """
                    SELECT
                        CASE
                            WHEN COALESCE(SUM(blks_hit), 0) + COALESCE(SUM(blks_read), 0) = 0 THEN NULL
                            ELSE 100.0 * SUM(blks_hit) / (SUM(blks_hit) + SUM(blks_read))
                        END AS cache_hit
                    FROM pg_stat_database
                    WHERE datname NOT IN ('template0', 'template1')
                    """
                )
                cache = cur.fetchone() or {}
            active = activity.get("active_connections")
            hit = cache.get("cache_hit")
            return {
                "active_connections": float(active) if active is not None else None,
                "cache_hit": float(hit) if hit is not None else None,
            }
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("Cloud SQL activity failed: %s", type(exc).__name__)
        return {}


def overview(cluster: Any) -> Dict[str, Any]:
    from app.services.cloud_host_metrics import overview_rows, snapshot_for_cluster

    nodes = list(getattr(cluster, "nodes", None) or [])
    primary = next(
        (node for node in nodes if (getattr(node, "role", "") or "").lower() in ("primary", "master", "writer", "leader")),
        nodes[0] if nodes else None,
    )
    host = ""
    role = "primary"
    if primary is not None:
        host = getattr(primary, "hostname", None) or getattr(primary, "ip", None) or ""
        role = getattr(primary, "role", None) or "primary"
    snap = snapshot_for_cluster(cluster, host, role)
    if snap.get("status") != "ok" or not snap.get("identity"):
        return {
            "instances": [],
            "monitoring_type": "cloudwatch",
            "message": snap.get("message"),
        }
    activity = sql_activity(cluster)
    return {
        "instances": overview_rows(snap["identity"], activity.get("active_connections"), activity.get("cache_hit")),
        "monitoring_type": "cloudwatch",
        "message": snap.get("message"),
    }


def _empty_stats(cluster_id: str, message: Optional[str] = None) -> Dict[str, Any]:
    payload = {
        "cluster_id": cluster_id,
        "databases": [],
        "summary": {
            "total_databases": 0,
            "total_tables": 0,
            "total_rows": 0,
            "total_size_bytes": 0,
            "total_index_size_bytes": 0,
        },
        "monitoring_type": "cloud_sql",
    }
    if message:
        payload["error"] = message
    return payload


def _summarize(result: Dict[str, Any]) -> None:
    rows = result["databases"]
    result["summary"]["total_databases"] = len(rows)
    result["summary"]["total_tables"] = sum(int(row.get("table_count") or 0) for row in rows)
    result["summary"]["total_rows"] = sum(int(row.get("total_rows") or 0) for row in rows)
    result["summary"]["total_size_bytes"] = sum(int(row.get("size_bytes") or 0) for row in rows)
    result["summary"]["total_index_size_bytes"] = sum(int(row.get("index_size_bytes") or 0) for row in rows)


def database_stats(cluster: Any) -> Optional[Dict[str, Any]]:
    """Current database sizes. Replaces the SSH psql path for managed databases."""
    secret = _secret(cluster)
    if secret is None:
        return None
    cluster_id = str(cluster.id)
    engine = _engine(cluster, secret)
    try:
        if "mysql" in engine or "maria" in engine:
            return _mysql_stats(cluster_id, secret)
        return _postgres_stats(cluster_id, secret)
    except Exception as exc:
        logger.warning("Cloud database stats failed: %s", type(exc).__name__)
        return _empty_stats(cluster_id, "Could not read database sizes over TLS.")


def _postgres_stats(cluster_id: str, secret: Dict[str, Any]) -> Dict[str, Any]:
    result = _empty_stats(cluster_id)
    conn = _postgres(secret)
    names: List[str] = []
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT datname, pg_database_size(datname) AS size_bytes
                FROM pg_database
                WHERE datallowconn AND NOT datistemplate
                ORDER BY pg_database_size(datname) DESC
                """
            )
            listed = cur.fetchall()
        names = [row["datname"] for row in listed]
        sizes = {row["datname"]: int(row["size_bytes"] or 0) for row in listed}
    finally:
        conn.close()
    for name in names[:20]:
        row = {
            "database_name": name,
            "size_bytes": sizes.get(name, 0),
            "table_count": 0,
            "total_rows": 0,
            "index_size_bytes": 0,
        }
        try:
            db_conn = _postgres(secret, name)
            try:
                with db_conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT
                            COUNT(*) AS table_count,
                            COALESCE(SUM(n_live_tup), 0) AS total_rows,
                            COALESCE(SUM(pg_indexes_size(relid)), 0) AS index_size_bytes
                        FROM pg_stat_user_tables
                        WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
                        """
                    )
                    detail = cur.fetchone() or {}
                row["table_count"] = int(detail.get("table_count") or 0)
                row["total_rows"] = int(detail.get("total_rows") or 0)
                row["index_size_bytes"] = int(detail.get("index_size_bytes") or 0)
            finally:
                db_conn.close()
        except Exception:
            logger.warning("Cloud database size detail skipped for one database")
        result["databases"].append(row)
    _summarize(result)
    return result


def _mysql_stats(cluster_id: str, secret: Dict[str, Any]) -> Dict[str, Any]:
    result = _empty_stats(cluster_id)
    conn = _mysql(secret)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT table_schema AS database_name,
                       COALESCE(SUM(data_length + index_length), 0) AS size_bytes,
                       COUNT(DISTINCT table_name) AS table_count,
                       COALESCE(SUM(table_rows), 0) AS total_rows,
                       COALESCE(SUM(index_length), 0) AS index_size_bytes
                FROM information_schema.tables
                WHERE table_schema NOT IN ('mysql', 'information_schema', 'performance_schema', 'sys')
                GROUP BY table_schema
                ORDER BY size_bytes DESC
                """
            )
            for row in cur.fetchall():
                result["databases"].append({
                    "database_name": row["database_name"],
                    "size_bytes": int(row["size_bytes"] or 0),
                    "table_count": int(row["table_count"] or 0),
                    "total_rows": int(row["total_rows"] or 0),
                    "index_size_bytes": int(row["index_size_bytes"] or 0),
                })
    finally:
        conn.close()
    _summarize(result)
    return result


def database_variables(cluster: Any) -> Optional[Dict[str, Any]]:
    """pg_settings or SHOW GLOBAL VARIABLES. One node, the managed endpoint."""
    secret = _secret(cluster)
    if secret is None:
        return None
    from datetime import datetime, timezone

    engine = _engine(cluster, secret)
    host = secret.get("host")
    variables: List[Dict[str, Any]] = []
    try:
        if "mysql" in engine or "maria" in engine:
            conn = _mysql(secret)
            try:
                with conn.cursor() as cur:
                    cur.execute("SHOW GLOBAL VARIABLES")
                    for row in cur.fetchall():
                        name = row.get("Variable_name")
                        if not name:
                            continue
                        variables.append({
                            "name": name,
                            "display_name": name,
                            "value": row.get("Value"),
                            "unit": "",
                            "value_type": "string",
                            "category": "",
                            "description": "",
                        })
            finally:
                conn.close()
        else:
            conn = _postgres(secret)
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT name, setting, unit, short_desc, context
                        FROM pg_settings
                        ORDER BY name
                        """
                    )
                    for row in cur.fetchall():
                        variables.append({
                            "name": row["name"],
                            "display_name": row["name"],
                            "value": row["setting"],
                            "unit": row.get("unit") or "",
                            "value_type": "string",
                            "category": row.get("context") or "",
                            "description": row.get("short_desc") or "",
                        })
            finally:
                conn.close()
    except Exception as exc:
        logger.warning("Cloud database variables failed: %s", type(exc).__name__)
        return {
            "cluster_id": str(cluster.id),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "nodes": [],
            "error": "Could not read database settings over TLS.",
        }
    return {
        "cluster_id": str(cluster.id),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "monitoring_type": "cloud_sql",
        "nodes": [{
            "hostname": host,
            "ip": host,
            "instance": host,
            "variables": variables,
        }],
    }


def security_status(cluster: Any) -> Dict[str, Any]:
    """Read TLS and encryption posture. Does not change the instance or pg_hba."""
    secret = _secret(cluster)
    payload: Dict[str, Any] = {
        "tls": None,
        "force_ssl": None,
        "min_protocol": None,
        "password_encryption": None,
        "tls_sessions": None,
        "sessions": None,
        "storage_encrypted": None,
        "login_roles": None,
        "message": None,
    }
    if secret is None:
        payload["message"] = "Database credentials are not stored."
        return payload
    engine = _engine(cluster, secret)
    try:
        if "mysql" in engine or "maria" in engine:
            conn = _mysql(secret)
            try:
                with conn.cursor() as cur:
                    cur.execute("SHOW VARIABLES WHERE Variable_name IN ('have_ssl', 'require_secure_transport', 'tls_version')")
                    rows = {row["Variable_name"]: row["Value"] for row in cur.fetchall()}
                payload["tls"] = str(rows.get("have_ssl") or "").upper() == "YES"
                payload["force_ssl"] = str(rows.get("require_secure_transport") or "").upper() == "ON"
                payload["min_protocol"] = rows.get("tls_version")
            finally:
                conn.close()
        else:
            conn = _postgres(secret)
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT name, setting
                        FROM pg_settings
                        WHERE name IN ('ssl', 'rds.force_ssl', 'ssl_min_protocol_version', 'password_encryption')
                        """
                    )
                    settings = {row["name"]: row["setting"] for row in cur.fetchall()}
                    cur.execute(
                        """
                        SELECT
                            COUNT(*) FILTER (WHERE s.ssl) AS tls_sessions,
                            COUNT(*) AS sessions
                        FROM pg_stat_ssl s
                        JOIN pg_stat_activity a ON a.pid = s.pid
                        WHERE a.backend_type = 'client backend'
                          AND a.usename NOT LIKE 'rds%'
                        """
                    )
                    sessions = cur.fetchone() or {}
                    cur.execute(
                        """
                        SELECT COUNT(*) AS login_roles
                        FROM pg_roles
                        WHERE rolcanlogin
                          AND rolname NOT LIKE 'rds%'
                          AND rolname <> 'rdswriteforwarduser'
                        """
                    )
                    roles = cur.fetchone() or {}
                payload["tls"] = str(settings.get("ssl") or "").lower() == "on"
                force = settings.get("rds.force_ssl")
                payload["force_ssl"] = None if force is None else str(force) == "1"
                payload["min_protocol"] = settings.get("ssl_min_protocol_version")
                payload["password_encryption"] = settings.get("password_encryption")
                payload["tls_sessions"] = int(sessions.get("tls_sessions") or 0)
                payload["sessions"] = int(sessions.get("sessions") or 0)
                payload["login_roles"] = int(roles.get("login_roles") or 0)
            finally:
                conn.close()
    except Exception as exc:
        logger.warning("Cloud security status failed: %s", type(exc).__name__)
        payload["message"] = "Database security settings could not be read."
    try:
        from app.services.cloud_host_metrics import _api_secret, identity_for_cluster

        api_secret = _api_secret(cluster)
        if api_secret:
            identity = identity_for_cluster(cluster, str(secret["host"]), api_secret)
            payload["storage_encrypted"] = bool(identity.get("storage_encrypted"))
    except Exception as exc:
        logger.warning("Cloud storage encryption lookup failed: %s", type(exc).__name__)
    return payload


def sslmode_for_host(host: Optional[str]) -> Optional[str]:
    text = (host or "").lower()
    if any(part in text for part in ("rds.amazonaws.com", "googleapis.com", "database.windows.net", "database.azure.com")):
        return "require"
    return None


def postgres_tls(host: Optional[str]) -> Dict[str, str]:
    mode = sslmode_for_host(host)
    return {"sslmode": mode} if mode else {}


def mysql_tls(host: Optional[str]) -> Dict[str, Any]:
    if sslmode_for_host(host):
        return {"ssl": {"ssl": True}}
    return {}
