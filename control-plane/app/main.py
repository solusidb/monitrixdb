from fastapi import FastAPI, Request, status, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from typing import Dict
import os
import traceback
import logging
from dotenv import load_dotenv
from pathlib import Path

# Load environment variables from .env file
# Get the directory where this file is located (app/)
app_dir = Path(__file__).parent
# Go up one level to control-plane/ directory
control_plane_dir = app_dir.parent
# Load .env from control-plane/.env
env_path = control_plane_dir / '.env'
# Use override=True to ensure .env file values take precedence
load_dotenv(dotenv_path=env_path, override=True)

from .routers import clusters as clusters_router
from .routers import ssh_keys as ssh_keys_router
from .routers import cluster_import as cluster_import_router
from .routers import patroni_management as patroni_management_router
from .routers import tasks as tasks_router
from .routers import backups as backups_router
from .routers import profiles as profiles_router
from .routers import projects as projects_router
from .routers import databases as databases_router
from .routers import query_analyzer as query_analyzer_router
from .routers import alerts as alerts_router
from .routers import ssl as ssl_router
from .routers import pitr as pitr_router
from .routers import backup_verification as backup_verification_router
from .routers import auth as auth_router
from .routers import dashboard_users as dashboard_users_router
from .routers import organizations as organizations_router
from .routers import audit as audit_router
from .routers import pg_hba as pg_hba_router
from .routers import replication_slots as replication_slots_router
from .routers import bloat_analysis as bloat_analysis_router
from .routers import redis_ops as redis_ops_router
from .routers import redis_backup as redis_backup_router
from .routers import redis_connections as redis_connections_router
from .routers import redis_ai as redis_ai_router
from .routers import postgres_ai as postgres_ai_router
from .routers import mysql_ai as mysql_ai_router
from .routers import slo as slo_router
from .routers import indexes_ai as indexes_ai_router
from .routers import capacity_ai as capacity_ai_router
from .routers import change_plans as change_plans_router
from .routers import pooler_analytics as pooler_analytics_router
from .routers import query_performance_insights as query_performance_insights_router
from .routers import performance_tuning as performance_tuning_router
from .routers import security_audit as security_audit_router
from .routers import index_management as index_management_router
from .routers import partition_management as partition_management_router
from .routers import lock_management as lock_management_router
from .routers import spock_management as spock_management_router
from .routers import smart_index_advisor as smart_index_advisor_router
from .routers import pg_stat_statements as pg_stat_statements_router
from .routers import smart_parameter_tuning as smart_parameter_tuning_router
from .routers import workload_predictor as workload_predictor_router
from .routers import metric_ai as metric_ai_router
from .routers import query_performance_ai as query_performance_ai_router
from .routers import pgbouncer_management as pgbouncer_management_router
from .routers import haproxy_management as haproxy_management_router
from .routers import anomaly_detection as anomaly_detection_router
from .routers import analysis_rules as analysis_rules_router
from .routers import cluster_upgrade as cluster_upgrade_router
from .routers import clickhouse_tuning as clickhouse_tuning_router
from .routers import timescaledb as timescaledb_router
from .routers import query_analytics as query_analytics_router
from .middleware.audit_middleware import AuditMiddleware
from .middleware.auth_middleware import AuthEnforcementMiddleware
from .middleware.tenant_isolation import TenantIsolationMiddleware

# Conditionally enable authentication (default ON — set ENABLE_AUTH=false to disable)
ENABLE_AUTH = os.getenv("ENABLE_AUTH", "true").lower() == "true"
# Enable audit logging (can be disabled via environment variable)
ENABLE_AUDIT_LOGGING = os.getenv("ENABLE_AUDIT_LOGGING", "true").lower() == "true"
# Swagger/ReDoc/OpenAPI — off by default; set ENABLE_API_DOCS=true for local debug
ENABLE_API_DOCS = os.getenv("ENABLE_API_DOCS", "false").lower() in ("1", "true", "yes", "on")

app = FastAPI(
    title="MonitrixDB",
    description="Manage Your Database. In One Sphere",
    version="1.0.0",
    docs_url="/docs" if ENABLE_API_DOCS else None,
    redoc_url="/redoc" if ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
)

# CORS Configuration - Support environment variable for production deployment
# Get CORS origins from environment variable, fallback to localhost + host IP for dev
cors_origins_env = os.getenv("CORS_ORIGINS", "")
if cors_origins_env:
    # Split by comma and strip whitespace
    cors_origins = [origin.strip() for origin in cors_origins_env.split(",") if origin.strip()]
