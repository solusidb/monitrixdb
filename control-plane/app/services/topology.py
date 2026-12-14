"""
Cluster topology helpers — single source of truth for provision / import / repair / upgrade / UI.

PostgreSQL modes:
  - standalone: systemd PostgreSQL only (no Patroni, no etcd). topology in {single, standalone}
  - patroni:    Patroni + etcd HA
  - pgedge:     multi-master / pgedge
"""

from __future__ import annotations

from typing import Any, Mapping, MutableMapping, Optional


def normalize_topology(topology: Any) -> str:
    return str(topology or "").strip().lower().replace("_", "-")


def as_labels(labels: Any) -> dict:
    return dict(labels) if isinstance(labels, Mapping) else {}


def engine_lower(engine: Any) -> str:
    return str(engine or "").strip().lower()


def is_postgres_engine(engine: Any) -> bool:
    e = engine_lower(engine)
    return e.startswith("postgres") or e in ("timescaledb", "timescale", "pgedge")


def is_pg_pgedge(
    engine: Any = None,
    topology: Any = None,
    labels: Any = None,
) -> bool:
    labels = as_labels(labels)
    if str(labels.get("ansible_role") or "").lower() == "postgresql_pgedge":
        return True
    if str(labels.get("ha_mode") or "").lower() in ("pgedge", "master-master", "multi-master"):
        return True
    if engine_lower(engine) == "pgedge":
        return True
    topo = normalize_topology(topology)
    return is_postgres_engine(engine) and topo in ("master-master", "pgedge", "multi-master")


def is_pg_standalone(
    engine: Any = None,
    topology: Any = None,
    labels: Any = None,
) -> bool:
    """
    True for systemd PostgreSQL without Patroni/etcd.

    Explicit labels win. Topology single/standalone implies standalone unless
    labels explicitly mark Patroni/pgedge.
    """
    labels = as_labels(labels)
    # Label-only mode when engine omitted; otherwise require Postgres family.
    if engine is not None and not is_postgres_engine(engine):
        return False

    ha_mode = str(labels.get("ha_mode") or "").lower()
    role = str(labels.get("ansible_role") or "").lower()
    db_type = str(labels.get("database_type") or "").lower()

    if ha_mode == "standalone" or role == "postgresql_standalone" or db_type == "postgresql-standalone":
        return True
    if ha_mode in ("patroni", "ha") or role == "postgresql_patroni" or labels.get("patroni"):
        return False
    if is_pg_pgedge(engine=engine, topology=topology, labels=labels):
        return False

    topo = normalize_topology(topology)
    if topo in ("single", "standalone"):
        return True
    return False


def is_pg_patroni(
    engine: Any = None,
    topology: Any = None,
    labels: Any = None,
    *,
    node_count: Optional[int] = None,
) -> bool:
    """True when cluster should use Patroni (+ etcd)."""
    if engine is not None and not is_postgres_engine(engine):
        return False
    if is_pg_standalone(engine=engine, topology=topology, labels=labels):
        return False
    if is_pg_pgedge(engine=engine, topology=topology, labels=labels):
        return False

    labels = as_labels(labels)
    ha_mode = str(labels.get("ha_mode") or "").lower()
    role = str(labels.get("ansible_role") or "").lower()
    if ha_mode in ("patroni", "ha") or role == "postgresql_patroni" or labels.get("patroni"):
        return True

    topo = normalize_topology(topology)
    if topo in ("ha", "patroni", "primary-replica", "replication"):
        return True

    # Do NOT infer Patroni solely from node_count. Multi-node imports can be
    # non-HA (several primaries, ambiguous discovery). Require topology/labels.
    # node_count is kept for call-site compatibility but ignored as sole evidence.
    _ = node_count
    return False


def postgres_ansible_role(
    engine: Any = None,
    topology: Any = None,
    labels: Any = None,
) -> str:
    if is_pg_pgedge(engine=engine, topology=topology, labels=labels):
        return "postgresql_pgedge"
    if is_pg_standalone(engine=engine, topology=topology, labels=labels):
        return "postgresql_standalone"
    return "postgresql_patroni"


def apply_postgres_mode_labels(
    labels: Optional[MutableMapping[str, Any]],
    *,
    mode: str,
) -> dict:
    """
    Stamp durable mode labels onto a labels dict.
    mode: standalone | patroni | pgedge
    """
    out = dict(labels) if isinstance(labels, Mapping) else {}
    mode_n = str(mode or "").strip().lower()
    if mode_n == "standalone":
        out["ha_mode"] = "standalone"
        out["ansible_role"] = "postgresql_standalone"
        out.setdefault("database_type", "postgresql-standalone")
        out.pop("patroni", None)
    elif mode_n == "pgedge":
        out["ha_mode"] = "pgedge"
        out["ansible_role"] = "postgresql_pgedge"
        out.setdefault("database_type", "postgresql-master-master")
        out.pop("patroni", None)
    else:
        out["ha_mode"] = "patroni"
        out["ansible_role"] = "postgresql_patroni"
        out["patroni"] = True
        out.setdefault("database_type", "postgresql")
    return out


def canonical_postgres_topology(
    engine: Any = None,
    topology: Any = None,
    labels: Any = None,
) -> str:
    """Normalize stored topology string for Postgres modes."""
    if is_pg_pgedge(engine=engine, topology=topology, labels=labels):
        return "master-master"
    if is_pg_standalone(engine=engine, topology=topology, labels=labels):
        # Prefer explicit 'standalone' when already set; else keep 'single'
        topo = normalize_topology(topology)
        return topo if topo in ("single", "standalone") else "single"
    topo = normalize_topology(topology)
    return topo or "ha"
