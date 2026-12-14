from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.ai_recommendations import (
    is_ai_enabled,
    generate_cluster_capacity_cost_advisor,
)
from ..services.query_based_monitoring import QueryBasedMonitoringService
from ..services.connection_manager import get_cluster_connection_string


router = APIRouter(prefix="/clusters/{cluster_id}/capacity/ai", tags=["capacity-ai"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def _build_postgres_capacity_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """
    Build capacity context for PostgreSQL clusters, reusing existing monitoring
    and advisor logic plus database growth metrics from Prometheus.
    """
    from .postgres_ai import _build_pg_metrics_context, _build_advisor_context, _attach_summary_context  # type: ignore[import]
    from .clusters import build_prometheus_client  # type: ignore[import]

    context: Dict[str, Any] = {
        "engine_family": "postgresql",
    }

    # Base metrics + dbOne hints / workload insights
    context.update(_build_pg_metrics_context(cluster, db, topic="capacity"))
    context.update(_build_advisor_context(cluster, db))
    _attach_summary_context(context)

    # Attach cluster_meta explicitly if missing
    if "cluster_meta" not in context:
        context["cluster_meta"] = {
            "id": str(cluster.id),
            "name": cluster.name,
            "engine": cluster.engine,
            "version": cluster.version,
            "topology": cluster.topology,
            "environment": cluster.environment,
            "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
        }

    # Optional database growth summary from Prometheus
    try:
        prom_client = build_prometheus_client(cluster)
        # 30-day window, coarse resolution
        duration = timedelta(days=30)
        metrics = await prom_client.get_database_growth_metrics(
            database_regex=".*",
            duration=duration,
            step="6h",
        )
        series: List[Dict[str, Any]] = metrics.get("series") or []

        db_summaries: List[Dict[str, Any]] = []
        total_growth_bytes = 0.0
        now_iso = metrics.get("end")

        for item in series:
            labels = item.get("labels") or {}
            datname = labels.get("datname") or labels.get("database") or "unknown"
            datapoints = item.get("datapoints") or []
            if len(datapoints) < 2:
                continue
            first = datapoints[0]
            last = datapoints[-1]
            try:
                size_start = float(first.get("value", 0.0))
                size_end = float(last.get("value", 0.0))
            except (TypeError, ValueError):
                continue
            growth_bytes = max(0.0, size_end - size_start)
            total_growth_bytes += growth_bytes
            db_summaries.append(
                {
                    "database": datname,
                    "size_start_bytes": int(size_start),
                    "size_end_bytes": int(size_end),
                    "growth_bytes": int(growth_bytes),
                },
            )

        # Sort by absolute growth descending and keep top few for context
        db_summaries.sort(key=lambda x: x.get("growth_bytes", 0), reverse=True)
        top_dbs = db_summaries[:5]
        total_size_end_bytes = sum(d.get("size_end_bytes", 0) for d in db_summaries)

        context["db_growth_summary"] = {
            "window_days": duration.days,
            "total_size_bytes": int(total_size_end_bytes),
            "total_growth_bytes": int(total_growth_bytes),
            "top_databases": top_dbs,
            "source_range": {
                "start": metrics.get("start"),
                "end": now_iso,
                "step": metrics.get("step"),
            },
        }
    except Exception as exc:  # noqa: BLE001
        # Best-effort only – do not fail if Prometheus / metrics are not available
        context["db_growth_error"] = str(exc)

    return context


async def _build_clickhouse_capacity_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """
    Build capacity context for ClickHouse clusters using Prometheus node_* and
    up{job="clickhouse_exporter"} metrics. No direct DB connection required.
    """
    from .clusters import build_prometheus_client  # type: ignore[import]
    from ..models import Node

    context: Dict[str, Any] = {
        "engine_family": "clickhouse",
        "topic": "capacity",
        "cluster_meta": {
            "id": str(cluster.id),
            "name": cluster.name,
            "engine": cluster.engine,
            "version": cluster.version,
            "topology": cluster.topology,
            "environment": cluster.environment,
            "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
        },
    }

    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    node_ips = [n.ip or n.hostname for n in nodes if (n.ip or n.hostname)]
    node_filter = "|".join([(ip or "").replace(".", "[.]") for ip in node_ips]) if node_ips else ""

    try:
        prom_client = build_prometheus_client(cluster)
        # Current metrics (instant)
        cpu_query = f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle",instance=~"{node_filter}(:.*)?\"}}[5m]))) * 100' if node_filter else '(1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m]))) * 100'
        mem_query = f'avg(100 - (100 * node_memory_MemAvailable_bytes{{instance=~"{node_filter}(:.*)?\"}} / node_memory_MemTotal_bytes{{instance=~"{node_filter}(:.*)?\"}}))' if node_filter else '100 - (100 * node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)'
        disk_query = f'avg(100 * (1 - (node_filesystem_avail_bytes{{mountpoint="/",instance=~"{node_filter}(:.*)?\"}} / node_filesystem_size_bytes{{mountpoint="/",instance=~"{node_filter}(:.*)?\"}})))' if node_filter else '100 * (1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}))'
        up_query = 'min(up{job="clickhouse_exporter"})'

        cpu_res = await prom_client.query(cpu_query)
        mem_res = await prom_client.query(mem_query)
        disk_res = await prom_client.query(disk_query)
        up_res = await prom_client.query(up_query)

        def _val(r: Any, default: float = 0.0) -> float:
            if not r or r.get("status") != "success":
                return default
            res = r.get("data", {}).get("result", [])
            if not res or len(res[0].get("value", [])) < 2:
                return default
            try:
                return float(res[0]["value"][1])
            except (TypeError, ValueError, IndexError):
                return default

        context["capacity_metrics"] = {
            "cpu_usage_pct": round(_val(cpu_res), 1),
            "memory_usage_pct": round(_val(mem_res), 1),
            "disk_usage_pct": round(_val(disk_res), 1),
            "exporters_up": int(_val(up_res, 1.0)),
            "node_count": len(node_ips),
        }
        context["summary"] = (
            f"ClickHouse cluster: {len(node_ips)} node(s). "
            f"CPU {context['capacity_metrics']['cpu_usage_pct']}%, "
            f"Memory {context['capacity_metrics']['memory_usage_pct']}%, "
            f"Disk {context['capacity_metrics']['disk_usage_pct']}%. "
            + ("Exporters up." if context["capacity_metrics"]["exporters_up"] >= 1 else "Check clickhouse_exporter targets.")
        )
    except Exception as exc:
        context["capacity_metrics"] = {"cpu_usage_pct": 0, "memory_usage_pct": 0, "disk_usage_pct": 0, "exporters_up": 0, "node_count": len(node_ips)}
        context["summary"] = f"ClickHouse cluster: {len(node_ips)} node(s). Prometheus metrics unavailable: {exc}"
        context["capacity_error"] = str(exc)

    return context


def _is_mysql_engine(engine: str) -> bool:
    value = (engine or "").lower()
    if "mongo" in value:
        return False
    return value in {"mysql", "mariadb", "percona"} or value.startswith("mysql") or "mariadb" in value or "percona" in value


def _is_mongodb_engine(engine: str) -> bool:
    return "mongo" in (engine or "").lower()


def _prom_scalar(result: Any, default: float = 0.0) -> float:
    if not result or result.get("status") != "success":
        return default
    rows = result.get("data", {}).get("result", [])
    if not rows or len(rows[0].get("value", [])) < 2:
        return default
    try:
        return float(rows[0]["value"][1])
    except (TypeError, ValueError, IndexError):
        return default


def _node_instance_regex(db: Session, cluster: Cluster) -> str:
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    ips = [n.ip or n.hostname for n in nodes if (n.ip or n.hostname)]
    if not ips:
        return ""
    return "|".join(ip.replace(".", "[.]") for ip in ips)


async def _query_capacity_metrics(
    cluster: Cluster,
    db: Session,
    queries: Dict[str, str],
) -> Dict[str, float]:
    from .clusters import build_prometheus_client

    prom_client = build_prometheus_client(cluster)
    values: Dict[str, float] = {}
    for name, query in queries.items():
        values[name] = _prom_scalar(await prom_client.query(query))
    return values


def _cluster_meta(cluster: Cluster) -> Dict[str, Any]:
    return {
        "id": str(cluster.id),
        "name": cluster.name,
        "engine": cluster.engine,
        "version": cluster.version,
        "topology": cluster.topology,
        "environment": cluster.environment,
        "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
    }


async def _build_mysql_capacity_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    instance = _node_instance_regex(db, cluster)
    selector = f'instance=~"{instance}(:.*)?"' if instance else ""
    host_sel = "{" + selector + "}" if selector else ""
    mysql_sel = "{" + selector + "}" if selector else ""

    queries = {
        "cpu_usage_pct": (
            f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle"{"," + selector if selector else ""}}}[5m]))) * 100'
        ),
        "memory_usage_pct": (
            f'avg(100 * (1 - (node_memory_MemAvailable_bytes{host_sel} / node_memory_MemTotal_bytes{host_sel})))'
            if host_sel
            else 'avg(100 * (1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)))'
        ),
        "disk_usage_pct": (
            f'avg(100 * (1 - (node_filesystem_avail_bytes{{mountpoint="/"{"," + selector if selector else ""}}} / node_filesystem_size_bytes{{mountpoint="/"{"," + selector if selector else ""}}})))'
        ),
        "mysql_up": f"min(mysql_up{mysql_sel})" if mysql_sel else "min(mysql_up)",
        "threads_connected": f"sum(mysql_global_status_threads_connected{mysql_sel})" if mysql_sel else "sum(mysql_global_status_threads_connected)",
        "max_connections": f"max(mysql_global_variables_max_connections{mysql_sel})" if mysql_sel else "max(mysql_global_variables_max_connections)",
        "buffer_pool_bytes": f"sum(mysql_global_status_innodb_buffer_pool_bytes_data{mysql_sel})" if mysql_sel else "sum(mysql_global_status_innodb_buffer_pool_bytes_data)",
        "buffer_pool_size_bytes": f"sum(mysql_global_variables_innodb_buffer_pool_size{mysql_sel})" if mysql_sel else "sum(mysql_global_variables_innodb_buffer_pool_size)",
        "slow_queries": f"sum(rate(mysql_global_status_slow_queries{mysql_sel}[5m]))" if mysql_sel else "sum(rate(mysql_global_status_slow_queries[5m]))",
        "questions_per_sec": f"sum(rate(mysql_global_status_questions{mysql_sel}[5m]))" if mysql_sel else "sum(rate(mysql_global_status_questions[5m]))",
    }

    context: Dict[str, Any] = {
        "engine_family": "mysql",
        "topic": "capacity",
        "cluster_meta": _cluster_meta(cluster),
    }
    try:
        metrics = await _query_capacity_metrics(cluster, db, queries)
        pool_size = metrics.get("buffer_pool_size_bytes") or 0
        pool_used = metrics.get("buffer_pool_bytes") or 0
        pool_pct = round((pool_used / pool_size) * 100, 1) if pool_size else 0
        max_conn = metrics.get("max_connections") or 0
        threads = metrics.get("threads_connected") or 0
        conn_pct = round((threads / max_conn) * 100, 1) if max_conn else 0
        context["capacity_metrics"] = {
            "cpu_usage_pct": round(metrics.get("cpu_usage_pct", 0), 1),
            "memory_usage_pct": round(metrics.get("memory_usage_pct", 0), 1),
            "disk_usage_pct": round(metrics.get("disk_usage_pct", 0), 1),
            "mysql_up": metrics.get("mysql_up", 0),
            "threads_connected": threads,
            "max_connections": max_conn,
            "connections_used_pct": conn_pct,
            "innodb_buffer_pool_used_pct": pool_pct,
            "slow_queries_per_sec": round(metrics.get("slow_queries", 0), 3),
            "questions_per_sec": round(metrics.get("questions_per_sec", 0), 2),
        }
        context["summary"] = (
            f"MySQL-family cluster ({cluster.engine} {cluster.version}). "
            f"CPU {context['capacity_metrics']['cpu_usage_pct']}%, "
            f"memory {context['capacity_metrics']['memory_usage_pct']}%, "
            f"disk {context['capacity_metrics']['disk_usage_pct']}%. "
            f"Connections {threads:.0f}/{max_conn:.0f} ({conn_pct}%). "
            f"InnoDB buffer pool {pool_pct}% full. "
            f"Questions/s {context['capacity_metrics']['questions_per_sec']}, "
            f"slow queries/s {context['capacity_metrics']['slow_queries_per_sec']}."
        )
    except Exception as exc:
        context["capacity_error"] = str(exc)
        context["summary"] = f"MySQL-family cluster. Prometheus metrics unavailable: {exc}"
    return context


async def _build_mongodb_capacity_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    instance = _node_instance_regex(db, cluster)
    selector = f'instance=~"{instance}(:.*)?"' if instance else ""
    host_sel = "{" + selector + "}" if selector else ""
    mongo_extra = ("," + selector) if selector else ""

    queries = {
        "cpu_usage_pct": (
            f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle"{"," + selector if selector else ""}}}[5m]))) * 100'
        ),
        "memory_usage_pct": (
            f'avg(100 * (1 - (node_memory_MemAvailable_bytes{host_sel} / node_memory_MemTotal_bytes{host_sel})))'
            if host_sel
            else 'avg(100 * (1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)))'
        ),
        "disk_usage_pct": (
            f'avg(100 * (1 - (node_filesystem_avail_bytes{{mountpoint="/"{"," + selector if selector else ""}}} / node_filesystem_size_bytes{{mountpoint="/"{"," + selector if selector else ""}}})))'
        ),
        "mongodb_up": f"min(mongodb_up{{{selector}}})" if selector else "min(mongodb_up)",
        "connections_current": f'sum(mongodb_ss_connections{{conn_type="current"{mongo_extra}}})',
        "connections_available": f'sum(mongodb_ss_connections{{conn_type="available"{mongo_extra}}})',
        "resident_memory_mb": f"sum(mongodb_ss_mem_resident{{{selector}}})" if selector else "sum(mongodb_ss_mem_resident)",
        "cache_bytes": f"sum(mongodb_ss_wt_cache_bytes_currently_in_the_cache{{{selector}}})" if selector else "sum(mongodb_ss_wt_cache_bytes_currently_in_the_cache)",
        "cache_max_bytes": f"sum(mongodb_ss_wt_cache_maximum_bytes_configured{{{selector}}})" if selector else "sum(mongodb_ss_wt_cache_maximum_bytes_configured)",
    }

    context: Dict[str, Any] = {
        "engine_family": "mongodb",
        "topic": "capacity",
        "cluster_meta": _cluster_meta(cluster),
    }
    try:
        metrics = await _query_capacity_metrics(cluster, db, queries)
        current = metrics.get("connections_current") or 0
        available = metrics.get("connections_available") or 0
        conn_pct = round((current / (current + available)) * 100, 1) if (current + available) else 0
        cache_max = metrics.get("cache_max_bytes") or 0
        cache_used = metrics.get("cache_bytes") or 0
        cache_pct = round((cache_used / cache_max) * 100, 1) if cache_max else 0
        context["capacity_metrics"] = {
            "cpu_usage_pct": round(metrics.get("cpu_usage_pct", 0), 1),
            "memory_usage_pct": round(metrics.get("memory_usage_pct", 0), 1),
            "disk_usage_pct": round(metrics.get("disk_usage_pct", 0), 1),
            "mongodb_up": metrics.get("mongodb_up", 0),
            "connections_current": current,
            "connections_available": available,
            "connections_used_pct": conn_pct,
            "resident_memory_mb": round(metrics.get("resident_memory_mb", 0), 1),
            "wiredtiger_cache_used_pct": cache_pct,
        }
        context["summary"] = (
            f"MongoDB cluster ({cluster.engine} {cluster.version}). "
            f"CPU {context['capacity_metrics']['cpu_usage_pct']}%, "
            f"memory {context['capacity_metrics']['memory_usage_pct']}%, "
            f"disk {context['capacity_metrics']['disk_usage_pct']}%. "
            f"Connections {current:.0f} current / {available:.0f} available ({conn_pct}% used). "
            f"Resident memory {context['capacity_metrics']['resident_memory_mb']} MB. "
            f"WiredTiger cache {cache_pct}% full."
        )
    except Exception as exc:
        context["capacity_error"] = str(exc)
        context["summary"] = f"MongoDB cluster. Prometheus metrics unavailable: {exc}"
    return context


def _build_redis_capacity_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """
    Build capacity context for Redis clusters by reusing Redis AI helpers.
    """
    from .redis_ops import _get_redis_client as get_redis_client_for_cluster  # type: ignore[import]
    from .redis_ai import _build_memory_context, _build_connections_context, _build_backup_context, _attach_summary_context  # type: ignore[import]

    client = get_redis_client_for_cluster(cluster, db=db)
    topic = "capacity"

    context: Dict[str, Any] = {
        "topic": topic,
        "engine_family": "redis",
    }

    # For capacity we care about memory + connections + persistence metadata.
    context.update(_build_memory_context(client))
    context.update(_build_connections_context(client))
    context.update(_build_backup_context(cluster, db))
    _attach_summary_context(context)

    context["cluster_meta"] = {
        "id": str(cluster.id),
        "name": cluster.name,
        "engine": cluster.engine,
        "version": cluster.version,
        "topology": cluster.topology,
        "environment": cluster.environment,
        "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
    }

    return context


@router.get("/advisor")
async def get_capacity_cost_advisor(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get AI-powered capacity & cost advisor for a cluster.

    Supports PostgreSQL, MySQL/MariaDB/Percona, MongoDB, Redis/Valkey, and ClickHouse.
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration is not configured. Set OPENROUTER_API_KEY in control-plane .env to enable AI recommendations.",
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)

    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    context: Dict[str, Any]

    if engine_lower.startswith("postgres"):
        context = await _build_postgres_capacity_context(cluster, db)
    elif "redis" in engine_lower or engine_lower == "valkey":
        context = _build_redis_capacity_context(cluster, db)
    elif engine_lower == "clickhouse":
        context = await _build_clickhouse_capacity_context(cluster, db)
    elif _is_mysql_engine(engine_lower):
        context = await _build_mysql_capacity_context(cluster, db)
    elif _is_mongodb_engine(engine_lower):
        context = await _build_mongodb_capacity_context(cluster, db)
    else:
        raise HTTPException(
            status_code=400,
            detail="Capacity & cost advisor is not supported for this engine.",
        )

    ai_result = generate_cluster_capacity_cost_advisor(cluster=cluster, context=context)
    if not ai_result.get("success"):
        raise HTTPException(
            status_code=502,
            detail=ai_result.get("error", "Failed to generate capacity & cost advisor report"),
        )

    record_ai_usage(db, org, ai_result)
    return ai_result














