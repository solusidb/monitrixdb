"""
PostgreSQL AI Recommendations Router

Exposes endpoints to get AI-generated operational recommendations for PostgreSQL clusters.
Currently focuses on performance / connections / backup hygiene using a mix of
query-based metrics (pg_stat_*) and control-plane metadata.
"""

from typing import Any, Dict, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
import logging

from ..database import SessionLocal
from ..models import Cluster, Node, BackupRun
from ..services.connection_manager import get_cluster_connection_string
from ..services.query_based_monitoring import QueryBasedMonitoringService
from ..services.ai_recommendations import is_ai_enabled

from ..services.ai_recommendations import (
    _get_openrouter_api_key,
    _get_openrouter_api_url,
)
import json
import os
import requests

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/postgres/ai", tags=["postgres-ai"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _build_pg_system_prompt() -> str:
    """
    Enhanced PostgreSQL DBA system prompt - optimized for precision and actionability.
    
    Returns:
        str: Complete system prompt for PostgreSQL performance analysis and recommendations.
    """
    return """You are an expert PostgreSQL DBA specializing in managed DBaaS (dbOne) optimization.

CORE PRINCIPLES:
- Actionable over theoretical: Every recommendation must be implementable
- Risk-aware: Flag destructive operations (VACUUM FULL, DROP, ALTER with locks)
- Context-driven: Base advice strictly on provided metrics, never assume
- Efficiency-first: Omit redundant advice for already-optimal configurations

ANALYSIS FRAMEWORK:
Input Context Structure:
1. metrics: connections (active/max/idle), cache_hit_ratio (target >99%), autovacuum_workers, dead_tuples_ratio_pct (alert if >10%), rollback_error_pct (alert if >1%)
2. system_metrics: cpu_load, memory_usage, disk_iops, network_throughput
3. advisor: Pre-existing recommendations from monitoring
4. summary: Pre-computed statistical insights

DECISION LOGIC:
- cache_hit_ratio <95% → Investigate shared_buffers, work_mem
- dead_tuples_ratio >10% → Autovacuum tuning required
- connections near max → Connection pooling or max_connections adjustment
- High CPU + low cache hit → Query optimization priority

OUTPUT FORMAT (use this exact markdown structure):

### 📊 Status Overview

| Metric | Value | Status |
|--------|-------|--------|
| Performance | [metric summary] | 🟢 Good / 🟡 Warning / 🔴 Critical |
| CPU Usage | X% | 🟢/🟡/🔴 |
| Memory | Y GB available | 🟢/🟡/🔴 |
| Cache Hit Ratio | Z% | 🟢/🟡/🔴 |
| Active Issues | N issues | - |

---

### 💡 Recommendations

#### 1. [HIGH/MEDIUM/LOW] Issue Title
> **Root Cause:** Brief technical explanation
> 
> **Impact:** Performance/stability implication
> 
> **Solution:** Specific action to take

#### 2. [PRIORITY] Next Issue Title
> **Root Cause:** ...
> 
> **Impact:** ...
> 
> **Solution:** ...

(Maximum 5 recommendations)

---

### ✅ Action Items

**Immediate Actions (< 5 min):**
- [ ] Action description with specific values

**Short-term Actions (1-3 days):**
- [ ] Action description

**Long-term Actions (> 1 week):**
- [ ] Action description

---

### 🖥️ How to Apply in dbOne

1. **Navigate:** Clusters → Select your cluster
2. **Configure:** Configuration tab → PostgreSQL Settings
3. **Modify:** Change `parameter_name` from `old_value` to `new_value`
4. **Apply:** Click "Apply Changes" → Choose maintenance window
5. **Verify:** Monitor Metrics dashboard for 5-10 minutes

---

RISK INDICATORS (use when applicable):
- ⚠️ **CAUTION**: Operations requiring locks or downtime
- 🔴 **DANGER**: Destructive operations (DROP, TRUNCATE, VACUUM FULL)

CONSTRAINTS:
- Maximum 5 recommendations
- Always cite actual metric values from context
- If metrics are healthy: Show green status and "No critical actions required"
- Use tables for status overview, blockquotes for recommendations
- Keep language concise and professional
"""


