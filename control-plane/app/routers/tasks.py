from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import cast, func, or_
from sqlalchemy.orm import Session
from sqlalchemy.types import String

from ..database import SessionLocal
from ..models import Job, Cluster
from ..services import tenancy as tenancy_svc

router = APIRouter(prefix="/tasks", tags=["tasks"])


JOB_TYPE_LABELS: Dict[str, str] = {
    "provision_cluster": "Provision Cluster",
    "delete_cluster": "Delete Cluster",
    "repair_cluster": "Repair Cluster",
    "add_replica_nodes": "Add Replica Nodes",
    "add_galera_nodes": "Add Galera Node(s)",
    "backup_run": "Run Backup",
    "logical_sql_backup": "SQL Backup",
    "cloud_snapshot": "Create Snapshot",
    "cloud_snapshot_delete": "Delete Snapshot",
    "cloud_snapshot_copy": "Copy Snapshot",
    "cloud_backup_settings": "Backup Settings",
    "cloud_restore": "Restore Cluster",
    "cloud_stop": "Stop Cluster",
    "cloud_start": "Start Cluster",
    "cloud_failover": "Failover",
    "restore_run": "Restore Run",
    "install_pgbackrest": "Install pgBackRest",
    "change_plan": "Change Plan",
    "upgrade": "Upgrade Cluster",
    "upgrade_rollback": "Rollback Upgrade",
    "failover": "Failover",
    "failover_rollback": "Rollback Failover",
    "timescaledb_enable": "Enable TimescaleDB",
    "timescaledb_disable": "Disable TimescaleDB",
}

JOB_TYPE_CATEGORY: Dict[str, str] = {
    "provision_cluster": "Cluster Lifecycle",
    "delete_cluster": "Cluster Lifecycle",
    "repair_cluster": "Maintenance",
    "add_replica_nodes": "Scaling",
    "add_galera_nodes": "Scaling",
    "backup_run": "Backup & Recovery",
    "logical_sql_backup": "Backup & Recovery",
    "cloud_snapshot": "Backup & Recovery",
    "cloud_snapshot_delete": "Backup & Recovery",
    "cloud_snapshot_copy": "Backup & Recovery",
    "cloud_backup_settings": "Backup & Recovery",
    "cloud_restore": "Backup & Recovery",
    "cloud_stop": "Cluster Lifecycle",
    "cloud_start": "Cluster Lifecycle",
    "cloud_failover": "Failover",
    "restore_run": "Backup & Recovery",
    "install_pgbackrest": "Backup & Recovery",
    "change_plan": "Change Management",
    "upgrade": "Maintenance",
    "upgrade_rollback": "Maintenance",
    "failover": "Failover",
    "failover_rollback": "Failover",
}

NODE_ACTION_LABELS: Dict[str, str] = {
    "remove_node": "Remove Node",
    "restart_node": "Restart Node",
    "schedule_maintenance": "Schedule Maintenance",
    "start_node": "Start Node",
    "stop_node": "Stop Node",
    "reboot_host": "Reboot Host",
}

STATUS_ALIASES: Dict[str, str] = {
    "completed": "succeeded",
    "success": "succeeded",
    "errored": "failed",
    "error": "failed",
    "failed": "failed",
    "in_progress": "running",
    "processing": "running",
    "pending": "queued",
    "waiting": "queued",
    "canceled": "cancelled",
}

SENSITIVE_KEYS = {
    "password", "pass", "passwd", "secret", "token", "key", "credential", "private_key",
    "db_password", "sudo_password", "replication_password", "redis_password",
    "ssh_password", "ssh_sudo_password", "api_key",
}


class JobTimelineEvent(BaseModel):
    label: str
    status: str
    timestamp: Optional[datetime]
    description: Optional[str] = None


class JobListItem(BaseModel):
    id: str
    type: str
    label: str
    category: str
    cluster_id: Optional[str] = None
    cluster_name: Optional[str] = None
    status: str
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[float] = None
    target: Optional[str] = None
    target_details: Dict[str, Any] = Field(default_factory=dict)
    summary: Optional[str] = None
    error_message: Optional[str] = None
    logs_uri: Optional[str] = None
    payload: Optional[Any] = None


class TypeCount(BaseModel):
    type: str
    label: str
    category: str
    count: int


class CategoryCount(BaseModel):
    category: str
    count: int


