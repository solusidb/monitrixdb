"""
pg_hba.conf Management Router
Manages PostgreSQL host-based authentication rules
"""
from fastapi import APIRouter, Depends, HTTPException, Body
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from ..database import SessionLocal
from ..models import Cluster, Node, Job
import paramiko
import os
import logging
import re

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/pg_hba", tags=["pg_hba"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _get_pg_hba_path(cluster: Cluster, node: Node) -> str:
    """Get pg_hba.conf path for a cluster."""
    # Try to get from labels or use default
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    data_dir = labels.get("data_directory", "/var/lib/postgresql")
    
    # Extract version from cluster version
    version = cluster.version or "14"
    version_num = "".join([c for c in str(version) if c.isdigit()])[:2] or "14"
    
    # Common paths
    possible_paths = [
        f"{data_dir}/{version_num}/main/pg_hba.conf",
        f"{data_dir}/main/pg_hba.conf",
        "/etc/postgresql/{version_num}/main/pg_hba.conf",
        "/var/lib/postgresql/{version_num}/main/pg_hba.conf"
    ]
    
    return possible_paths[0]  # Return first, will check if exists


def _resolve_cluster_ssh_config(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """Get SSH configuration for cluster from provision job or cluster labels."""
    # First, try to get from cluster labels
    if isinstance(cluster.labels, dict):
        label_config = cluster.labels.get("ssh_config")
        if isinstance(label_config, dict) and label_config:
            return label_config
        
        # Try individual SSH fields in labels
        candidate = {
            "user": cluster.labels.get("ssh_user"),
            "password": cluster.labels.get("ssh_password"),
            "key_path": cluster.labels.get("ssh_key_path"),
            "port": cluster.labels.get("ssh_port"),
            "sudo_password": cluster.labels.get("sudo_password"),
        }
        if any(value is not None for value in candidate.values()):
            config = {k: v for k, v in candidate.items() if v is not None}
            if "port" in config:
                try:
                    config["port"] = int(config["port"])
                except (TypeError, ValueError):
                    config.pop("port", None)
            if config:
                return config
    
    # Try to get from latest provision job (check both provision_cluster and provision_redis_cluster)
    latest_provision = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster.id,
            Job.type.in_(["provision_cluster", "provision_redis_cluster"])
        )
        .order_by(Job.started_at.desc().nullslast())
        .first()
    )
    
    if latest_provision:
        if isinstance(latest_provision.payload, dict):
            # Try nested ssh_config first
            ssh_config = latest_provision.payload.get("ssh_config")
            if isinstance(ssh_config, dict) and ssh_config:
                return ssh_config
            
            # Try root-level SSH fields in payload
            root_level_config = {
                "user": latest_provision.payload.get("sshUser") or latest_provision.payload.get("ssh_user"),
                "key_path": latest_provision.payload.get("sshKeyPath") or latest_provision.payload.get("ssh_key_path"),
                "password": latest_provision.payload.get("sshPassword") or latest_provision.payload.get("ssh_password"),
                "port": latest_provision.payload.get("sshPort") or latest_provision.payload.get("ssh_port", 22),
            }
            # Remove None values
            root_level_config = {k: v for k, v in root_level_config.items() if v is not None}
            if root_level_config:
                # Convert port to int if present
                if "port" in root_level_config:
                    try:
                        root_level_config["port"] = int(root_level_config["port"])
                    except (TypeError, ValueError):
                        root_level_config.pop("port", None)
                if root_level_config:
                    return root_level_config
    
    # Don't provide default user - SSH config must be provided during provisioning
    raise HTTPException(
        status_code=400,
        detail="SSH configuration for this cluster could not be located. Please ensure the cluster was provisioned with SSH configuration (user, key_path or password).",
    )


def _reject_cloud_pg_hba(cluster: Cluster) -> None:
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") == "cloud_managed":
        raise HTTPException(
            status_code=400,
            detail="Aurora does not expose pg_hba.conf. TLS is enforced by AWS.",
        )


def _parse_pg_hba_line(line: str) -> Optional[Dict[str, Any]]:
    """Parse a single pg_hba.conf line."""
    line = line.strip()
    
    # Skip comments and empty lines
    if not line or line.startswith('#'):
        return None
    
    # Remove inline comments
    if '#' in line:
        line = line[:line.index('#')].strip()
    
    parts = line.split()
    if len(parts) < 4:
        return None
    
    return {
        "type": parts[0] if len(parts) > 0 else "",
        "database": parts[1] if len(parts) > 1 else "",
        "user": parts[2] if len(parts) > 2 else "",
        "address": parts[3] if len(parts) > 3 else "",
        "method": parts[4] if len(parts) > 4 else "",
        "raw": line
    }


