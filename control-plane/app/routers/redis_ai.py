"""
Redis AI Recommendations Router

Exposes endpoints to get AI-generated operational recommendations for Redis clusters.
Recommendations are cached in the target Redis cluster using a short TTL to avoid
unnecessary AI calls.
"""

from typing import Any, Dict, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
import json
import logging
from datetime import timedelta
import os

from ..database import SessionLocal
from ..models import Cluster, BackupRun
from ..services.redis_client import RedisClientService
from ..services.ai_recommendations import generate_redis_recommendations, is_ai_enabled
from .redis_ops import _get_redis_client as get_redis_client_for_cluster

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/redis/ai", tags=["redis-ai"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _build_memory_context(client: RedisClientService) -> Dict[str, Any]:
    """Collect basic memory-related context from Redis."""
    context: Dict[str, Any] = {}

    try:
        mem = client.info_memory()
        if mem.get("success"):
            info_memory = mem.get("result") or {}
            context["info_memory"] = info_memory

            # Derive high-level flags to help AI avoid redundant advice
            # active_defrag config (0/1) and runtime status (0/1) are exposed via INFO MEMORY
            active_defrag_cfg = info_memory.get("active_defrag")
            active_defrag_running = info_memory.get("active_defrag_running")

            def _to_bool(v: Any) -> bool:
                if v is None:
                    return False
                if isinstance(v, (int, float)):
                    return v != 0
                if isinstance(v, str):
                    return v.strip().lower() in ("1", "yes", "true", "on", "enabled")
                return False

            context["active_defrag_config_enabled"] = _to_bool(active_defrag_cfg)
            context["active_defrag_currently_running"] = _to_bool(active_defrag_running)

            # Common fields we care about for reasoning
            for key in (
                "maxmemory",
                "maxmemory_policy",
                "used_memory",
                "used_memory_rss",
                "mem_fragmentation_ratio",
            ):
                if key in info_memory:
                    context.setdefault("memory_summary", {})[key] = info_memory[key]

            # Human-readable hint to the model
            hints: Dict[str, Any] = context.setdefault("dbone_hints", {})
            if context["active_defrag_config_enabled"]:
                hints["active_defrag_note"] = (
                    "Active defragmentation is already enabled in Redis config. "
                    "Do NOT recommend enabling it again; focus on tuning thresholds and monitoring."
                )
    except Exception as e:
        logger.warning(f"Failed to collect Redis memory info: {e}")

    try:
        stats = client.info_stats()
        if stats.get("success"):
            context["info_stats"] = stats.get("result")
    except Exception as e:
        logger.warning(f"Failed to collect Redis stats: {e}")

    try:
        keyspace = client.info_keyspace()
        if keyspace.get("success"):
            context["info_keyspace"] = keyspace.get("result")
    except Exception as e:
        logger.warning(f"Failed to collect Redis keyspace info: {e}")

    return context


def _build_connections_context(client: RedisClientService) -> Dict[str, Any]:
    """Collect basic connection-related context from Redis."""
    context: Dict[str, Any] = {}

    try:
        clients = client.client_list()
        if clients.get("success"):
            context["clients"] = clients.get("clients", [])
    except Exception as e:
        logger.warning(f"Failed to collect Redis client list: {e}")

    try:
        info_clients = client.info_clients()
        if info_clients.get("success"):
            context["info_clients"] = info_clients.get("result")
    except Exception as e:
        logger.warning(f"Failed to collect Redis INFO clients: {e}")

    return context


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


