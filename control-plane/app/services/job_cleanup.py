"""Purge MonitrixDB jobs rows and job_*.log files (demo / ops housekeeping)."""
from __future__ import annotations

import os
import glob
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import Job

FINISHED_STATUSES = (
    "succeeded",
    "success",
    "failed",
    "error",
    "cancelled",
    "canceled",
    "timeout",
)


def job_logs_dir() -> str:
    default = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "logs",
    )
    return os.getenv("JOB_LOGS_DIR", default)


def jobs_stats(db: Session) -> Dict[str, Any]:
    rows = db.query(Job.status, Job.id).all()
    by_status: Dict[str, int] = {}
    for status, _ in rows:
        key = (status or "unknown").lower()
        by_status[key] = by_status.get(key, 0) + 1

    log_dir = job_logs_dir()
    log_files = glob.glob(os.path.join(log_dir, "job_*.log")) if os.path.isdir(log_dir) else []
    log_bytes = 0
    for path in log_files:
        try:
            log_bytes += os.path.getsize(path)
        except OSError:
            pass

    return {
        "jobs_total": len(rows),
        "by_status": by_status,
        "finished": sum(by_status.get(s, 0) for s in FINISHED_STATUSES),
        "active": sum(
            v
            for k, v in by_status.items()
            if k not in FINISHED_STATUSES
        ),
        "log_dir": log_dir,
        "log_files": len(log_files),
        "log_bytes": log_bytes,
    }


def _delete_log_files(job_ids: Sequence[Any], log_dir: str) -> int:
    removed = 0
    for jid in job_ids:
        path = os.path.join(log_dir, f"job_{jid}.log")
        if os.path.isfile(path):
            try:
                os.remove(path)
                removed += 1
            except OSError:
                pass
    return removed


def _delete_orphan_logs(db: Session, log_dir: str) -> int:
    if not os.path.isdir(log_dir):
        return 0
    existing = {str(r[0]) for r in db.query(Job.id).all()}
    removed = 0
    for path in glob.glob(os.path.join(log_dir, "job_*.log")):
        name = Path(path).name  # job_<uuid>.log
        if not name.startswith("job_") or not name.endswith(".log"):
            continue
        jid = name[len("job_") : -len(".log")]
        if jid in existing:
            continue
        try:
            os.remove(path)
            removed += 1
        except OSError:
            pass
    return removed


def purge_jobs(
    db: Session,
    *,
    older_than_days: Optional[int] = 7,
    include_active: bool = False,
    delete_logs: bool = True,
    orphan_logs_only: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Delete finished jobs (default) older than N days, plus matching log files.
    older_than_days=None/0 → all matching statuses (still skips active unless include_active).
    """
    log_dir = job_logs_dir()
    stats_before = jobs_stats(db)

    if orphan_logs_only:
        if dry_run:
            # count only
            existing = {str(r[0]) for r in db.query(Job.id).all()}
            orphans = 0
            if os.path.isdir(log_dir):
                for path in glob.glob(os.path.join(log_dir, "job_*.log")):
                    name = Path(path).name
                    jid = name[len("job_") : -len(".log")]
                    if jid not in existing:
                        orphans += 1
            return {
                "dry_run": True,
                "orphan_logs_would_delete": orphans,
                "stats_before": stats_before,
            }
        removed = _delete_orphan_logs(db, log_dir)
        return {
            "dry_run": False,
            "jobs_deleted": 0,
            "logs_deleted": removed,
            "orphan_logs_deleted": removed,
            "stats_before": stats_before,
            "stats_after": jobs_stats(db),
        }

    q = db.query(Job)
    if not include_active:
        q = q.filter(Job.status.in_(FINISHED_STATUSES))

    if older_than_days is not None and int(older_than_days) > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=int(older_than_days))
        # Prefer completed_at; fall back to created_at
        q = q.filter(
            or_(
                (Job.completed_at.isnot(None)) & (Job.completed_at < cutoff),
                (Job.completed_at.is_(None)) & (Job.created_at < cutoff),
            )
        )

    targets: List[Job] = q.all()
    ids = [j.id for j in targets]

    if dry_run:
        return {
            "dry_run": True,
            "jobs_would_delete": len(ids),
            "job_ids_sample": [str(i) for i in ids[:20]],
            "delete_logs": delete_logs,
            "older_than_days": older_than_days,
            "include_active": include_active,
            "stats_before": stats_before,
        }

    logs_deleted = 0
    if delete_logs and ids:
        logs_deleted = _delete_log_files(ids, log_dir)

    for job in targets:
        db.delete(job)
    db.commit()

    orphans = _delete_orphan_logs(db, log_dir) if delete_logs else 0

    return {
        "dry_run": False,
        "jobs_deleted": len(ids),
        "logs_deleted": logs_deleted,
        "orphan_logs_deleted": orphans,
        "older_than_days": older_than_days,
        "include_active": include_active,
        "stats_before": stats_before,
        "stats_after": jobs_stats(db),
    }
