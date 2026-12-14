"""
Celery task for PostgreSQL and Redis failover and promotion operations.
PostgreSQL uses Patroni API, Redis uses direct Redis commands or Sentinel API.
"""
import logging
import requests
import shlex
import time
import subprocess
import os
import socket
import paramiko
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node

logger = logging.getLogger(__name__)

# Patroni REST API default port
DEFAULT_PATRONI_REST_PORT = 8008
# Timeout for Patroni API calls
PATRONI_API_TIMEOUT = 30
# Maximum wait time for failover to complete
FAILOVER_TIMEOUT = 300  # 5 minutes


def _get_patroni_rest_port(node: Node) -> int:
    """Extract Patroni REST API port from node labels or use default."""
    labels = node.labels or {}
    if isinstance(labels, dict):
        port = labels.get("patroni_rest_port") or labels.get("patroni_port")
        if port:
            try:
                return int(port)
            except (TypeError, ValueError):
                pass
    return DEFAULT_PATRONI_REST_PORT


def _get_patroni_api_url(node: Node, endpoint: str = "") -> str:
    """Build Patroni REST API URL for a node."""
    port = _get_patroni_rest_port(node)
    node_ip = node.ip or node.hostname
    if not node_ip:
        raise ValueError(f"Node {node.id} has no IP or hostname")
    base_url = f"http://{node_ip}:{port}"
    if endpoint:
        if not endpoint.startswith("/"):
            endpoint = "/" + endpoint
        return base_url + endpoint
    return base_url


def _call_patroni_api(
    node: Node, endpoint: str, method: str = "GET", data: Optional[Dict] = None, timeout: int = PATRONI_API_TIMEOUT
) -> Dict[str, Any]:
    """
    Call Patroni REST API on a node.
    
    Args:
        node: Node to call API on
        endpoint: API endpoint (e.g., '/patroni', '/cluster', '/failover')
        method: HTTP method (GET, POST, etc.)
        data: Request body data (for POST)
        timeout: Request timeout in seconds
    
    Returns:
        Response as dict (JSON responses) or dict with 'message' key (text responses)
    
    Raises:
        requests.RequestException: If API call fails
        ValueError: If node has no IP/hostname
    """
    configured_port = _get_patroni_rest_port(node)
    url = _get_patroni_api_url(node, endpoint)
    logger.info(f"Calling Patroni API: {method} {url} (configured port: {configured_port}, default: {DEFAULT_PATRONI_REST_PORT})")
    
    try:
        if method.upper() == "GET":
            response = requests.get(url, timeout=timeout)
        elif method.upper() == "POST":
            response = requests.post(url, json=data, timeout=timeout)
        else:
            raise ValueError(f"Unsupported HTTP method: {method}")
        
        response.raise_for_status()
        
        # Patroni may return JSON or plain text
        content_type = response.headers.get("Content-Type", "").lower()
        if "application/json" in content_type:
            return response.json()
        else:
            # Handle text/plain responses (e.g., "Successfully switched over to ...")
            text_response = response.text.strip()
            # Try to parse as JSON if it looks like JSON
            if text_response.startswith("{") or text_response.startswith("["):
                try:
                    return response.json()
                except Exception:
                    pass
            # Return as string wrapped in dict for consistency
            return {"message": text_response}
    except requests.exceptions.Timeout:
        raise Exception(f"Patroni API call timed out after {timeout}s: {url}")
    except requests.exceptions.ConnectionError as e:
        # Always try default port (8008) as fallback if connection fails
        # This handles cases where node labels have wrong port
        configured_port = _get_patroni_rest_port(node)
        node_host = node.ip or node.hostname
        if not node_host:
            raise ValueError(f"Node {node.id} has no IP or hostname")
        
        # Try default port (8008) if we're not already using it
        ports_to_try = []
        if configured_port != DEFAULT_PATRONI_REST_PORT:
            ports_to_try.append(DEFAULT_PATRONI_REST_PORT)
        
        # Also try common alternative ports
        common_ports = [8008, 8009]
        for port in common_ports:
            if port != configured_port and port not in ports_to_try:
                ports_to_try.append(port)
        
        # Try each port in order
        last_error = e
        for fallback_port in ports_to_try:
            logger.warning(
                f"Connection failed on port {configured_port}, "
                f"retrying with port {fallback_port}"
            )
            fallback_url = f"http://{node_host}:{fallback_port}{endpoint}"
            logger.info(f"Retrying Patroni API: {method} {fallback_url}")
            
            try:
                if method.upper() == "GET":
                    response = requests.get(fallback_url, timeout=timeout)
                elif method.upper() == "POST":
                    response = requests.post(fallback_url, json=data, timeout=timeout)
                else:
                    continue
                
                response.raise_for_status()
                
                # Success! Return the response
                logger.info(f"Successfully connected on port {fallback_port}")
                content_type = response.headers.get("Content-Type", "").lower()
                if "application/json" in content_type:
                    return response.json()
                else:
                    # Handle text/plain responses
                    text_response = response.text.strip()
                    if text_response.startswith("{") or text_response.startswith("["):
                        try:
                            return response.json()
                        except Exception:
                            pass
                    return {"message": text_response}
            except Exception as fallback_error:
                last_error = fallback_error
                logger.warning(f"Port {fallback_port} also failed: {fallback_error}")
                continue
        
        # All attempts failed
        tried_ports = [configured_port] + ports_to_try
        raise Exception(
            f"Failed to connect to Patroni API. "
            f"Tried ports: {tried_ports}. "
            f"Original error on port {configured_port}: {str(e)}"
        )
    except requests.exceptions.HTTPError as e:
        error_detail = ""
        try:
            error_detail = response.json().get("detail", response.text)
        except Exception:
            error_detail = response.text
        raise Exception(f"Patroni API error ({response.status_code}): {error_detail}")
    except Exception as e:
        raise Exception(f"Unexpected error calling Patroni API: {e}")


def _get_cluster_status(node: Node) -> Dict[str, Any]:
    """Get current cluster status from Patroni."""
    return _call_patroni_api(node, "/patroni")


def _check_node_connectivity(node: Node) -> Tuple[bool, str]:
    """
    Check if a node is reachable by testing Patroni REST API port.
    
    Returns:
        Tuple of (is_reachable, error_message)
    """
    node_ip = node.ip or node.hostname
    if not node_ip:
        return False, "Node has no IP or hostname"
    
    port = _get_patroni_rest_port(node)
    
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3)
        result = sock.connect_ex((node_ip, port))
        sock.close()
        
        if result == 0:
            return True, ""
        else:
            return False, f"Port {port} is not open (connection refused)"
    except socket.gaierror as e:
        return False, f"DNS resolution failed: {e}"
    except Exception as e:
        return False, f"Connection check failed: {e}"


def _get_cluster_members(node: Node) -> List[Dict[str, Any]]:
    """
    Get list of cluster members from Patroni.
    
    Tries multiple endpoints:
    1. /cluster - cluster-wide information (preferred, contains members list)
    2. /patroni - node-specific info (fallback, may not have members)
    
    Also checks node connectivity before attempting API calls.
    """
    node_identifier = node.ip or node.hostname or str(node.id)
    node_ip = node.ip or node.hostname
    port = _get_patroni_rest_port(node)
    
    # First, check if node is reachable
    logger.info(f"[GET_MEMBERS] Checking connectivity to {node_identifier}:{port}")
    is_reachable, connectivity_error = _check_node_connectivity(node)
    
    if not is_reachable:
        error_msg = (
            f"Node {node_identifier} is not reachable. "
            f"Patroni REST API port {port} is not accessible.\n"
            f"Connectivity check result: {connectivity_error}\n\n"
            f"This usually means:\n"
            f"1. Node is offline or services are not running\n"
            f"2. Patroni service is not running on this node\n"
            f"3. Network connectivity issues between backend and node\n"
            f"4. Firewall blocking port {port}\n\n"
            f"Please check:\n"
            f"- Is the node online? (check: ssh {node_ip} 'systemctl status patroni')\n"
            f"- Is Patroni service running? (check: ssh {node_ip} 'netstat -tpln | grep 8008')\n"
            f"- Can you reach the node from backend? (check: curl http://{node_ip}:{port}/health)\n"
            f"- Try using a different node for Patroni API calls"
        )
        logger.error(f"[GET_MEMBERS] ✗ {error_msg}")
        raise Exception(error_msg)
    
    logger.info(f"[GET_MEMBERS] ✓ Node {node_identifier} is reachable, attempting API calls")
    
    # Try /cluster endpoint first (cluster-wide info with members)
    logger.info(f"[GET_MEMBERS] Attempting to get cluster members from /cluster endpoint on {node_identifier}")
    try:
        cluster_info = _call_patroni_api(node, "/cluster")
        logger.info(f"[GET_MEMBERS] Cluster endpoint response type: {type(cluster_info)}, keys: {list(cluster_info.keys()) if isinstance(cluster_info, dict) else 'Not a dict'}")
        
        if cluster_info and isinstance(cluster_info, dict) and "members" in cluster_info:
            members = cluster_info["members"]
            if isinstance(members, list):
                logger.info(f"[GET_MEMBERS] ✓ Successfully retrieved {len(members)} members from /cluster endpoint")
                logger.info(f"[GET_MEMBERS] Member names: {[m.get('name') for m in members if isinstance(m, dict)]}")
                return members
            else:
                logger.warning(f"[GET_MEMBERS] 'members' key exists but is not a list: {type(members)}")
        else:
            logger.warning(f"[GET_MEMBERS] Cluster endpoint response does not contain 'members' key. Response: {cluster_info}")
    except Exception as e:
        logger.warning(f"[GET_MEMBERS] Failed to get members from /cluster endpoint: {e}", exc_info=True)
    
    # Fallback to /patroni endpoint (node-specific, may have members if called on leader)
    logger.info(f"[GET_MEMBERS] Attempting to get cluster members from /patroni endpoint on {node_identifier}")
    try:
        status = _get_cluster_status(node)
        logger.info(f"[GET_MEMBERS] Patroni endpoint response type: {type(status)}, keys: {list(status.keys()) if isinstance(status, dict) else 'Not a dict'}")
        
        if isinstance(status, dict) and "members" in status:
            members = status["members"]
            if isinstance(members, list):
                logger.info(f"[GET_MEMBERS] ✓ Successfully retrieved {len(members)} members from /patroni endpoint")
                return members
            else:
                logger.warning(f"[GET_MEMBERS] 'members' key exists but is not a list: {type(members)}")
        else:
            logger.warning(f"[GET_MEMBERS] Patroni endpoint response does not contain 'members' key. Response structure: {list(status.keys()) if isinstance(status, dict) else 'Not a dict'}")
    except Exception as e:
        logger.warning(f"[GET_MEMBERS] Failed to get members from /patroni endpoint: {e}", exc_info=True)
    
    # If both fail, raise exception with detailed diagnostics
    error_msg = (
        f"Could not retrieve cluster members from either /cluster or /patroni endpoints on {node_identifier}:{port}.\n"
        f"Node connectivity check: {'PASSED' if is_reachable else 'FAILED'}\n\n"
        f"This usually means:\n"
        f"1. Patroni REST API is not accessible at {node_ip}:{port}\n"
        f"2. Patroni service is not running on this node\n"
        f"3. Patroni cluster is not properly configured\n"
        f"4. Network connectivity issues between backend and Patroni\n\n"
        f"Diagnostic steps:\n"
        f"1. Check if node is online: ssh {node_ip} 'uptime'\n"
        f"2. Check Patroni service: ssh {node_ip} 'systemctl status patroni'\n"
        f"3. Check if port is listening: ssh {node_ip} 'netstat -tpln | grep {port}'\n"
        f"4. Test API manually: curl http://{node_ip}:{port}/health\n"
        f"5. Check Patroni logs: ssh {node_ip} 'journalctl -u patroni -n 50'\n\n"
        f"Note: If this node is offline, try using a different node for Patroni API calls."
    )
    logger.error(f"[GET_MEMBERS] ✗ {error_msg}")
    raise Exception(error_msg)


