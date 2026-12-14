"""Release jobs left in `running` after a worker dies mid-task."""
from __future__ import annotations

import ast
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

from app.database import SessionLocal
from app.models import Cluster, Job

logger = logging.getLogger(__name__)

ORPHAN_ERROR = "Worker stopped before this job finished. It was not resumed."

# Job type -> (cluster status that job sets, status to restore).
# Delete is not resumed: the cluster goes back to ready.
_EXPLICIT_RELEASE = {
    "delete_cluster": ("deleting", "ready"),
    "import_cluster": ("importing", "import_failed"),
    "repair_cluster": ("repairing", "ready"),
    "upgrade_cluster": ("upgrading", "ready"),
    "perform_upgrade_rollback": ("upgrading", "ready"),
}


def _release_status(job_type: str, cluster_status: str) -> Optional[str]:
    pair = _EXPLICIT_RELEASE.get(job_type or "")
    if pair and cluster_status == pair[0]:
        return pair[1]
    if cluster_status != "provisioning":
        return None
    # A first provision that dies has no healthy cluster. Later actions
    # (add replica, load balancer) start from a cluster that already exists.
    if (job_type or "").startswith("provision"):
        return "failed"
    return "ready"


def _active_job_ids(app) -> Set[str]:
    """Job ids currently executing on a live worker. Empty if none answer."""
    try:
        inspector = app.control.inspect(timeout=1.5)
        active: Dict[str, Any] = inspector.active() or {}
    except Exception as exc:
        logger.warning("Could not list active Celery tasks: %s", exc)
        return set()
    found: Set[str] = set()
    for tasks in active.values():
        for task in tasks or []:
            args = task.get("args")
            if isinstance(args, str):
                try:
                    args = ast.literal_eval(args)
                except (SyntaxError, ValueError):
                    continue
            if isinstance(args, (list, tuple)) and args:
                found.add(str(args[0]))
    return found


def recover_orphaned_jobs(app) -> int:
    """Mark dead `running` jobs failed and release clusters they left in progress."""
    active_ids = _active_job_ids(app)
    db = SessionLocal()
    recovered = 0
    try:
        running = db.query(Job).filter(Job.status == "running").all()
        orphans = [job for job in running if str(job.id) not in active_ids]
        if not orphans:
            return 0
        now = datetime.now(timezone.utc)
        by_cluster: Dict[str, list] = {}
        for job in orphans:
            job.status = "failed"
            job.completed_at = now
            job.error_message = ORPHAN_ERROR
            recovered += 1
            if job.cluster_id:
                by_cluster.setdefault(str(job.cluster_id), []).append(job)
            logger.warning("Orphaned job %s (%s) marked failed", job.id, job.type)

        for cluster_id, jobs in by_cluster.items():
            cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
            if not cluster:
                continue
            restored = None
            for job in jobs:
                candidate = _release_status(job.type, cluster.status or "")
                if candidate is None:
                    continue
                restored = candidate
                if (job.type or "").startswith("provision"):
                    break
            if restored and restored != cluster.status:
                logger.warning(
                    "Cluster %s status %s -> %s after orphaned job",
                    cluster.id,
                    cluster.status,
                    restored,
                )
                cluster.status = restored
        db.commit()
        return recovered
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
