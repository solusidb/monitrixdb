"""Scheduled logical SQL backups. The source database is only read."""

import logging

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import BackupPlan, Cluster
from ..services.logical_backup import execute_logical_backup
from .backup import _plan_settings

logger = logging.getLogger(__name__)


def _mark_job(session, job_id: str | None, status: str, error: str | None = None) -> None:
    if not job_id:
        return
    from datetime import datetime, timezone
    from app.models import Job
    from app.routers.clusters import _append_job_log, _cloud_job_log_path

    row = session.query(Job).filter(Job.id == job_id).one_or_none()
    if row is None:
        return
    now = datetime.now(timezone.utc)
    row.status = status
    if status == "running":
        row.started_at = now
        _append_job_log(_cloud_job_log_path(job_id), "Running scheduled SQL backup.")
    else:
        row.completed_at = now
        if error:
            row.error_message = error[:500]
            _append_job_log(_cloud_job_log_path(job_id), f"Failed: {error}")
        elif status == "succeeded":
            _append_job_log(_cloud_job_log_path(job_id), "Scheduled SQL backup finished.")
    session.commit()


@celery_app.task(name="tasks.logical_backup.run_plan")
def run_plan(plan_id: str, job_id: str | None = None) -> str:
    session = SessionLocal()
    try:
        plan = session.query(BackupPlan).filter(BackupPlan.id == plan_id).one_or_none()
        if plan is None or not plan.enabled:
            _mark_job(session, job_id, "failed", "Schedule is missing or disabled.")
            return "skipped"
        cluster = session.query(Cluster).filter(Cluster.id == plan.cluster_id).one_or_none()
        if cluster is None:
            plan.last_status = "error"
            plan.last_error = "Cluster reference missing"
            session.commit()
            _mark_job(session, job_id, "failed", "Cluster reference missing")
            return "missing"
        settings = _plan_settings(plan)
        _mark_job(session, job_id, "running")
        try:
            execute_logical_backup(session, cluster, settings, str(plan.id))
            plan.last_status = "succeeded"
            plan.last_error = None
            from datetime import datetime, timezone
            plan.last_success_at = datetime.now(timezone.utc)
            session.commit()
            _mark_job(session, job_id, "succeeded")
            return "succeeded"
        except Exception as exc:
            logger.exception("Logical backup plan %s failed", plan_id)
            session.rollback()
            failed = session.query(BackupPlan).filter(BackupPlan.id == plan_id).one_or_none()
            if failed is not None:
                failed.last_status = "failed"
                failed.last_error = str(exc)[:500]
                session.commit()
            _mark_job(session, job_id, "failed", str(exc))
            return "failed"
    finally:
        session.close()
