"""
Audit Logger Service
Provides centralized audit logging functionality
"""
import logging
import re
from typing import Optional, Dict, Any
from datetime import datetime, timezone
from fastapi import Request
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import AuditLog

logger = logging.getLogger(__name__)

_CLUSTER_PATH_RE = re.compile(r"/clusters/([0-9a-fA-F-]{36})")


class AuditLogger:
    """Centralized audit logging utility"""
    
    @staticmethod
    def log(
        action: str,
        user: Optional[Dict[str, Any]] = None,
        request: Optional[Request] = None,
        status: str = "success",
        details: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
        status_code: Optional[int] = None,
        db: Optional[Session] = None,
    ) -> Optional[AuditLog]:
        """
        Log an audit event to the database.
        
        Args:
            action: Action being performed (e.g., "login", "create_cluster")
            user: User information dict with keys like "id", "email", "username"
            request: FastAPI Request object (optional, for extracting IP, user agent, etc.)
            status: Status of the action ("success", "failure", "error")
            details: Additional details about the action
            error_message: Error message if status is "failure" or "error"
            db: Database session (optional, will create new if not provided)
        
        Returns:
            AuditLog instance if logging successful, None otherwise
        """
        try:
            # Get or create database session
            if db is None:
                db = SessionLocal()
                should_close = True
            else:
                should_close = False
            
            try:
                # Extract user information
                user_id = None
                user_email = None
                username = None
                
                if user:
                    user_id = user.get("id") or user.get("user_id")
                    user_email = user.get("email")
                    username = user.get("username") or user.get("name")
                
                # Extract request information
                ip_address = None
                user_agent = None
                method = None
                path = None
                
                if request:
                    ip_address = request.client.host if request.client else None
                    user_agent = request.headers.get("user-agent")
                    method = request.method
                    path = request.url.path
                
                # Store status_code in details if provided
                final_details = dict(details or {})
                if status_code is not None:
                    final_details["status_code"] = status_code

                # Stamp tenancy signals for later filtering
                if request is not None:
                    header_org = (request.headers.get("X-Organization-Id") or "").strip()
                    if header_org:
                        final_details.setdefault("organization_id", header_org)
                if user and user.get("organization_id"):
                    final_details.setdefault("organization_id", user.get("organization_id"))
                if path and "cluster_id" not in final_details:
                    match = _CLUSTER_PATH_RE.search(path)
                    if match:
                        final_details["cluster_id"] = match.group(1)

                # Create audit log entry
                audit_log = AuditLog(
                    action=action,
                    user_id=user_id,
                    user_email=user_email,
                    username=username,
                    ip_address=ip_address,
                    user_agent=user_agent,
                    method=method,
                    path=path,
                    status=status,
                    details=final_details,
                    error_message=error_message,
                    timestamp=datetime.now(timezone.utc),
                )
                
                db.add(audit_log)
                db.commit()
                # Don't refresh - we already have the object with all data
                
                return audit_log
                
            finally:
                if should_close:
                    db.close()
                    
        except Exception as e:
            # Don't fail the operation if audit logging fails
            logger.warning(f"Failed to log audit event: {e}", exc_info=True)
            return None
    
    @staticmethod
    def log_api_request(
        request: Request,
        user: Optional[Dict[str, Any]] = None,
        status: str = "success",
        response_time_ms: Optional[float] = None,
        status_code: Optional[int] = None,
        db: Optional[Session] = None,
    ) -> Optional[AuditLog]:
        """
        Log an API request.
        
        Args:
            request: FastAPI Request object
            user: User information dict
            status: Status of the request
            response_time_ms: Response time in milliseconds
            status_code: HTTP status code
            db: Database session (optional)
        
        Returns:
            AuditLog instance if logging successful, None otherwise
        """
        details = {}
        if response_time_ms is not None:
            details["response_time_ms"] = response_time_ms
        
        # Add status_code to details if provided
        if status_code is not None:
            details["status_code"] = status_code
        
        return AuditLogger.log(
            action=f"{request.method} {request.url.path}",
            user=user,
            request=request,
            status=status,
            details=details,
            status_code=status_code,
            db=db,
        )
    
    @staticmethod
    def log_user_action(
        action: str,
        user: Optional[Dict[str, Any]] = None,
        request: Optional[Request] = None,
        status: str = "success",
        details: Optional[Dict[str, Any]] = None,
        error_message: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> Optional[AuditLog]:
        """
        Log a user action.
        
        Args:
            action: Action being performed
            user: User information dict
            request: FastAPI Request object
            status: Status of the action
            details: Additional details
            error_message: Error message if applicable
            db: Database session (optional)
        
        Returns:
            AuditLog instance if logging successful, None otherwise
        """
        return AuditLogger.log(
            action=action,
            user=user,
            request=request,
            status=status,
            details=details,
            error_message=error_message,
            db=db,
        )













