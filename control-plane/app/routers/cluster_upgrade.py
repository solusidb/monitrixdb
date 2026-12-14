"""
Cluster Upgrade Router

Handles minor version upgrades for PostgreSQL clusters with minimal downtime.
Uses rolling upgrade strategy for HA clusters.
"""

from typing import Any, Dict, List, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session
from pydantic import BaseModel
from datetime import datetime
import logging
import re

from ..database import SessionLocal
from ..models import Cluster, Node, Job

logger = logging.getLogger(__name__)

try:
    import paramiko
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False

router = APIRouter(prefix="/clusters/{cluster_id}/upgrade", tags=["cluster-upgrade"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# PostgreSQL version compatibility matrix
# Maps major version to available minor versions (latest known stable)
POSTGRESQL_VERSIONS = {
    "17": ["17.0", "17.1", "17.2", "17.3", "17.4", "17.5", "17.6", "17.7"],
    "16": ["16.0", "16.1", "16.2", "16.3", "16.4", "16.5", "16.6"],
    "15": ["15.0", "15.1", "15.2", "15.3", "15.4", "15.5", "15.6", "15.7", "15.8", "15.9", "15.10"],
    "14": ["14.0", "14.1", "14.2", "14.3", "14.4", "14.5", "14.6", "14.7", "14.8", "14.9", "14.10", "14.11", "14.12", "14.13", "14.14", "14.15"],
    "13": ["13.0", "13.1", "13.2", "13.3", "13.4", "13.5", "13.6", "13.7", "13.8", "13.9", "13.10", "13.11", "13.12", "13.13", "13.14", "13.15", "13.16", "13.17", "13.18", "13.19"],
    "12": ["12.0", "12.1", "12.2", "12.3", "12.4", "12.5", "12.6", "12.7", "12.8", "12.9", "12.10", "12.11", "12.12", "12.13", "12.14", "12.15", "12.16", "12.17", "12.18", "12.19", "12.20", "12.21", "12.22", "12.23"],
}

# MariaDB / Galera version list (ordered for upgrade path). Minor upgrades within same major.
MARIADB_VERSIONS = [
    "10.3", "10.4", "10.5", "10.6", "10.7", "10.8", "10.9", "10.10", "10.11",
    "11.0", "11.1", "11.2", "11.3", "11.4",
]

# ClickHouse version list (ordered for upgrade path). Same as SUPPORTED_ENGINE_VERSIONS["clickhouse"].
CLICKHOUSE_VERSIONS = ["23.3", "23.8", "24.3", "24.8"]


class UpgradeTargetVersion(BaseModel):
    version: str
    is_latest: bool
    release_date: Optional[str] = None
    notes: Optional[str] = None


class AvailableUpgradesResponse(BaseModel):
    cluster_id: str
    current_version: str
    major_version: str
    available_versions: List[UpgradeTargetVersion]
    upgrade_type: str  # "minor" or "not_available"
    has_upgrades: bool
    cluster_type: str  # "standalone" or "ha"
    estimated_downtime: str
    notes: List[str]
    engine: Optional[str] = None  # e.g. "mariadb", "postgresql" for correct UI label


class UpgradeRequest(BaseModel):
    target_version: str
    maintenance_window: Optional[str] = None  # "immediate" or ISO datetime
    backup_before_upgrade: bool = True
    notify_on_completion: bool = True


class UpgradeStatusResponse(BaseModel):
    cluster_id: str
    upgrade_id: str
    status: str  # "pending", "in_progress", "switchover", "completed", "failed", "rolled_back"
    current_version: str
    target_version: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    current_step: str
    steps_completed: int
    total_steps: int
    nodes_upgraded: List[Dict[str, Any]]
    error_message: Optional[str] = None


def parse_version(version_str: str) -> tuple:
    """Parse version string to tuple for comparison."""
    try:
        # Handle versions like "15.6", "15", "15.6.1"
        parts = version_str.replace("-", ".").split(".")
        parsed = [int(p) for p in parts[:3] if p.isdigit()]
        # Ensure at least major.minor format (pad with 0s)
        while len(parsed) < 2:
            parsed.append(0)
        return tuple(parsed)
    except (ValueError, AttributeError):
        return (0, 0)


def get_major_version(version_str: str) -> str:
    """Extract major version from version string."""
    parts = parse_version(version_str)
    return str(parts[0]) if parts else "0"


def get_available_minor_versions(current_version: str) -> List[str]:
    """Get available minor versions for upgrade from current version (PostgreSQL)."""
    major = get_major_version(current_version)
    current_parsed = parse_version(current_version)
    
    if major not in POSTGRESQL_VERSIONS:
        return []
    
    available = []
    for version in POSTGRESQL_VERSIONS[major]:
        version_parsed = parse_version(version)
        # Only include versions higher than current
        if version_parsed > current_parsed:
            available.append(version)
    
    return available


def get_available_minor_versions_mariadb(current_version: str) -> List[str]:
    """Get available minor versions for upgrade from current version (MariaDB/MySQL/Percona)."""
    current_parsed = parse_version(current_version)
    available = []
    for version in MARIADB_VERSIONS:
        version_parsed = parse_version(version)
        if version_parsed > current_parsed:
            available.append(version)
    return available


def get_available_minor_versions_clickhouse(current_version: str) -> List[str]:
    """Get available minor versions for upgrade from current version (ClickHouse)."""
    current_parsed = parse_version(current_version)
    available = []
    for version in CLICKHOUSE_VERSIONS:
        version_parsed = parse_version(version)
        if version_parsed > current_parsed:
            available.append(version)
    return available


def _normalize_mariadb_version_for_comparison(version_str: str) -> str:
    """
    Normalize server version to major.minor for upgrade list comparison.
    E.g. "11.4.10-MariaDB-ubu2204" -> "11.4", "11.4.10" -> "11.4".
    """
    if not version_str:
        return version_str
    # Take the first part before any hyphen (strip suffix like -MariaDB-ubu2204)
    base = version_str.strip().split("-")[0].strip()
    parts = base.split(".")
    if len(parts) >= 2:
        return f"{parts[0]}.{parts[1]}"
    return base


def _get_ssh_config_for_cluster(cluster: Cluster, db: Session) -> dict:
    """Get SSH config from cluster.labels or from latest provision job payload."""
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    cfg = labels.get("ssh_config") if isinstance(labels.get("ssh_config"), dict) else {}
    if cfg:
        return cfg
    cfg = {
        "user": labels.get("ssh_user") or "root",
        "key_path": labels.get("ssh_key_path") or labels.get("key_path"),
        "password": labels.get("ssh_password"),
        "port": labels.get("ssh_port", 22),
    }
    if cfg.get("key_path") or cfg.get("password"):
        return cfg
    # Resolve from latest provision job
    job = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster.id,
            Job.type.in_(["provision_cluster", "provision_redis_cluster"]),
        )
        .order_by(Job.started_at.desc().nullslast())
        .first()
    )
    if job and isinstance(getattr(job, "payload", None), dict):
        payload = job.payload
        nested = payload.get("ssh_config")
        if isinstance(nested, dict) and (nested.get("key_path") or nested.get("password")):
            return nested
        cfg["user"] = payload.get("sshUser") or payload.get("ssh_user") or "root"
        cfg["key_path"] = payload.get("sshKeyPath") or payload.get("ssh_key_path")
        cfg["password"] = payload.get("sshPassword") or payload.get("ssh_password")
        if payload.get("sshPort") is not None or payload.get("ssh_port") is not None:
            try:
                cfg["port"] = int(payload.get("sshPort") or payload.get("ssh_port") or 22)
            except (TypeError, ValueError):
                pass
    return cfg


