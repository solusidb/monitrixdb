"""
Query Analytics (QAN) sampler — PMM-style continuous digests.

Periodically snapshots:
  - PostgreSQL: pg_stat_statements
  - MySQL/MariaDB/Percona: performance_schema.events_statements_summary_by_digest
  - Redis/Valkey: INFO commandstats
  - ClickHouse: system.query_log (interval digests)
  - MongoDB: serverStatus opLatencies / opcounters / metrics.commands

Stores absolute counters + interval deltas for time-range QAN APIs.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote_plus, urlparse

from psycopg import connect
from psycopg.rows import dict_row
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import Cluster, Job, Node, QueryAnalyticsSample, gen_uuid

logger = logging.getLogger(__name__)

QAN_SAMPLE_LIMIT = int(os.getenv("QAN_SAMPLE_LIMIT", "100"))
QAN_RETENTION_DAYS = int(os.getenv("QAN_RETENTION_DAYS", "7"))

MYSQL_ENGINES = frozenset({"mysql", "mariadb", "percona"})


def _engine_family(engine: Optional[str]) -> Optional[str]:
    e = (engine or "").lower()
    if "postgres" in e or "timescale" in e:
        return "postgres"
    if e in MYSQL_ENGINES or "mysql" in e or "mariadb" in e or "percona" in e or "galera" in e:
        return "mysql"
    if e.startswith("redis") or e == "valkey":
        return "redis"
    if "clickhouse" in e:
        return "clickhouse"
    if "mongo" in e:
        return "mongodb"
    return None

SNAPSHOT_SQL = """
SELECT
    db.datname AS database,
    u.usename AS username,
    s.queryid,
    s.calls,
    s.total_exec_time,
    s.mean_exec_time,
    s.rows,
    s.shared_blks_hit,
    s.shared_blks_read,
    s.temp_blks_read,
    s.temp_blks_written,
    COALESCE(s.wal_bytes, 0) AS wal_bytes,
    LEFT(s.query, 2000) AS query
FROM pg_stat_statements s
JOIN pg_database db ON db.oid = s.dbid
LEFT JOIN pg_user u ON u.usesysid = s.userid
WHERE s.calls > 0
ORDER BY s.total_exec_time DESC
LIMIT %s
"""

# PG13+ without relying on wal_bytes
SNAPSHOT_SQL_NO_WAL = """
SELECT
    db.datname AS database,
    u.usename AS username,
    s.queryid,
    s.calls,
    s.total_exec_time,
    s.mean_exec_time,
    s.rows,
    s.shared_blks_hit,
    s.shared_blks_read,
    s.temp_blks_read,
    s.temp_blks_written,
    0::float8 AS wal_bytes,
    LEFT(s.query, 2000) AS query
FROM pg_stat_statements s
JOIN pg_database db ON db.oid = s.dbid
LEFT JOIN pg_user u ON u.usesysid = s.userid
WHERE s.calls > 0
ORDER BY s.total_exec_time DESC
LIMIT %s
"""

# PG12 and older (total_time / mean_time)
SNAPSHOT_SQL_LEGACY = """
SELECT
    db.datname AS database,
    u.usename AS username,
    s.queryid,
    s.calls,
    s.total_time AS total_exec_time,
    s.mean_time AS mean_exec_time,
    s.rows,
    s.shared_blks_hit,
    s.shared_blks_read,
    s.temp_blks_read,
    s.temp_blks_written,
    0::float8 AS wal_bytes,
    LEFT(s.query, 2000) AS query
