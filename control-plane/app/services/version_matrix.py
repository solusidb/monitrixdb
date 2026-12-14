"""
Version Matrix Service
======================
Provides centralized access to OS and database version compatibility information.
This data is loaded from the Ansible vars/version_matrix.yml file.
"""

import yaml
import os
from pathlib import Path
from typing import Dict, Any, Optional, List
from datetime import datetime
from functools import lru_cache

# Path to version matrix file
VERSION_MATRIX_PATH = Path(__file__).parent.parent.parent.parent / "config-ansible" / "vars" / "version_matrix.yml"


@lru_cache(maxsize=1)
def load_version_matrix() -> Dict[str, Any]:
    """Load version matrix from YAML file with caching."""
    if not VERSION_MATRIX_PATH.exists():
        return get_default_version_matrix()
    
    try:
        with open(VERSION_MATRIX_PATH, 'r') as f:
            return yaml.safe_load(f)
    except Exception as e:
        print(f"Warning: Failed to load version matrix: {e}")
        return get_default_version_matrix()


def get_default_version_matrix() -> Dict[str, Any]:
    """Return default version matrix if file not found."""
    return {
        "os_support_matrix": {
            "ubuntu": {
                "24.04": {"codename": "noble", "status": "supported", "pgdg_supported": True, "mariadb_repo_supported": True},
                "22.04": {"codename": "jammy", "status": "supported", "pgdg_supported": True, "mariadb_repo_supported": True},
                "25.04": {"codename": "questing", "status": "limited", "pgdg_supported": False, "mariadb_repo_supported": False},
            },
            "debian": {
                "12": {"codename": "bookworm", "status": "supported", "pgdg_supported": True, "mariadb_repo_supported": True},
                "11": {"codename": "bullseye", "status": "supported", "pgdg_supported": True, "mariadb_repo_supported": True},
            }
        },
        "postgresql_versions": {
            "17": {"status": "supported", "eol_date": "2029-11"},
            "16": {"status": "supported", "eol_date": "2028-11"},
            "15": {"status": "supported", "eol_date": "2027-11"},
        },
        "mariadb_versions": {
            "11.4": {"status": "supported", "eol_date": "2029-05"},
            "10.11": {"status": "supported", "eol_date": "2028-02"},
        },
        "mysql_versions": {
            "8.4": {"status": "supported", "eol_date": "2032-04"},
            "8.0": {"status": "supported", "eol_date": "2026-04"},
        },
        "redis_versions": {
            "7.4": {"status": "supported"},
            "7.2": {"status": "supported"},
        }
    }


def reload_version_matrix() -> Dict[str, Any]:
    """Force reload version matrix (clears cache)."""
    load_version_matrix.cache_clear()
    return load_version_matrix()


def get_os_support_matrix() -> Dict[str, Dict[str, Any]]:
    """Get OS support matrix."""
    matrix = load_version_matrix()
    return matrix.get("os_support_matrix", {})


def get_supported_os_list() -> List[Dict[str, Any]]:
    """Get list of all supported OS versions."""
    matrix = get_os_support_matrix()
    result = []
    
    for os_name, versions in matrix.items():
        for version, info in versions.items():
            if info.get("status") in ["supported", "limited"]:
                result.append({
                    "os": os_name,
                    "version": version,
                    "codename": info.get("codename", ""),
                    "status": info.get("status", "supported"),
                    "eol_date": info.get("eol_date", ""),
                    "notes": info.get("notes", ""),
                    "pgdg_supported": info.get("pgdg_supported", True),
                    "mariadb_repo_supported": info.get("mariadb_repo_supported", True),
                })
    
    return result


def get_database_versions(db_type: str) -> Dict[str, Any]:
    """Get versions for a specific database type."""
    matrix = load_version_matrix()
    key = f"{db_type}_versions"
    return matrix.get(key, {})


def get_supported_database_versions(db_type: str) -> List[Dict[str, Any]]:
    """Get list of supported versions for a database type."""
    versions = get_database_versions(db_type)
    result = []
    
    for version, info in versions.items():
        status = info.get("status", "supported")
        if status in ["supported", "deprecated"]:
            result.append({
                "version": version,
                "status": status,
                "eol_date": info.get("eol_date", ""),
                "notes": info.get("notes", ""),
                "deprecation_warning": info.get("deprecation_warning", "") if status == "deprecated" else "",
            })
    
    # Sort by version number descending
    result.sort(key=lambda x: [int(p) if p.isdigit() else p for p in x["version"].split(".")], reverse=True)
    return result


