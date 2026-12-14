"""
Connection Pooling Analytics Router
Provides analytics and insights for PgBouncer connection pooling
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
import logging

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/pooler", tags=["pooler-analytics"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class PoolHealthMetrics(BaseModel):
    total_pools: int
    active_pools: int
    pools_with_waiting: int
    total_client_connections: int
    total_server_connections: int
    max_wait_time: float
    avg_wait_time: float
    pool_utilization: float


class ConnectionPattern(BaseModel):
    hour: int
    active_connections: int
    waiting_connections: int
    peak_connections: int


class PoolRecommendation(BaseModel):
    pool_name: str
    database: str
    user: str
    current_size: int
    recommended_size: int
    reason: str
    priority: str  # "high", "medium", "low"


class PoolAnalyticsResponse(BaseModel):
    cluster_id: str
    health_metrics: PoolHealthMetrics
    connection_patterns: List[ConnectionPattern]
    recommendations: List[PoolRecommendation]
    timestamp: str


@router.get("/analytics", response_model=PoolAnalyticsResponse)
async def get_pooler_analytics(
    cluster_id: str,
    hours: int = Query(24, description="Hours of historical data to analyze"),
    db: Session = Depends(get_db)
) -> PoolAnalyticsResponse:
    """
    Get comprehensive analytics for PgBouncer connection pooling.
    Includes health metrics, connection patterns, and optimization recommendations.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Pooler analytics only available for PostgreSQL clusters")
    
    try:
        # Get PgBouncer node
        pgbouncer_node = None
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        for node in nodes:
            if node.role == "pgbouncer" or node.role == "pooler":
                pgbouncer_node = node
                break
        
        if not pgbouncer_node:
            # Try to find from endpoints
            endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
            pgbouncer_endpoint = endpoints.get("pgbouncer") or endpoints.get("pooler")
            if pgbouncer_endpoint:
                # Extract IP from endpoint
                pgbouncer_host = pgbouncer_endpoint.split(":")[0] if ":" in pgbouncer_endpoint else pgbouncer_endpoint
                for node in nodes:
                    if node.ip == pgbouncer_host or node.hostname == pgbouncer_host:
                        pgbouncer_node = node
                        break
        
        if not pgbouncer_node:
            raise HTTPException(
                status_code=404,
                detail="PgBouncer not found. Please ensure PgBouncer is installed and configured for this cluster."
            )
        
        # Get current stats from PgBouncer admin interface
        # For now, we'll use Prometheus metrics if available
        # Lazy import to avoid circular dependency
        from .clusters import build_prometheus_client
        prom_client = build_prometheus_client(cluster)
        node_ip = pgbouncer_node.ip or pgbouncer_node.hostname
        
        # Get metrics from Prometheus
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(hours=hours)
        
        # Query PgBouncer metrics
        escaped_ip = (node_ip or "").replace(".", "[.]")
        instance_filter = f'instance=~"{escaped_ip}:9127"'
        
        # Get current pool metrics (modern exporter uses *_connections suffix)
        pool_active_query = (
            f'(sum(pgbouncer_pools_client_active_connections{{{instance_filter}}}) or '
            f'sum(pgbouncer_pools_cl_active{{{instance_filter}}}))'
        )
        pool_waiting_query = (
            f'(sum(pgbouncer_pools_client_waiting_connections{{{instance_filter}}}) or '
            f'sum(pgbouncer_pools_cl_waiting{{{instance_filter}}}))'
        )
        server_active_query = (
            f'(sum(pgbouncer_pools_server_active_connections{{{instance_filter}}}) or '
            f'sum(pgbouncer_pools_sv_active{{{instance_filter}}}))'
        )
        server_idle_query = (
            f'(sum(pgbouncer_pools_server_idle_connections{{{instance_filter}}}) or '
            f'sum(pgbouncer_pools_sv_idle{{{instance_filter}}}))'
        )
        
        try:
            pool_active_result = await prom_client.query(pool_active_query)
            pool_waiting_result = await prom_client.query(pool_waiting_query)
            server_active_result = await prom_client.query(server_active_query)
            server_idle_result = await prom_client.query(server_idle_query)
            
            total_client_active = float(pool_active_result.get("value", [0, 0])[1] or 0)
            total_client_waiting = float(pool_waiting_result.get("value", [0, 0])[1] or 0)
            total_server_active = float(server_active_result.get("value", [0, 0])[1] or 0)
            total_server_idle = float(server_idle_result.get("value", [0, 0])[1] or 0)
        except Exception as e:
            logger.warning(f"Failed to query Prometheus for pooler metrics: {e}")
            # Use default values
            total_client_active = 0
            total_client_waiting = 0
            total_server_active = 0
            total_server_idle = 0
        
        # Get time series data for connection patterns
        connection_patterns = []
        try:
            # Query hourly averages
            for hour_offset in range(hours):
                hour_start = start_time + timedelta(hours=hour_offset)
                hour_end = hour_start + timedelta(hours=1)
                
                # Query average connections for this hour
                range_query = (
                    f'(avg_over_time(pgbouncer_pools_client_active_connections{{{instance_filter}}}[1h]) or '
                    f'avg_over_time(pgbouncer_pools_cl_active{{{instance_filter}}}[1h]))'
                )
                result = await prom_client.query_range(
                    range_query,
                    start=hour_start,
                    end=hour_end,
                    step="1h"
                )
                
                if result and "data" in result and "result" in result["data"]:
                    values = result["data"]["result"][0].get("values", [])
                    if values:
                        avg_connections = float(values[-1][1] or 0)
                        connection_patterns.append(ConnectionPattern(
                            hour=hour_start.hour,
                            active_connections=int(avg_connections),
                            waiting_connections=0,  # Would need separate query
                            peak_connections=int(avg_connections * 1.2)  # Estimate
                        ))
        except Exception as e:
            logger.warning(f"Failed to get connection patterns: {e}")
        
        # Calculate health metrics
        total_pools = 1  # Would need to query actual pool count
        active_pools = 1 if total_client_active > 0 else 0
        pools_with_waiting = 1 if total_client_waiting > 0 else 0
        total_client_connections = int(total_client_active + total_client_waiting)
        total_server_connections = int(total_server_active + total_server_idle)
        max_wait_time = 0.0  # Would need to query from PgBouncer
        avg_wait_time = 0.0  # Would need to query from PgBouncer
        pool_utilization = (total_server_active / max(total_server_active + total_server_idle, 1)) * 100
        
        health_metrics = PoolHealthMetrics(
            total_pools=total_pools,
            active_pools=active_pools,
            pools_with_waiting=pools_with_waiting,
            total_client_connections=total_client_connections,
            total_server_connections=total_server_connections,
            max_wait_time=max_wait_time,
            avg_wait_time=avg_wait_time,
            pool_utilization=pool_utilization
        )
        
        # Generate recommendations
        recommendations = []
        if total_client_waiting > 0:
            recommendations.append(PoolRecommendation(
                pool_name="default",
                database="*",
                user="*",
                current_size=int(total_server_active + total_server_idle),
                recommended_size=int((total_server_active + total_server_idle) * 1.5),
                reason=f"Detected {int(total_client_waiting)} waiting connections. Consider increasing pool size.",
                priority="high"
            ))
        
        if pool_utilization > 80:
            recommendations.append(PoolRecommendation(
                pool_name="default",
                database="*",
                user="*",
                current_size=int(total_server_active + total_server_idle),
                recommended_size=int((total_server_active + total_server_idle) * 1.2),
                reason=f"Pool utilization is {pool_utilization:.1f}%. Consider increasing pool size to handle peak loads.",
                priority="medium"
            ))
        
        return PoolAnalyticsResponse(
            cluster_id=cluster_id,
            health_metrics=health_metrics,
            connection_patterns=connection_patterns,
            recommendations=recommendations,
            timestamp=datetime.now(timezone.utc).isoformat()
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting pooler analytics for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get pooler analytics: {str(e)}")


def _get_pgbouncer_node(cluster, db: Session):
    """Find PgBouncer node for cluster."""
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    
    # First check for dedicated PgBouncer node
    for node in nodes:
        if node.role == "pgbouncer" or node.role == "pooler":
            return node
    
    # Check endpoints for PgBouncer
    endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
    pgbouncer_endpoint = endpoints.get("pgbouncer") or endpoints.get("pooler")
    if pgbouncer_endpoint:
        pgbouncer_host = pgbouncer_endpoint.split(":")[0] if ":" in pgbouncer_endpoint else pgbouncer_endpoint
        for node in nodes:
            if node.ip == pgbouncer_host or node.hostname == pgbouncer_host:
                return node
    
    # Fallback: Check if PgBouncer is on primary node (common setup)
    for node in nodes:
        if node.role in ['primary', 'leader', 'master']:
            return node
    
    return nodes[0] if nodes else None


def _get_ssh_config(cluster):
    """Get SSH configuration from cluster labels."""
    ssh_user = "root"
    ssh_key = None
    if isinstance(cluster.labels, dict):
        ssh_config = cluster.labels.get("ssh_config", {})
        if isinstance(ssh_config, dict):
            ssh_user = ssh_config.get("user", "root")
            ssh_key = ssh_config.get("key_path")
    return ssh_user, ssh_key


def _run_ssh_command(node_ip: str, ssh_user: str, ssh_key: str, command: str, timeout: int = 30):
    """Run SSH command and return result."""
    import subprocess
    
    ssh_cmd = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10"]
    if ssh_key:
        ssh_cmd.extend(["-i", ssh_key])
    ssh_cmd.append(f"{ssh_user}@{node_ip}")
    ssh_cmd.append(command)
    
    proc = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=timeout)
    return proc


