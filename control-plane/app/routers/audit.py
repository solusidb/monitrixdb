"""
Audit Logging Router
Provides endpoints for viewing, exporting, and retaining audit logs
"""
import csv
import io
import os
from datetime import datetime
from typing import Dict, Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import desc

from ..database import SessionLocal
from ..models import AuditLog
from ..services import tenancy as tenancy_svc

router = APIRouter(prefix="/audit", tags=["audit"])

AUDIT_EXPORT_MAX_ROWS = int(os.getenv("AUDIT_EXPORT_MAX_ROWS", "100000"))
AUDIT_RETENTION_DAYS = int(os.getenv("AUDIT_RETENTION_DAYS", "90"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _serialize_log(log: AuditLog) -> Dict[str, Any]:
    return {
        "id": str(log.id),
        "action": log.action,
        "user_id": log.user_id,
        "user_email": log.user_email,
        "username": log.username,
        "ip_address": log.ip_address,
        "method": log.method,
        "path": log.path,
        "status": log.status,
        "status_code": log.details.get("status_code") if isinstance(log.details, dict) else None,
        "details": log.details,
        "error_message": log.error_message,
        "timestamp": log.timestamp.isoformat() if log.timestamp else None,
    }


def _scoped_audit_query(request: Request, db: Session):
    org_id = tenancy_svc.resolve_active_organization_id(request, db)
    query = db.query(AuditLog)
    return tenancy_svc.filter_audit_logs_by_org(query, db, org_id), org_id


@router.get("/logs")
def get_audit_logs(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    action: Optional[str] = None,
    status: Optional[str] = None,
    user_id: Optional[str] = None,
    date_from: Optional[str] = Query(None, description="Start date (ISO format: YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)"),
    date_to: Optional[str] = Query(None, description="End date (ISO format: YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get audit logs with filtering."""
    query, _org_id = _scoped_audit_query(request, db)

    if action:
        query = query.filter(AuditLog.action == action)
    if status:
        query = query.filter(AuditLog.status == status)
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)

    if date_from:
        try:
            if 'T' in date_from:
                date_from_dt = datetime.fromisoformat(date_from.replace('Z', '+00:00'))
            else:
                date_from_dt = datetime.fromisoformat(f"{date_from}T00:00:00")
            query = query.filter(AuditLog.timestamp >= date_from_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid date_from format: {date_from}. Use ISO format (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)")

    if date_to:
        try:
            if 'T' in date_to:
                date_to_dt = datetime.fromisoformat(date_to.replace('Z', '+00:00'))
            else:
                date_to_dt = datetime.fromisoformat(f"{date_to}T23:59:59")
            query = query.filter(AuditLog.timestamp <= date_to_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid date_to format: {date_to}. Use ISO format (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)")

    total = query.count()
    logs = query.order_by(desc(AuditLog.timestamp)).offset(offset).limit(limit).all()

    return {
        "logs": [_serialize_log(log) for log in logs],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/logs/{log_id}")
def get_audit_log(log_id: str, request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Get a specific audit log entry."""
    query, _org_id = _scoped_audit_query(request, db)
    log = query.filter(AuditLog.id == log_id).first()
    if not log:
        raise HTTPException(status_code=404, detail="Audit log not found")

    return {
        **_serialize_log(log),
        "user_agent": log.user_agent,
    }


@router.get("/stats")
def get_audit_stats(request: Request, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Get audit log statistics."""
    from sqlalchemy import func

    query, _org_id = _scoped_audit_query(request, db)
    total = query.count()
    by_status = {}
    by_action = {}

    for status_val in ["success", "failure", "error"]:
        count = query.filter(AuditLog.status == status_val).count()
        if count > 0:
            by_status[status_val] = count

    action_counts = (
        query.with_entities(AuditLog.action, func.count(AuditLog.id).label("count"))
        .group_by(AuditLog.action)
        .order_by(desc("count"))
        .limit(10)
        .all()
    )

    for action, count in action_counts:
        by_action[action] = count

    return {
        "total": total,
        "by_status": by_status,
        "by_action": by_action,
    }


@router.get("/my-activity")
def get_my_activity(
    request: Request,
    user_id: str = Query(..., description="User ID"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Get audit logs for a specific user."""
    query, _org_id = _scoped_audit_query(request, db)
    query = query.filter(AuditLog.user_id == user_id)

    total = query.count()
    logs = query.order_by(desc(AuditLog.timestamp)).offset(offset).limit(limit).all()

    return {
        "user_id": user_id,
        "logs": [
            {
                "id": str(log.id),
                "action": log.action,
                "method": log.method,
                "path": log.path,
                "status": log.status,
                "status_code": log.details.get("status_code") if isinstance(log.details, dict) else None,
                "timestamp": log.timestamp.isoformat() if log.timestamp else None,
            }
            for log in logs
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def _parse_audit_date(value: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    if not value:
        return None
    try:
        if "T" in value:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        suffix = "T23:59:59" if end_of_day else "T00:00:00"
        return datetime.fromisoformat(f"{value}{suffix}")
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid date format: {value}. Use ISO (YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS)",
        ) from exc


@router.get("/export")
def export_audit_logs_csv(
    request: Request,
    action: Optional[str] = None,
    status: Optional[str] = None,
    user_id: Optional[str] = None,
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    limit: int = Query(AUDIT_EXPORT_MAX_ROWS, ge=1, le=AUDIT_EXPORT_MAX_ROWS),
    db: Session = Depends(get_db),
):
    """Stream audit logs as CSV for compliance export."""
    query, _org_id = _scoped_audit_query(request, db)
    if action:
        query = query.filter(AuditLog.action == action)
    if status:
        query = query.filter(AuditLog.status == status)
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    df = _parse_audit_date(date_from, end_of_day=False)
    dt = _parse_audit_date(date_to, end_of_day=True)
    if df:
        query = query.filter(AuditLog.timestamp >= df)
    if dt:
        query = query.filter(AuditLog.timestamp <= dt)

    logs = query.order_by(desc(AuditLog.timestamp)).limit(limit).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "timestamp",
            "action",
            "status",
            "method",
            "path",
            "user_id",
            "username",
            "user_email",
            "ip_address",
            "status_code",
            "error_message",
        ]
    )
    for log in logs:
        status_code = log.details.get("status_code") if isinstance(log.details, dict) else None
        writer.writerow(
            [
                str(log.id),
                log.timestamp.isoformat() if log.timestamp else "",
                log.action or "",
                log.status or "",
                log.method or "",
                log.path or "",
                log.user_id or "",
                log.username or "",
                log.user_email or "",
                log.ip_address or "",
                status_code if status_code is not None else "",
                (log.error_message or "").replace("\n", " "),
            ]
        )

    buf.seek(0)
    filename = f"audit-logs-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/retention")
def get_audit_retention() -> Dict[str, Any]:
    """Current audit retention policy (env-driven)."""
    return {
        "retention_days": AUDIT_RETENTION_DAYS,
        "export_max_rows": AUDIT_EXPORT_MAX_ROWS,
        "purge_task": "tasks.audit_retention.cleanup_old_audit_logs",
        "note": "GET requests are not audited (volume control). Mutations and auth events are retained.",
    }


@router.post("/retention/purge")
def purge_audit_logs(
    request: Request,
    days: Optional[int] = Query(None, ge=1, le=3650),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Manually purge audit logs older than N days (full/admin only when auth on)."""
    user = getattr(request.state, "user", None) or {}
    mode = str(user.get("access_mode") or "full").lower()
    if mode and mode != "full":
        raise HTTPException(403, "Requires full admin access to purge audit logs")

    from ..tasks.audit_retention import cleanup_old_audit_logs

    retention = days if days is not None else AUDIT_RETENTION_DAYS
    deleted = cleanup_old_audit_logs(retention_days=retention)
    return {"deleted": deleted, "retention_days": retention}