def _detect_mariadb_version_from_node(cluster: Cluster, node: Node, db: Session) -> Optional[Tuple[str, str]]:
    """
    SSH to node and run SELECT VERSION(). Returns (display_version, version_for_comparison)
    e.g. ("11.4.10", "11.4") or None on failure.
    """
    if not PARAMIKO_AVAILABLE:
        return None
    node_ip = node.ip or node.hostname
    if not node_ip:
        return None
    ssh_config = _get_ssh_config_for_cluster(cluster, db)
    user = ssh_config.get("user", "root")
    key_path = ssh_config.get("key_path")
    password = ssh_config.get("password")
    port = int(ssh_config.get("port", 22)) if ssh_config.get("port") else 22
    if not key_path and not password:
        return None
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    mysql_pass = (labels.get("mysql_root_password") or labels.get("mysql_password") or "").strip()
    cmd = "mysql -e \"SELECT VERSION();\" 2>/dev/null"
    if mysql_pass:
        import shlex
        cmd = f"mysql -u root -p{shlex.quote(mysql_pass)} -e \"SELECT VERSION();\" 2>/dev/null"
    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kw = {"hostname": node_ip, "port": port, "username": user, "timeout": 10}
        if key_path:
            connect_kw["key_filename"] = key_path
        elif password:
            connect_kw["password"] = password
        else:
            return None
        client.connect(**connect_kw)
        stdin, stdout, stderr = client.exec_command(cmd, timeout=10)
        exit_status = stdout.channel.recv_exit_status()
        out = (stdout.read().decode("utf-8") or "").strip()
        client.close()
        if exit_status != 0 or not out:
            return None
        # Output is typically "VERSION()\n11.4.10-MariaDB-ubu2204" or just the version line
        line = out.split("\n")[-1].strip() if out else ""
        if not line or line.startswith("VERSION()"):
            line = out.replace("VERSION()", "").strip().split("\n")[-1].strip()
        # Extract version: first token or first line after newline
        match = re.search(r"(\d+\.\d+(?:\.\d+)?)", line)
        if not match:
            return None
        raw_version = match.group(1)
        normalized = _normalize_mariadb_version_for_comparison(raw_version)
        return (raw_version, normalized)
    except Exception as e:
        logger.debug("MariaDB version detection from node %s failed: %s", node_ip, e)
        return None