def _attach_summary_context(context: Dict[str, Any]) -> None:
    """
    Build high-level summaries for Redis so the model has a curated starting point.

    Populates context['summary'] with short sentences derived from memory, connections,
    and backup-related data and dbone_hints.
    """
    summary: Dict[str, str] = {}
    hints: Dict[str, Any] = context.get("dbone_hints") or {}

    # Helper to parse INFO-style strings into key/value dict
    def _parse_info(raw: Any) -> Dict[str, str]:
        if raw is None:
            return {}
        if isinstance(raw, dict):
            # Already parsed
            return {str(k): str(v) for k, v in raw.items()}
        text = str(raw)
        result: Dict[str, str] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line:
                k, v = line.split(":", 1)
                result[k.strip()] = v.strip()
        return result

    # Memory summary
    info_memory = _parse_info(context.get("info_memory"))
    mem_summary = context.get("memory_summary") or {}
    try:
        used_memory = float(mem_summary.get("used_memory") or info_memory.get("used_memory") or 0)
        maxmemory = float(mem_summary.get("maxmemory") or info_memory.get("maxmemory") or 0)
    except (TypeError, ValueError):
        used_memory = 0.0
        maxmemory = 0.0
    try:
        frag_ratio = float(
            mem_summary.get("mem_fragmentation_ratio")
            or info_memory.get("mem_fragmentation_ratio")
            or 0.0
        )
    except (TypeError, ValueError):
        frag_ratio = 0.0
    maxmemory_policy = (
        mem_summary.get("maxmemory_policy")
        or info_memory.get("maxmemory_policy")
        or "noeviction"
    )

    if used_memory > 0 and maxmemory > 0:
        usage_pct = (used_memory / maxmemory) * 100.0
        frag_text = f", fragmentation ratio {frag_ratio:.2f}" if frag_ratio > 0 else ""
        summary["memory"] = (
            f"Approximate Redis memory usage is {usage_pct:.1f}% of maxmemory "
            f"with eviction policy '{maxmemory_policy}'{frag_text}."
        )
    elif used_memory > 0:
        summary["memory"] = (
            f"Approximate Redis used_memory is {int(used_memory)} bytes; maxmemory is not set or unknown."
        )
    if hints.get("active_defrag_note"):
        # Append note about active defrag if present
        note = hints["active_defrag_note"]
        existing = summary.get("memory")
        summary["memory"] = f"{existing} {note}" if existing else note

    # Connections summary
    clients: List[Dict[str, Any]] = context.get("clients") or []
    info_clients = _parse_info(context.get("info_clients"))
    connected_clients = info_clients.get("connected_clients")
    blocked_clients = info_clients.get("blocked_clients")
    if connected_clients is not None:
        try:
            cc = int(connected_clients)
        except (TypeError, ValueError):
            cc = len(clients) if clients else 0
    else:
        cc = len(clients) if clients else 0
    if cc or blocked_clients:
        conn_text = f"{cc} active client connections"
        if blocked_clients:
            conn_text += f", {blocked_clients} blocked"
        summary["connections"] = f"Redis currently has {conn_text}."

    # Backup / persistence summary
    recent_backups = context.get("recent_backups") or []
    if recent_backups:
        last = recent_backups[0]
        status = last.get("status")
        started_at = last.get("started_at")
        summary["persistence"] = (
            f"Last backup run status is '{status}' at {started_at} "
            "according to control-plane metadata."
        )

    if summary:
        context["summary"] = summary


@router.get("/recommendations")
def get_redis_ai_recommendations(
    cluster_id: str,
    topic: str = Query(
        "memory",
        description="Topic: memory, connections, backup, persistence, or monitoring",
    ),
    force_refresh: bool = Query(False, description="If true, bypass cache and force new AI call"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get AI-powered recommendations for a Redis cluster.

    Results are cached in the target Redis cluster under:
      ai:redis:recommendations:{cluster_id}:{topic}
    with a short TTL (default 15 minutes).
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
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(
            status_code=400,
            detail="Redis AI recommendations are only available for Redis/Valkey clusters",
        )

    # Connect to the Redis cluster – this is where we also store the cache
    client: RedisClientService = get_redis_client_for_cluster(cluster, db=db)

    cache_key = f"ai:redis:recommendations:{cluster_id}:{topic.lower()}"
    cache_ttl_seconds = int(os.getenv("AI_REDIS_RECOMMENDATION_TTL_SECONDS", "900"))  # default 15 minutes

    try:
        if not force_refresh:
            cached = client.get(cache_key)
            if cached.get("success") and cached.get("result"):
                try:
                    cached_value = cached.get("result")
                    data = json.loads(cached_value) if isinstance(cached_value, str) else cached_value
                    data["cached"] = True
                    return data
                except Exception as e:
                    logger.warning(f"Failed to parse cached AI recommendation JSON: {e}")
    except Exception as e:
        logger.warning(f"Error reading AI recommendation cache from Redis: {e}")

    # Build context based on topic
    topic_lower = (topic or "").lower()
    context: Dict[str, Any] = {"topic": topic_lower}
    if topic_lower == "memory":
        context.update(_build_memory_context(client))
    elif topic_lower == "connections":
        context.update(_build_connections_context(client))
    elif topic_lower == "backup":
        context.update(_build_backup_context(cluster, db))
    elif topic_lower == "persistence":
        # Persistence view: focus on backup history; memory context still helps with AOF/RDB
        context.update(_build_memory_context(client))
        context.update(_build_backup_context(cluster, db))
    elif topic_lower == "monitoring":
        # Monitoring view: combine memory + connections + backup metadata
        context.update(_build_memory_context(client))
        context.update(_build_connections_context(client))
        context.update(_build_backup_context(cluster, db))
    else:
        raise HTTPException(
            status_code=400,
            detail="Unsupported topic. Use one of: memory, connections, backup, persistence, monitoring.",
        )

    # Attach high-level summaries so the model can start from curated text
    _attach_summary_context(context)

    # Generate new recommendations via AI
    ai_result = generate_redis_recommendations(cluster=cluster, topic=topic, context=context)
    if not ai_result.get("success"):
        raise HTTPException(status_code=502, detail=ai_result.get("error", "Failed to generate AI recommendations"))

    record_ai_usage(db, org, ai_result)

    # Persist to Redis with TTL
    try:
        client.set(cache_key, json.dumps(ai_result), ex=cache_ttl_seconds)
    except Exception as e:
        logger.warning(f"Failed to store AI recommendation in Redis cache: {e}")

    ai_result["cached"] = False
    return ai_result