def _find_primary_node(members: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Find primary/leader node from Patroni members list."""
    for member in members:
        role = member.get("role", "").lower()
        if role in ("leader", "primary", "master"):
            return member
    return None


def _find_replica_nodes(members: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Find all replica/standby nodes from Patroni members list."""
    replicas = []
    for member in members:
        role = member.get("role", "").lower()
        if role in ("replica", "standby", "secondary", "follower"):
            replicas.append(member)
    return replicas


def _check_replica_health(api_node: Node, replica_member: Dict[str, Any]) -> Dict[str, Any]:
    """
    Check if a replica is healthy and suitable for failover.
    Returns dict with 'healthy' (bool) and 'reason' (str) if not healthy.
    
    Args:
        api_node: Node to use for API calls (usually primary)
        replica_member: Member dict from Patroni cluster members list
    """
    replica_name = replica_member.get("name")
    replica_state = replica_member.get("state", "").lower()
    replica_lag = replica_member.get("lag", 0)
    
    # Check if replica is in running state
    if replica_state not in ("running", "streaming"):
        return {
            "healthy": False,
            "reason": f"Replica {replica_name} is not in running state (current state: {replica_state})"
        }
    
    # Check replication lag (if available in member data)
    # Lag is typically in WAL bytes, but Patroni may also provide lag in seconds
    if replica_lag:
        if isinstance(replica_lag, (int, float)):
            # If lag is very large (likely in bytes), check if it's reasonable
            # For WAL lag, 1GB = ~1,073,741,824 bytes
            # For time lag, typically in seconds
            if replica_lag > 1000000000:  # More than 1GB WAL lag
                return {
                    "healthy": False,
                    "reason": f"Replica {replica_name} has very high WAL lag: {replica_lag / 1024 / 1024:.2f} MB"
                }
            elif isinstance(replica_lag, float) and replica_lag > 100:  # More than 100 seconds time lag
                return {
                    "healthy": False,
                    "reason": f"Replica {replica_name} has high replication lag: {replica_lag:.2f}s (max allowed: 100s)"
                }
    
    # Additional checks from member data
    # Check if replica has valid timeline
    timeline = replica_member.get("timeline")
    if timeline is None:
        logger.warning(f"Replica {replica_name} does not have timeline information")
    
    # Check if replica is in sync (if sync_state is available)
    sync_state = replica_member.get("sync_state", "").lower()
    if sync_state and sync_state not in ("sync", "async", "potential"):
        logger.warning(f"Replica {replica_name} has unusual sync_state: {sync_state}")
    
    return {"healthy": True, "reason": None}


def _find_node_by_name(members: List[Dict[str, Any]], node_name: str) -> Optional[Dict[str, Any]]:
    """
    Find a member by name in Patroni members list.
    
    Patroni member names can be in formats:
    - "hostname" 
    - "ip-port" (e.g., "10.10.0.210-5432")
    - "hostname:port"
    
    This function tries multiple matching strategies:
    1. Exact name match
    2. Match by IP (extract IP from name if it contains port)
    3. Match by hostname
    """
    if not node_name:
        return None
    
    node_name_lower = node_name.lower()
    
    for member in members:
        member_name = member.get("name", "")
        member_host = member.get("host", "")
        
        # Strategy 1: Exact name match
        if member_name.lower() == node_name_lower:
            return member
        
        # Strategy 2: Match by IP
        # Extract IP from member name (format: "ip-port" or "ip:port")
        member_ip = None
        if "-" in member_name:
            # Format: "10.10.0.210-5432"
            member_ip = member_name.split("-")[0]
        elif ":" in member_name:
            # Format: "10.10.0.210:5432"
            member_ip = member_name.split(":")[0]
        else:
            member_ip = member_name
        
        # Also check member.host field
        if member_host:
            if ":" in member_host:
                host_ip = member_host.split(":")[0]
            else:
                host_ip = member_host
            if host_ip == node_name or host_ip == node_name_lower:
                return member
        
        # Match node_name against extracted IP
        if member_ip and (member_ip == node_name or member_ip == node_name_lower):
            return member
        
        # Strategy 3: Match by hostname (if node_name is a hostname)
        # This is a simple check - if node_name doesn't look like an IP, try hostname match
        if not node_name.replace(".", "").replace("-", "").isdigit():
            # node_name might be a hostname
            if member_name.lower().startswith(node_name_lower) or node_name_lower in member_name.lower():
                return member
    
    return None


def _wait_for_role_change(
    node: Node, expected_role: str, timeout: int = FAILOVER_TIMEOUT, check_interval: int = 5
) -> bool:
    """
    Wait for a node to change to expected role.
    
    Args:
        node: Node to check
        expected_role: Expected role (primary, replica, etc.)
        timeout: Maximum time to wait in seconds
        check_interval: Time between checks in seconds
    
    Returns:
        True if role changed, False if timeout
    """
    start_time = time.time()
    expected_role_lower = expected_role.lower()
    
    while time.time() - start_time < timeout:
        try:
            status = _get_cluster_status(node)
            current_role = status.get("role", "").lower()
            
            if current_role == expected_role_lower:
                logger.info(f"Node {node.ip} role changed to {expected_role}")
                return True
            
            logger.debug(f"Node {node.ip} current role: {current_role}, waiting for {expected_role}")
            time.sleep(check_interval)
        except Exception as e:
            logger.warning(f"Error checking node role: {e}")
            time.sleep(check_interval)
    
    logger.warning(f"Timeout waiting for node {node.ip} to change to {expected_role}")
    return False


def _wait_for_replica_healthy_state(
    api_node: Node, replica_name: str, timeout: int = 120, check_interval: int = 5
) -> Dict[str, Any]:
    """
    Wait for a replica to reach a healthy state (running or streaming).
    
    Args:
        api_node: Node to use for API calls (usually primary)
        replica_name: Name of the replica node to check
        timeout: Maximum time to wait in seconds (default: 120s = 2 minutes)
        check_interval: Time between checks in seconds (default: 5s)
    
    Returns:
        Dict with replica member info if healthy, or None if timeout
    
    Raises:
        ValueError: If replica is not found or timeout is reached
    """
    start_time = time.time()
    logger.info(f"Waiting for replica '{replica_name}' to reach healthy state (timeout: {timeout}s)...")
    
    while time.time() - start_time < timeout:
        try:
            members = _get_cluster_members(api_node)
            replica_member = _find_node_by_name(members, replica_name)
            
            if not replica_member:
                # Try alternative matching
                for member in members:
                    if (member.get("host") == replica_name or 
                        member.get("name", "").endswith(replica_name)):
                        replica_member = member
                        break
            
            if replica_member:
                replica_state = replica_member.get("state", "").lower()
                replica_role = replica_member.get("role", "").lower()
                
                logger.debug(f"Replica '{replica_name}' state: {replica_state}, role: {replica_role}")
                
                if replica_state in ("running", "streaming"):
                    logger.info(f"✓ Replica '{replica_name}' reached healthy state: {replica_state}")
                    return replica_member
                elif replica_state in ("stopped", "failed", "crashed"):
                    # Don't wait if replica is in a failed state
                    raise ValueError(
                        f"Replica '{replica_name}' is in failed state: {replica_state}. "
                        f"Cannot proceed with promotion."
                    )
                else:
                    elapsed = int(time.time() - start_time)
                    logger.info(
                        f"Replica '{replica_name}' state: {replica_state} "
                        f"(waiting for 'running' or 'streaming', elapsed: {elapsed}s)"
                    )
            else:
                logger.warning(f"Replica '{replica_name}' not found in cluster members, retrying...")
            
            time.sleep(check_interval)
        except Exception as e:
            logger.warning(f"Error checking replica state: {e}")
            time.sleep(check_interval)
    
    elapsed = int(time.time() - start_time)
    current_state = replica_member.get('state', 'unknown') if 'replica_member' in locals() else 'not found'
    current_role = replica_member.get('role', 'unknown') if 'replica_member' in locals() else 'not found'
    
    detailed_error = (
        f"Timeout waiting for replica '{replica_name}' to reach healthy state. "
        f"Waited {elapsed}s, but replica did not reach 'running' or 'streaming' state.\n\n"
        f"Current state: {current_state}\n"
        f"Current role: {current_role}\n\n"
        f"Possible causes:\n"
        f"1. Replica is still starting up (PostgreSQL service may be initializing)\n"
        f"2. Replica is not properly connected to primary (check replication connection)\n"
        f"3. Network issues between primary and replica\n"
        f"4. PostgreSQL service on replica is not running or crashed\n"
        f"5. Replication slot is missing or misconfigured\n\n"
        f"Troubleshooting steps:\n"
        f"- Check replica PostgreSQL service: systemctl status postgresql\n"
        f"- Check replica logs: journalctl -u postgresql -n 100\n"
        f"- Check replication status on primary: SELECT * FROM pg_stat_replication WHERE client_addr = '{replica_name}';\n"
        f"- Check Patroni status: curl http://{replica_name}:8008/patroni\n"
        f"- Verify network connectivity between primary and replica\n"
        f"- Check if replication slot exists: SELECT * FROM pg_replication_slots;\n\n"
        f"Please ensure the replica is fully started and streaming before attempting failover again."
    )
    raise ValueError(detailed_error)


def _update_node_role_in_db(db: Session, node: Node, new_role: str, cluster: Cluster, commit: bool = False) -> None:
    """Update node role in database after failover/promotion."""
    old_role = node.role
    
def _promote_mysql_via_orchestrator(
    db: Session,
    job: Job,
    cluster: Cluster,
    replica_node_id: str,
    force: bool,
    skip_health_check: bool,
) -> Dict[str, Any]:
    """
    Promote a MySQL replica via Orchestrator graceful-master-takeover API.
    Falls back to classic STOP SLAVE promotion if Orchestrator is unreachable and force=True.
    """
    logger.info(f"Starting Orchestrator-aware failover for cluster {cluster.id}")
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    if not nodes:
        raise ValueError(f"No nodes found for cluster {cluster.id}")

    replica_node = next((n for n in nodes if str(n.id) == replica_node_id), None)
    if not replica_node:
        raise ValueError(f"Replica node {replica_node_id} not found in cluster")

    primary_node = next((n for n in nodes if n.role in ("primary", "master", "leader")), None)
    payload = job.payload or {}
    metadata = payload.get("metadata", {}) if isinstance(payload.get("metadata"), dict) else {}
    ssh_config = metadata.get("ssh_config")
    if not ssh_config:
        from .node_actions import _resolve_cluster_ssh_config_from_jobs
        try:
            ssh_config = _resolve_cluster_ssh_config_from_jobs(db, cluster)
        except Exception as e:
            raise ValueError(f"SSH configuration not found: {e}")

    cluster_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    node_labels = replica_node.labels if isinstance(replica_node.labels, dict) else {}
    mysql_port = int(
        node_labels.get("port")
        or node_labels.get("server_port")
        or cluster_labels.get("mysql_port")
        or 3306
    )
    orchestrator_port = int(cluster_labels.get("orchestrator_port") or 3000)
    # Prefer running Orchestrator on primary (or first node)
    orch_host_node = primary_node or nodes[0]
    orch_ssh_target = orch_host_node
    candidate_host = replica_node.hostname or replica_node.ip
    if not candidate_host:
        raise ValueError("Replica node has no hostname/IP for Orchestrator takeover")

    ssh_client = None
    try:
        ssh_client = _create_ssh_client(orch_ssh_target, ssh_config)
        # Discover topology first (best-effort), then graceful takeover designating the replica
        discover_cmd = (
            f"curl -sS --max-time 10 "
            f"'http://127.0.0.1:{orchestrator_port}/api/discover/{candidate_host}/{mysql_port}' || true"
        )
        ssh_client.exec_command(discover_cmd)

        takeover_cmd = (
            f"curl -sS --max-time 60 -w '\\nHTTP_CODE:%{{http_code}}' "
            f"'http://127.0.0.1:{orchestrator_port}/api/graceful-master-takeover/"
            f"{candidate_host}/{mysql_port}'"
        )
        stdin, stdout, stderr = ssh_client.exec_command(takeover_cmd)
        out = (stdout.read() or b"").decode("utf-8").strip()
        err = (stderr.read() or b"").decode("utf-8").strip()
        http_code = "000"
        body = out
        if "HTTP_CODE:" in out:
            body, _, code_part = out.rpartition("HTTP_CODE:")
            http_code = code_part.strip()
            body = body.strip()

        logger.info(f"Orchestrator takeover HTTP {http_code}: {body[:500]}")
        if http_code not in ("200", "201") and "Code" not in body and '"Code":"OK"' not in body:
            # Orchestrator JSON success often has "Code":"OK"
            okish = '"Code":"OK"' in body or '"Code": "OK"' in body or body.lower().startswith("ok")
            if not okish:
                if force:
                    logger.warning(
                        "Orchestrator takeover failed; force=True → falling back to classic MySQL promote"
                    )
                    if ssh_client:
                        ssh_client.close()
                    return _promote_mysql_replica(
                        db, job, cluster, replica_node_id, force, skip_health_check
                    )
                raise ValueError(
                    f"Orchestrator graceful-master-takeover failed (HTTP {http_code}): "
                    f"{body[:400] or err or 'empty response'}"
                )

        # Update Monitrix roles/endpoints to match new primary
        for n in nodes:
            if str(n.id) == str(replica_node.id):
                n.role = "primary"
            elif n.role in ("primary", "master", "leader"):
                n.role = "replica"
        endpoints = dict(cluster.endpoints or {}) if isinstance(cluster.endpoints, dict) else {}
        endpoints["read_write"] = f"{replica_node.ip}:{mysql_port}"
        cluster.endpoints = endpoints
        flag_modified(cluster, "endpoints")
        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "cluster_id": str(cluster.id),
            "promoted_node_id": str(replica_node.id),
            "method": "orchestrator_graceful_master_takeover",
            "orchestrator_response": body[:1000],
        }
    finally:
        if ssh_client:
            try:
                ssh_client.close()
            except Exception:
                pass