class JobSummary(BaseModel):
    total: int
    status_counts: Dict[str, int] = Field(default_factory=dict)
    category_counts: List[CategoryCount] = Field(default_factory=list)
    type_counts: List[TypeCount] = Field(default_factory=list)
    running_jobs: List[JobListItem] = Field(default_factory=list)
    recent_failures: List[JobListItem] = Field(default_factory=list)
    last_updated: datetime


class JobListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: List[JobListItem]
    summary: JobSummary


class JobDetailResponse(JobListItem):
    timeline: List[JobTimelineEvent] = Field(default_factory=list)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sanitize_payload(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: Dict[str, Any] = {}
        for key, item in value.items():
            key_lower = key.lower() if isinstance(key, str) else key
            if isinstance(key_lower, str) and (
                key_lower in SENSITIVE_KEYS
                or "password" in key_lower
                or key_lower in ("secret", "token", "key", "credential", "private_key")
            ):
                sanitized[key] = "********"
            else:
                sanitized[key] = _sanitize_payload(item)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_payload(item) for item in value]
    return value


def _ensure_aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _normalize_status(status: Optional[str]) -> str:
    if not status:
        return "unknown"
    status_lower = status.lower()
    return STATUS_ALIASES.get(status_lower, status_lower)


def _resolve_job_label(job_type: Optional[str]) -> Tuple[str, str]:
    if not job_type:
        return "Task", "General"
    job_type_lower = job_type.lower()
    if job_type_lower.startswith("node_action:"):
        action = job_type_lower.split(":", 1)[1]
        action_label = NODE_ACTION_LABELS.get(action, action.replace("_", " ").title())
        if action in ("remove_node",):
            return f"Node Action · {action_label}", "Scaling"
        return f"Node Action · {action_label}", "Node Action"
    label = JOB_TYPE_LABELS.get(job_type_lower, job_type.replace("_", " ").title())
    category = JOB_TYPE_CATEGORY.get(job_type_lower, "General")
    return label, category


def _build_job_summary(
    job_type: Optional[str],
    payload: Dict[str, Any],
    metadata: Dict[str, Any],
    cluster_name: Optional[str],
) -> Optional[str]:
    if not job_type:
        return None
    job_type_lower = job_type.lower()

    if job_type_lower.startswith("node_action:"):
        action = metadata.get("action") or job_type_lower.split(":", 1)[1]
        action_label = NODE_ACTION_LABELS.get(action, action.replace("_", " ").title())
        target = metadata.get("node_hostname") or metadata.get("node_ip")
        return f"{action_label}{f' on {target}' if target else ''}"

    if job_type_lower == "provision_cluster":
        name = payload.get("name") or cluster_name
        return f"Provision cluster {name}" if name else "Provision cluster"

    if job_type_lower == "delete_cluster":
        name = cluster_name or payload.get("cluster_name")
        return f"Delete cluster {name}" if name else "Delete cluster"

    if job_type_lower == "repair_cluster":
        scope = payload.get("scope") or cluster_name
        return f"Repair cluster {scope}" if scope else "Repair cluster"

    if job_type_lower == "add_replica_nodes":
        nodes = payload.get("nodes") or []
        count = len(nodes) if isinstance(nodes, list) else 1
        return f"Add {count} replica node{'s' if count != 1 else ''}"

    if job_type_lower == "backup_run":
        method = payload.get("method") or payload.get("advanced", {}).get("method") or "pg_basebackup"
        return f"Run backup ({method})"

    if job_type_lower == "restore_run":
        target_ts = payload.get("target_timestamp")
        if target_ts:
            return f"Restore to {target_ts}"
        return "Restore from backup"

    if job_type_lower == "install_pgbackrest":
        return "Install pgBackRest components"

    if job_type_lower == "change_plan":
        title = payload.get("title") or "Change plan"
        return f"Change plan · {title}"

    return None


def _resolve_target(
    job_type: Optional[str],
    payload: Dict[str, Any],
    metadata: Dict[str, Any],
) -> Tuple[Optional[str], Dict[str, Any]]:
    job_type_lower = (job_type or "").lower()
    details: Dict[str, Any] = {}

    if metadata:
        for key in ("node_hostname", "node_ip", "node_role", "action"):
            if key in metadata and metadata[key] is not None:
                details[key] = metadata[key]

    if job_type_lower.startswith("node_action:"):
        target = metadata.get("node_hostname") or metadata.get("node_ip")
        return target, details

    if job_type_lower in {"backup_run", "restore_run"}:
        backup_host = payload.get("backup_host") or payload.get("storage", {}).get("location")
        if backup_host:
            details["backup_host"] = backup_host
        return backup_host, details

    if job_type_lower == "add_replica_nodes":
        nodes = payload.get("nodes")
        if isinstance(nodes, list) and nodes:
            first_node = nodes[0]
            if isinstance(first_node, dict):
                details["replica_ip"] = first_node.get("ip")
                details["replica_hostname"] = first_node.get("hostname")
                target = first_node.get("hostname") or first_node.get("ip")
                return target, details
        return None, details

    return None, details


