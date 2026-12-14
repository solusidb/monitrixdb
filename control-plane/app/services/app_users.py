"""Dashboard operator users (Settings → Users & access)."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from ..models import AppUser, gen_uuid
from .rbac_catalog import ROLE_TEMPLATES, normalize_capabilities

ACCESS_MODES = ("full", "view", "menu")
ROLE_KEYS = tuple(ROLE_TEMPLATES.keys())

DASHBOARD_MENUS: List[Dict[str, str]] = [
    {"key": "dashboard", "label": "Dashboard", "path": "/"},
    {"key": "clusters", "label": "Clusters", "path": "/clusters"},
    {"key": "nodes", "label": "Nodes", "path": "/nodes"},
    {"key": "tasks", "label": "Tasks & Jobs", "path": "/tasks"},
    {"key": "operations", "label": "Operations", "path": "/operations"},
    {"key": "security", "label": "Security", "path": "/security"},
    {"key": "monitoring", "label": "Monitoring", "path": "/monitoring"},
    {"key": "audit", "label": "Audit Logs", "path": "/audit"},
    {"key": "users", "label": "DB Users", "path": "/users"},
    {"key": "settings", "label": "Settings", "path": "/settings"},
]

MENU_KEYS = {m["key"] for m in DASHBOARD_MENUS}

# Backend API path prefix → required menu key (longest match wins).
# "_self" = any authenticated user. Multi-menu paths use API_PREFIX_ALT_MENUS.
API_PREFIX_TO_MENU: Sequence[tuple[str, str]] = (
    ("/auth/users", "settings"),
    ("/auth/password", "_self"),
    ("/auth/me", "_self"),
    ("/clusters", "clusters"),
    ("/nodes", "nodes"),
    ("/tasks", "tasks"),
    ("/jobs", "tasks"),
    ("/operations", "operations"),
    ("/security", "security"),
    ("/monitoring", "monitoring"),
    ("/metrics", "monitoring"),
    ("/prometheus", "monitoring"),
    ("/audit", "audit"),
    # Topbar notifications — any logged-in operator
    ("/alerts", "_self"),
    # Create Cluster needs default project + profiles; Settings also uses them
    ("/profiles", "clusters"),
    ("/projects", "clusters"),
    # Tenant switcher in topbar — any logged-in operator
    ("/organizations", "_self"),
    ("/backups", "clusters"),
    ("/databases", "clusters"),
)

# Paths that accept ANY of these menus (checked after exact prefix map above when marked)
# Kept for settings users who lack "clusters" but manage profiles/projects from Settings.
API_PREFIX_ALT_MENUS: Sequence[tuple[str, frozenset]] = (
    ("/profiles", frozenset({"clusters", "settings"})),
    ("/projects", frozenset({"clusters", "settings"})),
)

_PBKDF2_ROUNDS = 200_000
DEFAULT_USERNAME = os.getenv("DEFAULT_USERNAME", "admin")
DEFAULT_PASSWORD = os.getenv("DEFAULT_PASSWORD", "ChangeMe-MonitrixDB-Now!")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _PBKDF2_ROUNDS).hex()
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, digest = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
        return hmac.compare_digest(check, digest)
    except (TypeError, ValueError):
        return False


def normalize_menus(menus: Optional[List[str]]) -> List[str]:
    if not menus:
        return []
    out: List[str] = []
    for m in menus:
        key = str(m or "").strip().lower()
        if key in MENU_KEYS and key not in out:
            out.append(key)
    return out


def ensure_builtin_admin(db: Session) -> AppUser:
    """Create seed admin if missing (password login via DEFAULT_* still works via auth router)."""
    user = db.query(AppUser).filter(AppUser.username == DEFAULT_USERNAME).first()
    if user:
        if user.is_builtin and not getattr(user, "is_platform_admin", False):
            user.is_platform_admin = True
            db.commit()
        return user
    user = AppUser(
        id=gen_uuid(),
        username=DEFAULT_USERNAME,
        email=None,
        password_hash=None,  # falls back to env / local_admin_password.json in auth router
        auth_source="password",
        access_mode="full",
        allowed_menus=[],
        role_key="admin",
        capabilities=list(ROLE_TEMPLATES["admin"]["capabilities"]),
        is_active=True,
        is_builtin=True,
        is_platform_admin=True,
        display_name="Administrator",
    )
    db.add(user)
    db.commit()
    return find_by_username(db, DEFAULT_USERNAME) or user


def user_to_dict(user: AppUser) -> Dict[str, Any]:
    role_key = (getattr(user, "role_key", None) or "custom").lower()
    if role_key not in ROLE_KEYS:
        role_key = "custom"
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "display_name": user.display_name,
        "auth_source": user.auth_source,
        "access_mode": user.access_mode,
        "allowed_menus": list(user.allowed_menus or []),
        "role_key": role_key,
        "capabilities": normalize_capabilities(getattr(user, "capabilities", None) or []),
        "is_active": bool(user.is_active),
        "is_builtin": bool(user.is_builtin),
        "has_password": bool(user.password_hash),
        "organization_id": getattr(user, "organization_id", None),
        "is_platform_admin": bool(getattr(user, "is_platform_admin", False) or user.is_builtin),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
    }


def claims_for_user(user: AppUser) -> Dict[str, Any]:
    mode = (user.access_mode or "full").lower()
    if mode not in ACCESS_MODES:
        mode = "full"
    menus = normalize_menus(user.allowed_menus) if mode == "menu" else []
    caps = normalize_capabilities(getattr(user, "capabilities", None) or [])
    if mode == "full":
        caps = normalize_capabilities(list(ROLE_TEMPLATES["admin"]["capabilities"]))
    elif mode == "view":
        caps = []
    role_key = (getattr(user, "role_key", None) or "custom").lower()
    if role_key not in ROLE_KEYS:
        role_key = "custom"
    roles = ["admin"] if mode == "full" else (["viewer"] if mode == "view" else ["operator"])
    return {
        "access_mode": mode,
        "menus": menus,
        "capabilities": caps,
        "role_key": role_key,
        "roles": roles,
        "user_id": user.id,
        "organization_id": getattr(user, "organization_id", None),
        "is_platform_admin": bool(getattr(user, "is_platform_admin", False) or user.is_builtin),
    }


def ensure_rbac_columns(engine) -> None:
    """Idempotent ADD COLUMN for deployments that stamped alembic without running 0021."""
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE app_users ADD COLUMN IF NOT EXISTS role_key "
                "VARCHAR(64) NOT NULL DEFAULT 'custom'"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE app_users ADD COLUMN IF NOT EXISTS capabilities "
                "JSON NOT NULL DEFAULT '[]'"
            )
        )


def find_by_username(db: Session, username: str) -> Optional[AppUser]:
    if not username:
        return None
    raw = username.strip()
    user = db.query(AppUser).filter(AppUser.username == raw).first()
    if user:
        return user
    # Case-insensitive username match
    user = db.query(AppUser).filter(AppUser.username.ilike(raw)).first()
    if user:
        return user
    return None


def find_by_email(db: Session, email: str) -> Optional[AppUser]:
    if not email:
        return None
    return db.query(AppUser).filter(AppUser.email == email.strip().lower()).first()


def find_by_login(db: Session, login: str) -> Optional[AppUser]:
    """Resolve dashboard user by username or email (login form accepts either)."""
    if not login:
        return None
    user = find_by_username(db, login)
    if user:
        return user
    if "@" in login:
        return find_by_email(db, login)
    return None


def menus_for_api_path(path: str) -> Optional[frozenset]:
    """
    Return the set of menu keys that may access this API path.
    None → unrestricted among authenticated users (caller treats as allow).
    frozenset({'_self'}) → any authenticated user.
    """
    if path in ("/", "/health") or path.startswith("/health"):
        return None
    if path.startswith("/docs") or path.startswith("/redoc") or path.startswith("/openapi"):
        return None
    for prefix, alts in API_PREFIX_ALT_MENUS:
        if path == prefix or path.startswith(prefix + "/"):
            return alts
    for prefix, menu in API_PREFIX_TO_MENU:
        if path == prefix or path.startswith(prefix + "/"):
            return frozenset({menu})
    if path.startswith("/auth/"):
        return frozenset({"_self"})
    return frozenset({"clusters"})


def menu_for_api_path(path: str) -> Optional[str]:
    """Return a single menu key for an API path (first/primary), or None if unrestricted."""
    menus = menus_for_api_path(path)
    if menus is None:
        return None
    if "_self" in menus:
        return "_self"
    # Prefer clusters when both clusters+settings are accepted
    if "clusters" in menus:
        return "clusters"
    return next(iter(menus), "clusters")


def path_allowed(access_mode: str, menus: List[str], path: str, method: str) -> bool:
    mode = (access_mode or "full").lower()
    if mode == "full":
        return True
    m = method.upper()
    if mode == "view":
        return m in ("GET", "HEAD", "OPTIONS")
    # menu-scoped
    required = menus_for_api_path(path)
    if required is None or "_self" in required:
        return True
    allowed = set(menus or [])
    if required.isdisjoint(allowed):
        return False
    return True