def _promote_mysql_replica(
    db: Session,
    job: Job,
    cluster: Cluster,
    replica_node_id: str,
    force: bool,
    skip_health_check: bool
) -> Dict[str, Any]:
    """
    Promote a MySQL replica node to primary using MySQL replication commands.
    
    Steps:
    1. Connect to replica node via SSH
    2. Stop replication: STOP SLAVE;
    3. Reset slave: RESET SLAVE ALL;
    4. Reset master: RESET MASTER; (if needed)
    5. Update node roles in database
    6. Update cluster endpoints
    """
    logger.info(f"Starting MySQL replication failover for cluster {cluster.id}")
    
    # Get all nodes
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    if not nodes:
        raise ValueError(f"No nodes found for cluster {cluster.id}")
    
    # Find replica node
    replica_node = next((n for n in nodes if str(n.id) == replica_node_id), None)
    if not replica_node:
        raise ValueError(f"Replica node {replica_node_id} not found in cluster")
    
    # Find primary node
    primary_node = next((n for n in nodes if n.role in ("primary", "master", "leader")), None)
    if not primary_node:
        logger.warning("No primary node found, assuming this is initial promotion")
    
    # Get SSH config from job payload or cluster
    payload = job.payload or {}
    metadata = payload.get("metadata", {})
    ssh_config = metadata.get("ssh_config")
    
    if not ssh_config:
        # Try to get from latest provision job
        from .node_actions import _resolve_cluster_ssh_config_from_jobs
        try:
            ssh_config = _resolve_cluster_ssh_config_from_jobs(db, cluster)
        except Exception as e:
            raise ValueError(f"SSH configuration not found: {e}")
    
    # Get MySQL credentials from Vault first, then labels (lab only)
    cluster_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    node_labels = replica_node.labels if isinstance(replica_node.labels, dict) else {}
    
    mysql_port = int(node_labels.get("port") or node_labels.get("server_port") or cluster_labels.get("mysql_port") or 3306)
    try:
        from ..services.connection_manager import resolve_db_password, password_from_labels, load_cluster_db_secret

        secret = load_cluster_db_secret(cluster) or {}
        mysql_root_password = (
            resolve_db_password(cluster)
            or secret.get("mysql_root_password")
            or password_from_labels(
                cluster_labels,
                "mysql_root_password",
                "mysql_password",
                "db_password",
            )
            or password_from_labels(node_labels, "db_password", "mysql_root_password")
            or "root"
        )
        if secret.get("mysql_replication_password"):
            cluster_labels = dict(cluster_labels)
            cluster_labels.setdefault(
                "mysql_replication_password", secret.get("mysql_replication_password")
            )
    except Exception:
        mysql_root_password = (
            node_labels.get("db_password")
            or cluster_labels.get("mysql_root_password")
            or "root"
        )
    
    logger.info(f"Promoting MySQL replica {replica_node.ip}:{mysql_port} to primary")
    
    try:
        # Connect to replica node via SSH
        ssh_client = _create_ssh_client(replica_node, ssh_config)
        
        # Step 1: Stop replication
        logger.info("Stopping MySQL replication...")
        mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"STOP SLAVE;\""
        stdin, stdout, stderr = ssh_client.exec_command(mysql_cmd)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8').strip()
        error_output = stderr.read().decode('utf-8').strip()
        
        if exit_status != 0 and "Unknown command" not in error_output:
            logger.warning(f"STOP SLAVE command returned exit status {exit_status}: {error_output}")
        
        # Step 2: Reset slave
        logger.info("Resetting MySQL slave...")
        mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"RESET SLAVE ALL;\""
        stdin, stdout, stderr = ssh_client.exec_command(mysql_cmd)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8').strip()
        error_output = stderr.read().decode('utf-8').strip()
        
        if exit_status != 0 and "Unknown command" not in error_output:
            logger.warning(f"RESET SLAVE ALL command returned exit status {exit_status}: {error_output}")
        
        # Step 3: Reset master (prepare for new primary)
        logger.info("Resetting MySQL master...")
        mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"RESET MASTER;\""
        stdin, stdout, stderr = ssh_client.exec_command(mysql_cmd)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8').strip()
        error_output = stderr.read().decode('utf-8').strip()
        
        if exit_status != 0:
            logger.warning(f"RESET MASTER command returned exit status {exit_status}: {error_output}")
        
        # Step 3b: Ensure replication user exists on new primary
        logger.info("Ensuring replication user exists on new primary...")
        mysql_replication_user = cluster_labels.get("mysql_replication_user") or "replicator"
        mysql_replication_password = cluster_labels.get("mysql_replication_password") or mysql_root_password
        
        # Get old primary IP and hostname for replication user creation
        old_primary_ip = primary_node.ip if primary_node else None
        old_primary_hostname = primary_node.hostname if primary_node else None
        
        # Create replication user for '%' (any host)
        create_repl_user_cmd = (
            f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e "
            f"\"DROP USER IF EXISTS '{mysql_replication_user}'@'%'; "
            f"CREATE USER '{mysql_replication_user}'@'%' IDENTIFIED WITH mysql_native_password BY '{mysql_replication_password}'; "
            f"GRANT REPLICATION SLAVE ON *.* TO '{mysql_replication_user}'@'%'; "
            f"FLUSH PRIVILEGES;\""
        )
        stdin, stdout, stderr = ssh_client.exec_command(create_repl_user_cmd)
        exit_status = stdout.channel.recv_exit_status()
        if exit_status != 0:
            error_output = stderr.read().decode('utf-8').strip()
            logger.warning(f"Failed to create replication user '%' on new primary: {error_output}")
        else:
            logger.info(f"Replication user '{mysql_replication_user}'@'%' created/verified on new primary")
        
        # Also create replication user for old primary IP (if available)
        if old_primary_ip:
            create_repl_user_ip_cmd = (
                f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e "
                f"\"DROP USER IF EXISTS '{mysql_replication_user}'@'{old_primary_ip}'; "
                f"CREATE USER '{mysql_replication_user}'@'{old_primary_ip}' IDENTIFIED WITH mysql_native_password BY '{mysql_replication_password}'; "
                f"GRANT REPLICATION SLAVE ON *.* TO '{mysql_replication_user}'@'{old_primary_ip}'; "
                f"FLUSH PRIVILEGES;\""
            )
            stdin, stdout, stderr = ssh_client.exec_command(create_repl_user_ip_cmd)
            exit_status = stdout.channel.recv_exit_status()
            if exit_status != 0:
                error_output = stderr.read().decode('utf-8').strip()
                logger.warning(f"Failed to create replication user for IP {old_primary_ip}: {error_output}")
            else:
                logger.info(f"Replication user '{mysql_replication_user}'@'{old_primary_ip}' created/verified on new primary")
        
        # Also create replication user for old primary hostname (if available and different from IP)
        if old_primary_hostname and old_primary_hostname != old_primary_ip:
            create_repl_user_hostname_cmd = (
                f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e "
                f"\"DROP USER IF EXISTS '{mysql_replication_user}'@'{old_primary_hostname}'; "
                f"CREATE USER '{mysql_replication_user}'@'{old_primary_hostname}' IDENTIFIED WITH mysql_native_password BY '{mysql_replication_password}'; "
                f"GRANT REPLICATION SLAVE ON *.* TO '{mysql_replication_user}'@'{old_primary_hostname}'; "
                f"FLUSH PRIVILEGES;\""
            )
            stdin, stdout, stderr = ssh_client.exec_command(create_repl_user_hostname_cmd)
            exit_status = stdout.channel.recv_exit_status()
            if exit_status != 0:
                error_output = stderr.read().decode('utf-8').strip()
                logger.warning(f"Failed to create replication user for hostname {old_primary_hostname}: {error_output}")
            else:
                logger.info(f"Replication user '{mysql_replication_user}'@'{old_primary_hostname}' created/verified on new primary")
        
        ssh_client.close()
        
        # Step 4: Configure old primary to replicate from new primary (if old primary exists)
        if primary_node:
            logger.info(f"Configuring old primary {primary_node.ip} to replicate from new primary {replica_node.ip}")
            
            # Connect to old primary via SSH
            old_primary_ssh = _create_ssh_client(primary_node, ssh_config)
            
            try:
                # Step 4a: Set old primary as read-only
                logger.info("Setting old primary as read-only...")
                mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"SET GLOBAL read_only = ON;\""
                stdin, stdout, stderr = old_primary_ssh.exec_command(mysql_cmd)
                exit_status = stdout.channel.recv_exit_status()
                if exit_status != 0:
                    logger.warning(f"Failed to set read_only on old primary: {stderr.read().decode('utf-8').strip()}")
                
                # Step 4b: Stop any existing replication on old primary
                logger.info("Stopping existing replication on old primary...")
                mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"STOP SLAVE;\""
                stdin, stdout, stderr = old_primary_ssh.exec_command(mysql_cmd)
                exit_status = stdout.channel.recv_exit_status()
                # Ignore errors if slave is not running
                
                # Step 4c: Reset slave on old primary
                logger.info("Resetting slave on old primary...")
                mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"RESET SLAVE ALL;\""
                stdin, stdout, stderr = old_primary_ssh.exec_command(mysql_cmd)
                exit_status = stdout.channel.recv_exit_status()
                if exit_status != 0:
                    logger.warning(f"RESET SLAVE ALL on old primary returned exit status {exit_status}")
                
                # Step 4d: Configure old primary to replicate from new primary
                logger.info(f"Configuring old primary to replicate from new primary {replica_node.ip}:{mysql_port}...")
                
                # Escape password for MySQL command line (escape single quotes)
                escaped_repl_password = mysql_replication_password.replace("'", "'\"'\"'")
                
                # Use CHANGE MASTER TO with MASTER_AUTO_POSITION=1 for GTID-based replication
                # Build command with proper escaping
                change_master_sql = (
                    f"CHANGE MASTER TO "
                    f"MASTER_HOST='{replica_node.ip}', "
                    f"MASTER_PORT={mysql_port}, "
                    f"MASTER_USER='{mysql_replication_user}', "
                    f"MASTER_PASSWORD='{escaped_repl_password}', "
                    f"MASTER_AUTO_POSITION=1;"
                )
                
                # Use heredoc to avoid shell escaping issues
                mysql_cmd = f"""mysql -u root -p'{mysql_root_password}' -P {mysql_port} <<'EOF'
{change_master_sql}
EOF"""
                
                stdin, stdout, stderr = old_primary_ssh.exec_command(mysql_cmd)
                exit_status = stdout.channel.recv_exit_status()
                output = stdout.read().decode('utf-8').strip()
                error_output = stderr.read().decode('utf-8').strip()
                
                if exit_status != 0:
                    logger.error(f"Failed to configure replication on old primary. Exit: {exit_status}, Error: {error_output}, Output: {output}")
                    raise Exception(f"Failed to configure replication on old primary: {error_output or output}")
                
                logger.info(f"CHANGE MASTER TO executed successfully. Output: {output}")
                
                # Step 4e: Start replication on old primary
                logger.info("Starting replication on old primary...")
                mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"START SLAVE;\""
                stdin, stdout, stderr = old_primary_ssh.exec_command(mysql_cmd)
                exit_status = stdout.channel.recv_exit_status()
                output = stdout.read().decode('utf-8').strip()
                error_output = stderr.read().decode('utf-8').strip()
                
                if exit_status != 0:
                    logger.error(f"START SLAVE on old primary failed. Exit: {exit_status}, Error: {error_output}, Output: {output}")
                    raise Exception(f"Failed to start replication on old primary: {error_output or output}")
                
                logger.info("Replication started successfully on old primary")
                
                # Wait a moment for replication to initialize
                import time
                time.sleep(2)
                
                # Step 4f: Verify replication status
                logger.info("Verifying replication status on old primary...")
                mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"SHOW SLAVE STATUS\\G\""
                stdin, stdout, stderr = old_primary_ssh.exec_command(mysql_cmd)
                exit_status = stdout.channel.recv_exit_status()
                if exit_status == 0:
                    output = stdout.read().decode('utf-8').strip()
                    logger.info(f"Replication status on old primary:\n{output}")
                    
                    # Check if replication is actually running
                    if "Slave_IO_Running: Yes" not in output and "Slave_SQL_Running: Yes" not in output:
                        logger.warning("Replication may not be running properly. Slave_IO_Running or Slave_SQL_Running is not Yes")
                        # Try to get error details
                        mysql_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"SHOW SLAVE STATUS\\G\" | grep -i error"
                        stdin, stdout, stderr = old_primary_ssh.exec_command(mysql_cmd)
                        error_details = stdout.read().decode('utf-8').strip()
                        if error_details:
                            logger.error(f"Replication errors detected: {error_details}")
                else:
                    error_output = stderr.read().decode('utf-8').strip()
                    logger.warning(f"Failed to get replication status: {error_output}")
            
            finally:
                old_primary_ssh.close()
        
        # Step 5: Update node roles in database
        # First, detect actual roles from MySQL replication status
        logger.info("Detecting actual MySQL node roles from replication status...")
        from ..services.mysql_role_detector import detect_mysql_role_from_replication_status
        
        # Detect role for new primary
        detected_new_primary_role = detect_mysql_role_from_replication_status(
            replica_node, cluster, ssh_config, db
        )
        if detected_new_primary_role:
            logger.info(f"Detected role for new primary {replica_node.ip}: {detected_new_primary_role}")
            if detected_new_primary_role != "primary":
                logger.warning(f"Expected 'primary' but detected '{detected_new_primary_role}' for new primary. Forcing to 'primary'.")
                detected_new_primary_role = "primary"
        else:
            logger.warning(f"Could not detect role for new primary {replica_node.ip}, using 'primary'")
            detected_new_primary_role = "primary"
        
        # Detect role for old primary
        detected_old_primary_role = None
        if primary_node:
            detected_old_primary_role = detect_mysql_role_from_replication_status(
                primary_node, cluster, ssh_config, db
            )
            if detected_old_primary_role:
                logger.info(f"Detected role for old primary {primary_node.ip}: {detected_old_primary_role}")
                if detected_old_primary_role != "replica":
                    logger.warning(f"Expected 'replica' but detected '{detected_old_primary_role}' for old primary. Forcing to 'replica'.")
                    detected_old_primary_role = "replica"
            else:
                logger.warning(f"Could not detect role for old primary {primary_node.ip}, using 'replica'")
                detected_old_primary_role = "replica"
        
        # Update node roles based on detected roles
        logger.info("Updating node roles in database based on detected replication status...")
        if primary_node:
            _update_node_role_in_db(db, primary_node, detected_old_primary_role or "replica", cluster)
        _update_node_role_in_db(db, replica_node, detected_new_primary_role, cluster)
        
        # Step 6: Update cluster endpoints
        logger.info("Updating cluster endpoints...")
        if isinstance(cluster.endpoints, dict):
            old_primary_ip = primary_node.ip if primary_node else None
            new_primary_ip = replica_node.ip
            
            # Update read_write endpoint
            if old_primary_ip and cluster.endpoints.get("read_write"):
                old_endpoint = cluster.endpoints.get("read_write")
                if isinstance(old_endpoint, str) and old_primary_ip in old_endpoint:
                    # Replace old primary IP with new primary IP
                    new_endpoint = old_endpoint.replace(old_primary_ip, new_primary_ip)
                    cluster.endpoints["read_write"] = new_endpoint
                elif isinstance(old_endpoint, str):
                    cluster.endpoints["read_write"] = f"{new_primary_ip}:{mysql_port}"
            else:
                cluster.endpoints["read_write"] = f"{new_primary_ip}:{mysql_port}"
            
            # Update read_only endpoints (add old primary to read_only list)
            if old_primary_ip:
                read_only = cluster.endpoints.get("read_only", [])
                if isinstance(read_only, str):
                    read_only = [read_only] if read_only else []
                elif not isinstance(read_only, list):
                    read_only = []
                
                # Remove new primary from read_only if present
                read_only = [ep for ep in read_only if new_primary_ip not in str(ep)]
                
                # Add old primary to read_only
                old_primary_endpoint = f"{old_primary_ip}:{mysql_port}"
                if old_primary_endpoint not in read_only:
                    read_only.append(old_primary_endpoint)
                
                cluster.endpoints["read_only"] = read_only
            
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(cluster, "endpoints")
        
        # Update job status
        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        
        logger.info(f"MySQL failover completed successfully. New primary: {replica_node.ip}, Old primary configured as replica: {primary_node.ip if primary_node else 'N/A'}")
        
        return {
            "status": "succeeded",
            "message": f"MySQL replica {replica_node.ip} promoted to primary successfully. Old primary {primary_node.ip if primary_node else 'N/A'} configured as replica.",
            "old_primary": primary_node.ip if primary_node else None,
            "new_primary": replica_node.ip,
        }
        
    except Exception as e:
        error_msg = str(e)
        logger.error(f"MySQL failover failed: {error_msg}", exc_info=True)
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise Exception(f"MySQL failover failed: {error_msg}")


