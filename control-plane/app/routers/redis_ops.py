"""
Redis Operations Router
Provides key management and command execution for Redis clusters
"""
from fastapi import APIRouter, Depends, HTTPException, Body, Query
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session
import logging
import math

from ..database import SessionLocal


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


from ..models import Cluster, Node
from ..services.redis_client import RedisClientService
from .clusters import _get_redis_password

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/redis", tags=["redis"])


# Request/Response Models
class KeyOperationRequest(BaseModel):
    # Note: key is in URL path, not in body
    value: Any = Field(..., description="Value to set (for SET operation)")
    ex: Optional[int] = Field(None, description="Expiration time in seconds")
    px: Optional[int] = Field(None, description="Expiration time in milliseconds")


class BatchDeleteRequest(BaseModel):
    keys: List[str] = Field(..., description="List of keys to delete")


class BatchSetRequest(BaseModel):
    mapping: Dict[str, Any] = Field(..., description="Dictionary of key-value pairs to set")


class CommandExecuteRequest(BaseModel):
    command: str = Field(..., description="Redis command name (e.g., 'GET', 'SET', 'DEL')")
    args: List[Any] = Field(default_factory=list, description="Command arguments")


class KeySearchRequest(BaseModel):
    pattern: str = Field(default="*", description="Pattern to match (e.g., 'user:*')")
    cursor: int = Field(default=0, description="Cursor for pagination")
    count: Optional[int] = Field(None, description="Approximate number of keys per iteration")
    limit: Optional[int] = Field(None, description="Maximum total keys to return")


class ImportKeysRequest(BaseModel):
    data: str = Field(..., description="Key-value data in JSON, CSV, or plain text format")
    format: str = Field(default="auto", description="Format: 'json', 'csv', 'text', or 'auto' (auto-detect)")
    overwrite: bool = Field(default=False, description="Whether to overwrite existing keys")


class ConfigUpdateRequest(BaseModel):
    parameters: Dict[str, Any] = Field(..., description="Dictionary of parameter:value pairs to update")
    rewrite: bool = Field(default=False, description="Whether to rewrite config file after update")


class ConfigTemplateRequest(BaseModel):
    template: str = Field(..., description="Template name: 'production', 'development', or 'cache'")
    apply: bool = Field(default=False, description="Whether to apply template immediately")


class MemoryByPatternRequest(BaseModel):
    pattern: str = Field("*", description="Key pattern, e.g. 'user:*'")
    limit: int = Field(100, description="Maximum keys to analyze")
    samples: int = Field(5, description="Samples for nested structures")


class MemoryPolicyRequest(BaseModel):
    policy: str = Field(..., description="Redis maxmemory-policy")
    rewrite: bool = Field(False, description="Rewrite config file after update")


def _parse_info_output(info_str: str) -> Dict[str, Any]:
    """
    Parse Redis INFO section output (key:value per line) into a dict.
    Lines starting with '#' are comments and ignored.
    """
    result: Dict[str, Any] = {}
    if not info_str:
        return result

    for line in str(info_str).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        # Try to cast to int/float when appropriate
        if value.isdigit():
            result[key] = int(value)
        else:
            try:
                # Float casting (for ratios, percentages, etc.)
                result[key] = float(value)
            except ValueError:
                result[key] = value
    return result


def _parse_keyspace_info(info_str: str) -> Dict[str, Any]:
    """
    Parse INFO keyspace output into structured per-database stats.

    Example line:
      db0:keys=1,expires=0,avg_ttl=0
    """
    databases: Dict[str, Any] = {}
    if not info_str:
        return databases

    for line in str(info_str).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or not line.startswith("db"):
            continue
        if ":" not in line:
            continue
        db_name, rest = line.split(":", 1)
        stats: Dict[str, Any] = {}
        for part in rest.split(","):
            if "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if v.isdigit():
                stats[k] = int(v)
            else:
                try:
                    stats[k] = float(v)
                except ValueError:
                    stats[k] = v
        databases[db_name] = stats
    return databases


def _format_bytes(num: Optional[float]) -> str:
    """Format bytes into human-readable string."""
    if num is None:
        return "0 B"
    try:
        num = float(num)
    except (TypeError, ValueError):
        return str(num)
    if num == 0:
        return "0 B"
    k = 1024.0
    sizes = ["B", "KB", "MB", "GB", "TB", "PB"]
    i = int(math.floor(math.log(num, k)))
    i = max(0, min(i, len(sizes) - 1))
    value = num / math.pow(k, i)
    return f"{value:.2f} {sizes[i]}"