FROM pg_stat_statements s
JOIN pg_database db ON db.oid = s.dbid
LEFT JOIN pg_user u ON u.usesysid = s.userid
WHERE s.calls > 0
ORDER BY s.total_time DESC
LIMIT %s
"""


def _parse_endpoint(value: Any) -> Tuple[Optional[str], Optional[int]]:
    if not value:
        return None, None
    if isinstance(value, dict):
        host = value.get("host") or value.get("ip") or value.get("hostname")
        port = value.get("port")
        try:
            return host, int(port) if port is not None else None
        except (TypeError, ValueError):
            return host, None
    text = str(value).strip()
    if not text:
        return None, None
    if "://" in text:
        text = text.split("://", 1)[1]
    if "/" in text:
        text = text.split("/", 1)[0]
    if ":" in text:
        host, port_s = text.rsplit(":", 1)
        try:
            return host, int(port_s)
        except ValueError:
            return host, None
    return text, None


def extract_primary_endpoint(cluster: Cluster) -> Tuple[Optional[str], Optional[int]]:
    endpoints = cluster.endpoints
    if endpoints:
        if isinstance(endpoints, str):
            try:
                endpoints = json.loads(endpoints)
            except json.JSONDecodeError:
                return _parse_endpoint(endpoints)
        if isinstance(endpoints, dict):
            for key in ("read_write", "primary", "write", "rw"):
                host, port = _parse_endpoint(endpoints.get(key))
                if host:
                    return host, port
    nodes = getattr(cluster, "nodes", None) or []
    primary = next(
        (n for n in nodes if (getattr(n, "role", "") or "").lower() in ("primary", "leader")),
        None,
    )
    for node in ([primary] if primary else list(nodes)):
        if not node:
            continue
        host = getattr(node, "ip", None) or getattr(node, "hostname", None)
        if not host:
            continue
        port = None
        labels = getattr(node, "labels", None)
        if isinstance(labels, dict):
            port = labels.get("port") or labels.get("server_port")
        try:
            return host, int(port) if port else None
        except (TypeError, ValueError):
            return host, None
    return None, None


def resolve_postgres_credentials(cluster: Cluster, db: Session) -> Tuple[str, str, str]:
    username = "postgres"
    password: Optional[str] = None
    database_name = "postgres"
    if isinstance(cluster.labels, dict):
        username = (
            cluster.labels.get("db_user")
            or cluster.labels.get("postgres_user", username)
            or username
        )
        database_name = (
            cluster.labels.get("postgres_database")
            or cluster.labels.get("database")
            or database_name
        )
    try:
        from .connection_manager import (
            load_cluster_db_secret,
            password_from_labels,
            allow_label_db_passwords,
        )

        secret = load_cluster_db_secret(cluster)
        if secret and secret.get("password"):
            password = str(secret["password"])
            username = secret.get("username") or username
            if secret.get("database"):
                database_name = secret.get("database") or database_name
        if not password:
            password = password_from_labels(cluster.labels, "postgres_password", "db_password")
        if not password and allow_label_db_passwords():
            job = (
                db.query(Job)
                .filter(Job.cluster_id == cluster.id, Job.type == "provision_cluster")
                .order_by(Job.started_at.desc().nullslast())
                .first()
            )
            if job and isinstance(job.payload, dict):
                node_config = job.payload.get("node_config") or {}
                username = node_config.get("db_user") or username
                password = node_config.get("db_password") or password
                database_name = (
                    node_config.get("db_name") or node_config.get("database") or database_name
                )
    except Exception:
        pass
    if not password:
        password = "postgres"
    return username, password, database_name or "postgres"


def _rows_from_pg_stat_statements(conn, limit: int) -> List[Dict[str, Any]]:
    conn.execute("SET application_name = 'dbone-qan-sampler'")
    ext = conn.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS exists"
    ).fetchone()
    if not ext or not ext.get("exists"):
        raise RuntimeError("pg_stat_statements extension is not installed")
    rows = None
    last_err: Optional[Exception] = None
    for sql in (SNAPSHOT_SQL, SNAPSHOT_SQL_NO_WAL, SNAPSHOT_SQL_LEGACY):
        try:
            rows = conn.execute(sql, (limit,)).fetchall()
            break
        except Exception as exc:
            last_err = exc
            try:
                conn.rollback()
            except Exception:
                pass
            continue
    if rows is None:
        raise RuntimeError(f"Failed to query pg_stat_statements: {last_err}")
    return _normalize_pg_rows(rows)


def _normalize_pg_rows(rows) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for row in rows:
        qid = row.get("queryid")
        if qid is None:
            continue
        out.append(
            {
                "queryid": str(qid),
                "database": row.get("database"),
                "username": row.get("username"),
                "query": row.get("query"),
                "calls": float(row.get("calls") or 0),
                "total_exec_time_ms": float(row.get("total_exec_time") or 0),
                "mean_exec_time_ms": float(row.get("mean_exec_time") or 0),
                "rows": float(row.get("rows") or 0),
                "shared_blks_hit": float(row.get("shared_blks_hit") or 0),
                "shared_blks_read": float(row.get("shared_blks_read") or 0),
                "temp_blks_read": float(row.get("temp_blks_read") or 0),
                "temp_blks_written": float(row.get("temp_blks_written") or 0),
                "wal_bytes": float(row.get("wal_bytes") or 0),
            }
        )
    return out


def fetch_pg_stat_statements_cloud(conn_string: str, limit: int = QAN_SAMPLE_LIMIT) -> List[Dict[str, Any]]:
    """Read pg_stat_statements through the stored cloud URL (TLS, imported database)."""
    import time

    from .connection_manager import open_postgres

    limit = max(1, min(int(limit), 500))
    last_exc: Optional[Exception] = None
    conn = None
    for attempt in range(1, 4):
        try:
            conn = open_postgres(conn_string, dbname=None, connect_timeout=25, autocommit=True)
            break
        except Exception as exc:
            last_exc = exc
            if attempt < 3:
                time.sleep(min(2 * attempt, 5))
    if conn is None:
        raise RuntimeError(f"Cloud PostgreSQL connection failed: {last_exc}") from last_exc
    try:
        # Best-effort create so QAN works after preload is already set on Aurora.
        try:
            ext = conn.execute(
                "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS exists"
            ).fetchone()
            if not ext or not ext.get("exists"):
                conn.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
        except Exception as ext_exc:
            logger.info("QAN could not auto-create pg_stat_statements: %s", ext_exc)
        return _rows_from_pg_stat_statements(conn, limit)
    finally:
        conn.close()


def fetch_pg_stat_statements(
    host: str,
    port: int,
    username: str,
    password: str,
    database_name: str,
    limit: int = QAN_SAMPLE_LIMIT,
) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 500))
    with connect(
        host=host,
        port=port,
        user=username,
        password=password,
        dbname=database_name,
        connect_timeout=8,
        row_factory=dict_row,
        autocommit=True,
    ) as conn:
        return _rows_from_pg_stat_statements(conn, limit)


def _latest_samples_by_queryid(
    db: Session, cluster_id: str
) -> Dict[str, QueryAnalyticsSample]:
    """Return most recent sample per queryid for a cluster."""
    # Subquery: max captured_at per queryid
    subq = (
        db.query(
            QueryAnalyticsSample.queryid.label("queryid"),
            func.max(QueryAnalyticsSample.captured_at).label("max_at"),
        )
        .filter(QueryAnalyticsSample.cluster_id == cluster_id)
        .group_by(QueryAnalyticsSample.queryid)
        .subquery()
    )
    rows = (
        db.query(QueryAnalyticsSample)
        .join(
            subq,
            (QueryAnalyticsSample.queryid == subq.c.queryid)
            & (QueryAnalyticsSample.captured_at == subq.c.max_at)
            & (QueryAnalyticsSample.cluster_id == cluster_id),
        )
        .all()
    )
    return {r.queryid: r for r in rows}


def _compute_deltas(
    prev: Optional[QueryAnalyticsSample],
    current: Dict[str, Any],
    captured_at: datetime,
) -> Dict[str, Optional[float]]:
    if prev is None:
        # First observation for this digest: expose absolute counters as the
        # interval delta so digests appear in QAN immediately (e.g. after
        # sampler downtime or a new workload), instead of waiting for a
        # second sample with a non-zero increase.
        return {
            "delta_calls": float(current.get("calls") or 0),
            "delta_total_exec_time_ms": float(current.get("total_exec_time_ms") or 0),
            "delta_rows": float(current.get("rows") or 0),
            "delta_shared_blks_hit": float(current.get("shared_blks_hit") or 0),
            "delta_shared_blks_read": float(current.get("shared_blks_read") or 0),
            "delta_temp_blks_written": float(current.get("temp_blks_written") or 0),
            "delta_wal_bytes": float(current.get("wal_bytes") or 0),
            "interval_seconds": None,
        }
    # Stats reset: counters went backwards
    if current["calls"] < (prev.calls or 0):
        return {
            "delta_calls": current["calls"],
            "delta_total_exec_time_ms": current["total_exec_time_ms"],
            "delta_rows": current["rows"],
            "delta_shared_blks_hit": current["shared_blks_hit"],
            "delta_shared_blks_read": current["shared_blks_read"],
            "delta_temp_blks_written": current["temp_blks_written"],
            "delta_wal_bytes": current["wal_bytes"],
            "interval_seconds": (
                (captured_at - prev.captured_at).total_seconds()
                if prev.captured_at
                else None
            ),
        }
    interval = None
    if prev.captured_at:
        prev_at = prev.captured_at
        if prev_at.tzinfo is None:
            prev_at = prev_at.replace(tzinfo=timezone.utc)
        interval = (captured_at - prev_at).total_seconds()
    return {
        "delta_calls": current["calls"] - (prev.calls or 0),
        "delta_total_exec_time_ms": current["total_exec_time_ms"] - (prev.total_exec_time_ms or 0),
        "delta_rows": current["rows"] - (prev.rows or 0),
        "delta_shared_blks_hit": current["shared_blks_hit"] - (prev.shared_blks_hit or 0),
        "delta_shared_blks_read": current["shared_blks_read"] - (prev.shared_blks_read or 0),
        "delta_temp_blks_written": current["temp_blks_written"] - (prev.temp_blks_written or 0),
        "delta_wal_bytes": current["wal_bytes"] - (prev.wal_bytes or 0),
        "interval_seconds": interval,
    }


MYSQL_DIGEST_SQL = """
SELECT
    DIGEST_TEXT AS query,
    DIGEST AS queryid,
    COUNT_STAR AS calls,
    SUM_TIMER_WAIT / 1000000000 AS total_exec_time_ms,
    AVG_TIMER_WAIT / 1000000000 AS mean_exec_time_ms,
    SUM_ROWS_EXAMINED AS rows_count,
    SUM_NO_INDEX_USED AS no_index_used,
    SUM_SELECT_FULL_JOIN AS full_joins,
    SCHEMA_NAME AS db_name
