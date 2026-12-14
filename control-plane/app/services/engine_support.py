"""Shared engine/topology helpers for PostgreSQL and MySQL-family clusters."""
from __future__ import annotations

from typing import Any, Optional


def engine_lower(cluster_or_engine: Any) -> str:
    if cluster_or_engine is None:
        return ""
    if hasattr(cluster_or_engine, "engine"):
        return str(getattr(cluster_or_engine, "engine", "") or "").strip().lower()
    return str(cluster_or_engine or "").strip().lower()


def is_postgres_family(engine: Any) -> bool:
    e = engine_lower(engine)
    return (
        e.startswith("postgres")
        or e in ("pgsql", "patroni", "pgedge", "timescaledb")
        or "postgres" in e
    )


def is_mysql_family(engine: Any) -> bool:
    e = engine_lower(engine)
    # Percona Server for MongoDB must not match as MySQL
    if "mongo" in e:
        return False
    return e.startswith("mysql") or "mariadb" in e or e.startswith("percona") or e == "percona"


def is_galera_cluster(cluster: Any) -> bool:
    if cluster is None:
        return False
    topo = str(getattr(cluster, "topology", None) or "").strip().lower()
    e = engine_lower(cluster)
    labels = getattr(cluster, "labels", None)
    labels = labels if isinstance(labels, dict) else {}
    if str(labels.get("ansible_role") or "").strip() == "mysql_orchestrator_proxysql":
        return False
    if "galera" in topo or "galera" in e or bool(labels.get("galera")):
        return True
    if str(labels.get("cluster_type") or "").lower() == "galera":
        return True
    if str(labels.get("ha_mode") or "").strip().lower() == "galera":
        return True
    if str(labels.get("ansible_role") or "").strip() == "mysql_galera":
        return True
    # MySQL "ha" / multi-master / wsrep topologies are Galera in this product
    # (unless explicitly Orchestrator/ProxySQL)
    if is_mysql_family(cluster) and topo in ("ha", "multi-master", "wsrep", "galera", "mysql-galera"):
        return True
    return False


def is_orchestrator_proxysql_cluster(cluster: Any) -> bool:
    """True when topology/labels indicate Orchestrator + ProxySQL HA path."""
    if cluster is None or not is_mysql_family(cluster):
        return False
    if is_galera_cluster(cluster):
        return False
    topo = str(getattr(cluster, "topology", None) or "").strip().lower()
    labels = getattr(cluster, "labels", None)
    labels = labels if isinstance(labels, dict) else {}
    ha_mode = str(labels.get("ha_mode") or "").strip().lower()
    role = str(labels.get("ansible_role") or "").strip()
    if role == "mysql_orchestrator_proxysql":
        return True
    if ha_mode in ("orchestrator-proxysql", "orchestrator", "proxysql"):
        return True
    if topo in (
        "orchestrator-proxysql",
        "orchestrator",
        "proxysql",
        "mysql-orchestrator",
        "mysql-orchestrator-proxysql",
    ):
        return True
    return False


def major_version(version: Optional[str]) -> Optional[str]:
    if not version:
        return None
    cleaned = "".join(ch for ch in str(version) if ch.isdigit() or ch == ".")
    if not cleaned:
        return None
    return cleaned.split(".")[0]


def refuse_major_upgrade(current: Optional[str], target: Optional[str]) -> None:
    cur_m = major_version(current)
    tgt_m = major_version(target)
    if cur_m and tgt_m and cur_m != tgt_m:
        raise ValueError(
            f"Major version upgrades are not supported via this API "
            f"({current} → {target}). Perform a planned major migration offline."
        )
