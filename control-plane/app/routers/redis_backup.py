"""
Redis Backup & Restore Router
Provides comprehensive backup and restore operations for Redis clusters
"""
from fastapi import APIRouter, Depends, HTTPException, Body, Query
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session
from datetime import datetime, timezone, timedelta
import logging
import hashlib
import os

from ..database import SessionLocal
from ..models import Cluster, BackupRun, BackupPlan, Job, RestoreRun
from ..celery_app import celery_app
from ..services.redis_client import RedisClientService
from ..services.schedule_utils import validate_cron_expression, compute_initial_schedule, CronExpressionError
import json

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/redis/backup", tags=["redis-backup"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _get_redis_client(cluster: Cluster, db: Session = None) -> RedisClientService:
    """Get Redis client for a cluster."""
    from .redis_ops import _get_redis_client as get_client
    return get_client(cluster, db=db)


# Request Models
class BackupRequest(BaseModel):
    method: str = Field(default="rdb", description="Backup method: 'rdb', 'aof', or 'both'")
    storage_location: str = Field(default="controller", description="Storage location: 'controller', 's3', or 'node'")
    storage_config: Optional[Dict[str, Any]] = Field(default=None, description="Storage configuration (S3 credentials, etc.)")
    compression: bool = Field(default=True, description="Enable compression")
    compression_level: int = Field(default=6, ge=1, le=9, description="Compression level (1-9)")
    verify: bool = Field(default=True, description="Verify backup after creation")
    notes: Optional[str] = Field(default=None, description="Optional notes for this backup")


class RestoreRequest(BaseModel):
    backup_run_id: Optional[str] = Field(default=None, description="Backup run ID to restore from")
    backup_file: Optional[str] = Field(default=None, description="Direct backup file path/URI")
    method: str = Field(default="rdb", description="Restore method: 'rdb' or 'aof'")
    target_timestamp: Optional[datetime] = Field(default=None, description="Point-in-time recovery timestamp")
    flush_before_restore: bool = Field(default=True, description="Flush all data before restore")
    verify_after_restore: bool = Field(default=True, description="Verify restore after completion")


class BackupVerificationRequest(BaseModel):
    backup_run_id: str = Field(..., description="Backup run ID to verify")
    verify_checksum: bool = Field(default=True, description="Verify file checksum")
    verify_integrity: bool = Field(default=True, description="Verify backup integrity")


class RetentionPolicyRequest(BaseModel):
    retention_days: int = Field(default=30, ge=1, description="Number of days to retain backups")
    retention_count: Optional[int] = Field(default=None, ge=1, description="Maximum number of backups to retain")
    keep_daily: Optional[int] = Field(default=None, ge=1, description="Keep daily backups for N days")
    keep_weekly: Optional[int] = Field(default=None, ge=1, description="Keep weekly backups for N weeks")
    keep_monthly: Optional[int] = Field(default=None, ge=1, description="Keep monthly backups for N months")


# Response Models
class BackupStatusResponse(BaseModel):
    backup_run_id: str
    status: str
    method: str
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    artifact_uri: Optional[str]
    size_bytes: Optional[int]
    checksum: Optional[str]
    verification_status: Optional[str]


