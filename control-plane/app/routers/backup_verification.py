"""
API Router for Backup Verification.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import BackupVerification, BackupRun, Cluster, Job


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

router = APIRouter(prefix="/backup-verification", tags=["backup-verification"])


# ============================================================================
# Pydantic Models
# ============================================================================
class VerifyBackupRequest(BaseModel):
    verification_type: str = "integrity"  # integrity, restore_test, pitr_test
    target_time: Optional[datetime] = None  # For PITR verification
    auto_cleanup: bool = True  # Cleanup sandbox after verification


class ScheduleVerificationRequest(BaseModel):
    cluster_id: str
    schedule: str = "0 3 * * 0"  # Cron expression (default: Sunday 3 AM)
    verification_type: str = "restore_test"
    enabled: bool = True


# ============================================================================
# Backup Verification Endpoints
# ============================================================================
@router.get("/clusters/{cluster_id}/verifications")
def list_verifications(
    cluster_id: str,
    status: Optional[str] = None,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """List backup verifications for a cluster."""
    query = db.query(BackupVerification).filter(
        BackupVerification.cluster_id == cluster_id
    )
    
    if status:
        query = query.filter(BackupVerification.status == status)
    
    verifications = query.order_by(BackupVerification.created_at.desc()).limit(limit).all()
    
    result = []
    for v in verifications:
        backup = db.query(BackupRun).filter(BackupRun.id == v.backup_run_id).first()
        result.append({
            "id": str(v.id),
            "backup_run_id": str(v.backup_run_id),
            "backup_time": backup.started_at.isoformat() if backup and backup.started_at else None,
            "verification_type": v.verification_type,
            "status": v.status,
            "started_at": v.started_at.isoformat() if v.started_at else None,
            "completed_at": v.completed_at.isoformat() if v.completed_at else None,
            "checks_passed": v.checks_passed,
            "checks_failed": v.checks_failed,
            "checks_total": v.checks_total,
            "results": v.results or {},
            "error_message": v.error_message,
            "sandbox_endpoint": v.sandbox_endpoint,
        })
    
    return {"verifications": result}


@router.post("/backups/{backup_id}/verify")
def verify_backup(
    backup_id: str,
    request: VerifyBackupRequest,
    db: Session = Depends(get_db)
):
    """Initiate backup verification."""
    backup = db.query(BackupRun).filter(BackupRun.id == backup_id).first()
    if not backup:
        raise HTTPException(404, "Backup not found")
    
    if backup.status != "succeeded":
        raise HTTPException(400, "Can only verify successful backups")
    
    # Create verification record
    verification = BackupVerification(
        id=str(uuid4()),
        backup_run_id=backup_id,
        cluster_id=str(backup.cluster_id),
        verification_type=request.verification_type,
        status="pending",
    )
    db.add(verification)
    
    # Create job
    job = Job(
        id=str(uuid4()),
        type="verify_backup",
        cluster_id=str(backup.cluster_id),
        payload={
            "verification_id": str(verification.id),
            "backup_id": backup_id,
            "verification_type": request.verification_type,
            "target_time": request.target_time.isoformat() if request.target_time else None,
            "auto_cleanup": request.auto_cleanup,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    # Dispatch Celery task
    from ..celery_app import celery_app
    celery_app.send_task("tasks.backup_verification.verify_backup", args=[str(job.id)])
    
    return {
        "verification_id": str(verification.id),
        "job_id": str(job.id),
        "message": f"Backup verification ({request.verification_type}) initiated",
    }


@router.get("/verifications/{verification_id}")
def get_verification(verification_id: str, db: Session = Depends(get_db)):
    """Get verification details."""
    verification = db.query(BackupVerification).filter(
        BackupVerification.id == verification_id
    ).first()
    
    if not verification:
        raise HTTPException(404, "Verification not found")
    
    backup = db.query(BackupRun).filter(BackupRun.id == verification.backup_run_id).first()
    
    return {
        "id": str(verification.id),
        "backup_run_id": str(verification.backup_run_id),
        "backup_info": {
            "started_at": backup.started_at.isoformat() if backup and backup.started_at else None,
            "size_bytes": backup.size_bytes if backup else None,
            "artifact_uri": backup.artifact_uri if backup else None,
        },
        "cluster_id": str(verification.cluster_id),
        "verification_type": verification.verification_type,
        "status": verification.status,
        "started_at": verification.started_at.isoformat() if verification.started_at else None,
        "completed_at": verification.completed_at.isoformat() if verification.completed_at else None,
        "sandbox_endpoint": verification.sandbox_endpoint,
        "checks_passed": verification.checks_passed,
        "checks_failed": verification.checks_failed,
        "checks_total": verification.checks_total,
        "results": verification.results or {},
        "error_message": verification.error_message,
    }


@router.delete("/verifications/{verification_id}")
def delete_verification(verification_id: str, db: Session = Depends(get_db)):
    """Delete a verification record."""
    verification = db.query(BackupVerification).filter(
        BackupVerification.id == verification_id
    ).first()
    
    if not verification:
        raise HTTPException(404, "Verification not found")
    
    if verification.status == "running":
        raise HTTPException(400, "Cannot delete running verification")
    
    db.delete(verification)
    db.commit()
    
    return {"message": "Verification deleted successfully"}


# ============================================================================
# Verification Summary & Statistics
# ============================================================================
@router.get("/clusters/{cluster_id}/summary")
def get_verification_summary(cluster_id: str, db: Session = Depends(get_db)):
    """Get backup verification summary for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")
    
    verifications = db.query(BackupVerification).filter(
        BackupVerification.cluster_id == cluster_id
    ).all()
    
    total = len(verifications)
    success = len([v for v in verifications if v.status == "success"])
    failed = len([v for v in verifications if v.status == "failed"])
    pending = len([v for v in verifications if v.status in ("pending", "running")])
    
    # Get last successful verification
    last_success = db.query(BackupVerification).filter(
        BackupVerification.cluster_id == cluster_id,
        BackupVerification.status == "success"
    ).order_by(BackupVerification.completed_at.desc()).first()
    
    # Get last failed verification
    last_failure = db.query(BackupVerification).filter(
        BackupVerification.cluster_id == cluster_id,
        BackupVerification.status == "failed"
    ).order_by(BackupVerification.completed_at.desc()).first()
    
    # Calculate success rate
    completed = success + failed
    success_rate = (success / completed * 100) if completed > 0 else 0
    
    return {
        "cluster_id": cluster_id,
        "total_verifications": total,
        "successful": success,
        "failed": failed,
        "pending": pending,
        "success_rate": round(success_rate, 2),
        "last_successful_verification": {
            "id": str(last_success.id) if last_success else None,
            "completed_at": last_success.completed_at.isoformat() if last_success and last_success.completed_at else None,
            "verification_type": last_success.verification_type if last_success else None,
        },
        "last_failed_verification": {
            "id": str(last_failure.id) if last_failure else None,
            "completed_at": last_failure.completed_at.isoformat() if last_failure and last_failure.completed_at else None,
            "error_message": last_failure.error_message if last_failure else None,
        },
    }