def _update_node_role_in_db(db: Session, node: Node, new_role: str, cluster: Cluster, commit: bool = True) -> None:
    """Update node role in database"""
    # Ensure we have the latest state
    db.refresh(node)
    
    logger.info(f"Updating node {node.ip} (ID: {node.id}) role from '{node.role}' to '{new_role}'")
    
    node.role = new_role
    node.updated_at = datetime.now(timezone.utc)
    
    # Update labels if needed
    labels = node.labels or {}
    if isinstance(labels, dict):
        labels["role"] = new_role
        labels["role_updated_at"] = datetime.now(timezone.utc).isoformat()
        node.labels = labels
    
    # Flush to ensure changes are staged
    db.flush()
    
    if commit:
        db.commit()
        db.refresh(node)
        logger.info(f"Committed and refreshed - Node {node.ip} role is now: {node.role}")
    else:
        logger.info(f"Staged (not committed yet) - Node {node.ip} role will be: {new_role}")


@celery_app.task(bind=True, name="tasks.failover.manual_failover")
def manual_failover(self, job_id: str) -> Dict[str, Any]:
    """
    Execute manual failover operation.
    
    This will trigger Patroni to failover to a replica node.
    If candidate_node_id is provided, that specific replica will be promoted.
    Otherwise, Patroni will choose the best replica automatically.
    """
    db: Session = SessionLocal()
    job: Optional[Job] = None
    
    try:
        job = db.query(Job).filter(Job.id == job_id).one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found")
        
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()
        
        payload = job.payload or {}
        cluster_id = str(job.cluster_id)
        # Support both candidate_node_id (from failover) and replica_node_id (from promote_replica)
        candidate_node_id = payload.get("candidate_node_id") or payload.get("replica_node_id")
        force = payload.get("force", False)
        
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {cluster_id} not found")
        
        logger.info(f"Starting manual failover for cluster {cluster_id}, candidate: {candidate_node_id}")
        
        # Get all nodes for this cluster
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        if not nodes:
            raise ValueError(f"No nodes found for cluster {cluster_id}")
        
        # Check if this is a Redis cluster
        engine_str = str(cluster.engine or "")
        engine_lower = engine_str.lower()
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey" or "redis" in engine_lower
        
        logger.info(f"Cluster engine: {cluster.engine}, engine_lower: {engine_lower}, is_redis: {is_redis}")
        
        if is_redis:
            # Handle Redis failover (does NOT use Patroni)
            logger.info(f"Detected Redis cluster, using Redis failover mechanism (not Patroni)")
            try:
                result = _redis_manual_failover(db, job, cluster, nodes, candidate_node_id, force)
                return result
            except Exception as redis_error:
                logger.error(f"Redis failover failed: {redis_error}", exc_info=True)
                # Re-raise to be handled by outer exception handler
                raise
        
        # PostgreSQL failover (existing logic)
        # Find a node to call Patroni API (prefer primary, but any node works)
        # Try to find a reachable node
        primary_node = next((n for n in nodes if n.role in ("primary", "leader")), None)
        api_node = None
        
        # Try primary node first
        if primary_node:
            is_reachable, _ = _check_node_connectivity(primary_node)
            if is_reachable:
                api_node = primary_node
                logger.info(f"Using primary node {primary_node.ip or primary_node.hostname} for Patroni API")
        
        # If primary is not reachable, try other nodes
        if not api_node:
            logger.warning("Primary node is not reachable, trying other nodes...")
            for node in nodes:
                if node == primary_node:
                    continue
                is_reachable, _ = _check_node_connectivity(node)
                if is_reachable:
                    api_node = node
                    logger.info(f"Using node {node.ip or node.hostname} (role: {node.role}) for Patroni API")
                    break
        
        # If no node is reachable, raise error
        if not api_node:
            node_list = ", ".join([f"{n.ip or n.hostname} ({n.role})" for n in nodes])
            raise Exception(
                f"None of the cluster nodes are reachable for Patroni API calls.\n"
                f"Nodes tried: {node_list}\n\n"
                f"This usually means:\n"
                f"1. All nodes are offline or services are not running\n"
                f"2. Patroni services are not running on any node\n"
                f"3. Network connectivity issues\n\n"
                f"Please check:\n"
                f"- Are any nodes online?\n"
                f"- Are Patroni services running? (check: systemctl status patroni)\n"
                f"- Can you reach nodes from backend? (check: curl http://<node_ip>:8008/health)"
            )
        
        # Get current cluster status
        try:
            cluster_status = _get_cluster_status(api_node)
            members = _get_cluster_members(api_node)
        except Exception as e:
            raise Exception(f"Failed to get cluster status from {api_node.ip or api_node.hostname}: {e}")
        
        # Find current primary
        current_primary = _find_primary_node(members)
        if not current_primary:
            raise Exception("No primary node found in cluster")
        
        # Find candidate replica
        replicas = _find_replica_nodes(members)
        if not replicas:
            raise Exception("No replica nodes available for failover")
        
        candidate_member = None
        candidate_node = None
        
        if candidate_node_id:
            # Find the specific candidate node
            candidate_node = next((n for n in nodes if str(n.id) == candidate_node_id), None)
            if not candidate_node:
                raise ValueError(f"Candidate node {candidate_node_id} not found")
            
            # Find corresponding member in Patroni
            candidate_member = _find_node_by_name(members, candidate_node.hostname or candidate_node.ip)
            if not candidate_member:
                raise ValueError(f"Candidate node {candidate_node_id} not found in Patroni cluster")
            
            candidate_role = candidate_member.get("role", "").lower()
            if candidate_role not in ("replica", "standby"):
                # Get node info for better error message
                node_info = f"{candidate_node.hostname or candidate_node.ip} (ID: {candidate_node_id})"
                current_role = candidate_member.get("role", "unknown")
                
                # Check if it's the current leader
                if candidate_role in ("leader", "primary", "master"):
                    raise ValueError(
                        f"Cannot failover to current leader node. "
                        f"Node {node_info} is currently the {current_role}. "
                        f"Please select a replica node for failover."
                    )
                else:
                    raise ValueError(
                        f"Candidate node {node_info} is not a replica (current role: {current_role}). "
                        f"Only replica or standby nodes can be promoted to primary."
                    )
        else:
            # Find the best healthy replica (prefer first healthy one)
            candidate_member = None
            for replica in replicas:
                health_check = _check_replica_health(api_node, replica)
                if health_check["healthy"]:
                    candidate_member = replica
                    replica_name = replica.get("name")
                    # Try to find corresponding node in DB
                    candidate_node = next(
                        (n for n in nodes if (n.hostname == replica_name or n.ip == replica_name)), None
                    )
                    if candidate_node:
                        break
                    # If we found a healthy replica but no DB node match, use it anyway
                    if candidate_member:
                        break
            
            # If no healthy replica found, use first replica anyway (will fail later with better error)
            if not candidate_member:
                candidate_member = replicas[0] if replicas else None
                if candidate_member:
                    replica_name = candidate_member.get("name")
                    candidate_node = next(
                        (n for n in nodes if (n.hostname == replica_name or n.ip == replica_name)), None
                    )
        
        if not candidate_member:
            raise Exception("Could not determine candidate replica for failover")
        
        candidate_name = candidate_member.get("name")
        old_primary_name = current_primary.get("name")
        
        # Validate candidate replica health before attempting failover
        logger.info(f"Validating candidate replica health: {candidate_name}")
        health_check = _check_replica_health(api_node, candidate_member)
        if not health_check["healthy"]:
            error_msg = (
                f"Candidate replica {candidate_name} is not suitable for failover. "
                f"{health_check['reason']}. "
                f"Please ensure the replica is in running state with low replication lag."
            )
            logger.error(error_msg)
            raise ValueError(error_msg)
        
        # Also check all replicas to provide better error message if needed
        healthy_replicas = []
        for replica in replicas:
            replica_health = _check_replica_health(api_node, replica)
            if replica_health["healthy"]:
                healthy_replicas.append(replica)
        
        if not healthy_replicas:
            error_msg = (
                "No healthy replica nodes available for failover. "
                "All replicas are either not running, have high replication lag, or are in an invalid state. "
                "Please check replica status and ensure at least one replica is healthy before attempting failover."
            )
            logger.error(error_msg)
            raise ValueError(error_msg)
        
        # Verify our candidate is in the healthy list
        candidate_is_healthy = any(
            r.get("name") == candidate_name for r in healthy_replicas
        )
        if not candidate_is_healthy:
            error_msg = (
                f"Selected candidate {candidate_name} is not healthy. "
                f"{health_check['reason']}. "
                f"Available healthy replicas: {[r.get('name') for r in healthy_replicas]}"
            )
            logger.error(error_msg)
            raise ValueError(error_msg)
        
        logger.info(f"✓ Candidate replica {candidate_name} validated as healthy. Proceeding with failover.")
        logger.info(f"Failing over to replica: {candidate_name} (from primary: {old_primary_name})")
        
        # Store old primary name in job payload for rollback capability
        if job:
            job_payload = job.payload or {}
            job_payload["old_primary"] = old_primary_name
            job.payload = job_payload
            db.commit()
        
        # Prepare failover request
        failover_data = {
            "leader": old_primary_name,
            "candidate": candidate_name,
        }
        if force:
            failover_data["force"] = True
        
        # Call Patroni failover API
        # Note: Patroni uses /failover endpoint, not /patroni/failover
        try:
            failover_response = _call_patroni_api(api_node, "/failover", method="POST", data=failover_data)
            logger.info(f"Failover initiated: {failover_response}")
        except Exception as e:
            error_msg = str(e)
            # Provide more helpful error message for 412 errors
            if "412" in error_msg or "no good candidates" in error_msg.lower():
                detailed_error = (
                    f"Patroni rejected failover request: {error_msg}. "
                    f"This usually means the candidate replica is not suitable for promotion. "
                    f"Possible reasons: "
                    f"1. Replica is not in sync with primary "
                    f"2. Replication lag is too high "
                    f"3. Replica is in maintenance mode "
                    f"4. Replica state is not 'running' or 'streaming'. "
                    f"Please check replica status and try again."
                )
                raise Exception(detailed_error)
            raise Exception(f"Failed to trigger failover: {e}")
        
        # Wait for failover to complete
        logger.info("Waiting for failover to complete...")
        if candidate_node:
            success = _wait_for_role_change(candidate_node, "primary", timeout=FAILOVER_TIMEOUT)
        else:
            # If we don't have candidate_node in DB, just wait a bit
            time.sleep(10)
            success = True
        
        # Update node roles in database
        # Get updated cluster status
        try:
            updated_status = _get_cluster_status(api_node)
            updated_members = _get_cluster_members(api_node)
        except Exception as e:
            logger.warning(f"Failed to get updated cluster status: {e}")
            updated_members = members
        
        # Update all node roles based on Patroni status
        for member in updated_members:
            member_name = member.get("name")
            member_role = member.get("role", "").lower()
            
            # Map Patroni roles to our role values
            if member_role in ("leader", "primary", "master"):
                db_role = "primary"
            elif member_role in ("replica", "standby", "secondary", "follower"):
                db_role = "replica"
            else:
                continue
            
            # Find corresponding node in DB
            node = next((n for n in nodes if (n.hostname == member_name or n.ip == member_name)), None)
            if node:
                if node.role != db_role:
                    _update_node_role_in_db(db, node, db_role, cluster)
        
        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        
        return {
            "status": "succeeded",
            "message": f"Failover completed successfully. New primary: {candidate_name}",
            "old_primary": current_primary.get("name"),
            "new_primary": candidate_name,
        }
    
    except Exception as e:
        logger.error(f"Failover failed: {e}", exc_info=True)
        if job:
            job.status = "failed"
            job.completed_at = datetime.now(timezone.utc)
            job.error_message = str(e)
            db.commit()
        raise
    finally:
        db.close()


