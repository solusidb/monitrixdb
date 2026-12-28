from fastapi import APIRouter, Depends, HTTPException, Body, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from typing import List, Dict, Optional, Any, Set, Tuple, Literal
from collections import defaultdict
from sqlalchemy.orm import Session
from sqlalchemy import or_, func, case, desc
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
import uuid
import threading
import subprocess
import os
import json
import logging
from pathlib import Path
import asyncio
from functools import partial
import socket
import math
import shlex
from paramiko.ssh_exception import SSHException
from psycopg import connect
from psycopg.rows import dict_row
from psycopg import OperationalError as PsycopgOperationalError
from psycopg.errors import UndefinedTable, UndefinedFile, InsufficientPrivilege, ProgrammingError
from urllib.parse import urlparse
import re

# Try to import paramiko, but make it optional
try:
    import paramiko
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False
    paramiko = None

from ..database import SessionLocal
from ..models import Cluster, Job, Node, QueryPerformanceBaseline, BackupRun, BackupPlan, Project, Organization, AuditLog, ClusterReport
from ..tasks.provision import provision_cluster
from ..services.prometheus_client import PrometheusClient
from ..services.prometheus_unified import build_observability_snapshot
from ..services.connection_manager import ConnectionManager, get_cluster_connection_string
from ..services.extension_manager import ExtensionManager
from ..services.maintenance_manager import MaintenanceManager
from ..services.user_security_manager import UserSecurityManager
from ..services.cluster_discovery import ClusterDiscoveryService, PARAMIKO_AVAILABLE as DISCOVERY_PARAMIKO_AVAILABLE, PSYCOPG_AVAILABLE as DISCOVERY_PSYCOPG_AVAILABLE
from ..services.vault_client import get_vault_client
from ..services.audit_logger import AuditLogger
from ..constants import (
    SUPPORTED_ENGINE_VERSIONS,
    get_vendor_versions,
    reload_supported_engine_versions,
)
from ..celery_app import celery_app
from ..routers.cluster_upgrade import (
    _detect_mariadb_version_from_node,
    _normalize_mariadb_version_for_comparison,
)
from ..services.version_matrix import (
    get_version_matrix_summary,
    check_os_compatibility,
    check_db_compatibility,
    get_os_compatibility_for_db,
    api_get_compatibility_info,
    reload_version_matrix,
    get_ui_meta_catalog,
)
from ..services.prom_sd import default_prom_sd_dir

logger = logging.getLogger(__name__)

COMPONENT_CATEGORY_MAP: Dict[str, str] = {
    "postgresql": "Database",
    "mysql": "Database",
    "galera": "Database",
    "backup": "Backup",
    "monitoring": "Monitoring",
    "system": "Infrastructure",
    "maintenance": "Maintenance",
}

ALERT_RUNBOOKS: Dict[str, str] = {
    "PostgresPrimaryDown": "https://runbooks.example.com/postgres/primary-down",
    "PostgresReplicaDown": "https://runbooks.example.com/postgres/replica-down",
    "PostgresReplicationLagTooHigh": "https://runbooks.example.com/postgres/replication-lag",
    "PostgresReplicationLagWarning": "https://runbooks.example.com/postgres/replication-lag",
    "PostgresExporterDown": "https://runbooks.example.com/monitoring/postgres-exporter",
    "PostgresNoReplicas": "https://runbooks.example.com/postgres/no-replicas",
    "PostgresWalArchivingStopped": "https://runbooks.example.com/postgres/wal-archiving",
    "PostgresBackupFailed": "https://runbooks.example.com/postgres/backup-failure",
    "PostgresBackupStale": "https://runbooks.example.com/postgres/backup-stale",
    "BackupJobFailed": "https://runbooks.example.com/postgres/backup-failure",
    "BackupStale": "https://runbooks.example.com/postgres/backup-stale",
    "NodeDown": "https://runbooks.example.com/system/node-down",
    "MysqlDown": "https://runbooks.example.com/mysql/instance-down",
    "MysqldExporterDown": "https://runbooks.example.com/monitoring/mysqld-exporter",
    "GaleraNodeNotReady": "https://runbooks.example.com/galera/node-not-ready",
    "GaleraNodeNotSynced": "https://runbooks.example.com/galera/node-not-synced",
    "GaleraClusterSizeLow": "https://runbooks.example.com/galera/cluster-size",
    "DatabaseNodeOffline": "https://runbooks.example.com/system/node-offline",
    "HighMemoryUsage": "https://runbooks.example.com/system/high-memory",
    "DiskSpaceLow": "https://runbooks.example.com/system/disk-space-low",
    "PostgresHighDiskUsage": "https://runbooks.example.com/system/disk-usage",
    "PostgresTooManyConnections": "https://runbooks.example.com/postgres/connections",
    "PostgresHighCPU": "https://runbooks.example.com/system/high-cpu",
    "PostgresCacheHitRatioLow": "https://runbooks.example.com/postgres/cache-hit",
    "PostgresSlowQueries": "https://runbooks.example.com/postgres/slow-queries",
    "postgresql": "https://runbooks.example.com/postgres/overview",
    "mysql": "https://runbooks.example.com/mysql/overview",
    "galera": "https://runbooks.example.com/galera/overview",
    "backup": "https://runbooks.example.com/postgres/backup-overview",
    "monitoring": "https://runbooks.example.com/monitoring/overview",
    "system": "https://runbooks.example.com/system/overview",
    "maintenance": "https://runbooks.example.com/postgres/maintenance",
    "PostgresNodeMaintenanceActive": "https://runbooks.example.com/postgres/maintenance",
    "MySQLNodeMaintenanceActive": "https://runbooks.example.com/mysql/maintenance",
}

router = APIRouter(prefix="/clusters", tags=["clusters"])


# ============================================================================
# VERSION MATRIX ENDPOINTS
# ============================================================================

@router.get("/version-matrix", summary="Get version compatibility matrix")
async def get_version_matrix():
    """
    Get the complete version compatibility matrix for OS and databases.
    This includes supported versions, deprecation warnings, and EOL dates.
    """
    try:
        return get_version_matrix_summary()
    except Exception as e:
        logger.error(f"Error getting version matrix: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/version-matrix/compatibility", summary="Check OS and DB compatibility")
async def check_compatibility(
    db_type: str = Query(..., description="Database type: postgresql, mariadb, mysql, redis"),
    db_version: str = Query(..., description="Database version"),
    os_name: Optional[str] = Query(None, description="Target OS name (e.g., ubuntu, debian, rhel)"),
    os_version: Optional[str] = Query(None, description="Target OS version (e.g., 24.04, 12)")
):
    """
    Check compatibility for a specific database and optionally a target OS.
    Returns detailed compatibility information including warnings.
    """
    try:
        return api_get_compatibility_info(db_type, db_version, os_name, os_version)
    except Exception as e:
        logger.error(f"Error checking compatibility: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/version-matrix/os/{db_type}/{db_version}", summary="Get OS compatibility for database version")
async def get_os_for_db(
    db_type: str,
    db_version: str
):
    """
    Get list of compatible OS versions for a specific database version.
    """
    try:
        return get_os_compatibility_for_db(db_type, db_version)
    except Exception as e:
        logger.error(f"Error getting OS compatibility: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/version-matrix/reload", summary="Reload version matrix from file")
async def reload_matrix():
    """
    Force reload the version matrix from the YAML file.
    Use this after updating the version_matrix.yml file.
    """
    try:
        reload_version_matrix()
        engines = reload_supported_engine_versions()
        return {
            "status": "success",
            "message": "Version matrix reloaded",
            "vendor_count": len(engines),
        }
    except Exception as e:
        logger.error(f"Error reloading version matrix: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# END VERSION MATRIX ENDPOINTS
# ============================================================================


def build_prometheus_client(cluster: Optional[Cluster]) -> PrometheusClient:
    base_url: Optional[str] = None
    if cluster and isinstance(cluster.labels, dict):
        base_url = cluster.labels.get("prometheus_url")
    return PrometheusClient(base_url=base_url)

def get_db():
    if SessionLocal is None:
        from ..database import get_session_local
        session_local = get_session_local()
        if session_local is None:
            raise HTTPException(status_code=503, detail="Database connection not available")
        db = session_local()
    else:
        db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class PgStatStatementsNotAvailable(Exception):
    """Raised when pg_stat_statements cannot be used on the target cluster."""


DEFAULT_QUERY_MONITOR_SETTINGS = {
    "sampling_interval_ms": 30000,
    "top_queries_limit": 25,
    "outlier_min_samples": 100,
    "outlier_sigma_threshold": 2.0,
    "retention_hours": 168,
}


class QueryMonitorSettingsModel(BaseModel):
    sampling_interval_ms: int = Field(ge=1000, le=3600000)
    top_queries_limit: int = Field(ge=10, le=200)
    outlier_min_samples: int = Field(ge=10, le=2000)
    outlier_sigma_threshold: float = Field(gt=0.0, le=10.0)


class TuningRecommendation(BaseModel):
    key: str
    title: str
    description: str
    scope: Literal["postgres", "os", "prometheus", "mysql", "mongodb", "redis", "clickhouse"]
    current_value: Optional[str] = None
    recommended_value: Optional[str] = None
    restart_required: bool = False
    risk: Literal["low", "medium", "high"] = "low"
    estimated_impact: Optional[str] = None
    cost_impact: Optional[str] = None  # up|down|neutral description


class ApplyTuningRequest(BaseModel):
    selections: List[str] = Field(default_factory=list, description="Selected recommendation keys to apply")
    maintenance_window: Optional[str] = Field(default=None, description="ISO datetime or cron-like window for restart-required items")
    dry_run: bool = False


def _infer_os_from_labels(cluster: "Cluster") -> Tuple[str, Optional[str]]:
    """
    Returns (os_family, os_version)
    Looks into cluster.labels and node labels if available.
    """
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    os_family = (labels.get("os") or labels.get("os_family") or labels.get("distro") or "").lower()
    os_version = labels.get("os_version") or labels.get("distro_version")
    if not os_family:
        # Try to derive from node labels if any
        try:
            if cluster.nodes:
                node_labels = cluster.nodes[0].labels or {}
                os_family = (node_labels.get("os") or node_labels.get("os_family") or node_labels.get("distro") or "").lower()
                os_version = os_version or node_labels.get("os_version") or node_labels.get("distro_version")
        except Exception:
            pass
    if os_family.startswith("ubuntu") or os_family.startswith("debian"):
        return ("debian", os_version)
    if os_family.startswith("centos") or os_family.startswith("rhel") or os_family.startswith("rocky") or os_family.startswith("almalinux"):
        return ("rhel", os_version)
    if os_family:
        return (os_family, os_version)
    return ("unknown", None)


def _build_mysql_memory_recommendations() -> List[TuningRecommendation]:
    """InnoDB memory budget only. Per-connection buffers stay at server defaults."""
    return [
        TuningRecommendation(
            key="mysql.innodb_buffer_pool_size",
            title="Size InnoDB buffer pool from free RAM",
            description=(
                "Sets innodb_buffer_pool_size from memory still free on the database node. "
                "About 25% of safe RAM under 4 GB (max 1 GB), otherwise about 50% (max 8 GB). "
                "Refuses to apply when less than 0.5 GB is free."
            ),
            scope="mysql",
            current_value=None,
            recommended_value="25–50% of free RAM, capped",
            restart_required=False,
            risk="medium",
            estimated_impact="Better cache hit ratio without reserving a fixed 1 GB on small VMs.",
            cost_impact="up within the free-memory cap",
        ),
        TuningRecommendation(
            key="mysql.innodb_log_buffer_size",
            title="Keep the InnoDB log buffer small",
            description="Writes 16 MB on hosts under 4 GB, otherwise 64 MB. Applied in the config file and used after the next MySQL restart.",
            scope="mysql",
            current_value=None,
            recommended_value="16MB or 64MB",
            restart_required=True,
            risk="low",
            estimated_impact="Short transactions avoid extra disk sync without a large memory reservation.",
            cost_impact="neutral",
        ),
    ]


def _build_mongodb_memory_recommendations() -> List[TuningRecommendation]:
    """WiredTiger cache only, sized from free RAM on the node."""
    return [
        TuningRecommendation(
            key="mongodb.wiredtiger_cache_size_gb",
            title="Size WiredTiger cache from free RAM",
            description=(
                "Sets storage.wiredTiger.engineConfig.cacheSizeGB from memory still free on the database node. "
                "About 25% of safe RAM under 4 GB (max 1 GB), otherwise about 50% (max 8 GB). "
                "Refuses to apply when less than 0.5 GB is free. Takes effect after mongod restart."
            ),
            scope="mongodb",
            current_value=None,
            recommended_value="25–50% of free RAM, capped",
            restart_required=True,
            risk="medium",
            estimated_impact="Keeps the cache large enough for the working set without filling the host.",
            cost_impact="up within the free-memory cap",
        ),
    ]


def _build_redis_memory_recommendations() -> List[TuningRecommendation]:
    return [
        TuningRecommendation(
            key="redis.maxmemory",
            title="Size Redis maxmemory from free RAM",
            description=(
                "Sets maxmemory from memory still free on the database node. "
                "About 50% of safe RAM, at most 512 MB under 4 GB and 4 GB on larger hosts. "
                "Refuses to apply when less than 0.5 GB is free. Takes effect immediately."
            ),
            scope="redis",
            current_value=None,
            recommended_value="50% of free RAM, capped",
            restart_required=False,
            risk="medium",
            estimated_impact="Keeps the cache inside free memory so the host does not run out of RAM.",
            cost_impact="up within the free-memory cap",
        ),
    ]


def _build_clickhouse_memory_recommendations() -> List[TuningRecommendation]:
    return [
        TuningRecommendation(
            key="clickhouse.max_server_memory_usage",
            title="Cap ClickHouse memory from free RAM",
            description=(
                "Sets max_server_memory_usage from memory still free on the database node. "
                "About 40% of safe RAM under 4 GB (max 1 GB), otherwise about 50% (max 8 GB). "
                "Refuses to apply when less than 0.5 GB is free. Reloads ClickHouse config without a forced restart."
            ),
            scope="clickhouse",
            current_value=None,
            recommended_value="40–50% of free RAM, capped",
            restart_required=False,
            risk="medium",
            estimated_impact="Stops ClickHouse from taking most of the host RAM by default.",
            cost_impact="up within the free-memory cap",
        ),
    ]


def _postgres_version_major(cluster: "Cluster") -> int:
    ver = cluster.version or "14"
    try:
        major = int(ver.split(".")[0])
        return major
    except Exception:
        # Strip non-digits and try again
        digits = "".join([c for c in ver if c.isdigit()])
        if digits:
            try:
                return int(digits[0])
            except Exception:
                return 14
        return 14


def _build_version_and_os_aware_recommendations(cluster: "Cluster") -> List[TuningRecommendation]:
    """
    Produce conservative, version- and OS-aware recommendations with safe defaults.
    """
    recs: List[TuningRecommendation] = []
    pg_major = _postgres_version_major(cluster)
    os_family, _ = _infer_os_from_labels(cluster)

    # Shared buffers rule of thumb: ~25% RAM for OLTP, but without RAM info keep conservative and non-restart by default.
    # We surface it as planned change (restart_required=True) gated behind maintenance window.
    recs.append(TuningRecommendation(
        key="postgres.shared_buffers",
        title="Set shared_buffers from free RAM (about 20%, capped)",
        description="Uses free memory on the database node, not the control-plane host. Requires restart.",
        scope="postgres",
        current_value=None,
        recommended_value="About 20% of safe RAM, never more than 8GB, lower on small hosts",
        restart_required=True,
        risk="medium",
        estimated_impact="Throughput +5–20% in typical OLTP; depends on workload and RAM.",
        cost_impact="neutral (may increase memory usage; ensure capacity)",
    ))

    # work_mem per connection: conservative default based on version
    default_work_mem = "4MB" if pg_major <= 12 else "8MB"
    recs.append(TuningRecommendation(
        key="postgres.work_mem",
        title="Increase work_mem for sort/hash operations",
        description="Set a conservative per-session work_mem to reduce temp files under load.",
        scope="postgres",
        current_value=None,
        recommended_value=default_work_mem,
        restart_required=False,
        risk="low",
        estimated_impact="Lower temp file spill, improved query latency during sorts/aggregations.",
        cost_impact="up (slightly higher RAM per active sort/hash)",
    ))

    # autovacuum tuning more proactive
    recs.append(TuningRecommendation(
        key="postgres.autovacuum.naptime",
        title="Autovacuum more proactively",
        description="Reduce autovacuum_naptime to 15s to keep bloat in check for OLTP.",
        scope="postgres",
        current_value=None,
        recommended_value="15s",
        restart_required=False,
        risk="low",
        estimated_impact="Stabler table sizes and index health; smoother latency.",
        cost_impact="up (slightly higher background CPU/IO)",
    ))

    # wal_compression (>=9.5; safe for modern versions)
    if pg_major >= 13:
        recs.append(TuningRecommendation(
            key="postgres.wal_compression",
            title="Enable WAL compression",
            description="Reduce WAL size for update-heavy workloads.",
            scope="postgres",
            current_value=None,
            recommended_value="on",
            restart_required=False,
            risk="low",
            estimated_impact="Lower WAL volume; potential write amplification reduction.",
            cost_impact="neutral to up (more CPU for compression, less IO)",
        ))

    # OS-level: disable transparent huge pages on RHEL-like; keep guidance only if OS detected
    if os_family in ("rhel", "centos", "rocky", "almalinux", "debian"):
        recs.append(TuningRecommendation(
            key="os.transparent_hugepages",
            title="Disable Transparent Huge Pages",
            description="Avoid latency spikes from THP defrag on database workloads.",
            scope="os",
            current_value=None,
            recommended_value="disabled",
            restart_required=False,
            risk="low",
            estimated_impact="Smoother latencies under memory pressure.",
            cost_impact="neutral",
        ))

    # OS-level: Open file limits for PostgreSQL
    recs.append(TuningRecommendation(
        key="os.open_file_limits",
        title="Increase open file limits for PostgreSQL",
        description="Set nofile limits to 65536+ for postgres user to handle many connections and files.",
        scope="os",
        current_value=None,
        recommended_value="65536 (soft), 65536 (hard)",
        restart_required=False,
        risk="low",
        estimated_impact="Prevents 'too many open files' errors under high connection load.",
        cost_impact="neutral",
    ))

    # OS-level: Shared memory settings for PostgreSQL
    recs.append(TuningRecommendation(
        key="os.shared_memory",
        title="Configure shared memory for PostgreSQL",
        description="Set kernel.shmmax to about 25% of node RAM, capped by free memory. Does not reserve 8GB on small servers.",
        scope="os",
        current_value=None,
        recommended_value="25% of node RAM, at most half of free memory",
        restart_required=True,
        risk="medium",
        estimated_impact="Enables larger shared_buffers for better cache performance.",
        cost_impact="neutral",
    ))

    # OS-level: Network buffer sizes
    recs.append(TuningRecommendation(
        key="os.network_buffers",
        title="Optimize network buffer sizes",
        description="Increase net.core.somaxconn and related TCP buffers for high-throughput workloads.",
        scope="os",
        current_value=None,
        recommended_value="net.core.somaxconn=4096, net.ipv4.tcp_max_syn_backlog=4096",
        restart_required=False,
        risk="low",
        estimated_impact="Better handling of connection bursts and high concurrent connections.",
        cost_impact="neutral (slightly higher memory)",
    ))

    # OS-level: VM overcommit settings
    recs.append(TuningRecommendation(
        key="os.vm_overcommit",
        title="Configure VM overcommit for PostgreSQL",
        description="Set vm.overcommit_memory=2 to prevent OOM kills of PostgreSQL processes.",
        scope="os",
        current_value=None,
        recommended_value="vm.overcommit_memory=2",
        restart_required=False,
        risk="low",
        estimated_impact="Prevents unexpected OOM kills; PostgreSQL manages its own memory.",
        cost_impact="neutral",
    ))

    # Prometheus: retention tuning suggestion
    recs.append(TuningRecommendation(
        key="prometheus.retention",
        title="Right-size Prometheus retention",
        description="Adjust retention to fit storage budget (e.g., 15–30 days).",
        scope="prometheus",
        current_value=None,
        recommended_value="15d",
        restart_required=False,
        risk="low",
        estimated_impact="Lower storage usage, faster queries on recent windows.",
        cost_impact="down (less storage)",
    ))

    return recs


def _extract_rw_host_port(cluster: "Cluster") -> Tuple[Optional[str], Optional[int]]:
    if not cluster.endpoints or not isinstance(cluster.endpoints, dict):
        # Try fallback from nodes if endpoints missing
        try:
            primary_nodes = [n for n in getattr(cluster, "nodes", []) if n.role in ("primary", "leader")]
            candidate = primary_nodes[0] if primary_nodes else (getattr(cluster, "nodes", [])[:1] or [None])[0]
            if candidate and getattr(candidate, "ip", None):
                labels = getattr(candidate, "labels", {}) or {}
                port = None
                for key in ("server_port", "port", "postgresql_port"):
                    if labels.get(key):
                        try:
                            port = int(labels.get(key))
                            break
                        except Exception:
                            continue
                port = port or 5432
                return (candidate.ip, port)
        except Exception:
            pass
        return (None, None)
    rw = cluster.endpoints.get("read_write")
    if not rw or not isinstance(rw, str):
        # Same fallback path if read_write missing
        try:
            primary_nodes = [n for n in getattr(cluster, "nodes", []) if n.role in ("primary", "leader")]
            candidate = primary_nodes[0] if primary_nodes else (getattr(cluster, "nodes", [])[:1] or [None])[0]
            if candidate and getattr(candidate, "ip", None):
                labels = getattr(candidate, "labels", {}) or {}
                port = None
                for key in ("server_port", "port", "postgresql_port"):
                    if labels.get(key):
                        try:
                            port = int(labels.get(key))
                            break
                        except Exception:
                            continue
                port = port or 5432
                return (candidate.ip, port)
        except Exception:
            pass
        return (None, None)
    m = re.match(r"^([^:]+):(\d+)$", rw.strip())
    if not m:
        return (None, None)
    host = m.group(1)
    try:
        port = int(m.group(2))
    except ValueError:
        port = None
    return (host, port)


# ============================================================
# Dashboard Endpoints
# ============================================================

@router.get("/dashboard/metrics")
async def get_dashboard_metrics(request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Get dashboard metrics including operational score, scheduled backups,
    pending approvals, and optimization insights (scoped to active tenant).
    """
    try:
        from ..services import tenancy as tenancy_svc

        org_id = tenancy_svc.resolve_active_organization_id(request, db)
        clusters_q = db.query(Cluster).filter(
            Cluster.status != "deleted",
            Cluster.status != "deleting",
        )
        clusters_q = tenancy_svc.filter_clusters_by_org(clusters_q, org_id)
        total_clusters = clusters_q.count()
        ready_clusters = clusters_q.filter(Cluster.status == "ready").count()

        # Calculate operational score (based on cluster health)
        if total_clusters > 0:
            operational_score = round((ready_clusters / total_clusters) * 100, 1)
        else:
            # Empty tenant: no score yet (not a fake 100%)
            operational_score = None

        # Determine grade based on score
        if operational_score is None:
            grade = "—"
        elif operational_score >= 99:
            grade = "AAA"
        elif operational_score >= 95:
            grade = "AA"
        elif operational_score >= 90:
            grade = "A"
        elif operational_score >= 80:
            grade = "B"
        elif operational_score >= 70:
            grade = "C"
        else:
            grade = "D"

        backup_q = db.query(BackupPlan).filter(BackupPlan.enabled == True)
        pending_q = db.query(Cluster).filter(
            Cluster.status.in_(["failed", "error", "degraded"]),
            Cluster.status != "deleted",
        )
        if org_id:
            cluster_ids = tenancy_svc.cluster_ids_subquery(db, org_id)
            backup_q = backup_q.filter(BackupPlan.cluster_id.in_(cluster_ids))
            pending_q = tenancy_svc.filter_clusters_by_org(pending_q, org_id)

        scheduled_backups = backup_q.count()
        pending_approvals = pending_q.count()
        optimization_insights = 0

        return {
            "operational_score": {
                "score": operational_score,
                "grade": grade,
            },
            "scheduled_backups": scheduled_backups,
            "pending_approvals": pending_approvals,
            "optimization_insights": optimization_insights,
            "total_clusters": total_clusters,
            "ready_clusters": ready_clusters,
        }
    except Exception as e:
        logger.error(f"Error fetching dashboard metrics: {e}")
        return {
            "operational_score": {"score": None, "grade": "N/A"},
            "scheduled_backups": 0,
            "pending_approvals": 0,
            "optimization_insights": 0,
            "total_clusters": 0,
            "ready_clusters": 0,
            "error": str(e),
        }


def _cluster_effective_region(cluster: Cluster) -> str:
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    r = (labels.get("region") or cluster.region or "").strip()
    return r or "unknown"


def _footprint_bucket(region: str, environment: str) -> str:
    """Classify cluster into americas | emea | apac | gov | other (unclassified → gov card as enclaves)."""
    r = (region or "").lower().strip()
    e = (environment or "").lower().strip()
    gov_env = any(
        x in e
        for x in (
            "gov",
            "government",
            "regulated",
            "fedramp",
            "defense",
            "classified",
            "il5",
            "il6",
            "compliance",
        )
    )
    gov_reg = any(
        x in r
        for x in (
            "us-gov",
            "govcloud",
            "gov-",
            "il5",
            "il-central",
            "sc2s",
            "cvg",
            "fedramp",
        )
    )
    if gov_env or gov_reg:
        return "gov"
    if r.startswith("ap-") or r.startswith("apac"):
        return "apac"
    if any(
        x in r
        for x in (
            "asia",
            "australia",
            "japan",
            "singapore",
            "india",
            "korea",
            "hongkong",
            "jakarta",
            "taiwan",
            "osaka",
            "tokyo",
            "mumbai",
            "sydney",
            "seoul",
            "auckland",
            "ap-south",
            "ap-northeast",
            "ap-southeast",
            "ap-east",
        )
    ):
        return "apac"
    if r.startswith("eu-") or r.startswith("me-"):
        return "emea"
    if any(
        x in r
        for x in (
            "europe",
            "africa",
            "london",
            "ireland",
            "frankfurt",
            "paris",
            "stockholm",
            "milan",
            "zurich",
            "telaviv",
            "dubai",
            "bahrain",
            "netherlands",
            "belgium",
            "finland",
            "norway",
            "spain",
            "italy",
            "germany",
            "france",
            "sweden",
            "poland",
            "southafrica",
            "middleeast",
            "uksouth",
            "ukwest",
        )
    ):
        return "emea"
    if (
        r.startswith(("us-", "ca-", "sa-", "na-"))
        or any(
            x in r
            for x in (
                "americas",
                "brazil",
                "canada",
                "mexico",
                "virginia",
                "ohio",
                "oregon",
                "california",
                "texas",
                "montreal",
                "toronto",
                "sao",
                "westus",
                "eastus",
                "centralus",
                "northamerica",
                "southamerica",
            )
        )
        or r in ("us", "usa", "north america", "south america")
    ):
        return "americas"
    return "other"


def _format_footprint_line(n_distinct_regions: int, n_clusters: int, unit: str) -> str:
    if n_clusters == 0:
        return f"0 {unit}"
    plural = "clusters" if n_clusters != 1 else "cluster"
    return f"{n_distinct_regions} {unit} · {n_clusters} {plural}"


def _format_relative_activity(max_updated: Optional[datetime]) -> str:
    if not max_updated:
        return "No activity timestamp"
    now = datetime.now(timezone.utc)
    if max_updated.tzinfo is None:
        max_updated = max_updated.replace(tzinfo=timezone.utc)
    secs = int((now - max_updated).total_seconds())
    if secs < 0:
        secs = 0
    if secs < 60:
        return f"Updated {secs}s ago"
    if secs < 3600:
        return f"Updated {secs // 60}m ago"
    if secs < 86400:
        return f"Updated {secs // 3600}h ago"
    return f"Updated {secs // 86400}d ago"


def _stats_for_bucket(items: List[Cluster]) -> Tuple[int, int, Optional[datetime]]:
    if not items:
        return (0, 0, None)
    regions = {_cluster_effective_region(c) for c in items}
    regions.discard("")
    max_u = max((c.updated_at for c in items if c.updated_at), default=None)
    return (len(regions), len(items), max_u)


@router.get("/dashboard/global-footprint")
async def get_global_footprint(request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Footprint derived from stored clusters for the active tenant.
    Only non-empty region buckets are returned (empty tenants get []).
    """
    try:
        from ..services import tenancy as tenancy_svc

        org_id = tenancy_svc.resolve_active_organization_id(request, db)
        q = db.query(Cluster).filter(
            Cluster.status != "deleted",
            Cluster.status != "deleting",
        )
        q = tenancy_svc.filter_clusters_by_org(q, org_id)
        clusters = q.all()
        buckets: Dict[str, List[Cluster]] = defaultdict(list)
        for c in clusters:
            reg = _cluster_effective_region(c)
            b = _footprint_bucket(reg, c.environment or "")
            buckets[b].append(c)

        americas = buckets["americas"]
        emea = buckets["emea"]
        apac = buckets["apac"]
        gov_list = buckets["gov"] + buckets["other"]

        ar, ac, am = _stats_for_bucket(americas)
        er, ec, em = _stats_for_bucket(emea)
        pr, pc, pm = _stats_for_bucket(apac)
        gr, gc, gm = _stats_for_bucket(gov_list)

        distinct_all = len({_cluster_effective_region(c) for c in clusters})

        candidates = [
            {
                "continent": "Americas",
                "footprint": _format_footprint_line(ar, ac, "regions"),
                "subtitle": _format_relative_activity(am),
                "clusters": ac,
            },
            {
                "continent": "EMEA",
                "footprint": _format_footprint_line(er, ec, "regions"),
                "subtitle": _format_relative_activity(em),
                "clusters": ec,
            },
            {
                "continent": "APAC",
                "footprint": _format_footprint_line(pr, pc, "regions"),
                "subtitle": _format_relative_activity(pm),
                "clusters": pc,
            },
            {
                "continent": "Gov / Regulated",
                "footprint": _format_footprint_line(gr, gc, "enclaves"),
                "subtitle": _format_relative_activity(gm),
                "clusters": gc,
            },
        ]
        # Hide empty marketing-style cards for new tenants
        footprint = [
            {k: v for k, v in card.items() if k != "clusters"}
            for card in candidates
            if (card.get("clusters") or 0) > 0
        ]

        return {
            "footprint": footprint,
            "total_clusters": len(clusters),
            "distinct_regions": distinct_all,
        }
    except Exception as e:
        logger.error(f"Error fetching global footprint: {e}")
        return {
            "footprint": [],
            "total_clusters": 0,
            "distinct_regions": 0,
            "error": str(e),
        }


@router.get("/{cluster_id}/tuning/recommendations", response_model=List[TuningRecommendation])
def get_tuning_recommendations(cluster_id: str, db: Session = Depends(get_db)) -> List[TuningRecommendation]:
    from ..models import Node
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_mongo = "mongo" in engine_lower
    is_redis = engine_lower.startswith("redis") or engine_lower == "valkey" or "redis" in engine_lower
    is_clickhouse = engine_lower == "clickhouse"
    if not is_postgres and not is_mysql and not is_mongo and not is_redis and not is_clickhouse:
        raise HTTPException(status_code=400, detail="Auto tuning currently supports PostgreSQL, MySQL, MongoDB, Redis, Valkey, and ClickHouse only")
    
    # Eager load nodes for endpoint extraction
    cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()

    if is_mysql:
        return _build_mysql_memory_recommendations()
    if is_mongo:
        return _build_mongodb_memory_recommendations()
    if is_redis:
        return _build_redis_memory_recommendations()
    if is_clickhouse:
        return _build_clickhouse_memory_recommendations()

    recs = _build_version_and_os_aware_recommendations(cluster)

    # Try to enrich with current Postgres values
    host, port = _extract_rw_host_port(cluster)
    db_user = "postgres"
    db_password = "postgres"
    if isinstance(cluster.labels, dict):
        db_user = (cluster.labels.get("db_user") or db_user)
        db_password = (cluster.labels.get("db_password") or db_password)
    
    # Also try to get credentials from payload if available in recent jobs
    if not db_password or db_password == "postgres":
        try:
            from ..models import Job
            recent_job = db.query(Job).filter(
                Job.cluster_id == cluster.id,
                Job.type.in_(["provision_cluster", "apply_tuning"])
            ).order_by(Job.started_at.desc()).first()
            if recent_job and isinstance(recent_job.payload, dict):
                node_cfg = recent_job.payload.get("node_config") or {}
                if node_cfg.get("db_password"):
                    db_password = node_cfg.get("db_password")
                if (not db_user or db_user == "postgres") and node_cfg.get("db_user"):
                    db_user = node_cfg.get("db_user")
        except Exception:
            pass  # Fallback to defaults
    
    if host and port:
        try:
            import logging
            logger = logging.getLogger(__name__)
            logger.info(f"Connecting to PostgreSQL at {host}:{port} as {db_user} to read current config values")
            with connect(host=host, port=port, user=db_user, password=db_password, dbname="postgres", connect_timeout=5, row_factory=dict_row) as conn:
                with conn.cursor() as cur:
                    # Map recommendation keys to PostgreSQL GUC names
                    # Using pg_settings view is more reliable than SHOW command
                    to_show = {
                        "postgres.shared_buffers": "shared_buffers",
                        "postgres.work_mem": "work_mem",
                        "postgres.autovacuum.naptime": "autovacuum_naptime",
                        "postgres.wal_compression": "wal_compression",
                    }
                    current_map: Dict[str, str] = {}
                    
                    # Try to read all settings at once using pg_settings view (more reliable)
                    try:
                        # Query pg_settings for all parameters we need
                        guc_names = list(to_show.values())
                        placeholders = ",".join(["%s"] * len(guc_names))
                        cur.execute(
                            f"SELECT name, setting, unit FROM pg_settings WHERE name IN ({placeholders})",
                            tuple(guc_names)
                        )
                        rows = cur.fetchall()
                        for row in rows:
                            if isinstance(row, dict):
                                name = row.get("name")
                                setting = row.get("setting")
                                unit = row.get("unit")
                                if name and setting is not None:
                                    # Find the recommendation key for this GUC
                                    for key, guc in to_show.items():
                                        if guc == name:
                                            # Format value with unit if available
                                            value_str = str(setting).strip()
                                            if unit and unit != "":
                                                value_str = f"{value_str} {unit}"
                                            current_map[key] = value_str
                                            logger.debug(f"Read {key} ({guc}) = {current_map[key]} from pg_settings")
                                            break
                    except Exception as e:
                        logger.warning(f"Failed to read from pg_settings, falling back to SHOW commands: {e}")
                        # Fallback to SHOW commands if pg_settings query fails
                        for key, guc in to_show.items():
                            try:
                                cur.execute(f"SHOW {guc}")
                                row = cur.fetchone()
                                if row:
                                    # Extract value: dict_row may use 'setting' or the GUC name as key
                                    value = None
                                    if isinstance(row, dict):
                                        value = row.get("setting") or row.get(guc) or row.get("show") or row.get("value")
                                        if value is None and row:
                                            value = next(iter(row.values()), None)
                                    elif isinstance(row, (list, tuple)) and len(row) > 0:
                                        value = row[0]
                                    
                                    if value is not None:
                                        current_map[key] = str(value).strip()
                                        logger.debug(f"Read {key} ({guc}) = {current_map[key]} from SHOW")
                            except Exception as e2:
                                logger.warning(f"Failed to read {guc} for {key}: {e2}")
                                continue
                    
                    # Set current values for recommendations
                    for r in recs:
                        if r.key in current_map:
                            r.current_value = current_map[r.key]
                            logger.info(f"Set current_value for {r.key} = {r.current_value}")
                        elif r.scope == "postgres" and r.current_value is None:
                            # Log when we couldn't read a PostgreSQL parameter
                            logger.debug(f"Could not read current value for {r.key} (scope: {r.scope})")
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            error_msg = str(e).lower()
            if "connection" in error_msg or "refused" in error_msg or "timeout" in error_msg:
                logger.warning(f"Failed to connect to PostgreSQL at {host}:{port} to read current values: {e}")
                logger.info("Current values will not be displayed. Please ensure:")
                logger.info(f"  1. PostgreSQL is running and accessible at {host}:{port}")
                logger.info(f"  2. Database credentials are correct (user: {db_user})")
                logger.info(f"  3. Network connectivity from control-plane to {host}:{port}")
            else:
                logger.warning(f"Error reading current PostgreSQL values: {e}")
    else:
        import logging
        logger = logging.getLogger(__name__)
        if not host:
            logger.warning("Could not extract read-write endpoint from cluster. Current values will not be displayed.")
            logger.info("Please ensure cluster has endpoints configured or nodes are registered.")
        elif not port:
            logger.warning(f"Could not extract port from cluster endpoint. Host: {host}")
    
    return recs


@router.post("/{cluster_id}/tuning/apply")
def apply_tuning(cluster_id: str, body: ApplyTuningRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    from ..services.tenant_license import organization_for_cluster, require_feature

    require_feature(organization_for_cluster(db, cluster_id), "tuning")
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_mongo = "mongo" in engine_lower
    is_redis = engine_lower.startswith("redis") or engine_lower == "valkey" or "redis" in engine_lower
    is_clickhouse = engine_lower == "clickhouse"
    if not is_postgres and not is_mysql and not is_mongo and not is_redis and not is_clickhouse:
        raise HTTPException(status_code=400, detail="Auto tuning currently supports PostgreSQL, MySQL, MongoDB, Redis, Valkey, and ClickHouse only")

    # Memory on this API host is not the database node. Node RAM is checked over SSH before apply.
    try:
        import psutil
        mem_info = psutil.virtual_memory()
        logger = logging.getLogger(__name__)
        logger.info(
            "Control-plane memory %.1f%% used; database node memory is validated separately",
            mem_info.percent,
        )
    except Exception:
        pass

    from ..models import Job
    job = Job(
        id=str(uuid.uuid4()),
        type="apply_tuning",
        cluster_id=cluster.id,
        status="queued",
        payload={
            "selections": body.selections,
            "maintenance_window": body.maintenance_window,
            "dry_run": bool(body.dry_run),
        },
    )
    db.add(job)
    db.commit()

    # Enqueue Celery task
    try:
        from ..tasks.tuning import apply_recommendations as apply_recommendations_task
        apply_recommendations_task.delay(job.id)
    except Exception as e:
        # If Celery dispatch fails, mark job failed
        job.status = "failed"
        job.error_message = f"Failed to enqueue tuning job: {e}"
        db.commit()
        raise HTTPException(status_code=500, detail=job.error_message)

    return {"job_id": job.id, "status": "queued"}


class QueryMonitorSettingsResponse(BaseModel):
    cluster_id: str
    settings: QueryMonitorSettingsModel
    defaults: QueryMonitorSettingsModel


class AdvisorEvidence(BaseModel):
    label: str
    value: str
    description: Optional[str] = None


class AdvisorRecommendationModel(BaseModel):
    id: str
    category: str
    severity: Literal["info", "warning", "critical"]
    title: str
    summary: str
    recommendation: str
    impact: str
    instance: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    evidence: List[AdvisorEvidence] = Field(default_factory=list)


class AdvisorInsightsResponse(BaseModel):
    cluster_id: str
    generated_at: datetime
    total: int
    severity_counts: Dict[str, int]
    recommendations: List[AdvisorRecommendationModel]


class ClusterAlarmModel(BaseModel):
    id: str
    title: str
    severity: Literal["critical", "warning", "info", "unknown"]
    category: str
    state: Literal["firing", "pending", "inactive", "unknown"]
    cluster_id: str
    cluster_name: str
    hostname: Optional[str] = None
    labels: Dict[str, Any]
    annotations: Dict[str, Any]
    description: Optional[str] = None
    active_at: Optional[datetime] = None
    active_for_seconds: Optional[int] = None
    last_updated_at: Optional[datetime] = None
    generator_url: Optional[str] = None
    silenced: bool = False


class ClusterAlarmsResponse(BaseModel):
    cluster_id: str
    cluster_name: str
    fetched_at: datetime
    total: int
    severity_counts: Dict[str, int]
    alarms: List[ClusterAlarmModel]


class TableWithoutPrimaryKeyModel(BaseModel):
    database: str
    schema_name: str = Field(..., alias="schema", serialization_alias="schema")
    table: str
    row_estimate: Optional[int] = None
    total_bytes: Optional[int] = None

    model_config = {"populate_by_name": True}


class RedundantIndexInsightModel(BaseModel):
    database: str
    schema_name: str = Field(..., alias="schema", serialization_alias="schema")
    table: str
    redundant_index: str
    redundant_columns: List[str]
    covering_index: str
    covering_columns: List[str]
    recommendation: str
    redundant_index_size_bytes: Optional[int] = None
    covering_index_size_bytes: Optional[int] = None
    redundant_index_scans: Optional[int] = None
    covering_index_scans: Optional[int] = None

    model_config = {"populate_by_name": True}


class SchemaAnalyzerResponse(BaseModel):
    cluster_id: str
    generated_at: datetime
    tables_without_primary_keys: List[TableWithoutPrimaryKeyModel]
    redundant_indexes: List[RedundantIndexInsightModel]


TOP_QUERIES_SQL = """
SELECT
    db.datname AS database,
    u.usename AS username,
    s.queryid,
    s.calls,
    s.total_exec_time,
    s.mean_exec_time,
    s.min_exec_time,
    s.max_exec_time,
    s.stddev_exec_time,
    s.rows,
    s.shared_blks_hit,
    s.shared_blks_read,
    s.shared_blks_dirtied,
    s.shared_blks_written,
    s.temp_blks_read,
    s.temp_blks_written,
    s.local_blks_hit,
    s.local_blks_read,
    s.wal_bytes,
    LEFT(s.query, 2000) AS query
FROM pg_stat_statements s
JOIN pg_database db ON db.oid = s.dbid
LEFT JOIN pg_user u ON u.usesysid = s.userid
WHERE s.calls > 0
ORDER BY s.total_exec_time DESC
LIMIT %s
"""

PG_STATEMENTS_SNAPSHOT_SQL = """
SELECT
    s.queryid,
    s.calls,
    s.total_exec_time,
    s.mean_exec_time,
    s.stddev_exec_time,
    s.min_exec_time,
    s.max_exec_time,
    s.rows,
    s.wal_bytes,
    LEFT(s.query, 2000) AS query
FROM pg_stat_statements s
WHERE s.calls > 0
ORDER BY s.calls DESC
LIMIT %s
"""

OUTLIER_MIN_DELTA_CALLS = 100
OUTLIER_MIN_BASELINE_SAMPLES = 5
OUTLIER_SIGMA_THRESHOLD = 2.0
OUTLIER_MAX_STATEMENTS = 500


TABLES_WITHOUT_PRIMARY_KEY_SQL = """
SELECT
    current_database() AS database_name,
    n.nspname AS schema_name,
    c.relname AS table_name,
    pg_total_relation_size(c.oid) AS total_bytes,
    pg_stat_get_live_tuples(c.oid) AS row_estimate
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
  AND n.nspname NOT IN ('pg_catalog', 'information_schema')
  AND NOT EXISTS (
      SELECT 1
      FROM pg_constraint con
      WHERE con.conrelid = c.oid
        AND con.contype = 'p'
  )
ORDER BY pg_stat_get_live_tuples(c.oid) DESC NULLS LAST, pg_total_relation_size(c.oid) DESC NULLS LAST
LIMIT 250;
"""


INDEX_METADATA_SQL = """
WITH index_columns AS (
    SELECT
        i.indexrelid,
        array_agg(att.attname ORDER BY cols.ordinality) FILTER (WHERE att.attname IS NOT NULL) AS column_names
    FROM pg_index i
    JOIN pg_class tbl ON tbl.oid = i.indrelid
    JOIN pg_namespace ns ON ns.oid = tbl.relnamespace
    LEFT JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS cols(attnum, ordinality) ON true
    LEFT JOIN pg_attribute att ON att.attrelid = tbl.oid AND att.attnum = cols.attnum
    WHERE ns.nspname NOT IN ('pg_catalog', 'information_schema')
      AND tbl.relkind = 'r'
    GROUP BY i.indexrelid
)
SELECT
    current_database() AS database_name,
    ns.nspname AS schema_name,
    tbl.relname AS table_name,
    idx.relname AS index_name,
    COALESCE(ic.column_names, ARRAY[]::text[]) AS column_names,
    pg_relation_size(idx.oid) AS index_size_bytes,
    COALESCE(st.idx_scan, 0) AS idx_scan,
    COALESCE(st.idx_tup_read, 0) AS idx_tup_read,
    COALESCE(st.idx_tup_fetch, 0) AS idx_tup_fetch,
    i.indisunique,
    i.indisprimary,
    pg_get_expr(i.indpred, tbl.oid, true) AS predicate
FROM pg_index i
JOIN pg_class idx ON idx.oid = i.indexrelid
JOIN pg_class tbl ON tbl.oid = i.indrelid
JOIN pg_namespace ns ON ns.oid = tbl.relnamespace
LEFT JOIN index_columns ic ON ic.indexrelid = i.indexrelid
LEFT JOIN pg_stat_user_indexes st ON st.indexrelid = idx.oid
WHERE ns.nspname NOT IN ('pg_catalog', 'information_schema')
  AND tbl.relkind = 'r';
"""


def _normalize_cache_hit_ratio(value: Any) -> Optional[float]:
    """Return cache hit as 0–1, or None if missing/unusable.

    Accepts either a ratio (0.99) or a percent (99.0). Zero is kept as 0.0 only when
    explicitly provided — callers should avoid defaulting missing scrapes to 0.
    """
    if value is None:
        return None
    try:
        ratio = float(value)
    except (TypeError, ValueError):
        return None
    if ratio < 0:
        return None
    if ratio > 1.5:  # percent scale (CloudWatch / sql_activity)
        ratio = ratio / 100.0
    return min(ratio, 1.0)


def _cloud_advisor_instances(cluster: Cluster) -> List[Dict[str, Any]]:
    """Build advisor metric rows for Aurora/RDS from CloudWatch + live SQL (not postgres_exporter)."""
    from ..services import cloud_sql

    rows: List[Dict[str, Any]] = []
    try:
        overview = cloud_sql.overview(cluster)
        for row in overview.get("instances") or []:
            hit = _normalize_cache_hit_ratio(row.get("cacheHitRatio"))
            repl_ms = row.get("replicaLagMs")
            rows.append(
                {
                    "instance": str(row.get("instance") or "cloud"),
                    "status": row.get("status") or "running",
                    "connections": int(row.get("connections") or 0),
                    "activeConnections": int(row.get("activeConnections") or 0),
                    "maxConnections": int(row.get("maxConnections") or 0),
                    "cacheHitRatio": hit,
                    "slowQueriesPerSec": float(row.get("slowQueriesPerSec") or 0) or 0.0,
                    "replicationLag": (float(repl_ms) / 1000.0) if repl_ms is not None else 0.0,
                    "tps": float(row.get("tps") or 0) or 0.0,
                }
            )
    except Exception as exc:
        print(f"   [WARN] Cloud overview for advisors failed: {exc}")

    if rows:
        return rows

    # Fallback: single cluster-level SQL activity sample
    activity = cloud_sql.sql_activity(cluster)
    hit = _normalize_cache_hit_ratio(activity.get("cache_hit"))
    active = activity.get("active_connections")
    for node in cluster.nodes or []:
        host = getattr(node, "hostname", None) or getattr(node, "ip", None) or "cloud"
        role = (getattr(node, "role", None) or "").lower()
        if role in ("pgbouncer", "pooler", "proxysql", "haproxy", "load_balancer"):
            continue
        rows.append(
            {
                "instance": f"{host}:5432",
                "status": "running",
                "connections": int(active or 0),
                "activeConnections": int(active or 0),
                "maxConnections": 0,
                "cacheHitRatio": hit,
                "slowQueriesPerSec": 0.0,
                "replicationLag": 0.0,
                "tps": 0.0,
            }
        )
    return rows


def _generate_advisor_recommendations(
    cluster: Cluster,
    instances: List[Dict[str, Any]],
) -> Tuple[List[AdvisorRecommendationModel], Dict[str, int]]:
    severity_counts: Dict[str, int] = {"critical": 0, "warning": 0, "info": 0}
    recommendations: List[AdvisorRecommendationModel] = []
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    is_cloud = labels.get("cluster_type") == "cloud_managed"

    def register(
        *,
        severity: Literal["critical", "warning", "info"],
        category: str,
        title: str,
        summary: str,
        recommendation: str,
        impact: str,
        instance: Optional[str],
        evidence: List[AdvisorEvidence],
        tags: Optional[List[str]] = None,
    ) -> None:
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        recommendations.append(
            AdvisorRecommendationModel(
                id=str(uuid.uuid4()),
                category=category,
                severity=severity,
                title=title,
                summary=summary,
                recommendation=recommendation,
                impact=impact,
                instance=instance,
                tags=tags or [],
                evidence=evidence,
            )
        )

    for instance_metrics in instances:
        instance_name = instance_metrics.get("instance") or "unknown"
        status = (instance_metrics.get("status") or "").lower()
        
        # Skip PgBouncer / ProxySQL / HAProxy instances (never skip native DB ports:
        # 5432 Postgres, 3306 MySQL/MariaDB).
        if ":" in instance_name:
            try:
                port = int(instance_name.split(":")[-1])
                if port in (6432, 6033):  # PgBouncer, ProxySQL admin
                    continue
            except (ValueError, IndexError):
                pass

        instance_name_lower = instance_name.lower()
        if any(keyword in instance_name_lower for keyword in ["pgbouncer", "proxysql", "pooler", "haproxy"]):
            continue

        if status != "running":
            register(
                severity="critical",
                category="availability",
                title=f"Instance {instance_name} is not reporting as running",
                summary="Prometheus exporter or PostgreSQL instance appears offline.",
                recommendation=(
                    "Verify postgres_exporter and PostgreSQL services on the node. "
                    "Check systemd status, restart the exporter if needed, and confirm connectivity from Prometheus."
                ),
                impact="If the instance is offline, failover and read capacity will be impacted. Metrics will also be incomplete.",
                instance=instance_name,
                tags=["exporter", "monitoring", "availability"],
                evidence=[
                    AdvisorEvidence(label="Instance", value=instance_name),
                    AdvisorEvidence(label="Status", value=status or "unknown"),
                ],
            )
            continue

        max_connections = instance_metrics.get("maxConnections") or 0
        total_connections = instance_metrics.get("connections") or 0
        active_connections = instance_metrics.get("activeConnections") or 0
        cache_hit_ratio = _normalize_cache_hit_ratio(instance_metrics.get("cacheHitRatio"))
        slow_queries_per_sec = instance_metrics.get("slowQueriesPerSec") or 0.0
        replication_lag = instance_metrics.get("replicationLag") or 0.0
        tps = float(instance_metrics.get("tps") or 0)

        if max_connections > 0:
            utilisation = total_connections / max_connections
            active_util = active_connections / max_connections
            if utilisation >= 0.85 or active_util >= 0.75:
                severity: Literal["critical", "warning"] = "critical" if utilisation >= 0.95 or active_util >= 0.9 else "warning"
                register(
                    severity=severity,
                    category="connections",
                    title=f"High connection utilisation on {instance_name}",
                    summary=(
                        f"Connections are at {utilisation * 100:.0f}% of configured max_connections "
                        f"({total_connections}/{max_connections})."
                    ),
                    recommendation=(
                        "Introduce or tighten connection pooling (e.g. PgBouncer) and review application connection lifetime. "
                        "If the workload justifies it, raise max_connections together with shared_buffers adjustments."
                    ),
                    impact="Approaching max_connections can lead to connection errors and application downtime.",
                    instance=instance_name,
                    tags=["capacity", "connections"],
                    evidence=[
                        AdvisorEvidence(label="Active connections", value=str(active_connections)),
                        AdvisorEvidence(label="Total connections", value=str(total_connections)),
                        AdvisorEvidence(label="max_connections", value=str(max_connections)),
                    ],
                )

        # Ignore unknown scrapes and bare 0.0 with no activity — that is almost always
        # missing postgres_exporter / CloudWatch data, not a real 0% buffer cache.
        cache_looks_real = cache_hit_ratio is not None and not (
            cache_hit_ratio == 0.0 and total_connections == 0 and active_connections == 0 and tps == 0
        )
        if cache_looks_real and cache_hit_ratio is not None and cache_hit_ratio < 0.92:
            if is_cloud:
                cache_recommendation = (
                    "On Aurora/RDS, buffer cache is driven mainly by instance memory and working set size. "
                    "Confirm BufferCacheHitRatio in CloudWatch; Tuning Apply for shared_buffers has limited effect. "
                    "Consider a larger instance class or reducing sequential scans if the ratio stays low under load."
                )
            else:
                cache_recommendation = (
                    "Review shared_buffers, effective_cache_size, and workload patterns. "
                    "Ensure frequently accessed relations fit in memory and consider adding RAM or tuning caching parameters."
                )
            register(
                severity="warning" if cache_hit_ratio >= 0.85 else "critical",
                category="buffer_cache",
                title=f"Low buffer cache hit ratio on {instance_name}",
                summary=f"Cache hit ratio is {cache_hit_ratio * 100:.1f}%, below the recommended 95% threshold.",
                recommendation=cache_recommendation,
                impact="Low cache efficiency forces more disk reads, increasing latency and IO pressure.",
                instance=instance_name,
                tags=["performance", "memory"],
                evidence=[
                    AdvisorEvidence(label="Cache hit ratio", value=f"{cache_hit_ratio * 100:.1f}%"),
                    AdvisorEvidence(label="Instance", value=instance_name),
                    AdvisorEvidence(label="Source", value="cloudwatch/sql" if is_cloud else "prometheus"),
                ],
            )

        if slow_queries_per_sec and slow_queries_per_sec > 0.5:
            register(
                severity="warning",
                category="query_performance",
                title=f"Slow queries detected on {instance_name}",
                summary=f"Slow queries per second measured at {slow_queries_per_sec:.2f}.",
                recommendation=(
                    "Investigate pg_stat_statements for the heaviest queries and review execution plans. "
                    "Consider adding missing indexes or rewriting queries with high mean execution time."
                ),
                impact="Sustained slow queries can degrade overall throughput and user experience.",
                instance=instance_name,
                tags=["performance", "queries"],
                evidence=[
                    AdvisorEvidence(label="Slow queries /s", value=f"{slow_queries_per_sec:.2f}"),
                    AdvisorEvidence(label="Instance", value=instance_name),
                ],
            )

        if replication_lag and replication_lag > 5:
            severity: Literal["critical", "warning"] = "critical" if replication_lag >= 30 else "warning"
            register(
                severity=severity,
                category="replication",
                title=f"Replication lag on {instance_name}",
                summary=f"Standby replication lag observed at {replication_lag:.1f} seconds.",
                recommendation=(
                    "Inspect replica replay delays, network throughput, and disk performance. "
                    "Ensure replication slots are healthy and consider increasing wal_sender_timeout or bandwidth."
                ),
                impact="Replication lag increases failover recovery point objectives and can serve stale reads.",
                instance=instance_name,
                tags=["ha", "replication"],
                evidence=[
                    AdvisorEvidence(label="Replication lag (s)", value=f"{replication_lag:.1f}"),
                    AdvisorEvidence(label="Instance", value=instance_name),
                ],
            )

    # Cluster-level informational recommendation when no issues detected
    if not recommendations:
        engine_lower = (cluster.engine or "").lower()
        is_mysql = engine_lower in ("mysql", "mariadb", "percona")
        exporter_name = "mysql_exporter" if is_mysql else "postgres_exporter"
        
        if not instances:
            register(
                severity="info",
                category="observability",
                title=f"{cluster.engine or 'Database'} metrics unavailable",
                summary=f"No {exporter_name} metrics were returned for this cluster during the last scrape.",
                recommendation=(
                    f"Verify {exporter_name} is running on each node and that Prometheus targets report UP status. "
                    "Once metrics are ingested, advisor insights can surface optimisation recommendations."
                ),
                impact="Without exporter metrics the advisor cannot evaluate workload patterns or bottlenecks.",
                instance=None,
                evidence=[],
                tags=["monitoring"],
            )
            return recommendations, severity_counts

        register(
            severity="info",
            category="health",
            title=f"{cluster.name or 'Cluster'} looks healthy",
            summary=f"No obvious bottlenecks detected from {exporter_name} metrics in the last scrape.",
            recommendation=(
                "Continue to monitor workloads. "
                + ("Keep query monitor sampling enabled to detect regressions early." if is_mysql 
                   else "Schedule regular VACUUM/ANALYZE and keep query monitor sampling enabled to detect regressions early.")
            ),
            impact="Proactive monitoring helps catch regressions before they impact SLAs.",
            instance=None,
            evidence=[],
            tags=["observability"],
        )

    return recommendations, severity_counts


async def _append_infra_advisor_recommendations(
    cluster: Cluster,
    recommendations: List[AdvisorRecommendationModel],
    severity_counts: Dict[str, int],
) -> None:
    """Surface etcd / PgBouncer / HAProxy scrape health from Prometheus."""

    def register(
        *,
        severity: Literal["critical", "warning", "info"],
        category: str,
        title: str,
        summary: str,
        recommendation: str,
        impact: str,
        evidence: List[AdvisorEvidence],
        tags: Optional[List[str]] = None,
    ) -> None:
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        recommendations.append(
            AdvisorRecommendationModel(
                id=str(uuid.uuid4()),
                category=category,
                severity=severity,
                title=title,
                summary=summary,
                recommendation=recommendation,
                impact=impact,
                instance=None,
                tags=tags or ["infra"],
                evidence=evidence,
            )
        )

    cid = str(cluster.id)
    checks = [
        ("etcd", f'count(up{{job="etcd",cluster_id="{cid}"}} == 1)', f'count(up{{job="etcd",cluster_id="{cid}"}})'),
        ("pgbouncer_exporter", f'count(up{{job="pgbouncer_exporter",cluster_id="{cid}"}} == 1)', f'count(up{{job="pgbouncer_exporter",cluster_id="{cid}"}})'),
        ("haproxy_exporter", f'count(up{{job="haproxy_exporter",cluster_id="{cid}"}} == 1)', f'count(up{{job="haproxy_exporter",cluster_id="{cid}"}})'),
        ("mysqld_exporter", f'count(up{{job="mysqld_exporter",cluster_id="{cid}"}} == 1)', f'count(up{{job="mysqld_exporter",cluster_id="{cid}"}})'),
        ("proxysql", f'count(up{{job="proxysql",cluster_id="{cid}"}} == 1)', f'count(up{{job="proxysql",cluster_id="{cid}"}})'),
        ("redis_exporter", f'count(up{{job="redis_exporter",cluster_id="{cid}"}} == 1)', f'count(up{{job="redis_exporter",cluster_id="{cid}"}})'),
        ("mongodb_exporter", f'count(up{{job="mongodb_exporter",cluster_id="{cid}"}} == 1)', f'count(up{{job="mongodb_exporter",cluster_id="{cid}"}})'),
        ("clickhouse_exporter", f'count(up{{job="clickhouse_exporter",cluster_id="{cid}"}} == 1)', f'count(up{{job="clickhouse_exporter",cluster_id="{cid}"}})'),
    ]

    client = build_prometheus_client(cluster)

    async def _job_counts(job: str, up_q: str, total_q: str):
        try:
            up_res, total_res = await asyncio.gather(client.query(up_q), client.query(total_q))
            return job, int(client._extract_value(up_res) or 0), int(client._extract_value(total_res) or 0)
        except Exception:
            return job, 0, 0

    results = await asyncio.gather(*[_job_counts(job, up_q, total_q) for job, up_q, total_q in checks])
    for job, up, total in results:
        if total <= 0:
            continue
        if up < total:
            register(
                severity="critical" if up == 0 else "warning",
                category="availability",
                title=f"{job} targets not fully UP",
                summary=f"Prometheus reports {up}/{total} {job} targets UP for this cluster.",
                recommendation=(
                    f"Open Prometheus → Status → Targets and check {job}. "
                    "Verify the exporter/service is running and SD files under PROM_SD_DIR are current."
                ),
                impact="Blind spots in infra monitoring delay detection of DCS / pooler / LB failures.",
                evidence=[
                    AdvisorEvidence(label="Job", value=job),
                    AdvisorEvidence(label="UP", value=str(up)),
                    AdvisorEvidence(label="Total", value=str(total)),
                ],
                tags=["infra", "monitoring", job],
            )
        elif job == "etcd":
            try:
                leader = await client.query(
                    f'(max(dbone:etcd:has_leader{{cluster_id="{cid}"}}) or max(etcd_server_has_leader{{cluster_id="{cid}"}}))'
                )
                has_leader = client._extract_value(leader)
                if has_leader is not None and float(has_leader) < 1:
                    register(
                        severity="critical",
                        category="availability",
                        title="etcd has no leader",
                        summary="etcd_server_has_leader is 0 for this cluster's DCS.",
                        recommendation="Inspect etcd member health and network; Patroni cannot elect a leader without a healthy DCS.",
                        impact="PostgreSQL HA (Patroni) will stall without etcd quorum/leader.",
                        evidence=[AdvisorEvidence(label="has_leader", value=str(has_leader))],
                        tags=["infra", "etcd"],
                    )
            except Exception:
                pass


def _append_qan_advisor_recommendations(
    cluster: Cluster,
    db: Session,
    recommendations: List[AdvisorRecommendationModel],
    severity_counts: Dict[str, int],
) -> None:
    """PMM-style advisors from QAN history (top load / latency / temp / cache)."""
    from datetime import timedelta

    from ..services import qan_sampler as qan

    engine = (cluster.engine or "").lower()
    family = qan._engine_family(engine)
    if family not in ("postgres", "mysql", "redis", "mongodb", "clickhouse"):
        return

    def register(
        *,
        severity: Literal["critical", "warning", "info"],
        category: str,
        title: str,
        summary: str,
        recommendation: str,
        impact: str,
        evidence: List[AdvisorEvidence],
        tags: Optional[List[str]] = None,
    ) -> None:
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        recommendations.append(
            AdvisorRecommendationModel(
                id=str(uuid.uuid4()),
                category=category,
                severity=severity,
                title=title,
                summary=summary,
                recommendation=recommendation,
                impact=impact,
                instance=None,
                tags=tags or ["qan"],
                evidence=evidence,
            )
        )

    qan_source_hint = {
        "postgres": "Enable pg_stat_statements, then sample from Query Monitor → QAN history.",
        "mysql": "Enable performance_schema digests, then sample from Query Monitor → QAN history.",
        "redis": "Ensure Redis INFO commandstats is readable, then sample from Query Monitor → QAN history.",
        "mongodb": "Ensure serverStatus is readable, then sample from Query Monitor → QAN history.",
        "clickhouse": "Ensure system.query_log is available, then sample from Query Monitor → QAN history.",
    }.get(family or "", "Trigger a QAN sample from Query Monitor → QAN history.")

    try:
        to_ts = datetime.now(timezone.utc)
        from_ts = to_ts - timedelta(hours=6)
        agg = qan.aggregate_qan(
            db,
            str(cluster.id),
            from_ts,
            to_ts,
            limit=20,
            order_by="load",
        )
    except Exception as exc:
        print(f"   [WARN] QAN advisor enrichment failed: {exc}")
        return

    queries = agg.get("queries") or []
    if not queries:
        status = qan.qan_status(db, str(cluster.id))
        if not (status.get("sample_count") or status.get("sample_rows")):
            register(
                severity="info",
                category="query_analytics",
                title="No QAN history yet",
                summary="Query Analytics has not collected samples for this cluster in the last window.",
                recommendation=qan_source_hint,
                impact="Without QAN history, advisors cannot rank query load or latency regressions.",
                evidence=[],
                tags=["qan", "observability"],
            )
        return

    top = queries[0]
    load_pct = float(top.get("load_pct") or 0)
    mean_ms = float(top.get("mean_exec_time_ms") or 0)
    qtext = (top.get("query") or top.get("queryid") or "")[:160]
    if load_pct >= 35:
        register(
            severity="warning" if load_pct < 60 else "critical",
            category="query_load",
            title="Single query dominates cluster load",
            summary=f"Top query accounts for {load_pct:.1f}% of total execution time in the last 6h.",
            recommendation=(
                "Review the digest in Query Monitor → QAN history"
                + (
                    ", check EXPLAIN, and add/adjust indexes."
                    if family in ("postgres", "mysql", "clickhouse", "mongodb")
                    else ". Prefer SCAN over KEYS and reduce expensive collection reads."
                    if family == "redis"
                    else "."
                )
                + " Consider rewriting or caching this hot path."
            ),
            impact="One digest owning most load usually drives latency and CPU saturation.",
            evidence=[
                AdvisorEvidence(label="Load %", value=f"{load_pct:.1f}"),
                AdvisorEvidence(label="Mean latency (ms)", value=f"{mean_ms:.1f}"),
                AdvisorEvidence(label="Calls", value=str(int(top.get("calls") or 0))),
                AdvisorEvidence(label="Query", value=qtext),
            ],
            tags=["qan", "performance"],
        )

    latency_threshold_ms = 50.0 if family == "redis" else 500.0
    hot_latency = [
        q
        for q in queries
        if float(q.get("mean_exec_time_ms") or 0) >= latency_threshold_ms and float(q.get("calls") or 0) >= 10
    ]
    if hot_latency:
        q = hot_latency[0]
        register(
            severity="warning",
            category="query_latency",
            title="High mean latency digests in QAN history",
            summary=(
                f"{len(hot_latency)} digests with mean exec ≥ {latency_threshold_ms:.0f}ms (≥10 calls) in the last 6h; "
                f"worst mean {float(q.get('mean_exec_time_ms') or 0):.0f}ms."
            ),
            recommendation="Open QAN, sort by latency, and tune the slowest digests for this engine.",
            impact="High mean latency compounds under concurrency and hurts p95/p99 SLOs.",
            evidence=[
                AdvisorEvidence(label="Worst mean (ms)", value=f"{float(q.get('mean_exec_time_ms') or 0):.1f}"),
                AdvisorEvidence(label="Calls", value=str(int(q.get("calls") or 0))),
                AdvisorEvidence(label="Query", value=(q.get("query") or "")[:160]),
            ],
            tags=["qan", "latency"],
        )

    if family == "redis":
        dangerous = [
            q
            for q in queries
            if any(cmd in str(q.get("query") or "").upper() for cmd in ("KEYS", "FLUSHALL", "FLUSHDB", "SORT"))
        ]
        if dangerous:
            q = dangerous[0]
            register(
                severity="critical",
                category="redis_commands",
                title="Dangerous Redis commands seen in QAN",
                summary="QAN history includes KEYS/FLUSH*/SORT style commands that can block the instance.",
                recommendation="Replace KEYS with SCAN, avoid FLUSH* in production, and move heavy SORT to the application or a replica.",
                impact="Blocking commands freeze Redis and spike latency for all clients.",
                evidence=[
                    AdvisorEvidence(label="Command/digest", value=(q.get("query") or "")[:160]),
                    AdvisorEvidence(label="Calls", value=str(int(q.get("calls") or 0))),
                ],
                tags=["qan", "redis", "safety"],
            )

    if family == "postgres":
        temp_heavy = [
            q for q in queries
            if float(q.get("temp_blks_written") or 0) > 10000 and float(q.get("calls") or 0) >= 5
        ]
        if temp_heavy:
            q = temp_heavy[0]
            register(
                severity="warning",
                category="temp_io",
                title="Queries spilling to temporary files",
                summary="QAN shows digests writing significant temp blocks — likely work_mem / sort / hash spills.",
                recommendation=(
                    "Increase work_mem carefully for the session/role, or rewrite queries to reduce sort/hash size. "
                    "Confirm with EXPLAIN (ANALYZE, BUFFERS)."
                ),
                impact="Temp file spills increase disk IO and query latency.",
                evidence=[
                    AdvisorEvidence(label="Temp blks written", value=str(int(q.get("temp_blks_written") or 0))),
                    AdvisorEvidence(label="Query", value=(q.get("query") or "")[:160]),
                ],
                tags=["qan", "io"],
            )

        low_cache = [
            q for q in queries
            if q.get("cache_hit_ratio") is not None
            and float(q["cache_hit_ratio"]) < 0.85
            and float(q.get("calls") or 0) >= 20
        ]
        if low_cache:
            q = low_cache[0]
            register(
                severity="info",
                category="query_cache",
                title="Query digests with low buffer cache hit ratio",
                summary=(
                    f"{len(low_cache)} digests below 85% buffer hit ratio; "
                    f"worst {(float(q.get('cache_hit_ratio') or 0) * 100):.1f}%."
                ),
                recommendation=(
                    "Check shared_buffers / effective_cache_size and whether these queries scan cold relations. "
                    "Consider covering indexes to reduce heap fetches."
                ),
                impact="Repeated disk reads for hot digests waste IO budget.",
                evidence=[
                    AdvisorEvidence(
                        label="Cache hit ratio",
                        value=f"{(float(q.get('cache_hit_ratio') or 0) * 100):.1f}%",
                    ),
                    AdvisorEvidence(label="Query", value=(q.get("query") or "")[:160]),
                ],
                tags=["qan", "cache"],
            )


async def _generate_redis_advisor_recommendations(
    cluster: Cluster,
    prom_client: Any,
) -> Tuple[List[AdvisorRecommendationModel], Dict[str, int]]:
    severity_counts: Dict[str, int] = {"critical": 0, "warning": 0, "info": 0}
    recommendations: List[AdvisorRecommendationModel] = []

    def register(
        *,
        severity: Literal["critical", "warning", "info"],
        category: str,
        title: str,
        summary: str,
        recommendation: str,
        impact: str,
        instance: Optional[str],
        evidence: List[AdvisorEvidence],
        tags: Optional[List[str]] = None,
    ) -> None:
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        recommendations.append(
            AdvisorRecommendationModel(
                id=str(uuid.uuid4()),
                category=category,
                severity=severity,
                title=title,
                summary=summary,
                recommendation=recommendation,
                impact=impact,
                instance=instance,
                tags=tags or ["redis"],
                evidence=evidence,
            )
        )

    default_port = 6379
    if isinstance(cluster.labels, dict):
        default_port = int(cluster.labels.get("redis_port") or default_port)

    nodes_with_data = 0
    for node in cluster.nodes or []:
        if not node.ip:
            continue
        role = (node.role or "").lower()
        if role in ("sentinel", "haproxy", "load_balancer"):
            continue
        port = default_port
        if isinstance(node.labels, dict) and node.labels.get("redis_port"):
            try:
                port = int(node.labels.get("redis_port"))
            except (TypeError, ValueError):
                port = default_port
        instance = f"{node.ip}:{port}"
        try:
            metrics = await prom_client.get_redis_metrics(node_ip=node.ip, redis_port=port)
        except Exception as exc:
            register(
                severity="warning",
                category="observability",
                title=f"Redis metrics unavailable for {instance}",
                summary=f"Failed to scrape redis_exporter metrics: {exc}",
                recommendation="Verify redis_exporter is running and Prometheus targets are UP, then sync SD.",
                impact="Without Redis metrics, memory pressure and eviction issues stay invisible.",
                instance=instance,
                evidence=[AdvisorEvidence(label="Error", value=str(exc)[:200])],
                tags=["redis", "monitoring"],
            )
            continue

        if not metrics.get("hasData"):
            continue
        nodes_with_data += 1

        mem_used = metrics.get("memoryUsed")
        mem_max = metrics.get("memoryMax")
        if mem_used and mem_max and mem_max > 0:
            util = float(mem_used) / float(mem_max)
            if util >= 0.85:
                register(
                    severity="critical" if util >= 0.95 else "warning",
                    category="memory",
                    title=f"High Redis memory utilisation on {instance}",
                    summary=f"Used memory is {util * 100:.0f}% of maxmemory ({mem_used}/{mem_max} bytes).",
                    recommendation="Raise maxmemory carefully, enable a safe eviction policy, or reduce key TTL/working set.",
                    impact="Hitting maxmemory causes evictions or OOM writes depending on policy.",
                    instance=instance,
                    evidence=[
                        AdvisorEvidence(label="memoryUsed", value=str(mem_used)),
                        AdvisorEvidence(label="memoryMax", value=str(mem_max)),
                        AdvisorEvidence(label="utilisation", value=f"{util * 100:.1f}%"),
                    ],
                    tags=["redis", "memory"],
                )

        hit_rate = metrics.get("hitRate")
        if hit_rate is not None and float(hit_rate) < 0.8:
            register(
                severity="warning" if float(hit_rate) >= 0.5 else "critical",
                category="cache_efficiency",
                title=f"Low Redis keyspace hit rate on {instance}",
                summary=f"Cache hit rate is about {float(hit_rate) * 100:.1f}%.",
                recommendation="Review key TTLs, working set size, and whether clients are missing keys or thrashing.",
                impact="Low hit rate increases upstream DB load and Redis CPU.",
                instance=instance,
                evidence=[AdvisorEvidence(label="hitRate", value=f"{float(hit_rate) * 100:.1f}%")],
                tags=["redis", "cache"],
            )

        evictions = metrics.get("evictions")
        if evictions is not None and float(evictions) > 1:
            register(
                severity="warning",
                category="evictions",
                title=f"Redis key evictions on {instance}",
                summary=f"Eviction rate ≈ {float(evictions):.2f} keys/s.",
                recommendation="Increase memory, lower TTL churn, or change maxmemory-policy if wrong for the workload.",
                impact="Evictions drop hot keys and create latency spikes.",
                instance=instance,
                evidence=[AdvisorEvidence(label="evictions/s", value=str(evictions))],
                tags=["redis", "memory"],
            )

        blocked = metrics.get("blockedClients") or 0
        if int(blocked) > 0:
            register(
                severity="warning",
                category="clients",
                title=f"Blocked Redis clients on {instance}",
                summary=f"{int(blocked)} clients are blocked (BLPOP/SYNC/etc.).",
                recommendation="Inspect slow/blocking commands and client timeouts; avoid long blocking ops on the primary.",
                impact="Blocked clients hold connections and can exhaust client limits.",
                instance=instance,
                evidence=[AdvisorEvidence(label="blockedClients", value=str(blocked))],
                tags=["redis", "clients"],
            )

        repl_lag = metrics.get("replicationLag")
        if repl_lag is not None and float(repl_lag) > 5:
            register(
                severity="critical" if float(repl_lag) >= 30 else "warning",
                category="replication",
                title=f"Redis replication lag on {instance}",
                summary=f"Replica lag reported at {float(repl_lag):.0f}s.",
                recommendation="Check network, disk, and slow commands on the replica; verify replication link health.",
                impact="Lagged replicas serve stale data and slow failover.",
                instance=instance,
                evidence=[AdvisorEvidence(label="replicationLag", value=str(repl_lag))],
                tags=["redis", "ha"],
            )

        frag = metrics.get("memoryFragmentation")
        if frag is not None and float(frag) >= 1.5:
            register(
                severity="info",
                category="memory",
                title=f"High Redis memory fragmentation on {instance}",
                summary=f"Fragmentation ratio is {float(frag):.2f}.",
                recommendation="Consider activedefrag if supported, or restart during a maintenance window after verifying RSS vs used memory.",
                impact="Fragmentation wastes host RAM even when used_memory looks fine.",
                instance=instance,
                evidence=[AdvisorEvidence(label="fragmentation", value=str(frag))],
                tags=["redis", "memory"],
            )

    if not recommendations and nodes_with_data == 0:
        register(
            severity="info",
            category="observability",
            title="Redis exporter metrics unavailable",
            summary="No redis_exporter metrics were returned for this cluster.",
            recommendation="Install/start redis_exporter, sync Prometheus targets, then refresh Advisors.",
            impact="Without exporter metrics the advisor cannot evaluate memory, hits, or replication.",
            instance=None,
            evidence=[],
            tags=["redis", "monitoring"],
        )
    elif not recommendations:
        register(
            severity="info",
            category="health",
            title=f"{cluster.name or 'Redis cluster'} looks healthy",
            summary="No urgent Redis memory, hit-rate, eviction, or replication issues from the last scrape.",
            recommendation="Keep QAN commandstats sampling enabled and watch for KEYS/FLUSH* usage.",
            impact="Proactive monitoring catches regressions before client SLAs slip.",
            instance=None,
            evidence=[],
            tags=["redis", "observability"],
        )

    return recommendations, severity_counts


async def _generate_mongodb_advisor_recommendations(
    cluster: Cluster,
    prom_client: Any,
) -> Tuple[List[AdvisorRecommendationModel], Dict[str, int]]:
    severity_counts: Dict[str, int] = {"critical": 0, "warning": 0, "info": 0}
    recommendations: List[AdvisorRecommendationModel] = []
    cid = str(cluster.id)

    def register(
        *,
        severity: Literal["critical", "warning", "info"],
        category: str,
        title: str,
        summary: str,
        recommendation: str,
        impact: str,
        evidence: List[AdvisorEvidence],
        tags: Optional[List[str]] = None,
    ) -> None:
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        recommendations.append(
            AdvisorRecommendationModel(
                id=str(uuid.uuid4()),
                category=category,
                severity=severity,
                title=title,
                summary=summary,
                recommendation=recommendation,
                impact=impact,
                instance=None,
                tags=tags or ["mongodb"],
                evidence=evidence,
            )
        )

    async def _q(expr: str) -> Optional[float]:
        try:
            res = await prom_client.query(expr)
            val = prom_client._extract_value(res)
            return float(val) if val is not None else None
        except Exception:
            return None

    up = await _q(f'count(up{{job="mongodb_exporter",cluster_id="{cid}"}} == 1)')
    total = await _q(f'count(up{{job="mongodb_exporter",cluster_id="{cid}"}})')
    if total is None or total <= 0:
        # Fallback without cluster_id label
        up = await _q('count(up{job="mongodb_exporter"} == 1)')
        total = await _q('count(up{job="mongodb_exporter"})')

    if not total or total <= 0:
        register(
            severity="info",
            category="observability",
            title="MongoDB exporter metrics unavailable",
            summary="No mongodb_exporter targets were found for this cluster.",
            recommendation="Install mongodb_exporter, sync Prometheus service discovery, then refresh Advisors.",
            impact="Without exporter metrics, connection and replication advisors cannot run.",
            evidence=[],
            tags=["mongodb", "monitoring"],
        )
        return recommendations, severity_counts

    if up is not None and up < total:
        register(
            severity="critical" if up == 0 else "warning",
            category="availability",
            title="mongodb_exporter targets not fully UP",
            summary=f"Prometheus reports {int(up)}/{int(total)} mongodb_exporter targets UP.",
            recommendation="Check exporter process and Prometheus targets page for scrape errors.",
            impact="Blind spots delay detection of primary elections and connection saturation.",
            evidence=[
                AdvisorEvidence(label="UP", value=str(int(up))),
                AdvisorEvidence(label="Total", value=str(int(total))),
            ],
            tags=["mongodb", "monitoring"],
        )

    conn_used = await _q(
        f'avg(mongodb_connections{{cluster_id="{cid}",state="current"}})'
    )
    conn_avail = await _q(
        f'avg(mongodb_connections{{cluster_id="{cid}",state="available"}})'
    )
    if conn_used is None:
        conn_used = await _q('avg(mongodb_connections{state="current"})')
    if conn_avail is None:
        conn_avail = await _q('avg(mongodb_connections{state="available"})')
    if conn_used is not None and conn_avail is not None and (conn_used + conn_avail) > 0:
        util = conn_used / (conn_used + conn_avail)
        if util >= 0.8:
            register(
                severity="critical" if util >= 0.95 else "warning",
                category="connections",
                title="High MongoDB connection utilisation",
                summary=f"Current connections use about {util * 100:.0f}% of (current+available).",
                recommendation="Add pooling in the app, raise maxIncomingConnections carefully, and close idle clients.",
                impact="Connection exhaustion rejects new application traffic.",
                evidence=[
                    AdvisorEvidence(label="current", value=f"{conn_used:.0f}"),
                    AdvisorEvidence(label="available", value=f"{conn_avail:.0f}"),
                ],
                tags=["mongodb", "connections"],
            )

    repl_lag = await _q(
        f'max(mongodb_mongod_replset_member_replication_lag{{cluster_id="{cid}"}})'
    )
    if repl_lag is None:
        repl_lag = await _q("max(mongodb_mongod_replset_member_replication_lag)")
    if repl_lag is not None and repl_lag > 5:
        register(
            severity="critical" if repl_lag >= 30 else "warning",
            category="replication",
            title="MongoDB replica set lag",
            summary=f"Max replication lag ≈ {repl_lag:.1f}s.",
            recommendation="Inspect secondary disk/CPU, network, and long-running operations on the primary.",
            impact="Lagged secondaries serve stale reads and slow failover.",
            evidence=[AdvisorEvidence(label="max lag (s)", value=f"{repl_lag:.1f}")],
            tags=["mongodb", "ha"],
        )

    asserts = await _q(
        f'sum(rate(mongodb_asserts_total{{cluster_id="{cid}"}}[5m]))'
    )
    if asserts is None:
        asserts = await _q("sum(rate(mongodb_asserts_total[5m]))")
    if asserts is not None and asserts > 0.5:
        register(
            severity="warning",
            category="asserts",
            title="MongoDB asserts are elevated",
            summary=f"Assert rate ≈ {asserts:.2f}/s over 5m.",
            recommendation="Check mongod logs for user/warning asserts and related slow operations.",
            impact="Asserts often correlate with application errors or schema issues.",
            evidence=[AdvisorEvidence(label="asserts/s", value=f"{asserts:.2f}")],
            tags=["mongodb", "reliability"],
        )

    if not recommendations:
        register(
            severity="info",
            category="health",
            title=f"{cluster.name or 'MongoDB cluster'} looks healthy",
            summary="No urgent MongoDB connection, replication, or exporter issues from the last scrape.",
            recommendation="Keep QAN serverStatus sampling enabled and review slow ops periodically.",
            impact="Proactive monitoring catches regressions before client SLAs slip.",
            evidence=[],
            tags=["mongodb", "observability"],
        )

    return recommendations, severity_counts


async def _generate_clickhouse_advisor_recommendations(
    cluster: Cluster,
    prom_client: Any,
) -> Tuple[List[AdvisorRecommendationModel], Dict[str, int]]:
    severity_counts: Dict[str, int] = {"critical": 0, "warning": 0, "info": 0}
    recommendations: List[AdvisorRecommendationModel] = []
    cid = str(cluster.id)

    def register(
        *,
        severity: Literal["critical", "warning", "info"],
        category: str,
        title: str,
        summary: str,
        recommendation: str,
        impact: str,
        evidence: List[AdvisorEvidence],
        tags: Optional[List[str]] = None,
    ) -> None:
        severity_counts[severity] = severity_counts.get(severity, 0) + 1
        recommendations.append(
            AdvisorRecommendationModel(
                id=str(uuid.uuid4()),
                category=category,
                severity=severity,
                title=title,
                summary=summary,
                recommendation=recommendation,
                impact=impact,
                instance=None,
                tags=tags or ["clickhouse"],
                evidence=evidence,
            )
        )

    async def _q(expr: str) -> Optional[float]:
        try:
            res = await prom_client.query(expr)
            val = prom_client._extract_value(res)
            return float(val) if val is not None else None
        except Exception:
            return None

    up = await _q(f'count(up{{job="clickhouse_exporter",cluster_id="{cid}"}} == 1)')
    total = await _q(f'count(up{{job="clickhouse_exporter",cluster_id="{cid}"}})')
    if total is None or total <= 0:
        up = await _q('count(up{job="clickhouse_exporter"} == 1)')
        total = await _q('count(up{job="clickhouse_exporter"})')
    if total is None or total <= 0:
        # Some installs scrape ClickHouseMetrics_* without a dedicated exporter job name.
        sample = await _q(f'count(ClickHouseMetrics_Query{{cluster_id="{cid}"}})')
        if sample is None:
            sample = await _q("count(ClickHouseMetrics_Query)")
        if not sample:
            register(
                severity="info",
                category="observability",
                title="ClickHouse metrics unavailable",
                summary="No clickhouse_exporter / ClickHouseMetrics scrape data found for this cluster.",
                recommendation="Install clickhouse_exporter (or enable Prometheus endpoint), sync SD, then refresh Advisors.",
                impact="Without metrics, memory and query-concurrency advisors cannot run.",
                evidence=[],
                tags=["clickhouse", "monitoring"],
            )
            return recommendations, severity_counts
    elif up is not None and up < total:
        register(
            severity="critical" if up == 0 else "warning",
            category="availability",
            title="clickhouse_exporter targets not fully UP",
            summary=f"Prometheus reports {int(up)}/{int(total)} clickhouse_exporter targets UP.",
            recommendation="Check exporter health and Prometheus target scrape errors.",
            impact="Blind spots delay detection of query backlog and memory pressure.",
            evidence=[
                AdvisorEvidence(label="UP", value=str(int(up))),
                AdvisorEvidence(label="Total", value=str(int(total))),
            ],
            tags=["clickhouse", "monitoring"],
        )

    queries = await _q(f'avg(ClickHouseMetrics_Query{{cluster_id="{cid}"}})')
    if queries is None:
        queries = await _q("avg(ClickHouseMetrics_Query)")
    if queries is not None and queries >= 50:
        register(
            severity="critical" if queries >= 100 else "warning",
            category="concurrency",
            title="High concurrent ClickHouse queries",
            summary=f"ClickHouseMetrics_Query ≈ {queries:.0f}.",
            recommendation="Inspect system.processes, kill runaway queries, and review max_concurrent_queries / user quotas.",
            impact="Query pile-ups increase latency and memory pressure across the cluster.",
            evidence=[AdvisorEvidence(label="Query metric", value=f"{queries:.0f}")],
            tags=["clickhouse", "performance"],
        )

    mem = await _q(f'avg(ClickHouseMetrics_MemoryTracking{{cluster_id="{cid}"}})')
    if mem is None:
        mem = await _q("avg(ClickHouseMetrics_MemoryTracking)")
    # MemoryTracking is bytes; flag above ~8 GiB average as a soft signal
    if mem is not None and mem >= 8 * 1024**3:
        register(
            severity="warning",
            category="memory",
            title="Elevated ClickHouse MemoryTracking",
            summary=f"MemoryTracking ≈ {mem / (1024**3):.1f} GiB.",
            recommendation="Review heavy queries in system.processes / QAN, and tune max_memory_usage per query/user.",
            impact="Uncapped query memory can OOM a ClickHouse node.",
            evidence=[AdvisorEvidence(label="MemoryTracking bytes", value=f"{mem:.0f}")],
            tags=["clickhouse", "memory"],
        )

    readonly = await _q(f'max(ClickHouseMetrics_ReadonlyReplica{{cluster_id="{cid}"}})')
    if readonly is None:
        readonly = await _q("max(ClickHouseMetrics_ReadonlyReplica)")
    if readonly is not None and readonly >= 1:
        register(
            severity="critical",
            category="replication",
            title="ClickHouse readonly replica detected",
            summary="ReadonlyReplica metric is non-zero — replication may be broken.",
            recommendation="Inspect system.replicas, ZooKeeper/ClickHouse Keeper connectivity, and queue tables.",
            impact="Readonly replicas reject writes and indicate replication / Keeper problems.",
            evidence=[AdvisorEvidence(label="ReadonlyReplica", value=str(readonly))],
            tags=["clickhouse", "ha"],
        )

    if not recommendations:
        register(
            severity="info",
            category="health",
            title=f"{cluster.name or 'ClickHouse cluster'} looks healthy",
            summary="No urgent ClickHouse concurrency, memory, or replica issues from the last scrape.",
            recommendation="Keep QAN query_log sampling enabled and review long-running queries in Query Monitor.",
            impact="Proactive monitoring catches regressions before client SLAs slip.",
            evidence=[],
            tags=["clickhouse", "observability"],
        )

    return recommendations, severity_counts


def _parse_endpoint_value(value: Any) -> Tuple[Optional[str], Optional[int]]:
    if isinstance(value, list):
        for item in value:
            host, port = _parse_endpoint_value(item)
            if host:
                return host, port
        return None, None

    if isinstance(value, str):
        parsed = urlparse(value) if "://" in value else None
        if parsed and parsed.hostname:
            host = parsed.hostname
            port = parsed.port
            if port is None and parsed.scheme and parsed.scheme.startswith("postgres"):
                port = 5432
            return host, port

        cleaned = value.split("@")[-1]
        if ":" in cleaned:
            host, port_str = cleaned.rsplit(":", 1)
            try:
                return host, int(port_str)
            except ValueError:
                return host, None
        if cleaned:
            return cleaned, None

    return None, None


def _load_cluster_labels(cluster: Cluster) -> Dict[str, Any]:
    if isinstance(cluster.labels, dict):
        return dict(cluster.labels)
    if isinstance(cluster.labels, str):
        try:
            return json.loads(cluster.labels)
        except json.JSONDecodeError:
            return {}
    return {}


def _get_query_monitor_settings_from_cluster(cluster: Cluster) -> Dict[str, Any]:
    labels = _load_cluster_labels(cluster)
    settings = labels.get("query_monitor_settings", {}) if isinstance(labels, dict) else {}
    if not isinstance(settings, dict):
        settings = {}
    merged = dict(DEFAULT_QUERY_MONITOR_SETTINGS)
    for key, value in settings.items():
        if key in merged:
            merged[key] = value
    return merged


def _store_query_monitor_settings(cluster: Cluster, settings: Dict[str, Any], db: Session) -> Dict[str, Any]:
    labels = _load_cluster_labels(cluster)
    labels["query_monitor_settings"] = settings
    cluster.labels = labels
    db.add(cluster)
    db.commit()
    db.refresh(cluster)
    return settings


def _extract_primary_endpoint(cluster: Cluster) -> Tuple[Optional[str], Optional[int]]:
    endpoints = cluster.endpoints
    if endpoints:
        if isinstance(endpoints, str):
            try:
                endpoints = json.loads(endpoints)
            except json.JSONDecodeError:
                host, port = _parse_endpoint_value(endpoints)
                if host:
                    return host, port
        if isinstance(endpoints, dict):
            for key in ("read_write", "primary", "write", "rw"):
                host, port = _parse_endpoint_value(endpoints.get(key))
                if host:
                    return host, port

    # Fallback to cluster nodes if endpoints are missing
    if hasattr(cluster, "nodes") and cluster.nodes:
        primary_node = next(
            (node for node in cluster.nodes if getattr(node, "role", "") in ("primary", "leader")),
            None,
        )
        candidate_nodes = [primary_node] if primary_node else list(cluster.nodes)
        for node in candidate_nodes:
            if not node:
                continue
            host = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if not host:
                continue
            port = None
            if isinstance(getattr(node, "labels", None), dict):
                labels = node.labels
                port = labels.get("port") or labels.get("server_port")
            try:
                return host, int(port) if port else None
            except (TypeError, ValueError):
                return host, None
    return None, None


def _resolve_postgres_credentials(cluster: Cluster, db: Session) -> Tuple[str, str, str]:
    username = "postgres"
    password: Optional[str] = None
    database_name = "postgres"

    if isinstance(cluster.labels, dict):
        username = cluster.labels.get("postgres_user", username) or username
        password = cluster.labels.get("postgres_password") or password
        database_name = cluster.labels.get("postgres_database") or database_name
        if cluster.labels.get("cluster_type") == "cloud_managed":
            from ..services.cloud_sql import postgres_credentials
            cloud_creds = postgres_credentials(cluster)
            if cloud_creds:
                return cloud_creds["username"], cloud_creds["password"], cloud_creds["database"]
            return username, "", database_name

    if not password:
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
            database_name = node_config.get("db_name") or node_config.get("database") or database_name

    if not password:
        password = "postgres"

    return username, password, database_name or "postgres"


def _get_redis_password(cluster: Cluster, db: Session) -> Optional[str]:
    """
    Resolve Redis password for a cluster.
    Tries in order:
    1. Vault secret (if configured)
    2. Cluster labels (redis_password)
    3. Node labels (redis_password)
    4. Provision job payload (redis_password)
    """
    # Try Vault first
    try:
        vault_client = get_vault_client()
        if vault_client:
            secret_path = f"secret/data/clusters/{cluster.id}/redis"
            secret = vault_client.read_secret(secret_path)
            if secret and isinstance(secret, dict):
                password = secret.get("password") or secret.get("redis_password")
                if password:
                    return password
    except Exception as e:
        logger.debug(f"Vault lookup for Redis password failed (non-critical): {e}")
    
    # Try cluster labels
    if isinstance(cluster.labels, dict):
        password = cluster.labels.get("redis_password")
        if password:
            return password
    
    # Try node labels (first node with redis_password)
    if cluster.nodes:
        for node in cluster.nodes:
            if isinstance(node.labels, dict):
                password = node.labels.get("redis_password")
                if password:
                    return password
    
    # Try provision job payload
    if db:
        job = (
            db.query(Job)
            .filter(Job.cluster_id == cluster.id, Job.type.in_(["provision_cluster", "provision_redis_cluster", "provision_mongodb_replicaset", "provision_redis"]))
            .order_by(Job.started_at.desc().nullslast())
            .first()
        )
        if job and isinstance(job.payload, dict):
            password = job.payload.get("redis_password")
            if password:
                return password
            # Check node_config as well
            node_config = job.payload.get("node_config") or {}
            password = node_config.get("redis_password")
            if password:
                return password
    
    return None


async def _fetch_top_queries(
    host: str,
    port: Optional[int],
    username: str,
    password: str,
    database_name: str,
    limit: int,
) -> List[Dict[str, Any]]:
    port = int(port or 5432)
    limit = max(1, min(limit, 100))

    def _query() -> List[Dict[str, Any]]:
        try:
            from ..services.cloud_sql import sslmode_for_host
            connect_kwargs = {
                "host": host,
                "port": port,
                "user": username,
                "password": password,
                "dbname": database_name,
                "connect_timeout": 8,
                "row_factory": dict_row,
            }
            if sslmode_for_host(host):
                connect_kwargs["sslmode"] = "require"
            with connect(**connect_kwargs) as conn:
                conn.autocommit = True
                conn.execute("SET application_name = 'dba-tools-top-queries'")
                
                # Check if pg_stat_statements extension exists first
                # This avoids trying to CREATE EXTENSION in read-only transactions
                extension_exists = False
                is_read_only = False
                
                try:
                    # Check if extension exists
                    check_ext = conn.execute(
                        "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS exists"
                    ).fetchone()
                    extension_exists = check_ext.get("exists") if check_ext else False
                except Exception:
                    # If we can't check, assume it doesn't exist and try to proceed
                    pass
                
                # Only try to create extension if it doesn't exist
                if not extension_exists:
                    # Check if we're in read-only mode
                    try:
                        read_only_check = conn.execute(
                            "SHOW default_transaction_read_only"
                        ).fetchone()
                        is_read_only = read_only_check and read_only_check.get("default_transaction_read_only", "off") == "on"
                    except Exception:
                        # If we can't check read-only status, assume we're not read-only
                        is_read_only = False
                    
                    # Only try to create if not read-only
                    if not is_read_only:
                        try:
                            conn.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements;")
                        except (ProgrammingError, UndefinedFile, InsufficientPrivilege) as exc:
                            # If CREATE fails, check if extension exists now (might have been created concurrently)
                            try:
                                check_ext_again = conn.execute(
                                    "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS exists"
                                ).fetchone()
                                extension_exists = check_ext_again.get("exists") if check_ext_again else False
                                if not extension_exists:
                                    # Extension doesn't exist and we can't create it
                                    raise PgStatStatementsNotAvailable(
                                        f"Cannot create pg_stat_statements extension: {exc}. "
                                        "Extension must be installed on the database server."
                                    ) from exc
                            except Exception:
                                # If we can't verify, raise the original error
                                raise PgStatStatementsNotAvailable(
                                    f"Cannot create pg_stat_statements extension: {exc}. "
                                    "Extension must be installed on the database server."
                                ) from exc
                    else:
                        # We're in read-only mode and extension doesn't exist
                        raise PgStatStatementsNotAvailable(
                            "pg_stat_statements extension is not installed and cannot be created in read-only mode. "
                            "Please install the extension on the primary database server."
                        )

                try:
                    cursor = conn.execute(TOP_QUERIES_SQL, (limit,))
                    rows = cursor.fetchall()
                except UndefinedTable as exc:
                    raise PgStatStatementsNotAvailable(
                        "pg_stat_statements view not found. Ensure the extension is installed and shared_preload_libraries includes pg_stat_statements."
                    ) from exc
        except PsycopgOperationalError as exc:
            raise exc

        total_exec_time = sum(float(row.get("total_exec_time") or 0.0) for row in rows)
        queries: List[Dict[str, Any]] = []

        for row in rows:
            total_exec_time_value = float(row.get("total_exec_time") or 0.0)
            calls = int(row.get("calls") or 0)
            rows_count = float(row.get("rows") or 0.0)
            shared_hit = float(row.get("shared_blks_hit") or 0.0)
            shared_read = float(row.get("shared_blks_read") or 0.0)
            cache_ratio = None
            if (shared_hit + shared_read) > 0:
                cache_ratio = shared_hit / (shared_hit + shared_read)

            queries.append(
                {
                    "database": row.get("database"),
                    "username": row.get("username"),
                    "queryid": str(row.get("queryid")) if row.get("queryid") is not None else None,
                    "calls": calls,
                    "rows": rows_count,
                    "total_exec_time": total_exec_time_value,
                    "total_exec_time_pct": (total_exec_time_value / total_exec_time * 100.0) if total_exec_time > 0 else 0.0,
                    "mean_exec_time": float(row.get("mean_exec_time") or 0.0),
                    "min_exec_time": float(row.get("min_exec_time") or 0.0),
                    "max_exec_time": float(row.get("max_exec_time") or 0.0),
                    "stddev_exec_time": float(row.get("stddev_exec_time") or 0.0),
                    "shared_blks_hit": shared_hit,
                    "shared_blks_read": shared_read,
                    "shared_blks_dirtied": float(row.get("shared_blks_dirtied") or 0.0),
                    "shared_blks_written": float(row.get("shared_blks_written") or 0.0),
                    "temp_blks_read": float(row.get("temp_blks_read") or 0.0),
                    "temp_blks_written": float(row.get("temp_blks_written") or 0.0),
                    "local_blks_hit": float(row.get("local_blks_hit") or 0.0),
                    "local_blks_read": float(row.get("local_blks_read") or 0.0),
                    "wal_bytes": float(row.get("wal_bytes") or 0.0),
                    "mean_rows": (rows_count / calls) if calls > 0 else 0.0,
                    "cache_hit_ratio": cache_ratio,
                    "query": row.get("query"),
                }
            )

        return queries
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _query)


async def _fetch_pg_statements_snapshot(
    host: str,
    port: Optional[int],
    username: str,
    password: str,
    database_name: str,
    limit: int,
) -> List[Dict[str, Any]]:
    port = int(port or 5432)
    limit = max(1, min(limit, OUTLIER_MAX_STATEMENTS))

    def _query() -> List[Dict[str, Any]]:
        try:
            from ..services.cloud_sql import sslmode_for_host
            connect_kwargs = {
                "host": host,
                "port": port,
                "user": username,
                "password": password,
                "dbname": database_name,
                "connect_timeout": 8,
                "row_factory": dict_row,
            }
            if sslmode_for_host(host):
                connect_kwargs["sslmode"] = "require"
            with connect(**connect_kwargs) as conn:
                conn.autocommit = True
                conn.execute("SET application_name = 'dba-tools-query-outliers'")
                
                # Check if pg_stat_statements extension exists first
                # This avoids trying to CREATE EXTENSION in read-only transactions
                extension_exists = False
                is_read_only = False
                
                try:
                    # Check if extension exists
                    check_ext = conn.execute(
                        "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS exists"
                    ).fetchone()
                    extension_exists = check_ext.get("exists") if check_ext else False
                except Exception:
                    # If we can't check, assume it doesn't exist and try to proceed
                    pass
                
                # Only try to create extension if it doesn't exist
                if not extension_exists:
                    # Check if we're in read-only mode
                    try:
                        read_only_check = conn.execute(
                            "SHOW default_transaction_read_only"
                        ).fetchone()
                        is_read_only = read_only_check and read_only_check.get("default_transaction_read_only", "off") == "on"
                    except Exception:
                        # If we can't check read-only status, assume we're not read-only
                        is_read_only = False
                    
                    # Only try to create if not read-only
                    if not is_read_only:
                        try:
                            conn.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements;")
                        except (ProgrammingError, UndefinedFile, InsufficientPrivilege) as exc:
                            # If CREATE fails, check if extension exists now (might have been created concurrently)
                            try:
                                check_ext_again = conn.execute(
                                    "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements') AS exists"
                                ).fetchone()
                                extension_exists = check_ext_again.get("exists") if check_ext_again else False
                                if not extension_exists:
                                    # Extension doesn't exist and we can't create it
                                    raise PgStatStatementsNotAvailable(
                                        f"Cannot create pg_stat_statements extension: {exc}. "
                                        "Extension must be installed on the database server."
                                    ) from exc
                            except Exception:
                                # If we can't verify, raise the original error
                                raise PgStatStatementsNotAvailable(
                                    f"Cannot create pg_stat_statements extension: {exc}. "
                                    "Extension must be installed on the database server."
                                ) from exc
                    else:
                        # We're in read-only mode and extension doesn't exist
                        raise PgStatStatementsNotAvailable(
                            "pg_stat_statements extension is not installed and cannot be created in read-only mode. "
                            "Please install the extension on the primary database server."
                        )

                try:
                    cursor = conn.execute(PG_STATEMENTS_SNAPSHOT_SQL, (limit,))
                    rows = cursor.fetchall()
                except UndefinedTable as exc:
                    raise PgStatStatementsNotAvailable(
                        "pg_stat_statements view not found. Ensure the extension is installed and shared_preload_libraries includes pg_stat_statements."
                    ) from exc
        except PsycopgOperationalError as exc:
            raise exc

        results: List[Dict[str, Any]] = []
        for row in rows:
            results.append(
                {
                    "queryid": str(row.get("queryid")) if row.get("queryid") is not None else None,
                    "calls": float(row.get("calls") or 0.0),
                    "total_exec_time": float(row.get("total_exec_time") or 0.0),
                    "mean_exec_time": float(row.get("mean_exec_time") or 0.0),
                    "stddev_exec_time": float(row.get("stddev_exec_time") or 0.0),
                    "min_exec_time": float(row.get("min_exec_time") or 0.0),
                    "max_exec_time": float(row.get("max_exec_time") or 0.0),
                    "rows": float(row.get("rows") or 0.0),
                    "wal_bytes": float(row.get("wal_bytes") or 0.0),
                    "query": row.get("query"),
                }
            )
        return results

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _query)


def _update_query_baselines_and_detect_outliers(
    db: Session,
    cluster_id: str,
    snapshot: List[Dict[str, Any]],
    captured_at: datetime,
    min_delta_calls: int,
    sigma_threshold: float,
) -> List[Dict[str, Any]]:
    if not snapshot:
        return []

    queryids = [row["queryid"] for row in snapshot if row.get("queryid")]
    if not queryids:
        return []

    existing = (
        db.query(QueryPerformanceBaseline)
        .filter(QueryPerformanceBaseline.cluster_id == cluster_id, QueryPerformanceBaseline.queryid.in_(queryids))
        .all()
    )
    baselines = {baseline.queryid: baseline for baseline in existing}
    outliers: List[Dict[str, Any]] = []

    for row in snapshot:
        queryid = row.get("queryid")
        if not queryid:
            continue

        calls = float(row.get("calls") or 0.0)
        total_exec_ms = float(row.get("total_exec_time") or 0.0)
        query_text = row.get("query")

        baseline = baselines.get(queryid)
        if baseline is None:
            baseline = QueryPerformanceBaseline(
                cluster_id=cluster_id,
                queryid=queryid,
                query=query_text,
                sample_count=0,
                mean_exec_time_ms=0.0,
                m2_exec_time=0.0,
                last_calls=calls,
                last_total_exec_time_ms=total_exec_ms,
                last_captured_at=captured_at,
            )
            db.add(baseline)
            baselines[queryid] = baseline
            continue

        if query_text and query_text != baseline.query:
            baseline.query = query_text

        # Detect stats reset
        if calls < baseline.last_calls or total_exec_ms < baseline.last_total_exec_time_ms:
            baseline.sample_count = 0
            baseline.mean_exec_time_ms = 0.0
            baseline.m2_exec_time = 0.0
            baseline.last_calls = calls
            baseline.last_total_exec_time_ms = total_exec_ms
            baseline.last_captured_at = captured_at
            continue

        delta_calls = calls - baseline.last_calls
        delta_total_ms = total_exec_ms - baseline.last_total_exec_time_ms

        if delta_calls < min_delta_calls or delta_total_ms <= 0:
            baseline.last_calls = calls
            baseline.last_total_exec_time_ms = total_exec_ms
            baseline.last_captured_at = captured_at
            continue

        sample_avg_ms = delta_total_ms / delta_calls if delta_calls > 0 else baseline.mean_exec_time_ms

        prior_count = baseline.sample_count or 0
        prior_mean = baseline.mean_exec_time_ms or 0.0
        prior_m2 = baseline.m2_exec_time or 0.0

        std_dev = math.sqrt(prior_m2 / (prior_count - 1)) if prior_count > 1 and prior_m2 > 0 else 0.0
        z_score = None
        is_outlier = False

        if prior_count >= OUTLIER_MIN_BASELINE_SAMPLES and std_dev > 1e-6:
            z_score = (sample_avg_ms - prior_mean) / std_dev
            if z_score >= sigma_threshold and sample_avg_ms > prior_mean:
                is_outlier = True

        # Update baseline with new observation (Welford)
        new_count = prior_count + 1
        delta_mean = sample_avg_ms - prior_mean
        new_mean = prior_mean + (delta_mean / new_count)
        new_m2 = prior_m2 + delta_mean * (sample_avg_ms - new_mean)

        baseline.sample_count = new_count
        baseline.mean_exec_time_ms = new_mean
        baseline.m2_exec_time = new_m2
        baseline.last_calls = calls
        baseline.last_total_exec_time_ms = total_exec_ms
        baseline.last_captured_at = captured_at

        if is_outlier:
            outliers.append(
                {
                    "queryid": queryid,
                    "query": query_text,
                    "z_score": z_score,
                    "mean_exec_time_window_ms": sample_avg_ms,
                    "baseline_mean_exec_time_ms": prior_mean,
                    "baseline_stddev_ms": std_dev,
                    "delta_calls": int(delta_calls),
                    "total_exec_time_window_ms": delta_total_ms,
                    "max_exec_time_ms": float(row.get("max_exec_time") or 0.0),
                    "min_exec_time_ms": float(row.get("min_exec_time") or 0.0),
                    "rows": float(row.get("rows") or 0.0),
                    "wal_bytes": float(row.get("wal_bytes") or 0.0),
                    "sample_count": prior_count,
                }
            )

    db.commit()
    outliers.sort(key=lambda item: item.get("z_score", 0), reverse=True)
    return outliers


async def _fetch_schema_metadata(
    host: str,
    port: Optional[int],
    username: str,
    password: str,
    database_name: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Fetch schema metadata required for the schema analyzer across all accessible databases."""
    port = int(port or 5432)

    def _query() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        tables: List[Dict[str, Any]] = []
        indexes: List[Dict[str, Any]] = []

        from ..services.cloud_sql import sslmode_for_host
        connect_kwargs = {
            "host": host,
            "port": port,
            "user": username,
            "password": password,
            "dbname": database_name,
            "connect_timeout": 8,
            "row_factory": dict_row,
        }
        if sslmode_for_host(host):
            connect_kwargs["sslmode"] = "require"
        with connect(**connect_kwargs) as primary_conn:
            primary_conn.autocommit = True
            primary_conn.execute("SET application_name = 'dba-tools-schema-analyzer'")
            db_rows = primary_conn.execute(
                """
                SELECT datname
                FROM pg_database
                WHERE datallowconn
                  AND NOT datistemplate
                ORDER BY datname
                """
            ).fetchall()

        database_names: List[str] = [str(row.get("datname")) for row in db_rows if row.get("datname")]
        if database_name not in database_names:
            database_names.insert(0, database_name)

        for db_name in database_names:
            try:
                per_db_kwargs = {
                    "host": host,
                    "port": port,
                    "user": username,
                    "password": password,
                    "dbname": db_name,
                    "connect_timeout": 8,
                    "row_factory": dict_row,
                }
                if sslmode_for_host(host):
                    per_db_kwargs["sslmode"] = "require"
                with connect(**per_db_kwargs) as conn:
                    conn.autocommit = True
                    conn.execute("SET application_name = 'dba-tools-schema-analyzer'")
                    table_rows = conn.execute(TABLES_WITHOUT_PRIMARY_KEY_SQL).fetchall()
                    index_rows = conn.execute(INDEX_METADATA_SQL).fetchall()
                    tables.extend(table_rows)
                    indexes.extend(index_rows)
            except PsycopgOperationalError:
                # Skip databases we cannot access with current credentials
                continue

        return tables, indexes

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _query)


async def _fetch_mysql_schema_metadata(
    host: str,
    port: Optional[int],
    username: str,
    password: str,
    database_name: str,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Fetch MySQL schema metadata required for the schema analyzer."""
    import pymysql
    port = int(port or 3306)

    def _query() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        tables: List[Dict[str, Any]] = []
        indexes: List[Dict[str, Any]] = []

        try:
            from ..services.cloud_sql import sslmode_for_host
            mysql_kwargs = {
                "host": host,
                "port": port,
                "user": username,
                "password": password,
                "database": database_name,
                "connect_timeout": 10,
                "read_timeout": 30,
                "write_timeout": 30,
            }
            if sslmode_for_host(host):
                mysql_kwargs["ssl"] = {"ssl": True}
            conn = pymysql.connect(**mysql_kwargs,
                cursorclass=pymysql.cursors.DictCursor
            )

            try:
                with conn.cursor() as cur:
                    # Get list of databases
                    cur.execute("SHOW DATABASES")
                    db_rows = cur.fetchall()
                    database_names = [row.get('Database') for row in db_rows if row.get('Database')]
                    
                    # Filter out system databases
                    database_names = [db for db in database_names if db not in ('information_schema', 'performance_schema', 'mysql', 'sys')]
                    
                    if database_name not in database_names:
                        database_names.insert(0, database_name)

                    for db_name in database_names:
                        try:
                            # Switch to database
                            cur.execute(f"USE `{db_name}`")
                            
                            # Get tables without primary keys
                            # First, get all tables with primary keys
                            cur.execute("""
                                SELECT DISTINCT TABLE_NAME
                                FROM INFORMATION_SCHEMA.STATISTICS
                                WHERE TABLE_SCHEMA = %s
                                AND INDEX_NAME = 'PRIMARY'
                            """, (db_name,))
                            tables_with_pk = {row.get('TABLE_NAME') for row in cur.fetchall()}
                            
                            # Then get all tables and filter out those with primary keys
                            cur.execute("""
                                SELECT 
                                    %s AS database_name,
                                    TABLE_SCHEMA AS schema_name,
                                    TABLE_NAME AS table_name,
                                    (DATA_LENGTH + INDEX_LENGTH) AS total_bytes,
                                    TABLE_ROWS AS row_estimate
                                FROM INFORMATION_SCHEMA.TABLES
                                WHERE TABLE_SCHEMA = %s
                                AND TABLE_TYPE = 'BASE TABLE'
                                ORDER BY TABLE_ROWS DESC, (DATA_LENGTH + INDEX_LENGTH) DESC
                            """, (db_name, db_name))
                            
                            all_tables = cur.fetchall()
                            # Caller treats this list as "tables without PK" — keep the filter
                            # (a second cur.fetchall() used to wipe it to []).
                            for row in all_tables:
                                tname = row.get('table_name') or row.get('TABLE_NAME')
                                if not tname or tname in tables_with_pk:
                                    continue
                                tables.append({
                                    'database_name': db_name,
                                    'schema_name': row.get('schema_name') or db_name,
                                    'table_name': tname,
                                    'total_bytes': row.get('total_bytes'),
                                    'row_estimate': row.get('row_estimate'),
                                })
                                if len(tables) >= 250:
                                    break
                            
                            # Get index metadata
                            cur.execute("""
                                SELECT 
                                    %s AS database_name,
                                    s.TABLE_SCHEMA AS schema_name,
                                    s.TABLE_NAME AS table_name,
                                    s.INDEX_NAME AS index_name,
                                    GROUP_CONCAT(s.COLUMN_NAME ORDER BY s.SEQ_IN_INDEX) AS column_names,
                                    0 AS idx_scan,
                                    0 AS idx_tup_read,
                                    0 AS idx_tup_fetch,
                                    CASE WHEN s.NON_UNIQUE = 0 THEN 1 ELSE 0 END AS indisunique,
                                    CASE WHEN s.INDEX_NAME = 'PRIMARY' THEN 1 ELSE 0 END AS indisprimary,
                                    NULL AS predicate
                                FROM INFORMATION_SCHEMA.STATISTICS s
                                WHERE s.TABLE_SCHEMA = %s
                                GROUP BY s.TABLE_SCHEMA, s.TABLE_NAME, s.INDEX_NAME, s.NON_UNIQUE
                                ORDER BY s.TABLE_NAME, s.INDEX_NAME
                            """, (db_name, db_name))
                            
                            index_rows = cur.fetchall()
                            # One shot: table INDEX_LENGTH + index counts (avoid 2 queries × N indexes)
                            cur.execute("""
                                SELECT TABLE_NAME, INDEX_LENGTH
                                FROM INFORMATION_SCHEMA.TABLES
                                WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
                            """, (db_name,))
                            index_length_by_table = {
                                r.get("TABLE_NAME"): r.get("INDEX_LENGTH") for r in cur.fetchall()
                            }
                            cur.execute("""
                                SELECT TABLE_NAME, COUNT(DISTINCT INDEX_NAME) AS index_count
                                FROM INFORMATION_SCHEMA.STATISTICS
                                WHERE TABLE_SCHEMA = %s
                                GROUP BY TABLE_NAME
                            """, (db_name,))
                            index_count_by_table = {
                                r.get("TABLE_NAME"): int(r.get("index_count") or 1) for r in cur.fetchall()
                            }

                            for row in index_rows:
                                column_names_str = row.get('column_names', '')
                                column_names = column_names_str.split(',') if column_names_str else []
                                tname = row.get('table_name')
                                total_index_size = index_length_by_table.get(tname)
                                index_count = index_count_by_table.get(tname) or 1
                                # Approximate per-index size (MySQL does not expose per-index bytes easily)
                                index_size_bytes = (
                                    int(total_index_size / index_count)
                                    if total_index_size and index_count > 0
                                    else None
                                )

                                indexes.append({
                                    'database_name': db_name,
                                    'schema_name': row.get('schema_name') or db_name,
                                    'table_name': tname,
                                    'index_name': row.get('index_name'),
                                    'column_names': column_names,
                                    'index_size_bytes': index_size_bytes,
                                    'idx_scan': row.get('idx_scan', 0),
                                    'idx_tup_read': row.get('idx_tup_read', 0),
                                    'idx_tup_fetch': row.get('idx_tup_fetch', 0),
                                    'indisunique': row.get('indisunique', 0),
                                    'indisprimary': row.get('indisprimary', 0),
                                    'predicate': row.get('predicate'),
                                })
                        except pymysql.Error:
                            # Skip databases we cannot access
                            continue
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"Error fetching MySQL schema metadata: {e}", exc_info=True)
            raise

        return tables, indexes

    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _query)


def _detect_redundant_indexes(index_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Identify redundant indexes within each table using prefix comparison."""
    insights: List[Dict[str, Any]] = []
    grouped: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = defaultdict(list)

    for row in index_rows:
        table_key = (
            str(row.get("database_name") or ""),
            str(row.get("schema_name") or ""),
            str(row.get("table_name") or ""),
        )
        columns_raw = row.get("column_names") or []
        if isinstance(columns_raw, str):
            column_names = [col.strip() for col in columns_raw.split(",") if col and col.strip()]
        else:
            column_names = [str(col) for col in columns_raw if col]

        normalized = dict(row)
        normalized["column_names"] = column_names
        grouped[table_key].append(normalized)

    for table_key, indexes in grouped.items():
        database_name, schema_name, table_name = table_key
        ordered = sorted(indexes, key=lambda item: len(item.get("column_names") or []))

        for candidate in ordered:
            candidate_columns = candidate.get("column_names") or []
            if not candidate_columns:
                continue
            if candidate.get("indisprimary"):
                continue
            if candidate.get("predicate"):
                continue

            for covering in indexes:
                if covering is candidate:
                    continue
                if covering.get("predicate"):
                    continue
                covering_columns = covering.get("column_names") or []
                if len(covering_columns) < len(candidate_columns):
                    continue
                if candidate_columns == covering_columns[: len(candidate_columns)]:
                    recommendation = (
                        f"Drop index {candidate.get('index_name')} because it is covered by {covering.get('index_name')}."
                    )
                    insights.append(
                        {
                            "database": database_name,
                            "schema": schema_name,
                            "table": table_name,
                            "redundant_index": str(candidate.get("index_name") or ""),
                            "redundant_columns": candidate_columns,
                            "covering_index": str(covering.get("index_name") or ""),
                            "covering_columns": covering_columns,
                            "recommendation": recommendation,
                            "redundant_index_size_bytes": candidate.get("index_size_bytes"),
                            "covering_index_size_bytes": covering.get("index_size_bytes"),
                            "redundant_index_scans": candidate.get("idx_scan"),
                            "covering_index_scans": covering.get("idx_scan"),
                        }
                    )
                    break

    return insights


class NodeConfig(BaseModel):
    server_port: int = 5432
    db_user: Optional[str] = "postgres"
    db_password: Optional[str] = None  # Optional for ClickHouse/MongoDB (no auth by default)
    data_directory: Optional[str] = None
    use_vendor_repos: Optional[bool] = None
    enable_ssl: Optional[bool] = None
    replication_password: Optional[str] = None
    exporter_port: Optional[int] = None

class SSHConfig(BaseModel):
    user: str
    key_path: Optional[str] = None
    password: Optional[str] = None
    port: int = 22
    sudo_password: Optional[str] = None
    # Jumphost (bastion) for private nodes: SSH via bastion first, then to target
    jumphost_host: Optional[str] = None
    jumphost_port: Optional[int] = 22
    jumphost_user: Optional[str] = None  # default: same as user
    jumphost_key_path: Optional[str] = None  # default: same as key_path
    jumphost_password: Optional[str] = None

class SSHTestRequest(BaseModel):
    host: str
    ssh_user: str
    ssh_port: int = 22
    ssh_key_path: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_sudo_password: Optional[str] = None
    jumphost_host: Optional[str] = None
    jumphost_port: Optional[int] = 22
    jumphost_user: Optional[str] = None
    jumphost_key_path: Optional[str] = None
    jumphost_password: Optional[str] = None
    run_preflight: bool = True

ALLOWED_NODE_ACTIONS = {
    "schedule_maintenance": "Schedule Maintenance",
    "start_node": "Start Node",
    "restart_node": "Restart Node",
    "reboot_host": "Reboot Host",
    "stop_node": "Stop Node",
    "remove_node": "Remove Node",
}

DB_GROWTH_RANGE_CONFIG = {
    "5m": (timedelta(minutes=5), "15s"),
    "30m": (timedelta(minutes=30), "1m"),
    "1h": (timedelta(hours=1), "2m"),
    "6h": (timedelta(hours=6), "5m"),
    "24h": (timedelta(hours=24), "15m"),
    "7d": (timedelta(days=7), "1h"),
    "31d": (timedelta(days=31), "6h"),
}

DB_VARIABLE_METRICS = [
    {
        "name": "shared_buffers",
        "display_name": "Shared Buffers",
        "metric": 'pg_settings_numeric_value{setting="shared_buffers"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="shared_buffers"}',
        "category": "memory",
        "unit": "bytes",
        "value_type": "bytes",
        "description": "Memory allocated to PostgreSQL shared buffer cache.",
    },
    {
        "name": "effective_cache_size",
        "display_name": "Effective Cache Size",
        "metric": 'pg_settings_numeric_value{setting="effective_cache_size"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="effective_cache_size"}',
        "category": "memory",
        "unit": "bytes",
        "value_type": "bytes",
        "description": "Planner estimate of available OS cache for PostgreSQL.",
    },
    {
        "name": "work_mem",
        "display_name": "Work Memory",
        "metric": 'pg_settings_numeric_value{setting="work_mem"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="work_mem"}',
        "category": "memory",
        "unit": "bytes",
        "value_type": "bytes",
        "description": "Memory available per operation for sorts and hashes.",
    },
    {
        "name": "maintenance_work_mem",
        "display_name": "Maintenance Work Memory",
        "metric": 'pg_settings_numeric_value{setting="maintenance_work_mem"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="maintenance_work_mem"}',
        "category": "memory",
        "unit": "bytes",
        "value_type": "bytes",
        "description": "Memory used by maintenance tasks such as VACUUM.",
    },
    {
        "name": "wal_buffers",
        "display_name": "WAL Buffers",
        "metric": 'pg_settings_numeric_value{setting="wal_buffers"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="wal_buffers"}',
        "category": "wal",
        "unit": "bytes",
        "value_type": "bytes",
        "description": "Shared memory used for buffering WAL writes.",
    },
    {
        "name": "max_connections",
        "display_name": "Max Connections",
        "metric": 'pg_settings_numeric_value{setting="max_connections"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="max_connections"}',
        "category": "connections",
        "unit": "count",
        "value_type": "integer",
        "description": "Maximum number of concurrent database connections allowed.",
    },
    {
        "name": "autovacuum",
        "display_name": "Autovacuum Enabled",
        "metric": 'pg_settings_numeric_value{setting="autovacuum"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="autovacuum"}',
        "category": "autovacuum",
        "unit": "boolean",
        "value_type": "boolean",
        "description": "Whether autovacuum is enabled for this instance.",
    },
    {
        "name": "autovacuum_max_workers",
        "display_name": "Autovacuum Workers",
        "metric": 'pg_settings_numeric_value{setting="autovacuum_max_workers"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="autovacuum_max_workers"}',
        "category": "autovacuum",
        "unit": "count",
        "value_type": "integer",
        "description": "Maximum number of autovacuum worker processes.",
    },
    {
        "name": "autovacuum_vacuum_cost_limit",
        "display_name": "Autovacuum Cost Limit",
        "metric": 'pg_settings_numeric_value{setting="autovacuum_vacuum_cost_limit"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="autovacuum_vacuum_cost_limit"}',
        "category": "autovacuum",
        "unit": "cost",
        "value_type": "integer",
        "description": "Cost limit for autovacuum to throttle vacuum operations (−1 means unlimited).",
    },
    {
        "name": "checkpoint_completion_target",
        "display_name": "Checkpoint Completion Target",
        "metric": 'pg_settings_numeric_value{setting="checkpoint_completion_target"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="checkpoint_completion_target"}',
        "category": "wal",
        "unit": "ratio",
        "value_type": "ratio",
        "description": "Proportion of checkpoint interval used to complete a checkpoint.",
    },
    {
        "name": "effective_io_concurrency",
        "display_name": "Effective IO Concurrency",
        "metric": 'pg_settings_numeric_value{setting="effective_io_concurrency"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="effective_io_concurrency"}',
        "category": "io",
        "unit": "count",
        "value_type": "integer",
        "description": "Number of concurrent disk IO operations the planner assumes.",
    },
    {
        "name": "random_page_cost",
        "display_name": "Random Page Cost",
        "metric": 'pg_settings_numeric_value{setting="random_page_cost"}',
        "fallback_metric": 'pg_settings_core_parameters_metric_value{parameter="random_page_cost"}',
        "category": "planner",
        "unit": "cost",
        "value_type": "float",
        "description": "Relative cost for a random page access compared to sequential.",
    },
]

class NodeActionRequest(BaseModel):
    action: str
    reason: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


def _resolve_cluster_ssh_config(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """Get SSH configuration for cluster from provision job or cluster labels."""
    # First, try to get from cluster labels
    if isinstance(cluster.labels, dict):
        label_config = cluster.labels.get("ssh_config")
        if isinstance(label_config, dict) and label_config:
            return label_config
        
        # Try individual SSH fields in labels
        candidate = {
            "user": cluster.labels.get("ssh_user"),
            "password": cluster.labels.get("ssh_password"),
            "key_path": cluster.labels.get("ssh_key_path"),
            "port": cluster.labels.get("ssh_port"),
            "sudo_password": cluster.labels.get("sudo_password"),
        }
        if any(value is not None for value in candidate.values()):
            config = {k: v for k, v in candidate.items() if v is not None}
            if "port" in config:
                try:
                    config["port"] = int(config["port"])
                except (TypeError, ValueError):
                    config.pop("port", None)
            if config:
                return config
    
    # Try to get from latest provision job (check both provision_cluster and provision_redis_cluster)
    latest_provision = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster.id,
            Job.type.in_([
                "provision_cluster",
                "provision_redis_cluster",
                "provision_mongodb_replicaset",
                "provision_mongodb_shard",
                "import_cluster",
            ])
        )
        .order_by(Job.started_at.desc().nullslast())
        .first()
    )
    
    if latest_provision:
        print(f"[DEBUG] Found provision job: {latest_provision.id} for cluster {cluster.id}")
        print(f"[DEBUG] Payload type: {type(latest_provision.payload)}")
        
        if isinstance(latest_provision.payload, dict):
            print(f"[DEBUG] Payload keys: {list(latest_provision.payload.keys())[:20]}")  # Show first 20 keys
            
            # Try nested ssh_config first
            ssh_config = latest_provision.payload.get("ssh_config")
            print(f"[DEBUG] ssh_config from payload: {type(ssh_config)}")
            if isinstance(ssh_config, dict) and ssh_config:
                print(f"[DEBUG] Found nested ssh_config with keys: {list(ssh_config.keys())}")
                return ssh_config
            
            # Try root-level SSH fields in payload
            root_level_config = {
                "user": latest_provision.payload.get("sshUser") or latest_provision.payload.get("ssh_user"),
                "key_path": latest_provision.payload.get("sshKeyPath") or latest_provision.payload.get("ssh_key_path"),
                "password": latest_provision.payload.get("sshPassword") or latest_provision.payload.get("ssh_password"),
                "port": latest_provision.payload.get("sshPort") or latest_provision.payload.get("ssh_port", 22),
            }
            print(f"[DEBUG] Root-level SSH config: {root_level_config}")
            # Remove None values
            root_level_config = {k: v for k, v in root_level_config.items() if v is not None}
            if root_level_config:
                # Convert port to int if present
                if "port" in root_level_config:
                    try:
                        root_level_config["port"] = int(root_level_config["port"])
                    except (TypeError, ValueError):
                        root_level_config.pop("port", None)
                if root_level_config:
                    print(f"[DEBUG] Returning root-level SSH config: {root_level_config}")
                    return root_level_config
        else:
            print(f"[DEBUG] Payload is not a dict: {type(latest_provision.payload)}")
    else:
        print(f"[DEBUG] No provision job found for cluster {cluster.id}")
    
    # Don't provide default user - SSH config must be provided during provisioning
    raise HTTPException(
        status_code=400,
        detail="SSH configuration for this cluster could not be located. Please ensure the cluster was provisioned with SSH configuration (user, key_path or password).",
    )

class ClusterCreate(BaseModel):
    name: str
    engine: str
    version: str
    topology: str
    environment: str
    region: str
    project_id: Optional[str] = None
    profile_id: Optional[str] = None
    labels: Optional[Dict[str, Any]] = {}
    nodes: Any  # Dict for PostgreSQL, List for Redis
    ssh_config: SSHConfig
    node_config: Optional[NodeConfig] = None
    options: Optional[Dict[str, Any]] = {}
    extensions: Optional[List[str]] = []
    postgres_exporter_port: Optional[int] = None
    install_haproxy: Optional[bool] = False
    install_pgbouncer: Optional[bool] = False
    haproxy_node_ip: Optional[str] = None
    pgbouncer_node_ip: Optional[str] = None
    # pgedge-specific fields
    pgedge_home: Optional[str] = None
    pgedge_version: Optional[str] = None
    replication_user: Optional[str] = None
    # Redis-specific fields
    redis_port: Optional[int] = None
    redis_password: Optional[str] = None
    redis_maxmemory: Optional[str] = None
    redis_exporter_port: Optional[int] = None
    sentinel_port: Optional[int] = None
    sentinel_quorum: Optional[int] = None
    sentinel_master_name: Optional[str] = None
    cluster_replicas: Optional[int] = None
    # MongoDB replica set
    mongo_port: Optional[int] = None
    mongo_repl_set_name: Optional[str] = None

class ClusterRepairRequest(BaseModel):
    ssh_config: SSHConfig
    node_config: Optional[NodeConfig] = None
    primary_nodes: Optional[List[str]] = None
    replica_nodes: Optional[List[str]] = None
    etcd_hosts: Optional[List[Dict[str, str]]] = None
    extensions: Optional[List[str]] = None

@router.get("")
def list_clusters(request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    # Filter out deleted and deleting clusters; scope by tenant when multi-tenant is on
    from ..services import tenancy as tenancy_svc

    q = db.query(Cluster).filter(
        Cluster.status != "deleted",
        Cluster.status != "deleting",
    )
    org_id = tenancy_svc.resolve_active_organization_id(request, db)
    q = tenancy_svc.filter_clusters_by_org(q, org_id)
    clusters = q.all()
    return {
        "clusters": [
            {
                "id": str(c.id),
            "name": c.name,
            "engine": c.engine,
            "version": c.version,
                "topology": c.topology,
                "environment": c.environment,
                "region": c.region,
            "status": c.status,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "endpoints": c.endpoints if isinstance(c.endpoints, dict) else {},
                "nodes": [
                    {
                        "id": str(n.id),
                        "ip": n.ip,
                        "hostname": n.hostname,
                        "role": n.role,
                        # List view: persisted state only. Realtime TCP probes belong on
                        # GET /clusters/{id} — probing every node here freezes the UI when
                        # hosts are unreachable (e.g. demo/screenshot clusters).
                        "status": _normalize_node_status_from_record(n),
                        "state": n.state if hasattr(n, 'state') else None,
                        "port": n.labels.get("port") if isinstance(n.labels, dict) and "port" in n.labels else None,
                    }
                    for n in c.nodes
                ] if hasattr(c, 'nodes') and c.nodes else [],
            }
            for c in clusters
        ]
    }


@router.get("/meta/version-matrix")
def get_meta_version_matrix() -> Dict[str, Any]:
    """
    Create Cluster SSOT: technologies, vendors, versions, OS notes.
    Data loaded from config-ansible/vars/version_matrix.yml.
    """
    try:
        return get_ui_meta_catalog()
    except Exception as e:
        logger.warning("Falling back to constants for version matrix: %s", e)
        return {"vendor_versions": get_vendor_versions()}


# ============================================================================
# Global Monitoring Endpoints
# ============================================================================

def _monitoring_clusters_for_request(request: Request, db: Session) -> List[Cluster]:
    from ..services import tenancy as tenancy_svc

    org_id = tenancy_svc.resolve_active_organization_id(request, db)
    q = db.query(Cluster).filter(
        Cluster.status != "deleted",
        Cluster.status != "deleting",
    )
    q = tenancy_svc.filter_clusters_by_org(q, org_id)
    return q.all()


def _prom_instance_regex(ips: List[str]) -> Optional[str]:
    """Build Prometheus instance=~ regex for node exporter style host:port labels."""
    clean = [ip.strip() for ip in ips if ip and str(ip).strip()]
    if not clean:
        return None
    # Escape dots in IPs for regex
    parts = [re.escape(ip) for ip in clean]
    return f"({'|'.join(parts)}):.*"


@router.get("/monitoring/overview")
async def get_monitoring_overview(
    request: Request,
    hours: Optional[int] = 1,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get monitoring overview metrics for the active tenant."""

    clusters = _monitoring_clusters_for_request(request, db)

    if not clusters:
        return {
            "summary": {
                "total_clusters": 0,
                "total_nodes": 0,
                "active_clusters": 0,
                "total_cpu_usage": 0.0,
                "total_memory_usage": 0.0,
                "total_disk_usage": 0.0,
                "total_connections": 0,
            },
            "metrics": {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Aggregate metrics across tenant clusters
    total_cpu = 0.0
    total_memory = 0.0
    total_disk = 0.0
    total_connections = 0
    active_clusters = 0
    total_nodes = 0

    all_node_ips = []
    for cluster in clusters:
        if cluster.status == "ready":
            active_clusters += 1
        nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        for node in nodes:
            if node.ip:
                all_node_ips.append(node.ip)
                total_nodes += 1

    # No nodes yet → inventory only, do not pull global Prometheus averages
    if not all_node_ips:
        return {
            "summary": {
                "total_clusters": len(clusters),
                "total_nodes": 0,
                "active_clusters": active_clusters,
                "total_cpu_usage": 0.0,
                "total_memory_usage": 0.0,
                "total_disk_usage": 0.0,
                "total_connections": 0,
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    prom_client = build_prometheus_client(clusters[0] if clusters else None)
    prometheus_error = None
    inst = _prom_instance_regex(all_node_ips)
    inst_filter = f'instance=~"{inst}"' if inst else ""

    try:
        cpu_query = (
            f'avg(100 - (avg by (instance) (irate(node_cpu_seconds_total{{mode="idle",{inst_filter}}}[5m])) * 100))'
            if inst_filter
            else 'avg(100 - (avg by (instance) (irate(node_cpu_seconds_total{mode="idle"}[5m])) * 100))'
        )
        cpu_result = await prom_client.query(cpu_query)
        if cpu_result.get("status") == "success":
            data = cpu_result.get("data", {})
            results = data.get("result", [])
            if results:
                total_cpu = float(results[0].get("value", [None, 0])[1])

        memory_query = (
            f'avg((1 - (node_memory_MemAvailable_bytes{{{inst_filter}}} / node_memory_MemTotal_bytes{{{inst_filter}}})) * 100)'
            if inst_filter
            else 'avg((1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100)'
        )
        memory_result = await prom_client.query(memory_query)
        if memory_result.get("status") == "success":
            data = memory_result.get("data", {})
            results = data.get("result", [])
            if results:
                total_memory = float(results[0].get("value", [None, 0])[1])

        disk_query = (
            f'avg((1 - (node_filesystem_avail_bytes{{{inst_filter},mountpoint="/"}} / node_filesystem_size_bytes{{{inst_filter},mountpoint="/"}})) * 100)'
            if inst_filter
            else 'avg((1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100)'
        )
        disk_result = await prom_client.query(disk_query)
        if disk_result.get("status") == "success":
            data = disk_result.get("data", {})
            results = data.get("result", [])
            if results:
                total_disk = float(results[0].get("value", [None, 0])[1])

        connections_query = (
            f'sum(pg_stat_activity_count{{{inst_filter}}})'
            if inst_filter
            else 'sum(pg_stat_activity_count)'
        )
        connections_result = await prom_client.query(connections_query)
        if connections_result.get("status") == "success":
            data = connections_result.get("data", {})
            results = data.get("result", [])
            if results:
                total_connections = int(float(results[0].get("value", [None, 0])[1]))

    except Exception as e:
        import logging
        logger = logging.getLogger(__name__)
        error_msg = str(e)
        logger.warning(f"Failed to fetch Prometheus metrics: {error_msg}")
        if "Failed to connect" in error_msg or "Connection" in error_msg:
            prometheus_error = f"Prometheus tidak dapat diakses di {prom_client.base_url}. Pastikan Prometheus berjalan dan dapat diakses dari backend."
        else:
            prometheus_error = f"Error saat mengambil metrics dari Prometheus: {error_msg}"

    return {
        "summary": {
            "total_clusters": len(clusters),
            "total_nodes": total_nodes,
            "active_clusters": active_clusters,
            "total_cpu_usage": round(total_cpu, 2),
            "total_memory_usage": round(total_memory, 2),
            "total_disk_usage": round(total_disk, 2),
            "total_connections": total_connections,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "error": prometheus_error,
    }


@router.get("/monitoring/timeseries")
async def get_global_timeseries(
    request: Request,
    metric_type: str,
    hours: Optional[int] = 1,
    step: Optional[str] = "1m",
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get time series for the active tenant (empty tenant → empty series)."""

    clusters = _monitoring_clusters_for_request(request, db)
    if not clusters:
        return {
            "metric_type": metric_type,
            "data": {"status": "success", "data": {"resultType": "matrix", "result": []}},
            "start": None,
            "end": None,
        }

    node_ips: List[str] = []
    for cluster in clusters:
        for node in db.query(Node).filter(Node.cluster_id == cluster.id).all():
            if node.ip:
                node_ips.append(node.ip)
    if not node_ips:
        return {
            "metric_type": metric_type,
            "data": {"status": "success", "data": {"resultType": "matrix", "result": []}},
            "start": None,
            "end": None,
        }

    prom_client = build_prometheus_client(clusters[0] if clusters else None)
    inst = _prom_instance_regex(node_ips)
    inst_sel = f'instance=~"{inst}"' if inst else ""

    from ..services.recording_queries import pg_cache_hit_ratio, pg_connections, pg_qps, pg_replication_lag

    # Prefer dbone:* recording rules (PMM-style) with raw PromQL fallback — scoped by instance when possible
    if inst_sel:
        queries = {
            "cpu": f'100 - (avg by (instance) (irate(node_cpu_seconds_total{{mode="idle",{inst_sel}}}[5m])) * 100)',
            "memory": f'(1 - (node_memory_MemAvailable_bytes{{{inst_sel}}} / node_memory_MemTotal_bytes{{{inst_sel}}})) * 100',
            "disk": f'avg((1 - (node_filesystem_avail_bytes{{{inst_sel},mountpoint="/"}} / node_filesystem_size_bytes{{{inst_sel},mountpoint="/"}})) * 100)',
            "network_rx": f'rate(node_network_receive_bytes_total{{{inst_sel}}}[5m])',
            "network_tx": f'rate(node_network_transmit_bytes_total{{{inst_sel}}}[5m])',
            "connections": pg_connections(),
            "tps": pg_qps(),
            "cache_hit_ratio": pg_cache_hit_ratio(as_percent=True),
            "replication_lag": pg_replication_lag(),
        }
    else:
        queries = {
            "cpu": '100 - (avg by (instance) (irate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)',
            "memory": '(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100',
            "disk": 'avg((1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100)',
            "network_rx": 'rate(node_network_receive_bytes_total[5m])',
            "network_tx": 'rate(node_network_transmit_bytes_total[5m])',
            "connections": pg_connections(),
            "tps": pg_qps(),
            "cache_hit_ratio": pg_cache_hit_ratio(as_percent=True),
            "replication_lag": pg_replication_lag(),
        }

    query = queries.get(metric_type.lower())
    if not query:
        return {
            "metric_type": metric_type,
            "data": None,
            "error": f"Unknown metric type: {metric_type}",
        }

    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=hours or 1)

        result = await prom_client.query_range(
            query=query,
            start=start,
            end=end,
            step=step or "1m",
        )

        if result and isinstance(result, dict) and result.get("status") == "error":
            error_msg = result.get("error", "Unknown Prometheus error")
            return {
                "metric_type": metric_type,
                "data": None,
                "error": f"Prometheus error: {error_msg}",
            }

        return {
            "metric_type": metric_type,
            "data": result,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
    except Exception as e:
        error_msg = str(e)
        if "Failed to connect" in error_msg or "Connection" in error_msg:
            error_msg = f"Prometheus tidak dapat diakses di {prom_client.base_url}. Pastikan Prometheus berjalan dan dapat diakses dari backend."
        return {
            "metric_type": metric_type,
            "data": None,
            "error": error_msg,
        }


@router.get("/monitoring/nodes")
async def get_monitoring_nodes(
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get nodes for the active tenant with their current metrics."""

    cluster_list = _monitoring_clusters_for_request(request, db)
    clusters = {c.id: c for c in cluster_list}
    if not clusters:
        return {"nodes": [], "total": 0}

    nodes = db.query(Node).filter(Node.cluster_id.in_(list(clusters.keys()))).all()

    if not nodes:
        return {
            "nodes": [],
            "total": 0,
        }

    # Use first cluster's Prometheus config
    prom_client = build_prometheus_client(list(clusters.values())[0] if clusters else None)
    
    nodes_data = []
    
    for node in nodes:
        if not node.ip:
            continue
        
        cluster = clusters.get(node.cluster_id)
        node_metrics = {
            "node_id": str(node.id),
            "node_ip": node.ip,
            "hostname": node.hostname or node.ip,
            "cluster_id": str(node.cluster_id),
            "cluster_name": cluster.name if cluster else "Unknown",
            "role": node.role or "unknown",
            "state": node.state or "unknown",
            "engine": cluster.engine if cluster else "unknown",
        }
        
        labels = cluster.labels if cluster and isinstance(cluster.labels, dict) else {}
        if labels.get("cluster_type") == "cloud_managed":
            try:
                from ..services.cloud_host_metrics import apply_node_usage
                await asyncio.to_thread(apply_node_usage, cluster, node, node_metrics)
            except Exception as e:
                logger.warning("CloudWatch node metrics failed for %s: %s", node.ip, e)
            nodes_data.append(node_metrics)
            continue

        # Try to get real-time metrics from Prometheus
        try:
            instance_filter = f'instance="{node.ip}:9100"'
            
            # CPU usage
            cpu_query = f'100 - (avg by (instance) (irate(node_cpu_seconds_total{{mode="idle",{instance_filter}}}[5m])) * 100)'
            cpu_result = await prom_client.query(cpu_query)
            if cpu_result.get("status") == "success":
                data = cpu_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["cpu_usage"] = float(results[0].get("value", [None, 0])[1])
            
            # Memory usage
            memory_query = f'(1 - (node_memory_MemAvailable_bytes{{{instance_filter}}} / node_memory_MemTotal_bytes{{{instance_filter}}})) * 100)'
            memory_result = await prom_client.query(memory_query)
            if memory_result.get("status") == "success":
                data = memory_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["memory_usage"] = float(results[0].get("value", [None, 0])[1])
            
            # Memory total
            memory_total_query = f'node_memory_MemTotal_bytes{{{instance_filter}}}'
            memory_total_result = await prom_client.query(memory_total_query)
            if memory_total_result.get("status") == "success":
                data = memory_total_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["memory_total_bytes"] = float(results[0].get("value", [None, 0])[1])
            
            # Memory available percentage
            memory_available_query = f'(node_memory_MemAvailable_bytes{{{instance_filter}}} / node_memory_MemTotal_bytes{{{instance_filter}}}) * 100'
            memory_available_result = await prom_client.query(memory_available_query)
            if memory_available_result.get("status") == "success":
                data = memory_available_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["memory_available_percent"] = float(results[0].get("value", [None, 0])[1])
            
            # Disk usage
            disk_query = f'(1 - (node_filesystem_avail_bytes{{{instance_filter},mountpoint="/"}} / node_filesystem_size_bytes{{{instance_filter},mountpoint="/"}})) * 100)'
            disk_result = await prom_client.query(disk_query)
            if disk_result.get("status") == "success":
                data = disk_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["disk_usage"] = float(results[0].get("value", [None, 0])[1])
            
            # Disk total
            disk_total_query = f'node_filesystem_size_bytes{{{instance_filter},mountpoint="/"}}'
            disk_total_result = await prom_client.query(disk_total_query)
            if disk_total_result.get("status") == "success":
                data = disk_total_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["disk_total_bytes"] = float(results[0].get("value", [None, 0])[1])
            
            # Disk available percentage
            disk_available_query = f'(node_filesystem_avail_bytes{{{instance_filter},mountpoint="/"}} / node_filesystem_size_bytes{{{instance_filter},mountpoint="/"}}) * 100'
            disk_available_result = await prom_client.query(disk_available_query)
            if disk_available_result.get("status") == "success":
                data = disk_available_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["disk_available_percent"] = float(results[0].get("value", [None, 0])[1])
            
            # Load average
            load_query = f'node_load1{{{instance_filter}}}'
            load_result = await prom_client.query(load_query)
            if load_result.get("status") == "success":
                data = load_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["load_average"] = float(results[0].get("value", [None, 0])[1])
            
            # Uptime
            uptime_query = f'time() - node_boot_time_seconds{{{instance_filter}}}'
            uptime_result = await prom_client.query(uptime_query)
            if uptime_result.get("status") == "success":
                data = uptime_result.get("data", {})
                results = data.get("result", [])
                if results:
                    node_metrics["uptime_seconds"] = float(results[0].get("value", [None, 0])[1])
        
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Failed to fetch metrics for node {node.ip}: {e}")
        
        nodes_data.append(node_metrics)
    
    return {
        "nodes": nodes_data,
        "total": len(nodes_data),
    }


@router.get("/monitoring/services")
async def get_monitoring_services(
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get services for the active tenant."""

    clusters = _monitoring_clusters_for_request(request, db)

    if not clusters:
        return {
            "services": [],
            "total": 0,
        }
    
    services_data = []
    
    for cluster in clusters:
        # Get services for this cluster
        try:
            services_result = await get_cluster_services(cluster.id, db)
            cluster_services = services_result.get("services", [])
            
            engine_lower = (cluster.engine or "").lower()

            def _infer_service_port(service_name: str) -> int:
                name = (service_name or "").lower()
                if "postgres" in name:
                    return 5432
                if "pgbouncer" in name:
                    return 6432
                if "etcd" in name:
                    return 2379
                if "patroni" in name:
                    return 8008
                if "haproxy" in name:
                    return 5000
                if "mongo" in name:
                    return 27017
                if "proxysql" in name:
                    return 6033
                if "mysql" in name or "mariadb" in name:
                    return 3306
                if "redis" in name:
                    return 6379
                if "clickhouse-server" in name or name == "clickhouse":
                    return 9000
                if "clickhouse_exporter" in name or "clickhouse-exporter" in name:
                    return 9363
                return 0

            for service in cluster_services:
                # get_cluster_services returns grouped nodes in many engines:
                # {"name": "...", "type": "...", "nodes": [{"ip":"...","status":"..."}]}
                nodes = service.get("nodes") if isinstance(service, dict) else None
                if isinstance(nodes, list) and nodes:
                    for node_entry in nodes:
                        node_ip = node_entry.get("ip")
                        if not node_ip:
                            continue
                        service_info = {
                            "service_id": f"{cluster.id}-{service.get('name')}-{node_ip}",
                            "service_name": service.get("name"),
                            "service_type": service.get("type"),
                            "node_ip": node_ip,
                            "port": service.get("port") or _infer_service_port(service.get("name")),
                            "status": node_entry.get("status") or service.get("overall_status") or "unknown",
                            "role": service.get("role"),
                            "cluster_id": str(cluster.id),
                            "cluster_name": cluster.name,
                            "engine": cluster.engine,
                        }
                        services_data.append(service_info)
                else:
                    # Compatibility with flat payload shape
                    node_ip = service.get("node")
                    if not node_ip:
                        continue
                    service_info = {
                        "service_id": f"{cluster.id}-{service.get('name')}-{node_ip}",
                        "service_name": service.get("name"),
                        "service_type": service.get("type"),
                        "node_ip": node_ip,
                        "port": service.get("port") or _infer_service_port(service.get("name")),
                        "status": service.get("status") or "unknown",
                        "role": service.get("role"),
                        "cluster_id": str(cluster.id),
                        "cluster_name": cluster.name,
                        "engine": cluster.engine,
                    }
                    services_data.append(service_info)
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"Failed to get services for cluster {cluster.id}: {e}")
            continue
    
    return {
        "services": services_data,
        "total": len(services_data),
    }


class CloudApiAttachIn(BaseModel):
    aws_access_key_id: Optional[str] = None
    aws_secret_access_key: Optional[str] = None
    aws_region: Optional[str] = None
    gcp_service_account_json: Optional[str] = None
    azure_tenant_id: Optional[str] = None
    azure_client_id: Optional[str] = None
    azure_client_secret: Optional[str] = None


@router.post("/{cluster_id}/cloud-api")
def attach_cloud_api(
    cluster_id: str,
    body: CloudApiAttachIn,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Store a read-only provider key in Vault and check that it can see the database."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    labels = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") != "cloud_managed":
        raise HTTPException(status_code=400, detail="Cloud API credentials apply to a managed cloud database.")
    from ..services.cloud_host_metrics import clear_cache, probe_aws
    from ..services.cloud_import import cluster_api_secret_path, normalize_cloud_api, store_secret
    try:
        secret = normalize_cloud_api(body.model_dump(), str(labels.get("cloud_provider") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not secret:
        raise HTTPException(status_code=400, detail="Cloud API credentials are incomplete.")
    if secret.get("provider") == "aws":
        nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        host = ""
        for node in nodes:
            if (node.role or "").lower() in ("primary", "master", "writer"):
                host = node.hostname or node.ip or ""
                break
        if not host and nodes:
            host = nodes[0].hostname or nodes[0].ip or ""
        try:
            probe_aws(secret, host)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        store_secret(cluster_api_secret_path(str(cluster.id)), secret)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    labels["cloud_api_stored"] = True
    if secret.get("aws_region"):
        labels["aws_region"] = secret["aws_region"]
    cluster.labels = labels
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(cluster, "labels")
    db.commit()
    clear_cache(str(cluster.id))
    return {"cloud_api_stored": True}


@router.get("/monitoring/nodes/{node_ip}/timeseries")
async def get_node_monitoring_timeseries(
    node_ip: str,
    metric_type: str,
    hours: Optional[int] = 1,
    step: Optional[str] = "1m",
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get time series data for a specific node."""
    
    # Find node by IP
    node = db.query(Node).filter(Node.ip == node_ip).first()
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    
    cluster = db.query(Cluster).filter(Cluster.id == node.cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a cloud-managed cluster
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    cluster_type = labels.get("cluster_type", "self_managed")
    is_cloud_managed = cluster_type == "cloud_managed"
    cloud_provider = labels.get("cloud_provider", "").lower()
    
    # Managed databases have no node exporter. AWS host charts come from CloudWatch.
    if is_cloud_managed and cloud_provider in ['gcp', 'aws', 'azure']:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=hours or 1)
        step_seconds = 60
        if step:
            if step.endswith('m'):
                step_seconds = int(step[:-1]) * 60
            elif step.endswith('h'):
                step_seconds = int(step[:-1]) * 3600
            elif step.endswith('s'):
                step_seconds = int(step[:-1])
            else:
                step_seconds = int(step) if step.isdigit() else 60
        from ..services.cloud_host_metrics import timeseries_for_node
        return await asyncio.to_thread(
            timeseries_for_node, cluster, node, metric_type, start, end, step_seconds
        )
    
    # For self-managed clusters or if cloud API fails, use Prometheus
    """Get time series data for a specific node."""
    
    # Find node
    node = db.query(Node).filter(Node.ip == node_ip).first()
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")
    
    cluster = db.query(Cluster).filter(Cluster.id == node.cluster_id).first()
    prom_client = build_prometheus_client(cluster)
    
    instance_filter = f'instance="{node_ip}:9100"'
    
    queries = {
        "cpu": f'100 - (avg by (instance) (irate(node_cpu_seconds_total{{mode="idle",{instance_filter}}}[5m])) * 100)',
        "cpu_user": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="user",{instance_filter}}}[5m])) * 100',
        "cpu_system": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="system",{instance_filter}}}[5m])) * 100',
        "cpu_idle": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="idle",{instance_filter}}}[5m])) * 100',
        "cpu_iowait": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="iowait",{instance_filter}}}[5m])) * 100',
        "cpu_steal": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="steal",{instance_filter}}}[5m])) * 100',
        "cpu_softirq": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="softirq",{instance_filter}}}[5m])) * 100',
        "cpu_irq": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="irq",{instance_filter}}}[5m])) * 100',
        "cpu_nice": f'avg by (instance) (irate(node_cpu_seconds_total{{mode="nice",{instance_filter}}}[5m])) * 100',
        "cpu_load": f'node_load1{{{instance_filter}}}',
        "cpu_load5": f'node_load5{{{instance_filter}}}',
        "cpu_load15": f'node_load15{{{instance_filter}}}',
        "cpu_cores": f'count(node_cpu_seconds_total{{mode="idle",{instance_filter}}})',
        "cpu_max_core": f'max(100 - (irate(node_cpu_seconds_total{{mode="idle",{instance_filter}}}[5m]) * 100)) by (cpu)',
        "memory": f'(1 - (node_memory_MemAvailable_bytes{{{instance_filter}}} / node_memory_MemTotal_bytes{{{instance_filter}}})) * 100)',
        "memory_total": f'node_memory_MemTotal_bytes{{{instance_filter}}}',
        "memory_available": f'(node_memory_MemAvailable_bytes{{{instance_filter}}} / node_memory_MemTotal_bytes{{{instance_filter}}}) * 100',
        "memory_virtual": f'node_memory_Virtual_total_bytes{{{instance_filter}}}',
        "disk": f'(1 - (node_filesystem_avail_bytes{{{instance_filter},mountpoint="/"}} / node_filesystem_size_bytes{{{instance_filter},mountpoint="/"}})) * 100)',
        "disk_total": f'node_filesystem_size_bytes{{{instance_filter},mountpoint="/"}}',
        "disk_available": f'(node_filesystem_avail_bytes{{{instance_filter},mountpoint="/"}} / node_filesystem_size_bytes{{{instance_filter},mountpoint="/"}}) * 100',
        "load": f'node_load1{{{instance_filter}}}',
        "uptime": f'node_boot_time_seconds{{{instance_filter}}}',
        "network_rx": f'rate(node_network_receive_bytes_total{{{instance_filter}}}[5m])',
        "network_tx": f'rate(node_network_transmit_bytes_total{{{instance_filter}}}[5m])',
        "disk_read": f'rate(node_disk_read_bytes_total{{{instance_filter}}}[5m])',
        "disk_write": f'rate(node_disk_write_bytes_total{{{instance_filter}}}[5m])',
    }
    
    query = queries.get(metric_type.lower())
    if not query:
        return {
            "metric_type": metric_type,
            "node_ip": node_ip,
            "data": None,
            "error": f"Unknown metric type: {metric_type}",
        }
    
    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=hours or 1)
        
        result = await prom_client.query_range(
            query=query,
            start=start,
            end=end,
            step=step or "1m",
        )
        
        return {
            "metric_type": metric_type,
            "node_ip": node_ip,
            "data": result,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
    except Exception as e:
        return {
            "metric_type": metric_type,
            "node_ip": node_ip,
            "data": None,
            "error": str(e),
        }


@router.get("/monitoring/services/{service_id}/timeseries")
async def get_service_monitoring_timeseries(
    service_id: str,
    metric_type: str,
    hours: Optional[int] = 1,
    step: Optional[str] = "1m",
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get time series data for a specific service."""
    
    # Parse service_id: cluster_id-service_name-node_ip
    # Service ID format: {cluster_id}-{service_name}-{node_ip}
    # We need to find the last occurrence of a valid IP pattern to split correctly
    # Try to find IP address pattern at the end (e.g., 10.10.0.210)
    ip_pattern = r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$'
    match = re.search(ip_pattern, service_id)
    
    if not match:
        raise HTTPException(status_code=400, detail="Invalid service_id format: IP address not found")
    
    node_ip = match.group(0)
    remaining = service_id[:match.start()].rstrip('-')
    
    # Split remaining to get cluster_id and service_name
    # cluster_id is UUID format, so find where UUID ends
    uuid_pattern = r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
    uuid_match = re.match(uuid_pattern, remaining)
    
    if not uuid_match:
        raise HTTPException(status_code=400, detail="Invalid service_id format: cluster_id not found")
    
    cluster_id = uuid_match.group(0)
    service_name = remaining[len(cluster_id):].lstrip('-')
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a cloud-managed cluster
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    cluster_type = labels.get("cluster_type", "self_managed")
    is_cloud_managed = cluster_type == "cloud_managed"
    
    # For cloud-managed clusters, use query-based monitoring
    if is_cloud_managed and cluster.engine.lower() == "postgresql":
        try:
            from ..services.query_based_monitoring import QueryBasedMonitoringService
            from ..services.connection_manager import get_cluster_connection_string
            
            # Get connection string for cloud-managed cluster
            primary_node = None
            nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
            for node in nodes:
                if node.role in ("primary", "master", "leader") or not node.role:
                    primary_node = node
                    break
            if not primary_node and nodes:
                primary_node = nodes[0]
            
            conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
            if not conn_string:
                return {
                    "metric_type": metric_type,
                    "service_id": service_id,
                    "data": None,
                    "error": "Cannot get connection string for cloud-managed cluster. Please configure database credentials.",
                }
            
            # Use query-based monitoring
            monitoring_service = QueryBasedMonitoringService(conn_string)
            end = datetime.now(timezone.utc)
            start = end - timedelta(hours=hours or 1)
            
            # Parse step to seconds
            step_seconds = 60  # Default
            if step:
                if step.endswith('m'):
                    step_seconds = int(step[:-1]) * 60
                elif step.endswith('h'):
                    step_seconds = int(step[:-1]) * 3600
                elif step.endswith('s'):
                    step_seconds = int(step[:-1])
                else:
                    step_seconds = int(step) if step.isdigit() else 60
            
            # Get metric data
            data_points = monitoring_service.get_metric(metric_type, start, end, step_seconds)
            
            # Format as Prometheus response
            result = monitoring_service.format_as_prometheus_response(data_points, metric_type)
            
            return {
                "metric_type": metric_type,
                "service_id": service_id,
                "data": result,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "monitoring_type": "query_based",  # Indicate this is query-based
            }
        except Exception as e:
            logger.error(f"Error in query-based monitoring for cloud-managed cluster: {e}", exc_info=True)
            return {
                "metric_type": metric_type,
                "service_id": service_id,
                "data": None,
                "error": f"Query-based monitoring failed: {str(e)}",
            }
    
    # For self-managed clusters, use Prometheus
    prom_client = build_prometheus_client(cluster)
    engine_lower = (cluster.engine or "").lower()
    is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
    
    # Build queries based on service type and metric
    query = None
    
    if service_name.lower() in ["postgresql", "postgres"]:
        from ..services.recording_queries import (
            pg_cache_hit_ratio,
            pg_connections,
            pg_qps,
            pg_replication_lag,
        )
        # PostgreSQL metrics — prefer dbone:* recording rules
        # PromQL uses Go strings: escape dots as [.] (re.escape's \. is invalid)
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:(9187|9188)"'
        instance_settings_filter = instance_filter
        queries = {
            "connections": pg_connections(node_ip=node_ip),
            "active_connections": f'sum(pg_stat_activity_count{{{instance_filter},state="active"}})',
            "idle_connections": f'sum(pg_stat_activity_count{{{instance_filter},state="idle"}})',
            "max_connections": 'avg(pg_settings_numeric_value{setting="max_connections",' + instance_settings_filter + '})',
            "tps": pg_qps(node_ip=node_ip),
            "cache_hit_ratio": pg_cache_hit_ratio(node_ip=node_ip, as_percent=True),
            "replication_lag": pg_replication_lag(node_ip=node_ip),
            "slow_queries": f'rate(pg_stat_statements_calls{{{instance_filter}}}[5m])',
            "shared_buffers": 'avg(pg_settings_numeric_value{setting="shared_buffers",' + instance_settings_filter + '})',
            "autovacuum": 'avg(pg_settings_numeric_value{setting="autovacuum",' + instance_settings_filter + '})',
            "autovacuum_workers": 'avg(pg_settings_numeric_value{setting="autovacuum_max_workers",' + instance_settings_filter + '})',
            "tuples_fetched": f'sum(rate(pg_stat_database_tup_fetched{{{instance_filter}}}[5m]))',
            "tuples_returned": f'sum(rate(pg_stat_database_tup_returned{{{instance_filter}}}[5m]))',
            "tuples_inserted": f'sum(rate(pg_stat_database_tup_inserted{{{instance_filter}}}[5m]))',
            "tuples_updated": f'sum(rate(pg_stat_database_tup_updated{{{instance_filter}}}[5m]))',
            "tuples_deleted": f'sum(rate(pg_stat_database_tup_deleted{{{instance_filter}}}[5m]))',
            "commits": f'sum(rate(pg_stat_database_xact_commit{{{instance_filter}}}[5m]))',
            "rollbacks": f'sum(rate(pg_stat_database_xact_rollback{{{instance_filter}}}[5m]))',
            "transaction_duration": f'avg(pg_stat_activity_max_tx_duration{{{instance_filter}}})',
        }
        query = queries.get(metric_type.lower())
    
    elif service_name.lower() in ["redis", "redis exporter"] or "redis" in service_name.lower():
        # Redis metrics
        instance_filter = f'instance=~"{node_ip}:(9121|6379)"'
        queries = {
            "commands": f'sum(rate(redis_commands_total{{{instance_filter}}}[5m]))',
            "keys": f'sum(redis_keys_total{{{instance_filter}}})',
            "memory": f'avg(redis_memory_used_bytes{{{instance_filter}}} / redis_memory_max_bytes{{{instance_filter}}} * 100)',
            "hits": f'sum(rate(redis_hits_total{{{instance_filter}}}[5m]))',
            "misses": f'sum(rate(redis_misses_total{{{instance_filter}}}[5m]))',
            "clients": f'sum(redis_connected_clients{{{instance_filter}}})',
        }
        query = queries.get(metric_type.lower())
    
    elif service_name.lower() in ["patroni"] or "patroni" in service_name.lower():
        # Patroni REST API doesn't expose Prometheus metrics format
        # Patroni health and status are monitored directly via REST API from the backend
        # Return error indicating that Prometheus metrics are not available for Patroni
        return {
            "metric_type": metric_type,
            "service_id": service_id,
            "data": None,
            "error": "Patroni REST API doesn't expose Prometheus metrics. Patroni status is monitored via REST API (/health, /cluster endpoints) from the backend, not via Prometheus.",
        }
    
    elif service_name.lower() in ["pgbouncer"] or "pgbouncer" in service_name.lower():
        # PgBouncer metrics - exporter usually on 9127; prefer dbone:* recording rules
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:9127"'
        queries = {
            "pgbouncer_pools_cl_active": (
                f'(sum(dbone:pgbouncer:active_clients{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_client_active_connections{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_client_active{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_cl_active{{{instance_filter}}}))'
            ),
            "pgbouncer_pools_cl_waiting": (
                f'(sum(dbone:pgbouncer:waiting_clients{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_client_waiting_connections{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_client_waiting{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_cl_waiting{{{instance_filter}}}))'
            ),
            "pgbouncer_pools_sv_active": (
                f'(sum(dbone:pgbouncer:active_servers{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_server_active_connections{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_server_active{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_sv_active{{{instance_filter}}}))'
            ),
            "pgbouncer_pools_sv_idle": (
                f'(sum(dbone:pgbouncer:idle_servers{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_server_idle_connections{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_server_idle{{{instance_filter}}}) or '
                f'sum(pgbouncer_pools_sv_idle{{{instance_filter}}}))'
            ),
            "pgbouncer_stats_total_requests": (
                f'(sum(rate(pgbouncer_stats_queries_pooled_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(pgbouncer_stats_total_requests{{{instance_filter}}}[5m])))'
            ),
            "pgbouncer_stats_total_query_time": (
                f'(sum(rate(pgbouncer_stats_queries_duration_seconds_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(pgbouncer_stats_total_query_time{{{instance_filter}}}[5m])))'
            ),
        }
        query = queries.get(metric_type.lower())
    
    elif service_name.lower() in ["haproxy", "load_balancer"] or "haproxy" in service_name.lower() or "load_balancer" in service_name.lower():
        # HAProxy metrics - exporter usually on 9101 or 8404
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:(9101|8404)"'
        queries = {
            "haproxy_backend_servers_up": (
                f'(sum(dbone:haproxy:backend_up{{{instance_filter}}}) or '
                f'sum(haproxy_server_up{{{instance_filter}}}) or '
                f'sum(haproxy_backend_servers_up{{{instance_filter}}}))'
            ),
            "haproxy_backend_servers_down": (
                f'(count(haproxy_server_up{{{instance_filter}}} == 0) or '
                f'sum(haproxy_backend_servers_down{{{instance_filter}}}))'
            ),
            "haproxy_backend_current_sessions": (
                f'(sum(haproxy_server_current_sessions{{{instance_filter}}}) or '
                f'sum(haproxy_backend_current_sessions{{{instance_filter}}}) or '
                f'sum(haproxy_frontend_current_sessions{{{instance_filter}}}))'
            ),
            "haproxy_backend_bytes_in": (
                f'(sum(rate(haproxy_server_bytes_in_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(haproxy_backend_bytes_in_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(haproxy_frontend_bytes_in_total{{{instance_filter}}}[5m])))'
            ),
            "haproxy_backend_bytes_out": (
                f'(sum(rate(haproxy_server_bytes_out_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(haproxy_backend_bytes_out_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(haproxy_frontend_bytes_out_total{{{instance_filter}}}[5m])))'
            ),
            "haproxy_backend_requests_total": (
                f'(sum(rate(haproxy_backend_http_responses_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(haproxy_frontend_http_requests_total{{{instance_filter}}}[5m])) or '
                f'sum(rate(haproxy_backend_requests_total{{{instance_filter}}}[5m])))'
            ),
        }
        query = queries.get(metric_type.lower())

    elif service_name.lower() in ["etcd"] or "etcd" in service_name.lower():
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:2379"'
        queries = {
            "etcd_has_leader": (
                f'(max(dbone:etcd:has_leader{{{instance_filter}}}) or '
                f'max(etcd_server_has_leader{{{instance_filter}}}))'
            ),
            "etcd_leader_changes": (
                f'(sum(dbone:etcd:leader_changes{{{instance_filter}}}) or '
                f'sum(rate(etcd_server_leader_changes_seen_total{{{instance_filter}}}[5m])))'
            ),
            "etcd_proposals_failed": f'sum(rate(etcd_server_proposals_failed_total{{{instance_filter}}}[5m]))',
            "etcd_db_size": f'max(etcd_mvcc_db_total_size_in_bytes{{{instance_filter}}})',
        }
        query = queries.get(metric_type.lower())

    elif "clickhouse" in service_name.lower():
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:9363"'
        queries = {
            "connections": f'max(ClickHouseMetrics_TCPConnection{{{instance_filter}}})',
            "queries": f'sum(rate(ClickHouseProfileEvents_Query{{{instance_filter}}}[5m]))',
            "memory_tracking": f'max(ClickHouseMetrics_MemoryTracking{{{instance_filter}}})',
            "replication_lag": f'max(ClickHouseAsyncMetrics_ReplicasMaxAbsoluteDelay{{{instance_filter}}})',
        }
        query = queries.get(metric_type.lower())

    elif service_name.lower() in ["mongod", "mongodb", "mongodb_exporter"] or "mongo" in service_name.lower():
        # MongoDB metrics - Percona mongodb_exporter usually on 9216
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:9216"'
        queries = {
            # Sum core opcounters as ops/sec approximation
            "ops_per_sec": (
                f'sum(rate(mongodb_ss_opcounters_insert{{{instance_filter}}}[5m])) + '
                f'sum(rate(mongodb_ss_opcounters_query{{{instance_filter}}}[5m])) + '
                f'sum(rate(mongodb_ss_opcounters_update{{{instance_filter}}}[5m])) + '
                f'sum(rate(mongodb_ss_opcounters_delete{{{instance_filter}}}[5m])) + '
                f'sum(rate(mongodb_ss_opcounters_getmore{{{instance_filter}}}[5m])) + '
                f'sum(rate(mongodb_ss_opcounters_command{{{instance_filter}}}[5m]))'
            ),
            "connections": f'sum(mongodb_ss_connections{{{instance_filter}}})',
            # WiredTiger cache hit ratio approximation
            "cache_hit_ratio": (
                f'(1 - (sum(rate(mongodb_mongod_wiredtiger_cache_pages_read_into_cache_total{{{instance_filter}}}[5m])) / '
                f'clamp_min(sum(rate(mongodb_mongod_wiredtiger_cache_pages_requested_from_cache_total{{{instance_filter}}}[5m])), 1))) * 100'
            ),
            "replication_lag": f'max(mongodb_mongod_replset_member_replication_lag{{{instance_filter}}})',
        }
        query = queries.get(metric_type.lower())

    elif service_name.lower() in ["mysql", "mysqld", "mariadb", "percona"] or any(
        x in service_name.lower() for x in ("mysql", "mariadb", "percona")
    ):
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:(9104|9105|32865|46487|37859)"'
        queries = {
            "connections": (
                f'(avg(dbone:mysql:connections{{{instance_filter}}}) or '
                f'(100 * mysql_global_status_threads_connected{{{instance_filter}}} / '
                f'(mysql_global_variables_max_connections{{{instance_filter}}} + 1e-9)))'
            ),
            "tps": (
                f'(sum(dbone:mysql:qps{{{instance_filter}}}) or '
                f'sum(rate(mysql_global_status_questions{{{instance_filter}}}[5m])))'
            ),
            "qps": (
                f'(sum(dbone:mysql:qps{{{instance_filter}}}) or '
                f'sum(rate(mysql_global_status_questions{{{instance_filter}}}[5m])))'
            ),
            "cache_hit_ratio": (
                f'(avg(dbone:mysql:innodb_buffer_hit_ratio{{{instance_filter}}}) * 100 or '
                f'((1 - (rate(mysql_global_status_innodb_buffer_pool_reads{{{instance_filter}}}[5m]) / '
                f'(rate(mysql_global_status_innodb_buffer_pool_read_requests{{{instance_filter}}}[5m]) + 1e-9))) * 100))'
            ),
            "replication_lag": (
                f'(max(dbone:mysql:replication_lag_seconds{{{instance_filter}}}) or '
                f'max(mysql_slave_status_seconds_behind_master{{{instance_filter}}}))'
            ),
            "threads_running": f'max(mysql_global_status_threads_running{{{instance_filter}}})',
            "mysql_up": f'max(mysql_up{{{instance_filter}}})',
        }
        query = queries.get(metric_type.lower())

    elif service_name.lower() in ["proxysql"] or "proxysql" in service_name.lower():
        escaped_ip = node_ip.replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:6070"'
        queries = {
            "proxysql_client_connections": (
                f'(max(dbone:proxysql:client_connections{{{instance_filter}}}) or '
                f'max(proxysql_client_connections_connected{{{instance_filter}}}))'
            ),
            "proxysql_backend_latency": (
                f'(max(dbone:proxysql:backend_latency_us{{{instance_filter}}}) or '
                f'max(proxysql_connection_pool_latency_us{{{instance_filter}}}))'
            ),
            "proxysql_questions": (
                f'(sum(dbone:proxysql:questions{{{instance_filter}}}) or '
                f'sum(rate(proxysql_questions_total{{{instance_filter}}}[5m])))'
            ),
            "proxysql_pool_used": (
                f'(sum(proxysql_connection_pool_conn_used{{{instance_filter}}}) or '
                f'sum(proxysql_client_connections_non_idle{{{instance_filter}}}))'
            ),
            "proxysql_pool_free": (
                f'(sum(proxysql_connection_pool_conn_free{{{instance_filter}}}) or '
                f'vector(0))'
            ),
            "proxysql_up": f'max(up{{{instance_filter},job="proxysql"}})',
        }
        query = queries.get(metric_type.lower())
    
    if not query:
        return {
            "metric_type": metric_type,
            "service_id": service_id,
            "data": None,
            "error": f"Unknown metric type '{metric_type}' for service '{service_name}'",
        }
    
    try:
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=hours or 1)
        
        # Validate query before sending to Prometheus
        if not query or not isinstance(query, str) or len(query.strip()) == 0:
            return {
                "metric_type": metric_type,
                "service_id": service_id,
                "data": None,
                "error": f"Invalid query generated for metric '{metric_type}'",
            }
        
        # Log query for debugging (can be removed in production)
        print(f"[DEBUG] Prometheus query for {service_name} ({metric_type}): {query}")
        
        result = await prom_client.query_range(
            query=query,
            start=start,
            end=end,
            step=step or "1m",
        )
        
        # Check if result is valid
        if result and isinstance(result, dict):
            # Check for Prometheus error response
            if result.get("status") == "error":
                error_msg = result.get("error", "Unknown Prometheus error")
                return {
                    "metric_type": metric_type,
                    "service_id": service_id,
                    "data": None,
                    "error": f"Prometheus error: {error_msg}",
                }
        
        return {
            "metric_type": metric_type,
            "service_id": service_id,
            "data": result,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        print(f"[ERROR] Failed to query Prometheus for {service_name} ({metric_type}): {e}")
        print(f"[ERROR] Query: {query}")
        print(f"[ERROR] Traceback: {error_trace}")
        return {
            "metric_type": metric_type,
            "service_id": service_id,
            "data": None,
            "error": f"Query failed: {str(e)}",
        }


def _check_node_health_realtime(node, cluster) -> bool:
    """Check if node is actually online by checking if ports are open (real-time health check)"""
    import socket
    
    if not node.ip:
        return False
    
    node_labels = node.labels if isinstance(node.labels, dict) else {}
    engine_lower = (cluster.engine or "").lower()
    
    # Determine which ports to check based on engine
    ports_to_check = []
    
    if engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge"):
        # PostgreSQL: check postgres port and node_exporter port
        postgres_port = int(
            node_labels.get("server_port") or 
            node_labels.get("port") or 
            5432
        )
        ports_to_check = [postgres_port, 9100]  # PostgreSQL port and node_exporter
    elif engine_lower in ("mysql", "mariadb", "percona"):
        # MySQL: check MySQL port and node_exporter port
        mysql_port = int(
            node_labels.get("server_port") or 
            node_labels.get("port") or 
            node_labels.get("mysql_port") or 
            3306
        )
        ports_to_check = [mysql_port, 9100]  # MySQL port and node_exporter
    elif engine_lower in ("redis", "valkey"):
        # Redis: check Redis port and node_exporter port
        redis_port = int(
            node_labels.get("server_port") or 
            node_labels.get("port") or 
            node_labels.get("redis_port") or 
            6379
        )
        ports_to_check = [redis_port, 9100]  # Redis port and node_exporter
    elif engine_lower == "clickhouse":
        # ClickHouse: HTTP 8123, native 9000, node_exporter
        ch_http = int(
            node_labels.get("server_port") or 
            node_labels.get("port") or 
            node_labels.get("clickhouse_http_port") or 
            8123
        )
        ch_tcp = int(node_labels.get("clickhouse_tcp_port") or 9000)
        ports_to_check = [ch_http, ch_tcp, 9100]
    else:
        # Default: check node_exporter port
        ports_to_check = [9100]
    
    # Check if at least one port is open
    # If any port is open, node is considered online
    for port in ports_to_check:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)  # 2s per port; checks run in parallel in get_cluster to avoid API timeout
            result = sock.connect_ex((node.ip, port))
            sock.close()
            if result == 0:
                # Port is open, node is online
                return True
        except Exception:
            continue
    
    # All ports are closed, node is offline
    return False


def _normalize_node_status_from_record(node) -> str:
    """Infer display status from persisted node fields only (no TCP probe from control-plane)."""
    node_state = node.state if hasattr(node, 'state') and node.state else None
    node_status = node.status if hasattr(node, 'status') and node.status else None
    node_role = (node.role or '').lower() if hasattr(node, 'role') else None

    state_lower = (node_state or '').lower().strip() if node_state else ''
    status_lower = (node_status or '').lower().strip() if node_status else ''

    operational_states = [
        'ready', 'operational', 'running', 'online', 'healthy',
        'streaming', 'replicating', 'syncing', 'standby', 'standby_leader',
        'leader', 'master', 'active', 'up', 'alive'
    ]

    if state_lower:
        if any(op_state in state_lower or state_lower == op_state for op_state in operational_states):
            return 'ready'
        if state_lower == 'starting' and node_role in ['replica', 'standby']:
            return 'ready'
        if state_lower in ['failed', 'error', 'stopped', 'down', 'offline']:
            return state_lower
        if state_lower in ['provisioning', 'initializing', 'bootstrapping']:
            return 'provisioning'
        if any(keyword in state_lower for keyword in ['run', 'stream', 'replicat', 'sync', 'health', 'standby', 'leader']):
            return 'ready'

    if status_lower:
        if any(op_state in status_lower or status_lower == op_state for op_state in operational_states):
            return 'ready'
        if status_lower == 'starting' and node_role in ['replica', 'standby']:
            return 'ready'
        if status_lower in ['failed', 'error', 'stopped', 'down', 'offline']:
            return status_lower
        if status_lower in ['provisioning', 'initializing', 'bootstrapping']:
            return 'provisioning'
        if any(keyword in status_lower for keyword in ['run', 'stream', 'replicat', 'sync', 'health', 'standby', 'leader']):
            return 'ready'
        return status_lower

    if node_role in ['primary', 'replica', 'leader', 'standby', 'master']:
        return 'unknown'

    return 'unknown'


def _cluster_engine_unreachable_ok_with_record(cluster) -> bool:
    """When the control-plane cannot open DB ports, still trust DB/Patroni-persisted state for these engines."""
    engine_lower = (cluster.engine or "").lower()
    return (
        engine_lower.startswith("postgres")
        or engine_lower in ("timescaledb", "pgedge")
        or "mysql" in engine_lower
        or "mariadb" in engine_lower
        or "percona" in engine_lower
        or "mongo" in engine_lower
        or "redis" in engine_lower
        or "valkey" in engine_lower
        or engine_lower == "clickhouse"
    )


def _normalize_node_status(node, cluster=None) -> str:
    """Normalize node status using DB/Patroni record, with optional TCP check from control-plane.

    If the TCP check fails (e.g. API runs outside the DB VPC), do not force ``offline`` for
    data-store engines—use persisted state so the UI is not all-red while the cluster is healthy.
    """
    record = _normalize_node_status_from_record(node)

    if cluster:
        try:
            is_online = _check_node_health_realtime(node, cluster)
        except Exception:
            is_online = False
        if not is_online:
            if _cluster_engine_unreachable_ok_with_record(cluster):
                return record
            return "offline"

    return record


@router.get("/{cluster_id}")
def get_cluster(cluster_id: str, request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    from ..services import tenancy as tenancy_svc
    tenancy_svc.require_cluster_org_access(request, db, cluster)
    nodes_list = list(cluster.nodes) if hasattr(cluster, 'nodes') and cluster.nodes else []
    # Run realtime node status checks in parallel to avoid timeout (was sequential: N nodes × 2 ports × 3s)
    node_status_map = {}
    if nodes_list:
        with ThreadPoolExecutor(max_workers=min(len(nodes_list), 10)) as executor:
            future_to_node = {executor.submit(_normalize_node_status, n, cluster): n for n in nodes_list}
            for future in as_completed(future_to_node):
                n = future_to_node[future]
                try:
                    node_status_map[id(n)] = future.result()
                except Exception as e:
                    logger.debug("Node status check failed for %s: %s", getattr(n, 'ip', n), e)
                    node_status_map[id(n)] = "unknown"
    return {
        "id": str(cluster.id),
        "name": cluster.name,
        "engine": cluster.engine,
        "version": cluster.version,
        "topology": cluster.topology,
        "environment": cluster.environment,
        "region": cluster.region,
        "status": cluster.status,
        "created_at": cluster.created_at.isoformat() if cluster.created_at else None,
        "updated_at": cluster.updated_at.isoformat() if cluster.updated_at else None,
        "endpoints": cluster.endpoints if isinstance(cluster.endpoints, dict) else {},
        "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
        "nodes": [
            {
                "id": str(n.id),
                "ip": n.ip,
                "hostname": n.hostname,
                "role": n.role,
                "status": node_status_map.get(id(n), _normalize_node_status(n, None)),
                "state": n.state if hasattr(n, 'state') and n.state else node_status_map.get(id(n), _normalize_node_status(n, None)),
                "port": n.labels.get("port") if isinstance(n.labels, dict) and "port" in n.labels else None,
            }
            for n in nodes_list
        ],
        "profile": {
            "id": str(cluster.profile_id),
            "name": "Default",
            "provider_type": "gcp",
        } if cluster.profile_id else None,
    }


def _get_mongodb_primary_host_port(cluster: Cluster) -> tuple:
    """Return (host, port) for MongoDB primary / mongos (shard) endpoint."""
    port = 27017
    endpoints = cluster.endpoints if isinstance(getattr(cluster, "endpoints", None), dict) else {}
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    topo = (getattr(cluster, "topology", None) or labels.get("ha_mode") or "").lower()
    is_shard = topo in ("mongodb-shard", "shard", "sharded") or labels.get("ansible_role") == "mongodb_shard"

    # Prefer mongos / read_write endpoint for sharded clusters
    if is_shard and endpoints:
        mongos = endpoints.get("mongos")
        if isinstance(mongos, list) and mongos:
            first = str(mongos[0])
            if ":" in first:
                h, p = first.rsplit(":", 1)
                return h.strip(), int(p) if p.isdigit() else port
            return first.strip(), int(labels.get("mongodb_mongos_port") or port)
        rw = endpoints.get("read_write") or endpoints.get("connection_string")
        if rw:
            rw_s = str(rw).replace("mongodb://", "").split("/")[0].split(",")[0]
            if ":" in rw_s:
                h, p = rw_s.rsplit(":", 1)
                return h.strip(), int(p) if p.isdigit() else port
            return rw_s.strip(), port

    nodes = list(cluster.nodes) if hasattr(cluster, "nodes") and cluster.nodes else []
    if not nodes:
        rw = endpoints.get("read_write") if endpoints else None
        if rw and ":" in str(rw):
            parts = str(rw).rsplit(":", 1)
            return parts[0].strip(), int(parts[1].strip()) if parts[1].strip().isdigit() else port
        raise ValueError("No nodes or read_write endpoint for cluster")
    primary_roles = ("primary", "leader", "master", "mongos")
    for node in nodes:
        if str(getattr(node, "role", "")).lower() in primary_roles:
            h = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if h:
                nlabels = getattr(node, "labels", {}) if isinstance(getattr(node, "labels", None), dict) else {}
                p = (
                    nlabels.get("mongodb_mongos_port")
                    or nlabels.get("mongodb_port")
                    or nlabels.get("port")
                    or nlabels.get("server_port")
                    or labels.get("mongodb_mongos_port")
                )
                try:
                    port = int(p) if p else 27017
                except (TypeError, ValueError):
                    port = 27017
                return h, port
    node = nodes[0]
    h = getattr(node, "ip", None) or getattr(node, "hostname", None)
    if not h:
        raise ValueError("No primary or node host for cluster")
    nlabels = getattr(node, "labels", {}) if isinstance(getattr(node, "labels", None), dict) else {}
    p = nlabels.get("mongodb_port") or nlabels.get("port") or nlabels.get("server_port")
    try:
        port = int(p) if p else 27017
    except (TypeError, ValueError):
        port = 27017
    return h, port


class MongoOperationRequest(BaseModel):
    operation: Literal[
        "insertOne",
        "insertMany",
        "find",
        "findOne",
        "updateOne",
        "updateMany",
        "deleteOne",
        "deleteMany",
        "aggregate",
        "createIndex",
        "listIndexes",
        "listDatabases",
        "createCollection",
        "createUser",
    ] = Field(..., description="MongoDB operation to execute")
    database: str = Field("admin", description="Database name")
    collection: Optional[str] = Field(None, description="Collection name")
    filter: Optional[Dict[str, Any]] = Field(None, description="Query filter")
    document: Optional[Dict[str, Any]] = Field(None, description="Single document payload")
    documents: Optional[List[Dict[str, Any]]] = Field(None, description="Multiple documents payload")
    update: Optional[Dict[str, Any]] = Field(None, description="Update document")
    projection: Optional[Dict[str, Any]] = Field(None, description="Projection fields")
    sort: Optional[Dict[str, Any]] = Field(None, description="Sort specification")
    skip: int = Field(0, ge=0, le=10000, description="Rows to skip")
    limit: int = Field(100, ge=1, le=1000, description="Rows to return")
    pipeline: Optional[List[Dict[str, Any]]] = Field(None, description="Aggregation pipeline")
    index_keys: Optional[Dict[str, Any]] = Field(None, description="Index key specification")
    index_options: Optional[Dict[str, Any]] = Field(None, description="Index options")


def _resolve_mongodb_auth_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """Resolve MongoDB auth context from cluster labels, provision payload, and Vault."""
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    username = (
        labels.get("mongodb_user")
        or labels.get("mongo_user")
        or labels.get("db_user")
        or "admin"
    )
    password = (
        labels.get("mongodb_password")
        or labels.get("mongo_password")
        or labels.get("db_password")
    )
    auth_db = (
        labels.get("mongodb_auth_db")
        or labels.get("mongo_auth_db")
        or "admin"
    )
    credential_source = "cluster_labels"

    if not password:
        latest_provision = (
            db.query(Job)
            .filter(
                Job.cluster_id == cluster.id,
                Job.type.in_(["provision_mongodb_replicaset", "provision_cluster"]),
            )
            .order_by(Job.started_at.desc().nullslast())
            .first()
        )
        payload = latest_provision.payload if latest_provision and isinstance(latest_provision.payload, dict) else {}
        node_cfg = payload.get("node_config") if isinstance(payload.get("node_config"), dict) else {}
        if isinstance(node_cfg, dict):
            username = node_cfg.get("db_user") or username
            auth_db = node_cfg.get("auth_db") or auth_db
            password = node_cfg.get("db_password") or password
            if password:
                credential_source = "latest_provision_payload"

    if not password:
        try:
            vault = get_vault_client()
            vault_path = f"clusters/{cluster.id}/mongodb/passwords"
            vault_secrets = vault.get_secret(vault_path) or {}
            if isinstance(vault_secrets, dict):
                username = vault_secrets.get("username") or vault_secrets.get("db_user") or username
                auth_db = vault_secrets.get("auth_db") or vault_secrets.get("authentication_database") or auth_db
                password = (
                    vault_secrets.get("password")
                    or vault_secrets.get("db_password")
                    or vault_secrets.get("mongodb_password")
                    or password
                )
                if password:
                    credential_source = "vault"
        except Exception:
            pass

    return {
        "username": username,
        "password": password,
        "auth_db": auth_db,
        "has_password": bool(password),
        "credential_source": credential_source,
    }


@router.get("/{cluster_id}/mongodb/operation/context")
def get_mongodb_operation_context(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Return execution context so users can validate scope before running operations."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    engine_lower = (cluster.engine or "").lower()
    if "mongodb" not in engine_lower:
        raise HTTPException(status_code=400, detail="This endpoint is only available for MongoDB clusters")

    try:
        host, port = _get_mongodb_primary_host_port(cluster)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    ssh_user = ssh_config.get("user") or ssh_config.get("username")
    auth_ctx = _resolve_mongodb_auth_context(cluster, db)

    return {
        "cluster_id": cluster_id,
        "cluster_name": cluster.name,
        "engine": cluster.engine,
        "target_host": host,
        "target_port": port,
        "ssh_user": ssh_user,
        "mongodb_user": auth_ctx.get("username"),
        "auth_db": auth_ctx.get("auth_db"),
        "auth_enabled": bool(auth_ctx.get("has_password")),
        "credential_source": auth_ctx.get("credential_source"),
    }


@router.post("/{cluster_id}/mongodb/operation/test-auth")
def test_mongodb_operation_auth(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Validate MongoDB operation auth profile by running a ping command on primary."""
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="SSH access is not available. Install paramiko.")

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    if "mongodb" not in (cluster.engine or "").lower():
        raise HTTPException(status_code=400, detail="This endpoint is only available for MongoDB clusters")

    try:
        host, port = _get_mongodb_primary_host_port(cluster)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    ssh_user = ssh_config.get("user") or ssh_config.get("username")
    if not ssh_user:
        raise HTTPException(status_code=400, detail="SSH user not configured for cluster")
    if not (ssh_config.get("key_path") or ssh_config.get("password")):
        raise HTTPException(status_code=400, detail="SSH key_path or password required")

    auth_ctx = _resolve_mongodb_auth_context(cluster, db)
    mongo_user = auth_ctx.get("username") or "admin"
    mongo_auth_db = auth_ctx.get("auth_db") or "admin"
    mongo_password = auth_ctx.get("password")

    ping_script = "print(JSON.stringify(db.adminCommand({ ping: 1 })));"
    if mongo_password:
        pwd_q = shlex.quote(str(mongo_password))
        user_q = shlex.quote(str(mongo_user))
        auth_db_q = shlex.quote(str(mongo_auth_db))
        cmd = (
            f"MONGO_PWD={pwd_q} "
            f"mongosh --host 127.0.0.1 --port {port} --username {user_q} --password \"$MONGO_PWD\" "
            f"--authenticationDatabase {auth_db_q} --quiet --eval {shlex.quote(ping_script)} 2>/dev/null "
            f"|| MONGO_PWD={pwd_q} mongo --host 127.0.0.1 --port {port} --username {user_q} --password \"$MONGO_PWD\" "
            f"--authenticationDatabase {auth_db_q} --quiet --eval {shlex.quote(ping_script)} 2>/dev/null"
        )
    else:
        cmd = (
            f"mongosh --host 127.0.0.1 --port {port} --quiet --eval {shlex.quote(ping_script)} 2>/dev/null "
            f"|| mongo --host 127.0.0.1 --port {port} --quiet --eval {shlex.quote(ping_script)} 2>/dev/null"
        )

    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs = {
            "hostname": host,
            "username": ssh_user,
            "timeout": 15,
            "port": int(ssh_config.get("port", 22)),
        }
        key_path = ssh_config.get("key_path")
        if key_path:
            expanded = os.path.expanduser(key_path)
            if not os.path.exists(expanded):
                raise HTTPException(status_code=400, detail=f"SSH key not found: {key_path}")
            connect_kwargs["key_filename"] = expanded
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        ssh.connect(**connect_kwargs)
        _, stdout, stderr = ssh.exec_command(cmd, timeout=30)
        out = stdout.read().decode("utf-8", errors="replace").strip()
        err = stderr.read().decode("utf-8", errors="replace").strip()
        exit_status = stdout.channel.recv_exit_status()
        ssh.close()
        if exit_status != 0:
            raise HTTPException(status_code=400, detail=err or out or "MongoDB auth profile test failed")
        return {
            "ok": True,
            "message": "MongoDB auth profile is valid",
            "execution_context": {
                "target_host": host,
                "target_port": port,
                "ssh_user": ssh_user,
                "mongo_user": mongo_user,
                "auth_db": mongo_auth_db,
                "auth_enabled": bool(mongo_password),
                "credential_source": auth_ctx.get("credential_source"),
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"MongoDB auth profile test failed: {str(e)}")


@router.get("/{cluster_id}/mongodb/operation/history")
def get_mongodb_operation_history(
    cluster_id: str,
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Fetch server-side MongoDB operation audit entries for a cluster."""
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.action == "mongodb_operation")
        .order_by(desc(AuditLog.timestamp))
        .limit(limit * 5)
        .all()
    )
    items: List[Dict[str, Any]] = []
    for row in rows:
        details = row.details if isinstance(row.details, dict) else {}
        if str(details.get("cluster_id")) != str(cluster_id):
            continue
        items.append(
            {
                "id": row.id,
                "timestamp": row.timestamp.isoformat() if row.timestamp else None,
                "status": row.status,
                "user_id": row.user_id,
                "user_email": row.user_email,
                "username": row.username,
                "details": details,
                "error_message": row.error_message,
            }
        )
        if len(items) >= limit:
            break
    return {"cluster_id": cluster_id, "items": items}


@router.post("/{cluster_id}/mongodb/operation")
def execute_mongodb_operation(
    cluster_id: str,
    body: MongoOperationRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Execute common MongoDB CRUD/query/index operations via mongosh on primary node."""
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="SSH access is not available. Install paramiko.")

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    engine_lower = (cluster.engine or "").lower()
    if "mongodb" not in engine_lower:
        raise HTTPException(status_code=400, detail="This operation is only available for MongoDB clusters")

    op = body.operation
    db_name = (body.database or "admin").strip()
    collection = (body.collection or "").strip()
    collection_required = {
        "insertOne",
        "insertMany",
        "find",
        "findOne",
        "updateOne",
        "updateMany",
        "deleteOne",
        "deleteMany",
        "aggregate",
        "createIndex",
        "listIndexes",
        "createCollection",
    }
    if op in collection_required and not collection:
        raise HTTPException(status_code=400, detail="collection is required for this operation")
    if op == "insertOne" and not body.document:
        raise HTTPException(status_code=400, detail="document is required for insertOne")
    if op == "insertMany" and not body.documents:
        raise HTTPException(status_code=400, detail="documents is required for insertMany")
    if op in {"updateOne", "updateMany"} and not body.update:
        raise HTTPException(status_code=400, detail="update is required for update operations")
    if op == "aggregate" and not body.pipeline:
        raise HTTPException(status_code=400, detail="pipeline is required for aggregate")
    if op == "createIndex" and not body.index_keys:
        raise HTTPException(status_code=400, detail="index_keys is required for createIndex")
    if op == "createUser" and not body.document:
        raise HTTPException(status_code=400, detail="document is required for createUser")

    try:
        host, port = _get_mongodb_primary_host_port(cluster)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    ssh_user = ssh_config.get("user") or ssh_config.get("username")
    if not ssh_user:
        raise HTTPException(status_code=400, detail="SSH user not configured for cluster")
    if not (ssh_config.get("key_path") or ssh_config.get("password")):
        raise HTTPException(status_code=400, detail="SSH key_path or password required")
    auth_ctx = _resolve_mongodb_auth_context(cluster, db)
    mongo_user = auth_ctx.get("username") or "admin"
    mongo_auth_db = auth_ctx.get("auth_db") or "admin"
    mongo_password = auth_ctx.get("password")

    filter_json = json.dumps(body.filter or {})
    projection_json = json.dumps(body.projection or {})
    sort_json = json.dumps(body.sort or {})
    document_json = json.dumps(body.document or {})
    documents_json = json.dumps(body.documents or [])
    update_json = json.dumps(body.update or {})
    pipeline_json = json.dumps(body.pipeline or [])
    index_keys_json = json.dumps(body.index_keys or {})
    index_options_json = json.dumps(body.index_options or {})

    if op == "insertOne":
        op_expr = f"coll.insertOne({document_json})"
    elif op == "insertMany":
        op_expr = f"coll.insertMany({documents_json})"
    elif op == "find":
        op_expr = f"coll.find({filter_json}, {projection_json}).sort({sort_json}).skip({int(body.skip)}).limit({int(body.limit)}).toArray()"
    elif op == "findOne":
        op_expr = f"coll.findOne({filter_json}, {{ projection: {projection_json} }})"
    elif op == "updateOne":
        op_expr = f"coll.updateOne({filter_json}, {update_json})"
    elif op == "updateMany":
        op_expr = f"coll.updateMany({filter_json}, {update_json})"
    elif op == "deleteOne":
        op_expr = f"coll.deleteOne({filter_json})"
    elif op == "deleteMany":
        op_expr = f"coll.deleteMany({filter_json})"
    elif op == "aggregate":
        op_expr = f"coll.aggregate({pipeline_json}).toArray()"
    elif op == "createIndex":
        op_expr = f"coll.createIndex({index_keys_json}, {index_options_json})"
    elif op == "listIndexes":
        op_expr = "coll.getIndexes()"
    elif op == "listDatabases":
        op_expr = "db.adminCommand({ listDatabases: 1, nameOnly: true })"
    elif op == "createCollection":
        # Idempotent create: if collection already exists, return success payload.
        op_expr = (
            "(function(){"
            f"  try {{ return dbh.createCollection({json.dumps(collection)}); }}"
            "  catch (e) {"
            '    if (e && (e.code === 48 || e.codeName === "NamespaceExists")) {'
            '      return { ok: 1, note: "collection_already_exists", code: e.code, codeName: e.codeName };'
            "    }"
            "    throw e;"
            "  }"
            "})()"
        )
    elif op == "createUser":
        op_expr = f"dbh.createUser({document_json})"
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported operation: {op}")

    collection_optional_ops = {"listDatabases", "createUser"}
    if op in collection_optional_ops:
        js_script = (
            f"const dbh = db.getSiblingDB({json.dumps(db_name)});"
            f"const result = {op_expr};"
            "print(JSON.stringify(result));"
        )
    else:
        js_script = (
            f"const dbh = db.getSiblingDB({json.dumps(db_name)});"
            f"const coll = dbh.getCollection({json.dumps(collection)});"
            f"const result = {op_expr};"
            "print(JSON.stringify(result));"
        )
    if mongo_password:
        pwd_q = shlex.quote(str(mongo_password))
        user_q = shlex.quote(str(mongo_user))
        auth_db_q = shlex.quote(str(mongo_auth_db))
        cmd = (
            f"MONGO_PWD={pwd_q} "
            f"mongosh --host 127.0.0.1 --port {port} --username {user_q} --password \"$MONGO_PWD\" "
            f"--authenticationDatabase {auth_db_q} --quiet --eval {shlex.quote(js_script)} 2>/dev/null "
            f"|| MONGO_PWD={pwd_q} mongo --host 127.0.0.1 --port {port} --username {user_q} --password \"$MONGO_PWD\" "
            f"--authenticationDatabase {auth_db_q} --quiet --eval {shlex.quote(js_script)} 2>/dev/null"
        )
    else:
        cmd = (
            f"mongosh --host 127.0.0.1 --port {port} --quiet --eval {shlex.quote(js_script)} 2>/dev/null "
            f"|| mongo --host 127.0.0.1 --port {port} --quiet --eval {shlex.quote(js_script)} 2>/dev/null"
        )
    try:
        from ..services.ssh_jumphost import connect_ssh

        key_path = (ssh_config.get("key_path") or "").strip()
        if key_path:
            key_path = os.path.expanduser(key_path)
            if not os.path.exists(key_path):
                raise HTTPException(status_code=400, detail=f"SSH key not found: {key_path}")

        ssh = connect_ssh(
            hostname=host,
            port=int(ssh_config.get("port") or 22),
            username=ssh_user,
            key_path=key_path or None,
            password=ssh_config.get("password"),
            timeout=25,
            ssh_config=ssh_config,
        )
        _, stdout, stderr = ssh.exec_command(cmd, timeout=60)
        out = stdout.read().decode("utf-8", errors="replace").strip()
        err = stderr.read().decode("utf-8", errors="replace").strip()
        exit_status = stdout.channel.recv_exit_status()
        ssh.close()
        if exit_status != 0:
            raise HTTPException(status_code=500, detail=err or out or "MongoDB operation failed")
        parsed: Any = out
        if out:
            try:
                parsed = json.loads(out)
            except Exception:
                parsed = out
        response_payload = {
            "cluster_id": cluster_id,
            "engine": cluster.engine,
            "operation": op,
            "database": db_name,
            "collection": collection,
            "execution_context": {
                "target_host": host,
                "target_port": port,
                "ssh_user": ssh_user,
                "mongo_user": mongo_user,
                "auth_db": mongo_auth_db,
                "auth_enabled": bool(mongo_password),
                "credential_source": auth_ctx.get("credential_source"),
                "mongo_auth_mode": "explicit_user_password" if mongo_password else "localhost_shell_no_explicit_credentials",
            },
            "result": parsed,
        }
        AuditLogger.log_user_action(
            action="mongodb_operation",
            request=request,
            status="success",
            details={
                "cluster_id": cluster_id,
                "operation": op,
                "database": db_name,
                "collection": collection,
                "target_host": host,
                "target_port": port,
                "ssh_user": ssh_user,
                "mongo_user": mongo_user,
                "auth_db": mongo_auth_db,
            },
            db=db,
        )
        return response_payload
    except HTTPException:
        AuditLogger.log_user_action(
            action="mongodb_operation",
            request=request,
            status="failure",
            details={
                "cluster_id": cluster_id,
                "operation": op,
                "database": db_name,
                "collection": collection,
            },
            error_message="MongoDB operation failed",
            db=db,
        )
        raise
    except SSHException as e:
        logger.error(f"MongoDB operation SSH failed for cluster {cluster_id}: {e}", exc_info=True)
        AuditLogger.log_user_action(
            action="mongodb_operation",
            request=request,
            status="error",
            details={
                "cluster_id": cluster_id,
                "operation": op,
                "database": db_name,
                "collection": collection,
                "target_host": host,
                "target_port": port,
            },
            error_message=f"SSH connection failed: {str(e)}",
            db=db,
        )
        raise HTTPException(
            status_code=502,
            detail=(
                f"SSH connection to MongoDB node failed ({host}:{int(ssh_config.get('port') or 22)}). "
                f"Verify SSH reachability and credentials. Detail: {str(e)}"
            ),
        )
    except Exception as e:
        logger.error(f"MongoDB operation failed for cluster {cluster_id}: {e}", exc_info=True)
        AuditLogger.log_user_action(
            action="mongodb_operation",
            request=request,
            status="error",
            details={
                "cluster_id": cluster_id,
                "operation": op,
                "database": db_name,
                "collection": collection,
            },
            error_message=str(e),
            db=db,
        )
        raise HTTPException(status_code=500, detail=f"MongoDB operation failed: {str(e)}")


@router.get("/{cluster_id}/mongodb/rs-status")
def get_mongodb_rs_status(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Get MongoDB replica set status (rs.status()) by SSH to primary and running mongosh.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    if "mongodb" not in engine_lower:
        raise HTTPException(status_code=400, detail="Cluster is not MongoDB")
    try:
        host, port = _get_mongodb_primary_host_port(cluster)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config:
        raise HTTPException(status_code=400, detail="SSH not configured for cluster")
    key_path = (ssh_config.get("key_path") or "").strip()
    if key_path:
        key_path = os.path.expanduser(key_path)
        if not os.path.exists(key_path):
            raise HTTPException(status_code=400, detail=f"SSH key not found: {key_path}")
    from ..services.ssh_jumphost import connect_ssh
    try:
        ssh = connect_ssh(
            hostname=host,
            port=int(ssh_config.get("port") or 22),
            username=ssh_config.get("user") or "ubuntu",
            key_path=key_path or None,
            password=ssh_config.get("password"),
            timeout=25,
            ssh_config=ssh_config,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"SSH to primary failed: {str(e)}")
    try:
        cmd = f"mongosh --port {port} --quiet --eval 'JSON.stringify(rs.status())' 2>/dev/null || mongo --port {port} --quiet --eval 'JSON.stringify(rs.status())' 2>/dev/null"
        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=30)
        out = (stdout.read() or b"").decode("utf-8").strip()
        err = (stderr.read() or b"").decode("utf-8").strip()
        ssh.close()
    except Exception as e:
        ssh.close()
        raise HTTPException(status_code=502, detail=f"Command failed: {str(e)}")
    if not out:
        raise HTTPException(status_code=502, detail=f"Empty rs.status() output. stderr: {err or 'none'}")
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise HTTPException(status_code=502, detail=f"Invalid JSON from rs.status(). output: {out[:500]}")
    members = data.get("members") or []
    summary = []
    for m in members:
        summary.append({
            "name": m.get("name"),
            "stateStr": m.get("stateStr"),
            "health": m.get("health"),
            "optimeDate": m.get("optimeDate"),
            "uptime": m.get("uptime"),
        })
    return {
        "cluster_id": str(cluster_id),
        "set": data.get("set"),
        "myState": data.get("myState"),
        "members": summary,
        "raw": data,
    }


@router.get("/{cluster_id}/elasticsearch/health")
def get_elasticsearch_health(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Fetch Elasticsearch _cluster/health (+ nodes) over SSH curl on a cluster node."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    if engine_lower not in ("elasticsearch", "opensearch") and "elasticsearch" not in engine_lower:
        raise HTTPException(status_code=400, detail="Cluster is not Elasticsearch")

    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
    port = 9200
    try:
        port = int(
            (cluster.nodes[0].labels or {}).get("server_port")
            if cluster.nodes and isinstance(getattr(cluster.nodes[0], "labels", None), dict)
            else labels.get("elasticsearch_http_port") or endpoints.get("http_port") or 9200
        )
    except (TypeError, ValueError, IndexError):
        port = 9200

    host = None
    if cluster.nodes:
        host = getattr(cluster.nodes[0], "ip", None) or getattr(cluster.nodes[0], "hostname", None)
    if not host and endpoints.get("read_write"):
        rw = str(endpoints["read_write"]).split(",")[0]
        host = rw.rsplit(":", 1)[0].strip() if ":" in rw else rw.strip()
    if not host:
        raise HTTPException(status_code=400, detail="No Elasticsearch node host found")

    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config:
        raise HTTPException(status_code=400, detail="SSH not configured for cluster")
    key_path = (ssh_config.get("key_path") or "").strip()
    if key_path:
        key_path = os.path.expanduser(key_path)
        if not os.path.exists(key_path):
            raise HTTPException(status_code=400, detail=f"SSH key not found: {key_path}")

    from ..services.ssh_jumphost import connect_ssh
    try:
        ssh = connect_ssh(
            hostname=host,
            port=int(ssh_config.get("port") or 22),
            username=ssh_config.get("user") or "ubuntu",
            key_path=key_path or None,
            password=ssh_config.get("password"),
            timeout=25,
            ssh_config=ssh_config,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"SSH failed: {str(e)}")

    def _curl_json(path: str) -> Dict[str, Any]:
        cmd = f"curl -sS --max-time 10 http://127.0.0.1:{port}{path}"
        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=20)
        out = (stdout.read() or b"").decode("utf-8").strip()
        err = (stderr.read() or b"").decode("utf-8").strip()
        if not out:
            raise HTTPException(status_code=502, detail=f"Empty response from {path}. stderr: {err or 'none'}")
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            raise HTTPException(status_code=502, detail=f"Invalid JSON from {path}: {out[:400]}")

    try:
        health = _curl_json("/_cluster/health?pretty=false")
        nodes = _curl_json(
            "/_cat/nodes?format=json&h=name,ip,node.role,heap.percent,ram.percent,cpu,load_1m,master,disk.used_percent"
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Elasticsearch health failed: {str(e)}")
    finally:
        try:
            ssh.close()
        except Exception:
            pass

    return {
        "cluster_id": str(cluster_id),
        "status": health.get("status"),
        "cluster_name": health.get("cluster_name"),
        "number_of_nodes": health.get("number_of_nodes"),
        "number_of_data_nodes": health.get("number_of_data_nodes"),
        "active_primary_shards": health.get("active_primary_shards"),
        "active_shards": health.get("active_shards"),
        "relocating_shards": health.get("relocating_shards"),
        "initializing_shards": health.get("initializing_shards"),
        "unassigned_shards": health.get("unassigned_shards"),
        "nodes": nodes if isinstance(nodes, list) else [],
        "raw_health": health,
    }


@router.get("/{cluster_id}/mongodb/shard-status")
def get_mongodb_shard_status(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Run sh.status() via mongos for sharded MongoDB clusters."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    if "mongodb" not in engine_lower:
        raise HTTPException(status_code=400, detail="Cluster is not MongoDB")
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    topo = (getattr(cluster, "topology", None) or labels.get("ha_mode") or "").lower()
    if topo not in ("mongodb-shard", "shard", "sharded") and labels.get("ansible_role") != "mongodb_shard":
        raise HTTPException(status_code=400, detail="Cluster is not a MongoDB shard topology")
    try:
        host, port = _get_mongodb_primary_host_port(cluster)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config:
        raise HTTPException(status_code=400, detail="SSH not configured for cluster")
    key_path = (ssh_config.get("key_path") or "").strip()
    if key_path:
        key_path = os.path.expanduser(key_path)
        if not os.path.exists(key_path):
            raise HTTPException(status_code=400, detail=f"SSH key not found: {key_path}")
    from ..services.ssh_jumphost import connect_ssh
    try:
        ssh = connect_ssh(
            hostname=host,
            port=int(ssh_config.get("port") or 22),
            username=ssh_config.get("user") or "ubuntu",
            key_path=key_path or None,
            password=ssh_config.get("password"),
            timeout=25,
            ssh_config=ssh_config,
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"SSH failed: {str(e)}")
    try:
        cmd = (
            f"mongosh --port {port} --quiet --eval "
            "'JSON.stringify(db.adminCommand({ listShards: 1 }))' 2>/dev/null"
        )
        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=30)
        out = (stdout.read() or b"").decode("utf-8").strip()
        err = (stderr.read() or b"").decode("utf-8").strip()
        ssh.close()
    except Exception as e:
        try:
            ssh.close()
        except Exception:
            pass
        raise HTTPException(status_code=502, detail=f"Command failed: {str(e)}")
    if not out:
        raise HTTPException(status_code=502, detail=f"Empty listShards output. stderr: {err or 'none'}")
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise HTTPException(status_code=502, detail=f"Invalid JSON from listShards: {out[:500]}")
    shards = data.get("shards") or []
    return {
        "cluster_id": str(cluster_id),
        "ok": data.get("ok"),
        "shards": [
            {"_id": s.get("_id"), "host": s.get("host"), "state": s.get("state")}
            for s in shards if isinstance(s, dict)
        ],
        "raw": data,
    }


@router.post("")
def create_cluster(req: ClusterCreate, request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    engine_key = req.engine.lower()
    supported_versions = SUPPORTED_ENGINE_VERSIONS.get(engine_key)
    if supported_versions and req.version not in supported_versions:
        raise HTTPException(
            status_code=400,
            detail=f"Version '{req.version}' is not supported for engine '{req.engine}'. "
                    f"Supported versions: {', '.join(supported_versions)}"
        )

    # Cloud VM provisioning (GCP/AWS/Azure) is not implemented yet — fail fast
    # instead of creating a stuck "provisioning" cluster / NotImplementedError job.
    env_raw = (req.environment or "onprem").strip().lower()
    cloud_aliases = {
        "gcp", "aws", "azure", "cloud", "gce", "ec2",
        "google", "amazon", "microsoft",
    }
    if env_raw in cloud_aliases or env_raw.startswith("cloud"):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Cloud environment '{req.environment}' is not supported yet. "
                "Use environment 'onprem' with SSH-accessible nodes. "
                "Cloud Terraform provisioning will be enabled in a later release."
            ),
        )
    # Normalize synonyms to onprem for the provisioner
    if env_raw in ("on-prem", "on_prem", "on-premise", "on_premise", "baremetal", "self-managed"):
        req.environment = "onprem"

    # Validate node_config if provided (MongoDB/ClickHouse may run without auth initially)
    if req.node_config and engine_key not in ("mongodb", "percona-mongodb", "clickhouse"):
        if not req.node_config.db_password or not req.node_config.db_password.strip():
            raise HTTPException(
                status_code=400,
                detail="Database password (db_password) is required and cannot be empty"
            )

    # Multi-tenant: bind new clusters to the active organization's default project
    from ..services import tenancy as tenancy_svc
    from ..services.tenant_technologies import (
        is_technology_allowed,
        parse_allowed_technologies,
        resolve_technology_key,
    )
    project_id = req.project_id
    active_org = None
    if tenancy_svc.is_multi_tenant_enabled(db):
        org_id = tenancy_svc.resolve_active_organization_id(request, db)
        if org_id:
            project = tenancy_svc.default_project_for_org(db, org_id)
            project_id = project.id
            active_org = db.query(Organization).filter(Organization.id == org_id).first()
        elif project_id:
            project = db.query(Project).filter(Project.id == project_id).first()
            if not project:
                raise HTTPException(status_code=400, detail="Project not found")
            active_org = db.query(Organization).filter(Organization.id == project.organization_id).first()
        else:
            org, project = tenancy_svc.get_or_create_primary_org(db)
            project_id = project.id
            active_org = org
    elif not project_id:
        org, project = tenancy_svc.get_or_create_primary_org(db)
        project_id = project.id
        active_org = org
    elif project_id:
        project = db.query(Project).filter(Project.id == project_id).first()
        if project:
            active_org = db.query(Organization).filter(Organization.id == project.organization_id).first()

    if active_org is not None:
        allowed = parse_allowed_technologies(getattr(active_org, "allowed_technologies", None))
        tech = resolve_technology_key(req.engine, req.topology or "", req.labels or {})
        if not is_technology_allowed(allowed, tech):
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Technology '{tech}' is not enabled for this tenant. "
                    "Ask a Tenant Admin to allow it under the tenant profile."
                ),
            )

    cluster = Cluster(
        id=str(uuid.uuid4()),
        name=req.name,
        engine=req.engine,
        version=req.version,
        topology=req.topology,
        environment=req.environment,
        region=req.region,
        project_id=project_id,
        profile_id=req.profile_id,
        status="provisioning",
        endpoints={},
        labels=req.labels or {},
    )
    db.add(cluster)
    db.commit()
    db.refresh(cluster)
    payload = {
        "topology": req.topology,  # Add topology to payload for provisioning task
        "vendor": req.engine,  # Add vendor to payload
        "nodes": req.nodes,
        "ssh_config": req.ssh_config.dict(),
        "options": req.options or {},
        "extensions": req.extensions or [],
    }
    if req.node_config:
        payload["node_config"] = req.node_config.dict()
    if req.postgres_exporter_port is not None:
        payload["postgres_exporter_port"] = req.postgres_exporter_port
    if req.install_haproxy is not None:
        payload["install_haproxy"] = req.install_haproxy
    if req.install_pgbouncer is not None:
        payload["install_pgbouncer"] = req.install_pgbouncer
    if req.haproxy_node_ip:
        payload["haproxy_node_ip"] = req.haproxy_node_ip
    if req.pgbouncer_node_ip:
        payload["pgbouncer_node_ip"] = req.pgbouncer_node_ip
    
    # Add pgedge-specific fields to payload if provided
    if req.pgedge_home:
        payload["pgedge_home"] = req.pgedge_home
    if req.pgedge_version:
        payload["pgedge_version"] = req.pgedge_version
    if req.replication_user:
        payload["replication_user"] = req.replication_user
    
    # Determine if this is a Redis cluster
    is_redis = engine_key.startswith("redis") or engine_key == "valkey"
    # MongoDB replica set / shard (engine mongodb or percona-mongodb)
    topo_l = (req.topology or "").lower()
    is_mongodb_replicaset = (
        engine_key in ("mongodb", "percona-mongodb")
        and topo_l == "mongodb-replicaset"
    )
    is_mongodb_shard = (
        engine_key in ("mongodb", "percona-mongodb")
        and topo_l in ("mongodb-shard", "shard", "sharded")
    )
    
    # Add Redis-specific fields to payload
    if is_redis:
        if req.redis_port is not None:
            payload["redis_port"] = req.redis_port
        if req.redis_password:
            payload["redis_password"] = req.redis_password
        if req.redis_maxmemory:
            payload["redis_maxmemory"] = req.redis_maxmemory
        if req.redis_exporter_port is not None:
            payload["redis_exporter_port"] = req.redis_exporter_port
        if req.sentinel_port is not None:
            payload["sentinel_port"] = req.sentinel_port
        if req.sentinel_quorum is not None:
            payload["sentinel_quorum"] = req.sentinel_quorum
        if req.sentinel_master_name:
            payload["sentinel_master_name"] = req.sentinel_master_name
        if req.cluster_replicas is not None:
            payload["cluster_replicas"] = req.cluster_replicas
    
    # Add MongoDB fields to payload
    if is_mongodb_replicaset or is_mongodb_shard:
        if req.mongo_port is not None:
            payload["mongo_port"] = req.mongo_port
        if req.mongo_repl_set_name:
            payload["mongo_repl_set_name"] = req.mongo_repl_set_name
    
    if is_mongodb_shard:
        job_type = "provision_mongodb_shard"
    elif is_mongodb_replicaset:
        job_type = "provision_mongodb_replicaset"
    elif is_redis:
        job_type = "provision_redis_cluster"
    else:
        job_type = "provision_cluster"
    
    job = Job(
        id=str(uuid.uuid4()),
        type=job_type,
        cluster_id=cluster.id,
        payload=payload,
        status="queued",
        started_at=None,
        completed_at=None,
        logs_uri=None,
        error_message=None,
    )
    db.add(job)
    db.commit()
    
    # Dispatch to appropriate Celery task
    if is_mongodb_shard:
        from ..celery_app import celery_app
        celery_app.send_task("tasks.provision_mongodb.provision_mongodb_shard", args=[str(job.id)])
    elif is_mongodb_replicaset:
        from ..celery_app import celery_app
        celery_app.send_task("tasks.provision_mongodb.provision_mongodb_replicaset", args=[str(job.id)])
    elif is_redis:
        from ..celery_app import celery_app
        celery_app.send_task("tasks.provision_redis.provision_redis_cluster", args=[str(job.id)])
    else:
        provision_cluster.delay(str(job.id))
    
    return {
        "cluster": {"id": str(cluster.id), "name": cluster.name, "status": cluster.status},
        "job": {"id": str(job.id), "type": job.type, "status": job.status},
    }

@router.delete("/{cluster_id}")
def delete_cluster(cluster_id: str, db: Session = Depends(get_db), force: bool = False) -> Dict[str, Any]:
    """
    Delete a database cluster.
    
    This will:
    1. Create a delete_cluster job
    2. Run Ansible cleanup to stop services and remove data
    3. Clean up database records
    
    Args:
        cluster_id: ID of the cluster to delete
        force: If True, skip backup and force deletion (default: False)
    """
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
        
        # Check if cluster is already deleted
        if cluster.status == "deleted":
            raise HTTPException(status_code=400, detail="Cluster is already deleted")

        labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        if labels.get("cluster_type") == "cloud_managed":
            # Imported cloud databases stay in the provider. Remove the dashboard
            # row and the Vault copies of the password and cloud key only.
            from ..services.cloud_import import forget_cluster_secrets
            try:
                forgotten = forget_cluster_secrets(cluster)
            except RuntimeError as exc:
                raise HTTPException(status_code=503, detail=str(exc))
            result = unregister_cluster(cluster_id, db)
            result["cloud_database_deleted"] = False
            result["vault_secrets_removed"] = forgotten.get("removed", 0)
            result["message"] = (
                f"Cluster '{cluster.name}' was removed from the dashboard. "
                "The cloud database was not deleted."
            )
            return result

        # If already "deleting", allow retry only with force=true (e.g. previous delete job failed)
        if cluster.status == "deleting":
            if not force:
                raise HTTPException(
                    status_code=400,
                    detail="Cluster is already being deleted. If the previous delete failed, use force=true to retry."
                )
            # force=true: re-queue delete job (do not change status again)
        else:
            # Update status to deleting first (soft delete)
            cluster.status = "deleting"
            db.commit()
        
        # Get nodes to extract SSH config and node config
        from ..models import Node
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        
        # Try to get SSH config and node config from the original provision/import job
        provision_job = db.query(Job).filter(
            Job.cluster_id == cluster_id,
            Job.type.in_(["provision_cluster", "provision_redis_cluster", "provision_mongodb_replicaset", "import_cluster"])
        ).order_by(Job.started_at.desc()).first()
        
        payload = {}
        if provision_job and provision_job.payload:
            original_payload = provision_job.payload
            # Extract SSH config and node config from original job
            raw_ssh = original_payload.get("ssh_config")
            payload["ssh_config"] = raw_ssh if isinstance(raw_ssh, dict) else {}
            raw_nodes = original_payload.get("node_config")
            payload["node_config"] = raw_nodes if isinstance(raw_nodes, dict) else {}
            payload["etcd_hosts"] = original_payload.get("etcd_hosts")
            print(f"[DEBUG] Extracted SSH config from provision/import job: user={payload['ssh_config'].get('user', 'N/A')}")
        else:
            print(f"[DEBUG] No provision/import job found for cluster {cluster_id}, SSH config will be empty")

        # Fallback: if still no SSH config, try cluster.labels['ssh_config'] (used by Redis provisioning)
        if (not payload.get("ssh_config")) and cluster.labels and isinstance(cluster.labels, dict):
            label_ssh = cluster.labels.get("ssh_config")
            if isinstance(label_ssh, dict) and label_ssh:
                payload["ssh_config"] = label_ssh
                print(f"[DEBUG] Extracted SSH config from cluster.labels['ssh_config']")
        
        # Add cleanup options
        payload["cleanup_etcd"] = True
        payload["backup_before_delete"] = not force
        payload["force_cleanup"] = force
        
        # Debug: Log payload contents
        print(f"[DEBUG] Delete job payload: ssh_config={bool(payload.get('ssh_config'))}, node_config={bool(payload.get('node_config'))}")
        
        # Create delete_cluster job
        from ..tasks.provision import delete_cluster as delete_cluster_task
        job = Job(
            id=str(uuid.uuid4()),
            type="delete_cluster",
            cluster_id=cluster.id,
            payload=payload,
            status="queued",
            started_at=None,
            completed_at=None,
            logs_uri=None,
            error_message=None,
        )
        db.add(job)
        db.commit()
        
        # Enqueue Celery task
        try:
            delete_cluster_task.delay(str(job.id))
        except ImportError:
            # Task not available, but job is created
            pass
        
        return {
            "message": "Cluster deletion job created",
            "job": {
                "id": str(job.id),
                "type": job.type,
                "status": job.status
            },
            "cluster": {
                "id": str(cluster.id),
                "name": cluster.name,
                "status": cluster.status
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        import traceback
        error_detail = str(e)
        traceback_str = traceback.format_exc()
        print(f"Error creating delete cluster job: {error_detail}")
        print(f"Traceback: {traceback_str}")
        raise HTTPException(status_code=500, detail=f"Failed to create delete cluster job: {error_detail}")


@router.post("/{cluster_id}/unregister")
def unregister_cluster(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Unregister a cluster from the control plane.
    
    This will:
    1. Remove cluster from control plane database
    2. Remove all associated nodes, jobs, backup plans, etc.
    3. Remove Prometheus service discovery targets
    4. BUT will NOT touch the physical server (no data deletion, no service stopping)
    
    This is useful for:
    - Removing imported clusters that you no longer want to manage
    - Removing clusters that were created but you want to manage manually
    - Cleaning up test clusters without destroying the infrastructure
    
    Args:
        cluster_id: ID of the cluster to unregister
    """
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
        
        # Allow unregister when status is "deleting" (e.g. delete job failed) so user can remove cluster from control plane
        if cluster.status == "deleted":
            raise HTTPException(status_code=400, detail="Cluster is already deleted")
        
        cluster_name = cluster.name
        cluster_id_str = str(cluster.id)
        
        print(f"[UNREGISTER] Starting unregister for cluster {cluster_name} ({cluster_id_str})")
        
        # Update status to unregistering
        cluster.status = "unregistering"
        db.commit()
        
        # 1. Remove Prometheus service discovery targets
        try:
            from ..services.prom_sd import PromSDSync, default_prom_sd_dir
            import os
            prom_sd_dir = default_prom_sd_dir()
            prom_sd = PromSDSync(base_dir=prom_sd_dir)
            removed_sd = prom_sd.remove_cluster_targets(cluster.id)
            print(f"[UNREGISTER] ✅ Removed Prometheus service discovery targets ({removed_sd} file(s))")
        except Exception as e:
            print(f"[UNREGISTER] ⚠️  Failed to remove Prometheus service discovery: {e}")
        
        # 2. Cleanup database records (same as delete_cluster but without infrastructure cleanup)
        print(f"[UNREGISTER] Cleaning up database records...")
        
        # Delete alert_instances and alert_rules FIRST (FK to clusters and nodes) - must run before deleting nodes
        from ..models import AlertRule, AlertInstance
        nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        node_ids = [n.id for n in nodes]
        alert_instances = db.query(AlertInstance).filter(AlertInstance.cluster_id == cluster.id).all()
        for ai in alert_instances:
            db.delete(ai)
        if alert_instances:
            print(f"[UNREGISTER] ✅ Deleted {len(alert_instances)} alert instance(s)")
        if node_ids:
            by_node = db.query(AlertInstance).filter(AlertInstance.node_id.in_(node_ids)).all()
            for ai in by_node:
                db.delete(ai)
            if by_node:
                print(f"[UNREGISTER] ✅ Deleted {len(by_node)} alert instance(s) by node_id")
        rule_ids = [r.id for r in db.query(AlertRule).filter(AlertRule.cluster_id == cluster.id).all()]
        if rule_ids:
            orphan_instances = db.query(AlertInstance).filter(AlertInstance.rule_id.in_(rule_ids)).all()
            for ai in orphan_instances:
                db.delete(ai)
            if orphan_instances:
                print(f"[UNREGISTER] ✅ Deleted {len(orphan_instances)} alert instance(s) by rule_id")
        alert_rules = db.query(AlertRule).filter(AlertRule.cluster_id == cluster.id).all()
        for rule in alert_rules:
            db.delete(rule)
        if alert_rules:
            print(f"[UNREGISTER] ✅ Deleted {len(alert_rules)} alert rule(s)")
        db.flush()
        # Force any remaining alert_instances referencing these nodes to drop the FK (raw SQL so it runs before node DELETEs)
        if node_ids:
            from sqlalchemy import text
            for nid in node_ids:
                db.execute(text("UPDATE alert_instances SET node_id = NULL WHERE node_id = :id"), {"id": nid})
            db.flush()
        
        # Delete nodes (after all alert_instances referencing them are gone)
        for node in nodes:
            db.delete(node)
        print(f"[UNREGISTER] ✅ Deleted {len(nodes)} node(s)")
        
        # Delete backup verifications FIRST (FK to backup_runs)
        from ..models import BackupPlan, BackupRun, BackupVerification
        backup_verifications = db.query(BackupVerification).filter(BackupVerification.cluster_id == cluster.id).all()
        for verification in backup_verifications:
            db.delete(verification)
        print(f"[UNREGISTER] ✅ Deleted {len(backup_verifications)} backup verification(s)")
        
        # Also delete backup verifications by backup_run_id (in case some don't have cluster_id)
        backup_run_ids = [run.id for run in db.query(BackupRun).filter(BackupRun.cluster_id == cluster.id).all()]
        if backup_run_ids:
            orphan_verifications = db.query(BackupVerification).filter(
                BackupVerification.backup_run_id.in_(backup_run_ids)
            ).all()
            for verification in orphan_verifications:
                db.delete(verification)
            if orphan_verifications:
                print(f"[UNREGISTER] ✅ Deleted {len(orphan_verifications)} backup verification(s) by backup_run_id")
        
        # Delete PITR restore points (FK to backup_runs)
        from ..models import PITRRestorePoint
        pitr_restore_points = db.query(PITRRestorePoint).filter(PITRRestorePoint.cluster_id == cluster.id).all()
        for pitr_point in pitr_restore_points:
            db.delete(pitr_point)
        print(f"[UNREGISTER] ✅ Deleted {len(pitr_restore_points)} PITR restore point(s)")
        
        # Delete backup plans and backup runs
        backup_plans = db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster.id).all()
        for plan in backup_plans:
            # Delete backup runs for this plan
            backup_runs = db.query(BackupRun).filter(BackupRun.plan_id == plan.id).all()
            for run in backup_runs:
                db.delete(run)
            db.delete(plan)
        print(f"[UNREGISTER] ✅ Deleted {len(backup_plans)} backup plan(s) and related backup run(s)")
        
        # Delete backup runs directly linked to cluster (not via plan)
        direct_backup_runs = db.query(BackupRun).filter(BackupRun.cluster_id == cluster.id).all()
        for run in direct_backup_runs:
            db.delete(run)
        print(f"[UNREGISTER] ✅ Deleted {len(direct_backup_runs)} direct backup run(s)")
        
        # Delete restore runs
        from ..models import RestoreRun
        restore_runs = db.query(RestoreRun).filter(RestoreRun.cluster_id == cluster.id).all()
        for restore in restore_runs:
            db.delete(restore)
        print(f"[UNREGISTER] ✅ Deleted {len(restore_runs)} restore run(s)")
        
        # Delete query performance baselines
        from ..models import QueryPerformanceBaseline
        baselines = db.query(QueryPerformanceBaseline).filter(QueryPerformanceBaseline.cluster_id == cluster.id).all()
        for baseline in baselines:
            db.delete(baseline)
        print(f"[UNREGISTER] ✅ Deleted {len(baselines)} query performance baseline(s)")
        
        # Detach jobs for this cluster (set cluster_id to NULL to keep history)
        other_jobs = db.query(Job).filter(Job.cluster_id == cluster.id).all()
        for job in other_jobs:
            job.cluster_id = None
        print(f"[UNREGISTER] ✅ Detached {len(other_jobs)} job(s) from cluster (cluster_id set to NULL)")
        
        # Delete cluster SLO configs (FK to clusters)
        from ..models import ClusterSLOConfig
        slo_configs = db.query(ClusterSLOConfig).filter(ClusterSLOConfig.cluster_id == cluster.id).all()
        for slo_cfg in slo_configs:
            db.delete(slo_cfg)
        print(f"[UNREGISTER] ✅ Deleted {len(slo_configs)} cluster SLO config(s)")
        
        # Delete SSL configurations (FK to clusters)
        from ..models import SSLConfiguration
        ssl_configs = db.query(SSLConfiguration).filter(SSLConfiguration.cluster_id == cluster.id).all()
        for ssl_cfg in ssl_configs:
            db.delete(ssl_cfg)
        if ssl_configs:
            print(f"[UNREGISTER] ✅ Deleted {len(ssl_configs)} SSL configuration(s)")
        
        # Delete PITR configurations (FK to clusters)
        from ..models import PITRConfiguration
        pitr_configs = db.query(PITRConfiguration).filter(PITRConfiguration.cluster_id == cluster.id).all()
        for pitr_cfg in pitr_configs:
            db.delete(pitr_cfg)
        if pitr_configs:
            print(f"[UNREGISTER] ✅ Deleted {len(pitr_configs)} PITR configuration(s)")
        
        # Delete resource thresholds (FK to clusters)
        from ..models import ResourceThreshold
        resource_thresholds = db.query(ResourceThreshold).filter(ResourceThreshold.cluster_id == cluster.id).all()
        for rt in resource_thresholds:
            db.delete(rt)
        if resource_thresholds:
            print(f"[UNREGISTER] ✅ Deleted {len(resource_thresholds)} resource threshold(s)")
        
        # Delete rule overrides and analysis history (no FK but reference cluster_id as string)
        try:
            from sqlalchemy import text
            db.execute(text("DELETE FROM rule_overrides WHERE cluster_id = :cid"), {"cid": cluster_id_str})
            db.execute(text("DELETE FROM analysis_history WHERE cluster_id = :cid"), {"cid": cluster_id_str})
            print(f"[UNREGISTER] ✅ Deleted rule overrides and analysis history for cluster")
        except Exception as cleanup_extra:
            print(f"[UNREGISTER] ⚠️  Optional cleanup (rule_overrides/analysis_history): {cleanup_extra}")
        
        from ..models import ClusterReport
        reports = db.query(ClusterReport).filter(ClusterReport.cluster_id == cluster.id).all()
        for report in reports:
            db.delete(report)
        if reports:
            db.flush()
            print(f"[UNREGISTER] ✅ Deleted {len(reports)} cluster report(s)")

        # Now delete the cluster record
        db.delete(cluster)
        print(f"[UNREGISTER] ✅ Deleted cluster record")
        
        # Commit all deletions
        db.commit()
        
        print(f"[UNREGISTER] ✅✅✅ CLUSTER UNREGISTERED SUCCESSFULLY ✅✅✅")
        print(f"[UNREGISTER] Note: Physical server and data were NOT touched. Cluster '{cluster_name}' has been removed from control plane only.")
        
        return {
            "message": f"Cluster '{cluster_name}' has been unregistered from control plane",
            "cluster_id": cluster_id_str,
            "cluster_name": cluster_name,
            "note": "Physical server and data were NOT modified. The cluster has been removed from control plane only.",
            "removed": {
                "nodes": len(nodes),
                "backup_plans": len(backup_plans),
                "restore_runs": len(restore_runs),
                "baselines": len(baselines),
                "jobs_detached": len(other_jobs),
            }
        }
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        import traceback
        error_detail = str(e)
        traceback_str = traceback.format_exc()
        print(f"[UNREGISTER] Error unregistering cluster: {error_detail}")
        print(f"[UNREGISTER] Traceback: {traceback_str}")
        raise HTTPException(status_code=500, detail=f"Failed to unregister cluster: {error_detail}")


@router.post("/{cluster_id}/repair")
def repair_cluster(cluster_id: str, req: ClusterRepairRequest, db: Session = Depends(get_db)) -> Dict[str, Dict]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    if cluster.status not in ["ready", "failed", "provisioning"]:
        raise HTTPException(status_code=400, detail=f"Cluster is in '{cluster.status}' status. Repair is only available for clusters in 'ready', 'failed', or 'provisioning' status.")
    payload = {
        "ssh_config": req.ssh_config.dict(),
        "primary_nodes": req.primary_nodes or [],
        "replica_nodes": req.replica_nodes or [],
        "etcd_hosts": req.etcd_hosts or [],
        "extensions": req.extensions or [],
    }
    if req.node_config:
        payload["node_config"] = req.node_config.dict()
    job = Job(
        id=str(uuid.uuid4()),
        type="repair_cluster",
        cluster_id=cluster.id,
        payload=payload,
        status="queued",
        started_at=None,
        completed_at=None,
        logs_uri=None,
        error_message=None
    )
    db.add(job)
    cluster.status = "repairing"
    db.commit()
    from ..tasks.repair import repair_cluster as repair_cluster_task
    repair_cluster_task.delay(str(job.id))
    return {
        "cluster": {"id": str(cluster.id), "name": cluster.name, "status": cluster.status},
        "job": {"id": str(job.id), "type": job.type, "status": job.status}
    }

class ServiceCheckRequest(BaseModel):
    host: str
    ssh_user: str
    ssh_key_path: Optional[str] = None
    ssh_password: Optional[str] = None
    ssh_port: int = 22
    ssh_sudo_password: Optional[str] = None
    jumphost_host: Optional[str] = None
    jumphost_port: Optional[int] = 22
    jumphost_user: Optional[str] = None
    jumphost_key_path: Optional[str] = None
    jumphost_password: Optional[str] = None
    service_name: str
    port: int
    version: Optional[str] = None
    skip_port_check: Optional[bool] = False  # Skip port check if telnet is not supported

@router.post("/check-service")
def check_service(request: ServiceCheckRequest) -> Dict[str, Any]:
    """
    Check if a service exists and if a port is in use on a remote host.
    Uses SSH to check service status and port availability.
    Handles cases where telnet/port check is not supported but SSH works.
    """
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="Service checking is not available. Please install paramiko: pip install paramiko")
    
    try:
        # First, try to resolve hostname (but don't fail if it fails - SSH might still work)
        hostname_resolved = False
        resolved_ip = None
        try:
            resolved_ip = socket.gethostbyname(request.host)
            hostname_resolved = True
            logger.info(f"Hostname {request.host} resolved to {resolved_ip}")
        except socket.gaierror as e:
            logger.warning(f"Hostname resolution failed for {request.host}: {e}. Will try SSH connection anyway.")
            # Don't fail here - SSH might still work even if DNS resolution fails
        
        # Prepare SSH connection (direct or via jumphost)
        key_path = None
        if request.ssh_key_path:
            key_path = os.path.expanduser(request.ssh_key_path)
            if not os.path.exists(key_path):
                raise HTTPException(status_code=400, detail=f"SSH key file not found: {key_path}")
            key_stat = os.stat(key_path)
            if (key_stat.st_mode & 0o077) != 0:
                raise HTTPException(status_code=400, detail=f"SSH key file has insecure permissions. Please run: chmod 600 {key_path}")
        if not key_path and not request.ssh_password:
            raise HTTPException(status_code=400, detail="Either ssh_key_path or ssh_password must be provided")

        from ..services.ssh_jumphost import connect_ssh
        ssh_config = {
            "user": request.ssh_user,
            "key_path": request.ssh_key_path,
            "password": request.ssh_password,
            "port": request.ssh_port,
        }
        if request.jumphost_host:
            ssh_config["jumphost_host"] = request.jumphost_host
            ssh_config["jumphost_port"] = request.jumphost_port or 22
            if request.jumphost_user is not None:
                ssh_config["jumphost_user"] = request.jumphost_user
            if request.jumphost_key_path is not None:
                ssh_config["jumphost_key_path"] = request.jumphost_key_path
            if request.jumphost_password is not None:
                ssh_config["jumphost_password"] = request.jumphost_password

        try:
            ssh = connect_ssh(
                hostname=request.host,
                port=request.ssh_port,
                username=request.ssh_user,
                key_path=key_path,
                password=request.ssh_password,
                timeout=25,
                ssh_config=ssh_config,
            )
        except socket.gaierror as e:
            if resolved_ip and resolved_ip != request.host:
                try:
                    ssh = connect_ssh(
                        hostname=resolved_ip,
                        port=request.ssh_port,
                        username=request.ssh_user,
                        key_path=key_path,
                        password=request.ssh_password,
                        timeout=25,
                        ssh_config=ssh_config,
                    )
                    logger.info(f"SSH connection successful using resolved IP {resolved_ip}")
                except Exception as e2:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Hostname resolution failed: {request.host}.\n\n⚠️ IMPORTANT: Backend server cannot resolve the hostname.\n\nIf you're using VPN:\n- Backend server must be connected to the same VPN\n- Or use IP address instead of hostname\n\nNote: Some servers may not support telnet/port checks but SSH works fine.\n\nPlease check:\n- Hostname is correct\n- DNS is configured on backend server\n- VPN is connected on backend server\n- Try using IP address instead of hostname"
                    )
            else:
                raise HTTPException(
                    status_code=400,
                    detail=f"Hostname resolution failed: {request.host}.\n\n⚠️ IMPORTANT: Backend server cannot resolve the hostname.\n\nIf you're using VPN:\n- Backend server must be connected to the same VPN\n- Or use IP address instead of hostname\n\nNote: Some servers may not support telnet/port checks but SSH works fine.\n\nPlease check:\n- Hostname is correct\n- DNS is configured on backend server\n- VPN is connected on backend server\n- Try using IP address instead of hostname"
                )
        except Exception as e:
            error_msg = str(e).lower()
            if 'name or service not known' in error_msg or 'getaddrinfo failed' in error_msg:
                raise HTTPException(
                    status_code=400,
                    detail=f"Hostname resolution failed: {request.host}.\n\n⚠️ IMPORTANT: Backend server cannot resolve the hostname.\n\nIf you're using VPN:\n- Backend server must be connected to the same VPN\n- Or use IP address instead of hostname\n\nNote: Some servers may not support telnet/port checks but SSH works fine.\n\nPlease check:\n- Hostname is correct\n- DNS is configured on backend server\n- VPN is connected on backend server\n- Try using IP address instead of hostname"
                )
            else:
                raise HTTPException(status_code=400, detail=f"SSH connection failed: {str(e)}")
        
        # SSH connection successful - now check service and port
        service_exists = False
        service_running = False
        service_version = None
        port_in_use = False
        port_process = None
        needs_confirmation = False
        
        # Check service status
        try:
            # Try different service names based on service_name
            service_commands = []
            if request.service_name.lower() in ['postgresql', 'postgres']:
                service_commands = [
                    'systemctl is-active postgresql',
                    f'systemctl is-active postgresql@{request.version or "14"}-main',
                    'systemctl is-active postgresql.service',
                ]
            elif request.service_name.lower() in ['mysql', 'mariadb', 'percona']:
                service_commands = [
                    'systemctl is-active mysql',
                    'systemctl is-active mariadb',
                    'systemctl is-active mysqld',
                ]
            elif request.service_name.lower() in ['mongod', 'mongodb']:
                service_commands = ['systemctl is-active mongod']
            else:
                service_commands = [f'systemctl is-active {request.service_name}']
            
            for cmd in service_commands:
                try:
                    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=5)
                    exit_status = stdout.channel.recv_exit_status()
                    output = stdout.read().decode('utf-8').strip()
                    if exit_status == 0 and output == 'active':
                        service_exists = True
                        service_running = True
                        # Try to get version
                        try:
                            version_cmd = f'{request.service_name} --version 2>/dev/null || {request.service_name} -V 2>/dev/null'
                            stdin, stdout, stderr = ssh.exec_command(version_cmd, timeout=5)
                            version_output = stdout.read().decode('utf-8').strip()
                            if version_output:
                                service_version = version_output.split('\n')[0]
                        except:
                            pass
                        break
                except:
                    continue
            
            # Also check if service exists but not running
            if not service_exists:
                try:
                    check_cmd = f'systemctl list-unit-files | grep -q {request.service_name} && echo "exists" || echo "not_found"'
                    stdin, stdout, stderr = ssh.exec_command(check_cmd, timeout=5)
                    output = stdout.read().decode('utf-8').strip()
                    if 'exists' in output:
                        service_exists = True
                        service_running = False
                except:
                    pass
        except Exception as e:
            logger.warning(f"Service check failed: {e}")
        
        # Check port availability (skip if requested or if telnet is not supported)
        if not request.skip_port_check:
            # Try to check port using SSH commands (more reliable than telnet)
            port_check_commands = [
                f'ss -tlnp | grep -E ":{request.port}[^0-9]" || netstat -tlnp 2>/dev/null | grep -E ":{request.port}[^0-9]"',
                f'lsof -i :{request.port} 2>/dev/null || fuser {request.port}/tcp 2>/dev/null',
            ]
            
            for cmd in port_check_commands:
                try:
                    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=5)
                    exit_status = stdout.channel.recv_exit_status()
                    output = stdout.read().decode('utf-8').strip()
                    if output and exit_status == 0:
                        port_in_use = True
                        # Try to extract process name
                        if 'LISTEN' in output or 'ESTABLISHED' in output:
                            port_process = output.split()[-1] if len(output.split()) > 0 else None
                        break
                except Exception as e:
                    logger.debug(f"Port check command failed: {cmd}, error: {e}")
                    continue
            
            # If port check commands failed, try socket connection from backend (but this may not work if telnet is blocked)
            if not port_in_use:
                try:
                    # Use resolved IP if available, otherwise use hostname
                    check_host = resolved_ip if resolved_ip else request.host
                    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    sock.settimeout(2)
                    result = sock.connect_ex((check_host, request.port))
                    sock.close()
                    if result == 0:
                        port_in_use = True
                        port_process = "unknown (port is open)"
                except Exception as e:
                    logger.debug(f"Socket port check failed: {e}. This is OK - some servers don't allow telnet/port checks.")
                    # Don't fail - port check is optional if SSH works
        else:
            logger.info(f"Skipping port check for {request.host}:{request.port} (skip_port_check=True)")
        
        # Determine if confirmation is needed
        if service_exists or port_in_use:
            needs_confirmation = True
        
        ssh.close()
        
        return {
            "success": True,
            "service_exists": service_exists,
            "service_running": service_running,
            "service_version": service_version,
            "port_in_use": port_in_use,
            "port_process": port_process,
            "needs_confirmation": needs_confirmation,
            "hostname_resolved": hostname_resolved,
            "resolved_ip": resolved_ip,
            "note": "Port check may be skipped if server doesn't support telnet. SSH connection is sufficient for provisioning." if request.skip_port_check or not port_in_use else None
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Service check failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

def _is_private_ip(host: str) -> bool:
    """True if host looks like a private IP (not reachable from internet)."""
    try:
        parts = host.strip().split(".")
        if len(parts) != 4:
            return False
        a, b, c, d = (int(p) for p in parts)
        if (10, 0, 0, 0) <= (a, b, c, d) <= (10, 255, 255, 255):
            return True
        if (172, 16, 0, 0) <= (a, b, c, d) <= (172, 31, 255, 255):
            return True
        if (192, 168, 0, 0) <= (a, b, c, d) <= (192, 168, 255, 255):
            return True
    except (ValueError, TypeError):
        pass
    return False


@router.post("/test-ssh")
@router.post("/ssh-preflight")
def test_ssh_connection(request: SSHTestRequest) -> Dict[str, Any]:
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="SSH testing is not available. Please install paramiko: pip install paramiko")
    try:
        key_path = None
        if request.ssh_key_path:
            key_path = os.path.expanduser(request.ssh_key_path)
            if not os.path.exists(key_path):
                raise HTTPException(status_code=400, detail=f"SSH key file not found: {key_path}. Please check the path on the backend server.")
            key_stat = os.stat(key_path)
            if (key_stat.st_mode & 0o077) != 0:
                raise HTTPException(status_code=400, detail=f"SSH key file has insecure permissions. Please run: chmod 600 {key_path}")
        if not key_path and not request.ssh_password:
            raise HTTPException(status_code=400, detail="Either ssh_key_path or ssh_password must be provided")

        from ..services.ssh_jumphost import connect_ssh
        ssh_config = {
            "user": request.ssh_user,
            "key_path": request.ssh_key_path,
            "password": request.ssh_password,
            "port": request.ssh_port,
        }
        if request.jumphost_host:
            ssh_config["jumphost_host"] = request.jumphost_host
            ssh_config["jumphost_port"] = request.jumphost_port or 22
            if request.jumphost_user is not None:
                ssh_config["jumphost_user"] = request.jumphost_user
            if request.jumphost_key_path is not None:
                ssh_config["jumphost_key_path"] = request.jumphost_key_path
            if request.jumphost_password is not None:
                ssh_config["jumphost_password"] = request.jumphost_password

        timeout_sec = 45 if request.jumphost_host else 25
        private_ip_hint = ""
        if _is_private_ip(request.host) and not request.jumphost_host:
            private_ip_hint = "\n\n🔑 If this is a private/VPC host (e.g. 172.31.x, 10.x): the backend cannot reach it directly. In Step 3 (SSH Configuration), fill in **Jumphost IP/Hostname** (your bastion) so connection goes: Backend → Jumphost → this host."

        try:
            ssh = connect_ssh(
                hostname=request.host,
                port=request.ssh_port,
                username=request.ssh_user,
                key_path=key_path,
                password=request.ssh_password,
                timeout=timeout_sec,
                ssh_config=ssh_config,
            )
        except socket.gaierror as e:
            if _is_private_ip(request.host) or request.host.startswith("172.") or request.host.startswith("10."):
                raise HTTPException(
                    status_code=400,
                    detail=f"Host {request.host} is not reachable from the backend (private/VPC IP). Use **Jumphost** in Step 3: set Jumphost IP/Hostname to your bastion server, then Test SSH again."
                )
            raise HTTPException(
                status_code=400,
                detail=f"Hostname resolution failed: {request.host}. Please check DNS or use IP address."
            )
        except (socket.timeout, TimeoutError) as e:
            raise HTTPException(
                status_code=408,
                detail=f"SSH connection timeout after {timeout_sec} seconds to {request.host}:{request.ssh_port}.\n\n⚠️ Backend cannot establish SSH within the timeout period.\n\nPossible causes:\n- Host is not reachable from backend (e.g. private IP 172.31.x, 10.x)\n- Firewall blocking SSH\n- SSH not running on target\n- High latency{private_ip_hint}\n\nIf the host is in a private network, set **Jumphost** in Step 3 and use your bastion IP/hostname."
            )
        except Exception as e:
            error_msg = str(e).lower()
            if "timeout" in error_msg or "timed out" in error_msg:
                raise HTTPException(
                    status_code=408,
                    detail=f"SSH connection timeout to {request.host}:{request.ssh_port}.{private_ip_hint}\n\nIf this is a private IP (172.31.x, 10.x), configure **Jumphost** in Step 3."
                )
            if "connection refused" in error_msg:
                raise HTTPException(
                    status_code=400,
                    detail=f"Connection refused to {request.host}:{request.ssh_port}. Check SSH is running and port is correct."
                )
            if ("no route" in error_msg or "unreachable" in error_msg) and _is_private_ip(request.host):
                raise HTTPException(
                    status_code=400,
                    detail=f"Host {request.host} is not reachable (private network). Use **Jumphost** in Step 3 (SSH Configuration) and enter your bastion server."
                )
            raise HTTPException(status_code=400, detail=f"SSH connection failed: {str(e)}{private_ip_hint}")
        
        # If we reach here, SSH connection was successful
        preflight: Optional[Dict[str, Any]] = None
        try:
            if request.run_preflight:
                from ..services.ssh_preflight import run_ssh_preflight

                try:
                    preflight = run_ssh_preflight(
                        ssh,
                        sudo_password=request.ssh_sudo_password,
                        timeout=12,
                    )
                except Exception as probe_exc:
                    # A broken probe must not block an otherwise working SSH login.
                    logger.warning("SSH preflight probe failed for %s: %s", request.host, probe_exc)
                    preflight = None
            else:
                stdin, stdout, stderr = ssh.exec_command('echo "SSH connection test successful"', timeout=5)
                exit_status = stdout.channel.recv_exit_status()
                if exit_status != 0:
                    error_output = stderr.read().decode('utf-8')
                    ssh.close()
                    raise HTTPException(status_code=400, detail=f"Command execution failed: {error_output}")
        except HTTPException:
            raise
        except Exception as e:
            ssh.close()
            raise HTTPException(status_code=400, detail=f"Failed to execute command: {str(e)}")
        ssh.close()
        result: Dict[str, Any] = {
            "success": True,
            "message": f"SSH connection successful to {request.host}:{request.ssh_port} as {request.ssh_user}",
        }
        if preflight is not None:
            result["preflight"] = preflight
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

class AddGaleraNodeRequest(BaseModel):
    """Add one or more nodes to an existing Galera cluster."""
    nodes: List[Dict[str, Any]]  # List of { host: str } (IP or hostname)
    ssh_config: SSHConfig


class AddReplicaNodeRequest(BaseModel):
    nodes: List[Dict[str, Any]]  # List of {host: str, port: int, data_directory: str}
    ssh_config: SSHConfig
    primary_node: Optional[str] = None
    port: int = 5432
    data_directory: str
    use_package_default: bool = True
    install_software: bool = True
    include_in_load_balancer: bool = False
    synchronous_replication: bool = False
    instance_name: Optional[str] = None
    version: Optional[str] = None
    node_config: Optional[NodeConfig] = None  # Optional: if not provided, will use cluster's existing passwords
    replica_mode: Optional[str] = "create_new"  # "create_new" or "import_existing"
    # For import_existing: PostgreSQL already installed, just need to join cluster
    existing_postgresql_version: Optional[str] = None
    existing_postgresql_port: Optional[int] = None
    existing_data_directory: Optional[str] = None


class CreateReplicaClusterRequest(BaseModel):
    replica_name: str = Field(..., description="Name for the replica cluster")
    region: Optional[str] = Field(None, description="Region for replica cluster")
    node_count: Optional[int] = Field(1, description="Number of nodes in replica cluster", ge=1)
    machine_type: Optional[str] = Field(None, description="Machine type for GCP deployment")
    storage_gb: Optional[int] = Field(None, description="Storage size in GB")
    nodes: Optional[Dict[str, Any]] = Field(None, description="Node configuration for on-premise deployment")
    ssh_config: Optional[Dict[str, Any]] = Field(None, description="SSH configuration for on-premise deployment")
    install_software: Optional[bool] = Field(True, description="Install PostgreSQL software")
    extensions: Optional[List[str]] = Field(None, description="PostgreSQL extensions to install")
    profile: Optional[Dict[str, Any]] = Field(None, description="Infrastructure profile for GCP deployment")

@router.post("/{cluster_id}/galera-nodes")
def add_galera_nodes(
    cluster_id: str,
    req: AddGaleraNodeRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Add one or more nodes to an existing Galera / MariaDB / Percona cluster."""
    if not req.nodes or len(req.nodes) == 0:
        raise HTTPException(status_code=400, detail="At least one node must be provided (nodes[].host)")
    if not req.ssh_config or not req.ssh_config.user:
        raise HTTPException(status_code=400, detail="SSH configuration with user is required")
    if not req.ssh_config.key_path and not req.ssh_config.password:
        raise HTTPException(status_code=400, detail="Either SSH key path or SSH password must be provided")

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    from ..services.engine_support import is_galera_cluster, is_mysql_family

    if not is_mysql_family(cluster.engine):
        raise HTTPException(
            status_code=400,
            detail=f"Add node via this endpoint is only for Galera clusters (mariadb/mysql/percona). Engine: {cluster.engine}",
        )
    if not is_galera_cluster(cluster):
        raise HTTPException(
            status_code=400,
            detail="This cluster is not Galera. Use POST /clusters/{id}/replicas for async MySQL replication.",
        )

    if cluster.status not in ("ready", "running", "provisioning"):
        raise HTTPException(
            status_code=400,
            detail=f"Cluster must be in ready or running status. Current: {cluster.status}",
        )

    existing_nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    existing_ips = [n.ip or n.hostname for n in existing_nodes if (n.ip or n.hostname)]
    if not existing_ips:
        raise HTTPException(status_code=400, detail="Cluster has no existing nodes; use provisioning to create the cluster first.")

    new_hosts = []
    for item in req.nodes:
        host = (item.get("host") or item.get("ip") or "").strip()
        if host and host not in existing_ips:
            new_hosts.append(host)
    if not new_hosts:
        raise HTTPException(status_code=400, detail="All given node host(s) already exist in the cluster. Provide new node IP/hostname(s).")

    ssh_dict = {
        "user": req.ssh_config.user,
        "key_path": req.ssh_config.key_path,
        "password": req.ssh_config.password,
        "port": req.ssh_config.port or 22,
    }
    payload = {
        "nodes": [{"host": h} for h in new_hosts],
        "ssh_config": ssh_dict,
        "existing_ips": existing_ips,
        "cluster_name": cluster.name,
        "engine": cluster.engine,
        "version": cluster.version,
    }
    job = Job(
        type="add_galera_nodes",
        cluster_id=cluster.id,
        status="queued",
        payload=payload,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        from ..tasks.add_galera_node import add_galera_nodes as add_galera_nodes_task
        add_galera_nodes_task.delay(str(job.id))
    except Exception as e:
        job.status = "failed"
        job.error_message = str(e)
        db.commit()
        raise HTTPException(status_code=500, detail=f"Failed to enqueue add-node job: {e}")

    return {
        "job_id": str(job.id),
        "cluster_id": str(cluster_id),
        "message": f"Add Galera node(s) job created: {len(new_hosts)} node(s) will join the cluster.",
        "new_hosts": new_hosts,
    }


@router.post("/{cluster_id}/replicas")
def add_replica_nodes(cluster_id: str, req: AddReplicaNodeRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Add replica nodes to an existing cluster"""
    import logging
    logger = logging.getLogger(__name__)
    
    try:
        # Log received request for debugging
        logger.info(f"Received add_replica_nodes request for cluster {cluster_id}")
        logger.info(f"Request nodes: {req.nodes}")
        logger.info(f"Request ssh_config user: {req.ssh_config.user if req.ssh_config else 'None'}")
        logger.info(f"Request data_directory: {req.data_directory}")
        
        # Validate required fields
        if not req.nodes or len(req.nodes) == 0:
            raise HTTPException(status_code=400, detail="At least one node must be provided in the 'nodes' array")
        
        if not req.ssh_config:
            raise HTTPException(status_code=400, detail="SSH configuration is required")
        
        if not req.ssh_config.user:
            raise HTTPException(status_code=400, detail="SSH user is required")
        
        if not req.ssh_config.key_path and not req.ssh_config.password:
            raise HTTPException(status_code=400, detail="Either SSH key path or SSH password must be provided")
        
        if not req.data_directory:
            raise HTTPException(status_code=400, detail="Data directory is required")
        
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")

        from ..services.engine_support import is_galera_cluster
        if is_galera_cluster(cluster):
            raise HTTPException(
                status_code=400,
                detail="This is a Galera cluster. Use POST /clusters/{id}/galera-nodes instead of /replicas.",
            )

        if cluster.status not in ["ready", "provisioning"]:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot add replica nodes to cluster in '{cluster.status}' status. Cluster must be in 'ready' or 'provisioning' status."
            )

        # Get primary node
        # req.primary_node can be either UUID (node.id) or IP address/hostname
        primary_node = None
        if req.primary_node:
            # Try to find by ID first (UUID)
            try:
                # Check if it's a valid UUID
                try:
                    uuid.UUID(req.primary_node)
                    primary_node = db.query(Node).filter(
                        Node.cluster_id == cluster_id,
                        Node.id == req.primary_node
                    ).one_or_none()
                except ValueError:
                    # Not a UUID, try to find by IP or hostname
                    primary_node = db.query(Node).filter(
                        Node.cluster_id == cluster_id,
                        (Node.ip == req.primary_node) | (Node.hostname == req.primary_node)
                    ).first()
            except Exception as e:
                logger.warning(f"Error parsing primary_node '{req.primary_node}': {e}")
                # Fallback: try to find by IP or hostname
                primary_node = db.query(Node).filter(
                    Node.cluster_id == cluster_id,
                    (Node.ip == req.primary_node) | (Node.hostname == req.primary_node)
                ).first()
        else:
            # No primary_node specified, find first primary node
            primary_node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.role.in_(["primary", "leader"])
            ).first()
            
            # If no primary found by role, try to find any node (fallback)
            if not primary_node:
                primary_node = db.query(Node).filter(
                    Node.cluster_id == cluster_id
                ).first()

        if not primary_node:
            raise HTTPException(
                status_code=400, 
                detail=f"Primary node not found. Cluster has {db.query(Node).filter(Node.cluster_id == cluster_id).count()} node(s). Please ensure nodes are saved to database first."
            )
        
        # Same-server checks use this cluster's engine, not a fixed PostgreSQL layout.
        engine_name = (cluster.engine or "").lower()
        version_major = (cluster.version or "16").split(".")[0]
        if "mongo" in engine_name:
            primary_port, primary_data_dir = 27017, "/var/lib/mongodb"
        elif "redis" in engine_name or engine_name == "valkey":
            primary_port, primary_data_dir = 6379, "/var/lib/redis"
        elif engine_name == "clickhouse":
            primary_port, primary_data_dir = 9000, "/var/lib/clickhouse"
        elif engine_name in ("mysql", "mariadb", "percona") or "mysql" in engine_name:
            primary_port, primary_data_dir = 3306, "/var/lib/mysql"
        else:
            primary_port, primary_data_dir = 5432, f"/var/lib/postgresql/{version_major}/main"
        if isinstance(primary_node.labels, dict):
            label_port = primary_node.labels.get("port") or primary_node.labels.get("server_port")
            label_dir = primary_node.labels.get("data_directory")
            if label_port:
                try:
                    primary_port = int(label_port)
                except (TypeError, ValueError):
                    pass
            if label_dir:
                primary_data_dir = str(label_dir)
        
        # Validate: For same server nodes, port and directory must be different from primary
        for node_config in req.nodes:
            node_host = node_config.get('host', '').strip()
            node_port = node_config.get('port', req.port)
            node_data_dir = node_config.get('data_directory', req.data_directory)
            
            # Check if node is on same server as primary
            if node_host == primary_node.ip:
                # Same server: port and directory must be different
                if node_port == primary_port:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Replica node on same server as primary ({node_host}) must use different port. Primary uses port {primary_port}, replica uses {node_port}. Please use a different port."
                    )
                
                # Check if data directory is same (we'll use a simple check - exact match)
                # For now, we assume primary uses default directory, but this should be more robust
                if node_data_dir and node_data_dir == primary_data_dir:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Replica node on same server as primary ({node_host}) must use a different data directory than {primary_data_dir}."
                    )

        # Validate nodes: check if port and data directory are available on the target servers
        # This is the correct validation - we check the actual server, not just database records
        errors = []
        
        if not PARAMIKO_AVAILABLE:
            logger.warning("Paramiko not available, skipping server-side validation")
        else:
            # Validate each node by checking the actual server
            for node_config in req.nodes:
                node_host = node_config.get('host', '').strip()
                node_port = node_config.get('port', req.port)
                node_data_dir = node_config.get('data_directory', req.data_directory)
                
                if not node_host:
                    errors.append(f"Node host is required")
                    continue
                
                logger.info(f"Validating node {node_host}:{node_port} - checking port and data directory availability")
                
                try:
                    # Prepare SSH connection
                    key_path = None
                    if req.ssh_config.key_path:
                        key_path = os.path.expanduser(req.ssh_config.key_path)
                        if not os.path.exists(key_path):
                            errors.append(f"SSH key file not found for node {node_host}: {key_path}")
                            continue
                    
                    # Create SSH client
                    ssh = paramiko.SSHClient()
                    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                    
                    connect_kwargs = {
                        'hostname': node_host,
                        'port': req.ssh_config.port,
                        'username': req.ssh_config.user,
                        'timeout': 15,
                    }
                    
                    if key_path:
                        connect_kwargs['key_filename'] = key_path
                    elif req.ssh_config.password:
                        connect_kwargs['password'] = req.ssh_config.password
                    else:
                        errors.append(f"Either SSH key or password is required for node {node_host}")
                        continue
                    
                    # Connect to server
                    ssh.connect(**connect_kwargs)
                    
                    # Check if port is already in use on the server
                    # Try multiple commands: ss, netstat, lsof
                    port_check_commands = [
                        f"ss -tuln | grep -E ':{node_port}[[:space:]]' || exit 0",  # ss command (modern Linux)
                        f"netstat -tuln 2>/dev/null | grep -E ':{node_port}[[:space:]]' || exit 0",  # netstat (older Linux)
                        f"lsof -i :{node_port} 2>/dev/null || exit 0",  # lsof (macOS/BSD)
                    ]
                    
                    port_in_use = False
                    port_check_output = ""
                    for cmd in port_check_commands:
                        try:
                            stdin, stdout, stderr = ssh.exec_command(cmd, timeout=10)
                            exit_status = stdout.channel.recv_exit_status()
                            output = stdout.read().decode('utf-8').strip()
                            error_output = stderr.read().decode('utf-8').strip()
                            if output and exit_status == 0:
                                port_in_use = True
                                port_check_output = output
                                logger.info(f"Port {node_port} is in use on {node_host} (checked with: {cmd.split()[0]})")
                                logger.debug(f"Port check output: {output}")
                                break
                        except Exception as e:
                            logger.debug(f"Port check command failed: {cmd}, error: {e}")
                            continue
                    
                    if port_in_use:
                        errors.append(f"Port {node_port} is already in use on server {node_host}. Please use a different port or stop the service using this port.")
                    else:
                        logger.info(f"Port {node_port} is available on {node_host}")
                    
                    # Check if data directory already exists
                    if node_data_dir and node_data_dir.strip():
                        check_dir_cmd = f"test -d '{node_data_dir}' && echo 'EXISTS' || echo 'NOT_EXISTS'"
                        try:
                            stdin, stdout, stderr = ssh.exec_command(check_dir_cmd, timeout=10)
                            exit_status = stdout.channel.recv_exit_status()
                            output = stdout.read().decode('utf-8').strip()
                            if output == 'EXISTS':
                                # Check if directory is empty or has files
                                check_empty_cmd = f"test -z \"$(ls -A '{node_data_dir}' 2>/dev/null)\" && echo 'EMPTY' || echo 'NOT_EMPTY'"
                                stdin, stdout, stderr = ssh.exec_command(check_empty_cmd, timeout=10)
                                dir_content = stdout.read().decode('utf-8').strip()
                                if dir_content == 'NOT_EMPTY':
                                    errors.append(f"Data directory {node_data_dir} already exists and is not empty on server {node_host}")
                                else:
                                    logger.info(f"Data directory {node_data_dir} exists but is empty on {node_host} - this is OK")
                        except Exception as e:
                            logger.warning(f"Failed to check data directory on {node_host}: {e}")
                            # Don't fail validation if we can't check directory
                    
                    ssh.close()
                    
                except paramiko.AuthenticationException as e:
                    errors.append(f"SSH authentication failed for node {node_host}: {str(e)}")
                except paramiko.SSHException as e:
                    errors.append(f"SSH connection error for node {node_host}: {str(e)}")
                except Exception as e:
                    errors.append(f"Failed to validate node {node_host}: {str(e)}")
                    logger.error(f"Error validating node {node_host}: {e}", exc_info=True)

        if errors:
            raise HTTPException(status_code=400, detail="Validation errors: " + "; ".join(errors))

        # Create job payload
        payload = {
            "nodes": req.nodes,
            "ssh_config": req.ssh_config.dict(),
            "primary_node": {
                "id": str(primary_node.id),
                "ip": primary_node.ip,
                "hostname": primary_node.hostname,
            },
            "port": req.port,
            "data_directory": req.data_directory,
            "use_package_default": req.use_package_default,
            "install_software": req.install_software,
            "include_in_load_balancer": req.include_in_load_balancer,
            "synchronous_replication": req.synchronous_replication,
            "instance_name": req.instance_name,
            "version": req.version or cluster.version,
            "replica_mode": req.replica_mode,
        }
        
        # Add node_config if provided
        if req.node_config:
            payload["node_config"] = req.node_config.dict()
        
        # Add import_existing specific fields
        if req.replica_mode == "import_existing":
            payload["existing_postgresql_version"] = req.existing_postgresql_version
            payload["existing_postgresql_port"] = req.existing_postgresql_port
            payload["existing_data_directory"] = req.existing_data_directory

        # Create add_replica job
        job = Job(
            id=str(uuid.uuid4()),
            type="add_replica_nodes",
            cluster_id=cluster.id,
            payload=payload,
            status="queued",
            started_at=None,
            completed_at=None,
            logs_uri=None,
            error_message=None,
        )
        db.add(job)
        cluster.status = "provisioning"
        db.commit()

        try:
            celery_app.send_task("tasks.add_replica.add_replica_nodes", args=[str(job.id)])
        except Exception as enqueue_error:
            job.status = "failed"
            job.error_message = f"Failed to enqueue add-replica task: {enqueue_error}"
            job.completed_at = datetime.utcnow()
            cluster.status = "ready"
            db.commit()
            logger.error("Failed to enqueue add_replica_nodes for job %s: %s", job.id, enqueue_error, exc_info=True)
            raise HTTPException(
                status_code=503,
                detail=(
                    "Add-replica job was not started because the worker task could not be queued. "
                    "Confirm the Celery worker is running and includes tasks.add_replica."
                ),
            )

        return {
            "cluster": {
                "id": str(cluster.id),
                "name": cluster.name,
                "status": cluster.status
            },
            "job": {
                "id": str(job.id),
                "type": job.type,
                "status": job.status
            },
            "nodes_added": len(req.nodes)
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error in add_replica_nodes: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

class AddLoadBalancerRequest(BaseModel):
    lb_type: Optional[str] = "internal"
    health_check_path: Optional[str] = None
    lb_node_ip: Optional[str] = None
    node_id: Optional[str] = None
    ssh_config: Optional[SSHConfig] = None

@router.post("/{cluster_id}/load-balancer")
def add_load_balancer(cluster_id: str, req: AddLoadBalancerRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Add load balancer (HAProxy) to an existing cluster"""
    import logging
    logger = logging.getLogger(__name__)
    
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")

        if cluster.status not in ["ready", "provisioning", "running"]:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot add load balancer to cluster in '{cluster.status}' status. Cluster must be in 'ready', 'running', or 'provisioning' status."
            )

        # Prepare payload
        payload = {
            "lb_type": req.lb_type or "internal",
            "health_check_path": req.health_check_path,
            "lb_node_ip": req.lb_node_ip,
            "node_id": req.node_id,
        }
        
        # Add SSH config if provided (for external servers)
        if req.ssh_config:
            payload["ssh_config"] = req.ssh_config.dict()

        # Create job
        job = Job(
            id=str(uuid.uuid4()),
            type="add_load_balancer",
            cluster_id=cluster.id,
            payload=payload,
            status="queued",
            started_at=None,
            completed_at=None,
            logs_uri=None,
            error_message=None,
        )
        db.add(job)
        cluster.status = "provisioning"
        db.commit()

        # Enqueue Celery task
        try:
            celery_app.send_task("tasks.load_balancer.add_load_balancer", args=[str(job.id)])
        except Exception as e:
            logger.warning(f"Failed to enqueue load balancer task: {e}")
            # Job is created, but task may not be enqueued

        return {
            "cluster": {
                "id": str(cluster.id),
                "name": cluster.name,
                "status": cluster.status
            },
            "job": {
                "id": str(job.id),
                "type": job.type,
                "status": job.status
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error in add_load_balancer: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

class AddPgBouncerRequest(BaseModel):
    pool_mode: Optional[str] = "transaction"
    pgbouncer_node_ip: Optional[str] = None
    node_id: Optional[str] = None
    pgbouncer_port: Optional[int] = 6432
    ssh_config: Optional[SSHConfig] = None

@router.post("/{cluster_id}/pgbouncer")
def add_pgbouncer(cluster_id: str, req: AddPgBouncerRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Add PgBouncer connection pooler to an existing cluster"""
    import logging
    logger = logging.getLogger(__name__)
    
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")

        if cluster.status not in ["ready", "provisioning", "running"]:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot add PgBouncer to cluster in '{cluster.status}' status. Cluster must be in 'ready', 'running', or 'provisioning' status."
            )

        # Prepare payload
        payload = {
            "pool_mode": req.pool_mode or "transaction",
            "pgbouncer_node_ip": req.pgbouncer_node_ip,
            "node_id": req.node_id,
            "pgbouncer_port": req.pgbouncer_port or 6432,
        }
        
        # Add SSH config if provided (for external servers)
        if req.ssh_config:
            payload["ssh_config"] = req.ssh_config.dict()

        # Create job
        job = Job(
            id=str(uuid.uuid4()),
            type="add_pgbouncer",
            cluster_id=cluster.id,
            payload=payload,
            status="queued",
            started_at=None,
            completed_at=None,
            logs_uri=None,
            error_message=None,
        )
        db.add(job)
        cluster.status = "provisioning"
        db.commit()

        # Enqueue Celery task
        try:
            celery_app.send_task("tasks.pgbouncer.add_pgbouncer", args=[str(job.id)])
        except Exception as e:
            logger.warning(f"Failed to enqueue pgbouncer task: {e}")
            # Job is created, but task may not be enqueued

        return {
            "cluster": {
                "id": str(cluster.id),
                "name": cluster.name,
                "status": cluster.status
            },
            "job": {
                "id": str(job.id),
                "type": job.type,
                "status": job.status
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error in add_pgbouncer: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

@router.get("/{cluster_id}/alarms", response_model=ClusterAlarmsResponse)
async def get_cluster_alarms(
    cluster_id: str,
    include_silenced: bool = False,
    db: Session = Depends(get_db),
) -> ClusterAlarmsResponse:
    """Fetch active alarms for a cluster from Prometheus/Alertmanager."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    nodes = cluster.nodes or []
    cluster_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    is_cloud = cluster_labels.get("cluster_type") == "cloud_managed"
    node_host_candidates: Set[str] = set()
    for node in nodes:
        if node.ip:
            node_host_candidates.add(str(node.ip))
        if node.hostname:
            node_host_candidates.add(str(node.hostname))
        node_labels = node.labels if isinstance(node.labels, dict) else {}
        for key in ("ip", "hostname", "host"):
            value = node_labels.get(key)
            if isinstance(value, str) and value:
                node_host_candidates.add(value)

    alerts = []
    if not is_cloud:
        try:
            prom_client = build_prometheus_client(cluster)
            alerts = await prom_client.list_alerts(state="firing", include_silenced=include_silenced)
        except Exception as exc:
            error_msg = str(exc).lower()
            # If Prometheus is not available, return empty alarms list instead of 502
            if "connection" in error_msg or "refused" in error_msg or "timeout" in error_msg:
                print(f"⚠️  Prometheus not available for alarms: {exc}")
                print(f"   Returning empty alarms list")
                alerts = []
            else:
                # For other errors, still return empty list but log the error
                print(f"⚠️  Failed to fetch alerts from Prometheus: {exc}")
                print(f"   Returning empty alarms list")
                alerts = []

    severity_counts: Dict[str, int] = {"critical": 0, "warning": 0, "info": 0, "unknown": 0}
    severity_order: Dict[str, int] = {"critical": 0, "warning": 1, "info": 2, "unknown": 3}

    def _register_alarm(item: ClusterAlarmModel) -> None:
        severity_counts[item.severity] = severity_counts.get(item.severity, 0) + 1
        alarms.append(item)

    def _parse_iso(value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        try:
            normalized = value.replace("Z", "+00:00")
            dt = datetime.fromisoformat(normalized)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return None

    def _normalize_category(labels: Dict[str, str], fallback: str) -> str:
        component = labels.get("component")
        if component:
            return COMPONENT_CATEGORY_MAP.get(component.lower(), component.title())
        category_label = labels.get("category")
        if category_label:
            return str(category_label)
        return fallback

    def _ensure_runbook(alert_name: Optional[str], component: Optional[str], annotations: Dict[str, str]) -> None:
        if "runbook_url" in annotations and annotations["runbook_url"]:
            return
        if "runbook" in annotations and annotations["runbook"]:
            annotations["runbook_url"] = annotations["runbook"]
            return
        if alert_name and alert_name in ALERT_RUNBOOKS:
            annotations["runbook_url"] = ALERT_RUNBOOKS[alert_name]
            return
        if component:
            mapped = ALERT_RUNBOOKS.get(component.lower()) or ALERT_RUNBOOKS.get(component.title())
            if mapped:
                annotations["runbook_url"] = mapped

    cluster_id_str = str(cluster.id)
    cluster_name = cluster.name
    alarms: List[ClusterAlarmModel] = []
    now = datetime.now(timezone.utc)

    for alert in alerts:
        raw_labels = alert.get("labels") or {}
        raw_annotations = alert.get("annotations") or {}
        if not isinstance(raw_labels, dict):
            raw_labels = {}
        if not isinstance(raw_annotations, dict):
            raw_annotations = {}

        labels = {str(k): str(v) for k, v in raw_labels.items()}
        annotations = {str(k): str(v) for k, v in raw_annotations.items()}

        cluster_label_candidates = {
            labels.get("cluster_id"),
            labels.get("cluster"),
            labels.get("cluster_name"),
            labels.get("pg_cluster"),
            labels.get("dbaas_cluster"),
        }
        cluster_label_candidates = {value for value in cluster_label_candidates if value}

        matches_cluster = (
            cluster_id_str in cluster_label_candidates or cluster_name in cluster_label_candidates
        )

        if not matches_cluster:
            instance_label = labels.get("instance") or labels.get("nodename") or ""
            host_candidate = instance_label.split(":")[0] if isinstance(instance_label, str) else ""
            if host_candidate and host_candidate in node_host_candidates:
                matches_cluster = True

        if not matches_cluster:
            continue

        severity_raw = str(labels.get("severity", "unknown")).lower().strip()
        if severity_raw == "critical":
            severity_value: Literal["critical", "warning", "info", "unknown"] = "critical"
        elif severity_raw == "warning":
            severity_value = "warning"
        elif severity_raw == "info":
            severity_value = "info"
        else:
            severity_value = "unknown"

        state_raw = str(alert.get("state") or "unknown").lower()
        if state_raw == "firing":
            state_value: Literal["firing", "pending", "inactive", "unknown"] = "firing"
        elif state_raw == "pending":
            state_value = "pending"
        elif state_raw == "inactive":
            state_value = "inactive"
        else:
            state_value = "unknown"

        starts_at = _parse_iso(alert.get("startsAt"))
        last_updated_at = _parse_iso(alert.get("updatedAt"))
        active_for_seconds = alert.get("activeForSeconds")
        if active_for_seconds is None and starts_at:
            active_for_seconds = max(0, int((now - starts_at).total_seconds()))

        instance_label = labels.get("instance") or ""
        hostname = instance_label.split(":")[0] if isinstance(instance_label, str) and instance_label else None

        raw_category = labels.get("component") or labels.get("category") or labels.get("alertname")
        category = _normalize_category(labels, str(raw_category) if raw_category else "General")
        title = annotations.get("summary") or labels.get("alertname") or "Alert"
        description = annotations.get("description") or annotations.get("message")

        alert_name = labels.get("alertname")
        annotations["alertname"] = alert_name or annotations.get("alertname") or title
        _ensure_runbook(alert_name, labels.get("component"), annotations)

        alarm = ClusterAlarmModel(
            id=str(alert.get("fingerprint") or f"{labels.get('alertname', 'alert')}::{hostname or ''}"),
            title=str(title),
            severity=severity_value,
            category=category,
            state=state_value,
            cluster_id=cluster_id_str,
            cluster_name=cluster_name,
            hostname=hostname,
            labels=labels,
            annotations=annotations,
            description=description,
            active_at=starts_at,
            active_for_seconds=active_for_seconds,
            last_updated_at=last_updated_at,
            generator_url=alert.get("generatorURL"),
            silenced=bool(alert.get("silenceURL")),
        )

        _register_alarm(alarm)

    if is_cloud and str(cluster_labels.get("cloud_provider") or "").lower() == "aws":
        from ..services.cloud_host_metrics import evaluate_cloudwatch_alarms, snapshot_for_cluster

        host = ""
        role = "primary"
        for node in nodes:
            node_role = str(node.role or "").lower()
            if node_role in ("primary", "leader", "master", "writer"):
                host = node.hostname or node.ip or ""
                role = node.role or "primary"
                break
        if not host and nodes:
            host = nodes[0].hostname or nodes[0].ip or ""
            role = nodes[0].role or "primary"
        snap = await asyncio.to_thread(snapshot_for_cluster, cluster, host, role)
        if snap.get("status") != "ok":
            message = snap.get("message") or "CloudWatch metrics are not available."
            _register_alarm(ClusterAlarmModel(
                id=f"cloudwatch-unavailable-{cluster_id_str}",
                title="CloudWatch metrics are not available",
                severity="warning",
                category="CloudWatch",
                state="firing",
                cluster_id=cluster_id_str,
                cluster_name=cluster_name,
                hostname=host or None,
                labels={"source": "cloudwatch", "alertname": "CloudWatchUnavailable"},
                annotations={"summary": message},
                description=message,
                active_at=now,
                active_for_seconds=0,
                last_updated_at=now,
                generator_url=None,
                silenced=False,
            ))
        else:
            from ..tasks.alert_monitor import evaluate_cluster_alert_rules
            evaluate_cluster_alert_rules(str(cluster.id), db)
            for row in evaluate_cloudwatch_alarms(snap.get("identity") or {}):
                _register_alarm(ClusterAlarmModel(
                    id=str(row["id"]),
                    title=str(row["title"]),
                    severity=row["severity"],
                    category=str(row["category"]),
                    state=row["state"],
                    cluster_id=cluster_id_str,
                    cluster_name=cluster_name,
                    hostname=row.get("hostname"),
                    labels=row.get("labels") or {},
                    annotations=row.get("annotations") or {},
                    description=row.get("description"),
                    active_at=row.get("active_at"),
                    active_for_seconds=0 if row.get("state") == "firing" else None,
                    last_updated_at=row.get("last_updated_at"),
                    generator_url=None,
                    silenced=False,
                ))
    # Control-plane AlertInstance rows (Prometheus rules + stop_node / metric monitor).
    # Previously only merged for AWS cloud — VM/Galera stop never showed in /alarms.
    from ..models import AlertInstance, AlertRule

    rule_rows = (
        db.query(AlertInstance, AlertRule)
        .join(AlertRule, AlertRule.id == AlertInstance.rule_id)
        .filter(
            AlertInstance.cluster_id == cluster.id,
            AlertInstance.status.in_(["firing", "pending"]),
        )
        .all()
    )
    for alert, rule in rule_rows:
        severity_raw = str(rule.severity or "warning").lower()
        if severity_raw not in ("critical", "warning", "info"):
            severity_raw = "warning"
        state = "firing" if alert.status == "firing" else "pending"
        active_at = alert.fired_at or now
        hostname = None
        if alert.node_id:
            for n in nodes:
                if str(n.id) == str(alert.node_id):
                    hostname = n.hostname or n.ip
                    break
        if hostname is None and alert.message and " on " in alert.message:
            hostname = alert.message.split(" on ")[-1]
        _register_alarm(ClusterAlarmModel(
            id=f"rule-{alert.id}",
            title=rule.name,
            severity=severity_raw,
            category="Alert rule",
            state=state,
            cluster_id=cluster_id_str,
            cluster_name=cluster_name,
            hostname=hostname,
            labels={"source": "alert_rule", "metric": rule.metric, "alertname": rule.name},
            annotations={"summary": rule.name, "alertname": rule.name},
            description=alert.message,
            active_at=active_at,
            active_for_seconds=(
                max(0, int((now - active_at).total_seconds()))
                if active_at and getattr(active_at, "tzinfo", None)
                else 0
            ),
            last_updated_at=now,
            generator_url=None,
            silenced=False,
        ))

    # Derived: node marked offline after stop_node (NodeDown only watches node_exporter).
    offline_states = {"offline", "stopped", "down"}
    engine_label = (cluster.engine or "database").lower()
    for node in nodes:
        state_lower = str(node.state or "").lower()
        if state_lower not in offline_states:
            continue
        host = node.hostname or node.ip or str(node.id)
        title = f"Database node offline ({engine_label})"
        description = (
            f"Node {host} is marked {state_lower}. "
            "Database service was stopped or is unreachable "
            "(node_exporter may still be up, so NodeDown alone will not fire)."
        )
        active_at = node.updated_at or now
        if active_at and active_at.tzinfo is None:
            active_at = active_at.replace(tzinfo=timezone.utc)
        annotations = {
            "summary": title,
            "alertname": "DatabaseNodeOffline",
            "runbook_url": ALERT_RUNBOOKS.get("DatabaseNodeOffline", ""),
        }
        _register_alarm(ClusterAlarmModel(
            id=f"node-offline-{node.id}",
            title=title,
            severity="critical",
            category="Database",
            state="firing",
            cluster_id=cluster_id_str,
            cluster_name=cluster_name,
            hostname=host,
            labels={
                "source": "node_state",
                "alertname": "DatabaseNodeOffline",
                "component": "mysql" if "mysql" in engine_label or "maria" in engine_label or "percona" in engine_label else "system",
                "node_state": state_lower,
            },
            annotations=annotations,
            description=description,
            active_at=active_at,
            active_for_seconds=max(0, int((now - active_at).total_seconds())) if active_at else 0,
            last_updated_at=now,
            generator_url=None,
            silenced=False,
        ))

    # Derived alarms: recent backup failures within the last 24 hours.
    # Imported cloud databases use AWS automated backups, not BackupRun rows.
    recent_failed_backups = [] if is_cloud else (
        db.query(BackupRun)
        .filter(BackupRun.cluster_id == cluster.id, BackupRun.status == "failed")
        .order_by(BackupRun.started_at.desc().nullslast())
        .limit(5)
        .all()
    )

    for run in recent_failed_backups:
        run_started = run.started_at or run.completed_at
        if run_started and (now - run_started) > timedelta(hours=24):
            continue

        metadata = run.meta_data or {}
        details = metadata.get("details") or {}
        method_value = str(metadata.get("method") or details.get("method") or "pg_basebackup")
        target_host = details.get("target_host") or metadata.get("target_host")
        command = metadata.get("command") or details.get("command")
        description = metadata.get("error") or metadata.get("stderr") or metadata.get("stdout") or "Backup job reported a failure."
        hostname = None
        if isinstance(target_host, str) and target_host:
            hostname = target_host.split(":")[0]

        severity_value: Literal["critical", "warning", "info", "unknown"] = (
            "critical" if method_value.lower().startswith("pgbackrest") else "warning"
        )

        annotations = {
            "summary": f"Backup job {method_value} failed",
            "runbook_url": ALERT_RUNBOOKS.get("BackupJobFailed"),
            "backup_method": method_value,
            "backup_run_id": str(run.id),
        }
        labels = {
            "type": "backup_run_failure",
            "run_id": str(run.id),
            "method": method_value,
        }
        active_at = run.completed_at or run.started_at or now
        active_for_seconds = max(0, int((now - active_at).total_seconds()))

        failure_alarm = ClusterAlarmModel(
            id=f"backup-run-failed-{run.id}",
            title=f"Backup job failed ({method_value})",
            severity=severity_value,
            category="Backup",
            state="firing",
            cluster_id=cluster_id_str,
            cluster_name=cluster_name,
            hostname=hostname,
            labels=labels,
            annotations=annotations,
            description=description,
            active_at=active_at,
            active_for_seconds=active_for_seconds,
            last_updated_at=run.completed_at or run.started_at,
            generator_url=str(command) if command else None,
            silenced=False,
        )
        _register_alarm(failure_alarm)

    # Derived alarms: stale backups (no success in threshold)
    last_success_run = (
        db.query(BackupRun)
        .filter(BackupRun.cluster_id == cluster.id, BackupRun.status == "succeeded")
        .order_by(BackupRun.completed_at.desc().nullslast())
        .first()
    )

    threshold_hours = 24
    last_success_time = last_success_run.completed_at if last_success_run and last_success_run.completed_at else None
    stale = False
    delta_hours: Optional[float] = None
    if last_success_time:
        delta_hours = (now - last_success_time).total_seconds() / 3600.0
        stale = delta_hours > threshold_hours
    else:
        stale = True

    if stale and not is_cloud:
        severity_value: Literal["critical", "warning", "info", "unknown"]
        if delta_hours is None or delta_hours >= 48:
            severity_value = "critical"
        else:
            severity_value = "warning"

        if last_success_time:
            description = f"Last successful backup completed {int(delta_hours)} hour(s) ago."
            active_at = last_success_time
        else:
            description = "No successful backups have been recorded for this cluster."
            active_at = now

        annotations = {
            "summary": "Backups are overdue",
            "runbook_url": ALERT_RUNBOOKS.get("BackupStale"),
            "threshold_hours": str(threshold_hours),
        }
        if last_success_run:
            annotations["last_success_run_id"] = str(last_success_run.id)

        labels = {
            "type": "backup_stale",
            "threshold_hours": str(threshold_hours),
        }

        stale_alarm = ClusterAlarmModel(
            id=f"backup-stale-{cluster_id_str}",
            title="Backups are overdue",
            severity=severity_value,
            category="Backup",
            state="firing",
            cluster_id=cluster_id_str,
            cluster_name=cluster_name,
            hostname=None,
            labels=labels,
            annotations=annotations,
            description=description,
            active_at=active_at,
            active_for_seconds=max(0, int((now - active_at).total_seconds())),
            last_updated_at=active_at,
            generator_url=None,
            silenced=False,
        )
        _register_alarm(stale_alarm)

    alarms.sort(
        key=lambda item: (
            severity_order.get(item.severity, 99),
            -item.active_at.timestamp() if item.active_at else float("inf"),
        )
    )

    for key in ("critical", "warning", "info", "unknown"):
        severity_counts.setdefault(key, 0)

    return ClusterAlarmsResponse(
        cluster_id=cluster_id_str,
        cluster_name=cluster_name,
        fetched_at=datetime.now(timezone.utc),
        total=len(alarms),
        severity_counts=severity_counts,
        alarms=alarms,
    )

def _cluster_load_troubleshooting(cluster_id: str, node_ips: List[str] = None) -> List[str]:
    base = [
        f"1. On this page click **Sync Prometheus Targets** (or POST /clusters/{cluster_id}/sync-prometheus-targets) so Prometheus scrapes node_ip:9100",
        "2. On each cluster node: systemctl status node_exporter or prometheus-node-exporter; curl http://localhost:9100/metrics | head",
        "3. In Prometheus: Status → Targets → job node_exporter should list your nodes as UP",
        "4. Wait ~1 min after sync, then refresh this page",
    ]
    if node_ips:
        base.append(f"5. Expected node_exporter targets: {', '.join([f'{ip}:9100' for ip in node_ips])}")
    return base


@router.get("/{cluster_id}/cloud/activity")
async def get_cloud_activity(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Read-only RDS backup inventory and events. Does not create or delete snapshots."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") != "cloud_managed":
        raise HTTPException(status_code=400, detail="This cluster is not a managed cloud database.")
    from ..services.cloud_host_metrics import activity_for_cluster
    return await asyncio.to_thread(activity_for_cluster, cluster)


def _cloud_cluster_or_404(cluster_id: str, db: Session):
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") != "cloud_managed":
        raise HTTPException(status_code=400, detail="This cluster is not a managed cloud database.")
    return cluster


@router.post("/{cluster_id}/cloud/failover")
async def cloud_failover(
    cluster_id: str,
    body: Optional[Dict[str, Any]] = Body(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Start an Aurora failover. Does not delete the cluster."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    target = (body or {}).get("target_instance_id")
    from ..services.cloud_operations import failover
    return _queue_cloud_action(
        db,
        cluster,
        "cloud_failover",
        {"target_instance_id": target, "cloud_managed": True},
        lambda current: failover(current, target),
        "Failover started. The cluster stays in AWS. Follow it in Jobs.",
    )


def _cloud_job_log_path(job_id: str) -> str:
    default_log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs")
    log_dir = os.getenv("JOB_LOGS_DIR", default_log_dir)
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, f"job_{job_id}.log")


def _append_job_log(path: str, message: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"[{stamp}] {message}\n")


def _run_cloud_work(work, current: Cluster, log) -> Any:
    """Call a cloud action. Stop and start receive the job log so they can report progress."""
    import inspect
    parameters = inspect.signature(work).parameters
    if len(parameters) >= 2:
        return work(current, log)
    return work(current)


def _queue_cloud_action(db: Session, cluster: Cluster, job_type: str, payload: Dict[str, Any], work, message: str) -> Dict[str, Any]:
    """Record a cloud action in Jobs, then run it. The database instance is not deleted."""
    job_id = str(uuid.uuid4())
    log_path = _cloud_job_log_path(job_id)
    _append_job_log(log_path, message)
    job = Job(
        id=job_id,
        type=job_type,
        cluster_id=cluster.id,
        payload=payload,
        status="queued",
        logs_uri=f"/tasks/{job_id}/logs",
    )
    db.add(job)
    db.commit()
    cluster_id = str(cluster.id)

    def runner() -> None:
        session = SessionLocal()
        try:
            row = session.query(Job).filter(Job.id == job_id).one()
            row.status = "running"
            row.started_at = datetime.now(timezone.utc)
            session.commit()
            _append_job_log(log_path, "Running.")
            current = session.query(Cluster).filter(Cluster.id == cluster_id).one()
            result = _run_cloud_work(work, current, lambda text: _append_job_log(log_path, text))
            text = result.get("message") if isinstance(result, dict) else "Finished."
            _append_job_log(log_path, text or "Finished.")
            row = session.query(Job).filter(Job.id == job_id).one()
            row.status = "succeeded"
            row.completed_at = datetime.now(timezone.utc)
            session.commit()
        except Exception as exc:
            _append_job_log(log_path, f"Failed: {exc}")
            session.rollback()
            row = session.query(Job).filter(Job.id == job_id).one_or_none()
            if row is not None:
                row.status = "failed"
                row.error_message = str(exc)[:500]
                row.completed_at = datetime.now(timezone.utc)
                session.commit()
        finally:
            session.close()

    threading.Thread(target=runner, daemon=True).start()
    return {
        "job": {"id": job_id, "type": job_type, "status": "queued"},
        "message": message,
    }


def _run_cloud_reboot_job(job_id: str, cluster_id: str, instance_id: str, log_path: str) -> None:
    from ..services.cloud_operations import reboot

    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).one()
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one()
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()
        _append_job_log(log_path, f"Restart running for instance {instance_id}.")
        _append_job_log(log_path, "Calling RDS RebootDBInstance. The instance is not deleted.")
        result = reboot(cluster, instance_id)
        _append_job_log(log_path, result.get("message") or "AWS accepted the reboot.")
        _append_job_log(log_path, "The instance stays in AWS and becomes available again when the reboot finishes.")
        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        _append_job_log(log_path, f"Restart failed: {exc}")
        db.rollback()
        job = db.query(Job).filter(Job.id == job_id).one_or_none()
        if job is not None:
            job.status = "failed"
            job.error_message = str(exc)[:500]
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()


@router.post("/{cluster_id}/cloud/reboot")
async def cloud_reboot(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Reboot one instance that belongs to this import. Does not delete it."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    instance_id = str((body or {}).get("instance_id") or "").strip()
    if not instance_id:
        raise HTTPException(status_code=400, detail="instance_id is required")
    job_id = str(uuid.uuid4())
    log_path = _cloud_job_log_path(job_id)
    _append_job_log(log_path, f"Queued restart for instance {instance_id}.")
    job = Job(
        id=job_id,
        type="node_action:restart_node",
        cluster_id=cluster.id,
        payload={"instance_id": instance_id, "cloud_managed": True, "action": "reboot"},
        status="queued",
        logs_uri=f"/tasks/{job_id}/logs",
    )
    db.add(job)
    db.commit()
    threading.Thread(
        target=_run_cloud_reboot_job,
        args=(job_id, str(cluster.id), instance_id, log_path),
        daemon=True,
    ).start()
    return {
        "job": {"id": job_id, "type": job.type, "status": "queued"},
        "message": f"Restart started for {instance_id}.",
    }


@router.post("/{cluster_id}/cloud/stop")
async def cloud_stop(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Stop an Aurora cluster. Readers stop first. The cluster is not deleted."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import stop_aurora_cluster
    return _queue_cloud_action(
        db,
        cluster,
        "cloud_stop",
        {"cloud_managed": True, "action": "stop"},
        lambda current, log: stop_aurora_cluster(current, log=log),
        "Stop requested. The job stays running until every instance is stopped.",
    )


@router.post("/{cluster_id}/cloud/start")
async def cloud_start(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Start a stopped Aurora cluster. The cluster is not recreated."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import start_aurora_cluster
    return _queue_cloud_action(
        db,
        cluster,
        "cloud_start",
        {"cloud_managed": True, "action": "start"},
        lambda current, log: start_aurora_cluster(current, log=log),
        "Start requested. The job stays running until every instance is available.",
    )


@router.post("/{cluster_id}/cloud/snapshot")
async def cloud_snapshot(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Create a manual snapshot. Does not delete automated backups or the instance."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import create_snapshot, valid_snapshot_id
    try:
        snapshot_id = valid_snapshot_id((body or {}).get("snapshot_id") or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _queue_cloud_action(
        db,
        cluster,
        "cloud_snapshot",
        {"snapshot_id": snapshot_id, "cloud_managed": True},
        lambda current: create_snapshot(current, snapshot_id),
        f"Snapshot {snapshot_id} started. The database stays online. Follow it in Jobs.",
    )


@router.get("/{cluster_id}/cloud/snapshots")
async def cloud_snapshots(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """List manual and automated snapshots. Does not create or delete any."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import list_snapshots
    try:
        return await asyncio.to_thread(list_snapshots, cluster)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{cluster_id}/cloud/snapshots/delete")
async def cloud_delete_snapshot(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Delete one manual snapshot. The database and automated backups stay."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import delete_snapshot, valid_snapshot_id
    try:
        snapshot_id = valid_snapshot_id((body or {}).get("snapshot_id") or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _queue_cloud_action(
        db,
        cluster,
        "cloud_snapshot_delete",
        {"snapshot_id": snapshot_id, "cloud_managed": True},
        lambda current: delete_snapshot(current, snapshot_id),
        f"Delete started for snapshot {snapshot_id}. The database stays in AWS. Follow it in Jobs.",
    )


@router.post("/{cluster_id}/cloud/snapshots/copy")
async def cloud_copy_snapshot(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Copy one snapshot in the same region. The database stays online."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import copy_snapshot, valid_snapshot_id
    try:
        source_id = valid_snapshot_id((body or {}).get("source_snapshot_id") or "")
        target_id = valid_snapshot_id((body or {}).get("target_snapshot_id") or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _queue_cloud_action(
        db,
        cluster,
        "cloud_snapshot_copy",
        {"source_snapshot_id": source_id, "target_snapshot_id": target_id, "cloud_managed": True},
        lambda current: copy_snapshot(current, source_id, target_id),
        f"Copy of {source_id} started as {target_id}. Follow it in Jobs.",
    )


@router.post("/{cluster_id}/cloud/backup-settings")
async def cloud_backup_settings(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Change automated backup retention and window. The cluster is not deleted."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import update_backup_settings
    raw_days = (body or {}).get("retention_days")
    try:
        days = int(raw_days) if raw_days not in (None, "") else None
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Retention must be a whole number of days.")
    window = (body or {}).get("backup_window") or None
    try:
        return await asyncio.to_thread(update_backup_settings, cluster, days, window)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{cluster_id}/cloud/restore")
async def cloud_restore(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Restore into a new Aurora cluster. The imported cluster is not changed."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import restore_cluster, valid_db_identifier
    new_id = str((body or {}).get("new_cluster_id") or "")
    snapshot_id = (body or {}).get("snapshot_id") or None
    restore_time = (body or {}).get("restore_time") or None
    use_latest = bool((body or {}).get("use_latest"))
    try:
        valid_db_identifier(new_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _queue_cloud_action(
        db,
        cluster,
        "cloud_restore",
        {
            "new_cluster_id": new_id,
            "snapshot_id": snapshot_id,
            "restore_time": restore_time,
            "use_latest": use_latest,
            "cloud_managed": True,
        },
        lambda current: restore_cluster(current, new_id, snapshot_id, restore_time, use_latest),
        f"Restore to new cluster {new_id} started. The current cluster is not changed. Follow it in Jobs.",
    )


def _logical_spec(body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "kind": "logical_sql",
        "databases": body.get("databases") or [],
        "tables": body.get("tables") or [],
        "mode": body.get("mode") or "full",
        "compress": bool(body.get("compress", True)),
        "s3_bucket": body.get("s3_bucket") or "",
        "s3_prefix": body.get("s3_prefix") or "dbone/logical",
        "retention_days": body.get("retention_days") or 7,
    }


def _run_logical_backup_thread(cluster_id: str, spec: Dict[str, Any], plan_id: Optional[str], job_id: str, log_path: str) -> None:
    from ..services.logical_backup import execute_logical_backup

    session = SessionLocal()
    try:
        row = session.query(Job).filter(Job.id == job_id).one()
        row.status = "running"
        row.started_at = datetime.now(timezone.utc)
        session.commit()
        _append_job_log(log_path, "Reading the database and writing the SQL file.")
        cluster = session.query(Cluster).filter(Cluster.id == cluster_id).one()
        results = execute_logical_backup(session, cluster, spec, plan_id)
        for item in results:
            _append_job_log(log_path, f"{item.get('database')}: {item.get('artifact_uri') or item.get('status')}")
        row = session.query(Job).filter(Job.id == job_id).one()
        row.status = "succeeded"
        row.completed_at = datetime.now(timezone.utc)
        session.commit()
    except Exception as exc:
        _append_job_log(log_path, f"Failed: {exc}")
        logger.exception("Logical SQL backup failed for cluster %s", cluster_id)
        session.rollback()
        row = session.query(Job).filter(Job.id == job_id).one_or_none()
        if row is not None:
            row.status = "failed"
            row.error_message = str(exc)[:500]
            row.completed_at = datetime.now(timezone.utc)
            session.commit()
    finally:
        session.close()


@router.get("/{cluster_id}/cloud/logical-backups/targets")
async def cloud_logical_backup_targets(
    cluster_id: str,
    database: Optional[str] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """List databases and tables that a SQL backup can include."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.logical_backup import list_targets
    try:
        return await asyncio.to_thread(list_targets, cluster, database)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{cluster_id}/cloud/logical-backups")
async def cloud_logical_backups(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = _cloud_cluster_or_404(cluster_id, db)
    plans = []
    for plan in db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster.id).all():
        try:
            settings = json.loads(plan.encryption_policy or "{}")
        except json.JSONDecodeError:
            settings = {}
        if settings.get("kind") != "logical_sql":
            continue
        plans.append({
            "id": str(plan.id),
            "name": settings.get("name") or "SQL backup",
            "schedule": plan.schedule,
            "enabled": bool(plan.enabled),
            "next_run_at": plan.next_run_at.isoformat() if plan.next_run_at else None,
            "last_status": plan.last_status,
            "last_error": plan.last_error,
            "databases": settings.get("databases") or [],
            "tables": settings.get("tables") or [],
            "mode": settings.get("mode") or "full",
            "compress": bool(settings.get("compress", True)),
            "s3_bucket": settings.get("s3_bucket"),
            "s3_prefix": settings.get("s3_prefix"),
        })
    runs = []
    for row in (
        db.query(BackupRun)
        .filter(BackupRun.cluster_id == cluster.id)
        .order_by(BackupRun.started_at.desc())
        .limit(30)
        .all()
    ):
        meta = row.meta_data if isinstance(row.meta_data, dict) else {}
        if meta.get("kind") != "logical_sql":
            continue
        runs.append({
            "id": str(row.id),
            "status": row.status,
            "database": meta.get("database"),
            "mode": meta.get("mode"),
            "artifact_uri": row.artifact_uri,
            "size_bytes": row.size_bytes,
            "included": meta.get("included") or [],
            "skipped": meta.get("skipped") or [],
            "compressed": meta.get("compressed"),
            "error": meta.get("error"),
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        })
    return {"plans": plans, "runs": runs}


@router.post("/{cluster_id}/cloud/logical-backups")
async def cloud_logical_backup_now(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Start a manual SQL backup. The database is only read."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.logical_backup import valid_bucket, valid_database, valid_prefix, valid_table
    spec = _logical_spec(body or {})
    try:
        if not spec["databases"]:
            raise ValueError("Choose at least one database.")
        for name in spec["databases"]:
            valid_database(name)
        for name in spec["tables"]:
            valid_table(name)
        if spec["mode"] == "incremental":
            raise ValueError(
                "SQL backup is a full logical export. Incremental recovery is the Aurora continuous backup: keep a retention period, then restore to a point in time."
            )
        if spec["mode"] != "full":
            raise ValueError("Mode must be full.")
        valid_bucket(spec["s3_bucket"])
        valid_prefix(spec["s3_prefix"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job_id = str(uuid.uuid4())
    log_path = _cloud_job_log_path(job_id)
    databases = ", ".join(spec["databases"])
    _append_job_log(log_path, f"Queued SQL backup for {databases}.")
    job = Job(
        id=job_id,
        type="logical_sql_backup",
        cluster_id=cluster.id,
        payload={
            "databases": spec["databases"],
            "tables": spec["tables"],
            "mode": spec["mode"],
            "compress": spec["compress"],
            "s3_bucket": spec["s3_bucket"],
            "s3_prefix": spec["s3_prefix"],
            "cloud_managed": True,
        },
        status="queued",
        logs_uri=f"/tasks/{job_id}/logs",
    )
    db.add(job)
    db.commit()
    threading.Thread(
        target=_run_logical_backup_thread,
        args=(str(cluster.id), spec, None, job_id, log_path),
        daemon=True,
    ).start()
    return {
        "job": {"id": job_id, "type": job.type, "status": "queued"},
        "status": "queued",
        "message": "SQL backup started. Follow it in Jobs. The database is not modified.",
    }


@router.post("/{cluster_id}/cloud/logical-backups/plans")
async def cloud_logical_backup_plan(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Save a cron schedule for a SQL backup."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.logical_backup import valid_bucket, valid_database, valid_prefix, valid_table
    from ..services.schedule_utils import CronExpressionError, compute_initial_schedule, validate_cron_expression
    spec = _logical_spec(body or {})
    cron = str((body or {}).get("schedule_cron") or "").strip()
    name = str((body or {}).get("name") or "SQL backup").strip()[:80]
    try:
        validate_cron_expression(cron)
        if not spec["databases"]:
            raise ValueError("Choose at least one database.")
        for item in spec["databases"]:
            valid_database(item)
        for item in spec["tables"]:
            valid_table(item)
        if spec["mode"] == "incremental":
            raise ValueError(
                "SQL backup is a full logical export. Incremental recovery is the Aurora continuous backup: keep a retention period, then restore to a point in time."
            )
        if spec["mode"] != "full":
            raise ValueError("Mode must be full.")
        valid_bucket(spec["s3_bucket"])
        valid_prefix(spec["s3_prefix"])
        retention = int(spec["retention_days"])
        if retention < 1 or retention > 3650:
            raise ValueError("Retention must be from 1 to 3650 days.")
        spec["retention_days"] = retention
        spec["name"] = name or "SQL backup"
    except (ValueError, CronExpressionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    plan = BackupPlan(
        cluster_id=cluster.id,
        schedule=cron,
        retention=str(spec["retention_days"]),
        encryption_policy=json.dumps(spec),
        enabled=True,
        next_run_at=compute_initial_schedule(cron),
        last_status="scheduled",
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return {
        "id": str(plan.id),
        "next_run_at": plan.next_run_at.isoformat() if plan.next_run_at else None,
        "message": f"Schedule saved. The next SQL backup is {plan.next_run_at}.",
    }


@router.delete("/{cluster_id}/cloud/logical-backups/plans/{plan_id}")
async def cloud_delete_logical_backup_plan(
    cluster_id: str,
    plan_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _cloud_cluster_or_404(cluster_id, db)
    plan = db.query(BackupPlan).filter(BackupPlan.id == plan_id, BackupPlan.cluster_id == cluster.id).one_or_none()
    if plan is None:
        raise HTTPException(status_code=404, detail="Schedule not found")
    try:
        settings = json.loads(plan.encryption_policy or "{}")
    except json.JSONDecodeError:
        settings = {}
    if settings.get("kind") != "logical_sql":
        raise HTTPException(status_code=400, detail="That schedule is not a SQL backup.")
    db.delete(plan)
    db.commit()
    return {"message": "Schedule removed. Files already in S3 stay there until their retention."}


@router.get("/{cluster_id}/cloud/security")
async def cloud_security(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """TLS and encryption posture. Does not change certificates or the instance."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_sql import security_status
    return await asyncio.to_thread(security_status, cluster)


@router.get("/{cluster_id}/cloud/parameters")
async def cloud_parameters(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """List RDS parameter group values. Does not change the instance."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import list_parameters
    try:
        return await asyncio.to_thread(list_parameters, cluster)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{cluster_id}/cloud/parameters")
async def cloud_update_parameter(
    cluster_id: str,
    body: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Change one parameter. A default group is copied only after confirmation."""
    cluster = _cloud_cluster_or_404(cluster_id, db)
    from ..services.cloud_operations import update_parameter
    try:
        return await asyncio.to_thread(
            update_parameter,
            cluster,
            (body or {}).get("name") or "",
            (body or {}).get("value") or "",
            (body or {}).get("scope") or "",
            bool((body or {}).get("create_custom_group")),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{cluster_id}/metrics/cluster-load")
async def get_cluster_load_metrics(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Get cluster load metrics from Prometheus (node_exporter). Returns 200 with metrics or error/troubleshooting."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    node_ips: List[str] = []
    try:
        nodes = cluster.nodes if hasattr(cluster, "nodes") else []
        node_ips = [node.ip for node in (nodes or []) if getattr(node, "ip", None)] if nodes is not None else []
    except Exception as e:
        logger.warning(f"Could not get node IPs for cluster {cluster_id}: {e}")
        return {
            "cluster_id": cluster_id,
            "metrics": {},
            "error": f"Could not load cluster nodes: {e}",
            "troubleshooting": _cluster_load_troubleshooting(cluster_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    load_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if load_labels.get("cluster_type") == "cloud_managed":
        from ..services.cloud_host_metrics import cluster_load_metrics, snapshot_for_cluster
        primary = next(
            (node for node in (cluster.nodes or []) if (node.role or "").lower() in ("primary", "master", "writer", "leader")),
            (cluster.nodes or [None])[0],
        )
        host = (primary.hostname or primary.ip) if primary else ""
        role = (primary.role or "primary") if primary else "primary"
        snap = await asyncio.to_thread(snapshot_for_cluster, cluster, host, role)
        if snap.get("status") != "ok" or not snap.get("identity"):
            return {
                "cluster_id": cluster_id,
                "metrics": {},
                "monitoring_type": "cloudwatch",
                "warning": snap.get("message") or "CloudWatch metrics are not available.",
                "troubleshooting": [],
                "node_ips": node_ips,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        load = cluster_load_metrics(snap["identity"])
        return {
            "cluster_id": cluster_id,
            "monitoring_type": "cloudwatch",
            "aurora": bool(snap.get("aurora")),
            "metrics": load,
            "message": snap.get("message"),
            "node_ips": node_ips,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    if not node_ips:
        return {
            "cluster_id": cluster_id,
            "metrics": {},
            "warning": "No nodes found in cluster",
            "troubleshooting": _cluster_load_troubleshooting(cluster_id),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    try:
        prom_client = build_prometheus_client(cluster)
        metrics = await prom_client.get_cluster_load_metrics(cluster_id, node_ips)
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Error fetching cluster load metrics for cluster {cluster_id}: {error_msg}", exc_info=True)
        return {
            "cluster_id": cluster_id,
            "metrics": {},
            "error": error_msg,
            "troubleshooting": _cluster_load_troubleshooting(cluster_id, node_ips),
            "node_ips": node_ips,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    has_data = any(v is not None for v in (metrics or {}).values())
    if not has_data:
        return {
            "cluster_id": cluster_id,
            "metrics": metrics or {},
            "warning": "No node metrics available. Ensure node_exporter is running on cluster nodes.",
            "troubleshooting": _cluster_load_troubleshooting(cluster_id, node_ips),
            "node_ips": node_ips,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    return {
        "cluster_id": cluster_id,
        "metrics": metrics,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/{cluster_id}/observability/snapshot")
async def get_observability_snapshot(
    cluster_id: str,
    include_pending_alerts: bool = Query(True, description="Include Prometheus alerts in pending state"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Single source of truth for UI vs Prometheus: effective Prometheus URL, label filter
    strategy (cluster_id vs instance), same aggregate metrics as cluster-load, per-node
    exporter health, and firing/pending alerts filtered by cluster_id.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    nodes = cluster.nodes if getattr(cluster, "nodes", None) else []
    node_ips: List[str] = []
    node_roles: List[Optional[str]] = []
    for node in nodes or []:
        ip = getattr(node, "ip", None) or getattr(node, "hostname", None)
        if not ip:
            continue
        node_ips.append(str(ip))
        node_roles.append(getattr(node, "role", None))

    if not node_ips:
        return {
            "version": "1",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "prometheus": {"url": build_prometheus_client(cluster).base_url, "reachable": False, "error": None},
            "alignment": {
                "cluster_id": cluster_id,
                "cluster_name": cluster.name,
                "engine": cluster.engine,
                "primary_filter_strategy": "none",
                "node_metrics_filter": "",
                "description": "No nodes registered for this cluster.",
            },
            "cluster_metrics": {},
            "nodes": [],
            "alerts": {"firing": [], "pending": [], "totals": {"firing": 0, "pending": 0}},
            "warning": "No nodes found — add nodes to see Prometheus alignment.",
        }

    try:
        prom_client = build_prometheus_client(cluster)
        snapshot = await build_observability_snapshot(
            prom_client,
            cluster_id=str(cluster_id),
            cluster_name=cluster.name,
            engine=cluster.engine or "",
            node_ips=node_ips,
            node_roles=node_roles,
            include_pending_alerts=include_pending_alerts,
        )
        snapshot["cluster_id"] = cluster_id
        return snapshot
    except Exception as e:
        logger.error("observability snapshot failed for %s: %s", cluster_id, e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Observability snapshot failed: {str(e)}")


@router.get("/{cluster_id}/metrics/postgresql")
async def get_postgresql_metrics(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Get PostgreSQL metrics from Prometheus"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    pg_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if pg_labels.get("cluster_type") == "cloud_managed":
        from ..services.cloud_sql import overview
        payload = await asyncio.to_thread(overview, cluster)
        return {
            "cluster_id": cluster_id,
            "instances": payload.get("instances") or [],
            "monitoring_type": "cloudwatch",
            "message": payload.get("message"),
            "timestamp": datetime.utcnow().isoformat(),
        }

    # Get nodes with port information
    nodes = cluster.nodes if cluster.nodes else []

    # Build node info list with IP and port
    node_info_scan = []
    for node in nodes:
        labels = node.labels if isinstance(node.labels, dict) else {}
        port = labels.get("port", 5432)
        exporter_ports: List[int] = []
        for key in ("exporter_port", "postgres_exporter_port"):
            value = labels.get(key)
            try:
                if value is not None:
                    exporter_ports.append(int(value))
            except (TypeError, ValueError):
                continue
        node_info_scan.append({
            "ip": node.ip,
            "port": port,
            "instance": f"{node.ip}:{port}",
            "exporter_ports": exporter_ports,
        })
    
    # Try to get metrics from Prometheus (with port check fallback built-in)
    try:
        prom_client = build_prometheus_client(cluster)
        instances = await prom_client.get_postgresql_metrics(cluster_id, node_info_scan)
        
        # Filter to only return instances with status "running" or "warning"
        # (port check fallback should have set status to "running" if PostgreSQL is actually running)
        running_instances = [inst for inst in instances if inst.get("status") in ["running", "warning"]]
        
        if running_instances:
            return {
                "cluster_id": cluster_id,
                "instances": running_instances,
                "timestamp": datetime.utcnow().isoformat()
            }
        else:
            # If no running instances from Prometheus, return all instances (port check may have marked some as running)
            return {
                "cluster_id": cluster_id,
                "instances": instances,
                "timestamp": datetime.utcnow().isoformat()
            }
    except Exception as e:
        # If Prometheus fails completely, try port check for all nodes
        print(f"⚠️  Prometheus query failed for cluster {cluster_id}: {e}")
        print(f"   Attempting port check fallback for all nodes...")
        
        instances = []
        for node_info in node_info_scan:
            node_ip = node_info.get("ip")
            pg_port_raw = node_info.get("port", 5432)
            
            if not node_ip:
                continue
            
            # Ensure pg_port is integer
            try:
                pg_port = int(pg_port_raw) if pg_port_raw else 5432
            except (TypeError, ValueError):
                pg_port = 5432
            
            # Try port check
            print(f"   [DEBUG] Attempting port check for {node_ip}:{pg_port}")
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(2)
                result = sock.connect_ex((node_ip, pg_port))
                sock.close()
                print(f"   [DEBUG] Port check result for {node_ip}:{pg_port} = {result} (0=open, non-zero=closed/error)")
                
                if result == 0:
                    # Port is open, PostgreSQL is likely running
                    instances.append({
                        "instance": node_info.get("instance", f"{node_ip}:{pg_port}"),
                        "status": "running",
                        "tps": 0,
                        "selectPerSec": 0,
                        "insertPerSec": 0,
                        "updatePerSec": 0,
                        "deletePerSec": 0,
                        "slowQueriesPerSec": 0,
                        "connections": 0,
                        "activeConnections": 0,
                        "maxConnections": 100,
                        "cacheHitRatio": 0,
                        "uptime": 0,
                        "replicationLag": 0,
                    })
                    print(f"   ✅ PostgreSQL port {pg_port} is open on {node_ip}, marking as running")
                else:
                    print(f"   ⚠️  PostgreSQL port {pg_port} is closed on {node_ip} (connect_ex returned {result})")
            except Exception as port_error:
                print(f"   ⚠️  Could not check PostgreSQL port on {node_ip}:{pg_port}: {port_error}")
                import traceback
                traceback.print_exc()
        
        return {
            "cluster_id": cluster_id,
            "instances": instances,
            "error": f"Prometheus unavailable, using port check fallback: {str(e)}",
            "timestamp": datetime.utcnow().isoformat()
        }

@router.get("/{cluster_id}/metrics/mysql")
async def get_mysql_metrics(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Get MySQL metrics from Prometheus"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    mysql_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if mysql_labels.get("cluster_type") == "cloud_managed":
        from ..services.cloud_sql import overview
        payload = await asyncio.to_thread(overview, cluster)
        return {
            "cluster_id": cluster_id,
            "instances": payload.get("instances") or [],
            "monitoring_type": "cloudwatch",
            "message": payload.get("message"),
            "timestamp": datetime.utcnow().isoformat(),
        }

    # Get nodes with port information
    nodes = cluster.nodes if cluster.nodes else []
    _skip_roles = {"pgbouncer", "pooler", "proxysql", "haproxy", "load_balancer", "sentinel"}

    # Build node info list: port = MySQL server (3306), exporter_ports = mysqld_exporter (default 9104)
    node_info_scan = []
    for node in nodes:
        if (node.role or "").lower() in _skip_roles:
            continue
        labels = node.labels if isinstance(node.labels, dict) else {}
        port = labels.get("port", 3306)
        exporter_ports: List[int] = []
        for key in ("exporter_port", "mysql_exporter_port"):
            value = labels.get(key)
            try:
                if value is not None:
                    exporter_ports.append(int(value))
            except (TypeError, ValueError):
                continue
        if not exporter_ports:
            exporter_ports = [9104]  # default mysqld_exporter port (Prometheus scrapes this for mysql_up)
        node_info_scan.append({
            "ip": node.ip,
            "port": port,
            "instance": f"{node.ip}:{port}",
            "exporter_ports": exporter_ports,
        })
    
    # Try to get metrics from Prometheus (with port check fallback built-in)
    try:
        prom_client = build_prometheus_client(cluster)
        instances = await prom_client.get_mysql_metrics(cluster_id, node_info_scan)
        
        # Filter to only return instances with status "running" or "warning"
        running_instances = [inst for inst in instances if inst.get("status") in ["running", "warning"]]
        
        if running_instances:
            return {
                "cluster_id": cluster_id,
                "instances": running_instances,
                "timestamp": datetime.utcnow().isoformat()
            }
        else:
            return {
                "cluster_id": cluster_id,
                "instances": instances,
                "timestamp": datetime.utcnow().isoformat()
            }
    except Exception as e:
        # If Prometheus fails completely, try port check for all nodes
        print(f"⚠️  Prometheus query failed for cluster {cluster_id}: {e}")
        print(f"   Attempting port check fallback for all nodes...")
        
        instances = []
        for node_info in node_info_scan:
            node_ip = node_info.get("ip")
            mysql_port_raw = node_info.get("port", 3306)
            
            if not node_ip:
                continue
            
            try:
                mysql_port = int(mysql_port_raw) if mysql_port_raw else 3306
            except (TypeError, ValueError):
                mysql_port = 3306
            
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(2)
                result = sock.connect_ex((node_ip, mysql_port))
                sock.close()
                
                if result == 0:
                    instances.append({
                        "instance": node_info.get("instance", f"{node_ip}:{mysql_port}"),
                        "status": "running",
                        "tps": 0,
                        "selectPerSec": 0,
                        "insertPerSec": 0,
                        "updatePerSec": 0,
                        "deletePerSec": 0,
                        "slowQueriesPerSec": 0,
                        "connections": 0,
                        "activeConnections": 0,
                        "maxConnections": 100,
                        "cacheHitRatio": 0,
                        "uptime": 0,
                        "replicationLag": 0,
                    })
            except Exception as port_error:
                print(f"   ⚠️  Could not check MySQL port on {node_ip}:{mysql_port}: {port_error}")
        
        return {
            "cluster_id": cluster_id,
            "instances": instances,
            "error": f"Prometheus unavailable, using port check fallback: {str(e)}",
            "timestamp": datetime.utcnow().isoformat()
        }

# Short TTL cache for advisors — FE often polls this while navigating tabs.
_ADVISORS_CACHE: Dict[str, tuple] = {}  # cluster_id -> (expires_monotonic, AdvisorInsightsResponse)
_ADVISORS_CACHE_TTL_SEC = 20.0

# Short TTL for MySQL replication/Galera status (direct SHOW STATUS per node).
_MYSQL_REPL_STATUS_CACHE: Dict[str, tuple] = {}  # cluster_id -> (expires_monotonic, payload)
_MYSQL_REPL_STATUS_CACHE_TTL_SEC = 12.0


@router.get("/{cluster_id}/advisors", response_model=AdvisorInsightsResponse)
async def get_cluster_advisors(cluster_id: str, db: Session = Depends(get_db)) -> AdvisorInsightsResponse:
    from ..services import qan_sampler as qan
    import time as _time

    cached = _ADVISORS_CACHE.get(cluster_id)
    if cached and cached[0] > _time.monotonic():
        return cached[1]

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    generated_at = datetime.utcnow()
    nodes = cluster.nodes if cluster.nodes else []
    engine_lower = (cluster.engine or "").lower()
    family = qan._engine_family(cluster.engine)

    try:
        prom_client = build_prometheus_client(cluster)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to collect metrics for advisor insights: {exc}")

    if family == "redis":
        recommendations, severity_counts = await _generate_redis_advisor_recommendations(cluster, prom_client)
    elif family == "mongodb":
        recommendations, severity_counts = await _generate_mongodb_advisor_recommendations(cluster, prom_client)
    elif family == "clickhouse":
        recommendations, severity_counts = await _generate_clickhouse_advisor_recommendations(cluster, prom_client)
    else:
        # PostgreSQL / MySQL / unknown relational
        labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
        is_cloud = labels.get("cluster_type") == "cloud_managed"

        if is_cloud and family in ("postgres", "mysql"):
            # Aurora/RDS: use CloudWatch + live SQL. postgres_exporter scrapes are usually absent
            # and previously defaulted cacheHitRatio to 0 → false critical advisors.
            instances = _cloud_advisor_instances(cluster)
            recommendations, severity_counts = _generate_advisor_recommendations(cluster, instances)
        elif not nodes:
            recommendations, severity_counts = _generate_advisor_recommendations(cluster, [])
        else:
            node_info_list: List[Dict[str, Any]] = []
            for node in nodes:
                node_role = (node.role or "").lower()
                if node_role in ["pgbouncer", "pooler", "proxysql", "haproxy", "load_balancer", "sentinel"]:
                    continue

                node_labels = node.labels if isinstance(node.labels, dict) else {}
                if engine_lower in ("mysql", "mariadb", "percona") or family == "mysql":
                    default_port = 3306
                else:
                    default_port = 5432

                db_port = node_labels.get("port", default_port)
                node_info_list.append(
                    {
                        "ip": node.ip,
                        "port": db_port,
                        "instance": f"{node.ip}:{db_port}",
                    }
                )

            try:
                if engine_lower in ("mysql", "mariadb", "percona") or family == "mysql":
                    instances = await prom_client.get_mysql_metrics(cluster_id, node_info_list)
                else:
                    instances = await prom_client.get_postgresql_metrics(cluster_id, node_info_list)
            except Exception as exc:
                raise HTTPException(
                    status_code=502,
                    detail=f"Failed to collect metrics for advisor insights: {exc}",
                )

            recommendations, severity_counts = _generate_advisor_recommendations(cluster, instances)

    await _append_infra_advisor_recommendations(cluster, recommendations, severity_counts)
    _append_qan_advisor_recommendations(cluster, db, recommendations, severity_counts)
    for key in ("critical", "warning", "info"):
        severity_counts.setdefault(key, 0)

    response = AdvisorInsightsResponse(
        cluster_id=cluster_id,
        generated_at=generated_at,
        total=len(recommendations),
        severity_counts=severity_counts,
        recommendations=recommendations,
    )
    _ADVISORS_CACHE[cluster_id] = (_time.monotonic() + _ADVISORS_CACHE_TTL_SEC, response)
    return response

@router.get("/{cluster_id}/metrics/postgresql/top-queries")
async def get_postgresql_top_queries(
    cluster_id: str,
    limit: int = 25,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Fetch top PostgreSQL queries using pg_stat_statements directly from the cluster."""
    from ..models import Node
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    if not cluster.engine or "postgres" not in cluster.engine.lower():
        raise HTTPException(status_code=400, detail="Top queries are only available for PostgreSQL clusters")

    # Eager load nodes for endpoint extraction
    cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()

    host, port = _extract_primary_endpoint(cluster)
    if not host:
        import logging
        logger = logging.getLogger(__name__)
        logger.warning(f"Could not extract endpoint for cluster {cluster_id}: endpoints={cluster.endpoints}, nodes_count={len(cluster.nodes) if hasattr(cluster, 'nodes') and cluster.nodes else 0}")
        raise HTTPException(
            status_code=400,
            detail="No read/write endpoint available for this cluster. Ensure endpoints are configured or nodes are registered.",
        )

    username, password, database_name = _resolve_postgres_credentials(cluster, db)
    if not password and isinstance(cluster.labels, dict) and cluster.labels.get("cluster_type") == "cloud_managed":
        raise HTTPException(status_code=400, detail="Database password is not in Vault.")
    effective_port = port or 5432
    
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"Attempting to fetch top queries from {host}:{effective_port} as {username}")

    try:
        queries = await _fetch_top_queries(host, effective_port, username, password, database_name, limit)
    except PgStatStatementsNotAvailable as exc:
        logger.warning(f"pg_stat_statements not available for cluster {cluster_id}: {exc}")
        raise HTTPException(
            status_code=428,
            detail=f"pg_stat_statements is not available: {exc}. Ensure shared_preload_libraries includes pg_stat_statements and restart the cluster.",
        )
    except PsycopgOperationalError as exc:
        error_message = str(exc)
        logger.error(f"Failed to connect to PostgreSQL at {host}:{effective_port} for cluster {cluster_id}: {error_message}")
        if "pg_stat_statements must be loaded via shared_preload_libraries" in error_message:
            raise HTTPException(
                status_code=428,
                detail=(
                    "pg_stat_statements must be loaded via shared_preload_libraries. "
                    "Apply the updated Ansible role and restart PostgreSQL on all nodes."
                ),
            )
        raise HTTPException(
            status_code=502,
            detail=f"Failed to connect to PostgreSQL at {host}:{effective_port}: {error_message}",
        )
    except Exception as exc:
        logger.exception(f"Unexpected error fetching top queries for cluster {cluster_id}: {exc}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch top queries: {exc}")

    return {
        "cluster_id": cluster_id,
        "generated_at": datetime.utcnow().isoformat(),
        "limit": max(1, min(limit, 100)),
        "queries": queries,
    }

@router.get("/{cluster_id}/metrics/postgresql/query-outliers")
async def get_postgresql_query_outliers(
    cluster_id: str,
    min_samples: int = OUTLIER_MIN_DELTA_CALLS,
    sigma_threshold: float = OUTLIER_SIGMA_THRESHOLD,
    limit: int = OUTLIER_MAX_STATEMENTS,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    from ..models import Node
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    if not cluster.engine or "postgres" not in cluster.engine.lower():
        raise HTTPException(status_code=400, detail="Query outliers are only available for PostgreSQL clusters")

    # Eager load nodes for endpoint extraction
    cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()

    host, port = _extract_primary_endpoint(cluster)
    if not host:
        import logging
        logger = logging.getLogger(__name__)
        logger.warning(f"Could not extract endpoint for cluster {cluster_id}: endpoints={cluster.endpoints}, nodes_count={len(cluster.nodes) if hasattr(cluster, 'nodes') and cluster.nodes else 0}")
        raise HTTPException(
            status_code=400,
            detail="No read/write endpoint available for this cluster. Ensure endpoints are configured or nodes are registered.",
        )

    username, password, database_name = _resolve_postgres_credentials(cluster, db)
    if not password and isinstance(cluster.labels, dict) and cluster.labels.get("cluster_type") == "cloud_managed":
        raise HTTPException(status_code=400, detail="Database password is not in Vault.")
    effective_port = port or 5432
    
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"Attempting to fetch query outliers from {host}:{effective_port} as {username}")

    min_samples = max(10, min_samples)
    sigma_threshold = max(0.1, sigma_threshold)
    limit = max(50, min(limit, OUTLIER_MAX_STATEMENTS))

    try:
        snapshot = await _fetch_pg_statements_snapshot(host, effective_port, username, password, database_name, limit)
    except PgStatStatementsNotAvailable as exc:
        logger.warning(f"pg_stat_statements not available for cluster {cluster_id}: {exc}")
        raise HTTPException(
            status_code=428,
            detail=f"pg_stat_statements is not available: {exc}. Ensure shared_preload_libraries includes pg_stat_statements and restart the cluster.",
        )
    except PsycopgOperationalError as exc:
        error_message = str(exc)
        logger.error(f"Failed to connect to PostgreSQL at {host}:{effective_port} for cluster {cluster_id}: {error_message}")
        raise HTTPException(
            status_code=502,
            detail=f"Failed to connect to PostgreSQL at {host}:{effective_port}: {error_message}",
        )
    except Exception as exc:
        logger.exception(f"Unexpected error fetching query outliers for cluster {cluster_id}: {exc}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch pg_stat_statements snapshot: {exc}")

    captured_at = datetime.utcnow()
    outliers = _update_query_baselines_and_detect_outliers(
        db=db,
        cluster_id=cluster_id,
        snapshot=snapshot,
        captured_at=captured_at,
        min_delta_calls=min_samples,
        sigma_threshold=sigma_threshold,
    )

    return {
        "cluster_id": cluster_id,
        "generated_at": captured_at.isoformat(),
        "min_samples": min_samples,
        "sigma_threshold": sigma_threshold,
        "outliers": outliers,
    }


async def _fetch_mysql_statements_snapshot(
    host: str,
    port: Optional[int],
    username: str,
    password: str,
    database_name: str,
    limit: int,
) -> List[Dict[str, Any]]:
    """Fetch MySQL query statistics snapshot from performance_schema for outlier detection."""
    import pymysql
    port = int(port or 3306)
    limit = max(1, min(limit, OUTLIER_MAX_STATEMENTS))
    
    def _query() -> List[Dict[str, Any]]:
        try:
            conn = pymysql.connect(
                host=host,
                port=port,
                user=username,
                password=password,
                database=database_name,
                connect_timeout=10,
                read_timeout=30,
                write_timeout=30,
                cursorclass=pymysql.cursors.DictCursor
            )
            
            try:
                with conn.cursor() as cur:
                    # Check if performance_schema is enabled
                    cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
                    perf_schema = cur.fetchone()
                    if not perf_schema or perf_schema.get('Value', '').upper() != 'ON':
                        raise HTTPException(
                            status_code=428,
                            detail="performance_schema is not enabled. Please enable it in MySQL configuration."
                        )
                    
                    # Get MySQL version to determine available columns
                    cur.execute("SELECT VERSION() as version")
                    version_row = cur.fetchone()
                    mysql_version = version_row.get('version', '') if version_row else ''
                    has_stddev = True
                    
                    # Check if STDDEV_TIMER_WAIT is available (MySQL 8.0.3+)
                    if mysql_version:
                        try:
                            version_parts = mysql_version.split('.')
                            major = int(version_parts[0]) if version_parts else 0
                            minor = int(version_parts[1]) if len(version_parts) > 1 else 0
                            patch = int(version_parts[2].split('-')[0]) if len(version_parts) > 2 and '-' in version_parts[2] else 0
                            if major < 8 or (major == 8 and minor == 0 and patch < 3):
                                has_stddev = False
                        except (ValueError, IndexError):
                            # If version parsing fails, try query and catch error
                            has_stddev = True
                    
                    # Build query - use digest_text as queryid equivalent
                    # Note: 'rows' and 'database' are reserved keywords, use aliases
                    # Try with STDDEV first, if it fails, fallback to query without it
                    rows = []
                    if has_stddev:
                        try:
                            query = """
                                SELECT 
                                    DIGEST_TEXT as query,
                                    DIGEST as queryid,
                                    COUNT_STAR as calls,
                                    SUM_TIMER_WAIT / 1000000000000 as total_exec_time,
                                    AVG_TIMER_WAIT / 1000000000000 as mean_exec_time,
                                    MIN_TIMER_WAIT / 1000000000000 as min_exec_time,
                                    MAX_TIMER_WAIT / 1000000000000 as max_exec_time,
                                    STDDEV_TIMER_WAIT / 1000000000000 as stddev_exec_time,
                                    SUM_ROWS_EXAMINED as rows_count,
                                    SCHEMA_NAME as db_name
                                FROM performance_schema.events_statements_summary_by_digest
                                WHERE DIGEST_TEXT IS NOT NULL
                                AND DIGEST_TEXT != ''
                                AND COUNT_STAR > 0
                                ORDER BY AVG_TIMER_WAIT DESC
                                LIMIT %s
                            """
                            cur.execute(query, (limit,))
                            rows = cur.fetchall()
                        except pymysql.Error as stddev_err:
                            error_code = getattr(stddev_err, 'args', [0])[0] if hasattr(stddev_err, 'args') and stddev_err.args else None
                            if error_code == 1054:  # Unknown column
                                logger.warning(f"STDDEV_TIMER_WAIT not available, using query without stddev")
                                has_stddev = False
                            else:
                                raise
                    
                    if not rows and not has_stddev:
                        query = """
                            SELECT 
                                DIGEST_TEXT as query,
                                DIGEST as queryid,
                                COUNT_STAR as calls,
                                SUM_TIMER_WAIT / 1000000000000 as total_exec_time,
                                AVG_TIMER_WAIT / 1000000000000 as mean_exec_time,
                                MIN_TIMER_WAIT / 1000000000000 as min_exec_time,
                                MAX_TIMER_WAIT / 1000000000000 as max_exec_time,
                                NULL as stddev_exec_time,
                                SUM_ROWS_EXAMINED as rows_count,
                                SCHEMA_NAME as db_name
                            FROM performance_schema.events_statements_summary_by_digest
                            WHERE DIGEST_TEXT IS NOT NULL
                            AND DIGEST_TEXT != ''
                            AND COUNT_STAR > 0
                            ORDER BY AVG_TIMER_WAIT DESC
                            LIMIT %s
                        """
                        cur.execute(query, (limit,))
                        rows = cur.fetchall()
                    
            finally:
                conn.close()
        except pymysql.Error as e:
            error_code = getattr(e, 'args', [0])[0] if hasattr(e, 'args') and e.args else None
            error_msg = str(e)
            logger.error(f"MySQL error fetching query statistics: {error_msg} (code: {error_code})")
            raise HTTPException(status_code=500, detail=f"Failed to fetch MySQL query statistics: {error_msg}")
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Unexpected error fetching MySQL query statistics: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Failed to fetch MySQL query statistics: {str(e)}")
        
        results: List[Dict[str, Any]] = []
        for row in rows:
            # Use digest as queryid (hash of query)
            queryid = row.get("queryid") or row.get("DIGEST")
            if not queryid:
                # Generate hash from query text if digest not available
                import hashlib
                query_text = row.get("query") or row.get("DIGEST_TEXT") or ""
                queryid = hashlib.md5(query_text.encode()).hexdigest() if query_text else None
            
            results.append(
                {
                    "queryid": str(queryid) if queryid else None,
                    "calls": float(row.get("calls") or row.get("COUNT_STAR") or 0.0),
                    "total_exec_time": float(row.get("total_exec_time") or 0.0),
                    "mean_exec_time": float(row.get("mean_exec_time") or 0.0),
                    "min_exec_time": float(row.get("min_exec_time") or 0.0),
                    "max_exec_time": float(row.get("max_exec_time") or 0.0),
                    "stddev_exec_time": float(row.get("stddev_exec_time") or 0.0) if row.get("stddev_exec_time") is not None else None,
                    "rows": float(row.get("rows_count") or row.get("SUM_ROWS_EXAMINED") or 0.0),
                    "wal_bytes": 0.0,  # MySQL doesn't have WAL bytes
                    "query": row.get("query") or row.get("DIGEST_TEXT") or "",
                    "database": row.get("db_name") or row.get("SCHEMA_NAME") or database_name,
                }
            )
        
        return results
    
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _query)


@router.get("/{cluster_id}/metrics/mysql/query-outliers")
async def get_mysql_query_outliers(
    cluster_id: str,
    min_samples: int = OUTLIER_MIN_DELTA_CALLS,
    sigma_threshold: float = OUTLIER_SIGMA_THRESHOLD,
    limit: int = OUTLIER_MAX_STATEMENTS,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get MySQL query outliers using performance_schema."""
    from ..models import Node
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    engine_lower = (cluster.engine or "").lower()
    if engine_lower not in ("mysql", "mariadb", "percona"):
        raise HTTPException(status_code=400, detail="Query outliers are only available for MySQL clusters")

    # Eager load nodes for endpoint extraction
    cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()

    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"])
    ).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No primary node found")

    # Get connection string off the event loop (Vault + optional label reads)
    from ..services.connection_manager import get_cluster_connection_string
    from urllib.parse import urlparse, unquote_plus

    conn_string = await asyncio.to_thread(
        get_cluster_connection_string, cluster, primary_node, "mysql", None, True
    )
    if not conn_string:
        conn_string = await asyncio.to_thread(
            get_cluster_connection_string, cluster, primary_node, "mysql", None, False
        )

    if not conn_string:
        raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")

    parsed = urlparse(conn_string.replace("mysql+pymysql://", "mysql://"))
    mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
    mysql_port = parsed.port or 3306
    mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
    mysql_password = unquote_plus(parsed.password) if parsed.password else ""
    mysql_database = (parsed.path or "").lstrip("/") or "mysql"

    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"Attempting to fetch MySQL query outliers from {mysql_host}:{mysql_port} as {mysql_user}")

    min_samples = max(10, min_samples)
    sigma_threshold = max(0.1, sigma_threshold)
    limit = max(50, min(limit, OUTLIER_MAX_STATEMENTS))

    try:
        snapshot = await _fetch_mysql_statements_snapshot(
            mysql_host, mysql_port, mysql_user, mysql_password, mysql_database, limit
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(f"Unexpected error fetching MySQL query outliers for cluster {cluster_id}: {exc}")
        raise HTTPException(status_code=500, detail=f"Failed to fetch MySQL query statistics snapshot: {exc}")

    captured_at = datetime.utcnow()
    outliers = _update_query_baselines_and_detect_outliers(
        db=db,
        cluster_id=cluster_id,
        snapshot=snapshot,
        captured_at=captured_at,
        min_delta_calls=min_samples,
        sigma_threshold=sigma_threshold,
    )

    return {
        "cluster_id": cluster_id,
        "generated_at": captured_at.isoformat(),
        "min_samples": min_samples,
        "sigma_threshold": sigma_threshold,
        "outliers": outliers,
    }


@router.get("/{cluster_id}/schema-analyzer", response_model=SchemaAnalyzerResponse)
async def get_schema_analyzer(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> SchemaAnalyzerResponse:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")

    if not is_postgres and not is_mysql:
        raise HTTPException(
            status_code=400,
            detail="Schema analyzer insights are available only for PostgreSQL and MySQL clusters.",
        )

    # Get primary node
    from ..models import Node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"])
    ).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No primary node found")

    # Get connection string
    from ..services.connection_manager import get_cluster_connection_string
    from urllib.parse import urlparse, unquote_plus

    if is_mysql:
        conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=True)
        if not conn_string:
            conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
        
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")
        
        parsed = urlparse(conn_string)
        mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
        mysql_port = parsed.port or 3306
        mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
        mysql_password = unquote_plus(parsed.password) if parsed.password else ""
        mysql_database = parsed.path.lstrip("/") or "mysql"
        
        try:
            tables_rows, index_rows = await _fetch_mysql_schema_metadata(
                mysql_host, mysql_port, mysql_user, mysql_password, mysql_database
            )
        except Exception as exc:
            logger.error(f"Error fetching MySQL schema metadata: {exc}", exc_info=True)
            raise HTTPException(
                status_code=502,
                detail=f"Failed to connect to MySQL at {mysql_host}:{mysql_port}: {exc}",
            )
        database_name = mysql_database
    else:
        host, port = _extract_primary_endpoint(cluster)
        if not host:
            raise HTTPException(
                status_code=400,
                detail="No read/write endpoint available for this cluster. Ensure endpoints are configured.",
            )

        username, password, database_name = _resolve_postgres_credentials(cluster, db)
        if not password and isinstance(cluster.labels, dict) and cluster.labels.get("cluster_type") == "cloud_managed":
            raise HTTPException(status_code=400, detail="Database password is not in Vault.")

        try:
            tables_rows, index_rows = await _fetch_schema_metadata(host, port, username, password, database_name)
        except PsycopgOperationalError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"Failed to connect to PostgreSQL at {host}:{port or 5432}: {exc}",
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to collect schema metadata: {exc}")

    tables_without_pk: List[TableWithoutPrimaryKeyModel] = []
    for row in tables_rows:
        database_value = str(row.get("database_name") or database_name)
        schema_value = str(row.get("schema_name") or "")
        table_value = str(row.get("table_name") or "")

        row_estimate_raw = row.get("row_estimate")
        total_bytes_raw = row.get("total_bytes")

        row_estimate = None
        if row_estimate_raw is not None:
            try:
                row_estimate = int(row_estimate_raw)
            except (TypeError, ValueError):
                row_estimate = None

        total_bytes = None
        if total_bytes_raw is not None:
            try:
                total_bytes = int(total_bytes_raw)
            except (TypeError, ValueError):
                total_bytes = None

        tables_without_pk.append(
            TableWithoutPrimaryKeyModel(
                database=database_value,
                schema_name=schema_value,
                table=table_value,
                row_estimate=row_estimate,
                total_bytes=total_bytes,
            )
        )

    redundant_index_rows = _detect_redundant_indexes(index_rows)
    redundant_indexes: List[RedundantIndexInsightModel] = []
    for item in redundant_index_rows:
        redundant_indexes.append(
            RedundantIndexInsightModel(
                database=item.get("database") or database_name,
                schema_name=item.get("schema") or "",
                table=item.get("table") or "",
                redundant_index=item.get("redundant_index") or "",
                redundant_columns=[str(col) for col in item.get("redundant_columns") or []],
                covering_index=item.get("covering_index") or "",
                covering_columns=[str(col) for col in item.get("covering_columns") or []],
                recommendation=item.get("recommendation") or "",
                redundant_index_size_bytes=(
                    int(item["redundant_index_size_bytes"])
                    if item.get("redundant_index_size_bytes") not in (None, "")
                    else None
                ),
                covering_index_size_bytes=(
                    int(item["covering_index_size_bytes"])
                    if item.get("covering_index_size_bytes") not in (None, "")
                    else None
                ),
                redundant_index_scans=(
                    int(item["redundant_index_scans"])
                    if item.get("redundant_index_scans") not in (None, "")
                    else None
                ),
                covering_index_scans=(
                    int(item["covering_index_scans"])
                    if item.get("covering_index_scans") not in (None, "")
                    else None
                ),
            )
        )

    generated_at = datetime.utcnow()
    return SchemaAnalyzerResponse(
        cluster_id=cluster_id,
        generated_at=generated_at,
        tables_without_primary_keys=tables_without_pk,
        redundant_indexes=redundant_indexes,
    )


@router.get("/{cluster_id}/metrics/nodes")
async def get_node_metrics(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Get node-level metrics (CPU, memory, disk) from Prometheus"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    metric_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if metric_labels.get("cluster_type") == "cloud_managed":
        from ..services.cloud_host_metrics import node_usage, snapshot_for_cluster
        nodes_out: Dict[str, Any] = {}
        for node in cluster.nodes or []:
            if not node.ip:
                continue
            snap = await asyncio.to_thread(
                snapshot_for_cluster, cluster, node.hostname or node.ip, node.role or ""
            )
            usage: Dict[str, Any] = {}
            if snap.get("status") == "ok" and snap.get("identity"):
                usage = node_usage(snap["identity"], node.hostname or node.ip, node.role or "")
            cpu = usage.get("cpu_used")
            memory = usage.get("memory_used")
            disk = usage.get("disk_used")
            nodes_out[node.ip] = {
                "cpuUsage": None if cpu is None else round(float(cpu), 1),
                "memoryUsage": None if memory is None else round(float(memory), 1),
                "diskUsage": None if disk is None else round(float(disk), 1),
                "hasData": any(value is not None for value in (cpu, memory, disk)),
                "monitoring_type": "cloudwatch",
                "message": snap.get("message"),
            }
        return {
            "cluster_id": cluster_id,
            "nodes": nodes_out,
            "monitoring_type": "cloudwatch",
            "timestamp": datetime.utcnow().isoformat(),
        }
    
    # Collect all node IPs: from cluster.nodes and external nodes (HAProxy, PgBouncer)
    node_ips_to_fetch = set()
    
    # Add nodes from database
    if cluster.nodes:
        for node in cluster.nodes:
            if node.ip:
                node_ips_to_fetch.add(node.ip)
    
    # Add external HAProxy nodes from cluster.endpoints
    if cluster.endpoints and isinstance(cluster.endpoints, dict):
        for key in ["load_balancer", "internal_lb", "external_lb"]:
            endpoint = cluster.endpoints.get(key)
            if endpoint and ":" in endpoint:
                haproxy_ip = endpoint.split(":")[0]
                # Only add if not already in cluster.nodes
                if haproxy_ip not in [n.ip for n in (cluster.nodes or []) if n.ip]:
                    node_ips_to_fetch.add(haproxy_ip)
    
    # Add external PgBouncer nodes from cluster.labels
    if cluster.labels and isinstance(cluster.labels, dict):
        pgbouncer_info = cluster.labels.get("pgbouncer", {})
        if isinstance(pgbouncer_info, dict) and pgbouncer_info.get("external_node"):
            pgbouncer_ip = pgbouncer_info.get("node_ip")
            if pgbouncer_ip:
                node_ips_to_fetch.add(pgbouncer_ip)
    
    if not node_ips_to_fetch:
        return {
            "cluster_id": cluster_id,
            "nodes": {},
            "timestamp": datetime.utcnow().isoformat()
        }
    
    try:
        prom_client = build_prometheus_client(cluster)
        node_metrics = {}
        # Resolve DB port for fallback (when Prometheus unreachable): from first node labels or engine default
        db_port_fallback = None
        if cluster.nodes:
            first_node = cluster.nodes[0]
            if getattr(first_node, "labels", None) and isinstance(first_node.labels, dict):
                lb = first_node.labels
                db_port_fallback = (
                    lb.get("clickhouse_http_port") or lb.get("server_port") or lb.get("port")
                )
                if db_port_fallback is not None:
                    try:
                        db_port_fallback = int(db_port_fallback)
                    except (TypeError, ValueError):
                        db_port_fallback = None
        engine_key = (cluster.engine or "").lower()
        # Fetch metrics for each node (both database nodes and external nodes)
        for node_ip in node_ips_to_fetch:
            metrics = await prom_client.get_node_metrics(
                node_ip, engine=engine_key or None, db_port=db_port_fallback
            )
            node_metrics[node_ip] = metrics
        
        return {
            "cluster_id": cluster_id,
            "nodes": node_metrics,
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        # Return empty metrics jika Prometheus tidak tersedia
        return {
            "cluster_id": cluster_id,
            "nodes": {},
            "error": str(e),
            "timestamp": datetime.utcnow().isoformat()
        }


@router.get("/{cluster_id}/metrics/nodes-timeseries")
async def get_nodes_timeseries_batch(
    cluster_id: str,
    metric_type: str,
    hours: Optional[float] = 1.0,
    step: Optional[str] = "1m",
    ips: Optional[str] = Query(None, description="Comma-separated node IPs (default: all cluster nodes)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Batch node timeseries for one metric — collapses N FE fan-out calls into one."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    valid_node_ips: set = set()
    if cluster.nodes:
        for node in cluster.nodes:
            if node.ip:
                valid_node_ips.add(node.ip)
    if cluster.endpoints and isinstance(cluster.endpoints, dict):
        for key in ("load_balancer", "internal_lb", "external_lb"):
            endpoint = cluster.endpoints.get(key)
            if endpoint and ":" in endpoint:
                valid_node_ips.add(endpoint.split(":")[0])
    if cluster.labels and isinstance(cluster.labels, dict):
        pgbouncer_info = cluster.labels.get("pgbouncer", {})
        if isinstance(pgbouncer_info, dict) and pgbouncer_info.get("external_node"):
            pgbouncer_ip = pgbouncer_info.get("node_ip")
            if pgbouncer_ip:
                valid_node_ips.add(pgbouncer_ip)

    requested = [ip.strip() for ip in (ips or "").split(",") if ip.strip()] if ips else sorted(valid_node_ips)
    target_ips = [ip for ip in requested if ip in valid_node_ips]
    if not target_ips:
        return {"cluster_id": cluster_id, "metric_type": metric_type, "nodes": {}}

    duration = timedelta(hours=hours or 1.0)
    step_text = step or "1m"
    prom_client = build_prometheus_client(cluster)

    async def _one(ip: str) -> tuple:
        try:
            series_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
            if series_labels.get("cluster_type") == "cloud_managed":
                node = next((item for item in (cluster.nodes or []) if item.ip == ip), None)
                if node is None:
                    return ip, {"error": "node not found", "data": None}
                end = datetime.now(timezone.utc)
                start = end - duration
                step_seconds = 60
                if step_text.endswith("m"):
                    step_seconds = int(step_text[:-1]) * 60
                elif step_text.endswith("h"):
                    step_seconds = int(step_text[:-1]) * 3600
                elif step_text.endswith("s"):
                    step_seconds = int(step_text[:-1])
                elif step_text.isdigit():
                    step_seconds = int(step_text)
                from ..services.cloud_host_metrics import timeseries_for_node
                payload = await asyncio.to_thread(
                    timeseries_for_node, cluster, node, metric_type, start, end, step_seconds
                )
                return ip, payload
            payload = await prom_client.get_node_timeseries(
                node_ip=ip,
                metric_type=metric_type,
                duration=duration,
                step=step_text,
                cluster_id=cluster_id,
            )
            return ip, payload
        except Exception as exc:
            return ip, {"error": str(exc), "metric_type": metric_type, "node_ip": ip, "data": None}

    pairs = await asyncio.gather(*[_one(ip) for ip in target_ips])
    return {
        "cluster_id": cluster_id,
        "metric_type": metric_type,
        "nodes": {ip: payload for ip, payload in pairs},
    }


@router.get("/{cluster_id}/metrics/nodes/{node_ip}/timeseries")
async def get_node_timeseries(
    cluster_id: str,
    node_ip: str,
    metric_type: str,
    hours: Optional[float] = 1.0,
    step: Optional[str] = "1m",
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get time series data for a specific node metric"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Collect all valid node IPs (database nodes + external nodes like HAProxy/PgBouncer)
    valid_node_ips = set()
    
    # Add nodes from database
    if cluster.nodes:
        for node in cluster.nodes:
            if node.ip:
                valid_node_ips.add(node.ip)
    
    # Add external HAProxy nodes from cluster.endpoints
    if cluster.endpoints and isinstance(cluster.endpoints, dict):
        for key in ["load_balancer", "internal_lb", "external_lb"]:
            endpoint = cluster.endpoints.get(key)
            if endpoint and ":" in endpoint:
                haproxy_ip = endpoint.split(":")[0]
                valid_node_ips.add(haproxy_ip)
    
    # Add external PgBouncer nodes from cluster.labels
    if cluster.labels and isinstance(cluster.labels, dict):
        pgbouncer_info = cluster.labels.get("pgbouncer", {})
        if isinstance(pgbouncer_info, dict) and pgbouncer_info.get("external_node"):
            pgbouncer_ip = pgbouncer_info.get("node_ip")
            if pgbouncer_ip:
                valid_node_ips.add(pgbouncer_ip)
    
    # Validate node IP
    if node_ip not in valid_node_ips:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found in cluster")

    series_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if series_labels.get("cluster_type") == "cloud_managed":
        node = next((item for item in (cluster.nodes or []) if item.ip == node_ip), None)
        if node is None:
            raise HTTPException(status_code=404, detail=f"Node {node_ip} not found in cluster")
        end = datetime.now(timezone.utc)
        start = end - timedelta(hours=hours or 1.0)
        step_text = step or "1m"
        step_seconds = 60
        if step_text.endswith("m"):
            step_seconds = int(step_text[:-1]) * 60
        elif step_text.endswith("h"):
            step_seconds = int(step_text[:-1]) * 3600
        elif step_text.endswith("s"):
            step_seconds = int(step_text[:-1])
        elif step_text.isdigit():
            step_seconds = int(step_text)
        from ..services.cloud_host_metrics import timeseries_for_node
        return await asyncio.to_thread(
            timeseries_for_node, cluster, node, metric_type, start, end, step_seconds
        )
    
    try:
        prom_client = build_prometheus_client(cluster)
        duration = timedelta(hours=hours or 1.0)
        
        result = await prom_client.get_node_timeseries(
            node_ip=node_ip,
            metric_type=metric_type,
            duration=duration,
            step=step or "1m",
            cluster_id=cluster_id,  # Pass cluster_id for MySQL metrics
        )
        
        return result
    except Exception as e:
        return {
            "error": str(e),
            "metric_type": metric_type,
            "node_ip": node_ip,
            "data": None,
        }


@router.get("/{cluster_id}/metrics/redis")
async def get_redis_metrics(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get Redis metrics for all nodes in the cluster"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a Redis cluster
    engine_lower = (cluster.engine or "").lower()
    is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
    
    if not is_redis:
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    # Get all node IPs
    node_ips = [n.ip for n in (cluster.nodes or []) if n.ip]
    
    if not node_ips:
        return {
            "cluster_id": cluster_id,
            "nodes": {},
            "timestamp": datetime.utcnow().isoformat(),
        }
    
    try:
        prom_client = build_prometheus_client(cluster)
        redis_metrics = {}
        
        # Get Redis port from cluster labels or node labels
        default_redis_port = 6379
        if cluster.labels and isinstance(cluster.labels, dict):
            default_redis_port = cluster.labels.get("redis_port", default_redis_port)
        
        # Fetch metrics for each node
        for node_ip in node_ips:
            # Get Redis port from node labels if available
            node = next((n for n in (cluster.nodes or []) if n.ip == node_ip), None)
            redis_port = default_redis_port
            if node and node.labels and isinstance(node.labels, dict):
                redis_port = node.labels.get("redis_port", default_redis_port)
            
            try:
                metrics = await prom_client.get_redis_metrics(node_ip=node_ip, redis_port=redis_port)
                redis_metrics[node_ip] = metrics
            except Exception as node_error:
                print(f"Error fetching Redis metrics for node {node_ip}: {node_error}")
                redis_metrics[node_ip] = {
                    "error": str(node_error),
                    "hasData": False,
                }
        
        # Check if any node has data
        nodes_with_data = sum(1 for m in redis_metrics.values() if m.get("hasData", False))
        total_nodes = len(redis_metrics)
        
        # If no nodes have data, provide helpful error message
        if nodes_with_data == 0 and total_nodes > 0:
            error_details = []
            for node_ip, metrics in redis_metrics.items():
                if metrics.get("debug"):
                    debug_info = metrics["debug"]
                    if isinstance(debug_info, list):
                        error_details.extend(debug_info)
                    else:
                        error_details.append(str(debug_info))
                elif metrics.get("error"):
                    error_details.append(f"{node_ip}: {metrics['error']}")
            
            # Add troubleshooting steps
            troubleshooting = [
                "1. Sync Prometheus service discovery: POST /clusters/{cluster_id}/sync-prometheus-targets",
                "2. Wait 30-60 seconds for Prometheus to refresh service discovery",
                "3. Verify redis_exporter is running on nodes: systemctl status redis_exporter",
                "4. Verify node_exporter is running on nodes: systemctl status prometheus-node-exporter",
                "5. Check Prometheus targets page to verify exporters are UP",
            ]
            
            return {
                "cluster_id": cluster_id,
                "nodes": redis_metrics,
                "timestamp": datetime.utcnow().isoformat(),
                "warning": "No metrics data available for any node",
                "error_details": error_details[:5],  # Limit to first 5 errors
                "troubleshooting": troubleshooting,
            }
        
        return {
            "cluster_id": cluster_id,
            "nodes": redis_metrics,
            "timestamp": datetime.utcnow().isoformat(),
        }
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Error fetching Redis metrics for cluster {cluster_id}: {error_msg}", exc_info=True)
        
        # Provide helpful error message with troubleshooting steps
        troubleshooting = [
            "1. Sync Prometheus service discovery: POST /clusters/{cluster_id}/sync-prometheus-targets",
            "2. Verify Prometheus is running and accessible",
            "3. Check if redis_exporter and node_exporter are running on cluster nodes",
            "4. Verify network connectivity between Prometheus and cluster nodes",
        ]
        
        return {
            "cluster_id": cluster_id,
            "nodes": {},
            "error": error_msg,
            "timestamp": datetime.utcnow().isoformat(),
            "troubleshooting": troubleshooting,
        }


@router.get("/{cluster_id}/metrics/db-growth")
async def get_database_growth_metrics(
    cluster_id: str,
    range: Optional[str] = None,
    hours: Optional[int] = 24,
    databaseRegex: str = ".*",
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    # Detect engine type
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")

    # Determine time window and resolution
    selected_range_key = None
    if range and range in DB_GROWTH_RANGE_CONFIG:
        selected_range_key = range
        duration, step = DB_GROWTH_RANGE_CONFIG[range]
    else:
        duration = timedelta(hours=hours or 24)
        if duration <= timedelta(minutes=30):
            step = "60s"
        elif duration <= timedelta(hours=6):
            step = "5m"
        elif duration <= timedelta(days=1):
            step = "15m"
        elif duration <= timedelta(days=7):
            step = "1h"
        else:
            step = "6h"

    # For MySQL, query directly from database (mysql_exporter doesn't have database size metrics)
    if is_mysql:
        try:
            import re
            import pymysql
            from ..services.connection_manager import get_cluster_connection_string
            
            # Get primary node
            primary_node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.role.in_(["primary", "leader", "master"])
            ).first()
            
            if not primary_node:
                return {
                    "cluster_id": cluster_id,
                    "series": [],
                    "error": "No primary node found for this cluster",
                    "error_type": "node_unavailable",
                    "start": None,
                    "end": None,
                    "step": None,
                    "range": selected_range_key,
                }
            
            # Prefer monitoring user; fall back to management. Credentials come from Vault.
            # Pass db_session=None — Vault already holds passwords; avoids SQLAlchemy session
            # cross-thread use when we offload this sync call.
            conn_string = await asyncio.to_thread(
                get_cluster_connection_string,
                cluster,
                primary_node,
                "mysql",
                None,
                True,  # use_monitoring_user
            )
            if not conn_string:
                conn_string = await asyncio.to_thread(
                    get_cluster_connection_string,
                    cluster,
                    primary_node,
                    "mysql",
                    None,
                    False,  # use_monitoring_user
                    False,  # use_advisor_user
                    True,  # use_management_user
                )

            if not conn_string:
                logger.error(
                    "MySQL db-growth: no monitoring/management credentials for cluster %s",
                    cluster_id,
                )
                return {
                    "cluster_id": cluster_id,
                    "series": [],
                    "error": "Cannot establish connection to MySQL database. Monitoring and management user passwords not found. Please check credentials in Vault (clusters/{cluster_id}/mysql/passwords) or cluster labels. Root user is typically localhost-only and cannot be used for remote connections.",
                    "error_type": "connection_failed",
                    "start": None,
                    "end": None,
                    "step": None,
                    "range": selected_range_key,
                }
            
            # Parse connection string
            from urllib.parse import urlparse, unquote_plus
            # Replace mysql+pymysql:// with mysql:// for urlparse compatibility
            # urlparse can handle mysql:// but may have issues with mysql+pymysql://
            parse_string = conn_string.replace("mysql+pymysql://", "mysql://")
            try:
                parsed = urlparse(parse_string)
            except Exception as parse_error:
                logger.error(f"Failed to parse connection string: {parse_error}. Connection string format: mysql+pymysql://user:***@host:port/db")
                # Try to extract manually if urlparse fails
                import re
                match = re.match(r'mysql\+?pymysql?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)', conn_string)
                if match:
                    username_part, password_part, host_part, port_part, db_part = match.groups()
                    parsed = type('ParsedURL', (), {
                        'username': unquote_plus(username_part),
                        'password': unquote_plus(password_part),
                        'hostname': host_part.strip('[]'),  # Remove IPv6 brackets if present
                        'port': int(port_part),
                        'path': f'/{db_part}'
                    })()
                else:
                    raise ValueError(f"Invalid connection string format: {parse_error}")
            
            # ALWAYS use IP address from primary_node, never use hostname from connection string
            # This avoids authentication issues with internal GCP hostnames
            if primary_node and primary_node.ip:
                mysql_host = primary_node.ip
            elif parsed.hostname:
                # Fallback to parsed hostname, but log warning
                mysql_host = parsed.hostname
                logger.warning(f"Using parsed hostname {mysql_host} as fallback - connection may fail due to authentication")
            else:
                mysql_host = "localhost"
            
            mysql_port = parsed.port or 3306
            # Use username from parsed connection string (should be "monitoring" if use_monitoring_user=True)
            mysql_user = unquote_plus(parsed.username) if parsed.username else "monitoring"  # Default to monitoring for Performance tab
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""  # URL-decode password
            mysql_database = parsed.path.lstrip("/") or "mysql"
            
            logger.info(
                "Connecting to MySQL at %s:%s as user %s for db-growth",
                mysql_host,
                mysql_port,
                mysql_user,
            )

            # Connect to MySQL
            try:
                conn = pymysql.connect(
                    host=mysql_host,
                    port=mysql_port,
                    user=mysql_user,
                    password=mysql_password,
                    database=mysql_database,
                    cursorclass=pymysql.cursors.DictCursor,
                    connect_timeout=10,
                    read_timeout=30,
                    write_timeout=30,
                    ssl_disabled=True  # Disable SSL to avoid negotiation issues
                )
                logger.info(f"✅ DEBUG: MySQL connection successful!")
            except pymysql.Error as conn_error:
                error_msg = str(conn_error)
                error_code = getattr(conn_error, 'args', [None])[0] if conn_error.args else None
                
                # Detailed error logging
                logger.error(f"❌ DEBUG: MySQL connection failed!")
                logger.error(f"❌ DEBUG: Error code: {error_code}")
                logger.error(f"❌ DEBUG: Error message: {error_msg}")
                logger.error(f"❌ DEBUG: Connection attempt - host: {mysql_host}, port: {mysql_port}, user: {mysql_user}")
                logger.error(f"❌ DEBUG: Password used: {'YES' if mysql_password else 'NO'}, Password length: {len(str(mysql_password)) if mysql_password else 0}")
                
                # Check if host is blocked (error 1129)
                if error_code == 1129 or "blocked because of many connection errors" in error_msg.lower():
                    logger.warning(f"MySQL host {mysql_host} is blocked. Attempting to flush hosts...")
                    try:
                        # Try to auto-flush hosts via SSH
                        if PARAMIKO_AVAILABLE and primary_node:
                            from ..tasks.provision import _resolve_cluster_ssh_config_from_jobs
                            try:
                                ssh_config = _resolve_cluster_ssh_config_from_jobs(db, cluster)
                                ssh_client = paramiko.SSHClient()
                                ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                                
                                ssh_kwargs = {
                                    "hostname": primary_node.ip,
                                    "username": ssh_config.get("user", "root"),
                                    "timeout": 10
                                }
                                
                                if ssh_config.get("key_path"):
                                    ssh_kwargs["key_filename"] = ssh_config["key_path"]
                                elif ssh_config.get("password"):
                                    ssh_kwargs["password"] = ssh_config["password"]
                                
                                ssh_client.connect(**ssh_kwargs)
                                
                                # Execute FLUSH HOSTS
                                mysql_cmd = f"mysql -u {mysql_user} -p'{mysql_password}' -P {mysql_port} -e 'FLUSH HOSTS;'"
                                stdin, stdout, stderr = ssh_client.exec_command(mysql_cmd)
                                exit_status = stdout.channel.recv_exit_status()
                                ssh_client.close()
                                
                                if exit_status == 0:
                                    logger.info(f"Successfully flushed MySQL hosts. Retrying connection...")
                                    # Retry connection after flush
                                    try:
                                        conn = pymysql.connect(
                                            host=mysql_host,
                                            port=mysql_port,
                                            user=mysql_user,
                                            password=mysql_password,
                                            database=mysql_database,
                                            cursorclass=pymysql.cursors.DictCursor,
                                            connect_timeout=10,
                                            read_timeout=30,
                                            write_timeout=30,
                                            ssl_disabled=True  # Disable SSL to avoid negotiation issues
                                        )
                                        logger.info(f"Connection successful after flushing hosts")
                                    except pymysql.Error as retry_error:
                                        error_msg = str(retry_error)
                                        logger.error(f"Connection still failed after flush: {error_msg}")
                                        return {
                                            "cluster_id": cluster_id,
                                            "series": [],
                                            "error": f"MySQL host was blocked and flushed, but connection still failed: {error_msg}. Please try again in a few seconds.",
                                            "error_type": "mysql_connection_failed",
                                            "start": None,
                                            "end": None,
                                            "step": None,
                                            "range": selected_range_key,
                                        }
                                else:
                                    logger.warning(f"Failed to flush hosts via SSH (exit code: {exit_status})")
                            except Exception as flush_error:
                                logger.warning(f"Could not auto-flush hosts: {flush_error}")
                    except Exception as auto_flush_error:
                        logger.warning(f"Auto-flush attempt failed: {auto_flush_error}")
                
                logger.error(f"Failed to connect to MySQL at {mysql_host}:{mysql_port}: {error_msg}")
                hint = " If you see 'blocked because of many connection errors', use POST /clusters/{cluster_id}/mysql/flush-hosts to unblock."
                if "is not allowed to connect" in (error_msg or ""):
                    import re
                    m = re.search(r"Host\s+'([^']+)'\s+is not allowed", error_msg)
                    if m:
                        blocked_ip = m.group(1)
                        hint = f" To allow this host, use POST /clusters/{cluster_id}/mysql/grant-backend-host with body {{\"backend_ip\": \"{blocked_ip}\"}}."
                    else:
                        hint = " To allow your backend host, use POST /clusters/{cluster_id}/mysql/grant-backend-host with body {\"backend_ip\": \"<your-backend-ip>\"}."
                err_text = f"Cannot connect to MySQL database at {mysql_host}:{mysql_port}. Please check: 1) MySQL is running, 2) Credentials are correct, 3) Network connectivity. Error: {error_msg}.{hint}"
                return {
                    "cluster_id": cluster_id,
                    "series": [],
                    "error": err_text,
                    "error_type": "mysql_connection_failed",
                    "start": None,
                    "end": None,
                    "step": None,
                    "range": selected_range_key,
                }
            
            try:
                with conn.cursor() as cur:
                    # Get all databases first (including system databases)
                    cur.execute("SHOW DATABASES")
                    all_databases = cur.fetchall()
                    all_db_names = [db.get('Database', '') if isinstance(db, dict) else str(db) for db in all_databases]
                    
                    # Filter out system databases
                    system_databases = {'information_schema', 'performance_schema', 'mysql', 'sys'}
                    user_databases = [db for db in all_db_names if db.lower() not in system_databases]
                    
                    if not user_databases:
                        logger.info(f"No user databases found in MySQL cluster {cluster_id}. Available databases: {', '.join(all_db_names)}")
                        # Return empty series with info message instead of error
                        # This is not an error, just informational that no user databases exist yet
                        return {
                            "cluster_id": cluster_id,
                            "series": [],
                            "info": f"No user databases found. Only system databases exist: {', '.join(all_db_names)}. Database growth metrics will be available after you create a user database.",
                            "available_databases": all_db_names,
                            "system_databases": list(system_databases),
                            "start": None,
                            "end": None,
                            "step": None,
                            "range": selected_range_key,
                        }
                    
                    # Get database sizes for user databases (use COALESCE to handle databases without tables)
                    # Build query with IN clause for user databases
                    placeholders = ','.join(['%s'] * len(user_databases))
                    cur.execute(f"""
                        SELECT 
                            table_schema AS datname,
                            COALESCE(SUM(data_length + index_length), 0) AS size_bytes
                        FROM information_schema.tables
                        WHERE table_schema IN ({placeholders})
                        GROUP BY table_schema
                    """, user_databases)
                    databases_with_tables = cur.fetchall()
                    
                    # Create a dict of database sizes
                    db_sizes = {db['datname']: db['size_bytes'] for db in databases_with_tables}
                    
                    # Include all user databases, even if they have no tables (size = 0)
                    databases = []
                    for db_name in user_databases:
                        databases.append({
                            'datname': db_name,
                            'size_bytes': db_sizes.get(db_name, 0)
                        })
                    
                    logger.info(f"Found {len(databases)} user database(s): {', '.join([db['datname'] for db in databases])}")
                    
                    # Filter by regex
                    import re
                    regex_pattern = re.compile(databaseRegex)
                    filtered_databases = [
                        db for db in databases
                        if regex_pattern.match(db.get('datname', ''))
                    ]
                    
                    if not filtered_databases:
                        logger.warning(f"No databases match regex pattern '{databaseRegex}' in MySQL cluster {cluster_id}")
                        return {
                            "cluster_id": cluster_id,
                            "series": [],
                            "error": f"No databases match the filter pattern '{databaseRegex}'. Available databases: {', '.join([db.get('datname', '') for db in databases])}",
                            "error_type": "no_matching_databases",
                            "start": None,
                            "end": None,
                            "step": None,
                            "range": selected_range_key,
                        }
                    
                    # Create time series data (single point at current time for now)
                    end = datetime.now(timezone.utc)
                    start = end - duration
                    current_timestamp = int(end.timestamp())
                    
                    series = []
                    for db_info in filtered_databases:
                        db_name = db_info.get('datname', '')
                        size_bytes = db_info.get('size_bytes', 0) or 0
                        
                        series.append({
                            "labels": {
                                "datname": db_name
                            },
                            "datapoints": [
                                {
                                    "timestamp": current_timestamp,
                                    "value": float(size_bytes)
                                }
                            ]
                        })
                    
                    logger.info(f"Successfully queried {len(series)} databases from MySQL cluster {cluster_id}")
                    return {
                        "cluster_id": cluster_id,
                        "series": series,
                        "start": start.isoformat(),
                        "end": end.isoformat(),
                        "step": step,
                        "range": selected_range_key,
                    }
            except pymysql.Error as query_error:
                error_msg = str(query_error)
                logger.error(f"Failed to query MySQL database sizes: {error_msg}")
                return {
                    "cluster_id": cluster_id,
                    "series": [],
                    "error": f"Failed to query MySQL database sizes: {error_msg}",
                    "error_type": "mysql_query_failed",
                    "start": None,
                    "end": None,
                    "step": None,
                    "range": selected_range_key,
                }
            finally:
                conn.close()
                
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Unexpected error in MySQL DB growth endpoint: {error_msg}", exc_info=True)
            return {
                "cluster_id": cluster_id,
                "series": [],
                "error": f"Failed to query MySQL database sizes: {error_msg}",
                "error_type": "mysql_query_failed",
                "start": None,
                "end": None,
                "step": None,
                "range": selected_range_key,
            }
    
    # For PostgreSQL, use Prometheus metrics
    prom_client = build_prometheus_client(cluster)
    try:
        metrics = await prom_client.get_database_growth_metrics(
            database_regex=databaseRegex,
            duration=duration,
            step=step,
        )
        return {
            "cluster_id": cluster_id,
            **metrics,
            "range": selected_range_key,
        }
    except Exception as e:
        error_msg = str(e).lower()
        # Provide more helpful error messages
        if "connection" in error_msg or "refused" in error_msg or "timeout" in error_msg:
            error_detail = "Prometheus is not available or unreachable. Please ensure Prometheus is running and accessible."
        elif "pg_database_size" in error_msg or "database" in error_msg:
            error_detail = "Database size metrics not found. Ensure postgres_exporter custom queries are enabled and Prometheus is scraping pg_database_size_bytes."
        else:
            error_detail = str(e)
        
        return {
            "cluster_id": cluster_id,
            "series": [],
            "error": error_detail,
            "error_type": "prometheus_unavailable" if ("connection" in error_msg or "refused" in error_msg or "timeout" in error_msg) else "metrics_unavailable",
            "start": None,
            "end": None,
            "step": None,
            "range": selected_range_key,
        }


@router.get("/{cluster_id}/metrics/db-stats")
async def get_database_stats(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get comprehensive database statistics including table count, row count, index size.
    This queries pg_stat_user_tables directly via SSH for accurate counts.
    """
    import subprocess
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Detect engine type
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    stats_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if stats_labels.get("cluster_type") == "cloud_managed":
        from ..services.cloud_sql import database_stats
        payload = await asyncio.to_thread(database_stats, cluster)
        if payload is None:
            return {
                "cluster_id": cluster_id,
                "databases": [],
                "error": "Database password is not in Vault.",
            }
        return payload

    if not primary_node:
        return {
            "cluster_id": cluster_id,
            "error": "No nodes found for cluster",
            "databases": []
        }
    
    node_ip = primary_node.ip or primary_node.hostname
    
    # Get SSH config
    ssh_user = "root"
    ssh_key = None
    if isinstance(cluster.labels, dict):
        ssh_config = cluster.labels.get("ssh_config", {})
        if isinstance(ssh_config, dict):
            ssh_user = ssh_config.get("user", "root")
            ssh_key = ssh_config.get("key_path")
    
    # Build SSH command
    ssh_cmd_base = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10"]
    if ssh_key:
        ssh_cmd_base.extend(["-i", ssh_key])
    ssh_cmd_base.append(f"{ssh_user}@{node_ip}")
    
    result = {
        "cluster_id": cluster_id,
        "databases": [],
        "summary": {
            "total_databases": 0,
            "total_tables": 0,
            "total_rows": 0,
            "total_size_bytes": 0,
            "total_index_size_bytes": 0
        }
    }
    
    try:
        if is_postgres:
            # pg_stat_user_tables is per-database (current connection). We must query each
            # database separately to get correct table_count and total_rows per database.
            list_db_cmd = "sudo -u postgres psql -t -A -c \"SELECT datname FROM pg_database WHERE datname NOT IN ('template0', 'template1', 'postgres') AND datistemplate = false ORDER BY datname;\""
            full_cmd = ssh_cmd_base + [list_db_cmd]
            proc = subprocess.run(full_cmd, capture_output=True, text=True, timeout=15)

            if proc.returncode == 0 and proc.stdout.strip():
                import json
                databases = [d.strip() for d in proc.stdout.strip().split("\n") if d.strip()]

                for dbname in databases:
                    # Escape single quotes in dbname for shell safety
                    dbname_esc = dbname.replace("'", "'\"'\"'")
                    # Query this database so pg_stat_user_tables is in its context
                    inner = (
                        "SELECT json_build_object("
                        "'database_name', current_database(), "
                        "'size_bytes', pg_database_size(current_database()), "
                        "'table_count', (SELECT count(*) FROM pg_stat_user_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')), "
                        "'total_rows', (SELECT COALESCE(sum(n_live_tup), 0) FROM pg_stat_user_tables), "
                        "'index_size_bytes', (SELECT COALESCE(sum(pg_indexes_size(relid)), 0) FROM pg_stat_user_tables), "
                        "'total_scans', (SELECT COALESCE(sum(seq_scan + idx_scan), 0) FROM pg_stat_user_tables), "
                        "'total_modifications', (SELECT COALESCE(sum(n_tup_ins + n_tup_upd + n_tup_del), 0) FROM pg_stat_user_tables)"
                        ");"
                    )
                    psql_cmd = f"sudo -u postgres psql -d '{dbname_esc}' -t -A -c \"{inner}\""
                    db_full_cmd = ssh_cmd_base + [psql_cmd]
                    db_proc = subprocess.run(db_full_cmd, capture_output=True, text=True, timeout=15)

                    if db_proc.returncode == 0 and db_proc.stdout.strip():
                        try:
                            db_info = json.loads(db_proc.stdout.strip())
                            result["databases"].append(db_info)
                        except json.JSONDecodeError:
                            pass

                # Sort by size descending to match "Top largest databases"
                result["databases"].sort(key=lambda d: d.get("size_bytes") or 0, reverse=True)
                result["summary"]["total_databases"] = len(result["databases"])
                result["summary"]["total_tables"] = sum(d.get("table_count", 0) or 0 for d in result["databases"])
                result["summary"]["total_rows"] = sum(d.get("total_rows", 0) or 0 for d in result["databases"])
                result["summary"]["total_size_bytes"] = sum(d.get("size_bytes", 0) or 0 for d in result["databases"])
                result["summary"]["total_index_size_bytes"] = sum(d.get("index_size_bytes", 0) or 0 for d in result["databases"])
        
        elif is_mysql:
            # Query MySQL for database stats
            mysql_query = """
            SELECT JSON_ARRAYAGG(
                JSON_OBJECT(
                    'database_name', table_schema,
                    'size_bytes', COALESCE(SUM(data_length + index_length), 0),
                    'table_count', COUNT(DISTINCT table_name),
                    'total_rows', COALESCE(SUM(table_rows), 0),
                    'index_size_bytes', COALESCE(SUM(index_length), 0)
                )
            )
            FROM information_schema.tables
            WHERE table_schema NOT IN ('mysql', 'information_schema', 'performance_schema', 'sys')
            GROUP BY table_schema;
            """
            
            mysql_cmd = f'mysql -N -e "{mysql_query}"'
            full_cmd = ssh_cmd_base + [mysql_cmd]
            proc = subprocess.run(full_cmd, capture_output=True, text=True, timeout=30)
            
            if proc.returncode == 0 and proc.stdout.strip():
                import json
                try:
                    db_stats = json.loads(proc.stdout.strip())
                    if db_stats:
                        result["databases"] = db_stats
                        result["summary"]["total_databases"] = len(db_stats)
                        result["summary"]["total_tables"] = sum(d.get("table_count", 0) or 0 for d in db_stats)
                        result["summary"]["total_rows"] = sum(d.get("total_rows", 0) or 0 for d in db_stats)
                        result["summary"]["total_size_bytes"] = sum(d.get("size_bytes", 0) or 0 for d in db_stats)
                        result["summary"]["total_index_size_bytes"] = sum(d.get("index_size_bytes", 0) or 0 for d in db_stats)
                except json.JSONDecodeError as e:
                    result["error"] = f"Failed to parse MySQL stats: {str(e)}"
        
        return result
        
    except subprocess.TimeoutExpired:
        result["error"] = "SSH connection timed out"
        return result
    except Exception as e:
        logger.error(f"Error getting database stats: {e}")
        result["error"] = str(e)
        return result


@router.post("/{cluster_id}/install-exporters")
@router.post("/{cluster_id}/repair-exporters")
def install_exporters(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Install or repair monitoring exporters on cluster nodes (detect → install missing / rebind).

    Installs:
    - node_exporter (all engines)
    - postgres_exporter (PostgreSQL)
    - mysqld_exporter (MySQL / MariaDB / Percona / Galera)
    - redis_exporter (Redis / Valkey)

    Intended for imported/self-managed clusters when exporters are missing or bound to localhost.
    Does not reinstall or restart the database engine.
    """
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
        
        labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        cluster_type = (labels.get("cluster_type") or "self_managed").lower()

        if cluster_type == "cloud_managed":
            raise HTTPException(
                status_code=400,
                detail="Managed databases such as RDS, Aurora, and Cloud SQL are checked with the database connection. Node exporters are not installed."
            )
        
        nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        if not nodes:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        ssh_config = None
        if labels.get("ssh_config"):
            ssh_config = labels["ssh_config"]
        else:
            provision_job = db.query(Job).filter(
                Job.cluster_id == cluster.id,
                Job.type.in_([
                    "provision_cluster",
                    "provision_redis_cluster",
                    "provision_mongodb_replicaset",
                    "import_cluster",
                ]),
            ).order_by(Job.started_at.desc()).first()
            
            if provision_job and provision_job.payload:
                ssh_config = provision_job.payload.get("ssh_config")
        
        if not ssh_config:
            raise HTTPException(
                status_code=400,
                detail="SSH configuration not found. Cannot install exporters without SSH access."
            )
        
        import uuid
        
        payload = {
            "cluster_id": str(cluster.id),
            "nodes": [{"ip": n.ip, "hostname": n.hostname, "role": n.role} for n in nodes],
            "ssh_config": ssh_config,
            "engine": cluster.engine,
            "db_user": labels.get("db_user") or labels.get("mysql_user") or labels.get("postgres_user"),
            "db_password": (
                labels.get("db_password")
                or labels.get("mysql_password")
                or labels.get("postgres_password")
                or labels.get("redis_password")
            ),
            "redis_password": labels.get("redis_password") or labels.get("db_password"),
            "database": labels.get("database"),
            "monitoring_password": labels.get("monitoring_password")
            or labels.get("db_password")
            or labels.get("mysql_password"),
        }

        job = Job(
            id=str(uuid.uuid4()),
            type="install_exporters",
            cluster_id=cluster.id,
            payload=payload,
            status="queued",
            started_at=None,
            completed_at=None,
            logs_uri=None,
            error_message=None,
        )
        db.add(job)
        db.commit()
        db.refresh(job)

        # Always enqueue to Celery so the HTTP request returns immediately
        # (large clusters can take minutes; UI polls job progress).
        try:
            from ..celery_app import celery_app
            celery_app.send_task(
                "tasks.import_cluster.install_exporters",
                args=[str(job.id)],
            )
        except Exception as exc:
            logger.warning(
                "Failed to enqueue install_exporters via Celery (%s); falling back to inline",
                exc,
            )
            try:
                from ..tasks.import_cluster import install_exporters_task
                install_exporters_task(str(job.id))
            except Exception as e:
                job.status = "failed"
                job.error_message = str(e)
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
                raise HTTPException(status_code=500, detail=f"Failed to install exporters: {str(e)}")

        return {
            "message": "Exporter repair queued. Watch job progress for install / rebind / Prom SD sync.",
            "job_id": str(job.id),
            "job": {
                "id": str(job.id),
                "type": job.type,
                "status": job.status,
                "cluster_id": str(cluster.id),
            },
            "cluster_id": cluster_id,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        import traceback
        error_detail = str(e)
        traceback_str = traceback.format_exc()
        logger.error(f"Error installing exporters: {error_detail}\n{traceback_str}")
        raise HTTPException(status_code=500, detail=f"Failed to install exporters: {error_detail}")


@router.post("/{cluster_id}/fix-redis-exporter")
def fix_redis_exporter(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Fix redis_exporter configuration on Redis cluster nodes.
    
    This will:
    - Check if redis_exporter service has incorrect connection string (redis:// prefix)
    - Update redis_exporter service configuration to use correct format (localhost:6379)
    - Restart redis_exporter service
    
    Useful when:
    - redis_exporter cannot connect to Redis (redis_up=0)
    - Error: "dial redis: unknown network redis"
    """
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
        
        # Check if this is a Redis cluster
        engine_lower = (cluster.engine or "").lower()
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
        
        if not is_redis:
            raise HTTPException(
                status_code=400,
                detail="This endpoint is only available for Redis clusters"
            )
        
        # Get nodes
        nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        if not nodes:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        # Get SSH config from cluster labels or latest provision job
        ssh_config = None
        if isinstance(cluster.labels, dict):
            ssh_config = cluster.labels.get("ssh_config")
        
        if not ssh_config:
            # Try to get from latest provision job
            provision_job = db.query(Job).filter(
                Job.cluster_id == cluster.id,
                Job.type.in_(["provision_cluster", "provision_redis_cluster", "provision_mongodb_replicaset", "import_cluster"])
            ).order_by(Job.started_at.desc()).first()
            
            if provision_job and provision_job.payload:
                ssh_config = provision_job.payload.get("ssh_config")
        
        if not ssh_config:
            raise HTTPException(
                status_code=400,
                detail="SSH configuration not found. Cannot fix redis_exporter without SSH access."
            )
        
        # Create job for fixing redis_exporter
        import uuid
        from datetime import datetime, timezone
        
        job = Job(
            id=str(uuid.uuid4()),
            type="fix_redis_exporter",
            cluster_id=cluster.id,
            payload={
                "cluster_id": str(cluster.id),
                "nodes": [{"ip": n.ip, "hostname": n.hostname} for n in nodes],
                "ssh_config": ssh_config,
                "engine": cluster.engine,
            },
            status="queued",
            started_at=None,
            completed_at=None,
            logs_uri=None,
            error_message=None,
        )
        db.add(job)
        db.commit()
        
        # Run fix synchronously
        try:
            from ..tasks.provision import LogCapture
            import os
            log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"))
            os.makedirs(log_dir, exist_ok=True)
            log_file_path = os.path.join(log_dir, f"fix_redis_exporter_{job.id}.log")
            log_capture = LogCapture(log_file_path)
            
            with log_capture:
                job.status = "running"
                job.started_at = datetime.now(timezone.utc)
                db.commit()
                
                # Run Ansible playbook to fix redis_exporter
                from ..services.ansible_runner import AnsibleRunner
                
                ansible_vars = {
                    "redis_port": 6379,  # Default, can be overridden from node labels
                    "redis_password": "",  # Default, can be overridden from cluster labels
                }
                
                # Get Redis port from first node labels
                if nodes and hasattr(nodes[0], 'labels') and isinstance(nodes[0].labels, dict):
                    redis_port = nodes[0].labels.get("port") or nodes[0].labels.get("redis_port")
                    if redis_port:
                        try:
                            ansible_vars["redis_port"] = int(redis_port)
                        except (TypeError, ValueError):
                            pass
                
                # Get Redis password using the same function as other endpoints
                redis_password = _get_redis_password(cluster, db)
                if redis_password:
                    ansible_vars["redis_password"] = redis_password
                    print(f"✅ Found Redis password from cluster configuration")
                else:
                    print(f"⚠️  No Redis password found in cluster configuration")
                
                # Get node IPs
                node_ips = [node.ip for node in nodes if node.ip]
                if not node_ips:
                    raise HTTPException(status_code=400, detail="No valid node IPs found")
                
                # Use AnsibleRunner to run redis_common role which will fix the configuration
                runner = AnsibleRunner(inventory=node_ips)
                
                # The redis_common role already has logic to update redis_exporter if it has wrong config
                result = runner.configure(
                    roles=["redis_common"],
                    vars=ansible_vars,
                )
                
                if result.get("configured", False):
                    job.status = "succeeded"
                    job.completed_at = datetime.now(timezone.utc)
                    job.logs_uri = f"/api/tasks/{job.id}/logs"
                    print(f"✅ Redis exporter configuration fixed successfully")
                else:
                    error_msg = result.get("error", "Unknown error")
                    job.status = "failed"
                    job.error_message = error_msg
                    job.completed_at = datetime.now(timezone.utc)
                    job.logs_uri = f"/api/tasks/{job.id}/logs"
                    print(f"❌ Failed to fix redis_exporter configuration: {error_msg}")
                
                db.commit()
                
                # Sync Prometheus service discovery after fix
                try:
                    from ..services.prom_sd import PromSDSync
                    prom_sd = PromSDSync()
                    prom_sd.sync_cluster(cluster, db)
                    logger.info(f"Prometheus service discovery synced for cluster {cluster_id}")
                except Exception as e:
                    logger.warning(f"Failed to sync Prometheus service discovery: {e}")
                
                return {
                    "cluster_id": cluster_id,
                    "job_id": job.id,
                    "status": job.status,
                    "message": "Redis exporter configuration fix completed",
                    "logs_uri": job.logs_uri,
                }
                
        except Exception as e:
            job.status = "failed"
            job.error_message = str(e)
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            logger.error(f"Failed to fix redis_exporter: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Failed to fix redis_exporter: {str(e)}")
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in fix_redis_exporter endpoint: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to fix redis_exporter: {str(e)}")


@router.post("/{cluster_id}/sync-prometheus-targets")
async def sync_prometheus_targets(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Sync/refresh Prometheus service discovery targets for this cluster.
    
    This endpoint will:
    - Probe each node to detect the correct postgres_exporter port (9187 or 9188)
    - Update Prometheus service discovery file with correct ports
    - Add proper labels (cluster, cluster_id, cluster_name, engine, role)
    
    Common use case: Fix port mismatch where Prometheus tries to scrape wrong port.
    
    Args:
        cluster_id: Cluster UUID or cluster name (will try UUID first, then name)
    """
    from ..scripts.refresh_prom_sd import refresh_cluster_targets
    import os
    
    # Try UUID first
    try:
        cluster_uuid = uuid.UUID(cluster_id)
        cluster = db.query(Cluster).filter(Cluster.id == cluster_uuid).one_or_none()
    except ValueError:
        # Not a valid UUID, try by name
        cluster = db.query(Cluster).filter(Cluster.name == cluster_id).one_or_none()
    
    if not cluster:
        raise HTTPException(
            status_code=404, 
            detail=f"Cluster not found: '{cluster_id}'. Use GET /clusters to list available clusters."
        )
    
    print(f"   [INFO] Syncing Prometheus targets for cluster {cluster.name} ({cluster_id})")
    base_dir = default_prom_sd_dir()
    result = refresh_cluster_targets(db, cluster, base_dir)
    
    if not result.get("updated"):
        reason = result.get("reason", "No nodes or services to sync")
        print(f"   [WARN] Sync skipped for cluster {cluster_id}: {reason}")
        return {
            "cluster_id": cluster_id,
            "success": False,
            "message": "Sync skipped (no targets written)",
            "reason": reason,
            "target_count": 0,
            "targets": [],
            "note": "Add nodes to this cluster (or configure endpoints) then sync again.",
        }
    
    targets = result.get("targets", [])
    print(f"   [INFO] ✅ Prometheus targets synced: {len(targets)} target(s)")
    for target in targets:
        print(f"      - {target}")
    
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ["mysql", "mariadb", "percona"]
    files_note = f"{base_dir}/cluster_{cluster.id}_mysql_targets.yml, cluster_{cluster.id}_node_exporter_targets.yml" if is_mysql else f"{base_dir}/cluster_{cluster.id}_*_targets.yml"
    
    return {
        "cluster_id": cluster_id,
        "success": True,
        "message": "Prometheus service discovery targets updated successfully",
        "target_count": result.get("target_count", 0),
        "targets": targets,
        "prom_sd_dir": base_dir,
        "files_written": files_note,
        "note": "If Health Score stays 0: ensure Prometheus is configured to read PROM_SD_DIR (file_sd_configs) and can reach node IPs on ports 9104 (mysqld_exporter) and 9100 (node_exporter).",
    }


@router.get("/{cluster_id}/prometheus-diagnostic")
async def get_prometheus_diagnostic(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Diagnostic: what SD files we wrote, what Prometheus actually sees. Use to fix 'nodes down' or empty metrics."""
    import os
    import yaml
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") == "cloud_managed":
        return {
            "cluster_id": str(cluster.id),
            "cloud_managed": True,
            "monitoring": "cloudwatch",
            "prom_sd_dir": None,
            "sd_files": {},
            "prometheus_sees": None,
            "recommendation": [
                "This imported cloud database is monitored with CloudWatch. Prometheus exporters are not installed on the database host.",
                "Host charts and alarms use the cloud key stored at import. Node exporter on port 9100 is not used.",
            ],
        }
    base_dir = default_prom_sd_dir()
    cid = str(cluster.id)
    node_ips = [n.ip for n in (cluster.nodes or []) if n.ip]
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ["mysql", "mariadb", "percona"]

    sd_files = {}
    for job_suffix in ("mysql", "node_exporter"):
        path = os.path.join(base_dir, f"cluster_{cid}_{job_suffix}_targets.yml")
        if os.path.exists(path):
            try:
                with open(path) as f:
                    data = yaml.safe_load(f)
                targets = []
                for entry in (data or []):
                    t = entry.get("targets", [])
                    if t:
                        targets.append(t[0])
                sd_files[job_suffix] = {"path": path, "targets": targets}
            except Exception as e:
                sd_files[job_suffix] = {"path": path, "error": str(e)}
        else:
            sd_files[job_suffix] = {"path": path, "exists": False}

    prom_instances = {"mysql_up_with_cluster_id": [], "mysql_up_any": [], "node_exporter_up": [], "prometheus_url": None, "error": None}
    try:
        prom_client = build_prometheus_client(cluster)
        prom_instances["prometheus_url"] = getattr(prom_client, "base_url", None) or ""
        for query, key in [
            (f'mysql_up{{cluster_id="{cid}"}}', "mysql_up_with_cluster_id"),
            ("mysql_up", "mysql_up_any"),
            ('up{job=~"node_exporter|prometheus-node-exporter"}', "node_exporter_up"),
        ]:
            r = await prom_client.query(query)
            if r.get("status") != "success":
                continue
            for item in (r.get("data") or {}).get("result") or []:
                inst = (item.get("metric") or {}).get("instance", "")
                if inst and inst not in prom_instances[key]:
                    prom_instances[key].append(inst)
    except Exception as e:
        prom_instances["error"] = str(e)

    recommendation = []
    if not sd_files.get("mysql" if is_mysql else "node_exporter", {}).get("targets"):
        recommendation.append("Run Sync Prometheus Targets for this cluster so SD files are written.")
    has_sd_targets = bool((sd_files.get("mysql") or {}).get("targets") or (sd_files.get("node_exporter") or {}).get("targets"))
    if prom_instances.get("error"):
        recommendation.append(f"Prometheus unreachable: {prom_instances['error'][:200]}. Set PROMETHEUS_URL in .env if Prometheus is on another host.")
    else:
        expected_mysql = [f"{ip}:9104" for ip in node_ips] if is_mysql else []
        seen_mysql = prom_instances.get("mysql_up_with_cluster_id") or prom_instances.get("mysql_up_any") or []
        if is_mysql and expected_mysql and len(seen_mysql) < len(expected_mysql):
            recommendation.append(
                f"Prometheus has {len(seen_mysql)} mysql_up instance(s) but cluster has {len(node_ips)} node(s). "
                "Ensure Prometheus config uses file_sd_configs pointing to PROM_SD_DIR and can reach node IPs (firewall/network). "
                "On Prometheus host check: Status → Targets and reload config if SD path is correct."
            )
        seen_node = prom_instances.get("node_exporter_up") or []
        if node_ips and len(seen_node) < len(node_ips):
            recommendation.append(
                f"Prometheus has {len(seen_node)} node_exporter instance(s) for this cluster. "
                "Confirm Prometheus reads the same PROM_SD_DIR and can reach node_ip:9100."
            )
    if has_sd_targets and not prom_instances.get("error") and not (prom_instances.get("mysql_up_with_cluster_id") or prom_instances.get("mysql_up_any") or prom_instances.get("node_exporter_up")):
        recommendation.append(
            "SD files exist but Prometheus sees no targets. Ensure Prometheus config has file_sd_configs pointing to the same path as prom_sd_dir above (and reload Prometheus). If Prometheus runs in Docker, mount that path into the container."
        )

    return {
        "cluster_id": cluster_id,
        "cluster_name": cluster.name,
        "engine": cluster.engine,
        "node_ips": node_ips,
        "prom_sd_dir": base_dir,
        "sd_files": sd_files,
        "prometheus_sees": prom_instances,
        "recommendation": recommendation,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/{cluster_id}/sync-mysql-roles")
async def sync_mysql_node_roles(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Sync MySQL node roles from actual replication status.
    
    This endpoint detects MySQL node roles by checking replication status directly from MySQL:
    - If node has SHOW SLAVE STATUS → replica
    - If node has SHOW MASTER STATUS → primary
    - Falls back to read_only variable if neither is available
    
    This ensures node roles in database match actual MySQL replication configuration.
    
    Args:
        cluster_id: Cluster UUID or cluster name
        
    Returns:
        Dict with sync results
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        # Try to find by name
        cluster = db.query(Cluster).filter(Cluster.name == cluster_id).first()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a MySQL cluster
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ["mysql", "mariadb", "percona"]
    
    if not is_mysql:
        raise HTTPException(
            status_code=400,
            detail=f"This endpoint is only for MySQL clusters. Cluster engine: {cluster.engine}"
        )
    
    # Get all nodes
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    if not nodes:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    # Get SSH config from latest provision job
    from ..models import Job
    provision_job = db.query(Job).filter(
        Job.cluster_id == cluster.id,
        Job.type.in_(["provision_cluster", "provision_redis_cluster", "provision_mongodb_replicaset", "import_cluster"])
    ).order_by(Job.started_at.desc()).first()
    
    ssh_config = None
    if provision_job and isinstance(provision_job.payload, dict):
        ssh_config = provision_job.payload.get("ssh_config")
    
    if not ssh_config:
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found. Cannot detect node roles without SSH access."
        )
    
    # Sync node roles
    from ..services.mysql_role_detector import sync_mysql_node_roles
    
    try:
        sync_results = sync_mysql_node_roles(cluster, nodes, ssh_config, db)
        
        if sync_results["updated"]:
            db.commit()
            return {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name,
                "message": f"Successfully synced {len(sync_results['updated'])} node role(s)",
                "updated": sync_results["updated"],
                "unchanged": sync_results["unchanged"],
                "errors": sync_results["errors"]
            }
        else:
            return {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name,
                "message": "All node roles are already correct",
                "updated": [],
                "unchanged": sync_results["unchanged"],
                "errors": sync_results["errors"]
            }
    except Exception as e:
        logger.error(f"Failed to sync MySQL node roles: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to sync MySQL node roles: {str(e)}")


@router.post("/{cluster_id}/sync-patroni-state")
async def sync_patroni_state(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Sync PostgreSQL cluster node roles/status from Patroni REST API.
    
    This endpoint queries Patroni to get the real-time cluster state and
    updates the database to match. Useful after:
    - Automatic failover occurred
    - Manual switchover
    - Node restart/recovery
    
    Returns:
        Dict with sync results including any changes made
    """
    import httpx
    from ..services.patroni_helpers import find_node_for_patroni_member

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    if cluster.engine != "postgresql":
        raise HTTPException(
            status_code=400,
            detail=f"This endpoint is for PostgreSQL clusters only. Cluster engine: {cluster.engine}"
        )
    sync_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if sync_labels.get("cluster_type") == "cloud_managed":
        return {
            "cluster_id": str(cluster.id),
            "cluster_name": cluster.name,
            "synced": True,
            "changes": [],
            "message": "Imported cloud databases are not synced from Patroni.",
        }
    
    result = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "synced": False,
        "changes": [],
        "error": None
    }
    
    try:
        # Get PostgreSQL nodes (exclude pgbouncer, etc.)
        pg_nodes = [n for n in cluster.nodes if n.role in ("primary", "replica", "leader", "standby")]
        
        if not pg_nodes:
            return {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name,
                "message": "No PostgreSQL nodes found",
                "synced": False,
                "error": "No PostgreSQL nodes found"
            }
        
        # Try to get Patroni cluster info from any reachable node
        patroni_info = None
        for node in pg_nodes:
            node_ip = node.ip or node.hostname
            if not node_ip:
                continue
            
            # Get port from labels or use default 8008
            port = 8008
            if node.labels and isinstance(node.labels, dict):
                port_str = node.labels.get("patroni_rest_port")
                if port_str:
                    try:
                        port = int(port_str)
                    except:
                        pass
            
            url = f"http://{node_ip}:{port}/cluster"
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.get(url)
                    if response.status_code == 200:
                        patroni_info = response.json()
                        logger.info(f"Got Patroni info from {node_ip}:{port}")
                        break
            except Exception as e:
                logger.debug(f"Cannot reach Patroni at {url}: {e}")
        
        if not patroni_info:
            return {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name,
                "message": "Cannot reach Patroni API on any node",
                "synced": False,
                "error": "Cannot reach Patroni API on any node"
            }
        
        # Parse Patroni members (match by host/name ↔ node IP, private_ip in labels, patroni_name)
        members = patroni_info.get("members", [])

        member_by_node_id = {}
        for m in members:
            matched_node, _ = find_node_for_patroni_member(m, pg_nodes)
            if matched_node:
                member_by_node_id[str(matched_node.id)] = m

        changes = []

        # Update each node based on Patroni state
        for node in pg_nodes:
            node_ip = node.ip or node.hostname
            if not node_ip:
                continue

            member = member_by_node_id.get(str(node.id))

            if member:
                # Node is in Patroni cluster
                patroni_role = member.get("role", "").lower()
                patroni_state = member.get("state", "").lower()
                
                # Map Patroni role to our role
                if patroni_role == "leader":
                    new_role = "primary"
                elif patroni_role in ("replica", "sync_standby", "async"):
                    new_role = "replica"
                else:
                    new_role = patroni_role or node.role
                
                # Map Patroni state to our state
                if patroni_state in ("running", "streaming"):
                    new_state = "running"
                elif patroni_state in ("starting", "creating replica"):
                    new_state = "starting"
                elif patroni_state == "stopped":
                    new_state = "offline"
                else:
                    new_state = patroni_state or "running"
                
                # Update role if changed
                if node.role != new_role:
                    old_role = node.role
                    node.role = new_role
                    changes.append(f"{node_ip}: role {old_role} → {new_role}")
                
                # Update state if changed
                if node.state != new_state:
                    old_state = node.state
                    node.state = new_state
                    changes.append(f"{node_ip}: state {old_state} → {new_state}")
            else:
                # Node not in Patroni cluster - likely offline
                if node.state != "offline":
                    old_state = node.state
                    node.state = "offline"
                    changes.append(f"{node_ip}: state {old_state} → offline (not in Patroni cluster)")
        
        db.commit()
        
        return {
            "cluster_id": str(cluster.id),
            "cluster_name": cluster.name,
            "message": f"Sync completed with {len(changes)} change(s)" if changes else "All nodes already in sync",
            "changes": changes,
            "synced": True
        }
        
    except Exception as e:
        logger.error(f"Failed to sync Patroni state: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to sync Patroni state: {str(e)}")


@router.post("/sync-all-patroni-state")
async def sync_all_patroni_state(
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Sync all PostgreSQL clusters' node roles/status from Patroni.
    
    This triggers an immediate sync for all PostgreSQL clusters.
    Normally this runs automatically every 30 seconds via Celery Beat.
    
    Returns:
        Dict with sync results for all clusters
    """
    from ..tasks.cluster_sync import sync_all_clusters
    
    try:
        # Run synchronously
        result = sync_all_clusters()
        return {
            "message": f"Sync completed: {result.get('synced', 0)} clusters synced, {result.get('failed', 0)} failed",
            "total_clusters": result.get("total_clusters", 0),
            "synced": result.get("synced", 0),
            "failed": result.get("failed", 0),
            "changes": result.get("changes", []),
            "errors": result.get("errors", [])
        }
    except Exception as e:
        logger.error(f"Failed to sync all Patroni states: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to sync all Patroni states: {str(e)}")


@router.get("/{cluster_id}/mysql/replication-status")
async def get_mysql_replication_status(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get real-time MySQL replication status from all nodes.
    
    This endpoint queries each MySQL node directly to get:
    - SHOW SLAVE STATUS (for replica nodes)
    - SHOW MASTER STATUS (for primary nodes)
    - Replication lag (Seconds_Behind_Master)
    - IO/SQL thread status
    - Replication errors
    
    Args:
        cluster_id: Cluster UUID or cluster name
        
    Returns:
        Dict with replication status for each node
    """
    import pymysql
    import time as _time

    cache_key = str(cluster_id)
    cached = _MYSQL_REPL_STATUS_CACHE.get(cache_key)
    if cached and cached[0] > _time.monotonic():
        return cached[1]
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        # Try to find by name
        cluster = db.query(Cluster).filter(Cluster.name == cluster_id).first()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a MySQL cluster
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ["mysql", "mariadb", "percona"]
    
    if not is_mysql:
        raise HTTPException(
            status_code=400,
            detail=f"This endpoint is only for MySQL clusters. Cluster engine: {cluster.engine}"
        )
    
    # Get all nodes (skip LB/pooler — not MySQL data nodes)
    _skip_roles = {"pgbouncer", "pooler", "proxysql", "haproxy", "load_balancer", "sentinel"}
    nodes = [
        n for n in db.query(Node).filter(Node.cluster_id == cluster.id).all()
        if (n.role or "").lower() not in _skip_roles
    ]
    if not nodes:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")

    topology_lower = (getattr(cluster, "topology", None) or "").lower()
    is_galera = topology_lower in ("galera", "ha", "multi-master", "wsrep") or "galera" in topology_lower
    
    # Get MySQL credentials
    # Try Vault first, then fallback to labels
    cluster_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    mysql_root_password = None
    
    # Try Vault first
    try:
        from ..services.vault_client import get_vault_client
        vault = get_vault_client()
        if vault:
            vault_path = f"clusters/{cluster.id}/mysql/passwords"
            vault_secrets = vault.get_secret(vault_path)
            if vault_secrets:
                mysql_root_password = vault_secrets.get("mysql_root_password") or vault_secrets.get("mysql_password")
                if mysql_root_password:
                    logger.debug(f"Retrieved MySQL root password from Vault at {vault_path}")
    except Exception as vault_error:
        logger.debug(f"Could not get MySQL root password from Vault: {vault_error}")
    
    # Fallback to labels
    if not mysql_root_password:
        mysql_root_password = cluster_labels.get("mysql_root_password") or cluster_labels.get("mysql_password") or "root"
    
    if not mysql_root_password or mysql_root_password == "root":
        logger.warning(f"⚠️ Using default/empty MySQL root password for cluster {cluster.id}. This may cause connection failures.")
    
    mysql_port = int(cluster_labels.get("mysql_port") or 3306)
    logger.info(f"📋 Using MySQL credentials: port={mysql_port}, password_set={'✅' if mysql_root_password and mysql_root_password != 'root' else '⚠️ (default/empty)'}")
    
    # Get SSH config using the helper function
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config:
        logger.warning(f"No SSH config found for cluster {cluster.id}, will try direct MySQL connection only")
    
    results = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "topology": getattr(cluster, "topology", None),
        "is_galera": is_galera,
        "nodes": [],
        "summary": {
            "primary_nodes": 0,
            "replica_nodes": 0,
            "healthy_replicas": 0,
            "replicas_with_lag": 0,
            "replicas_with_errors": 0,
            "galera_nodes": 0 if is_galera else None,
        }
    }
    
    for node in nodes:
        node_ip = node.ip or node.hostname
        if not node_ip:
            continue
        
        # Use node.role from database (already correct from node list)
        node_role = (node.role or "").lower()
        is_replica = (not is_galera) and node_role in ["replica", "slave", "standby"]
        is_primary = is_galera or node_role in ["primary", "master", "leader"]
        
        node_status = {
            "node_id": str(node.id),
            "node_ip": node_ip,
            "node_role": node.role or "unknown",
            "replication_status": None,
            "error": None
        }
        
        try:
            # Galera: report wsrep_* instead of classic MASTER/SLAVE replication
            if is_galera:
                def _galera_status() -> Optional[Dict[str, Any]]:
                    from ..services.connection_manager import get_cluster_connection_string
                    from urllib.parse import urlparse, unquote_plus
                    cs = (
                        get_cluster_connection_string(cluster, node, "mysql", None, use_monitoring_user=True)
                        or get_cluster_connection_string(cluster, node, "mysql", None, use_management_user=True)
                    )
                    if not cs:
                        return None
                    parsed = urlparse(cs.replace("mysql+pymysql://", "mysql://"))
                    conn = pymysql.connect(
                        host=node_ip,
                        port=parsed.port or mysql_port,
                        user=unquote_plus(parsed.username) if parsed.username else "monitoring",
                        password=unquote_plus(parsed.password) if parsed.password else "",
                        database="mysql",
                        connect_timeout=5,
                        read_timeout=5,
                        cursorclass=pymysql.cursors.DictCursor,
                    )
                    try:
                        with conn.cursor() as cur:
                            cur.execute(
                                "SHOW STATUS WHERE Variable_name IN ("
                                "'wsrep_local_state_comment','wsrep_cluster_size',"
                                "'wsrep_cluster_status','wsrep_ready','wsrep_connected',"
                                "'wsrep_local_state','wsrep_incoming_addresses')"
                            )
                            rows = {r["Variable_name"]: r["Value"] for r in cur.fetchall()}
                        return rows
                    finally:
                        conn.close()

                try:
                    wsrep = await asyncio.to_thread(_galera_status)
                    if wsrep:
                        ready = str(wsrep.get("wsrep_ready", "")).upper() == "ON"
                        node_status["replication_status"] = {
                            "type": "galera",
                            "wsrep_local_state_comment": wsrep.get("wsrep_local_state_comment"),
                            "wsrep_local_state": wsrep.get("wsrep_local_state"),
                            "wsrep_cluster_size": wsrep.get("wsrep_cluster_size"),
                            "wsrep_cluster_status": wsrep.get("wsrep_cluster_status"),
                            "wsrep_ready": wsrep.get("wsrep_ready"),
                            "wsrep_connected": wsrep.get("wsrep_connected"),
                            "wsrep_incoming_addresses": wsrep.get("wsrep_incoming_addresses"),
                            "healthy": ready and str(wsrep.get("wsrep_cluster_status", "")).upper() == "PRIMARY",
                        }
                        results["summary"]["primary_nodes"] += 1
                        if isinstance(results["summary"].get("galera_nodes"), int):
                            results["summary"]["galera_nodes"] += 1
                        if not node_status["replication_status"]["healthy"]:
                            results["summary"]["replicas_with_errors"] += 1
                        results["nodes"].append(node_status)
                        continue
                except Exception as galera_err:
                    logger.warning(f"Galera wsrep status failed for {node_ip}: {galera_err}")

            # Use node.role to determine which command to run
            # If replica → SHOW SLAVE STATUS
            # If primary → SHOW MASTER STATUS
            if is_replica:
                # This is a replica - get SHOW SLAVE STATUS
                logger.info(f"🔍 Getting replication status for REPLICA node {node_ip} (role: {node.role})")
                
                # Try SSH first
                if ssh_config and node_ip:
                    try:
                        slave_status = _get_mysql_slave_status_ssh(node_ip, mysql_port, mysql_root_password, ssh_config)
                        if slave_status:
                            # Convert Seconds_Behind_Master to int if it's a string
                            lag = slave_status.get("Seconds_Behind_Master")
                            if lag is not None:
                                if isinstance(lag, str):
                                    # Handle string values: "NULL", empty string, or numeric string
                                    lag_str = lag.strip().upper()
                                    if lag_str in ("NULL", "NONE", "") or not lag_str:
                                        lag = None
                                    else:
                                        try:
                                            lag = int(lag_str)
                                        except (ValueError, TypeError):
                                            logger.warning(f"Could not convert Seconds_Behind_Master to int for {node_ip}: {lag}")
                                            lag = None
                                elif isinstance(lag, (int, float)):
                                    lag = int(lag)
                                else:
                                    lag = None
                            else:
                                lag = None
                            
                            logger.debug(f"Replication lag for {node_ip}: {lag} (type: {type(lag)}, raw: {slave_status.get('Seconds_Behind_Master')})")
                            
                            node_status["replication_status"] = {
                                "type": "replica",
                                "master_host": slave_status.get("Master_Host", "N/A"),
                                "master_port": slave_status.get("Master_Port", "N/A"),
                                "slave_io_running": slave_status.get("Slave_IO_Running", "No"),
                                "slave_sql_running": slave_status.get("Slave_SQL_Running", "No"),
                                "seconds_behind_master": lag,
                                "replication_lag_seconds": lag,
                                "last_io_error": slave_status.get("Last_IO_Error", ""),
                                "last_sql_error": slave_status.get("Last_SQL_Error", ""),
                                "master_log_file": slave_status.get("Master_Log_File", "N/A"),
                                "read_master_log_pos": slave_status.get("Read_Master_Log_Pos", "N/A"),
                                "relay_master_log_file": slave_status.get("Relay_Master_Log_File", "N/A"),
                                "exec_master_log_pos": slave_status.get("Exec_Master_Log_Pos", "N/A"),
                            }
                            
                            # Update summary
                            if node_status["replication_status"]["slave_io_running"] == "Yes" and \
                               node_status["replication_status"]["slave_sql_running"] == "Yes":
                                results["summary"]["healthy_replicas"] += 1
                            else:
                                results["summary"]["replicas_with_errors"] += 1
                            
                            if node_status["replication_status"]["seconds_behind_master"] and \
                               node_status["replication_status"]["seconds_behind_master"] > 0:
                                results["summary"]["replicas_with_lag"] += 1
                            
                            results["summary"]["replica_nodes"] += 1
                            results["nodes"].append(node_status)
                            continue
                    except Exception as ssh_error:
                        logger.warning(f"❌ Failed to get replication status via SSH for {node_ip}: {ssh_error}", exc_info=True)
                        # Fall through to direct MySQL connection
                
            elif is_primary:
                # This is a primary - get SHOW MASTER STATUS
                logger.info(f"🔍 Getting replication status for PRIMARY node {node_ip} (role: {node.role})")
                
                # Try SSH first
                if ssh_config and node_ip:
                    try:
                        master_status = _get_mysql_master_status_ssh(node_ip, mysql_port, mysql_root_password, ssh_config)
                        if master_status:
                            node_status["replication_status"] = {
                                "type": "primary",
                                "file": master_status.get("File", "N/A"),
                                "position": master_status.get("Position", "N/A"),
                                "binlog_do_db": master_status.get("Binlog_Do_DB", ""),
                                "binlog_ignore_db": master_status.get("Binlog_Ignore_DB", ""),
                            }
                            results["summary"]["primary_nodes"] += 1
                            results["nodes"].append(node_status)
                            continue
                    except Exception as ssh_error:
                        logger.warning(f"❌ Failed to get replication status via SSH for {node_ip}: {ssh_error}", exc_info=True)
                        # Fall through to direct MySQL connection
            else:
                # Unknown role - try to detect
                logger.warning(f"⚠️ Unknown role for node {node_ip}: {node.role}. Attempting to detect...")
            
            # Fallback to direct MySQL connection (or if SSH failed)
            
            # Fallback to direct MySQL connection
            # Try using connection manager first (may have better credentials)
            conn = None
            try:
                logger.info(f"🔍 Attempting direct MySQL connection for node {node_ip} (port {mysql_port})")
                
                # Try with connection manager first (uses management/monitoring user if available)
                from ..services.connection_manager import get_cluster_connection_string
                conn_string = get_cluster_connection_string(cluster, node, "mysql", db, use_management_user=True)
                if not conn_string:
                    conn_string = get_cluster_connection_string(cluster, node, "mysql", db, use_management_user=False)
                
                if conn_string:
                    # Parse connection string
                    from urllib.parse import urlparse, unquote_plus
                    parsed = urlparse(conn_string)
                    conn_user = unquote_plus(parsed.username) if parsed.username else "root"
                    conn_password = unquote_plus(parsed.password) if parsed.password else mysql_root_password
                    conn_host = node_ip  # Always use node IP, not parsed hostname
                    conn_port = parsed.port or mysql_port
                    
                    logger.info(f"🔗 Using connection string credentials for {node_ip}: user={conn_user}")
                    conn = pymysql.connect(
                        host=conn_host,
                        port=conn_port,
                        user=conn_user,
                        password=conn_password,
                        database="mysql",
                        connect_timeout=5,
                        read_timeout=5,
                        write_timeout=5
                    )
                else:
                    # Fallback to root password from labels
                    logger.info(f"🔗 Using root password from labels for {node_ip}")
                    conn = pymysql.connect(
                        host=node_ip,
                        port=mysql_port,
                        user="root",
                        password=mysql_root_password,
                        database="mysql",
                        connect_timeout=5,
                        read_timeout=5,
                        write_timeout=5
                    )
                logger.info(f"✅ Direct MySQL connection successful for {node_ip}")
                
                with conn.cursor(pymysql.cursors.DictCursor) as cursor:
                    if is_replica:
                        # This is a replica - get SHOW SLAVE STATUS
                        logger.info(f"🔍 Getting SHOW SLAVE STATUS for replica node {node_ip}")
                        slave_status = None
                        try:
                            cursor.execute("SHOW REPLICA STATUS")
                            slave_status = cursor.fetchone()
                            # Map MySQL 8.0+ field names to older names for compatibility
                            if slave_status:
                                # Map Source_* to Master_* for compatibility
                                if "Source_Host" in slave_status:
                                    slave_status["Master_Host"] = slave_status.get("Source_Host")
                                if "Source_Port" in slave_status:
                                    slave_status["Master_Port"] = slave_status.get("Source_Port")
                                if "Replica_IO_Running" in slave_status:
                                    slave_status["Slave_IO_Running"] = slave_status.get("Replica_IO_Running")
                                if "Replica_SQL_Running" in slave_status:
                                    slave_status["Slave_SQL_Running"] = slave_status.get("Replica_SQL_Running")
                                if "Source_Log_File" in slave_status:
                                    slave_status["Master_Log_File"] = slave_status.get("Source_Log_File")
                                if "Read_Source_Log_Pos" in slave_status:
                                    slave_status["Read_Master_Log_Pos"] = slave_status.get("Read_Source_Log_Pos")
                                if "Relay_Source_Log_File" in slave_status:
                                    slave_status["Relay_Master_Log_File"] = slave_status.get("Relay_Source_Log_File")
                                if "Exec_Source_Log_Pos" in slave_status:
                                    slave_status["Exec_Master_Log_Pos"] = slave_status.get("Exec_Source_Log_Pos")
                                # MySQL 8+ uses Seconds_Behind_Source
                                if slave_status.get("Seconds_Behind_Master") is None and "Seconds_Behind_Source" in slave_status:
                                    slave_status["Seconds_Behind_Master"] = slave_status.get("Seconds_Behind_Source")
                        except Exception:
                            # Fallback to SHOW SLAVE STATUS for older MySQL versions
                            try:
                                cursor.execute("SHOW SLAVE STATUS")
                                slave_status = cursor.fetchone()
                            except Exception as e:
                                logger.warning(f"Failed to get SHOW SLAVE STATUS for {node_ip}: {e}")
                                slave_status = None
                        
                        if slave_status:
                            if slave_status.get("Seconds_Behind_Master") is None and slave_status.get("Seconds_Behind_Source") is not None:
                                slave_status["Seconds_Behind_Master"] = slave_status.get("Seconds_Behind_Source")
                            # Convert Seconds_Behind_Master to int if it's a string
                            lag = slave_status.get("Seconds_Behind_Master")
                            if lag is not None:
                                if isinstance(lag, str):
                                    # Handle string values: "NULL", empty string, or numeric string
                                    lag_str = lag.strip().upper()
                                    if lag_str in ("NULL", "NONE", "") or not lag_str:
                                        lag = None
                                    else:
                                        try:
                                            lag = int(lag_str)
                                        except (ValueError, TypeError):
                                            logger.warning(f"Could not convert Seconds_Behind_Master to int for {node_ip}: {lag}")
                                            lag = None
                                elif isinstance(lag, (int, float)):
                                    lag = int(lag)
                                else:
                                    lag = None
                            else:
                                lag = None
                            
                            logger.info(f"✅ Got SHOW SLAVE STATUS for replica {node_ip}: Master_Host={slave_status.get('Master_Host')}, Lag={lag} (raw: {slave_status.get('Seconds_Behind_Master')})")
                            node_status["replication_status"] = {
                                "type": "replica",
                                "master_host": slave_status.get("Master_Host", "N/A"),
                                "master_port": slave_status.get("Master_Port", "N/A"),
                                "slave_io_running": slave_status.get("Slave_IO_Running", "No"),
                                "slave_sql_running": slave_status.get("Slave_SQL_Running", "No"),
                                "seconds_behind_master": lag,
                                "replication_lag_seconds": lag,
                                "last_io_error": slave_status.get("Last_IO_Error", ""),
                                "last_sql_error": slave_status.get("Last_SQL_Error", ""),
                                "master_log_file": slave_status.get("Master_Log_File", "N/A"),
                                "read_master_log_pos": slave_status.get("Read_Master_Log_Pos", "N/A"),
                                "relay_master_log_file": slave_status.get("Relay_Master_Log_File", "N/A"),
                                "exec_master_log_pos": slave_status.get("Exec_Master_Log_Pos", "N/A"),
                            }
                            
                            # Update summary
                            if node_status["replication_status"]["slave_io_running"] == "Yes" and \
                               node_status["replication_status"]["slave_sql_running"] == "Yes":
                                results["summary"]["healthy_replicas"] += 1
                            else:
                                results["summary"]["replicas_with_errors"] += 1
                            
                            if node_status["replication_status"]["seconds_behind_master"] and \
                               node_status["replication_status"]["seconds_behind_master"] > 0:
                                results["summary"]["replicas_with_lag"] += 1
                            
                            results["summary"]["replica_nodes"] += 1
                        else:
                            logger.warning(f"⚠️ No SHOW SLAVE STATUS result for replica node {node_ip}")
                            node_status["replication_status"] = {
                                "type": "replica",
                                "message": "Replica node but no active replication status found."
                            }
                            results["summary"]["replica_nodes"] += 1
                    
                    elif is_primary:
                        # This is a primary - get SHOW MASTER STATUS
                        logger.info(f"🔍 Getting SHOW MASTER STATUS for primary node {node_ip}")
                        cursor.execute("SHOW MASTER STATUS")
                        master_status = cursor.fetchone()
                        
                        if master_status:
                            logger.info(f"✅ Got SHOW MASTER STATUS for primary {node_ip}: File={master_status.get('File')}, Position={master_status.get('Position')}")
                            node_status["replication_status"] = {
                                "type": "primary",
                                "file": master_status.get("File", "N/A"),
                                "position": master_status.get("Position", "N/A"),
                                "binlog_do_db": master_status.get("Binlog_Do_DB", ""),
                                "binlog_ignore_db": master_status.get("Binlog_Ignore_DB", ""),
                            }
                            results["summary"]["primary_nodes"] += 1
                        else:
                            logger.warning(f"⚠️ No SHOW MASTER STATUS result for primary node {node_ip} - binary logging may be disabled")
                            node_status["replication_status"] = {
                                "type": "primary",
                                "message": "Primary node but no binary logging status found."
                            }
                            results["summary"]["primary_nodes"] += 1
                    
                    else:
                        # Unknown role - try to detect
                        logger.warning(f"⚠️ Unknown role for {node_ip}, attempting to detect...")
                        # Try SHOW SLAVE STATUS first
                        slave_status = None
                        try:
                            cursor.execute("SHOW REPLICA STATUS")
                            slave_status = cursor.fetchone()
                        except Exception:
                            try:
                                cursor.execute("SHOW SLAVE STATUS")
                                slave_status = cursor.fetchone()
                            except Exception:
                                slave_status = None
                        
                        if slave_status:
                            # Map MySQL 8.0+ field names
                            if "Source_Host" in slave_status:
                                slave_status["Master_Host"] = slave_status.get("Source_Host")
                            if "Replica_IO_Running" in slave_status:
                                slave_status["Slave_IO_Running"] = slave_status.get("Replica_IO_Running")
                            if "Replica_SQL_Running" in slave_status:
                                slave_status["Slave_SQL_Running"] = slave_status.get("Replica_SQL_Running")
                            
                            lag = slave_status.get("Seconds_Behind_Master")
                            if isinstance(lag, str):
                                try:
                                    lag = int(lag) if lag and lag != "NULL" and lag != "" else None
                                except (ValueError, TypeError):
                                    lag = None
                            
                            node_status["node_role"] = "replica"
                            node_status["replication_status"] = {
                                "type": "replica",
                                "master_host": slave_status.get("Master_Host", "N/A"),
                                "master_port": slave_status.get("Master_Port", "N/A"),
                                "slave_io_running": slave_status.get("Slave_IO_Running", "No"),
                                "slave_sql_running": slave_status.get("Slave_SQL_Running", "No"),
                                "seconds_behind_master": lag,
                                "replication_lag_seconds": lag,
                                "master_log_file": slave_status.get("Master_Log_File", "N/A"),
                                "read_master_log_pos": slave_status.get("Read_Master_Log_Pos", "N/A"),
                            }
                            results["summary"]["replica_nodes"] += 1
                        else:
                            # Try SHOW MASTER STATUS
                            cursor.execute("SHOW MASTER STATUS")
                            master_status = cursor.fetchone()
                            if master_status:
                                node_status["node_role"] = "primary"
                                node_status["replication_status"] = {
                                    "type": "primary",
                                    "file": master_status.get("File", "N/A"),
                                    "position": master_status.get("Position", "N/A"),
                                }
                                results["summary"]["primary_nodes"] += 1
                            else:
                                node_status["replication_status"] = {
                                    "type": "unknown",
                                    "message": "Cannot determine replication status."
                                }
                
                results["nodes"].append(node_status)
                
            except Exception as mysql_error:
                error_msg = str(mysql_error)
                logger.error(f"❌ MySQL connection failed for {node_ip}: {error_msg}", exc_info=True)
                node_status["error"] = f"MySQL connection failed: {error_msg}"
                
                # Check if it's an authentication error
                if "Access denied" in error_msg or "1045" in error_msg:
                    logger.warning(f"🔐 Authentication failed for {node_ip}. Password may be incorrect or user may not have privileges.")
                    node_status["error"] = f"Authentication failed. Please check MySQL root password in Vault/labels."
                
                # If we can't connect, use node role from database as fallback
                if node.role:
                    node_status["node_role"] = node.role
                    if node.role in ["primary", "master", "leader"]:
                        results["summary"]["primary_nodes"] += 1
                    elif node.role in ["replica", "slave", "standby"]:
                        results["summary"]["replica_nodes"] += 1
                node_status["replication_status"] = {
                    "type": "unknown",
                    "message": f"Cannot connect to MySQL to check replication status. Error: {error_msg}"
                }
                results["nodes"].append(node_status)
            finally:
                if conn:
                    conn.close()
                    
        except Exception as e:
            logger.error(f"Error getting replication status for node {node_ip}: {e}", exc_info=True)
            node_status["error"] = str(e)
            # If we can't connect, use node role from database as fallback
            if node.role:
                node_status["node_role"] = node.role
                if node.role in ["primary", "master", "leader"]:
                    results["summary"]["primary_nodes"] += 1
                elif node.role in ["replica", "slave", "standby"]:
                    results["summary"]["replica_nodes"] += 1
            node_status["replication_status"] = {
                "type": "unknown",
                "message": f"Error checking replication status: {str(e)}"
            }
            results["nodes"].append(node_status)
    
    _MYSQL_REPL_STATUS_CACHE[cache_key] = (
        _time.monotonic() + _MYSQL_REPL_STATUS_CACHE_TTL_SEC,
        results,
    )
    return results


def _get_mysql_slave_status_ssh(
    node_ip: str,
    mysql_port: int,
    mysql_root_password: str,
    ssh_config: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Get SHOW SLAVE STATUS via SSH"""
    if not PARAMIKO_AVAILABLE:
        return None
    
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    username = ssh_config.get("user", "root")
    key_path = ssh_config.get("key_path")
    password = ssh_config.get("password")
    port = ssh_config.get("port", 22)
    
    try:
        if key_path:
            client.connect(hostname=node_ip, port=port, username=username, key_filename=key_path, timeout=10)
        elif password:
            client.connect(hostname=node_ip, port=port, username=username, password=password, timeout=10)
        else:
            return None
        
        # Execute SHOW SLAVE STATUS or SHOW REPLICA STATUS (MySQL 8.0+)
        # Use MYSQL_PWD environment variable for secure password passing
        # Try SHOW REPLICA STATUS first (MySQL 8.0+), then fallback to SHOW SLAVE STATUS
        # Escape password for shell safety
        import shlex
        escaped_password = shlex.quote(mysql_root_password)
        cmd = f"export MYSQL_PWD={escaped_password} && mysql -u root -P {mysql_port} -e 'SHOW REPLICA STATUS\\G' 2>&1"
        stdin, stdout, stderr = client.exec_command(cmd)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8')
        error_output = stderr.read().decode('utf-8')
        
        # Log for debugging
        if error_output:
            logger.debug(f"SHOW REPLICA STATUS stderr for {node_ip}: {error_output[:200]}")
        logger.debug(f"SHOW REPLICA STATUS output preview for {node_ip}: {output[:300]}")
        
        # If SHOW REPLICA STATUS fails or returns empty, try SHOW SLAVE STATUS (older MySQL versions)
        if exit_status != 0 or not output or 'Empty set' in output or ('Source_Host' not in output and 'Master_Host' not in output):
            logger.debug(f"SHOW REPLICA STATUS failed or empty for {node_ip}, trying SHOW SLAVE STATUS")
            cmd = f"export MYSQL_PWD={escaped_password} && mysql -u root -P {mysql_port} -e 'SHOW SLAVE STATUS\\G' 2>&1"
            stdin, stdout, stderr = client.exec_command(cmd)
            exit_status = stdout.channel.recv_exit_status()
            output = stdout.read().decode('utf-8')
            error_output = stderr.read().decode('utf-8')
            
            if error_output:
                logger.debug(f"SHOW SLAVE STATUS stderr for {node_ip}: {error_output[:200]}")
            logger.debug(f"SHOW SLAVE STATUS output preview for {node_ip}: {output[:300]}")
        
        if exit_status != 0:
            logger.warning(f"MySQL command failed for {node_ip} with exit status {exit_status}")
            if error_output:
                logger.warning(f"Error output: {error_output[:500]}")
            return None
        
        if not output or 'Empty set' in output:
            logger.debug(f"No output or empty set for {node_ip}")
            return None
        
        # Check for both MySQL 8.0+ (Source_Host) and older versions (Master_Host)
        if 'Source_Host' not in output and 'Master_Host' not in output:
            logger.debug(f"Output for {node_ip} does not contain Master_Host or Source_Host. Output preview: {output[:200]}")
            return None
        
        logger.debug(f"Found replication status in output for {node_ip}, parsing...")
        
        # Parse output (format: Key: Value)
        # Handle both MySQL 8.0+ (Source_*) and older versions (Master_*)
        # Output format from SHOW SLAVE STATUS\G:
        # *************************** 1. row ***************************
        #                Key: Value
        result = {}
        for line in output.split('\n'):
            line = line.strip()
            # Skip separator lines (*****)
            if line.startswith('*') or not line:
                continue
            if ':' in line:
                key, value = line.split(':', 1)
                key = key.strip()
                value = value.strip()
                # Skip empty values or keys
                if not key:
                    continue
                result[key] = value
                # Map MySQL 8.0+ field names to older names for compatibility
                if key == "Source_Host":
                    result["Master_Host"] = value
                elif key == "Source_Port":
                    result["Master_Port"] = value
                elif key == "Replica_IO_Running":
                    result["Slave_IO_Running"] = value
                elif key == "Replica_SQL_Running":
                    result["Slave_SQL_Running"] = value
                elif key == "Source_Log_File":
                    result["Master_Log_File"] = value
                elif key == "Read_Source_Log_Pos":
                    result["Read_Master_Log_Pos"] = value
                elif key == "Relay_Source_Log_File":
                    result["Relay_Master_Log_File"] = value
                elif key == "Exec_Source_Log_Pos":
                    result["Exec_Master_Log_Pos"] = value
                elif key == "Last_IO_Error":
                    result["Last_IO_Error"] = value
                elif key == "Last_SQL_Error":
                    result["Last_SQL_Error"] = value
                # Also map Seconds_Behind_Master (same in both versions)
                elif key in ("Seconds_Behind_Master", "Seconds_Behind_Source"):
                    value_stripped = value.strip().upper() if value else ""
                    parsed_lag = None
                    if value_stripped not in ("NULL", "NONE", "") and value_stripped:
                        try:
                            parsed_lag = int(value_stripped)
                        except (ValueError, TypeError):
                            logger.warning(f"Could not parse {key} value '{value}' as integer")
                    result["Seconds_Behind_Master"] = parsed_lag
                    if key == "Seconds_Behind_Source":
                        result["Seconds_Behind_Source"] = parsed_lag
        
        # Log for debugging
        if result and ("Master_Host" in result or "Source_Host" in result):
            logger.info(f"✅ Successfully parsed slave status for {node_ip}: Master_Host={result.get('Master_Host')}, IO_Running={result.get('Slave_IO_Running')}, SQL_Running={result.get('Slave_SQL_Running')}, Lag={result.get('Seconds_Behind_Master')}")
            return result
        elif result:
            logger.warning(f"⚠️ Parsed slave status for {node_ip} but no Master_Host found. Keys: {list(result.keys())[:10]}")
            # Still return if we have some data, might be useful
            return result if len(result) > 5 else None
        else:
            logger.warning(f"⚠️ No data parsed from output for {node_ip}")
            return None
        
    except Exception as e:
        logger.warning(f"Failed to get slave status via SSH for {node_ip}: {e}")
        return None
    finally:
        client.close()


def _get_mysql_master_status_ssh(
    node_ip: str,
    mysql_port: int,
    mysql_root_password: str,
    ssh_config: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Get SHOW MASTER STATUS via SSH"""
    if not PARAMIKO_AVAILABLE:
        return None
    
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    username = ssh_config.get("user", "root")
    key_path = ssh_config.get("key_path")
    password = ssh_config.get("password")
    port = ssh_config.get("port", 22)
    
    try:
        if key_path:
            client.connect(hostname=node_ip, port=port, username=username, key_filename=key_path, timeout=10)
        elif password:
            client.connect(hostname=node_ip, port=port, username=username, password=password, timeout=10)
        else:
            return None
        
        # Execute SHOW MASTER STATUS\G and parse output
        # Use MYSQL_PWD environment variable for secure password passing
        import shlex
        escaped_password = shlex.quote(mysql_root_password)
        cmd = f"export MYSQL_PWD={escaped_password} && mysql -u root -P {mysql_port} -e 'SHOW MASTER STATUS\\G' 2>&1"
        stdin, stdout, stderr = client.exec_command(cmd)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8')
        error_output = stderr.read().decode('utf-8')
        
        if exit_status != 0:
            logger.debug(f"SHOW MASTER STATUS failed for {node_ip} with exit status {exit_status}")
            if error_output:
                logger.debug(f"Error output: {error_output[:200]}")
            return None
        
        if not output or 'Empty set' in output or 'File' not in output:
            logger.debug(f"No valid output from SHOW MASTER STATUS for {node_ip}")
            return None
        
        # Parse output (format: Key: Value)
        # Output format from SHOW MASTER STATUS\G:
        # *************************** 1. row ***************************
        #                Key: Value
        result = {}
        for line in output.split('\n'):
            line = line.strip()
            # Skip separator lines (*****)
            if line.startswith('*') or not line:
                continue
            if ':' in line:
                key, value = line.split(':', 1)
                key = key.strip()
                value = value.strip()
                # Skip empty keys
                if not key:
                    continue
                result[key] = value
        
        # Log for debugging
        if result and "File" in result:
            logger.info(f"Successfully parsed master status for {node_ip}: File={result.get('File')}, Position={result.get('Position')}")
        
        return result if result and "File" in result else None
        
    except Exception as e:
        logger.warning(f"Failed to get master status via SSH for {node_ip}: {e}")
        return None
    finally:
        client.close()


def _get_mysql_read_only_ssh(
    node_ip: str,
    mysql_port: int,
    mysql_root_password: str,
    ssh_config: Dict[str, Any]
) -> Optional[bool]:
    """Get read_only variable via SSH"""
    if not PARAMIKO_AVAILABLE:
        return None
    
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    username = ssh_config.get("user", "root")
    key_path = ssh_config.get("key_path")
    password = ssh_config.get("password")
    port = ssh_config.get("port", 22)
    
    try:
        if key_path:
            client.connect(hostname=node_ip, port=port, username=username, key_filename=key_path, timeout=10)
        elif password:
            client.connect(hostname=node_ip, port=port, username=username, password=password, timeout=10)
        else:
            return None
        
        cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"SHOW VARIABLES LIKE 'read_only'\" 2>/dev/null | grep read_only | awk '{{print $2}}'"
        stdin, stdout, stderr = client.exec_command(cmd)
        exit_status = stdout.channel.recv_exit_status()
        
        if exit_status != 0:
            return None
        
        output = stdout.read().decode('utf-8').strip()
        return output.upper() == "ON"
        
    except Exception as e:
        logger.warning(f"Failed to get read_only via SSH for {node_ip}: {e}")
        return None
    finally:
        client.close()


@router.post("/sync-all-prometheus-targets")
async def sync_all_prometheus_targets(
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Sync/refresh Prometheus service discovery targets for ALL clusters.
    
    This endpoint is useful after:
    - Server restart
    - Prometheus restart
    - Network changes
    - Exporter port changes
    
    This will:
    - Probe each node to detect the correct postgres_exporter port (9187 or 9188)
    - Update Prometheus service discovery files with correct ports
    - Add proper labels (cluster, cluster_id, cluster_name, engine, role)
    
    Returns summary of sync results for all clusters.
    """
    from ..scripts.refresh_prom_sd import refresh_cluster_targets
    import os
    
    print(f"   [INFO] Syncing Prometheus targets for ALL clusters...")
    base_dir = default_prom_sd_dir()
    
    # Get all clusters
    clusters = db.query(Cluster).all()
    
    if not clusters:
        return {
            "message": "No clusters found",
            "total_clusters": 0,
            "synced_clusters": 0,
            "failed_clusters": 0,
            "results": []
        }
    
    results = []
    synced_count = 0
    failed_count = 0
    
    for cluster in clusters:
        try:
            print(f"   [INFO] Syncing Prometheus targets for cluster {cluster.name} ({cluster.id})")
            result = refresh_cluster_targets(db, cluster, base_dir)
            
            if result.get("updated"):
                synced_count += 1
                results.append({
                    "cluster_id": str(cluster.id),
                    "cluster_name": cluster.name,
                    "status": "success",
                    "target_count": result.get("target_count", 0),
                    "targets": result.get("targets", [])
                })
            else:
                failed_count += 1
                results.append({
                    "cluster_id": str(cluster.id),
                    "cluster_name": cluster.name,
                    "status": "skipped",
                    "reason": result.get("reason", "No nodes or services to sync")
                })
        except Exception as e:
            failed_count += 1
            logger.error(f"Failed to sync Prometheus targets for cluster {cluster.id}: {e}", exc_info=True)
            results.append({
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name,
                "status": "error",
                "error": str(e)
            })
    
    print(f"   [INFO] ✅ Prometheus targets sync completed: {synced_count} synced, {failed_count} failed/skipped out of {len(clusters)} total")
    
    return {
        "message": f"Prometheus service discovery targets sync completed for {len(clusters)} cluster(s)",
        "total_clusters": len(clusters),
        "synced_clusters": synced_count,
        "failed_clusters": failed_count,
        "results": results,
        "note": "Please wait 30-60 seconds for Prometheus to refresh its service discovery (refresh_interval: 30s)"
    }

class AuditLoggingRequest(BaseModel):
    enabled: bool

@router.post("/{cluster_id}/audit-logging")
def toggle_audit_logging(
    cluster_id: str,
    req: AuditLoggingRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Enable or disable audit logging for a cluster"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get existing labels and ensure it's a dict
    existing_labels = cluster.labels or {}
    if isinstance(existing_labels, str):
        import json
        try:
            existing_labels = json.loads(existing_labels)
        except (json.JSONDecodeError, TypeError):
            existing_labels = {}
    
    if not isinstance(existing_labels, dict):
        existing_labels = {}
    
    # Update audit_logging flag
    labels = existing_labels.copy()
    labels["audit_logging"] = req.enabled
    
    # Save to database
    from sqlalchemy.orm.attributes import flag_modified
    cluster.labels = labels
    flag_modified(cluster, "labels")
    cluster.updated_at = datetime.now(timezone.utc)
    db.commit()
    
    return {
        "cluster_id": cluster_id,
        "audit_logging_enabled": req.enabled,
        "message": f"Audit logging {'enabled' if req.enabled else 'disabled'} successfully"
    }

class ClusterUpdateRequest(BaseModel):
    name: Optional[str] = None
    labels: Optional[Dict[str, Any]] = None
    environment: Optional[str] = None
    region: Optional[str] = None

@router.put("/{cluster_id}")
def update_cluster(
    cluster_id: str,
    req: ClusterUpdateRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Update cluster details (name, labels, environment, region)"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Update name if provided
    if req.name is not None:
        cluster.name = req.name
    
    # Update environment if provided
    if req.environment is not None:
        cluster.environment = req.environment
    
    # Update region if provided
    if req.region is not None:
        cluster.region = req.region
    
    # Update labels if provided (merge with existing)
    if req.labels is not None:
        existing_labels = cluster.labels or {}
        if isinstance(existing_labels, str):
            import json
            try:
                existing_labels = json.loads(existing_labels)
            except (json.JSONDecodeError, TypeError):
                existing_labels = {}
        
        if not isinstance(existing_labels, dict):
            existing_labels = {}
        
        # Merge labels; never persist password keys in labels (Vault only)
        labels = existing_labels.copy()
        labels.update(req.labels)
        from ..services.connection_manager import strip_password_labels

        cluster.labels = strip_password_labels(labels)
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(cluster, "labels")

    cluster.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(cluster)

    return {
        "id": str(cluster.id),
        "name": cluster.name,
        "environment": cluster.environment,
        "region": cluster.region,
        "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
        "message": "Cluster updated successfully"
    }

class ScheduleMaintenanceRequest(BaseModel):
    title: str
    description: Optional[str] = None
    window_start: Optional[datetime] = None
    window_end: Optional[datetime] = None
    pre_checks: Optional[List[str]] = []
    steps: Optional[List[str]] = []
    rollback_steps: Optional[List[str]] = []

@router.post("/{cluster_id}/schedule-maintenance")
def schedule_maintenance(
    cluster_id: str,
    req: ScheduleMaintenanceRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Schedule a maintenance window for a cluster.
    
    Creates a change plan with maintenance window that can be executed later.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if not req.window_start or not req.window_end:
        raise HTTPException(status_code=400, detail="window_start and window_end are required")
    if req.window_end <= req.window_start:
        raise HTTPException(
            status_code=400,
            detail="window_end must be greater than window_start"
        )
    
    now = datetime.now(timezone.utc)
    
    payload = {
        "change_type": "maintenance",
        "title": req.title,
        "description": req.description,
        "scope": {
            "engine": cluster.engine,
        },
        "source": {
            "origin_panel": "maintenance_operations",
        },
        "plan": {
            "pre_checks": req.pre_checks or [],
            "steps": req.steps or [],
            "rollback_steps": req.rollback_steps or [],
        },
        "schedule": {
            "window_start": req.window_start.isoformat() if req.window_start else None,
            "window_end": req.window_end.isoformat() if req.window_end else None,
        },
        "metadata": {
            "created_at": now.isoformat(),
        },
    }
    
    job = Job(
        id=str(uuid.uuid4()),
        type="change_plan",
        cluster_id=cluster.id,
        payload=payload,
        status="scheduled",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    
    return {
        "job_id": str(job.id),
        "status": job.status,
        "cluster_id": cluster_id,
        "title": req.title,
        "window_start": req.window_start.isoformat() if req.window_start else None,
        "window_end": req.window_end.isoformat() if req.window_end else None,
        "message": "Maintenance window scheduled. Alerts for this cluster stay silenced until the window ends."
    }


def _maintenance_window_from_job(job: Job) -> Optional[Dict[str, Any]]:
    payload = job.payload if isinstance(job.payload, dict) else {}
    if job.type == "change_plan" and payload.get("change_type") not in (None, "maintenance"):
        return None
    schedule = payload.get("schedule") if isinstance(payload.get("schedule"), dict) else payload
    start = schedule.get("window_start")
    end = schedule.get("window_end")
    if not start or not end:
        return None
    now = datetime.now(timezone.utc)
    try:
        start_dt = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(str(end).replace("Z", "+00:00"))
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if job.status in ("cancelled", "failed"):
        state = job.status
    elif start_dt <= now <= end_dt:
        state = "active"
    elif now < start_dt:
        state = "upcoming"
    else:
        state = "ended"
    return {
        "id": str(job.id),
        "title": payload.get("title") or payload.get("description") or "Maintenance",
        "description": payload.get("description"),
        "window_start": start_dt.isoformat(),
        "window_end": end_dt.isoformat(),
        "status": job.status,
        "state": state,
        "silences_alerts": state == "active",
    }


@router.get("/{cluster_id}/maintenance-windows")
def list_maintenance_windows(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    jobs = db.query(Job).filter(
        Job.cluster_id == cluster.id,
        Job.type.in_(["change_plan", "node_action:schedule_maintenance"]),
    ).order_by(Job.created_at.desc()).limit(50).all()
    windows = []
    for job in jobs:
        item = _maintenance_window_from_job(job)
        if item:
            windows.append(item)
    return {"windows": windows}


@router.delete("/{cluster_id}/maintenance-windows/{job_id}")
def cancel_maintenance_window(cluster_id: str, job_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    job = db.query(Job).filter(Job.id == job_id, Job.cluster_id == cluster_id).one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Maintenance window not found")
    job.status = "cancelled"
    job.completed_at = datetime.utcnow()
    db.commit()
    return {"id": str(job.id), "status": "cancelled"}


class UpgradeClusterRequest(BaseModel):
    target_version: str
    maintenance_window_start: Optional[datetime] = None
    maintenance_window_end: Optional[datetime] = None
    description: Optional[str] = None

@router.post("/{cluster_id}/upgrade")
def upgrade_cluster(
    cluster_id: str,
    req: UpgradeClusterRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Upgrade cluster to a new version.
    
    Creates a job to upgrade the cluster engine version.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    engine_key = (cluster.engine or "").lower()
    is_mariadb_family = engine_key in ("mariadb", "mysql", "percona")

    # For MariaDB/MySQL/Percona: if cluster is already on target (detected from node), return friendly message
    # so we don't show "Version not supported" when already up to date
    if is_mariadb_family:
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        first_node = next((n for n in nodes if n.role in ("primary", "leader", "master")), nodes[0] if nodes else None)
        if first_node:
            detected = _detect_mariadb_version_from_node(cluster, first_node, db)
            if detected:
                _display, normalized = detected
                target_normalized = _normalize_mariadb_version_for_comparison(req.target_version)
                if normalized == target_normalized:
                    raise HTTPException(
                        status_code=400,
                        detail="Cluster is already on this version (or newer). No upgrade needed."
                    )

    # Validate version
    supported_versions = SUPPORTED_ENGINE_VERSIONS.get(engine_key)
    if supported_versions:
        # For PostgreSQL, allow minor versions like "17.1" if major version "17" is supported
        target_major = req.target_version.split(".")[0]
        if req.target_version not in supported_versions and target_major not in supported_versions:
            raise HTTPException(
                status_code=400,
                detail=f"Version '{req.target_version}' is not supported for engine '{cluster.engine}'. "
                       f"Supported versions: {', '.join(supported_versions)}"
            )
    
    # Check if already on target version
    if cluster.version == req.target_version:
        raise HTTPException(
            status_code=400,
            detail=f"Cluster is already on version {req.target_version}"
        )

    try:
        from ..services.engine_support import refuse_major_upgrade

        refuse_major_upgrade(cluster.version, req.target_version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    
    # Validate maintenance window if provided
    if req.maintenance_window_start and req.maintenance_window_end:
        if req.maintenance_window_end <= req.maintenance_window_start:
            raise HTTPException(
                status_code=400,
                detail="maintenance_window_end must be greater than maintenance_window_start"
            )
    
    # Create upgrade job
    payload = {
        "current_version": cluster.version,
        "target_version": req.target_version,
        "description": req.description or f"Upgrade {cluster.engine} from {cluster.version} to {req.target_version}",
        "maintenance_window_start": req.maintenance_window_start.isoformat() if req.maintenance_window_start else None,
        "maintenance_window_end": req.maintenance_window_end.isoformat() if req.maintenance_window_end else None,
    }
    
    job = Job(
        id=str(uuid.uuid4()),
        type="upgrade_cluster",
        cluster_id=cluster.id,
        payload=payload,
        status="queued",
        started_at=None,
        completed_at=None,
        logs_uri=None,
        error_message=None,
    )
    db.add(job)
    cluster.status = "upgrading"
    db.commit()
    
    # Enqueue Celery task for upgrade
    from ..tasks.upgrade import perform_cluster_upgrade
    perform_cluster_upgrade.delay(
        cluster_id=str(cluster.id),
        job_id=str(job.id),
        target_version=req.target_version,
        backup_before_upgrade=True
    )
    
    return {
        "cluster": {
            "id": str(cluster.id),
            "name": cluster.name,
            "current_version": cluster.version,
            "target_version": req.target_version,
            "status": cluster.status
        },
        "job": {
            "id": str(job.id),
            "type": job.type,
            "status": job.status
        },
        "message": f"Upgrade job created: {cluster.version} → {req.target_version}"
    }

class ChangeRPCTokenRequest(BaseModel):
    new_token: str

@router.post("/{cluster_id}/rpc-token")
def change_rpc_token(
    cluster_id: str,
    req: ChangeRPCTokenRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Change the RPC API token for a cluster.
    
    The RPC token is used for secure communication between the control plane
    and cluster nodes for remote procedure calls (RPC). Changing the token
    will require updating the token on all cluster nodes.
    
    Effects:
    - Updates the RPC token stored in cluster labels/metadata
    - Creates a job to propagate the new token to all cluster nodes
    - Old token will be invalidated once the job completes
    - All RPC operations will use the new token after propagation
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if not req.new_token or len(req.new_token.strip()) < 8:
        raise HTTPException(
            status_code=400,
            detail="RPC token must be at least 8 characters long"
        )
    
    # Get existing labels and ensure it's a dict
    existing_labels = cluster.labels or {}
    if isinstance(existing_labels, str):
        try:
            existing_labels = json.loads(existing_labels)
        except (json.JSONDecodeError, TypeError):
            existing_labels = {}
    
    if not isinstance(existing_labels, dict):
        existing_labels = {}
    
    # Store old token for reference (optional, for rollback)
    old_token = existing_labels.get("rpc_token")
    
    # Update RPC token in labels
    labels = existing_labels.copy()
    labels["rpc_token"] = req.new_token
    labels["rpc_token_updated_at"] = datetime.now(timezone.utc).isoformat()
    
    # Save to database
    from sqlalchemy.orm.attributes import flag_modified
    cluster.labels = labels
    flag_modified(cluster, "labels")
    cluster.updated_at = datetime.now(timezone.utc)
    
    # Create job to propagate token to nodes
    payload = {
        "old_token": old_token,
        "new_token": req.new_token,
        "cluster_id": str(cluster.id),
    }
    
    job = Job(
        id=str(uuid.uuid4()),
        type="change_rpc_token",
        cluster_id=cluster.id,
        payload=payload,
        status="queued",
    )
    db.add(job)
    db.commit()

    from ..tasks.rpc_token import propagate_rpc_token
    propagate_rpc_token.delay(str(job.id))
    
    return {
        "cluster_id": cluster_id,
        "job_id": str(job.id),
        "message": "RPC token change job created. Token will be propagated to all nodes.",
        "note": "The new token will be active after the propagation job completes."
    }

@router.get("/{cluster_id}/verify-pg-settings")
async def verify_pg_settings_metrics(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Verify that postgres_exporter is exposing pg_settings metrics on all nodes.
    
    This endpoint will:
    - Check each node to see if postgres_exporter is running
    - Verify that pg_settings metrics are exposed on the exporter endpoint
    - Check if custom queries file exists and is configured
    - Provide actionable recommendations if issues are found
    
    Args:
        cluster_id: Cluster UUID or cluster name
    """
    import httpx
    import os
    
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail="SSH verification is not available. Please install paramiko: pip install paramiko"
        )
    
    import paramiko
    
    # Try UUID first
    try:
        cluster_uuid = uuid.UUID(cluster_id)
        cluster = db.query(Cluster).filter(Cluster.id == cluster_uuid).one_or_none()
    except ValueError:
        # Not a valid UUID, try by name
        cluster = db.query(Cluster).filter(Cluster.name == cluster_id).one_or_none()
    
    if not cluster:
        raise HTTPException(
            status_code=404, 
            detail=f"Cluster not found: '{cluster_id}'"
        )
    
    nodes = cluster.nodes or []
    if not nodes:
        return {
            "cluster_id": cluster_id,
            "status": "no_nodes",
            "message": "No nodes found in cluster",
            "nodes": [],
        }
    
    results = []
    all_ok = True
    
    for node in nodes:
        if not node.ip:
            continue
            
        node_result = {
            "node_ip": node.ip,
            "node_role": node.role or "unknown",
            "exporter_running": False,
            "exporter_port": None,
            "pg_settings_found": False,
            "custom_queries_file_exists": None,
            "issues": [],
            "recommendations": [],
        }
        
        # Check exporter port (try both 9187 and 9188)
        exporter_port = None
        for port in [9187, 9188]:
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    response = await client.get(f"http://{node.ip}:{port}/metrics")
                    if response.status_code == 200:
                        exporter_port = port
                        node_result["exporter_running"] = True
                        node_result["exporter_port"] = port
                        
                        # Check if pg_settings metrics are present
                        metrics_text = response.text
                        if "pg_settings" in metrics_text or "pg_settings_numeric_value" in metrics_text:
                            node_result["pg_settings_found"] = True
                        else:
                            node_result["pg_settings_found"] = False
                            node_result["issues"].append("postgres_exporter is running but pg_settings metrics are not exposed")
                            node_result["recommendations"].append(
                                "1. Verify custom queries file exists: /etc/postgres_exporter/custom-queries.yml\n"
                                "2. Check if PG_EXPORTER_EXTEND_QUERY_PATH is set in systemd service\n"
                                "3. Restart postgres_exporter: sudo systemctl restart postgres_exporter"
                            )
                        break
            except Exception:
                continue
        
        if not exporter_port:
            node_result["issues"].append("postgres_exporter is not accessible on ports 9187 or 9188")
            node_result["recommendations"].append(
                "1. Check if postgres_exporter is running: systemctl status postgres_exporter\n"
                "2. Check which port it's listening on: ss -tuln | grep -E '918[78]'\n"
                "3. Verify firewall allows access to exporter port"
            )
            all_ok = False
        
        # Try to check custom queries file via SSH (if SSH credentials available)
        try:
            ssh_config = {}
            if cluster.labels and isinstance(cluster.labels, dict):
                ssh_config = cluster.labels.get("ssh", {}) or cluster.labels.get("ssh_config", {})
            
            if ssh_config and (ssh_config.get("user") and ssh_config.get("key_path")):
                ssh = paramiko.SSHClient()
                ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                
                try:
                    key_path = os.path.expanduser(ssh_config.get("key_path"))
                    ssh.connect(
                        hostname=node.ip,
                        port=ssh_config.get("port", 22),
                        username=ssh_config.get("user"),
                        key_filename=key_path,
                        timeout=10
                    )
                    
                    # Check if custom queries file exists
                    stdin, stdout, stderr = ssh.exec_command(
                        "test -f /etc/postgres_exporter/custom-queries.yml && echo 'exists' || echo 'missing'",
                        timeout=5
                    )
                    file_exists = stdout.read().decode().strip() == "exists"
                    node_result["custom_queries_file_exists"] = file_exists
                    
                    if not file_exists:
                        node_result["issues"].append("Custom queries file not found at /etc/postgres_exporter/custom-queries.yml")
                        node_result["recommendations"].append(
                            "Deploy custom queries file using Ansible role: prometheus_exporters"
                        )
                    
                    # Check if PG_EXPORTER_EXTEND_QUERY_PATH is set in systemd service
                    stdin, stdout, stderr = ssh.exec_command(
                        "systemctl show postgres_exporter 2>/dev/null | grep -i PG_EXPORTER_EXTEND_QUERY_PATH || echo 'not_set'",
                        timeout=5
                    )
                    env_check = stdout.read().decode().strip()
                    if "not_set" in env_check or not env_check:
                        node_result["issues"].append("PG_EXPORTER_EXTEND_QUERY_PATH environment variable not set in systemd service")
                        node_result["recommendations"].append(
                            "Update systemd service to include: Environment=\"PG_EXPORTER_EXTEND_QUERY_PATH=/etc/postgres_exporter/custom-queries.yml\"\n"
                            "Then restart: sudo systemctl daemon-reload && sudo systemctl restart postgres_exporter"
                        )
                    
                except Exception as e:
                    print(f"   [WARN] Could not check custom queries via SSH for {node.ip}: {e}")
                finally:
                    ssh.close()
        except Exception as e:
            print(f"   [WARN] Could not establish SSH connection to {node.ip}: {e}")
        
        if node_result["issues"]:
            all_ok = False
        
        results.append(node_result)
    
    return {
        "cluster_id": cluster_id,
        "cluster_name": cluster.name,
        "status": "ok" if all_ok else "issues_found",
        "summary": {
            "total_nodes": len(results),
            "nodes_with_issues": sum(1 for r in results if r["issues"]),
            "nodes_with_pg_settings": sum(1 for r in results if r["pg_settings_found"]),
        },
        "nodes": results,
        "recommendations": [
            "If pg_settings metrics are missing, ensure:",
            "1. Custom queries file is deployed: /etc/postgres_exporter/custom-queries.yml",
            "2. Systemd service has PG_EXPORTER_EXTEND_QUERY_PATH environment variable set",
            "3. postgres_exporter service is restarted after deploying custom queries",
            "4. Sync Prometheus targets: POST /clusters/{cluster_id}/sync-prometheus-targets",
            "5. Wait 30-60 seconds for Prometheus to refresh service discovery",
        ] if not all_ok else [],
    }


async def _get_exporter_variables(cluster, nodes, generated_at: str, engine_lower: str) -> Dict[str, Any]:
    """Snapshot a small set of MongoDB or ClickHouse settings from Prometheus."""
    is_mongo = "mongo" in engine_lower
    is_redis = "redis" in engine_lower or "valkey" in engine_lower
    specs = (
        [
            ("maxmemory", "Max memory", "bytes", "memory", 'max(redis_memory_max_bytes{instance=~"{ip}(:.*)?"})'),
            ("used_memory", "Used memory", "bytes", "memory", 'max(redis_memory_used_bytes{instance=~"{ip}(:.*)?"})'),
            ("maxclients", "Max clients", "connections", "connections", 'max(redis_config_maxclients{instance=~"{ip}(:.*)?"})'),
            ("connected_clients", "Connected clients", "connections", "connections", 'max(redis_connected_clients{instance=~"{ip}(:.*)?"})'),
            ("timeout", "Client timeout", "seconds", "connections", 'max(redis_config_timeout{instance=~"{ip}(:.*)?"})'),
        ]
        if is_redis
        else [
            ("wiredTigerCacheSizeBytes", "WiredTiger cache max", "bytes", "memory", 'max(mongodb_ss_wt_cache_maximum_bytes_configured{instance=~"{ip}(:.*)?"})'),
            ("wiredTigerCacheUsedBytes", "WiredTiger cache used", "bytes", "memory", 'max(mongodb_ss_wt_cache_bytes_currently_in_the_cache{instance=~"{ip}(:.*)?"})'),
            ("connectionsCurrent", "Current connections", "connections", "connections", 'max(mongodb_ss_connections{conn_type="current",instance=~"{ip}(:.*)?"})'),
            ("connectionsAvailable", "Available connections", "connections", "connections", 'max(mongodb_ss_connections{conn_type="available",instance=~"{ip}(:.*)?"})'),
            ("replicationLag", "Replication lag", "seconds", "replication", 'max(mongodb_mongod_replset_member_replication_lag{instance=~"{ip}(:.*)?"})'),
        ]
        if is_mongo
        else [
            ("tcp_connections", "TCP connections", "connections", "connections", 'max(ClickHouseMetrics_TCPConnection{instance=~"{ip}(:.*)?"})'),
            ("memory_tracking", "Memory tracking", "bytes", "memory", 'max(ClickHouseMetrics_MemoryTracking{instance=~"{ip}(:.*)?"})'),
            ("replicas_max_delay", "Replica max absolute delay", "seconds", "replication", 'max(ClickHouseAsyncMetrics_ReplicasMaxAbsoluteDelay{instance=~"{ip}(:.*)?"})'),
            ("max_part_count", "Max part count per partition", "parts", "storage", 'max(ClickHouseAsyncMetrics_MaxPartCountForPartition{instance=~"{ip}(:.*)?"})'),
        ]
    )
    prom = build_prometheus_client(cluster)
    node_rows = []
    for node in nodes:
        ip = node.ip or ""
        variables = []
        for name, display, unit, category, query in specs:
            value = None
            try:
                escaped = ip.replace(".", "[.]")
                result = await prom.query(query.replace("{ip}", escaped))
                rows = (result or {}).get("data", {}).get("result", [])
                if rows and len(rows[0].get("value", [])) > 1:
                    raw = float(rows[0]["value"][1])
                    value = int(raw) if raw.is_integer() else round(raw, 2)
            except Exception:
                value = None
            variables.append({
                "name": name,
                "display_name": display,
                "value": value,
                "unit": unit,
                "value_type": "integer",
                "category": category,
                "description": display,
                "collected_at": generated_at,
            })
        node_rows.append({
            "node_id": str(node.id),
            "hostname": node.hostname,
            "ip": node.ip,
            "role": node.role,
            "state": getattr(node, "state", None),
            "zone": getattr(node, "zone", None),
            "instance": ip,
            "variables": variables,
        })
    return {
        "cluster_id": str(cluster.id),
        "generated_at": generated_at,
        "nodes": node_rows,
    }


@router.get("/{cluster_id}/metrics/db-variables")
async def get_database_variables(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve database configuration variables per node via Prometheus (PostgreSQL) or direct database query (MySQL)."""

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    variable_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if variable_labels.get("cluster_type") == "cloud_managed":
        from ..services.cloud_sql import database_variables
        payload = await asyncio.to_thread(database_variables, cluster)
        if payload is None:
            return {
                "cluster_id": cluster_id,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "nodes": [],
                "error": "Database password is not in Vault.",
            }
        return payload

    generated_at = datetime.now(timezone.utc).isoformat()
    nodes = cluster.nodes if cluster.nodes else []

    if not nodes:
        return {
            "cluster_id": cluster_id,
            "generated_at": generated_at,
            "nodes": [],
        }

    # Detect engine type
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")

    # For MySQL, query directly from database instead of Prometheus
    if is_mysql:
        return await _get_mysql_variables(cluster_id, cluster, nodes, generated_at, db)
    if (
        "mongo" in engine_lower
        or engine_lower == "clickhouse"
        or "redis" in engine_lower
        or "valkey" in engine_lower
    ):
        return await _get_exporter_variables(cluster, nodes, generated_at, engine_lower)

    # For PostgreSQL, use Prometheus (existing logic)
    prom_client = build_prometheus_client(cluster)

    try:
        metric_results: Dict[str, Dict[str, Any]] = {}

        # Build cluster filter if cluster name is available
        cluster_name = cluster.name if cluster else None
        cluster_filter = f'cluster="{cluster_name}"' if cluster_name else None
        
        # Get node IPs for instance matching
        node_ips = [node.ip for node in nodes if node.ip]
        node_hostnames = [node.hostname for node in nodes if node.hostname]
        
        # Build instance filter regex from node IPs (both postgres_exporter ports).
        # PromQL uses Go strings — escape dots as [.], not re.escape()'s \.
        instance_filter_parts = []
        for ip in node_ips:
            escaped_ip = ip.replace(".", "[.]")
            for port in [9187, 9188]:
                instance_filter_parts.append(f"{escaped_ip}:{port}")
        instance_filter_regex = "|".join(instance_filter_parts) if instance_filter_parts else None
        
        if instance_filter_regex:
            print(f"   [DEBUG] Instance filter regex (trying both ports 9187 and 9188 for all nodes): {instance_filter_regex}")
            print(f"   [DEBUG] This will match metrics from either port 9187 or 9188 for nodes: {node_ips}")
        
        # First, try to get all pg_settings at once (more efficient)
        all_settings_metric = 'pg_settings_numeric_value'
        all_settings_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
        
        try:
            # Try query without filters first, then with filters if needed
            # This ensures we always get data if available, even without perfect filtering
            query_candidates = []
            
            # 1. Try without any filters first (most likely to succeed if Prometheus has all metrics)
            query_candidates.append(all_settings_metric)
            
            # 2. Try with instance filter only (in case cluster label is missing)
            # Instance filter includes BOTH ports (9187 and 9188) for all nodes - this ensures we catch metrics regardless of which port is used
            if instance_filter_regex:
                query_candidates.append(f'{all_settings_metric}{{instance=~"{instance_filter_regex}"}}')
                print(f"   [DEBUG] Query candidate with instance filter (both ports 9187 and 9188): {all_settings_metric}{{instance=~\"{instance_filter_regex}\"}}")
            
            # 3. Build query with all filters (most specific)
            filters = []
            if cluster_filter:
                filters.append(cluster_filter)
            if instance_filter_regex:
                filters.append(f'instance=~"{instance_filter_regex}"')
            
            if filters:
                query_candidates.append(f'{all_settings_metric}{{{",".join(filters)}}}')
            
            results = []
            query_used = None
            for query in query_candidates:
                try:
                    print(f"   [DEBUG] Trying query: {query}")
                    response = await prom_client.query(query)
                    data = response.get("data", {}) if isinstance(response, dict) else {}
                    candidate_results = data.get("result", []) if isinstance(data, dict) else []
                    if candidate_results:
                        results = candidate_results
                        query_used = query
                        print(f"   ✅ Query succeeded: {query} (found {len(results)} results)")
                        break
                except Exception as query_err:
                    print(f"   ⚠️  Query failed: {query} - {query_err}")
                    continue
            
            if not results:
                print(f"   ⚠️  No results found from any query candidate. Query candidates tried: {query_candidates}")
            
            if results:
                print(f"   ✅ Found {len(results)} pg_settings metrics, using bulk query (query used: {query_used})")
                # Log sample of results for debugging
                if len(results) > 0:
                    sample_result = results[0]
                    sample_metric = sample_result.get("metric", {}) if isinstance(sample_result, dict) else {}
                    print(f"   [DEBUG] Sample metric labels: {list(sample_metric.keys())}")
                    print(f"   [DEBUG] Sample instance: {sample_metric.get('instance')}, setting: {sample_metric.get('setting')}")
                    # Log all unique instances found
                    unique_instances = set()
                    for item in results:
                        metric_labels = item.get("metric", {}) if isinstance(item, dict) else {}
                        instance = (
                            metric_labels.get("instance")
                            or metric_labels.get("server")
                            or metric_labels.get("exported_instance")
                        )
                        if instance:
                            unique_instances.add(instance)
                    if unique_instances:
                        print(f"   [DEBUG] Found {len(unique_instances)} unique instance(s) in results: {sorted(unique_instances)}")
                
                for item in results:
                    metric_labels = item.get("metric", {}) if isinstance(item, dict) else {}
                    instance = (
                        metric_labels.get("instance")
                        or metric_labels.get("server")
                        or metric_labels.get("exported_instance")
                    )
                    setting_name = metric_labels.get("setting")
                    
                    if not instance or not setting_name:
                        # Log why skipping
                        if not instance:
                            print(f"   ⚠️  Skipping metric: no instance label found. Available labels: {list(metric_labels.keys())}")
                        if not setting_name:
                            print(f"   ⚠️  Skipping metric: no setting label found. Available labels: {list(metric_labels.keys())}")
                        continue
                    
                    value_entry = item.get("value", []) if isinstance(item, dict) else []
                    if len(value_entry) < 2:
                        continue
                    
                    try:
                        timestamp_seconds = float(value_entry[0])
                        raw_value = float(value_entry[1])
                    except (TypeError, ValueError):
                        continue
                    
                    if instance not in all_settings_map:
                        all_settings_map[instance] = {}
                    
                    all_settings_map[instance][setting_name] = {
                        "value": raw_value,
                        "labels": metric_labels,
                        "timestamp": timestamp_seconds,
                        "unit": metric_labels.get("unit", ""),
                        "category": metric_labels.get("category", ""),
                    }
        except Exception as bulk_error:
            print(f"   ⚠️  Bulk query for all pg_settings failed: {bulk_error}")
            import traceback
            print(f"   [DEBUG] Bulk query error traceback: {traceback.format_exc()}")
            
            # Check if Prometheus is accessible
            prom_url = None
            if cluster and isinstance(cluster.labels, dict):
                prom_url = cluster.labels.get("prometheus_url")
            prom_url = prom_url or prom_client.base_url
            print(f"   [DEBUG] Prometheus URL being used: {prom_url}")
            print(f"   [DEBUG] If Prometheus is accessible but returning empty results, postgres_exporter may not be scraped by Prometheus yet.")

        # Log summary of found metrics for debugging
        if all_settings_map:
            print(f"   ✅ Found pg_settings for {len(all_settings_map)} instance(s)")
            for inst, settings in all_settings_map.items():
                print(f"      - Instance {inst}: {len(settings)} settings")
        else:
            print(f"   ⚠️  No pg_settings found in bulk query. Will try individual metric queries.")
            # Log Prometheus URL for debugging
            prom_url = None
            if cluster and isinstance(cluster.labels, dict):
                prom_url = cluster.labels.get("prometheus_url")
            prom_url = prom_url or prom_client.base_url
            print(f"   [DEBUG] Prometheus URL: {prom_url}")
            print(f"   [DEBUG] Troubleshooting: If Prometheus is accessible but returning empty results, verify:")
            print(f"      - Prometheus is configured to scrape postgres_exporter targets")
            print(f"      - postgres_exporter custom queries are enabled (postgres_exporter_custom_queries: true)")
            print(f"      - postgres_exporter service is running on nodes and has been restarted after custom queries deployment")

        # Now process individual metrics, or use data from bulk query
        for definition in DB_VARIABLE_METRICS:
            try:
                setting_name = definition["name"]
                
                # If we have bulk data, use it
                if all_settings_map and setting_name in ["shared_buffers", "effective_cache_size", "work_mem", "maintenance_work_mem", 
                                                         "wal_buffers", "max_connections", "autovacuum", "autovacuum_max_workers",
                                                         "autovacuum_vacuum_cost_limit", "checkpoint_completion_target", 
                                                         "effective_io_concurrency", "random_page_cost"]:
                    for instance, settings_data in all_settings_map.items():
                        if setting_name in settings_data:
                            setting_data = settings_data[setting_name]
                            entry = metric_results.setdefault(instance, {
                                "variables": {},
                                "labels": setting_data["labels"],
                            })
                            
                            entry["variables"][definition["name"]] = {
                                "name": definition["name"],
                                "display_name": definition["display_name"],
                                "value": setting_data["value"],
                                "metric": all_settings_metric,
                                "unit": definition["unit"],
                                "value_type": definition["value_type"],
                                "category": definition["category"],
                                "description": definition["description"],
                                "collected_at": datetime.fromtimestamp(setting_data["timestamp"], timezone.utc).isoformat(),
                                "labels": setting_data["labels"],
                            }
                    continue
                
                # Otherwise, try individual metric queries
                primary_metric = definition["metric"]
                
                # Extract metric name and existing filters
                if '{' in primary_metric:
                    metric_name = primary_metric.split('{')[0]
                    existing_filters = primary_metric.split('{')[1].rstrip('}')
                else:
                    metric_name = primary_metric
                    existing_filters = None
                
                # Build query candidates (try without filters first, then with filters)
                # This ensures we always get data if available, even without perfect filtering
                query_candidates = []
                
                # 1. Original query (with existing filters only or no filters) - try first
                if existing_filters:
                    query_candidates.append(f'{metric_name}{{{existing_filters}}}')
                else:
                    query_candidates.append(metric_name)
                
                # 2. With instance filter only
                if instance_filter_regex:
                    if existing_filters:
                        query_candidates.append(f'{metric_name}{{{existing_filters},instance=~"{instance_filter_regex}"}}')
                    else:
                        query_candidates.append(f'{metric_name}{{instance=~"{instance_filter_regex}"}}')
                
                # 3. With cluster filter only
                if cluster_filter:
                    if existing_filters:
                        query_candidates.append(f'{metric_name}{{{existing_filters},{cluster_filter}}}')
                    else:
                        query_candidates.append(f'{metric_name}{{{cluster_filter}}}')
                
                # 4. With all filters (cluster + instance) - most specific, try last
                if cluster_filter and instance_filter_regex:
                    if existing_filters:
                        query_candidates.append(f'{metric_name}{{{existing_filters},{cluster_filter},instance=~"{instance_filter_regex}"}}')
                    else:
                        query_candidates.append(f'{metric_name}{{{cluster_filter},instance=~"{instance_filter_regex}"}}')
                
                # Try each query candidate
                results = []
                for query in query_candidates:
                    try:
                        print(f"   [DEBUG] Trying individual metric query: {query}")
                        response = await prom_client.query(query)
                        data = response.get("data", {}) if isinstance(response, dict) else {}
                        candidate_results = data.get("result", []) if isinstance(data, dict) else []
                        if candidate_results:
                            results = candidate_results
                            print(f"   ✅ Individual metric query succeeded: {query} (found {len(results)} results)")
                            break
                    except Exception as query_err:
                        print(f"   ⚠️  Query failed: {query} - {query_err}")
                        continue
                
                # If no results and fallback exists, try fallback metric
                if not results and definition.get("fallback_metric"):
                    fallback_metric = definition["fallback_metric"]
                    print(f"   ⚠️  Primary metric queries returned no results, trying fallback '{fallback_metric}'")
                    
                    # Extract fallback metric name and filters
                    if '{' in fallback_metric:
                        fallback_metric_name = fallback_metric.split('{')[0]
                        fallback_existing_filters = fallback_metric.split('{')[1].rstrip('}')
                    else:
                        fallback_metric_name = fallback_metric
                        fallback_existing_filters = None
                    
                    # Build fallback query candidates (try without filters first)
                    fallback_candidates = []
                    
                    # 1. Original fallback metric (with existing filters only or no filters) - try first
                    if fallback_existing_filters:
                        fallback_candidates.append(f'{fallback_metric_name}{{{fallback_existing_filters}}}')
                    else:
                        fallback_candidates.append(fallback_metric_name)
                    
                    # 2. With instance filter only
                    if instance_filter_regex:
                        if fallback_existing_filters:
                            fallback_candidates.append(f'{fallback_metric_name}{{{fallback_existing_filters},instance=~"{instance_filter_regex}"}}')
                        else:
                            fallback_candidates.append(f'{fallback_metric_name}{{instance=~"{instance_filter_regex}"}}')
                    
                    # 3. With cluster filter only
                    if cluster_filter:
                        if fallback_existing_filters:
                            fallback_candidates.append(f'{fallback_metric_name}{{{fallback_existing_filters},{cluster_filter}}}')
                        else:
                            fallback_candidates.append(f'{fallback_metric_name}{{{cluster_filter}}}')
                    
                    # 4. With all filters - most specific, try last
                    if cluster_filter and instance_filter_regex:
                        if fallback_existing_filters:
                            fallback_candidates.append(f'{fallback_metric_name}{{{fallback_existing_filters},{cluster_filter},instance=~"{instance_filter_regex}"}}')
                        else:
                            fallback_candidates.append(f'{fallback_metric_name}{{{cluster_filter},instance=~"{instance_filter_regex}"}}')
                    
                    # Try fallback queries
                    for fallback_query in fallback_candidates:
                        try:
                            print(f"   [DEBUG] Trying fallback metric query: {fallback_query}")
                            response = await prom_client.query(fallback_query)
                            data = response.get("data", {}) if isinstance(response, dict) else {}
                            candidate_results = data.get("result", []) if isinstance(data, dict) else {}
                            if candidate_results:
                                results = candidate_results
                                print(f"   ✅ Fallback metric query succeeded: {fallback_query} (found {len(results)} results)")
                                break
                        except Exception as fallback_err:
                            print(f"   ⚠️  Fallback query failed: {fallback_query} - {fallback_err}")
                            continue

                for item in results:
                    metric_labels = item.get("metric", {}) if isinstance(item, dict) else {}
                    instance = (
                        metric_labels.get("instance")
                        or metric_labels.get("server")
                        or metric_labels.get("exported_instance")
                    )
                    if not instance:
                        continue

                    value_entry = item.get("value", []) if isinstance(item, dict) else []
                    if len(value_entry) < 2:
                        continue

                    try:
                        timestamp_seconds = float(value_entry[0])
                        raw_value = float(value_entry[1])
                    except (TypeError, ValueError):
                        continue

                    entry = metric_results.setdefault(instance, {
                        "variables": {},
                        "labels": metric_labels,
                    })

                    entry["variables"][definition["name"]] = {
                        "name": definition["name"],
                        "display_name": definition["display_name"],
                        "value": raw_value,
                        "metric": definition["metric"],
                        "unit": definition["unit"],
                        "value_type": definition["value_type"],
                        "category": definition["category"],
                        "description": definition["description"],
                        "collected_at": datetime.fromtimestamp(timestamp_seconds, timezone.utc).isoformat(),
                        "labels": metric_labels,
                    }
            except Exception as query_error:
                # Log error but continue with other metrics
                error_msg = str(query_error).lower()
                print(f"   ⚠️  Failed to query metric {definition['metric']}: {query_error}")
                # Continue to next metric instead of failing completely
                continue

        nodes_payload: List[Dict[str, Any]] = []
        matched_instances: Set[str] = set()

        for node in nodes:
            node_labels = node.labels if isinstance(node.labels, dict) else {}
            node_ip = node.ip or node.hostname or ""
            node_hostname = node.hostname or ""

            instance_candidates: List[str] = []
            exporter_port = None
            node_port = None
            if isinstance(node_labels, dict):
                exporter_hint = node_labels.get("postgres_exporter_instance")
                if exporter_hint:
                    instance_candidates.append(str(exporter_hint))
                exporter_port = node_labels.get("postgres_exporter_port")
                node_port = (
                    node_labels.get("port")
                    or node_labels.get("server_port")
                    or node_labels.get("postgres_port")
                )

            candidate_ports: Set[str] = set()
            if exporter_port:
                candidate_ports.add(str(exporter_port))
            candidate_ports.update(["9188", "9187"])
            if node_port:
                candidate_ports.add(str(node_port))

            if node_ip:
                for port in candidate_ports:
                    instance_candidates.append(f"{node_ip}:{port}")
                    instance_candidates.append(f"localhost:{port}")
                    instance_candidates.append(f"127.0.0.1:{port}")
                instance_candidates.append(node_ip)

            if node_hostname and node_hostname != node_ip:
                for port in candidate_ports:
                    instance_candidates.append(f"{node_hostname}:{port}")
                    instance_candidates.append(f"localhost:{port}")
                    instance_candidates.append(f"127.0.0.1:{port}")
                instance_candidates.append(node_hostname)

            instance_match = next((inst for inst in instance_candidates if inst in metric_results), None)
            if not instance_match and node_ip:
                instance_match = next((inst for inst in metric_results.keys() if inst.startswith(f"{node_ip}:")), None)
            if not instance_match and node_hostname:
                instance_match = next((inst for inst in metric_results.keys() if inst.startswith(f"{node_hostname}:")), None)

            if not instance_match:
                for inst, entry in metric_results.items():
                    labels = entry.get("labels", {}) if isinstance(entry, dict) else {}
                    label_values = {
                        str(labels.get("instance", "")),
                        str(labels.get("exported_instance", "")),
                        str(labels.get("server", "")),
                    }
                    if any(candidate and candidate in label_values for candidate in instance_candidates):
                        instance_match = inst
                        break

            node_variables = metric_results.get(instance_match, {})
            variables_dict = node_variables.get("variables", {}) if isinstance(node_variables, dict) else {}
            variables_list = list(variables_dict.values())
            variables_list.sort(key=lambda item: item.get("display_name") or item.get("name"))

            if instance_match:
                matched_instances.add(instance_match)

            nodes_payload.append({
                "node_id": str(node.id),
                "hostname": node.hostname,
                "ip": node.ip,
                "role": node.role,
                "state": getattr(node, "state", None),
                "zone": getattr(node, "zone", None),
                "instance": instance_match,
                "variables": variables_list,
                "labels": node_labels,
            })

        orphan_instances = sorted(inst for inst in metric_results.keys() if inst not in matched_instances)

        # Log summary for debugging
        print(f"   [DEBUG] Database variables summary:")
        print(f"      - Total metric results instances: {len(metric_results)}")
        print(f"      - Matched instances: {len(matched_instances)}")
        print(f"      - Orphan instances: {len(orphan_instances)}")
        if orphan_instances:
            print(f"      - Orphan instances list: {orphan_instances}")
        print(f"      - Nodes payload: {len(nodes_payload)} nodes")
        for node in nodes_payload:
            vars_count = len(node.get("variables", []))
            print(f"         - Node {node.get('ip')} ({node.get('instance', 'no instance')}): {vars_count} variables")
        
        # If no metrics found, provide helpful error message
        error_message = None
        if not metric_results:
            prom_url = None
            if cluster and isinstance(cluster.labels, dict):
                prom_url = cluster.labels.get("prometheus_url")
            prom_url = prom_url or prom_client.base_url
            print(f"   ⚠️  WARNING: No database variables metrics found!")
            print(f"   [DEBUG] Prometheus URL: {prom_url}")
            print(f"   [DEBUG] Troubleshooting steps:")
            print(f"      1. Verify Prometheus is accessible and scraping postgres_exporter targets")
            print(f"      2. Check if postgres_exporter custom queries are enabled (postgres_exporter_custom_queries: true)")
            print(f"      3. Ensure postgres_exporter service has been restarted after custom queries deployment")
            print(f"      4. Verify postgres_exporter is exposing metrics at http://<node_ip>:9187/metrics")
            print(f"      5. Check Prometheus targets page to see if postgres_exporter is being scraped")
            
            # Create comprehensive error message for frontend
            # Note: Prometheus server runs on control plane (localhost:9090), postgres_exporter runs on nodes
            # Common issue: Port mismatch (Prometheus tries 9188 but postgres_exporter uses 9187)
            error_message = (
                "No variables are available. Prometheus is not finding pg_settings metrics from postgres_exporter. "
                f"Prometheus server URL: {prom_url} (running on control plane). "
                "\n\n**IMPORTANT**: Query automatically tries BOTH ports (9187 and 9188) for all nodes, but Prometheus service discovery may still be using wrong ports.\n\n"
                "Troubleshooting steps (in order): "
                f"\n1) **FIRST**: Sync Prometheus targets to auto-detect correct ports (9187 or 9188) for each node: "
                f"   POST /clusters/{cluster_id}/sync-prometheus-targets "
                f"   (or: curl -X POST http://localhost:8000/clusters/{cluster_id}/sync-prometheus-targets)"
                f"\n2) Wait 30-60 seconds after syncing for Prometheus to refresh its service discovery (refresh_interval: 30s)"
                f"\n3) Check Prometheus targets page ({prom_url}/targets) - targets should show 'UP' (not 'DOWN' with 'connection refused')"
                f"\n4) Verify postgres_exporter is running on nodes: systemctl status postgres_exporter"
                f"\n5) Check which port postgres_exporter is listening on: ss -tuln | grep -E '918[78]' (should show 9187 or 9188)"
                f"\n6) Verify postgres_exporter is exposing metrics: curl http://<node_ip>:9187/metrics | grep pg_settings (or try port 9188)"
                f"\n7) Ensure postgres_exporter custom queries are enabled and service restarted: systemctl restart postgres_exporter"
            )

        result = {
            "cluster_id": cluster_id,
            "generated_at": generated_at,
            "nodes": nodes_payload,
            "orphan_instances": orphan_instances,
        }
        
        if error_message:
            result["error"] = error_message
        
        return result

    except Exception as e:
        error_msg = str(e).lower()
        # Provide more helpful error messages
        if "connection" in error_msg or "refused" in error_msg or "timeout" in error_msg:
            error_detail = "Prometheus is not available or unreachable. Please ensure Prometheus is running and accessible."
            error_type = "prometheus_unavailable"
        elif "pg_settings" in error_msg or "settings" in error_msg:
            error_detail = "Database variables not found. Ensure postgres_exporter is running and Prometheus is scraping pg_settings metrics."
            error_type = "metrics_unavailable"
        else:
            error_detail = str(e)
            error_type = "unknown_error"
        
        return {
            "cluster_id": cluster_id,
            "generated_at": generated_at,
            "nodes": [],
            "error": error_detail,
            "error_type": error_type,
        }


async def _get_mysql_variables(
    cluster_id: str,
    cluster: Cluster,
    nodes: List[Node],
    generated_at: str,
    db: Session
) -> Dict[str, Any]:
    """Get MySQL variables directly from database using SHOW VARIABLES."""
    import pymysql
    
    # MySQL variables to fetch - Important variables for tuning and monitoring
    # These are commonly used for MySQL performance tuning
    mysql_variables = [
        # Connection & Threads
        {"name": "max_connections", "display_name": "Max Connections", "unit": "connections", "value_type": "integer", "category": "connections"},
        {"name": "max_connect_errors", "display_name": "Max Connect Errors", "unit": "errors", "value_type": "integer", "category": "connections"},
        {"name": "thread_cache_size", "display_name": "Thread Cache Size", "unit": "threads", "value_type": "integer", "category": "connections"},
        {"name": "thread_stack", "display_name": "Thread Stack", "unit": "bytes", "value_type": "bytes", "category": "connections"},
        {"name": "back_log", "display_name": "Back Log", "unit": "connections", "value_type": "integer", "category": "connections"},
        
        # Memory - Buffer & Cache
        {"name": "innodb_buffer_pool_size", "display_name": "InnoDB Buffer Pool Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "innodb_buffer_pool_instances", "display_name": "InnoDB Buffer Pool Instances", "unit": "instances", "value_type": "integer", "category": "memory"},
        {"name": "innodb_log_buffer_size", "display_name": "InnoDB Log Buffer Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "key_buffer_size", "display_name": "Key Buffer Size (MyISAM)", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "query_cache_size", "display_name": "Query Cache Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "query_cache_type", "display_name": "Query Cache Type", "unit": "", "value_type": "string", "category": "memory"},
        {"name": "tmp_table_size", "display_name": "Temporary Table Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "max_heap_table_size", "display_name": "Max Heap Table Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "sort_buffer_size", "display_name": "Sort Buffer Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "read_buffer_size", "display_name": "Read Buffer Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "read_rnd_buffer_size", "display_name": "Read RND Buffer Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "join_buffer_size", "display_name": "Join Buffer Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        {"name": "bulk_insert_buffer_size", "display_name": "Bulk Insert Buffer Size", "unit": "bytes", "value_type": "bytes", "category": "memory"},
        
        # Table & File
        {"name": "table_open_cache", "display_name": "Table Open Cache", "unit": "tables", "value_type": "integer", "category": "cache"},
        {"name": "table_definition_cache", "display_name": "Table Definition Cache", "unit": "tables", "value_type": "integer", "category": "cache"},
        {"name": "open_files_limit", "display_name": "Open Files Limit", "unit": "files", "value_type": "integer", "category": "cache"},
        
        # InnoDB Storage
        {"name": "innodb_log_file_size", "display_name": "InnoDB Log File Size", "unit": "bytes", "value_type": "bytes", "category": "storage"},
        {"name": "innodb_log_files_in_group", "display_name": "InnoDB Log Files In Group", "unit": "files", "value_type": "integer", "category": "storage"},
        {"name": "innodb_file_per_table", "display_name": "InnoDB File Per Table", "unit": "", "value_type": "boolean", "category": "storage"},
        {"name": "innodb_flush_method", "display_name": "InnoDB Flush Method", "unit": "", "value_type": "string", "category": "storage"},
        {"name": "innodb_io_capacity", "display_name": "InnoDB IO Capacity", "unit": "IOPS", "value_type": "integer", "category": "storage"},
        {"name": "innodb_io_capacity_max", "display_name": "InnoDB IO Capacity Max", "unit": "IOPS", "value_type": "integer", "category": "storage"},
        {"name": "innodb_read_io_threads", "display_name": "InnoDB Read IO Threads", "unit": "threads", "value_type": "integer", "category": "storage"},
        {"name": "innodb_write_io_threads", "display_name": "InnoDB Write IO Threads", "unit": "threads", "value_type": "integer", "category": "storage"},
        
        # Durability & Safety
        {"name": "innodb_flush_log_at_trx_commit", "display_name": "InnoDB Flush Log At Transaction Commit", "unit": "", "value_type": "integer", "category": "durability"},
        {"name": "sync_binlog", "display_name": "Sync Binlog", "unit": "", "value_type": "integer", "category": "durability"},
        {"name": "innodb_doublewrite", "display_name": "InnoDB Doublewrite", "unit": "", "value_type": "boolean", "category": "durability"},
        
        # Replication
        {"name": "binlog_format", "display_name": "Binlog Format", "unit": "", "value_type": "string", "category": "replication"},
        {"name": "server_id", "display_name": "Server ID", "unit": "", "value_type": "integer", "category": "replication"},
        {"name": "log_bin", "display_name": "Binary Logging", "unit": "", "value_type": "boolean", "category": "replication"},
        {"name": "binlog_cache_size", "display_name": "Binlog Cache Size", "unit": "bytes", "value_type": "bytes", "category": "replication"},
        {"name": "max_binlog_size", "display_name": "Max Binlog Size", "unit": "bytes", "value_type": "bytes", "category": "replication"},
        {"name": "expire_logs_days", "display_name": "Expire Logs Days", "unit": "days", "value_type": "integer", "category": "replication"},
        {"name": "relay_log", "display_name": "Relay Log", "unit": "", "value_type": "string", "category": "replication"},
        {"name": "read_only", "display_name": "Read Only", "unit": "", "value_type": "boolean", "category": "replication"},
        {"name": "super_read_only", "display_name": "Super Read Only", "unit": "", "value_type": "boolean", "category": "replication"},
        
        # Query & Performance
        {"name": "query_cache_limit", "display_name": "Query Cache Limit", "unit": "bytes", "value_type": "bytes", "category": "performance"},
        {"name": "max_allowed_packet", "display_name": "Max Allowed Packet", "unit": "bytes", "value_type": "bytes", "category": "performance"},
        {"name": "wait_timeout", "display_name": "Wait Timeout", "unit": "seconds", "value_type": "integer", "category": "performance"},
        {"name": "interactive_timeout", "display_name": "Interactive Timeout", "unit": "seconds", "value_type": "integer", "category": "performance"},
        {"name": "lock_wait_timeout", "display_name": "Lock Wait Timeout", "unit": "seconds", "value_type": "integer", "category": "performance"},
        
        # Logging
        {"name": "slow_query_log", "display_name": "Slow Query Log", "unit": "", "value_type": "boolean", "category": "logging"},
        {"name": "long_query_time", "display_name": "Long Query Time", "unit": "seconds", "value_type": "float", "category": "logging"},
        {"name": "log_queries_not_using_indexes", "display_name": "Log Queries Not Using Indexes", "unit": "", "value_type": "boolean", "category": "logging"},
        {"name": "general_log", "display_name": "General Log", "unit": "", "value_type": "boolean", "category": "logging"},
        {"name": "log_error", "display_name": "Log Error", "unit": "", "value_type": "string", "category": "logging"},
        
        # Version & Info
        {"name": "version", "display_name": "MySQL Version", "unit": "", "value_type": "string", "category": "info"},
        {"name": "version_comment", "display_name": "Version Comment", "unit": "", "value_type": "string", "category": "info"},
        {"name": "datadir", "display_name": "Data Directory", "unit": "", "value_type": "string", "category": "info"},
        {"name": "basedir", "display_name": "Base Directory", "unit": "", "value_type": "string", "category": "info"},
    ]
    
    nodes_payload: List[Dict[str, Any]] = []
    
    if not nodes:
        return {
            "cluster_id": cluster_id,
            "generated_at": generated_at,
            "nodes": [],
            "error": "No nodes found in cluster",
            "error_type": "no_nodes",
        }
    
    # Helper function to collect variables from a single node
    def collect_variables_from_node(node: Node) -> Dict[str, Any]:
        """Collect MySQL variables from a single node."""
        logger.info(f"🔍 Starting to collect variables from node {node.ip} (role: {node.role}, id: {node.id})")
        try:
            # Get connection string
            from ..services.connection_manager import get_cluster_connection_string
            logger.debug(f"   Getting connection string for node {node.ip} (role: {node.role})")
            conn_string = get_cluster_connection_string(cluster, node, "mysql", db, use_monitoring_user=True)
            if not conn_string:
                # Fallback: try root user so nodes that only have root (e.g. added Galera nodes) still work
                logger.warning(f"⚠️  Monitoring user connection string is None for node {node.ip}, trying root user...")
                conn_string = get_cluster_connection_string(cluster, node, "mysql", db, use_monitoring_user=False)
            if not conn_string:
                logger.warning(f"⚠️  Cannot establish connection to MySQL node {node.ip} (role: {node.role}): get_cluster_connection_string returned None")
                # Return node entry with empty variables instead of None
                return {
                    "node_id": str(node.id),
                    "hostname": node.hostname,
                    "ip": node.ip,
                    "role": node.role,
                    "state": getattr(node, "state", None),
                    "zone": getattr(node, "zone", None),
                    "instance": f"{node.ip}:3306",
                    "variables": [],
                    "labels": node.labels if isinstance(node.labels, dict) else {},
                    "error": "Cannot establish connection to MySQL - connection string is None",
                }
            
            logger.debug("   ✅ Got connection string for node %s", node.ip)
            
            # Parse connection string
            from urllib.parse import unquote_plus
            parsed = urlparse(conn_string)
            # CRITICAL: ALWAYS use IP address from node, never use hostname from connection string
            mysql_host = node.ip if node and node.ip else parsed.hostname
            if not mysql_host or (mysql_host and ('.internal' in mysql_host.lower() or '.c.' in mysql_host.lower())):
                # If hostname is internal GCP hostname, force use of node IP
                if node and node.ip:
                    mysql_host = node.ip
                    logger.warning(f"Detected internal hostname in connection string, using node IP {mysql_host} instead")
            mysql_port = parsed.port or 3306
            mysql_user = unquote_plus(parsed.username) if parsed.username else "monitoring"  # Should be "monitoring" if use_monitoring_user=True, URL-decode username
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""  # URL-decode password
            mysql_database = parsed.path.lstrip("/") or "mysql"
            
            # Log which user is being used for debugging
            logger.info(f"🔌 Connecting to MySQL at {mysql_host}:{mysql_port} as user '{mysql_user}' (node: {node.ip}, role: {node.role})")
            logger.debug(f"   Connection details: host={mysql_host}, port={mysql_port}, user={mysql_user}, database={mysql_database}")
            
            # Use per-node port from labels if present (align with connection_manager)
            node_labels = node.labels if isinstance(node.labels, dict) else {}
            _node_port = node_labels.get("mysql_port") or node_labels.get("port") or node_labels.get("server_port")
            if _node_port is not None:
                try:
                    mysql_port = int(_node_port)
                except (ValueError, TypeError):
                    pass
            # Connect to MySQL
            try:
                conn = pymysql.connect(
                    host=mysql_host,
                    port=mysql_port,
                    user=mysql_user,
                    password=mysql_password,
                    database=mysql_database,
                    connect_timeout=20,
                    read_timeout=30,
                    write_timeout=30,
                    cursorclass=pymysql.cursors.DictCursor
                )
                logger.info(f"   ✅ Successfully connected to MySQL node {node.ip}")
            except pymysql.Error as conn_err:
                error_code = getattr(conn_err, 'args', [0])[0] if hasattr(conn_err, 'args') and conn_err.args else None
                error_msg = str(conn_err)
                logger.error(f"   ❌ Failed to connect to MySQL node {node.ip} (role: {node.role}): {error_msg} (code: {error_code})")
                raise  # Re-raise to be caught by outer exception handler
            
            try:
                with conn.cursor() as cur:
                    # Get all variables at once
                    cur.execute("SHOW VARIABLES")
                    all_vars = cur.fetchall()
                    
                    # Create a dictionary for quick lookup (case-insensitive, use uppercase keys)
                    var_dict = {}
                    for row in all_vars:
                        var_name = row.get('Variable_name', '')
                        var_value = row.get('Value', '')
                        if var_name:
                            var_dict[var_name.upper()] = var_value
                    
                    logger.info(f"✅ Collected {len(all_vars)} variables from SHOW VARIABLES for node {node.ip}, looking for {len(mysql_variables)} specific variables")
                    
                    # Build variables list for this node
                    variables_list = []
                    for var_def in mysql_variables:
                        var_name = var_def["name"]
                        var_value = var_dict.get(var_name.upper(), None)
                        
                        if var_value is not None:
                            # Convert value based on type
                            if var_def["value_type"] == "integer":
                                try:
                                    var_value = int(var_value)
                                except (ValueError, TypeError):
                                    pass
                            elif var_def["value_type"] == "float":
                                try:
                                    var_value = float(var_value)
                                except (ValueError, TypeError):
                                    pass
                            elif var_def["value_type"] == "boolean":
                                var_value = str(var_value).upper() in ("ON", "1", "YES", "TRUE")
                            elif var_def["value_type"] == "bytes":
                                try:
                                    # MySQL returns bytes as strings like "134217728" or "128M"
                                    # Try to parse as integer first
                                    if isinstance(var_value, str) and var_value.replace('.', '').isdigit():
                                        var_value = int(float(var_value))
                                    elif isinstance(var_value, str):
                                        # Try to parse units like "128M", "1G", etc.
                                        import re
                                        match = re.match(r'^(\d+(?:\.\d+)?)\s*([KMGT]?)$', var_value.upper().strip())
                                        if match:
                                            num = float(match.group(1))
                                            unit = match.group(2)
                                            multipliers = {'': 1, 'K': 1024, 'M': 1024**2, 'G': 1024**3, 'T': 1024**4}
                                            var_value = int(num * multipliers.get(unit, 1))
                                        else:
                                            var_value = 0
                                    else:
                                        var_value = int(var_value) if var_value else 0
                                except (ValueError, TypeError):
                                    var_value = 0
                            
                            variables_list.append({
                                "name": var_name,
                                "display_name": var_def["display_name"],
                                "value": var_value,
                                "unit": var_def["unit"],
                                "value_type": var_def["value_type"],
                                "category": var_def["category"],
                                "description": f"MySQL variable: {var_name}",
                                "collected_at": generated_at,
                            })
                    
                    # Log how many variables were found
                    logger.info(f"✅ Successfully collected {len(variables_list)} variables from node {node.ip} (role: {node.role}, out of {len(mysql_variables)} requested)")
                    if len(variables_list) == 0:
                        logger.warning(f"⚠️  No variables collected from node {node.ip}! var_dict has {len(var_dict)} keys. Sample keys: {list(var_dict.keys())[:10]}")
                    
                    result = {
                        "node_id": str(node.id),
                        "hostname": node.hostname,
                        "ip": node.ip,
                        "role": node.role,
                        "state": getattr(node, "state", None),
                        "zone": getattr(node, "zone", None),
                        "instance": f"{mysql_host}:{mysql_port}",
                        "variables": sorted(variables_list, key=lambda v: (v.get("category", ""), v.get("display_name", ""))),
                        "labels": node.labels if isinstance(node.labels, dict) else {},
                    }
                    logger.info(f"✅ Completed collecting variables from node {node.ip}: {len(variables_list)} variables")
                    return result
            
            finally:
                conn.close()
        
        except pymysql.Error as e:
            error_code = getattr(e, 'args', [0])[0] if hasattr(e, 'args') and e.args else None
            error_msg = str(e)
            logger.error(f"❌ MySQL connection error for node {node.ip} (role: {node.role}) with monitoring user: {error_msg} (code: {error_code})")
            
            # If error is 1129 (host blocked), try to flush hosts first
            if error_code == 1129 or "blocked because of many connection errors" in error_msg.lower():
                logger.warning(f"⚠️  Host blocked detected (error 1129). Attempting to flush hosts on node {node.ip}...")
                try:
                    # Try to flush hosts via SSH
                    ssh_config = _resolve_cluster_ssh_config(cluster, db)
                    
                    if PARAMIKO_AVAILABLE:
                        ssh_client = paramiko.SSHClient()
                        ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                        
                        ssh_kwargs = {
                            "hostname": node.ip,
                            "username": ssh_config.get("user", "root"),
                            "timeout": 10
                        }
                        
                        if ssh_config.get("key_path"):
                            ssh_kwargs["key_filename"] = ssh_config["key_path"]
                        elif ssh_config.get("password"):
                            ssh_kwargs["password"] = ssh_config["password"]
                        
                        ssh_client.connect(**ssh_kwargs)
                        
                        # Get MySQL root password for flush
                        cluster_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
                        mysql_root_password = cluster_labels.get("mysql_root_password") or cluster_labels.get("mysql_password") or "root"
                        mysql_port_flush = mysql_port  # Use the port from the failed connection attempt
                        
                        # Execute FLUSH HOSTS - use mysqladmin or mysql command
                        # Try mysqladmin first (more reliable), then fallback to mysql
                        # Use sudo if available for better permissions
                        mysqladmin_cmd = f"sudo mysqladmin -u root -p'{mysql_root_password}' -P {mysql_port_flush} flush-hosts 2>&1 || mysqladmin -u root -p'{mysql_root_password}' -P {mysql_port_flush} flush-hosts 2>&1"
                        stdin, stdout, stderr = ssh_client.exec_command(mysqladmin_cmd)
                        exit_status = stdout.channel.recv_exit_status()
                        output = stdout.read().decode('utf-8').strip()
                        error_output = stderr.read().decode('utf-8').strip()
                        
                        # If mysqladmin failed, try mysql command with sudo
                        if exit_status != 0:
                            mysql_cmd = f"sudo mysql -u root -p'{mysql_root_password}' -P {mysql_port_flush} -e 'FLUSH HOSTS;' 2>&1 || mysql -u root -p'{mysql_root_password}' -P {mysql_port_flush} -e 'FLUSH HOSTS;' 2>&1"
                            stdin, stdout, stderr = ssh_client.exec_command(mysql_cmd)
                            exit_status = stdout.channel.recv_exit_status()
                            output = stdout.read().decode('utf-8').strip()
                            error_output = stderr.read().decode('utf-8').strip()
                        
                        ssh_client.close()
                        
                        # Check if flush was successful (ignore warnings about password on command line)
                        # Also check if output contains success indicators
                        is_success = (
                            exit_status == 0 or 
                            ("Warning" in error_output and "password" in error_output.lower() and exit_status == 0) or
                            ("FLUSH HOSTS" in output.upper() or "flush-hosts" in output.lower()) or
                            (not error_output or ("Warning" in error_output and exit_status == 0))  # If only warnings, consider success
                        )
                        if is_success:
                            logger.info(f"✅ Successfully flushed hosts on node {node.ip}, will retry connection...")
                            # Wait a moment for MySQL to process the flush
                            import time
                            time.sleep(2)
                            # Retry connection immediately after flush
                            try:
                                conn_retry = pymysql.connect(
                                    host=mysql_host,
                                    port=mysql_port,
                                    user=mysql_user,
                                    password=mysql_password,
                                    database=mysql_database,
                                    connect_timeout=10,
                                    read_timeout=30,
                                    write_timeout=30,
                                    cursorclass=pymysql.cursors.DictCursor
                                )
                                logger.info(f"✅ Successfully connected to MySQL node {node.ip} after flush hosts, collecting variables...")
                                # Connection succeeded, collect variables using this connection
                                try:
                                    with conn_retry.cursor() as cur:
                                        cur.execute("SHOW VARIABLES")
                                        all_vars = cur.fetchall()
                                        
                                        var_dict = {}
                                        for row in all_vars:
                                            var_name = row.get('Variable_name', '')
                                            var_value = row.get('Value', '')
                                            if var_name:
                                                var_dict[var_name.upper()] = var_value
                                        
                                        variables_list = []
                                        for var_def in mysql_variables:
                                            var_name = var_def["name"]
                                            var_value = var_dict.get(var_name.upper(), None)
                                            
                                            if var_value is not None:
                                                # Convert value based on type (same logic as before)
                                                if var_def["value_type"] == "integer":
                                                    try:
                                                        var_value = int(var_value)
                                                    except (ValueError, TypeError):
                                                        pass
                                                elif var_def["value_type"] == "float":
                                                    try:
                                                        var_value = float(var_value)
                                                    except (ValueError, TypeError):
                                                        pass
                                                elif var_def["value_type"] == "boolean":
                                                    var_value = str(var_value).upper() in ("ON", "1", "YES", "TRUE")
                                                elif var_def["value_type"] == "bytes":
                                                    try:
                                                        if isinstance(var_value, str) and var_value.replace('.', '').isdigit():
                                                            var_value = int(float(var_value))
                                                        elif isinstance(var_value, str):
                                                            import re
                                                            match = re.match(r'^(\d+(?:\.\d+)?)\s*([KMGT]?)$', var_value.upper().strip())
                                                            if match:
                                                                num = float(match.group(1))
                                                                unit = match.group(2)
                                                                multipliers = {'': 1, 'K': 1024, 'M': 1024**2, 'G': 1024**3, 'T': 1024**4}
                                                                var_value = int(num * multipliers.get(unit, 1))
                                                            else:
                                                                var_value = 0
                                                        else:
                                                            var_value = int(var_value) if var_value else 0
                                                    except (ValueError, TypeError):
                                                        var_value = 0
                                                
                                                variables_list.append({
                                                    "name": var_name,
                                                    "display_name": var_def["display_name"],
                                                    "value": var_value,
                                                    "unit": var_def["unit"],
                                                    "value_type": var_def["value_type"],
                                                    "category": var_def["category"],
                                                    "description": f"MySQL variable: {var_name}",
                                                    "collected_at": generated_at,
                                                })
                                        
                                        result = {
                                            "node_id": str(node.id),
                                            "hostname": node.hostname,
                                            "ip": node.ip,
                                            "role": node.role,
                                            "state": getattr(node, "state", None),
                                            "zone": getattr(node, "zone", None),
                                            "instance": f"{mysql_host}:{mysql_port}",
                                            "variables": sorted(variables_list, key=lambda v: (v.get("category", ""), v.get("display_name", ""))),
                                            "labels": node.labels if isinstance(node.labels, dict) else {},
                                        }
                                        logger.info(f"✅ Successfully collected {len(variables_list)} variables from node {node.ip} after flush hosts")
                                        conn_retry.close()
                                        return result
                                except Exception as var_err:
                                    logger.warning(f"⚠️  Error collecting variables after flush: {var_err}")
                                    conn_retry.close()
                            except Exception as retry_err:
                                logger.warning(f"⚠️  Connection retry after flush hosts failed: {retry_err}")
                        else:
                            logger.warning(f"⚠️  Failed to flush hosts on node {node.ip}: {error_output or output}")
                except Exception as flush_err:
                    logger.warning(f"⚠️  Could not flush hosts on node {node.ip}: {flush_err}")
            
            # Try fallback to root user if monitoring user failed
            logger.info(f"🔄 Attempting fallback to root user for node {node.ip}")
            try:
                # Try with root user (no use_monitoring_user)
                conn_string_root = get_cluster_connection_string(cluster, node, "mysql", db, use_monitoring_user=False)
                if conn_string_root:
                    logger.info(f"   ✅ Got root connection string, retrying connection...")
                    parsed_root = urlparse(conn_string_root)
                    mysql_host_root = node.ip if node and node.ip else parsed_root.hostname
                    if not mysql_host_root or (mysql_host_root and ('.internal' in mysql_host_root.lower() or '.c.' in mysql_host_root.lower())):
                        if node and node.ip:
                            mysql_host_root = node.ip
                    mysql_port_root = parsed_root.port or 3306
                    mysql_user_root = unquote_plus(parsed_root.username) if parsed_root.username else "root"
                    mysql_password_root = unquote_plus(parsed_root.password) if parsed_root.password else ""
                    mysql_database_root = parsed_root.path.lstrip("/") or "mysql"
                    
                    logger.info(f"   🔌 Retrying connection as root user to {mysql_host_root}:{mysql_port_root}")
                    conn_root = pymysql.connect(
                        host=mysql_host_root,
                        port=mysql_port_root,
                        user=mysql_user_root,
                        password=mysql_password_root,
                        database=mysql_database_root,
                        connect_timeout=10,
                        read_timeout=30,
                        write_timeout=30,
                        cursorclass=pymysql.cursors.DictCursor
                    )
                    
                    try:
                        with conn_root.cursor() as cur:
                            cur.execute("SHOW VARIABLES")
                            all_vars = cur.fetchall()
                            var_dict = {}
                            for row in all_vars:
                                var_name = row.get('Variable_name', '')
                                var_value = row.get('Value', '')
                                if var_name:
                                    var_dict[var_name.upper()] = var_value
                            
                            variables_list = []
                            for var_def in mysql_variables:
                                var_name = var_def["name"]
                                var_value = var_dict.get(var_name.upper(), None)
                                
                                if var_value is not None:
                                    # Convert value based on type (same logic as before)
                                    if var_def["value_type"] == "integer":
                                        try:
                                            var_value = int(var_value)
                                        except (ValueError, TypeError):
                                            pass
                                    elif var_def["value_type"] == "float":
                                        try:
                                            var_value = float(var_value)
                                        except (ValueError, TypeError):
                                            pass
                                    elif var_def["value_type"] == "boolean":
                                        var_value = str(var_value).upper() in ("ON", "1", "YES", "TRUE")
                                    elif var_def["value_type"] == "bytes":
                                        try:
                                            if isinstance(var_value, str) and var_value.replace('.', '').isdigit():
                                                var_value = int(float(var_value))
                                            elif isinstance(var_value, str):
                                                import re
                                                match = re.match(r'^(\d+(?:\.\d+)?)\s*([KMGT]?)$', var_value.upper().strip())
                                                if match:
                                                    num = float(match.group(1))
                                                    unit = match.group(2)
                                                    multipliers = {'': 1, 'K': 1024, 'M': 1024**2, 'G': 1024**3, 'T': 1024**4}
                                                    var_value = int(num * multipliers.get(unit, 1))
                                                else:
                                                    var_value = 0
                                            else:
                                                var_value = int(var_value) if var_value else 0
                                        except (ValueError, TypeError):
                                            var_value = 0
                                    
                                    variables_list.append({
                                        "name": var_name,
                                        "display_name": var_def["display_name"],
                                        "value": var_value,
                                        "unit": var_def["unit"],
                                        "value_type": var_def["value_type"],
                                        "category": var_def["category"],
                                        "description": f"MySQL variable: {var_name}",
                                        "collected_at": generated_at,
                                    })
                            
                            logger.info(f"   ✅ Successfully collected {len(variables_list)} variables using root user fallback")
                            return {
                                "node_id": str(node.id),
                                "hostname": node.hostname,
                                "ip": node.ip,
                                "role": node.role,
                                "state": getattr(node, "state", None),
                                "zone": getattr(node, "zone", None),
                                "instance": f"{mysql_host_root}:{mysql_port_root}",
                                "variables": sorted(variables_list, key=lambda v: (v.get("category", ""), v.get("display_name", ""))),
                                "labels": node.labels if isinstance(node.labels, dict) else {},
                            }
                    finally:
                        conn_root.close()
                else:
                    logger.warning(f"   ⚠️  Root connection string also returned None")
            except Exception as fallback_err:
                logger.warning(f"   ⚠️  Fallback to root user also failed: {fallback_err}")
            
            # Return node entry with empty variables if all attempts failed
            result = {
                "node_id": str(node.id),
                "hostname": node.hostname,
                "ip": node.ip,
                "role": node.role,
                "state": getattr(node, "state", None),
                "zone": getattr(node, "zone", None),
                "instance": f"{node.ip}:3306",
                "variables": [],
                "labels": node.labels if isinstance(node.labels, dict) else {},
                "error": f"Cannot connect to MySQL database: {error_msg}",
            }
            logger.warning(f"⚠️  Returning node {node.ip} with empty variables due to connection error")
            return result
        
        except Exception as e:
            logger.error(f"❌ Unexpected error getting MySQL variables from node {node.ip} (role: {node.role}): {e}")
            import traceback
            logger.error(traceback.format_exc())
            # Return node entry with empty variables instead of None
            result = {
                "node_id": str(node.id),
                "hostname": node.hostname,
                "ip": node.ip,
                "role": node.role,
                "state": getattr(node, "state", None),
                "zone": getattr(node, "zone", None),
                "instance": f"{node.ip}:3306",
                "variables": [],
                "labels": node.labels if isinstance(node.labels, dict) else {},
                "error": f"Unexpected error: {str(e)}",
            }
            logger.warning(f"⚠️  Returning node {node.ip} with empty variables due to unexpected error")
            return result
    
    # Skip pooler/LB roles — they are not MySQL servers (HAProxy caused flush-hosts + multi-second stalls)
    _skip_roles = {"pgbouncer", "pooler", "proxysql", "haproxy", "load_balancer", "sentinel"}
    mysql_nodes = [
        n for n in nodes
        if (n.role or "").lower() not in _skip_roles
    ]
    skipped = [n for n in nodes if n not in mysql_nodes]
    if skipped:
        logger.info(
            "Skipping non-MySQL roles for db-variables: %s",
            [(n.ip, n.role) for n in skipped],
        )

    # Collect variables from MySQL nodes in parallel (sync pymysql off the event loop)
    logger.info(f"🔄 Starting to collect MySQL variables from {len(mysql_nodes)} nodes (parallel)")
    try:
        collected = await asyncio.gather(
            *[asyncio.to_thread(collect_variables_from_node, node) for node in mysql_nodes],
            return_exceptions=True,
        )
        for node, node_data in zip(mysql_nodes, collected):
            if isinstance(node_data, Exception):
                logger.error(f"   ❌ Node {node.ip} raised: {node_data}")
                nodes_payload.append({
                    "node_id": str(node.id),
                    "hostname": node.hostname,
                    "ip": node.ip,
                    "role": node.role,
                    "state": getattr(node, "state", None),
                    "zone": getattr(node, "zone", None),
                    "instance": f"{node.ip}:3306",
                    "variables": [],
                    "labels": node.labels if isinstance(node.labels, dict) else {},
                    "error": str(node_data),
                })
                continue
            if node_data:
                nodes_payload.append(node_data)
                var_count = len(node_data.get("variables", []))
                if var_count > 0:
                    logger.info(f"   ✅ Node {node.ip} added with {var_count} variables")
                else:
                    error_msg = node_data.get("error", "Unknown error")
                    logger.warning(f"   ⚠️  Node {node.ip} added with 0 variables (error: {error_msg})")
            else:
                logger.error(f"   ❌ Node {node.ip} returned None - this should not happen!")
        
        # Log summary
        successful_nodes = [n for n in nodes_payload if n.get("variables") and len(n.get("variables", [])) > 0]
        failed_nodes = [n for n in nodes_payload if not n.get("variables") or len(n.get("variables", [])) == 0]
        logger.info(f"📊 MySQL variables collection summary: {len(successful_nodes)} successful, {len(failed_nodes)} failed out of {len(nodes)} total nodes")
        if failed_nodes:
            logger.warning(f"⚠️  Failed nodes: {[n.get('ip') for n in failed_nodes]}")
            for failed_node in failed_nodes:
                error_msg = failed_node.get("error", "Unknown error")
                logger.warning(f"   - {failed_node.get('ip')} (role: {failed_node.get('role')}): {error_msg}")
        
        return {
            "cluster_id": cluster_id,
            "generated_at": generated_at,
            "nodes": nodes_payload,
            "orphan_instances": [],
        }
    
    except Exception as e:
        # This catch block handles any unexpected errors that occur outside the per-node loop
        logger.error(f"Unexpected error getting MySQL variables for cluster {cluster_id}: {e}")
        import traceback
        logger.error(traceback.format_exc())
        
        # Return whatever nodes we managed to collect before the error
        return {
            "cluster_id": cluster_id,
            "generated_at": generated_at,
            "nodes": nodes_payload,
            "error": f"Unexpected error during MySQL variables collection: {str(e)}",
            "error_type": "unknown_error",
        }


@router.get("/{cluster_id}/connection-info")
def get_cluster_connection_info(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get connection details: default ports, connection string (masked), and for ClickHouse list of users."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    primary = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"]),
    ).first() or db.query(Node).filter(Node.cluster_id == cluster_id).first()

    if engine_lower == "clickhouse":
        host = (primary.ip or primary.hostname) if primary else None
        port_http = 8123
        port_native = 9000
        conn_string_http = None
        conn_string_native = None
        if host:
            from ..services.connection_manager import get_cluster_connection_string
            conn_string_http = get_cluster_connection_string(cluster, primary, "default", db)
            if conn_string_http:
                conn_string_native = conn_string_http.replace(f":{port_http}/", f":{port_native}/").replace("http://", "clickhouse://")
        users: List[str] = []
        if primary and PARAMIKO_AVAILABLE:
            try:
                ssh_config = _resolve_cluster_ssh_config(cluster, db)
                if ssh_config.get("user") and (ssh_config.get("key_path") or ssh_config.get("password")):
                    ssh = paramiko.SSHClient()
                    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                    connect_kwargs = {
                        "hostname": host,
                        "port": ssh_config.get("port", 22),
                        "username": ssh_config.get("user", "root"),
                        "timeout": 10,
                    }
                    if ssh_config.get("key_path") and os.path.exists(os.path.expanduser(ssh_config["key_path"])):
                        connect_kwargs["key_filename"] = os.path.expanduser(ssh_config["key_path"])
                    elif ssh_config.get("password"):
                        connect_kwargs["password"] = ssh_config["password"]
                    else:
                        raise ValueError("SSH key or password required")
                    ssh.connect(**connect_kwargs)
                    stdin, stdout, stderr = ssh.exec_command(
                        "clickhouse-client -h 127.0.0.1 --port 9000 -q \"SELECT name FROM system.users\"",
                        timeout=10,
                    )
                    out = stdout.read().decode("utf-8", errors="replace")
                    ssh.close()
                    users = [ln.strip() for ln in out.split("\n") if ln.strip()]
            except Exception:
                users = []
        return {
            "cluster_id": cluster_id,
            "engine": cluster.engine,
            "default_ports": {"native": port_native, "http": port_http},
            "connection_string_http": conn_string_http[:50] + "***" if conn_string_http else None,
            "connection_string_native": conn_string_native[:50] + "***" if conn_string_native else None,
            "host": host,
            "users": users,
        }

    if engine_lower in ("mysql", "mariadb", "percona"):
        port = 3306
    elif engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge"):
        port = 5432
    else:
        port = None
    from ..services.connection_manager import get_cluster_connection_string
    conn_string = get_cluster_connection_string(cluster, primary, "postgres" if "postgres" in engine_lower else "mysql", db) if primary else None
    return {
        "cluster_id": cluster_id,
        "engine": cluster.engine,
        "default_port": port,
        "connection_string": conn_string[:50] + "***" if conn_string else None,
        "host": primary.ip or primary.hostname if primary else None,
    }


@router.get("/{cluster_id}/connections")
async def get_cluster_connections(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Filter by database name"),
    username: Optional[str] = Query(None, description="Filter by username"),
    state: Optional[str] = Query(None, description="Filter by state (active, idle, idle in transaction)"),
    min_duration_seconds: Optional[float] = Query(None, description="Filter connections with query/transaction duration >= this value"),
    limit: int = Query(100, description="Maximum number of connections to return"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get list of active database connections for PostgreSQL and MySQL clusters."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="This endpoint is only available for PostgreSQL and MySQL clusters")
    
    try:
        # Get primary node
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        if is_postgres:
            # Use ConnectionManager to get connections for PostgreSQL
            conn_manager = ConnectionManager(cluster, primary_node, db)
            connections = conn_manager.get_active_connections(
                database=database,
                username=username,
                state=state,
                min_duration_seconds=min_duration_seconds
            )
        else:
            # MySQL: SHOW PROCESSLIST off the event loop
            import pymysql
            from ..services.connection_manager import get_cluster_connection_string
            from urllib.parse import urlparse, unquote_plus

            def _mysql_processlist() -> List[Dict[str, Any]]:
                conn_string = get_cluster_connection_string(
                    cluster, primary_node, "mysql", None, use_monitoring_user=True
                ) or get_cluster_connection_string(
                    cluster, primary_node, "mysql", None, use_monitoring_user=False
                )
                if not conn_string:
                    raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")

                parsed = urlparse(conn_string.replace("mysql+pymysql://", "mysql://"))
                mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
                mysql_port = parsed.port or 3306
                mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
                mysql_password = unquote_plus(parsed.password) if parsed.password else ""
                mysql_database = (parsed.path or "").lstrip("/") or "mysql"

                conn = pymysql.connect(
                    host=mysql_host,
                    port=mysql_port,
                    user=mysql_user,
                    password=mysql_password,
                    database=mysql_database,
                    connect_timeout=10,
                    read_timeout=30,
                    write_timeout=30,
                    cursorclass=pymysql.cursors.DictCursor,
                )
                try:
                    with conn.cursor() as cur:
                        cur.execute("SHOW PROCESSLIST")
                        process_list = cur.fetchall()

                    out: List[Dict[str, Any]] = []
                    for proc in process_list:
                        proc_id = proc.get("Id")
                        proc_user = proc.get("User", "")
                        proc_host = proc.get("Host", "") or ""
                        proc_db = proc.get("db", "")
                        proc_command = proc.get("Command", "")
                        proc_time = proc.get("Time", 0) or 0
                        proc_info = proc.get("Info", "")

                        mysql_state = "idle"
                        if proc_command == "Query" and proc_info:
                            mysql_state = "active"
                        elif proc_command == "Sleep":
                            mysql_state = "idle"

                        if database and proc_db != database:
                            continue
                        if username and proc_user != username:
                            continue
                        if state:
                            if state == "active" and mysql_state != "active":
                                continue
                            if state == "idle" and mysql_state != "idle":
                                continue
                        if min_duration_seconds and proc_time < min_duration_seconds:
                            continue

                        client_addr = proc_host.split(":")[0] if ":" in proc_host else proc_host
                        client_port = (
                            int(proc_host.split(":")[1])
                            if ":" in proc_host and proc_host.split(":")[1].isdigit()
                            else None
                        )
                        out.append({
                            "pid": proc_id,
                            "username": proc_user,
                            "database": proc_db or None,
                            "client_addr": client_addr if client_addr != "localhost" else None,
                            "client_port": client_port,
                            "state": mysql_state,
                            "query": proc_info or None,
                            "query_duration_seconds": proc_time if mysql_state == "active" else None,
                            "backend_start": None,
                            "query_start": None,
                            "application_name": None,
                            "backend_type": "client backend",
                            "is_user_connection": True,
                        })
                    out.sort(key=lambda x: (x.get("query_duration_seconds") or 0), reverse=True)
                    return out
                finally:
                    conn.close()

            try:
                connections = await asyncio.to_thread(_mysql_processlist)
            except HTTPException:
                raise
            except pymysql.Error as e:
                logger.error(f"MySQL connection error: {e}")
                raise HTTPException(status_code=500, detail=f"Failed to connect to MySQL: {str(e)}")
        
        # Apply limit
        if limit and limit > 0:
            connections = connections[:limit]
        
        return {
            "cluster_id": cluster_id,
            "connections": connections,
            "count": len(connections),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting connections for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get connections: {str(e)}")


@router.get("/{cluster_id}/connections/stats")
async def get_cluster_connection_stats(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get connection statistics for PostgreSQL clusters."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="This endpoint is only available for PostgreSQL clusters")
    
    try:
        # Get primary node
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # Use ConnectionManager to get statistics
        conn_manager = ConnectionManager(cluster, primary_node, db)
        stats = conn_manager.get_connection_statistics()
        
        return {
            "cluster_id": cluster_id,
            **stats,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting connection stats for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get connection statistics: {str(e)}")


class QueryExecuteRequest(BaseModel):
    """Request body for SQL query execution (SQL Editor)."""
    database: str = Field("postgres", description="Database name to run the query against")
    sql: str = Field(..., min_length=1, description="SQL statement to execute (SELECT, SHOW, etc.)")
    timeout_seconds: int = Field(30, ge=1, le=300, description="Query timeout in seconds")
    max_rows: int = Field(10_000, ge=1, le=100_000, description="Maximum rows to return")


def _resolve_clickhouse_host(cluster: Cluster, db: Session) -> Tuple[str, int]:
    """Resolve ClickHouse host and native port (9000) for query execution."""
    primary = db.query(Node).filter(
        Node.cluster_id == cluster.id,
        Node.role.in_(["primary", "leader", "master"]),
    ).first()
    if primary:
        h = getattr(primary, "ip", None) or getattr(primary, "hostname", None)
        if h:
            return h, 9000
    first_node = db.query(Node).filter(Node.cluster_id == cluster.id).first()
    if first_node:
        h = getattr(first_node, "ip", None) or getattr(first_node, "hostname", None)
        if h:
            return h, 9000
    raise ValueError("No ClickHouse host available. Configure cluster nodes.")


_MYSQL_SQL_CATALOG = """
SELECT TABLE_SCHEMA AS schema_name,
       TABLE_NAME AS table_name,
       COLUMN_NAME AS column_name,
       COLUMN_TYPE AS data_type
FROM information_schema.COLUMNS
WHERE TABLE_SCHEMA NOT IN ('information_schema', 'mysql', 'performance_schema', 'sys')
ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION
LIMIT 4000
"""


def _resolve_sql_editor_node(cluster: Cluster, db: Session) -> Optional[Node]:
    """Pick a DB node for SQL Editor (primary preferred; Galera falls back to any data node)."""
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    for role in ("primary", "leader", "master"):
        for node in nodes:
            if (getattr(node, "role", None) or "").lower() == role and getattr(node, "ip", None):
                return node
    skip = {
        "haproxy", "load_balancer", "pgbouncer", "pooler", "proxysql",
        "etcd", "sentinel", "monitor", "exporter",
    }
    for node in nodes:
        role = (getattr(node, "role", None) or "").lower()
        if role in skip:
            continue
        if getattr(node, "ip", None):
            return node
    return None


def _mysql_connect_for_sql_editor(cluster: Cluster, node: Node, database: str, db: Session):
    """Open a pymysql connection for the SQL Editor (management → root → monitoring)."""
    from urllib.parse import urlparse, unquote_plus
    from ..services.connection_manager import get_cluster_connection_string
    from ..services.cloud_sql import mysql_tls
    import pymysql

    db_name = (database or "mysql").strip() or "mysql"
    conn_string = (
        get_cluster_connection_string(cluster, node, db_name, db, use_management_user=True)
        or get_cluster_connection_string(cluster, node, db_name, db, use_monitoring_user=False)
        or get_cluster_connection_string(cluster, node, db_name, db, use_monitoring_user=True)
    )
    if not conn_string:
        raise HTTPException(
            status_code=503,
            detail="Cannot establish MySQL connection. Missing credentials or endpoint.",
        )
    parsed = urlparse(conn_string.replace("mysql+pymysql://", "mysql://"))
    host = getattr(node, "ip", None) or parsed.hostname
    port = int(parsed.port or 3306)
    username = unquote_plus(parsed.username) if parsed.username else "root"
    password = unquote_plus(parsed.password) if parsed.password else ""
    if not host:
        raise HTTPException(status_code=400, detail="No MySQL host available for SQL Editor")
    return pymysql.connect(
        host=host,
        port=port,
        user=username,
        password=password,
        database=db_name,
        connect_timeout=10,
        read_timeout=60,
        write_timeout=60,
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        **mysql_tls(host),
    )


def _serialize_sql_editor_value(value: Any) -> Any:
    from datetime import date, datetime, timedelta
    from decimal import Decimal
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray)):
        try:
            return value.decode("utf-8", errors="replace")
        except Exception:
            return str(value)
    if isinstance(value, set):
        return list(value)
    return value


def _execute_mysql_sql_editor(
    cluster: Cluster,
    node: Node,
    database: str,
    sql: str,
    db: Session,
    *,
    timeout_seconds: int = 30,
    max_rows: int = 10_000,
) -> Dict[str, Any]:
    import pymysql

    conn = None
    try:
        conn = _mysql_connect_for_sql_editor(cluster, node, database, db)
        with conn.cursor() as cur:
            try:
                ms = min(max(1000, int(timeout_seconds) * 1000), 300_000)
                cur.execute(f"SET SESSION max_execution_time = {ms}")
            except Exception:
                pass
            cur.execute(sql)
            if cur.description:
                columns = [d[0] for d in cur.description]
                raw_rows = cur.fetchmany(max_rows)
                rows = [
                    {k: _serialize_sql_editor_value(v) for k, v in dict(row).items()}
                    for row in raw_rows
                ]
                return {
                    "columns": columns,
                    "rows": rows,
                    "row_count": len(rows),
                    "command": "SELECT",
                }
            return {
                "columns": ["rowcount"],
                "rows": [{"rowcount": cur.rowcount}],
                "row_count": 1,
                "command": "OTHER",
            }
    except HTTPException:
        raise
    except pymysql.Error as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


@router.post("/{cluster_id}/query/execute")
async def execute_cluster_query(
    cluster_id: str,
    body: QueryExecuteRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Execute a SQL query against the cluster (PostgreSQL, MySQL/Galera, or ClickHouse). For SQL Editor."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_clickhouse = engine_lower == "clickhouse"

    if is_mysql:
        node = _resolve_sql_editor_node(cluster, db)
        if not node:
            raise HTTPException(status_code=400, detail="No database node found for SQL Editor")
        try:
            result = _execute_mysql_sql_editor(
                cluster,
                node,
                body.database or "mysql",
                body.sql.strip(),
                db,
                timeout_seconds=body.timeout_seconds,
                max_rows=body.max_rows,
            )
            return {
                "cluster_id": cluster_id,
                "database": body.database or "mysql",
                **result,
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"MySQL query execute failed for cluster {cluster_id}: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Query failed: {str(e)}")

    if is_clickhouse:
        if not PARAMIKO_AVAILABLE:
            raise HTTPException(status_code=503, detail="SSH (paramiko) is required for ClickHouse SQL Editor. pip install paramiko")
        try:
            host, port = _resolve_clickhouse_host(cluster, db)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        ssh_config = _resolve_cluster_ssh_config(cluster, db)
        if not ssh_config.get("user") or not (ssh_config.get("key_path") or ssh_config.get("password")):
            raise HTTPException(status_code=400, detail="SSH configuration not available for this cluster. Required for ClickHouse SQL Editor.")
        db_name = (body.database or "default").strip() or "default"
        cmd = (
            f"clickhouse-client -h 127.0.0.1 --port {port} --database={shlex.quote(db_name)} "
            f"--max_result_rows={min(body.max_rows, 100_000)} --query={shlex.quote(body.sql.strip())} "
            "--format=TabSeparatedWithNames"
        )
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            connect_kwargs = {
                "hostname": host,
                "port": ssh_config.get("port", 22),
                "username": ssh_config.get("user", "root"),
                "timeout": 15,
            }
            if ssh_config.get("key_path"):
                expanded = os.path.expanduser(ssh_config["key_path"])
                if os.path.exists(expanded):
                    connect_kwargs["key_filename"] = expanded
                else:
                    raise HTTPException(status_code=400, detail=f"SSH key not found: {ssh_config['key_path']}")
            elif ssh_config.get("password"):
                connect_kwargs["password"] = ssh_config["password"]
            else:
                raise HTTPException(status_code=400, detail="SSH key_path or password required")
            ssh.connect(**connect_kwargs)
            stdin, stdout, stderr = ssh.exec_command(cmd, timeout=min(body.timeout_seconds + 5, 120))
            out = stdout.read().decode("utf-8", errors="replace")
            err = stderr.read().decode("utf-8", errors="replace")
            exit_status = stdout.channel.recv_exit_status()
            ssh.close()
            if exit_status != 0:
                raise HTTPException(status_code=500, detail=err or out or "ClickHouse query failed")
            lines = [ln for ln in out.split("\n") if ln.strip()]
            if not lines:
                return {
                    "cluster_id": cluster_id,
                    "database": db_name,
                    "columns": [],
                    "rows": [],
                    "row_count": 0,
                    "command": "SELECT",
                }
            columns = lines[0].split("\t")
            rows = []
            for line in lines[1:]:
                values = line.split("\t")
                row = {}
                for i, col in enumerate(columns):
                    row[col] = values[i] if i < len(values) else None
                rows.append(row)
            return {
                "cluster_id": cluster_id,
                "database": db_name,
                "columns": columns,
                "rows": rows,
                "row_count": len(rows),
                "command": "SELECT",
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"ClickHouse query execute failed: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Query failed: {str(e)}")

    if not is_postgres:
        raise HTTPException(
            status_code=400,
            detail="SQL Editor is only available for PostgreSQL, MySQL/MariaDB/Galera, and ClickHouse clusters",
        )
    from ..services.psql_meta import PsqlMetaError, resolve_psql_meta
    try:
        meta = resolve_psql_meta(body.sql)
    except PsqlMetaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if meta is not None and meta.action in ("help", "connect"):
        return {
            "cluster_id": cluster_id,
            "database": meta.database or body.database,
            "columns": meta.columns or [],
            "rows": meta.rows or [],
            "row_count": len(meta.rows or []),
            "command": meta.command,
            "notice": meta.notice,
        }
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"]),
    ).first()
    if not primary_node:
        raise HTTPException(status_code=400, detail="No primary node found")
    try:
        conn_manager = ConnectionManager(cluster, primary_node, db)
        rows, columns, command = conn_manager.execute_sql(
            database=body.database,
            sql=meta.sql if meta is not None else body.sql.strip(),
            timeout_seconds=body.timeout_seconds,
            max_rows=body.max_rows,
            params=meta.params if meta is not None else None,
        )
        payload = {
            "cluster_id": cluster_id,
            "database": body.database,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "command": meta.command if meta is not None else command,
        }
        if meta is not None:
            payload["notice"] = meta.notice
        return payload
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Query execute failed for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Query failed: {str(e)}")


_SQL_CATALOG = """
SELECT n.nspname AS schema_name,
       c.relname AS table_name,
       a.attname AS column_name,
       pg_catalog.format_type(a.atttypid, a.atttypmod) AS data_type
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
  AND a.attnum > 0
  AND NOT a.attisdropped
ORDER BY n.nspname, c.relname, a.attnum
LIMIT 4000
"""


@router.get("/{cluster_id}/query/suggest")
async def suggest_cluster_query(
    cluster_id: str,
    database: str = Query("postgres"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Schemas, tables, and columns for the SQL editor. Read-only catalog lookup."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Suggestions are available for PostgreSQL and MySQL clusters")

    if is_mysql:
        node = _resolve_sql_editor_node(cluster, db)
        if not node:
            raise HTTPException(status_code=400, detail="No database node found")
        db_name = (database or "mysql").strip() or "mysql"
        conn = None
        try:
            conn = _mysql_connect_for_sql_editor(cluster, node, db_name, db)
            with conn.cursor() as cur:
                cur.execute(_MYSQL_SQL_CATALOG)
                rows = cur.fetchall() or []
            tables: List[Dict[str, Any]] = []
            index: Dict[tuple, Dict[str, Any]] = {}
            for row in rows:
                key = (row.get("schema_name"), row.get("table_name"))
                item = index.get(key)
                if item is None:
                    item = {"schema": row.get("schema_name"), "name": row.get("table_name"), "columns": []}
                    index[key] = item
                    tables.append(item)
                item["columns"].append({"name": row.get("column_name"), "type": row.get("data_type")})
            return {"database": db_name, "tables": tables}
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"MySQL query suggest failed for cluster {cluster_id}: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Suggestions failed: {str(e)}")
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass

    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"]),
    ).first()
    if not primary_node:
        raise HTTPException(status_code=400, detail="No primary node found")
    try:
        conn_manager = ConnectionManager(cluster, primary_node, db)
        rows, _, _ = conn_manager.execute_sql(
            database=(database or "postgres").strip() or "postgres",
            sql=_SQL_CATALOG,
            timeout_seconds=15,
            max_rows=4000,
        )
        tables: List[Dict[str, Any]] = []
        index: Dict[tuple, Dict[str, Any]] = {}
        for row in rows:
            key = (row.get("schema_name"), row.get("table_name"))
            item = index.get(key)
            if item is None:
                item = {"schema": row.get("schema_name"), "name": row.get("table_name"), "columns": []}
                index[key] = item
                tables.append(item)
            item["columns"].append({"name": row.get("column_name"), "type": row.get("data_type")})
        return {"database": database, "tables": tables}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Query suggest failed for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Suggestions failed: {str(e)}")


@router.get("/{cluster_id}/query-monitor/settings", response_model=QueryMonitorSettingsResponse)
async def get_query_monitor_settings(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> QueryMonitorSettingsResponse:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    settings = _get_query_monitor_settings_from_cluster(cluster)
    return QueryMonitorSettingsResponse(
        cluster_id=cluster_id,
        settings=QueryMonitorSettingsModel(**settings),
        defaults=QueryMonitorSettingsModel(**DEFAULT_QUERY_MONITOR_SETTINGS),
    )


@router.put("/{cluster_id}/query-monitor/settings", response_model=QueryMonitorSettingsResponse)
async def update_query_monitor_settings(
    cluster_id: str,
    payload: QueryMonitorSettingsModel,
    db: Session = Depends(get_db),
) -> QueryMonitorSettingsResponse:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    stored = _store_query_monitor_settings(cluster, payload.dict(), db)
    return QueryMonitorSettingsResponse(
        cluster_id=cluster_id,
        settings=QueryMonitorSettingsModel(**stored),
        defaults=QueryMonitorSettingsModel(**DEFAULT_QUERY_MONITOR_SETTINGS),
    )


@router.get("/{cluster_id}/nodes/{node_ip}/logs")
async def get_node_logs(
    cluster_id: str,
    node_ip: str,
    log_type: str = Query("postgresql", description="Type of log: postgresql, slow_query, syslog, journal"),
    tail: int = Query(500, ge=1, le=10000, description="Number of lines to fetch (from end)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get logs from a cluster node via SSH.
    
    Supported log types (PostgreSQL):
    - postgresql: PostgreSQL log files from /var/log/postgresql/
    - slow_query: Slow query log (if enabled)
    - syslog: System logs filtered for PostgreSQL
    - journal: Systemd journal logs for PostgreSQL
    
    Supported log types (MySQL):
    - error: MySQL error log
    - slow_query: Slow query log (if enabled)
    - general: General query log (if enabled)
    - syslog: System logs filtered for MySQL
    - journal: Systemd journal logs for MySQL/MariaDB
    
    Supported log types (ClickHouse):
    - clickhouse_server: ClickHouse server log
    - clickhouse_err: ClickHouse error log
    - slow_query: Slow query entries from server log
    - syslog: System logs filtered for ClickHouse
    - journal: Systemd journal logs for clickhouse-server
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    log_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if log_labels.get("cluster_type") == "cloud_managed":
        from ..services.cloud_host_metrics import database_log_lines
        payload = await asyncio.to_thread(database_log_lines, cluster, log_type, tail)
        lines = payload.get("lines") or []
        return {
            "cluster_id": cluster_id,
            "node_ip": node_ip,
            "node_role": "cloud",
            "log_type": payload.get("log_type") or log_type,
            "instance_id": payload.get("instance_id"),
            "log_file": payload.get("log_file"),
            "tail": tail,
            "lines": lines,
            "total_lines": len(lines),
            "error": payload.get("error"),
        }

    if not PARAMIKO_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail="SSH access is not available. Please install paramiko: pip install paramiko"
        )
    
    import paramiko
    import os
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Find the node
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.ip == node_ip
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found in cluster")
    
    # Get SSH config using the helper function
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    
    if not ssh_config.get("user") or not (ssh_config.get("key_path") or ssh_config.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not available for this cluster. SSH credentials are required to access node logs."
        )
    
    # Detect engine type
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_clickhouse = engine_lower == "clickhouse"
    
    # Build commands based on log type and engine
    log_commands = {}
    
    if is_postgres:
        log_commands = {
            "postgresql": "ls -t /var/log/postgresql/postgresql-*.log 2>/dev/null | head -1 | xargs tail -n {tail} 2>/dev/null || echo 'No PostgreSQL logs found'",
            "slow_query": "tail -n {tail} /var/log/postgresql/postgresql-slow.log 2>/dev/null || tail -n {tail} /var/lib/postgresql/*/data/log/postgresql-slow.log 2>/dev/null || echo 'Slow query log not found or not enabled'",
            "syslog": "tail -n {tail} /var/log/syslog 2>/dev/null | grep -i postgres || echo 'No PostgreSQL entries in syslog'",
            "journal": "journalctl -u postgresql* --no-pager -n {tail} 2>/dev/null || journalctl -u postgresql --no-pager -n {tail} 2>/dev/null || echo 'No journal logs found'",
        }
    elif is_mysql:
        log_commands = {
            "error": "tail -n {tail} /var/log/mysql/error.log 2>/dev/null || tail -n {tail} /var/log/mysqld.log 2>/dev/null || tail -n {tail} /var/log/mysql/mysql.log 2>/dev/null || echo 'No MySQL error log found'",
            "slow_query": "tail -n {tail} /var/log/mysql/slow-query.log 2>/dev/null || tail -n {tail} /var/log/mysql/mysql-slow.log 2>/dev/null || tail -n {tail} /var/log/slow-query.log 2>/dev/null || echo 'Slow query log not found or not enabled'",
            "general": "tail -n {tail} /var/log/mysql/general.log 2>/dev/null || tail -n {tail} /var/log/mysql/mysql-general.log 2>/dev/null || echo 'General log not found or not enabled'",
            "syslog": "tail -n {tail} /var/log/syslog 2>/dev/null | grep -i mysql || tail -n {tail} /var/log/messages 2>/dev/null | grep -i mysql || echo 'No MySQL entries in syslog'",
            "journal": "journalctl -u mysql* --no-pager -n {tail} 2>/dev/null || journalctl -u mysqld --no-pager -n {tail} 2>/dev/null || journalctl -u mariadb --no-pager -n {tail} 2>/dev/null || echo 'No journal logs found'",
        }
    elif is_clickhouse:
        log_commands = {
            "clickhouse_server": "tail -n {tail} /var/log/clickhouse-server/clickhouse-server.log 2>/dev/null || tail -n {tail} /var/log/clickhouse/clickhouse-server.log 2>/dev/null || echo 'No ClickHouse server log found'",
            "clickhouse_err": "tail -n {tail} /var/log/clickhouse-server/clickhouse-server.err.log 2>/dev/null || tail -n {tail} /var/log/clickhouse/clickhouse-server.err.log 2>/dev/null || echo 'No ClickHouse error log found'",
            "slow_query": "tail -n {tail} /var/log/clickhouse-server/clickhouse-server.log 2>/dev/null | grep -i slow || tail -n {tail} /var/log/clickhouse/clickhouse-server.log 2>/dev/null || echo 'No slow query entries'",
            "syslog": "tail -n {tail} /var/log/syslog 2>/dev/null | grep -i clickhouse || tail -n {tail} /var/log/messages 2>/dev/null | grep -i clickhouse || echo 'No ClickHouse entries in syslog'",
            "journal": "journalctl -u clickhouse-server --no-pager -n {tail} 2>/dev/null || journalctl -u clickhouse* --no-pager -n {tail} 2>/dev/null || echo 'No ClickHouse journal logs found'",
        }
    else:
        # Default/unknown engine - try both PostgreSQL and MySQL paths
        log_commands = {
            "postgresql": "ls -t /var/log/postgresql/postgresql-*.log 2>/dev/null | head -1 | xargs tail -n {tail} 2>/dev/null || echo 'No PostgreSQL logs found'",
            "error": "tail -n {tail} /var/log/mysql/error.log 2>/dev/null || tail -n {tail} /var/log/mysqld.log 2>/dev/null || echo 'No error log found'",
            "slow_query": "tail -n {tail} /var/log/postgresql/postgresql-slow.log 2>/dev/null || tail -n {tail} /var/log/mysql/slow-query.log 2>/dev/null || echo 'Slow query log not found'",
            "syslog": "tail -n {tail} /var/log/syslog 2>/dev/null || echo 'No syslog entries found'",
            "journal": "journalctl -u postgresql* -u mysql* -u mysqld -u mariadb --no-pager -n {tail} 2>/dev/null || echo 'No journal logs found'",
        }
    
    if log_type not in log_commands:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid log_type. Supported types: {', '.join(log_commands.keys())}"
        )
    
    command = log_commands[log_type].format(tail=tail)
    
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        key_path = ssh_config.get("key_path")
        password = ssh_config.get("password")
        port = ssh_config.get("port", 22)
        username = ssh_config.get("user", "root")
        
        connect_kwargs = {
            "hostname": node_ip,
            "port": port,
            "username": username,
            "timeout": 15,
        }
        
        if key_path:
            expanded_key_path = os.path.expanduser(key_path)
            if os.path.exists(expanded_key_path):
                connect_kwargs["key_filename"] = expanded_key_path
            else:
                raise HTTPException(status_code=400, detail=f"SSH key file not found: {key_path}")
        elif password:
            connect_kwargs["password"] = password
        else:
            raise HTTPException(status_code=400, detail="SSH key_path or password must be provided")
        
        ssh.connect(**connect_kwargs)
        
        stdin, stdout, stderr = ssh.exec_command(command, timeout=30)
        exit_status = stdout.channel.recv_exit_status()
        
        log_output = stdout.read().decode('utf-8', errors='replace')
        error_output = stderr.read().decode('utf-8', errors='replace')
        
        ssh.close()
        
        # Split into lines
        log_lines = log_output.split('\n') if log_output else []
        
        return {
            "cluster_id": cluster_id,
            "node_ip": node_ip,
            "node_role": node.role or "unknown",
            "log_type": log_type,
            "tail": tail,
            "lines": log_lines,
            "total_lines": len(log_lines),
            "error": error_output if error_output and exit_status != 0 else None,
        }
        
    except paramiko.AuthenticationException:
        raise HTTPException(status_code=401, detail="SSH authentication failed")
    except paramiko.SSHException as e:
        raise HTTPException(status_code=502, detail=f"SSH connection error: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to fetch logs: {str(e)}")


@router.get("/{cluster_id}/reports/{report_id}/download")
async def download_cluster_report(
    cluster_id: str,
    report_id: str,
    report_type: Optional[str] = Query(None, description="Type of report: operational, performance, backup"),
    start_date: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
):
    """Download a generated report as a PDF file."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    stored = db.query(ClusterReport).filter(
        ClusterReport.id == report_id,
        ClusterReport.cluster_id == cluster_id,
    ).one_or_none()
    if stored:
        from ..services.cluster_report_document import render_report_pdf

        safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in (cluster.name or "cluster"))
        filename = f"{safe_name}-{stored.report_type}-report.pdf"
        pdf = render_report_pdf(
            cluster_name=cluster.name,
            engine=cluster.engine or "",
            version=cluster.version or "",
            report_type=stored.report_type,
            report_name=stored.name,
            status=stored.status,
            created_at=stored.created_at.isoformat() if stored.created_at else None,
            start_date=stored.start_date.isoformat() if stored.start_date else None,
            end_date=stored.end_date.isoformat() if stored.end_date else None,
            content=stored.content or {},
            db=db,
        )
        return Response(
            content=pdf,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    raise HTTPException(
        status_code=404,
        detail=f"Report {report_id} not found. Generate a report first via GET /clusters/{{id}}/reports?report_type=...",
    )


def _report_content_for_display(content: Dict[str, Any], report_name: str) -> Dict[str, Any]:
    """Attach a document view so older JSON reports use the same layout."""
    from ..services.cluster_report_document import document_from_content

    payload = content if isinstance(content, dict) else {}
    if isinstance(payload.get("document"), dict):
        return payload
    return {**payload, "document": document_from_content(payload, report_name)}


@router.get("/{cluster_id}/reports")
async def get_cluster_reports(
    cluster_id: str,
    report_type: Optional[str] = Query(None, description="Type of report: operational, performance, backup"),
    start_date: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    limit: int = Query(10, ge=1, le=100, description="Maximum number of reports to return"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get cluster reports or generate a new report.
    
    If report_type is provided, generates a new report.
    Otherwise, returns list of recent reports.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # If report_type is provided, generate a new report
    if report_type:
        try:
            # Parse dates (format: YYYY-MM-DD)
            start_dt = None
            end_dt = None
            if start_date:
                try:
                    # Try parsing as YYYY-MM-DD first
                    if 'T' in start_date or 'Z' in start_date:
                        start_dt = datetime.fromisoformat(start_date.replace('Z', '+00:00'))
                    else:
                        # YYYY-MM-DD format, set to start of day UTC
                        start_dt = datetime.strptime(start_date, '%Y-%m-%d').replace(tzinfo=timezone.utc)
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"Invalid start_date format. Use YYYY-MM-DD")
            if end_date:
                try:
                    # Try parsing as YYYY-MM-DD first
                    if 'T' in end_date or 'Z' in end_date:
                        end_dt = datetime.fromisoformat(end_date.replace('Z', '+00:00'))
                    else:
                        # YYYY-MM-DD format, set to end of day UTC
                        end_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
                except ValueError:
                    raise HTTPException(status_code=400, detail=f"Invalid end_date format. Use YYYY-MM-DD")
            
            # If no dates provided, default to last 30 days
            if not start_dt or not end_dt:
                end_dt = datetime.now(timezone.utc)
                start_dt = end_dt - timedelta(days=30)
            
            from ..services.cluster_report_document import build_cluster_report

            try:
                document = build_cluster_report(cluster, report_type, start_dt, end_dt, db)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            report_data = {
                "id": str(uuid.uuid4()),
                "cluster_id": cluster_id,
                "report_type": report_type,
                "name": document["title"],
                "status": "completed",
                "created_at": document["generated_at"],
                "start_date": start_dt.isoformat().split('T')[0] if start_dt else None,
                "end_date": end_dt.isoformat().split('T')[0] if end_dt else None,
                "content": {"document": document},
            }

            # Persist report for history + download
            stored = ClusterReport(
                id=report_data["id"],
                cluster_id=cluster_id,
                report_type=report_type,
                name=report_data["name"],
                status="completed",
                start_date=start_dt,
                end_date=end_dt,
                content=report_data.get("content", {}),
            )
            db.add(stored)
            db.commit()
            
            return {
                "id": report_data["id"],
                "cluster_id": cluster_id,
                "report_type": report_type,
                "name": report_data["name"],
                "status": "completed",
                "created_at": report_data["created_at"],
                "start_date": start_dt.isoformat().split('T')[0] if start_dt else None,  # YYYY-MM-DD format
                "end_date": end_dt.isoformat().split('T')[0] if end_dt else None,  # YYYY-MM-DD format
                "download_url": f"/api/clusters/{cluster_id}/reports/{report_data['id']}/download",
                "content": report_data.get("content", {}),
            }
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"Invalid date format: {str(e)}")
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error generating report: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Failed to generate report: {str(e)}")
    
    # List recent persisted reports
    rows = (
        db.query(ClusterReport)
        .filter(ClusterReport.cluster_id == cluster_id)
        .order_by(desc(ClusterReport.created_at))
        .limit(limit)
        .all()
    )
    reports = [
        {
            "id": str(r.id),
            "cluster_id": cluster_id,
            "report_type": r.report_type,
            "name": r.name,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "start_date": r.start_date.date().isoformat() if r.start_date else None,
            "end_date": r.end_date.date().isoformat() if r.end_date else None,
            "download_url": f"/api/clusters/{cluster_id}/reports/{r.id}/download",
            "content": _report_content_for_display(r.content or {}, r.name),
        }
        for r in rows
    ]
    return {
        "reports": reports,
        "total": len(reports),
    }


async def _get_redis_cluster_services(cluster, db: Session) -> Dict[str, Any]:
    """Get Redis cluster services and nodes information"""
    import socket
    from datetime import datetime
    
    services = []
    nodes_info = []
    read_only_endpoints = []
    
    # Get topology type for Redis
    topology = (cluster.topology or "").lower()
    is_sentinel = "sentinel" in topology
    is_cluster = "cluster" in topology and "sentinel" not in topology
    
    # Get Redis port from cluster labels or use default
    default_redis_port = 6379
    default_sentinel_port = 26379
    default_exporter_port = 9121
    
    # Build nodes info from cluster nodes
    for node in cluster.nodes or []:
        if not node.ip:
            continue
            
        node_ip = node.ip
        node_role = (node.role or "unknown").lower()
        node_state = (node.state or "unknown").lower()
        
        # Get Redis port from node labels
        node_labels = node.labels if isinstance(node.labels, dict) else {}
        redis_port = node_labels.get("redis_port", default_redis_port)
        sentinel_port = node_labels.get("sentinel_port", default_sentinel_port)
        
        # Map role for display
        if node_role == "primary":
            display_role = "master"
        elif node_role == "replica":
            display_role = "replica"
        elif node_role == "cluster_node":
            display_role = "cluster"
        else:
            display_role = node_role
        
        # Check Redis connectivity
        redis_status = "unknown"
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            result = sock.connect_ex((node_ip, int(redis_port)))
            sock.close()
            redis_status = "running" if result == 0 else "stopped"
        except Exception:
            redis_status = "unknown"
        
        # Add Redis service
        services.append({
            "name": "Redis",
            "type": "database",
            "node": node_ip,
            "port": redis_port,
            "status": redis_status,
            "role": display_role,
            "version": cluster.version or "unknown",
        })
        
        # Check Redis Exporter
        exporter_status = "unknown"
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            result = sock.connect_ex((node_ip, default_exporter_port))
            sock.close()
            exporter_status = "running" if result == 0 else "stopped"
        except Exception:
            pass
        
        if exporter_status == "running":
            services.append({
                "name": "Redis Exporter",
                "type": "exporter",
                "node": node_ip,
                "port": default_exporter_port,
                "status": exporter_status,
            })
        
        # Add Sentinel service if this is a Sentinel topology
        if is_sentinel:
            sentinel_status = "unknown"
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(2)
                result = sock.connect_ex((node_ip, int(sentinel_port)))
                sock.close()
                sentinel_status = "running" if result == 0 else "stopped"
            except Exception:
                pass
            
            services.append({
                "name": "Redis Sentinel",
                "type": "sentinel",
                "node": node_ip,
                "port": sentinel_port,
                "status": sentinel_status,
            })
        
        # Build node info
        nodes_info.append({
            "ip": node_ip,
            "hostname": node.hostname or node_ip,
            "role": display_role,
            "status": "ready" if redis_status == "running" else node_state,
            "state": node_state,
            "port": redis_port,
            "is_leader": node_role == "primary",
            "lag": 0,
        })
        
        # Add replica endpoints to read_only list
        if node_role == "replica":
            read_only_endpoints.append(f"{node_ip}:{redis_port}")
    
    # Determine read_write endpoint (master/primary node)
    read_write_endpoint = None
    for node in cluster.nodes or []:
        if not node.ip:
            continue
        node_role = (node.role or "unknown").lower()
        if node_role == "primary" or node_role == "master":
            node_labels = node.labels if isinstance(node.labels, dict) else {}
            redis_port = node_labels.get("redis_port", default_redis_port)
            read_write_endpoint = f"{node.ip}:{redis_port}"
            break
    
    # If no primary found, use first node as fallback
    if not read_write_endpoint and cluster.nodes:
        first_node = cluster.nodes[0]
        if first_node and first_node.ip:
            node_labels = first_node.labels if isinstance(first_node.labels, dict) else {}
            redis_port = node_labels.get("redis_port", default_redis_port)
            read_write_endpoint = f"{first_node.ip}:{redis_port}"
    
    return {
        "cluster_id": str(cluster.id),
        "services": services,
        "nodes": nodes_info,
        "read_only_endpoints": read_only_endpoints,
        "read_write_endpoint": read_write_endpoint,
        "timestamp": datetime.utcnow().isoformat()
    }


def _append_synthetic_haproxy_nodes(
    cluster: Cluster,
    nodes_info: List[Dict[str, Any]],
    services: List[Dict[str, Any]],
    ssh_config: Optional[Dict[str, Any]],
    log: logging.Logger,
) -> None:
    """
    When HAProxy runs on an IP not stored as Node (e.g. external host / dedicated LB),
    cluster.labels.haproxy and endpoints still describe it — expose it in services.nodes so the UI list matches topology.
    """
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
    seen_ips: Set[str] = {n["ip"] for n in nodes_info if n.get("ip")}

    candidates: List[Tuple[str, Optional[str], str]] = []
    # (ip, port_str_or_none, source_id_suffix)
    for key in ("haproxy", "load_balancer"):
        lb = labels.get(key)
        if not isinstance(lb, dict):
            continue
        node_ip = lb.get("node_ip")
        endpoint = lb.get("endpoint") or ""
        if not node_ip and isinstance(endpoint, str) and endpoint.strip():
            node_ip = endpoint.split(":")[0].strip()
        if not node_ip:
            continue
        port_part: Optional[str] = None
        if isinstance(endpoint, str) and ":" in endpoint:
            port_part = endpoint.rsplit(":", 1)[-1]
        candidates.append((node_ip, port_part, key))
    for ep_key in ("load_balancer", "external_lb", "internal_lb"):
        ep = endpoints.get(ep_key)
        if not isinstance(ep, str) or not ep.strip():
            continue
        node_ip = ep.split(":")[0].strip()
        port_part = ep.split(":")[1] if ":" in ep else None
        candidates.append((node_ip, port_part, ep_key))

    for node_ip, port_part, src in candidates:
        if not node_ip or node_ip in seen_ips:
            continue
        seen_ips.add(node_ip)
        try:
            listen_port = int(port_part) if port_part and str(port_part).isdigit() else 5432
        except (TypeError, ValueError):
            listen_port = 5432

        node_info: Dict[str, Any] = {
            "id": f"synthetic-haproxy-{src}-{node_ip}",
            "ip": node_ip,
            "hostname": node_ip,
            "role": "haproxy",
            "state": "unknown",
            "services": {},
            "updated_at": cluster.updated_at.isoformat() if getattr(cluster, "updated_at", None) else None,
        }
        haproxy_status = "unknown"
        if ssh_config:
            try:
                ssh_user = ssh_config.get("username") or ssh_config.get("user") or "ubuntu"
                key_path = ssh_config.get("key_path") or ssh_config.get("private_key_path")
                port = int(ssh_config.get("port") or 22)
                ssh_base = [
                    "ssh",
                    "-o", "StrictHostKeyChecking=no",
                    "-o", "BatchMode=yes",
                    "-o", "ConnectTimeout=5",
                    "-p", str(port),
                ]
                if key_path:
                    ssh_base.extend(["-i", str(key_path)])
                ssh_base.extend([f"{ssh_user}@{node_ip}", "systemctl is-active haproxy 2>/dev/null || echo inactive"])
                result = subprocess.run(
                    ssh_base,
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                raw = (result.stdout or "").strip().lower() or "unknown"
                if raw in ("active", "running"):
                    haproxy_status = "active"
                    node_info["state"] = "running"
                elif raw in ("inactive", "dead", "failed"):
                    haproxy_status = "inactive"
                else:
                    haproxy_status = "unknown"
            except Exception as e:
                log.debug("Synthetic HAProxy SSH check failed for %s: %s", node_ip, e)
        node_info["services"]["haproxy"] = haproxy_status

        existing_service = next((s for s in services if s.get("name") == "haproxy"), None)
        entry = {"ip": node_ip, "status": haproxy_status}
        if existing_service:
            # Replace unknown/inactive placeholder for same IP if we now have a better probe
            replaced = False
            for i, existing in enumerate(list(existing_service.get("nodes") or [])):
                if existing.get("ip") == node_ip:
                    existing_service["nodes"][i] = entry
                    replaced = True
                    break
            if not replaced:
                existing_service["nodes"].append(entry)
        else:
            services.append(
                {
                    "name": "haproxy",
                    "type": _get_service_type("haproxy"),
                    "nodes": [entry],
                }
            )

        nodes_info.append(node_info)


def _get_cluster_services_blocking(cluster_id: str) -> Dict[str, Any]:
    """SSH/Prometheus-free service probe for PG/MySQL/Mongo/CH.

    Runs in a worker thread so it never blocks the asyncio event loop
    (the previous inline ThreadPoolExecutor inside ``async def`` froze /health).
    """
    logger = logging.getLogger(__name__)
    db = SessionLocal()
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
        return _build_cluster_services_payload(cluster, db, logger)
    finally:
        db.close()


@router.get("/{cluster_id}/services")
async def get_cluster_services(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Get cluster services and nodes information from Patroni/Redis and server"""
    logger = logging.getLogger(__name__)
    from ..services.patroni_client import PatroniClient
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a Redis cluster
    engine_lower = (cluster.engine or "").lower()
    is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
    
    # If Redis cluster, return Redis-specific services
    if is_redis:
        result = await _get_redis_cluster_services(cluster, db)
        
        # Update cluster endpoints in database if they differ
        if result.get("read_write_endpoint") or result.get("read_only_endpoints"):
            from sqlalchemy.orm.attributes import flag_modified
            
            current_endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
            if not isinstance(current_endpoints, dict):
                current_endpoints = {}
            
            should_update = False
            
            # Update read_write endpoint
            if result.get("read_write_endpoint"):
                old_rw = current_endpoints.get("read_write")
                new_rw = result["read_write_endpoint"]
                if old_rw != new_rw:
                    current_endpoints["read_write"] = new_rw
                    should_update = True
                    print(f"[DEBUG] Updating Redis read_write endpoint: {old_rw} -> {new_rw}")
            
            # Update read_only endpoints
            if result.get("read_only_endpoints"):
                old_ro = current_endpoints.get("read_only", [])
                if isinstance(old_ro, str):
                    old_ro = [old_ro]
                old_ro_set = set(old_ro) if old_ro else set()
                
                new_ro = result["read_only_endpoints"]
                if isinstance(new_ro, str):
                    new_ro = [new_ro]
                new_ro_set = set(new_ro) if new_ro else set()
                
                if old_ro_set != new_ro_set:
                    if len(new_ro) == 1:
                        current_endpoints["read_only"] = new_ro[0]
                    else:
                        current_endpoints["read_only"] = new_ro
                    should_update = True
                    print(f"[DEBUG] Updating Redis read_only endpoints: {old_ro} -> {new_ro}")
            
            if should_update:
                cluster.endpoints = current_endpoints
                flag_modified(cluster, "endpoints")
                db.commit()
        
        return result

    # Blocking SSH probes must not run on the event loop (freezes /health and all pages).
    return await asyncio.to_thread(_get_cluster_services_blocking, str(cluster.id))


def _build_cluster_services_payload(cluster: Cluster, db: Session, logger: logging.Logger) -> Dict[str, Any]:
    """Build services/nodes payload (SSH probes). Caller owns the DB session."""
    engine_lower = (cluster.engine or "").lower()

    # Check if this is a cloud-managed cluster
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    cluster_type = labels.get("cluster_type", "self_managed")
    is_cloud_managed = cluster_type == "cloud_managed"
    
    services = []
    nodes_info = []
    read_only_endpoints = []
    node_ips: List[str] = [node.ip for node in cluster.nodes or [] if node.ip]
    read_write_endpoint = None

    # Get SSH configuration for the cluster
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    
    # Determine which services to check based on engine
    is_postgres = "postgres" in engine_lower
    is_mysql = ("mysql" in engine_lower or "mariadb" in engine_lower) and "mongo" not in engine_lower
    is_mongodb = "mongodb" in engine_lower
    is_clickhouse = "clickhouse" in engine_lower
    
    # Services to check for PostgreSQL (include haproxy for load balancer detection)
    pg_services = ["patroni", "postgresql", "pgbouncer", "etcd", "haproxy"]
    # Services to check for MySQL
    mysql_services = ["mysql", "mysqld", "mariadb", "proxysql", "orchestrator", "haproxy"]
    # Services to check for MongoDB replica set
    mongodb_services = ["mongod", "mongodb", "mongodb_exporter"]
    clickhouse_services = ["clickhouse-server", "clickhouse_exporter"]

    if is_postgres:
        services_to_check = pg_services
    elif is_mysql:
        services_to_check = mysql_services
    elif is_mongodb:
        services_to_check = mongodb_services
    elif is_clickhouse:
        services_to_check = clickhouse_services
    else:
        services_to_check = []
    
    # Query nodes for service status — one SSH per node (batched), in parallel.
    import subprocess
    from concurrent.futures import ThreadPoolExecutor, as_completed

    def _normalize_svc_status(raw: str) -> str:
        status = (raw or "unknown").strip().lower()
        if status in ("active", "running"):
            return "active"
        if status in ("inactive", "dead", "failed"):
            return "inactive"
        if status == "activating":
            return "starting"
        return status or "unknown"

    def _probe_node_services(node: Node) -> Dict[str, Any]:
        node_info = {
            "id": str(node.id),
            "ip": node.ip,
            "hostname": node.hostname or node.ip,
            "role": node.role or "unknown",
            "state": node.state or "unknown",
            "services": {name: "unknown" for name in services_to_check},
            "updated_at": node.updated_at.isoformat() if getattr(node, "updated_at", None) else None,
        }
        if not ssh_config or not services_to_check:
            return node_info
        try:
            ssh_user = ssh_config.get("username") or ssh_config.get("user") or "ubuntu"
            key_path = ssh_config.get("key_path") or ssh_config.get("private_key_path")
            port = int(ssh_config.get("port") or 22)
            ssh_base = [
                "ssh",
                "-o", "StrictHostKeyChecking=no",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=2",
                "-o", "ConnectionAttempts=1",
                "-o", "ServerAliveInterval=2",
                "-o", "ServerAliveCountMax=1",
                "-p", str(port),
            ]
            if key_path:
                ssh_base.extend(["-i", str(key_path)])
            ssh_base.append(f"{ssh_user}@{node.ip}")
            # Single remote script: print name=status for every unit
            remote = (
                "for s in "
                + " ".join(services_to_check)
                + '; do st=$(systemctl is-active "$s" 2>/dev/null || echo inactive); '
                'echo "$s=$st"; done'
            )
            if is_mongodb:
                remote += (
                    '; if pgrep -x mongod >/dev/null 2>&1; then '
                    'echo mongod=active; echo mongodb=active; fi'
                )
            result = subprocess.run(
                ssh_base + [remote],
                capture_output=True,
                text=True,
                timeout=5,
            )
            for line in (result.stdout or "").splitlines():
                if "=" not in line:
                    continue
                name, raw = line.split("=", 1)
                name = name.strip()
                if name in node_info["services"]:
                    node_info["services"][name] = _normalize_svc_status(raw)
        except Exception as e:
            logger.debug(f"Failed to probe services on {node.ip}: {e}")
        return node_info

    probe_nodes = [n for n in (cluster.nodes or []) if n.ip]
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(probe_nodes)))) as pool:
        futures = {pool.submit(_probe_node_services, n): n for n in probe_nodes}
        for fut in as_completed(futures):
            node = futures[fut]
            try:
                node_info = fut.result()
            except Exception as e:
                logger.debug(f"Service probe failed for {getattr(node, 'ip', '?')}: {e}")
                continue

            node_role = (node.role or "").lower()
            for service_name in services_to_check:
                status = node_info["services"].get(service_name, "unknown")
                # HAProxy lives on dedicated LB hosts — do not mark every DB node
                # as an inactive HAProxy member (that makes overall_status "degraded").
                if service_name == "haproxy":
                    if status != "active" and node_role not in ("haproxy", "load_balancer"):
                        continue
                existing_service = next((s for s in services if s["name"] == service_name), None)
                entry = {"ip": node_info["ip"], "status": status}
                if existing_service:
                    if not any(e.get("ip") == node_info["ip"] for e in existing_service["nodes"]):
                        existing_service["nodes"].append(entry)
                else:
                    services.append({
                        "name": service_name,
                        "type": _get_service_type(service_name),
                        "nodes": [entry],
                    })

            if node_role in ["primary", "master", "leader"]:
                if is_postgres:
                    read_write_endpoint = f"{node.ip}:5432"
                elif is_mongodb:
                    read_write_endpoint = f"{node.ip}:27017"
                elif is_clickhouse:
                    read_write_endpoint = f"{node.ip}:9000"
                else:
                    read_write_endpoint = f"{node.ip}:3306"
            elif node_role in ["replica", "standby", "secondary", "follower"]:
                port = 5432 if is_postgres else 27017 if is_mongodb else 9000 if is_clickhouse else 3306
                read_only_endpoints.append(f"{node.ip}:{port}")

            nodes_info.append(node_info)
    
    # External / dedicated LB host from endpoints/labels (Postgres + MySQL/Galera)
    if is_postgres or is_mysql:
        _append_synthetic_haproxy_nodes(cluster, nodes_info, services, ssh_config, logger)
    
    # Try to get Patroni cluster info for PostgreSQL (match members using private/public IP labels)
    if is_postgres and (cluster.nodes or []):
        try:
            import httpx
            from ..services.patroni_helpers import find_node_for_patroni_member, patroni_rest_port

            cluster_info = None
            for pg_node in cluster.nodes or []:
                if not pg_node.ip:
                    continue
                pport = patroni_rest_port(pg_node)
                try:
                    with httpx.Client(timeout=5.0) as client:
                        response = client.get(f"http://{pg_node.ip}:{pport}/cluster")
                        if response.status_code == 200:
                            cluster_info = response.json()
                            break
                except Exception as e:
                    logger.debug(f"Failed to get Patroni info from {pg_node.ip}:{pport}: {e}")
                    continue

            if cluster_info:
                members = cluster_info.get("members", [])
                db_nodes = list(cluster.nodes or [])
                for member in members:
                    member_host = member.get("host", "")
                    member_role = member.get("role", "")
                    member_state = member.get("state", "")
                    matched_node, _ = find_node_for_patroni_member(member, db_nodes)
                    if not matched_node:
                        continue
                    for node_info in nodes_info:
                        if node_info.get("id") != str(matched_node.id):
                            continue
                        node_info["patroni_role"] = member_role
                        node_info["patroni_state"] = member_state
                        node_info["lag"] = member.get("lag", 0)
                        if member_role == "leader":
                            read_write_endpoint = f"{member_host}:5432"
                        elif member_role in ("replica", "sync_standby", "standby", "sync"):
                            endpoint = f"{member_host}:5432"
                            if endpoint not in read_only_endpoints:
                                read_only_endpoints.append(endpoint)
                        break
        except Exception as e:
            logger.debug(f"Failed to query Patroni cluster: {e}")
    
    # HAProxy: drop inactive probes on non-LB hosts (DB nodes) so UI is N of real LBs only
    lb_ips: Set[str] = set()
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
    for key in ("haproxy", "load_balancer"):
        info = labels.get(key)
        if isinstance(info, dict):
            for raw in (info.get("node_ip"), info.get("ip"), info.get("endpoint")):
                if isinstance(raw, str) and raw.strip():
                    lb_ips.add(raw.split(":")[0].strip())
    for key in ("load_balancer", "external_lb", "internal_lb", "haproxy"):
        ep = endpoints.get(key)
        if isinstance(ep, str) and ep.strip():
            lb_ips.add(ep.split(":")[0].strip())
    for n in cluster.nodes or []:
        if (getattr(n, "role", None) or "").lower() in ("haproxy", "load_balancer") and getattr(n, "ip", None):
            lb_ips.add(n.ip)

    for service in services:
        if service.get("name") == "haproxy":
            pruned = []
            for entry in service.get("nodes") or []:
                ip = entry.get("ip")
                status = (entry.get("status") or "").lower()
                if status == "active":
                    pruned.append(entry)
                elif ip and ip in lb_ips:
                    pruned.append(entry)
            service["nodes"] = pruned or service.get("nodes") or []

        active_count = sum(1 for n in service["nodes"] if n["status"] == "active")
        total_count = len(service["nodes"])
        
        if total_count == 0:
            service["overall_status"] = "down"
        elif active_count == total_count:
            service["overall_status"] = "healthy"
        elif active_count > 0:
            service["overall_status"] = "degraded"
        else:
            service["overall_status"] = "down"
    
    return {
        "cluster_id": str(cluster.id),
        "engine": cluster.engine,
        "services": services,
        "nodes": nodes_info,
        "read_write_endpoint": read_write_endpoint,
        "read_only_endpoints": read_only_endpoints,
        "timestamp": datetime.utcnow().isoformat()
    }


def _get_service_type(service_name: str) -> str:
    """Get the type/category of a service"""
    service_types = {
        "patroni": "orchestrator",
        "postgresql": "database",
        "pgbouncer": "pooler",
        "etcd": "consensus",
        "haproxy": "load_balancer",
        "mysql": "database",
        "mysqld": "database",
        "mariadb": "database",
        "proxysql": "pooler",
        "orchestrator": "orchestrator",
        "redis": "cache",
        "sentinel": "orchestrator",
        "mongod": "database",
        "mongodb": "database",
        "mongodb_exporter": "monitoring",
        "clickhouse-server": "database",
        "clickhouse_exporter": "monitoring",
    }
    return service_types.get(service_name.lower(), "unknown")


# Failover endpoint
class FailoverRequest(BaseModel):
    target_node: str = Field(..., description="IP address or hostname of the replica node to promote")
    action: str = Field(default="switchover", description="Failover action: 'switchover' (planned) or 'failover' (emergency)")
    force: bool = Field(default=False, description="Force failover even if replica is not in healthy state (use with caution)")
    skip_health_check: bool = Field(default=False, description="Skip health check and wait period (use with caution)")


@router.post("/{cluster_id}/failover")
def failover_cluster(cluster_id: str, req: FailoverRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Promote a replica node to primary (failover/switchover)"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()

    from ..services.engine_support import is_galera_cluster

    if is_galera_cluster(cluster):
        raise HTTPException(
            status_code=400,
            detail=(
                "Galera/wsrep is multi-primary: classic replica promotion (STOP SLAVE / CHANGE MASTER) "
                "does not apply. Use node stop/start, bootstrap a donor after outage, or restore via "
                "XtraBackup with mode=galera_bootstrap."
            ),
        )

    # Find the target node
    target_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == req.target_node, Node.hostname == req.target_node)
    ).first()
    
    if not target_node:
        raise HTTPException(status_code=404, detail=f"Node {req.target_node} not found in cluster")
    
    # Check if target node is a replica
    node_role = (target_node.role or "").lower()
    if node_role not in ["replica", "standby", "secondary", "follower"]:
        raise HTTPException(
            status_code=400, 
            detail=f"Node {req.target_node} is not a replica. Current role: {node_role}"
        )
    
    if engine_lower == "clickhouse":
        from sqlalchemy.orm.attributes import flag_modified
        current_primary = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "master", "leader"]),
        ).first()
        if current_primary and current_primary.id != target_node.id:
            current_primary.role = "replica"
        target_node.role = "primary"
        endpoints = dict(cluster.endpoints) if isinstance(cluster.endpoints, dict) else {}
        target_labels = target_node.labels if isinstance(target_node.labels, dict) else {}
        rw_port = target_labels.get("port") or target_labels.get("clickhouse_tcp_port") or 9000
        members = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        others = []
        for member in members:
            if member.id == target_node.id or not member.ip:
                continue
            labels = member.labels if isinstance(member.labels, dict) else {}
            port = labels.get("port") or labels.get("clickhouse_tcp_port") or 9000
            others.append(f"{member.ip}:{port}")
        endpoints["read_write"] = f"{target_node.ip}:{rw_port}"
        endpoints["read_only"] = others[0] if len(others) == 1 else others
        cluster.endpoints = endpoints
        flag_modified(cluster, "endpoints")
        job = Job(
            id=str(uuid.uuid4()),
            type="failover",
            cluster_id=cluster.id,
            payload={
                "target_node": req.target_node,
                "action": req.action,
                "original_primary_ip": current_primary.ip if current_primary else None,
            },
            status="succeeded",
        )
        job.completed_at = datetime.utcnow()
        db.add(job)
        db.commit()
        return {
            "job": {"id": str(job.id), "type": job.type, "status": job.status},
            "message": (
                f"{target_node.ip} is now the recorded ClickHouse primary. "
                "Applications should use the updated read/write endpoint. "
                "ReplicatedMergeTree keeps copying data. ClickHouse Keeper is used when the cluster has 3 or more nodes."
            ),
        }

    # Get SSH config for MySQL failover (if needed)
    ssh_config = None
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower.startswith("mysql") or "mariadb" in engine_lower or "percona" in engine_lower
    
    if is_mysql:
        # Try to get SSH config from latest provision job
        from ..models import Job as JobModel
        provision_job = db.query(JobModel).filter(
            JobModel.cluster_id == cluster.id,
            JobModel.type.in_(["provision_cluster", "provision_redis_cluster", "provision_mongodb_replicaset", "import_cluster"])
        ).order_by(JobModel.started_at.desc()).first()
        
        if provision_job and isinstance(provision_job.payload, dict):
            ssh_config = provision_job.payload.get("ssh_config")
    
    # Create failover job
    # Note: promote_replica task expects replica_node_id (node.id), not IP
    job_payload = {
        "replica_node_id": str(target_node.id),  # Use node ID, not IP
        "target_node": req.target_node,  # Keep for reference
        "action": req.action,
        "force": req.force,
        "skip_health_check": req.skip_health_check,
    }
    current_primary = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    if current_primary:
        job_payload["original_primary_ip"] = current_primary.ip or current_primary.hostname
        job_payload["from_node_ip"] = job_payload["original_primary_ip"]
    
    # Add SSH config to metadata for MySQL failover
    if ssh_config:
        job_payload["metadata"] = {"ssh_config": ssh_config}
    
    job = Job(
        id=str(uuid.uuid4()),
        type="failover",
        cluster_id=cluster.id,
        payload=job_payload,
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Trigger Celery task - use promote_replica task
    from ..celery_app import celery_app
    celery_app.send_task("tasks.failover.promote_replica", args=[str(job.id)])
    
    return {
        "job": {"id": str(job.id), "type": job.type, "status": job.status},
        "message": f"Failover initiated. {req.target_node} will be promoted to primary."
    }


@router.get("/{cluster_id}/failover/preview")
def get_failover_preview(
    cluster_id: str,
    candidate_node_id: Optional[str] = Query(None, description="Optional candidate node ID or IP"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get failover preview information"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()

    from ..services.engine_support import is_galera_cluster, is_mysql_family
    if is_galera_cluster(cluster):
        raise HTTPException(
            status_code=400,
            detail="Galera does not support classic replica promotion. Use node stop/start or galera_bootstrap restore.",
        )

    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    # Get replica nodes (exclude LB/pooler infra and unset roles that are often HAProxy)
    replica_nodes = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["replica", "standby", "secondary", "follower", "slave"]),
    ).all()
    
    # If candidate_node_id is provided, use it; otherwise use first replica
    candidate_node = None
    if candidate_node_id:
        candidate_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            or_(
                Node.id == candidate_node_id,
                Node.ip == candidate_node_id,
                Node.hostname == candidate_node_id
            )
        ).first()
    
    if not candidate_node and replica_nodes:
        candidate_node = replica_nodes[0]
    
    if not candidate_node:
        raise HTTPException(status_code=400, detail="No candidate replica node found")
    
    # Query actual replication lag from Patroni API or PostgreSQL
    replication_lag_seconds = 0.0
    warnings = []
    prerequisites_met = True
    
    # Try Patroni API first for PostgreSQL clusters
    if "postgres" in engine_lower:
        try:
            import httpx
            # Try to get cluster info from Patroni REST API
            patroni_port = 8008
            patroni_url = f"http://{primary_node.ip}:{patroni_port}/cluster"
            
            with httpx.Client(timeout=5.0) as client:
                response = client.get(patroni_url)
                if response.status_code == 200:
                    cluster_info = response.json()
                    members = cluster_info.get("members", [])
                    
                    # Find the candidate node's lag
                    for member in members:
                        member_host = member.get("host", "")
                        if member_host == candidate_node.ip or member.get("name") == candidate_node.hostname:
                            lag = member.get("lag", 0)
                            if lag is not None:
                                replication_lag_seconds = float(lag)
                            break
        except Exception as e:
            logger.debug(f"Failed to get replication lag from Patroni API: {e}")
            
            # Fallback: Query PostgreSQL directly via SSH
            try:
                ssh_config = _resolve_cluster_ssh_config(cluster, db)
                if ssh_config:
                    import subprocess
                    ssh_cmd = f"ssh -o StrictHostKeyChecking=no -o ConnectTimeout=5 {ssh_config['username']}@{primary_node.ip}"
                    
                    # Query pg_stat_replication for lag
                    sql_query = """
                    SELECT 
                        client_addr,
                        EXTRACT(EPOCH FROM (now() - replay_lag)) as lag_seconds
                    FROM pg_stat_replication
                    WHERE client_addr = '{candidate_ip}'
                    """.format(candidate_ip=candidate_node.ip)
                    
                    psql_cmd = f'sudo -u postgres psql -t -A -c "{sql_query}"'
                    full_cmd = f'{ssh_cmd} "{psql_cmd}"'
                    
                    result = subprocess.run(
                        full_cmd,
                        shell=True,
                        capture_output=True,
                        text=True,
                        timeout=10
                    )
                    
                    if result.returncode == 0 and result.stdout.strip():
                        parts = result.stdout.strip().split("|")
                        if len(parts) >= 2:
                            try:
                                replication_lag_seconds = float(parts[1])
                            except ValueError:
                                pass
            except Exception as e2:
                logger.debug(f"Failed to get replication lag via SSH: {e2}")
    
    # For MySQL-family (include Percona Server; exclude Mongo), query replication lag
    elif is_mysql_family(cluster.engine):
        try:
            ssh_config = _resolve_cluster_ssh_config(cluster, db)
            if ssh_config:
                import subprocess
                ssh_user = ssh_config.get("user") or ssh_config.get("username") or "root"
                ssh_cmd = f"ssh -o StrictHostKeyChecking=no -o ConnectTimeout=5 {ssh_user}@{candidate_node.ip}"
                
                mysql_cmd = (
                    "mysql -e 'SHOW REPLICA STATUS\\G' 2>/dev/null | "
                    "grep -E 'Seconds_Behind_(Source|Master)' | head -1 | awk '{print $2}'"
                )
                full_cmd = f'{ssh_cmd} "{mysql_cmd}"'
                
                result = subprocess.run(
                    full_cmd,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                
                if result.returncode == 0 and result.stdout.strip():
                    try:
                        lag_value = result.stdout.strip()
                        if lag_value.lower() != "null":
                            replication_lag_seconds = float(lag_value)
                    except ValueError:
                        pass
        except Exception as e:
            logger.debug(f"Failed to get MySQL replication lag: {e}")
    
    # Calculate estimated downtime based on cluster state
    estimated_downtime_seconds = _calculate_estimated_downtime(
        cluster, primary_node, candidate_node, replication_lag_seconds, db
    )
    
    # Set warnings based on lag
    if replication_lag_seconds > 30:
        warnings.append(f"High replication lag ({replication_lag_seconds:.1f}s). Failover may result in data loss.")
        prerequisites_met = False
    elif replication_lag_seconds > 10:
        warnings.append(f"Moderate replication lag ({replication_lag_seconds:.1f}s). Some recent transactions may be lost.")
    elif replication_lag_seconds > 5:
        warnings.append(f"Minor replication lag ({replication_lag_seconds:.1f}s).")
    
    # Return preview data (frontend expects either direct object or wrapped in "preview" key)
    preview_data = {
        "current_primary": {
            "name": primary_node.hostname or primary_node.ip or "Unknown",
            "ip": primary_node.ip,
            "role": primary_node.role or "primary"
        },
        "candidate_replica": {
            "name": candidate_node.hostname or candidate_node.ip or "Unknown",
            "ip": candidate_node.ip,
            "role": candidate_node.role or "replica"
        },
        "replication_lag_seconds": round(replication_lag_seconds, 2),
        "estimated_downtime_seconds": round(estimated_downtime_seconds, 2),
        "prerequisites_met": prerequisites_met,
        "warnings": warnings
    }
    
    # Return both formats for compatibility
    return {
        "preview": preview_data,
        **preview_data  # Also include at root level for direct access
    }


def _calculate_estimated_downtime(
    cluster: Cluster,
    primary_node: Node,
    candidate_node: Node,
    replication_lag: float,
    db: Session
) -> float:
    """
    Calculate estimated downtime for failover based on cluster state.
    
    Factors considered:
    - Replication lag (time to apply pending WAL)
    - Network latency between nodes
    - Service restart time
    - Client reconnection time
    """
    base_downtime = 5.0  # Base time for service switch
    
    engine_lower = (cluster.engine or "").lower()
    
    # Add time for replication lag catch-up
    if replication_lag > 0:
        # Estimate 1 second per second of lag (WAL replay speed varies)
        base_downtime += replication_lag
    
    # PostgreSQL/Patroni specific
    if "postgres" in engine_lower:
        # Patroni switchover is usually fast (~5-10s)
        # Emergency failover may take longer (~15-30s)
        base_downtime += 5.0  # Patroni coordination time
        
        # Check if using synchronous replication
        try:
            labels = cluster.labels if isinstance(cluster.labels, dict) else {}
            if labels.get("synchronous_replication") == "true":
                # Synchronous replication means less data loss risk but same failover time
                pass
        except Exception:
            pass
    
    # MySQL / MariaDB / Percona Server specific
    elif (
        "mysql" in engine_lower
        or "mariadb" in engine_lower
        or (engine_lower.startswith("percona") and "mongo" not in engine_lower)
    ):
        base_downtime += 10.0  # MySQL failover typically takes longer
    
    # Add client reconnection time estimate
    base_downtime += 2.0
    
    # Cap at reasonable maximum
    return min(base_downtime, 300.0)  # Max 5 minutes


@router.get("/{cluster_id}/failover/history")
def get_failover_history(
    cluster_id: str,
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get failover history for a cluster"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get failover jobs
    failover_jobs = db.query(Job).filter(
        Job.cluster_id == cluster_id,
        Job.type.in_(["failover", "promote_replica", "rollback"])
    ).order_by(desc(Job.started_at)).limit(limit).all()
    
    failovers = []
    for job in failover_jobs:
        payload = job.payload if isinstance(job.payload, dict) else {}
        failovers.append({
            "id": str(job.id),
            "type": job.type,
            "timestamp": job.started_at.isoformat() if job.started_at else job.created_at.isoformat() if job.created_at else None,
            "status": job.status,
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
            "duration_seconds": (job.completed_at - job.started_at).total_seconds() if job.completed_at and job.started_at else None,
            "candidate_node_id": payload.get("replica_node_id"),
            "replica_node_id": payload.get("replica_node_id"),
            "force": payload.get("force", False),
            "error_message": job.error_message
        })
    
    return {
        "failovers": failovers,
        "total": len(failovers)
    }


@router.post("/{cluster_id}/failover/rollback")
def rollback_failover(
    cluster_id: str,
    failover_id: Optional[str] = Query(None, description="Failover job ID to rollback"),
    target_node_ip: Optional[str] = Query(None, description="Target node IP to promote (optional)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Rollback a failover operation by switching back to the original primary.
    
    For Patroni clusters, this performs a switchover to the specified target node
    or to the original primary from the failover job.
    
    Args:
        cluster_id: Cluster ID
        failover_id: Optional failover job ID to rollback (used to find original primary)
        target_node_ip: Optional target node IP to promote (overrides original primary)
    """
    import subprocess
    import httpx
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    
    # Find target node to promote
    original_primary_ip = None
    
    # If failover_id provided, get original primary from job payload
    if failover_id:
        failover_job = db.query(Job).filter(
            Job.id == failover_id,
            Job.cluster_id == cluster_id,
            Job.type.in_(["failover", "switchover"])
        ).first()
        
        if failover_job and failover_job.payload:
            payload = failover_job.payload if isinstance(failover_job.payload, dict) else {}
            original_primary_ip = payload.get("original_primary_ip") or payload.get("from_node_ip")
    
    # Use target_node_ip if provided, otherwise use original primary
    target_ip = target_node_ip or original_primary_ip
    
    # If no target, find current replicas
    if not target_ip:
        replica_nodes = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["replica", "standby", "secondary"])
        ).all()
        
        if not replica_nodes:
            raise HTTPException(
                status_code=400,
                detail="No replica nodes found for rollback. Please specify target_node_ip."
            )
        
        # Use first replica as default target
        target_ip = replica_nodes[0].ip or replica_nodes[0].hostname
    
    # Validate target node exists and is not current primary
    target_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == target_ip, Node.hostname == target_ip)
    ).first()
    
    if not target_node:
        raise HTTPException(status_code=404, detail=f"Target node {target_ip} not found in cluster")
    
    if target_node.role in ["primary", "leader", "master"]:
        raise HTTPException(
            status_code=400,
            detail=f"Target node {target_ip} is already the primary. No rollback needed."
        )

    if not is_postgres:
        job = Job(
            id=str(uuid.uuid4()),
            type="rollback",
            cluster_id=cluster.id,
            payload={
                "replica_node_id": str(target_node.id),
                "target_node": target_ip,
                "action": "switchover",
                "force": False,
                "rollback_of": failover_id,
            },
            status="queued",
        )
        db.add(job)
        db.commit()
        from ..celery_app import celery_app
        celery_app.send_task("tasks.failover.promote_replica", args=[str(job.id)])
        return {
            "success": True,
            "job": {"id": str(job.id), "status": job.status, "type": job.type},
            "message": f"Rollback queued. {target_ip} will be promoted.",
        }
    
    # Get current primary for Patroni API access
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"])
    ).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No primary node found for Patroni API access")
    
    primary_ip = primary_node.ip or primary_node.hostname
    
    # Get SSH config for potential SSH-based commands
    ssh_user = "root"
    ssh_key = None
    if isinstance(cluster.labels, dict):
        ssh_config = cluster.labels.get("ssh_config", {})
        if isinstance(ssh_config, dict):
            ssh_user = ssh_config.get("user", "root")
            ssh_key = ssh_config.get("key_path")
    
    # Try Patroni REST API switchover first
    patroni_port = 8008
    patroni_success = False
    patroni_error = None
    
    # Get cluster name for Patroni
    cluster_name = cluster.name.replace(" ", "_").lower()
    if isinstance(cluster.labels, dict):
        cluster_name = cluster.labels.get("patroni_cluster_name", cluster_name)
    
    # Try REST API switchover
    try:
        switchover_url = f"http://{primary_ip}:{patroni_port}/switchover"
        switchover_data = {
            "leader": cluster_name,
            "candidate": target_ip.replace(".", "-")  # Patroni uses hostname format
        }
        
        # Try with httpx
        with httpx.Client(timeout=30.0) as client:
            response = client.post(switchover_url, json=switchover_data)
            
            if response.status_code in [200, 202]:
                patroni_success = True
            else:
                patroni_error = f"Patroni API returned {response.status_code}: {response.text}"
    except Exception as e:
        patroni_error = f"Patroni REST API failed: {str(e)}"
    
    # If REST API failed, try patronictl via SSH
    if not patroni_success:
        try:
            ssh_cmd_base = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10"]
            if ssh_key:
                ssh_cmd_base.extend(["-i", ssh_key])
            ssh_cmd_base.append(f"{ssh_user}@{primary_ip}")
            
            # Use patronictl switchover
            patronictl_cmd = f"patronictl -c /etc/patroni/patroni.yml switchover {cluster_name} --candidate {target_ip} --force"
            
            full_cmd = ssh_cmd_base + [patronictl_cmd]
            proc = subprocess.run(full_cmd, capture_output=True, text=True, timeout=60)
            
            if proc.returncode == 0:
                patroni_success = True
            else:
                # Try alternative command format
                patronictl_cmd_alt = f"patronictl switchover --master {primary_ip} --candidate {target_ip} --force"
                full_cmd = ssh_cmd_base + [patronictl_cmd_alt]
                proc = subprocess.run(full_cmd, capture_output=True, text=True, timeout=60)
                
                if proc.returncode == 0:
                    patroni_success = True
                else:
                    patroni_error = f"patronictl failed: {proc.stderr or proc.stdout}"
        
        except subprocess.TimeoutExpired:
            patroni_error = "SSH command timed out"
        except Exception as e:
            patroni_error = f"SSH command failed: {str(e)}"
    
    if patroni_success:
        # Create job record for rollback
        rollback_job = Job(
            id=str(uuid4()),
            type="failover_rollback",
            cluster_id=cluster_id,
            payload={
                "target_node_ip": target_ip,
                "original_failover_id": failover_id,
                "from_node_ip": primary_ip
            },
            status="succeeded",
            started_at=datetime.utcnow(),
            completed_at=datetime.utcnow()
        )
        db.add(rollback_job)
        
        # Update node roles (will be synced by cluster_sync task)
        target_node.role = "primary"
        primary_node.role = "replica"
        
        db.commit()
        
        return {
            "success": True,
            "message": f"Failover rollback initiated. {target_ip} is being promoted to primary.",
            "cluster_id": cluster_id,
            "target_node_ip": target_ip,
            "previous_primary_ip": primary_ip,
            "job_id": str(rollback_job.id)
        }
    else:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to rollback failover: {patroni_error}"
        )


# Node actions endpoints
@router.post("/{cluster_id}/nodes/{node_ip}/restart")
def restart_node(cluster_id: str, node_ip: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Restart a node"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    # Create restart job
    # Note: process_node_action expects node_id (node.id) or node_ip in payload
    job = Job(
        id=str(uuid.uuid4()),
        type="node_action:restart_node",
        cluster_id=cluster.id,
        payload={
            "node_id": str(node.id),
            "node_ip": node_ip,
            "node_hostname": node.hostname,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Trigger Celery task
    from ..tasks.node_actions import process_node_action
    process_node_action.delay(str(job.id))
    
    return {
        "job": {"id": str(job.id), "type": job.type, "status": job.status},
        "message": f"Restart initiated for node {node_ip}"
    }


@router.post("/{cluster_id}/nodes/{node_ip}/start")
def start_node(cluster_id: str, node_ip: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Start a node"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    # Create start job
    # Note: process_node_action expects node_id (node.id) or node_ip in payload
    job = Job(
        id=str(uuid.uuid4()),
        type="node_action:start_node",
        cluster_id=cluster.id,
        payload={
            "node_id": str(node.id),
            "node_ip": node_ip,
            "node_hostname": node.hostname,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Trigger Celery task
    from ..tasks.node_actions import process_node_action
    process_node_action.delay(str(job.id))
    
    return {
        "job": {"id": str(job.id), "type": job.type, "status": job.status},
        "message": f"Start initiated for node {node_ip}"
    }


@router.post("/{cluster_id}/nodes/{node_ip}/stop")
def stop_node(cluster_id: str, node_ip: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Stop a node"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    # Create stop job
    # Note: process_node_action expects node_id (node.id) or node_ip in payload
    job = Job(
        id=str(uuid.uuid4()),
        type="node_action:stop_node",
        cluster_id=cluster.id,
        payload={
            "node_id": str(node.id),
            "node_ip": node_ip,
            "node_hostname": node.hostname,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Trigger Celery task
    from ..tasks.node_actions import process_node_action
    process_node_action.delay(str(job.id))
    
    return {
        "job": {"id": str(job.id), "type": job.type, "status": job.status},
        "message": f"Stop initiated for node {node_ip}"
    }


@router.get("/{cluster_id}/nodes/{node_ip}/info")
async def get_node_info(
    cluster_id: str,
    node_ip: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get detailed information about a specific node.
    
    Returns node details, role, status, and real-time service status.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    # Get SSH config for service checks
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    
    # Basic node info
    node_info = {
        "id": str(node.id),
        "ip": node.ip,
        "hostname": node.hostname,
        "role": node.role,
        "state": node.state,
        "zone": node.zone,
        "machine_type": node.machine_type,
        "storage_gb": node.storage_gb,
        "labels": node.labels or {},
        "created_at": node.created_at.isoformat() if node.created_at else None,
        "cluster": {
            "id": str(cluster.id),
            "name": cluster.name,
            "engine": cluster.engine,
            "version": cluster.version,
        },
        "services": {},
        "replication": None,
    }
    
    # Try to get service status via SSH
    if PARAMIKO_AVAILABLE and ssh_config.get("user"):
        import paramiko
        
        try:
            ssh = paramiko.SSHClient()
            ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            
            connect_kwargs = {
                "hostname": node.ip or node.hostname,
                "username": ssh_config.get("user"),
                "timeout": 10,
            }
            
            if ssh_config.get("key_path"):
                connect_kwargs["key_filename"] = ssh_config["key_path"]
            elif ssh_config.get("password"):
                connect_kwargs["password"] = ssh_config["password"]
            
            ssh.connect(**connect_kwargs)
            
            # Check services based on engine and role
            services_to_check = []
            engine_lower = (cluster.engine or "").lower()
            
            if engine_lower.startswith("postgres") or engine_lower in ("pgedge", "timescaledb"):
                services_to_check = ["postgresql", "patroni", "postgres_exporter"]
            elif engine_lower in ("mysql", "mariadb", "percona"):
                services_to_check = ["mysql", "mysqld", "mariadb", "mysqld_exporter"]
            elif engine_lower == "redis":
                services_to_check = ["redis-server", "redis", "redis_exporter"]
            
            if node.role == "pgbouncer":
                services_to_check = ["pgbouncer"]
            
            for service in services_to_check:
                try:
                    _, stdout, _ = ssh.exec_command(f"systemctl is-active {service} 2>/dev/null", timeout=5)
                    status = stdout.read().decode().strip()
                    if status in ("active", "inactive", "failed"):
                        node_info["services"][service] = status
                except:
                    pass
            
            # Get replication status for PostgreSQL replica
            if node.role == "replica" and engine_lower.startswith("postgres"):
                try:
                    _, stdout, _ = ssh.exec_command(
                        "sudo -u postgres psql -t -c \"SELECT pg_is_in_recovery(), pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn()\" 2>/dev/null",
                        timeout=10
                    )
                    result = stdout.read().decode().strip()
                    if result and "|" in result:
                        parts = [p.strip() for p in result.split("|")]
                        node_info["replication"] = {
                            "is_replica": parts[0] == "t" if len(parts) > 0 else None,
                            "receive_lsn": parts[1] if len(parts) > 1 else None,
                            "replay_lsn": parts[2] if len(parts) > 2 else None,
                        }
                except:
                    pass
            
            # Get Patroni status if available
            if "patroni" in node_info["services"]:
                try:
                    port = node.labels.get("patroni_rest_port", "8008") if node.labels else "8008"
                    _, stdout, _ = ssh.exec_command(f"curl -s http://127.0.0.1:{port}/patroni 2>/dev/null", timeout=5)
                    patroni_data = stdout.read().decode().strip()
                    if patroni_data:
                        import json
                        node_info["patroni"] = json.loads(patroni_data)
                except:
                    pass
            
            ssh.close()
        except Exception as e:
            node_info["ssh_error"] = str(e)
    
    return node_info


@router.get("/{cluster_id}/nodes/{node_ip}/config/postgresql")
async def get_node_postgresql_config(
    cluster_id: str,
    node_ip: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get PostgreSQL configuration from a node.
    
    Returns parsed postgresql.conf settings.
    """
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="SSH not available. Install paramiko.")
    
    import paramiko
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config.get("user"):
        raise HTTPException(status_code=400, detail="SSH configuration not available")
    
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            "hostname": node.ip or node.hostname,
            "username": ssh_config.get("user"),
            "timeout": 10,
        }
        
        if ssh_config.get("key_path"):
            connect_kwargs["key_filename"] = ssh_config["key_path"]
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        
        ssh.connect(**connect_kwargs)
        
        # Find postgresql.conf path
        _, stdout, _ = ssh.exec_command(
            "sudo -u postgres psql -t -c \"SHOW config_file\" 2>/dev/null || "
            "ls -1 /etc/postgresql/*/main/postgresql.conf 2>/dev/null | head -1 || "
            "ls -1 /var/lib/pgsql/*/data/postgresql.conf 2>/dev/null | head -1",
            timeout=10
        )
        config_path = stdout.read().decode().strip().split("\n")[0].strip()
        
        if not config_path or config_path == "":
            raise HTTPException(status_code=404, detail="postgresql.conf not found")
        
        # Read config file
        _, stdout, stderr = ssh.exec_command(f"sudo cat {config_path}", timeout=10)
        config_content = stdout.read().decode()
        error = stderr.read().decode()
        
        if error and "permission denied" in error.lower():
            raise HTTPException(status_code=403, detail="Permission denied reading config")
        
        ssh.close()
        
        # Parse config into key-value pairs
        settings = {}
        raw_lines = []
        
        for line in config_content.split("\n"):
            raw_lines.append(line)
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            
            # Handle key = value format
            if "=" in line:
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.split("#")[0].strip()  # Remove inline comments
                # Remove quotes
                if value.startswith("'") and value.endswith("'"):
                    value = value[1:-1]
                elif value.startswith('"') and value.endswith('"'):
                    value = value[1:-1]
                settings[key] = value
        
        return {
            "node_ip": node_ip,
            "config_path": config_path,
            "settings": settings,
            "raw_content": config_content,
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {str(e)}")


@router.get("/{cluster_id}/nodes/{node_ip}/config/patroni")
async def get_node_patroni_config(
    cluster_id: str,
    node_ip: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get Patroni configuration from a node.
    
    Returns parsed patroni.yml settings.
    """
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="SSH not available. Install paramiko.")
    
    import paramiko
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config.get("user"):
        raise HTTPException(status_code=400, detail="SSH configuration not available")
    
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            "hostname": node.ip or node.hostname,
            "username": ssh_config.get("user"),
            "timeout": 10,
        }
        
        if ssh_config.get("key_path"):
            connect_kwargs["key_filename"] = ssh_config["key_path"]
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        
        ssh.connect(**connect_kwargs)
        
        # Read patroni config
        _, stdout, stderr = ssh.exec_command(
            "sudo cat /etc/patroni/patroni.yml 2>/dev/null || "
            "sudo cat /etc/patroni.yml 2>/dev/null || "
            "sudo cat /opt/patroni/patroni.yml 2>/dev/null",
            timeout=10
        )
        config_content = stdout.read().decode()
        error = stderr.read().decode()
        
        ssh.close()
        
        if not config_content.strip():
            return {
                "node_ip": node_ip,
                "config_path": None,
                "settings": None,
                "raw_content": None,
                "error": "Patroni configuration not found"
            }
        
        # Parse YAML
        import yaml
        try:
            settings = yaml.safe_load(config_content)
        except:
            settings = None
        
        return {
            "node_ip": node_ip,
            "config_path": "/etc/patroni/patroni.yml",
            "settings": settings,
            "raw_content": config_content,
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {str(e)}")


@router.get("/{cluster_id}/nodes/{node_ip}/services")
async def get_node_services(
    cluster_id: str,
    node_ip: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get status of all services on a node.
    
    Returns detailed service status from systemd.
    """
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="SSH not available. Install paramiko.")
    
    import paramiko
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config.get("user"):
        raise HTTPException(status_code=400, detail="SSH configuration not available")
    
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            "hostname": node.ip or node.hostname,
            "username": ssh_config.get("user"),
            "timeout": 10,
        }
        
        if ssh_config.get("key_path"):
            connect_kwargs["key_filename"] = ssh_config["key_path"]
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        
        ssh.connect(**connect_kwargs)
        
        # Determine services to check based on engine
        engine_lower = (cluster.engine or "").lower()
        
        if node.role == "pgbouncer":
            services = ["pgbouncer"]
        elif engine_lower.startswith("postgres") or engine_lower in ("pgedge", "timescaledb"):
            services = ["postgresql", "patroni", "etcd", "postgres_exporter", "node_exporter"]
        elif engine_lower in ("mysql", "mariadb", "percona"):
            services = ["mysql", "mysqld", "mariadb", "mysqld_exporter", "node_exporter"]
        elif engine_lower == "redis":
            services = ["redis-server", "redis", "redis-sentinel", "redis_exporter", "node_exporter"]
        else:
            services = ["postgresql", "patroni", "mysql", "redis-server", "node_exporter"]
        
        results = {}
        
        for service in services:
            try:
                # Get service status
                _, stdout, _ = ssh.exec_command(
                    f"systemctl show {service} --property=ActiveState,SubState,LoadState,MainPID 2>/dev/null",
                    timeout=5
                )
                output = stdout.read().decode().strip()
                
                if output:
                    props = {}
                    for line in output.split("\n"):
                        if "=" in line:
                            k, v = line.split("=", 1)
                            props[k] = v
                    
                    if props.get("LoadState") != "not-found":
                        results[service] = {
                            "active": props.get("ActiveState"),
                            "sub": props.get("SubState"),
                            "pid": props.get("MainPID"),
                        }
            except:
                pass
        
        ssh.close()
        
        return {
            "node_ip": node_ip,
            "services": results,
        }
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get services: {str(e)}")


@router.delete("/{cluster_id}/nodes/{node_ip}")
def remove_node(cluster_id: str, node_ip: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Remove a node from the cluster"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        or_(Node.ip == node_ip, Node.hostname == node_ip)
    ).first()
    
    if not node:
        raise HTTPException(status_code=404, detail=f"Node {node_ip} not found")
    
    node_role = (node.role or "").lower()
    if node_role in ("primary", "master", "leader"):
        raise HTTPException(
            status_code=400,
            detail="Cannot remove the primary node. Fail over first, then remove the former primary.",
        )

    # Check if this is the last node
    node_count = db.query(Node).filter(Node.cluster_id == cluster_id).count()
    if node_count <= 1:
        raise HTTPException(
            status_code=400,
            detail="Cannot remove the last node from the cluster"
        )

    from ..tasks.node_actions import _resolve_cluster_ssh_config_from_jobs
    try:
        ssh_config = _resolve_cluster_ssh_config_from_jobs(db, cluster)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    
    # Create remove job with the payload process_node_action expects
    job = Job(
        id=str(uuid.uuid4()),
        type="node_action:remove_node",
        cluster_id=cluster.id,
        payload={
            "node_id": str(node.id),
            "node_ip": node.ip or node_ip,
            "node_hostname": node.hostname or node_ip,
            "metadata": {
                "node_ip": node.ip or node_ip,
                "node_hostname": node.hostname or node_ip,
                "node_role": node.role,
                "ssh_config": ssh_config,
            },
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    try:
        celery_app.send_task("tasks.node_actions.process_node_action", args=[str(job.id)])
    except Exception as enqueue_error:
        job.status = "failed"
        job.error_message = f"Failed to enqueue remove-node task: {enqueue_error}"
        job.completed_at = datetime.utcnow()
        db.commit()
        logger.error("Failed to enqueue remove_node for job %s: %s", job.id, enqueue_error, exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="Remove-node job was not started. Confirm the Celery worker is running.",
        )
    
    return {
        "job": {"id": str(job.id), "type": job.type, "status": job.status},
        "message": f"Removal initiated for node {node_ip}"
    }


# ============================================================================
# Maintenance Operations Endpoints
# ============================================================================

@router.get("/{cluster_id}/maintenance/vacuum/status")
def get_vacuum_status(
    cluster_id: str,
    database: str = Query("postgres", description="Database name"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get vacuum status for a database"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        return maintenance_manager.get_vacuum_status(database)
    except Exception as e:
        logger.error(f"Failed to get vacuum status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get vacuum status: {str(e)}")


@router.get("/{cluster_id}/maintenance/vacuum/autovacuum-config")
def get_autovacuum_config(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get autovacuum configuration"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        return maintenance_manager.get_autovacuum_config()
    except Exception as e:
        logger.error(f"Failed to get autovacuum config: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get autovacuum config: {str(e)}")


@router.post("/{cluster_id}/maintenance/vacuum/run")
def run_vacuum(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Run vacuum operation"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        result = maintenance_manager.run_vacuum(
            database=req.get("database", "postgres"),
            table=req.get("table"),
            schema=req.get("schema", "public"),
            full=req.get("full", False),
            analyze=req.get("analyze", False),
            verbose=req.get("verbose", False),
            freeze=req.get("freeze", False),
            disable_page_skipping=req.get("disable_page_skipping", False)
        )
        return result
    except Exception as e:
        logger.error(f"Failed to run vacuum: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to run vacuum: {str(e)}")


@router.put("/{cluster_id}/maintenance/vacuum/autovacuum-config")
def update_autovacuum_config(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Update autovacuum configuration"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        result = maintenance_manager.update_autovacuum_config(req)
        return result
    except Exception as e:
        logger.error(f"Failed to update autovacuum config: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update autovacuum config: {str(e)}")


@router.get("/{cluster_id}/maintenance/wal/status")
def get_wal_status(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get WAL status"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        return maintenance_manager.get_wal_status()
    except Exception as e:
        logger.error(f"Failed to get WAL status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get WAL status: {str(e)}")


@router.get("/{cluster_id}/maintenance/wal/files")
def get_wal_files(
    cluster_id: str,
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get WAL files list"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        return maintenance_manager.get_wal_files(limit=limit)
    except Exception as e:
        logger.error(f"Failed to get WAL files: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get WAL files: {str(e)}")


@router.get("/{cluster_id}/maintenance/wal/archive-status")
def get_wal_archive_status(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get WAL archive status"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        return maintenance_manager.get_wal_archive_status()
    except Exception as e:
        logger.error(f"Failed to get WAL archive status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get WAL archive status: {str(e)}")


@router.get("/{cluster_id}/maintenance/wal/retention-policy")
def get_wal_retention_policy(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get WAL retention policy"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        return maintenance_manager.get_wal_retention_policy()
    except Exception as e:
        logger.error(f"Failed to get WAL retention policy: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get WAL retention policy: {str(e)}")


@router.put("/{cluster_id}/maintenance/wal/retention-policy")
def update_wal_retention_policy(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Update WAL retention policy"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        maintenance_manager = MaintenanceManager(cluster, primary_node, db)
        result = maintenance_manager.update_wal_retention_policy(req)
        return result
    except Exception as e:
        logger.error(f"Failed to update WAL retention policy: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update WAL retention policy: {str(e)}")


@router.get("/{cluster_id}/maintenance/mysql/tables")
async def get_mysql_tables(
    cluster_id: str,
    database: str = Query("mysql", description="Database name"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get list of tables in a MySQL database."""
    import pymysql
    from urllib.parse import urlparse, unquote_plus
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a MySQL cluster
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_mysql:
        raise HTTPException(
            status_code=400,
            detail=f"This endpoint is only for MySQL clusters. Cluster engine: {cluster.engine}"
        )
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        # Get connection string
        from ..services.connection_manager import get_cluster_connection_string
        conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_monitoring_user=True)
        if not conn_string:
            # Try with root user as fallback
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_monitoring_user=False)
        
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")
        
        parsed = urlparse(conn_string)
        mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
        mysql_port = parsed.port or 3306
        mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
        mysql_password = unquote_plus(parsed.password) if parsed.password else ""
        mysql_database = parsed.path.lstrip("/") or database
        
        # Connect to MySQL
        conn = pymysql.connect(
            host=mysql_host,
            port=mysql_port,
            user=mysql_user,
            password=mysql_password,
            database=mysql_database,
            connect_timeout=10,
            read_timeout=30,
            write_timeout=30,
            cursorclass=pymysql.cursors.DictCursor
        )
        
        try:
            with conn.cursor() as cur:
                # Get list of tables
                cur.execute("""
                    SELECT 
                        TABLE_NAME as table_name,
                        TABLE_TYPE as table_type,
                        ENGINE as engine,
                        TABLE_ROWS as table_rows,
                        ROUND((DATA_LENGTH + INDEX_LENGTH) / 1024 / 1024, 2) as size_mb,
                        CREATE_TIME as create_time,
                        UPDATE_TIME as update_time
                    FROM INFORMATION_SCHEMA.TABLES
                    WHERE TABLE_SCHEMA = %s
                    AND TABLE_TYPE = 'BASE TABLE'
                    ORDER BY TABLE_NAME
                """, (database,))
                
                tables = cur.fetchall()
                
                return {
                    "database": database,
                    "tables": [
                        {
                            "name": t.get("table_name", ""),
                            "type": t.get("table_type", ""),
                            "engine": t.get("engine", ""),
                            "rows": t.get("table_rows", 0),
                            "size_mb": t.get("size_mb", 0),
                            "create_time": t.get("create_time").isoformat() if t.get("create_time") else None,
                            "update_time": t.get("update_time").isoformat() if t.get("update_time") else None,
                        }
                        for t in tables
                    ],
                    "total": len(tables)
                }
        
        finally:
            conn.close()
    
    except HTTPException:
        raise
    except pymysql.Error as e:
        error_code = getattr(e, 'args', [0])[0] if hasattr(e, 'args') and e.args else None
        error_msg = str(e)
        logger.error(f"MySQL error getting tables: {error_msg} (code: {error_code})", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"MySQL error: {error_msg}"
        )
    except Exception as e:
        logger.error(f"Error getting MySQL tables: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get tables: {str(e)}"
        )


@router.get("/{cluster_id}/tables")
async def get_tables(
    cluster_id: str,
    database: str = Query(..., description="Database name"),
    schema_name: Optional[str] = Query(None, description="Schema name (for PostgreSQL)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get list of tables in a database (supports both MySQL and PostgreSQL)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_postgres = engine_lower == "postgresql"
    
    if not is_mysql and not is_postgres:
        raise HTTPException(
            status_code=400,
            detail=f"This endpoint only supports MySQL and PostgreSQL clusters. Cluster engine: {cluster.engine}"
        )
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        from ..services.connection_manager import get_cluster_connection_string
        from urllib.parse import urlparse, unquote_plus
        
        if is_mysql:
            # MySQL: Get tables from INFORMATION_SCHEMA
            import pymysql
            
            # Try with management user first, then monitoring, then root
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=True)
            if not conn_string:
                conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_monitoring_user=True)
            if not conn_string:
                conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")
            
            parsed = urlparse(conn_string)
            mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
            mysql_port = parsed.port or 3306
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            mysql_database = parsed.path.lstrip("/") or database
            
            conn = pymysql.connect(
                host=mysql_host,
                port=mysql_port,
                user=mysql_user,
                password=mysql_password,
                database=mysql_database,
                connect_timeout=10,
                read_timeout=30,
                write_timeout=30,
                cursorclass=pymysql.cursors.DictCursor,
                ssl_disabled=True
            )
            
            try:
                with conn.cursor() as cur:
                    # Get list of tables
                    query = """
                        SELECT 
                            TABLE_NAME as table_name,
                            TABLE_SCHEMA as schema_name
                        FROM INFORMATION_SCHEMA.TABLES
                        WHERE TABLE_SCHEMA = %s
                        AND TABLE_TYPE = 'BASE TABLE'
                        ORDER BY TABLE_NAME
                    """
                    cur.execute(query, (database,))
                    tables = cur.fetchall()
                    
                    return {
                        "database": database,
                        "schema": database,  # For MySQL, schema is same as database
                        "tables": [t.get("table_name", "") for t in tables],
                        "total": len(tables)
                    }
            finally:
                conn.close()
        
        else:
            # PostgreSQL: Get tables from pg_class
            from psycopg import connect
            from psycopg.rows import dict_row
            
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection to PostgreSQL")
            
            parsed = urlparse(conn_string)
            conn = connect(
                host=parsed.hostname,
                port=parsed.port or 5432,
                user=parsed.username or "postgres",
                password=parsed.password or "",
                dbname=database,
                connect_timeout=5,
                row_factory=dict_row
            )
            
            try:
                with conn.cursor() as cur:
                    schema_filter = schema_name or "public"
                    query = """
                        SELECT 
                            c.relname as table_name,
                            n.nspname as schema_name
                        FROM pg_class c
                        JOIN pg_namespace n ON c.relnamespace = n.oid
                        WHERE c.relkind = 'r'
                        AND n.nspname = %s
                        AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                        ORDER BY c.relname
                    """
                    cur.execute(query, (schema_filter,))
                    tables = cur.fetchall()
                    
                    return {
                        "database": database,
                        "schema": schema_filter,
                        "tables": [t.get("table_name", "") for t in tables],
                        "total": len(tables)
                    }
            finally:
                conn.close()
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting tables: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get tables: {str(e)}"
        )


@router.post("/{cluster_id}/maintenance/mysql/table-optimize")
async def mysql_table_optimize(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Run MySQL table optimization (ANALYZE TABLE or OPTIMIZE TABLE)."""
    import pymysql
    from urllib.parse import urlparse, unquote_plus
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if this is a MySQL cluster
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_mysql:
        raise HTTPException(
            status_code=400,
            detail=f"This endpoint is only for MySQL clusters. Cluster engine: {cluster.engine}"
        )
    
    operation = req.get("operation")  # "analyze" or "optimize"
    database = req.get("database", "mysql")
    table_name = req.get("table_name")
    
    if operation not in ["analyze", "optimize"]:
        raise HTTPException(
            status_code=400,
            detail="operation must be 'analyze' or 'optimize'"
        )
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        # Get connection string
        # ANALYZE TABLE and OPTIMIZE TABLE require higher privileges (INSERT/UPDATE/ALTER)
        # Monitoring user only has SELECT, so we need to use management user or root user
        from ..services.connection_manager import get_cluster_connection_string
        conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=True)
        if not conn_string:
            # Try with root user as fallback
            conn_string = get_cluster_connection_string(cluster, primary_node, database, db, use_management_user=False)
        
        if not conn_string:
            raise HTTPException(
                status_code=500,
                detail="Cannot establish connection to MySQL. ANALYZE TABLE and OPTIMIZE TABLE require management or root user privileges."
            )
        
        parsed = urlparse(conn_string)
        mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
        mysql_port = parsed.port or 3306
        mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
        mysql_password = unquote_plus(parsed.password) if parsed.password else ""
        mysql_database = parsed.path.lstrip("/") or database
        
        # Connect to MySQL
        conn = pymysql.connect(
            host=mysql_host,
            port=mysql_port,
            user=mysql_user,
            password=mysql_password,
            database=mysql_database,
            connect_timeout=10,
            read_timeout=300,  # OPTIMIZE TABLE can take a while
            write_timeout=300,
            cursorclass=pymysql.cursors.DictCursor
        )
        
        try:
            with conn.cursor() as cur:
                # Build SQL command
                if operation == "analyze":
                    if table_name:
                        sql = f"ANALYZE TABLE `{table_name}`"
                    else:
                        raise HTTPException(
                            status_code=400,
                            detail="table_name is required for ANALYZE TABLE operation"
                        )
                else:  # optimize
                    if table_name:
                        sql = f"OPTIMIZE TABLE `{table_name}`"
                    else:
                        raise HTTPException(
                            status_code=400,
                            detail="table_name is required for OPTIMIZE TABLE operation"
                        )
                
                logger.info(f"Executing MySQL {operation.upper()} TABLE: {sql}")
                cur.execute(sql)
                
                # For ANALYZE/OPTIMIZE TABLE, MySQL returns result set with status
                results = cur.fetchall()
                
                # Parse results
                operation_results = []
                for row in results:
                    operation_results.append({
                        "table": row.get("Table", ""),
                        "op": row.get("Op", operation),
                        "msg_type": row.get("Msg_type", ""),
                        "msg_text": row.get("Msg_text", ""),
                    })
                
                conn.commit()
                
                # Check if any errors
                has_errors = any(r.get("msg_type") == "Error" for r in operation_results)
                has_warnings = any(r.get("msg_type") == "Warning" for r in operation_results)
                
                if has_errors:
                    error_messages = [r.get("msg_text") for r in operation_results if r.get("msg_type") == "Error"]
                    raise HTTPException(
                        status_code=500,
                        detail=f"Table optimization failed: {', '.join(error_messages)}"
                    )
                
                return {
                    "success": True,
                    "operation": operation,
                    "database": database,
                    "table_name": table_name,
                    "message": f"Table {operation} completed successfully",
                    "results": operation_results,
                    "has_warnings": has_warnings,
                    "sql": sql,
                    "timestamp": datetime.now(timezone.utc).isoformat()
                }
        
        finally:
            conn.close()
    
    except HTTPException:
        raise
    except pymysql.Error as e:
        error_code = getattr(e, 'args', [0])[0] if hasattr(e, 'args') and e.args else None
        error_msg = str(e)
        logger.error(f"MySQL error during table optimization: {error_msg} (code: {error_code})", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"MySQL error: {error_msg}"
        )
    except Exception as e:
        logger.error(f"Error performing MySQL table optimization: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to perform table optimization: {str(e)}"
        )


# ============================================================================
# User Management Endpoints
# ============================================================================

@router.get("/{cluster_id}/users")
def list_users(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """List all database users"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        return user_manager.list_users()
    except Exception as e:
        logger.error(f"Failed to list users: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list users: {str(e)}")


@router.post("/{cluster_id}/users")
def create_user(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Create a new database user"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        result = user_manager.create_user(
            username=req.get("username"),
            password=req.get("password") or None,
            is_superuser=req.get("is_superuser", False),
            can_login=req.get("can_login", True),
            can_create_db=req.get("can_create_db", False),
            can_create_role=req.get("can_create_role", False),
            can_replicate=req.get("can_replicate", False),
            connection_limit=req.get("connection_limit"),
            password_expires_at=req.get("password_expires_at") or None,
            bypass_rls=req.get("bypass_rls", False),
        )
        if not result.get("success", False):
            raise HTTPException(status_code=400, detail=result.get("error") or "Failed to create user")
        return result
    except Exception as e:
        logger.error(f"Failed to create user: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create user: {str(e)}")


@router.get("/{cluster_id}/users/{username}")
def get_user(
    cluster_id: str,
    username: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get user details"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        users = user_manager.list_users()
        user = next((u for u in users if u.get("username") == username), None)
        if not user:
            raise HTTPException(status_code=404, detail=f"User {username} not found")
        return user
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get user: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get user: {str(e)}")


@router.put("/{cluster_id}/users/{username}")
def update_user(
    cluster_id: str,
    username: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Update user properties"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        
        # Parse password_expires_at if provided
        password_expires_at = None
        if req.get("password_expires_at"):
            try:
                from datetime import datetime
                password_expires_at = datetime.fromisoformat(req["password_expires_at"].replace('Z', '+00:00'))
            except Exception as e:
                logger.warning(f"Failed to parse password_expires_at: {e}")
                password_expires_at = None
        
        # Call alter_user method
        result = user_manager.alter_user(
            username=username,
            password=req.get("password"),
            is_superuser=req.get("is_superuser"),
            can_create_db=req.get("can_create_db"),
            can_create_role=req.get("can_create_role"),
            can_login=req.get("can_login"),
            can_replicate=req.get("can_replicate"),
            connection_limit=req.get("connection_limit"),
            password_expires_at=password_expires_at,
            bypass_rls=req.get("bypass_rls"),
            rename_to=req.get("rename_to")
        )
        
        if not result.get("success", False):
            error_msg = result.get("error", "Failed to update user")
            raise HTTPException(status_code=400, detail=error_msg)
        
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update user: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update user: {str(e)}")


@router.delete("/{cluster_id}/users/{username}")
def delete_user(
    cluster_id: str,
    username: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Delete a user"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        result = user_manager.drop_user(username, if_exists=False)
        
        if result.get("success"):
            return {
                "success": True,
                "message": result.get("message", f"User {username} deleted successfully"),
                "username": username
            }
        else:
            raise HTTPException(
                status_code=400, 
                detail=result.get("error", "Failed to delete user")
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to delete user: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to delete user: {str(e)}")


def _primary_node(db: Session, cluster_id: str) -> Optional[Node]:
    node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    if not node:
        node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    return node


@router.get("/{cluster_id}/mysql/plugins")
def list_mysql_plugins(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    node = _primary_node(db, cluster_id)
    if not node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    try:
        manager = UserSecurityManager(cluster, node, db)
        return {"plugins": manager.list_plugins()}
    except Exception as e:
        logger.error("Failed to list MySQL plugins: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list plugins: {e}")


@router.post("/{cluster_id}/mysql/plugins")
def install_mysql_plugin(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    node = _primary_node(db, cluster_id)
    if not node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    result = UserSecurityManager(cluster, node, db).install_plugin(
        req.get("name") or "",
        req.get("library"),
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Failed to install plugin")
    return result


@router.delete("/{cluster_id}/mysql/plugins/{plugin_name}")
def uninstall_mysql_plugin(
    cluster_id: str,
    plugin_name: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    node = _primary_node(db, cluster_id)
    if not node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    result = UserSecurityManager(cluster, node, db).uninstall_plugin(plugin_name)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Failed to uninstall plugin")
    return result


# end user management helpers marker


@router.get("/{cluster_id}/users/{username}/privileges")
def get_user_privileges(
    cluster_id: str,
    username: str,
    database: Optional[str] = Query(None, description="Database name"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get user privileges"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        return user_manager.get_user_privileges(username, database)
    except Exception as e:
        logger.error(f"Failed to get user privileges: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get user privileges: {str(e)}")


@router.post("/{cluster_id}/users/{username}/privileges/grant")
def grant_privilege(
    cluster_id: str,
    username: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Grant privilege to user"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        result = user_manager.grant_privilege(
            username=username,
            privilege_type=req.get("privilege_type"),
            object_type=req.get("object_type"),
            object_name=req.get("object_name"),
            database=req.get("database", "postgres"),
            schema=req.get("schema", "public"),
            column_name=req.get("column_name"),
            with_grant_option=req.get("with_grant_option", False)
        )
        return result
    except Exception as e:
        logger.error(f"Failed to grant privilege: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to grant privilege: {str(e)}")


@router.post("/{cluster_id}/users/{username}/privileges/revoke")
def revoke_privilege(
    cluster_id: str,
    username: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Revoke privilege from user"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        result = user_manager.revoke_privilege(
            username=username,
            privilege_type=req.get("privilege_type"),
            object_type=req.get("object_type"),
            object_name=req.get("object_name"),
            database=req.get("database", "postgres"),
            schema=req.get("schema", "public"),
            column_name=req.get("column_name")
        )
        return result
    except Exception as e:
        logger.error(f"Failed to revoke privilege: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to revoke privilege: {str(e)}")


@router.post("/{cluster_id}/users/{username}/roles/grant")
def grant_role(
    cluster_id: str,
    username: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Grant role membership to user"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        result = user_manager.grant_role_membership(
            username=username,
            role_name=req.get("role_name"),
            with_admin_option=req.get("with_admin_option", False)
        )
        return result
    except Exception as e:
        logger.error(f"Failed to grant role: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to grant role: {str(e)}")


@router.post("/{cluster_id}/users/{username}/roles/revoke")
def revoke_role(
    cluster_id: str,
    username: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Revoke role membership from user"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        user_manager = UserSecurityManager(cluster, primary_node, db)
        result = user_manager.revoke_role_membership(
            username=username,
            role_name=req.get("role_name")
        )
        return result
    except Exception as e:
        logger.error(f"Failed to revoke role: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to revoke role: {str(e)}")


# ============================================================================
# Extension Management Endpoints
# ============================================================================

@router.get("/{cluster_id}/extensions/available")
def list_available_extensions(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """List available extensions"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        extension_manager = ExtensionManager(cluster, primary_node, db)
        return extension_manager.list_available_extensions()
    except Exception as e:
        logger.error(f"Failed to list available extensions: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list available extensions: {str(e)}")


@router.get("/{cluster_id}/databases/{database}/extensions")
def list_installed_extensions(
    cluster_id: str,
    database: str,
    db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """List installed extensions in a database"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        extension_manager = ExtensionManager(cluster, primary_node, db)
        return extension_manager.list_installed_extensions(database)
    except Exception as e:
        logger.error(f"Failed to list installed extensions: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to list installed extensions: {str(e)}")


@router.get("/{cluster_id}/extensions/{extension}/versions")
def get_extension_versions(
    cluster_id: str,
    extension: str,
    db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """Get available versions for an extension"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        extension_manager = ExtensionManager(cluster, primary_node, db)
        return extension_manager.get_extension_versions(extension)
    except Exception as e:
        logger.error(f"Failed to get extension versions: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get extension versions: {str(e)}")


@router.post("/{cluster_id}/databases/{database}/extensions")
def install_extension(
    cluster_id: str,
    database: str,
    req: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Install an extension in a database"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        extension_manager = ExtensionManager(cluster, primary_node, db)
        result = extension_manager.install_extension(
            extension_name=req.get("extension_name") or req.get("name"),
            database=database,
            version=req.get("version"),
            schema=req.get("schema")
        )
        return result
    except Exception as e:
        logger.error(f"Failed to install extension: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to install extension: {str(e)}")


@router.delete("/{cluster_id}/databases/{database}/extensions/{extension}")
def uninstall_extension(
    cluster_id: str,
    database: str,
    extension: str,
    cascade: bool = Query(False, description="Cascade drop"),
    if_exists: bool = Query(True, description="Don't error if extension doesn't exist"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Uninstall an extension from a database"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No nodes found for this cluster")
    
    try:
        extension_manager = ExtensionManager(cluster, primary_node, db)
        result = extension_manager.uninstall_extension(
            extension_name=extension,
            database=database,
            cascade=cascade,
            if_exists=if_exists
        )
        return result
    except Exception as e:
        logger.error(f"Failed to uninstall extension: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to uninstall extension: {str(e)}")


@router.post("/{cluster_id}/mysql/flush-hosts")
def flush_mysql_hosts(
    cluster_id: str,
    node_id: Optional[str] = Query(None, description="Optional specific node ID to flush. If not provided, flushes all nodes."),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Flush MySQL hosts to unblock IP addresses that were blocked due to connection errors.
    This executes 'FLUSH HOSTS' on MySQL nodes via SSH.
    
    Args:
        cluster_id: Cluster ID
        node_id: Optional specific node ID to flush. If not provided, flushes all nodes.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    if engine_lower not in ("mysql", "mariadb", "percona"):
        raise HTTPException(status_code=400, detail="This endpoint is only available for MySQL clusters")
    
    # Find nodes to flush
    if node_id:
        nodes = [db.query(Node).filter(Node.id == node_id, Node.cluster_id == cluster_id).first()]
        if not nodes[0]:
            raise HTTPException(status_code=404, detail=f"Node {node_id} not found")
    else:
        # Flush all nodes
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    
    if not nodes:
        raise HTTPException(status_code=400, detail="No nodes found")
    
    # Get SSH config
    try:
        ssh_config = _resolve_cluster_ssh_config(cluster, db)
        if not ssh_config or not isinstance(ssh_config, dict):
            raise HTTPException(
                status_code=400,
                detail="SSH configuration is empty or invalid. Please ensure the cluster was provisioned with SSH configuration."
            )
    except HTTPException:
        raise  # Re-raise HTTPException as-is
    except Exception as e:
        logger.error(f"Failed to get SSH config for cluster {cluster_id}: {e}")
        raise HTTPException(status_code=500, detail=f"SSH configuration not found: {e}")
    
    # Flush hosts on all nodes
    results = []
    errors = []
    
    for node in nodes:
        node_ip = node.ip or node.hostname
        logger.info(f"Flushing MySQL hosts on node {node_ip} (role: {node.role})")
        
        # Get MySQL credentials for this node
        from ..services.connection_manager import get_cluster_connection_string
        conn_string = get_cluster_connection_string(cluster, node, "mysql", db)
        if not conn_string:
            errors.append(f"Node {node_ip}: Cannot establish connection to get credentials")
            continue
        
        from urllib.parse import urlparse
        parsed = urlparse(conn_string)
        
        from urllib.parse import unquote_plus
        mysql_port = parsed.port or 3306
        mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
        mysql_password = unquote_plus(parsed.password) if parsed.password else ""
        
        # Execute FLUSH HOSTS via SSH
        try:
            if not PARAMIKO_AVAILABLE:
                errors.append(f"Node {node_ip}: paramiko is not installed")
                continue
            
            ssh_client = paramiko.SSHClient()
            ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            
            # Connect via SSH
            ssh_kwargs = {
                "hostname": node_ip,
                "username": ssh_config.get("user", "root"),
                "timeout": 10
            }
            
            if ssh_config.get("key_path"):
                ssh_kwargs["key_filename"] = ssh_config["key_path"]
            elif ssh_config.get("password"):
                ssh_kwargs["password"] = ssh_config["password"]
            
            ssh_client.connect(**ssh_kwargs)
            
            # Execute FLUSH HOSTS command
            mysql_cmd = f"mysql -u {mysql_user} -p'{mysql_password}' -P {mysql_port} -e 'FLUSH HOSTS;'"
            stdin, stdout, stderr = ssh_client.exec_command(mysql_cmd)
            exit_status = stdout.channel.recv_exit_status()
            output = stdout.read().decode('utf-8').strip()
            error_output = stderr.read().decode('utf-8').strip()
            
            ssh_client.close()
            
            if exit_status == 0:
                results.append({
                    "node_id": str(node.id),
                    "node_ip": node_ip,
                    "role": node.role,
                    "status": "success",
                    "message": "Successfully flushed MySQL hosts"
                })
                logger.info(f"✅ Successfully flushed hosts on node {node_ip}")
            else:
                errors.append(f"Node {node_ip}: Failed to flush hosts: {error_output or output}")
                
        except paramiko.AuthenticationException:
            errors.append(f"Node {node_ip}: SSH authentication failed")
        except paramiko.SSHException as e:
            errors.append(f"Node {node_ip}: SSH error: {str(e)}")
        except Exception as e:
            logger.error(f"Error flushing MySQL hosts for node {node_ip}: {e}", exc_info=True)
            errors.append(f"Node {node_ip}: {str(e)}")
    
    return {
        "message": f"Flushed MySQL hosts on {len(results)} node(s)",
        "results": results,
        "errors": errors if errors else None
    }


class GrantBackendHostBody(BaseModel):
    """Optional body for grant-backend-host."""
    backend_ip: Optional[str] = Field(None, description="IP address of the backend/server that needs to connect to MySQL. If omitted, uses BACKEND_SERVER_IP env.")


@router.post("/{cluster_id}/mysql/grant-backend-host")
async def grant_mysql_backend_host(
    cluster_id: str,
    body: Optional[GrantBackendHostBody] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Grant MySQL monitoring and management users for a backend server IP so it can connect to the cluster.
    Use this when you see: Host 'X.X.X.X' is not allowed to connect to this MariaDB server.
    Creates/updates monitoring@'backend_ip' and management@'backend_ip' on all MySQL nodes.
    """
    import os
    from urllib.parse import unquote_plus
    from ..services.vault_client import get_vault_client

    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    if engine_lower not in ("mysql", "mariadb", "percona"):
        raise HTTPException(status_code=400, detail="This endpoint is only available for MySQL clusters")

    from app.config import BACKEND_SERVER_IP
    backend_ip = (body.backend_ip if body else None) or (BACKEND_SERVER_IP or "").strip()
    if not backend_ip:
        raise HTTPException(
            status_code=400,
            detail="backend_ip is required. Pass {\"backend_ip\": \"<your_backend_ip>\"} in the request body or set BACKEND_SERVER_IP environment variable."
        )

    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    mysql_root_password = labels.get("mysql_root_password") or labels.get("mysql_password") or labels.get("db_password")
    if not mysql_root_password:
        try:
            vault = get_vault_client()
            if vault:
                secrets = vault.get_secret(f"clusters/{cluster_id}/mysql/passwords") or {}
                mysql_root_password = secrets.get("mysql_root_password") or secrets.get("mysql_password")
        except Exception:
            pass
    if not mysql_root_password:
        # Fallback: latest successful provision job may have node_config.db_password (job type is provision_cluster, not "provision")
        try:
            prov_job = (
                db.query(Job)
                .filter(
                    Job.cluster_id == cluster_id,
                    Job.type.in_(["provision_cluster", "provision_redis_cluster", "provision_mongodb_replicaset", "import_cluster"]),
                    Job.status.in_(["success", "succeeded", "completed"]),
                )
                .order_by(desc(Job.updated_at))
                .first()
            )
            if prov_job and isinstance(prov_job.payload, dict):
                nc = prov_job.payload.get("node_config") or {}
                mysql_root_password = nc.get("db_password") or prov_job.payload.get("db_password")
        except Exception:
            pass
    if not mysql_root_password:
        raise HTTPException(
            status_code=400,
            detail="MySQL root password not found in cluster labels, Vault, or last provision job. Set it in cluster labels (e.g. via PATCH cluster with labels.mysql_root_password) or in Vault at clusters/<id>/mysql/passwords, then retry."
        )

    mysql_monitoring_password = labels.get("mysql_monitoring_password")
    if not mysql_monitoring_password:
        try:
            vault = get_vault_client()
            if vault:
                secrets = vault.get_secret(f"clusters/{cluster_id}/mysql/passwords") or {}
                mysql_monitoring_password = secrets.get("mysql_monitoring_password")
        except Exception:
            pass
    mysql_management_password = labels.get("mysql_management_password")
    if not mysql_management_password:
        try:
            vault = get_vault_client()
            if vault:
                secrets = vault.get_secret(f"clusters/{cluster_id}/mysql/passwords") or {}
                mysql_management_password = secrets.get("mysql_management_password")
        except Exception:
            pass
    if not mysql_monitoring_password and not mysql_management_password:
        try:
            prov_job = (
                db.query(Job)
                .filter(
                    Job.cluster_id == cluster_id,
                    Job.type.in_(["provision_cluster", "provision_redis_cluster", "provision_mongodb_replicaset", "import_cluster"]),
                    Job.status.in_(["success", "succeeded", "completed"]),
                )
                .order_by(desc(Job.updated_at))
                .first()
            )
            if prov_job and isinstance(prov_job.payload, dict):
                nc = prov_job.payload.get("node_config") or {}
                mysql_monitoring_password = mysql_monitoring_password or nc.get("mysql_monitoring_password")
                mysql_management_password = mysql_management_password or nc.get("mysql_management_password")
        except Exception:
            pass
    if not mysql_monitoring_password and not mysql_management_password:
        raise HTTPException(
            status_code=400,
            detail="Neither mysql_monitoring_password nor mysql_management_password found in labels, Vault, or provision job. Use POST .../mysql/reset-management-password to set management password, or add credentials to Vault (clusters/<id>/mysql/passwords), then retry."
        )

    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    if not nodes:
        raise HTTPException(status_code=400, detail="No nodes found for cluster")

    try:
        ssh_config = _resolve_cluster_ssh_config(cluster, db)
    except Exception as e:
        logger.error(f"SSH config for cluster {cluster_id}: {e}")
        raise HTTPException(status_code=500, detail="SSH configuration not found for cluster")
    if not ssh_config:
        raise HTTPException(status_code=500, detail="SSH configuration not found for cluster")

    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=500, detail="paramiko is not installed")

    import base64

    def escape_sql(s: str) -> str:
        return (s or "").replace("\\", "\\\\").replace("'", "''")

    results = []
    for node in nodes:
        node_ip = node.ip or node.hostname
        if not node_ip:
            continue
        mysql_port = 3306
        if isinstance(node.labels, dict):
            mysql_port = int(node.labels.get("port") or node.labels.get("server_port") or 3306)
        try:
            ssh_client = paramiko.SSHClient()
            ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            ssh_kwargs = {"hostname": node_ip, "username": ssh_config.get("user", "root"), "timeout": 15}
            if ssh_config.get("key_path"):
                ssh_kwargs["key_filename"] = ssh_config["key_path"]
            elif ssh_config.get("password"):
                ssh_kwargs["password"] = ssh_config["password"]
            else:
                results.append({"node_ip": node_ip, "role": node.role, "status": "error", "message": "SSH key or password not set"})
                continue
            ssh_client.connect(**ssh_kwargs)

            mon_esc = escape_sql(mysql_monitoring_password) if mysql_monitoring_password else None
            mgmt_esc = escape_sql(mysql_management_password) if mysql_management_password else None
            host_sql_esc = backend_ip.replace("'", "''")
            lines = []
            if mon_esc:
                lines.append(f"CREATE USER IF NOT EXISTS 'monitoring'@'{host_sql_esc}' IDENTIFIED WITH mysql_native_password BY '{mon_esc}';")
                lines.append(f"GRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO 'monitoring'@'{host_sql_esc}';")
                lines.append(f"GRANT SELECT ON performance_schema.* TO 'monitoring'@'{host_sql_esc}';")
            if mgmt_esc:
                lines.append(f"CREATE USER IF NOT EXISTS 'management'@'{host_sql_esc}' IDENTIFIED WITH mysql_native_password BY '{mgmt_esc}';")
                lines.append(f"GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, LOCK TABLES, EXECUTE, CREATE ROUTINE, ALTER ROUTINE, EVENT, TRIGGER ON *.* TO 'management'@'{host_sql_esc}';")
                lines.append(f"GRANT CREATE USER, RELOAD, PROCESS, REPLICATION CLIENT, REPLICATION SLAVE ON *.* TO 'management'@'{host_sql_esc}';")
                lines.append(f"GRANT SELECT ON mysql.* TO 'management'@'{host_sql_esc}';")
                lines.append(f"GRANT SELECT, DELETE ON performance_schema.* TO 'management'@'{host_sql_esc}';")
                lines.append(f"GRANT BACKUP_ADMIN, RELOAD, LOCK TABLES ON *.* TO 'management'@'{host_sql_esc}';")
            if lines:
                lines.append("FLUSH PRIVILEGES;")
            sql_block = "\n".join(lines)
            if not sql_block:
                ssh_client.close()
                results.append({"node_ip": node_ip, "role": node.role, "status": "skip", "message": "No monitoring/management passwords"})
                continue
            # Pipe SQL via base64 so shell never interprets $, !, %, etc. in passwords
            sql_b64 = base64.b64encode(sql_block.encode("utf-8")).decode("ascii")
            # Prefer password auth when we have root password; pass via MYSQL_PWD (base64) so shell never sees plain password
            if mysql_root_password:
                root_b64 = base64.b64encode((mysql_root_password or "").encode("utf-8")).decode("ascii")
                port_arg = "" if mysql_port == 3306 else f" -P {mysql_port}"
                cmd = f"export MYSQL_PWD=$(echo '{root_b64}' | base64 -d); echo '{sql_b64}' | base64 -d | mariadb --no-defaults -u root{port_arg}; unset MYSQL_PWD"
            else:
                mysql_cmd = "sudo mysql" if mysql_port == 3306 else f"sudo mysql -P {mysql_port}"
                cmd = f"echo '{sql_b64}' | base64 -d | {mysql_cmd}"
            stdin, stdout, stderr = ssh_client.exec_command(cmd)
            exit_status = stdout.channel.recv_exit_status()
            out = (stdout.read() + stderr.read()).decode("utf-8").strip()
            ssh_client.close()
            if exit_status == 0:
                results.append({"node_ip": node_ip, "role": node.role, "status": "success", "message": f"Granted monitoring/management for {backend_ip}"})
            else:
                results.append({"node_ip": node_ip, "role": node.role, "status": "error", "message": out or f"exit {exit_status}"})
        except Exception as e:
            results.append({"node_ip": node_ip, "role": node.role, "status": "error", "message": str(e)})

    return {
        "cluster_id": cluster_id,
        "backend_ip": backend_ip,
        "message": f"Granted MySQL users for backend IP {backend_ip} on {len([r for r in results if r.get('status') == 'success'])} node(s)",
        "results": results,
    }


@router.get("/{cluster_id}/vault/passwords")
async def get_cluster_vault_passwords(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get list of all password keys stored in Vault for this cluster.
    Returns keys only (not values) for security.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    result = {
        "cluster_id": cluster_id,
        "cluster_name": cluster.name,
        "engine": cluster.engine,
        "vault_available": False,
        "mysql_passwords": {},
        "postgresql_passwords": {},
        "labels": {},
        "provision_job_passwords": {}
    }
    
    # Check Vault for MySQL passwords
    if cluster.engine.lower() in ("mysql", "mariadb", "percona"):
        try:
            from ..services.vault_client import get_vault_client
            vault = get_vault_client()
            if vault:
                result["vault_available"] = True
                vault_path = f"clusters/{cluster_id}/mysql/passwords"
                vault_secrets = vault.get_secret(vault_path)
                if vault_secrets:
                    # Return keys only, not values
                    result["mysql_passwords"] = {
                        key: "***" if "password" in key.lower() else "***" 
                        for key in vault_secrets.keys()
                    }
                    result["mysql_password_keys"] = list(vault_secrets.keys())
        except Exception as e:
            logger.error(f"Error getting MySQL passwords from Vault: {e}")
            result["vault_error"] = str(e)
    
    # Check Vault for PostgreSQL passwords
    elif cluster.engine.lower().startswith("postgres"):
        try:
            from ..services.vault_client import get_vault_client
            vault = get_vault_client()
            if vault:
                result["vault_available"] = True
                vault_path = f"clusters/{cluster_id}/postgresql/passwords"
                vault_secrets = vault.get_secret(vault_path)
                if vault_secrets:
                    result["postgresql_passwords"] = {
                        key: "***" if "password" in key.lower() else "***"
                        for key in vault_secrets.keys()
                    }
                    result["postgresql_password_keys"] = list(vault_secrets.keys())
        except Exception as e:
            logger.error(f"Error getting PostgreSQL passwords from Vault: {e}")
            result["vault_error"] = str(e)
    
    # Check cluster labels
    if isinstance(cluster.labels, dict):
        password_keys_in_labels = [
            key for key in cluster.labels.keys() 
            if "password" in key.lower()
        ]
        result["labels"] = {
            "password_keys": password_keys_in_labels,
            "all_keys": list(cluster.labels.keys())
        }
    
    # Check provision job for password keys
    try:
        from ..models import Job
        provision_job = (
            db.query(Job)
            .filter(
                Job.cluster_id == cluster_id,
                Job.type == "provision_cluster"
            )
            .order_by(Job.started_at.desc().nullslast())
            .first()
        )
        
        if provision_job and isinstance(provision_job.payload, dict):
            ansible_vars = provision_job.payload.get("ansible_vars", {})
            if isinstance(ansible_vars, dict):
                password_keys_in_ansible = [
                    key for key in ansible_vars.keys()
                    if "password" in key.lower()
                ]
                result["provision_job_passwords"] = {
                    "ansible_vars_password_keys": password_keys_in_ansible,
                    "ansible_vars_all_keys": list(ansible_vars.keys())[:50]  # First 50 keys
                }
            
            node_config = provision_job.payload.get("node_config", {})
            if isinstance(node_config, dict):
                password_keys_in_node_config = [
                    key for key in node_config.keys()
                    if "password" in key.lower()
                ]
                result["provision_job_passwords"]["node_config_password_keys"] = password_keys_in_node_config
    except Exception as e:
        logger.error(f"Error getting passwords from provision job: {e}")
        result["provision_job_error"] = str(e)
    
    return result


@router.post("/{cluster_id}/mysql/reset-management-password")
async def reset_mysql_management_password(
    cluster_id: str,
    new_password: Optional[str] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Reset MySQL management user password and store it in Vault/labels.
    If new_password is not provided, a random password will be generated.
    """
    import secrets
    import string
    import pymysql
    import os
    from urllib.parse import urlparse, unquote_plus
    from ..services.connection_manager import get_cluster_connection_string
    from ..services.vault_client import get_vault_client
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine.lower() not in ("mysql", "mariadb", "percona"):
        raise HTTPException(status_code=400, detail="This endpoint is only available for MySQL clusters")
    
    # Get primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "leader", "master"])
    ).first()
    
    if not primary_node:
        raise HTTPException(status_code=400, detail="No primary node found")
    
    # Generate password if not provided
    if not new_password:
        alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
        new_password = ''.join(secrets.choice(alphabet) for _ in range(32))
    
    # Get SSH config and root password for local MySQL access
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config:
        raise HTTPException(status_code=500, detail="SSH configuration not found for cluster")
    
    # Get root password from labels or connection string
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    mysql_root_password = labels.get("mysql_root_password") or labels.get("mysql_password") or labels.get("db_password")
    
    if not mysql_root_password:
        # Try to get from connection string
        conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
        if conn_string:
            parsed = urlparse(conn_string)
            mysql_root_password = unquote_plus(parsed.password) if parsed.password else ""
    
    if not mysql_root_password:
        raise HTTPException(status_code=500, detail="MySQL root password not found in cluster labels or connection string")
    
    # Get MySQL port
    mysql_port = 3306
    if isinstance(primary_node.labels, dict):
        mysql_port = primary_node.labels.get("port") or primary_node.labels.get("server_port") or 3306
    
    node_ip = primary_node.ip if primary_node and primary_node.ip else None
    if not node_ip:
        raise HTTPException(status_code=500, detail="Primary node IP not found")
    
    # Use SSH to execute MySQL commands locally on the server
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=500, detail="paramiko is not installed. Cannot execute SSH commands.")
    
    ssh_client = None
    try:
        ssh_client = paramiko.SSHClient()
        ssh_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        # Connect via SSH
        ssh_kwargs = {
            "hostname": node_ip,
            "username": ssh_config.get("user", "root"),
            "timeout": 10
        }
        
        if ssh_config.get("key_path"):
            ssh_kwargs["key_filename"] = ssh_config["key_path"]
        elif ssh_config.get("password"):
            ssh_kwargs["password"] = ssh_config["password"]
        else:
            raise HTTPException(status_code=500, detail="SSH key or password not found in SSH config")
        
        ssh_client.connect(**ssh_kwargs)
        
        # Prefer local hostname over getfqdn() — reverse DNS can hang for seconds on macOS/lab networks
        import socket
        backend_hostname = socket.gethostname()
        from app.config import BACKEND_SERVER_IP
        backend_ip = BACKEND_SERVER_IP or ""
        
        # Use MYSQL_PWD environment variable for safer password passing
        # Reset password for management user using SSH
        # Try with hostname first, then IP, then wildcard
        host_patterns = [backend_hostname, backend_ip, "%"]
        success_count = 0
        
        for host_pattern in host_patterns:
            try:
                # Escape single quotes in password and host for SQL
                escaped_password_sql = new_password.replace("'", "''")
                escaped_host_sql = host_pattern.replace("'", "''")
                
                # Try ALTER USER first using MYSQL_PWD, and also grant DELETE on performance_schema
                alter_cmd = f"export MYSQL_PWD='{mysql_root_password.replace(chr(39), chr(39)+chr(34)+chr(39)+chr(34)+chr(39))}'; mysql -u root -P {mysql_port} -e \"ALTER USER 'management'@'{escaped_host_sql}' IDENTIFIED BY '{escaped_password_sql}'; GRANT SELECT, DELETE ON performance_schema.* TO 'management'@'{escaped_host_sql}'; FLUSH PRIVILEGES;\" 2>&1"
                stdin, stdout, stderr = ssh_client.exec_command(alter_cmd)
                exit_status = stdout.channel.recv_exit_status()
                output = stdout.read().decode('utf-8').strip()
                error_output = stderr.read().decode('utf-8').strip()
                
                if exit_status == 0:
                    logger.info(f"Reset password for management@{host_pattern}")
                    # Also grant DELETE on performance_schema to ensure user can clear query statistics
                    grant_cmd = f"export MYSQL_PWD='{mysql_root_password.replace(chr(39), chr(39)+chr(34)+chr(39)+chr(34)+chr(39))}'; mysql -u root -P {mysql_port} -e \"GRANT SELECT, DELETE ON performance_schema.* TO 'management'@'{escaped_host_sql}'; FLUSH PRIVILEGES;\" 2>&1"
                    stdin_grant, stdout_grant, stderr_grant = ssh_client.exec_command(grant_cmd)
                    grant_exit = stdout_grant.channel.recv_exit_status()
                    if grant_exit == 0:
                        logger.info(f"Granted DELETE privilege on performance_schema to management@{host_pattern}")
                    else:
                        grant_error = stderr_grant.read().decode('utf-8').strip()
                        logger.warning(f"Could not grant DELETE privilege: {grant_error}")
                    success_count += 1
                else:
                    # If user doesn't exist, create it
                    if "doesn't exist" in error_output.lower() or "Unknown user" in error_output or "1396" in error_output:
                        logger.warning(f"User management@{host_pattern} doesn't exist, creating it")
                        # Use heredoc with MYSQL_PWD for safer password handling
                        escaped_root_pwd = mysql_root_password.replace("'", "'\"'\"'")
                        escaped_new_pwd = new_password.replace("'", "'\"'\"'")
                        escaped_host = host_pattern.replace("'", "'\"'\"'")
                        create_cmd = f"""export MYSQL_PWD='{escaped_root_pwd}'; mysql -u root -P {mysql_port} << 'MYSQL_EOF'
CREATE USER IF NOT EXISTS 'management'@'{escaped_host}' IDENTIFIED BY '{escaped_new_pwd}';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, LOCK TABLES, EXECUTE, CREATE ROUTINE, ALTER ROUTINE, EVENT, TRIGGER ON *.* TO 'management'@'{escaped_host}';
GRANT CREATE USER, RELOAD, PROCESS, REPLICATION CLIENT, REPLICATION SLAVE ON *.* TO 'management'@'{escaped_host}';
GRANT SELECT ON mysql.* TO 'management'@'{escaped_host}';
GRANT SELECT, DELETE ON performance_schema.* TO 'management'@'{escaped_host}';
GRANT BACKUP_ADMIN, RELOAD, LOCK TABLES ON *.* TO 'management'@'{escaped_host}';
FLUSH PRIVILEGES;
MYSQL_EOF"""
                        stdin, stdout, stderr = ssh_client.exec_command(create_cmd)
                        exit_status = stdout.channel.recv_exit_status()
                        if exit_status == 0:
                            logger.info(f"Created user management@{host_pattern}")
                            # Grant DELETE on performance_schema is already included in create_cmd
                            success_count += 1
                        else:
                            error_msg = stderr.read().decode('utf-8').strip() or stdout.read().decode('utf-8').strip()
                            logger.warning(f"Error creating user management@{host_pattern}: {error_msg}")
                    else:
                        logger.warning(f"Error resetting password for management@{host_pattern}: {error_output}")
            except Exception as loop_err:
                logger.warning(f"Error processing host pattern {host_pattern}: {loop_err}")
        
        # Flush privileges
        escaped_root_pwd = mysql_root_password.replace("'", "'\"'\"'")
        flush_cmd = f"export MYSQL_PWD='{escaped_root_pwd}'; mysql -u root -P {mysql_port} -e 'FLUSH PRIVILEGES;' 2>&1"
        stdin, stdout, stderr = ssh_client.exec_command(flush_cmd)
        
        if success_count == 0:
            raise HTTPException(status_code=500, detail="Failed to reset or create management user on any host pattern")
        
        # Store password to Vault
        vault = get_vault_client()
        vault_stored = False
        if vault:
            try:
                vault_path = f"clusters/{cluster_id}/mysql/passwords"
                existing_secrets = vault.get_secret(vault_path) or {}
                existing_secrets["mysql_management_password"] = new_password
                if vault.put_secret(vault_path, existing_secrets):
                    vault_stored = True
                    logger.info(f"Stored mysql_management_password to Vault")
            except Exception as vault_err:
                logger.warning(f"Could not store password to Vault: {vault_err}")
        
        # Store password to cluster labels
        label_stored = False
        try:
            from sqlalchemy import text
            import json
            
            # Get current labels from database using direct SQL
            result = db.execute(
                text("SELECT labels FROM clusters WHERE id = :id"),
                {"id": cluster_id}
            ).fetchone()
            
            current_labels = {}
            if result and result[0]:
                if isinstance(result[0], str):
                    try:
                        current_labels = json.loads(result[0])
                    except (json.JSONDecodeError, TypeError):
                        current_labels = {}
                elif isinstance(result[0], dict):
                    current_labels = result[0]
            
            # Add management password
            current_labels["mysql_management_password"] = new_password
            
            # Update using direct SQL to ensure it's saved
            labels_json = json.dumps(current_labels)
            db.execute(
                text("UPDATE clusters SET labels = :labels, updated_at = NOW() WHERE id = :id"),
                {"labels": labels_json, "id": cluster_id}
            )
            db.commit()
            
            # Verify it was saved
            verify_result = db.execute(
                text("SELECT labels FROM clusters WHERE id = :id"),
                {"id": cluster_id}
            ).fetchone()
            
            if verify_result and verify_result[0]:
                if isinstance(verify_result[0], str):
                    try:
                        saved_labels = json.loads(verify_result[0])
                    except (json.JSONDecodeError, TypeError):
                        saved_labels = {}
                elif isinstance(verify_result[0], dict):
                    saved_labels = verify_result[0]
                else:
                    saved_labels = {}
                
                if saved_labels.get("mysql_management_password"):
                    label_stored = True
                    logger.info(f"✅ Verified mysql_management_password stored in cluster labels")
                else:
                    logger.warning(f"⚠️ Password not found in saved labels. Keys: {list(saved_labels.keys())}")
            else:
                logger.warning(f"⚠️ Could not verify saved labels")
                
        except Exception as label_err:
            logger.error(f"Could not store password to cluster labels: {label_err}", exc_info=True)
        
        return {
            "success": True,
            "message": "Management user password reset successfully",
            "password_reset": True,
            "vault_stored": vault_stored,
            "label_stored": label_stored,
            "note": "Password has been reset in MySQL and stored in Vault/labels"
        }
        
    except paramiko.AuthenticationException as e:
        logger.error(f"SSH authentication failed: {e}")
        raise HTTPException(status_code=500, detail=f"SSH authentication failed: {str(e)}")
    except paramiko.SSHException as e:
        logger.error(f"SSH error: {e}")
        raise HTTPException(status_code=500, detail=f"SSH error: {str(e)}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error resetting management password: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to reset management password: {str(e)}")
    finally:
        if ssh_client:
            try:
                ssh_client.close()
            except Exception:
                pass


@router.post("/{cluster_id}/mysql/fix-passwords")
async def fix_mysql_passwords(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Fix missing MySQL passwords in cluster labels by retrieving them from provision job.
    This is useful for clusters that were provisioned before passwords were properly stored in labels.
    """
    from sqlalchemy import desc
    from ..models import Job
    from sqlalchemy.orm.attributes import flag_modified
    import json
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine.lower() not in ("mysql", "mariadb", "percona"):
        raise HTTPException(status_code=400, detail="This endpoint is only available for MySQL clusters")
    
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    
    # Check which passwords are missing
    missing_passwords = []
    if not labels.get("mysql_monitoring_password"):
        missing_passwords.append("mysql_monitoring_password")
    if not labels.get("mysql_management_password"):
        missing_passwords.append("mysql_management_password")
    if not labels.get("mysql_advisor_password"):
        missing_passwords.append("mysql_advisor_password")
    
    if not missing_passwords:
        return {
            "message": "All MySQL passwords are already stored in cluster labels",
            "cluster_id": cluster_id,
            "passwords_found": {
                "mysql_monitoring_password": bool(labels.get("mysql_monitoring_password")),
                "mysql_management_password": bool(labels.get("mysql_management_password")),
                "mysql_advisor_password": bool(labels.get("mysql_advisor_password")),
            }
        }
    
    # Find latest provision job
    provision_job = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster_id,
            Job.type == "provision_cluster"
        )
        .order_by(desc(Job.started_at))
        .first()
    )
    
    if not provision_job or not isinstance(provision_job.payload, dict):
        raise HTTPException(
            status_code=404,
            detail="No provision job found. Cannot retrieve passwords. Please re-provision the cluster or set passwords manually."
        )
    
    payload = provision_job.payload
    ansible_vars = payload.get("ansible_vars", {})
    node_config = payload.get("node_config", {})
    
    # Log what we found for debugging
    logger.info(f"🔍 Searching for passwords in provision job {provision_job.id}")
    logger.info(f"   Missing passwords: {missing_passwords}")
    logger.info(f"   ansible_vars keys: {list(ansible_vars.keys()) if isinstance(ansible_vars, dict) else 'N/A'}")
    logger.info(f"   node_config keys: {list(node_config.keys()) if isinstance(node_config, dict) else 'N/A'}")
    
    # Try to get passwords from ansible_vars first, then node_config, then payload directly
    passwords_found = {}
    passwords_to_store = {}
    
    for password_key in missing_passwords:
        password_value = None
        
        # Try ansible_vars first
        if isinstance(ansible_vars, dict):
            password_value = ansible_vars.get(password_key)
            if password_value:
                logger.info(f"✅ Found {password_key} in ansible_vars")
        
        # Fallback to node_config
        if not password_value and isinstance(node_config, dict):
            password_value = node_config.get(password_key)
            if password_value:
                logger.info(f"✅ Found {password_key} in node_config")
        
        # Fallback to payload directly
        if not password_value and isinstance(payload, dict):
            password_value = payload.get(password_key)
            if password_value:
                logger.info(f"✅ Found {password_key} in payload")
        
        if password_value:
            passwords_found[password_key] = True
            passwords_to_store[password_key] = password_value
            logger.info(f"   Password {password_key} length: {len(str(password_value))}")
        else:
            passwords_found[password_key] = False
            logger.warning(f"⚠️  {password_key} not found in ansible_vars, node_config, or payload")
    
    if not passwords_to_store:
        logger.error(f"❌ No passwords found in provision job {provision_job.id}")
        logger.error(f"   Missing: {missing_passwords}")
        logger.error(f"   Found: {passwords_found}")
        return {
            "message": "No passwords found in provision job",
            "cluster_id": cluster_id,
            "missing_passwords": missing_passwords,
            "passwords_found": passwords_found,
            "error": "Passwords not found in ansible_vars, node_config, or payload. Please re-provision the cluster or set passwords manually.",
            "debug_info": {
                "provision_job_id": provision_job.id,
                "ansible_vars_keys": list(ansible_vars.keys()) if isinstance(ansible_vars, dict) else [],
                "node_config_keys": list(node_config.keys()) if isinstance(node_config, dict) else [],
                "payload_keys": list(payload.keys()) if isinstance(payload, dict) else [],
            }
        }
    
    # Update cluster labels using direct SQL to ensure it's saved (like reset-management-password)
    from sqlalchemy import text
    import json
    
    try:
        # Get current labels from database using direct SQL
        result = db.execute(
            text("SELECT labels FROM clusters WHERE id = :id"),
            {"id": cluster_id}
        ).fetchone()
        
        current_labels = {}
        if result and result[0]:
            if isinstance(result[0], str):
                try:
                    current_labels = json.loads(result[0])
                except (json.JSONDecodeError, TypeError):
                    current_labels = {}
            elif isinstance(result[0], dict):
                current_labels = result[0]
        
        # Add passwords to labels
        for password_key, password_value in passwords_to_store.items():
            current_labels[password_key] = password_value
        
        # Update using direct SQL to ensure it's saved
        labels_json = json.dumps(current_labels)
        db.execute(
            text("UPDATE clusters SET labels = :labels, updated_at = NOW() WHERE id = :id"),
            {"labels": labels_json, "id": cluster_id}
        )
        db.commit()
        
        # Verify it was saved
        verify_result = db.execute(
            text("SELECT labels FROM clusters WHERE id = :id"),
            {"id": cluster_id}
        ).fetchone()
        
        if verify_result and verify_result[0]:
            verify_labels = {}
            if isinstance(verify_result[0], str):
                try:
                    verify_labels = json.loads(verify_result[0])
                except (json.JSONDecodeError, TypeError):
                    verify_labels = {}
            elif isinstance(verify_result[0], dict):
                verify_labels = verify_result[0]
            
            # Check if all passwords were saved
            all_saved = True
            for password_key in passwords_to_store.keys():
                if password_key not in verify_labels or not verify_labels[password_key]:
                    all_saved = False
                    logger.warning(f"⚠️  Password {password_key} was not saved correctly")
            
            if all_saved:
                logger.info(f"✅ Verified: All passwords saved to cluster labels")
            else:
                logger.error(f"❌ Some passwords were not saved correctly")
        
        # Refresh cluster object
        db.refresh(cluster)
    except Exception as save_error:
        logger.error(f"Failed to save passwords to cluster labels: {save_error}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to save passwords to cluster labels: {str(save_error)}"
        )
    
    # Also try to store to Vault
    vault_updated = False
    try:
        from ..services.vault_client import get_vault_client
        vault = get_vault_client()
        if vault:
            vault_path = f"clusters/{cluster_id}/mysql/passwords"
            vault_data = {}
            
            # Get existing Vault data
            existing_vault_data = vault.get_secret(vault_path) or {}
            vault_data.update(existing_vault_data)
            
            # Add new passwords
            for password_key, password_value in passwords_to_store.items():
                vault_data[password_key] = password_value
            
            if vault.put_secret(vault_path, vault_data):
                vault_updated = True
    except Exception as vault_error:
        logger.warning(f"Could not update Vault: {vault_error}")
    
    return {
        "message": f"Successfully stored {len(passwords_to_store)} password(s) to cluster labels",
        "cluster_id": cluster_id,
        "passwords_stored": list(passwords_to_store.keys()),
        "passwords_found": passwords_found,
        "vault_updated": vault_updated,
    }
