"""
Simple authentication router for development
"""
from fastapi import APIRouter, HTTPException, status, Request
from fastapi.responses import RedirectResponse, JSONResponse
from pydantic import BaseModel, Field
from typing import Optional, List
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path
import jwt
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from google_auth_oauthlib.flow import Flow
import json
from ..config import BACKEND_URL, FRONTEND_URL
from ..database import SessionLocal
from ..services.audit_logger import AuditLogger
from ..services.mailer import notify_login_activity
from ..services.password_policy import is_bootstrap_password, must_change_password
from ..services.app_users import (
    claims_for_user,
    ensure_builtin_admin,
    find_by_email,
    find_by_login,
    find_by_username,
    hash_password,
    verify_password,
)


def _client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return None

router = APIRouter(prefix="/auth", tags=["authentication"])


def _db_session():
    if SessionLocal is None:
        from ..database import get_session_local
        factory = get_session_local()
        if factory is None:
            return None
        return factory()
    return SessionLocal()

# Simple development credentials (dari env)
DEFAULT_USERNAME = os.getenv("DEFAULT_USERNAME", "admin")
# Never ship admin123 in production — set DEFAULT_PASSWORD in env (.env.docker)
DEFAULT_PASSWORD = os.getenv("DEFAULT_PASSWORD", "ChangeMe-MonitrixDB-Now!")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-key-change-in-production")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24

# Google OAuth (URL dari config / .env)
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", f"{BACKEND_URL}/auth/google/callback")
GOOGLE_WHITELIST = os.getenv("GOOGLE_WHITELIST", "").split(",") if os.getenv("GOOGLE_WHITELIST") else []
GOOGLE_WHITELIST = [email.strip().lower() for email in GOOGLE_WHITELIST if email.strip()]

# OAuth2 scopes
SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email", "https://www.googleapis.com/auth/userinfo.profile"]


class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    must_change_password: bool = False


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


_PASSWORD_FILE = Path(__file__).resolve().parents[2] / "var" / "local_admin_password.json"
_PBKDF2_ROUNDS = 200_000


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _PBKDF2_ROUNDS).hex()
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt}${digest}"


def _verify_hash(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, digest = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
        return hmac.compare_digest(check, digest)
    except (TypeError, ValueError):
        return False


def _password_override() -> Optional[dict]:
    try:
        if not _PASSWORD_FILE.is_file():
            return None
        data = json.loads(_PASSWORD_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not data.get("hash"):
        return None
    return data


def _local_password_ok(password: str) -> bool:
    override = _password_override()
    if override:
        return _verify_hash(password, override["hash"])
    return hmac.compare_digest(password, DEFAULT_PASSWORD)


def _save_local_password(password: str) -> None:
    _PASSWORD_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {"username": DEFAULT_USERNAME, "hash": _hash_password(password)}
    tmp = _PASSWORD_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload))
    os.chmod(tmp, 0o600)
    tmp.replace(_PASSWORD_FILE)


def _bearer_payload(request: Request) -> dict:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = auth_header.removeprefix("Bearer ").strip()
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _account_from_payload(payload: dict) -> dict:
    username = payload.get("username") or payload.get("sub")
    email = payload.get("email")
    method = payload.get("auth_method")
    if method not in ("password", "google"):
        method = "google" if email else "password"
    mode = payload.get("access_mode") or "full"
    menus = payload.get("menus") or []
    capabilities = payload.get("capabilities") or []
    return {
        "username": username,
        "email": email,
        "auth_method": method,
        "authenticated": True,
        "access_mode": mode,
        "menus": menus,
        "capabilities": capabilities if isinstance(capabilities, list) else [],
        "role_key": payload.get("role_key") or "custom",
        "roles": payload.get("roles") or (["admin"] if mode == "full" else ["viewer"]),
        "user_id": payload.get("user_id"),
        "organization_id": payload.get("organization_id"),
        "is_platform_admin": bool(payload.get("is_platform_admin")),
        "must_change_password": bool(payload.get("must_change_password")),
    }