FROM performance_schema.events_statements_summary_by_digest
WHERE DIGEST_TEXT IS NOT NULL
  AND DIGEST_TEXT != ''
  AND COUNT_STAR > 0
ORDER BY SUM_TIMER_WAIT DESC
LIMIT %s
"""


def resolve_mysql_connection(
    cluster: Cluster, db: Session
) -> Tuple[Optional[str], int, str, str, str]:
    """Return (host, port, user, password, database) for MySQL QAN sampling."""
    if not getattr(cluster, "nodes", None):
        cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()

    primary = next(
        (
            n
            for n in (cluster.nodes or [])
            if (getattr(n, "role", "") or "").lower() in ("primary", "leader", "master")
        ),
        None,
    )
    if not primary and cluster.nodes:
        primary = cluster.nodes[0]
    if not primary or not primary.ip:
        host, port = extract_primary_endpoint(cluster)
        if not host:
            return None, 3306, "", "", "mysql"
        # Fall through with labels-based creds
        username, password, database_name = "root", "", "mysql"
        try:
            from .connection_manager import load_cluster_db_secret, password_from_labels

            secret = load_cluster_db_secret(cluster)
            if secret and secret.get("password"):
                password = str(secret["password"])
                username = secret.get("username") or username
                if secret.get("database"):
                    database_name = secret.get("database") or database_name
            if isinstance(cluster.labels, dict):
                username = (
                    cluster.labels.get("mysql_user")
                    or cluster.labels.get("mysql_monitoring_user")
                    or username
                )
                database_name = cluster.labels.get("mysql_database") or database_name
                if not password:
                    password = password_from_labels(
                        cluster.labels,
                        "mysql_password",
                        "mysql_root_password",
                        "mysql_monitoring_password",
                        "db_password",
                    ) or ""
        except Exception:
            pass
        return host, int(port or 3306), username, password or "", database_name

    try:
        from ..services.connection_manager import get_cluster_connection_string

        conn_string = get_cluster_connection_string(
            cluster, primary, "mysql", db, use_monitoring_user=True
        )
        if not conn_string:
            conn_string = get_cluster_connection_string(
                cluster, primary, "mysql", db, use_monitoring_user=False
            )
    except Exception as exc:
        logger.debug("MySQL connection_manager failed: %s", exc)
        conn_string = None

    if conn_string:
        parsed = urlparse(conn_string.replace("mysql+pymysql://", "mysql://"))
        return (
            primary.ip or parsed.hostname,
            int(parsed.port or 3306),
            unquote_plus(parsed.username) if parsed.username else "root",
            unquote_plus(parsed.password) if parsed.password else "",
            (parsed.path or "/mysql").lstrip("/") or "mysql",
        )

    username, password, database_name = "root", "", "mysql"
    try:
        from .connection_manager import load_cluster_db_secret, password_from_labels

        secret = load_cluster_db_secret(cluster)
        if secret and secret.get("password"):
            password = str(secret["password"])
            username = secret.get("username") or username
            if secret.get("database"):
                database_name = secret.get("database") or database_name
        if isinstance(cluster.labels, dict):
            username = cluster.labels.get("mysql_user") or username
            database_name = cluster.labels.get("mysql_database") or database_name
            if not password:
                password = password_from_labels(
                    cluster.labels,
                    "mysql_password",
                    "mysql_root_password",
                    "db_password",
                ) or ""
    except Exception:
        pass
    return primary.ip, 3306, username, password or "", database_name


def fetch_mysql_digests(
    host: str,
    port: int,
    username: str,
    password: str,
    database_name: str,
    limit: int = QAN_SAMPLE_LIMIT,
) -> List[Dict[str, Any]]:
    import pymysql

    limit = max(1, min(int(limit), 500))
    tls_kwargs: Dict[str, Any] = {}
    try:
        from .cloud_sql import mysql_tls

        tls_kwargs = mysql_tls(host) or {}
    except Exception:
        tls_kwargs = {}
    conn = pymysql.connect(
        host=host,
        port=int(port),
        user=username,
        password=password,
        database=database_name or "mysql",
        connect_timeout=8,
        read_timeout=30,
        write_timeout=30,
        cursorclass=pymysql.cursors.DictCursor,
        **tls_kwargs,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
            row = cur.fetchone()
            value = (row or {}).get("Value") or (row or {}).get("value") or ""
            if str(value).upper() != "ON":
                raise RuntimeError("performance_schema is not enabled")
            cur.execute(MYSQL_DIGEST_SQL, (limit,))
            rows = cur.fetchall() or []
    finally:
        conn.close()

    out: List[Dict[str, Any]] = []
    for row in rows:
        qid = row.get("queryid")
        query_text = row.get("query") or ""
        if not qid:
            qid = hashlib.md5(query_text.encode("utf-8", errors="ignore")).hexdigest()
        # DIGEST can be longer than 64 in some builds — keep stable prefix
        qid_str = str(qid)[:64]
        out.append(
            {
                "queryid": qid_str,
                "database": row.get("db_name"),
                "username": None,
                "query": (query_text[:2000] if query_text else None),
                "calls": float(row.get("calls") or 0),
                # TIMER_WAIT / 1e9 → milliseconds (picoseconds → ms)
                "total_exec_time_ms": float(row.get("total_exec_time_ms") or 0),
                "mean_exec_time_ms": float(row.get("mean_exec_time_ms") or 0),
                "rows": float(row.get("rows_count") or 0),
                # Block/WAL fields are Postgres-oriented; keep zero for MySQL digests
                "shared_blks_hit": 0.0,
                "shared_blks_read": 0.0,
                "temp_blks_read": 0.0,
                "temp_blks_written": 0.0,
                "wal_bytes": 0.0,
            }
        )
    return out


def _empty_io_fields() -> Dict[str, float]:
    return {
        "shared_blks_hit": 0.0,
        "shared_blks_read": 0.0,
        "temp_blks_read": 0.0,
        "temp_blks_written": 0.0,
        "wal_bytes": 0.0,
    }


def resolve_redis_connection(
    cluster: Cluster, db: Session
) -> Tuple[Optional[str], int, Optional[str]]:
    """Return (host, port, password) for Redis QAN sampling."""
    if not getattr(cluster, "nodes", None):
        cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    primary = next(
        (
            n
            for n in (cluster.nodes or [])
            if (getattr(n, "role", "") or "").lower()
            in ("primary", "master", "leader")
        ),
        None,
    )
    if not primary and cluster.nodes:
        primary = cluster.nodes[0]
    host, port = extract_primary_endpoint(cluster)
    if primary and primary.ip:
        host = primary.ip
        labels = primary.labels if isinstance(primary.labels, dict) else {}
        try:
            port = int(labels.get("port") or labels.get("redis_port") or port or 6379)
        except (TypeError, ValueError):
            port = int(port or 6379)
    else:
        port = int(port or 6379)
    password = None
    if isinstance(cluster.labels, dict):
        password = cluster.labels.get("redis_password")
    if not password and primary and isinstance(primary.labels, dict):
        password = primary.labels.get("redis_password")
    if not password:
        try:
            from ..routers.clusters import _get_redis_password

            password = _get_redis_password(cluster, db)
        except Exception:
            pass
    return host, port, password


def fetch_redis_commandstats(
    host: str,
    port: int,
    password: Optional[str],
    limit: int = QAN_SAMPLE_LIMIT,
) -> List[Dict[str, Any]]:
    import redis as redis_lib

    limit = max(1, min(int(limit), 500))
    client = redis_lib.Redis(
        host=host,
        port=int(port),
        password=password or None,
        socket_connect_timeout=8,
        socket_timeout=15,
        decode_responses=True,
    )
    try:
        info = client.info("commandstats")
    finally:
        try:
            client.close()
        except Exception:
            pass

    rows: List[Dict[str, Any]] = []
    for key, stats in (info or {}).items():
        # redis-py may return cmdstat_get or just get depending on version
        cmd = str(key)
        if cmd.startswith("cmdstat_"):
            cmd = cmd[len("cmdstat_") :]
        if not isinstance(stats, dict):
            continue
        calls = float(stats.get("calls") or 0)
        usec = float(stats.get("usec") or 0)
        if calls <= 0:
            continue
        total_ms = usec / 1000.0
        mean_ms = total_ms / calls if calls else 0.0
        rows.append(
            {
                "queryid": cmd[:64],
                "query": f"CMD {cmd}",
                "database": None,
                "username": None,
                "calls": calls,
                "total_exec_time_ms": total_ms,
                "mean_exec_time_ms": mean_ms,
                "rows": 0.0,
                **_empty_io_fields(),
            }
        )
    rows.sort(key=lambda r: r["total_exec_time_ms"], reverse=True)
    return rows[:limit]


def resolve_clickhouse_connection(
    cluster: Cluster, db: Session
) -> Tuple[Optional[str], int, str, str]:
    """Return (host, http_port, user, password) for ClickHouse HTTP QAN."""
    if not getattr(cluster, "nodes", None):
        cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    primary = next(
        (
            n
            for n in (cluster.nodes or [])
            if (getattr(n, "role", "") or "").lower() in ("primary", "leader")
        ),
        None,
    )
    if not primary and cluster.nodes:
        primary = cluster.nodes[0]
    host = primary.ip if primary else None
    port = 8123
    if primary and isinstance(primary.labels, dict):
        try:
            port = int(primary.labels.get("http_port") or primary.labels.get("port") or 8123)
            # Avoid using native 9000 as HTTP
            if port == 9000:
                port = 8123
        except (TypeError, ValueError):
            port = 8123
    if not host:
        h, p = extract_primary_endpoint(cluster)
        host = h
        if p and int(p) != 9000:
            port = int(p)

    user, password = "default", ""
    if isinstance(cluster.labels, dict):
        user = cluster.labels.get("db_user") or cluster.labels.get("clickhouse_user") or user
        password = (
            cluster.labels.get("db_password")
            or cluster.labels.get("clickhouse_password")
            or password
        )
    if primary:
        try:
            from ..services.connection_manager import get_cluster_connection_string

            conn = get_cluster_connection_string(
                cluster, primary, "clickhouse", db, use_monitoring_user=False
            )
            if conn:
                parsed = urlparse(conn)
                if parsed.hostname:
                    host = primary.ip or parsed.hostname
                if parsed.port and parsed.port != 9000:
                    port = int(parsed.port)
                if parsed.username:
                    user = unquote_plus(parsed.username)
                if parsed.password is not None:
                    password = unquote_plus(parsed.password)
        except Exception as exc:
            logger.debug("ClickHouse connection_manager fallback: %s", exc)
    return host, port, user, password or ""


def fetch_clickhouse_query_log_digests(
    host: str,
    port: int,
    username: str,
    password: str,
    limit: int = QAN_SAMPLE_LIMIT,
    window_seconds: int = 120,
) -> List[Dict[str, Any]]:
    """
    Aggregate system.query_log over a short window.
    Returns statements with precomputed interval deltas (_deltas).
    """
    import httpx

    limit = max(1, min(int(limit), 500))
    window_seconds = max(60, min(int(window_seconds), 600))
    sql = f"""
