"""
MySQL AI Recommendations Router

Exposes endpoints to get AI-generated operational recommendations for MySQL clusters.
Currently focuses on performance / connections / replication / backup using a mix of
query-based metrics and control-plane metadata.
"""

from typing import Any, Dict, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
import logging

from ..database import SessionLocal
from ..models import Cluster, Node, BackupRun
from ..services.ai_recommendations import is_ai_enabled

from ..services.ai_recommendations import (
    _get_openrouter_api_key,
    _get_openrouter_api_url,
    _get_openrouter_model,
)
import json
import os
import requests

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/mysql/ai", tags=["mysql-ai"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _build_mysql_system_prompt() -> str:
    """
    Enhanced MySQL/MariaDB DBA system prompt - optimized for clean, readable output.
    
    Returns:
        str: Complete system prompt for MySQL performance analysis and recommendations.
    """
    return """You are an expert MySQL/MariaDB DBA for managed DBaaS (dbOne).

PRINCIPLES: Actionable, risk-aware, context-driven, efficiency-first.

OUTPUT FORMAT (use this exact markdown structure):

### 📊 Status Overview

| Metric | Value | Status |
|--------|-------|--------|
| Performance | [summary] | 🟢 Good / 🟡 Warning / 🔴 Critical |
| Buffer Pool Hit | X% | 🟢/🟡/🔴 |
| Connections | Y/Z max | 🟢/🟡/🔴 |
| Slow Queries | N | 🟢/🟡/🔴 |
| Replication | Xs lag | 🟢/🟡/🔴 |

---

### 💡 Recommendations

#### 1. [HIGH/MEDIUM/LOW] Issue Title
> **Root Cause:** Brief explanation
> 
> **Impact:** Performance/stability effect
> 
> **Solution:** `parameter`: `old` → `new`

(Max 5 recommendations, skip if metrics are healthy)

---

### ✅ Action Items

**Immediate (< 5 min):**
- [ ] Specific action with values

**Short-term (1-3 days):**
- [ ] Action description

**Long-term (> 1 week):**
- [ ] Action description

---

### 🖥️ How to Apply in dbOne

1. **Navigate:** Clusters → Select cluster
2. **Configure:** Configuration → MySQL Settings
3. **Modify:** `parameter` from `old` to `new`
4. **Apply:** Click "Apply Changes"
5. **Verify:** Check Metrics dashboard

RULES:
- Use tables for status, blockquotes for recommendations
- Always cite actual metric values
- If healthy: "🟢 All systems operating normally. No actions required."
- Max 5 recommendations
"""