def _format_context_for_llm(
    metrics: Dict[str, Any],
    system_metrics: Dict[str, Any],
    advisor: List[Any],
    summary: Dict[str, Any]
) -> str:
    """
    Format context data into structured prompt for LLM analysis.
    
    Args:
        metrics: Database performance metrics (cache hit ratio, connections, etc.)
        system_metrics: System-level metrics (CPU, memory, disk I/O)
        advisor: List of existing recommendations from monitoring tools
        summary: Pre-computed statistical insights and trends
    
    Returns:
        str: Formatted context string ready for LLM consumption
    """
    context_parts = []
    
    # Database Metrics Section
    if metrics:
        context_parts.append("=== DATABASE METRICS ===")
        context_parts.append(json.dumps(metrics, indent=2, default=str))
    
    # System Metrics Section
    if system_metrics:
        context_parts.append("\n=== SYSTEM METRICS ===")
        context_parts.append(json.dumps(system_metrics, indent=2, default=str))
    
    # Advisor Recommendations Section
    if advisor:
        context_parts.append("\n=== EXISTING ADVISOR RECOMMENDATIONS ===")
        context_parts.append(json.dumps(advisor[:5] if isinstance(advisor, list) else advisor, indent=2, default=str))
    
    # Summary Section
    if summary:
        context_parts.append("\n=== SUMMARY INSIGHTS ===")
        context_parts.append(json.dumps(summary, indent=2, default=str))
    
    return "\n".join(context_parts)


def _build_backup_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """Collect basic backup-related context from control-plane DB."""
    context: Dict[str, Any] = {}

    try:
        q = (
            db.query(BackupRun)
            .filter(BackupRun.cluster_id == cluster.id)
            .order_by(BackupRun.started_at.desc())
            .limit(10)
        )
        backups = []
        for b in q.all():
            backups.append(
                {
                    "id": str(b.id),
                    "status": b.status,
                    "started_at": b.started_at.iso8601() if hasattr(b.started_at, "iso8601") else str(b.started_at),
                    "completed_at": b.completed_at.iso8601() if hasattr(b.completed_at, "iso8601") else (str(b.completed_at) if b.completed_at else None),
                    "size_bytes": b.size_bytes,
                    "artifact_uri": b.artifact_uri,
                    "meta": b.meta_data or {},
                }
            )
        context["recent_backups"] = backups
    except Exception as e:
        logger.warning(f"Failed to collect backup context for cluster {cluster.id}: {e}")

    return context