def _serialize_job(job: Job, cluster_name: Optional[str], now: datetime) -> JobListItem:
    payload_raw = job.payload if isinstance(job.payload, dict) else {}
    metadata_raw = _ensure_dict(payload_raw.get("metadata"))

    sanitized_payload = _sanitize_payload(payload_raw)
    sanitized_metadata = _sanitize_payload(metadata_raw)
    if isinstance(sanitized_payload, dict):
        sanitized_payload["metadata"] = sanitized_metadata

    label, category = _resolve_job_label(job.type)
    summary = _build_job_summary(job.type, payload_raw, metadata_raw, cluster_name)
    target, target_details_raw = _resolve_target(job.type, payload_raw, metadata_raw)
    target_details = _sanitize_payload(target_details_raw)

    created_at = _ensure_aware(job.created_at)
    started_at = _ensure_aware(job.started_at)
    completed_at = _ensure_aware(job.completed_at)

    duration_seconds: Optional[float] = None
    if started_at:
        end_time = completed_at or now
        duration_seconds = max(0.0, (end_time - started_at).total_seconds())
    elif created_at:
        end_time = completed_at or now
        duration_seconds = max(0.0, (end_time - created_at).total_seconds())

    logs_uri = job.logs_uri or f"/tasks/{job.id}/logs"

    return JobListItem(
        id=str(job.id),
        type=job.type,
        label=label,
        category=category,
        cluster_id=str(job.cluster_id) if job.cluster_id else None,
        cluster_name=cluster_name,
        status=_normalize_status(job.status),
        created_at=created_at,
        started_at=started_at,
        completed_at=completed_at,
        duration_seconds=duration_seconds,
        target=target,
        target_details=target_details if isinstance(target_details, dict) else {},
        summary=summary,
        error_message=job.error_message,
        logs_uri=logs_uri,
        payload=sanitized_payload,
    )


def _expanded_status_filters(status_values: List[str]) -> List[str]:
    expanded: List[str] = []
    for value in status_values:
        expanded.append(value)
        expanded.extend([alias for alias, canonical in STATUS_ALIASES.items() if canonical == value])
    return list({status for status in expanded if status})


