"""
API Router for Point-in-Time Recovery (PITR) Management.
"""
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import (
    PITRConfiguration, PITRRestorePoint, Cluster, Node, Job,
    BackupRun, RestoreRun
)


def get_db():
    if SessionLocal is None:
        from ..database import get_session_local
        session_local = get_session_local()
        if session_local is None:
            raise Exception("Database not configured")
        db = session_local()
    else:
        db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

router = APIRouter(prefix="/pitr", tags=["pitr"])


# ============================================================================
# Pydantic Models
# ============================================================================
class PITRConfigUpdate(BaseModel):
    enabled: bool = True
    archive_mode: str = "on"  # on, off, always
    archive_timeout: int = 60
    wal_keep_size: str = "1GB"
    max_wal_senders: int = 10
    storage_type: str = "local"  # local, s3, gcs, azure
    storage_path: str = "/var/lib/postgresql/wal_archive"  # Default WAL archive path
    retention_days: int = 7


class PITRRestoreRequest(BaseModel):
    target_time: Optional[datetime] = None  # Restore to specific time
    target_lsn: Optional[str] = None  # Restore to specific LSN
    target_name: Optional[str] = None  # Restore to named restore point
    restore_type: str = "time"  # time, lsn, name, latest
    target_cluster_id: Optional[str] = None  # Restore to different cluster
    create_new_cluster: bool = False  # Create new cluster for restore
    new_cluster_name: Optional[str] = None


class CreateRestorePointRequest(BaseModel):
    name: str