def _get_redis_client(cluster: Cluster, node: Optional[Node] = None, db: Session = None) -> RedisClientService:
    """
    Get Redis client for a cluster.
    
    Args:
        cluster: Cluster object
        node: Specific node to connect to (if None, uses primary/master)
        db: Database session
    
    Returns:
        RedisClientService instance
    """
    # Get primary/master node if not specified
    if not node:
        nodes = cluster.nodes or []
        node = next(
            (n for n in nodes if n.role in ("primary", "master", "leader")),
            nodes[0] if nodes else None
        )
    
    if not node or not node.ip:
        raise HTTPException(status_code=404, detail="No Redis node found for cluster")
    
    # Get Redis port from node labels or default
    redis_port = 6379
    if isinstance(node.labels, dict):
        redis_port = node.labels.get("redis_port", 6379)
    
    # Resolve Redis password (Vault first, then legacy fallbacks)
    redis_password = _get_redis_password(cluster, db) if db is not None else None
    
    return RedisClientService(
        host=node.ip,
        port=redis_port,
        password=redis_password
    )


@router.get("/memory/stats")
def get_memory_stats(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get comprehensive Redis memory statistics.

    Combines INFO memory, INFO stats, and INFO keyspace into a single payload
    used by the Memory Management UI.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")

    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")

        info_memory_res = client.info_memory()
        info_stats_res = client.info_stats()
        info_keyspace_res = client.info_keyspace()

        client.disconnect()

        if not info_memory_res.get("success"):
            raise HTTPException(status_code=500, detail=info_memory_res.get("error", "Failed to get INFO memory"))
        if not info_stats_res.get("success"):
            raise HTTPException(status_code=500, detail=info_stats_res.get("error", "Failed to get INFO stats"))
        if not info_keyspace_res.get("success"):
            raise HTTPException(status_code=500, detail=info_keyspace_res.get("error", "Failed to get INFO keyspace"))

        mem_info = _parse_info_output(info_memory_res.get("result", ""))
        stats_info = _parse_info_output(info_stats_res.get("result", ""))
        db_stats = _parse_keyspace_info(info_keyspace_res.get("result", ""))

        used_memory = float(mem_info.get("used_memory", 0))
        maxmemory = float(mem_info.get("maxmemory", 0))
        usage_percent = 0.0
        if maxmemory > 0:
            usage_percent = (used_memory / maxmemory) * 100.0

        memory_payload = {
            "used_memory": int(used_memory),
            "used_memory_human": mem_info.get("used_memory_human", _format_bytes(used_memory)),
            "maxmemory": int(maxmemory),
            "maxmemory_human": mem_info.get("maxmemory_human", _format_bytes(maxmemory)),
            "usage_percent": usage_percent,
            "maxmemory_policy": mem_info.get("maxmemory_policy", "unknown"),
        }

        fragmentation_ratio = float(mem_info.get("mem_fragmentation_ratio", 0.0))
        fragmentation_bytes = int(mem_info.get("mem_fragmentation_bytes", 0))
        fragmentation_payload = {
            "mem_fragmentation_ratio": fragmentation_ratio,
            "mem_fragmentation_bytes": fragmentation_bytes,
            "mem_fragmentation_bytes_human": mem_info.get(
                "mem_fragmentation_bytes_human", _format_bytes(fragmentation_bytes)
            ),
        }

        evicted_keys = int(stats_info.get("evicted_keys", 0))
        evictions_payload = {
            "evicted_keys": evicted_keys,
        }

        return {
            "cluster_id": cluster_id,
            "memory": memory_payload,
            "fragmentation": fragmentation_payload,
            "evictions": evictions_payload,
            "databases": db_stats,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting Redis memory stats: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting memory stats: {str(e)}")


@router.get("/memory/usage")
def get_memory_usage(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get simplified memory usage statistics.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")

    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")

        info_memory_res = client.info_memory()
        client.disconnect()

        if not info_memory_res.get("success"):
            raise HTTPException(status_code=500, detail=info_memory_res.get("error", "Failed to get INFO memory"))

        mem_info = _parse_info_output(info_memory_res.get("result", ""))

        used_memory = float(mem_info.get("used_memory", 0))
        maxmemory = float(mem_info.get("maxmemory", 0))
        usage_percent = 0.0
        if maxmemory > 0:
            usage_percent = (used_memory / maxmemory) * 100.0

        return {
            "cluster_id": cluster_id,
            "used_memory": int(used_memory),
            "used_memory_human": mem_info.get("used_memory_human", _format_bytes(used_memory)),
            "maxmemory": int(maxmemory),
            "maxmemory_human": mem_info.get("maxmemory_human", _format_bytes(maxmemory)),
            "usage_percent": usage_percent,
            "maxmemory_policy": mem_info.get("maxmemory_policy", "unknown"),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting Redis memory usage: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting memory usage: {str(e)}")


@router.post("/memory/by-pattern")
def analyze_memory_by_pattern(
    cluster_id: str,
    request: MemoryByPatternRequest = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Analyze memory usage for keys matching a pattern using SCAN + MEMORY USAGE.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")

    pattern = request.pattern or "*"
    limit = max(1, min(request.limit, 1000))
    samples = max(1, request.samples)

    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")

        # Use SCAN to get keys matching the pattern
        matched_keys: List[str] = []
        cursor = 0
        max_iterations = 1000
        iterations = 0

        while True:
            scan_result = client.scan(cursor=cursor, match=pattern, count=100)
            if not scan_result.get("success"):
                client.disconnect()
                raise HTTPException(status_code=500, detail=scan_result.get("error", "Failed to scan keys"))

            cursor = scan_result.get("cursor", 0)
            keys = scan_result.get("keys", [])
            if keys:
                matched_keys.extend(keys)

            iterations += 1
            if cursor == 0 or len(matched_keys) >= limit or iterations >= max_iterations:
                break

        matched_keys = matched_keys[:limit]

        total_memory_bytes = 0
        key_details = []

        for key in matched_keys:
            mem_result = client.memory_usage(key, samples=samples)
            if not mem_result.get("success"):
                continue
            size_bytes = int(mem_result.get("result", 0) or 0)
            total_memory_bytes += size_bytes
            key_details.append(
                {
                    "key": key,
                    "memory_bytes": size_bytes,
                    "memory_human": _format_bytes(size_bytes),
                }
            )

        client.disconnect()

        total_keys = len(matched_keys)
        avg_per_key = (total_memory_bytes / total_keys) if total_keys > 0 else 0

        return {
            "cluster_id": cluster_id,
            "pattern": pattern,
            "total_keys": total_keys,
            "total_memory_bytes": total_memory_bytes,
            "total_memory_human": _format_bytes(total_memory_bytes),
            "average_memory_per_key": _format_bytes(avg_per_key),
            "keys": key_details,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error analyzing memory by pattern: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error analyzing memory by pattern: {str(e)}")


@router.put("/memory/policy")
def update_memory_policy(
    cluster_id: str,
    request: MemoryPolicyRequest = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Update Redis maxmemory eviction policy.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")

    valid_policies = {
        "noeviction",
        "allkeys-lru",
        "volatile-lru",
        "allkeys-random",
        "volatile-random",
        "volatile-ttl",
        "volatile-lfu",
        "allkeys-lfu",
    }
    policy = request.policy
    if policy not in valid_policies:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid policy '{policy}'. Valid policies: {', '.join(sorted(valid_policies))}",
        )

    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")

        result = client.config_set("maxmemory-policy", policy)
        if not result.get("success"):
            client.disconnect()
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to set maxmemory-policy"))

        rewrite_success = None
        if request.rewrite:
            rewrite_result = client.config_rewrite()
            rewrite_success = rewrite_result.get("success", False)

        client.disconnect()

        return {
            "success": True,
            "policy": policy,
            "rewrite_success": rewrite_success,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating memory policy: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error updating memory policy: {str(e)}")


@router.get("/memory/fragmentation")
def get_memory_fragmentation(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Analyze Redis memory fragmentation.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")

    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")

        info_memory_res = client.info_memory()
        client.disconnect()

        if not info_memory_res.get("success"):
            raise HTTPException(status_code=500, detail=info_memory_res.get("error", "Failed to get INFO memory"))

        mem_info = _parse_info_output(info_memory_res.get("result", ""))

        used_memory = float(mem_info.get("used_memory", 0))
        used_memory_rss = float(mem_info.get("used_memory_rss", 0))
        fragmentation_ratio = float(mem_info.get("mem_fragmentation_ratio", 0.0))
        fragmentation_bytes = int(mem_info.get("mem_fragmentation_bytes", 0))

        fragmentation_percent = (fragmentation_bytes / used_memory * 100.0) if used_memory > 0 else 0.0

        # Determine status & severity based on ratio (simplified thresholds)
        if fragmentation_ratio < 1.0:
            status = "swap_detected"
            severity = "critical"
            recommendation = (
                "Fragmentation ratio < 1.0 may indicate swap or cgroup memory pressure. "
                "Investigate OS memory and swap usage."
            )
        elif fragmentation_ratio <= 1.2:
            status = "normal"
            severity = "info"
            recommendation = "Fragmentation is within normal range. No action required."
        elif fragmentation_ratio <= 1.5:
            status = "moderate"
            severity = "warning"
            recommendation = (
                "Moderate fragmentation detected. Consider enabling active defragmentation "
                "and monitoring memory usage over time."
            )
        else:
            status = "high"
            severity = "warning"
            recommendation = (
                "High fragmentation detected. Enable active defragmentation and consider "
                "restarting Redis during a maintenance window if memory pressure is high."
            )

        return {
            "cluster_id": cluster_id,
            "fragmentation_ratio": fragmentation_ratio,
            "fragmentation_bytes": fragmentation_bytes,
            "fragmentation_bytes_human": _format_bytes(fragmentation_bytes),
            "fragmentation_percent": fragmentation_percent,
            "used_memory": int(used_memory),
            "used_memory_human": _format_bytes(used_memory),
            "used_memory_rss": int(used_memory_rss),
            "used_memory_rss_human": _format_bytes(used_memory_rss),
            "status": status,
            "severity": severity,
            "recommendation": recommendation,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting memory fragmentation: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting memory fragmentation: {str(e)}")


@router.get("/memory/evictions")
def get_memory_evictions(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get Redis key eviction statistics and status.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")

    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")

        info_stats_res = client.info_stats()
        info_memory_res = client.info_memory()
        client.disconnect()

        if not info_stats_res.get("success"):
            raise HTTPException(status_code=500, detail=info_stats_res.get("error", "Failed to get INFO stats"))
        if not info_memory_res.get("success"):
            raise HTTPException(status_code=500, detail=info_memory_res.get("error", "Failed to get INFO memory"))

        stats_info = _parse_info_output(info_stats_res.get("result", ""))
        mem_info = _parse_info_output(info_memory_res.get("result", ""))

        evicted_keys = int(stats_info.get("evicted_keys", 0))
        keyspace_hits = int(stats_info.get("keyspace_hits", 0))
        keyspace_misses = int(stats_info.get("keyspace_misses", 0))
        expired_keys = int(stats_info.get("expired_keys", 0))

        if evicted_keys == 0:
            status = "no_evictions"
            severity = "info"
            alert = False
            recommendation = "No key evictions detected. Current maxmemory policy appears sufficient."
        elif evicted_keys < 100:
            status = "moderate_evictions"
            severity = "warning"
            alert = True
            recommendation = (
                "Moderate number of evictions detected. Monitor memory usage and consider "
                "adjusting maxmemory or eviction policy if evictions continue to increase."
            )
        else:
            status = "high_evictions"
            severity = "critical"
            alert = True
            recommendation = (
                "High number of evictions detected. Investigate memory usage, increase maxmemory, "
                "or adjust eviction policy to avoid data loss or performance impact."
            )

        return {
            "cluster_id": cluster_id,
            "evicted_keys": evicted_keys,
            "maxmemory_policy": mem_info.get("maxmemory_policy", "unknown"),
            "status": status,
            "severity": severity,
            "alert": alert,
            "recommendation": recommendation,
            "raw_stats": {
                "keyspace_hits": keyspace_hits,
                "keyspace_misses": keyspace_misses,
                "expired_keys": expired_keys,
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting memory evictions: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting memory evictions: {str(e)}")


@router.get("/keys")
def get_redis_keys(
    cluster_id: str,
    pattern: str = Query("*", description="Pattern to match (e.g., 'user:*')"),
    cursor: int = Query(0, description="Cursor for pagination"),
    count: Optional[int] = Query(None, description="Approximate number of keys per iteration"),
    limit: Optional[int] = Query(100, description="Maximum total keys to return"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get Redis keys matching a pattern using SCAN (production-safe).
    
    Uses SCAN instead of KEYS to avoid blocking Redis.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        all_keys = []
        current_cursor = cursor
        iterations = 0
        max_iterations = 1000  # Safety limit
        
        while True:
            result = client.scan(
                cursor=current_cursor,
                match=pattern,
                count=count
            )
            
            if not result.get("success"):
                client.disconnect()
                raise HTTPException(status_code=500, detail=result.get("error", "Failed to scan keys"))
            
            keys = result.get("keys", [])
            all_keys.extend(keys)
            
            current_cursor = result.get("cursor", 0)
            has_more = result.get("has_more", False)
            iterations += 1
            
            # Stop if no more keys or limit reached
            if not has_more or (limit and len(all_keys) >= limit) or iterations >= max_iterations:
                break
        
        client.disconnect()
        
        return {
            "cluster_id": cluster_id,
            "pattern": pattern,
            "keys": all_keys[:limit] if limit else all_keys,
            "total": len(all_keys),
            "cursor": current_cursor,
            "has_more": has_more and len(all_keys) < (limit or float('inf'))
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting Redis keys: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting keys: {str(e)}")


@router.post("/keys/import")
def import_keys(
    cluster_id: str,
    request: ImportKeysRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Import multiple Redis keys from various formats.
    
    Supported formats:
    - JSON: {"key1": "value1", "key2": "value2"} or [{"key": "key1", "value": "value1", "ttl": 3600}, ...]
    - CSV: key,value,ttl (header optional)
    - Plain text: key=value or key:value (one per line)
    
    Returns:
        Dict with import statistics (successful, failed, skipped)
    """
    import json
    import csv
    from io import StringIO
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    if not request.data or not request.data.strip():
        raise HTTPException(status_code=400, detail="Import data is required")
    
    # Parse data based on format
    keys_to_import = []
    format_detected = request.format.lower() if request.format.lower() != "auto" else None
    
    try:
        data = request.data.strip()
        
        # Auto-detect format if needed
        if not format_detected:
            if data.startswith("{") or data.startswith("["):
                format_detected = "json"
            elif "," in data and "\n" in data:
                format_detected = "csv"
            else:
                format_detected = "text"
        
        # Parse based on format
        if format_detected == "json":
            try:
                parsed = json.loads(data)
                if isinstance(parsed, dict):
                    # Simple key-value pairs: {"key1": "value1", "key2": "value2"}
                    for key, value in parsed.items():
                        keys_to_import.append({
                            "key": str(key),
                            "value": value,
                            "ttl": None
                        })
                elif isinstance(parsed, list):
                    # Array of objects: multiple formats supported
                    for idx, item in enumerate(parsed):
                        if isinstance(item, dict):
                            # Format 1: [{"key": "k1", "value": "v1", "ttl": 3600}, ...]
                            if "key" in item and "value" in item:
                                keys_to_import.append({
                                    "key": str(item.get("key", "")),
                                    "value": item.get("value"),
                                    "ttl": item.get("ttl") or item.get("ex") or None
                                })
                            # Format 2: [{"id": "U001", "nama": "...", ...}, ...] - auto-generate key from "id" or first field
                            else:
                                # Try to find key field (id, key, _id, etc.)
                                key_field = None
                                for possible_key in ["id", "key", "_id", "ID", "Key"]:
                                    if possible_key in item:
                                        key_field = possible_key
                                        break
                                
                                if key_field:
                                    # Use the key field value as Redis key
                                    redis_key = str(item[key_field])
                                    # Store entire object as JSON string value
                                    value_str = json.dumps(item, ensure_ascii=False)
                                    keys_to_import.append({
                                        "key": redis_key,
                                        "value": value_str,
                                        "ttl": item.get("ttl") or item.get("ex") or None
                                    })
                                else:
                                    # No key field found, use index or first field
                                    first_field = list(item.keys())[0] if item else None
                                    if first_field:
                                        redis_key = f"{first_field}:{item[first_field]}"
                                    else:
                                        redis_key = f"item:{idx}"
                                    # Store entire object as JSON string value
                                    value_str = json.dumps(item, ensure_ascii=False)
                                    keys_to_import.append({
                                        "key": redis_key,
                                        "value": value_str,
                                        "ttl": item.get("ttl") or item.get("ex") or None
                                    })
            except json.JSONDecodeError as e:
                raise HTTPException(status_code=400, detail=f"Invalid JSON format: {str(e)}")
        
        elif format_detected == "csv":
            try:
                reader = csv.DictReader(StringIO(data))
                for row in reader:
                    # Support: key,value,ttl or key,value
                    key = row.get("key") or row.get("Key") or list(row.values())[0] if row else None
                    value = row.get("value") or row.get("Value") or list(row.values())[1] if len(row) > 1 else None
                    ttl = row.get("ttl") or row.get("TTL") or row.get("ex") or row.get("EX")
                    
                    if key:
                        keys_to_import.append({
                            "key": str(key),
                            "value": value,
                            "ttl": int(ttl) if ttl and str(ttl).isdigit() else None
                        })
            except Exception as e:
                # Fallback: try simple CSV without header
                try:
                    reader = csv.reader(StringIO(data))
                    for row in reader:
                        if len(row) >= 2:
                            keys_to_import.append({
                                "key": str(row[0]),
                                "value": row[1],
                                "ttl": int(row[2]) if len(row) > 2 and row[2].isdigit() else None
                            })
                except Exception as e2:
                    raise HTTPException(status_code=400, detail=f"Invalid CSV format: {str(e2)}")
        
        elif format_detected == "text":
            # Plain text: key=value or key:value (one per line)
            for line in data.split("\n"):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                
                # Try key=value first
                if "=" in line:
                    parts = line.split("=", 1)
                    if len(parts) == 2:
                        keys_to_import.append({
                            "key": parts[0].strip(),
                            "value": parts[1].strip(),
                            "ttl": None
                        })
                        continue
                
                # Try key:value
                if ":" in line:
                    parts = line.split(":", 1)
                    if len(parts) == 2:
                        keys_to_import.append({
                            "key": parts[0].strip(),
                            "value": parts[1].strip(),
                            "ttl": None
                        })
                        continue
        
        if not keys_to_import:
            raise HTTPException(status_code=400, detail="No valid keys found in import data")
        
        if len(keys_to_import) > 10000:
            raise HTTPException(status_code=400, detail="Maximum 10000 keys can be imported at once")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error parsing import data: {e}", exc_info=True)
        raise HTTPException(status_code=400, detail=f"Error parsing import data: {str(e)}")
    
    # Import keys to Redis
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        successful = 0
        failed = 0
        skipped = 0
        errors = []
        
        # Import keys in batches (100 at a time for MSET, or individually if TTL is needed)
        batch_without_ttl = {}
        keys_with_ttl = []
        
        for item in keys_to_import:
            key = item["key"]
            value = item["value"]
            ttl = item.get("ttl")
            
            if not key:
                failed += 1
                errors.append(f"Empty key name")
                continue
            
            if ttl is not None:
                keys_with_ttl.append(item)
            else:
                batch_without_ttl[key] = value
        
        # Batch set keys without TTL using MSET
        if batch_without_ttl:
            try:
                result = client.mset(batch_without_ttl)
                if result.get("success"):
                    successful += len(batch_without_ttl)
                else:
                    # Fallback to individual sets
                    for k, v in batch_without_ttl.items():
                        try:
                            set_result = client.set(k, v)
                            if set_result.get("success"):
                                successful += 1
                            else:
                                failed += 1
                                errors.append(f"{k}: {set_result.get('error', 'Failed to set')}")
                        except Exception as e:
                            failed += 1
                            errors.append(f"{k}: {str(e)}")
            except Exception as e:
                logger.error(f"Error batch setting keys: {e}")
                # Fallback to individual sets
                for k, v in batch_without_ttl.items():
                    try:
                        set_result = client.set(k, v)
                        if set_result.get("success"):
                            successful += 1
                        else:
                            failed += 1
                            errors.append(f"{k}: {set_result.get('error', 'Failed to set')}")
                    except Exception as e2:
                        failed += 1
                        errors.append(f"{k}: {str(e2)}")
        
        # Set keys with TTL individually
        for item in keys_with_ttl:
            try:
                # Check if key exists and overwrite flag
                if not request.overwrite:
                    exists_result = client.exists(item["key"])
                    if exists_result.get("success") and exists_result.get("result"):
                        skipped += 1
                        continue
                
                set_result = client.set(
                    key=item["key"],
                    value=item["value"],
                    ex=item["ttl"]
                )
                if set_result.get("success"):
                    successful += 1
                else:
                    failed += 1
                    errors.append(f"{item['key']}: {set_result.get('error', 'Failed to set')}")
            except Exception as e:
                failed += 1
                errors.append(f"{item['key']}: {str(e)}")
        
        client.disconnect()
        
        return {
            "success": True,
            "total": len(keys_to_import),
            "successful": successful,
            "failed": failed,
            "skipped": skipped,
            "format_detected": format_detected,
            "errors": errors[:50]  # Limit errors to first 50
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error importing keys: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error importing keys: {str(e)}")


@router.get("/keys/{key}")
def inspect_key(
    cluster_id: str,
    key: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get comprehensive information about a Redis key.
    
    Returns key type, TTL, size, value preview, etc.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.inspect_key(key)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=404, detail=result.get("error", "Key not found"))
        
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error inspecting key {key}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error inspecting key: {str(e)}")


@router.get("/keys/{key}/value")
def get_key_value(
    cluster_id: str,
    key: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get value of a Redis key."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.get(key)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=404, detail=result.get("error", "Key not found or error occurred"))
        
        return {
            "key": key,
            "value": result.get("result"),
            "exists": result.get("result") is not None
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting key value: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting key value: {str(e)}")


@router.post("/keys/{key}")
def set_key_value(
    cluster_id: str,
    key: str,
    request: KeyOperationRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Set value for a Redis key.
    
    Supports expiration (ex for seconds, px for milliseconds).
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    if request.value is None:
        raise HTTPException(status_code=400, detail="Value is required for SET operation")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.set(
            key=key,
            value=request.value,
            ex=request.ex,
            px=request.px
        )
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to set key"))
        
        return {
            "success": True,
            "key": key,
            "message": "Key set successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error setting key: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error setting key: {str(e)}")


@router.delete("/keys/{key}")
def delete_key(
    cluster_id: str,
    key: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Delete a Redis key."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.delete(key)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to delete key"))
        
        deleted_count = result.get("result", 0)
        
        return {
            "success": True,
            "key": key,
            "deleted": deleted_count > 0,
            "message": f"Key deleted successfully" if deleted_count > 0 else "Key not found"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting key: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error deleting key: {str(e)}")


@router.post("/keys/batch-delete")
def batch_delete_keys(
    cluster_id: str,
    request: BatchDeleteRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Delete multiple Redis keys at once.
    
    Uses DEL command which is atomic.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    if not request.keys:
        raise HTTPException(status_code=400, detail="At least one key is required")
    
    if len(request.keys) > 1000:
        raise HTTPException(status_code=400, detail="Maximum 1000 keys can be deleted at once")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.delete(*request.keys)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to delete keys"))
        
        deleted_count = result.get("result", 0)
        
        return {
            "success": True,
            "keys_requested": len(request.keys),
            "keys_deleted": deleted_count,
            "message": f"Deleted {deleted_count} out of {len(request.keys)} keys"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error batch deleting keys: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error batch deleting keys: {str(e)}")


@router.post("/keys/batch-get")
def batch_get_keys(
    cluster_id: str,
    request: Dict[str, Any] = Body(..., description="Request with 'keys' array"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get multiple Redis keys at once using MGET.
    
    Returns values in the same order as requested keys.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    keys = request.get("keys", [])
    if not keys:
        raise HTTPException(status_code=400, detail="At least one key is required")
    
    if len(keys) > 1000:
        raise HTTPException(status_code=400, detail="Maximum 1000 keys can be retrieved at once")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.mget(*keys)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to get keys"))
        
        values = result.get("result", [])
        
        # Map keys to values
        key_values = {}
        for i, key in enumerate(keys):
            key_values[key] = values[i] if i < len(values) else None
        
        return {
            "success": True,
            "keys": key_values,
            "total": len(keys)
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error batch getting keys: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error batch getting keys: {str(e)}")


@router.post("/keys/batch-set")
def batch_set_keys(
    cluster_id: str,
    request: BatchSetRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Set multiple Redis keys at once using MSET.
    
    All keys are set atomically.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    if not request.mapping:
        raise HTTPException(status_code=400, detail="At least one key-value pair is required")
    
    if len(request.mapping) > 1000:
        raise HTTPException(status_code=400, detail="Maximum 1000 key-value pairs can be set at once")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.mset(request.mapping)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to set keys"))
        
        return {
            "success": True,
            "keys_set": len(request.mapping),
            "message": f"Successfully set {len(request.mapping)} keys"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error batch setting keys: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error batch setting keys: {str(e)}")


@router.post("/command")
def execute_command(
    cluster_id: str,
    request: CommandExecuteRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Execute a raw Redis command.
    
    WARNING: Use with caution. Some commands may be dangerous.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    # Block dangerous commands
    dangerous_commands = ["FLUSHALL", "FLUSHDB", "CONFIG", "SHUTDOWN", "DEBUG"]
    command_upper = request.command.upper()
    if command_upper in dangerous_commands:
        raise HTTPException(
            status_code=403,
            detail=f"Command '{request.command}' is not allowed for security reasons"
        )
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.execute_command(request.command, *request.args)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "Command execution failed"))
        
        return {
            "success": True,
            "command": request.command,
            "result": result.get("result")
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error executing command: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error executing command: {str(e)}")


# Configuration Templates
CONFIG_TEMPLATES = {
    "production": {
        "maxmemory": "2gb",
        "maxmemory-policy": "allkeys-lru",
        "save": "900 1 300 10 60 10000",
        "appendonly": "yes",
        "appendfsync": "everysec",
        "timeout": "300",
        "tcp-keepalive": "300",
        "tcp-backlog": "511",
        "databases": "16",
    },
    "development": {
        "maxmemory": "512mb",
        "maxmemory-policy": "noeviction",
        "save": "",
        "appendonly": "no",
        "timeout": "0",
        "tcp-keepalive": "60",
        "databases": "16",
    },
    "cache": {
        "maxmemory": "1gb",
        "maxmemory-policy": "allkeys-lru",
        "save": "",
        "appendonly": "no",
        "timeout": "3600",
        "tcp-keepalive": "300",
        "databases": "1",
    }
}


@router.get("/config")
def get_config(
    cluster_id: str,
    pattern: str = Query("*", description="Pattern to match (e.g., '*maxmemory*')"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get current Redis configuration.
    
    Returns both runtime and persistent configuration.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        # Get runtime configuration
        result = client.config_get(pattern)
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to get configuration"))
        
        # Parse CONFIG GET result (alternating key-value pairs)
        config_dict = {}
        config_list = result.get("result", [])
        if isinstance(config_list, list):
            for i in range(0, len(config_list) - 1, 2):
                if i + 1 < len(config_list):
                    config_dict[config_list[i]] = config_list[i + 1]
        
        return {
            "cluster_id": cluster_id,
            "pattern": pattern,
            "runtime_config": config_dict,
            "total_parameters": len(config_dict)
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting Redis configuration: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting configuration: {str(e)}")


@router.put("/config")
def update_config(
    cluster_id: str,
    request: ConfigUpdateRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Update Redis configuration parameters.
    
    Updates are applied to runtime configuration.
    Optionally rewrites config file if rewrite=True.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    if not request.parameters:
        raise HTTPException(status_code=400, detail="At least one parameter is required")
    
    # Validate parameters
    readonly_params = ["save", "appendonly", "appendfsync"]  # Some params need special handling
    errors = []
    warnings = []
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        updated = {}
        failed = {}
        
        # Update each parameter
        for param, value in request.parameters.items():
            try:
                # Convert value to string (Redis CONFIG SET expects string)
                value_str = str(value)
                
                # Special handling for empty save (disable persistence)
                if param == "save" and value_str.strip() == "":
                    value_str = ""
                
                result = client.config_set(param, value_str)
                if result.get("success"):
                    updated[param] = value_str
                else:
                    failed[param] = result.get("error", "Failed to set parameter")
            except Exception as e:
                failed[param] = str(e)
        
        # Optionally rewrite config file
        rewrite_result = None
        if request.rewrite:
            rewrite_result = client.config_rewrite()
            if not rewrite_result.get("success"):
                warnings.append(f"Config rewrite failed: {rewrite_result.get('error', 'Unknown error')}")
        
        client.disconnect()
        
        return {
            "success": len(failed) == 0,
            "updated": updated,
            "failed": failed,
            "rewrite_success": rewrite_result.get("success") if rewrite_result else None,
            "warnings": warnings
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating Redis configuration: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error updating configuration: {str(e)}")


@router.get("/config/templates")
def get_config_templates(
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get available configuration templates."""
    return {
        "templates": CONFIG_TEMPLATES,
        "descriptions": {
            "production": "Production-ready configuration with persistence and memory management",
            "development": "Development configuration with relaxed settings",
            "cache": "Cache-optimized configuration with LRU eviction"
        }
    }


@router.post("/config/templates/{template_name}")
def apply_config_template(
    cluster_id: str,
    template_name: str,
    request: ConfigTemplateRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Apply a configuration template.
    
    Templates provide pre-configured settings for common use cases.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    if template_name not in CONFIG_TEMPLATES:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown template: {template_name}. Available: {', '.join(CONFIG_TEMPLATES.keys())}"
        )
    
    template = CONFIG_TEMPLATES[template_name]
    
    if not request.apply:
        # Just return the template without applying
        return {
            "template": template_name,
            "parameters": template,
            "applied": False
        }
    
    # Apply the template
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        updated = {}
        failed = {}
        
        for param, value in template.items():
            try:
                value_str = str(value)
                if param == "save" and value_str.strip() == "":
                    value_str = ""
                
                result = client.config_set(param, value_str)
                if result.get("success"):
                    updated[param] = value_str
                else:
                    failed[param] = result.get("error", "Failed to set parameter")
            except Exception as e:
                failed[param] = str(e)
        
        client.disconnect()
        
        return {
            "success": len(failed) == 0,
            "template": template_name,
            "updated": updated,
            "failed": failed
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error applying configuration template: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error applying template: {str(e)}")


@router.post("/config/rewrite")
def rewrite_config(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Rewrite Redis configuration file with current runtime configuration.
    
    This persists runtime configuration changes to the config file.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        result = client.config_rewrite()
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to rewrite configuration"))
        
        return {
            "success": True,
            "message": "Configuration file rewritten successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error rewriting configuration: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error rewriting configuration: {str(e)}")


@router.get("/config/diff")
def get_config_diff(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get difference between runtime and persistent configuration.
    
    Note: This compares current runtime config with what would be in the file.
    Actual file comparison requires SSH access to read the config file.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    try:
        client = _get_redis_client(cluster, db=db)
        if not client.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to Redis")
        
        # Get all runtime configuration
        result = client.config_get("*")
        client.disconnect()
        
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to get configuration"))
        
        # Parse configuration
        config_dict = {}
        config_list = result.get("result", [])
        if isinstance(config_list, list):
            for i in range(0, len(config_list) - 1, 2):
                if i + 1 < len(config_list):
                    config_dict[config_list[i]] = config_list[i + 1]
        
        # Note: Without SSH access to read the actual config file,
        # we can only show runtime config. For full diff, would need
        # to read the config file via SSH.
        
        return {
            "cluster_id": cluster_id,
            "runtime_config": config_dict,
            "note": "This shows runtime configuration. For file comparison, config file access via SSH is required.",
            "total_parameters": len(config_dict)
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting configuration diff: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Error getting configuration diff: {str(e)}")
