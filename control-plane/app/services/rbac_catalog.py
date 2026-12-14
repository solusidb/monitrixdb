"""Dashboard RBAC catalog: menus (existing) + role templates + function capabilities."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Set

# Function-level capabilities (beyond sidebar menus).
CAPABILITIES: List[Dict[str, str]] = [
    {"key": "cluster.create", "label": "Create / provision clusters", "group": "Clusters"},
    {"key": "cluster.import", "label": "Import existing clusters", "group": "Clusters"},
    {"key": "cluster.delete", "label": "Delete / unregister clusters", "group": "Clusters"},
    {"key": "cluster.failover", "label": "Failover / promote", "group": "Clusters"},
    {"key": "cluster.scale", "label": "Scale / add replica", "group": "Clusters"},
    {"key": "node.stop", "label": "Stop / reboot nodes", "group": "Nodes"},
    {"key": "node.delete", "label": "Remove nodes", "group": "Nodes"},
    {"key": "backup.run", "label": "Run backups", "group": "Backup"},
    {"key": "backup.restore", "label": "Restore / PITR", "group": "Backup"},
    {"key": "db_users.manage", "label": "Manage DB engine users & grants", "group": "Security"},
    {"key": "ssl.manage", "label": "SSL certificates apply / rotate", "group": "Security"},
    {"key": "settings.manage", "label": "Change platform settings / profiles", "group": "Platform"},
    {"key": "users.manage", "label": "Manage dashboard users & access", "group": "Platform"},
    {"key": "audit.purge", "label": "Purge audit logs", "group": "Platform"},
]

CAPABILITY_KEYS: Set[str] = {c["key"] for c in CAPABILITIES}

# Role presets applied in Settings → Users & access
ROLE_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "admin": {
        "label": "Administrator",
        "description": "Full access to all menus and actions",
        "access_mode": "full",
        "menus": [],
        "capabilities": sorted(CAPABILITY_KEYS),
    },
    "viewer": {
        "label": "Viewer",
        "description": "All menus, read-only (no mutations)",
        "access_mode": "view",
        "menus": [],
        "capabilities": [],
    },
    "operator": {
        "label": "Operator",
        "description": "Day-to-day ops without destructive / admin actions",
        "access_mode": "menu",
        "menus": [
            "dashboard",
            "clusters",
            "nodes",
            "tasks",
            "operations",
            "monitoring",
        ],
        "capabilities": [
            "cluster.create",
            "cluster.import",
            "cluster.scale",
            "backup.run",
        ],
    },
    "dba": {
        "label": "DBA",
        "description": "Clusters, backups, failover, DB users — no platform admin",
        "access_mode": "menu",
        "menus": [
            "dashboard",
            "clusters",
            "nodes",
            "tasks",
            "operations",
            "security",
            "monitoring",
            "users",
            "audit",
        ],
        "capabilities": [
            "cluster.create",
            "cluster.import",
            "cluster.failover",
            "cluster.scale",
            "node.stop",
            "backup.run",
            "backup.restore",
            "db_users.manage",
            "ssl.manage",
        ],
    },
    "custom": {
        "label": "Custom",
        "description": "Pick menus and capabilities manually",
        "access_mode": "menu",
        "menus": [],
        "capabilities": [],
    },
}

# (path regex, methods) → required capability. Checked after menu scope.
import re

_CAPABILITY_RULES: Sequence[tuple] = (
    (re.compile(r"^/clusters$"), frozenset({"POST"}), "cluster.create"),
    (re.compile(r"^/clusters/import"), frozenset({"POST"}), "cluster.import"),
    (re.compile(r"^/clusters/[^/]+$"), frozenset({"DELETE"}), "cluster.delete"),
    (re.compile(r"^/clusters/[^/]+/unregister$"), frozenset({"POST", "DELETE"}), "cluster.delete"),
    (re.compile(r"^/clusters/[^/]+/failover$"), frozenset({"POST"}), "cluster.failover"),
    (re.compile(r"^/clusters/[^/]+/scale"), frozenset({"POST"}), "cluster.scale"),
    (re.compile(r"^/clusters/[^/]+/replica"), frozenset({"POST"}), "cluster.scale"),
    (re.compile(r"^/clusters/[^/]+/nodes/[^/]+/(stop|reboot)$"), frozenset({"POST"}), "node.stop"),
    (re.compile(r"^/clusters/[^/]+/(stop|reboot|cloud-stop|cloud-reboot)"), frozenset({"POST"}), "node.stop"),
    (re.compile(r"^/clusters/[^/]+/nodes/[^/]+$"), frozenset({"DELETE"}), "node.delete"),
    (re.compile(r"^/backups/clusters/[^/]+/backup-now$"), frozenset({"POST"}), "backup.run"),
    (re.compile(r"^/backups/plans/[^/]+/run-now$"), frozenset({"POST"}), "backup.run"),
    (re.compile(r"^/backups/clusters/[^/]+/restore$"), frozenset({"POST"}), "backup.restore"),
    (re.compile(r"^/pitr/clusters/[^/]+/restore$"), frozenset({"POST"}), "backup.restore"),
    (re.compile(r"^/clusters/[^/]+/users"), frozenset({"POST", "PUT", "DELETE"}), "db_users.manage"),
    (re.compile(r"^/clusters/[^/]+/mysql/grant-"), frozenset({"POST"}), "db_users.manage"),
    (re.compile(r"^/ssl/clusters/"), frozenset({"POST", "DELETE", "PUT"}), "ssl.manage"),
    (re.compile(r"^/auth/users"), frozenset({"POST", "PATCH", "PUT", "DELETE"}), "users.manage"),
    (re.compile(r"^/profiles"), frozenset({"POST", "PATCH", "PUT", "DELETE"}), "settings.manage"),
    (re.compile(r"^/organizations"), frozenset({"POST", "PATCH", "PUT", "DELETE"}), "settings.manage"),
    (re.compile(r"^/audit/retention/purge$"), frozenset({"POST"}), "audit.purge"),
)


def normalize_capabilities(caps: Optional[List[str]]) -> List[str]:
    if not caps:
        return []
    out: List[str] = []
    for c in caps:
        key = str(c or "").strip().lower()
        if key in CAPABILITY_KEYS and key not in out:
            out.append(key)
    return out


def apply_role_template(role_key: str) -> Dict[str, Any]:
    key = (role_key or "custom").strip().lower()
    tpl = ROLE_TEMPLATES.get(key) or ROLE_TEMPLATES["custom"]
    return {
        "role_key": key if key in ROLE_TEMPLATES else "custom",
        "access_mode": tpl["access_mode"],
        "menus": list(tpl.get("menus") or []),
        "capabilities": list(tpl.get("capabilities") or []),
    }


def capability_for_request(path: str, method: str) -> Optional[str]:
    m = (method or "").upper()
    for pattern, methods, cap in _CAPABILITY_RULES:
        if m in methods and pattern.search(path or ""):
            return cap
    return None


def has_capability(access_mode: str, capabilities: List[str], required: Optional[str]) -> bool:
    """full → all; view → none of the gated writes; menu/custom → listed caps only."""
    if not required:
        return True
    mode = (access_mode or "full").lower()
    if mode == "full":
        return True
    if mode == "view":
        return False
    return required in (capabilities or [])


def catalog_payload() -> Dict[str, Any]:
    return {
        "capabilities": CAPABILITIES,
        "roles": [
            {
                "key": key,
                "label": meta["label"],
                "description": meta["description"],
                "access_mode": meta["access_mode"],
                "menus": meta["menus"],
                "capabilities": meta["capabilities"],
            }
            for key, meta in ROLE_TEMPLATES.items()
        ],
    }
