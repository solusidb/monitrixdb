from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Dict, Iterable

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from ..models import BackupRun, Cluster


PROM_METRICS_DIR = os.getenv("PROM_METRICS_DIR", "/tmp/prometheus_sd")
METRICS_FILENAME = "backup_metrics.prom"


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _to_timestamp(value: datetime | None) -> float:
    if not value:
        return 0.0
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).timestamp()


def write_backup_metrics_snapshot(session: Session) -> None:
    """
    Export aggregated backup metrics to a Prometheus textfile.
    Requires node_exporter textfile collector or equivalent.
    """
    _ensure_dir(PROM_METRICS_DIR)
    path = os.path.join(PROM_METRICS_DIR, METRICS_FILENAME)

    success_case = case((BackupRun.status == "succeeded", BackupRun.completed_at))
    failure_case = case((BackupRun.status == "failed", BackupRun.completed_at))

    stats: Iterable = (
        session.query(
            BackupRun.cluster_id.label("cluster_id"),
            func.count(BackupRun.id).label("total_runs"),
            func.sum(case((BackupRun.status == "succeeded", 1), else_=0)).label("success_count"),
            func.sum(case((BackupRun.status == "failed", 1), else_=0)).label("failure_count"),
            func.max(success_case).label("last_success_at"),
            func.max(failure_case).label("last_failure_at"),
        )
        .group_by(BackupRun.cluster_id)
        .all()
    )

    cluster_ids = {str(row.cluster_id) for row in stats if row.cluster_id}
    cluster_names: Dict[str, str] = {}
    if cluster_ids:
        cluster_names = {
            str(result.id): result.name
            for result in session.query(Cluster.id, Cluster.name).filter(Cluster.id.in_(cluster_ids)).all()
        }

    def _metric_labels(cluster_id: str) -> str:
        cluster_name = cluster_names.get(cluster_id)
        if cluster_name:
            safe_name = cluster_name.replace('"', r'\"')
            return f'cluster_id="{cluster_id}",cluster_name="{safe_name}"'
        return f'cluster_id="{cluster_id}"'

    lines = [
        "# HELP dbaas_backup_last_success_timestamp_seconds Timestamp of the last successful backup per cluster",
        "# TYPE dbaas_backup_last_success_timestamp_seconds gauge",
    ]

    for row in stats:
        cluster_id = str(row.cluster_id)
        last_success_ts = _to_timestamp(row.last_success_at)
        lines.append(
            f'dbaas_backup_last_success_timestamp_seconds{{{_metric_labels(cluster_id)}}} {last_success_ts}'
        )

    lines.extend(
        [
            "# HELP dbaas_backup_last_failure_timestamp_seconds Timestamp of the last failed backup per cluster",
            "# TYPE dbaas_backup_last_failure_timestamp_seconds gauge",
        ]
    )

    for row in stats:
        cluster_id = str(row.cluster_id)
        last_failure_ts = _to_timestamp(row.last_failure_at)
        lines.append(
            f'dbaas_backup_last_failure_timestamp_seconds{{{_metric_labels(cluster_id)}}} {last_failure_ts}'
        )

    lines.extend(
        [
            "# HELP dbaas_backup_success_total Total successful backups per cluster",
            "# TYPE dbaas_backup_success_total counter",
        ]
    )

    for row in stats:
        cluster_id = str(row.cluster_id)
        success = int(row.success_count or 0)
        lines.append(f'dbaas_backup_success_total{{{_metric_labels(cluster_id)}}} {success}')

    lines.extend(
        [
            "# HELP dbaas_backup_failure_total Total failed backups per cluster",
            "# TYPE dbaas_backup_failure_total counter",
        ]
    )

    for row in stats:
        cluster_id = str(row.cluster_id)
        failure = int(row.failure_count or 0)
        lines.append(f'dbaas_backup_failure_total{{{_metric_labels(cluster_id)}}} {failure}')

    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")