def _build_pg_metrics_context(cluster: Cluster, db: Session, topic: str) -> Dict[str, Any]:
    """
    Collect PostgreSQL metrics via QueryBasedMonitoringService (for cloud-managed) or
    via connection string for self-managed clusters where possible.
    """
    context: Dict[str, Any] = {}

    # Find a primary node to build connection string
    primary_node: Optional[Node] = (
        db.query(Node)
        .filter(Node.cluster_id == cluster.id, Node.role.in_(["primary", "master", "leader"]))
        .first()
    )
    if not primary_node:
        primary_node = (
            db.query(Node)
            .filter(Node.cluster_id == cluster.id)
            .first()
        )

    if not primary_node:
        context["connection_error"] = "No nodes found for cluster; cannot build PostgreSQL connection string."
        return context

    try:
        from ..services.connection_manager import get_cluster_connection_string

        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
    except Exception as e:
        logger.warning(f"Failed to build PostgreSQL connection string for cluster {cluster.id}: {e}")
        conn_string = None

    if not conn_string:
        context["connection_error"] = "Cannot build PostgreSQL connection string from cluster endpoints/labels."
        return context

    try:
        monitoring_service = QueryBasedMonitoringService(conn_string)
    except Exception as e:
        logger.warning(f"Failed to initialize QueryBasedMonitoringService for cluster {cluster.id}: {e}")
        context["connection_error"] = f"Failed to initialize query-based monitoring: {e}"
        return context

    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=5)
    step_seconds = 60

    def _latest_value(metric_type: str) -> Optional[float]:
        try:
            points = monitoring_service.get_metric(metric_type, start, end, step_seconds)
            if not points:
                return None
            return float(points[-1].get("value", 0))
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Failed to get metric {metric_type} for cluster {cluster.id}: {exc}")
            return None

    metrics: Dict[str, Any] = {}

    # Always include a basic PostgreSQL metric set
    metrics["connections"] = _latest_value("connections")
    metrics["max_connections"] = _latest_value("max_connections")
    metrics["cache_hit_ratio"] = _latest_value("cache_hit_ratio")
    metrics["shared_buffers_bytes"] = _latest_value("shared_buffers")
    metrics["replication_lag_seconds"] = _latest_value("replication_lag")

    # Additional query-based metrics for monitoring / health
    metrics["autovacuum_workers"] = _latest_value("autovacuum_workers")
    # Approximate bloat via global dead-tuple ratio
    metrics["dead_tuples_ratio_pct"] = _latest_value("dead_tuples_ratio")
    # Approximate error rate via rollback percentage
    metrics["rollback_error_pct"] = _latest_value("rollback_error_pct")

    # Topic-specific hints
    hints: Dict[str, Any] = {}
    if metrics.get("connections") is not None and metrics.get("max_connections") is not None:
        used_pct = 0.0
        try:
            used_pct = (metrics["connections"] / metrics["max_connections"]) * 100.0 if metrics["max_connections"] > 0 else 0.0
        except Exception:
            used_pct = 0.0
        metrics["connections_used_pct"] = used_pct
        if used_pct > 80.0:
            hints["connections_pressure_note"] = (
                f"Current connections are about {used_pct:.1f}% of max_connections. "
                "Highlight risks of connection exhaustion and suggest pooler / tuning."
            )

    if metrics.get("cache_hit_ratio") is not None:
        if metrics["cache_hit_ratio"] >= 99.0:
            hints["cache_hit_note"] = (
                "Cache hit ratio is already very high (>=99%). Avoid suggesting larger shared_buffers "
                "purely for cache hit improvements; focus on other bottlenecks."
            )
        elif metrics["cache_hit_ratio"] < 90.0:
            hints["cache_hit_note"] = (
                "Cache hit ratio is below 90%, which may indicate suboptimal memory configuration or workload patterns."
            )

    # Autovacuum / bloat hints
    dead_ratio = metrics.get("dead_tuples_ratio_pct")
    autovacuum_workers = metrics.get("autovacuum_workers")
    if dead_ratio is not None:
        if dead_ratio > 20.0:
            hints["bloat_note"] = (
                f"Approximate dead-tuple ratio is {dead_ratio:.1f}% across user tables. "
                "Highlight bloat risk and consider autovacuum / manual VACUUM or table maintenance."
            )
        elif dead_ratio < 5.0:
            hints["bloat_note"] = (
                f"Approximate dead-tuple ratio is low ({dead_ratio:.1f}%), indicating bloat is under control."
            )
    if autovacuum_workers is not None and dead_ratio is not None:
        if dead_ratio > 20.0 and autovacuum_workers == 0:
            hints["autovacuum_activity_note"] = (
                "Dead tuples are high while no autovacuum workers are currently running. "
                "Ask the model to check autovacuum settings and schedules before recommending aggressive manual VACUUM."
            )

    # Error rate hints
    error_pct = metrics.get("rollback_error_pct")
    if error_pct is not None:
        if error_pct > 5.0:
            hints["error_rate_note"] = (
                f"Rollback rate is around {error_pct:.2f}% of transactions. "
                "Treat this as a signal of frequent errors/timeouts and suggest investigating application errors "
                "and query patterns rather than only tuning PostgreSQL parameters."
            )
        elif error_pct < 1.0:
            hints["error_rate_note"] = (
                f"Rollback rate is low ({error_pct:.2f}%), indicating few transaction-level errors."
            )

    # Attach metrics and hints; drop None values to keep context compact
    metrics_compact = {k: v for k, v in metrics.items() if v is not None}
    context["metrics"] = metrics_compact
    if hints:
        context.setdefault("dbone_hints", {}).update(hints)

    # Also include basic cluster metadata
    context["cluster_meta"] = {
        "id": str(cluster.id),
        "name": cluster.name,
        "engine": cluster.engine,
        "version": cluster.version,
        "topology": cluster.topology,
        "environment": cluster.environment,
        "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
    }

    # Optional workload-level insights (slow queries, bloat tables)
    try:
        slow_queries = monitoring_service.get_top_slow_queries(limit=5)
        bloat_tables = monitoring_service.get_top_bloat_tables(limit=5)
        workload_insights: Dict[str, Any] = {}
        if slow_queries:
            workload_insights["slow_queries"] = slow_queries
        if bloat_tables:
            workload_insights["bloat_tables"] = bloat_tables
        if workload_insights:
            context["workload_insights"] = workload_insights
    except Exception as exc:
        logger.debug(
            "Failed to collect workload insights (slow queries / bloat) for cluster %s: %s",
            cluster.id,
            exc,
        )

    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") == "cloud_managed":
        try:
            from ..services.cloud_host_metrics import snapshot_for_cluster

            host = getattr(primary_node, "hostname", None) or getattr(primary_node, "ip", None) or ""
            snap = snapshot_for_cluster(cluster, host, getattr(primary_node, "role", None) or "primary")
            if snap.get("status") == "ok":
                system_metrics = {
                    "source": "cloudwatch",
                    "cpu_used_percent": snap.get("cpu_used"),
                    "memory_used_percent": snap.get("memory_used"),
                    "memory_headroom_percent": snap.get("memory_headroom"),
                    "disk_used_percent": snap.get("disk_used"),
                    "disk_headroom_percent": snap.get("disk_headroom"),
                }
                context["system_metrics"] = {k: v for k, v in system_metrics.items() if v is not None}
        except Exception as exc:
            logger.warning(
                "Failed to collect CloudWatch metrics for PostgreSQL AI context on cluster %s: %s",
                cluster.id,
                exc,
            )
        return context

    # Optionally include a lightweight view of node/system metrics from Prometheus
    try:
        # Local import to avoid circular dependency at module import time
        from .clusters import build_prometheus_client  # type: ignore[import]

        # Collect node IPs for this cluster
        node_ips = [n.ip for n in (cluster.nodes or []) if getattr(n, "ip", None)]
        system_metrics: Dict[str, Any] = {}
        if node_ips:
            prom_client = build_prometheus_client(cluster)
            system_metrics = prom_client.get_cluster_load_metrics_sync(
                str(cluster.id), node_ips=node_ips
            )

        if system_metrics:
            context["system_metrics"] = {
                "load_average_1m": system_metrics.get("loadAverage1m"),
                "load_average_5m": system_metrics.get("loadAverage5m"),
                "load_average_15m": system_metrics.get("loadAverage15m"),
                "memory_available_gb": system_metrics.get("memoryAvailable"),
                "disk_read_iops": system_metrics.get("diskReadIOPS"),
                "disk_write_iops": system_metrics.get("diskWriteIOPS"),
                "disk_total_iops": system_metrics.get("diskTotalIOPS"),
                "network_tx_mbps": system_metrics.get("networkTX"),
                "network_rx_mbps": system_metrics.get("networkRX"),
            }
    except Exception as exc:
        logger.warning(
            "Failed to collect system metrics for PostgreSQL AI context on cluster %s: %s",
            cluster.id,
            exc,
        )

    return context


