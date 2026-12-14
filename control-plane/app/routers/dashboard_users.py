"""CRUD for dashboard operator users (Settings → Users & access)."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import SessionLocal
from .. import models
from ..models import AppUser, gen_uuid
from ..services.app_users import (
    ACCESS_MODES,
    DASHBOARD_MENUS,
    ROLE_KEYS,
    ensure_builtin_admin,
    find_by_email,
    find_by_username,
    hash_password,
    normalize_menus,
    user_to_dict,
)
from ..services.rbac_catalog import (
    apply_role_template,
    catalog_payload,
    normalize_capabilities,
)
from ..services.audit_logger import AuditLogger
from ..services import tenancy


def _validate_org(db, organization_id: Optional[str]) -> Optional[str]:
    if not organization_id:
        return None
    org = db.query(models.Organization).filter(models.Organization.id == organization_id).first()
    if not org:
        raise HTTPException(400, "Organization not found")
    return str(org.id)

router = APIRouter(prefix="/auth", tags=["dashboard-users"])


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


class AppUserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=128)
    email: Optional[str] = None
    display_name: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=8)
    auth_source: str = "password"  # password|google|both
    role_key: str = "custom"  # admin|viewer|operator|dba|custom
    access_mode: str = "view"
    allowed_menus: List[str] = Field(default_factory=list)
    capabilities: List[str] = Field(default_factory=list)
    is_active: bool = True
    organization_id: Optional[str] = None
    is_platform_admin: bool = False


class AppUserUpdate(BaseModel):
    email: Optional[str] = None
    display_name: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=8)
    auth_source: Optional[str] = None
    role_key: Optional[str] = None
    access_mode: Optional[str] = None
    allowed_menus: Optional[List[str]] = None
    capabilities: Optional[List[str]] = None
    is_active: Optional[bool] = None
    organization_id: Optional[str] = None
    is_platform_admin: Optional[bool] = None


def _resolve_access_fields(
    *,
    role_key: Optional[str],
    access_mode: Optional[str],
    allowed_menus: Optional[List[str]],
    capabilities: Optional[List[str]],
    apply_template: bool,
) -> tuple[str, str, List[str], List[str]]:
    """Return (role_key, access_mode, menus, capabilities)."""
    key = (role_key or "custom").strip().lower()
    if key not in ROLE_KEYS:
        raise HTTPException(400, f"role_key must be one of: {', '.join(ROLE_KEYS)}")

    if apply_template and key != "custom":
        tpl = apply_role_template(key)
        return tpl["role_key"], tpl["access_mode"], list(tpl["menus"]), list(tpl["capabilities"])

    mode = (access_mode or "view").lower()
    if mode not in ACCESS_MODES:
        raise HTTPException(400, f"access_mode must be one of: {', '.join(ACCESS_MODES)}")
    menus = normalize_menus(allowed_menus) if mode == "menu" else []
    if mode == "menu" and not menus:
        raise HTTPException(400, "Select at least one menu for menu-scoped access")
    caps = normalize_capabilities(capabilities)
    if mode == "full":
        caps = normalize_capabilities(list(apply_role_template("admin")["capabilities"]))
        menus = []
    elif mode == "view":
        caps = []
        menus = []
    return key, mode, menus, caps


def _require_full_admin(request: Request) -> dict:
    user = getattr(request.state, "user", None) or {}
    if not user:
        # Auth middleware may be off — still honor Bearer claims when present
        auth = request.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            try:
                from ..auth import _decode_local_jwt
                payload = _decode_local_jwt(auth.split(" ", 1)[1].strip())
                if payload:
                    user = {
                        "id": payload.get("user_id") or payload.get("sub"),
                        "username": payload.get("username") or payload.get("sub"),
                        "email": payload.get("email"),
                        "access_mode": payload.get("access_mode") or "full",
                        "menus": payload.get("menus") or [],
                        "organization_id": payload.get("organization_id"),
                        "is_platform_admin": bool(payload.get("is_platform_admin")),
                    }
            except Exception:
                user = {}
    elif isinstance(user, dict):
        # Ensure tenancy claims present when middleware set a partial user
        if "is_platform_admin" not in user or "organization_id" not in user:
            auth = request.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                try:
                    from ..auth import _decode_local_jwt
                    payload = _decode_local_jwt(auth.split(" ", 1)[1].strip()) or {}
                    user = {
                        **user,
                        "organization_id": user.get("organization_id") or payload.get("organization_id"),
                        "is_platform_admin": bool(
                            user.get("is_platform_admin")
                            if user.get("is_platform_admin") is not None
                            else payload.get("is_platform_admin")
                        ),
                    }
                except Exception:
                    pass
    if not user:
        return {"access_mode": "full", "username": "admin", "is_platform_admin": True}
    mode = (user.get("access_mode") or "full").lower()
    if mode != "full":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Full access required to manage users")
    return user


@router.get("/menus")
def list_dashboard_menus():
    """Catalog of assignable sidebar menus."""
    return {"menus": DASHBOARD_MENUS}


@router.get("/rbac-catalog")
def list_rbac_catalog():
    """Menus + role templates + function capabilities for the access UI."""
    payload = catalog_payload()
    payload["menus"] = DASHBOARD_MENUS
    return payload


@router.get("/users")
def list_app_users(request: Request, db: Session = Depends(get_db)):
    _require_full_admin(request)
    ensure_builtin_admin(db)
    rows = db.query(AppUser).order_by(AppUser.username.asc()).all()
    org_id = tenancy.resolve_active_organization_id(request, db)
    if org_id:
        # Tenant-scoped view: only operators belonging to this org.
        # Platform / built-in admins are global and must not appear "inside" a tenant.
        rows = [
            u
            for u in rows
            if (not getattr(u, "is_platform_admin", False))
            and (not getattr(u, "is_builtin", False))
            and u.organization_id
            and str(u.organization_id) == str(org_id)
        ]
    return {"users": [user_to_dict(u) for u in rows]}


@router.post("/users", status_code=201)
def create_app_user(body: AppUserCreate, request: Request, db: Session = Depends(get_db)):
    actor = _require_full_admin(request)
    ensure_builtin_admin(db)

    username = body.username.strip()
    if find_by_username(db, username):
        raise HTTPException(400, "Username already exists")

    email = body.email.strip().lower() if body.email else None
    if email and find_by_email(db, email):
        raise HTTPException(400, "Email already exists")

    auth_source = (body.auth_source or "password").lower()
    if auth_source not in ("password", "google", "both"):
        raise HTTPException(400, "auth_source must be password, google, or both")

    if auth_source in ("password", "both") and not body.password:
        raise HTTPException(400, "Password is required for password login")
    if auth_source in ("google", "both") and not email:
        raise HTTPException(400, "Email is required for Google login")

    role_key, mode, menus, caps = _resolve_access_fields(
        role_key=body.role_key,
        access_mode=body.access_mode,
        allowed_menus=body.allowed_menus,
        capabilities=body.capabilities,
        apply_template=(body.role_key or "custom").lower() != "custom",
    )

    actor_is_platform = tenancy.is_platform_admin_user(actor, db)
    scoped_org = tenancy.resolve_active_organization_id(request, db)
    # Tenant context (header or tenant-bound actor): always bind to that org; never create platform admins.
    if scoped_org and not actor_is_platform:
        # Tenant operator creating peers
        org_id = scoped_org
        is_plat = False
    elif scoped_org and actor_is_platform:
        # Platform admin viewing a single tenant
        org_id = scoped_org
        is_plat = False
    else:
        org_id = _validate_org(db, body.organization_id)
        is_plat = bool(body.is_platform_admin) if actor_is_platform else False
        if tenancy.is_multi_tenant_enabled(db) and not is_plat and not org_id:
            raise HTTPException(400, "Assign an organization for tenant users (or mark as platform admin)")

    user = AppUser(
        id=gen_uuid(),
        username=username,
        email=email,
        password_hash=hash_password(body.password) if body.password else None,
        auth_source=auth_source,
        access_mode=mode,
        allowed_menus=menus,
        role_key=role_key,
        capabilities=caps,
        is_active=body.is_active,
        is_builtin=False,
        display_name=(body.display_name or username).strip(),
        organization_id=None if is_plat else org_id,
        is_platform_admin=is_plat,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    AuditLogger.log_user_action(
        action="app_user_created",
        user={"id": actor.get("id"), "username": actor.get("username"), "email": actor.get("email")},
        request=request,
        status="success",
        details={"created_username": username, "access_mode": mode, "role_key": role_key},
    )
    return user_to_dict(user)


@router.patch("/users/{user_id}")
def update_app_user(user_id: str, body: AppUserUpdate, request: Request, db: Session = Depends(get_db)):
    actor = _require_full_admin(request)
    user = db.query(AppUser).filter(AppUser.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")

    if body.email is not None:
        email = body.email.strip().lower() if body.email else None
        if email:
            other = find_by_email(db, email)
            if other and other.id != user.id:
                raise HTTPException(400, "Email already exists")
        user.email = email

    if body.display_name is not None:
        user.display_name = body.display_name.strip() or user.username

    if body.auth_source is not None:
        src = body.auth_source.lower()
        if src not in ("password", "google", "both"):
            raise HTTPException(400, "Invalid auth_source")
        user.auth_source = src

    dump = body.model_dump(exclude_unset=True)
    if any(k in dump for k in ("role_key", "access_mode", "allowed_menus", "capabilities")):
        next_role = dump.get("role_key", getattr(user, "role_key", None) or "custom")
        apply_tpl = "role_key" in dump and str(next_role).lower() != "custom"
        role_key, mode, menus, caps = _resolve_access_fields(
            role_key=next_role,
            access_mode=dump.get("access_mode", user.access_mode),
            allowed_menus=dump.get("allowed_menus", list(user.allowed_menus or [])),
            capabilities=dump.get("capabilities", list(getattr(user, "capabilities", None) or [])),
            apply_template=apply_tpl,
        )
        if user.is_builtin and mode != "full":
            raise HTTPException(400, "Built-in admin must keep full access")
        user.role_key = role_key
        user.access_mode = mode
        user.allowed_menus = menus
        user.capabilities = caps

    if body.is_active is not None:
        if user.is_builtin and not body.is_active:
            raise HTTPException(400, "Cannot deactivate the built-in admin")
        user.is_active = body.is_active

    if body.is_platform_admin is not None:
        if user.is_builtin and not body.is_platform_admin:
            raise HTTPException(400, "Built-in admin must remain a platform admin")
        user.is_platform_admin = bool(body.is_platform_admin)
        if user.is_platform_admin:
            user.organization_id = None

    if "organization_id" in body.model_dump(exclude_unset=True):
        if user.is_platform_admin or user.is_builtin:
            user.organization_id = None
        else:
            org_id = _validate_org(db, body.organization_id or None)
            if tenancy.is_multi_tenant_enabled(db) and not org_id:
                raise HTTPException(400, "Tenant users require an organization")
            user.organization_id = org_id

    if body.password:
        user.password_hash = hash_password(body.password)
        if user.auth_source == "google":
            user.auth_source = "both"

    db.commit()
    db.refresh(user)

    AuditLogger.log_user_action(
        action="app_user_updated",
        user={"id": actor.get("id"), "username": actor.get("username"), "email": actor.get("email")},
        request=request,
        status="success",
        details={"user_id": user_id, "username": user.username},
    )
    return user_to_dict(user)


@router.delete("/users/{user_id}")
def delete_app_user(user_id: str, request: Request, db: Session = Depends(get_db)):
    actor = _require_full_admin(request)
    user = db.query(AppUser).filter(AppUser.id == user_id).first()
    if not user:
        raise HTTPException(404, "User not found")
    if user.is_builtin:
        raise HTTPException(400, "Cannot delete the built-in admin")
    username = user.username
    db.delete(user)
    db.commit()
    AuditLogger.log_user_action(
        action="app_user_deleted",
        user={"id": actor.get("id"), "username": actor.get("username"), "email": actor.get("email")},
        request=request,
        status="success",
        details={"deleted_username": username},
    )
    return {"ok": True}