def check_os_compatibility(os_name: str, os_version: str) -> Dict[str, Any]:
    """Check if an OS version is compatible and return details."""
    matrix = get_os_support_matrix()
    os_name = os_name.lower()
    
    if os_name not in matrix:
        return {
            "compatible": False,
            "status": "unknown",
            "message": f"Unknown OS: {os_name}"
        }
    
    if os_version not in matrix[os_name]:
        return {
            "compatible": True,  # Allow unknown versions with warning
            "status": "unknown",
            "message": f"Version {os_version} not in compatibility matrix, proceeding with caution"
        }
    
    info = matrix[os_name][os_version]
    status = info.get("status", "supported")
    
    return {
        "compatible": status != "unsupported",
        "status": status,
        "codename": info.get("codename", ""),
        "eol_date": info.get("eol_date", ""),
        "notes": info.get("notes", ""),
        "pgdg_supported": info.get("pgdg_supported", True),
        "mariadb_repo_supported": info.get("mariadb_repo_supported", True),
        "deprecation_warning": info.get("deprecation_warning", ""),
        "fallback_codename": info.get("fallback_codename", ""),
    }


def check_db_compatibility(db_type: str, db_version: str) -> Dict[str, Any]:
    """Check if a database version is compatible and return details."""
    versions = get_database_versions(db_type)
    
    if db_version not in versions:
        return {
            "compatible": True,  # Allow unknown versions with warning
            "status": "unknown",
            "message": f"Version {db_version} not in compatibility matrix"
        }
    
    info = versions[db_version]
    status = info.get("status", "supported")
    
    return {
        "compatible": status != "unsupported",
        "status": status,
        "eol_date": info.get("eol_date", ""),
        "notes": info.get("notes", ""),
        "deprecation_warning": info.get("deprecation_warning", ""),
        "min_os_requirements": info.get("min_os_requirements", {}),
    }


def get_os_compatibility_for_db(db_type: str, db_version: str) -> Dict[str, List[str]]:
    """Get OS compatibility information for a specific database version."""
    versions = get_database_versions(db_type)
    os_matrix = get_os_support_matrix()
    
    if db_version not in versions:
        # Return all supported OS for unknown versions
        supported = []
        limited = []
        for os_name, os_versions in os_matrix.items():
            for ver, info in os_versions.items():
                status = info.get("status", "supported")
                os_str = f"{os_name.capitalize()} {ver}"
                if status == "supported":
                    supported.append(os_str)
                elif status == "limited":
                    limited.append(os_str)
        return {"supported": supported, "limited": limited, "notes": ""}
    
    info = versions[db_version]
    min_requirements = info.get("min_os_requirements", {})
    
    supported = []
    limited = []
    
    for os_name, os_versions in os_matrix.items():
        min_version = min_requirements.get(os_name, "0")
        
        for ver, os_info in os_versions.items():
            # Simple version comparison
            try:
                if float(ver) >= float(min_version):
                    status = os_info.get("status", "supported")
                    os_str = f"{os_name.capitalize()} {ver}"
                    codename = os_info.get("codename", "")
                    if codename:
                        os_str += f" ({codename})"
                    
                    if status == "supported":
                        supported.append(os_str)
                    elif status == "limited":
                        limited.append(os_str)
            except ValueError:
                pass
    
    return {
        "supported": supported,
        "limited": limited,
        "notes": info.get("notes", ""),
    }


def _version_sort_key(version: str) -> List[Any]:
    parts: List[Any] = []
    for p in str(version).split("."):
        parts.append(int(p) if p.isdigit() else p)
    return parts


def _versions_for_key(version_key: str, include_deprecated: bool = True) -> List[str]:
    matrix = load_version_matrix()
    versions = matrix.get(version_key, {}) or {}
    allowed = {"supported", "deprecated"} if include_deprecated else {"supported"}
    out = [
        ver
        for ver, info in versions.items()
        if (info or {}).get("status", "supported") in allowed
    ]
    out.sort(key=_version_sort_key, reverse=True)
    return out


def get_vendor_versions_catalog() -> Dict[str, List[str]]:
    """
    Vendor/engine → version lists for Create Cluster UI and API validation.
    Built from vendors + engine_aliases in version_matrix.yml.
    """
    matrix = load_version_matrix()
    vendors = matrix.get("vendors") or {}
    aliases = matrix.get("engine_aliases") or {}

    vendor_lists: Dict[str, List[str]] = {}
    for vendor_id, meta in vendors.items():
        key = (meta or {}).get("version_key")
        if not key:
            continue
        vendor_lists[vendor_id] = _versions_for_key(key)

    # Engine aliases may point at a vendor id or reuse a list
    result: Dict[str, List[str]] = dict(vendor_lists)
    for engine, target in aliases.items():
        if target in vendor_lists:
            result[engine] = list(vendor_lists[target])
        elif target in result:
            result[engine] = list(result[target])
    return result


