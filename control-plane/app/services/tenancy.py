"""Multi-tenant helpers. Off by default; enable via Settings or MULTI_TENANT_ENABLED=true."""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session, Query

from .. import models

SETTING_KEY = "multi_tenant_enabled"
ORG_HEADER = "X-Organization-Id"


def _env_default_enabled() -> bool:
    return (os.getenv("MULTI_TENANT_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")


def is_multi_tenant_enabled(db: Session) -> bool:
    row = db.query(models.AppSetting).filter(models.AppSetting.key == SETTING_KEY).first()
    if row is None or row.value is None or str(row.value).strip() == "":
        return _env_default_enabled()
    return str(row.value).strip().lower() in ("1", "true", "yes", "on")


def set_multi_tenant_enabled(db: Session, enabled: bool) -> bool:
    row = db.query(models.AppSetting).filter(models.AppSetting.key == SETTING_KEY).first()
    value = "true" if enabled else "false"
    if row:
        row.value = value
    else:
        db.add(models.AppSetting(key=SETTING_KEY, value=value))
    db.commit()
    return enabled


def tenancy_status(db: Session) -> Dict[str, Any]:
    enabled = is_multi_tenant_enabled(db)
    org_count = db.query(models.Organization).count()
    return {
        "multi_tenant_enabled": enabled,
        "env_default": _env_default_enabled(),
        "organization_count": org_count,
    }


def _user_from_request(request: Optional[Request]) -> Dict[str, Any]:
    if request is None:
        return {}
    user = getattr(request.state, "user", None) or {}
    if user:
        return user
    auth = request.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        try:
            from ..auth import _decode_local_jwt

            payload = _decode_local_jwt(auth.split(" ", 1)[1].strip())
            if payload:
                return {
                    "id": payload.get("user_id") or payload.get("sub"),
                    "username": payload.get("username") or payload.get("sub"),
                    "email": payload.get("email"),
                    "access_mode": payload.get("access_mode") or "full",
                    "organization_id": payload.get("organization_id"),
                    "is_platform_admin": bool(payload.get("is_platform_admin")),
                }
        except Exception:
            return {}
    return {}


def is_platform_admin_user(user: Dict[str, Any], db: Optional[Session] = None) -> bool:
    if user.get("is_platform_admin"):
        return True
    # Built-in / full admin without org when MT off acts as platform admin
    if db is not None and not is_multi_tenant_enabled(db):
        return (user.get("access_mode") or "full").lower() == "full"
    uid = user.get("id") or user.get("user_id")
    if db is not None and uid:
        row = db.query(models.AppUser).filter(models.AppUser.id == str(uid)).first()
        if row and (row.is_platform_admin or row.is_builtin):
            return True
    # No auth / open mode
    if not user:
        return True
    return False


def resolve_active_organization_id(
    request: Optional[Request],
    db: Session,
) -> Optional[str]:
    """
    When multi-tenant is off → None (no filtering).
    When on:
      - tenant user → their organization_id
      - platform admin → X-Organization-Id header if set, else None (all orgs)
    """
    if not is_multi_tenant_enabled(db):
        return None

    user = _user_from_request(request)
    header_org = None
    if request is not None:
        header_org = (request.headers.get(ORG_HEADER) or "").strip() or None

    if is_platform_admin_user(user, db):
        if header_org:
            org = db.query(models.Organization).filter(models.Organization.id == header_org).first()
            if not org:
                # Ignore stale/foreign ids (e.g. Tenant Admin portal wrote a different UUID
                # into the same localStorage key). Fall back to all-orgs view.
                return None
            return str(org.id)
        return None

    org_id = user.get("organization_id")
    if not org_id and user.get("id"):
        row = db.query(models.AppUser).filter(models.AppUser.id == str(user["id"])).first()
        if row and row.organization_id:
            org_id = row.organization_id
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not assigned to an organization. Ask a platform admin to assign a tenant.",
        )
    return str(org_id)


def ensure_org_and_default_project(
    db: Session,
    *,
    name: str = "My Company",
    project_name: str = "Default Project",
) -> Tuple[models.Organization, models.Project]:
    org = models.Organization(name=name.strip() or "My Company")
    db.add(org)
    db.flush()
    project = models.Project(organization_id=org.id, name=project_name)
    db.add(project)
    db.flush()
    return org, project


def get_or_create_primary_org(db: Session) -> Tuple[models.Organization, models.Project]:
    org = db.query(models.Organization).order_by(models.Organization.created_at.asc()).first()
    if not org:
        org, project = ensure_org_and_default_project(db)
        db.commit()
        db.refresh(org)
        db.refresh(project)
        return org, project
    project = (
        db.query(models.Project)
        .filter(models.Project.organization_id == org.id)
        .order_by(models.Project.created_at.asc())
        .first()
    )
    if not project:
        project = models.Project(organization_id=org.id, name="Default Project")
        db.add(project)
        db.commit()
        db.refresh(project)
    return org, project


def default_project_for_org(db: Session, organization_id: str) -> models.Project:
    project = (
        db.query(models.Project)
        .filter(models.Project.organization_id == organization_id)
        .order_by(models.Project.created_at.asc())
        .first()
    )
    if not project:
        project = models.Project(organization_id=organization_id, name="Default Project")
        db.add(project)
        db.commit()
        db.refresh(project)
    return project


