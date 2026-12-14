"""Per-organization allowed database technology families."""
from __future__ import annotations

import json
from typing import Any, List, Optional

ALL_TECHNOLOGY_IDS = (
    "postgresql",
    "mysql",
    "mongodb",
    "redis",
    "clickhouse",
    "mssql",
)


def parse_allowed_technologies(raw: Any) -> Optional[List[str]]:
    """None = unrestricted; list (possibly empty) = explicit allowlist."""
    if raw is None:
        return None
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            raw = json.loads(s)
        except json.JSONDecodeError:
            raw = [x.strip() for x in s.split(",") if x.strip()]
    if not isinstance(raw, (list, tuple)):
        return None
    out: List[str] = []
    for item in raw:
        key = str(item or "").strip().lower()
        if key in ALL_TECHNOLOGY_IDS and key not in out:
            out.append(key)
    return out


def serialize_allowed_technologies(raw: Any) -> Optional[Any]:
    """Store as JSON-compatible list or None on Organization.allowed_technologies."""
    return parse_allowed_technologies(raw)


def resolve_technology_key(
    engine: str,
    topology: str = "",
    labels: Optional[dict] = None,
) -> str:
    e = (engine or "").lower().strip()
    t = (topology or "").lower().strip()
    labels = labels if isinstance(labels, dict) else {}
    db_type = str(
        labels.get("database_type")
        or labels.get("db_type")
        or labels.get("technology")
        or ""
    ).lower()

    if db_type.startswith("mysql") or "galera" in db_type:
        return "mysql"
    if db_type.startswith("mongo"):
        return "mongodb"
    if db_type.startswith("redis"):
        return "redis"
    if db_type.startswith("clickhouse"):
        return "clickhouse"
    if db_type.startswith("mssql") or db_type in ("sqlserver", "sql-server"):
        return "mssql"
    if db_type.startswith("postgres") or db_type in ("timescaledb", "pgedge"):
        return "postgresql"

    if e == "clickhouse" or "clickhouse" in e:
        return "clickhouse"
    if e in ("mssql", "sqlserver") or "mssql" in e:
        return "mssql"
    if e.startswith("redis") or e == "valkey":
        return "redis"
    if "mongo" in e:
        return "mongodb"
    if e in ("mysql", "mariadb", "percona"):
        return "mysql"
    if e in ("postgresql", "postgres", "timescaledb", "pgedge") or e.startswith("postgres"):
        return "postgresql"

    if t == "mongodb-replicaset" or "mongo" in t:
        return "mongodb"
    if "redis" in t:
        return "redis"
    if "galera" in t:
        return "mysql"
    if t in ("master-master", "primary-replica") and e in ("mysql", "mariadb", "percona"):
        return "mysql"

    return "postgresql"


def is_technology_allowed(allowed: Optional[List[str]], technology: str) -> bool:
    if allowed is None:
        return True
    return technology in allowed