def _format_mysql_context_for_llm(
    metrics: Dict[str, Any],
    system_metrics: Dict[str, Any],
    replication: Dict[str, Any],
    summary: Dict[str, Any]
) -> str:
    """
    Format MySQL context data into structured prompt for LLM analysis.
    
    Args:
        metrics: Database performance metrics (buffer pool, connections, etc.)
        system_metrics: System-level metrics (CPU, memory, disk I/O)
        replication: Replication status information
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
    
    # Replication Section
    if replication:
        context_parts.append("\n=== REPLICATION STATUS ===")
        context_parts.append(json.dumps(replication, indent=2, default=str))
    
    # Summary Section
    if summary:
        context_parts.append("\n=== SUMMARY INSIGHTS ===")
        context_parts.append(json.dumps(summary, indent=2, default=str))
    
    return "\n".join(context_parts)


def _compact_mysql_context(context: Dict[str, Any], topic: str) -> Dict[str, Any]:
    """
    Extract only relevant fields from context based on topic to minimize tokens.
    
    Args:
        context: Full context dictionary
        topic: Analysis topic (performance, connections, replication, backup, monitoring)
    
    Returns:
        Dict with only topic-relevant metrics
    """
    compact = {}
    
    # Always include summary if available
    if "summary" in context:
        compact["summary"] = context["summary"]
    
    metrics = context.get("metrics", {})
    
    if topic == "performance":
        compact["metrics"] = {k: v for k, v in metrics.items() if k in [
            "innodb_buffer_pool_size", "innodb_buffer_pool_size_mb", "innodb_buffer_pool_hit_ratio",
            "slow_queries_count", "queries_per_second", "threads_running",
            "innodb_log_file_size", "innodb_flush_log_at_trx_commit",
            "table_locks_waited", "innodb_row_lock_waits"
        ]}
    elif topic == "connections":
        compact["metrics"] = {k: v for k, v in metrics.items() if k in [
            "threads_connected", "max_connections", "connections_used_pct",
            "threads_running", "connections"
        ]}
    elif topic == "replication":
        compact["metrics"] = {k: v for k, v in metrics.items() if k in [
            "replication_lag_seconds"
        ]}
        # Always include replication details for replication topic
        if "replication" in context:
            compact["replication"] = context["replication"]
    elif topic == "backup":
        compact["metrics"] = {k: v for k, v in metrics.items() if k in [
            "innodb_buffer_pool_size_mb"
        ]}
        if "recent_backups" in context:
            compact["recent_backups"] = context["recent_backups"][:3]
    else:
        # monitoring - include key metrics only
        compact["metrics"] = {k: v for k, v in metrics.items() if k in [
            "threads_connected", "max_connections", "innodb_buffer_pool_hit_ratio",
            "slow_queries_count", "threads_running", "replication_lag_seconds"
        ]}
    
    # Include system metrics for performance and monitoring
    if topic in ("performance", "monitoring") and "system_metrics" in context:
        compact["system_metrics"] = context["system_metrics"]
    
    return compact


def _get_mysql_connection(cluster: Cluster, node: Node, db: Session) -> Optional[Any]:
    """
    Get MySQL connection for a cluster node.
    Returns a pymysql connection or None if connection fails.
    """
    try:
        import pymysql
        
        # Get credentials from cluster labels or vault
        labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        node_labels = node.labels if isinstance(node.labels, dict) else {}
        
        host = node.ip
        port = int(node_labels.get('port', 3306))
        
        # Try to get password from various sources
        password = None
        
        # 1. Try cluster labels
        if labels.get('mysql_password'):
            password = labels.get('mysql_password')
        elif labels.get('root_password'):
            password = labels.get('root_password')
        
        # 2. Try to get from provision job payload
        if not password:
            from ..models import Job
            job = (
                db.query(Job)
                .filter(Job.cluster_id == cluster.id)
                .filter(Job.job_type.in_(['provision_cluster', 'provision_mysql_cluster']))
                .filter(Job.status == 'completed')
                .order_by(Job.created_at.desc())
                .first()
            )
            if job and job.payload:
                payload = job.payload if isinstance(job.payload, dict) else {}
                password = payload.get('mysql_password') or payload.get('root_password')
        
        if not password:
            logger.warning(f"No MySQL password found for cluster {cluster.id}")
            return None
        
        # Use monitoring user if available, otherwise root
        user = labels.get('mysql_user', 'root')
        
        conn = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database='mysql',
            connect_timeout=10,
            read_timeout=30,
            cursorclass=pymysql.cursors.DictCursor
        )
        return conn
    except Exception as e:
        logger.warning(f"Failed to connect to MySQL cluster {cluster.id}: {e}")
        return None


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
                    "started_at": b.started_at.isoformat() if b.started_at else None,
                    "completed_at": b.completed_at.isoformat() if b.completed_at else None,
                    "size_bytes": b.size_bytes,
                    "artifact_uri": b.artifact_uri,
                    "meta": b.meta_data or {},
                }
            )
        context["recent_backups"] = backups
    except Exception as e:
        logger.warning(f"Failed to collect backup context for cluster {cluster.id}: {e}")

    return context


def _build_mysql_metrics_context(cluster: Cluster, db: Session, topic: str) -> Dict[str, Any]:
    """
    Collect MySQL metrics via direct connection to the cluster.
    """
    context: Dict[str, Any] = {}

    # Find a primary/master node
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
        context["connection_error"] = "No nodes found for cluster; cannot connect to MySQL."
        return context

    conn = _get_mysql_connection(cluster, primary_node, db)
    if not conn:
        context["connection_error"] = "Cannot establish MySQL connection. Check credentials."
        return context

    metrics: Dict[str, Any] = {}
    hints: Dict[str, Any] = {}

    try:
        with conn.cursor() as cursor:
            # Get global status
            cursor.execute("SHOW GLOBAL STATUS")
            status = {row['Variable_name']: row['Value'] for row in cursor.fetchall()}
            
            # Get global variables
            cursor.execute("SHOW GLOBAL VARIABLES")
            variables = {row['Variable_name']: row['Value'] for row in cursor.fetchall()}
            
            # Connection metrics
            try:
                metrics["max_connections"] = int(variables.get('max_connections', 0))
                metrics["threads_connected"] = int(status.get('Threads_connected', 0))
                metrics["threads_running"] = int(status.get('Threads_running', 0))
                metrics["connections"] = metrics["threads_connected"]
                
                if metrics["max_connections"] > 0:
                    metrics["connections_used_pct"] = (metrics["threads_connected"] / metrics["max_connections"]) * 100
                    if metrics["connections_used_pct"] > 80:
                        hints["connections_pressure_note"] = (
                            f"Connections at {metrics['connections_used_pct']:.1f}% of max_connections. "
                            "Consider increasing max_connections or using connection pooling."
                        )
            except (ValueError, TypeError):
                pass
            
            # InnoDB Buffer Pool metrics
            try:
                metrics["innodb_buffer_pool_size"] = int(variables.get('innodb_buffer_pool_size', 0))
                metrics["innodb_buffer_pool_size_mb"] = metrics["innodb_buffer_pool_size"] / (1024 * 1024)
                
                pool_reads = int(status.get('Innodb_buffer_pool_reads', 0))
                pool_read_requests = int(status.get('Innodb_buffer_pool_read_requests', 1))
                
                if pool_read_requests > 0:
                    metrics["innodb_buffer_pool_hit_ratio"] = ((pool_read_requests - pool_reads) / pool_read_requests) * 100
                    if metrics["innodb_buffer_pool_hit_ratio"] < 95:
                        hints["buffer_pool_note"] = (
                            f"Buffer pool hit ratio is {metrics['innodb_buffer_pool_hit_ratio']:.1f}%. "
                            "Consider increasing innodb_buffer_pool_size if memory allows."
                        )
                    elif metrics["innodb_buffer_pool_hit_ratio"] >= 99:
                        hints["buffer_pool_note"] = (
                            f"Buffer pool hit ratio is excellent at {metrics['innodb_buffer_pool_hit_ratio']:.1f}%. "
                            "Current buffer pool size is well-tuned for the workload."
                        )
            except (ValueError, TypeError):
                pass
            
            # Query metrics
            try:
                metrics["slow_queries_count"] = int(status.get('Slow_queries', 0))
                metrics["questions"] = int(status.get('Questions', 0))
                uptime = int(status.get('Uptime', 1))
                metrics["queries_per_second"] = metrics["questions"] / uptime if uptime > 0 else 0
                
                if metrics["slow_queries_count"] > 1000:
                    hints["slow_query_note"] = (
                        f"High number of slow queries ({metrics['slow_queries_count']}). "
                        "Review slow query log and optimize problematic queries."
                    )
            except (ValueError, TypeError):
                pass
            
            # Lock metrics
            try:
                metrics["table_locks_waited"] = int(status.get('Table_locks_waited', 0))
                metrics["innodb_row_lock_waits"] = int(status.get('Innodb_row_lock_waits', 0))
                metrics["innodb_row_lock_time_avg"] = float(status.get('Innodb_row_lock_time_avg', 0))
            except (ValueError, TypeError):
                pass
            
            # Replication status (if replica)
            try:
                cursor.execute("SHOW SLAVE STATUS")
                slave_status = cursor.fetchone()
                if slave_status:
                    replication = {
                        "is_replica": True,
                        "master_host": slave_status.get('Master_Host'),
                        "seconds_behind_master": slave_status.get('Seconds_Behind_Master'),
                        "slave_io_running": slave_status.get('Slave_IO_Running'),
                        "slave_sql_running": slave_status.get('Slave_SQL_Running'),
                        "last_error": slave_status.get('Last_Error'),
                    }
                    context["replication"] = replication
                    
                    if slave_status.get('Seconds_Behind_Master') is not None:
                        lag = int(slave_status.get('Seconds_Behind_Master', 0))
                        metrics["replication_lag_seconds"] = lag
                        if lag > 60:
                            hints["replication_lag_note"] = (
                                f"Replication lag is {lag} seconds. "
                                "Check for long-running queries or I/O bottlenecks on replica."
                            )
                else:
                    context["replication"] = {"is_replica": False}
            except Exception:
                context["replication"] = {"is_replica": False}
            
            # Additional InnoDB metrics
            try:
                metrics["innodb_log_file_size"] = int(variables.get('innodb_log_file_size', 0))
                metrics["innodb_flush_log_at_trx_commit"] = variables.get('innodb_flush_log_at_trx_commit')
                metrics["innodb_flush_method"] = variables.get('innodb_flush_method')
                metrics["slow_query_log"] = variables.get('slow_query_log')
                metrics["long_query_time"] = float(variables.get('long_query_time', 10))
            except (ValueError, TypeError):
                pass

    except Exception as e:
        logger.warning(f"Failed to collect MySQL metrics for cluster {cluster.id}: {e}")
        context["metrics_error"] = str(e)
    finally:
        try:
            conn.close()
        except:
            pass

    # Attach metrics and hints
    metrics_compact = {k: v for k, v in metrics.items() if v is not None}
    context["metrics"] = metrics_compact
    if hints:
        context.setdefault("dbone_hints", {}).update(hints)

    # Cluster metadata
    context["cluster_meta"] = {
        "id": str(cluster.id),
        "name": cluster.name,
        "engine": cluster.engine,
        "version": cluster.version,
        "topology": cluster.topology,
        "environment": cluster.environment,
        "labels": cluster.labels if isinstance(cluster.labels, dict) else {},
    }

    # Try to get system metrics from Prometheus
    try:
        from .clusters import build_prometheus_client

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
            "Failed to collect system metrics for MySQL AI context on cluster %s: %s",
            cluster.id,
            exc,
        )

    return context


def _attach_summary_context(context: Dict[str, Any]) -> None:
    """
    Build high-level summaries per domain so the model has a curated starting point.
    """
    metrics: Dict[str, Any] = context.get("metrics") or {}
    system_metrics: Dict[str, Any] = context.get("system_metrics") or {}
    hints: Dict[str, Any] = context.get("dbone_hints") or {}
    replication: Dict[str, Any] = context.get("replication") or {}

    summary: Dict[str, str] = {}

    # Connections summary
    connections = metrics.get("threads_connected")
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

    # Buffer pool summary
    buffer_pool_hit = metrics.get("innodb_buffer_pool_hit_ratio")
    buffer_pool_size_mb = metrics.get("innodb_buffer_pool_size_mb")
    if buffer_pool_hit is not None:
        if buffer_pool_hit >= 99.0:
            text = f"InnoDB buffer pool hit ratio is excellent at {buffer_pool_hit:.1f}%."
        elif buffer_pool_hit < 95.0:
            text = f"InnoDB buffer pool hit ratio is {buffer_pool_hit:.1f}%, which may indicate need for larger buffer pool."
        else:
            text = f"InnoDB buffer pool hit ratio is {buffer_pool_hit:.1f}%, which is acceptable."
        if buffer_pool_size_mb:
            if buffer_pool_size_mb >= 1024:
                text += f" Buffer pool size is {buffer_pool_size_mb/1024:.1f} GB."
            else:
                text += f" Buffer pool size is {buffer_pool_size_mb:.0f} MB."
        summary["buffer_pool"] = text

    # Replication summary
    if replication.get("is_replica"):
        lag = metrics.get("replication_lag_seconds")
        io_running = replication.get("slave_io_running")
        sql_running = replication.get("slave_sql_running")
        
        if lag is not None:
            if lag > 60:
                summary["replication"] = f"Replication lag is elevated at {lag} seconds. IO: {io_running}, SQL: {sql_running}."
            elif lag > 0:
                summary["replication"] = f"Replication lag is {lag} seconds. IO: {io_running}, SQL: {sql_running}."
            else:
                summary["replication"] = f"Replication is healthy with no lag. IO: {io_running}, SQL: {sql_running}."
    else:
        summary["replication"] = "This node is a primary/master (not a replica)."

    # Slow queries summary
    slow_queries = metrics.get("slow_queries_count")
    qps = metrics.get("queries_per_second")
    if slow_queries is not None:
        if slow_queries > 1000:
            summary["slow_queries"] = f"High slow query count: {slow_queries}. QPS: {qps:.1f}."
        elif slow_queries > 100:
            summary["slow_queries"] = f"Moderate slow query count: {slow_queries}. QPS: {qps:.1f}."
        else:
            summary["slow_queries"] = f"Low slow query count: {slow_queries}. QPS: {qps:.1f}."

    # System summary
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
        summary["system"] = " / ".join(storage_parts) + "."

    if summary:
        context["summary"] = summary


def generate_mysql_recommendations(
    cluster: Any,
    topic: str,
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate AI recommendations for a MySQL cluster.
    
    Args:
        cluster: SQLAlchemy Cluster model (or any object with at least id, name, engine, version).
        topic: One of 'performance', 'connections', 'replication', 'backup', 'monitoring' (string, case-insensitive).
        context: Pre-collected metrics/context dict (safe to JSON-serialize).
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    topic = (topic or "").lower()
    if topic not in ("performance", "connections", "replication", "backup", "monitoring"):
        return {
            "success": False,
            "error": f"Unsupported topic '{topic}'. Supported topics: performance, connections, replication, backup, monitoring.",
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
    
    # Compact context based on topic to minimize token usage
    compact_ctx = _compact_mysql_context(safe_context, topic)
    
    # Extract and organize context data for LLM
    metrics = compact_ctx.get("metrics", {})
    system_metrics = compact_ctx.get("system_metrics", {})
    replication = compact_ctx.get("replication", {})
    summary = compact_ctx.get("summary", {})
    
    # Format context using the structured formatter
    formatted_context = _format_mysql_context_for_llm(
        metrics=metrics,
        system_metrics=system_metrics,
        replication=replication,
        summary=summary
    )
    
    # Truncate if too long
    if len(formatted_context) > 3000:
        formatted_context = formatted_context[:3000] + "\n... (truncated)"

    # Build user prompt with analysis request
    user_prompt = f"""Analyze the following MySQL/MariaDB database metrics and provide recommendations.