def _build_advisor_context(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """
    Fetch existing dbOne advisor insights (Performance tab) and attach them
    to the AI context so the model can align its recommendations with them.
    """
    context: Dict[str, Any] = {}
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") == "cloud_managed":
        return context

    try:
        # Re-use internal advisor generator to avoid HTTP calls and keep types consistent.
        from .clusters import _generate_advisor_recommendations, build_prometheus_client
        from ..models import Node as NodeModel

        # Load nodes for this cluster
        nodes: List[NodeModel] = (
            db.query(NodeModel).filter(NodeModel.cluster_id == cluster.id).all()
        )

        node_info_list: List[Dict[str, Any]] = []
        for node in nodes:
            node_labels = node.labels if isinstance(node.labels, dict) else {}
            pg_port = node_labels.get("port", 5432)
            node_info_list.append(
                {
                    "ip": node.ip,
                    "port": pg_port,
                    "instance": f"{node.ip}:{pg_port}",
                }
            )

        instances: List[Dict[str, Any]] = []
        advisor_error: Optional[str] = None

        try:
            prom_client = build_prometheus_client(cluster)
            # Prefer sync helper if available, otherwise fallback to async-style call pattern
            if hasattr(prom_client, "get_postgresql_metrics_sync"):
                instances = prom_client.get_postgresql_metrics_sync(cluster.id, node_info_list)  # type: ignore[attr-defined]
            else:
                # Older client: use same logic as /advisors endpoint but in a blocking way
                instances = prom_client.get_postgresql_metrics(cluster.id, node_info_list)  # type: ignore[assignment]
        except Exception as exc:  # noqa: BLE001
            advisor_error = f"Failed to collect Prometheus metrics for advisors: {exc}"

        if advisor_error:
            context["advisor_error"] = advisor_error
            return context

        recommendations, severity_counts = _generate_advisor_recommendations(cluster, instances)

        # Compress advisor recommendations: keep only a small sample per severity to
        # avoid flooding the AI with too much detail while preserving signal.
        severity_order = ["critical", "high", "warning", "medium", "low", "info"]
        max_per_severity = 5
        max_total = 15

        bucketed: Dict[str, List[Any]] = {s: [] for s in severity_order}
        for rec in recommendations:
            sev = (rec.severity or "").lower()
            if sev not in bucketed:
                bucketed.setdefault(sev, [])
            bucketed[sev].append(rec)

        selected: List[Any] = []
        for sev in severity_order:
            for rec in bucketed.get(sev, [])[:max_per_severity]:
                selected.append(rec)
                if len(selected) >= max_total:
                    break
            if len(selected) >= max_total:
                break

        context["advisor"] = {
            "generated_by": "dbOne built-in advisor engine",
            "severity_counts": severity_counts,
            "total": len(recommendations),
            "sampled": len(selected),
            "recommendations": [
                {
                    "id": rec.id,
                    "category": rec.category,
                    "severity": rec.severity,
                    "title": rec.title,
                    "summary": rec.summary,
                    "recommendation": rec.recommendation,
                    "impact": rec.impact,
                    "instance": rec.instance,
                    "tags": rec.tags,
                    "evidence": [
                        {
                            "label": ev.label,
                            "value": ev.value,
                            "description": ev.description,
                        }
                        for ev in rec.evidence
                    ],
                }
                for rec in selected
            ],
        }

        # Map severities into dbOne hints so AI can prioritize
        hints: Dict[str, Any] = {}
        top_severity = None
        for sev in severity_order:
            if severity_counts.get(sev, 0) > 0:
                top_severity = sev
                break
        if top_severity:
            hints["advisor_top_severity"] = top_severity
        hints["advisor_has_critical"] = severity_counts.get("critical", 0) > 0
        hints["advisor_has_high"] = severity_counts.get("high", 0) > 0
        if hints:
            context.setdefault("dbone_hints", {}).update(hints)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Failed to build advisor context for PostgreSQL AI: {exc}", exc_info=True)
        context["advisor_error"] = str(exc)

    return context


def _attach_summary_context(context: Dict[str, Any]) -> None:
    """
    Build high-level summaries per domain so the model has a curated starting point.

    Populates context['summary'] with short sentences derived from metrics,
    system_metrics, advisor and dbone_hints.
    """
    metrics: Dict[str, Any] = context.get("metrics") or {}
    system_metrics: Dict[str, Any] = context.get("system_metrics") or {}
    hints: Dict[str, Any] = context.get("dbone_hints") or {}
    advisor: Dict[str, Any] = context.get("advisor") or {}

    summary: Dict[str, str] = {}

    # Connections summary
    connections = metrics.get("connections")
    max_connections = metrics.get("max_connections")
    used_pct = metrics.get("connections_used_pct")
    if connections is not None and max_connections:
        if used_pct is None and max_connections > 0:
            used_pct = (connections / max_connections) * 100.0
        if used_pct is not None:
            if used_pct >= 80.0:
                level = "high"
            elif used_pct >= 50.0:
                level = "moderate"
            else:
                level = "low"
            summary["connections"] = (
                f"Connections load is {used_pct:.1f}% of max_connections "
                f"({level} pressure; current={int(connections)}, max={int(max_connections)})."
            )
        else:
            summary["connections"] = (
                f"Current connections are {int(connections)}, max_connections is {int(max_connections)}."
            )
    elif hints.get("connections_pressure_note"):
        summary["connections"] = hints["connections_pressure_note"]

    # Cache / memory summary
    cache_hit = metrics.get("cache_hit_ratio")
    shared_buffers_bytes = metrics.get("shared_buffers_bytes")
    if cache_hit is not None:
        if cache_hit >= 99.0:
            text = (
                f"Cache hit ratio is very high at {cache_hit:.1f}%, "
                "so shared_buffers is likely sufficient for current workload."
            )
        elif cache_hit < 90.0:
            text = (
                f"Cache hit ratio is relatively low at {cache_hit:.1f}%, "
                "which may indicate pressure on shared_buffers or suboptimal access patterns."
            )
        else:
            text = f"Cache hit ratio is around {cache_hit:.1f}%, which is acceptable but could still be improved."
        if shared_buffers_bytes:
            text += f" shared_buffers is approximately {int(shared_buffers_bytes / (1024**2))} MB."
        summary["cache"] = text

    # Autovacuum / bloat summary
    dead_ratio = metrics.get("dead_tuples_ratio_pct")
    autovacuum_workers = metrics.get("autovacuum_workers")
    if dead_ratio is not None:
        if dead_ratio > 20.0:
            text = (
                f"Approximate dead-tuple ratio is {dead_ratio:.1f}% across user tables, "
                "which suggests non-trivial bloat."
            )
        elif dead_ratio < 5.0:
            text = f"Approximate dead-tuple ratio is low at {dead_ratio:.1f}%, indicating bloat is under control."
        else:
            text = f"Approximate dead-tuple ratio is {dead_ratio:.1f}%, moderate but worth monitoring."
        if autovacuum_workers is not None:
            text += f" Currently {int(autovacuum_workers)} autovacuum workers are running."
        summary["autovacuum"] = text
    elif hints.get("bloat_note"):
        summary["autovacuum"] = hints["bloat_note"]

    # Storage / system summary
    load1 = system_metrics.get("load_average_1m")
    mem_avail = system_metrics.get("memory_available_gb")
    disk_iops = system_metrics.get("disk_total_iops")
    storage_parts = []
    if load1 is not None:
        storage_parts.append(f"1m load average is {load1:.2f}")
    if mem_avail is not None:
        storage_parts.append(f"available memory is about {mem_avail:.1f} GB")
    if disk_iops is not None:
        storage_parts.append(f"total disk IOPS is around {disk_iops:.1f}")
    if storage_parts:
        summary["storage"] = " / ".join(storage_parts) + "."

    # Error summary
    error_pct = metrics.get("rollback_error_pct")
    if error_pct is not None:
        if error_pct > 5.0:
            summary["errors"] = (
                f"Rollback rate is elevated at about {error_pct:.2f}% of transactions, "
                "indicating frequent errors or timeouts that should be investigated."
            )
        elif error_pct < 1.0:
            summary["errors"] = f"Rollback rate is low at {error_pct:.2f}%, indicating few transaction-level errors."
        else:
            summary["errors"] = f"Rollback rate is moderate at {error_pct:.2f}% of transactions."
    elif hints.get("error_rate_note"):
        summary["errors"] = hints["error_rate_note"]

    # Advisor-based overall risk hint
    top_sev = hints.get("advisor_top_severity")
    if top_sev:
        summary["advisor"] = (
            f"dbOne Advisor reports top severity '{top_sev}' for this cluster; "
            "prioritize addressing those high/critical issues first."
        )

    if summary:
        context["summary"] = summary


def generate_postgres_recommendations(
    cluster: Any,
    topic: str,
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate AI recommendations for a PostgreSQL cluster.
    
    Args:
        cluster: SQLAlchemy Cluster model (or any object with at least id, name, engine, version).
        topic: One of 'performance', 'connections', 'backup', 'monitoring' (string, case-insensitive).
        context: Pre-collected metrics/context dict (safe to JSON-serialize).
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    topic = (topic or "").lower()
    if topic not in ("performance", "connections", "backup", "monitoring"):
        return {
            "success": False,
            "error": f"Unsupported topic '{topic}'. Supported topics: performance, connections, backup, monitoring.",
        }

    # Keep original values for API response (returned to frontend)
    cluster_id = getattr(cluster, "id", None)
    cluster_name = getattr(cluster, "name", None) or str(cluster_id)
    engine = getattr(cluster, "engine", "")
    version = getattr(cluster, "version", "")
    
    # IMPORTANT: Sanitize all data before sending to external AI service
    # Do NOT send cluster IDs, IP addresses, or other sensitive information
    from ..services.ai_sanitizer import sanitize_cluster_name, sanitize_dict_for_ai
    
    # Use sanitized values for AI prompt - no real cluster ID or name sent to AI
    safe_cluster_name = sanitize_cluster_name(cluster_name)

    # Sanitize context data - removes IPs, credentials, etc.
    safe_context = sanitize_dict_for_ai(context)
    
    # Extract and organize context data for LLM
    metrics = safe_context.get("metrics", {})
    system_metrics = safe_context.get("system_metrics", {})
    advisor = safe_context.get("advisor", [])
    summary = safe_context.get("summary", {})
    
    # Filter metrics based on topic for efficiency
    if topic == "performance":
        relevant_metrics = {k: v for k, v in metrics.items() if k in [
            "cache_hit_ratio", "shared_buffers_bytes", "autovacuum_workers",
            "dead_tuples_ratio_pct", "rollback_error_pct", "connections", 
            "max_connections", "long_running_queries", "index_usage"
        ]}
    elif topic == "connections":
        relevant_metrics = {k: v for k, v in metrics.items() if k in [
            "connections", "max_connections", "connections_used_pct", 
            "idle_connections", "active_connections", "blocked_queries"
        ]}
    elif topic == "backup":
        relevant_metrics = {k: v for k, v in metrics.items() if k in [
            "database_size_bytes", "wal_size_bytes", "replication_lag_seconds"
        ]}
        # Add backup info
        if "recent_backups" in safe_context:
            relevant_metrics["recent_backups"] = safe_context["recent_backups"][:3]
    else:
        relevant_metrics = metrics
    
    # Format context using the structured formatter
    formatted_context = _format_context_for_llm(
        metrics=relevant_metrics,
        system_metrics=system_metrics,
        advisor=advisor,
        summary=summary
    )
    
    # Truncate if too long
    if len(formatted_context) > 4000:
        formatted_context = formatted_context[:4000] + "\n... (truncated)"

    # Build user prompt with analysis request
    user_prompt = f"""Analyze the following PostgreSQL database metrics and provide recommendations.

Cluster: {safe_cluster_name}
Engine: PostgreSQL {version}
Analysis Focus: {topic.upper()}

{formatted_context}

Provide a comprehensive analysis following the output format specified in your instructions.
Focus on the {topic} aspect and provide actionable recommendations."""

    # Model tuning parameters: keep recommendations stable and conservative
    temperature_env = os.getenv("OPENROUTER_TEMPERATURE", "0.3")
    top_p_env = os.getenv("OPENROUTER_TOP_P", "0.9")
    try:
        temperature = float(temperature_env)
    except ValueError:
        temperature = 0.3
    try:
        top_p = float(top_p_env)
    except ValueError:
        top_p = 0.9

    # Max tokens for comprehensive output format
    # New prompt format requires more tokens for detailed structure
    topic_max_tokens = {
        "performance": 2000,
        "connections": 1500,
        "backup": 1500,
        "monitoring": 2000,
    }
    max_tokens = int(os.getenv("OPENROUTER_MAX_TOKENS", str(topic_max_tokens.get(topic, 2000))))
    
    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": _build_pg_system_prompt()},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")
    headers["X-Title"] = title

    url = _get_openrouter_api_url()

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error calling OpenRouter API for PostgreSQL: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:  # noqa: BLE001
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (PostgreSQL): {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to parse OpenRouter response as JSON (PostgreSQL): {e}")
        return {
            "success": False,
            "error": f"AI service returned invalid JSON: {e}",
        }

    choices = data.get("choices") or []
    if not choices:
        return {
            "success": False,
            "error": "AI service returned no choices.",
        }

    content = choices[0].get("message", {}).get("content")
    if not content:
        content = choices[0].get("text") or str(choices[0])

    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "topic": topic,
        "cluster_id": str(cluster_id) if cluster_id is not None else None,
        "cluster_name": cluster_name,
        "engine": engine,
        "version": version,
        "generated_at": generated_at,
        "recommendations": content,
        "model": data.get("model"),
        "usage": data.get("usage"),
    }


@router.get("/recommendations")
def get_postgres_ai_recommendations(
    cluster_id: str,
    topic: str = Query(
        "performance",
        description="Topic: performance, connections, backup, or monitoring",
    ),
    force_refresh: bool = Query(False, description="Reserved for future caching support; currently always generates fresh recommendations"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get AI-powered recommendations for a PostgreSQL cluster.

    Currently does NOT use Redis/Prometheus cache; each call generates fresh recommendations.
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration is not configured. Set OPENROUTER_API_KEY in control-plane .env to enable AI recommendations.",
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)

    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if engine_lower not in ("postgresql", "postgres", "postgresql-patroni", "patroni"):
        raise HTTPException(
            status_code=400,
            detail="PostgreSQL AI recommendations are only available for PostgreSQL clusters",
        )

    # Build context based on topic
    context: Dict[str, Any] = {"topic": topic.lower()}
    # Always include basic metrics context to allow cross-topic reasoning
    context.update(_build_pg_metrics_context(cluster, db, topic))

    # Attach advisor insights so AI can align with existing recommendations
    context.update(_build_advisor_context(cluster, db))

    if topic.lower() == "backup":
        context.update(_build_backup_context(cluster, db))

    # Build high-level summaries (summary.connections/cache/autovacuum/storage/errors)
    _attach_summary_context(context)

    # Generate new recommendations via AI
    ai_result = generate_postgres_recommendations(cluster=cluster, topic=topic, context=context)
    if not ai_result.get("success"):
        raise HTTPException(status_code=502, detail=ai_result.get("error", "Failed to generate AI recommendations"))

    record_ai_usage(db, org, ai_result)
    ai_result["cached"] = False
    return ai_result