def filter_clusters_by_org(query: Query, organization_id: Optional[str]) -> Query:
    if not organization_id:
        return query
    return (
        query.join(models.Project, models.Cluster.project_id == models.Project.id)
        .filter(models.Project.organization_id == organization_id)
    )


def cluster_ids_subquery(db: Session, organization_id: str):
    """Subquery of cluster UUIDs belonging to an organization."""
    return (
        db.query(models.Cluster.id)
        .join(models.Project, models.Cluster.project_id == models.Project.id)
        .filter(models.Project.organization_id == organization_id)
    )


def project_ids_subquery(db: Session, organization_id: str):
    return db.query(models.Project.id).filter(models.Project.organization_id == organization_id)


def org_user_ids(db: Session, organization_id: str) -> List[str]:
    # AppUser.organization_id is stored as text; Organization.id may be UUID.
    from sqlalchemy import cast, String

    rows = (
        db.query(models.AppUser.id)
        .filter(cast(models.AppUser.organization_id, String) == str(organization_id))
        .all()
    )
    return [str(r[0]) for r in rows if r[0]]


def filter_column_by_org_clusters(query: Query, column, db: Session, organization_id: Optional[str]) -> Query:
    """Keep rows whose cluster_id belongs to the org. Null cluster_id rows are excluded when scoped."""
    if not organization_id:
        return query
    return query.filter(column.in_(cluster_ids_subquery(db, organization_id)))


def filter_jobs_by_org(query: Query, db: Session, organization_id: Optional[str]) -> Query:
    return filter_column_by_org_clusters(query, models.Job.cluster_id, db, organization_id)


def filter_alert_instances_by_org(query: Query, db: Session, organization_id: Optional[str]) -> Query:
    return filter_column_by_org_clusters(query, models.AlertInstance.cluster_id, db, organization_id)


def filter_alert_rules_by_org(query: Query, db: Session, organization_id: Optional[str]) -> Query:
    """Cluster-scoped rules for the org, plus global (null cluster_id) defaults."""
    if not organization_id:
        return query
    from sqlalchemy import or_

    return query.filter(
        or_(
            models.AlertRule.cluster_id.is_(None),
            models.AlertRule.cluster_id.in_(cluster_ids_subquery(db, organization_id)),
        )
    )


def filter_webhooks_by_org(query: Query, db: Session, organization_id: Optional[str]) -> Query:
    """Project-scoped webhooks for the org, plus global (null project_id)."""
    if not organization_id:
        return query
    from sqlalchemy import or_

    return query.filter(
        or_(
            models.WebhookEndpoint.project_id.is_(None),
            models.WebhookEndpoint.project_id.in_(project_ids_subquery(db, organization_id)),
        )
    )


def filter_audit_logs_by_org(query: Query, db: Session, organization_id: Optional[str]) -> Query:
    """
    Scope audit rows by stamped organization_id, cluster path, or tenant user.
    When org is set, platform-wide noise without those signals is hidden.
    """
    if not organization_id:
        return query
    from sqlalchemy import or_, cast, String, func

    details_org = models.AuditLog.details.op("->>")("organization_id")
    details_cluster = models.AuditLog.details.op("->>")("cluster_id")
    cluster_id_as_text = (
        db.query(cast(models.Cluster.id, String))
        .join(models.Project, models.Cluster.project_id == models.Project.id)
        .filter(models.Project.organization_id == organization_id)
    )
    path_cluster = func.substring(models.AuditLog.path, "/clusters/([0-9a-fA-F-]{36})")
    clauses = [
        details_org == str(organization_id),
        details_cluster.in_(cluster_id_as_text),
        path_cluster.in_(cluster_id_as_text),
    ]
    user_ids = org_user_ids(db, organization_id)
    if user_ids:
        clauses.append(models.AuditLog.user_id.in_(user_ids))
    return query.filter(or_(*clauses))


def cluster_in_organization(db: Session, cluster: models.Cluster, organization_id: Optional[str]) -> bool:
    if not organization_id:
        return True
    project = db.query(models.Project).filter(models.Project.id == cluster.project_id).first()
    if not project:
        return False
    return str(project.organization_id) == str(organization_id)


def require_cluster_org_access(
    request: Request,
    db: Session,
    cluster: models.Cluster,
) -> None:
    org_id = resolve_active_organization_id(request, db)
    if org_id and not cluster_in_organization(db, cluster, org_id):
        raise HTTPException(status_code=404, detail="Cluster not found")


def get_cluster_or_404(
    request: Request,
    db: Session,
    cluster_id: str,
) -> models.Cluster:
    """Load cluster and enforce tenant org isolation (404 if missing or wrong org)."""
    cluster = db.query(models.Cluster).filter(models.Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    require_cluster_org_access(request, db, cluster)
    return cluster


def require_job_org_access(request: Request, db: Session, job: models.Job) -> None:
    org_id = resolve_active_organization_id(request, db)
    if not org_id:
        return
    if not job.cluster_id:
        raise HTTPException(status_code=404, detail="Task not found")
    cluster = db.query(models.Cluster).filter(models.Cluster.id == job.cluster_id).first()
    if not cluster or not cluster_in_organization(db, cluster, org_id):
        raise HTTPException(status_code=404, detail="Task not found")


def list_organizations(db: Session) -> List[models.Organization]:
    return db.query(models.Organization).order_by(models.Organization.name.asc()).all()