else:
    # Default: localhost + host IP so FE can be accessed from other devices on the network
    cors_origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
    ]
    # Add this host's primary IP so dashboard works when accessed from another laptop
    try:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            host_ip = s.getsockname()[0]
        cors_origins.append(f"http://{host_ip}:3000")
    except Exception:
        pass

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Security headers middleware (optional, default on)
ADD_SECURITY_HEADERS = os.getenv("ADD_SECURITY_HEADERS", "true").lower() == "true"
if ADD_SECURITY_HEADERS:
    from starlette.middleware.base import BaseHTTPMiddleware
    class SecurityHeadersMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("X-Frame-Options", "DENY")
            response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            response.headers.setdefault("X-XSS-Protection", "0")
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )
            return response
    app.add_middleware(SecurityHeadersMiddleware)

# Login brute-force protection (in-memory per IP)
from .middleware.rate_limit import LoginRateLimitMiddleware
app.add_middleware(LoginRateLimitMiddleware)

# Enforce JWT on all non-public routes when ENABLE_AUTH=true
# (public: /health, /auth/login, Google OAuth, OpenAPI docs)
app.add_middleware(AuthEnforcementMiddleware, enabled=ENABLE_AUTH)

# Cross-tenant cluster IDOR protection (no-op when multi-tenant is off)
app.add_middleware(TenantIsolationMiddleware)

# Add audit logging middleware (after CORS, before routes)
if ENABLE_AUDIT_LOGGING:
    app.add_middleware(AuditMiddleware, enable_auth=ENABLE_AUTH)

@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


# Global exception handler to ensure JSON responses
# Note: HTTPException is handled by FastAPI by default, so we only catch other exceptions
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Handle all unhandled exceptions and return JSON response"""
    # Don't handle HTTPException here - FastAPI handles it automatically
    if isinstance(exc, HTTPException):
        raise exc
    
    logger = logging.getLogger(__name__)
    error_detail = str(exc) if str(exc) else f"{type(exc).__name__}"
    logger.error(f"Unhandled exception at {request.url.path}: {error_detail}", exc_info=True)
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Internal server error",
            "detail": error_detail,
            "path": str(request.url.path),
        }
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Handle validation errors and return JSON response"""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "error": "Validation error",
            "detail": str(exc),
            "errors": exc.errors() if hasattr(exc, 'errors') else None,
        }
    )

app.include_router(auth_router.router)
app.include_router(dashboard_users_router.router)
app.include_router(organizations_router.router)
app.include_router(audit_router.router)
app.include_router(cluster_import_router.router)  # /clusters/import* before generic /clusters routes
app.include_router(clusters_router.router)
app.include_router(ssh_keys_router.router)
app.include_router(patroni_management_router.router)
app.include_router(tasks_router.router)
app.include_router(backups_router.router)
app.include_router(profiles_router.router)
app.include_router(projects_router.router)
app.include_router(databases_router.router)
app.include_router(query_analyzer_router.router)
app.include_router(alerts_router.router)
app.include_router(ssl_router.router)
app.include_router(pitr_router.router)
app.include_router(backup_verification_router.router)
app.include_router(pg_hba_router.router)
app.include_router(replication_slots_router.router)
app.include_router(bloat_analysis_router.router)
app.include_router(redis_ops_router.router)
app.include_router(redis_backup_router.router)
app.include_router(redis_connections_router.router)
app.include_router(redis_ai_router.router)
app.include_router(postgres_ai_router.router)
app.include_router(mysql_ai_router.router)
app.include_router(slo_router.router)
app.include_router(indexes_ai_router.router)
app.include_router(capacity_ai_router.router)
app.include_router(change_plans_router.router)
app.include_router(pooler_analytics_router.router)
app.include_router(query_performance_insights_router.router)
app.include_router(performance_tuning_router.router)
app.include_router(security_audit_router.router)
app.include_router(index_management_router.router)
app.include_router(partition_management_router.router)
app.include_router(lock_management_router.router)
app.include_router(spock_management_router.router)
app.include_router(smart_index_advisor_router.router)
app.include_router(pg_stat_statements_router.router)
app.include_router(smart_parameter_tuning_router.router)
app.include_router(workload_predictor_router.router)
app.include_router(metric_ai_router.router)
app.include_router(query_performance_ai_router.router)
app.include_router(pgbouncer_management_router.router)
app.include_router(haproxy_management_router.router)
app.include_router(anomaly_detection_router.router)
app.include_router(analysis_rules_router.router)
app.include_router(cluster_upgrade_router.router)
app.include_router(clickhouse_tuning_router.router)
app.include_router(timescaledb_router.router)
app.include_router(query_analytics_router.router)

# Optional private lab router (not shipped in the public tree)
try:
    from .routers import lab as lab_router

    app.include_router(lab_router.router)
except ImportError:
    pass
