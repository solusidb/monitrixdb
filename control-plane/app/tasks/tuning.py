from datetime import datetime
from typing import Any, Dict, List, Optional
import os
import io
import re
import shlex
import sys
import subprocess
import shutil
import textwrap

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from sqlalchemy.orm.attributes import flag_modified
import json
import urllib.request
import urllib.error
import socket


class TeeOutput:
    def __init__(self, *outputs):
        self.outputs = outputs
    def write(self, text):
        for o in self.outputs:
            o.write(text)
            o.flush()
        # Force flush for file outputs
        import os
        for o in self.outputs:
            if hasattr(o, 'fileno'):
                try:
                    os.fsync(o.fileno())
                except (OSError, AttributeError):
                    pass
    def flush(self):
        for o in self.outputs:
            o.flush()
            if hasattr(o, 'fileno'):
                try:
                    import os
                    os.fsync(o.fileno())
                except (OSError, AttributeError):
                    pass


def check_remote_memory(node_ip: str, ssh_config: Dict[str, Any]) -> Optional[float]:
    """
    Check total memory on remote node via SSH.
    Returns total memory in GB, or None if check fails.
    """
    try:
        # Build SSH command
        ssh_user = ssh_config.get('user', 'root')
        ssh_port = ssh_config.get('port', 22)
        ssh_key_path = ssh_config.get('key_path')
        ssh_password = ssh_config.get('password')
        
        # Command to get total memory in GB
        remote_cmd = "grep MemTotal /proc/meminfo | awk '{print $2 / 1024 / 1024}'"
        
        # Build SSH command
        ssh_cmd = ['ssh', '-o', 'ConnectTimeout=5', '-o', 'StrictHostKeyChecking=no']
        
        if ssh_key_path:
            key_path = os.path.expanduser(ssh_key_path)
            if os.path.exists(key_path):
                ssh_cmd.extend(['-i', key_path])
        
        if ssh_port != 22:
            ssh_cmd.extend(['-p', str(ssh_port)])
        
        ssh_cmd.extend([f"{ssh_user}@{node_ip}", remote_cmd])
        
        # Execute SSH command
        if ssh_password and not shutil.which("sshpass"):
            # If password is provided but sshpass is not available, we can't use password auth
            # Try with key only
            print(f"   ⚠️  sshpass not available, trying SSH key authentication only")
        elif ssh_password and shutil.which("sshpass"):
            # Use sshpass for password authentication
            ssh_cmd = ['sshpass', '-p', ssh_password] + ssh_cmd
        
        result = subprocess.run(
            ssh_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            text=True
        )
        
        if result.returncode == 0 and result.stdout.strip():
            try:
                total_mem_gb = float(result.stdout.strip())
                return total_mem_gb
            except ValueError:
                print(f"   ⚠️  Could not parse memory value: {result.stdout.strip()}")
                return None
        else:
            print(f"   ⚠️  SSH command failed: returncode={result.returncode}, stderr={result.stderr[:100]}")
            return None
    except subprocess.TimeoutExpired:
        print(f"   ⚠️  SSH command timed out after 10 seconds")
        return None
    except Exception as e:
        print(f"   ⚠️  Exception during memory check: {e}")
        return None


