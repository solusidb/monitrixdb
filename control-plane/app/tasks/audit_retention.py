"""Audit log retention purge (compliance hygiene)."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import text

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import AuditLog

logger = logging.getLogger(__name__)

AUDIT_RETENTION_DAYS = int(os.getenv("AUDIT_RETENTION_DAYS", "90"))


def cleanup_old_audit_logs(retention_days: int = AUDIT_RETENTION_DAYS) -> int:
    days = max(1, int(retention_days or AUDIT_RETENTION_DAYS))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    db = SessionLocal()
    try:
        # Ensure timestamp index exists for efficient deletes (idempotent)
        try:
            db.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_audit_logs_timestamp "
                    "ON audit_logs (timestamp)"
                )
            )
            db.commit()
        except Exception:
            db.rollback()

        deleted = (
            db.query(AuditLog)
            .filter(AuditLog.timestamp < cutoff)
            .delete(synchronize_session=False)
        )
        db.commit()
        logger.info("Purged %s audit_logs older than %s days (before %s)", deleted, days, cutoff.isoformat())
        return int(deleted or 0)
    except Exception:
        db.rollback()
        logger.exception("Audit log cleanup failed")
        raise
    finally:
        db.close()


@celery_app.task(name="tasks.audit_retention.cleanup_old_audit_logs")
def cleanup_old_audit_logs_task(days: int = None) -> Dict[str, Any]:
    retention = days if days is not None else AUDIT_RETENTION_DAYS
    deleted = cleanup_old_audit_logs(retention_days=retention)
    return {"deleted": deleted, "retention_days": retention}