@router.get("", response_model=AvailableUpgradesResponse)
async def get_available_upgrades(
    cluster_id: str,
    db: Session = Depends(get_db)
):
    """
    Get available upgrade versions for a cluster.
    
    Returns list of minor versions that can be upgraded to,
    along with estimated downtime and upgrade notes.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").strip().lower()
    is_postgres = engine_lower in ("postgresql", "postgres")
    is_mariadb_family = engine_lower in ("mariadb", "mysql", "percona")
    is_clickhouse = engine_lower == "clickhouse"

    if not is_postgres and not is_mariadb_family and not is_clickhouse:
        raise HTTPException(
            status_code=400,
            detail=f"Upgrade not supported for engine: {cluster.engine}"
        )

    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    is_ha = len(nodes) > 1
    cluster_type = "ha" if is_ha else "standalone"

    if is_postgres:
        current_version = cluster.version or "15.0"
        major_version = get_major_version(current_version)
        available_versions = get_available_minor_versions(current_version)
        estimated_downtime = "~30 seconds (during switchover)" if is_ha else "2-5 minutes (service restart required)"
        notes = []
        if is_ha:
            notes.append("Rolling upgrade will be performed to minimize downtime")
            notes.append("Replicas will be upgraded first, then a switchover will occur")
            notes.append("The primary will be upgraded last")
        else:
            notes.append("Standalone cluster requires a brief service restart")
            notes.append("Consider scheduling during low-traffic period")
        notes.append("Minor version upgrades are binary compatible - no data migration needed")
        notes.append("A backup will be created before upgrade (recommended)")
    elif is_mariadb_family:
        # Prefer detected version from node (e.g. 11.4.10) over stored cluster.version (e.g. 11.0)
        current_version = cluster.version or "10.6"
        version_for_comparison = current_version
        first_node = next((n for n in nodes if n.role in ("primary", "leader", "master")), nodes[0]) if nodes else None
        if first_node:
            detected = _detect_mariadb_version_from_node(cluster, first_node, db)
            if detected:
                display_version, version_for_comparison = detected
                current_version = display_version  # e.g. 11.4.10 for UI
                # version_for_comparison is e.g. 11.4 for upgrade list
        major_version = get_major_version(version_for_comparison)
        available_versions = get_available_minor_versions_mariadb(version_for_comparison)
        estimated_downtime = "~2-5 min per node (rolling upgrade)" if is_ha else "2-5 minutes (service restart required)"
        notes = []
        if is_ha:
            notes.append("Galera: rolling upgrade one node at a time to minimize impact")
            notes.append("Each node will be stopped, upgraded, then rejoin the cluster")
        else:
            notes.append("Standalone: brief service restart required")
        notes.append("mysql_upgrade will be run after package upgrade")
        notes.append("A backup will be created before upgrade (recommended)")
    elif is_clickhouse:
        current_version = cluster.version or "23.3"
        major_version = get_major_version(current_version)
        available_versions = get_available_minor_versions_clickhouse(current_version)
        estimated_downtime = "~2-5 min per node (rolling restart)" if len(nodes) > 1 else "2-5 minutes (service restart required)"
        notes = []
        if len(nodes) > 1:
            notes.append("Rolling upgrade: restart ClickHouse on one node at a time to minimize impact")
            notes.append("Replicas will re-sync from other nodes after restart")
        else:
            notes.append("Standalone: brief service restart required")
        notes.append("ClickHouse minor upgrades are generally backward compatible")
        notes.append("A backup will be created before upgrade (recommended)")
    else:
        current_version = cluster.version or "0"
        major_version = "0"
        available_versions = []
        estimated_downtime = "N/A"
        notes = []

    version_targets = []
    for idx, version in enumerate(available_versions):
        is_latest = (idx == len(available_versions) - 1)
        version_targets.append(UpgradeTargetVersion(
            version=version,
            is_latest=is_latest,
            notes="Recommended" if is_latest else None
        ))

    return AvailableUpgradesResponse(
        cluster_id=cluster_id,
        current_version=current_version,
        major_version=major_version,
        available_versions=version_targets,
        upgrade_type="minor" if version_targets else "not_available",
        has_upgrades=len(version_targets) > 0,
        cluster_type=cluster_type,
        estimated_downtime=estimated_downtime,
        notes=notes,
        engine=cluster.engine,
    )


@router.post("", response_model=Dict[str, Any])
async def initiate_upgrade(
    cluster_id: str,
    request: UpgradeRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    Initiate a minor version upgrade for the cluster.
    
    This will:
    1. Validate the target version
    2. Create a backup (if requested)
    3. Perform rolling upgrade for HA clusters
    4. Update packages and restart services
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").strip().lower()
    is_postgres = engine_lower in ("postgresql", "postgres")
    is_mariadb_family = engine_lower in ("mariadb", "mysql", "percona")
    is_clickhouse = engine_lower == "clickhouse"
    if not is_postgres and not is_mariadb_family and not is_clickhouse:
        raise HTTPException(
            status_code=400,
            detail=f"Upgrade not supported for engine: {cluster.engine}"
        )

    current_version = cluster.version or ("15.0" if is_postgres else "10.6" if is_mariadb_family else "23.3")
    if is_postgres:
        available_versions = get_available_minor_versions(current_version)
    elif is_mariadb_family:
        available_versions = get_available_minor_versions_mariadb(current_version)
    else:
        available_versions = get_available_minor_versions_clickhouse(current_version)

    if request.target_version not in available_versions:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target version. Available versions: {available_versions}"
        )
    
    # Check for existing upgrade in progress
    existing_job = db.query(Job).filter(
        Job.cluster_id == cluster_id,
        Job.type == "upgrade_cluster",
        Job.status.in_(["queued", "pending", "running"])
    ).first()

    if existing_job:
        raise HTTPException(
            status_code=409,
            detail="An upgrade is already in progress for this cluster"
        )

    # Create upgrade job (Job model uses type + payload)
    job = Job(
        cluster_id=cluster_id,
        type="upgrade_cluster",
        status="queued",
        payload={
            "current_version": current_version,
            "target_version": request.target_version,
            "backup_before_upgrade": request.backup_before_upgrade,
            "maintenance_window": request.maintenance_window or "immediate",
            "notify_on_completion": request.notify_on_completion,
            "engine": cluster.engine,
        }
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    
    # Start upgrade task via Celery
    from ..tasks.upgrade import perform_cluster_upgrade
    perform_cluster_upgrade.delay(
        cluster_id=cluster_id,
        job_id=str(job.id),
        target_version=request.target_version,
        backup_before_upgrade=request.backup_before_upgrade
    )
    
    return {
        "success": True,
        "message": f"Upgrade to {request.target_version} initiated",
        "job_id": str(job.id),
        "cluster_id": cluster_id,
        "current_version": current_version,
        "target_version": request.target_version,
        "estimated_duration": "5-15 minutes depending on cluster size"
    }


@router.get("/status", response_model=UpgradeStatusResponse)
async def get_upgrade_status(
    cluster_id: str,
    db: Session = Depends(get_db)
):
    """Get the status of the current or most recent upgrade."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Find most recent upgrade job
    job = db.query(Job).filter(
        Job.cluster_id == cluster_id,
        Job.type == "upgrade_cluster"
    ).order_by(Job.created_at.desc()).first()

    if not job:
        raise HTTPException(status_code=404, detail="No upgrade history found")

    payload = job.payload or {}
    progress = payload.get("progress") or payload
    params = {k: payload.get(k) for k in ("current_version", "target_version") if payload.get(k) is not None}

    # Determine current step
    status_map = {
        "queued": "Waiting to start",
        "pending": "Waiting to start",
        "running": progress.get("current_step", "Upgrading nodes"),
        "completed": "Upgrade completed successfully",
        "failed": "Upgrade failed",
        "cancelled": "Upgrade cancelled",
        "rolled_back": "Upgrade rolled back"
    }

    return UpgradeStatusResponse(
        cluster_id=cluster_id,
        upgrade_id=str(job.id),
        status=job.status,
        current_version=params.get("current_version", cluster.version),
        target_version=params.get("target_version", "unknown"),
        started_at=job.started_at.isoformat() if job.started_at else None,
        completed_at=job.completed_at.isoformat() if job.completed_at else None,
        current_step=status_map.get(job.status, "Unknown"),
        steps_completed=progress.get("steps_completed", 0),
        total_steps=progress.get("total_steps", 5),
        nodes_upgraded=progress.get("nodes_upgraded", []),
        error_message=job.error_message or progress.get("error") if job.status == "failed" else None
    )