@router.get("/config")
async def get_pooler_config(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get PgBouncer configuration via SSH.
    Reads pgbouncer.ini from the server.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    pgbouncer_node = _get_pgbouncer_node(cluster, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    node_ip = pgbouncer_node.ip or pgbouncer_node.hostname
    ssh_user, ssh_key = _get_ssh_config(cluster)
    
    # Common PgBouncer config paths
    config_paths = [
        "/etc/pgbouncer/pgbouncer.ini",
        "/etc/pgbouncer.ini",
        "/var/lib/pgbouncer/pgbouncer.ini",
    ]
    
    config_content = None
    config_path = None
    
    try:
        # Find and read config file
        for path in config_paths:
            check_cmd = f"test -f {path} && cat {path}"
            proc = _run_ssh_command(node_ip, ssh_user, ssh_key, check_cmd)
            if proc.returncode == 0 and proc.stdout.strip():
                config_content = proc.stdout.strip()
                config_path = path
                break
        
        if not config_content:
            return {
                "cluster_id": cluster_id,
                "message": "PgBouncer config file not found",
                "config": None,
                "config_path": None
            }
        
        # Parse INI-style config
        config = {}
        current_section = None
        for line in config_content.split('\n'):
            line = line.strip()
            if not line or line.startswith(';') or line.startswith('#'):
                continue
            if line.startswith('[') and line.endswith(']'):
                current_section = line[1:-1]
                config[current_section] = {}
            elif '=' in line and current_section:
                key, value = line.split('=', 1)
                config[current_section][key.strip()] = value.strip()
        
        return {
            "cluster_id": cluster_id,
            "config": config,
            "config_path": config_path,
            "raw_content": config_content
        }
        
    except Exception as e:
        logger.error(f"Failed to get PgBouncer config: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to get config: {str(e)}")


@router.put("/config")
async def update_pooler_config(
    cluster_id: str,
    config: Dict[str, Any],
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Update PgBouncer configuration via SSH.
    Updates pgbouncer.ini and optionally reloads PgBouncer.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    pgbouncer_node = _get_pgbouncer_node(cluster, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    node_ip = pgbouncer_node.ip or pgbouncer_node.hostname
    ssh_user, ssh_key = _get_ssh_config(cluster)
    
    config_path = config.get("config_path", "/etc/pgbouncer/pgbouncer.ini")
    updates = config.get("updates", {})
    reload_after = config.get("reload", True)
    
    if not updates:
        raise HTTPException(status_code=400, detail="No updates provided")
    
    try:
        # Build sed commands to update config
        sed_commands = []
        for section, params in updates.items():
            if isinstance(params, dict):
                for key, value in params.items():
                    # Escape special characters
                    escaped_value = str(value).replace('/', r'\/')
                    sed_commands.append(f"sed -i 's/^{key}\\s*=.*/{key} = {escaped_value}/' {config_path}")
        
        if sed_commands:
            # Backup config first
            backup_cmd = f"cp {config_path} {config_path}.bak.$(date +%Y%m%d%H%M%S)"
            proc = _run_ssh_command(node_ip, ssh_user, ssh_key, backup_cmd)
            
            # Apply updates
            for cmd in sed_commands:
                proc = _run_ssh_command(node_ip, ssh_user, ssh_key, cmd)
                if proc.returncode != 0:
                    logger.warning(f"sed command failed: {proc.stderr}")
        
        # Reload PgBouncer if requested
        if reload_after:
            reload_cmd = "systemctl reload pgbouncer || pkill -HUP pgbouncer"
            proc = _run_ssh_command(node_ip, ssh_user, ssh_key, reload_cmd)
            reload_success = proc.returncode == 0
        else:
            reload_success = None
        
        return {
            "cluster_id": cluster_id,
            "success": True,
            "message": "Configuration updated successfully",
            "reload_success": reload_success
        }
        
    except Exception as e:
        logger.error(f"Failed to update PgBouncer config: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to update config: {str(e)}")


@router.get("/stats")
async def get_pooler_stats(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get current PgBouncer statistics via SSH/psql to admin database.
    Queries SHOW commands from PgBouncer admin interface.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    pgbouncer_node = _get_pgbouncer_node(cluster, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    node_ip = pgbouncer_node.ip or pgbouncer_node.hostname
    ssh_user, ssh_key = _get_ssh_config(cluster)
    
    stats = {
        "cluster_id": cluster_id,
        "pools": [],
        "databases": [],
        "clients": [],
        "servers": [],
        "stats": [],
        "config": [],
    }
    
    try:
        # Query PgBouncer admin interface
        # Default PgBouncer admin port is 6432
        pgbouncer_port = 6432
        
        # Get endpoints to find PgBouncer port
        if isinstance(cluster.endpoints, dict):
            pgbouncer_endpoint = cluster.endpoints.get("pgbouncer", "")
            if ":" in pgbouncer_endpoint:
                try:
                    pgbouncer_port = int(pgbouncer_endpoint.split(":")[-1])
                except ValueError:
                    pass
        
        # SHOW POOLS
        pools_cmd = f'PGPASSWORD="" psql -h 127.0.0.1 -p {pgbouncer_port} -U pgbouncer pgbouncer -t -A -F "," -c "SHOW POOLS;" 2>/dev/null'
        proc = _run_ssh_command(node_ip, ssh_user, ssh_key, pools_cmd)
        if proc.returncode == 0 and proc.stdout.strip():
            lines = proc.stdout.strip().split('\n')
            for line in lines:
                if line and ',' in line:
                    parts = line.split(',')
                    if len(parts) >= 8:
                        stats["pools"].append({
                            "database": parts[0],
                            "user": parts[1],
                            "cl_active": int(parts[2]) if parts[2].isdigit() else 0,
                            "cl_waiting": int(parts[3]) if parts[3].isdigit() else 0,
                            "sv_active": int(parts[4]) if parts[4].isdigit() else 0,
                            "sv_idle": int(parts[5]) if parts[5].isdigit() else 0,
                            "sv_used": int(parts[6]) if parts[6].isdigit() else 0,
                            "sv_tested": int(parts[7]) if parts[7].isdigit() else 0,
                        })
        
        # SHOW DATABASES
        dbs_cmd = f'PGPASSWORD="" psql -h 127.0.0.1 -p {pgbouncer_port} -U pgbouncer pgbouncer -t -A -F "," -c "SHOW DATABASES;" 2>/dev/null'
        proc = _run_ssh_command(node_ip, ssh_user, ssh_key, dbs_cmd)
        if proc.returncode == 0 and proc.stdout.strip():
            lines = proc.stdout.strip().split('\n')
            for line in lines:
                if line and ',' in line:
                    parts = line.split(',')
                    if len(parts) >= 6:
                        stats["databases"].append({
                            "name": parts[0],
                            "host": parts[1],
                            "port": parts[2],
                            "database": parts[3],
                            "pool_size": int(parts[4]) if parts[4].isdigit() else 0,
                            "pool_mode": parts[5] if len(parts) > 5 else "session",
                        })
        
        # SHOW STATS
        stats_cmd = f'PGPASSWORD="" psql -h 127.0.0.1 -p {pgbouncer_port} -U pgbouncer pgbouncer -t -A -F "," -c "SHOW STATS;" 2>/dev/null'
        proc = _run_ssh_command(node_ip, ssh_user, ssh_key, stats_cmd)
        if proc.returncode == 0 and proc.stdout.strip():
            lines = proc.stdout.strip().split('\n')
            for line in lines:
                if line and ',' in line:
                    parts = line.split(',')
                    if len(parts) >= 8:
                        stats["stats"].append({
                            "database": parts[0],
                            "total_xact_count": int(parts[1]) if parts[1].isdigit() else 0,
                            "total_query_count": int(parts[2]) if parts[2].isdigit() else 0,
                            "total_received": int(parts[3]) if parts[3].isdigit() else 0,
                            "total_sent": int(parts[4]) if parts[4].isdigit() else 0,
                            "total_xact_time": int(parts[5]) if parts[5].isdigit() else 0,
                            "total_query_time": int(parts[6]) if parts[6].isdigit() else 0,
                            "total_wait_time": int(parts[7]) if parts[7].isdigit() else 0,
                        })
        
        # SHOW CLIENTS (limited)
        clients_cmd = f'PGPASSWORD="" psql -h 127.0.0.1 -p {pgbouncer_port} -U pgbouncer pgbouncer -t -A -F "," -c "SHOW CLIENTS;" 2>/dev/null | head -50'
        proc = _run_ssh_command(node_ip, ssh_user, ssh_key, clients_cmd)
        if proc.returncode == 0 and proc.stdout.strip():
            lines = proc.stdout.strip().split('\n')
            for line in lines:
                if line and ',' in line:
                    parts = line.split(',')
                    if len(parts) >= 6:
                        stats["clients"].append({
                            "type": parts[0],
                            "user": parts[1],
                            "database": parts[2],
                            "state": parts[3],
                            "addr": parts[4],
                            "port": parts[5],
                        })
        
        stats["success"] = True
        return stats
        
    except Exception as e:
        logger.error(f"Failed to get PgBouncer stats: {e}")
        stats["success"] = False
        stats["error"] = str(e)
        return stats


@router.post("/reload")
async def reload_pooler(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Reload PgBouncer configuration via SSH.
    Sends RELOAD command to PgBouncer admin interface.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    pgbouncer_node = _get_pgbouncer_node(cluster, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    node_ip = pgbouncer_node.ip or pgbouncer_node.hostname
    ssh_user, ssh_key = _get_ssh_config(cluster)
    
    try:
        # Try systemctl reload first
        reload_cmd = "systemctl reload pgbouncer 2>/dev/null || pkill -HUP pgbouncer"
        proc = _run_ssh_command(node_ip, ssh_user, ssh_key, reload_cmd)
        
        if proc.returncode == 0:
            return {
                "cluster_id": cluster_id,
                "success": True,
                "message": "PgBouncer configuration reloaded successfully"
            }
        
        # Try RELOAD via admin interface
        pgbouncer_port = 6432
        if isinstance(cluster.endpoints, dict):
            pgbouncer_endpoint = cluster.endpoints.get("pgbouncer", "")
            if ":" in pgbouncer_endpoint:
                try:
                    pgbouncer_port = int(pgbouncer_endpoint.split(":")[-1])
                except ValueError:
                    pass
        
        reload_admin_cmd = f'PGPASSWORD="" psql -h 127.0.0.1 -p {pgbouncer_port} -U pgbouncer pgbouncer -c "RELOAD;" 2>/dev/null'
        proc = _run_ssh_command(node_ip, ssh_user, ssh_key, reload_admin_cmd)
        
        return {
            "cluster_id": cluster_id,
            "success": proc.returncode == 0,
            "message": "PgBouncer reload command sent" if proc.returncode == 0 else f"Reload may have failed: {proc.stderr}"
        }
        
    except Exception as e:
        logger.error(f"Failed to reload PgBouncer: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to reload: {str(e)}")

