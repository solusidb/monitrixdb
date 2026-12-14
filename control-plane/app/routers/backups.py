import json
import os
import shutil
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Literal, Tuple

from fastapi import APIRouter, Depends, HTTPException, Body
from pydantic import BaseModel, Field
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import BackupPlan, BackupRun, Cluster, Job, Node, RestoreRun
from ..celery_app import celery_app
from ..services.schedule_utils import (
    CronExpressionError,
    compute_initial_schedule,
    compute_next_run,
    compute_next_runs,
    validate_cron_expression,
)
from .clusters import SSHConfig

router = APIRouter(prefix="/backups", tags=["backups"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _coerce_json(value: Any) -> Dict[str, Any]:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return {"raw": value}
    return {}


def _serialize_backup_run(row: BackupRun) -> Dict[str, Any]:
    metadata = _coerce_json(row.meta_data)
    return {
        "id": str(row.id),
        "cluster_id": str(row.cluster_id),
        "plan_id": str(row.plan_id) if row.plan_id else None,
        "status": row.status,
        "started_at": row.started_at,
        "completed_at": row.completed_at,
        "artifact_uri": row.artifact_uri,
        "size_bytes": row.size_bytes,
        "metadata": metadata,
    }


def _load_plan_settings(row: BackupPlan) -> Dict[str, Any]:
    try:
        return json.loads(row.encryption_policy or "{}")
    except json.JSONDecodeError:
        return {"raw": row.encryption_policy}


def _serialize_backup_plan(row: BackupPlan) -> Dict[str, Any]:
    settings = _load_plan_settings(row)
    upcoming_runs: List[str] = []
    try:
        sample_base = row.next_run_at or datetime.now(timezone.utc)
        upcoming = compute_next_runs(row.schedule, 3, from_time=sample_base)
        upcoming_runs = [value.isoformat() for value in upcoming]
    except CronExpressionError:
        upcoming_runs = []

    return {
        "id": str(row.id),
        "cluster_id": str(row.cluster_id),
        "schedule": row.schedule,
        "retention": row.retention,
        "settings": settings,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "enabled": bool(row.enabled),
        "next_run_at": row.next_run_at,
        "last_run_at": row.last_run_at,
        "last_success_at": row.last_success_at,
        "last_status": row.last_status,
        "last_error": row.last_error,
        "upcoming_runs": upcoming_runs,
    }


class BackupAdvancedSettings(BaseModel):
    compression_enabled: bool = True
    compression_level: int = Field(default=6, ge=0, le=9)
    retention_enabled: bool = True
    retention_days: int = Field(default=31, ge=1)
    encryption_enabled: bool = False


class BackupStorageSettings(BaseModel):
    location: Literal["controller", "node"] = "controller"
    directory: str = "/home/ubuntu/backups"
    subdirectory: Optional[str] = Field(default="BACKUP-%I")
    node_directory: Optional[str] = None  # Will be set based on engine
    
    class Config:
        extra = "allow"  # Allow extra fields for engine-specific settings


class BackupCreateRequest(BaseModel):
    method: str = "pg_basebackup"
    backup_host: Optional[str] = None
    databases: Optional[List[str]] = None
    include_all_databases: bool = True
    notes: Optional[str] = None
    advanced: BackupAdvancedSettings = Field(default_factory=BackupAdvancedSettings)
    storage: BackupStorageSettings = Field(default_factory=BackupStorageSettings)


class BackupScheduleRequest(BaseModel):
    name: Optional[str] = None
    schedule_cron: str = Field(..., description="Cron expression for when the backup should run")
    starts_at: Optional[datetime] = None
    method: str = "pg_basebackup"
    backup_host: Optional[str] = None
    databases: Optional[List[str]] = None
    include_all_databases: bool = True
    notes: Optional[str] = None
    advanced: BackupAdvancedSettings = Field(default_factory=BackupAdvancedSettings)
    storage: BackupStorageSettings = Field(default_factory=BackupStorageSettings)


class BackupPlanUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    schedule_cron: Optional[str] = None
    starts_at: Optional[datetime] = None
    name: Optional[str] = None
    method: Optional[str] = None
    backup_host: Optional[str] = None
    databases: Optional[List[str]] = None
    include_all_databases: Optional[bool] = None
    notes: Optional[str] = None
    advanced: Optional[BackupAdvancedSettings] = None
    storage: Optional[BackupStorageSettings] = None


class InstallPgBackrestRequest(BaseModel):
    backup_host: Optional[str] = None
    ssh_config: Optional[SSHConfig] = None
    storage_type: Optional[Literal["local", "s3", "gcs"]] = "local"
    install_on_all_nodes: bool = True


@router.get("")
def list_backups(db: Session = Depends(get_db)) -> Dict[str, Any]:
    rows = db.query(BackupRun).order_by(BackupRun.started_at.desc()).all()
    return {
        "items": [_serialize_backup_run(row) for row in rows],
        "count": len(rows),
    }


@router.get("/clusters/{cluster_id}/runs")
def list_cluster_backups(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    rows = (
        db.query(BackupRun)
        .filter(BackupRun.cluster_id == cluster_id)
        .order_by(BackupRun.started_at.desc())
        .all()
    )
    return {
        "cluster_id": cluster_id,
        "items": [_serialize_backup_run(row) for row in rows],
        "count": len(rows),
    }


@router.get("/clusters/{cluster_id}/summary")
def get_backup_summary(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    total_runs = db.query(func.count(BackupRun.id)).filter(BackupRun.cluster_id == cluster_id).scalar() or 0
    success_runs = (
        db.query(func.count(BackupRun.id))
        .filter(BackupRun.cluster_id == cluster_id, BackupRun.status == "succeeded")
        .scalar()
        or 0
    )
    failed_runs = (
        db.query(func.count(BackupRun.id))
        .filter(BackupRun.cluster_id == cluster_id, BackupRun.status == "failed")
        .scalar()
        or 0
    )

    last_success_at = (
        db.query(func.max(BackupRun.completed_at))
        .filter(BackupRun.cluster_id == cluster_id, BackupRun.status == "succeeded")
        .scalar()
    )
    last_failure_at = (
        db.query(func.max(BackupRun.completed_at))
        .filter(BackupRun.cluster_id == cluster_id, BackupRun.status == "failed")
        .scalar()
    )

    upcoming_runs: List[str] = []
    for plan in cluster.backup_plans or []:
        if not plan.enabled or not plan.next_run_at:
            continue
        upcoming_runs.append(plan.next_run_at.isoformat())

    return {
        "cluster_id": cluster_id,
        "total_runs": int(total_runs),
        "success_runs": int(success_runs),
        "failed_runs": int(failed_runs),
        "last_success_at": last_success_at,
        "last_failure_at": last_failure_at,
        "upcoming_scheduled_runs": sorted(upcoming_runs),
    }


@router.post("/clusters/{cluster_id}/backup-now")
def backup_now(
    cluster_id: str,
    payload: BackupCreateRequest = Body(default_factory=BackupCreateRequest),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    from ..services.tenant_license import organization_for_cluster, require_feature

    require_feature(organization_for_cluster(db, cluster_id), "backup")
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
        if cluster.status in ("deleting", "deleted"):
            raise HTTPException(
                status_code=409,
                detail=f"Cluster is currently '{cluster.status}' and cannot accept new backup jobs.",
            )

        # Log the backup request for debugging
        engine_lower = (cluster.engine or "").lower()
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
        is_mysql = engine_lower in ("mysql", "mariadb", "percona")
        is_mongodb = engine_lower in ("mongodb", "percona-mongodb") or "mongodb" in engine_lower
        is_clickhouse = engine_lower == "clickhouse"
        # Default method based on engine
        if is_mysql:
            method = payload.method or "mysqldump"
        elif is_redis:
            method = payload.method or "redis-rdb"
        elif is_mongodb:
            method = payload.method or "mongodump"
        elif is_clickhouse:
            method = payload.method or "clickhouse-native"
        else:
            method = payload.method or "pg_basebackup"
        
        print(f"📦 Backup request received:")
        print(f"   Cluster: {cluster.name} ({cluster_id})")
        print(f"   Engine: {cluster.engine}")
        print(f"   Method: {method}")
        print(f"   Is Redis: {is_redis}")

        job = Job(type="backup_run", cluster_id=cluster_id, status="queued", payload=payload.dict())
        db.add(job)
        db.commit()
        db.refresh(job)

        print(f"✅ Job created: {job.id}")
        
        # Send task to Celery
        try:
            task_result = celery_app.send_task("tasks.backup.run_backup", args=[job.id])
            print(f"✅ Celery task sent: {task_result.id}")
            print(f"   Task state: {task_result.state}")
        except Exception as celery_error:
            print(f"❌ Failed to send Celery task: {celery_error}")
            import traceback
            traceback.print_exc()
            # Update job status to failed
            job.status = "failed"
            job.error_message = f"Failed to queue Celery task: {str(celery_error)}"
            job.completed_at = datetime.utcnow()
            db.commit()
            raise HTTPException(status_code=500, detail=f"Failed to queue backup task: {str(celery_error)}")

        return {
            "job": {"id": job.id, "status": job.status},
            "submitted_at": datetime.utcnow(),
            "payload": payload.dict(),
            "celery_task_id": task_result.id,
        }
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error in backup_now endpoint: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Failed to create backup job: {str(e)}")


class RetentionPolicyRequest(BaseModel):
    retention_days: int = Field(default=31, ge=1)
    retention_count: Optional[int] = Field(default=None, ge=1)


def _cluster_retention(cluster: Cluster, db: Session) -> Dict[str, Any]:
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    policy = labels.get("retention_policy") if isinstance(labels.get("retention_policy"), dict) else {}
    plans = db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster.id).all()
    days = policy.get("retention_days")
    if days is None and plans:
        try:
            days = int(plans[0].retention or 31)
        except (TypeError, ValueError):
            days = 31
    return {
        "retention_days": int(days or 31),
        "retention_count": policy.get("retention_count"),
        "plan_count": len(plans),
    }


@router.get("/clusters/{cluster_id}/retention")
def get_cluster_retention(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    return {"retention_policy": _cluster_retention(cluster, db)}


@router.put("/clusters/{cluster_id}/retention")
def update_cluster_retention(
    cluster_id: str,
    request: RetentionPolicyRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    labels = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
    labels["retention_policy"] = {
        "retention_days": request.retention_days,
        "retention_count": request.retention_count,
    }
    cluster.labels = labels
    plans = db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster.id).all()
    for plan in plans:
        plan.retention = str(request.retention_days)
        settings = {}
        if hasattr(plan, "settings"):
            settings = _coerce_json(plan.settings)
        advanced = settings.get("advanced") if isinstance(settings.get("advanced"), dict) else {}
        advanced["retention_days"] = request.retention_days
        advanced["retention_enabled"] = True
        settings["advanced"] = advanced
        if hasattr(plan, "settings"):
            plan.settings = settings
    db.commit()
    return {"retention_policy": _cluster_retention(cluster, db)}


@router.post("/clusters/{cluster_id}/retention/apply")
def apply_cluster_retention(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    policy = _cluster_retention(cluster, db)
    cutoff = datetime.now(timezone.utc) - timedelta(days=policy["retention_days"])
    runs = (
        db.query(BackupRun)
        .filter(BackupRun.cluster_id == cluster.id)
        .order_by(BackupRun.completed_at.desc(), BackupRun.started_at.desc())
        .all()
    )
    to_delete = []
    kept = 0
    count_cap = int(policy["retention_count"]) if policy.get("retention_count") else None
    for run in runs:
        stamp = run.completed_at or run.started_at
        too_old = stamp is not None and stamp < cutoff
        over_count = count_cap is not None and kept >= count_cap
        if too_old or over_count:
            to_delete.append(run)
        else:
            kept += 1
    deleted = 0
    for run in to_delete:
        uri = run.artifact_uri or ""
        if uri.startswith("file://") and uri[7:].startswith("/"):
            path = uri[7:]
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.isfile(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
        db.delete(run)
        deleted += 1
    db.commit()
    return {
        "deleted_count": deleted,
        "retention_days": policy["retention_days"],
        "retention_count": policy.get("retention_count"),
    }


@router.get("/clusters/{cluster_id}/plans")
def list_backup_plans(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    plans = (
        db.query(BackupPlan)
        .filter(BackupPlan.cluster_id == cluster_id)
        .order_by(BackupPlan.created_at.desc())
        .all()
    )
    return {
        "cluster_id": cluster_id,
        "items": [_serialize_backup_plan(plan) for plan in plans],
        "count": len(plans),
    }


@router.post("/clusters/{cluster_id}/plans")
def create_backup_plan(
    cluster_id: str,
    request: BackupScheduleRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    from ..services.tenant_license import organization_for_cluster, require_feature

    require_feature(organization_for_cluster(db, cluster_id), "backup")
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    try:
        validate_cron_expression(request.schedule_cron)
    except CronExpressionError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid cron expression: {exc}") from exc

    settings = {
        "name": request.name,
        "method": request.method,
        "backup_host": request.backup_host,
        "databases": request.databases,
        "include_all_databases": request.include_all_databases,
        "notes": request.notes,
        "advanced": request.advanced.dict(),
        "storage": request.storage.dict(),
        "starts_at": request.starts_at.isoformat() if request.starts_at else None,
    }

    next_run_at = compute_initial_schedule(
        request.schedule_cron,
        starts_at=request.starts_at,
    )

    plan = BackupPlan(
        cluster_id=cluster_id,
        schedule=request.schedule_cron,
        retention=str(request.advanced.retention_days),
        encryption_policy=json.dumps(settings),
        enabled=True,
        next_run_at=next_run_at,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)

    return _serialize_backup_plan(plan)


@router.delete("/plans/{plan_id}")
def delete_backup_plan(plan_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    plan = db.query(BackupPlan).filter(BackupPlan.id == plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Backup plan not found")

    db.delete(plan)
    db.commit()
    return {"deleted": plan_id}


@router.patch("/plans/{plan_id}")
def update_backup_plan(
    plan_id: str,
    request: BackupPlanUpdateRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    plan = db.query(BackupPlan).filter(BackupPlan.id == plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Backup plan not found")

    if request.schedule_cron:
        try:
            validate_cron_expression(request.schedule_cron)
        except CronExpressionError as exc:
            raise HTTPException(status_code=422, detail=f"Invalid cron expression: {exc}") from exc
        plan.schedule = request.schedule_cron

    settings = _load_plan_settings(plan)

    if request.name is not None:
        settings["name"] = request.name
    if request.method is not None:
        settings["method"] = request.method
    if request.backup_host is not None:
        settings["backup_host"] = request.backup_host
    if request.databases is not None:
        settings["databases"] = request.databases
    if request.include_all_databases is not None:
        settings["include_all_databases"] = request.include_all_databases
    if request.notes is not None:
        settings["notes"] = request.notes
    if request.advanced is not None:
        advanced_dict = request.advanced.dict()
        settings["advanced"] = advanced_dict
        plan.retention = str(advanced_dict.get("retention_days", plan.retention))
    if request.storage is not None:
        settings["storage"] = request.storage.dict()
    if request.starts_at is not None:
        settings["starts_at"] = request.starts_at.isoformat()

    now_utc = datetime.now(timezone.utc)

    if request.enabled is not None:
        plan.enabled = request.enabled
        if not plan.enabled:
            plan.next_run_at = None

    if plan.enabled:
        # Determine baseline for next run computation
        baseline = request.starts_at or plan.next_run_at or now_utc
        if request.starts_at:
            next_run = compute_initial_schedule(plan.schedule, starts_at=request.starts_at)
        else:
            next_run = compute_next_run(plan.schedule, from_time=baseline)
        plan.next_run_at = next_run
        plan.last_error = None if plan.last_status == "error" else plan.last_error

    plan.encryption_policy = json.dumps(settings)
    plan.updated_at = now_utc
    db.commit()
    db.refresh(plan)
    return _serialize_backup_plan(plan)


@router.post("/plans/{plan_id}/run-now")
def run_plan_now(
    plan_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    plan = db.query(BackupPlan).filter(BackupPlan.id == plan_id).one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail="Backup plan not found")

    cluster = db.query(Cluster).filter(Cluster.id == plan.cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found for plan")

    settings = _load_plan_settings(plan)
    payload = dict(settings)
    payload["plan_id"] = str(plan.id)
    payload["schedule_name"] = settings.get("name")

    now_utc = datetime.now(timezone.utc)

    job = Job(type="backup_run", cluster_id=plan.cluster_id, status="queued", payload=payload)
    db.add(job)

    plan.last_status = "queued"
    plan.last_error = None
    plan.last_run_at = now_utc
    if plan.enabled:
        try:
            plan.next_run_at = compute_next_run(plan.schedule, from_time=now_utc)
        except CronExpressionError as exc:
            plan.enabled = False
            plan.next_run_at = None
            plan.last_status = "error"
            plan.last_error = f"Invalid cron expression: {exc}"
    plan.updated_at = now_utc

    db.commit()

    celery_app.send_task("tasks.backup.run_backup", args=[job.id])

    db.refresh(plan)
    return {
        "job": {"id": job.id, "status": job.status},
        "plan": _serialize_backup_plan(plan),
    }


def _split_host_and_port(value: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    if not value:
        return None, None
    value = value.strip()
    if not value:
        return None, None
    if ":" in value:
        host, port_str = value.rsplit(":", 1)
        host = host.strip() or None
        try:
            port = int(port_str)
        except (TypeError, ValueError):
            port = None
        return host, port
    return value, None


def _discover_cluster_ssh_config(cluster: Cluster, db: Session) -> Dict[str, Any]:
    if isinstance(cluster.labels, dict):
        label_config = cluster.labels.get("ssh_config")
        if isinstance(label_config, dict):
            return label_config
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
            return config

    provision_job = (
        db.query(Job)
        .filter(Job.cluster_id == cluster.id, Job.type == "provision_cluster")
        .order_by(Job.started_at.desc().nullslast())
        .first()
    )
    if provision_job and isinstance(provision_job.payload, dict):
        payload_config = provision_job.payload.get("ssh_config")
        if isinstance(payload_config, dict):
            config = dict(payload_config)
            if "port" in config:
                try:
                    config["port"] = int(config["port"])
                except (TypeError, ValueError):
                    config.pop("port", None)
            return config

    return {}


def _collect_install_hosts(cluster: Cluster, backup_host: Optional[str], install_on_all_nodes: bool) -> List[str]:
    host, _ = _split_host_and_port(backup_host)
    hosts: List[str] = []
    if host:
        hosts.append(host)

    if install_on_all_nodes:
        node_records: List[Node] = list(cluster.nodes or [])
        for node in node_records:
            node_host = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if node_host and node_host not in hosts:
                hosts.append(node_host)

    if not hosts:
        fallback_host = None
        endpoints = cluster.endpoints
        if endpoints:
            if isinstance(endpoints, str):
                try:
                    import json
                    endpoints = json.loads(endpoints)
                except (json.JSONDecodeError, TypeError):
                    fallback_host, _ = _split_host_and_port(endpoints)
            if isinstance(endpoints, dict):
                for key in ("read_write", "primary", "write", "rw"):
                    value = endpoints.get(key)
                    fallback_host, _ = _split_host_and_port(value)
                    if fallback_host:
                        break
        if fallback_host and fallback_host not in hosts:
            hosts.append(fallback_host)

    return hosts


@router.post("/clusters/{cluster_id}/pgbackrest/install")
def install_pgbackrest(
    cluster_id: str,
    req: InstallPgBackrestRequest = Body(default_factory=InstallPgBackrestRequest),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")

    if "postgres" not in (cluster.engine or "").lower():
        raise HTTPException(
            status_code=400,
            detail="pgBackRest installation is supported only for PostgreSQL clusters.",
        )

    ssh_config = req.ssh_config.dict() if req.ssh_config else _discover_cluster_ssh_config(cluster, db)
    if not ssh_config:
        raise HTTPException(
            status_code=400,
            detail="SSH configuration is required to install pgBackRest. Provide ssh_config or ensure cluster labels include SSH details.",
        )

    hosts = _collect_install_hosts(cluster, req.backup_host, req.install_on_all_nodes)
    if not hosts:
        raise HTTPException(
            status_code=400,
            detail="Unable to determine target hosts for pgBackRest installation.",
        )

    payload = {
        "backup_host": req.backup_host,
        "hosts": hosts,
        "ssh_config": ssh_config,
        "backup_storage_type": req.storage_type or "local",
    }

    job = Job(type="install_pgbackrest", cluster_id=cluster_id, status="queued", payload=payload)
    db.add(job)
    db.commit()

    celery_app.send_task("tasks.backup.install_pgbackrest", args=[job.id])

    return {
        "job": {"id": job.id, "status": job.status},
        "submitted_at": datetime.utcnow(),
        "payload": payload,
    }


@router.post("/clusters/{cluster_id}/restore")
def restore_cluster(cluster_id: str, target_timestamp: Optional[str] = None, source_run_id: Optional[str] = None, db: Session = Depends(get_db)) -> Dict:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    if cluster.status in ("deleting", "deleted"):
        raise HTTPException(
            status_code=409,
            detail=f"Cluster is currently '{cluster.status}' and cannot accept restore jobs.",
        )

    job = Job(
        type="restore_run",
        cluster_id=cluster_id,
        status="queued",
        payload={
            "target_timestamp": target_timestamp,
            "source_run_id": source_run_id,
            "backup_run_id": source_run_id,
        },
    )
    db.add(job)
    db.commit()

    celery_app.send_task("tasks.restore.run_restore", args=[job.id])

    return {"job": {"id": job.id, "status": job.status}}