@router.post("/create")
def create_backup(
    cluster_id: str,
    request: BackupRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Create a new Redis backup.
    
    Supports RDB snapshot, AOF, or both.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    # Validate backup method
    method = request.method.lower()
    if method not in ("rdb", "aof", "both"):
        raise HTTPException(status_code=400, detail="Method must be 'rdb', 'aof', or 'both'")
    
    # Build payload for backup job
    payload = {
        "method": f"redis-{method}" if method != "both" else "redis-rdb",
        "storage": {
            "location": request.storage_location,
            **(request.storage_config or {})
        },
        "advanced": {
            "compression_enabled": request.compression,
            "compression_level": request.compression_level,
        },
        "verify": request.verify,
        "notes": request.notes,
    }
    
    # If both methods, create two jobs
    if method == "both":
        # Create RDB backup job
        rdb_job = Job(
            type="backup_run",
            cluster_id=cluster_id,
            status="queued",
            payload={**payload, "method": "redis-rdb"}
        )
        db.add(rdb_job)
        
        # Create AOF backup job
        aof_job = Job(
            type="backup_run",
            cluster_id=cluster_id,
            status="queued",
            payload={**payload, "method": "redis-aof"}
        )
        db.add(aof_job)
        db.commit()
        
        celery_app.send_task("tasks.backup.run_backup", args=[rdb_job.id])
        celery_app.send_task("tasks.backup.run_backup", args=[aof_job.id])
        
        return {
            "jobs": [
                {"id": str(rdb_job.id), "method": "rdb", "status": "queued"},
                {"id": str(aof_job.id), "method": "aof", "status": "queued"}
            ]
        }
    else:
        # Create single backup job
        job = Job(
            type="backup_run",
            cluster_id=cluster_id,
            status="queued",
            payload=payload
        )
        db.add(job)
        db.commit()
        
        celery_app.send_task("tasks.backup.run_backup", args=[job.id])
        
        return {
            "job": {
                "id": str(job.id),
                "method": method,
                "status": "queued"
            }
        }


@router.get("/list")
def list_backups(
    cluster_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    status: Optional[str] = Query(default=None, description="Filter by status"),
    method: Optional[str] = Query(default=None, description="Filter by method (rdb/aof)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """List all backups for a Redis cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    query = db.query(BackupRun).filter(BackupRun.cluster_id == cluster_id)
    
    if status:
        query = query.filter(BackupRun.status == status)
    
    if method:
        # Filter by method in metadata
        method_filter = f"redis-{method.lower()}"
        query = query.filter(BackupRun.meta_data.contains({"method": method_filter}))
    
    total = query.count()
    backups = query.order_by(BackupRun.started_at.desc()).offset(offset).limit(limit).all()
    
    backup_list = []
    for backup in backups:
        metadata = backup.meta_data if isinstance(backup.meta_data, dict) else {}
        backup_list.append({
            "id": str(backup.id),
            "status": backup.status,
            "method": metadata.get("method", "unknown").replace("redis-", ""),
            "started_at": backup.started_at,
            "completed_at": backup.completed_at,
            "artifact_uri": backup.artifact_uri,
            "size_bytes": backup.size_bytes,
            "checksum": backup.checksum,
            "metadata": metadata,
        })
    
    return {
        "backups": backup_list,
        "total": total,
        "limit": limit,
        "offset": offset
    }


@router.get("/{backup_run_id}")
def get_backup(
    cluster_id: str,
    backup_run_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get details of a specific backup."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    backup = db.query(BackupRun).filter(
        BackupRun.id == backup_run_id,
        BackupRun.cluster_id == cluster_id
    ).first()
    
    if not backup:
        raise HTTPException(status_code=404, detail=f"Backup {backup_run_id} not found")
    
    metadata = backup.meta_data if isinstance(backup.meta_data, dict) else {}
    
    return {
        "id": str(backup.id),
        "cluster_id": str(backup.cluster_id),
        "status": backup.status,
        "method": metadata.get("method", "unknown").replace("redis-", ""),
        "started_at": backup.started_at,
        "completed_at": backup.completed_at,
        "artifact_uri": backup.artifact_uri,
        "size_bytes": backup.size_bytes,
        "checksum": backup.checksum,
        "metadata": metadata,
    }


@router.post("/{backup_run_id}/verify")
def verify_backup(
    cluster_id: str,
    backup_run_id: str,
    request: BackupVerificationRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Verify a backup's integrity and checksum."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    backup = db.query(BackupRun).filter(
        BackupRun.id == backup_run_id,
        BackupRun.cluster_id == cluster_id
    ).first()
    
    if not backup:
        raise HTTPException(status_code=404, detail=f"Backup {backup_run_id} not found")
    
    if not backup.artifact_uri:
        raise HTTPException(status_code=400, detail="Backup has no artifact URI")
    
    verification_results = {
        "backup_run_id": backup_run_id,
        "checksum_verified": False,
        "integrity_verified": False,
        "file_exists": False,
        "errors": []
    }
    
    # Check if file exists
    if backup.artifact_uri.startswith("file://"):
        file_path = backup.artifact_uri.replace("file://", "")
        if os.path.exists(file_path):
            verification_results["file_exists"] = True
            
            # Verify checksum if requested
            if request.verify_checksum:
                try:
                    # Calculate SHA256 checksum
                    sha256_hash = hashlib.sha256()
                    with open(file_path, "rb") as f:
                        for byte_block in iter(lambda: f.read(4096), b""):
                            sha256_hash.update(byte_block)
                    calculated_checksum = sha256_hash.hexdigest()
                    
                    if backup.checksum:
                        verification_results["checksum_verified"] = calculated_checksum == backup.checksum
                        if not verification_results["checksum_verified"]:
                            verification_results["errors"].append(
                                f"Checksum mismatch: expected {backup.checksum[:16]}..., got {calculated_checksum[:16]}..."
                            )
                    else:
                        # Update checksum if not set
                        backup.checksum = calculated_checksum
                        db.commit()
                        verification_results["checksum_verified"] = True
                except Exception as e:
                    verification_results["errors"].append(f"Checksum verification failed: {str(e)}")
            
            # Verify integrity (check if file is valid RDB/AOF)
            if request.verify_integrity:
                try:
                    metadata = backup.meta_data if isinstance(backup.meta_data, dict) else {}
                    method = metadata.get("method", "").lower()
                    
                    if "rdb" in method:
                        # Check RDB file magic bytes (REDIS)
                        with open(file_path, "rb") as f:
                            magic = f.read(5)
                            if magic == b"REDIS":
                                verification_results["integrity_verified"] = True
                            else:
                                verification_results["errors"].append("Invalid RDB file: missing REDIS magic bytes")
                    elif "aof" in method:
                        # AOF files don't have magic bytes, check if file is readable
                        with open(file_path, "rb") as f:
                            first_line = f.readline()
                            if first_line:
                                verification_results["integrity_verified"] = True
                            else:
                                verification_results["errors"].append("AOF file appears to be empty or corrupted")
                except Exception as e:
                    verification_results["errors"].append(f"Integrity verification failed: {str(e)}")
        else:
            verification_results["errors"].append(f"Backup file not found at {file_path}")
    else:
        verification_results["errors"].append(f"Unsupported artifact URI format: {backup.artifact_uri}")
    
    # Update backup metadata with verification results
    metadata = backup.meta_data if isinstance(backup.meta_data, dict) else {}
    metadata["verification"] = {
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "checksum_verified": verification_results["checksum_verified"],
        "integrity_verified": verification_results["integrity_verified"],
        "errors": verification_results["errors"]
    }
    backup.meta_data = metadata
    db.commit()
    
    return verification_results


@router.post("/restore")
def restore_backup(
    cluster_id: str,
    request: RestoreRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Restore a Redis cluster from a backup.
    
    Supports RDB and AOF restore, with optional point-in-time recovery.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    if cluster.status in ("deleting", "deleted"):
        raise HTTPException(
            status_code=409,
            detail=f"Cluster is currently '{cluster.status}' and cannot accept restore jobs."
        )
    
    # Validate restore source
    if not request.backup_run_id and not request.backup_file:
        raise HTTPException(status_code=400, detail="Either backup_run_id or backup_file must be provided")
    
    # Build restore job payload
    payload = {
        "method": f"redis-{request.method.lower()}",
        "backup_run_id": request.backup_run_id,
        "backup_file": request.backup_file,
        "target_timestamp": request.target_timestamp.isoformat() if request.target_timestamp else None,
        "flush_before_restore": request.flush_before_restore,
        "verify_after_restore": request.verify_after_restore,
    }
    
    # Create restore job
    restore_job = Job(
        type="restore_run",
        cluster_id=cluster_id,
        status="queued",
        payload=payload
    )
    db.add(restore_job)
    db.commit()
    
    celery_app.send_task("tasks.restore.run_restore", args=[restore_job.id])
    
    return {
        "job": {
            "id": str(restore_job.id),
            "status": "queued",
            "method": request.method
        }
    }


@router.get("/retention/policy")
def get_retention_policy(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get backup retention policy for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    # Get backup plans for this cluster
    plans = db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster_id).all()
    
    policies = []
    cluster_policy: Dict[str, Any] = {
        "retention_days": 30,
        "retention_count": None,
        "keep_daily": None,
        "keep_weekly": None,
        "keep_monthly": None,
    }
    for plan in plans:
        settings = _parse_plan_settings(plan)
        policy = settings.get("retention_policy") or {}
        days = policy.get("retention_days")
        if days is None:
            try:
                days = int(plan.retention) if plan.retention else 30
            except (TypeError, ValueError):
                days = 30
        entry = {
            "plan_id": str(plan.id),
            "retention": plan.retention,
            "retention_days": days,
            "retention_count": policy.get("retention_count"),
            "keep_daily": policy.get("keep_daily"),
            "keep_weekly": policy.get("keep_weekly"),
            "keep_monthly": policy.get("keep_monthly"),
            "enabled": plan.enabled,
        }
        policies.append(entry)
        # Prefer first enabled plan as cluster-level defaults
        if plan.enabled and cluster_policy.get("retention_days") == 30:
            cluster_policy.update({
                "retention_days": days,
                "retention_count": policy.get("retention_count"),
                "keep_daily": policy.get("keep_daily"),
                "keep_weekly": policy.get("keep_weekly"),
                "keep_monthly": policy.get("keep_monthly"),
                "plan_id": str(plan.id),
            })
    
    return {
        "cluster_id": cluster_id,
        "policies": policies,
        "retention_policy": cluster_policy,
    }


def _parse_plan_settings(plan: BackupPlan) -> Dict[str, Any]:
    raw = plan.encryption_policy
    if not raw:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            try:
                # Legacy: some rows stored python repr via str(dict)/eval
                parsed = eval(raw, {"__builtins__": {}})  # noqa: S307 — constrained legacy parse
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}
    return {}


@router.put("/retention/policy")
def update_retention_policy(
    cluster_id: str,
    request: RetentionPolicyRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Update backup retention policy for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    # Get or create backup plan
    plan = db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster_id).first()
    
    if not plan:
        # Create new backup plan with default schedule
        plan = BackupPlan(
            cluster_id=cluster_id,
            schedule="0 2 * * *",  # Daily at 2 AM
            retention=str(request.retention_days),
            enabled=True
        )
        db.add(plan)
    else:
        # Update retention
        plan.retention = str(request.retention_days)
    
    settings = _parse_plan_settings(plan)
    settings["retention_policy"] = {
        "retention_days": request.retention_days,
        "retention_count": request.retention_count,
        "keep_daily": request.keep_daily,
        "keep_weekly": request.keep_weekly,
        "keep_monthly": request.keep_monthly,
    }
    
    plan.encryption_policy = json.dumps(settings)
    db.commit()
    
    return {
        "plan_id": str(plan.id),
        "retention_policy": settings["retention_policy"]
    }


@router.post("/retention/apply")
def apply_retention_policy(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Apply retention policy and delete old backups."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    # Get retention policy
    plan = db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail="No backup plan found for this cluster")
    
    settings = _parse_plan_settings(plan)
    retention_policy = settings.get("retention_policy", {})
    try:
        retention_days = int(retention_policy.get("retention_days") or plan.retention or 30)
    except (TypeError, ValueError):
        retention_days = 30
    retention_count = retention_policy.get("retention_count")
    
    # Get old backups by age
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=retention_days)
    old_backups = db.query(BackupRun).filter(
        BackupRun.cluster_id == cluster_id,
        BackupRun.completed_at < cutoff_date,
        BackupRun.status.in_(["succeeded", "completed"]),
    ).all()

    # Also enforce max count if configured
    if retention_count:
        keepers = (
            db.query(BackupRun)
            .filter(
                BackupRun.cluster_id == cluster_id,
                BackupRun.status.in_(["succeeded", "completed"]),
            )
            .order_by(BackupRun.completed_at.desc().nullslast())
            .offset(int(retention_count))
            .all()
        )
        by_id = {b.id: b for b in old_backups}
        for b in keepers:
            by_id[b.id] = b
        old_backups = list(by_id.values())
    
    deleted_count = 0
    deleted_backups = []
    
    for backup in old_backups:
        # Delete backup file
        if backup.artifact_uri and backup.artifact_uri.startswith("file://"):
            file_path = backup.artifact_uri.replace("file://", "")
            try:
                if os.path.exists(file_path):
                    os.remove(file_path)
                    deleted_count += 1
            except Exception as e:
                logger.error(f"Failed to delete backup file {file_path}: {e}")
        
        deleted_backups.append(str(backup.id))
        db.delete(backup)
    
    db.commit()
    
    return {
        "deleted_count": len(deleted_backups),
        "files_deleted": deleted_count,
        "deleted_backups": deleted_backups,
        "retention_days": retention_days,
        "retention_count": retention_count,
    }


@router.get("/storage/info")
def get_storage_info(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get backup storage information for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    # Get all backups
    backups = db.query(BackupRun).filter(
        BackupRun.cluster_id == cluster_id,
        BackupRun.status == "succeeded"
    ).all()
    
    total_size = sum(backup.size_bytes or 0 for backup in backups)
    backup_count = len(backups)
    
    # Group by storage location
    storage_locations = {}
    for backup in backups:
        metadata = backup.meta_data if isinstance(backup.meta_data, dict) else {}
        location = metadata.get("storage_location", "unknown")
        if location not in storage_locations:
            storage_locations[location] = {"count": 0, "total_size": 0}
        storage_locations[location]["count"] += 1
        storage_locations[location]["total_size"] += backup.size_bytes or 0
    
    return {
        "cluster_id": cluster_id,
        "total_backups": backup_count,
        "total_size_bytes": total_size,
        "total_size_human": _format_bytes(total_size),
        "storage_locations": storage_locations
    }


class BackupSchedulerRequest(BaseModel):
    method: str = Field(default="rdb", description="Backup method: 'rdb', 'aof', or 'both'")
    schedule_cron: str = Field(..., description="Cron expression for backup schedule (e.g., '0 2 * * *' for daily at 2 AM)")
    storage_location: str = Field(default="controller", description="Storage location: 'controller', 's3', or 'node'")
    storage_config: Optional[Dict[str, Any]] = Field(default=None, description="Storage configuration")
    compression: bool = Field(default=True, description="Enable compression")
    compression_level: int = Field(default=6, ge=1, le=9, description="Compression level")
    verify: bool = Field(default=True, description="Verify backup after creation")
    notes: Optional[str] = Field(default=None, description="Optional notes")
    retention_days: int = Field(default=30, ge=1, description="Number of days to retain backups")


@router.post("/scheduler/create")
def create_backup_scheduler(
    cluster_id: str,
    request: BackupSchedulerRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Create a scheduled backup plan for Redis cluster.
    
    Creates a BackupPlan that will automatically trigger backups based on cron schedule.
    """
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    # Validate cron expression
    try:
        validate_cron_expression(request.schedule_cron)
    except CronExpressionError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid cron expression: {exc}") from exc
    
    # Validate backup method
    method = request.method.lower()
    if method not in ("rdb", "aof", "both"):
        raise HTTPException(status_code=400, detail="Method must be 'rdb', 'aof', or 'both'")
    
    # Build settings for backup plan
    settings = {
        "name": f"Redis {method.upper()} Backup Schedule",
        "method": f"redis-{method}" if method != "both" else "redis-rdb",
        "storage": {
            "location": request.storage_location,
            **(request.storage_config or {})
        },
        "advanced": {
            "compression_enabled": request.compression,
            "compression_level": request.compression_level,
            "retention_days": request.retention_days,
        },
        "verify": request.verify,
        "notes": request.notes,
    }
    
    # Compute next run time
    next_run_at = compute_initial_schedule(request.schedule_cron)
    
    # Create backup plan
    plan = BackupPlan(
        cluster_id=cluster_id,
        schedule=request.schedule_cron,
        retention=str(request.retention_days),
        encryption_policy=json.dumps(settings),
        enabled=True,
        next_run_at=next_run_at,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    
    from ..routers.backups import _serialize_backup_plan
    
    return _serialize_backup_plan(plan)


@router.get("/scheduler/list")
def list_backup_schedulers(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """List all backup schedulers (plans) for a Redis cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    plans = db.query(BackupPlan).filter(
        BackupPlan.cluster_id == cluster_id
    ).order_by(BackupPlan.created_at.desc()).all()
    
    from ..routers.backups import _serialize_backup_plan
    
    # Serialize plans and add method field for easier frontend access
    serialized_plans = []
    for plan in plans:
        plan_data = _serialize_backup_plan(plan)
        # Extract method from settings if available
        settings = plan_data.get("settings", {})
        if isinstance(settings, dict):
            method = settings.get("method", "unknown")
            plan_data["method"] = method
        serialized_plans.append(plan_data)
    
    return {
        "cluster_id": cluster_id,
        "plans": serialized_plans,
        "count": len(plans)
    }


def _format_bytes(bytes_val: int) -> str:
    """Format bytes to human-readable format."""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_val < 1024.0:
            return f"{bytes_val:.2f} {unit}"
        bytes_val /= 1024.0
    return f"{bytes_val:.2f} PB"









