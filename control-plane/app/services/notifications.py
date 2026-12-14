"""
Notification Service for sending alerts via webhooks.
Supports Slack, Microsoft Teams, PagerDuty, Email, and generic webhooks.
"""
import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

import httpx
from sqlalchemy.orm import Session

from ..models import WebhookEndpoint, WebhookDelivery, AlertInstance, AlertRule

logger = logging.getLogger(__name__)


# ============================================================================
# Webhook Payload Formatters
# ============================================================================
def format_slack_payload(event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Format payload for Slack webhook."""
    severity_emoji = {
        "info": "ℹ️",
        "warning": "⚠️",
        "critical": "🔴",
    }
    
    severity = data.get("severity", "info")
    emoji = severity_emoji.get(severity, "📢")
    
    if event_type == "alert":
        return {
            "blocks": [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": f"{emoji} {data.get('title', 'Alert Notification')}",
                        "emoji": True
                    }
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*Cluster:*\n{data.get('cluster_name', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*Severity:*\n{severity.upper()}"},
                        {"type": "mrkdwn", "text": f"*Metric:*\n{data.get('metric', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*Current Value:*\n{data.get('current_value', 'N/A')}"},
                    ]
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*Message:*\n{data.get('message', 'No message')}"
                    }
                },
                {
                    "type": "context",
                    "elements": [
                        {
                            "type": "mrkdwn",
                            "text": f"🕐 {data.get('timestamp', datetime.now(timezone.utc).isoformat())}"
                        }
                    ]
                }
            ]
        }
    elif event_type == "backup":
        status_emoji = "✅" if data.get("status") == "success" else "❌"
        return {
            "blocks": [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": f"{status_emoji} Backup {data.get('status', 'completed').title()}",
                        "emoji": True
                    }
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*Cluster:*\n{data.get('cluster_name', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*Type:*\n{data.get('backup_type', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*Size:*\n{data.get('size', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*Duration:*\n{data.get('duration', 'N/A')}"},
                    ]
                }
            ]
        }
    elif event_type == "failover":
        return {
            "blocks": [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": "🔄 Failover Event",
                        "emoji": True
                    }
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*Cluster:*\n{data.get('cluster_name', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*Old Primary:*\n{data.get('old_primary', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*New Primary:*\n{data.get('new_primary', 'N/A')}"},
                        {"type": "mrkdwn", "text": f"*Reason:*\n{data.get('reason', 'N/A')}"},
                    ]
                }
            ]
        }
    else:
        # Generic/test payload
        return {
            "text": data.get("message", json.dumps(data)),
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*{event_type.title()}*\n{data.get('message', json.dumps(data))}"
                    }
                }
            ]
        }


def format_teams_payload(event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Format payload for Microsoft Teams webhook."""
    severity_color = {
        "info": "0076D7",
        "warning": "FFA500",
        "critical": "FF0000",
    }
    
    severity = data.get("severity", "info")
    color = severity_color.get(severity, "0076D7")
    
    return {
        "@type": "MessageCard",
        "@context": "http://schema.org/extensions",
        "themeColor": color,
        "summary": data.get("title", f"{event_type.title()} Notification"),
        "sections": [{
            "activityTitle": data.get("title", f"{event_type.title()} Notification"),
            "facts": [
                {"name": "Cluster", "value": data.get("cluster_name", "N/A")},
                {"name": "Severity", "value": severity.upper()},
                {"name": "Metric", "value": data.get("metric", "N/A")},
                {"name": "Current Value", "value": str(data.get("current_value", "N/A"))},
                {"name": "Threshold", "value": str(data.get("threshold", "N/A"))},
            ],
            "text": data.get("message", ""),
        }]
    }


def format_pagerduty_payload(event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Format payload for PagerDuty Events API v2."""
    severity_map = {
        "info": "info",
        "warning": "warning",
        "critical": "critical",
    }
    
    return {
        "routing_key": data.get("routing_key", ""),
        "event_action": "trigger" if data.get("status") != "resolved" else "resolve",
        "dedup_key": data.get("dedup_key", str(uuid4())),
        "payload": {
            "summary": data.get("message", f"{event_type} event"),
            "severity": severity_map.get(data.get("severity", "warning"), "warning"),
            "source": data.get("cluster_name") or data.get("company_name") or "MonitrixDB",
            "component": data.get("metric", "database"),
            "group": data.get("cluster_id", "unknown"),
            "class": event_type,
            "custom_details": data,
        }
    }


def format_generic_payload(event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Format generic webhook payload."""
    return {
        "event_type": event_type,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": "dba-tools",
        "data": data,
    }


def format_discord_payload(event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Format payload for Discord webhook."""
    severity_color = {
        "info": 3447003,  # Blue
        "warning": 16776960,  # Yellow
        "critical": 15158332,  # Red
    }
    
    severity = data.get("severity", "info")
    color = severity_color.get(severity, 3447003)
    
    return {
        "embeds": [{
            "title": data.get("title", f"{event_type.title()} Notification"),
            "description": data.get("message", ""),
            "color": color,
            "fields": [
                {"name": "Cluster", "value": data.get("cluster_name", "N/A"), "inline": True},
                {"name": "Severity", "value": severity.upper(), "inline": True},
                {"name": "Metric", "value": data.get("metric", "N/A"), "inline": True},
                {"name": "Current Value", "value": str(data.get("current_value", "N/A")), "inline": True},
            ],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "footer": {"text": data.get("company_name") or "MonitrixDB"}
        }]
    }


# ============================================================================
# Webhook Sender
# ============================================================================
async def send_webhook_notification(
    webhook: WebhookEndpoint,
    data: Dict[str, Any],
    db: Session,
    event_type: str = "alert"
) -> Dict[str, Any]:
    """Send notification to a webhook endpoint."""
    
    # Format payload based on endpoint type
    formatters = {
        "slack": format_slack_payload,
        "teams": format_teams_payload,
        "pagerduty": format_pagerduty_payload,
        "discord": format_discord_payload,
        "generic": format_generic_payload,
        "email": format_generic_payload,  # Email uses generic format
    }
    
    from .company_branding import get_company_brand

    brand = get_company_brand(db)
    data = {**data, "company_name": brand.get("name") or "MonitrixDB"}
    formatter = formatters.get(webhook.endpoint_type, format_generic_payload)
    payload = formatter(event_type, data)
    
    # Prepare headers
    headers = {"Content-Type": "application/json"}
    if webhook.headers:
        headers.update(webhook.headers)
    
    # Add authentication if configured (secret lives in Vault only)
    if webhook.auth_type and webhook.auth_secret_vault_path:
        try:
            from .vault_client import get_vault_client

            vault = get_vault_client()
            data = vault.get_secret(webhook.auth_secret_vault_path) if vault else None
            secret = None
            if isinstance(data, dict):
                secret = data.get("secret") or data.get("token") or data.get("password")
            if secret:
                auth_type = (webhook.auth_type or "").lower()
                if auth_type == "bearer":
                    headers["Authorization"] = f"Bearer {secret}"
                elif auth_type == "basic":
                    headers["Authorization"] = f"Basic {secret}"
                elif auth_type in ("header", "api_key", "apikey"):
                    headers["X-Api-Key"] = str(secret)
        except Exception as exc:
            logger.warning("Failed to load webhook auth secret from Vault: %s", exc)
    
    # Create delivery record
    delivery = WebhookDelivery(
        id=str(uuid4()),
        webhook_id=str(webhook.id),
        event_type=event_type,
        payload=payload,
        status="pending",
        attempts=0,
    )
    db.add(delivery)
    db.commit()
    
    # Send request with retries
    max_retries = webhook.retry_count or 3
    timeout = webhook.timeout_seconds or 30
    
    for attempt in range(max_retries):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    webhook.url,
                    json=payload,
                    headers=headers,
                )
                
                delivery.attempts = attempt + 1
                delivery.response_code = response.status_code
                
                if response.status_code in (200, 201, 202, 204):
                    delivery.status = "success"
                    delivery.delivered_at = datetime.now(timezone.utc)
                    db.commit()
                    
                    logger.info(f"Webhook delivered successfully: {webhook.name}")
                    return {
                        "success": True,
                        "message": "Notification sent successfully",
                        "response_code": response.status_code,
                    }
                else:
                    delivery.response_body = response.text[:1000]  # Truncate
                    logger.warning(f"Webhook returned non-success: {response.status_code}")
                    
        except Exception as e:
            delivery.attempts = attempt + 1
            delivery.error_message = str(e)[:500]
            logger.error(f"Webhook delivery failed (attempt {attempt + 1}): {e}")
            
            if attempt < max_retries - 1:
                await asyncio.sleep(2 ** attempt)  # Exponential backoff
    
    # All retries failed
    delivery.status = "failed"
    db.commit()
    
    return {
        "success": False,
        "message": f"Failed to send notification after {max_retries} attempts",
        "error": delivery.error_message,
    }


# ============================================================================
# Alert Notification Helper
# ============================================================================
async def notify_alert(
    alert_instance: AlertInstance,
    alert_rule: AlertRule,
    db: Session,
    cluster_name: Optional[str] = None
):
    """Send notifications for an alert instance to all configured webhooks."""
    
    # Build alert data
    alert_data = {
        "title": f"Alert: {alert_rule.name}",
        "message": alert_instance.message or f"{alert_rule.metric} {alert_rule.condition} {alert_rule.threshold}",
        "severity": alert_rule.severity,
        "metric": alert_rule.metric,
        "current_value": alert_instance.current_value,
        "threshold": alert_rule.threshold,
        "cluster_name": cluster_name or "Unknown",
        "cluster_id": str(alert_instance.cluster_id) if alert_instance.cluster_id else None,
        "node_id": str(alert_instance.node_id) if alert_instance.node_id else None,
        "status": alert_instance.status,
        "fired_at": alert_instance.fired_at.isoformat() if alert_instance.fired_at else None,
    }
    
    # Find applicable webhooks
    webhooks = db.query(WebhookEndpoint).filter(
        WebhookEndpoint.enabled == True
    ).all()
    
    # Filter webhooks that handle alerts
    alert_webhooks = [w for w in webhooks if "alert" in (w.events or [])]
    
    # Send to each webhook
    results = []
    for webhook in alert_webhooks:
        result = await send_webhook_notification(webhook, alert_data, db, "alert")
        results.append({
            "webhook_id": str(webhook.id),
            "webhook_name": webhook.name,
            "success": result.get("success", False),
        })
    
    # Update alert instance
    alert_instance.notification_sent = True
    db.commit()
    
    return results


# ============================================================================
# Backup Notification Helper
# ============================================================================
async def notify_backup_event(
    cluster_name: str,
    backup_type: str,
    status: str,
    db: Session,
    size: Optional[str] = None,
    duration: Optional[str] = None,
    error: Optional[str] = None
):
    """Send notifications for backup events."""
    
    backup_data = {
        "title": f"Backup {status.title()}: {cluster_name}",
        "cluster_name": cluster_name,
        "backup_type": backup_type,
        "status": status,
        "size": size or "N/A",
        "duration": duration or "N/A",
        "error": error,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    
    # Find webhooks that handle backup events
    webhooks = db.query(WebhookEndpoint).filter(
        WebhookEndpoint.enabled == True
    ).all()
    
    backup_webhooks = [w for w in webhooks if "backup" in (w.events or [])]
    
    for webhook in backup_webhooks:
        await send_webhook_notification(webhook, backup_data, db, "backup")


# ============================================================================
# Failover Notification Helper
# ============================================================================
async def notify_failover_event(
    cluster_name: str,
    old_primary: str,
    new_primary: str,
    reason: str,
    db: Session
):
    """Send notifications for failover events."""
    
    failover_data = {
        "title": f"Failover: {cluster_name}",
        "cluster_name": cluster_name,
        "old_primary": old_primary,
        "new_primary": new_primary,
        "reason": reason,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "severity": "warning",
    }
    
    # Find webhooks that handle failover events
    webhooks = db.query(WebhookEndpoint).filter(
        WebhookEndpoint.enabled == True
    ).all()
    
    failover_webhooks = [w for w in webhooks if "failover" in (w.events or [])]
    
    for webhook in failover_webhooks:
        await send_webhook_notification(webhook, failover_data, db, "failover")