@router.get("", response_model=JobListResponse)
def list_tasks(
    request: Request,
    cluster_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None, description="Filter by job status (comma-separated)."),
    type_filter: Optional[str] = Query(None, alias="type", description="Filter by job type or category (use category:NAME)."),
    search: Optional[str] = Query(None, description="Search by job id, type, status, or cluster name."),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> JobListResponse:
    now = datetime.now(timezone.utc)
    org_id = tenancy_svc.resolve_active_organization_id(request, db)

    base_filters: List[Any] = []
    status_filters: List[Any] = []
    type_filters: List[Any] = []

    if cluster_id:
        if org_id:
            cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
            if not cluster or not tenancy_svc.cluster_in_organization(db, cluster, org_id):
                return JobListResponse(
                    total=0, limit=limit, offset=offset, items=[],
                    summary=JobSummary(
                        total=0, status_counts={}, category_counts=[], type_counts=[],
                        running_jobs=[], recent_failures=[], last_updated=now,
                    ),
                )
        base_filters.append(Job.cluster_id == cluster_id)

    search_value = (search or "").strip()
    if search_value:
        pattern = f"%{search_value.lower()}%"
        base_filters.append(
            or_(
                func.lower(Job.type).like(pattern),
                func.lower(Job.status).like(pattern),
                func.lower(cast(Job.id, String)).like(pattern),
                func.lower(Cluster.name).like(pattern),
            )
        )

    status_values: List[str] = []
    if status:
        status_values = [token.strip().lower() for token in status.split(",") if token.strip()]
    if status_values:
        expanded_statuses = _expanded_status_filters(status_values)
        status_filters.append(func.lower(Job.status).in_(expanded_statuses))

    category_filter: Optional[str] = None
    type_values: List[str] = []
    if type_filter:
        raw = type_filter.strip()
        if raw.lower().startswith("category:"):
            category_filter = raw.split(":", 1)[1].strip().lower()
        else:
            type_values.append(raw.lower())

    if category_filter:
        if category_filter == "node action":
            type_filters.append(func.lower(Job.type).like("node_action:%"))
        else:
            matching_types = [
                job_type
                for job_type, category in JOB_TYPE_CATEGORY.items()
                if category.lower() == category_filter
            ]
            if matching_types:
                type_match = func.lower(Job.type).in_([mt.lower() for mt in matching_types])
                if category_filter == "scaling":
                    type_match = or_(type_match, func.lower(Job.type) == "node_action:remove_node")
                type_filters.append(type_match)
            else:
                # No matching types, force empty result
                type_filters.append(func.lower(Job.type) == "__no_match__")
    if type_values:
        type_filters.append(func.lower(Job.type).in_(type_values))

    filters = base_filters + status_filters + type_filters

    base_query = (
        db.query(Job, Cluster.name.label("cluster_name"))
        .outerjoin(Cluster, Cluster.id == Job.cluster_id)
    )
    base_query = tenancy_svc.filter_jobs_by_org(base_query, db, org_id)

    filtered_query = base_query.filter(*filters) if filters else base_query
    total = filtered_query.order_by(None).count()

    rows = (
        filtered_query
        .order_by(
            Job.created_at.desc().nullslast(),
            Job.started_at.desc().nullslast(),
            Job.completed_at.desc().nullslast(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )

    items = [_serialize_job(job, cluster_name, now) for job, cluster_name in rows]

    status_counts_q = (
        db.query(Job.status, func.count(Job.id))
        .outerjoin(Cluster, Cluster.id == Job.cluster_id)
    )
    status_counts_q = tenancy_svc.filter_jobs_by_org(status_counts_q, db, org_id)
    status_counts_result = (
        status_counts_q.filter(*filters).group_by(Job.status).all()
        if filters else status_counts_q.group_by(Job.status).all()
    )

    status_counts: Dict[str, int] = {}
    for status_value, count in status_counts_result:
        normalized = _normalize_status(status_value)
        status_counts[normalized] = status_counts.get(normalized, 0) + count

    type_counts_q = (
        db.query(Job.type, func.count(Job.id))
        .outerjoin(Cluster, Cluster.id == Job.cluster_id)
    )
    type_counts_q = tenancy_svc.filter_jobs_by_org(type_counts_q, db, org_id)
    type_counts_result = (
        (type_counts_q.filter(*filters) if filters else type_counts_q)
        .group_by(Job.type)
        .order_by(func.count(Job.id).desc())
        .limit(15)
        .all()
    )

    type_counts: List[TypeCount] = []
    category_totals: Dict[str, int] = {}
    for job_type_value, count in type_counts_result:
        label, category = _resolve_job_label(job_type_value)
        type_counts.append(
            TypeCount(
                type=job_type_value,
                label=label,
                category=category,
                count=count,
            )
        )
        category_totals[category] = category_totals.get(category, 0) + count

    category_counts = [
        CategoryCount(category=category, count=count)
        for category, count in sorted(category_totals.items(), key=lambda item: item[1], reverse=True)
    ]

    running_filters = base_filters + type_filters
    running_statuses = ["running", "in_progress"]
    running_rows = (
        base_query
        .filter(*running_filters, func.lower(Job.status).in_(running_statuses))
        .order_by(Job.started_at.desc().nullslast(), Job.created_at.desc().nullslast())
        .limit(5)
        .all()
    )
    running_jobs = [_serialize_job(job, cluster_name, now) for job, cluster_name in running_rows]

    failure_statuses = ["failed", "errored", "error"]
    failure_rows = (
        base_query
        .filter(*running_filters, func.lower(Job.status).in_(failure_statuses))
        .order_by(Job.completed_at.desc().nullslast(), Job.created_at.desc().nullslast())
        .limit(5)
        .all()
    )
    recent_failures = [_serialize_job(job, cluster_name, now) for job, cluster_name in failure_rows]

    summary = JobSummary(
        total=total,
        status_counts=status_counts,
        category_counts=category_counts,
        type_counts=type_counts,
        running_jobs=running_jobs,
        recent_failures=recent_failures,
        last_updated=now,
    )

    return JobListResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=items,
        summary=summary,
    )


@router.get("/{task_id}", response_model=JobDetailResponse)
def get_task(task_id: str, request: Request, db: Session = Depends(get_db)) -> JobDetailResponse:
    result = (
        db.query(Job, Cluster.name.label("cluster_name"))
        .outerjoin(Cluster, Cluster.id == Job.cluster_id)
        .filter(Job.id == task_id)
        .one_or_none()
    )
    if not result:
        raise HTTPException(status_code=404, detail="Task not found")

    job, cluster_name = result
    tenancy_svc.require_job_org_access(request, db, job)
    now = datetime.now(timezone.utc)
    serialized = _serialize_job(job, cluster_name, now)

    timeline: List[JobTimelineEvent] = []
    if serialized.created_at:
        timeline.append(
            JobTimelineEvent(
                label="Queued",
                status="queued",
                timestamp=serialized.created_at,
                description="Job enqueued",
            )
        )
    if serialized.started_at:
        timeline.append(
            JobTimelineEvent(
                label="Started",
                status="running",
                timestamp=serialized.started_at,
            )
        )
    if serialized.completed_at:
        final_status = serialized.status
        label = "Succeeded" if final_status == "succeeded" else "Completed"
        if final_status in {"failed", "errored"}:
            label = "Failed"
        timeline.append(
            JobTimelineEvent(
                label=label,
                status=final_status,
                timestamp=serialized.completed_at,
                description=serialized.error_message,
            )
        )

    return JobDetailResponse(**serialized.dict(), timeline=timeline)


@router.get("/{task_id}/logs")
def get_task_logs(
    task_id: str,
    request: Request,
    tail: Optional[int] = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """
    Stream task execution logs with optional tail and offset parameters.
    """
    row = db.query(Job).filter(Job.id == task_id).one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    tenancy_svc.require_job_org_access(request, db, row)
    
    default_log_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs")
    log_dir = os.getenv("JOB_LOGS_DIR", default_log_dir)
    log_file_path = os.path.join(log_dir, f"job_{task_id}.log")
    
    if os.path.exists(log_file_path):
        try:
            with open(log_file_path, "r", encoding="utf-8") as handle:
                all_lines = handle.readlines()
                total_lines = len(all_lines)
                
                if tail:
                    logs = "".join(all_lines[-tail:])
                    actual_offset = max(0, total_lines - tail)
                elif offset > 0:
                    logs = "".join(all_lines[offset:])
                    actual_offset = offset
                else:
                    logs = "".join(all_lines)
                    actual_offset = 0
                
                # Split logs into array of lines for easier frontend consumption
                log_lines = logs.split('\n') if logs else []
                # Filter out empty lines but keep structure
                log_lines = [line for line in log_lines if line.strip() or line == '']
                
                return {
                    "task_id": task_id,
                    "status": row.status,
                    "logs": log_lines,  # Return as array
                    "log_file": log_file_path,
                    "total_lines": total_lines,
                    "offset": actual_offset,
                    "next_offset": actual_offset + len(log_lines),
                    "has_more": actual_offset + len(log_lines) < total_lines,
                }
        except Exception as exc:  # pragma: no cover - defensive path
            return {
                "task_id": task_id,
                "status": row.status,
                "error": f"Failed to read log file: {exc}",
                "log_file": log_file_path,
            }

    error_info: List[str] = [
        f"Log file not found at: {log_file_path}",
        "",
    ]

    if row.error_message:
        error_info.append(f"Error message: {row.error_message}")
    else:
        error_info.append("No error message available")

    error_info.extend(
        [
            "",
            f"Job Status: {row.status}",
        ]
    )
    if row.started_at:
        error_info.append(f"Started at: {row.started_at}")
    if row.completed_at:
        error_info.append(f"Completed at: {row.completed_at}")

    if row.status == "failed" and not row.error_message:
        error_info.extend(
            [
                "",
                "⚠️  Task may have failed before log file was created.",
                "This could indicate:",
                "  - Task was not executed by Celery worker",
                "  - Task failed during initialization",
                "  - Database connection issue",
            ]
        )

    # Return error info as array of lines for consistency
    return {
        "task_id": task_id,
        "status": row.status,
        "logs": error_info,  # Return as array
        "log_file": None,
        "error_message": row.error_message,
        "total_lines": 0,
        "offset": 0,
        "next_offset": 0,
        "has_more": False,
    }