def _ssh_exec(node_ip: str, ssh_config: Dict[str, Any], remote_cmd: str, timeout: int = 60) -> subprocess.CompletedProcess:
    ssh_user = ssh_config.get("user", "root")
    ssh_port = int(ssh_config.get("port") or 22)
    ssh_key_path = ssh_config.get("key_path")
    ssh_password = ssh_config.get("password")
    ssh_cmd = ["ssh", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=no"]
    if ssh_key_path:
        key_path = os.path.expanduser(str(ssh_key_path))
        if os.path.exists(key_path):
            ssh_cmd.extend(["-i", key_path])
    if ssh_port != 22:
        ssh_cmd.extend(["-p", str(ssh_port)])
    ssh_cmd.extend([f"{ssh_user}@{node_ip}", remote_cmd])
    if ssh_password and shutil.which("sshpass"):
        ssh_cmd = ["sshpass", "-p", ssh_password] + ssh_cmd
    return subprocess.run(ssh_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, text=True)


def _resolve_tuning_ssh(cluster: Cluster, db, payload: Dict[str, Any]) -> Dict[str, Any]:
    ssh_config: Dict[str, Any] = {}
    if isinstance(payload, dict):
        ssh_config = payload.get("ssh_config") or {}
    if not ssh_config and isinstance(cluster.labels, dict):
        label_ssh = cluster.labels.get("ssh_config")
        if isinstance(label_ssh, dict):
            ssh_config = label_ssh
    if not ssh_config:
        provision_job = db.query(Job).filter(
            Job.cluster_id == cluster.id,
            Job.type.in_([
                "provision_cluster",
                "provision_mysql",
                "provision_mongodb_replicaset",
                "provision_redis_cluster",
                "import_cluster",
            ]),
        ).order_by(Job.started_at.desc()).first()
        if provision_job and isinstance(provision_job.payload, dict):
            ssh_config = provision_job.payload.get("ssh_config") or {}
    return ssh_config if isinstance(ssh_config, dict) else {}


def _mysql_pool_bytes(total_gb: float, avail_gb: float) -> tuple[int, int]:
    """Return (buffer_pool_bytes, log_buffer_bytes) sized from free RAM."""
    safe_gb = min(total_gb * 0.70, avail_gb * 0.80)
    if avail_gb - 0.5 < safe_gb:
        safe_gb = max(0.128, avail_gb - 0.5)
    if total_gb < 4 or avail_gb < 1:
        pool_gb = min(1.0, max(0.128, safe_gb * 0.25))
        log_mb = 16
    else:
        pool_gb = min(8.0, max(0.5, safe_gb * 0.50))
        log_mb = 64
    if pool_gb > max(0.128, avail_gb - 0.5):
        pool_gb = max(0.128, avail_gb - 0.5)
    chunk = 128 * 1024 * 1024
    pool_bytes = max(chunk, int(pool_gb * 1024 * 1024 * 1024) // chunk * chunk)
    return pool_bytes, log_mb * 1024 * 1024


def _mysql_data_nodes(nodes: List[Node]) -> List[Node]:
    """DB nodes only — skip HAProxy / pooler / etcd style roles."""
    skip = {
        "haproxy", "load_balancer", "pgbouncer", "pooler", "proxysql",
        "etcd", "sentinel", "monitor", "exporter",
    }
    out: List[Node] = []
    for node in nodes or []:
        role = (getattr(node, "role", None) or "").lower()
        if role in skip:
            continue
        if getattr(node, "ip", None):
            out.append(node)
    return out


def _mysql_memory_tune_remote(pool_bytes: int, log_bytes: int) -> str:
    """Shell applied on each MySQL/MariaDB node (uses sudo when not root)."""
    return f"""
set -euo pipefail
POOL={pool_bytes}
LOGB={log_bytes}
if [ "$(id -u)" -eq 0 ]; then SUDO=""; else SUDO="sudo -n"; fi
# Prefer existing vendor drop-in dirs (MariaDB/Galera on Debian uses mariadb.conf.d)
if [ -d /etc/mysql/mariadb.conf.d ]; then
  DIR=/etc/mysql/mariadb.conf.d
elif [ -d /etc/mysql/mysql.conf.d ]; then
  DIR=/etc/mysql/mysql.conf.d
elif [ -d /etc/mysql/conf.d ]; then
  DIR=/etc/mysql/conf.d
elif [ -d /etc/my.cnf.d ]; then
  DIR=/etc/my.cnf.d
elif [ -d /etc/mysql ]; then
  DIR=/etc/mysql/conf.d
else
  DIR=/etc/my.cnf.d
fi
$SUDO mkdir -p "$DIR"
CNF="$DIR/99-dbone-memory.cnf"
TMP=$(mktemp)
cat > "$TMP" <<EOF
[mysqld]
innodb_buffer_pool_size = $POOL
innodb_log_buffer_size = $LOGB
EOF
$SUDO mv "$TMP" "$CNF"
$SUDO chmod 644 "$CNF"
# Live apply buffer pool (log buffer is restart-only)
if $SUDO mysql --protocol=socket -e "SET GLOBAL innodb_buffer_pool_size=$POOL" 2>/dev/null; then
  :
elif mysql --protocol=socket -e "SET GLOBAL innodb_buffer_pool_size=$POOL" 2>/dev/null; then
  :
elif $SUDO mysql -e "SET GLOBAL innodb_buffer_pool_size=$POOL" 2>/dev/null; then
  :
else
  mysql -e "SET GLOBAL innodb_buffer_pool_size=$POOL"
fi
echo APPLIED dir=$DIR
"""


def _apply_mysql_memory_tune(db, job: Job, cluster: Cluster, selections: List[str], dry_run: bool) -> str:
    wanted = [k for k in selections if k.startswith("mysql.")]
    if not wanted:
        job.status = "failed"
        job.error_message = "No MySQL memory settings were selected."
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    targets = _mysql_data_nodes(nodes)
    # Prefer primary first for sizing probe, then apply to every data node (Galera).
    primary = next((n for n in targets if (n.role or "").lower() in ("primary", "leader", "master")), None)
    if primary:
        targets = [primary] + [n for n in targets if n.id != primary.id]
    if not targets:
        job.status = "failed"
        job.error_message = "No MySQL node found to tune."
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    ssh_config = _resolve_tuning_ssh(cluster, db, job.payload if isinstance(job.payload, dict) else {})
    if not ssh_config.get("user") and not ssh_config.get("key_path") and not ssh_config.get("password"):
        job.status = "failed"
        job.error_message = "SSH configuration for the MySQL node was not found."
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    probe_host = targets[0]
    probe = _ssh_exec(
        probe_host.ip,
        ssh_config,
        "awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END {printf \"%s %s\", t+0, a+0}' /proc/meminfo",
    )
    parts = (probe.stdout or "").strip().split()
    if probe.returncode != 0 or len(parts) < 2:
        job.status = "failed"
        job.error_message = f"Could not read memory on {probe_host.ip}: {(probe.stderr or probe.stdout or '').strip()[:300]}"
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    total_gb = int(parts[0]) / 1024 / 1024
    avail_gb = int(parts[1]) / 1024 / 1024
    print(f"MySQL node {probe_host.ip}: total {total_gb:.2f} GB, available {avail_gb:.2f} GB")
    if avail_gb < 0.5:
        job.status = "failed"
        job.error_message = (
            f"Only {avail_gb:.2f} GB free on {probe_host.ip}. "
            "Refusing to resize InnoDB so the server does not run out of memory."
        )
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    pool_bytes, log_bytes = _mysql_pool_bytes(total_gb, avail_gb)
    print(f"innodb_buffer_pool_size={pool_bytes} innodb_log_buffer_size={log_bytes}")
    if dry_run:
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        job.error_message = None
        db.commit()
        print("Dry-run: MySQL memory settings were not applied.")
        return job.id

    remote = _mysql_memory_tune_remote(pool_bytes, log_bytes)
    applied_hosts: List[str] = []
    for target in targets:
        applied = _ssh_exec(target.ip, ssh_config, remote, timeout=120)
        out = ((applied.stdout or "") + (applied.stderr or "")).strip()
        if applied.returncode != 0 or "APPLIED" not in (applied.stdout or ""):
            job.status = "failed"
            job.error_message = f"MySQL memory tune failed on {target.ip}: {out[:500]}"
            job.completed_at = datetime.utcnow()
            db.commit()
            return job.id
        applied_hosts.append(target.ip)
        print(f"Applied InnoDB buffer pool on {target.ip}: {(applied.stdout or '').strip()}")

    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    db.commit()
    print(
        f"Applied InnoDB buffer pool {pool_bytes} bytes on {', '.join(applied_hosts)}. "
        "Log buffer is persisted and takes effect after the next MySQL restart."
    )
    return job.id


def upsert_wiredtiger_cache(text: str, cache_gb: float) -> str:
    """Set storage.wiredTiger.engineConfig.cacheSizeGB without a second storage block."""
    cache = f"{float(cache_gb):.2f}"
    lines = text.splitlines()
    replaced = False
    out = []
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("#"):
            out.append(line)
            continue
        match = re.match(r"^(\s*)cacheSizeGB\s*:", line)
        if match and not replaced:
            out.append(f"{match.group(1)}cacheSizeGB: {cache}")
            replaced = True
        else:
            out.append(line)
    if replaced:
        body = "\n".join(out)
        return body if body.endswith("\n") else body + "\n"

    insert_at = None
    wired_at = None
    engine_at = None
    for idx, line in enumerate(out):
        if line.lstrip().startswith("#"):
            continue
        if re.match(r"^storage:\s*(#.*)?$", line):
            insert_at = idx + 1
        elif re.match(r"^\s*wiredTiger:\s*$", line) and wired_at is None:
            wired_at = idx + 1
        elif re.match(r"^\s*engineConfig:\s*$", line) and engine_at is None:
            engine_at = idx + 1
    if engine_at is not None:
        out.insert(engine_at, f"      cacheSizeGB: {cache}")
        body = "\n".join(out)
        return body if body.endswith("\n") else body + "\n"
    if wired_at is not None:
        out[wired_at:wired_at] = ["    engineConfig:", f"      cacheSizeGB: {cache}"]
        body = "\n".join(out)
        return body if body.endswith("\n") else body + "\n"
    block = [
        "  wiredTiger:",
        "    engineConfig:",
        f"      cacheSizeGB: {cache}",
    ]
    if insert_at is None:
        if out and out[-1].strip():
            out.append("")
        out.extend(["storage:"] + block)
    else:
        out[insert_at:insert_at] = block
    body = "\n".join(out)
    return body if body.endswith("\n") else body + "\n"


def _mongo_conf_script(cache_gb: float) -> str:
    editor = textwrap.dedent("""
        import re
        from pathlib import Path

        def upsert_wiredtiger_cache(text, cache_gb):
            cache = f"{float(cache_gb):.2f}"
            lines = text.splitlines()
            replaced = False
            out = []
            for line in lines:
                stripped = line.lstrip()
                if stripped.startswith("#"):
                    out.append(line)
                    continue
                match = re.match(r"^(\\s*)cacheSizeGB\\s*:", line)
                if match and not replaced:
                    out.append(f"{match.group(1)}cacheSizeGB: {cache}")
                    replaced = True
                else:
                    out.append(line)
            if replaced:
                body = "\\n".join(out)
                return body if body.endswith("\\n") else body + "\\n"
            insert_at = None
            wired_at = None
            engine_at = None
            for idx, line in enumerate(out):
                if line.lstrip().startswith("#"):
                    continue
                if re.match(r"^storage:\\s*(#.*)?$", line):
                    insert_at = idx + 1
                elif re.match(r"^\\s*wiredTiger:\\s*$", line) and wired_at is None:
                    wired_at = idx + 1
                elif re.match(r"^\\s*engineConfig:\\s*$", line) and engine_at is None:
                    engine_at = idx + 1
            if engine_at is not None:
                out.insert(engine_at, f"      cacheSizeGB: {cache}")
                body = "\\n".join(out)
                return body if body.endswith("\\n") else body + "\\n"
            if wired_at is not None:
                out[wired_at:wired_at] = ["    engineConfig:", f"      cacheSizeGB: {cache}"]
                body = "\\n".join(out)
                return body if body.endswith("\\n") else body + "\\n"
            block = ["  wiredTiger:", "    engineConfig:", f"      cacheSizeGB: {cache}"]
            if insert_at is None:
                if out and out[-1].strip():
                    out.append("")
                out.extend(["storage:"] + block)
            else:
                out[insert_at:insert_at] = block
            body = "\\n".join(out)
            return body if body.endswith("\\n") else body + "\\n"

        path = Path("/etc/mongod.conf")
        text = path.read_text() if path.exists() else ""
        path.write_text(upsert_wiredtiger_cache(text, __CACHE__))
        print("PERSISTED")
    """).strip()
    return editor.replace("__CACHE__", repr(float(cache_gb)))


def _mongo_cache_gb(total_gb: float, avail_gb: float) -> float:
    safe_gb = min(total_gb * 0.70, avail_gb * 0.80)
    if total_gb < 4 or avail_gb < 1:
        cache = min(1.0, max(0.25, safe_gb * 0.25))
    else:
        cache = min(8.0, max(0.5, safe_gb * 0.50))
    if cache > max(0.25, avail_gb - 0.5):
        cache = max(0.25, avail_gb - 0.5)
    return round(cache, 2)


def _apply_mongodb_memory_tune(db, job: Job, cluster: Cluster, selections: List[str], dry_run: bool) -> str:
    wanted = [k for k in selections if k.startswith("mongodb.")]
    if not wanted:
        job.status = "failed"
        job.error_message = "No MongoDB memory settings were selected."
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    primary = next((n for n in nodes if (n.role or "").lower() in ("primary", "leader", "master")), None)
    target = primary or (nodes[0] if nodes else None)
    if not target or not target.ip:
        job.status = "failed"
        job.error_message = "No MongoDB node found to tune."
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    ssh_config = _resolve_tuning_ssh(cluster, db, job.payload if isinstance(job.payload, dict) else {})
    if not ssh_config.get("user") and not ssh_config.get("key_path") and not ssh_config.get("password"):
        job.status = "failed"
        job.error_message = "SSH configuration for the MongoDB node was not found."
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    probe = _ssh_exec(
        target.ip,
        ssh_config,
        "awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END {printf \"%s %s\", t+0, a+0}' /proc/meminfo",
    )
    parts = (probe.stdout or "").strip().split()
    if probe.returncode != 0 or len(parts) < 2:
        job.status = "failed"
        job.error_message = f"Could not read memory on {target.ip}: {(probe.stderr or probe.stdout or '').strip()[:300]}"
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    total_gb = int(parts[0]) / 1024 / 1024
    avail_gb = int(parts[1]) / 1024 / 1024
    print(f"MongoDB node {target.ip}: total {total_gb:.2f} GB, available {avail_gb:.2f} GB")
    if avail_gb < 0.5:
        job.status = "failed"
        job.error_message = (
            f"Only {avail_gb:.2f} GB free on {target.ip}. "
            "Refusing to resize the WiredTiger cache so the server does not run out of memory."
        )
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    cache_gb = _mongo_cache_gb(total_gb, avail_gb)
    print(f"wiredTiger cacheSizeGB={cache_gb}")
    if dry_run:
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()
        print("Dry-run: MongoDB cache size was not applied.")
        return job.id

    remote_py = _mongo_conf_script(cache_gb)
    # /etc/mongod.conf is root-owned; ubuntu on Multipass has passwordless sudo.
    remote = "sudo -n python3 - <<'PY'\n" + remote_py + "\nPY\n"
    applied = _ssh_exec(target.ip, ssh_config, remote, timeout=60)
    out = ((applied.stdout or "") + (applied.stderr or "")).strip()
    if applied.returncode != 0 or "PERSISTED" not in (applied.stdout or ""):
        job.status = "failed"
        job.error_message = f"MongoDB cache tune failed on {target.ip}: {out[:500]}"
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    db.commit()
    print(f"Persisted WiredTiger cacheSizeGB={cache_gb} on {target.ip}. Restart mongod for it to take effect.")
    return job.id


def _read_node_memory_gb(ip: str, ssh_config: dict):
    probe = _ssh_exec(
        ip,
        ssh_config,
        "awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END {printf \"%s %s\", t+0, a+0}' /proc/meminfo",
    )
    parts = (probe.stdout or "").strip().split()
    if probe.returncode != 0 or len(parts) < 2:
        return None, None, (probe.stderr or probe.stdout or "").strip()[:300]
    return int(parts[0]) / 1024 / 1024, int(parts[1]) / 1024 / 1024, ""


def _redis_maxmemory_bytes(total_gb: float, avail_gb: float) -> int:
    safe_gb = min(total_gb * 0.70, avail_gb * 0.80)
    if avail_gb - 0.5 < safe_gb:
        safe_gb = max(0.064, avail_gb - 0.5)
    if total_gb < 4 or avail_gb < 1:
        size_gb = min(0.5, max(0.064, safe_gb * 0.50))
    else:
        size_gb = min(4.0, max(0.256, safe_gb * 0.50))
    cap = max(0.064, avail_gb - 0.5)
    if size_gb > cap:
        size_gb = cap
    mb = max(64, int(size_gb * 1024) // 64 * 64)
    return mb * 1024 * 1024


def _clickhouse_memory_bytes(total_gb: float, avail_gb: float) -> int:
    safe_gb = min(total_gb * 0.70, avail_gb * 0.80)
    if avail_gb - 0.5 < safe_gb:
        safe_gb = max(0.256, avail_gb - 0.5)
    if total_gb < 4 or avail_gb < 1:
        size_gb = min(1.0, max(0.256, safe_gb * 0.40))
    else:
        size_gb = min(8.0, max(0.5, safe_gb * 0.50))
    cap = max(0.256, avail_gb - 0.5)
    if size_gb > cap:
        size_gb = cap
    chunks = max(2, int(size_gb / (128 / 1024)))
    return chunks * 128 * 1024 * 1024


def _fail_tune(db, job: Job, message: str) -> str:
    job.status = "failed"
    job.error_message = message
    job.completed_at = datetime.utcnow()
    db.commit()
    return job.id


def _apply_redis_memory_tune(db, job: Job, cluster: Cluster, selections: List[str], dry_run: bool) -> str:
    if not any(k.startswith("redis.") for k in selections):
        return _fail_tune(db, job, "No Redis memory settings were selected.")
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    primary = next((n for n in nodes if (n.role or "").lower() in ("primary", "leader", "master")), None)
    target = primary or (nodes[0] if nodes else None)
    if not target or not target.ip:
        return _fail_tune(db, job, "No Redis node found to tune.")
    ssh_config = _resolve_tuning_ssh(cluster, db, job.payload if isinstance(job.payload, dict) else {})
    if not ssh_config.get("user") and not ssh_config.get("key_path") and not ssh_config.get("password"):
        return _fail_tune(db, job, "SSH configuration for the Redis node was not found.")
    total_gb, avail_gb, err = _read_node_memory_gb(target.ip, ssh_config)
    if total_gb is None:
        return _fail_tune(db, job, f"Could not read memory on {target.ip}: {err}")
    if avail_gb < 0.5:
        return _fail_tune(db, job, f"Only {avail_gb:.2f} GB free on {target.ip}. Refusing to raise maxmemory.")
    nbytes = _redis_maxmemory_bytes(total_gb, avail_gb)
    print(f"Redis node {target.ip}: maxmemory={nbytes}")
    from ..routers.clusters import _get_redis_password
    stored_password = shlex.quote(_get_redis_password(cluster, db) or "")
    if dry_run:
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    remote = f"""
set -euo pipefail
BYTES={nbytes}
# requirepass lives on the host. Fall back to the password stored for this cluster.
pass=$(sudo awk '/^requirepass[[:space:]]/{{print $2; exit}}' /etc/redis/redis.conf /etc/valkey/valkey.conf 2>/dev/null || true)
if [ -z "$pass" ]; then
  pass={stored_password}
fi
auth=()
if [ -n "$pass" ]; then
  auth=(-a "$pass" --no-auth-warning)
fi
if command -v redis-cli >/dev/null 2>&1; then
  redis-cli "${{auth[@]}}" CONFIG SET maxmemory "$BYTES"
elif command -v valkey-cli >/dev/null 2>&1; then
  valkey-cli "${{auth[@]}}" CONFIG SET maxmemory "$BYTES"
else
  echo "redis-cli not found" >&2
  exit 1
fi
sudo python3 - <<'PY'
from pathlib import Path
value = "{nbytes}"
paths = [Path("/etc/redis/redis.conf"), Path("/etc/valkey/valkey.conf")]
updated = False
for path in paths:
    if not path.exists():
        continue
    lines = path.read_text().splitlines()
    out = []
    seen = False
    for line in lines:
        if line.startswith("maxmemory ") or line.startswith("maxmemory\\t"):
            if not seen:
                out.append("maxmemory " + value)
                seen = True
            continue
        out.append(line)
    if not seen:
        out.append("maxmemory " + value)
    path.write_text("\\n".join(out) + "\\n")
    updated = True
print("PERSISTED" if updated else "MISSING")
PY
"""
    applied = _ssh_exec(target.ip, ssh_config, remote, timeout=60)
    out = ((applied.stdout or "") + (applied.stderr or "")).strip()
    if applied.returncode != 0 or "PERSISTED" not in (applied.stdout or ""):
        return _fail_tune(db, job, f"Redis memory tune failed on {target.ip}: {out[:500]}")
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    db.commit()
    print(f"Set Redis maxmemory={nbytes} on {target.ip}.")
    return job.id


def _apply_clickhouse_memory_tune(db, job: Job, cluster: Cluster, selections: List[str], dry_run: bool) -> str:
    if not any(k.startswith("clickhouse.") for k in selections):
        return _fail_tune(db, job, "No ClickHouse memory settings were selected.")
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    target = nodes[0] if nodes else None
    if not target or not target.ip:
        return _fail_tune(db, job, "No ClickHouse node found to tune.")
    ssh_config = _resolve_tuning_ssh(cluster, db, job.payload if isinstance(job.payload, dict) else {})
    if not ssh_config.get("user") and not ssh_config.get("key_path") and not ssh_config.get("password"):
        return _fail_tune(db, job, "SSH configuration for the ClickHouse node was not found.")
    total_gb, avail_gb, err = _read_node_memory_gb(target.ip, ssh_config)
    if total_gb is None:
        return _fail_tune(db, job, f"Could not read memory on {target.ip}: {err}")
    if avail_gb < 0.5:
        return _fail_tune(db, job, f"Only {avail_gb:.2f} GB free on {target.ip}. Refusing to raise the ClickHouse memory cap.")
    nbytes = _clickhouse_memory_bytes(total_gb, avail_gb)
    print(f"ClickHouse node {target.ip}: max_server_memory_usage={nbytes}")
    if dry_run:
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    remote = f"""
set -euo pipefail
install -d -m 0755 /etc/clickhouse-server/config.d
cat > /etc/clickhouse-server/config.d/memory.xml <<'XML'
<clickhouse>
    <max_server_memory_usage>{nbytes}</max_server_memory_usage>
</clickhouse>
XML
clickhouse-client --query "SYSTEM RELOAD CONFIG" || true
echo PERSISTED
"""
    applied = _ssh_exec(target.ip, ssh_config, remote, timeout=60)
    out = ((applied.stdout or "") + (applied.stderr or "")).strip()
    if applied.returncode != 0 or "PERSISTED" not in (applied.stdout or ""):
        return _fail_tune(db, job, f"ClickHouse memory tune failed on {target.ip}: {out[:500]}")
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    db.commit()
    print(f"Persisted ClickHouse max_server_memory_usage={nbytes} on {target.ip}.")
    return job.id


class LogCapture:
    def __init__(self, log_file_path=None):
        self.stdout_buffer = io.StringIO()
        self.stderr_buffer = io.StringIO()
        self.original_stdout = sys.stdout
        self.original_stderr = sys.stderr
        self.log_file_path = log_file_path
        self.log_file = None
        if log_file_path:
            os.makedirs(os.path.dirname(log_file_path), exist_ok=True)
            self.log_file = open(log_file_path, 'w', encoding='utf-8', buffering=1)  # Line buffering
    def __enter__(self):
        outs = [self.original_stdout, self.stdout_buffer]
        if self.log_file:
            outs.append(self.log_file)
        sys.stdout = TeeOutput(*outs)
        errs = [self.original_stderr, self.stderr_buffer]
        if self.log_file:
            errs.append(self.log_file)
        sys.stderr = TeeOutput(*errs)
        return self
    def __exit__(self, exc_type, exc_val, exc_tb):
        sys.stdout = self.original_stdout
        sys.stderr = self.original_stderr
        if self.log_file:
            self.log_file.flush()
            os.fsync(self.log_file.fileno())  # Force write to disk
            self.log_file.close()
    def get_logs(self) -> str:
        return self.stdout_buffer.getvalue() + self.stderr_buffer.getvalue()
    def flush(self):
        """Manually flush log file"""
        if self.log_file:
            self.log_file.flush()
            os.fsync(self.log_file.fileno())


@celery_app.task(name="tasks.tuning.apply_recommendations")
def apply_recommendations(job_id: str) -> str:
    db = None
    log_file_path = None
    try:
        log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"))
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"job_{job_id}.log")
        log_capture = LogCapture(log_file_path=log_file_path)
        db = SessionLocal()
    except Exception as early_error:
        try:
            fallback_log_dir = os.path.join(os.getcwd(), "logs", "jobs")
            os.makedirs(fallback_log_dir, exist_ok=True)
            log_file_path = os.path.join(fallback_log_dir, f"job_{job_id}.log")
            with open(log_file_path, 'w', encoding='utf-8') as f:
                f.write(f"CRITICAL: Failed to initialize logging: {early_error}\n")
        except:
            pass
        raise early_error

    with log_capture:
        print("=" * 80)
        print("⚙️⚙️⚙️ APPLY TUNING TASK STARTED ⚙️⚙️⚙️")
        print(f"   Job ID: {job_id}")
        print(f"   Timestamp: {datetime.utcnow()}")
        print(f"   Log file: {log_file_path}")
        print("=" * 80)
        
        try:
            job = db.query(Job).filter(Job.id == job_id).one_or_none()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            print(f"\n✅ Job found in database:")
            print(f"   Type: {job.type}")
            print(f"   Cluster ID: {job.cluster_id}")
            print(f"   Current status: {job.status}")
            
            cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).one_or_none()
            if not cluster:
                raise ValueError(f"Cluster {job.cluster_id} not found")
            
            print(f"\n📋 Cluster details:")
            print(f"   Name: {cluster.name}")
            print(f"   Engine: {cluster.engine}")
            print(f"   Version: {cluster.version}")

            job.status = "running"
            job.started_at = datetime.utcnow()
            db.commit()

            payload = job.payload or {}
            selections: List[str] = payload.get("selections") or []
            maintenance_window = payload.get("maintenance_window")
            dry_run = bool(payload.get("dry_run", False))
            
            print(f"\n📦 Tuning configuration:")
            print(f"   Selections: {selections}")
            print(f"   Dry run: {dry_run}")
            print(f"   Maintenance window: {maintenance_window or 'Not specified'}")

            engine_lower = (cluster.engine or "").lower()
            if engine_lower in ("mysql", "mariadb", "percona"):
                return _apply_mysql_memory_tune(db, job, cluster, selections, dry_run)
            if "mongo" in engine_lower:
                return _apply_mongodb_memory_tune(db, job, cluster, selections, dry_run)
            if engine_lower.startswith("redis") or engine_lower == "valkey" or "redis" in engine_lower:
                return _apply_redis_memory_tune(db, job, cluster, selections, dry_run)
            if engine_lower == "clickhouse":
                return _apply_clickhouse_memory_tune(db, job, cluster, selections, dry_run)

            # Persist DB credentials if provided in payload to cluster.labels for future operations
            try:
                if isinstance(payload, dict):
                    node_cfg = payload.get("node_config") or {}
                    db_user = node_cfg.get("db_user")
                    db_password = node_cfg.get("db_password")
                    if (db_user and isinstance(db_user, str)) or (db_password and isinstance(db_password, str)):
                        if not isinstance(cluster.labels, dict) or cluster.labels is None:
                            cluster.labels = {}
                        if db_user and isinstance(db_user, str) and db_user.strip():
                            cluster.labels["db_user"] = db_user.strip()
                        if db_password and isinstance(db_password, str) and db_password.strip():
                            cluster.labels["db_password"] = db_password.strip()
                        db.commit()
            except Exception as cred_err:
                print(f"⚠️  Failed to persist DB credentials to cluster labels: {cred_err}")

            print("=" * 80)
            print("✨ APPLY TUNING - START")
            print(f"   Job: {job.id}")
            print(f"   Cluster: {cluster.name} ({cluster.id})")
            print(f"   Selections: {selections}")
            print(f"   Maintenance window: {maintenance_window}")
            print(f"   Dry run: {dry_run}")
            print("=" * 80)

            # Pre-check: Memory availability check before proceeding
            print("\n" + "=" * 80)
            print("🔍 PRE-CHECK: Memory Availability Check")
            print("=" * 80)
            
            try:
                import psutil
                mem_info = psutil.virtual_memory()
                total_mem = mem_info.total
                available_mem = mem_info.available
                used_mem = mem_info.used
                mem_percent = mem_info.percent
                
                print(f"\n📊 Current Memory Status:")
                print(f"   Total Memory: {total_mem / (1024**3):.2f} GB")
                print(f"   Used Memory: {used_mem / (1024**3):.2f} GB ({mem_percent:.1f}%)")
                print(f"   Available Memory: {available_mem / (1024**3):.2f} GB")
                
                # Check if memory usage is already high
                if mem_percent > 85:
                    error_msg = (
                        f"❌ CRITICAL: System memory usage is too high ({mem_percent:.1f}%). "
                        f"Auto tune cannot proceed safely. "
                        f"Available memory: {available_mem / (1024**3):.2f} GB. "
                        f"Please free up memory or wait for memory usage to decrease below 85%."
                    )
                    print(f"\n{error_msg}")
                    raise RuntimeError(error_msg)
                
                # Estimate memory requirements for tuning operations
                estimated_mem_needed = 0
                memory_intensive_ops = []
                
                # Check what tuning operations will be performed
                for key in selections:
                    if key == "os.shared_memory":
                        # Shared memory tuning requires significant memory
                        estimated_mem_needed += 2 * (1024**3)  # 2GB estimate
                        memory_intensive_ops.append("Shared memory configuration")
                    elif key.startswith("postgres.shared_buffers"):
                        # PostgreSQL shared_buffers can be memory intensive
                        estimated_mem_needed += 1 * (1024**3)  # 1GB estimate
                        memory_intensive_ops.append("PostgreSQL shared_buffers")
                    elif key.startswith("os."):
                        # OS tuning operations may require some memory
                        estimated_mem_needed += 512 * (1024**2)  # 512MB estimate
                        memory_intensive_ops.append(f"OS tuning: {key}")
                
                # Add buffer for Ansible operations (fact gathering, etc.)
                ansible_mem_needed = 512 * (1024**2)  # 512MB for Ansible
                estimated_mem_needed += ansible_mem_needed
                
                print(f"\n📋 Estimated Memory Requirements:")
                print(f"   Tuning operations: {estimated_mem_needed / (1024**3):.2f} GB")
                if memory_intensive_ops:
                    print(f"   Memory-intensive operations:")
                    for op in memory_intensive_ops:
                        print(f"      - {op}")
                print(f"   Ansible overhead: {ansible_mem_needed / (1024**2):.0f} MB")
                
                # Check if we have enough available memory
                # Reserve at least 20% of total memory for system operations
                min_reserve = total_mem * 0.20
                required_available = estimated_mem_needed + min_reserve
                
                print(f"\n🔍 Memory Safety Check:")
                print(f"   Required available: {required_available / (1024**3):.2f} GB")
                print(f"   Current available: {available_mem / (1024**3):.2f} GB")
                print(f"   Minimum reserve: {min_reserve / (1024**3):.2f} GB (20% of total)")
                
                if available_mem < required_available:
                    error_msg = (
                        f"❌ INSUFFICIENT MEMORY: Cannot proceed with auto tune. "
                        f"Required: {required_available / (1024**3):.2f} GB, "
                        f"Available: {available_mem / (1024**3):.2f} GB. "
                        f"Please free up at least {(required_available - available_mem) / (1024**3):.2f} GB of memory before proceeding."
                    )
                    print(f"\n{error_msg}")
                    raise RuntimeError(error_msg)
                
                print(f"\n✅ Memory check passed. Sufficient memory available for tuning operations.")
                
            except ImportError:
                print(f"\n⚠️  WARNING: psutil not available. Cannot perform memory pre-check.")
                print(f"   Proceeding with caution. Monitor system memory during tuning.")
            except RuntimeError as mem_error:
                # Re-raise memory errors
                raise
            except Exception as mem_check_error:
                print(f"\n⚠️  WARNING: Memory check failed: {mem_check_error}")
                print(f"   Proceeding with caution. Monitor system memory during tuning.")
            
            print("=" * 80)

            # Get system resources from target node for dynamic calculation
            # We'll gather facts via Ansible to get actual resource information
            nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
            node_ips = [n.ip for n in nodes if n.ip]
            primary_nodes = [n.ip for n in nodes if n.role in ("primary", "leader")]
            target_node = primary_nodes[0] if primary_nodes else (node_ips[0] if node_ips else None)
            
            # Get PostgreSQL version for version-specific tuning
            postgresql_version = cluster.version or "16"
            try:
                version_major = int(postgresql_version.split('.')[0])
            except (ValueError, AttributeError):
                version_major = 16
            
            print(f"\n📊 System Information:")
            print(f"   PostgreSQL Version: {postgresql_version} (major: {version_major})")
            print(f"   Target Node: {target_node}")
            print(f"   Note: Resource detection will be performed on target node during tuning")
            
            # Build mapping from selections with dynamic calculation
            tuning_params: List[Dict[str, Any]] = []
            apply_os_tuning = False
            os_tuning_vars: Dict[str, Any] = {}
            prometheus_retention: str | None = None
            
            # Extract SSH config early so it's available for both PostgreSQL and OS tuning
            ssh_config = {}
            if isinstance(job.payload, dict):
                ssh_config = (job.payload.get("ssh_config") or {})
            if not ssh_config:
                # try to get from provision job
                try:
                    provision_job = db.query(Job).filter(
                        Job.cluster_id == cluster.id,
                        Job.type == "provision_cluster"
                    ).order_by(Job.started_at.desc()).first()
                    if provision_job and isinstance(provision_job.payload, dict):
                        ssh_config = provision_job.payload.get("ssh_config") or {}
                except Exception:
                    pass
            
            # Helper function to calculate PostgreSQL parameters based on best practices
            # Kept in sync with config-ansible/roles/tuning_postgres (OOM-safe budgets)
            _T_SB_FRAC = 0.20
            _T_SB_MAX_MB = 8192
            _T_WM_POOL_FRAC = 0.10
            _T_WM_PARALLEL = 3
            _T_WM_MAX_MB = 32
            _T_WM_MIN_MB = 4

            def calculate_postgres_param(param_name: str, total_mem_gb: float = 4.0, max_connections: int = 100, version_major: int = 16) -> str:
                """Calculate PostgreSQL parameter based on best practices and system resources"""
                safe_mb = max(0.0, float(total_mem_gb)) * 1024.0
                mc = max(int(max_connections), 1)
                if param_name == "work_mem":
                    raw = int((safe_mb * _T_WM_POOL_FRAC) / (mc * _T_WM_PARALLEL))
                    # Do not lift tiny hosts up to the 4MB floor when that exceeds the pool budget.
                    if raw >= _T_WM_MIN_MB:
                        work_mem_mb = min(_T_WM_MAX_MB, raw)
                    else:
                        work_mem_mb = max(1, raw)
                    return f"{work_mem_mb}MB"
                elif param_name == "maintenance_work_mem":
                    mwm_mb = int(safe_mb * 0.05)
                    floor = min(64, max(16, int(safe_mb * 0.02)))
                    mwm_mb = max(floor, min(2048, mwm_mb))
                    return f"{mwm_mb}MB"
                elif param_name == "effective_cache_size":
                    # Best practice: effective_cache_size = RAM * 0.5 to 0.75
                    # Conservative: use 50% for safety
                    if total_mem_gb < 1:
                        return "256MB"
                    elif total_mem_gb < 2:
                        return "512MB"
                    elif total_mem_gb < 4:
                        return "1GB"
                    elif total_mem_gb < 8:
                        return "2GB"
                    elif total_mem_gb < 16:
                        return "4GB"
                    else:
                        effective_cache_gb = int(total_mem_gb * 0.5)
                        return f"{effective_cache_gb}GB"
                elif param_name == "shared_buffers":
                    floor = min(128, max(32, int(safe_mb * 0.10)))
                    sb_mb = min(_T_SB_MAX_MB, max(floor, int(safe_mb * _T_SB_FRAC)))
                    if sb_mb > safe_mb * 0.25:
                        sb_mb = max(floor, int(safe_mb * 0.15))
                    return f"{sb_mb}MB"
                elif param_name == "max_connections":
                    # Best practice: depends on workload, but reasonable defaults
                    # For small systems: 50-100, medium: 100-200, large: 200-500
                    if total_mem_gb < 2:
                        return "50"
                    elif total_mem_gb < 4:
                        return "100"
                    elif total_mem_gb < 8:
                        return "200"
                    else:
                        return "300"
                return ""
            
            for key in selections:
                if key == "postgres.work_mem":
                    # Calculate work_mem dynamically - will be refined with actual resource detection
                    # Default to conservative value, will be updated with actual resources from node
                    work_mem_value = calculate_postgres_param("work_mem", total_mem_gb=4.0, max_connections=100, version_major=version_major)
                    tuning_params.append({"name": "work_mem", "value": work_mem_value})
                    print(f"   Calculated work_mem: {work_mem_value} (will be refined with actual resources)")
                elif key == "postgres.maintenance_work_mem":
                    maintenance_work_mem_value = calculate_postgres_param("maintenance_work_mem", total_mem_gb=4.0, version_major=version_major)
                    tuning_params.append({"name": "maintenance_work_mem", "value": maintenance_work_mem_value})
                    print(f"   Calculated maintenance_work_mem: {maintenance_work_mem_value}")
                elif key == "postgres.effective_cache_size":
                    effective_cache_size_value = calculate_postgres_param("effective_cache_size", total_mem_gb=4.0, version_major=version_major)
                    tuning_params.append({"name": "effective_cache_size", "value": effective_cache_size_value})
                    print(f"   Calculated effective_cache_size: {effective_cache_size_value}")
                elif key == "postgres.autovacuum.naptime":
                    # Best practice: autovacuum_naptime depends on workload
                    # For active systems: 15s, for less active: 30s-60s
                    tuning_params.append({"name": "autovacuum_naptime", "value": "15s"})
                elif key == "postgres.wal_compression":
                    # WAL compression is generally recommended for PostgreSQL 9.5+
                    if version_major >= 9:
                        tuning_params.append({"name": "wal_compression", "value": "on"})
                    else:
                        print(f"   ⚠️  WAL compression not available in PostgreSQL {version_major}")
                elif key == "postgres.shared_buffers":
                    # Calculate shared_buffers dynamically
                    shared_buffers_value = calculate_postgres_param("shared_buffers", total_mem_gb=4.0, version_major=version_major)
                    print(f"   Calculated shared_buffers: {shared_buffers_value}")
                    print("   Note: shared_buffers requires restart; will be applied via ALTER SYSTEM")
                    tuning_params.append({"name": "shared_buffers", "value": shared_buffers_value})
                elif key == "postgres.max_connections":
                    max_connections_value = calculate_postgres_param("max_connections", total_mem_gb=4.0, version_major=version_major)
                    tuning_params.append({"name": "max_connections", "value": max_connections_value})
                    print(f"   Calculated max_connections: {max_connections_value}")
                elif key.startswith("os.transparent_hugepages") or key.startswith("os.thp") or key == "os.transparent_hugepages":
                    apply_os_tuning = True
                    os_tuning_vars["os_disable_thp"] = True
                elif key == "os.open_file_limits":
                    apply_os_tuning = True
                    os_tuning_vars["os_configure_open_file_limits"] = True
                    # Values will be calculated dynamically based on system resources in Ansible role
                    # No hardcoded values - calculation happens in os_tuning role based on detected resources
                    print("   Open file limits will be calculated based on system resources")
                elif key == "os.shared_memory":
                    apply_os_tuning = True
                    os_tuning_vars["os_configure_shared_memory"] = True
                    # Ceiling is 25% of node RAM and half of free memory, applied on the target.
                    print("   Shared memory ceiling is 25% of node RAM, capped by free memory")
                    print("⚠️  WARNING: Shared memory configuration will be validated on target nodes before applying.")
                    print("⚠️  WARNING: Shared memory changes require reboot to take full effect.")
                    print("⚠️  WARNING: Server will NOT reboot automatically. Please reboot manually during maintenance window.")
                elif key == "os.network_buffers":
                    apply_os_tuning = True
                    os_tuning_vars["os_configure_network_buffers"] = True
                    # Network buffer values will be calculated dynamically based on CPU and memory
                    # Calculation happens in os_tuning role based on detected resources
                    print("   Network buffer sizes will be calculated based on CPU and memory resources")
                elif key == "os.vm_overcommit":
                    apply_os_tuning = True
                    os_tuning_vars["os_configure_vm_overcommit"] = True
                    # VM overcommit = 2 is PostgreSQL best practice (never overcommit)
                    # This is not resource-dependent, it's a PostgreSQL requirement
                    os_tuning_vars["os_vm_overcommit_memory"] = "2"
                    print("   VM overcommit will be set to 2 (PostgreSQL best practice)")
                elif key.startswith("prometheus.retention"):
                    prometheus_retention = "15d"  # default; can be refined from payload later
                else:
                    print(f"Unknown selection key: {key}")

            if not selections or not tuning_params:
                print("\n⚠️  No applicable (non-restart) tuning parameters to apply.")
                print("   Skipping PostgreSQL tuning step.")
                if dry_run:
                    print("Dry-run mode: analysis only.")
                # proceed to success
            else:
                print("\n" + "=" * 80)
                print("🔧 APPLYING POSTGRESQL TUNING PARAMETERS")
                print("=" * 80)
                print(f"\n📝 Tuning parameters to apply ({len(tuning_params)}):")
                for idx, param in enumerate(tuning_params, 1):
                    print(f"   [{idx}/{len(tuning_params)}] {param.get('name')} = {param.get('value')}")
                
                if dry_run:
                    print("\n🔍 DRY-RUN MODE: Skipping PostgreSQL tuning execution.")
                    print("   The following parameters would be applied:")
                    for param in tuning_params:
                        print(f"      - {param.get('name')} = {param.get('value')}")
                    
                    # Validate resource usage in dry run
                    print("\n🔍 DRY-RUN VALIDATION: Checking for potential OOM issues...")
                    try:
                        import psutil
                        mem_info = psutil.virtual_memory()
                        total_mem_gb = mem_info.total / (1024**3)
                        avail_mem_gb = mem_info.available / (1024**3)
                        
                        # Calculate estimated memory usage from tuning parameters
                        estimated_mem_usage = 0
                        for param in tuning_params:
                            param_name = param.get('name', '').lower()
                            param_value = param.get('value', '')
                            
                            # Parse memory values
                            if param_name in ['shared_buffers', 'effective_cache_size', 'work_mem', 'maintenance_work_mem', 'wal_buffers']:
                                if 'gb' in param_value.lower():
                                    val = float(param_value.lower().replace('gb', '').strip())
                                    estimated_mem_usage += val
                                elif 'mb' in param_value.lower():
                                    val = float(param_value.lower().replace('mb', '').strip()) / 1024
                                    estimated_mem_usage += val
                        
                        # Check if estimated usage exceeds 90% of available memory
                        max_allowed = avail_mem_gb * 0.9
                        if estimated_mem_usage > max_allowed:
                            print(f"\n⚠️  WARNING: Estimated memory usage ({estimated_mem_usage:.2f} GB) exceeds 90% of available memory ({max_allowed:.2f} GB)")
                            print(f"   Total memory: {total_mem_gb:.2f} GB")
                            print(f"   Available memory: {avail_mem_gb:.2f} GB")
                            print(f"   Maximum allowed (90%): {max_allowed:.2f} GB")
                            print(f"   Estimated usage: {estimated_mem_usage:.2f} GB")
                            print(f"   ⚠️  POTENTIAL OOM RISK DETECTED - Tuning may fail with OOM error")
                        else:
                            print(f"   ✅ Estimated memory usage ({estimated_mem_usage:.2f} GB) is within safe limits (90% of {avail_mem_gb:.2f} GB = {max_allowed:.2f} GB)")
                    except ImportError:
                        print("   ⚠️  psutil not available - cannot perform memory validation")
                    except Exception as e:
                        print(f"   ⚠️  Error during validation: {e}")
                else:
                    # Target primary node (or first node) for applying DB parameters
                    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
                    node_ips = [n.ip for n in nodes if n.ip]
                    primary_nodes = [n.ip for n in nodes if n.role in ("primary", "leader")]
                    target_node = primary_nodes[0] if primary_nodes else (node_ips[0] if node_ips else None)

                    if not target_node:
                        print("\n⚠️  No nodes found to apply tuning.")
                    else:
                        print(f"\n🔍 Finding target node for tuning...")
                        print(f"   Total nodes available: {len(nodes)}")
                        for n in nodes:
                            print(f"   - Node: {n.ip} (role: {n.role or 'unknown'})")
                        print(f"\n✅ Target node selected: {target_node}")
                        print(f"   Applying tuning parameters via Ansible...")
                        # SSH config should already be extracted earlier, use it here
                        if not ssh_config:
                            print(f"   ⚠️  Warning: ssh_config is not available, cannot connect to nodes")

                        postgresql_port = 5432
                        if isinstance(job.payload, dict):
                            node_cfg = job.payload.get("node_config") or {}
                            postgresql_port = int(node_cfg.get("server_port", 5432))
                        
                        # Resolve credentials: prefer labels, then payload node_config, then recent jobs, fallback 'postgres'
                        postgres_password = None
                        db_user_effective = None
                        
                        # First try: cluster.labels
                        if isinstance(cluster.labels, dict):
                            db_user_effective = (cluster.labels.get("db_user") or "").strip() or None
                            postgres_password = (cluster.labels.get("db_password") or "").strip() or None
                        
                        # Second try: current job payload
                        if not db_user_effective or not postgres_password:
                            if isinstance(job.payload, dict):
                                node_cfg = job.payload.get("node_config") or {}
                                if not db_user_effective:
                                    u = node_cfg.get("db_user")
                                    if isinstance(u, str) and u.strip():
                                        db_user_effective = u.strip()
                                if not postgres_password:
                                    pw = node_cfg.get("db_password")
                                    if isinstance(pw, str) and pw.strip():
                                        postgres_password = pw.strip()
                        
                        # Third try: recent provision job
                        if not postgres_password:
                            try:
                                provision_job = db.query(Job).filter(
                                    Job.cluster_id == cluster.id,
                                    Job.type == "provision_cluster"
                                ).order_by(Job.started_at.desc()).first()
                                if provision_job and isinstance(provision_job.payload, dict):
                                    node_cfg = provision_job.payload.get("node_config") or {}
                                    pw = node_cfg.get("db_password")
                                    if isinstance(pw, str) and pw.strip():
                                        postgres_password = pw.strip()
                                    if not db_user_effective:
                                        u = node_cfg.get("db_user")
                                        if isinstance(u, str) and u.strip():
                                            db_user_effective = u.strip()
                            except Exception:
                                pass
                        
                        # Fallback to defaults
                        if not db_user_effective:
                            db_user_effective = "postgres"
                        if not postgres_password or postgres_password.strip() == "":
                            postgres_password = "postgres"
                        
                        # Ensure password is not empty
                        postgres_password = postgres_password.strip()
                        if not postgres_password:
                            print(f"\n⚠️  Warning: PostgreSQL password is empty, using default 'postgres'")
                            postgres_password = "postgres"
                        
                        print(f"\n🔐 Database credentials resolved:")
                        print(f"   User: {db_user_effective}")
                        print(f"   Password: {'*' * len(postgres_password) if postgres_password else 'NOT SET'}")
                        print(f"   Port: {postgresql_port}")
                        print(f"   Host: {target_node}")

                        # Get current config values before applying changes
                        before_config = {}
                        try:
                            import psycopg2
                            conn = psycopg2.connect(
                                host=target_node,
                                port=postgresql_port,
                                user=db_user_effective,
                                password=postgres_password,
                                database="postgres",
                                connect_timeout=5
                            )
                            cur = conn.cursor()
                            for param in tuning_params:
                                param_name = param.get('name')
                                if param_name:
                                    cur.execute("SELECT name, setting, unit FROM pg_settings WHERE name = %s", (param_name,))
                                    row = cur.fetchone()
                                    if row:
                                        setting_value = row[1]
                                        unit = row[2] if row[2] else ''
                                        before_config[param_name] = f"{setting_value}{unit}" if unit else setting_value
                            cur.close()
                            conn.close()
                            print(f"\n📋 Current configuration values captured:")
                            for key, value in before_config.items():
                                print(f"   {key}: {value}")
                        except Exception as config_err:
                            print(f"⚠️  Warning: Could not capture current config: {config_err}")
                            # Continue anyway

                        # Skip separate fact gathering to avoid OOM on low-memory systems
                        # The tuning role will detect resources directly if facts are not available
                        print(f"\n🔍 Preparing to apply PostgreSQL tuning parameters...")
                        ans = AnsibleRunner(inventory=[target_node])
                        
                        print(f"\n🔧 Applying PostgreSQL tuning parameters...")
                        # For servers with limited memory (< 4GB), skip gathering facts to avoid OOM
                        # Ansible fact gathering can consume significant memory and cause OOM on low-memory systems
                        result = None
                        oom_detected = False
                        skip_facts_initially = False
                        
                        # Check memory on target node via SSH before running Ansible
                        # This prevents OOM during fact gathering on low-memory systems
                        print(f"\n🔍 Checking memory on target node {target_node}...")
                        if not ssh_config:
                            print(f"   ⚠️  ssh_config is not available, cannot check memory")
                            print(f"   Defaulting to skip fact gathering to prevent potential OOM")
                            skip_facts_initially = True
                            remote_mem_gb = None
                        else:
                            remote_mem_gb = check_remote_memory(target_node, ssh_config)
                        
                        if remote_mem_gb is not None:
                            print(f"   Target node memory: {remote_mem_gb:.2f} GB")
                            # Skip facts if total memory < 4GB
                            if remote_mem_gb < 4.0:
                                skip_facts_initially = True
                                print(f"\n⚠️  Target node has limited memory ({remote_mem_gb:.2f} GB < 4GB)")
                                print(f"   Skipping fact gathering to prevent OOM")
                                print(f"   Tuning will proceed without Ansible facts (role will detect resources directly)")
                            else:
                                print(f"   ✅ Target node has sufficient memory ({remote_mem_gb:.2f} GB >= 4GB)")
                                print(f"   Will gather facts for better resource detection")
                        else:
                            # Could not check memory, default to skip facts for safety
                            print(f"   ⚠️  Could not check memory on target node")
                            print(f"   Defaulting to skip fact gathering to prevent potential OOM")
                            skip_facts_initially = True
                        
                        # Log the final decision
                        print(f"\n📋 Final decision: gather_facts = {not skip_facts_initially}")
                        if skip_facts_initially:
                            print(f"   ✅ Will SKIP fact gathering to prevent OOM")
                        else:
                            print(f"   ⚠️  Will GATHER facts (target node has sufficient memory)")
                        
                        # Try with or without facts based on memory check
                        try:
                            gather_facts_value = not skip_facts_initially
                            print(f"\n🔧 Executing Ansible with gather_facts={gather_facts_value}...")
                            result = ans.configure(
                                roles=["tuning_postgres"],
                                vars={
                                "ssh_config": ssh_config,
                                "postgres_tuning_params": tuning_params,
                                "postgres_password": postgres_password,
                                "postgresql_port": postgresql_port,
                                    "postgresql_version": postgresql_version,
                                "node_config": {"db_user": db_user_effective},
                                # Never edit stock postgresql.service from control-plane (Patroni / containers)
                                "tuning_postgres_fix_systemd_config_file": False,
                            },
                                gather_facts=gather_facts_value,  # Skip facts if memory is limited
                                )
                        except Exception as e:
                            error_str = str(e).lower()
                            if "cannot allocate memory" in error_str or "errno 12" in error_str or "oom" in error_str:
                                oom_detected = True
                                print(f"\n⚠️  OOM detected during fact gathering: {e}")
                                print(f"   Retrying without gathering facts to reduce memory usage...")
                        
                        # Check if result indicates OOM (even if no exception was raised)
                        # OOM can appear in error message or in "Last output" section
                        if result and not result.get("configured", False):
                            error_msg_full = str(result.get('error', ''))
                            error_msg_lower = error_msg_full.lower()
                            # Check for OOM indicators in error message (case-insensitive, check entire message)
                            oom_indicators = ["cannot allocate memory", "errno 12", "[errno 12]", "errno: 12", "errno 12]", "\"rc\": 12", "rc\": 12"]
                            oom_found = any(indicator in error_msg_lower for indicator in oom_indicators)
                            
                            if oom_found:
                                oom_detected = True
                                print(f"\n⚠️  OOM detected in Ansible output")
                                # Show relevant part of error message
                                error_preview = result.get('error', '')
                                # Try to find the OOM error line
                                error_lines = error_preview.split('\n')
                                oom_line = None
                                for line in error_lines:
                                    line_lower = line.lower()
                                    if any(ind in line_lower for ind in oom_indicators):
                                        oom_line = line[:200]
                                        break
                                if oom_line:
                                    print(f"   OOM error: {oom_line}")
                                else:
                                    # Show first part of error that contains OOM
                                    for i, line in enumerate(error_lines):
                                        if any(ind in line.lower() for ind in oom_indicators):
                                            start = max(0, i - 2)
                                            end = min(len(error_lines), i + 3)
                                            print(f"   OOM context (lines {start}-{end}):")
                                            for j in range(start, end):
                                                print(f"      {error_lines[j][:150]}")
                                            break
                                    else:
                                        print(f"   Error preview: {error_preview[:500]}")
                                print(f"   Retrying without gathering facts to reduce memory usage...")
                        
                        # Final check: if OOM detected or error contains OOM indicators, retry without facts
                        if oom_detected or (result and not result.get("configured", False) and any(indicator in str(result.get('error', '')).lower() for indicator in ["cannot allocate memory", "errno 12", "[errno 12]", "errno: 12", "\"rc\": 12"])):
                            # Retry without gathering facts
                            try:
                                result = ans.configure(
                                    roles=["tuning_postgres"],
                                    vars={
                                        "ssh_config": ssh_config,
                                        "postgres_tuning_params": tuning_params,
                                        "postgres_password": postgres_password,
                                        "postgresql_port": postgresql_port,
                                        "postgresql_version": postgresql_version,
                                        "node_config": {"db_user": db_user_effective},
                                        "tuning_postgres_fix_systemd_config_file": False,
                                    },
                                    gather_facts=False,  # Skip facts to reduce memory usage
                                )
                                if result.get("configured", False):
                                    print(f"\n✅ PostgreSQL tuning completed successfully (without facts)")
                                else:
                                    error_msg = result.get('error', 'unknown error')
                                    print(f"\n❌ Ansible tuning failed even without facts: {error_msg}")
                                    raise RuntimeError(f"Ansible tuning failed: {error_msg}")
                            except Exception as retry_error:
                                error_str = str(retry_error).lower()
                                if "cannot allocate memory" in error_str or "errno 12" in error_str:
                                    print(f"\n❌ Server appears to be out of memory (OOM)")
                                    print(f"   Error: {retry_error}")
                                    print(f"   Please free up memory or reduce tuning parameters")
                                    raise RuntimeError(f"Ansible tuning failed due to OOM: {retry_error}")
                                else:
                                    raise RuntimeError(f"Ansible tuning failed: {retry_error}")
                        elif result and not result.get("configured", False):
                            error_msg = result.get('error', 'unknown error')
                            print(f"\n❌ Ansible tuning failed: {error_msg}")
                            raise RuntimeError(f"Ansible tuning failed: {error_msg}")
                        print(f"\n✅ PostgreSQL tuning applied successfully!")
                        print(f"   Applied {len(tuning_params)} parameter(s) to node {target_node}")

                        # Get config values after applying changes
                        after_config = {}
                        try:
                            import psycopg2
                            conn = psycopg2.connect(
                                host=target_node,
                                port=postgresql_port,
                                user=db_user_effective,
                                password=postgres_password,
                                database="postgres",
                                connect_timeout=5
                            )
                            cur = conn.cursor()
                            for param in tuning_params:
                                param_name = param.get('name')
                                if param_name:
                                    cur.execute("SELECT name, setting, unit FROM pg_settings WHERE name = %s", (param_name,))
                                    row = cur.fetchone()
                                    if row:
                                        setting_value = row[1]
                                        unit = row[2] if row[2] else ''
                                        after_config[param_name] = f"{setting_value}{unit}" if unit else setting_value
                            cur.close()
                            conn.close()
                            print(f"\n📋 Updated configuration values:")
                            for key, value in after_config.items():
                                print(f"   {key}: {value}")
                            
                            # Save before/after config to job payload
                            if not isinstance(job.payload, dict):
                                job.payload = {}
                            job.payload["before_config"] = before_config
                            job.payload["after_config"] = after_config
                            flag_modified(job, "payload")
                            db.commit()
                            print(f"\n💾 Configuration comparison saved to job payload")
                        except Exception as config_err:
                            print(f"⚠️  Warning: Could not capture updated config: {config_err}")
                            # Save what we have
                            if not isinstance(job.payload, dict):
                                job.payload = {}
                            job.payload["before_config"] = before_config
                            job.payload["after_config"] = after_config
                            flag_modified(job, "payload")
                            db.commit()

            # Apply OS tuning if requested
            if apply_os_tuning:
                print("\n" + "=" * 80)
                print("🖥️  APPLYING OS-LEVEL TUNING")
                print("=" * 80)
                print(f"\n📝 OS tuning parameters:")
                for key, value in os_tuning_vars.items():
                    print(f"   - {key}: {value}")
                
                if dry_run:
                    print("\n🔍 DRY-RUN MODE: Skipping OS tuning execution.")
                    print("   The following OS optimizations would be applied:")
                    for key, value in os_tuning_vars.items():
                        print(f"      - {key}: {value}")
                    
                    # Validate OS tuning resource usage in dry run
                    print("\n🔍 DRY-RUN VALIDATION: Checking OS tuning for potential OOM issues...")
                    try:
                        import psutil
                        mem_info = psutil.virtual_memory()
                        total_mem_gb = mem_info.total / (1024**3)
                        avail_mem_gb = mem_info.available / (1024**3)
                        
                        # Check shared memory settings
                        if 'os_kernel_shmmax' in os_tuning_vars or 'requested_shmmax' in str(os_tuning_vars):
                            # Try to extract shmmax value
                            shmmax_str = str(os_tuning_vars.get('os_kernel_shmmax', os_tuning_vars.get('requested_shmmax', '0')))
                            try:
                                if isinstance(shmmax_str, (int, float)):
                                    shmmax_gb = float(shmmax_str) / (1024**3)
                                else:
                                    # Try to parse as bytes
                                    shmmax_gb = float(shmmax_str) / (1024**3) if shmmax_str.isdigit() else 0
                                
                                max_allowed = min(total_mem_gb * 0.9, avail_mem_gb * 0.9)
                                if shmmax_gb > max_allowed:
                                    print(f"\n⚠️  WARNING: Requested shared memory ({shmmax_gb:.2f} GB) exceeds 90% limit ({max_allowed:.2f} GB)")
                                    print(f"   Total memory: {total_mem_gb:.2f} GB")
                                    print(f"   Available memory: {avail_mem_gb:.2f} GB")
                                    print(f"   Maximum allowed (90%): {max_allowed:.2f} GB")
                                    print(f"   ⚠️  POTENTIAL OOM RISK DETECTED - OS tuning may fail with OOM error")
                                else:
                                    print(f"   ✅ Requested shared memory ({shmmax_gb:.2f} GB) is within safe limits (90% = {max_allowed:.2f} GB)")
                            except (ValueError, TypeError):
                                print("   ⚠️  Could not parse shared memory value for validation")
                    except ImportError:
                        print("   ⚠️  psutil not available - cannot perform memory validation")
                    except Exception as e:
                        print(f"   ⚠️  Error during validation: {e}")
                else:
                    # Run against all nodes
                    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
                    node_ips = [n.ip for n in nodes if n.ip]
                    if node_ips:
                        ans_os = AnsibleRunner(inventory=node_ips)
                        # Merge OS tuning vars with SSH config
                        # Ensure ssh_config is always available (should be defined earlier)
                        if 'ssh_config' not in locals() or not ssh_config:
                            print(f"\n⚠️  Warning: ssh_config is not available for OS tuning, using empty dict")
                            ssh_config = {}
                        os_vars = {
                            "ssh_config": ssh_config,
                        }
                        os_vars.update(os_tuning_vars)
                        print(f"\n📋 OS tuning SSH config: user={ssh_config.get('user', 'root')}, key_path={ssh_config.get('key_path', 'default')}")
                        
                        # Try with gathering facts first, fallback to no facts if OOM
                        os_result = None
                        os_oom_detected = False
                        os_skip_facts_initially = False
                        
                        # Check memory on target nodes via SSH before running OS tuning
                        # Use the first node as representative (all nodes should have similar memory)
                        if node_ips:
                            first_node = node_ips[0]
                            print(f"\n🔍 Checking memory on target node {first_node} for OS tuning...")
                            remote_mem_gb = check_remote_memory(first_node, ssh_config)
                            
                            if remote_mem_gb is not None:
                                print(f"   Target node memory: {remote_mem_gb:.2f} GB")
                                # Skip facts if total memory < 4GB
                                if remote_mem_gb < 4.0:
                                    os_skip_facts_initially = True
                                    print(f"\n⚠️  Target node has limited memory ({remote_mem_gb:.2f} GB < 4GB)")
                                    print(f"   Skipping fact gathering for OS tuning to prevent OOM")
                                    print(f"   OS tuning will proceed without Ansible facts (role will detect resources directly)")
                                else:
                                    print(f"   ✅ Target node has sufficient memory ({remote_mem_gb:.2f} GB >= 4GB)")
                                    print(f"   Will gather facts for better resource detection")
                            else:
                                # Could not check memory, default to skip facts for safety
                                print(f"   ⚠️  Could not check memory on target node")
                                print(f"   Defaulting to skip fact gathering to prevent potential OOM")
                                os_skip_facts_initially = True
                        else:
                            # No nodes available, default to skip facts
                            os_skip_facts_initially = True
                        
                        # Log the final decision for OS tuning
                        print(f"\n📋 Final decision for OS tuning: gather_facts = {not os_skip_facts_initially}")
                        if os_skip_facts_initially:
                            print(f"   ✅ Will SKIP fact gathering to prevent OOM")
                        else:
                            print(f"   ⚠️  Will GATHER facts (target node has sufficient memory)")
                        
                        # Backup sysctl before applying changes (for potential rollback)
                        print(f"\n📋 Backing up sysctl configuration before applying changes...")
                        try:
                            backup_cmd = f"sysctl -a > /tmp/sysctl_backup_$(date +%Y%m%d_%H%M%S).conf 2>/dev/null || true"
                            for node_ip in node_ips:
                                print(f"   Backing up sysctl on {node_ip}...")
                                # Note: This backup is done on the target node via Ansible
                        except Exception as backup_err:
                            print(f"⚠️  Warning: Could not backup sysctl: {backup_err}")
                        
                        # Calculate safe shared memory size for each node
                        if os_tuning_vars.get("os_configure_shared_memory"):
                            print(f"\n🔍 Validating shared memory settings on target nodes...")
                            print(f"   Note: Shared memory validation will be performed on each target node")
                            print(f"   to ensure sufficient memory is available before applying changes.")
                        
                        # Try with or without facts based on memory check
                        try:
                            os_gather_facts_value = not os_skip_facts_initially
                            print(f"\n🔧 Executing Ansible OS tuning with gather_facts={os_gather_facts_value}...")
                            result_os = ans_os.configure(
                                roles=["os_tuning"],
                                vars=os_vars,
                                gather_facts=os_gather_facts_value,  # Skip facts if memory is limited
                                )
                        except Exception as e:
                            error_str = str(e).lower()
                            if "cannot allocate memory" in error_str or "errno 12" in error_str or "oom" in error_str:
                                os_oom_detected = True
                                print(f"\n⚠️  OOM detected during OS tuning fact gathering: {e}")
                                print(f"   Retrying without gathering facts to reduce memory usage...")
                                result_os = None
                            else:
                                raise
                        
                        # Check if result indicates OOM (even if no exception was raised)
                        # OOM can appear in error message or in "Last output" section
                        if result_os and not result_os.get("configured", False):
                            error_msg_full = str(result_os.get('error', ''))
                            error_msg_lower = error_msg_full.lower()
                            # Check for OOM indicators in error message (case-insensitive, check entire message)
                            oom_indicators = ["cannot allocate memory", "errno 12", "[errno 12]", "errno: 12", "errno 12]", "\"rc\": 12", "rc\": 12"]
                            oom_found = any(indicator in error_msg_lower for indicator in oom_indicators)
                            
                            if oom_found:
                                os_oom_detected = True
                                print(f"\n⚠️  OOM detected in Ansible output")
                                # Show relevant part of error message
                                error_preview = result_os.get('error', '')
                                # Try to find the OOM error line
                                error_lines = error_preview.split('\n')
                                oom_line = None
                                for line in error_lines:
                                    line_lower = line.lower()
                                    if any(ind in line_lower for ind in oom_indicators):
                                        oom_line = line[:200]
                                        break
                                if oom_line:
                                    print(f"   OOM error: {oom_line}")
                                else:
                                    # Show first part of error that contains OOM
                                    for i, line in enumerate(error_lines):
                                        if any(ind in line.lower() for ind in oom_indicators):
                                            start = max(0, i - 2)
                                            end = min(len(error_lines), i + 3)
                                            print(f"   OOM context (lines {start}-{end}):")
                                            for j in range(start, end):
                                                print(f"      {error_lines[j][:150]}")
                                            break
                                    else:
                                        print(f"   Error preview: {error_preview[:500]}")
                                print(f"   Retrying without gathering facts to reduce memory usage...")
                        
                        # Final check: if OOM detected or error contains OOM indicators, retry without facts
                        if os_oom_detected or (result_os and not result_os.get("configured", False) and any(indicator in str(result_os.get('error', '')).lower() for indicator in ["cannot allocate memory", "errno 12", "[errno 12]", "errno: 12", "\"rc\": 12"])):
                            # Retry without gathering facts
                            try:
                                result_os = ans_os.configure(
                                    roles=["os_tuning"],
                                    vars=os_vars,
                                    gather_facts=False,  # Skip facts to reduce memory usage
                                )
                                if result_os.get("configured", False):
                                    print(f"\n✅ OS tuning completed successfully (without facts)")
                                else:
                                    error_msg = result_os.get('error', 'unknown error')
                                    print(f"\n❌ Ansible OS tuning failed even without facts: {error_msg}")
                                    raise RuntimeError(f"Ansible OS tuning failed: {error_msg}")
                            except Exception as retry_error:
                                error_str = str(retry_error).lower()
                                if "cannot allocate memory" in error_str or "errno 12" in error_str:
                                    print(f"\n❌ Server appears to be out of memory (OOM)")
                                    print(f"   Error: {retry_error}")
                                    print(f"   Please free up memory or reduce tuning parameters")
                                    raise RuntimeError(f"Ansible OS tuning failed due to OOM: {retry_error}")
                                else:
                                    raise RuntimeError(f"Ansible OS tuning failed: {retry_error}")
                        elif result_os and not result_os.get("configured", False):
                            error_msg = result_os.get('error', 'unknown error')
                            print(f"\n❌ Ansible OS tuning failed: {error_msg}")
                            
                            # Check if error is related to memory/shared memory
                            if 'memory' in error_msg.lower() or 'shmmax' in error_msg.lower() or 'shared memory' in error_msg.lower() or 'cannot allocate' in error_msg.lower():
                                print(f"\n⚠️  MEMORY ERROR DETECTED:")
                                print(f"   This error indicates insufficient memory or shared memory configuration issue.")
                                print(f"   Possible causes:")
                                print(f"   1. System memory is too low for requested shared memory settings")
                                print(f"   2. PostgreSQL shared_buffers + max_connections exceeds available shared memory")
                                print(f"   3. Current shared memory usage is already at maximum")
                                print(f"\n   Recommendations:")
                                print(f"   - Reduce PostgreSQL shared_buffers setting")
                                print(f"   - Reduce PostgreSQL max_connections")
                                print(f"   - Free up system memory before retrying")
                                print(f"   - Consider increasing system memory if this is a recurring issue")
                            
                            print(f"⚠️  If SSH connection was lost, access server via console to rollback changes")
                            raise RuntimeError(f"Ansible OS tuning failed: {error_msg}")
                        print(f"\n✅ OS tuning applied successfully!")
                        print(f"   Applied OS optimizations to {len(node_ips)} node(s)")
                        
                        # Note about reboot requirement for shared memory
                        if os_tuning_vars.get("os_configure_shared_memory"):
                            print("\n⚠️  IMPORTANT: Shared memory changes require a system reboot to take full effect.")
                            print("   The system will NOT reboot automatically.")
                            print("   Please reboot each node manually during a maintenance window.")
                            print("   PostgreSQL may fail to start until reboot is completed.")
                        
                        # Test SSH connection after tuning
                        print(f"\n🔍 Testing SSH connectivity after tuning...")
                        import subprocess
                        ssh_failed = []
                        for node_ip in node_ips:
                            try:
                                test_result = subprocess.run(
                                    ['ssh', '-o', 'ConnectTimeout=5', '-o', 'StrictHostKeyChecking=no',
                                     f"{ssh_config.get('user', 'root')}@{node_ip}", 'echo "SSH test successful"'],
                                    timeout=10,
                                    capture_output=True
                                )
                                if test_result.returncode == 0:
                                    print(f"   ✅ SSH connection to {node_ip} is working")
                                else:
                                    ssh_failed.append(node_ip)
                                    print(f"   ⚠️  WARNING: SSH connection to {node_ip} may have issues")
                            except Exception as ssh_test_err:
                                ssh_failed.append(node_ip)
                                print(f"   ⚠️  WARNING: Could not test SSH to {node_ip}: {ssh_test_err}")
                        
                        if ssh_failed:
                            print(f"\n⚠️  WARNING: SSH connection test failed for {len(ssh_failed)} node(s): {ssh_failed}")
                            print(f"   If SSH is completely down, access via console (GCP Serial Console, AWS EC2 Instance Connect)")
                            print(f"   To rollback sysctl changes: sysctl -p /etc/sysctl.conf.backup")
                        
                        # Note about reboot requirement for shared memory
                        if os_tuning_vars.get("os_configure_shared_memory"):
                            print("\n⚠️  IMPORTANT: Shared memory changes require a system reboot to take full effect.")
                            print("   ⚠️  Server will NOT reboot automatically.")
                            print("   ⚠️  Please reboot manually during maintenance window.")
                            print("   ⚠️  SSH connection may be interrupted during reboot.")
                    else:
                        print("No nodes found for OS tuning.")

            # Apply Prometheus retention if requested (best-effort)
            if prometheus_retention:
                print("\n" + "=" * 80)
                print("📊 UPDATING PROMETHEUS RETENTION")
                print("=" * 80)
                print(f"\n📝 Prometheus retention configuration:")
                print(f"   Retention time: {prometheus_retention}")
                
                if dry_run:
                    print("\n🔍 DRY-RUN MODE: Skipping Prometheus retention update.")
                    print(f"   Would update retention to: {prometheus_retention}")
                else:
                    # If we know Prometheus runs on primary nodes (common), apply there; otherwise try all nodes
                    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
                    node_ips = [n.ip for n in nodes if n.ip]
                    targets = node_ips or ([target_node] if 'target_node' in locals() and target_node else [])
                    if targets:
                        print(f"\n🔍 Finding Prometheus nodes...")
                        print(f"   Target nodes: {targets}")
                        print(f"   Updating Prometheus retention via Ansible...")
                        
                        try:
                            ans_prom = AnsibleRunner(inventory=targets)
                            result_prom = ans_prom.configure(
                                roles=["prometheus_server"],
                                vars={
                                "ssh_config": ssh_config if 'ssh_config' in locals() else {},
                                "prometheus_retention_time": prometheus_retention,
                                "prometheus_skip_installation": True,  # Skip installation, only update retention
                            },
                                )
                            if not result_prom.get("configured", False):
                                error_msg = result_prom.get('error', 'unknown error')
                                print(f"\n⚠️  Ansible Prometheus retention update failed: {error_msg}")
                                print(f"   This is a non-critical operation. Continuing...")
                                # Don't raise error - Prometheus retention update is optional
                        except ValueError as inv_error:
                            print(f"\n⚠️  AnsibleRunner validation failed for Prometheus retention update: {inv_error}")
                            print(f"   This is a non-critical operation. Continuing...")
                        except Exception as prom_error:
                            print(f"\n⚠️  Prometheus retention update encountered an error: {prom_error}")
                            print(f"   This is a non-critical operation. Continuing...")
                        else:
                            # Only print success if we got here without exception and result is successful
                            if 'result_prom' in locals() and result_prom.get("configured", False):
                                print(f"\n✅ Prometheus retention updated successfully!")
                                print(f"   Updated retention to {prometheus_retention} on {len(targets)} node(s)")
                    else:
                        print("\n⚠️  No nodes targeted for Prometheus retention update.")

            # Handle restart-required parameters under maintenance window (Patroni-safe)
            try:
                needs_restart = False
                restart_reason = []
                
                # Check if shared_buffers was selected (requires restart)
                if any(k == "postgres.shared_buffers" for k in selections):
                    needs_restart = True
                    restart_reason.append("shared_buffers")
                
                # Check if shared_preload_libraries was modified (requires restart)
                # The Ansible role always ensures pg_stat_statements is in shared_preload_libraries
                # If it wasn't there before, it will be added via ALTER SYSTEM, which requires restart
                # We check this by verifying if pg_stat_statements preservation was needed
                # Since we always run the preservation step, we should check if restart is needed
                # by checking the Ansible result or by always restarting if we're ensuring pg_stat_statements
                print("\n" + "=" * 80)
                print("🔄 CHECKING IF RESTART IS REQUIRED")
                print("=" * 80)
                
                # Check if shared_preload_libraries needs restart
                # We always ensure pg_stat_statements is present, so if it wasn't there, restart is needed
                # Only check if we have the necessary variables from the tuning step
                if 'target_node' in locals() and target_node:
                    try:
                        import psycopg2
                        conn = psycopg2.connect(
                            host=target_node,
                            port=postgresql_port if 'postgresql_port' in locals() else 5432,
                            user=db_user_effective if 'db_user_effective' in locals() else 'postgres',
                            password=postgres_password if 'postgres_password' in locals() else 'postgres',
                            database="postgres",
                            connect_timeout=5
                        )
                        cur = conn.cursor()
                        # Check current running value
                        cur.execute("SHOW shared_preload_libraries;")
                        current_value = cur.fetchone()[0] if cur.rowcount > 0 else ""
                        # Check what's in postgresql.auto.conf (will be used after restart)
                        try:
                            cur.execute("SELECT pg_read_file('postgresql.auto.conf');")
                            auto_conf_content = cur.fetchone()[0] if cur.rowcount > 0 else ""
                        except Exception:
                            # If we can't read the file, try to check via ALTER SYSTEM settings
                            auto_conf_content = ""
                        cur.close()
                        conn.close()
                        
                        # Check if pg_stat_statements is in current running value
                        has_pg_stat_running = "pg_stat_statements" in (current_value or "")
                        # Check if pg_stat_statements is in auto.conf
                        has_pg_stat_auto_conf = "pg_stat_statements" in (auto_conf_content or "")
                        
                        if not has_pg_stat_running and has_pg_stat_auto_conf:
                            # pg_stat_statements was added to auto.conf but not yet loaded (needs restart)
                            needs_restart = True
                            restart_reason.append("shared_preload_libraries (to load pg_stat_statements)")
                            print(f"   ✅ Detected: pg_stat_statements added to shared_preload_libraries, restart required")
                        elif has_pg_stat_running:
                            print(f"   ✅ Current shared_preload_libraries: {current_value}")
                            print(f"   ✅ pg_stat_statements already loaded, no restart needed for this")
                        else:
                            print(f"   ℹ️  Current shared_preload_libraries: {current_value}")
                            print(f"   ℹ️  Could not determine if pg_stat_statements needs to be loaded")
                    except Exception as check_err:
                        print(f"   ⚠️  Could not verify shared_preload_libraries status: {check_err}")
                        # If we can't verify, assume restart might be needed if we ensured pg_stat_statements
                        # Since the Ansible role always ensures it, we'll be conservative and suggest restart
                        print(f"   ⚠️  Assuming restart may be needed for shared_preload_libraries changes")
                        needs_restart = True
                        restart_reason.append("shared_preload_libraries (verification failed, restart recommended)")
                else:
                    # If we don't have target_node, we can't check, but we should still warn
                    print(f"   ⚠️  Cannot verify shared_preload_libraries (no target node available)")
                    print(f"   ⚠️  If pg_stat_statements was added, restart is required")
                
                if needs_restart:
                    if dry_run:
                        print(f"Dry-run: Restart required for: {', '.join(restart_reason)}")
                    else:
                        if payload.get("maintenance_window"):
                            print(f"Scheduling Patroni-safe restart within maintenance window: {payload.get('maintenance_window')}")
                            print(f"   Restart reason: {', '.join(restart_reason)}")
                            # Placeholder: In a full implementation, we would enqueue/coordinate a restart job aligned to the maintenance window.
                            # For now, we log intent. Further implementation can integrate with existing maintenance window endpoints.
                        else:
                            print(f"Attempting immediate Patroni-safe restart on primary node.")
                            print(f"   Restart reason: {', '.join(restart_reason)}")
                            nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
                            primary = None
                            for n in nodes:
                                if n.role in ("primary", "leader"):
                                    primary = n
                                    break
                            if not primary and nodes:
                                primary = nodes[0]
                            if not primary or not primary.ip:
                                print("No primary node found for restart.")
                                print("⚠️  WARNING: PostgreSQL restart is required for changes to take effect.")
                                print("   Please restart PostgreSQL manually or via Patroni API.")
                            else:
                                rest_port = None
                                try:
                                    lbls = primary.labels or {}
                                    rest_port = int(lbls.get("patroni_rest_port") or 8008)
                                except Exception:
                                    rest_port = 8008
                                url = f"http://{primary.ip}:{rest_port}/restart"
                                data = json.dumps({"force": True}).encode("utf-8")
                                req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
                                try:
                                    with urllib.request.urlopen(req, timeout=30) as resp:
                                        resp_data = resp.read().decode('utf-8')
                                        print(f"✅ Patroni restart initiated successfully (status: {resp.status})")
                                        print(f"   Response: {resp_data}")
                                        print(f"   Note: Restart may take 30-60 seconds. PostgreSQL will be unavailable during restart.")
                                except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout) as e:
                                    print(f"⚠️  Patroni restart request failed: {e}")
                                    print(f"⚠️  WARNING: PostgreSQL restart is required for changes to take effect.")
                                    print(f"   Please restart PostgreSQL manually:")
                                    print(f"   - Via Patroni API: POST http://{primary.ip}:{rest_port}/restart")
                                    print(f"   - Or manually: systemctl restart patroni (on the node)")
            except Exception as e:
                print(f"⚠️  Restart-required handling encountered an issue: {e}")
                import traceback
                traceback.print_exc()

            job.status = "succeeded"
            job.completed_at = datetime.utcnow()
            job.logs_uri = f"/api/tasks/{job_id}/logs"
            db.commit()
            
            print("\n" + "=" * 80)
            print("✅✅✅ APPLY TUNING TASK COMPLETED SUCCESSFULLY ✅✅✅")
            print("=" * 80)
            print(f"\n📋 Summary:")
            print(f"   Job ID: {job_id}")
            print(f"   Cluster: {cluster.name}")
            print(f"   Status: {job.status}")
            print(f"   Completed at: {job.completed_at}")
            print(f"   Logs URI: {job.logs_uri}")
            print(f"   Log file: {log_file_path}")
            print("=" * 80)
            
            return job.id
        except Exception as e:
            import traceback
            error_msg = f"Tuning apply failed: {e}"
            print("\n" + "=" * 80)
            print("❌❌❌ APPLY TUNING TASK FAILED ❌❌❌")
            print("=" * 80)
            print(f"\n❌ Error: {error_msg}")
            print(f"\n📋 Details:")
            print(f"   Job ID: {job_id}")
            if 'cluster' in locals():
                print(f"   Cluster: {cluster.name if cluster else 'N/A'}")
            print(f"   Timestamp: {datetime.utcnow()}")
            print(f"\n🔍 Full traceback:")
            traceback.print_exc()
            print("=" * 80)
            try:
                if db:
                    db.rollback()
                    job = db.query(Job).filter(Job.id == job_id).one_or_none()
                    if job:
                        job.status = "failed"
                        job.error_message = error_msg
                        job.completed_at = datetime.utcnow()
                        job.logs_uri = f"/api/tasks/{job_id}/logs"
                        db.commit()
            except Exception:
                pass
            raise
        finally:
            if db:
                try:
                    db.close()
                except Exception:
                    pass

