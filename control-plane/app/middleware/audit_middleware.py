"""
Audit Middleware
Automatically logs API requests to audit log
"""
import time
import logging
from typing import Callable
from fastapi import Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from ..services.audit_logger import AuditLogger

logger = logging.getLogger(__name__)


class AuditMiddleware(BaseHTTPMiddleware):
    """Middleware to automatically log API requests to audit log"""
    
    def __init__(self, app: ASGIApp, enable_auth: bool = False):
        super().__init__(app)
        self.enable_auth = enable_auth
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Process request and log to audit trail.
        
        Skips logging for:
        - Health check endpoints
        - Static files
        - OPTIONS requests (CORS preflight)
        """
        # Skip logging for certain paths
        skip_paths = (
            "/health",
            "/docs",
            "/openapi.json",
            "/redoc",
            "/favicon.ico",
        )
        path = request.url.path
        if any(path.startswith(p) for p in skip_paths):
            return await call_next(request)

        # Skip OPTIONS (CORS) and high-frequency dashboard GETs — they flooded
        # audit_logs (~760k rows) and slowed every page load.
        if request.method == "OPTIONS":
            return await call_next(request)
        if request.method == "GET":
            return await call_next(request)
        
        # Track timing
        start_time = time.time()
        
        # Get user information if auth is enabled
        user = None
        if self.enable_auth:
            try:
                # Try to get current user from request state
                # This assumes auth middleware sets request.state.user
                if hasattr(request.state, "user") and request.state.user:
                    user_data = request.state.user
                    user = {
                        "id": getattr(user_data, "id", None) or getattr(user_data, "sub", None),
                        "email": getattr(user_data, "email", None),
                        "username": getattr(user_data, "username", None) or getattr(user_data, "name", None),
                    }
            except Exception as e:
                logger.debug(f"Could not extract user from request: {e}")
        
        # Process request
        try:
            response = await call_next(request)
            
            # Calculate response time
            response_time_ms = (time.time() - start_time) * 1000
            
            # Determine status
            status_str = "success" if response.status_code < 400 else "failure"
            
            # Log the request
            try:
                AuditLogger.log_api_request(
                    request=request,
                    user=user,
                    status=status_str,
                    response_time_ms=response_time_ms,
                    status_code=response.status_code,
                )
            except Exception as e:
                # Don't fail the request if audit logging fails
                logger.warning(f"Failed to log audit event: {e}")
            
            return response
            
        except Exception as e:
            # Calculate response time even on error
            response_time_ms = (time.time() - start_time) * 1000
            
            # Log the failed request
            try:
                AuditLogger.log_api_request(
                    request=request,
                    user=user,
                    status="error",
                    response_time_ms=response_time_ms,
                )
            except Exception as log_error:
                logger.warning(f"Failed to log audit event: {log_error}")
            
            # Re-raise the exception
            raise













