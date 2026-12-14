"""
API Router for Alert Rules, Webhook Endpoints, and Notifications.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4
import logging

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Body, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import (
    AlertRule, AlertInstance, WebhookEndpoint, WebhookDelivery,
    ResourceThreshold, Cluster, Node
)
from ..services import tenancy as tenancy_svc

logger = logging.getLogger(__name__)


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

router = APIRouter(prefix="/alerts", tags=["alerts"])


# ============================================================================
# Pydantic Models
# ============================================================================
class AlertRuleCreate(BaseModel):
    cluster_id: Optional[str] = None
    name: str
    description: Optional[str] = None
    metric: str  # cpu_usage, memory_usage, disk_usage, replication_lag, connections
    condition: str  # gt, lt, eq, gte, lte
    threshold: float
    duration_seconds: int = 60
    severity: str = "warning"  # info, warning, critical
    enabled: bool = True
    labels: Dict[str, Any] = {}


class AlertRuleUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    metric: Optional[str] = None
    condition: Optional[str] = None
    threshold: Optional[float] = None
    duration_seconds: Optional[int] = None
    severity: Optional[str] = None
    enabled: Optional[bool] = None
    labels: Optional[Dict[str, Any]] = None


class WebhookCreate(BaseModel):
    project_id: Optional[str] = None
    name: str
    endpoint_type: str  # slack, teams, pagerduty, email, generic
    url: str
    headers: Dict[str, str] = {}
    auth_type: Optional[str] = None  # none, bearer, basic, api_key
    auth_secret: Optional[str] = None  # Will be stored in Vault
    enabled: bool = True
    events: List[str] = ["alert"]  # alert, backup, failover, maintenance
    retry_count: int = 3
    timeout_seconds: int = 30


class WebhookUpdate(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    headers: Optional[Dict[str, str]] = None
    auth_type: Optional[str] = None
    auth_secret: Optional[str] = None
    enabled: Optional[bool] = None
    events: Optional[List[str]] = None
    retry_count: Optional[int] = None
    timeout_seconds: Optional[int] = None


class ResourceThresholdCreate(BaseModel):
    cluster_id: Optional[str] = None
    resource_type: str  # cpu, memory, disk, connections, replication_lag
    warning_threshold: float
    critical_threshold: float
    enabled: bool = True


class AlertAcknowledge(BaseModel):
    acknowledged_by: str


class TestWebhookRequest(BaseModel):
    message: str = "Test notification from MonitrixDB"


# ============================================================================
# Alert Rules Endpoints
# ============================================================================
@router.get("/rules")
def list_alert_rules(
    request: Request,
    cluster_id: Optional[str] = None,
    enabled_only: bool = False,
    db: Session = Depends(get_db)
):
    """List all alert rules, optionally filtered by cluster."""
    org_id = tenancy_svc.resolve_active_organization_id(request, db)
    if cluster_id:
        from ..services.alert_rule_seed import ensure_default_alert_rules
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
        if cluster is not None:
            tenancy_svc.require_cluster_org_access(request, db, cluster)
            ensure_default_alert_rules(db)
    query = db.query(AlertRule)
    query = tenancy_svc.filter_alert_rules_by_org(query, db, org_id)

    if cluster_id:
        query = query.filter(
            (AlertRule.cluster_id == cluster_id) | (AlertRule.cluster_id.is_(None))
        )

    if enabled_only:
        query = query.filter(AlertRule.enabled == True)
    
    rules = query.order_by(AlertRule.created_at.desc()).all()
    
    return {
        "rules": [
            {
                "id": str(r.id),
                "cluster_id": str(r.cluster_id) if r.cluster_id else None,
                "name": r.name,
                "description": r.description,
                "metric": r.metric,
                "condition": r.condition,
                "threshold": r.threshold,
                "duration_seconds": r.duration_seconds,
                "severity": r.severity,
                "enabled": r.enabled,
                "labels": r.labels or {},
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rules
        ]
    }


@router.post("/rules")
def create_alert_rule(rule: AlertRuleCreate, db: Session = Depends(get_db)):
    """Create a new alert rule."""
    # Validate metric
    valid_metrics = [
        "cpu_usage", "memory_usage", "disk_usage", "disk_io",
        "freeable_memory_mb", "connections", "active_connections", "replication_lag",
        "transaction_rate", "query_time", "cache_hit_ratio",
        "deadlocks", "locks_waiting", "temp_files",
        "read_latency_ms", "write_latency_ms", "commit_latency_ms",
        "disk_queue_depth", "free_local_storage_gb", "swap_mb", "transaction_id_age",
        "mysql_connections", "mysql_replication_lag", "mysql_slow_queries",
        "mysql_buffer_pool_hit", "mysql_deadlocks", "mysql_aborted_connects",
        "mongodb_connections", "mongodb_wiredtiger_cache", "mongodb_replication_lag",
        "mongodb_queued_ops",
        "clickhouse_connections", "clickhouse_replication_lag",
        "redis_memory", "redis_clients", "redis_evicted_keys", "redis_rejected_connections",
        "redis_fragmentation", "redis_hit_ratio", "redis_replica_lag",
    ]
    if rule.metric not in valid_metrics:
        raise HTTPException(400, f"Invalid metric. Must be one of: {valid_metrics}")
    
    # Validate condition
    valid_conditions = ["gt", "lt", "eq", "gte", "lte"]
    if rule.condition not in valid_conditions:
        raise HTTPException(400, f"Invalid condition. Must be one of: {valid_conditions}")
    
    # Validate severity
    valid_severities = ["info", "warning", "critical"]
    if rule.severity not in valid_severities:
        raise HTTPException(400, f"Invalid severity. Must be one of: {valid_severities}")
    
    new_rule = AlertRule(
        id=str(uuid4()),
        cluster_id=rule.cluster_id,
        name=rule.name,
        description=rule.description,
        metric=rule.metric,
        condition=rule.condition,
        threshold=rule.threshold,
        duration_seconds=rule.duration_seconds,
        severity=rule.severity,
        enabled=rule.enabled,
        labels=rule.labels,
    )
    
    db.add(new_rule)
    db.commit()
    db.refresh(new_rule)
    
    return {"id": str(new_rule.id), "message": "Alert rule created successfully"}


@router.put("/rules/{rule_id}")
def update_alert_rule(rule_id: str, update: AlertRuleUpdate, db: Session = Depends(get_db)):
    """Update an alert rule."""
    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Alert rule not found")
    
    update_data = update.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(rule, key, value)
    
    db.commit()
    return {"message": "Alert rule updated successfully"}


@router.delete("/rules/{rule_id}")
def delete_alert_rule(rule_id: str, db: Session = Depends(get_db)):
    """Delete an alert rule."""
    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if not rule:
        raise HTTPException(404, "Alert rule not found")
    
    db.delete(rule)
    db.commit()
    return {"message": "Alert rule deleted successfully"}


# ============================================================================
# Alert Instances Endpoints
# ============================================================================
@router.get("/instances")
def list_alert_instances(
    request: Request,
    cluster_id: Optional[str] = None,
    status: Optional[str] = None,  # firing, resolved
    severity: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    """List alert instances (active and historical)."""
    org_id = tenancy_svc.resolve_active_organization_id(request, db)
    if cluster_id:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
        if cluster is not None:
            tenancy_svc.require_cluster_org_access(request, db, cluster)
        from ..tasks.alert_monitor import evaluate_cluster_alert_rules, sync_offline_node_alerts
        # Cloud clusters evaluate CloudWatch rules; all clusters sync offline Node.state → AlertInstance
        # so Active Alerts + header bell show stop_node without waiting for Prometheus.
        evaluate_cluster_alert_rules(cluster_id, db)
        sync_offline_node_alerts(db, cluster_id=cluster_id)
    else:
        # Topbar bell loads all firing instances with no cluster_id — sync globally.
        from ..tasks.alert_monitor import sync_offline_node_alerts
        sync_offline_node_alerts(db)
    query = db.query(AlertInstance).join(AlertRule)
    query = tenancy_svc.filter_alert_instances_by_org(query, db, org_id)

    if cluster_id:
        query = query.filter(AlertInstance.cluster_id == cluster_id)

    if status:
        query = query.filter(AlertInstance.status == status)

    if severity:
        query = query.filter(AlertRule.severity == severity)
    
    instances = query.order_by(AlertInstance.fired_at.desc()).limit(limit).all()
    
    result = []
    for inst in instances:
        rule = db.query(AlertRule).filter(AlertRule.id == inst.rule_id).first()
        
        # Extract instance/node info from message (format: "... on 10.10.0.210:9100")
        instance_info = None
        node_info = None
        if inst.message and " on " in inst.message:
            instance_info = inst.message.split(" on ")[-1]
            # Try to find node by IP
            if inst.cluster_id and instance_info:
                instance_ip = instance_info.split(":")[0] if ":" in instance_info else instance_info
                node = db.query(Node).filter(
                    Node.cluster_id == inst.cluster_id,
                    Node.ip == instance_ip
                ).first()
                if node:
                    node_info = {
                        "id": str(node.id),
                        "ip": node.ip,
                        "hostname": node.hostname or node.ip,
                        "role": node.role or "unknown"
                    }
        
        result.append({
            "id": str(inst.id),
            "rule_id": str(inst.rule_id),
            "rule_name": rule.name if rule else "Unknown",
            "cluster_id": str(inst.cluster_id) if inst.cluster_id else None,
            "node_id": str(inst.node_id) if inst.node_id else None,
            "instance": instance_info,  # e.g., "10.10.0.210:9100"
            "node": node_info,  # Node details if found
            "status": inst.status,
            "severity": rule.severity if rule else "unknown",
            "metric": rule.metric if rule else "unknown",
            "current_value": inst.current_value,
            "threshold": rule.threshold if rule else None,
            "message": inst.message,
            "fired_at": inst.fired_at.isoformat() if inst.fired_at else None,
            "resolved_at": inst.resolved_at.isoformat() if inst.resolved_at else None,
            "acknowledged_at": inst.acknowledged_at.isoformat() if inst.acknowledged_at else None,
            "acknowledged_by": inst.acknowledged_by,
        })
    
    return {"alerts": result}


@router.post("/instances/{instance_id}/acknowledge")
def acknowledge_alert(
    instance_id: str,
    ack: AlertAcknowledge,
    db: Session = Depends(get_db)
):
    """Acknowledge an alert instance."""
    instance = db.query(AlertInstance).filter(AlertInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(404, "Alert instance not found")
    
    instance.acknowledged_at = datetime.now(timezone.utc)
    instance.acknowledged_by = ack.acknowledged_by
    db.commit()
    
    return {"message": "Alert acknowledged successfully"}


@router.post("/instances/{instance_id}/resolve")
def resolve_alert(instance_id: str, db: Session = Depends(get_db)):
    """Manually resolve an alert instance."""
    instance = db.query(AlertInstance).filter(AlertInstance.id == instance_id).first()
    if not instance:
        raise HTTPException(404, "Alert instance not found")
    
    instance.status = "resolved"
    instance.resolved_at = datetime.now(timezone.utc)
    db.commit()
    
    return {"message": "Alert resolved successfully"}


# ============================================================================
# Webhook Endpoints
# ============================================================================
@router.get("/webhooks")
def list_webhooks(
    request: Request,
    project_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """List all webhook endpoints."""
    org_id = tenancy_svc.resolve_active_organization_id(request, db)
    query = db.query(WebhookEndpoint)
    query = tenancy_svc.filter_webhooks_by_org(query, db, org_id)

    if project_id:
        query = query.filter(
            (WebhookEndpoint.project_id == project_id) | (WebhookEndpoint.project_id.is_(None))
        )
    
    webhooks = query.order_by(WebhookEndpoint.created_at.desc()).all()
    
    return {
        "webhooks": [
            {
                "id": str(w.id),
                "project_id": str(w.project_id) if w.project_id else None,
                "name": w.name,
                "endpoint_type": w.endpoint_type,
                "url": w.url,
                "auth_type": w.auth_type,
                "enabled": w.enabled,
                "events": w.events or [],
                "retry_count": w.retry_count,
                "timeout_seconds": w.timeout_seconds,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
            for w in webhooks
        ]
    }


@router.post("/webhooks")
def create_webhook(webhook: WebhookCreate, db: Session = Depends(get_db)):
    """Create a new webhook endpoint."""
    # Validate endpoint type
    valid_types = ["slack", "teams", "pagerduty", "email", "generic", "discord"]
    if webhook.endpoint_type not in valid_types:
        raise HTTPException(400, f"Invalid endpoint type. Must be one of: {valid_types}")
    
    webhook_id = str(uuid4())
    vault_path = None
    if webhook.auth_secret:
        vault_path = f"webhooks/{webhook_id}"
        try:
            from ..services.vault_client import get_vault_client

            vault = get_vault_client()
            if not vault or not vault.put_secret(vault_path, {"secret": webhook.auth_secret}):
                raise HTTPException(503, "Vault unavailable; cannot store webhook auth secret")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(503, f"Failed to store webhook secret in Vault: {exc}") from exc

    new_webhook = WebhookEndpoint(
        id=webhook_id,
        project_id=webhook.project_id,
        name=webhook.name,
        endpoint_type=webhook.endpoint_type,
        url=webhook.url,
        headers=webhook.headers,
        auth_type=webhook.auth_type,
        auth_secret_vault_path=vault_path,
        enabled=webhook.enabled,
        events=webhook.events,
        retry_count=webhook.retry_count,
        timeout_seconds=webhook.timeout_seconds,
    )
    
    db.add(new_webhook)
    db.commit()
    db.refresh(new_webhook)
    
    return {"id": str(new_webhook.id), "message": "Webhook created successfully"}


@router.put("/webhooks/{webhook_id}")
def update_webhook(webhook_id: str, update: WebhookUpdate, db: Session = Depends(get_db)):
    """Update a webhook endpoint."""
    webhook = db.query(WebhookEndpoint).filter(WebhookEndpoint.id == webhook_id).first()
    if not webhook:
        raise HTTPException(404, "Webhook not found")
    
    update_data = update.dict(exclude_unset=True)

    auth_secret = update_data.pop("auth_secret", None)
    if auth_secret is not None:
        vault_path = webhook.auth_secret_vault_path or f"webhooks/{webhook.id}"
        try:
            from ..services.vault_client import get_vault_client

            vault = get_vault_client()
            if not vault or not vault.put_secret(vault_path, {"secret": auth_secret}):
                raise HTTPException(503, "Vault unavailable; cannot update webhook auth secret")
            webhook.auth_secret_vault_path = vault_path
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(503, f"Failed to update webhook secret in Vault: {exc}") from exc

    for key, value in update_data.items():
        setattr(webhook, key, value)

    db.commit()
    return {"message": "Webhook updated successfully"}


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(webhook_id: str, db: Session = Depends(get_db)):
    """Delete a webhook endpoint."""
    webhook = db.query(WebhookEndpoint).filter(WebhookEndpoint.id == webhook_id).first()
    if not webhook:
        raise HTTPException(404, "Webhook not found")

    if webhook.auth_secret_vault_path:
        try:
            from ..services.vault_client import get_vault_client

            vault = get_vault_client()
            if vault:
                vault.delete_secret(webhook.auth_secret_vault_path)
        except Exception:
            pass

    db.delete(webhook)
    db.commit()
    return {"message": "Webhook deleted successfully"}


@router.post("/webhooks/{webhook_id}/test")
async def test_webhook(
    webhook_id: str,
    request: TestWebhookRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """Send a test notification to a webhook."""
    webhook = db.query(WebhookEndpoint).filter(WebhookEndpoint.id == webhook_id).first()
    if not webhook:
        raise HTTPException(404, "Webhook not found")
    
    from ..services.notifications import send_webhook_notification
    
    test_payload = {
        "event_type": "test",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "message": request.message,
        "source": "MonitrixDB",
    }
    
    # Send test notification
    result = await send_webhook_notification(webhook, test_payload, db)
    
    return {
        "success": result.get("success", False),
        "message": result.get("message", "Test notification sent"),
        "response_code": result.get("response_code"),
    }


# ============================================================================
# Webhook Delivery History
# ============================================================================
@router.get("/webhooks/{webhook_id}/deliveries")
def list_webhook_deliveries(
    webhook_id: str,
    status: Optional[str] = None,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """List delivery history for a webhook."""
    query = db.query(WebhookDelivery).filter(WebhookDelivery.webhook_id == webhook_id)
    
    if status:
        query = query.filter(WebhookDelivery.status == status)
    
    deliveries = query.order_by(WebhookDelivery.created_at.desc()).limit(limit).all()
    
    return {
        "deliveries": [
            {
                "id": str(d.id),
                "event_type": d.event_type,
                "status": d.status,
                "response_code": d.response_code,
                "error_message": d.error_message,
                "attempts": d.attempts,
                "delivered_at": d.delivered_at.isoformat() if d.delivered_at else None,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in deliveries
        ]
    }


# ============================================================================
# Resource Thresholds
# ============================================================================
@router.get("/thresholds")
def list_resource_thresholds(
    cluster_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """List resource thresholds."""
    query = db.query(ResourceThreshold)
    
    if cluster_id:
        query = query.filter(
            (ResourceThreshold.cluster_id == cluster_id) | (ResourceThreshold.cluster_id.is_(None))
        )
    
    thresholds = query.all()
    
    return {
        "thresholds": [
            {
                "id": str(t.id),
                "cluster_id": str(t.cluster_id) if t.cluster_id else None,
                "resource_type": t.resource_type,
                "warning_threshold": t.warning_threshold,
                "critical_threshold": t.critical_threshold,
                "enabled": t.enabled,
            }
            for t in thresholds
        ]
    }


@router.post("/thresholds")
def create_resource_threshold(threshold: ResourceThresholdCreate, db: Session = Depends(get_db)):
    """Create a resource threshold."""
    valid_types = ["cpu", "memory", "disk", "connections", "replication_lag"]
    if threshold.resource_type not in valid_types:
        raise HTTPException(400, f"Invalid resource type. Must be one of: {valid_types}")
    
    new_threshold = ResourceThreshold(
        id=str(uuid4()),
        cluster_id=threshold.cluster_id,
        resource_type=threshold.resource_type,
        warning_threshold=threshold.warning_threshold,
        critical_threshold=threshold.critical_threshold,
        enabled=threshold.enabled,
    )
    
    db.add(new_threshold)
    db.commit()
    
    return {"id": str(new_threshold.id), "message": "Threshold created successfully"}


@router.put("/thresholds/{threshold_id}")
def update_resource_threshold(
    threshold_id: str,
    warning_threshold: Optional[float] = None,
    critical_threshold: Optional[float] = None,
    enabled: Optional[bool] = None,
    db: Session = Depends(get_db)
):
    """Update a resource threshold."""
    threshold = db.query(ResourceThreshold).filter(ResourceThreshold.id == threshold_id).first()
    if not threshold:
        raise HTTPException(404, "Threshold not found")
    
    if warning_threshold is not None:
        threshold.warning_threshold = warning_threshold
    if critical_threshold is not None:
        threshold.critical_threshold = critical_threshold
    if enabled is not None:
        threshold.enabled = enabled
    
    db.commit()
    return {"message": "Threshold updated successfully"}


@router.delete("/thresholds/{threshold_id}")
def delete_resource_threshold(threshold_id: str, db: Session = Depends(get_db)):
    """Delete a resource threshold."""
    threshold = db.query(ResourceThreshold).filter(ResourceThreshold.id == threshold_id).first()
    if not threshold:
        raise HTTPException(404, "Threshold not found")
    
    db.delete(threshold)
    db.commit()
    return {"message": "Threshold deleted successfully"}


# ============================================================================
# Default Thresholds Initialization
# ============================================================================
@router.post("/thresholds/init-defaults")
def init_default_thresholds(db: Session = Depends(get_db)):
    """Initialize default resource thresholds."""
    defaults = [
        {"resource_type": "cpu", "warning": 75.0, "critical": 90.0},
        {"resource_type": "memory", "warning": 80.0, "critical": 95.0},
        {"resource_type": "disk", "warning": 80.0, "critical": 90.0},
        {"resource_type": "connections", "warning": 80.0, "critical": 95.0},
        {"resource_type": "replication_lag", "warning": 30.0, "critical": 60.0},
    ]
    
    created = 0
    for d in defaults:
        existing = db.query(ResourceThreshold).filter(
            ResourceThreshold.cluster_id.is_(None),
            ResourceThreshold.resource_type == d["resource_type"]
        ).first()
        
        if not existing:
            new_threshold = ResourceThreshold(
                id=str(uuid4()),
                cluster_id=None,
                resource_type=d["resource_type"],
                warning_threshold=d["warning"],
                critical_threshold=d["critical"],
                enabled=True,
            )
            db.add(new_threshold)
            created += 1
    
    db.commit()
    return {"message": f"Created {created} default thresholds"}


# ============================================================================
# Manual Alert Check (for testing)
# ============================================================================
@router.get("/check/debug")
def debug_alert_rules(
    cluster_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """Debug endpoint to see what alert rules exist."""
    from ..models import AlertRule
    
    # Get all rules
    all_rules = db.query(AlertRule).all()
    
    # Get rules for this cluster
    cluster_rules = []
    if cluster_id:
        cluster_rules = db.query(AlertRule).filter(
            (AlertRule.cluster_id == cluster_id) | (AlertRule.cluster_id.is_(None))
        ).all()
    
    return {
        "total_rules": len(all_rules),
        "cluster_id": cluster_id,
        "cluster_rules_count": len(cluster_rules) if cluster_id else 0,
        "all_rules": [
            {
                "id": str(r.id),
                "name": r.name,
                "cluster_id": str(r.cluster_id) if r.cluster_id else None,
                "metric": r.metric,
                "condition": r.condition,
                "threshold": r.threshold,
                "enabled": r.enabled,
                "severity": r.severity
            }
            for r in all_rules
        ],
        "cluster_rules": [
            {
                "id": str(r.id),
                "name": r.name,
                "cluster_id": str(r.cluster_id) if r.cluster_id else None,
                "metric": r.metric,
                "condition": r.condition,
                "threshold": r.threshold,
                "enabled": r.enabled,
                "severity": r.severity
            }
            for r in cluster_rules
        ] if cluster_id else []
    }


class AlertCheckRequest(BaseModel):
    cluster_id: Optional[str] = None


@router.post("/check")
async def manual_check_alerts(
    request_data: AlertCheckRequest = Body(default=AlertCheckRequest()),
    db: Session = Depends(get_db)
):
    """Manually trigger alert check (for testing)."""
    from ..tasks.alert_monitor import _check_rule
    from ..models import AlertRule
    
    try:
        # Get cluster_id from request body
        cluster_id = request_data.cluster_id if request_data else None
        logger.info(f"Manual alert check requested for cluster_id: {cluster_id}")
        
        if cluster_id:
            # Check rules for this cluster OR global rules (cluster_id = NULL)
            rules = db.query(AlertRule).filter(
                (
                    (AlertRule.cluster_id == cluster_id) | 
                    (AlertRule.cluster_id.is_(None))
                ),
                AlertRule.enabled == True
            ).all()
            
            logger.info(f"Found {len(rules)} enabled alert rules for cluster {cluster_id}")
            
            if not rules:
                # Also check if there are any rules at all (even disabled)
                all_rules = db.query(AlertRule).filter(
                    (AlertRule.cluster_id == cluster_id) | (AlertRule.cluster_id.is_(None))
                ).all()
                enabled_count = sum(1 for r in all_rules if r.enabled)
                logger.warning(f"No enabled alert rules found for cluster {cluster_id}. Total: {len(all_rules)}, Enabled: {enabled_count}")
                return {
                    "message": f"No enabled alert rules found. Total rules: {len(all_rules)} (enabled: {enabled_count})",
                    "rules_checked": 0,
                    "alerts_fired": 0,
                    "total_rules": len(all_rules),
                    "enabled_rules": enabled_count,
                    "cluster_id": cluster_id
                }
            
            alerts_fired = 0
            alerts_resolved = 0
            results = []
            
            for rule in rules:
                try:
                    result = _check_rule(rule, db)
                    results.append({
                        "rule_id": str(rule.id),
                        "rule_name": rule.name,
                        "fired": result.get("fired", False),
                        "resolved": result.get("resolved", False),
                        "error": None
                    })
                    if result.get("fired"):
                        alerts_fired += 1
                    if result.get("resolved"):
                        alerts_resolved += 1
                except Exception as e:
                    results.append({
                        "rule_id": str(rule.id),
                        "rule_name": rule.name,
                        "fired": False,
                        "resolved": False,
                        "error": str(e)
                    })
            
            return {
                "message": f"Checked {len(rules)} alert rules for cluster",
                "rules_checked": len(rules),
                "alerts_fired": alerts_fired,
                "alerts_resolved": alerts_resolved,
                "results": results
            }
        else:
            # Check all enabled rules
            all_rules = db.query(AlertRule).filter(AlertRule.enabled == True).all()
            
            if not all_rules:
                return {
                    "message": "No enabled alert rules found",
                    "rules_checked": 0,
                    "alerts_fired": 0,
                    "alerts_resolved": 0
                }
            
            alerts_fired = 0
            alerts_resolved = 0
            results = []
            
            for rule in all_rules:
                try:
                    result = _check_rule(rule, db)
                    results.append({
                        "rule_id": str(rule.id),
                        "rule_name": rule.name,
                        "fired": result.get("fired", False),
                        "resolved": result.get("resolved", False),
                        "error": None
                    })
                    if result.get("fired"):
                        alerts_fired += 1
                    if result.get("resolved"):
                        alerts_resolved += 1
                except Exception as e:
                    results.append({
                        "rule_id": str(rule.id),
                        "rule_name": rule.name,
                        "fired": False,
                        "resolved": False,
                        "error": str(e)
                    })
            
            return {
                "message": f"Checked {len(all_rules)} alert rules",
                "rules_checked": len(all_rules),
                "alerts_fired": alerts_fired,
                "alerts_resolved": alerts_resolved,
                "results": results
            }
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        logger.error(f"Error in manual alert check: {e}", exc_info=True)
        logger.error(f"Traceback: {error_trace}")
        raise HTTPException(
            status_code=500, 
            detail=f"Failed to check alerts: {str(e)}\nTraceback: {error_trace[:500]}"
        )