def _issue_token(*, username: str, email: Optional[str], auth_method: str, claims: Optional[dict] = None) -> str:
    expiration = datetime.utcnow() + timedelta(hours=JWT_EXPIRATION_HOURS)
    payload = {
        "sub": email or username,
        "username": username,
        "email": email,
        "auth_method": auth_method,
        "exp": expiration,
        "iat": datetime.utcnow(),
        "access_mode": "full",
        "menus": [],
        "roles": ["admin"],
    }
    if claims:
        payload.update(claims)
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


@router.post("/login", response_model=LoginResponse)
async def login(credentials: LoginRequest, request: Request):
    """
    Simple login endpoint for development.
    
    Credentials come from DEFAULT_USERNAME / DEFAULT_PASSWORD (env).
    Do not use weak defaults in production.
    """
    db = _db_session()
    app_user = None
    claims = {"access_mode": "full", "menus": [], "roles": ["admin"]}
    try:
        if db is not None:
            ensure_builtin_admin(db)
            app_user = find_by_login(db, credentials.username)

        authenticated = False
        if app_user is not None:
            if not app_user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Account is disabled",
                )
            if app_user.auth_source == "google":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="This account signs in with Google",
                )
            if app_user.password_hash:
                authenticated = verify_password(credentials.password, app_user.password_hash)
            elif credentials.username == DEFAULT_USERNAME:
                authenticated = _local_password_ok(credentials.password)
            if authenticated:
                claims = claims_for_user(app_user)
        elif credentials.username == DEFAULT_USERNAME and _local_password_ok(credentials.password):
            authenticated = True

        if not authenticated:
            AuditLogger.log_user_action(
                action="login_failed",
                user=None,
                request=request,
                status="failure",
                details={"username": credentials.username},
                error_message="Invalid username or password",
            )
            notify_login_activity(
                username=credentials.username,
                email=None,
                method="password",
                success=False,
                ip=_client_ip(request),
                user_agent=request.headers.get("user-agent"),
                detail="Invalid username or password",
                app_name="MonitrixDB",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        login_username = (app_user.username if app_user else credentials.username)
        login_email = app_user.email if app_user else None
        change_required = must_change_password(
            login_username, credentials.password, DEFAULT_USERNAME, DEFAULT_PASSWORD
        )
        if change_required:
            claims = {**claims, "must_change_password": True}
        token = _issue_token(
            username=login_username,
            email=login_email,
            auth_method="password",
            claims=claims,
        )

        user_info = {
            "id": (app_user.id if app_user else credentials.username),
            "username": login_username,
            "email": login_email,
        }
        AuditLogger.log_user_action(
            action="login",
            user=user_info,
            request=request,
            status="success",
            details={"username": credentials.username, "method": "password", "access_mode": claims.get("access_mode")},
        )
        notify_login_activity(
            username=login_username,
            email=login_email,
            method="password",
            success=True,
            ip=_client_ip(request),
            user_agent=request.headers.get("user-agent"),
            app_name="MonitrixDB",
        )

        return LoginResponse(
            access_token=token,
            token_type="bearer",
            expires_in=JWT_EXPIRATION_HOURS * 3600,
            must_change_password=change_required,
        )
    finally:
        if db is not None:
            db.close()


@router.get("/me")
async def get_current_user_info(request: Request):
    """
    Get current user information (if authenticated).
    Verifies JWT token from Authorization header.
    """
    return _account_from_payload(_bearer_payload(request))


@router.post("/password")
async def change_password(body: PasswordChangeRequest, request: Request):
    """Change the local account password. Google-only accounts are unchanged."""
    payload = _bearer_payload(request)
    account = _account_from_payload(payload)
    if account["auth_method"] == "google" and not account.get("user_id"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account signs in with Google. Password is managed there.",
        )
    if (
        len(body.current_password) == len(body.new_password)
        and hmac.compare_digest(body.current_password, body.new_password)
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a different password")
    if (account.get("username") or "").lower() == DEFAULT_USERNAME.lower() and is_bootstrap_password(
        body.new_password, DEFAULT_PASSWORD
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a password other than the initial default")

    db = _db_session()
    try:
        app_user = None
        if db is not None and account.get("username"):
            ensure_builtin_admin(db)
            app_user = find_by_username(db, account["username"])

        if app_user is not None and app_user.password_hash:
            if not verify_password(body.current_password, app_user.password_hash):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
            app_user.password_hash = hash_password(body.new_password)
            db.commit()
        elif account.get("username") == DEFAULT_USERNAME:
            if not _local_password_ok(body.current_password):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")
            _save_local_password(body.new_password)
            if app_user is not None and not app_user.password_hash:
                app_user.password_hash = hash_password(body.new_password)
                db.commit()
        else:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Password change not available for this account")

        AuditLogger.log_user_action(
            action="password_changed",
            user={"id": account.get("user_id") or account.get("username"), "username": account.get("username"), "email": account.get("email")},
            request=request,
            status="success",
            details={"username": account.get("username")},
        )
        claims = claims_for_user(app_user) if app_user is not None else {
            k: payload[k] for k in ("access_mode", "menus", "roles") if k in payload
        }
        token = _issue_token(
            username=account.get("username"),
            email=account.get("email"),
            auth_method=account.get("auth_method") or "password",
            claims=claims,
        )
        return {"ok": True, "access_token": token, "token_type": "bearer", "expires_in": JWT_EXPIRATION_HOURS * 3600}
    finally:
        if db is not None:
            db.close()


def _create_jwt_token(email: str, username: str = None, claims: Optional[dict] = None) -> str:
    """Helper function to create JWT token for Google SSO."""
    return _issue_token(
        username=username or email.split("@")[0],
        email=email,
        auth_method="google",
        claims=claims,
    )


def _check_whitelist(email: str) -> bool:
    """Check if email is in whitelist"""
    if not GOOGLE_WHITELIST:
        # If whitelist is empty, allow all (for development)
        return True
    email_lower = email.strip().lower()
    return email_lower in GOOGLE_WHITELIST


@router.get("/google/login")
async def google_login(request: Request):
    """
    Initiate Google OAuth login flow.
    Redirects user to Google OAuth consent screen.
    """
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured. Please set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET environment variables."
        )
    
    # Use configured redirect URI (should point to backend callback)
    redirect_uri = GOOGLE_REDIRECT_URI
    
    # Log redirect URI for debugging (remove in production or use proper logging)
    import logging
    logger = logging.getLogger(__name__)
    logger.info(f"Google OAuth login initiated with redirect_uri: {redirect_uri}")
    
    # Create OAuth flow
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        },
        scopes=SCOPES,
    )
    flow.redirect_uri = redirect_uri
    
    # Generate authorization URL
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    
    # Store state in session (in production, use proper session storage)
    # For now, we'll pass state as a query parameter in the callback
    response = RedirectResponse(url=authorization_url)
    response.set_cookie(key="oauth_state", value=state, httponly=True, secure=True, samesite="lax")
    return response


