"""
Engine / vendor version constants.

Prefer config-ansible/vars/version_matrix.yml via version_matrix service.
Hardcoded FALLBACK kept only if YAML is unavailable.
"""

from __future__ import annotations

from typing import Dict, List

_FALLBACK_ENGINE_VERSIONS: Dict[str, List[str]] = {
    "postgresql": ["18", "17", "16", "15", "14", "13", "12"],
    "timescaledb": ["2.30", "2.29", "2.13"],
    "mysql": ["8.4", "8.0", "5.7"],
    "mariadb": ["11.4", "11.3", "11.2", "11.1", "11.0", "10.11", "10.10", "10.9", "10.8"],
    "percona": ["8.0", "5.7"],
    "mysql-galera": ["11.4", "11.3", "11.2", "11.1", "11.0", "10.11", "10.10", "10.9", "10.8"],
    "mysql-replication": ["8.4", "8.0", "5.7"],
    "mongodb": ["7.0", "6.0", "5.0"],
    "percona-mongodb": ["7.0", "6.0", "5.0"],
    "redis": ["7.4", "7.2", "7.0", "6.2"],
    "redis-cluster": ["7.4", "7.2", "7.0", "6.2"],
    "redis-sentinel": ["7.4", "7.2", "7.0", "6.2"],
    "valkey": ["7.2", "7.0", "6.2"],
    "clickhouse": ["26.8", "26.3", "26.9", "24.8", "24.3", "23.8", "23.3"],
    "mssql": ["2022", "2019"],
}


def _load_supported() -> Dict[str, List[str]]:
    try:
        from .services.version_matrix import get_vendor_versions_catalog

        catalog = get_vendor_versions_catalog()
        if catalog:
            # Merge so legacy keys missing from YAML still validate
            merged = dict(_FALLBACK_ENGINE_VERSIONS)
            merged.update(catalog)
            return merged
    except Exception:
        pass
    return dict(_FALLBACK_ENGINE_VERSIONS)


SUPPORTED_ENGINE_VERSIONS = _load_supported()


def get_vendor_versions() -> dict:
    """
    Return vendor/version matrix used by the UI to present compatible options.
    """
    try:
        from .services.version_matrix import get_vendor_versions_catalog

        catalog = get_vendor_versions_catalog()
        if catalog:
            return catalog
    except Exception:
        pass
    return dict(SUPPORTED_ENGINE_VERSIONS)


def reload_supported_engine_versions() -> Dict[str, List[str]]:
    """Refresh after version_matrix.yml reload."""
    global SUPPORTED_ENGINE_VERSIONS
    try:
        from .services.version_matrix import reload_version_matrix, get_vendor_versions_catalog

        reload_version_matrix()
        SUPPORTED_ENGINE_VERSIONS = get_vendor_versions_catalog() or dict(_FALLBACK_ENGINE_VERSIONS)
    except Exception:
        SUPPORTED_ENGINE_VERSIONS = dict(_FALLBACK_ENGINE_VERSIONS)
    return SUPPORTED_ENGINE_VERSIONS