@celery_app.task(bind=True, name="tasks.failover.promote_replica", max_retries=0)
def promote_replica(self, job_id: str) -> Dict[str, Any]:
    """
    Promote a replica node to primary using Patroni failover API.
    
    Best practice flow:
    1. Validate cluster and node state
    2. Get current cluster status from Patroni
    3. Verify replica is healthy and eligible
    4. Trigger Patroni failover with specific candidate
    5. Wait for role change to complete
    6. Update database with new roles
    7. Verify promotion success
    """
    db: Session = SessionLocal()
    job: Optional[Job] = None
    
    try:
        logger.info(f"=== Starting replica promotion job {job_id} ===")
        
        # Step 1: Load job and validate
        job = db.query(Job).filter(Job.id == job_id).one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found")
        
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()
        logger.info(f"Job {job_id} marked as running")
        
        # Step 2: Extract and validate payload
        payload = job.payload or {}
        cluster_id = str(job.cluster_id)
        replica_node_id = payload.get("replica_node_id")
        force = payload.get("force", False)
        skip_health_check = payload.get("skip_health_check", False)
        
        if not replica_node_id:
            raise ValueError("replica_node_id is required in job payload")
        
        logger.info(f"Promoting replica {replica_node_id} in cluster {cluster_id}")
        
        # Step 3: Load cluster and validate state
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {cluster_id} not found")
        
        if cluster.status in ("deleting", "deleted"):
            raise ValueError(f"Cannot promote replica: cluster is in '{cluster.status}' state")
        
        logger.info(f"Cluster {cluster_id} ({cluster.name}) is in '{cluster.status}' state")
        
        # Step 4: Check cluster engine and route to appropriate failover method
        engine_str = str(cluster.engine or "")
        engine_lower = engine_str.lower()
        is_mysql = engine_lower.startswith("mysql") or "mariadb" in engine_lower or "percona" in engine_lower
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey" or "redis" in engine_lower
        
        logger.info(f"Cluster engine: {cluster.engine}, engine_lower: {engine_lower}, is_mysql: {is_mysql}, is_redis: {is_redis}")
        
        if is_mysql:
            from ..services.engine_support import is_galera_cluster, is_orchestrator_proxysql_cluster

            if is_galera_cluster(cluster):
                raise ValueError(
                    "Galera/wsrep clusters are multi-primary; STOP SLAVE / CHANGE MASTER promotion "
                    "is not supported. Use bootstrap/SST restore or node lifecycle actions instead."
                )
            if is_orchestrator_proxysql_cluster(cluster):
                logger.info(
                    "Detected MySQL Orchestrator+ProxySQL cluster; using Orchestrator graceful takeover"
                )
                return _promote_mysql_via_orchestrator(
                    db, job, cluster, replica_node_id, force, skip_health_check
                )
            # Handle MySQL async replication failover (does NOT use Patroni)
            logger.info(f"Detected MySQL cluster, using MySQL replication failover mechanism (not Patroni)")
            return _promote_mysql_replica(db, job, cluster, replica_node_id, force, skip_health_check)
        elif is_redis:
            # Handle Redis failover (does NOT use Patroni)
            logger.info(f"Detected Redis cluster, using Redis failover mechanism (not Patroni)")
            # Redis failover is handled in manual_failover task
            raise ValueError("Redis failover should use manual_failover task, not promote_replica")
        
        # Step 5: Load all nodes (for PostgreSQL/Patroni)
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        if not nodes:
            raise ValueError(f"No nodes found for cluster {cluster_id}")
        
        logger.info(f"Found {len(nodes)} nodes in cluster")
        
        # Step 6: Find and validate replica node
        replica_node = next((n for n in nodes if str(n.id) == replica_node_id), None)
        if not replica_node:
            raise ValueError(f"Replica node {replica_node_id} not found in cluster")
        
        replica_name = replica_node.hostname or replica_node.ip
        if not replica_name:
            raise ValueError(f"Replica node {replica_node_id} has no hostname or IP")
        
        logger.info(f"Target replica: {replica_name} (ID: {replica_node_id}, Role: {replica_node.role})")
        
        # Step 7: Find a node to call Patroni API (needed for role verification)
        # Step 8: Find a node to call Patroni API (prefer primary, fallback to any node)
        # Try to find a reachable node
        primary_node = next((n for n in nodes if n.role in ("primary", "leader")), None)
        api_node = None
        
        # Try primary node first
        if primary_node:
            is_reachable, _ = _check_node_connectivity(primary_node)
            if is_reachable:
                api_node = primary_node
                logger.info(f"Using primary node {primary_node.ip or primary_node.hostname} for Patroni API")
        
        # If primary is not reachable, try other nodes
        if not api_node:
            logger.warning("Primary node is not reachable, trying other nodes...")
            for node in nodes:
                if node == primary_node:
                    continue
                is_reachable, _ = _check_node_connectivity(node)
                if is_reachable:
                    api_node = node
                    logger.info(f"Using node {node.ip or node.hostname} (role: {node.role}) for Patroni API")
                    break
        
        # If still no node, try any node (last resort)
        if not api_node:
            api_node = primary_node or nodes[0]
            logger.warning(f"Using node {api_node.ip or api_node.hostname} without connectivity check (last resort)")
        
        if not api_node.ip and not api_node.hostname:
            raise ValueError(f"API node {api_node.id} has no IP or hostname")
        
        logger.info(f"Using node {api_node.ip or api_node.hostname} for Patroni API calls")
        
        # Step 6: Verify node is actually a replica
        # Check database role first, but also verify with Patroni if database shows primary
        db_role = replica_node.role
        logger.info(f"[ROLE CHECK] Node {replica_node_id} ({replica_node.ip or replica_node.hostname}) database role: {db_role}")
        
        if db_role not in ("replica", "standby", "secondary"):
            # Database role might be stale, check Patroni directly
            logger.warning(f"[ROLE CHECK] Database shows node {replica_node_id} as {db_role}, checking Patroni for actual role...")
            
            try:
                # Get cluster members from Patroni to verify actual role
                logger.info(f"[ROLE CHECK] Fetching Patroni cluster members from {api_node.ip or api_node.hostname}...")
                members = _get_cluster_members(api_node)
                logger.info(f"[ROLE CHECK] Retrieved {len(members)} members from Patroni")
                
                # Find this node in Patroni members
                node_ip = replica_node.ip
                node_hostname = replica_node.hostname
                
                patroni_member = None
                for member in members:
                    member_host = member.get("host", "")
                    member_name = member.get("name", "")
                    # Extract IP from host if it's in format "ip:port"
                    if ":" in member_host:
                        member_ip = member_host.split(":")[0]
                    else:
                        member_ip = member_host
                    
                    # Also try extracting IP from member name (format: "ip-port")
                    if not member_ip and member_name:
                        if "-" in member_name:
                            member_ip = member_name.split("-")[0]
                        elif ":" in member_name:
                            member_ip = member_name.split(":")[0]
                    
                    if (node_ip and member_ip == node_ip) or \
                       (node_hostname and member_name and (node_hostname in member_name or member_name in node_hostname)):
                        patroni_member = member
                        break
                
                if patroni_member:
                    patroni_role = patroni_member.get("role", "").lower()
                    logger.info(f"[ROLE CHECK] Patroni shows node {replica_node_id} ({node_ip or node_hostname}) as {patroni_role}")
                    logger.info(f"[ROLE CHECK] Member details: name={patroni_member.get('name')}, host={patroni_member.get('host')}, role={patroni_role}")
                    
                    if patroni_role in ("replica", "standby", "secondary", "follower"):
                        # Patroni confirms it's a replica, proceed despite database showing wrong role
                        logger.info(f"[ROLE CHECK] ✓ Patroni confirms replica role - proceeding with promotion (database shows stale role: {db_role})")
                        # Update database role to match Patroni
                        logger.info(f"[ROLE CHECK] Updating database role from {db_role} to replica to match Patroni")
                        _update_node_role_in_db(db, replica_node, "replica", cluster)
                        logger.info(f"[ROLE CHECK] Database role updated successfully")
                    else:
                        # Patroni also says it's not a replica
                        error_msg = (
                            f"Node {replica_node_id} ({node_ip or node_hostname}) is not a replica. "
                            f"Database role: {db_role}, Patroni role: {patroni_role}. "
                            f"Only replica nodes can be promoted to primary."
                        )
                        logger.error(f"[ROLE CHECK] ✗ {error_msg}")
                        raise ValueError(error_msg)
                else:
                    logger.warning(f"Could not find node {replica_node_id} ({node_ip or node_hostname}) in Patroni members")
                    raise ValueError(
                        f"Node {replica_node_id} ({node_ip or node_hostname}) is not a replica. "
                        f"Current database role: {db_role}. "
                        f"Could not verify role with Patroni (node not found in cluster members). "
                        f"Available Patroni members: {[m.get('name') for m in members]}"
                    )
            except ValueError as ve:
                # Re-raise ValueError as-is (already has detailed message)
                logger.error(f"Validation failed: {ve}")
                raise
            except Exception as e:
                logger.error(f"Exception while checking Patroni role: {e}", exc_info=True)
                # If we can't verify with Patroni, we should still fail but with a clear message
                raise ValueError(
                    f"Node {replica_node_id} ({replica_node.ip or replica_node.hostname}) is not a replica according to database. "
                    f"Current database role: {db_role}. "
                    f"Attempted to verify with Patroni but encountered error: {str(e)}. "
                    f"Please ensure Patroni is accessible and the cluster is properly configured."
                )
        
        # Step 8: Get current cluster status from Patroni
        logger.info(f"Fetching current cluster status from Patroni (using API node: {api_node.ip or api_node.hostname})...")
        try:
            # Get cluster members first (this will try /cluster endpoint)
            logger.info(f"Calling _get_cluster_members on {api_node.ip or api_node.hostname}")
            members = _get_cluster_members(api_node)
            logger.info(f"Found {len(members)} members in Patroni cluster")
            
            if not members:
                # This should not happen if _get_cluster_members is working correctly
                # It should raise exception instead of returning empty list
                logger.error(f"CRITICAL: _get_cluster_members returned empty list! This should not happen.")
                logger.error(f"Attempting to diagnose the issue...")
                
                # Try to get more info
                try:
                    cluster_status = _get_cluster_status(api_node)
                    logger.error(f"Patroni /patroni endpoint response keys: {list(cluster_status.keys())}")
                    logger.error(f"Full response: {cluster_status}")
                except Exception as e:
                    logger.error(f"Could not even get /patroni endpoint: {e}")
                
                # Try direct call to /cluster as last resort
                logger.error(f"Attempting direct /cluster API call as fallback...")
                try:
                    direct_cluster = _call_patroni_api(api_node, "/cluster")
                    logger.info(f"[FALLBACK] Direct /cluster call successful, response type: {type(direct_cluster)}")
                    logger.info(f"[FALLBACK] Response keys: {list(direct_cluster.keys()) if isinstance(direct_cluster, dict) else 'Not a dict'}")
                    
                    if isinstance(direct_cluster, dict) and "members" in direct_cluster:
                        members = direct_cluster["members"]
                        if isinstance(members, list) and len(members) > 0:
                            logger.info(f"[FALLBACK] ✓ Direct call found {len(members)} members! Using these members.")
                            logger.info(f"[FALLBACK] Member details: {[{'name': m.get('name'), 'host': m.get('host'), 'role': m.get('role')} for m in members]}")
                        else:
                            logger.error(f"[FALLBACK] Direct call returned members but it's empty or not a list: {type(members)}, length: {len(members) if isinstance(members, list) else 'N/A'}")
                            raise Exception("Direct /cluster call did not return valid members list")
                    else:
                        logger.error(f"[FALLBACK] Direct /cluster response does not contain 'members' key")
                        logger.error(f"[FALLBACK] Full response: {direct_cluster}")
                        raise Exception("Direct /cluster call did not return members")
                except Exception as e:
                    logger.error(f"[FALLBACK] Direct /cluster call also failed: {e}", exc_info=True)
                    raise Exception(
                        f"Failed to retrieve cluster members from Patroni after multiple attempts. "
                        f"API node: {api_node.ip or api_node.hostname}, "
                        f"Port: {_get_patroni_rest_port(api_node)}. "
                        f"Both _get_cluster_members() and direct /cluster call failed. "
                        f"Last error: {str(e)}. "
                        f"Please check Patroni REST API accessibility and cluster configuration."
                    )
            
            # Also get cluster status for additional info (optional)
            try:
                cluster_status = _get_cluster_status(api_node)
                logger.info(f"Patroni cluster status keys: {list(cluster_status.keys())}")
            except Exception as e:
                logger.warning(f"Could not get cluster status (non-critical): {e}")
                cluster_status = {}
            
            if members:
                logger.info(f"Patroni members structure (first 2): {members[:2]}")
            else:
                logger.warning("No members found in Patroni cluster!")
        except Exception as e:
            logger.error(f"Failed to get cluster status from Patroni: {e}", exc_info=True)
            raise Exception(f"Failed to get cluster status from Patroni: {e}")
        
        # Step 8.5: Validate Patroni members list
        if not members:
            # Try to get more diagnostic information
            logger.warning("Patroni returned empty members list. Checking cluster status structure...")
            if cluster_status:
                logger.warning(f"Full cluster status: {cluster_status}")
            else:
                logger.warning("Cluster status not available")
            
            # Check if members might be in a different key
            possible_member_keys = ['members', 'cluster', 'cluster_members', 'nodes']
            for key in possible_member_keys:
                if key in cluster_status:
                    logger.info(f"Found key '{key}' in cluster status: {cluster_status[key]}")
            
            raise ValueError(
                f"Patroni cluster returned empty members list. "
                f"This usually means:\n"
                f"1. Patroni is not running or not accessible on {api_node.ip or api_node.hostname}:{_get_patroni_rest_port(api_node)}\n"
                f"2. Patroni cluster is not properly configured\n"
                f"3. Network connectivity issues between backend and Patroni\n"
                f"Please check Patroni status and ensure the cluster is properly configured."
            )
        
        # Step 9: Find replica in Patroni members
        logger.info(f"[FIND_REPLICA] Searching for replica node '{replica_name}' (IP: {replica_node.ip}) in {len(members)} Patroni members")
        logger.info(f"[FIND_REPLICA] Available members: {[{'name': m.get('name'), 'host': m.get('host'), 'role': m.get('role')} for m in members]}")
        
        replica_member = _find_node_by_name(members, replica_name)
        if not replica_member:
            # Try alternative matching by IP
            logger.info(f"[FIND_REPLICA] Not found by name '{replica_name}', trying to match by IP: {replica_node.ip}")
            replica_member = _find_node_by_name(members, replica_node.ip)
            if not replica_member:
                # Try matching by host part of member name
                logger.info(f"[FIND_REPLICA] Not found by IP, trying manual matching...")
                for member in members:
                    member_name = member.get("name", "")
                    member_host = member.get("host", "")
                    # Extract IP from host if it's in format "ip:port"
                    if ":" in member_host:
                        member_ip = member_host.split(":")[0]
                    else:
                        member_ip = member_host
                    
                    # Also extract IP from member name (format: "ip-port")
                    if not member_ip and member_name:
                        if "-" in member_name:
                            member_ip = member_name.split("-")[0]
                        elif ":" in member_name:
                            member_ip = member_name.split(":")[0]
                    
                    logger.debug(f"[FIND_REPLICA] Comparing: node_ip={replica_node.ip}, member_ip={member_ip}, member_name={member_name}, member_host={member_host}")
                    
                    if (replica_node.ip and member_ip == replica_node.ip) or \
                       (replica_node.hostname and member_name and (replica_node.hostname in member_name or member_name in replica_node.hostname)):
                        logger.info(f"[FIND_REPLICA] ✓ Found match by host/IP: member_name={member_name}, member_host={member_host}, member_ip={member_ip}")
                        replica_member = member
                        break
                
                if not replica_member:
                    available_names = [m.get("name") for m in members]
                    available_hosts = [m.get("host") for m in members]
                    available_roles = [m.get("role") for m in members]
                    error_msg = (
                        f"Replica node '{replica_name}' (IP: {replica_node.ip}, Hostname: {replica_node.hostname}) "
                        f"not found in Patroni cluster. "
                        f"Available member names: {available_names}, "
                        f"Available member hosts: {available_hosts}, "
                        f"Available member roles: {available_roles}. "
                        f"Please ensure the node is properly registered in Patroni cluster."
                    )
                    logger.error(f"[FIND_REPLICA] ✗ {error_msg}")
                    raise ValueError(error_msg)
        
        replica_patroni_role = replica_member.get("role", "").lower()
        replica_patroni_state = replica_member.get("state", "").lower()
        
        logger.info(f"Found replica in Patroni: name={replica_member.get('name')}, "
                   f"role={replica_patroni_role}, state={replica_patroni_state}")
        
        # Step 10: Validate replica is eligible for promotion
        if replica_patroni_role not in ("replica", "standby", "secondary", "follower"):
            raise ValueError(
                f"Replica node '{replica_name}' is not in replica role in Patroni "
                f"(current role: {replica_patroni_role})"
            )
        
        # Step 10.5: Wait for replica to reach healthy state if it's not ready yet
        if replica_patroni_state not in ("running", "streaming"):
            if skip_health_check:
                logger.warning(
                    f"⚠️  SKIPPING HEALTH CHECK: Replica state is '{replica_patroni_state}', "
                    f"but skip_health_check is enabled. Proceeding with failover anyway."
                )
            elif force:
                logger.warning(
                    f"⚠️  FORCE MODE: Replica state is '{replica_patroni_state}', "
                    f"but force is enabled. Will wait with extended timeout."
                )
                try:
                    # Wait up to 5 minutes for replica to become healthy when force is enabled
                    replica_member = _wait_for_replica_healthy_state(
                        api_node, replica_name, timeout=300, check_interval=5
                    )
                    replica_patroni_state = replica_member.get("state", "").lower()
                    logger.info(f"✓ Replica reached healthy state: {replica_patroni_state}")
                except ValueError as ve:
                    logger.warning(
                        f"⚠️  Replica did not reach healthy state, but force mode is enabled. "
                        f"Proceeding anyway. Error: {str(ve)}"
                    )
                    # In force mode, continue even if replica is not healthy
                    # Patroni will handle the promotion
            else:
                logger.info(
                    f"Replica state is '{replica_patroni_state}', waiting for it to reach healthy state "
                    f"('running' or 'streaming')..."
                )
                try:
                    # Wait up to 2 minutes for replica to become healthy
                    replica_member = _wait_for_replica_healthy_state(
                        api_node, replica_name, timeout=120, check_interval=5
                    )
                    replica_patroni_state = replica_member.get("state", "").lower()
                    logger.info(f"✓ Replica reached healthy state: {replica_patroni_state}")
                except ValueError as ve:
                    # Re-raise with more context
                    raise ValueError(
                        f"Replica node '{replica_name}' is not ready for promotion. "
                        f"Initial state: {replica_patroni_state}. "
                        f"{str(ve)}\n\n"
                        f"TIP: If you need to force failover despite replica state, use 'force=true' parameter."
                    )
        
        # Check replica lag if available
        replica_lag = replica_member.get("lag", 0)
        if isinstance(replica_lag, (int, float)) and replica_lag > 0:
            logger.info(f"Replica lag: {replica_lag}")
            # Warn if lag is very high (but don't block, let Patroni decide)
            if replica_lag > 1000000:  # > 1MB lag
                logger.warning(f"Replica has high lag ({replica_lag}), promotion may be risky")
        
        # Step 11: Find current primary
        current_primary = _find_primary_node(members)
        if not current_primary:
            raise Exception("No primary node found in Patroni cluster")
        
        current_primary_name = current_primary.get("name")
        logger.info(f"Current primary: {current_primary_name}")
        
        # Step 12: Store old primary name in job payload for rollback capability
        old_primary_name = current_primary_name
        if job:
            job_payload = job.payload or {}
            job_payload["old_primary"] = old_primary_name
            job.payload = job_payload
            db.commit()
            logger.info(f"Stored old primary '{old_primary_name}' in job payload for rollback")
        
        # Step 13: Prepare failover request
        failover_data = {
            "leader": old_primary_name,
            "candidate": replica_member.get("name"),  # Use Patroni member name
        }
        
        logger.info(f"Preparing failover request: {failover_data}")
        
        # Step 14: Call Patroni failover API
        # Note: Patroni uses /failover endpoint, not /patroni/failover
        logger.info("Calling Patroni failover API...")
        try:
            failover_response = _call_patroni_api(api_node, "/failover", method="POST", data=failover_data)
            logger.info(f"Patroni failover API response: {failover_response}")
            
            # Patroni may return a string response like "Successfully switched over to ..."
            # or a dict with error/success info
            if isinstance(failover_response, str):
                logger.info(f"Patroni failover response (string): {failover_response}")
            elif isinstance(failover_response, dict):
                if failover_response.get("error"):
                    raise Exception(f"Patroni API returned error: {failover_response.get('error')}")
                logger.info(f"Patroni failover response (dict): {failover_response}")
        except Exception as e:
            error_msg = str(e)
            logger.error(f"Failed to trigger Patroni failover: {error_msg}")
            
            # Provide more helpful error message for 412 errors (no good candidates)
            if "412" in error_msg or "no good candidates" in error_msg.lower() or "switchover is not possible" in error_msg.lower():
                detailed_error = (
                    f"Patroni rejected switchover request: {error_msg}\n\n"
                    f"This usually means the replica is not eligible for promotion. Possible reasons:\n"
                    f"1. Replica is not in sync with primary (check replication lag)\n"
                    f"2. Replication lag is too high (Patroni requires low lag for safe switchover)\n"
                    f"3. Replica is in maintenance mode or paused\n"
                    f"4. Replica state is not 'running' or 'streaming'\n"
                    f"5. Replica is not properly connected to primary\n"
                    f"6. Synchronous replication is enabled and replica is not in sync group\n\n"
                    f"Please check:\n"
                    f"- Replica replication status: SELECT * FROM pg_stat_replication;\n"
                    f"- Replication lag: Check pg_stat_replication.lag columns\n"
                    f"- Patroni member status: Check Patroni /cluster endpoint\n"
                    f"- Replica logs for any errors or warnings"
                )
                raise Exception(detailed_error)
            
            raise Exception(f"Failed to trigger promotion via Patroni API: {error_msg}")
        
        # Step 14: Wait for promotion to complete
        logger.info(f"Waiting for replica '{replica_name}' to be promoted to primary (timeout: {FAILOVER_TIMEOUT}s)...")
        success = _wait_for_role_change(replica_node, "primary", timeout=FAILOVER_TIMEOUT)
        
        if not success:
            logger.warning("Timeout waiting for role change, but checking final state...")
            # Check one more time
            try:
                final_status = _get_cluster_status(replica_node)
                final_role = final_status.get("role", "").lower()
                if final_role in ("leader", "primary", "master"):
                    logger.info(f"Promotion completed (final check: role={final_role})")
                    success = True
                else:
                    logger.warning(f"Promotion may not have completed (final role: {final_role})")
            except Exception as e:
                logger.warning(f"Could not verify final state: {e}")
        
        # Step 15: Update node roles in database
        logger.info("Updating node roles in database...")
        try:
            updated_status = _get_cluster_status(api_node)
            updated_members = _get_cluster_members(api_node)
            logger.info(f"Retrieved updated cluster status with {len(updated_members)} members")
        except Exception as e:
            logger.warning(f"Failed to get updated cluster status: {e}, using previous members")
            updated_members = members
        
        # Update all node roles based on Patroni status
        role_updates = 0
        for member in updated_members:
            member_name = member.get("name", "")
            member_host = member.get("host", "")
            member_role = member.get("role", "").lower()
            
            # Map Patroni roles to database roles
            if member_role in ("leader", "primary", "master"):
                db_role = "primary"
            elif member_role in ("replica", "standby", "secondary", "follower"):
                db_role = "replica"
            else:
                continue
            
            # Extract IP from host if it's in format "ip:port"
            member_ip = None
            if member_host:
                if ":" in member_host:
                    member_ip = member_host.split(":")[0]
                else:
                    member_ip = member_host
            
            # Extract IP from member name if it's in format "ip-port" or "ip:port"
            if not member_ip and member_name:
                if "-" in member_name:
                    member_ip = member_name.split("-")[0]
                elif ":" in member_name:
                    member_ip = member_name.split(":")[0]
            
            # Find corresponding node in database
            # Try multiple matching strategies
            node = None
            for n in nodes:
                # Match by IP (most reliable)
                if member_ip and n.ip and n.ip == member_ip:
                    node = n
                    break
                # Match by hostname
                if member_name and n.hostname and n.hostname == member_name:
                    node = n
                    break
                # Match by IP in hostname field
                if member_ip and n.hostname and n.hostname == member_ip:
                    node = n
                    break
                # Match by name containing IP
                if member_ip and n.ip and member_ip in n.ip:
                    node = n
                    break
            
            if node:
                if node.role != db_role:
                    logger.info(f"Updating node {node.id} ({node.ip or node.hostname}) role: {node.role} -> {db_role} (Patroni: {member_role})")
                    _update_node_role_in_db(db, node, db_role, cluster)
                    role_updates += 1
                else:
                    logger.debug(f"Node {node.id} ({node.ip or node.hostname}) role already correct: {db_role}")
            else:
                logger.warning(f"Could not find database node for Patroni member: name={member_name}, host={member_host}, role={member_role}")
        
        logger.info(f"Updated {role_updates} node role(s) in database")
        
        # Step 16: Mark job as succeeded
        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        
        result = {
            "status": "succeeded",
            "message": f"Replica {replica_name} promoted to primary successfully",
            "old_primary": current_primary_name,
            "new_primary": replica_member.get("name"),
            "role_updates": role_updates,
        }
        
        logger.info(f"=== Promotion job {job_id} completed successfully ===")
        return result
    
    except Exception as e:
        error_msg = str(e)
        logger.error(f"=== Promotion job {job_id} failed: {error_msg} ===", exc_info=True)
        
        if job:
            job.status = "failed"
            job.completed_at = datetime.now(timezone.utc)
            job.error_message = error_msg
            db.commit()
        
        raise
    finally:
        db.close()