@router.get("/rules")
def get_pg_hba_rules(
    cluster_id: str,
    node_ip: Optional[str] = None,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Get pg_hba.conf rules for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="pg_hba.conf management only supported for PostgreSQL")
    _reject_cloud_pg_hba(cluster)
    
    try:
        # Get node
        if node_ip:
            node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.ip == node_ip
            ).first()
        else:
            node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.role.in_(["primary", "leader", "master"])
            ).first()
        
        if not node:
            node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        # Get SSH config
        ssh_config = _resolve_cluster_ssh_config(cluster, db)
        
        if not ssh_config.get("user") or (not ssh_config.get("key_path") and not ssh_config.get("password")):
            raise HTTPException(
                status_code=400,
                detail="SSH configuration required. Please configure SSH access for this cluster (user and key_path or password)."
            )
        
        # Connect via SSH
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            "hostname": node.ip,
            "port": ssh_config.get("port", 22),
            "username": ssh_config.get("user"),
            "timeout": 10
        }
        
        # Use key-based auth if key_path is provided, otherwise use password
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config.get("key_path"))
            if not os.path.exists(key_path):
                raise HTTPException(status_code=400, detail=f"SSH key file not found: {key_path}")
            connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config.get("password")
        else:
            raise HTTPException(
                status_code=400,
                detail="SSH configuration requires either key_path or password"
            )
        
        ssh.connect(**connect_kwargs)
        
        try:
            # Find pg_hba.conf path
            pg_hba_path = _get_pg_hba_path(cluster, node)
            
            # Try to read the file
            stdin, stdout, stderr = ssh.exec_command(
                f"sudo cat {pg_hba_path} 2>/dev/null || echo 'FILE_NOT_FOUND'",
                timeout=5
            )
            content = stdout.read().decode('utf-8')
            error = stderr.read().decode('utf-8')
            
            if "FILE_NOT_FOUND" in content or error:
                # Try alternative paths
                version = cluster.version or "14"
                version_num = "".join([c for c in str(version) if c.isdigit()])[:2] or "14"
                alt_paths = [
                    f"/var/lib/postgresql/{version_num}/main/pg_hba.conf",
                    f"/etc/postgresql/{version_num}/main/pg_hba.conf",
                    "/var/lib/postgresql/main/pg_hba.conf"
                ]
                
                for alt_path in alt_paths:
                    stdin, stdout, stderr = ssh.exec_command(
                        f"sudo cat {alt_path} 2>/dev/null || echo 'FILE_NOT_FOUND'",
                        timeout=5
                    )
                    content = stdout.read().decode('utf-8')
                    if "FILE_NOT_FOUND" not in content:
                        pg_hba_path = alt_path
                        break
                
                if "FILE_NOT_FOUND" in content:
                    raise HTTPException(
                        status_code=404,
                        detail=f"pg_hba.conf file not found. Tried: {pg_hba_path} and alternatives."
                    )
            
            # Parse rules
            lines = content.split('\n')
            rules = []
            for i, line in enumerate(lines, 1):
                rule = _parse_pg_hba_line(line)
                if rule:
                    rule["line_number"] = i
                    rules.append(rule)
                elif line.strip() and not line.strip().startswith('#'):
                    # Keep non-comment, non-rule lines as raw
                    rules.append({
                        "type": "raw",
                        "raw": line,
                        "line_number": i
                    })
            
            return {
                "cluster_id": cluster_id,
                "node_ip": node.ip,
                "file_path": pg_hba_path,
                "rules": rules,
                "count": len([r for r in rules if r.get("type") != "raw"])
            }
        finally:
            ssh.close()
            
    except paramiko.AuthenticationException:
        raise HTTPException(status_code=401, detail="SSH authentication failed")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting pg_hba rules: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get pg_hba rules: {str(e)}")


