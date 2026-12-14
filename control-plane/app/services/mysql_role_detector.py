"""
MySQL Role Detection Service
Detects MySQL node role (primary/replica) from actual MySQL replication status
"""
import logging
from typing import Optional, Dict, Any, Tuple
import pymysql
import paramiko
from ..models import Cluster, Node

logger = logging.getLogger(__name__)


def detect_mysql_role_from_replication_status(
    node: Node,
    cluster: Cluster,
    ssh_config: Optional[Dict[str, Any]] = None,
    db_session: Optional[Any] = None
) -> Optional[str]:
    """
    Detect MySQL node role by checking replication status directly from MySQL.
    
    Returns:
        'primary' if node is a master/primary (has binary logs, no slave status)
        'replica' if node is a slave/replica (has slave status)
        None if cannot determine (error or not MySQL)
    """
    try:
        # Get MySQL credentials
        cluster_labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        node_labels = node.labels if isinstance(node.labels, dict) else {}
        
        mysql_port = int(node_labels.get("port") or node_labels.get("server_port") or cluster_labels.get("mysql_port") or 3306)
        mysql_root_password = node_labels.get("db_password") or cluster_labels.get("mysql_root_password") or cluster_labels.get("mysql_password") or "root"
        
        # Try to connect via SSH first (more reliable)
        if ssh_config and node.ip:
            try:
                return _detect_role_via_ssh(node, mysql_port, mysql_root_password, ssh_config)
            except Exception as e:
                logger.warning(f"Failed to detect role via SSH for {node.ip}: {e}, trying direct connection")
        
        # Fallback to direct MySQL connection
        return _detect_role_via_mysql_connection(node, cluster, mysql_port, mysql_root_password, db_session)
        
    except Exception as e:
        logger.error(f"Error detecting MySQL role for node {node.ip}: {e}", exc_info=True)
        return None


def _detect_role_via_ssh(
    node: Node,
    mysql_port: int,
    mysql_root_password: str,
    ssh_config: Dict[str, Any]
) -> Optional[str]:
    """Detect role via SSH by executing MySQL commands"""
    import paramiko
    
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    
    hostname = node.ip or node.hostname
    if not hostname:
        return None
    
    username = ssh_config.get("user", "root")
    key_path = ssh_config.get("key_path")
    password = ssh_config.get("password")
    port = ssh_config.get("port", 22)
    
    try:
        if key_path:
            client.connect(hostname=hostname, port=port, username=username, key_filename=key_path, timeout=10)
        elif password:
            client.connect(hostname=hostname, port=port, username=username, password=password, timeout=10)
        else:
            return None
        
        # Check if node is a replica (has slave status)
        check_slave_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"SHOW SLAVE STATUS\\G\" 2>/dev/null | grep -c 'Master_Host' || echo '0'"
        stdin, stdout, stderr = client.exec_command(check_slave_cmd)
        exit_status = stdout.channel.recv_exit_status()
        slave_count = stdout.read().decode('utf-8').strip()
        
        if exit_status == 0 and slave_count and slave_count != '0':
            logger.info(f"Node {node.ip} detected as REPLICA (has slave status)")
            return "replica"
        
        # Check if node is a primary (has master status or binary logs)
        check_master_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"SHOW MASTER STATUS\\G\" 2>/dev/null | grep -c 'File' || echo '0'"
        stdin, stdout, stderr = client.exec_command(check_master_cmd)
        exit_status = stdout.channel.recv_exit_status()
        master_count = stdout.read().decode('utf-8').strip()
        
        if exit_status == 0 and master_count and master_count != '0':
            logger.info(f"Node {node.ip} detected as PRIMARY (has master status)")
            return "primary"
        
        # If neither slave nor master status, check read_only variable
        check_readonly_cmd = f"mysql -u root -p'{mysql_root_password}' -P {mysql_port} -e \"SHOW VARIABLES LIKE 'read_only'\\G\" 2>/dev/null | grep Value | awk '{{print $2}}'"
        stdin, stdout, stderr = client.exec_command(check_readonly_cmd)
        exit_status = stdout.channel.recv_exit_status()
        read_only = stdout.read().decode('utf-8').strip().lower()
        
        if exit_status == 0:
            if read_only == 'on' or read_only == '1':
                logger.info(f"Node {node.ip} detected as REPLICA (read_only=ON)")
                return "replica"
            else:
                logger.info(f"Node {node.ip} detected as PRIMARY (read_only=OFF)")
                return "primary"
        
        return None
        
    except Exception as e:
        logger.error(f"SSH connection failed for {node.ip}: {e}")
        return None
    finally:
        client.close()


