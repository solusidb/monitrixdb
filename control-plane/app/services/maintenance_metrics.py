import os
from typing import Optional


PROM_METRICS_DIR = os.getenv("PROM_METRICS_DIR", "/tmp/prometheus_sd")


def _escape(value: Optional[str]) -> str:
    if value is None:
        return ""
    return str(value).replace('"', r'\"')


def write_node_maintenance_metric(
    *,
    cluster_id: str,
    cluster_name: str,
    node_id: str,
    node_ip: Optional[str],
    node_hostname: Optional[str],
    action: str,
    active: bool,
) -> None:
    """
    Writes a gauge indicating whether a node is currently under maintenance.
    The metric is exposed via the Prometheus textfile collector.
    """
    os.makedirs(PROM_METRICS_DIR, exist_ok=True)

    filename = f"node_maintenance_{cluster_id}_{node_id}.prom"
    path = os.path.join(PROM_METRICS_DIR, filename)

    value = 1 if active else 0
    lines = [
        "# HELP dbaas_node_maintenance_active Indicates whether the node is in a maintenance window (1=yes, 0=no).",
        "# TYPE dbaas_node_maintenance_active gauge",
        (
            "dbaas_node_maintenance_active{"
            f'cluster_id="{_escape(cluster_id)}",'
            f'cluster_name="{_escape(cluster_name)}",'
            f'node_id="{_escape(node_id)}",'
            f'node_ip="{_escape(node_ip)}",'
            f'node_hostname="{_escape(node_hostname)}",'
            f'action="{_escape(action)}"'
            f"}} {value}"
        ),
    ]

    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")















