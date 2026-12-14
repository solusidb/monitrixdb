"""Company / organization profile + multi-tenant management."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import SessionLocal
from .. import models
from ..services.audit_logger import AuditLogger
from ..services import tenancy

router = APIRouter(prefix="/organizations", tags=["organizations"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class CompanyProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1)
    legal_name: Optional[str] = None
    website: Optional[str] = None
    primary_domain: Optional[str] = None
    industry: Optional[str] = None
    country: Optional[str] = None
    timezone: Optional[str] = None
    support_email: Optional[str] = None
    contact_name: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    address: Optional[str] = None
    logo_url: Optional[str] = None
    description: Optional[str] = None


class MultiTenantUpdate(BaseModel):
    enabled: bool


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    legal_name: Optional[str] = None
    primary_domain: Optional[str] = None
    description: Optional[str] = None


def _org_to_dict(org: models.Organization, project: Optional[models.Project] = None) -> dict:
    from ..services.tenant_technologies import parse_allowed_technologies
    from ..services.tenant_license import license_snapshot

    snap = license_snapshot(org)
    return {
        "id": org.id,
        "name": org.name,
        "legal_name": org.legal_name,
        "website": org.website,
        "primary_domain": org.primary_domain,
        "industry": org.industry,
        "country": org.country,
        "timezone": org.timezone,
        "support_email": org.support_email,
        "contact_name": org.contact_name,
        "contact_email": org.contact_email,
        "contact_phone": org.contact_phone,
        "address": org.address,
        "logo_url": org.logo_url,
        "description": org.description,
        "created_at": org.created_at.isoformat() if org.created_at else None,
        "updated_at": org.updated_at.isoformat() if getattr(org, "updated_at", None) else None,
        "project_id": project.id if project else None,
        "project_name": project.name if project else None,
        # AI token quota (synced from Tenant Admin)
        "token_limit": snap["token_limit"],
        "tokens_used": snap["tokens_used"],
        "ai_token_limit": snap["ai_token_limit"],
        "ai_tokens_used": snap["ai_tokens_used"],
        "license_key": snap["license_key"],
        "license_features": snap["license_features"],
        "features_enabled": snap["features_enabled"],
        "ai_allowed": snap["ai_allowed"],
        # NULL = all technologies; list = allowlist controlled from Tenant Admin
        "allowed_technologies": parse_allowed_technologies(
            getattr(org, "allowed_technologies", None)
        ),
    }


def _require_writable(request: Request) -> None:
    user = tenancy._user_from_request(request)
    mode = (user.get("access_mode") or "full").lower()
    if mode == "view":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Read-only access")


def _require_platform_admin(request: Request, db: Session) -> dict:
    user = tenancy._user_from_request(request)
    if not user:
        return {"access_mode": "full", "is_platform_admin": True, "username": "admin"}
    if not tenancy.is_platform_admin_user(user, db):
        raise HTTPException(status_code=403, detail="Platform admin required")
    return user


@router.get("/tenancy")
def get_tenancy_settings(db: Session = Depends(get_db)):
    """Multi-tenant on/off status (configurable)."""
    return tenancy.tenancy_status(db)


@router.put("/tenancy")
def update_tenancy_settings(
    body: MultiTenantUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    actor = _require_platform_admin(request, db)
    enabled = tenancy.set_multi_tenant_enabled(db, bool(body.enabled))
    AuditLogger.log_user_action(
        action="multi_tenant_toggled",
        user={"id": actor.get("id"), "username": actor.get("username"), "email": actor.get("email")},
        request=request,
        status="success",
        details={"multi_tenant_enabled": enabled},
    )
    return tenancy.tenancy_status(db)


@router.get("")
def list_organizations(request: Request, db: Session = Depends(get_db)):
    """List tenants. When multi-tenant is off, returns the single primary org."""
    if not tenancy.is_multi_tenant_enabled(db):
        org, project = tenancy.get_or_create_primary_org(db)
        return {"multi_tenant_enabled": False, "organizations": [_org_to_dict(org, project)]}

    user = tenancy._user_from_request(request)
    if tenancy.is_platform_admin_user(user, db):
        orgs = tenancy.list_organizations(db)
        out = []
        for org in orgs:
            project = tenancy.default_project_for_org(db, org.id)
            out.append(_org_to_dict(org, project))
        return {"multi_tenant_enabled": True, "organizations": out}

    org_id = tenancy.resolve_active_organization_id(request, db)
    org = db.query(models.Organization).filter(models.Organization.id == org_id).first()
    if not org:
        raise HTTPException(404, "Organization not found")
    project = tenancy.default_project_for_org(db, org.id)
    return {"multi_tenant_enabled": True, "organizations": [_org_to_dict(org, project)]}


@router.post("", status_code=201)
def create_organization(
    body: OrganizationCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    if not tenancy.is_multi_tenant_enabled(db):
        raise HTTPException(
            400,
            "Enable multi-tenant mode first (Settings → Tenancy)",
        )
    actor = _require_platform_admin(request, db)
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Organization name is required")
    org, project = tenancy.ensure_org_and_default_project(db, name=name)
    if body.legal_name:
        org.legal_name = body.legal_name.strip() or None
    if body.primary_domain:
        org.primary_domain = body.primary_domain.strip() or None
    if body.description:
        org.description = body.description.strip() or None
    db.commit()
    db.refresh(org)
    db.refresh(project)
    AuditLogger.log_user_action(
        action="organization_created",
        user={"id": actor.get("id"), "username": actor.get("username"), "email": actor.get("email")},
        request=request,
        status="success",
        details={"organization_id": org.id, "name": org.name},
    )
    return _org_to_dict(org, project)


@router.get("/current")
def get_current_organization(request: Request, db: Session = Depends(get_db)):
    """Company profile for the active tenant (or primary org when MT off)."""
    if tenancy.is_multi_tenant_enabled(db):
        org_id = tenancy.resolve_active_organization_id(request, db)
        if org_id:
            org = db.query(models.Organization).filter(models.Organization.id == org_id).first()
            if not org:
                raise HTTPException(404, "Organization not found")
            project = tenancy.default_project_for_org(db, org.id)
            return {**_org_to_dict(org, project), "multi_tenant_enabled": True}
        # Platform admin without selected org → primary
        org, project = tenancy.get_or_create_primary_org(db)
        return {**_org_to_dict(org, project), "multi_tenant_enabled": True}

    org, project = tenancy.get_or_create_primary_org(db)
    return {**_org_to_dict(org, project), "multi_tenant_enabled": False}


@router.patch("/current")
def update_current_organization(
    body: CompanyProfileUpdate,
    request: Request,
    db: Session = Depends(get_db),
):
    _require_writable(request)
    if tenancy.is_multi_tenant_enabled(db):
        org_id = tenancy.resolve_active_organization_id(request, db)
        if not org_id:
            org, project = tenancy.get_or_create_primary_org(db)
        else:
            org = db.query(models.Organization).filter(models.Organization.id == org_id).first()
            if not org:
                raise HTTPException(404, "Organization not found")
            project = tenancy.default_project_for_org(db, org.id)
    else:
        org, project = tenancy.get_or_create_primary_org(db)

    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        name = str(data["name"]).strip()
        if not name:
            raise HTTPException(400, "Company name is required")
        org.name = name
        data.pop("name")
    for key, value in data.items():
        if hasattr(org, key):
            if isinstance(value, str):
                value = value.strip() or None
            setattr(org, key, value)
    db.commit()
    db.refresh(org)

    actor = tenancy._user_from_request(request)
    AuditLogger.log_user_action(
        action="company_profile_updated",
        user={
            "id": actor.get("id"),
            "username": actor.get("username"),
            "email": actor.get("email"),
        },
        request=request,
        status="success",
        details={"organization_id": org.id, "name": org.name},
    )
    return {**_org_to_dict(org, project), "multi_tenant_enabled": tenancy.is_multi_tenant_enabled(db)}