def get_os_compatibility_catalog() -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Build per-vendor OS compatibility blurbs for the Create Cluster UI."""
    matrix = load_version_matrix()
    vendors = matrix.get("vendors") or {}
    catalog: Dict[str, Dict[str, Dict[str, Any]]] = {}

    for vendor_id, meta in vendors.items():
        version_key = (meta or {}).get("version_key")
        if not version_key:
            continue
        versions = matrix.get(version_key, {}) or {}
        db_type = version_key.replace("_versions", "")
        vendor_map: Dict[str, Dict[str, Any]] = {}
        for ver, info in versions.items():
            status = (info or {}).get("status", "supported")
            if status not in ("supported", "deprecated", "limited"):
                continue
            os_info = get_os_compatibility_for_db(db_type, ver)
            entry: Dict[str, Any] = {
                "supported": os_info.get("supported", []),
                "recommended": (os_info.get("supported") or [])[:3],
                "notes": (info or {}).get("notes") or os_info.get("notes") or "",
            }
            warning = (info or {}).get("deprecation_warning") or ""
            if warning:
                entry["warning"] = warning
            vendor_map[ver] = entry
        if vendor_map:
            catalog[vendor_id] = vendor_map
    return catalog


def get_ui_meta_catalog() -> Dict[str, Any]:
    """Full catalog for /meta/version-matrix (Create Cluster SSOT)."""
    matrix = load_version_matrix()
    vendors_raw = matrix.get("vendors") or {}
    vendors_ui: Dict[str, Any] = {}
    for vendor_id, meta in vendors_raw.items():
        m = meta or {}
        vendors_ui[vendor_id] = {
            "name": m.get("name", vendor_id),
            "full_name": m.get("full_name", m.get("name", vendor_id)),
            "website": m.get("website"),
            "ansible_var": m.get("ansible_var"),
            "repo": m.get("repo"),
        }

    database_types_raw = matrix.get("database_types") or {}
    database_types_ui: Dict[str, Any] = {}
    for dtype_id, meta in database_types_raw.items():
        m = dict(meta or {})
        info = dict(m.get("info") or {})
        # Normalize snake_case YAML → camelCase for FE
        if "use_cases" in info and "useCases" not in info:
            info["useCases"] = info.pop("use_cases")
        m["info"] = info
        database_types_ui[dtype_id] = m

    return {
        "vendor_versions": get_vendor_versions_catalog(),
        "database_types": database_types_ui,
        "vendors": vendors_ui,
        "os_compatibility": get_os_compatibility_catalog(),
        "engine_aliases": matrix.get("engine_aliases") or {},
        "source": str(VERSION_MATRIX_PATH),
    }


def get_version_matrix_summary() -> Dict[str, Any]:
    """Get a summary of the entire version matrix for the frontend."""
    matrix = load_version_matrix()
    vendor_versions = get_vendor_versions_catalog()

    def _block(db_type: str) -> Dict[str, Any]:
        versions = get_supported_database_versions(db_type)
        recommended = next(
            (
                v
                for v in versions
                if "recommended" in v.get("notes", "").lower()
                or "lts" in v.get("notes", "").lower()
                or "latest" in v.get("notes", "").lower()
            ),
            None,
        )
        return {"versions": versions, "recommended": recommended}

    return {
        "postgresql": _block("postgresql"),
        "mariadb": _block("mariadb"),
        "mysql": _block("mysql"),
        "redis": _block("redis"),
        "vendor_versions": vendor_versions,
        "supported_os": get_supported_os_list(),
        "last_updated": matrix.get("_last_updated", "2026-07-14"),
    }


# API endpoint functions (can be used by FastAPI routes)
def api_get_compatibility_info(db_type: str, db_version: str, os_name: Optional[str] = None, os_version: Optional[str] = None) -> Dict[str, Any]:
    """Get comprehensive compatibility information for API response."""
    result = {
        "database": {
            "type": db_type,
            "version": db_version,
            "compatibility": check_db_compatibility(db_type, db_version),
        },
        "os_compatibility": get_os_compatibility_for_db(db_type, db_version),
    }
    
    if os_name and os_version:
        result["target_os"] = {
            "name": os_name,
            "version": os_version,
            "compatibility": check_os_compatibility(os_name, os_version),
        }
    
    return result
