"""
Cluster Sync Task - Auto-sync cluster state from real infrastructure.

This task periodically queries Patroni REST API for PostgreSQL clusters
and updates node roles/status in the database to match the real state.
"""

import httpx
from typing import Dict, List, Optional, Any
from datetime import datetime

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Cluster, Node
import logging

logger = logging.getLogger(__name__)

# Default Patroni REST API port
PATRONI_DEFAULT_PORT = 8008


def get_patroni_port(node: Node) -> int:
    """Get Patroni REST API port from node labels or use default."""
    if node.labels and isinstance(node.labels, dict):
        port = node.labels.get("patroni_rest_port")
        if port:
            try:
                return int(port)
            except (ValueError, TypeError):
                pass
    return PATRONI_DEFAULT_PORT


def query_patroni_cluster(node_ip: str, port: int = PATRONI_DEFAULT_PORT, timeout: int = 10) -> Optional[Dict[str, Any]]:
    """
    Query Patroni REST API to get cluster state.
    
    Returns:
        Cluster info dict with 'members' list, or None if unreachable
    """
    url = f"http://{node_ip}:{port}/cluster"
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(url)
            if response.status_code == 200:
                return response.json()
    except httpx.ConnectError:
        logger.debug(f"Cannot connect to Patroni at {url}")
    except httpx.TimeoutException:
        logger.debug(f"Timeout connecting to Patroni at {url}")
    except Exception as e:
        logger.debug(f"Error querying Patroni at {url}: {e}")
    return None


def check_node_reachable(node_ip: str, port: int = PATRONI_DEFAULT_PORT, timeout: int = 5) -> bool:
    """Quick check if Patroni API is reachable on a node."""
    url = f"http://{node_ip}:{port}/health"
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.get(url)
            return response.status_code == 200
    except:
        return False


def sync_postgresql_cluster(cluster: Cluster, db) -> Dict[str, Any]:
    """
    Sync a single PostgreSQL cluster's node roles with real Patroni state.
    Skips master-master (pgedge) clusters — they do not use Patroni.
    
    Returns:
        Dict with sync results
    """
    result = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "synced": False,
        "changes": [],
        "error": None
    }
    
    # Skip Patroni sync for master-master (pgedge) — no Patroni API; would mark all nodes offline
    topology = (getattr(cluster, "topology", None) or "").strip().lower()
    if topology == "master-master":
        result["synced"] = True
        result["error"] = None
        return result

    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    if labels.get("cluster_type") == "cloud_managed":
        result["synced"] = True
        result["error"] = None
        return result
    
    # Get PostgreSQL nodes (exclude pgbouncer, etc.)
    pg_nodes = [n for n in cluster.nodes if n.role in ("primary", "replica", "leader", "standby")]
    
    if not pg_nodes:
        result["error"] = "No PostgreSQL nodes found"
        return result
    
    # Try to get Patroni cluster info from any reachable node
    patroni_info = None
    api_node = None
    
    for node in pg_nodes:
        node_ip = node.ip or node.hostname
        if not node_ip:
            continue
            
        port = get_patroni_port(node)
        patroni_info = query_patroni_cluster(node_ip, port)
        
        if patroni_info:
            api_node = node
            logger.info(f"Got Patroni info from {node_ip}:{port}")
            break
    
    if not patroni_info:
        result["error"] = "Cannot reach Patroni API on any node"
        # Mark all nodes as potentially offline
        for node in pg_nodes:
            node_ip = node.ip or node.hostname
            if not check_node_reachable(node_ip, get_patroni_port(node)):
                if node.state != "offline":
                    old_state = node.state
                    node.state = "offline"
                    result["changes"].append(f"{node_ip}: state {old_state} → offline")
        return result
    
    # Parse Patroni members
    members = patroni_info.get("members", [])
    
    # Build IP to member mapping
    ip_to_member = {}
    for member in members:
        member_host = member.get("host")
        if member_host:
            ip_to_member[member_host] = member
    
    # Update each node based on Patroni state
    for node in pg_nodes:
        node_ip = node.ip or node.hostname
        if not node_ip:
            continue
        
        member = ip_to_member.get(node_ip)
        
        if member:
            # Node is in Patroni cluster
            patroni_role = member.get("role", "").lower()
            patroni_state = member.get("state", "").lower()
            
            # Map Patroni role to our role
            if patroni_role == "leader":
                new_role = "primary"
            elif patroni_role in ("replica", "sync_standby", "async"):
                new_role = "replica"
            else:
                new_role = patroni_role or node.role
            
            # Map Patroni state to our state
            if patroni_state in ("running", "streaming"):
                new_state = "running"
            elif patroni_state in ("starting", "creating replica"):
                new_state = "starting"
            elif patroni_state == "stopped":
                new_state = "offline"
            else:
                new_state = patroni_state or "running"
            
            # Update role if changed
            if node.role != new_role:
                old_role = node.role
                node.role = new_role
                result["changes"].append(f"{node_ip}: role {old_role} → {new_role}")
                logger.info(f"Cluster {cluster.name}: {node_ip} role changed {old_role} → {new_role}")
            
            # Update state if changed
            if node.state != new_state:
                old_state = node.state
                node.state = new_state
                result["changes"].append(f"{node_ip}: state {old_state} → {new_state}")
                logger.info(f"Cluster {cluster.name}: {node_ip} state changed {old_state} → {new_state}")
        
        else:
            # Node not in Patroni cluster - likely offline
            if node.state != "offline":
                old_state = node.state
                node.state = "offline"
                result["changes"].append(f"{node_ip}: state {old_state} → offline (not in Patroni cluster)")
                logger.info(f"Cluster {cluster.name}: {node_ip} not found in Patroni, marking offline")
    
    result["synced"] = True
    return result


