"""
Enforce multi-tenant cluster isolation on HTTP paths that embed a cluster id.

When MULTI_TENANT is off, org checks are no-ops (same as require_cluster_org_access).
"""
from __future__ import annotations

import re
from typing import Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ..database import SessionLocal
from .. import models
from ..services.tenancy import require_cluster_org_access

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
# Matches /clusters/{uuid} and /backups|pitr|ssl/clusters/{uuid}/...
_CLUSTER_IN_PATH = re.compile(rf"/clusters/({_UUID})(?:/|$)", re.IGNORECASE)
_BACKUP_PLAN = re.compile(rf"^/backups/plans/({_UUID})(?:/|$)", re.IGNORECASE)
_ALERT_RULE = re.compile(rf"^/alerts/rules/({_UUID})(?:/|$)", re.IGNORECASE)
_ALERT_INSTANCE = re.compile(rf"^/alerts/instances/({_UUID})(?:/|$)", re.IGNORECASE)
_WEBHOOK = re.compile(rf"^/alerts/webhooks/({_UUID})(?:/|$)", re.IGNORECASE)


def extract_cluster_id_from_path(path: str) -> Optional[str]:
    m = _CLUSTER_IN_PATH.search(path or "")
    return m.group(1) if m else None


class TenantIsolationMiddleware(BaseHTTPMiddleware):
    """404 for cross-tenant cluster access; also scopes backup plans / alert objects."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path
        db = SessionLocal()
        try:
            cluster_id = extract_cluster_id_from_path(path)
            if cluster_id:
                cluster = db.query(models.Cluster).filter(models.Cluster.id == cluster_id).one_or_none()
                if not cluster:
                    return JSONResponse(status_code=404, content={"detail": "Cluster not found"})
                try:
                    require_cluster_org_access(request, db, cluster)
                except Exception as exc:
                    status_code = getattr(exc, "status_code", 404)
                    detail = getattr(exc, "detail", "Cluster not found")
                    return JSONResponse(status_code=status_code, content={"detail": detail})
                request.state.cluster_id = cluster_id
                return await call_next(request)

            plan_m = _BACKUP_PLAN.match(path)
            if plan_m:
                plan = db.query(models.BackupPlan).filter(models.BackupPlan.id == plan_m.group(1)).one_or_none()
                if not plan:
                    return JSONResponse(status_code=404, content={"detail": "Backup plan not found"})
                if plan.cluster_id:
                    cluster = db.query(models.Cluster).filter(models.Cluster.id == plan.cluster_id).one_or_none()
                    if not cluster:
                        return JSONResponse(status_code=404, content={"detail": "Cluster not found"})
                    try:
                        require_cluster_org_access(request, db, cluster)
                    except Exception as exc:
                        status_code = getattr(exc, "status_code", 404)
                        detail = getattr(exc, "detail", "Cluster not found")
                        return JSONResponse(status_code=status_code, content={"detail": detail})
                return await call_next(request)

            rule_m = _ALERT_RULE.match(path)
            if rule_m and request.method in ("PUT", "PATCH", "DELETE", "POST"):
                rule = db.query(models.AlertRule).filter(models.AlertRule.id == rule_m.group(1)).one_or_none()
                if not rule:
                    return JSONResponse(status_code=404, content={"detail": "Alert rule not found"})
                if rule.cluster_id:
                    cluster = db.query(models.Cluster).filter(models.Cluster.id == rule.cluster_id).one_or_none()
                    if cluster:
                        try:
                            require_cluster_org_access(request, db, cluster)
                        except Exception as exc:
                            status_code = getattr(exc, "status_code", 404)
                            detail = getattr(exc, "detail", "Alert rule not found")
                            return JSONResponse(status_code=status_code, content={"detail": detail})
                return await call_next(request)

            inst_m = _ALERT_INSTANCE.match(path)
            if inst_m and request.method in ("PUT", "PATCH", "DELETE", "POST"):
                inst = (
                    db.query(models.AlertInstance)
                    .filter(models.AlertInstance.id == inst_m.group(1))
                    .one_or_none()
                )
                if not inst:
                    return JSONResponse(status_code=404, content={"detail": "Alert instance not found"})
                if inst.cluster_id:
                    cluster = db.query(models.Cluster).filter(models.Cluster.id == inst.cluster_id).one_or_none()
                    if cluster:
                        try:
                            require_cluster_org_access(request, db, cluster)
                        except Exception as exc:
                            status_code = getattr(exc, "status_code", 404)
                            detail = getattr(exc, "detail", "Alert instance not found")
                            return JSONResponse(status_code=status_code, content={"detail": detail})
                return await call_next(request)

            wh_m = _WEBHOOK.match(path)
            if wh_m and request.method in ("PUT", "PATCH", "DELETE", "POST"):
                from ..services.tenancy import resolve_active_organization_id

                org_id = resolve_active_organization_id(request, db)
                if org_id:
                    webhook = (
                        db.query(models.WebhookEndpoint)
                        .filter(models.WebhookEndpoint.id == wh_m.group(1))
                        .one_or_none()
                    )
                    if not webhook:
                        return JSONResponse(status_code=404, content={"detail": "Webhook not found"})
                    if webhook.project_id:
                        allowed = {
                            str(r[0])
                            for r in db.query(models.Project.id)
                            .filter(models.Project.organization_id == org_id)
                            .all()
                        }
                        if str(webhook.project_id) not in allowed:
                            return JSONResponse(status_code=404, content={"detail": "Webhook not found"})
                return await call_next(request)

            return await call_next(request)
        finally:
            db.close()
