"""
PgBouncer Management Router
Comprehensive management of PgBouncer users, pools, and configuration.
Implements Best Practice: Separate PgBouncer Users (Option 2)

Architecture:
- Application users defined in PgBouncer userlist.txt only
- PgBouncer connects to PostgreSQL with service account
- More secure: app doesn't know DB credentials
- Easier rotation: only update userlist.txt

Security:
- SCRAM-SHA-256 authentication (recommended)
- MD5 fallback for compatibility
- Password hashing done server-side
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging
import secrets
import string
import hashlib
import re
import asyncio
import paramiko
from io import StringIO

from ..database import SessionLocal
from ..models import Cluster, Node

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/pgbouncer", tags=["pgbouncer-management"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# =============================================================================
# Pydantic Models
# =============================================================================

class PgBouncerUser(BaseModel):
    """PgBouncer user definition"""
    username: str = Field(..., description="Username for PgBouncer authentication")
    password: Optional[str] = Field(None, description="Plain text password (will be hashed)")
    password_hash: Optional[str] = Field(None, description="Pre-hashed password (MD5 or SCRAM)")
    auth_type: str = Field("scram-sha-256", description="Authentication type: md5 or scram-sha-256")
    max_user_connections: Optional[int] = Field(None, description="Max connections for this user")
    pool_mode: Optional[str] = Field(None, description="Override pool mode for this user")


class PgBouncerUserCreate(BaseModel):
    """Create a new PgBouncer user"""
    username: str = Field(..., min_length=1, max_length=63, description="Username (alphanumeric, underscore)")
    password: Optional[str] = Field(None, min_length=8, description="Password (min 8 chars, will be auto-generated if not provided)")
    auth_type: str = Field("scram-sha-256", description="Authentication type: md5 or scram-sha-256")
    max_user_connections: Optional[int] = Field(None, ge=1, le=10000, description="Max connections for this user")
    pool_mode: Optional[str] = Field(None, description="Override pool mode: session, transaction, or statement")
    
    class Config:
        json_schema_extra = {
            "example": {
                "username": "app_user",
                "password": "SecureP@ssw0rd!",
                "auth_type": "scram-sha-256",
                "max_user_connections": 100,
                "pool_mode": "transaction"
            }
        }


class PgBouncerUserUpdate(BaseModel):
    """Update PgBouncer user"""
    password: Optional[str] = Field(None, min_length=8, description="New password")
    max_user_connections: Optional[int] = Field(None, ge=1, le=10000)
    pool_mode: Optional[str] = Field(None)


class PgBouncerPool(BaseModel):
    """PgBouncer database/pool definition"""
    name: str = Field(..., description="Pool name (database alias)")
    host: str = Field(..., description="PostgreSQL host")
    port: int = Field(5432, description="PostgreSQL port")
    dbname: str = Field(..., description="Actual database name")
    user: Optional[str] = Field(None, description="Service account user for connecting to PostgreSQL")
    password: Optional[str] = Field(None, description="Service account password")
    pool_size: Optional[int] = Field(None, description="Pool size for this database")
    pool_mode: Optional[str] = Field(None, description="Pool mode: session, transaction, statement")
    connect_query: Optional[str] = Field(None, description="Query to run on connect")


class PgBouncerConfig(BaseModel):
    """PgBouncer configuration settings"""
    listen_addr: str = Field("0.0.0.0", description="Listen address")
    listen_port: int = Field(6432, description="Listen port")
    auth_type: str = Field("scram-sha-256", description="Default auth type")
    pool_mode: str = Field("transaction", description="Default pool mode")
    max_client_conn: int = Field(1000, description="Max client connections")
    default_pool_size: int = Field(25, description="Default pool size")
    min_pool_size: int = Field(5, description="Min pool size")
    reserve_pool_size: int = Field(5, description="Reserve pool size")
    reserve_pool_timeout: int = Field(3, description="Reserve pool timeout (seconds)")
    max_db_connections: int = Field(100, description="Max connections per database")
    max_user_connections: int = Field(100, description="Max connections per user")
    server_round_robin: bool = Field(True, description="Enable round robin")
    query_timeout: int = Field(0, description="Query timeout (0=disabled)")
    query_wait_timeout: int = Field(120, description="Query wait timeout")
    client_idle_timeout: int = Field(0, description="Client idle timeout (0=disabled)")
    server_connect_timeout: int = Field(15, description="Server connect timeout")
    server_login_retry: int = Field(15, description="Server login retry interval")
    admin_users: List[str] = Field(default_factory=lambda: ["postgres"])
    stats_users: List[str] = Field(default_factory=lambda: ["postgres"])


class PgBouncerStats(BaseModel):
    """PgBouncer statistics"""
    total_xact_count: int = 0
    total_query_count: int = 0
    total_received: int = 0
    total_sent: int = 0
    total_xact_time: int = 0
    total_query_time: int = 0
    total_wait_time: int = 0
    avg_xact_count: float = 0
    avg_query_count: float = 0
    avg_recv: float = 0
    avg_sent: float = 0
    avg_xact_time: float = 0
    avg_query_time: float = 0
    avg_wait_time: float = 0


class PoolStats(BaseModel):
    """Per-pool statistics"""
    database: str
    user: str
    cl_active: int = 0
    cl_waiting: int = 0
    cl_cancel_req: int = 0
    sv_active: int = 0
    sv_idle: int = 0
    sv_used: int = 0
    sv_tested: int = 0
    sv_login: int = 0
    maxwait: float = 0
    maxwait_us: int = 0
    pool_mode: str = ""


class ClientStats(BaseModel):
    """Connected client statistics"""
    type: str
    user: str
    database: str
    state: str
    addr: str
    port: int
    local_addr: str
    local_port: int
    connect_time: str
    request_time: str
    wait: int
    wait_us: int
    close_needed: int
    ptr: str
    link: str
    remote_pid: int
    tls: str


# =============================================================================
# Helper Functions
# =============================================================================

def generate_secure_password(length: int = 24) -> str:
    """Generate a cryptographically secure random password."""
    # Use a good mix of characters excluding ambiguous ones
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*()_+-="
    # Ensure at least one of each type
    password = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.digits),
        secrets.choice("!@#$%^&*()_+-="),
    ]
    # Fill the rest
    password.extend(secrets.choice(alphabet) for _ in range(length - 4))
    # Shuffle
    secrets.SystemRandom().shuffle(password)
    return ''.join(password)


def hash_password_md5(username: str, password: str) -> str:
    """Generate MD5 hash for PgBouncer userlist.txt format."""
    # PgBouncer MD5 format: "md5" + md5(password + username)
    combined = (password + username).encode('utf-8')
    md5_hash = hashlib.md5(combined).hexdigest()
    return f"md5{md5_hash}"


def hash_password_scram(password: str) -> str:
    """
    Generate SCRAM-SHA-256 hash for PgBouncer.
    Note: This is a simplified version. For production, use PostgreSQL's own
    password generation or a proper SCRAM library.
    """
    import base64
    import os
    
    # SCRAM parameters
    iterations = 4096
    salt = os.urandom(16)
    
    # PBKDF2 with SHA-256
    import hashlib
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iterations, dklen=32)
    
    # Encode in SCRAM format
    salt_b64 = base64.b64encode(salt).decode('ascii')
    stored_key_b64 = base64.b64encode(dk).decode('ascii')
    
    # PgBouncer SCRAM format: SCRAM-SHA-256$iterations:salt$StoredKey:ServerKey
    # For simplicity, we'll use the format PgBouncer expects
    return f"SCRAM-SHA-256${iterations}:{salt_b64}${stored_key_b64}:{stored_key_b64}"


def validate_username(username: str) -> bool:
    """Validate PgBouncer username format."""
    # Allow alphanumeric, underscore, and hyphen
    # Must start with letter or underscore
    pattern = r'^[a-zA-Z_][a-zA-Z0-9_-]*$'
    return bool(re.match(pattern, username)) and len(username) <= 63


def get_pgbouncer_node(cluster_id: str, db: Session) -> Optional[Node]:
    """Find PgBouncer node for a cluster."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        return None
    
    # First, check nodes with pgbouncer role
    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    for node in nodes:
        if node.role in ("pgbouncer", "pooler", "pgbouncer_haproxy"):
            return node
    
    # Check endpoints for pgbouncer
    endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
    pgbouncer_endpoint = endpoints.get("pgbouncer") or endpoints.get("pooler")
    
    if pgbouncer_endpoint:
        # Extract IP from endpoint
        pgbouncer_host = pgbouncer_endpoint.split(":")[0] if ":" in pgbouncer_endpoint else pgbouncer_endpoint
        for node in nodes:
            if node.ip == pgbouncer_host or node.hostname == pgbouncer_host:
                return node
    
    return None