@celery_app.task(name="tasks.cluster_sync.sync_all_clusters")
def sync_all_clusters() -> Dict[str, Any]:
    """
    Sync all PostgreSQL cluster states from Patroni.
    
    This task is designed to be run periodically via Celery Beat.
    """
    db = SessionLocal()
    
    try:
        # Get all PostgreSQL clusters that are not in a transitional state
        clusters = db.query(Cluster).filter(
            Cluster.engine == "postgresql",
            Cluster.status.notin_(["provisioning", "deleting", "deleted", "upgrading", "configuring"])
        ).all()
        
        results = {
            "timestamp": datetime.utcnow().isoformat(),
            "total_clusters": len(clusters),
            "synced": 0,
            "failed": 0,
            "changes": [],
            "errors": []
        }
        
        for cluster in clusters:
            try:
                sync_result = sync_postgresql_cluster(cluster, db)
                
                if sync_result["synced"]:
                    results["synced"] += 1
                else:
                    results["failed"] += 1
                    if sync_result["error"]:
                        results["errors"].append(f"{cluster.name}: {sync_result['error']}")
                
                if sync_result["changes"]:
                    results["changes"].extend([
                        f"{cluster.name}: {change}" 
                        for change in sync_result["changes"]
                    ])
                    
            except Exception as e:
                results["failed"] += 1
                results["errors"].append(f"{cluster.name}: {str(e)}")
                logger.error(f"Error syncing cluster {cluster.name}: {e}", exc_info=True)
        
        # Commit all changes
        db.commit()
        
        # Log summary
        if results["changes"]:
            logger.info(f"Cluster sync completed: {results['synced']} synced, {results['failed']} failed, {len(results['changes'])} changes")
            for change in results["changes"]:
                logger.info(f"  - {change}")
        else:
            logger.debug(f"Cluster sync completed: {results['synced']} synced, no changes")
        
        return results
        
    except Exception as e:
        logger.error(f"Error in sync_all_clusters: {e}", exc_info=True)
        db.rollback()
        return {
            "timestamp": datetime.utcnow().isoformat(),
            "error": str(e)
        }
    finally:
        db.close()


@celery_app.task(name="tasks.cluster_sync.sync_single_cluster")
def sync_single_cluster(cluster_id: str) -> Dict[str, Any]:
    """
    Sync a single cluster's state from Patroni.
    
    Can be called manually via API endpoint.
    """
    db = SessionLocal()
    
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
        
        if not cluster:
            return {"error": f"Cluster {cluster_id} not found"}
        
        if cluster.engine != "postgresql":
            return {"error": f"Cluster {cluster_id} is not PostgreSQL (engine: {cluster.engine})"}
        
        result = sync_postgresql_cluster(cluster, db)
        db.commit()
        
        return result
        
    except Exception as e:
        logger.error(f"Error syncing cluster {cluster_id}: {e}", exc_info=True)
        db.rollback()
        return {"error": str(e)}
    finally:
        db.close()