# ============================================================================
# PITR Configuration Endpoints
# ============================================================================
@router.get("/clusters/{cluster_id}/config")
def get_pitr_config(cluster_id: str, db: Session = Depends(get_db)):
    """Get PITR configuration for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    from ..services.engine_support import is_mysql_family, is_postgres_family

    if engine_lower == "clickhouse":
        return {
            "cluster_id": cluster_id,
            "supported": False,
            "message": (
                "Point-in-Time Recovery (PITR) is not supported for ClickHouse. "
                "Use backup and restore for recovery."
            ),
            "enabled": False,
            "archive_mode": "off",
            "archive_timeout": 60,
            "wal_keep_size": "1GB",
            "max_wal_senders": 10,
            "storage_type": "local",
            "storage_path": None,
            "retention_days": 7,
            "earliest_recoverable_time": None,
            "latest_recoverable_time": None,
        }
    if not is_postgres_family(cluster) and not is_mysql_family(cluster) and engine_lower not in ("",):
        return {
            "cluster_id": cluster_id,
            "supported": False,
            "message": f"PITR is not supported for engine '{cluster.engine}'.",
            "enabled": False,
            "archive_mode": "off",
            "archive_timeout": 60,
            "wal_keep_size": "1GB",
            "max_wal_senders": 10,
            "storage_type": "local",
            "storage_path": None,
            "retention_days": 7,
            "earliest_recoverable_time": None,
            "latest_recoverable_time": None,
        }

    config = db.query(PITRConfiguration).filter(
        PITRConfiguration.cluster_id == cluster_id
    ).first()
    
    mysql = is_mysql_family(cluster)
    pitr_mode = "binlog" if mysql else "wal"
    default_path = "/var/lib/mysql/binlog_archive" if mysql else "/var/lib/postgresql/wal_archive"
    mode_note = (
        "MySQL/MariaDB/Percona: enable binlog archive, take regular full backups (XtraBackup), "
        "then restore base backup and apply binlogs to a target time. "
        "Galera: restore on one donor then bootstrap/SST."
        if mysql
        else "PostgreSQL: WAL archiving via archive_command / restore_command."
    )

    if not config:
        return {
            "cluster_id": cluster_id,
            "enabled": False,
            "supported": True,
            "pitr_mode": pitr_mode,
            "message": mode_note,
            "archive_mode": "off",
            "archive_timeout": 60,
            "wal_keep_size": "1GB",
            "max_wal_senders": 10,
            "storage_type": "local",
            "storage_path": default_path,
            "retention_days": 7,
            "earliest_recoverable_time": None,
            "latest_recoverable_time": None,
        }
    
    return {
        "id": str(config.id),
        "cluster_id": cluster_id,
        "enabled": config.enabled,
        "supported": True,
        "pitr_mode": pitr_mode,
        "message": mode_note,
        "archive_mode": config.archive_mode,
        "archive_timeout": config.archive_timeout,
        "wal_keep_size": config.wal_keep_size,
        "max_wal_senders": config.max_wal_senders,
        "storage_type": config.storage_type,
        "storage_path": config.storage_path or default_path,
        "retention_days": config.retention_days,
        "earliest_recoverable_time": config.earliest_recoverable_time.isoformat() if config.earliest_recoverable_time else None,
        "latest_recoverable_time": config.latest_recoverable_time.isoformat() if config.latest_recoverable_time else None,
        "created_at": config.created_at.isoformat() if config.created_at else None,
        "updated_at": config.updated_at.isoformat() if config.updated_at else None,
    }


@router.put("/clusters/{cluster_id}/config")
def update_pitr_config(
    cluster_id: str,
    update: PITRConfigUpdate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """Update PITR configuration for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    from ..services.engine_support import is_mysql_family, is_postgres_family

    if engine_lower == "clickhouse":
        raise HTTPException(
            400,
            "PITR is not supported for ClickHouse. Use backup and restore for recovery."
        )
    if not is_postgres_family(cluster) and not is_mysql_family(cluster):
        raise HTTPException(400, f"PITR is not supported for engine '{cluster.engine}'.")

    config = db.query(PITRConfiguration).filter(
        PITRConfiguration.cluster_id == cluster_id
    ).first()
    
    if not config:
        config = PITRConfiguration(
            id=str(uuid4()),
            cluster_id=cluster_id,
        )
        db.add(config)
    
    config.enabled = update.enabled
    config.archive_mode = update.archive_mode
    config.archive_timeout = update.archive_timeout
    config.wal_keep_size = update.wal_keep_size
    config.max_wal_senders = update.max_wal_senders
    config.storage_type = update.storage_type
    config.storage_path = update.storage_path
    config.retention_days = update.retention_days
    
    db.commit()
    
    # Create job to apply PITR configuration via Ansible
    if update.enabled:
        # Ensure storage_path has a default value
        if is_mysql_family(cluster):
            storage_path = update.storage_path or "/var/lib/mysql/binlog_archive"
        else:
            storage_path = update.storage_path or "/var/lib/postgresql/wal_archive"
        
        job = Job(
            id=str(uuid4()),
            type="configure_pitr",
            cluster_id=cluster_id,
            payload={
                "archive_mode": update.archive_mode or "on",
                "archive_timeout": update.archive_timeout or 60,
                "wal_keep_size": update.wal_keep_size or "1GB",
                "max_wal_senders": update.max_wal_senders or 10,
                "storage_type": update.storage_type or "local",
                "storage_path": storage_path,
                "retention_days": update.retention_days or 7,
                "engine": cluster.engine,
            },
            status="queued",
        )
        db.add(job)
        db.commit()
        
        # Dispatch Celery task
        from ..celery_app import celery_app
        celery_app.send_task("tasks.pitr.configure_pitr", args=[str(job.id)])
        
        return {
            "message": "PITR configuration updated. Applying changes...",
            "job_id": str(job.id),
        }
    
    return {"message": "PITR configuration updated successfully"}