@router.post("/cancel")
async def cancel_upgrade(
    cluster_id: str,
    db: Session = Depends(get_db)
):
    """Cancel a pending or in-progress upgrade (if safe to do so)."""
    job = db.query(Job).filter(
        Job.cluster_id == cluster_id,
        Job.type == "upgrade_cluster",
        Job.status.in_(["queued", "pending", "running"])
    ).first()

    if not job:
        raise HTTPException(status_code=404, detail="No active upgrade to cancel")

    if job.status == "running":
        progress = (job.payload or {}).get("progress") or (job.payload or {})
        if progress.get("current_step") == "upgrading_packages":
            raise HTTPException(
                status_code=400,
                detail="Cannot cancel while packages are being upgraded. Wait for current node to complete."
            )
    
    job.status = "cancelled"
    job.completed_at = datetime.utcnow()
    db.commit()

    return {"success": True, "message": "Upgrade cancelled"}


@router.post("/rollback")
async def rollback_upgrade(
    cluster_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """
    Rollback to previous version after a failed upgrade.
    
    Note: This is only possible if upgrade partially completed.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Find failed upgrade job
    job = db.query(Job).filter(
        Job.cluster_id == cluster_id,
        Job.type == "upgrade_cluster",
        Job.status == "failed"
    ).order_by(Job.created_at.desc()).first()

    if not job:
        raise HTTPException(status_code=404, detail="No failed upgrade to rollback")

    payload = job.payload or {}
    original_version = payload.get("current_version")

    if not original_version:
        raise HTTPException(status_code=400, detail="Cannot determine original version")

    # Create rollback job (Job model uses type + payload)
    rollback_job = Job(
        cluster_id=cluster_id,
        type="upgrade_rollback",
        status="queued",
        payload={
            "target_version": original_version,
            "failed_upgrade_id": str(job.id)
        }
    )
    db.add(rollback_job)
    db.commit()
    
    # Start rollback task via Celery
    from ..tasks.upgrade import perform_upgrade_rollback
    perform_upgrade_rollback.delay(
        cluster_id=cluster_id,
        job_id=str(rollback_job.id),
        target_version=original_version
    )
    
    return {
        "success": True,
        "message": f"Rollback to {original_version} initiated",
        "job_id": str(rollback_job.id)
    }