# ============================================================================
# Auto-Verify Latest Backup
# ============================================================================
@router.post("/clusters/{cluster_id}/verify-latest")
def verify_latest_backup(
    cluster_id: str,
    verification_type: str = "integrity",
    db: Session = Depends(get_db)
):
    """Verify the latest successful backup for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(404, "Cluster not found")

    engine_lower = (cluster.engine or "").strip().lower()
    is_mysql = "mysql" in engine_lower or "mariadb" in engine_lower or "percona" in engine_lower
    if verification_type == "pitr_test" and is_mysql:
        raise HTTPException(
            400,
            "PITR test is only available for PostgreSQL. For MySQL/MariaDB/Percona use 'Restore Test' to verify backup restore."
        )

    # Find latest successful backup
    latest_backup = db.query(BackupRun).filter(
        BackupRun.cluster_id == cluster_id,
        BackupRun.status == "succeeded"
    ).order_by(BackupRun.completed_at.desc()).first()
    
    if not latest_backup:
        raise HTTPException(404, "No successful backups found for this cluster")
    
    # Check if already verified recently
    recent_verification = db.query(BackupVerification).filter(
        BackupVerification.backup_run_id == latest_backup.id,
        BackupVerification.status == "success",
        BackupVerification.verification_type == verification_type
    ).first()
    
    if recent_verification:
        return {
            "message": "Latest backup already verified",
            "verification_id": str(recent_verification.id),
            "status": "success",
        }
    
    # Create new verification
    verification = BackupVerification(
        id=str(uuid4()),
        backup_run_id=str(latest_backup.id),
        cluster_id=cluster_id,
        verification_type=verification_type,
        status="pending",
    )
    db.add(verification)
    
    job = Job(
        id=str(uuid4()),
        type="verify_backup",
        cluster_id=cluster_id,
        payload={
            "verification_id": str(verification.id),
            "backup_id": str(latest_backup.id),
            "verification_type": verification_type,
            "auto_cleanup": True,
        },
        status="queued",
    )
    db.add(job)
    db.commit()
    
    from ..celery_app import celery_app
    celery_app.send_task("tasks.backup_verification.verify_backup", args=[str(job.id)])
    
    return {
        "verification_id": str(verification.id),
        "job_id": str(job.id),
        "backup_id": str(latest_backup.id),
        "message": "Verification initiated for latest backup",
    }


# ============================================================================
# Verification Checks
# ============================================================================
VERIFICATION_CHECKS = {
    "integrity": [
        {"name": "checksum_valid", "description": "Backup file checksum is valid"},
        {"name": "archive_readable", "description": "Backup archive can be read"},
        {"name": "metadata_present", "description": "Backup metadata is present"},
        {"name": "files_complete", "description": "All expected files are present"},
    ],
    "restore_test": [
        {"name": "restore_completes", "description": "Restore operation completes without errors"},
        {"name": "database_starts", "description": "PostgreSQL service starts successfully"},
        {"name": "tables_accessible", "description": "Database tables are accessible"},
        {"name": "row_counts_match", "description": "Row counts match expected values"},
        {"name": "data_integrity", "description": "Sample data integrity check passes"},
    ],
    "pitr_test": [
        {"name": "wal_files_present", "description": "Required WAL files are available"},
        {"name": "recovery_target_reached", "description": "Recovery reaches target timestamp"},
        {"name": "data_consistent", "description": "Data is consistent at target point"},
        {"name": "no_data_loss", "description": "No unexpected data loss detected"},
    ],
}


@router.get("/check-definitions")
def get_check_definitions():
    """Get verification check definitions."""
    return {"checks": VERIFICATION_CHECKS}