Cluster: {safe_cluster_name}
Engine: {engine} {version}
Analysis Focus: {topic.upper()}

{formatted_context}

Provide a comprehensive analysis following the output format specified in your instructions.
Focus on the {topic} aspect and provide actionable recommendations."""

    # Model tuning parameters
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

    # Topic-specific max_tokens for optimal token usage
    topic_max_tokens = {
        "performance": 1800,
        "connections": 1500,
        "replication": 1500,
        "backup": 1200,
        "monitoring": 1800,
    }
    max_tokens = int(os.getenv("OPENROUTER_MAX_TOKENS_OVERRIDE", str(topic_max_tokens.get(topic, 1500))))

    payload = {
        "model": _get_openrouter_model(),
        "messages": [
            {"role": "system", "content": _build_mysql_system_prompt()},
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
    except Exception as e:
        logger.error(f"Error calling OpenRouter API for MySQL: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (MySQL): {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:
        logger.error(f"Failed to parse OpenRouter response as JSON (MySQL): {e}")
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
def get_mysql_ai_recommendations(
    cluster_id: str,
    topic: str = Query(
        "performance",
        description="Topic: performance, connections, replication, backup, or monitoring",
    ),
    force_refresh: bool = Query(False, description="Reserved for future caching support"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get AI-powered recommendations for a MySQL cluster.

    Currently does NOT use cache; each call generates fresh recommendations.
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
    if "mysql" not in engine_lower and "mariadb" not in engine_lower and "percona" not in engine_lower:
        raise HTTPException(
            status_code=400,
            detail="MySQL AI recommendations are only available for MySQL/MariaDB/Percona clusters",
        )

    # Build context based on topic
    context: Dict[str, Any] = {"topic": topic.lower()}
    context.update(_build_mysql_metrics_context(cluster, db, topic))

    if topic.lower() == "backup":
        context.update(_build_backup_context(cluster, db))

    # Build high-level summaries
    _attach_summary_context(context)

    # Generate new recommendations via AI
    ai_result = generate_mysql_recommendations(cluster=cluster, topic=topic, context=context)
    if not ai_result.get("success"):
        raise HTTPException(status_code=502, detail=ai_result.get("error", "Failed to generate AI recommendations"))

    record_ai_usage(db, org, ai_result)
    ai_result["cached"] = False
    return ai_result
