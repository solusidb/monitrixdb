"""
Security Audit Logging Router
Provides security-specific audit logs and compliance reports for clusters
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import desc, and_, func
from datetime import datetime, timedelta, timezone
import logging

from ..database import SessionLocal
from ..models import AuditLog, Cluster

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/security", tags=["security-audit"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class SecurityEvent(BaseModel):
    id: str
    action: str
    user_id: Optional[str]
    username: Optional[str]
    ip_address: Optional[str]
    timestamp: str
    status: str
    details: Dict[str, Any]
    risk_level: str  # "high", "medium", "low"


class SecurityAuditSummary(BaseModel):
    total_events: int
    failed_logins: int
    permission_changes: int
    data_access_events: int
    configuration_changes: int
    high_risk_events: int
    time_range: Dict[str, str]


class ComplianceReport(BaseModel):
    cluster_id: str
    report_type: str
    period_start: str
    period_end: str
    total_events: int
    security_events: List[SecurityEvent]
    summary: SecurityAuditSummary
    compliance_status: str  # "compliant", "non-compliant", "warning"
    issues: List[str]


# Security-related actions to track
SECURITY_ACTIONS = [
    "login", "logout", "failed_login",
    "create_user", "update_user", "delete_user",
    "grant_permission", "revoke_permission",
    "create_database", "delete_database",
    "backup", "restore",
    "failover", "promote_replica",
    "update_config", "change_password",
    "ssl_certificate_update", "pg_hba_update"
]

HIGH_RISK_ACTIONS = [
    "delete_user", "delete_database", "delete_cluster",
    "revoke_permission", "failed_login", "unauthorized_access"
]


@router.get("/audit-logs", response_model=Dict[str, Any])
async def get_security_audit_logs(
    cluster_id: str,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    action: Optional[str] = Query(None, description="Filter by action type"),
    risk_level: Optional[str] = Query(None, description="Filter by risk level (high, medium, low)"),
    user_id: Optional[str] = Query(None, description="Filter by user ID"),
    date_from: Optional[str] = Query(None, description="Start date (ISO format)"),
    date_to: Optional[str] = Query(None, description="End date (ISO format)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get security audit logs for a specific cluster.
    Filters logs that are related to the cluster operations.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        # Build query for security-related audit logs
        # Filter by cluster-related paths (most reliable)
        # For JSON details, we'll filter in Python after fetching
        query = db.query(AuditLog).filter(
            AuditLog.path.contains(f"/clusters/{cluster_id}")
        )
        
        # Filter by action if provided
        if action:
            query = query.filter(AuditLog.action == action)
        elif action is None:
            # Default to security actions only
            query = query.filter(AuditLog.action.in_(SECURITY_ACTIONS))
        
        # Filter by user
        if user_id:
            query = query.filter(AuditLog.user_id == user_id)
        
        # Date range filtering
        if date_from:
            try:
                if 'T' in date_from:
                    date_from_dt = datetime.fromisoformat(date_from.replace('Z', '+00:00'))
                else:
                    date_from_dt = datetime.fromisoformat(f"{date_from}T00:00:00")
                query = query.filter(AuditLog.timestamp >= date_from_dt)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid date_from format: {date_from}")
        
        if date_to:
            try:
                if 'T' in date_to:
                    date_to_dt = datetime.fromisoformat(date_to.replace('Z', '+00:00'))
                else:
                    date_to_dt = datetime.fromisoformat(f"{date_to}T23:59:59")
                query = query.filter(AuditLog.timestamp <= date_to_dt)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Invalid date_to format: {date_to}")
        
        logs = query.order_by(desc(AuditLog.timestamp)).offset(offset).limit(limit * 2).all()  # Get more to filter by JSON
        
        # Filter by JSON details if needed (in case path doesn't match)
        filtered_logs = []
        for log in logs:
            # Check if path matches or details contains cluster_id
            path_match = log.path and f"/clusters/{cluster_id}" in log.path
            details_match = False
            if log.details and isinstance(log.details, dict):
                details_match = log.details.get("cluster_id") == cluster_id
            if path_match or details_match:
                filtered_logs.append(log)
        
        # Limit to requested limit
        filtered_logs = filtered_logs[:limit]
        total = query.count()  # Approximate count
        
        # Convert to SecurityEvent format
        security_events = []
        for log in filtered_logs:
            # Determine risk level
            risk_level = "low"
            if log.action in HIGH_RISK_ACTIONS:
                risk_level = "high"
            elif log.status in ["failure", "error"]:
                risk_level = "medium"
            elif log.action in ["grant_permission", "revoke_permission", "update_user"]:
                risk_level = "medium"
            
            # Apply risk level filter
            if risk_level and risk_level != risk_level:
                continue
            
            security_events.append(SecurityEvent(
                id=str(log.id),
                action=log.action,
                user_id=log.user_id,
                username=log.username,
                ip_address=log.ip_address,
                timestamp=log.timestamp.isoformat() if log.timestamp else "",
                status=log.status,
                details=log.details if isinstance(log.details, dict) else {},
                risk_level=risk_level
            ))
        
        return {
            "cluster_id": cluster_id,
            "events": [event.dict() for event in security_events],
            "total": total,
            "limit": limit,
            "offset": offset
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting security audit logs for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get security audit logs: {str(e)}")


@router.get("/audit-summary", response_model=SecurityAuditSummary)
async def get_security_audit_summary(
    cluster_id: str,
    days: int = Query(30, description="Number of days to summarize"),
    db: Session = Depends(get_db)
) -> SecurityAuditSummary:
    """
    Get security audit summary for a cluster.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        end_date = datetime.now(timezone.utc)
        start_date = end_date - timedelta(days=days)
        
        # Build query
        query = db.query(AuditLog).filter(
            and_(
                AuditLog.path.contains(f"/clusters/{cluster_id}"),
                AuditLog.timestamp >= start_date,
                AuditLog.timestamp <= end_date
            )
        )
        
        total_events = query.count()
        
        # Count by action type
        failed_logins = query.filter(AuditLog.action == "failed_login").count()
        permission_changes = query.filter(
            AuditLog.action.in_(["grant_permission", "revoke_permission"])
        ).count()
        data_access_events = query.filter(
            AuditLog.action.in_(["backup", "restore", "query"])
        ).count()
        configuration_changes = query.filter(
            AuditLog.action.in_(["update_config", "update_user", "pg_hba_update"])
        ).count()
        high_risk_events = query.filter(
            AuditLog.action.in_(HIGH_RISK_ACTIONS)
        ).count()
        
        return SecurityAuditSummary(
            total_events=total_events,
            failed_logins=failed_logins,
            permission_changes=permission_changes,
            data_access_events=data_access_events,
            configuration_changes=configuration_changes,
            high_risk_events=high_risk_events,
            time_range={
                "start": start_date.isoformat(),
                "end": end_date.isoformat()
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting security audit summary for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get security audit summary: {str(e)}")


@router.get("/compliance-report", response_model=ComplianceReport)
async def get_compliance_report(
    cluster_id: str,
    report_type: str = Query("monthly", description="Report type: daily, weekly, monthly, yearly"),
    db: Session = Depends(get_db)
) -> ComplianceReport:
    """
    Generate compliance report for a cluster.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        # Determine date range based on report type
        end_date = datetime.now(timezone.utc)
        if report_type == "daily":
            start_date = end_date - timedelta(days=1)
        elif report_type == "weekly":
            start_date = end_date - timedelta(weeks=1)
        elif report_type == "monthly":
            start_date = end_date - timedelta(days=30)
        elif report_type == "yearly":
            start_date = end_date - timedelta(days=365)
        else:
            start_date = end_date - timedelta(days=30)
        
        # Get security events
        query = db.query(AuditLog).filter(
            and_(
                AuditLog.path.contains(f"/clusters/{cluster_id}"),
                AuditLog.timestamp >= start_date,
                AuditLog.timestamp <= end_date,
                AuditLog.action.in_(SECURITY_ACTIONS)
            )
        )
        
        logs = query.order_by(desc(AuditLog.timestamp)).limit(1000).all()
        
        # Convert to SecurityEvent
        security_events = []
        for log in logs:
            risk_level = "low"
            if log.action in HIGH_RISK_ACTIONS:
                risk_level = "high"
            elif log.status in ["failure", "error"]:
                risk_level = "medium"
            elif log.action in ["grant_permission", "revoke_permission"]:
                risk_level = "medium"
            
            security_events.append(SecurityEvent(
                id=str(log.id),
                action=log.action,
                user_id=log.user_id,
                username=log.username,
                ip_address=log.ip_address,
                timestamp=log.timestamp.isoformat() if log.timestamp else "",
                status=log.status,
                details=log.details if isinstance(log.details, dict) else {},
                risk_level=risk_level
            ))
        
        # Get summary
        summary = await get_security_audit_summary(cluster_id, days=(end_date - start_date).days, db=db)
        
        # Determine compliance status
        compliance_status = "compliant"
        issues = []
        
        if summary.failed_logins > 10:
            compliance_status = "warning"
            issues.append(f"High number of failed login attempts: {summary.failed_logins}")
        
        if summary.high_risk_events > 5:
            compliance_status = "non-compliant"
            issues.append(f"Multiple high-risk events detected: {summary.high_risk_events}")
        
        if summary.permission_changes > 50:
            compliance_status = "warning"
            issues.append(f"Excessive permission changes: {summary.permission_changes}")
        
        return ComplianceReport(
            cluster_id=cluster_id,
            report_type=report_type,
            period_start=start_date.isoformat(),
            period_end=end_date.isoformat(),
            total_events=len(security_events),
            security_events=security_events[:100],  # Limit to 100 for response
            summary=summary,
            compliance_status=compliance_status,
            issues=issues
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating compliance report for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to generate compliance report: {str(e)}")