def _detect_role_via_mysql_connection(
    node: Node,
    cluster: Cluster,
    mysql_port: int,
    mysql_root_password: str,
    db_session: Optional[Any] = None
) -> Optional[str]:
    """Detect role via direct MySQL connection"""
    try:
        from .connection_manager import get_cluster_connection_string
        
        # Get connection string
        conn_string = get_cluster_connection_string(cluster, node, "mysql", db_session)
        if not conn_string:
            return None
        
        from urllib.parse import urlparse
        parsed = urlparse(conn_string)
        
        host = node.ip if node.ip else parsed.hostname
        port = mysql_port
        username = parsed.username or "root"
        password = parsed.password or mysql_root_password
        
        # Connect to MySQL
        conn = pymysql.connect(
            host=host,
            port=port,
            user=username,
            password=password,
            database="mysql",
            connect_timeout=5
        )
        
        try:
            with conn.cursor() as cur:
                # Check if node is a replica (has slave status)
                cur.execute("SHOW SLAVE STATUS")
                slave_status = cur.fetchone()
                
                if slave_status:
                    logger.info(f"Node {node.ip} detected as REPLICA (has slave status)")
                    return "replica"
                
                # Check if node is a primary (has master status)
                cur.execute("SHOW MASTER STATUS")
                master_status = cur.fetchone()
                
                if master_status:
                    logger.info(f"Node {node.ip} detected as PRIMARY (has master status)")
                    return "primary"
                
                # Check read_only variable
                cur.execute("SHOW VARIABLES LIKE 'read_only'")
                readonly_result = cur.fetchone()
                
                if readonly_result and len(readonly_result) >= 2:
                    read_only = readonly_result[1].lower()
                    if read_only in ('on', '1'):
                        logger.info(f"Node {node.ip} detected as REPLICA (read_only=ON)")
                        return "replica"
                    else:
                        logger.info(f"Node {node.ip} detected as PRIMARY (read_only=OFF)")
                        return "primary"
                
                return None
                
        finally:
            conn.close()
            
    except Exception as e:
        logger.error(f"MySQL connection failed for {node.ip}: {e}")
        return None


def sync_mysql_node_roles(
    cluster: Cluster,
    nodes: list,
    ssh_config: Optional[Dict[str, Any]] = None,
    db_session: Optional[Any] = None
) -> Dict[str, Any]:
    """
    Sync MySQL node roles from actual replication status.
    
    Returns:
        Dict with update results
    """
    results = {
        "updated": [],
        "unchanged": [],
        "errors": []
    }
    
    for node in nodes:
        try:
            detected_role = detect_mysql_role_from_replication_status(
                node, cluster, ssh_config, db_session
            )
            
            if detected_role:
                current_role = (node.role or "").lower()
                if current_role != detected_role:
                    logger.info(f"Updating node {node.ip} role from '{current_role}' to '{detected_role}'")
                    node.role = detected_role
                    results["updated"].append({
                        "node_ip": node.ip,
                        "old_role": current_role,
                        "new_role": detected_role
                    })
                else:
                    results["unchanged"].append({
                        "node_ip": node.ip,
                        "role": detected_role
                    })
            else:
                results["errors"].append({
                    "node_ip": node.ip,
                    "error": "Could not detect role"
                })
                
        except Exception as e:
            logger.error(f"Error syncing role for node {node.ip}: {e}", exc_info=True)
            results["errors"].append({
                "node_ip": node.ip,
                "error": str(e)
            })
    
    return results