def _redis_manual_failover(
    db: Session,
    job: Job,
    cluster: Cluster,
    nodes: List[Node],
    candidate_node_id: Optional[str],
    force: bool
) -> Dict[str, Any]:
    """
    Execute manual failover for Redis clusters (Master-Slave replication).
    
    Redis failover mechanism:
    1. Connect to candidate replica via SSH
    2. Execute SLAVEOF NO ONE to promote replica to master
    3. Optionally configure old master to replicate from new master
    4. Update node roles in database
    
    Note: Redis does NOT use Patroni. This uses direct Redis commands via SSH.
    """
    logger.info(f"Starting Redis manual failover for cluster {cluster.id}")
    
    topology = (cluster.topology or "").lower()
    
    # Always have labels dict available (needed later for sentinel topology)
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    
    # Get SSH config from multiple sources (same as other operations)
    # Priority: 1) Job payload, 2) Cluster labels, 3) Latest provision job
    ssh_config: Optional[Dict[str, Any]] = None
    
    # Try from current job payload first (may have been passed in)
    job_payload = job.payload if job and job.payload else {}
    if job_payload:
        ssh_config = job_payload.get("ssh_config")
        if ssh_config:
            logger.info(f"Found SSH config in job payload: user={ssh_config.get('user') if isinstance(ssh_config, dict) else 'N/A'}")
    
    # Try from cluster labels
    if not ssh_config:
        ssh_config = labels.get("ssh_config", {})
        if ssh_config and isinstance(ssh_config, dict) and ssh_config:
            logger.info(f"Found SSH config in cluster labels: user={ssh_config.get('user')}")
    
    # If not in labels, try to get from latest provision job (this is the most reliable source)
    if not ssh_config:
        logger.info(f"SSH config not found in job payload or labels, trying to get from provision job for cluster {cluster.id}...")
        try:
            provision_job = db.query(Job).filter(
                Job.cluster_id == cluster.id,
                Job.type.in_(["provision_cluster", "provision_redis_cluster", "import_cluster"])
            ).order_by(Job.started_at.desc().nullslast()).first()
            
            if provision_job:
                logger.info(f"Found provision job: {provision_job.id}, type: {provision_job.type}, has payload: {bool(provision_job.payload)}")
                if provision_job.payload:
                    payload = provision_job.payload if isinstance(provision_job.payload, dict) else {}
                    
                    # Try nested ssh_config first (most common format)
                    ssh_config = payload.get("ssh_config")
                    if ssh_config and isinstance(ssh_config, dict) and ssh_config:
                        logger.info(f"Found SSH config in provision job payload (nested): user={ssh_config.get('user')}")
                    else:
                        # Try root-level SSH config fields (alternative format)
                        ssh_user = payload.get("ssh_user") or payload.get("sshUser")
                        ssh_key_path = payload.get("ssh_key_path") or payload.get("sshKeyPath")
                        ssh_password = payload.get("ssh_password") or payload.get("sshPassword")
                        ssh_port = payload.get("ssh_port") or payload.get("sshPort", 22)
                        
                        if ssh_user or ssh_key_path:
                            ssh_config = {
                                "user": ssh_user or "root",
                                "key_path": ssh_key_path,
                                "password": ssh_password,
                                "port": int(ssh_port) if ssh_port else 22,
                            }
                            logger.info(f"Found SSH config in provision job payload (root-level): user={ssh_config.get('user')}")
                else:
                    logger.warning(f"Provision job {provision_job.id} has no payload")
            else:
                logger.warning(f"No provision job found for cluster {cluster.id}")
        except Exception as e:
            logger.error(f"Failed to get SSH config from provision job: {e}", exc_info=True)
    
    # Final validation
    if not ssh_config or not isinstance(ssh_config, dict) or not ssh_config:
        error_msg = (
            f"SSH configuration not found for cluster {cluster.id}. "
            f"Cannot perform Redis failover without SSH access. "
            f"Please ensure the cluster was provisioned with SSH configuration. "
            f"Checked: job payload, cluster labels, and latest provision job."
        )
        logger.error(error_msg)
        raise Exception(error_msg)
    
    logger.info(f"Using SSH config: user={ssh_config.get('user')}, key_path={ssh_config.get('key_path')}, port={ssh_config.get('port', 22)}")
    
    # Get Redis connection info from nodes
    redis_port = 6379
    redis_password = ""
    
    if nodes and hasattr(nodes[0], 'labels') and isinstance(nodes[0].labels, dict):
        raw_port = nodes[0].labels.get("redis_port") or nodes[0].labels.get("port") or 6379
        try:
            redis_port = int(raw_port)
        except (TypeError, ValueError):
            redis_port = 6379
    
    # Prefer centralized password resolution (Vault-aware) when possible
    try:
        from ..routers.clusters import _get_redis_password
        resolved_password = _get_redis_password(cluster, db)
        if resolved_password:
            redis_password = resolved_password
        elif nodes and hasattr(nodes[0], 'labels') and isinstance(nodes[0].labels, dict):
            # Fallback to node label password for backward compatibility
            redis_password = nodes[0].labels.get("redis_password", "") or ""
    except Exception as e:
        logger.warning(f"Failed to resolve Redis password via _get_redis_password: {e}")
        if nodes and hasattr(nodes[0], 'labels') and isinstance(nodes[0].labels, dict):
            redis_password = nodes[0].labels.get("redis_password", "") or ""
    
    # Find current primary/master
    primary_node = next((n for n in nodes if n.role in ("primary", "master", "leader")), None)
    if not primary_node:
        raise Exception("No primary/master node found in cluster")
    
    # Find replica nodes
    replica_nodes = [n for n in nodes if n.role in ("replica", "slave", "secondary")]
    if not replica_nodes:
        raise Exception("No replica nodes available for failover")
    
    # Select candidate replica
    candidate_node = None
    if candidate_node_id:
        candidate_node = next((n for n in replica_nodes if str(n.id) == candidate_node_id), None)
        if not candidate_node:
            raise ValueError(f"Candidate node {candidate_node_id} not found or is not a replica")
    else:
        # Use first available replica
        candidate_node = replica_nodes[0]
    
    logger.info(f"Promoting Redis replica {candidate_node.ip} to master")
    
    # Handle different Redis topologies
    if topology in ["redis-replica", "redis", "redis-replication"]:
        return _redis_replica_failover(
            db, job, cluster, primary_node, candidate_node, 
            redis_port, redis_password, ssh_config
        )
    elif topology in ["redis-sentinel", "sentinel"]:
        return _redis_sentinel_failover(
            db, job, cluster, primary_node, candidate_node,
            redis_port, redis_password, ssh_config, labels
        )
    elif topology in ["redis-cluster", "cluster"]:
        raise Exception("Redis Cluster failover is managed automatically. Manual failover not supported for Redis Cluster topology.")
    else:
        raise Exception(f"Unsupported Redis topology: {topology}")