def get_ssh_credentials(cluster: Cluster, node: Node, db: Session) -> Dict[str, Any]:
    """Get SSH credentials for connecting to a node from cluster labels or provision job."""
    from ..models import Job
    
    ssh_config = {}
    
    # First, try to get from cluster labels
    if isinstance(cluster.labels, dict):
        label_config = cluster.labels.get("ssh_config")
        if isinstance(label_config, dict) and label_config:
            ssh_config = label_config
        else:
            # Try individual SSH fields in labels
            candidate = {
                "user": cluster.labels.get("ssh_user"),
                "password": cluster.labels.get("ssh_password"),
                "key_path": cluster.labels.get("ssh_key_path"),
                "port": cluster.labels.get("ssh_port"),
            }
            ssh_config = {k: v for k, v in candidate.items() if v is not None}
    
    # If not found in labels, try to get from latest provision job
    if not ssh_config.get("user") and not ssh_config.get("key_path") and not ssh_config.get("password"):
        latest_provision = (
            db.query(Job)
            .filter(
                Job.cluster_id == cluster.id,
                Job.type.in_(["provision_cluster", "provision_redis_cluster"])
            )
            .order_by(Job.started_at.desc().nullslast())
            .first()
        )
        
        if latest_provision and isinstance(latest_provision.payload, dict):
            # Try nested ssh_config first
            job_ssh_config = latest_provision.payload.get("ssh_config")
            if isinstance(job_ssh_config, dict) and job_ssh_config:
                ssh_config = job_ssh_config
            else:
                # Try root-level SSH fields in payload
                root_level_config = {
                    "user": latest_provision.payload.get("sshUser") or latest_provision.payload.get("ssh_user"),
                    "key_path": latest_provision.payload.get("sshKeyPath") or latest_provision.payload.get("ssh_key_path"),
                    "password": latest_provision.payload.get("sshPassword") or latest_provision.payload.get("ssh_password"),
                    "port": latest_provision.payload.get("sshPort") or latest_provision.payload.get("ssh_port", 22),
                }
                ssh_config = {k: v for k, v in root_level_config.items() if v is not None}
    
    # Convert port to int if present
    if "port" in ssh_config:
        try:
            ssh_config["port"] = int(ssh_config["port"])
        except (TypeError, ValueError):
            ssh_config["port"] = 22
    
    out = {
        "host": node.ip or node.hostname,
        "port": ssh_config.get("port", 22),
        "user": ssh_config.get("user"),
        "key_path": ssh_config.get("key_path"),
        "password": ssh_config.get("password"),
    }
    # Pass through jumphost (bastion) config for private nodes
    for key in ("jumphost_host", "jumphost_port", "jumphost_user", "jumphost_key_path", "jumphost_password", "bastion_host"):
        if ssh_config.get(key) is not None:
            out[key] = ssh_config[key]
    return out


def ssh_execute(ssh_creds: Dict[str, Any], command: str, sudo: bool = True) -> Dict[str, Any]:
    """Execute a command via SSH (direct or via jumphost)."""
    import os
    from ..services.ssh_jumphost import connect_ssh

    client = None
    try:
        if not ssh_creds.get("user"):
            return {
                "success": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": "SSH user not configured. Please ensure cluster was provisioned with SSH configuration."
            }
        if not ssh_creds.get("key_path") and not ssh_creds.get("password"):
            return {
                "success": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": "SSH credentials not configured. Please provide key_path or password in cluster SSH configuration."
            }
        if ssh_creds.get("key_path"):
            key_path = os.path.expanduser(ssh_creds["key_path"])
            if not os.path.exists(key_path):
                return {
                    "success": False,
                    "exit_code": -1,
                    "stdout": "",
                    "stderr": f"SSH key file not found: {key_path}"
                }
        else:
            key_path = None
        client = connect_ssh(
            hostname=ssh_creds["host"],
            port=ssh_creds.get("port", 22),
            username=ssh_creds["user"],
            key_path=key_path,
            password=ssh_creds.get("password"),
            timeout=30,
            ssh_config=ssh_creds,
        )
        logger.info(f"Connecting via SSH to {ssh_creds['host']}:{ssh_creds.get('port', 22)} as {ssh_creds['user']}" + (" (via jumphost)" if ssh_creds.get("jumphost_host") or ssh_creds.get("bastion_host") else ""))
        
        # Execute command
        if sudo and ssh_creds["user"] != "root":
            command = f"sudo {command}"
        
        stdin, stdout, stderr = client.exec_command(command, timeout=60)
        
        exit_code = stdout.channel.recv_exit_status()
        output = stdout.read().decode('utf-8', errors='replace')
        error = stderr.read().decode('utf-8', errors='replace')
        
        return {
            "success": exit_code == 0,
            "exit_code": exit_code,
            "stdout": output,
            "stderr": error
        }
    
    except paramiko.AuthenticationException:
        logger.error(f"SSH authentication failed for {ssh_creds.get('host')}")
        return {
            "success": False,
            "exit_code": -1,
            "stdout": "",
            "stderr": "SSH authentication failed. Check credentials (user, key_path or password)."
        }
    except paramiko.SSHException as e:
        logger.error(f"SSH error for {ssh_creds.get('host')}: {e}")
        return {
            "success": False,
            "exit_code": -1,
            "stdout": "",
            "stderr": f"SSH error: {str(e)}"
        }
    except Exception as e:
        logger.error(f"Connection error for {ssh_creds.get('host')}: {e}")
        return {
            "success": False,
            "exit_code": -1,
            "stdout": "",
            "stderr": f"Connection error: {str(e)}"
        }
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


def ssh_read_file(ssh_creds: Dict[str, Any], file_path: str) -> Dict[str, Any]:
    """Read a file via SSH."""
    result = ssh_execute(ssh_creds, f"cat {file_path}", sudo=True)
    if result["success"]:
        return {"success": True, "content": result["stdout"]}
    return {"success": False, "error": result["stderr"]}


def ssh_write_file(ssh_creds: Dict[str, Any], file_path: str, content: str, owner: str = "postgres", mode: str = "0640") -> Dict[str, Any]:
    """Write a file via SSH."""
    # Escape content for shell
    escaped_content = content.replace("'", "'\"'\"'")
    
    # Write to temp file first, then move
    temp_path = f"/tmp/pgbouncer_temp_{secrets.token_hex(8)}"
    
    # Write content
    write_cmd = f"echo '{escaped_content}' > {temp_path}"
    result = ssh_execute(ssh_creds, write_cmd, sudo=True)
    if not result["success"]:
        return {"success": False, "error": f"Failed to write temp file: {result['stderr']}"}
    
    # Move to target
    move_cmd = f"mv {temp_path} {file_path}"
    result = ssh_execute(ssh_creds, move_cmd, sudo=True)
    if not result["success"]:
        return {"success": False, "error": f"Failed to move file: {result['stderr']}"}
    
    # Set permissions
    chmod_cmd = f"chmod {mode} {file_path} && chown {owner}:{owner} {file_path}"
    result = ssh_execute(ssh_creds, chmod_cmd, sudo=True)
    if not result["success"]:
        return {"success": False, "error": f"Failed to set permissions: {result['stderr']}"}
    
    return {"success": True}


def parse_userlist(content: str) -> List[Dict[str, str]]:
    """Parse PgBouncer userlist.txt content."""
    users = []
    for line in content.strip().split('\n'):
        line = line.strip()
        # Skip comments and empty lines
        if not line or line.startswith('#'):
            continue
        
        # Parse "username" "password_hash" format
        match = re.match(r'"([^"]+)"\s+"([^"]*)"', line)
        if match:
            username, password_hash = match.groups()
            # Determine auth type from hash
            auth_type = "md5" if password_hash.startswith("md5") else "scram-sha-256" if "SCRAM" in password_hash else "plain"
            users.append({
                "username": username,
                "password_hash": password_hash,
                "auth_type": auth_type
            })
    
    return users


def generate_userlist(users: List[Dict[str, str]]) -> str:
    """Generate PgBouncer userlist.txt content."""
    lines = [
        "# PgBouncer userlist - managed by dbOne",
        "# Format: \"username\" \"password_hash\"",
        f"# Last updated: {datetime.now(timezone.utc).isoformat()}",
        ""
    ]
    
    for user in users:
        username = user["username"]
        password_hash = user.get("password_hash", "")
        lines.append(f'"{username}" "{password_hash}"')
    
    return '\n'.join(lines) + '\n'


def parse_pgbouncer_ini(content: str) -> Dict[str, Any]:
    """Parse pgbouncer.ini content."""
    config = {
        "databases": {},
        "pgbouncer": {},
        "users": {}
    }
    
    current_section = None
    
    for line in content.split('\n'):
        line = line.strip()
        
        # Skip comments and empty lines
        if not line or line.startswith(';') or line.startswith('#'):
            continue
        
        # Section header
        if line.startswith('[') and line.endswith(']'):
            current_section = line[1:-1].lower()
            continue
        
        # Key-value pair
        if '=' in line and current_section:
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip()
            
            # Remove inline comments
            if ';' in value:
                value = value.split(';')[0].strip()
            
            if current_section == "databases":
                config["databases"][key] = value
            elif current_section == "pgbouncer":
                config["pgbouncer"][key] = value
            elif current_section == "users":
                config["users"][key] = value
    
    return config


# =============================================================================
# API Endpoints - User Management
# =============================================================================