# ============================================================================
# Restore Points Endpoints
# ============================================================================
@router.get("/clusters/{cluster_id}/restore-points")
def list_restore_points(
    cluster_id: str,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """List available restore points for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    # Get restore points from database
    points = db.query(PITRRestorePoint).filter(
        PITRRestorePoint.cluster_id == cluster_id
    ).order_by(PITRRestorePoint.restore_timestamp.desc()).limit(limit).all()
    
    # Also get backup runs as restore points
    backups = db.query(BackupRun).filter(
        BackupRun.cluster_id == cluster_id,
        BackupRun.status == "succeeded"
    ).order_by(BackupRun.started_at.desc()).limit(20).all()
    
    result = []
    
    # Add backup-based restore points
    for backup in backups:
        result.append({
            "id": str(backup.id),
            "type": "backup",
            "name": f"Backup {backup.started_at.strftime('%Y-%m-%d %H:%M:%S')}",
            "backup_run_id": str(backup.id),
            "restore_timestamp": backup.started_at.isoformat() if backup.started_at else None,
            "size_bytes": backup.size_bytes,
            "is_consistent": True,
        })
    
    # Add WAL/named restore points
    for point in points:
        result.append({
            "id": str(point.id),
            "type": point.restore_type,
            "name": point.name,
            "backup_run_id": str(point.backup_run_id) if point.backup_run_id else None,
            "wal_segment": point.wal_segment,
            "timeline_id": point.timeline_id,
            "lsn": point.lsn,
            "restore_timestamp": point.restore_timestamp.isoformat() if point.restore_timestamp else None,
            "size_bytes": point.size_bytes,
            "is_consistent": point.is_consistent,
        })
    
    # Get PITR config for time range
    config = db.query(PITRConfiguration).filter(
        PITRConfiguration.cluster_id == cluster_id
    ).first()
    
    return {
        "restore_points": result,
        "recovery_window": {
            "earliest": config.earliest_recoverable_time.isoformat() if config and config.earliest_recoverable_time else None,
            "latest": config.latest_recoverable_time.isoformat() if config and config.latest_recoverable_time else None,
        }
    }


@router.post("/clusters/{cluster_id}/restore-points")
def create_restore_point(
    cluster_id: str,
    request: CreateRestorePointRequest,
    db: Session = Depends(get_db)
):
    """Create a named restore point (pg_create_restore_point)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    # Create job to execute pg_create_restore_point
    job = Job(
        id=str(uuid4()),
        type="create_restore_point",
        cluster_id=cluster_id,
        payload={
            "name": request.name,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Dispatch Celery task
    from ..celery_app import celery_app
    celery_app.send_task("tasks.pitr.create_restore_point", args=[str(job.id)])
    
    return {
        "message": f"Creating restore point '{request.name}'",
        "job_id": str(job.id),
    }


# ============================================================================
# PITR Restore Endpoints
# ============================================================================
@router.post("/clusters/{cluster_id}/restore")
def initiate_pitr_restore(
    cluster_id: str,
    request: PITRRestoreRequest,
    db: Session = Depends(get_db)
):
    """Initiate a Point-in-Time Recovery restore."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")

    from ..services.engine_support import is_mysql_family, is_postgres_family

    if not is_postgres_family(cluster) and not is_mysql_family(cluster):
        raise HTTPException(400, f"PITR restore is not supported for engine '{cluster.engine}'.")

    # Validate restore parameters
    if request.restore_type == "time" and not request.target_time:
        raise HTTPException(400, "target_time is required for time-based restore")
    if request.restore_type == "lsn" and not request.target_lsn:
        raise HTTPException(400, "target_lsn is required for LSN-based restore")
    if request.restore_type == "name" and not request.target_name:
        raise HTTPException(400, "target_name is required for named restore point")
    if is_mysql_family(cluster) and request.restore_type == "lsn":
        raise HTTPException(
            400,
            "MySQL binlog PITR does not use LSN. Use restore_type=time with target_time "
            "(after restoring a full backup taken before that time).",
        )
    
    # Check PITR is enabled
    config = db.query(PITRConfiguration).filter(
        PITRConfiguration.cluster_id == cluster_id
    ).first()
    
    if not config or not config.enabled:
        raise HTTPException(400, "PITR is not enabled for this cluster")
    
    # Validate target time is within recovery window
    if request.restore_type == "time" and request.target_time:
        if config.earliest_recoverable_time and request.target_time < config.earliest_recoverable_time:
            raise HTTPException(400, f"Target time is before earliest recoverable time: {config.earliest_recoverable_time}")
        if config.latest_recoverable_time and request.target_time > config.latest_recoverable_time:
            raise HTTPException(400, f"Target time is after latest recoverable time: {config.latest_recoverable_time}")
    
    # Create restore run record
    restore_run = RestoreRun(
        id=str(uuid4()),
        cluster_id=cluster_id,
        target_timestamp=request.target_time,
        status="pending",
    )
    db.add(restore_run)
    
    # Create job
    job = Job(
        id=str(uuid4()),
        type="pitr_restore",
        cluster_id=cluster_id,
        payload={
            "restore_run_id": str(restore_run.id),
            "restore_type": request.restore_type,
            "target_time": request.target_time.isoformat() if request.target_time else None,
            "target_lsn": request.target_lsn,
            "target_name": request.target_name,
            "target_cluster_id": request.target_cluster_id,
            "create_new_cluster": request.create_new_cluster,
            "new_cluster_name": request.new_cluster_name,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Dispatch Celery task
    from ..celery_app import celery_app
    celery_app.send_task("tasks.pitr.pitr_restore", args=[str(job.id)])
    
    return {
        "restore_run_id": str(restore_run.id),
        "job_id": str(job.id),
        "message": "PITR restore initiated",
    }


@router.get("/clusters/{cluster_id}/restore/{restore_id}")
def get_restore_status(cluster_id: str, restore_id: str, db: Session = Depends(get_db)):
    """Get status of a PITR restore operation."""
    restore = db.query(RestoreRun).filter(
        RestoreRun.id == restore_id,
        RestoreRun.cluster_id == cluster_id
    ).first()
    
    if not restore:
        raise HTTPException(404, "Restore run not found")
    
    return {
        "id": str(restore.id),
        "cluster_id": cluster_id,
        "target_timestamp": restore.target_timestamp.isoformat() if restore.target_timestamp else None,
        "status": restore.status,
        "sandbox_endpoint": restore.sandbox_endpoint,
        "created_at": restore.created_at.isoformat() if restore.created_at else None,
    }


# ============================================================================
# WAL Status Endpoints
# ============================================================================
@router.get("/clusters/{cluster_id}/wal-status")
def get_wal_status(cluster_id: str, db: Session = Depends(get_db)):
    """Get WAL archiving status for a cluster via SSH query to PostgreSQL."""
    import subprocess
    import logging
    logger = logging.getLogger(__name__)
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    # Get PITR config
    config = db.query(PITRConfiguration).filter(
        PITRConfiguration.cluster_id == cluster_id
    ).first()
    
    # Get primary node for querying WAL status
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(['primary', 'leader', 'master'])
    ).first()
    
    if not primary_node:
        # Fallback to first available node
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    
    if not primary_node:
        return {
            "archive_mode": config.archive_mode if config else "off",
            "archive_command_status": "unknown",
            "last_archived_wal": None,
            "last_archived_time": None,
            "failed_count": 0,
            "wal_receiver_status": "unknown",
            "current_wal_lsn": None,
            "replay_lag_bytes": 0,
            "storage_used_bytes": 0,
            "storage_path": config.storage_path if config else None,
            "error": "No nodes found for cluster"
        }
    
    node_ip = primary_node.ip or primary_node.hostname
    
    # Build SSH config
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
    
    # Query WAL status from PostgreSQL
    wal_status_query = """
    SELECT json_build_object(
        'archive_mode', (SELECT setting FROM pg_settings WHERE name = 'archive_mode'),
        'archive_command', (SELECT setting FROM pg_settings WHERE name = 'archive_command'),
        'wal_level', (SELECT setting FROM pg_settings WHERE name = 'wal_level'),
        'current_wal_lsn', pg_current_wal_lsn()::text,
        'current_wal_file', pg_walfile_name(pg_current_wal_lsn()),
        'is_in_recovery', pg_is_in_recovery(),
        'archiver_stats', (
            SELECT json_build_object(
                'archived_count', archived_count,
                'last_archived_wal', last_archived_wal,
                'last_archived_time', last_archived_time::text,
                'failed_count', failed_count,
                'last_failed_wal', last_failed_wal,
                'last_failed_time', last_failed_time::text,
                'stats_reset', stats_reset::text
            ) FROM pg_stat_archiver
        )
    ) as wal_status;
    """
    
    psql_cmd = f'sudo -u postgres psql -t -A -c "{wal_status_query}"'
    
    result = {
        "archive_mode": config.archive_mode if config else "off",
        "archive_command_status": "unknown",
        "last_archived_wal": None,
        "last_archived_time": None,
        "failed_count": 0,
        "wal_receiver_status": "unknown",
        "current_wal_lsn": None,
        "current_wal_file": None,
        "replay_lag_bytes": 0,
        "storage_used_bytes": 0,
        "storage_path": config.storage_path if config else None,
    }
    
    try:
        full_cmd = ssh_cmd_base + [psql_cmd]
        proc = subprocess.run(full_cmd, capture_output=True, text=True, timeout=30)
        
        if proc.returncode == 0 and proc.stdout.strip():
            import json
            try:
                wal_data = json.loads(proc.stdout.strip())
                result["archive_mode"] = wal_data.get("archive_mode", "off")
                result["wal_level"] = wal_data.get("wal_level")
                result["current_wal_lsn"] = wal_data.get("current_wal_lsn")
                result["current_wal_file"] = wal_data.get("current_wal_file")
                result["is_in_recovery"] = wal_data.get("is_in_recovery", False)
                
                archiver_stats = wal_data.get("archiver_stats", {})
                if archiver_stats:
                    result["last_archived_wal"] = archiver_stats.get("last_archived_wal")
                    result["last_archived_time"] = archiver_stats.get("last_archived_time")
                    result["failed_count"] = archiver_stats.get("failed_count", 0)
                    result["archived_count"] = archiver_stats.get("archived_count", 0)
                    result["last_failed_wal"] = archiver_stats.get("last_failed_wal")
                    result["last_failed_time"] = archiver_stats.get("last_failed_time")
                    result["stats_reset"] = archiver_stats.get("stats_reset")
                
                # Determine archive status
                if result["archive_mode"] == "on":
                    if result["failed_count"] and result["failed_count"] > 0:
                        result["archive_command_status"] = "error"
                    else:
                        result["archive_command_status"] = "ok"
                else:
                    result["archive_command_status"] = "disabled"
                    
            except json.JSONDecodeError as e:
                logger.warning(f"Failed to parse WAL status JSON: {e}")
                result["error"] = f"Failed to parse WAL status: {str(e)}"
        else:
            logger.warning(f"SSH command failed: {proc.stderr}")
            result["error"] = proc.stderr or "Failed to query WAL status"
            
    except subprocess.TimeoutExpired:
        result["error"] = "SSH connection timed out"
    except Exception as e:
        logger.error(f"Error querying WAL status: {e}")
        result["error"] = str(e)
    
    # Query storage used if local storage
    if config and config.storage_type == "local" and config.storage_path:
        try:
            du_cmd = f"du -sb {config.storage_path} 2>/dev/null | cut -f1"
            full_cmd = ssh_cmd_base + [du_cmd]
            proc = subprocess.run(full_cmd, capture_output=True, text=True, timeout=15)
            if proc.returncode == 0 and proc.stdout.strip():
                result["storage_used_bytes"] = int(proc.stdout.strip())
        except Exception as e:
            logger.warning(f"Failed to get storage usage: {e}")
    
    return result


# ============================================================================
# Backup Verification Integration
# ============================================================================
@router.post("/clusters/{cluster_id}/verify-backup/{backup_id}")
def verify_backup_pitr(
    cluster_id: str,
    backup_id: str,
    target_time: Optional[datetime] = None,
    db: Session = Depends(get_db)
):
    """Verify a backup can be restored to a specific point in time."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    backup = db.query(BackupRun).filter(
        BackupRun.id == backup_id,
        BackupRun.cluster_id == cluster_id
    ).first()
    
    if not backup:
        raise HTTPException(404, "Backup not found")
    
    from ..models import BackupVerification
    
    # Create verification record
    verification = BackupVerification(
        id=str(uuid4()),
        backup_run_id=backup_id,
        cluster_id=cluster_id,
        verification_type="pitr_test",
        status="pending",
    )
    db.add(verification)
    
    # Create job
    job = Job(
        id=str(uuid4()),
        type="verify_backup_pitr",
        cluster_id=cluster_id,
        payload={
            "verification_id": str(verification.id),
            "backup_id": backup_id,
            "target_time": target_time.isoformat() if target_time else None,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Dispatch Celery task
    from ..celery_app import celery_app
    celery_app.send_task("tasks.backup_verification.verify_pitr", args=[str(job.id)])
    
    return {
        "verification_id": str(verification.id),
        "job_id": str(job.id),
        "message": "Backup PITR verification initiated",
    }

