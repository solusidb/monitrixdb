"""Ensure pg_stat_statements is usable for QAN / Smart Index (self-managed + Aurora)."""
from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

CLOUD_CONNECT_TIMEOUT = 25
CLOUD_CONNECT_RETRIES = 3


def _labels(cluster: Any) -> Dict[str, Any]:
    return cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}


def _is_cloud(cluster: Any) -> bool:
    return _labels(cluster).get("cluster_type") == "cloud_managed"


def _primary_node(cluster: Any, db: Any):
    from ..models import Node

    nodes = list(getattr(cluster, "nodes", None) or [])
    if not nodes and db is not None:
        nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        cluster.nodes = nodes
    for node in nodes:
        if (getattr(node, "role", "") or "").lower() in ("primary", "leader", "master", "writer"):
            return node
    return nodes[0] if nodes else None


def _open_cluster_postgres(cluster: Any, db: Any, database: str = "postgres"):
    from .connection_manager import get_cluster_connection_string, open_postgres

    primary = _primary_node(cluster, db)
    conn_string = get_cluster_connection_string(cluster, primary, database, db)
    if not conn_string:
        raise RuntimeError(
            "Cannot connect: database credentials are missing "
            "(Vault secret / cluster password)."
        )
    last_exc: Optional[Exception] = None
    attempts = CLOUD_CONNECT_RETRIES if _is_cloud(cluster) else 1
    timeout = CLOUD_CONNECT_TIMEOUT if _is_cloud(cluster) else 10
    for attempt in range(1, attempts + 1):
        try:
            return open_postgres(
                conn_string,
                dbname=database,
                connect_timeout=timeout,
                autocommit=True,
            )
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "Postgres connect attempt %s/%s failed for cluster %s: %s",
                attempt,
                attempts,
                getattr(cluster, "id", "?"),
                exc,
            )
            if attempt < attempts:
                time.sleep(min(2 * attempt, 5))
    raise RuntimeError(
        f"Connection to PostgreSQL failed after {attempts} attempt(s): {last_exc}. "
        "For Aurora, allow this control-plane IP in the security group / public access, "
        "and confirm the Vault password is correct."
    ) from last_exc


def _preload_has_stat_statements(value: Optional[str]) -> bool:
    text = (value or "").replace('"', "").replace("'", "")
    parts = [p.strip().lower() for p in text.split(",") if p.strip()]
    return "pg_stat_statements" in parts


def _cloud_preload_status(cluster: Any) -> Dict[str, Any]:
    from . import cloud_operations as co

    listed = co.list_parameters(cluster)
    params = listed.get("parameters") or []
    cluster_row = None
    for row in params:
        if row.get("name") == "shared_preload_libraries" and row.get("scope") == "cluster":
            cluster_row = row
            break
    if cluster_row is None:
        for row in params:
            if row.get("name") == "shared_preload_libraries":
                cluster_row = row
                break
    value = (cluster_row or {}).get("value")
    return {
        "parameter_value": value,
        "enabled": _preload_has_stat_statements(value),
        "scope": (cluster_row or {}).get("scope"),
        "group_name": (cluster_row or {}).get("group_name"),
        "modifiable": bool((cluster_row or {}).get("modifiable")),
        "apply_method": (cluster_row or {}).get("apply_method"),
    }


def status(cluster: Any, db: Any, database: str = "postgres") -> Dict[str, Any]:
    """Read-only diagnosis of pg_stat_statements readiness."""
    result: Dict[str, Any] = {
        "cluster_id": str(cluster.id),
        "cloud_managed": _is_cloud(cluster),
        "database": database,
        "preload_enabled": None,
        "extension_installed": None,
        "queryable": False,
        "statement_count": None,
        "track": None,
        "ready": False,
        "actions_needed": [],
        "error": None,
    }
    if _is_cloud(cluster):
        try:
            preload = _cloud_preload_status(cluster)
            result["preload_enabled"] = preload.get("enabled")
            result["preload"] = preload
            if not preload.get("enabled"):
                result["actions_needed"].append(
                    "Add pg_stat_statements to shared_preload_libraries in the Aurora cluster parameter group, then reboot writers/readers."
                )
        except Exception as exc:
            result["actions_needed"].append(f"Could not read parameter group: {exc}")

    try:
        conn = _open_cluster_postgres(cluster, db, database=database)
    except Exception as exc:
        result["error"] = str(exc)
        result["actions_needed"].append(
            "Fix network/credentials so the control plane can reach the Aurora writer endpoint."
        )
        return result

    try:
        conn.execute("SET application_name = 'dbone-pg-stat-statements'")
        if result["preload_enabled"] is None:
            row = conn.execute("SHOW shared_preload_libraries").fetchone() or {}
            setting = row.get("shared_preload_libraries")
            result["preload_enabled"] = _preload_has_stat_statements(setting)
            result["preload"] = {"parameter_value": setting, "enabled": result["preload_enabled"]}
            if not result["preload_enabled"]:
                result["actions_needed"].append(
                    "Add pg_stat_statements to shared_preload_libraries and restart PostgreSQL."
                )

        try:
            track = conn.execute("SHOW pg_stat_statements.track").fetchone()
            result["track"] = (track or {}).get("pg_stat_statements.track")
        except Exception:
            # Library not loaded into this process yet
            if result["preload_enabled"] is not False:
                result["actions_needed"].append(
                    "pg_stat_statements GUC is unavailable — reboot after setting shared_preload_libraries."
                )

        ext = conn.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS exists"
        ).fetchone()
        result["extension_installed"] = bool(ext and ext.get("exists"))
        if not result["extension_installed"]:
            result["actions_needed"].append(
                "Run CREATE EXTENSION pg_stat_statements; on the writer (dbOne can do this via Ensure)."
            )

        if result["extension_installed"]:
            try:
                count_row = conn.execute("SELECT count(*)::bigint AS c FROM pg_stat_statements").fetchone()
                result["statement_count"] = int((count_row or {}).get("c") or 0)
                result["queryable"] = True
            except Exception as exc:
                result["actions_needed"].append(
                    f"Extension exists but pg_stat_statements is not queryable: {exc}. "
                    "Confirm shared_preload_libraries includes pg_stat_statements and reboot if needed."
                )
    except Exception as exc:
        result["error"] = str(exc)
    finally:
        try:
            conn.close()
        except Exception:
            pass

    result["ready"] = bool(
        result.get("preload_enabled")
        and result.get("extension_installed")
        and result.get("queryable")
    )
    if result["ready"]:
        result["actions_needed"] = []
    return result