@router.post("/rules")
def add_pg_hba_rule(
    cluster_id: str,
    req: Dict[str, Any] = Body(...),
    node_ip: Optional[str] = None,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Add a new pg_hba.conf rule."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    _reject_cloud_pg_hba(cluster)
    
    rule_type = req.get("type")
    database = req.get("database", "all")
    user = req.get("user", "all")
    address = req.get("address", "0.0.0.0/0")
    method = req.get("method", "md5")
    
    if not rule_type:
        raise HTTPException(status_code=400, detail="type is required (host, local, hostssl, etc.)")
    
    try:
        # Get node
        if node_ip:
            node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.ip == node_ip
            ).first()
        else:
            node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.role.in_(["primary", "leader", "master"])
            ).first()
        
        if not node:
            node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        # Get SSH config
        ssh_config = _resolve_cluster_ssh_config(cluster, db)
        
        if not ssh_config.get("user") or (not ssh_config.get("key_path") and not ssh_config.get("password")):
            raise HTTPException(
                status_code=400,
                detail="SSH configuration required. Please configure SSH access for this cluster (user and key_path or password)."
            )
        
        # Connect via SSH
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            "hostname": node.ip,
            "port": ssh_config.get("port", 22),
            "username": ssh_config.get("user"),
            "timeout": 10
        }
        
        # Use key-based auth if key_path is provided, otherwise use password
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config.get("key_path"))
            if not os.path.exists(key_path):
                raise HTTPException(status_code=400, detail=f"SSH key file not found: {key_path}")
            connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config.get("password")
        else:
            raise HTTPException(
                status_code=400,
                detail="SSH configuration requires either key_path or password"
            )
        
        ssh.connect(**connect_kwargs)
        
        try:
            # Find pg_hba.conf path
            pg_hba_path = _get_pg_hba_path(cluster, node)
            
            # Build new rule line
            new_rule = f"{rule_type}\t{database}\t{user}\t{address}\t{method}\n"
            
            # Append to file
            stdin, stdout, stderr = ssh.exec_command(
                f"sudo sh -c 'echo \"{new_rule}\" >> {pg_hba_path}'",
                timeout=5
            )
            exit_status = stdout.channel.recv_exit_status()
            error = stderr.read().decode('utf-8')
            
            if exit_status != 0:
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to add rule to pg_hba.conf: {error}"
                )
            
            # Reload PostgreSQL configuration
            version = cluster.version or "14"
            version_num = "".join([c for c in str(version) if c.isdigit()])[:2] or "14"
            reload_cmd = f"sudo systemctl reload postgresql@{version_num}-main || sudo systemctl reload postgresql"
            stdin, stdout, stderr = ssh.exec_command(reload_cmd, timeout=5)
            reload_exit = stdout.channel.recv_exit_status()
            
            return {
                "success": True,
                "message": "Rule added successfully",
                "rule": {
                    "type": rule_type,
                    "database": database,
                    "user": user,
                    "address": address,
                    "method": method
                },
                "reload_status": "success" if reload_exit == 0 else "warning"
            }
        finally:
            ssh.close()
            
    except paramiko.AuthenticationException:
        raise HTTPException(status_code=401, detail="SSH authentication failed")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error adding pg_hba rule: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to add pg_hba rule: {str(e)}")


@router.post("/apply")
def apply_pg_hba_changes(
    cluster_id: str,
    node_ip: Optional[str] = None,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Reload PostgreSQL configuration to apply pg_hba.conf changes."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    _reject_cloud_pg_hba(cluster)
    
    try:
        # Get node
        if node_ip:
            node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.ip == node_ip
            ).first()
        else:
            node = db.query(Node).filter(
                Node.cluster_id == cluster_id,
                Node.role.in_(["primary", "leader", "master"])
            ).first()
        
        if not node:
            node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        
        if not node:
            raise HTTPException(status_code=400, detail="No nodes found for this cluster")
        
        # Get SSH config
        ssh_config = _resolve_cluster_ssh_config(cluster, db)
        
        if not ssh_config.get("user") or (not ssh_config.get("key_path") and not ssh_config.get("password")):
            raise HTTPException(
                status_code=400,
                detail="SSH configuration required. Please configure SSH access for this cluster (user and key_path or password)."
            )
        
        # Connect via SSH
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            "hostname": node.ip,
            "port": ssh_config.get("port", 22),
            "username": ssh_config.get("user"),
            "timeout": 10
        }
        
        # Use key-based auth if key_path is provided, otherwise use password
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config.get("key_path"))
            if not os.path.exists(key_path):
                raise HTTPException(status_code=400, detail=f"SSH key file not found: {key_path}")
            connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config.get("password")
        else:
            raise HTTPException(
                status_code=400,
                detail="SSH configuration requires either key_path or password"
            )
        
        ssh.connect(**connect_kwargs)
        
        try:
            # Reload PostgreSQL
            version = cluster.version or "14"
            version_num = "".join([c for c in str(version) if c.isdigit()])[:2] or "14"
            reload_cmd = f"sudo systemctl reload postgresql@{version_num}-main || sudo systemctl reload postgresql"
            stdin, stdout, stderr = ssh.exec_command(reload_cmd, timeout=5)
            exit_status = stdout.channel.recv_exit_status()
            error = stderr.read().decode('utf-8')
            
            if exit_status != 0:
                raise HTTPException(
                    status_code=500,
                    detail=f"Failed to reload PostgreSQL: {error}"
                )
            
            return {
                "success": True,
                "message": "PostgreSQL configuration reloaded successfully"
            }
        finally:
            ssh.close()
            
    except paramiko.AuthenticationException:
        raise HTTPException(status_code=401, detail="SSH authentication failed")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error applying pg_hba changes: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to apply pg_hba changes: {str(e)}")