SELECT
  hex(sipHash64(query)) AS queryid,
  any(query) AS query,
  count() AS calls,
  sum(query_duration_ms) AS total_exec_time_ms,
  avg(query_duration_ms) AS mean_exec_time_ms,
  sum(read_rows) AS rows,
  any(user) AS username,
  any(current_database) AS database
FROM system.query_log
WHERE type = 'QueryFinish'
  AND event_time >= now() - INTERVAL {window_seconds} SECOND
  AND positionCaseInsensitive(query, 'system.query_log') = 0
GROUP BY queryid
ORDER BY total_exec_time_ms DESC
LIMIT {limit}
FORMAT JSON
""".strip()
    url = f"http://{host}:{int(port)}/"
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            url,
            params={"database": "system"},
            content=sql,
            auth=(username, password) if password else (username, ""),
            headers={"Content-Type": "text/plain"},
        )
        resp.raise_for_status()
        payload = resp.json()

    data_rows = payload.get("data") or []
    out: List[Dict[str, Any]] = []
    for row in data_rows:
        qid = str(row.get("queryid") or "")[:64]
        if not qid:
            continue
        calls = float(row.get("calls") or 0)
        total_ms = float(row.get("total_exec_time_ms") or 0)
        mean_ms = float(row.get("mean_exec_time_ms") or 0)
        query_text = row.get("query") or ""
        if isinstance(query_text, str) and len(query_text) > 2000:
            query_text = query_text[:2000]
        out.append(
            {
                "queryid": qid,
                "query": query_text,
                "database": row.get("database"),
                "username": row.get("username"),
                "calls": calls,
                "total_exec_time_ms": total_ms,
                "mean_exec_time_ms": mean_ms,
                "rows": float(row.get("rows") or 0),
                **_empty_io_fields(),
                "_deltas": {
                    "delta_calls": calls,
                    "delta_total_exec_time_ms": total_ms,
                    "delta_rows": float(row.get("rows") or 0),
                    "delta_shared_blks_hit": None,
                    "delta_shared_blks_read": None,
                    "delta_temp_blks_written": None,
                    "delta_wal_bytes": None,
                    "interval_seconds": float(window_seconds),
                },
            }
        )
    return out


def resolve_mongodb_connection(
    cluster: Cluster, db: Session
) -> Tuple[Optional[str], int, str, str, str]:
    """Return (host, port, username, password, auth_db) for MongoDB QAN."""
    if not getattr(cluster, "nodes", None):
        cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    try:
        from ..routers.clusters import (
            _get_mongodb_primary_host_port,
            _resolve_mongodb_auth_context,
        )

        host, port = _get_mongodb_primary_host_port(cluster)
        auth = _resolve_mongodb_auth_context(cluster, db)
        return (
            host,
            int(port or 27017),
            auth.get("username") or "admin",
            auth.get("password") or "",
            auth.get("auth_db") or "admin",
        )
    except Exception as exc:
        logger.debug("MongoDB endpoint resolve failed: %s", exc)
        host, port = extract_primary_endpoint(cluster)
        user, password, auth_db = "admin", "", "admin"
        if isinstance(cluster.labels, dict):
            user = cluster.labels.get("mongodb_user") or cluster.labels.get("db_user") or user
            password = (
                cluster.labels.get("mongodb_password")
                or cluster.labels.get("db_password")
                or password
            )
            auth_db = cluster.labels.get("mongodb_auth_db") or auth_db
        return host, int(port or 27017), user, password or "", auth_db


def fetch_mongodb_serverstatus_digests(
    host: str,
    port: int,
    username: str,
    password: str,
    auth_db: str = "admin",
    limit: int = QAN_SAMPLE_LIMIT,
) -> List[Dict[str, Any]]:
    """
    Build digests from serverStatus cumulative counters:
      - opLatencies (reads/writes/commands) → latency + ops
      - opcounters → operation counts
      - metrics.commands → per-command totals when present
    """
    from pymongo import MongoClient

    limit = max(1, min(int(limit), 500))
    uri_kwargs: Dict[str, Any] = {
        "host": host,
        "port": int(port),
        "serverSelectionTimeoutMS": 8000,
        "connectTimeoutMS": 8000,
        "socketTimeoutMS": 15000,
    }
    if password:
        uri_kwargs.update(
            {
                "username": username or "admin",
                "password": password,
                "authSource": auth_db or "admin",
            }
        )

    client = MongoClient(**uri_kwargs)
    try:
        status = client.admin.command("serverStatus")
    finally:
        client.close()

    rows: List[Dict[str, Any]] = []

    # opLatencies: latency is cumulative microseconds, ops is cumulative count
    op_latencies = status.get("opLatencies") or {}
    for name, bucket in op_latencies.items():
        if not isinstance(bucket, dict):
            continue
        ops = float(bucket.get("ops") or 0)
        latency_us = float(bucket.get("latency") or 0)
        if ops <= 0 and latency_us <= 0:
            continue
        total_ms = latency_us / 1000.0
        mean_ms = (total_ms / ops) if ops > 0 else 0.0
        qid = f"latency:{name}"[:64]
        rows.append(
            {
                "queryid": qid,
                "query": f"opLatencies.{name}",
                "database": None,
                "username": None,
                "calls": ops,
                "total_exec_time_ms": total_ms,
                "mean_exec_time_ms": mean_ms,
                "rows": 0.0,
                **_empty_io_fields(),
            }
        )

    opcounters = status.get("opcounters") or {}
    for name, count in opcounters.items():
        try:
            calls = float(count or 0)
        except (TypeError, ValueError):
            continue
        if calls <= 0:
            continue
        qid = f"op:{name}"[:64]
        rows.append(
            {
                "queryid": qid,
                "query": f"opcounters.{name}",
                "database": None,
                "username": None,
                "calls": calls,
                # No latency in opcounters — keep time 0; load sort uses calls via order_by
                "total_exec_time_ms": 0.0,
                "mean_exec_time_ms": 0.0,
                "rows": 0.0,
                **_empty_io_fields(),
            }
        )

    metrics = status.get("metrics") or {}
    commands = metrics.get("commands") if isinstance(metrics, dict) else None
    if isinstance(commands, dict):
        for name, stats in commands.items():
            if not isinstance(stats, dict):
                continue
            # Prefer failed+total style; some builds only have total
            total = float(stats.get("total") or stats.get("calls") or 0)
            if total <= 0:
                continue
            failed = float(stats.get("failed") or 0)
            qid = f"cmd:{name}"[:64]
            rows.append(
                {
                    "queryid": qid,
                    "query": f"metrics.commands.{name}",
                    "database": None,
                    "username": None,
                    "calls": total,
                    "total_exec_time_ms": 0.0,
                    "mean_exec_time_ms": 0.0,
                    "rows": failed,  # reuse rows field for failed count
                    **_empty_io_fields(),
                }
            )

    # Prefer latency digests first, then by calls
    rows.sort(
        key=lambda r: (r["total_exec_time_ms"], r["calls"]),
        reverse=True,
    )
    return rows[:limit]


def _persist_statements(
    db: Session,
    cluster_id: str,
    statements: List[Dict[str, Any]],
    captured_at: datetime,
) -> int:
    prev_map = _latest_samples_by_queryid(db, cluster_id)
    samples: List[QueryAnalyticsSample] = []
    for stmt in statements:
        pre = stmt.get("_deltas")
        if isinstance(pre, dict):
            # ClickHouse-style interval aggregates: build synthetic cumulative abs
            prev = prev_map.get(stmt["queryid"])
            abs_calls = float(stmt["calls"]) + float(prev.calls or 0) if prev else float(stmt["calls"])
            abs_time = (
                float(stmt["total_exec_time_ms"]) + float(prev.total_exec_time_ms or 0)
                if prev
                else float(stmt["total_exec_time_ms"])
            )
            abs_rows = float(stmt["rows"]) + float(prev.rows or 0) if prev else float(stmt["rows"])
            stmt = {
                **stmt,
                "calls": abs_calls,
                "total_exec_time_ms": abs_time,
                "rows": abs_rows,
            }
            deltas = {
                "delta_calls": pre.get("delta_calls"),
                "delta_total_exec_time_ms": pre.get("delta_total_exec_time_ms"),
                "delta_rows": pre.get("delta_rows"),
                "delta_shared_blks_hit": pre.get("delta_shared_blks_hit"),
                "delta_shared_blks_read": pre.get("delta_shared_blks_read"),
                "delta_temp_blks_written": pre.get("delta_temp_blks_written"),
                "delta_wal_bytes": pre.get("delta_wal_bytes"),
                "interval_seconds": pre.get("interval_seconds"),
            }
        else:
            deltas = _compute_deltas(prev_map.get(stmt["queryid"]), stmt, captured_at)
        samples.append(
            QueryAnalyticsSample(
                id=gen_uuid(),
                cluster_id=cluster_id,
                captured_at=captured_at,
                queryid=stmt["queryid"],
                query_text=stmt.get("query"),
                database=stmt.get("database"),
                username=stmt.get("username"),
                calls=stmt["calls"],
                total_exec_time_ms=stmt["total_exec_time_ms"],
                mean_exec_time_ms=stmt["mean_exec_time_ms"],
                rows=stmt["rows"],
                shared_blks_hit=stmt.get("shared_blks_hit") or 0,
                shared_blks_read=stmt.get("shared_blks_read") or 0,
                temp_blks_read=stmt.get("temp_blks_read") or 0,
                temp_blks_written=stmt.get("temp_blks_written") or 0,
                wal_bytes=stmt.get("wal_bytes") or 0,
                **deltas,
            )
        )
    if samples:
        db.bulk_save_objects(samples)
        db.commit()
    return len(samples)


def sample_cluster(db: Session, cluster: Cluster, limit: int = QAN_SAMPLE_LIMIT) -> Dict[str, Any]:
    """Fetch engine digests and persist one QAN sample batch for a cluster."""
    family = _engine_family(cluster.engine)
    if family is None:
        return {"cluster_id": str(cluster.id), "skipped": True, "reason": "unsupported_engine"}

    if not getattr(cluster, "nodes", None):
        cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()

    captured_at = datetime.now(timezone.utc)
    host: Optional[str] = None

    try:
        if family == "postgres":
            labels = cluster.labels if isinstance(cluster.labels, dict) else {}
            if labels.get("cluster_type") == "cloud_managed":
                from .connection_manager import get_cluster_connection_string

                primary = next(
                    (
                        n
                        for n in (cluster.nodes or [])
                        if (getattr(n, "role", "") or "").lower() in ("primary", "leader", "master")
                    ),
                    None,
                )
                conn_string = get_cluster_connection_string(cluster, primary, "postgres", db)
                if not conn_string:
                    return {"cluster_id": str(cluster.id), "skipped": True, "reason": "no_credentials"}
                statements = fetch_pg_stat_statements_cloud(conn_string, limit=limit)
                host = "cloud"
            else:
                host, port = extract_primary_endpoint(cluster)
                if not host:
                    return {"cluster_id": str(cluster.id), "skipped": True, "reason": "no_endpoint"}
                username, password, database_name = resolve_postgres_credentials(cluster, db)
                statements = fetch_pg_stat_statements(
                    host, int(port or 5432), username, password, database_name, limit=limit
                )
        elif family == "mysql":
            host, port, username, password, database_name = resolve_mysql_connection(cluster, db)
            if not host:
                return {"cluster_id": str(cluster.id), "skipped": True, "reason": "no_endpoint"}
            statements = fetch_mysql_digests(
                host, int(port or 3306), username, password, database_name, limit=limit
            )
        elif family == "redis":
            host, port, password = resolve_redis_connection(cluster, db)
            if not host:
                return {"cluster_id": str(cluster.id), "skipped": True, "reason": "no_endpoint"}
            statements = fetch_redis_commandstats(host, int(port or 6379), password, limit=limit)
        elif family == "mongodb":
            host, port, username, password, auth_db = resolve_mongodb_connection(cluster, db)
            if not host:
                return {"cluster_id": str(cluster.id), "skipped": True, "reason": "no_endpoint"}
            statements = fetch_mongodb_serverstatus_digests(
                host, int(port or 27017), username, password, auth_db, limit=limit
            )
        else:  # clickhouse
            host, port, username, password = resolve_clickhouse_connection(cluster, db)
            if not host:
                return {"cluster_id": str(cluster.id), "skipped": True, "reason": "no_endpoint"}
            statements = fetch_clickhouse_query_log_digests(
                host, int(port or 8123), username, password, limit=limit
            )
    except Exception as exc:
        logger.warning("QAN sample failed for cluster %s (%s): %s", cluster.id, family, exc)
        return {"cluster_id": str(cluster.id), "engine": family, "error": str(exc), "sampled": 0}

    sampled = _persist_statements(db, str(cluster.id), statements, captured_at)
    return {
        "cluster_id": str(cluster.id),
        "engine": family,
        "captured_at": captured_at.isoformat(),
        "sampled": sampled,
        "host": host,
    }


def sample_all_ready_postgres_clusters(db: Session) -> Dict[str, Any]:
    """Backward-compatible alias — samples Postgres + MySQL ready clusters."""
    return sample_all_ready_clusters(db)


def sample_all_ready_clusters(db: Session) -> Dict[str, Any]:
    clusters = (
        db.query(Cluster)
        .filter(Cluster.status.in_(["ready", "degraded", "warning"]))
        .all()
    )
    results = []
    for cluster in clusters:
        if _engine_family(cluster.engine) is None:
            continue
        results.append(sample_cluster(db, cluster))
    return {
        "clusters_considered": len(results),
        "results": results,
    }


def cleanup_old_samples(db: Session, retention_days: int = QAN_RETENTION_DAYS) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, retention_days))
    deleted = (
        db.query(QueryAnalyticsSample)
        .filter(QueryAnalyticsSample.captured_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return int(deleted or 0)


def aggregate_qan(
    db: Session,
    cluster_id: str,
    from_ts: datetime,
    to_ts: datetime,
    limit: int = 50,
    order_by: str = "load",
    database: Optional[str] = None,
    order_dir: str = "desc",
) -> Dict[str, Any]:
    """Aggregate interval deltas over a time range (PMM QAN digests view)."""
    q = db.query(QueryAnalyticsSample).filter(
        QueryAnalyticsSample.cluster_id == cluster_id,
        QueryAnalyticsSample.captured_at >= from_ts,
        QueryAnalyticsSample.captured_at <= to_ts,
        QueryAnalyticsSample.delta_calls.isnot(None),
    )
    if database:
        q = q.filter(QueryAnalyticsSample.database == database)

    rows = q.all()
    by_qid: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        bucket = by_qid.setdefault(
            r.queryid,
            {
                "queryid": r.queryid,
                "query": r.query_text,
                "database": r.database,
                "username": r.username,
                "calls": 0.0,
                "total_exec_time_ms": 0.0,
                "rows": 0.0,
                "shared_blks_hit": 0.0,
                "shared_blks_read": 0.0,
                "temp_blks_written": 0.0,
                "wal_bytes": 0.0,
                "sample_count": 0,
                "first_seen": r.captured_at,
                "last_seen": r.captured_at,
            },
        )
        bucket["calls"] += float(r.delta_calls or 0)
        bucket["total_exec_time_ms"] += float(r.delta_total_exec_time_ms or 0)
        bucket["rows"] += float(r.delta_rows or 0)
        bucket["shared_blks_hit"] += float(r.delta_shared_blks_hit or 0)
        bucket["shared_blks_read"] += float(r.delta_shared_blks_read or 0)
        bucket["temp_blks_written"] += float(r.delta_temp_blks_written or 0)
        bucket["wal_bytes"] += float(r.delta_wal_bytes or 0)
        bucket["sample_count"] += 1
        if r.query_text:
            bucket["query"] = r.query_text
        if r.database:
            bucket["database"] = r.database
        if r.username:
            bucket["username"] = r.username
        if r.captured_at and (bucket["first_seen"] is None or r.captured_at < bucket["first_seen"]):
            bucket["first_seen"] = r.captured_at
        if r.captured_at and (bucket["last_seen"] is None or r.captured_at > bucket["last_seen"]):
            bucket["last_seen"] = r.captured_at

    digests = list(by_qid.values())
    total_load = sum(d["total_exec_time_ms"] for d in digests) or 0.0
    for d in digests:
        calls = d["calls"]
        d["mean_exec_time_ms"] = (d["total_exec_time_ms"] / calls) if calls > 0 else 0.0
        d["load_pct"] = (d["total_exec_time_ms"] / total_load * 100.0) if total_load > 0 else 0.0
        hit = d["shared_blks_hit"]
        read = d["shared_blks_read"]
        d["cache_hit_ratio"] = (hit / (hit + read)) if (hit + read) > 0 else None
        if d["first_seen"]:
            d["first_seen"] = d["first_seen"].isoformat()
        if d["last_seen"]:
            d["last_seen"] = d["last_seen"].isoformat()

    order_key = {
        "load": "total_exec_time_ms",
        "total_time": "total_exec_time_ms",
        "calls": "calls",
        "latency": "mean_exec_time_ms",
        "rows": "rows",
        "wal": "wal_bytes",
        "query": "query",
        "database": "database",
        "cache": "cache_hit_ratio",
    }.get(order_by, "total_exec_time_ms")
    ascending = (order_dir or "desc").lower() == "asc"

    def _sort_key(item: Dict[str, Any]):
        val = item.get(order_key)
        # Always push missing values to the end (tuple first element).
        if order_key in ("query", "database"):
            text = ("" if val is None else str(val)).lower()
            empty = not text
            # Invert text order when descending without flipping the "empty" flag.
            return (empty, text if ascending else tuple(-ord(c) for c in text[:200]))
        if val is None:
            return (1, 0.0)
        try:
            num = float(val)
        except (TypeError, ValueError):
            num = 0.0
        return (0, num if ascending else -num)

    digests.sort(key=_sort_key)

    limit = max(1, min(int(limit), 200))

    return {
        "cluster_id": cluster_id,
        "from": from_ts.isoformat(),
        "to": to_ts.isoformat(),
        "order_by": order_by,
        "order_dir": "asc" if ascending else "desc",
        "total_digests": len(digests),
        "queries": digests[:limit],
    }


def query_timeseries(
    db: Session,
    cluster_id: str,
    queryid: str,
    from_ts: datetime,
    to_ts: datetime,
) -> Dict[str, Any]:
    rows = (
        db.query(QueryAnalyticsSample)
        .filter(
            QueryAnalyticsSample.cluster_id == cluster_id,
            QueryAnalyticsSample.queryid == queryid,
            QueryAnalyticsSample.captured_at >= from_ts,
            QueryAnalyticsSample.captured_at <= to_ts,
        )
        .order_by(QueryAnalyticsSample.captured_at.asc())
        .all()
    )
    points = []
    query_text = None
    database = None
    username = None
    for r in rows:
        if r.query_text:
            query_text = r.query_text
        if r.database:
            database = r.database
        if r.username:
            username = r.username
        points.append(
            {
                "captured_at": r.captured_at.isoformat() if r.captured_at else None,
                "delta_calls": r.delta_calls,
                "delta_total_exec_time_ms": r.delta_total_exec_time_ms,
                "delta_rows": r.delta_rows,
                "delta_wal_bytes": r.delta_wal_bytes,
                "mean_exec_time_ms": r.mean_exec_time_ms,
                "interval_seconds": r.interval_seconds,
                "calls_abs": r.calls,
                "total_exec_time_ms_abs": r.total_exec_time_ms,
            }
        )
    return {
        "cluster_id": cluster_id,
        "queryid": queryid,
        "query": query_text,
        "database": database,
        "username": username,
        "from": from_ts.isoformat(),
        "to": to_ts.isoformat(),
        "points": points,
    }


def qan_status(db: Session, cluster_id: str) -> Dict[str, Any]:
    last = (
        db.query(QueryAnalyticsSample)
        .filter(QueryAnalyticsSample.cluster_id == cluster_id)
        .order_by(QueryAnalyticsSample.captured_at.desc())
        .first()
    )
    count = (
        db.query(func.count(QueryAnalyticsSample.id))
        .filter(QueryAnalyticsSample.cluster_id == cluster_id)
        .scalar()
    )
    distinct_q = (
        db.query(func.count(func.distinct(QueryAnalyticsSample.queryid)))
        .filter(QueryAnalyticsSample.cluster_id == cluster_id)
        .scalar()
    )
    return {
        "cluster_id": cluster_id,
        "sample_rows": int(count or 0),
        "distinct_queryids": int(distinct_q or 0),
        "last_captured_at": last.captured_at.isoformat() if last and last.captured_at else None,
        "retention_days": QAN_RETENTION_DAYS,
        "sample_limit": QAN_SAMPLE_LIMIT,
    }


def suggest_digest_improvements(digest: Dict[str, Any], family: Optional[str] = None) -> List[Dict[str, Any]]:
    """Rule-based improvement ideas for one QAN digest. No database writes."""
    import re

    suggestions: List[Dict[str, Any]] = []
    mean_ms = float(digest.get("mean_exec_time_ms") or 0)
    load_pct = float(digest.get("load_pct") or 0)
    calls = float(digest.get("calls") or 0)
    cache = digest.get("cache_hit_ratio")
    query = str(digest.get("query") or "")
    q = query.upper()
    family = (family or "postgres").lower()

    def add(priority: str, title: str, detail: str, action: str) -> None:
        suggestions.append(
            {
                "priority": priority,
                "title": title,
                "detail": detail,
                "action": action,
            }
        )

    if mean_ms >= 100:
        add(
            "high",
            "High mean latency",
            f"Average execution is {mean_ms:.1f} ms in this range.",
            "Open EXPLAIN for this digest, check sequential scans and missing indexes, then rewrite or add indexes.",
        )
    elif mean_ms >= 20:
        add(
            "medium",
            "Elevated mean latency",
            f"Average execution is {mean_ms:.1f} ms.",
            "Sort QAN by latency and EXPLAIN this query before it grows into a top load source.",
        )

    if load_pct >= 25:
        add(
            "high",
            "Dominates cluster load",
            f"This digest is about {load_pct:.1f}% of total execution time.",
            "Prioritize this query for indexing, caching, or application-side batching.",
        )

    if cache is not None and float(cache) < 0.85 and family in ("postgres", "mysql"):
        add(
            "medium",
            "Low buffer cache hit ratio",
            f"Cache hit ratio is about {float(cache) * 100:.1f}%.",
            "Check shared_buffers / innodb_buffer_pool and whether the working set fits in memory.",
        )

    if calls >= 1000 and mean_ms >= 5:
        add(
            "medium",
            "High call volume",
            f"{int(calls)} calls with mean {mean_ms:.1f} ms compounds into load.",
            "Cache results in the app, use prepared statements, or reduce how often this path runs.",
        )

    if family in ("postgres", "mysql", "clickhouse"):
        if "SELECT *" in q:
            add(
                "low",
                "SELECT * widens the row",
                "Selecting every column increases I/O and network cost.",
                "List only the columns the application needs.",
            )
        if re.search(r"\bLIKE\s+'%", query, re.IGNORECASE) or re.search(r'\bLIKE\s+"%', query):
            add(
                "medium",
                "Leading-wildcard LIKE",
                "Patterns that start with % usually cannot use a normal B-tree index.",
                "Use a suffix search, trigram/full-text index, or a different filter.",
            )
        if "SELECT" in q and "FROM" in q and "WHERE" not in q and "LIMIT" not in q and "JOIN" not in q:
            add(
                "medium",
                "Possible full table read",
                "No WHERE or LIMIT was detected on this SELECT.",
                "Add a selective filter or LIMIT, and confirm with EXPLAIN.",
            )
        if "ORDER BY" in q and "LIMIT" not in q:
            add(
                "low",
                "ORDER BY without LIMIT",
                "Sorting a large result set can spill to disk.",
                "Add LIMIT when the client only needs a page of rows, and index the ORDER BY columns.",
            )
        if "JOIN" in q:
            add(
                "medium",
                "Join path to verify",
                "Joins are common sources of nested loops and hash joins on large sets.",
                "EXPLAIN the join and ensure join/filter columns are indexed.",
            )
        if family == "postgres" and ("NOW()" in q or "CURRENT_TIMESTAMP" in q):
            add(
                "low",
                "Volatile time function",
                "NOW()/CURRENT_TIMESTAMP can limit plan stability for some predicates.",
                "Prefer a bound parameter when the app already has a fixed timestamp.",
            )

    if family == "redis":
        if "KEYS" in q:
            add("high", "KEYS command", "KEYS scans the keyspace and blocks the instance.", "Use SCAN in production.")
        if any(cmd in q for cmd in ("SMEMBERS", "HGETALL", "LRANGE")):
            add(
                "medium",
                "Large collection read",
                "Reading whole collections can spike latency.",
                "Prefer HSCAN/SSCAN/LRANGE with smaller windows.",
            )

    if family == "mongodb":
        add(
            "medium",
            "Inspect the collection plan",
            "serverStatus digests show load; the collection plan still needs explain.",
            "Run explain on the equivalent find/aggregate and add indexes for the filter/sort fields.",
        )

    if not suggestions:
        add(
            "info",
            "No urgent issue from these metrics",
            "Load and latency look moderate for this digest in the selected range.",
            "Keep sampling; re-check after traffic peaks or sort QAN by latency.",
        )

    return suggestions