def ensure(
    cluster: Any,
    db: Any,
    database: str = "postgres",
    *,
    ensure_preload: bool = True,
    enable_track: bool = True,
    create_extension: bool = True,
) -> Dict[str, Any]:
    """Best-effort enable pg_stat_statements for QAN / Smart Index."""
    actions: List[str] = []
    reboot_required = False
    out = status(cluster, db, database=database)
    out["actions_taken"] = actions
    out["reboot_required"] = False

    # 1) Aurora / RDS: ensure preload library in cluster parameter group
    if ensure_preload and _is_cloud(cluster) and not out.get("preload_enabled"):
        try:
            from . import cloud_operations as co

            preload = out.get("preload") or _cloud_preload_status(cluster)
            current = str(preload.get("parameter_value") or "").strip()
            parts = [p.strip() for p in current.split(",") if p.strip()]
            if "pg_stat_statements" not in [p.lower() for p in parts]:
                parts.append("pg_stat_statements")
            new_value = ",".join(parts) if parts else "pg_stat_statements"
            result = co.apply_recommended_parameter(cluster, "shared_preload_libraries", new_value)
            actions.append(
                f"Set shared_preload_libraries={new_value} "
                f"(scope={result.get('scope')}, apply={result.get('apply_method')})"
            )
            reboot_required = result.get("apply_method") == "pending-reboot" or True
            out["preload_enabled"] = True
        except Exception as exc:
            actions.append(f"Could not update shared_preload_libraries: {exc}")

    # 2) Optional: track = all (dynamic on Aurora)
    if enable_track and _is_cloud(cluster):
        try:
            from . import cloud_operations as co

            track = (out.get("track") or "").lower()
            if track not in ("all", "top"):
                result = co.apply_recommended_parameter(cluster, "pg_stat_statements.track", "all")
                actions.append(
                    f"Set pg_stat_statements.track=all (apply={result.get('apply_method')})"
                )
        except Exception as exc:
            # Non-fatal — engine default is often enough
            actions.append(f"Skipped pg_stat_statements.track update: {exc}")

    if reboot_required:
        out["reboot_required"] = True
        out["actions_taken"] = actions
        out["message"] = (
            "shared_preload_libraries was updated. Reboot Aurora writer/reader instances "
            "(Manage → Operations), then run Ensure again to CREATE EXTENSION."
        )
        out["ready"] = False
        return out

    # 3) CREATE EXTENSION on writer
    if create_extension and not out.get("extension_installed"):
        try:
            conn = _open_cluster_postgres(cluster, db, database=database)
            try:
                conn.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
                actions.append("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
            finally:
                conn.close()
        except Exception as exc:
            actions.append(f"CREATE EXTENSION failed: {exc}")
            out["actions_taken"] = actions
            out["error"] = str(exc)
            out["ready"] = False
            out["message"] = (
                "Could not create the extension. If shared_preload_libraries was recently changed, "
                "reboot Aurora first. Otherwise check that the DB user can create extensions."
            )
            return out

    # Refresh diagnosis
    refreshed = status(cluster, db, database=database)
    refreshed["actions_taken"] = actions
    refreshed["reboot_required"] = False
    if refreshed.get("ready"):
        refreshed["message"] = "pg_stat_statements is ready for QAN and Smart Index Advisor."
    else:
        refreshed["message"] = (
            "Still not ready. "
            + ("; ".join(refreshed.get("actions_needed") or []) or "See actions_needed.")
        )
    return refreshed