@router.get("/google/callback")
async def google_callback(request: Request, code: str = None, state: str = None, error: str = None):
    """
    Handle Google OAuth callback.
    Validates the OAuth response, checks whitelist, and returns JWT token.
    """
    if error:
        # Redirect to login page with error
        frontend_url = FRONTEND_URL
        return RedirectResponse(
            url=f"{frontend_url}/login?error={error}"
        )
    
    if not code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authorization code not provided"
        )
    
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured"
        )
    
    try:
        # Use configured redirect URI
        redirect_uri = GOOGLE_REDIRECT_URI
        
        # Create OAuth flow
        flow = Flow.from_client_config(
            {
                "web": {
                    "client_id": GOOGLE_CLIENT_ID,
                    "client_secret": GOOGLE_CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": [redirect_uri],
                }
            },
            scopes=SCOPES,
        )
        flow.redirect_uri = redirect_uri
        
        # Exchange authorization code for token
        flow.fetch_token(code=code)
        
        # Get user info from ID token
        credentials = flow.credentials
        idinfo = id_token.verify_oauth2_token(
            credentials.id_token,
            GoogleRequest(),
            GOOGLE_CLIENT_ID
        )
        
        email = idinfo.get("email")
        name = idinfo.get("name", email.split("@")[0])
        
        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email not provided by Google"
            )
        
        db = _db_session()
        claims = {"access_mode": "full", "menus": [], "roles": ["admin"]}
        username_for_token = name
        try:
            app_user = None
            if db is not None:
                ensure_builtin_admin(db)
                app_user = find_by_email(db, email)

            if app_user is not None:
                if not app_user.is_active:
                    return RedirectResponse(
                        url=f"{FRONTEND_URL}/login?error=access_denied&message=Your account is disabled"
                    )
                if app_user.auth_source == "password":
                    return RedirectResponse(
                        url=f"{FRONTEND_URL}/login?error=access_denied&message=Use username and password for this account"
                    )
                claims = claims_for_user(app_user)
                username_for_token = app_user.username or name
            else:
                # Legacy Google whitelist when user is not yet in Settings
                if not _check_whitelist(email):
                    AuditLogger.log_user_action(
                        action="login_failed",
                        user=None,
                        request=request,
                        status="failure",
                        details={"email": email, "method": "google_oauth"},
                        error_message="Email not in whitelist",
                    )
                    notify_login_activity(
                        username=name,
                        email=email,
                        method="google_oauth",
                        success=False,
                        ip=_client_ip(request),
                        user_agent=request.headers.get("user-agent"),
                        detail="Email not in whitelist",
                        app_name="MonitrixDB",
                    )
                    return RedirectResponse(
                        url=f"{FRONTEND_URL}/login?error=access_denied&message=Your email is not authorized to access this system"
                    )

            token = _create_jwt_token(email, username_for_token, claims=claims)

            user_info = {
                "id": app_user.id if app_user else email,
                "username": username_for_token,
                "email": email,
            }
            AuditLogger.log_user_action(
                action="login",
                user=user_info,
                request=request,
                status="success",
                details={"email": email, "name": name, "method": "google_oauth", "access_mode": claims.get("access_mode")},
            )
            notify_login_activity(
                username=username_for_token,
                email=email,
                method="google_oauth",
                success=True,
                ip=_client_ip(request),
                user_agent=request.headers.get("user-agent"),
                app_name="MonitrixDB",
            )

            return RedirectResponse(
                url=f"{FRONTEND_URL}/login?token={token}&success=true"
            )
        finally:
            if db is not None:
                db.close()
        
    except ValueError as e:
        # Invalid token
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"OAuth callback error: {str(e)}"
        )


