"""
JWT authentication for the control-plane API.

Validates tokens issued by /auth/login and Google SSO (HS256 + JWT_SECRET).
Optionally falls back to Keycloak (RS256) when KEYCLOAK_URL is reachable.
"""
from __future__ import annotations

import os
from typing import Optional

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

KEYCLOAK_URL = os.getenv("KEYCLOAK_URL", "").rstrip("/")
KEYCLOAK_REALM = os.getenv("KEYCLOAK_REALM", "dbaas")
KEYCLOAK_CLIENT_ID = os.getenv("KEYCLOAK_CLIENT_ID", "dbaas-api")

JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-key-change-in-production")
JWT_ALGORITHM = "HS256"

# auto_error=False so missing header becomes our 401 (clearer for API clients)
security = HTTPBearer(auto_error=False)


async def get_keycloak_public_key():
    """Fetch JWKS from Keycloak when configured."""
    if not KEYCLOAK_URL:
        return None
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(
                f"{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}/protocol/openid_connect/certs"
            )
            if response.status_code == 200:
                return response.json()
    except Exception:
        return None
    return None


def _decode_local_jwt(token: str) -> Optional[dict]:
    """Decode HS256 tokens issued by the local auth router."""
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        return None


async def _decode_keycloak_jwt(token: str) -> Optional[dict]:
    """Decode RS256 Keycloak tokens when Keycloak is configured."""
    if not KEYCLOAK_URL:
        return None
    try:
        unverified_header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError:
        return None

    jwks = await get_keycloak_public_key()
    if not jwks:
        return None

    rsa_key = None
    for key in jwks.get("keys", []):
        if key.get("kid") == unverified_header.get("kid"):
            rsa_key = jwt.algorithms.RSAAlgorithm.from_jwk(key)
            break
    if not rsa_key:
        return None

    try:
        issuer = f"{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}"
        return jwt.decode(
            token,
            rsa_key,
            algorithms=["RS256"],
            audience=KEYCLOAK_CLIENT_ID,
            issuer=issuer,
            options={"verify_signature": True, "verify_aud": False},
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        return None


async def verify_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> dict:
    """Verify Bearer JWT (local HS256 first, then Keycloak if configured)."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    payload = _decode_local_jwt(token)
    if payload is not None:
        return payload

    payload = await _decode_keycloak_jwt(token)
    if payload is not None:
        return payload

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid token",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(payload: dict = Depends(verify_token)) -> dict:
    """Extract user information from JWT payload."""
    mode = payload.get("access_mode") or "full"
    menus = payload.get("menus") or []
    roles = payload.get("realm_access", {}).get("roles", payload.get("roles", []))
    if not roles:
        roles = ["admin"] if mode == "full" else (["viewer"] if mode == "view" else ["operator"])
    return {
        "id": payload.get("user_id") or payload.get("sub") or payload.get("id"),
        "username": payload.get("username")
        or payload.get("preferred_username")
        or (payload.get("email") or "").split("@")[0],
        "email": payload.get("email"),
        "roles": roles,
        "access_mode": mode,
        "menus": menus,
    }


async def require_role(required_role: str, user: dict = Depends(get_current_user)) -> dict:
    """Check if user has required role."""
    user_roles = user.get("roles", [])
    if required_role not in user_roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires role: {required_role}",
        )
    return user


def access_mode_of(user: Optional[dict]) -> str:
    return str((user or {}).get("access_mode") or "full").lower()


def require_full_access(user: dict) -> dict:
    """Destructive / irreversible ops require access_mode=full (JWT admin)."""
    if access_mode_of(user) != "full":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires full admin access for this action",
        )
    return user


async def require_destructive_access(user: dict = Depends(get_current_user)) -> dict:
    return require_full_access(user)
