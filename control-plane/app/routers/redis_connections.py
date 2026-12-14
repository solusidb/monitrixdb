"""
Redis Connection Management Router
Provides connection management operations for Redis clusters
"""
from fastapi import APIRouter, Depends, HTTPException, Body, Query
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session
import logging

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.redis_client import RedisClientService
from .clusters import _get_redis_password

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/redis/connections", tags=["redis-connections"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Request Models
class KillConnectionRequest(BaseModel):
    client_id: Optional[str] = Field(None, description="Client ID to kill")
    ip_port: Optional[str] = Field(None, description="IP:port to kill (e.g., '127.0.0.1:6379')")
    client_type: Optional[str] = Field(None, description="Client type filter (normal, master, replica, pubsub)")
    skip_me: bool = Field(default=False, description="Don't kill current connection")


class SetClientNameRequest(BaseModel):
    name: str = Field(..., description="Client name to set")


class ClientPauseRequest(BaseModel):
    timeout: int = Field(..., ge=0, description="Pause timeout in milliseconds")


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
    
    # Create and connect client
    client = RedisClientService(
        host=node.ip,
        port=redis_port,
        password=redis_password
    )
    
    if not client.connect():
        raise HTTPException(status_code=503, detail="Failed to connect to Redis")
    
    return client


@router.get("/list")
def list_connections(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    List all active client connections (CLIENT LIST).
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    client = _get_redis_client(cluster, db=db)
    try:
        result = client.client_list()
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to list connections"))
        
        clients = result.get("clients", [])
        return {
            "cluster_id": cluster_id,
            "connections": clients,
            "count": len(clients)
        }
    finally:
        client.disconnect()


@router.get("/stats")
def get_connection_stats(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get connection statistics (INFO clients).
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    client = _get_redis_client(cluster, db=db)
    try:
        result = client.info_clients()
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to get connection stats"))
        
        # Parse INFO clients output
        stats = {}
        info_output = result.get("result", "")
        if isinstance(info_output, str):
            for line in info_output.strip().split('\n'):
                if ':' in line:
                    key, value = line.split(':', 1)
                    stats[key.strip()] = value.strip()
        
        return {
            "cluster_id": cluster_id,
            "stats": stats
        }
    finally:
        client.disconnect()


@router.post("/kill")
def kill_connection(
    cluster_id: str,
    request: KillConnectionRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Kill client connection(s).
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    # Validate that at least one identifier is provided
    if not request.client_id and not request.ip_port and not request.client_type:
        raise HTTPException(status_code=400, detail="At least one of client_id, ip_port, or client_type must be provided")
    
    client = _get_redis_client(cluster, db=db)
    try:
        result = client.client_kill(
            client_id=request.client_id,
            ip_port=request.ip_port,
            client_type=request.client_type,
            skip_me=request.skip_me
        )
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to kill connection"))
        
        return {
            "cluster_id": cluster_id,
            "success": True,
            "message": "Connection(s) killed successfully",
            "result": result.get("result")
        }
    finally:
        client.disconnect()


@router.get("/timeout")
def get_timeout(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get connection timeout configuration.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    client = _get_redis_client(cluster, db=db)
    try:
        result = client.config_get("timeout")
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to get timeout"))
        
        timeout_config = result.get("result", {})
        timeout_value = timeout_config.get("timeout", "0")
        
        return {
            "cluster_id": cluster_id,
            "timeout": int(timeout_value) if timeout_value.isdigit() else 0,
            "timeout_seconds": int(timeout_value) if timeout_value.isdigit() else 0
        }
    finally:
        client.disconnect()


@router.put("/timeout")
def set_timeout(
    cluster_id: str,
    timeout: int = Body(..., ge=0, description="Timeout in seconds (0 to disable)"),
    rewrite: bool = Body(default=False, description="Rewrite config file"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Set connection timeout.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    client = _get_redis_client(cluster, db=db)
    try:
        # Set timeout (CONFIG SET timeout <value>)
        result = client.config_set("timeout", str(timeout))
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to set timeout"))
        
        # Optionally rewrite config file
        if rewrite:
            rewrite_result = client.config_rewrite()
            if not rewrite_result.get("success"):
                logger.warning(f"Failed to rewrite config file: {rewrite_result.get('error')}")
        
        return {
            "cluster_id": cluster_id,
            "success": True,
            "timeout": timeout,
            "message": f"Connection timeout set to {timeout} seconds"
        }
    finally:
        client.disconnect()


@router.get("/client-name")
def get_client_name(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get current client connection name.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    client = _get_redis_client(cluster, db=db)
    try:
        result = client.client_getname()
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to get client name"))
        
        name = result.get("result")
        if name is None:
            name = ""
        
        return {
            "cluster_id": cluster_id,
            "client_name": name
        }
    finally:
        client.disconnect()


@router.put("/client-name")
def set_client_name(
    cluster_id: str,
    request: SetClientNameRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Set name for current client connection.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    client = _get_redis_client(cluster, db=db)
    try:
        result = client.client_setname(request.name)
        if not result.get("success"):
            raise HTTPException(status_code=500, detail=result.get("error", "Failed to set client name"))
        
        return {
            "cluster_id": cluster_id,
            "success": True,
            "client_name": request.name,
            "message": f"Client name set to '{request.name}'"
        }
    finally:
        client.disconnect()


@router.get("/pool")
def get_connection_pool_info(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get connection pool monitoring information.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    if "redis" not in engine_lower and engine_lower != "valkey":
        raise HTTPException(status_code=400, detail="This endpoint is only available for Redis clusters")
    
    client = _get_redis_client(cluster, db=db)
    try:
        # Get connection stats
        stats_result = client.info_clients()
        clients_result = client.client_list()
        
        if not stats_result.get("success"):
            raise HTTPException(status_code=500, detail=stats_result.get("error", "Failed to get connection stats"))
        
        # Parse stats
        stats = {}
        info_output = stats_result.get("result", "")
        if isinstance(info_output, str):
            for line in info_output.strip().split('\n'):
                if ':' in line:
                    key, value = line.split(':', 1)
                    stats[key.strip()] = value.strip()
        
        # Get connection list
        connections = []
        if clients_result.get("success"):
            connections = clients_result.get("clients", [])
        
        # Calculate pool metrics
        total_connections = len(connections)
        connected_clients = int(stats.get("connected_clients", 0))
        blocked_clients = int(stats.get("blocked_clients", 0))
        
        return {
            "cluster_id": cluster_id,
            "pool_info": {
                "total_connections": total_connections,
                "connected_clients": connected_clients,
                "blocked_clients": blocked_clients,
                "client_recent_max_input_buffer": stats.get("client_recent_max_input_buffer", "0"),
                "client_recent_max_output_buffer": stats.get("client_recent_max_output_buffer", "0"),
            },
            "connections": connections[:10]  # Return first 10 for preview
        }
    finally:
        client.disconnect()








