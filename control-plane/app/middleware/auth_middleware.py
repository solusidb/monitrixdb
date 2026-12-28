"""
HTTP middleware that enforces JWT auth when ENABLE_AUTH=true.

Public paths (health, login, Google OAuth, OpenAPI) remain open.
Destructive / irreversible mutations require access_mode=full.
"""
from __future__ import annotations

import os
import re
from typing import Iterable, Optional, Sequence, Tuple

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

PUBLIC_PATH_PREFIXES: Sequence[str] = (
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/auth/login",
    "/auth/google/login",
    "/auth/google/callback",
    "/auth/google/available",
    # Non-sensitive catalog for Create Cluster (version_matrix.yml)
    "/clusters/meta/version-matrix",
    # Optional private lab router (if present) enforces its own token/JWT checks
    "/lab",
)

# (compiled_regex, methods) — menu/view operators cannot call these
_DESTRUCTIVE_RULES: Tuple[Tuple[re.Pattern, frozenset], ...] = (
    (re.compile(r"^/clusters/[^/]+$"), frozenset({"DELETE"})),
    (re.compile(r"^/clusters/[^/]+/unregister$"), frozenset({"POST", "DELETE"})),
    (re.compile(r"^/clusters/[^/]+/failover$"), frozenset({"POST"})),
    (re.compile(r"^/clusters/[^/]+/users(/|$)"), frozenset({"POST", "PUT", "DELETE"})),
    (re.compile(r"^/clusters/[^/]+/users/[^/]+$"), frozenset({"PUT", "DELETE"})),
    (re.compile(r"^/clusters/[^/]+/users/[^/]+/(privileges|roles)/(grant|revoke)$"), frozenset({"POST"})),
    (re.compile(r"^/clusters/[^/]+/mysql/grant-"), frozenset({"POST"})),
    (re.compile(r"^/clusters/[^/]+/databases(/|$)"), frozenset({"DELETE"})),
    (re.compile(r"^/clusters/[^/]+/databases/[^/]+$"), frozenset({"DELETE"})),
    (re.compile(r"^/backups/clusters/[^/]+/restore$"), frozenset({"POST"})),
    (re.compile(r"^/backups/plans/[^/]+$"), frozenset({"DELETE"})),
    (re.compile(r"^/pitr/clusters/[^/]+/restore$"), frozenset({"POST"})),
    (re.compile(r"^/ssl/clusters/[^/]+/apply$"), frozenset({"POST"})),
    (re.compile(r"^/ssl/clusters/[^/]+/certificates/[^/]+$"), frozenset({"DELETE"})),
    (re.compile(r"^/ssl/clusters/[^/]+/certificates/[^/]+/rotate$"), frozenset({"POST"})),
    (re.compile(r"^/clusters/[^/]+/nodes/[^/]+$"), frozenset({"DELETE"})),
    (re.compile(r"^/clusters/[^/]+/nodes/[^/]+/stop$"), frozenset({"POST"})),
    (re.compile(r"^/clusters/[^/]+/(stop|reboot|cloud-stop|cloud-reboot)"), frozenset({"POST"})),
    (re.compile(r"^/audit/retention/purge$"), frozenset({"POST"})),
)


def is_destructive_request(path: str, method: str) -> bool:
    m = (method or "").upper()
    for pattern, methods in _DESTRUCTIVE_RULES:
        if m in methods and pattern.search(path):
            return True
    return False


def _is_public(path: str) -> bool:
    if path in PUBLIC_PATH_PREFIXES:
        return True
    for prefix in PUBLIC_PATH_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


class AuthEnforcementMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, enabled: bool = False, public_prefixes: Optional[Iterable[str]] = None):
        super().__init__(app)
        self.enabled = enabled
        self.public_prefixes = tuple(public_prefixes) if public_prefixes else PUBLIC_PATH_PREFIXES

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self.enabled:
            return await call_next(request)

        path = request.url.path
        if request.method == "OPTIONS" or _is_public(path):
            return await call_next(request)

        auth = request.headers.get("Authorization") or ""
        if not auth.lower().startswith("bearer "):
            return JSONResponse(
                status_code=401,
                content={"detail": "Not authenticated"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        token = auth.split(" ", 1)[1].strip()
        if not token:
            return JSONResponse(
                status_code=401,
                content={"detail": "Not authenticated"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Validate using the same helpers as Depends(get_current_user)
        from ..auth import _decode_local_jwt, _decode_keycloak_jwt

        try:
            payload = _decode_local_jwt(token)
            if payload is None:
                payload = await _decode_keycloak_jwt(token)
            if payload is None:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid token"},
                    headers={"WWW-Authenticate": "Bearer"},
                )
        except Exception as exc:
            # HTTPException from expired token etc.
            status_code = getattr(exc, "status_code", 401)
            detail = getattr(exc, "detail", "Invalid token")
            return JSONResponse(
                status_code=status_code,
                content={"detail": detail},
                headers={"WWW-Authenticate": "Bearer"},
            )

        if payload.get("must_change_password"):
            from ..services.password_policy import PASSWORD_CHANGE_ALLOWED_PATHS

            if path not in PASSWORD_CHANGE_ALLOWED_PATHS:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Password change required", "code": "password_change_required"},
                )

        access_mode = payload.get("access_mode") or "full"
        menus = payload.get("menus") or []
        capabilities = payload.get("capabilities") or []
        request.state.user = {
            "id": payload.get("user_id") or payload.get("sub") or payload.get("id"),
            "username": payload.get("username")
            or payload.get("preferred_username")
            or (payload.get("email") or "").split("@")[0],
            "email": payload.get("email"),
            "access_mode": access_mode,
            "menus": menus,
            "capabilities": capabilities if isinstance(capabilities, list) else [],
            "role_key": payload.get("role_key") or "custom",
            "roles": payload.get("roles") or [],
            "organization_id": payload.get("organization_id"),
            "is_platform_admin": bool(payload.get("is_platform_admin")),
        }

        # Enforce view-only / menu-scoped access when claims are present
        from ..services.app_users import path_allowed
        from ..services.rbac_catalog import capability_for_request, has_capability

        if not path_allowed(access_mode, menus if isinstance(menus, list) else [], path, request.method):
            detail = "Read-only access" if access_mode == "view" else "Menu access denied"
            return JSONResponse(status_code=403, content={"detail": detail})

        # Function-level capability gates (failover, delete, restore, …)
        required_cap = capability_for_request(path, request.method)
        caps_list = capabilities if isinstance(capabilities, list) else []
        if required_cap and not has_capability(access_mode, caps_list, required_cap):
            return JSONResponse(
                status_code=403,
                content={"detail": f"Missing capability: {required_cap}"},
            )

        # Legacy destructive list: still block view/menu users without matching cap
        if access_mode != "full" and is_destructive_request(path, request.method):
            if not required_cap or not has_capability(access_mode, caps_list, required_cap):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Requires full admin access or the matching capability for this action"},
                )

        return await call_next(request)


def auth_enabled() -> bool:
    # Default ON for safety; lab scripts may set ENABLE_AUTH=false explicitly.
    return os.getenv("ENABLE_AUTH", "true").lower() == "true"
