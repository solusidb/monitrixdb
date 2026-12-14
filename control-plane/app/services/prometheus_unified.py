"""
Unified observability snapshot — single PromQL alignment for UI vs Prometheus.

All cluster-scoped metrics should prefer `cluster_id="<uuid>"` (service discovery)
with instance-regex fallback, matching PrometheusClient.get_cluster_load_metrics
and anomaly detection logic.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .prometheus_client import PrometheusClient

logger = logging.getLogger(__name__)

OBSERVABILITY_SNAPSHOT_VERSION = "1"


def _node_ip_from_instance(inst: str) -> str:
    if not inst:
        return ""
    return inst.split(":")[0] if ":" in inst else inst


async def _resolve_working_filter(
    prom_client: PrometheusClient, cluster_id: str, node_ips: List[str]
) -> Tuple[str, str]:
    """
    Returns (working_filter, strategy) where strategy is 'cluster_id' or 'instance'.
    """
    cluster_id_filter = f'{{cluster_id="{cluster_id}"}}'
    load1m = await prom_client.query(f"avg(node_load1{cluster_id_filter})")
    load1m_value = prom_client._extract_value(load1m)  # noqa: SLF001
    if load1m_value is not None:
        return cluster_id_filter, "cluster_id"

    if node_ips:
        ip_re_escaped = [ip.replace(".", "[.]") for ip in node_ips]
        instance_pattern = "|".join([f"{ip}:9100" for ip in ip_re_escaped])
        instance_filter = f'{{instance=~"{instance_pattern}"}}'
        load1m = await prom_client.query(f"avg(node_load1{instance_filter})")
        load1m_value = prom_client._extract_value(load1m)  # noqa: SLF001
        if load1m_value is not None:
            return instance_filter, "instance_regex"
    return cluster_id_filter, "cluster_id"


def _engine_db_up_metric(engine_lower: str) -> Optional[str]:
    if engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge"):
        return "pg_up"
    if engine_lower in ("mysql", "mariadb", "percona"):
        return "mysql_up"
    if engine_lower.startswith("redis"):
        return "redis_up"
    return None


async def build_observability_snapshot(
    prom_client: PrometheusClient,
    cluster_id: str,
    cluster_name: Optional[str],
    engine: str,
    node_ips: List[str],
    node_roles: Optional[List[Optional[str]]] = None,
    include_pending_alerts: bool = True,
) -> Dict[str, Any]:
    """
    One response shape for: Prometheus reachability, label strategy, per-node exporter
    health, aggregate load line (same as cluster-load), and firing/pending alerts
    filtered by cluster_id.
    """
    engine_lower = (engine or "").lower()
    fetched_at = datetime.now(timezone.utc).isoformat()
    base_url = prom_client.base_url

    roles_by_index: List[Optional[str]] = list(node_roles) if node_roles else [None] * len(node_ips)
    while len(roles_by_index) < len(node_ips):
        roles_by_index.append(None)

    prometheus_reachable = False
    prometheus_error: Optional[str] = None
    try:
        ping = await prom_client.query("vector(1)")
        prometheus_reachable = ping.get("status") == "success"
    except Exception as e:
        prometheus_error = str(e)
        logger.warning("Prometheus unreachable for snapshot: %s", e)

    working_filter, filter_strategy = await _resolve_working_filter(
        prom_client, cluster_id, node_ips
    )

    cluster_metrics: Dict[str, Any] = {}
    try:
        cluster_metrics = await prom_client.get_cluster_load_metrics(cluster_id, node_ips)
    except Exception as e:
        logger.warning("cluster load in snapshot failed: %s", e)
        cluster_metrics = {"_error": str(e)}

    db_metric = _engine_db_up_metric(engine_lower)
    nodes_out: List[Dict[str, Any]] = []

    # Batch query db exporter metric by cluster_id when possible
    series_by_ip: Dict[str, Dict[str, Any]] = {ip: {} for ip in node_ips}
    if db_metric and prometheus_reachable:
        try:
            q = f'{db_metric}{{cluster_id="{cluster_id}"}}'
            res = await prom_client.query(q)
            if res.get("status") == "success":
                for item in res.get("data", {}).get("result", []):
                    m = item.get("metric") or {}
                    inst = m.get("instance", "")
                    ip = _node_ip_from_instance(inst)
                    if ip in series_by_ip:
                        val = item.get("value", [None, "0"])[1]
                        try:
                            series_by_ip[ip]["db_up"] = float(val)
                        except (TypeError, ValueError):
                            series_by_ip[ip]["db_up"] = None
                        series_by_ip[ip]["db_instance"] = inst
        except Exception as e:
            logger.debug("cluster_id batch %s query: %s", db_metric, e)

    for idx, ip in enumerate(node_ips):
        role = roles_by_index[idx] if idx < len(roles_by_index) else None
        entry: Dict[str, Any] = {
            "ip": ip,
            "role": role,
            "exporters": {},
        }
        if db_metric:
            if ip in series_by_ip and "db_up" in series_by_ip[ip]:
                entry["exporters"]["database_up"] = series_by_ip[ip].get("db_up")
                entry["exporters"]["database_instance"] = series_by_ip[ip].get("db_instance")
            else:
                # Per-node fallback: instance regex (same as UI panels)
                try:
                    qn = f'{db_metric}{{instance=~"{ip}(:.*)?"}}'
                    r = await prom_client.query(qn)
                    v = prom_client._extract_value(r) if r.get("status") == "success" else None  # noqa: SLF001
                    entry["exporters"]["database_up"] = v
                    inst_l = r.get("data", {}).get("result", [])
                    if inst_l:
                        entry["exporters"]["database_instance"] = (inst_l[0].get("metric") or {}).get(
                            "instance"
                        )
                except Exception as e:
                    entry["exporters"]["database_up_error"] = str(e)

        # node_exporter up
        try:
            up_q = f'up{{job=~"node_exporter|prometheus-node-exporter",instance=~"{ip.replace(".", "[.]")}:9100"}}'
            up_r = await prom_client.query(up_q)
            uv = prom_client._extract_value(up_r) if up_r.get("status") == "success" else None  # noqa: SLF001
            entry["exporters"]["node_exporter_up"] = uv
        except Exception as e:
            entry["exporters"]["node_exporter_error"] = str(e)

        nodes_out.append(entry)

    alerts_firing: List[Dict[str, Any]] = []
    alerts_pending: List[Dict[str, Any]] = []
    try:
        if prometheus_reachable:
            firing = await prom_client.list_alerts(state="firing")
            for a in firing:
                labels = a.get("labels") or {}
                if labels.get("cluster_id") == cluster_id:
                    alerts_firing.append(a)
            if include_pending_alerts:
                pending = await prom_client.list_alerts(state="pending")
                for a in pending:
                    labels = a.get("labels") or {}
                    if labels.get("cluster_id") == cluster_id:
                        alerts_pending.append(a)
    except Exception as e:
        logger.warning("list_alerts in snapshot: %s", e)

    return {
        "version": OBSERVABILITY_SNAPSHOT_VERSION,
        "fetched_at": fetched_at,
        "prometheus": {
            "url": base_url,
            "reachable": prometheus_reachable,
            "error": prometheus_error,
        },
        "alignment": {
            "cluster_id": cluster_id,
            "cluster_name": cluster_name,
            "engine": engine,
            "primary_filter_strategy": filter_strategy,
            "node_metrics_filter": working_filter.strip("{}"),
            "description": (
                "UI charts and this snapshot use the same Prometheus queries: "
                "prefer cluster_id label from service discovery; fall back to instance=~\"IP:9100\" for node metrics."
            ),
        },
        "cluster_metrics": cluster_metrics or {},
        "nodes": nodes_out,
        "alerts": {
            "firing": alerts_firing,
            "pending": alerts_pending,
            "totals": {"firing": len(alerts_firing), "pending": len(alerts_pending)},
        },
    }