@router.get("/google/whitelist")
async def get_whitelist():
    """
    Get the current whitelist (for admin purposes).
    Note: In production, this should be protected by admin authentication.
    """
    return {
        "whitelist": GOOGLE_WHITELIST,
        "whitelist_enabled": len(GOOGLE_WHITELIST) > 0,
    }


@router.get("/google/available")
async def check_google_oauth_available():
    """
    Check if Google OAuth is configured and available.
    Returns whether Google login is available.
    """
    cid = (GOOGLE_CLIENT_ID or "") if GOOGLE_CLIENT_ID is not None else ""
    secret = (GOOGLE_CLIENT_SECRET or "") if GOOGLE_CLIENT_SECRET is not None else ""
    is_configured = bool(cid and secret)
    client_id_display = (cid[:20] + "...") if len(cid) > 20 else (cid or "")
    return {
        "available": is_configured,
        "configured": is_configured,
        "redirect_uri": GOOGLE_REDIRECT_URI or "",
        "backend_url": BACKEND_URL or "http://localhost:8000",
        "client_id": client_id_display,
        "message": "Google OAuth is configured" if is_configured else "Google OAuth is not configured. Please set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET environment variables.",
        "instructions": {
            "step1": f"Copy this exact redirect URI: {GOOGLE_REDIRECT_URI}",
            "step2": "Go to Google Cloud Console > APIs & Services > Credentials",
            "step3": "Click on your OAuth 2.0 Client ID",
            "step4": f"Add this URI to 'Authorized redirect URIs': {GOOGLE_REDIRECT_URI}",
            "step5": "Make sure it matches EXACTLY (case-sensitive, no trailing slash)",
            "step6": "Save and wait 1-2 minutes for changes to propagate"
        }
    }