def _redis_replica_failover(
    db: Session,
    job: Job,
    cluster: Cluster,
    primary_node: Node,
    candidate_node: Node,
    redis_port: int,
    redis_password: str,
    ssh_config: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Promote a Redis replica to master using SLAVEOF NO ONE command.
    This is the standard Redis Master-Slave failover mechanism.
    
    Steps:
    1. Execute SLAVEOF NO ONE on candidate replica to promote it to master
    2. Configure all other replicas (including old primary) to replicate from new master using REPLICAOF
    3. Update database with new roles
    """
    logger.info(f"Promoting Redis replica {candidate_node.ip}:{redis_port} to master")
    
    try:
        # Step 1: Connect to candidate replica via SSH and promote to master
        ssh_client = _create_ssh_client(candidate_node, ssh_config)
        
        # Execute SLAVEOF NO ONE to promote replica to master
        redis_cmd = f"redis-cli -p {redis_port}"
        if redis_password:
            redis_cmd += f" -a {redis_password}"
        redis_cmd += " SLAVEOF NO ONE"
        
        logger.info(f"Step 1: Executing SLAVEOF NO ONE on {candidate_node.ip}: {redis_cmd}")
        stdin, stdout, stderr = ssh_client.exec_command(redis_cmd)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8').strip()
        error_output = stderr.read().decode('utf-8').strip()
        
        ssh_client.close()
        
        if exit_status != 0:
            raise Exception(f"Failed to promote replica with SLAVEOF NO ONE: {error_output or output}")
        
        logger.info(f"SLAVEOF NO ONE executed successfully: {output}")
        
        # Wait a moment for the change to take effect
        time.sleep(2)
        
        # Step 2: Get all replica nodes (including old primary) and configure them to replicate from new master
        all_nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        replica_nodes_to_update = [
            n for n in all_nodes 
            if n.id != candidate_node.id  # Exclude the new master
        ]
        
        logger.info(f"Step 2: Configuring {len(replica_nodes_to_update)} replica(s) to replicate from new master {candidate_node.ip}")
        
        # Use REPLICAOF (modern alias) or SLAVEOF
        for replica_node in replica_nodes_to_update:
            try:
                replica_ssh = _create_ssh_client(replica_node, ssh_config)
                
                # Use REPLICAOF (Redis 5.0+) or fallback to SLAVEOF
                replicate_cmd = f"redis-cli -p {redis_port}"
                if redis_password:
                    replicate_cmd += f" -a {redis_password}"
                # Try REPLICAOF first (modern), fallback to SLAVEOF if needed
                replicate_cmd += f" REPLICAOF {candidate_node.ip} {redis_port}"
                
                logger.info(f"Configuring {replica_node.ip} to replicate from {candidate_node.ip}:{redis_port}")
                stdin, stdout, stderr = replica_ssh.exec_command(replicate_cmd)
                exit_status = stdout.channel.recv_exit_status()
                output = stdout.read().decode('utf-8').strip()
                error_output = stderr.read().decode('utf-8').strip()
                
                if exit_status != 0:
                    # Try SLAVEOF as fallback
                    logger.warning(f"REPLICAOF failed on {replica_node.ip}, trying SLAVEOF...")
                    replicate_cmd_fallback = f"redis-cli -p {redis_port}"
                    if redis_password:
                        replicate_cmd_fallback += f" -a {redis_password}"
                    replicate_cmd_fallback += f" SLAVEOF {candidate_node.ip} {redis_port}"
                    
                    stdin, stdout, stderr = replica_ssh.exec_command(replicate_cmd_fallback)
                    exit_status = stdout.channel.recv_exit_status()
                    output = stdout.read().decode('utf-8').strip()
                    error_output = stderr.read().decode('utf-8').strip()
                
                if exit_status != 0:
                    logger.warning(f"Failed to configure {replica_node.ip} as replica: {error_output or output}")
                else:
                    logger.info(f"Successfully configured {replica_node.ip} as replica: {output}")
                
                replica_ssh.close()
            except Exception as e:
                logger.warning(f"Failed to configure {replica_node.ip} as replica (non-critical): {e}")
        
        # Step 3: Update node roles in database using direct SQL update to ensure persistence
        logger.info("Step 3: Updating node roles in database")
        logger.info(f"Current state - Candidate {candidate_node.ip} (ID: {candidate_node.id}): role={candidate_node.role}")
        logger.info(f"Current state - Old primary {primary_node.ip} (ID: {primary_node.id}): role={primary_node.role}")
        
        # Use direct update via SQLAlchemy update() to ensure changes are persisted
        from sqlalchemy import update as sql_update
        
        # Update candidate to primary
        logger.info(f"Updating candidate {candidate_node.ip} (ID: {candidate_node.id}) role to 'primary'")
        db.execute(
            sql_update(Node)
            .where(Node.id == candidate_node.id)
            .values(role="primary", updated_at=datetime.now(timezone.utc))
        )
        
        # Update old primary to replica
        logger.info(f"Updating old primary {primary_node.ip} (ID: {primary_node.id}) role to 'replica'")
        db.execute(
            sql_update(Node)
            .where(Node.id == primary_node.id)
            .values(role="replica", updated_at=datetime.now(timezone.utc))
        )
        
        # Update any other nodes that might have been primary
        for node in all_nodes:
            if node.id != candidate_node.id and node.role in ("primary", "master", "leader"):
                logger.info(f"Updating additional node {node.ip} (ID: {node.id}) role from '{node.role}' to 'replica'")
                db.execute(
                    sql_update(Node)
                    .where(Node.id == node.id)
                    .values(role="replica", updated_at=datetime.now(timezone.utc))
                )
        
        # Commit all role changes
        db.commit()
        logger.info("Committed all role changes to database")
        
        # Refresh nodes to get updated state
        db.refresh(candidate_node)
        db.refresh(primary_node)
        logger.info(f"✓ After commit - Candidate {candidate_node.ip} role: '{candidate_node.role}', ID: {candidate_node.id}")
        logger.info(f"✓ After commit - Old primary {primary_node.ip} role: '{primary_node.role}', ID: {primary_node.id}")
        
        # Double-check by querying directly from database
        candidate_check = db.query(Node).filter(Node.id == candidate_node.id).first()
        primary_check = db.query(Node).filter(Node.id == primary_node.id).first()
        if candidate_check:
            logger.info(f"✓ Direct query - Candidate {candidate_check.ip} role: '{candidate_check.role}'")
        if primary_check:
            logger.info(f"✓ Direct query - Old primary {primary_check.ip} role: '{primary_check.role}'")
        
        # Step 4: Update cluster endpoints
        cluster.endpoints = {
            "read_write": f"{candidate_node.ip}:{redis_port}",
            "read_only": f"{primary_node.ip}:{redis_port}" if primary_node.id != candidate_node.id else f"{candidate_node.ip}:{redis_port}",
        }
        db.commit()
        
        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        
        logger.info(f"Redis failover completed successfully. New master: {candidate_node.ip}")
        
        return {
            "status": "succeeded",
            "message": f"Redis replica {candidate_node.ip} promoted to master successfully",
            "old_primary": primary_node.ip,
            "new_primary": candidate_node.ip,
            "replicas_updated": len(replica_nodes_to_update),
        }
        
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Redis failover failed: {error_msg}", exc_info=True)
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise Exception(f"Redis failover failed: {error_msg}")


def _redis_sentinel_failover(
    db: Session,
    job: Job,
    cluster: Cluster,
    primary_node: Node,
    candidate_node: Node,
    redis_port: int,
    redis_password: str,
    ssh_config: Dict[str, Any],
    labels: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Trigger Redis failover via Sentinel.
    """
    sentinel_port = labels.get("sentinel_port", 26379)
    master_name = labels.get("sentinel_master_name", "mymaster")
    
    logger.info(
        "Triggering Redis Sentinel failover for master %s (Redis password %s; Sentinel port is not authenticated)",
        master_name,
        "configured" if redis_password else "not configured",
    )
    
    # Find a Sentinel node (any node can be used to connect to Sentinel)
    sentinel_node = primary_node or candidate_node

    def _sentinel_cli(*args: str) -> str:
        # Sentinel has no requirepass. The Redis password is auth-pass for port 6379 only.
        parts = ["redis-cli", "-h", "127.0.0.1", "-p", str(int(sentinel_port))]
        parts.extend(shlex.quote(str(arg)) for arg in args)
        return " ".join(parts)
    
    try:
        # Connect to Sentinel via SSH
        ssh_client = _create_ssh_client(sentinel_node, ssh_config)
        
        sentinel_cmd = _sentinel_cli("SENTINEL", "failover", master_name)
        
        logger.info(f"Executing SENTINEL failover for {master_name} on {sentinel_node.ip}")
        stdin, stdout, stderr = ssh_client.exec_command(sentinel_cmd)
        exit_status = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8').strip()
        error_output = stderr.read().decode('utf-8').strip()
        
        if exit_status != 0:
            ssh_client.close()
            raise Exception(f"Sentinel failover failed: {error_output or output}")
        
        if "OK" not in output.upper():
            ssh_client.close()
            raise Exception(f"Sentinel failover may have failed: {output}")
        
        logger.info(f"Sentinel failover initiated: {output}")
        
        # Wait for failover to complete (Sentinel handles this automatically)
        logger.info("Waiting for Sentinel failover to complete...")
        max_wait = 60  # 60 seconds
        wait_interval = 2
        waited = 0
        
        while waited < max_wait:
            time.sleep(wait_interval)
            waited += wait_interval
            
            check_cmd = _sentinel_cli("SENTINEL", "get-master-addr-by-name", master_name)
            
            stdin, stdout, stderr = ssh_client.exec_command(check_cmd)
            exit_status = stdout.channel.recv_exit_status()
            master_info = stdout.read().decode('utf-8').strip()
            
            if candidate_node.ip in master_info:
                logger.info(f"Failover completed. New master: {master_info}")
                break
            
            logger.debug(f"Waiting for failover... (waited {waited}s, master: {master_info})")
        
        if waited >= max_wait:
            logger.warning("Timeout waiting for Sentinel failover, but continuing...")
        
        ssh_client.close()
        
        # Update node roles in database
        _update_node_role_in_db(db, candidate_node, "primary", cluster, commit=True)
        _update_node_role_in_db(db, primary_node, "replica", cluster, commit=True)
        
        # Keep the Sentinel endpoint. Replace only the Redis read endpoints.
        endpoints = dict(cluster.endpoints) if isinstance(cluster.endpoints, dict) else {}
        endpoints["read_write"] = f"{candidate_node.ip}:{redis_port}"
        read_only = []
        seen = set()
        for node in cluster.nodes or []:
            if not node.ip or node.ip == candidate_node.ip:
                continue
            role = (node.role or "").lower()
            if node.id == primary_node.id or role in ("replica", "slave", "secondary", "standby"):
                endpoint = f"{node.ip}:{redis_port}"
                if endpoint not in seen:
                    seen.add(endpoint)
                    read_only.append(endpoint)
        endpoints["read_only"] = read_only if len(read_only) != 1 else (read_only[0] if read_only else None)
        endpoints["sentinel"] = endpoints.get("sentinel") or f"{sentinel_node.ip}:{sentinel_port}"
        cluster.endpoints = endpoints
        flag_modified(cluster, "endpoints")
        db.commit()
        
        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        
        return {
            "status": "succeeded",
            "message": f"Redis Sentinel failover completed. New master: {candidate_node.ip}",
            "old_primary": primary_node.ip,
            "new_primary": candidate_node.ip,
        }
        
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Redis Sentinel failover failed: {error_msg}", exc_info=True)
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise Exception(f"Redis Sentinel failover failed: {error_msg}")


def _create_ssh_client(node: Node, ssh_config: Dict[str, Any]) -> paramiko.SSHClient:
    """
    Create SSH client connection to a node (direct or via jumphost).
    """
    from ..services.ssh_jumphost import connect_ssh

    hostname = node.ip or node.hostname
    if not hostname:
        raise Exception(f"Node {node.id} has no IP or hostname")

    username = ssh_config.get("user", "root")
    key_path = ssh_config.get("key_path")
    password = ssh_config.get("password")
    port = int(ssh_config.get("port") or 22)

    try:
        client = connect_ssh(
            hostname=hostname,
            port=port,
            username=username,
            key_path=key_path,
            password=password,
            timeout=30,
            ssh_config=ssh_config,
        )
        return client
    except Exception as e:
        raise Exception(f"Failed to connect to {hostname}: {e}")

