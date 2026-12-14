import logging
import os
from pathlib import Path
from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_ready

# Load .env before reading config so Celery worker sees PROMETHEUS_URL, DATABASE_URL, etc.
from dotenv import load_dotenv
_env_path = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(dotenv_path=_env_path, override=True)

from app.config import CELERY_BROKER_URL, CELERY_RESULT_BACKEND

# Ensure env vars match validated config so Celery internals that read from os.environ get correct URLs
os.environ["CELERY_BROKER_URL"] = CELERY_BROKER_URL
os.environ["CELERY_RESULT_BACKEND"] = CELERY_RESULT_BACKEND

# Defaults leave room for long Ansible provision jobs; periodic tasks override shorter.
_DEFAULT_SOFT_LIMIT = int(os.getenv("CELERY_SOFT_TIME_LIMIT", str(4 * 3600)))
_DEFAULT_HARD_LIMIT = int(os.getenv("CELERY_TIME_LIMIT", str(4 * 3600 + 300)))
_MAX_TASKS_PER_CHILD = int(os.getenv("CELERY_MAX_TASKS_PER_CHILD", "40"))

celery_app = Celery("dbaas", broker=CELERY_BROKER_URL, backend=CELERY_RESULT_BACKEND)
celery_app.conf.update(
    task_ignore_result=False,
    task_track_started=True,
    # One reserved task per child so a long job does not hold the rest of the queue.
    worker_prefetch_multiplier=1,
    # Re-queue if the worker process dies mid-task (common when Mac kills nohup workers).
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Recycle children to avoid leaked SSH/Ansible file descriptors.
    worker_max_tasks_per_child=_MAX_TASKS_PER_CHILD,
    task_soft_time_limit=_DEFAULT_SOFT_LIMIT,
    task_time_limit=_DEFAULT_HARD_LIMIT,
    broker_connection_retry_on_startup=True,
    # Periodic jobs must not block forever and starve provision/tune queues.
    task_annotations={
        "tasks.alert_monitor.check_alerts": {"soft_time_limit": 120, "time_limit": 180},
        "tasks.alert_monitor.check_resource_thresholds": {"soft_time_limit": 120, "time_limit": 180},
        "tasks.cluster_sync.sync_all_clusters": {"soft_time_limit": 180, "time_limit": 240},
        "tasks.qan_sampler.sample_all_clusters": {"soft_time_limit": 180, "time_limit": 240},
        "tasks.backup.evaluate_backup_schedules": {"soft_time_limit": 120, "time_limit": 180},
    },
    task_always_eager=os.getenv("CELERY_ALWAYS_EAGER", "false").lower() == "true",  # Run tasks synchronously in dev
    task_eager_propagates=True,
    imports=(
        'app.tasks.provision',
        'app.tasks.provision_redis',
        'app.tasks.provision_mongodb',
        'app.tasks.backup',
        'app.tasks.logical_backup',
        'app.tasks.restore',
        'app.tasks.rpc_token',
        'app.tasks.add_replica',
        'app.tasks.add_galera_node',  # Add Galera node(s) to existing cluster
        'app.tasks.repair',
        'app.tasks.provision_replica_cluster',
        'app.tasks.tuning',
        'app.tasks.failover',
        'app.tasks.load_balancer',
        'app.tasks.pgbouncer',
        'app.tasks.ssl',
        'app.tasks.pitr',
        'app.tasks.backup_verification',
        'app.tasks.alert_monitor',
        'app.tasks.node_actions',
        'app.tasks.import_cluster',
        'app.tasks.upgrade',
        'app.tasks.timescaledb',
        'app.tasks.cluster_sync',
        'app.tasks.qan_sampler',
    ),
    timezone="UTC",
)

# Ensure add_galera_node task is registered (worker must load this module)
try:
    from app.tasks import add_galera_node  # noqa: F401
except ImportError:
    pass

celery_app.conf.beat_schedule = {
    # Backup schedule polling - every minute
    "poll-backup-schedules": {
        "task": "tasks.backup.evaluate_backup_schedules",
        "schedule": float(os.getenv("BACKUP_SCHEDULE_POLL_SECONDS", "60")),
    },
    # Alert monitoring - every 30 seconds
    "check-alerts": {
        "task": "tasks.alert_monitor.check_alerts",
        "schedule": float(os.getenv("ALERT_CHECK_INTERVAL_SECONDS", "30")),
    },
    # Resource threshold checks - every minute
    "check-resource-thresholds": {
        "task": "tasks.alert_monitor.check_resource_thresholds",
        "schedule": float(os.getenv("RESOURCE_CHECK_INTERVAL_SECONDS", "60")),
    },
    # Cleanup old alerts - daily at 3 AM
    "cleanup-old-alerts": {
        "task": "tasks.alert_monitor.cleanup_old_alerts",
        "schedule": crontab(hour=3, minute=0),
        "kwargs": {"days": 30},
    },
    # Cluster state sync - every 30 seconds (sync node roles/status from Patroni)
    "sync-cluster-state": {
        "task": "tasks.cluster_sync.sync_all_clusters",
        "schedule": float(os.getenv("CLUSTER_SYNC_INTERVAL_SECONDS", "30")),
    },
    # Postgres QAN history — sample pg_stat_statements (PMM-style digests)
    "sample-qan-postgres": {
        "task": "tasks.qan_sampler.sample_all_clusters",
        "schedule": float(os.getenv("QAN_SAMPLE_INTERVAL_SECONDS", "60")),
    },
    # Prune old QAN samples — daily at 4 AM UTC
    "cleanup-qan-samples": {
        "task": "tasks.qan_sampler.cleanup_old_samples",
        "schedule": crontab(hour=4, minute=0),
    },
    # Audit log retention — daily at 2 AM UTC
    "cleanup-audit-logs": {
        "task": "tasks.audit_retention.cleanup_old_audit_logs",
        "schedule": crontab(hour=2, minute=0),
        "kwargs": {"days": int(os.getenv("AUDIT_RETENTION_DAYS", "90"))},
    },
}

_logger = logging.getLogger(__name__)


@worker_ready.connect
def _recover_orphaned_jobs_on_start(sender=None, **kwargs):
    """Fail jobs left running by a worker that died, and release their clusters."""
    try:
        from app.services.orphan_jobs import recover_orphaned_jobs
        count = recover_orphaned_jobs(celery_app)
        if count:
            _logger.warning("Recovered %s orphaned job(s) on worker start", count)
    except Exception:
        _logger.exception("Orphaned job recovery failed")