@router.get("/users", response_model=List[Dict[str, Any]])
async def list_pgbouncer_users(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """
    List all PgBouncer users from userlist.txt.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(
            status_code=404,
            detail="PgBouncer node not found. Ensure PgBouncer is configured for this cluster."
        )
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Read userlist.txt
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/userlist.txt")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read userlist: {result.get('error', 'Unknown error')}")
    
    users = parse_userlist(result["content"])
    
    # Add metadata
    for user in users:
        user["created_at"] = None  # Would need to track separately
        user["is_admin"] = False  # Would need to check pgbouncer.ini
    
    return users


@router.post("/users", response_model=Dict[str, Any])
async def create_pgbouncer_user(
    cluster_id: str,
    user: PgBouncerUserCreate,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Create a new PgBouncer user.
    
    This creates a user in PgBouncer's userlist.txt for connection pooling.
    The user does NOT need to exist in PostgreSQL - PgBouncer will use a
    service account to connect to the database.
    
    Best Practice: Use separate PgBouncer users for each application.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Validate username
    if not validate_username(user.username):
        raise HTTPException(
            status_code=400,
            detail="Invalid username. Must start with letter/underscore, contain only alphanumeric, underscore, hyphen, max 63 chars."
        )
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Read current userlist
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/userlist.txt")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read userlist: {result.get('error')}")
    
    users = parse_userlist(result["content"])
    
    # Check if user already exists
    for existing_user in users:
        if existing_user["username"] == user.username:
            raise HTTPException(status_code=409, detail=f"User '{user.username}' already exists")
    
    # Generate password if not provided
    password = user.password or generate_secure_password()
    
    # Hash password based on auth type
    if user.auth_type == "scram-sha-256":
        password_hash = hash_password_scram(password)
    else:
        password_hash = hash_password_md5(user.username, password)
    
    # Add new user
    users.append({
        "username": user.username,
        "password_hash": password_hash,
        "auth_type": user.auth_type
    })
    
    # Generate new userlist content
    new_content = generate_userlist(users)
    
    # Write back
    result = ssh_write_file(ssh_creds, "/etc/pgbouncer/userlist.txt", new_content)
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to write userlist: {result.get('error')}")
    
    # Reload PgBouncer to apply changes
    reload_result = ssh_execute(ssh_creds, "pkill -HUP pgbouncer || systemctl reload pgbouncer || true", sudo=True)
    
    return {
        "success": True,
        "username": user.username,
        "password": password,  # Return plain password only on create
        "auth_type": user.auth_type,
        "message": f"User '{user.username}' created successfully",
        "reload_status": "reloaded" if reload_result["success"] else "reload_failed",
        "connection_string": f"postgresql://{user.username}:<password>@{ssh_creds['host']}:6432/<database>"
    }


@router.put("/users/{username}", response_model=Dict[str, Any])
async def update_pgbouncer_user(
    cluster_id: str,
    username: str,
    update: PgBouncerUserUpdate,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Update a PgBouncer user's password or settings.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Read current userlist
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/userlist.txt")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read userlist: {result.get('error')}")
    
    users = parse_userlist(result["content"])
    
    # Find user
    user_found = False
    for i, user in enumerate(users):
        if user["username"] == username:
            user_found = True
            
            # Update password if provided
            if update.password:
                # Determine auth type from existing hash
                if user.get("auth_type") == "scram-sha-256" or "SCRAM" in user.get("password_hash", ""):
                    users[i]["password_hash"] = hash_password_scram(update.password)
                    users[i]["auth_type"] = "scram-sha-256"
                else:
                    users[i]["password_hash"] = hash_password_md5(username, update.password)
                    users[i]["auth_type"] = "md5"
            
            break
    
    if not user_found:
        raise HTTPException(status_code=404, detail=f"User '{username}' not found")
    
    # Generate new userlist content
    new_content = generate_userlist(users)
    
    # Write back
    result = ssh_write_file(ssh_creds, "/etc/pgbouncer/userlist.txt", new_content)
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to write userlist: {result.get('error')}")
    
    # Reload PgBouncer
    reload_result = ssh_execute(ssh_creds, "pkill -HUP pgbouncer || systemctl reload pgbouncer || true", sudo=True)
    
    response = {
        "success": True,
        "username": username,
        "message": f"User '{username}' updated successfully",
        "reload_status": "reloaded" if reload_result["success"] else "reload_failed"
    }
    
    if update.password:
        response["password"] = update.password  # Return new password
    
    return response


@router.delete("/users/{username}", response_model=Dict[str, Any])
async def delete_pgbouncer_user(
    cluster_id: str,
    username: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Delete a PgBouncer user.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Prevent deleting system users
    if username in ("postgres", "replicator", "pgbouncer"):
        raise HTTPException(status_code=400, detail=f"Cannot delete system user '{username}'")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Read current userlist
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/userlist.txt")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read userlist: {result.get('error')}")
    
    users = parse_userlist(result["content"])
    
    # Find and remove user
    original_count = len(users)
    users = [u for u in users if u["username"] != username]
    
    if len(users) == original_count:
        raise HTTPException(status_code=404, detail=f"User '{username}' not found")
    
    # Generate new userlist content
    new_content = generate_userlist(users)
    
    # Write back
    result = ssh_write_file(ssh_creds, "/etc/pgbouncer/userlist.txt", new_content)
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to write userlist: {result.get('error')}")
    
    # Reload PgBouncer
    reload_result = ssh_execute(ssh_creds, "pkill -HUP pgbouncer || systemctl reload pgbouncer || true", sudo=True)
    
    return {
        "success": True,
        "username": username,
        "message": f"User '{username}' deleted successfully",
        "reload_status": "reloaded" if reload_result["success"] else "reload_failed"
    }


@router.post("/users/{username}/rotate-password", response_model=Dict[str, Any])
async def rotate_user_password(
    cluster_id: str,
    username: str,
    password_length: int = Query(24, ge=12, le=64, description="Length of new password"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Rotate a PgBouncer user's password with a new secure random password.
    This is useful for scheduled credential rotation.
    """
    # Generate new password
    new_password = generate_secure_password(password_length)
    
    # Use update endpoint logic
    update = PgBouncerUserUpdate(password=new_password)
    result = await update_pgbouncer_user(cluster_id, username, update, db)
    
    result["rotated_at"] = datetime.now(timezone.utc).isoformat()
    
    return result


# =============================================================================
# API Endpoints - Pool/Database Management
# =============================================================================

@router.get("/pools", response_model=List[Dict[str, Any]])
async def list_pools(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """
    List configured database pools from pgbouncer.ini.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Read pgbouncer.ini
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/pgbouncer.ini")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {result.get('error')}")
    
    config = parse_pgbouncer_ini(result["content"])
    
    pools = []
    for name, conn_string in config.get("databases", {}).items():
        pool = {"name": name, "connection_string": conn_string}
        
        # Parse connection string
        # Format: host=xxx port=xxx dbname=xxx user=xxx
        for part in conn_string.split():
            if '=' in part:
                key, value = part.split('=', 1)
                pool[key] = value
        
        pools.append(pool)
    
    return pools


@router.get("/config", response_model=Dict[str, Any])
async def get_pgbouncer_config(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get PgBouncer configuration settings.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Read pgbouncer.ini
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/pgbouncer.ini")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {result.get('error')}")
    
    config = parse_pgbouncer_ini(result["content"])
    
    return {
        "cluster_id": cluster_id,
        "pgbouncer_node": ssh_creds["host"],
        "config": config,
        "raw_config": result["content"]
    }


# =============================================================================
# API Endpoints - Admin Commands
# =============================================================================

@router.post("/reload", response_model=Dict[str, Any])
async def reload_pgbouncer(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Reload PgBouncer configuration without dropping connections.
    This applies changes to userlist.txt and pgbouncer.ini.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Send SIGHUP to reload config
    result = ssh_execute(ssh_creds, "pkill -HUP pgbouncer || systemctl reload pgbouncer", sudo=True)
    
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to reload PgBouncer: {result.get('stderr')}")
    
    return {
        "success": True,
        "message": "PgBouncer configuration reloaded successfully",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.post("/pause", response_model=Dict[str, Any])
async def pause_pgbouncer(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Database to pause (all if not specified)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Pause PgBouncer - stops accepting new connections.
    Useful for maintenance operations.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials and admin password
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Execute pause via psql to PgBouncer admin interface
    if database:
        cmd = f"PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -c 'PAUSE {database};'"
    else:
        cmd = "PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -c 'PAUSE;'"
    
    result = ssh_execute(ssh_creds, cmd, sudo=True)
    
    return {
        "success": result["success"],
        "message": f"PgBouncer {'database ' + database if database else 'all databases'} paused" if result["success"] else f"Failed to pause: {result.get('stderr')}",
        "database": database or "all",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.post("/resume", response_model=Dict[str, Any])
async def resume_pgbouncer(
    cluster_id: str,
    database: Optional[str] = Query(None, description="Database to resume (all if not specified)"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Resume PgBouncer - starts accepting new connections again.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Execute resume via psql to PgBouncer admin interface
    if database:
        cmd = f"PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -c 'RESUME {database};'"
    else:
        cmd = "PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -c 'RESUME;'"
    
    result = ssh_execute(ssh_creds, cmd, sudo=True)
    
    return {
        "success": result["success"],
        "message": f"PgBouncer {'database ' + database if database else 'all databases'} resumed" if result["success"] else f"Failed to resume: {result.get('stderr')}",
        "database": database or "all",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.get("/stats", response_model=Dict[str, Any])
async def get_pgbouncer_stats(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get PgBouncer statistics from admin interface.
    Includes pools, clients, servers, and query stats.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    stats = {}
    
    # Get SHOW POOLS
    pools_result = ssh_execute(
        ssh_creds,
        "PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -t -c 'SHOW POOLS;' 2>/dev/null || echo 'ERROR'",
        sudo=True
    )
    if pools_result["success"] and "ERROR" not in pools_result["stdout"]:
        pools = []
        for line in pools_result["stdout"].strip().split('\n'):
            if line.strip() and '|' in line:
                parts = [p.strip() for p in line.split('|')]
                if len(parts) >= 10:
                    pools.append({
                        "database": parts[0],
                        "user": parts[1],
                        "cl_active": int(parts[2]) if parts[2].isdigit() else 0,
                        "cl_waiting": int(parts[3]) if parts[3].isdigit() else 0,
                        "sv_active": int(parts[4]) if parts[4].isdigit() else 0,
                        "sv_idle": int(parts[5]) if parts[5].isdigit() else 0,
                        "sv_used": int(parts[6]) if parts[6].isdigit() else 0,
                        "sv_tested": int(parts[7]) if parts[7].isdigit() else 0,
                        "sv_login": int(parts[8]) if parts[8].isdigit() else 0,
                        "maxwait": float(parts[9]) if parts[9].replace('.', '').isdigit() else 0,
                        "pool_mode": parts[10] if len(parts) > 10 else ""
                    })
        stats["pools"] = pools
    else:
        stats["pools"] = []
        stats["pools_error"] = "Failed to get pool stats"
    
    # Get SHOW STATS
    stats_result = ssh_execute(
        ssh_creds,
        "PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -t -c 'SHOW STATS;' 2>/dev/null || echo 'ERROR'",
        sudo=True
    )
    if stats_result["success"] and "ERROR" not in stats_result["stdout"]:
        db_stats = []
        for line in stats_result["stdout"].strip().split('\n'):
            if line.strip() and '|' in line:
                parts = [p.strip() for p in line.split('|')]
                if len(parts) >= 8:
                    db_stats.append({
                        "database": parts[0],
                        "total_xact_count": int(parts[1]) if parts[1].isdigit() else 0,
                        "total_query_count": int(parts[2]) if parts[2].isdigit() else 0,
                        "total_received": int(parts[3]) if parts[3].isdigit() else 0,
                        "total_sent": int(parts[4]) if parts[4].isdigit() else 0,
                        "total_xact_time": int(parts[5]) if parts[5].isdigit() else 0,
                        "total_query_time": int(parts[6]) if parts[6].isdigit() else 0,
                        "total_wait_time": int(parts[7]) if parts[7].isdigit() else 0
                    })
        stats["database_stats"] = db_stats
    else:
        stats["database_stats"] = []
    
    # Get SHOW CLIENTS count
    clients_result = ssh_execute(
        ssh_creds,
        "PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -t -c 'SHOW CLIENTS;' 2>/dev/null | wc -l",
        sudo=True
    )
    if clients_result["success"]:
        try:
            stats["total_clients"] = int(clients_result["stdout"].strip())
        except ValueError:
            stats["total_clients"] = 0
    else:
        stats["total_clients"] = 0
    
    # Get SHOW SERVERS count
    servers_result = ssh_execute(
        ssh_creds,
        "PGPASSWORD='' psql -h 127.0.0.1 -p 6432 -U postgres pgbouncer -t -c 'SHOW SERVERS;' 2>/dev/null | wc -l",
        sudo=True
    )
    if servers_result["success"]:
        try:
            stats["total_servers"] = int(servers_result["stdout"].strip())
        except ValueError:
            stats["total_servers"] = 0
    else:
        stats["total_servers"] = 0
    
    # Summary
    total_cl_active = sum(p.get("cl_active", 0) for p in stats.get("pools", []))
    total_cl_waiting = sum(p.get("cl_waiting", 0) for p in stats.get("pools", []))
    total_sv_active = sum(p.get("sv_active", 0) for p in stats.get("pools", []))
    total_sv_idle = sum(p.get("sv_idle", 0) for p in stats.get("pools", []))
    
    stats["summary"] = {
        "total_client_active": total_cl_active,
        "total_client_waiting": total_cl_waiting,
        "total_server_active": total_sv_active,
        "total_server_idle": total_sv_idle,
        "total_server_connections": total_sv_active + total_sv_idle
    }
    
    return {
        "cluster_id": cluster_id,
        "pgbouncer_node": ssh_creds["host"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **stats
    }


@router.get("/service-status", response_model=Dict[str, Any])
async def get_service_status(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get PgBouncer service status.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Check service status
    status_result = ssh_execute(ssh_creds, "systemctl is-active pgbouncer", sudo=True)
    is_running = status_result["stdout"].strip() == "active"
    
    # Get PID
    pid_result = ssh_execute(ssh_creds, "pgrep -x pgbouncer | head -1", sudo=True)
    pid = int(pid_result["stdout"].strip()) if pid_result["success"] and pid_result["stdout"].strip().isdigit() else None
    
    # Get version
    version_result = ssh_execute(ssh_creds, "pgbouncer --version 2>&1 | head -1", sudo=True)
    version = version_result["stdout"].strip() if version_result["success"] else "unknown"
    
    # Get uptime
    uptime = None
    if pid:
        uptime_result = ssh_execute(ssh_creds, f"ps -o etime= -p {pid}", sudo=True)
        if uptime_result["success"]:
            uptime = uptime_result["stdout"].strip()
    
    # Get log tail
    log_result = ssh_execute(ssh_creds, "tail -20 /var/log/pgbouncer/pgbouncer.log 2>/dev/null || echo 'No logs available'", sudo=True)
    
    return {
        "cluster_id": cluster_id,
        "pgbouncer_node": ssh_creds["host"],
        "status": "running" if is_running else "stopped",
        "is_running": is_running,
        "pid": pid,
        "version": version,
        "uptime": uptime,
        "recent_logs": log_result["stdout"].split('\n')[-20:] if log_result["success"] else [],
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.post("/restart", response_model=Dict[str, Any])
async def restart_pgbouncer(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Restart PgBouncer service.
    Warning: This will drop all current connections.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster. Please ensure the cluster was provisioned with SSH configuration (user and key_path or password) in the ssh_config field."
        )
    
    # Restart service
    result = ssh_execute(ssh_creds, "systemctl restart pgbouncer", sudo=True)
    
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to restart PgBouncer: {result.get('stderr')}")
    
    # Wait a bit and check status
    await asyncio.sleep(2)
    status_result = ssh_execute(ssh_creds, "systemctl is-active pgbouncer", sudo=True)
    is_running = status_result["stdout"].strip() == "active"
    
    return {
        "success": is_running,
        "message": "PgBouncer restarted successfully" if is_running else "PgBouncer restart may have failed",
        "status": "running" if is_running else "unknown",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


# =============================================================================
# AI-Powered Configuration Tuning
# =============================================================================

class TuningRecommendation(BaseModel):
    """Single tuning recommendation"""
    parameter: str
    current_value: str
    recommended_value: str
    reason: str
    impact: str  # "high", "medium", "low"
    category: str  # "pool_size", "connections", "timeouts", "performance"
    risk_level: str  # "safe", "moderate", "careful"


class LoadMetrics(BaseModel):
    """Historical load metrics from Prometheus"""
    avg_client_active: float = 0
    max_client_active: float = 0
    avg_client_waiting: float = 0
    max_client_waiting: float = 0
    avg_server_active: float = 0
    max_server_active: float = 0
    avg_server_idle: float = 0
    avg_query_time_us: float = 0
    avg_xact_time_us: float = 0
    total_xact_count: int = 0
    total_query_count: int = 0
    pool_utilization_percent: float = 0
    peak_utilization_percent: float = 0
    waiting_ratio: float = 0
    period_hours: int = 24


class AITuningResponse(BaseModel):
    """AI tuning analysis response"""
    cluster_id: str
    pgbouncer_node: str
    analyzed_at: str
    current_config: Dict[str, Any]
    load_metrics: LoadMetrics
    workload_classification: str  # "low", "moderate", "high", "very_high"
    recommendations: List[TuningRecommendation]
    summary: str
    estimated_improvement: str
    apply_script: str


async def _get_pgbouncer_metrics(cluster_id: str, node_ip: str, hours: int = 24) -> LoadMetrics:
    """Fetch PgBouncer metrics from Prometheus."""
    import httpx
    import os
    
    from app.config import get_prometheus_url
    prometheus_url = get_prometheus_url()
    metrics = LoadMetrics(period_hours=hours)
    
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            escaped_ip = (node_ip or "").replace(".", "[.]")
            instance_filter = f'instance=~"{escaped_ip}:9127"'
            
            # Queries for various metrics (modern pgbouncer_exporter uses *_connections)
            def _pool(metric_new: str, metric_legacy: str) -> str:
                return (
                    f'(avg_over_time({metric_new}{{{instance_filter}}}[{hours}h]) or '
                    f'avg_over_time({metric_legacy}{{{instance_filter}}}[{hours}h]))'
                )

            def _pool_max(metric_new: str, metric_legacy: str) -> str:
                return (
                    f'(max_over_time({metric_new}{{{instance_filter}}}[{hours}h]) or '
                    f'max_over_time({metric_legacy}{{{instance_filter}}}[{hours}h]))'
                )

            queries = {
                "avg_client_active": _pool(
                    "pgbouncer_pools_client_active_connections", "pgbouncer_pools_cl_active"
                ),
                "max_client_active": _pool_max(
                    "pgbouncer_pools_client_active_connections", "pgbouncer_pools_cl_active"
                ),
                "avg_client_waiting": _pool(
                    "pgbouncer_pools_client_waiting_connections", "pgbouncer_pools_cl_waiting"
                ),
                "max_client_waiting": _pool_max(
                    "pgbouncer_pools_client_waiting_connections", "pgbouncer_pools_cl_waiting"
                ),
                "avg_server_active": _pool(
                    "pgbouncer_pools_server_active_connections", "pgbouncer_pools_sv_active"
                ),
                "max_server_active": _pool_max(
                    "pgbouncer_pools_server_active_connections", "pgbouncer_pools_sv_active"
                ),
                "avg_server_idle": _pool(
                    "pgbouncer_pools_server_idle_connections", "pgbouncer_pools_sv_idle"
                ),
                "avg_query_time": f'avg_over_time(pgbouncer_stats_avg_query_time{{{instance_filter}}}[{hours}h])',
                "avg_xact_time": f'avg_over_time(pgbouncer_stats_avg_xact_time{{{instance_filter}}}[{hours}h])',
                "total_xact": f'increase(pgbouncer_stats_total_xact_count{{{instance_filter}}}[{hours}h])',
                "total_query": f'increase(pgbouncer_stats_total_query_count{{{instance_filter}}}[{hours}h])',
            }
            
            for metric_name, query in queries.items():
                try:
                    response = await client.get(
                        f"{prometheus_url}/api/v1/query",
                        params={"query": query}
                    )
                    if response.status_code == 200:
                        data = response.json()
                        if data.get("status") == "success" and data.get("data", {}).get("result"):
                            result = data["data"]["result"][0]
                            value = float(result.get("value", [0, 0])[1] or 0)
                            
                            if metric_name == "avg_client_active":
                                metrics.avg_client_active = value
                            elif metric_name == "max_client_active":
                                metrics.max_client_active = value
                            elif metric_name == "avg_client_waiting":
                                metrics.avg_client_waiting = value
                            elif metric_name == "max_client_waiting":
                                metrics.max_client_waiting = value
                            elif metric_name == "avg_server_active":
                                metrics.avg_server_active = value
                            elif metric_name == "max_server_active":
                                metrics.max_server_active = value
                            elif metric_name == "avg_server_idle":
                                metrics.avg_server_idle = value
                            elif metric_name == "avg_query_time":
                                metrics.avg_query_time_us = value
                            elif metric_name == "avg_xact_time":
                                metrics.avg_xact_time_us = value
                            elif metric_name == "total_xact":
                                metrics.total_xact_count = int(value)
                            elif metric_name == "total_query":
                                metrics.total_query_count = int(value)
                except Exception as e:
                    logger.warning(f"Failed to get metric {metric_name}: {e}")
            
            # Calculate derived metrics
            total_server = metrics.avg_server_active + metrics.avg_server_idle
            if total_server > 0:
                metrics.pool_utilization_percent = (metrics.avg_server_active / total_server) * 100
            
            max_total_server = metrics.max_server_active + metrics.avg_server_idle
            if max_total_server > 0:
                metrics.peak_utilization_percent = (metrics.max_server_active / max_total_server) * 100
            
            total_client = metrics.avg_client_active + metrics.avg_client_waiting
            if total_client > 0:
                metrics.waiting_ratio = (metrics.avg_client_waiting / total_client) * 100
            
    except Exception as e:
        logger.error(f"Error fetching Prometheus metrics: {e}")
    
    return metrics


def _classify_workload(metrics: LoadMetrics) -> str:
    """Classify workload based on metrics."""
    if metrics.max_client_active < 10:
        return "low"
    elif metrics.max_client_active < 50:
        return "moderate"
    elif metrics.max_client_active < 200:
        return "high"
    else:
        return "very_high"


def _generate_recommendations(config: Dict[str, Any], metrics: LoadMetrics) -> List[TuningRecommendation]:
    """Generate tuning recommendations based on config and metrics."""
    recommendations = []
    pgbouncer_config = config.get("pgbouncer", {})
    
    # Current values
    current_pool_size = int(pgbouncer_config.get("default_pool_size", 25))
    current_max_client = int(pgbouncer_config.get("max_client_conn", 1000))
    current_max_db_conn = int(pgbouncer_config.get("max_db_connections", 100))
    current_reserve_pool = int(pgbouncer_config.get("reserve_pool_size", 5))
    current_min_pool = int(pgbouncer_config.get("min_pool_size", 5))
    current_query_timeout = int(pgbouncer_config.get("query_timeout", 0))
    current_query_wait = int(pgbouncer_config.get("query_wait_timeout", 120))
    current_pool_mode = pgbouncer_config.get("pool_mode", "transaction")
    
    # 1. Pool Size Recommendations
    # Calculate optimal pool size based on peak active connections
    peak_active = max(metrics.max_client_active, metrics.max_server_active)
    optimal_pool_size = max(25, int(peak_active * 1.2))  # 20% headroom
    
    if metrics.avg_client_waiting > 1 and current_pool_size < optimal_pool_size:
        recommendations.append(TuningRecommendation(
            parameter="default_pool_size",
            current_value=str(current_pool_size),
            recommended_value=str(min(optimal_pool_size, 100)),
            reason=f"Detected {metrics.avg_client_waiting:.1f} avg waiting clients. Increasing pool size will reduce wait times.",
            impact="high",
            category="pool_size",
            risk_level="safe"
        ))
    
    # 2. Max Client Connections
    if metrics.max_client_active > current_max_client * 0.7:
        new_max_client = int(metrics.max_client_active * 1.5)
        recommendations.append(TuningRecommendation(
            parameter="max_client_conn",
            current_value=str(current_max_client),
            recommended_value=str(min(new_max_client, 10000)),
            reason=f"Peak client connections ({metrics.max_client_active:.0f}) approaching limit ({current_max_client}). Increase to prevent connection rejections.",
            impact="high",
            category="connections",
            risk_level="safe"
        ))
    
    # 3. Reserve Pool Size
    if metrics.max_client_waiting > current_reserve_pool:
        new_reserve = int(metrics.max_client_waiting * 1.5)
        recommendations.append(TuningRecommendation(
            parameter="reserve_pool_size",
            current_value=str(current_reserve_pool),
            recommended_value=str(min(new_reserve, 25)),
            reason=f"Max waiting clients ({metrics.max_client_waiting:.0f}) exceeds reserve pool ({current_reserve_pool}). Increase to handle burst traffic.",
            impact="medium",
            category="pool_size",
            risk_level="safe"
        ))
    
    # 4. Min Pool Size (for consistent workloads)
    if metrics.avg_server_active > current_min_pool * 2:
        new_min_pool = int(metrics.avg_server_active * 0.5)
        recommendations.append(TuningRecommendation(
            parameter="min_pool_size",
            current_value=str(current_min_pool),
            recommended_value=str(min(new_min_pool, 20)),
            reason=f"Steady workload detected. Increase min_pool_size to reduce connection establishment overhead.",
            impact="low",
            category="pool_size",
            risk_level="safe"
        ))
    
    # 5. Max DB Connections
    if metrics.max_server_active > current_max_db_conn * 0.8:
        new_max_db = int(metrics.max_server_active * 1.3)
        recommendations.append(TuningRecommendation(
            parameter="max_db_connections",
            current_value=str(current_max_db_conn),
            recommended_value=str(min(new_max_db, 500)),
            reason=f"Server connections approaching max_db_connections limit. Increase to prevent bottleneck.",
            impact="high",
            category="connections",
            risk_level="moderate"
        ))
    
    # 6. Query Timeout
    if metrics.avg_query_time_us > 30000000 and current_query_timeout == 0:  # > 30s average
        recommendations.append(TuningRecommendation(
            parameter="query_timeout",
            current_value=str(current_query_timeout),
            recommended_value="60",
            reason=f"High average query time ({metrics.avg_query_time_us/1000000:.1f}s) detected. Set query_timeout to prevent runaway queries.",
            impact="medium",
            category="timeouts",
            risk_level="careful"
        ))
    
    # 7. Query Wait Timeout
    if metrics.waiting_ratio > 20 and current_query_wait > 60:
        recommendations.append(TuningRecommendation(
            parameter="query_wait_timeout",
            current_value=str(current_query_wait),
            recommended_value="30",
            reason=f"High waiting ratio ({metrics.waiting_ratio:.1f}%). Reduce query_wait_timeout to fail fast and allow retries.",
            impact="medium",
            category="timeouts",
            risk_level="moderate"
        ))
    
    # 8. Pool Mode
    if current_pool_mode == "session" and metrics.avg_query_time_us < 1000000:  # < 1s average
        recommendations.append(TuningRecommendation(
            parameter="pool_mode",
            current_value=current_pool_mode,
            recommended_value="transaction",
            reason="Short query times detected. Switch to transaction pooling for better connection reuse.",
            impact="high",
            category="performance",
            risk_level="moderate"
        ))
    
    # 9. High utilization warning
    if metrics.pool_utilization_percent > 80:
        if not any(r.parameter == "default_pool_size" for r in recommendations):
            recommendations.append(TuningRecommendation(
                parameter="default_pool_size",
                current_value=str(current_pool_size),
                recommended_value=str(int(current_pool_size * 1.5)),
                reason=f"Pool utilization at {metrics.pool_utilization_percent:.1f}%. Increase pool size to prevent saturation.",
                impact="high",
                category="pool_size",
                risk_level="safe"
            ))
    
    return recommendations


async def _call_ai_for_analysis(
    config: Dict[str, Any],
    metrics: LoadMetrics,
    recommendations: List[TuningRecommendation],
    workload_class: str
) -> str:
    """Call AI to generate detailed analysis and summary."""
    import httpx
    import os
    
    openrouter_api_key = os.getenv("OPENROUTER_API_KEY")
    if not openrouter_api_key:
        return "AI analysis unavailable. Please configure OPENROUTER_API_KEY."
    
    # Build prompt
    system_prompt = """You are a PgBouncer performance expert. Analyze the configuration and metrics to provide:
1. A brief assessment of the current setup
2. Explanation of the most critical recommendations
3. Expected improvements after applying recommendations
4. Any additional best practices for this workload type

Keep the response concise (max 300 words). Focus on actionable insights."""

    user_prompt = f"""## Current PgBouncer Configuration
- Pool Mode: {config.get('pgbouncer', {}).get('pool_mode', 'unknown')}
- Default Pool Size: {config.get('pgbouncer', {}).get('default_pool_size', 'unknown')}
- Max Client Connections: {config.get('pgbouncer', {}).get('max_client_conn', 'unknown')}
- Max DB Connections: {config.get('pgbouncer', {}).get('max_db_connections', 'unknown')}
- Reserve Pool Size: {config.get('pgbouncer', {}).get('reserve_pool_size', 'unknown')}

## Load Metrics (Last {metrics.period_hours} hours)
- Avg Active Clients: {metrics.avg_client_active:.1f}
- Max Active Clients: {metrics.max_client_active:.1f}
- Avg Waiting Clients: {metrics.avg_client_waiting:.1f}
- Max Waiting Clients: {metrics.max_client_waiting:.1f}
- Pool Utilization: {metrics.pool_utilization_percent:.1f}%
- Peak Utilization: {metrics.peak_utilization_percent:.1f}%
- Waiting Ratio: {metrics.waiting_ratio:.1f}%
- Workload Classification: {workload_class}

## Generated Recommendations
{chr(10).join([f"- {r.parameter}: {r.current_value} → {r.recommended_value} ({r.reason})" for r in recommendations[:5]])}

Provide analysis and recommendations."""

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {openrouter_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "anthropic/claude-3-haiku",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ],
                    "max_tokens": 500,
                    "temperature": 0.3
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return data.get("choices", [{}])[0].get("message", {}).get("content", "Analysis unavailable.")
            else:
                logger.error(f"AI API error: {response.status_code} - {response.text}")
                return "AI analysis unavailable due to API error."
    except Exception as e:
        logger.error(f"AI analysis error: {e}")
        return f"AI analysis unavailable: {str(e)}"


def _generate_apply_script(recommendations: List[TuningRecommendation], config_path: str = "/etc/pgbouncer/pgbouncer.ini") -> str:
    """Generate a shell script to apply recommendations."""
    if not recommendations:
        return "# No changes recommended"
    
    lines = [
        "#!/bin/bash",
        "# PgBouncer Configuration Tuning Script",
        f"# Generated: {datetime.now(timezone.utc).isoformat()}",
        "",
        "set -e",
        f"CONFIG_FILE=\"{config_path}\"",
        "BACKUP_FILE=\"${CONFIG_FILE}.backup.$(date +%Y%m%d_%H%M%S)\"",
        "",
        "# Create backup",
        "sudo cp $CONFIG_FILE $BACKUP_FILE",
        "echo \"Backup created: $BACKUP_FILE\"",
        ""
    ]
    
    for rec in recommendations:
        param = rec.parameter
        value = rec.recommended_value
        lines.append(f"# {rec.reason}")
        lines.append(f"sudo sed -i 's/^{param}\\s*=.*/{param} = {value}/' $CONFIG_FILE")
        lines.append("")
    
    lines.extend([
        "# Reload PgBouncer",
        "sudo systemctl reload pgbouncer || sudo pkill -HUP pgbouncer",
        "echo \"PgBouncer configuration updated and reloaded.\"",
        "",
        "# Verify",
        "sudo systemctl status pgbouncer --no-pager || true"
    ])
    
    return "\n".join(lines)


@router.get("/config/ai-tuning", response_model=AITuningResponse)
async def get_ai_tuning_recommendations(
    cluster_id: str,
    hours: int = Query(24, ge=1, le=168, description="Hours of historical data to analyze"),
    db: Session = Depends(get_db)
) -> AITuningResponse:
    """
    Get AI-powered PgBouncer configuration tuning recommendations.
    
    Analyzes historical load metrics from Prometheus and current configuration
    to generate optimal tuning recommendations.
    """
    import asyncio
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster."
        )
    
    node_ip = pgbouncer_node.ip or pgbouncer_node.hostname
    
    try:
        # Read current config with timeout (using asyncio.to_thread for blocking SSH call)
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(ssh_read_file, ssh_creds, "/etc/pgbouncer/pgbouncer.ini"),
                timeout=30.0
            )
        except asyncio.TimeoutError:
            raise HTTPException(status_code=504, detail="SSH connection timeout while reading config")
        
        if not result["success"]:
            raise HTTPException(status_code=500, detail=f"Failed to read config: {result.get('error')}")
        
        config = parse_pgbouncer_ini(result["content"])
        
        # Get historical metrics from Prometheus (with timeout)
        try:
            metrics = await asyncio.wait_for(
                _get_pgbouncer_metrics(cluster_id, node_ip, hours),
                timeout=30.0
            )
        except asyncio.TimeoutError:
            # Return default metrics if Prometheus is slow
            metrics = LoadMetrics(period_hours=hours)
        
        # Classify workload
        workload_class = _classify_workload(metrics)
        
        # Generate recommendations
        recommendations = _generate_recommendations(config, metrics)
        
        # Get AI analysis (with timeout, skip if slow)
        try:
            ai_summary = await asyncio.wait_for(
                _call_ai_for_analysis(config, metrics, recommendations, workload_class),
                timeout=30.0
            )
        except asyncio.TimeoutError:
            ai_summary = "AI analysis timed out. Recommendations are based on algorithmic analysis."
        
        # Generate apply script
        apply_script = _generate_apply_script(recommendations)
        
        # Estimate improvement
        if metrics.avg_client_waiting > 0 and recommendations:
            estimated_improvement = f"Expected {min(50, int(metrics.waiting_ratio))}% reduction in client wait times"
        elif recommendations:
            estimated_improvement = "Improved connection handling and reduced latency expected"
        else:
            estimated_improvement = "Configuration is already well-optimized for current workload"
        
        return AITuningResponse(
            cluster_id=cluster_id,
            pgbouncer_node=node_ip,
            analyzed_at=datetime.now(timezone.utc).isoformat(),
            current_config=config,
            load_metrics=metrics,
            workload_classification=workload_class,
            recommendations=recommendations,
            summary=ai_summary,
            estimated_improvement=estimated_improvement,
            apply_script=apply_script
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"AI tuning error for cluster {cluster_id}: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to analyze: {str(e)}")


@router.post("/config/apply-recommendation")
async def apply_tuning_recommendation(
    cluster_id: str,
    parameter: str = Body(..., description="Parameter name to change"),
    value: str = Body(..., description="New value for the parameter"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Apply a single tuning recommendation to PgBouncer configuration.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Validate parameter name (security)
    allowed_params = [
        "default_pool_size", "min_pool_size", "reserve_pool_size",
        "max_client_conn", "max_db_connections", "max_user_connections",
        "query_timeout", "query_wait_timeout", "client_idle_timeout",
        "server_connect_timeout", "server_login_retry", "pool_mode"
    ]
    
    if parameter not in allowed_params:
        raise HTTPException(status_code=400, detail=f"Parameter '{parameter}' is not allowed to be modified via API")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(
            status_code=400,
            detail="SSH configuration not found for this cluster."
        )
    
    # Create backup
    backup_cmd = f"cp /etc/pgbouncer/pgbouncer.ini /etc/pgbouncer/pgbouncer.ini.backup.$(date +%Y%m%d_%H%M%S)"
    backup_result = ssh_execute(ssh_creds, backup_cmd, sudo=True)
    
    # Apply change using sed
    sed_cmd = f"sed -i 's/^{parameter}\\s*=.*/{parameter} = {value}/' /etc/pgbouncer/pgbouncer.ini"
    apply_result = ssh_execute(ssh_creds, sed_cmd, sudo=True)
    
    if not apply_result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to apply change: {apply_result.get('stderr')}")
    
    # Reload PgBouncer
    reload_result = ssh_execute(ssh_creds, "systemctl reload pgbouncer || pkill -HUP pgbouncer", sudo=True)
    
    return {
        "success": True,
        "parameter": parameter,
        "new_value": value,
        "backup_created": backup_result["success"],
        "config_reloaded": reload_result["success"],
        "message": f"Parameter '{parameter}' updated to '{value}' and PgBouncer reloaded",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


# =============================================================================
# Configuration Editor Endpoints
# =============================================================================

class ConfigUpdateRequest(BaseModel):
    """Request to update multiple configuration parameters"""
    parameters: Dict[str, str] = Field(..., description="Parameter name to value mapping")
    auto_reload: bool = Field(True, description="Automatically reload PgBouncer after changes")


class DatabasePoolRequest(BaseModel):
    """Request to add or update a database pool"""
    name: str = Field(..., min_length=1, max_length=64, description="Pool name")
    host: str = Field(..., description="Database host")
    port: int = Field(5432, ge=1, le=65535, description="Database port")
    dbname: str = Field(..., description="Database name")
    auth_user: Optional[str] = Field(None, description="Auth user for this pool")
    pool_size: Optional[int] = Field(None, ge=1, le=1000, description="Pool size override")
    pool_mode: Optional[str] = Field(None, description="Pool mode override (session/transaction/statement)")


# All configurable PgBouncer parameters with their types and valid ranges
PGBOUNCER_PARAMS = {
    # Pool sizing
    "default_pool_size": {"type": "int", "min": 1, "max": 10000, "default": 25, "description": "Default number of server connections per user/database pair"},
    "min_pool_size": {"type": "int", "min": 0, "max": 10000, "default": 0, "description": "Minimum number of server connections to keep"},
    "reserve_pool_size": {"type": "int", "min": 0, "max": 1000, "default": 0, "description": "Additional connections for burst traffic"},
    "reserve_pool_timeout": {"type": "float", "min": 0, "max": 3600, "default": 5, "description": "Seconds to wait before using reserve pool"},
    
    # Connection limits
    "max_client_conn": {"type": "int", "min": 1, "max": 100000, "default": 100, "description": "Maximum client connections allowed"},
    "max_db_connections": {"type": "int", "min": 0, "max": 100000, "default": 0, "description": "Maximum server connections per database (0=unlimited)"},
    "max_user_connections": {"type": "int", "min": 0, "max": 100000, "default": 0, "description": "Maximum server connections per user (0=unlimited)"},
    
    # Timeouts
    "query_timeout": {"type": "float", "min": 0, "max": 86400, "default": 0, "description": "Query timeout in seconds (0=disabled)"},
    "query_wait_timeout": {"type": "float", "min": 0, "max": 86400, "default": 120, "description": "Max time to wait for a connection"},
    "client_idle_timeout": {"type": "float", "min": 0, "max": 86400, "default": 0, "description": "Disconnect idle clients after seconds (0=disabled)"},
    "client_login_timeout": {"type": "float", "min": 0, "max": 3600, "default": 60, "description": "Max time for client to login"},
    "server_connect_timeout": {"type": "float", "min": 0, "max": 3600, "default": 15, "description": "Timeout for server connection"},
    "server_idle_timeout": {"type": "float", "min": 0, "max": 86400, "default": 600, "description": "Close idle server connections after seconds"},
    "server_login_retry": {"type": "float", "min": 0, "max": 3600, "default": 15, "description": "Wait time before retrying server connect"},
    "server_lifetime": {"type": "float", "min": 0, "max": 86400, "default": 3600, "description": "Close server connections after seconds"},
    "server_check_delay": {"type": "float", "min": 0, "max": 3600, "default": 30, "description": "Time between server health checks"},
    
    # Pool mode
    "pool_mode": {"type": "enum", "values": ["session", "transaction", "statement"], "default": "session", "description": "Connection pooling mode"},
    
    # Logging
    "log_connections": {"type": "bool", "default": 1, "description": "Log client connects/disconnects"},
    "log_disconnections": {"type": "bool", "default": 1, "description": "Log client disconnections"},
    "log_pooler_errors": {"type": "bool", "default": 1, "description": "Log pooler errors"},
    "log_stats": {"type": "bool", "default": 1, "description": "Log statistics periodically"},
    "stats_period": {"type": "int", "min": 1, "max": 3600, "default": 60, "description": "Statistics logging interval"},
    
    # TCP settings
    "tcp_keepalive": {"type": "bool", "default": 1, "description": "Enable TCP keepalive"},
    "tcp_keepcnt": {"type": "int", "min": 0, "max": 100, "default": 0, "description": "TCP keepalive count"},
    "tcp_keepidle": {"type": "int", "min": 0, "max": 7200, "default": 0, "description": "TCP keepalive idle time"},
    "tcp_keepintvl": {"type": "int", "min": 0, "max": 600, "default": 0, "description": "TCP keepalive interval"},
    
    # Advanced
    "ignore_startup_parameters": {"type": "string", "default": "", "description": "Parameters to ignore from client"},
    "disable_pqexec": {"type": "bool", "default": 0, "description": "Disable Simple Query protocol"},
    "application_name_add_host": {"type": "bool", "default": 0, "description": "Add client host to application_name"},
}


@router.get("/config/parameters")
async def get_config_parameters(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get all configurable PgBouncer parameters with their current values,
    defaults, and valid ranges.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(status_code=400, detail="SSH configuration not found")
    
    # Read current config
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/pgbouncer.ini")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {result.get('error')}")
    
    config = parse_pgbouncer_ini(result["content"])
    current_pgbouncer = config.get("pgbouncer", {})
    
    # Build parameter list with current values
    parameters = []
    for param_name, param_info in PGBOUNCER_PARAMS.items():
        current_value = current_pgbouncer.get(param_name, param_info.get("default", ""))
        parameters.append({
            "name": param_name,
            "current_value": str(current_value),
            "default_value": str(param_info.get("default", "")),
            "type": param_info["type"],
            "description": param_info.get("description", ""),
            "min": param_info.get("min"),
            "max": param_info.get("max"),
            "values": param_info.get("values"),
        })
    
    return {
        "cluster_id": cluster_id,
        "pgbouncer_node": ssh_creds["host"],
        "parameters": parameters,
        "databases": config.get("databases", {}),
    }


@router.put("/config/parameters")
async def update_config_parameters(
    cluster_id: str,
    request: ConfigUpdateRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Update multiple PgBouncer configuration parameters at once.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Validate all parameters
    for param_name, value in request.parameters.items():
        if param_name not in PGBOUNCER_PARAMS:
            raise HTTPException(status_code=400, detail=f"Unknown parameter: {param_name}")
        
        param_info = PGBOUNCER_PARAMS[param_name]
        
        # Type validation
        if param_info["type"] == "int":
            try:
                int_val = int(value)
                if param_info.get("min") is not None and int_val < param_info["min"]:
                    raise HTTPException(status_code=400, detail=f"{param_name} must be >= {param_info['min']}")
                if param_info.get("max") is not None and int_val > param_info["max"]:
                    raise HTTPException(status_code=400, detail=f"{param_name} must be <= {param_info['max']}")
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{param_name} must be an integer")
        
        elif param_info["type"] == "float":
            try:
                float_val = float(value)
                if param_info.get("min") is not None and float_val < param_info["min"]:
                    raise HTTPException(status_code=400, detail=f"{param_name} must be >= {param_info['min']}")
                if param_info.get("max") is not None and float_val > param_info["max"]:
                    raise HTTPException(status_code=400, detail=f"{param_name} must be <= {param_info['max']}")
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{param_name} must be a number")
        
        elif param_info["type"] == "enum":
            if value not in param_info["values"]:
                raise HTTPException(status_code=400, detail=f"{param_name} must be one of: {param_info['values']}")
        
        elif param_info["type"] == "bool":
            if value.lower() not in ["0", "1", "true", "false", "yes", "no", "on", "off"]:
                raise HTTPException(status_code=400, detail=f"{param_name} must be a boolean value")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(status_code=400, detail="SSH configuration not found")
    
    # Create backup
    backup_cmd = "cp /etc/pgbouncer/pgbouncer.ini /etc/pgbouncer/pgbouncer.ini.backup.$(date +%Y%m%d_%H%M%S)"
    backup_result = ssh_execute(ssh_creds, backup_cmd, sudo=True)
    
    # Apply each parameter change
    updated = []
    failed = []
    for param_name, value in request.parameters.items():
        # Escape special characters in value for sed
        escaped_value = value.replace("/", "\\/").replace("&", "\\&")
        sed_cmd = f"sed -i 's/^{param_name}\\s*=.*/{param_name} = {escaped_value}/' /etc/pgbouncer/pgbouncer.ini"
        result = ssh_execute(ssh_creds, sed_cmd, sudo=True)
        
        if result["success"]:
            updated.append(param_name)
        else:
            failed.append({"parameter": param_name, "error": result.get("stderr", "Unknown error")})
    
    # Reload if requested and there were successful updates
    reload_success = False
    if request.auto_reload and updated:
        reload_result = ssh_execute(ssh_creds, "systemctl reload pgbouncer || pkill -HUP pgbouncer", sudo=True)
        reload_success = reload_result["success"]
    
    return {
        "success": len(failed) == 0,
        "updated": updated,
        "failed": failed,
        "backup_created": backup_result["success"],
        "config_reloaded": reload_success,
        "message": f"Updated {len(updated)} parameters" + (f", {len(failed)} failed" if failed else ""),
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.post("/config/databases")
async def add_database_pool(
    cluster_id: str,
    request: DatabasePoolRequest,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Add or update a database pool in PgBouncer configuration.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Validate pool name
    if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', request.name):
        raise HTTPException(status_code=400, detail="Invalid pool name. Use alphanumeric characters and underscores only.")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(status_code=400, detail="SSH configuration not found")
    
    # Read current config
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/pgbouncer.ini")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {result.get('error')}")
    
    # Build connection string
    conn_parts = [f"host={request.host}", f"port={request.port}", f"dbname={request.dbname}"]
    if request.auth_user:
        conn_parts.append(f"auth_user={request.auth_user}")
    if request.pool_size:
        conn_parts.append(f"pool_size={request.pool_size}")
    if request.pool_mode:
        conn_parts.append(f"pool_mode={request.pool_mode}")
    
    connection_string = " ".join(conn_parts)
    new_entry = f"{request.name} = {connection_string}"
    
    # Create backup
    backup_cmd = "cp /etc/pgbouncer/pgbouncer.ini /etc/pgbouncer/pgbouncer.ini.backup.$(date +%Y%m%d_%H%M%S)"
    ssh_execute(ssh_creds, backup_cmd, sudo=True)
    
    # Check if database already exists and update or add
    lines = result["content"].split("\n")
    new_lines = []
    found = False
    in_databases = False
    
    for line in lines:
        stripped = line.strip()
        
        if stripped == "[databases]":
            in_databases = True
            new_lines.append(line)
            continue
        
        if stripped.startswith("[") and stripped != "[databases]":
            # New section starts
            if in_databases and not found:
                # Add new database entry before next section
                new_lines.append(new_entry)
                found = True
            in_databases = False
        
        if in_databases and stripped.startswith(f"{request.name} =") or stripped.startswith(f"{request.name}="):
            # Replace existing entry
            new_lines.append(new_entry)
            found = True
            continue
        
        new_lines.append(line)
    
    # If database section exists but entry wasn't found, add at end of file
    if not found:
        # Find [databases] section and add after it
        for i, line in enumerate(new_lines):
            if line.strip() == "[databases]":
                new_lines.insert(i + 1, new_entry)
                found = True
                break
    
    # Write updated config
    new_content = "\n".join(new_lines)
    write_result = ssh_write_file(ssh_creds, "/etc/pgbouncer/pgbouncer.ini", new_content, owner="postgres", mode="0640")
    
    if not write_result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to write config: {write_result.get('error')}")
    
    # Reload PgBouncer
    reload_result = ssh_execute(ssh_creds, "systemctl reload pgbouncer || pkill -HUP pgbouncer", sudo=True)
    
    return {
        "success": True,
        "pool_name": request.name,
        "connection_string": connection_string,
        "action": "updated" if found else "added",
        "config_reloaded": reload_result["success"],
        "message": f"Database pool '{request.name}' {'updated' if found else 'added'} successfully",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.delete("/config/databases/{pool_name}")
async def delete_database_pool(
    cluster_id: str,
    pool_name: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Delete a database pool from PgBouncer configuration.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(status_code=400, detail="SSH configuration not found")
    
    # Read current config
    result = ssh_read_file(ssh_creds, "/etc/pgbouncer/pgbouncer.ini")
    if not result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to read config: {result.get('error')}")
    
    # Create backup
    backup_cmd = "cp /etc/pgbouncer/pgbouncer.ini /etc/pgbouncer/pgbouncer.ini.backup.$(date +%Y%m%d_%H%M%S)"
    ssh_execute(ssh_creds, backup_cmd, sudo=True)
    
    # Remove database entry
    lines = result["content"].split("\n")
    new_lines = []
    found = False
    
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(f"{pool_name} =") or stripped.startswith(f"{pool_name}="):
            found = True
            continue  # Skip this line
        new_lines.append(line)
    
    if not found:
        raise HTTPException(status_code=404, detail=f"Database pool '{pool_name}' not found")
    
    # Write updated config
    new_content = "\n".join(new_lines)
    write_result = ssh_write_file(ssh_creds, "/etc/pgbouncer/pgbouncer.ini", new_content, owner="postgres", mode="0640")
    
    if not write_result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to write config: {write_result.get('error')}")
    
    # Reload PgBouncer
    reload_result = ssh_execute(ssh_creds, "systemctl reload pgbouncer || pkill -HUP pgbouncer", sudo=True)
    
    return {
        "success": True,
        "pool_name": pool_name,
        "config_reloaded": reload_result["success"],
        "message": f"Database pool '{pool_name}' deleted successfully",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }


@router.get("/config/backups")
async def list_config_backups(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    List available configuration backups.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(status_code=400, detail="SSH configuration not found")
    
    # List backup files
    result = ssh_execute(ssh_creds, "ls -la /etc/pgbouncer/pgbouncer.ini.backup.* 2>/dev/null || echo 'No backups'", sudo=True)
    
    backups = []
    if result["success"] and "No backups" not in result["stdout"]:
        for line in result["stdout"].strip().split("\n"):
            parts = line.split()
            if len(parts) >= 9:
                filename = parts[-1]
                timestamp = filename.replace("/etc/pgbouncer/pgbouncer.ini.backup.", "")
                backups.append({
                    "filename": filename,
                    "timestamp": timestamp,
                    "size": parts[4],
                    "date": f"{parts[5]} {parts[6]} {parts[7]}"
                })
    
    return {
        "cluster_id": cluster_id,
        "pgbouncer_node": ssh_creds["host"],
        "backups": backups
    }


@router.post("/config/restore/{backup_timestamp}")
async def restore_config_backup(
    cluster_id: str,
    backup_timestamp: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Restore a configuration backup.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="PgBouncer management only available for PostgreSQL clusters")
    
    # Find PgBouncer node
    pgbouncer_node = get_pgbouncer_node(cluster_id, db)
    if not pgbouncer_node:
        raise HTTPException(status_code=404, detail="PgBouncer node not found")
    
    # Get SSH credentials
    ssh_creds = get_ssh_credentials(cluster, pgbouncer_node, db)
    if not ssh_creds.get("host"):
        raise HTTPException(status_code=400, detail="PgBouncer node has no IP or hostname")
    
    if not ssh_creds.get("user") or (not ssh_creds.get("key_path") and not ssh_creds.get("password")):
        raise HTTPException(status_code=400, detail="SSH configuration not found")
    
    backup_file = f"/etc/pgbouncer/pgbouncer.ini.backup.{backup_timestamp}"
    
    # Check if backup exists
    check_result = ssh_execute(ssh_creds, f"test -f {backup_file} && echo 'exists'", sudo=True)
    if "exists" not in check_result["stdout"]:
        raise HTTPException(status_code=404, detail=f"Backup not found: {backup_timestamp}")
    
    # Create backup of current config before restore
    pre_restore_backup = "cp /etc/pgbouncer/pgbouncer.ini /etc/pgbouncer/pgbouncer.ini.pre_restore.$(date +%Y%m%d_%H%M%S)"
    ssh_execute(ssh_creds, pre_restore_backup, sudo=True)
    
    # Restore backup
    restore_cmd = f"cp {backup_file} /etc/pgbouncer/pgbouncer.ini && chown postgres:postgres /etc/pgbouncer/pgbouncer.ini"
    restore_result = ssh_execute(ssh_creds, restore_cmd, sudo=True)
    
    if not restore_result["success"]:
        raise HTTPException(status_code=500, detail=f"Failed to restore: {restore_result.get('stderr')}")
    
    # Reload PgBouncer
    reload_result = ssh_execute(ssh_creds, "systemctl reload pgbouncer || pkill -HUP pgbouncer", sudo=True)
    
    return {
        "success": True,
        "restored_from": backup_timestamp,
        "config_reloaded": reload_result["success"],
        "message": f"Configuration restored from backup {backup_timestamp}",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
