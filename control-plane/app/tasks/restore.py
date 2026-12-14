from datetime import datetime, timezone
from sqlalchemy.orm import Session
from typing import Dict, Any, Optional, Tuple, List
import subprocess
import shlex
import os
import shutil
import tempfile
from pathlib import Path
import logging

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, RestoreRun, Cluster, BackupRun, Node
from .backup import (
    _prepare_ssh_connection,
    _build_ssh_command,
    _build_scp_command,
    _extract_ssh_host,
)
from ..services.backup_crypto import (
    decrypt_directory_archive,
    decrypt_file,
    is_encrypted_path,
    resolve_encryption_passphrase,
)

logger = logging.getLogger(__name__)

GALERA_SST_TIMEOUT_SEC = int(os.getenv("GALERA_RESTORE_SST_TIMEOUT_SEC", "1800"))


def _is_galera_cluster(cluster: Cluster) -> bool:
    topo = (getattr(cluster, "topology", None) or "").lower()
    engine = (cluster.engine or "").lower()
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    return (
        "galera" in topo
        or "galera" in engine
        or bool(labels.get("galera"))
        or str(labels.get("cluster_type") or "").lower() == "galera"
    )


def _cluster_node_ips(db: Session, cluster_id: str) -> List[str]:
    nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
    ips: List[str] = []
    for n in nodes:
        ip = (n.ip or n.hostname or "").strip()
        if ip and ip not in ips:
            ips.append(ip)
    return ips


def _prepare_decrypted_artifact(
    backup_file: Optional[str],
    payload: Dict[str, Any],
    backup_run: Optional[BackupRun],
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    If artifact is encrypted (.enc / .tar.enc), decrypt to a temp path.
    Returns (path_or_uri, cleanup_path, error).
    """
    if not backup_file:
        return backup_file, None, None
    local = _local_path_from_artifact(backup_file)
    meta = {}
    if backup_run and isinstance(getattr(backup_run, "meta_data", None), dict):
        meta = backup_run.meta_data or {}
    details = meta.get("details") if isinstance(meta.get("details"), dict) else {}
    enc_meta = details.get("encryption") if isinstance(details.get("encryption"), dict) else {}
    encrypted = bool(enc_meta.get("encrypted")) or (local and is_encrypted_path(local))
    if not encrypted or not local:
        return backup_file, None, None
    if not os.path.exists(local):
        return None, None, f"Encrypted backup not found: {local}"
    advanced = payload.get("advanced") if isinstance(payload.get("advanced"), dict) else {}
    passphrase = resolve_encryption_passphrase(advanced) or resolve_encryption_passphrase(
        {"encryption_passphrase": payload.get("encryption_passphrase")}
    )
    if not passphrase:
        return None, None, (
            "Backup is encrypted but no passphrase is available. "
            "Pass advanced.encryption_passphrase or set BACKUP_ENCRYPTION_PASSPHRASE / Vault."
        )
    try:
        tmp_root = tempfile.mkdtemp(prefix="restore-dec-")
        if local.endswith(".tar.enc") or (enc_meta.get("artifact_suffix") == ".tar.enc"):
            out_dir = decrypt_directory_archive(Path(local), passphrase, Path(tmp_root) / "data")
            return f"file://{out_dir}", tmp_root, None
        dest = Path(tmp_root) / Path(local).name
        if dest.name.endswith(".enc"):
            dest = dest.with_name(dest.name[: -len(".enc")])
        decrypt_file(Path(local), passphrase, dest=dest)
        return f"file://{dest}", tmp_root, None
    except Exception as exc:
        return None, None, f"Failed to decrypt backup: {exc}"


def _ssh_bash(host: str, ssh_config: Dict[str, Any], script: str, timeout: int = 600) -> Tuple[int, str, str]:
    cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", script])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return result.returncode, (result.stdout or "").strip(), (result.stderr or "").strip()


def _stop_mysql_peers(hosts: List[str], ssh_config: Dict[str, Any]) -> Optional[str]:
    for h in hosts:
        code, out, err = _ssh_bash(
            h,
            ssh_config,
            "set -e; sudo systemctl stop mysql mariadb mysqld 2>/dev/null || true; echo STOPPED",
            timeout=180,
        )
        if code != 0 and "STOPPED" not in out:
            return f"Failed to stop MySQL on {h}: {err or out}"
    return None


def _galera_bootstrap_and_sst(
    bootstrap_host: str,
    peer_hosts: List[str],
    all_hosts: List[str],
    ssh_config: Dict[str, Any],
    datadir: str = "/var/lib/mysql",
    galera_cnf: str = "/etc/mysql/conf.d/galera.cnf",
) -> Optional[str]:
    """
    After physical restore on bootstrap_host (mysqld still stopped):
    set gcomm:// + safe_to_bootstrap, start bootstrap, restore cluster address, start peers for SST.
    """
    members = ",".join(all_hosts)
    bootstrap_script = f"""
set -euo pipefail
DATADIR={shlex.quote(datadir)}
GALERA_CNF={shlex.quote(galera_cnf)}
# Prefer known Galera config paths
for cand in "$GALERA_CNF" /etc/mysql/mariadb.conf.d/60-galera.cnf /etc/my.cnf.d/galera.cnf; do
  if [ -f "$cand" ]; then GALERA_CNF="$cand"; break; fi
done
if [ -f "$GALERA_CNF" ]; then
  sudo sed -i 's|^wsrep_cluster_address=.*|wsrep_cluster_address="gcomm://"|' "$GALERA_CNF" || true
fi
if [ -f "$DATADIR/grastate.dat" ]; then
  sudo sed -i 's/^safe_to_bootstrap:\\s*0\\s*$/safe_to_bootstrap: 1/' "$DATADIR/grastate.dat" || true
fi
sudo chown -R mysql:mysql "$DATADIR" || true
sudo systemctl start mysql || sudo systemctl start mariadb || sudo systemctl start mysqld
# Wait until accepting connections
for i in $(seq 1 60); do
  if mysqladmin ping -h 127.0.0.1 --silent 2>/dev/null; then echo BOOTSTRAP_UP; break; fi
  sleep 2
done
"""
    code, out, err = _ssh_bash(bootstrap_host, ssh_config, bootstrap_script, timeout=600)
    if code != 0 or "BOOTSTRAP_UP" not in out:
        return f"Galera bootstrap start failed on {bootstrap_host}: {err or out}"

    # Restore full membership address on bootstrap node
    fix_addr = f"""
set -euo pipefail
GALERA_CNF={shlex.quote(galera_cnf)}
for cand in "$GALERA_CNF" /etc/mysql/mariadb.conf.d/60-galera.cnf /etc/my.cnf.d/galera.cnf /etc/mysql/conf.d/galera.cnf; do
  if [ -f "$cand" ]; then GALERA_CNF="$cand"; break; fi
done
if [ -f "$GALERA_CNF" ]; then
  sudo sed -i 's|^wsrep_cluster_address=.*|wsrep_cluster_address="gcomm://{members}"|' "$GALERA_CNF" || true
fi
echo ADDR_OK
"""
    _ssh_bash(bootstrap_host, ssh_config, fix_addr, timeout=120)

    for peer in peer_hosts:
        # Ensure peer datadir wiped so SST is forced (safe after stop)
        peer_script = f"""
set -euo pipefail
DATADIR={shlex.quote(datadir)}
GALERA_CNF={shlex.quote(galera_cnf)}
for cand in "$GALERA_CNF" /etc/mysql/mariadb.conf.d/60-galera.cnf /etc/my.cnf.d/galera.cnf /etc/mysql/conf.d/galera.cnf; do
  if [ -f "$cand" ]; then GALERA_CNF="$cand"; break; fi
done
sudo systemctl stop mysql mariadb mysqld 2>/dev/null || true
# Keep config; clear data so node rejoins via SST
if [ -d "$DATADIR" ]; then
  sudo find "$DATADIR" -mindepth 1 -maxdepth 1 ! -name 'lost+found' -exec rm -rf {{}} +
fi
if [ -f "$GALERA_CNF" ]; then
  sudo sed -i 's|^wsrep_cluster_address=.*|wsrep_cluster_address="gcomm://{members}"|' "$GALERA_CNF" || true
fi
sudo systemctl start mysql || sudo systemctl start mariadb || sudo systemctl start mysqld
echo PEER_START
"""
        code, out, err = _ssh_bash(peer, ssh_config, peer_script, timeout=GALERA_SST_TIMEOUT_SEC)
        if code != 0 or "PEER_START" not in out:
            return f"Failed to start Galera peer {peer} for SST: {err or out}"

    # Wait for cluster size
    wait_script = f"""
set -euo pipefail
DEADLINE=$((SECONDS+{GALERA_SST_TIMEOUT_SEC}))
EXPECTED={len(all_hosts)}
while [ $SECONDS -lt $DEADLINE ]; do
  SIZE=$(mysql -N -B -e "SHOW STATUS LIKE 'wsrep_cluster_size'" 2>/dev/null | awk '{{print $2}}' || echo 0)
  if [ "$SIZE" = "$EXPECTED" ] || [ "$SIZE" -ge "$EXPECTED" ] 2>/dev/null; then
    echo SST_OK size=$SIZE
    exit 0
  fi
  sleep 5
done
SIZE=$(mysql -N -B -e "SHOW STATUS LIKE 'wsrep_cluster_size'" 2>/dev/null | awk '{{print $2}}' || echo 0)
echo "SST_TIMEOUT size=$SIZE expected=$EXPECTED" >&2
exit 1
"""
    code, out, err = _ssh_bash(bootstrap_host, ssh_config, wait_script, timeout=GALERA_SST_TIMEOUT_SEC + 60)
    if code != 0:
        return f"Galera SST did not reach expected size: {err or out}"
    return None



# Import helper functions from backup module
from .backup import (
    _resolve_redis_backup_target,
    _resolve_redis_credentials,
    _resolve_mongodb_primary,
    _resolve_mongodb_credentials,
    _resolve_clickhouse_primary,
    _resolve_backup_target,
    _resolve_postgres_credentials,
    _resolve_mysql_credentials,
    POSTGRES_PATH_EXPORT,
)


def _resolve_backup_artifact(payload: Dict[str, Any], db: Session) -> Tuple[Optional[str], Optional[BackupRun], Optional[str]]:
    """Resolve backup file path / URI and optional BackupRun from payload."""
    backup_file = payload.get("backup_file")
    backup_run_id = payload.get("backup_run_id") or payload.get("source_run_id")
    backup_run: Optional[BackupRun] = None
    method: Optional[str] = payload.get("method")

    if backup_run_id:
        backup_run = db.query(BackupRun).filter(BackupRun.id == backup_run_id).first()
        if backup_run:
            if not backup_file and backup_run.artifact_uri:
                backup_file = backup_run.artifact_uri
            if not method:
                meta = backup_run.meta_data if isinstance(getattr(backup_run, "meta_data", None), dict) else {}
                method = (meta or {}).get("method") or (meta or {}).get("backup_method")

    return backup_file, backup_run, method


def _local_path_from_artifact(backup_file: str) -> Optional[str]:
    if backup_file.startswith("file://"):
        path = backup_file.replace("file://", "", 1)
        # file://host:/path is node-local; not a controller path
        if ":" in path and not path.startswith("/"):
            return None
        return path
    if backup_file.startswith("/") or backup_file.startswith("./"):
        return backup_file
    return None


def _materialize_object_store_artifact(
    backup_file: str,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Download s3:// or gs:// dump artifact to a local temp file.

    Returns (local_path, cleanup_path, error). cleanup_path should be removed by caller.
    """
    if not backup_file or "://" not in backup_file:
        return None, None, None
    scheme = backup_file.split("://", 1)[0].lower()
    if scheme not in ("s3", "gs", "gcs"):
        return None, None, f"Unsupported object-store scheme '{scheme}://'"

    suffix = Path(backup_file.split("?")[0]).suffix or ".bak"
    fd, local_path = tempfile.mkstemp(prefix="dbone_restore_", suffix=suffix)
    os.close(fd)
    try:
        if scheme == "s3":
            cmd = ["aws", "s3", "cp", backup_file, local_path]
        else:
            # gs:// or gcs://
            uri = backup_file.replace("gcs://", "gs://", 1)
            cmd = ["gsutil", "-q", "cp", uri, local_path]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
        if result.returncode != 0:
            try:
                os.unlink(local_path)
            except OSError:
                pass
            err = (result.stderr or result.stdout or "download failed").strip()
            return None, None, f"Failed to download {scheme}:// artifact: {err}"
        if not os.path.exists(local_path) or os.path.getsize(local_path) == 0:
            try:
                os.unlink(local_path)
            except OSError:
                pass
            return None, None, f"Downloaded {scheme}:// artifact is empty"
        return local_path, local_path, None
    except FileNotFoundError as exc:
        try:
            os.unlink(local_path)
        except OSError:
            pass
        tool = "aws" if scheme == "s3" else "gsutil"
        return None, None, f"{tool} CLI is required to restore from {scheme}:// ({exc})"
    except Exception as exc:
        try:
            os.unlink(local_path)
        except OSError:
            pass
        return None, None, f"Failed to download {scheme}:// artifact: {exc}"


def _parse_artifact(backup_file: Optional[str]) -> Tuple[str, Optional[str], Optional[str]]:
    """Return (kind, host, path). kind is local, remote, or missing."""
    if not backup_file:
        return "missing", None, None
    if backup_file.startswith("ssh://"):
        rest = backup_file[len("ssh://"):]
        hostpart, _, path = rest.partition("/")
        host = hostpart.split("@")[-1]
        return "remote", host, "/" + path if path else None
    if backup_file.startswith("file://"):
        path = backup_file[len("file://"):]
        if path.startswith("/"):
            return "local", None, path
        # file://host:/abs/path or file://host:rel
        if ":" in path:
            host, raw = path.split(":", 1)
            remote_path = raw if raw.startswith("/") else f"/{raw}"
            return "remote", host, remote_path
        return "local", None, path
    if backup_file.startswith("/"):
        return "local", None, backup_file
    return "missing", None, backup_file


def _stage_directory_on_node(
    host: str,
    ssh_config: Dict[str, Any],
    kind: str,
    source_host: Optional[str],
    source_path: Optional[str],
    remote_dir: str,
) -> Optional[str]:
    """Copy a backup directory onto the restore host. Returns error string or None."""
    if not source_path:
        return "Backup artifact path is empty"
    ssh_user = ssh_config.get("user") or "root"
    mkdir = _build_ssh_command(host, ssh_config, ["bash", "-lc", f"mkdir -p {shlex.quote(remote_dir)}"])
    mkdir_res = subprocess.run(mkdir, capture_output=True, text=True, timeout=120)
    if mkdir_res.returncode != 0:
        return mkdir_res.stderr or mkdir_res.stdout or "Failed to create staging directory"

    if kind == "local":
        if not os.path.isdir(source_path):
            return f"Backup directory not found on controller: {source_path}"
        remote_identity = f"{ssh_user}@{host}"
        scp_cmd = _build_scp_command(ssh_config, source_path, f"{remote_identity}:{remote_dir}", recursive=True)
        scp = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=7200)
        if scp.returncode != 0:
            return scp.stderr or scp.stdout or "Failed to copy backup directory to target node"
        return None

    if kind == "remote":
        if source_host and source_host != host:
            return (
                f"Backup is stored on {source_host}, not the restore target {host}. "
                "Copy it to the target or restore on the node that holds the backup."
            )
        # Already on the target node
        if source_path.rstrip("/") != remote_dir.rstrip("/"):
            copy = _build_ssh_command(
                host,
                ssh_config,
                ["bash", "-lc", f"cp -a {shlex.quote(source_path)}/. {shlex.quote(remote_dir)}/"],
            )
            copied = subprocess.run(copy, capture_output=True, text=True, timeout=7200)
            if copied.returncode != 0:
                return copied.stderr or copied.stdout or "Failed to stage remote backup directory"
        return None
    return f"Unsupported artifact location: {kind}"


def _restore_pg_basebackup(
    cluster: Cluster,
    restore_run_id: str,
    backup_file: Optional[str],
    host: str,
    port: int,
    ssh_config: Dict[str, Any],
    username: str,
    password: str,
) -> Dict[str, Any]:
    kind, source_host, source_path = _parse_artifact(backup_file)
    if kind == "missing":
        return {"status": "failed", "error": "No pg_basebackup artifact path found"}
    remote_dir = f"/tmp/pgbase_restore_{restore_run_id[:8]}"
    staged = _stage_directory_on_node(host, ssh_config, kind, source_host, source_path, remote_dir)
    if staged:
        return {"status": "failed", "error": staged, "details": {"method": "pg_basebackup"}}

    version = str(getattr(cluster, "version", "") or "16").split(".")[0]
    script = f"""
set -euo pipefail
{POSTGRES_PATH_EXPORT}
STAGE={shlex.quote(remote_dir)}
# tar files may sit one directory deeper after scp
if ! ls "$STAGE"/base.tar* >/dev/null 2>&1; then
  NEST=$(find "$STAGE" -maxdepth 2 -name 'base.tar*' | head -1 || true)
  if [ -n "$NEST" ]; then STAGE=$(dirname "$NEST"); fi
fi
if ! ls "$STAGE"/base.tar* >/dev/null 2>&1; then
  echo "NO_BASE_TAR" >&2
  exit 1
fi
if systemctl list-unit-files | grep -q '^patroni'; then
  sudo systemctl stop patroni || true
fi
sudo systemctl stop postgresql || true
PGDATA=$(sudo -u postgres psql -tAc "SHOW data_directory" 2>/dev/null || true)
if [ -z "$PGDATA" ]; then
  PGDATA="/var/lib/postgresql/{version}/main"
fi
if [ ! -d "$PGDATA" ]; then
  echo "PGDATA_MISSING:$PGDATA" >&2
  exit 1
fi
sudo find "$PGDATA" -mindepth 1 -delete
BASE=$(ls "$STAGE"/base.tar.gz "$STAGE"/base.tar 2>/dev/null | head -1)
if echo "$BASE" | grep -q '\\.gz$'; then
  sudo tar -xzf "$BASE" -C "$PGDATA"
else
  sudo tar -xf "$BASE" -C "$PGDATA"
fi
for extra in pg_wal.tar.gz pg_wal.tar pg_xlog.tar.gz pg_xlog.tar; do
  if [ -f "$STAGE/$extra" ]; then
    case "$extra" in
      pg_wal*) WALDIR="$PGDATA/pg_wal" ;;
      *) WALDIR="$PGDATA/pg_xlog" ;;
    esac
    sudo mkdir -p "$WALDIR"
    if echo "$extra" | grep -q '\\.gz$'; then sudo tar -xzf "$STAGE/$extra" -C "$WALDIR"; else sudo tar -xf "$STAGE/$extra" -C "$WALDIR"; fi
  fi
done
sudo chown -R postgres:postgres "$PGDATA"
if systemctl list-unit-files | grep -q '^patroni'; then
  sudo systemctl start patroni
else
  sudo systemctl start postgresql
fi
rm -rf {shlex.quote(remote_dir)}
echo RESTORE_COMPLETE
"""
    cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", script])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    if result.returncode != 0 or "RESTORE_COMPLETE" not in stdout:
        return {
            "status": "failed",
            "error": stderr or stdout or f"pg_basebackup restore failed with code {result.returncode}",
            "stdout": stdout,
            "stderr": stderr,
            "details": {"method": "pg_basebackup", "target_host": host},
        }
    return {
        "status": "succeeded",
        "output": stdout,
        "sandbox_endpoint": f"{host}:{port}",
        "details": {"method": "pg_basebackup", "target_host": host, "port": port, "user": username},
    }


def _restore_xtrabackup(
    cluster: Cluster,
    restore_run_id: str,
    backup_file: Optional[str],
    host: str,
    ssh_config: Dict[str, Any],
    username: str,
    password: str,
    db: Optional[Session] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    kind, source_host, source_path = _parse_artifact(backup_file)
    if kind == "missing":
        return {"status": "failed", "error": "No XtraBackup artifact path found"}
    remote_dir = f"/tmp/xtra_restore_{restore_run_id[:8]}"
    staged = _stage_directory_on_node(host, ssh_config, kind, source_host, source_path, remote_dir)
    if staged:
        return {"status": "failed", "error": staged, "details": {"method": "xtrabackup"}}

    datadir = "/var/lib/mysql"
    galera = _is_galera_cluster(cluster)
    payload = payload or {}
    all_hosts: List[str] = []
    peer_hosts: List[str] = []
    if galera and db is not None:
        all_hosts = _cluster_node_ips(db, str(cluster.id))
        if payload.get("bootstrap_host"):
            host = str(payload["bootstrap_host"])
        if host not in all_hosts:
            all_hosts = [host] + [h for h in all_hosts if h != host]
        peer_hosts = [h for h in all_hosts if h != host]
        # Stop entire cluster before touching datadir
        stop_err = _stop_mysql_peers(all_hosts, ssh_config)
        if stop_err:
            return {"status": "failed", "error": stop_err, "details": {"method": "xtrabackup", "galera": True}}

    # Physical restore: prepare + copy-back; for Galera do NOT start mysqld yet
    start_clause = (
        "echo RESTORE_STAGED"
        if galera
        else "sudo systemctl start mysql || sudo systemctl start mariadb || sudo systemctl start mysqld; echo RESTORE_COMPLETE"
    )
    script = f"""
set -euo pipefail
export PATH=/usr/bin:/usr/local/bin:$PATH
STAGE={shlex.quote(remote_dir)}
if [ ! -f "$STAGE/xtrabackup_checkpoints" ]; then
  NEST=$(find "$STAGE" -maxdepth 2 -name xtrabackup_checkpoints | head -1 || true)
  if [ -n "$NEST" ]; then STAGE=$(dirname "$NEST"); fi
fi
if [ ! -f "$STAGE/xtrabackup_checkpoints" ]; then
  echo "NO_XTRABACKUP_DIR" >&2
  exit 1
fi
sudo systemctl stop mysql mariadb mysqld 2>/dev/null || true
sudo xtrabackup --prepare --target-dir="$STAGE"
sudo rm -rf {shlex.quote(datadir)}/*
sudo xtrabackup --copy-back --target-dir="$STAGE" --datadir={shlex.quote(datadir)}
sudo chown -R mysql:mysql {shlex.quote(datadir)}
rm -rf {shlex.quote(remote_dir)}
{start_clause}
"""
    cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", script])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    ok_marker = "RESTORE_STAGED" if galera else "RESTORE_COMPLETE"
    if result.returncode != 0 or ok_marker not in stdout:
        return {
            "status": "failed",
            "error": stderr or stdout or f"XtraBackup restore failed with code {result.returncode}",
            "stdout": stdout,
            "stderr": stderr,
            "details": {"method": "xtrabackup", "target_host": host, "user": username, "galera": galera},
        }

    details: Dict[str, Any] = {
        "method": "xtrabackup",
        "target_host": host,
        "datadir": datadir,
        "galera": galera,
    }
    if galera:
        mode = (payload.get("galera_mode") or payload.get("mode") or "galera_bootstrap").lower()
        if mode in ("galera_bootstrap", "bootstrap", "auto", ""):
            sst_err = _galera_bootstrap_and_sst(
                bootstrap_host=host,
                peer_hosts=peer_hosts,
                all_hosts=all_hosts or [host],
                ssh_config=ssh_config,
                datadir=datadir,
            )
            if sst_err:
                return {
                    "status": "failed",
                    "error": sst_err,
                    "stdout": stdout,
                    "details": {**details, "peers": peer_hosts, "members": all_hosts},
                }
            details["peers"] = peer_hosts
            details["members"] = all_hosts
            details["sst"] = "completed"
        else:
            # Single-node start only (operator will rejoin peers manually)
            _ssh_bash(
                host,
                ssh_config,
                "sudo systemctl start mysql || sudo systemctl start mariadb || sudo systemctl start mysqld; echo UP",
                timeout=180,
            )
            details["sst"] = "skipped"

    return {
        "status": "succeeded",
        "output": stdout,
        "sandbox_endpoint": f"{host}:3306",
        "details": details,
    }


def execute_restore_postgresql(
    cluster: Cluster,
    restore_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Restore PostgreSQL from logical dump or pgBackRest backup."""
    backup_file, backup_run, method = _resolve_backup_artifact(payload, db)
    method_l = (method or "").lower()
    cleanup_tmp: Optional[str] = None

    try:
        host, port = _resolve_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}

    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "postgres"
    username, password, database_name = _resolve_postgres_credentials(cluster, db)

    dec_uri, cleanup_tmp, dec_err = _prepare_decrypted_artifact(backup_file, payload, backup_run)
    if dec_err:
        return {"status": "failed", "error": dec_err}
    if dec_uri:
        backup_file = dec_uri

    try:
        return _execute_restore_postgresql_inner(
            cluster,
            restore_run_id,
            payload,
            db,
            backup_file,
            backup_run,
            method_l,
            host,
            port,
            ssh_config,
            ssh_user,
            username,
            password,
            database_name,
        )
    finally:
        if cleanup_tmp:
            shutil.rmtree(cleanup_tmp, ignore_errors=True)


def _execute_restore_postgresql_inner(
    cluster: Cluster,
    restore_run_id: str,
    payload: Dict[str, Any],
    db: Session,
    backup_file: Optional[str],
    backup_run: Optional[BackupRun],
    method_l: str,
    host: str,
    port: int,
    ssh_config: Dict[str, Any],
    ssh_user: str,
    username: str,
    password: str,
    database_name: str,
) -> Dict[str, Any]:
    # pgBackRest restore (physical)
    if method_l.startswith("pgbackrest") or "pgbackrest" in method_l:
        target_time = payload.get("target_timestamp") or payload.get("target_time")
        stanza = shlex.quote(cluster.name)
        restore_cmd = f"{POSTGRES_PATH_EXPORT}; sudo -u postgres env PATH=\"$PATH\" pgbackrest --stanza={stanza} restore"
        if target_time:
            restore_cmd += f" --type=time --target={shlex.quote(str(target_time))}"
        script = (
            "set -euo pipefail; "
            + restore_cmd
            + "; echo RESTORE_COMPLETE"
        )
        cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        if result.returncode != 0 or "RESTORE_COMPLETE" not in stdout:
            return {
                "status": "failed",
                "error": stderr or stdout or f"pgBackRest restore failed with code {result.returncode}",
                "stdout": stdout,
                "stderr": stderr,
                "details": {"method": method_l or "pgbackrest", "target_host": host},
            }
        return {
            "status": "succeeded",
            "output": stdout,
            "sandbox_endpoint": f"{host}:{port}",
            "details": {"method": method_l or "pgbackrest", "target_host": host, "port": port},
        }

    # Physical basebackup (tar format produced by execute_backup_pg_basebackup)
    if method_l in ("pg_basebackup", "basebackup") or method_l.startswith("pg_basebackup"):
        return _restore_pg_basebackup(
            cluster, restore_run_id, backup_file, host, port, ssh_config, username, password
        )

    # Logical restore (pg_dump / pg_dumpall)
    if not backup_file:
        return {
            "status": "failed",
            "error": "No backup file or backup_run_id/source_run_id specified for PostgreSQL restore",
        }

    local_backup_file = _local_path_from_artifact(backup_file)
    object_store_cleanup: Optional[str] = None
    if local_backup_file is None:
        # Maybe artifact lives on the node already (file://host:path)
        if backup_file.startswith("file://") and ":" in backup_file.replace("file://", "", 1):
            return {
                "status": "failed",
                "error": "Node-stored PostgreSQL backups (file://host:path) are not supported for automated restore; use controller-stored dump",
            }
        if backup_file.startswith(("s3://", "gs://", "gcs://")):
            local_backup_file, object_store_cleanup, dl_err = _materialize_object_store_artifact(
                backup_file
            )
            if dl_err:
                return {"status": "failed", "error": dl_err}
        elif "://" in backup_file and not backup_file.startswith("file://"):
            return {
                "status": "failed",
                "error": f"Automated restore from '{backup_file.split('://', 1)[0]}://' storage is not implemented for PostgreSQL logical dumps",
            }
        else:
            local_backup_file = backup_file

    try:
        return _restore_pg_logical_dump_local(
            restore_run_id=restore_run_id,
            local_backup_file=local_backup_file or "",
            host=host,
            port=port,
            ssh_user=ssh_user,
            ssh_config=ssh_config,
            username=username,
            password=password,
            database_name=database_name,
            method_l=method_l,
        )
    finally:
        if object_store_cleanup and os.path.exists(object_store_cleanup):
            try:
                os.unlink(object_store_cleanup)
            except OSError:
                pass


def _restore_pg_logical_dump_local(
    *,
    restore_run_id: str,
    local_backup_file: str,
    host: str,
    port: int,
    ssh_user: str,
    ssh_config: Dict[str, Any],
    username: str,
    password: str,
    database_name: str,
    method_l: str,
) -> Dict[str, Any]:
    if not local_backup_file or not os.path.exists(local_backup_file):
        return {"status": "failed", "error": f"Backup file not found: {local_backup_file}"}

    remote_identity = f"{ssh_user}@{host}"
    remote_tmp = f"/tmp/pg_restore_{restore_run_id[:8]}.sql"
    if local_backup_file.endswith(".gz"):
        remote_tmp += ".gz"

    scp_cmd = _build_scp_command(ssh_config, local_backup_file, f"{remote_identity}:{remote_tmp}", recursive=False)
    scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
    if scp_result.returncode != 0:
        return {
            "status": "failed",
            "error": f"Failed to copy backup to primary: {scp_result.stderr or scp_result.stdout}",
        }

    decompress = ""
    input_file = remote_tmp
    if remote_tmp.endswith(".gz"):
        decompress = f"gunzip -c {shlex.quote(remote_tmp)} > {shlex.quote(remote_tmp[:-3])}; "
        input_file = remote_tmp[:-3]

    # custom format (-Fc) uses pg_restore; plain SQL uses psql
    is_custom = local_backup_file.endswith(".dump") or local_backup_file.endswith(".backup") or method_l in ("pg_dump", "pgdump")
    # Prefer psql for .sql / pg_dumpall; pg_restore only when clearly custom format
    use_pg_restore = local_backup_file.endswith(".dump") or local_backup_file.endswith(".backup")

    if use_pg_restore:
        restore_bin = (
            f"pg_restore -h 127.0.0.1 -p {port} -U {shlex.quote(username)} "
            f"-d {shlex.quote(database_name)} --clean --if-exists {shlex.quote(input_file)}"
        )
    else:
        restore_bin = (
            f"psql -h 127.0.0.1 -p {port} -U {shlex.quote(username)} "
            f"-d {shlex.quote(database_name)} -f {shlex.quote(input_file)}"
        )

    script = (
        "set -euo pipefail; "
        f"{POSTGRES_PATH_EXPORT}; "
        f"export PGPASSWORD={shlex.quote(password or '')}; "
        f"{decompress}"
        f"{restore_bin}; "
        f"rm -f {shlex.quote(remote_tmp)} {shlex.quote(input_file)}; "
        "echo RESTORE_COMPLETE"
    )
    ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
    result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    if result.returncode != 0 or "RESTORE_COMPLETE" not in stdout:
        return {
            "status": "failed",
            "error": stderr or stdout or f"PostgreSQL restore failed with code {result.returncode}",
            "stdout": stdout,
            "stderr": stderr,
                "details": {"method": method_l or "psql", "target_host": host, "is_custom": is_custom},
        }
    return {
        "status": "succeeded",
        "output": stdout,
        "sandbox_endpoint": f"{host}:{port}",
        "details": {
            "method": method_l or ("pg_restore" if use_pg_restore else "psql"),
            "target_host": host,
            "port": port,
            "database": database_name,
        },
    }


def execute_restore_mysql(
    cluster: Cluster,
    restore_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Restore MySQL/MariaDB from mysqldump or xtrabackup (Galera-aware for physical)."""
    backup_file, backup_run, method = _resolve_backup_artifact(payload, db)
    method_l = (method or "mysqldump").lower()
    cleanup_tmp: Optional[str] = None

    try:
        host, port = _resolve_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}

    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "ubuntu"
    username, password, _ = _resolve_mysql_credentials(cluster, db)

    # Decrypt at-rest encrypted controller artifacts before staging
    dec_uri, cleanup_tmp, dec_err = _prepare_decrypted_artifact(backup_file, payload, backup_run)
    if dec_err:
        return {"status": "failed", "error": dec_err}
    if dec_uri:
        backup_file = dec_uri

    try:
        if method_l in ("xtrabackup", "percona-xtrabackup"):
            return _restore_xtrabackup(
                cluster,
                restore_run_id,
                backup_file,
                host,
                ssh_config,
                username,
                password,
                db=db,
                payload=payload,
            )

        if not backup_file:
            return {
                "status": "failed",
                "error": "No backup file or backup_run_id/source_run_id specified for MySQL restore",
            }

        if _is_galera_cluster(cluster) and method_l in ("mysqldump", "mysql_dump", "dump"):
            logger.warning(
                "Logical mysqldump restore on Galera cluster %s applies to one node only; "
                "prefer xtrabackup + galera_bootstrap for full cluster restore",
                cluster.id,
            )

        local_backup_file = _local_path_from_artifact(backup_file)
        object_store_cleanup: Optional[str] = None
        if local_backup_file is None:
            if backup_file.startswith("file://") and ":" in backup_file.replace("file://", "", 1):
                return {
                    "status": "failed",
                    "error": "Node-stored MySQL backups (file://host:path) are not supported for automated restore; use controller-stored dump",
                }
            if backup_file.startswith(("s3://", "gs://", "gcs://")):
                local_backup_file, object_store_cleanup, dl_err = _materialize_object_store_artifact(
                    backup_file
                )
                if dl_err:
                    return {"status": "failed", "error": dl_err}
            elif "://" in backup_file and not backup_file.startswith("file://"):
                return {
                    "status": "failed",
                    "error": f"Automated restore from '{backup_file.split('://', 1)[0]}://' storage is not implemented for MySQL dumps",
                }
            else:
                local_backup_file = backup_file

        try:
            if not local_backup_file or not os.path.exists(local_backup_file):
                return {"status": "failed", "error": f"Backup file not found: {local_backup_file}"}

            remote_identity = f"{ssh_user}@{host}"
            remote_tmp = f"/tmp/mysql_restore_{restore_run_id[:8]}.sql"
            if local_backup_file.endswith(".gz"):
                remote_tmp += ".gz"

            scp_cmd = _build_scp_command(ssh_config, local_backup_file, f"{remote_identity}:{remote_tmp}", recursive=False)
            scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
            if scp_result.returncode != 0:
                return {
                    "status": "failed",
                    "error": f"Failed to copy backup to primary: {scp_result.stderr or scp_result.stdout}",
                }

            if remote_tmp.endswith(".gz"):
                feed = f"gunzip -c {shlex.quote(remote_tmp)}"
            else:
                feed = f"cat {shlex.quote(remote_tmp)}"

            mysql_cmd = (
                f"mysql -h 127.0.0.1 -P {port} -u {shlex.quote(username)} "
                f"-p{shlex.quote(password or '')}"
            )
            script = (
                "set -euo pipefail; "
                f"{feed} | {mysql_cmd}; "
                f"rm -f {shlex.quote(remote_tmp)}; "
                "echo RESTORE_COMPLETE"
            )
            ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
            result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
            stdout = (result.stdout or "").strip()
            stderr = (result.stderr or "").strip()
            if result.returncode != 0 or "RESTORE_COMPLETE" not in stdout:
                return {
                    "status": "failed",
                    "error": stderr or stdout or f"MySQL restore failed with code {result.returncode}",
                    "stdout": stdout,
                    "stderr": stderr,
                    "details": {"method": method or "mysqldump", "target_host": host},
                }
            return {
                "status": "succeeded",
                "output": stdout,
                "sandbox_endpoint": f"{host}:{port}",
                "details": {
                    "method": method or "mysqldump",
                    "target_host": host,
                    "port": port,
                    "galera_note": (
                        "logical restore is single-node; use xtrabackup for cluster-wide Galera restore"
                        if _is_galera_cluster(cluster)
                        else None
                    ),
                },
            }
        finally:
            if object_store_cleanup and os.path.exists(object_store_cleanup):
                try:
                    os.unlink(object_store_cleanup)
                except OSError:
                    pass
    finally:
        if cleanup_tmp:
            shutil.rmtree(cleanup_tmp, ignore_errors=True)


@celery_app.task(name="tasks.restore.run_restore")
def run_restore(job_id: str) -> str:
    db: Session = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).one()
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()

        cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).first()
        if not cluster:
            raise ValueError(f"Cluster {job.cluster_id} not found")

        restore = RestoreRun(cluster_id=job.cluster_id, status="running")
        payload = dict(job.payload or {})
        # Normalize backup id keys from API (source_run_id) and UI (backup_run_id)
        if payload.get("source_run_id") and not payload.get("backup_run_id"):
            payload["backup_run_id"] = payload["source_run_id"]
        if payload.get("backup_run_id") and not payload.get("source_run_id"):
            payload["source_run_id"] = payload["backup_run_id"]
        job.payload = payload

        restore.target_timestamp = payload.get("target_timestamp")
        restore.source_run_id = payload.get("backup_run_id") or payload.get("source_run_id")
        db.add(restore)
        db.commit()

        engine_lower = (cluster.engine or "").lower()
        is_redis = "redis" in engine_lower or engine_lower == "valkey"
        is_mongodb = engine_lower in ("mongodb", "percona-mongodb") or "mongodb" in engine_lower
        is_clickhouse = engine_lower == "clickhouse"
        is_mysql = (
            "mysql" in engine_lower
            or "mariadb" in engine_lower
            or "percona" in engine_lower
            or "galera" in engine_lower
        )
        is_postgres = (
            "postgres" in engine_lower
            or engine_lower in ("postgresql", "pgsql", "patroni", "pgedge")
        )

        if is_redis:
            # Redis restore
            method = (payload.get("method") or "redis-rdb").lower()
            if method == "redis-rdb":
                result = execute_restore_redis_rdb(cluster, str(restore.id), payload, db)
            elif method == "redis-aof":
                result = execute_restore_redis_aof(cluster, str(restore.id), payload, db)
            else:
                result = {
                    "status": "failed",
                    "error": f"Unsupported restore method: {method}"
                }
            
            if result.get("status") == "succeeded":
                restore.status = "succeeded"
                job.status = "succeeded"
            else:
                restore.status = "failed"
                job.status = "failed"
                job.error_message = result.get("error", "Restore failed")
        elif is_mongodb:
            result = execute_restore_mongodb(cluster, str(restore.id), payload, db)
            if result.get("status") == "succeeded":
                restore.status = "succeeded"
                job.status = "succeeded"
            else:
                restore.status = "failed"
                job.status = "failed"
                job.error_message = result.get("error", "Restore failed")
            restore.completed_at = datetime.now(timezone.utc)
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return job.id
        elif is_clickhouse:
            result = execute_restore_clickhouse(cluster, str(restore.id), payload, db)
            if result.get("status") == "succeeded":
                restore.status = "succeeded"
                job.status = "succeeded"
            else:
                restore.status = "failed"
                job.status = "failed"
                job.error_message = result.get("error", "Restore failed")
            restore.completed_at = datetime.now(timezone.utc)
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            return job.id
        elif is_mysql:
            result = execute_restore_mysql(cluster, str(restore.id), payload, db)
            if result.get("status") == "succeeded":
                restore.status = "succeeded"
                job.status = "succeeded"
                if result.get("sandbox_endpoint"):
                    restore.sandbox_endpoint = result["sandbox_endpoint"]
            else:
                restore.status = "failed"
                job.status = "failed"
                job.error_message = result.get("error", "Restore failed")
        elif is_postgres:
            result = execute_restore_postgresql(cluster, str(restore.id), payload, db)
            if result.get("status") == "succeeded":
                restore.status = "succeeded"
                job.status = "succeeded"
                if result.get("sandbox_endpoint"):
                    restore.sandbox_endpoint = result["sandbox_endpoint"]
            else:
                restore.status = "failed"
                job.status = "failed"
                job.error_message = result.get("error", "Restore failed")
        else:
            restore.status = "failed"
            job.status = "failed"
            job.error_message = (
                f"Restore is not implemented for engine '{cluster.engine}'. "
                "Supported: PostgreSQL, MySQL/MariaDB, Redis/Valkey, MongoDB, ClickHouse."
            )

        restore.completed_at = datetime.now(timezone.utc)
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return job.id
    except Exception as exc:  # pragma: no cover
        db.rollback()
        if 'job' in locals():
            job.status = "failed"
            job.error_message = str(exc)
            db.commit()
        if 'restore' in locals():
            restore.status = "failed"
            db.commit()
        logger.error(f"Restore job {job_id} failed: {exc}", exc_info=True)
        raise exc
    finally:
        db.close()


def execute_restore_redis_rdb(
    cluster: Cluster,
    restore_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute Redis RDB restore."""
    try:
        host, port = _resolve_redis_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    
    password = _resolve_redis_credentials(cluster, db)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "redis"
    
    # Get backup file
    backup_file = payload.get("backup_file")
    backup_run_id = payload.get("backup_run_id")
    
    if not backup_file and backup_run_id:
        # Get backup run to find artifact URI
        backup_run = db.query(BackupRun).filter(BackupRun.id == backup_run_id).first()
        if backup_run and backup_run.artifact_uri:
            backup_file = backup_run.artifact_uri
        else:
            return {"status": "failed", "error": f"Backup run {backup_run_id} not found or has no artifact URI"}
    
    if not backup_file:
        return {"status": "failed", "error": "No backup file specified"}
    
    # Resolve backup file path
    if backup_file.startswith("file://"):
        local_backup_file = backup_file.replace("file://", "")
    else:
        local_backup_file = backup_file
    
    if not os.path.exists(local_backup_file):
        return {"status": "failed", "error": f"Backup file not found: {local_backup_file}"}
    
    # Get Redis data directory
    redis_data_dir = "/var/lib/redis"
    if hasattr(cluster, "nodes") and cluster.nodes:
        for node in cluster.nodes:
            if isinstance(node.labels, dict):
                node_data_dir = node.labels.get("redis_data_dir")
                if node_data_dir:
                    redis_data_dir = node_data_dir
                    break
    
    if isinstance(cluster.labels, dict):
        cluster_data_dir = cluster.labels.get("redis_data_dir")
        if cluster_data_dir:
            redis_data_dir = cluster_data_dir
    
    rdb_filename = "dump.rdb"
    rdb_path = f"{redis_data_dir}/{rdb_filename}"
    
    # Build redis-cli command
    if password:
        redis_cli_cmd = f"REDISCLI_AUTH={shlex.quote(password)} redis-cli -h 127.0.0.1 -p {port}"
    else:
        redis_cli_cmd = f"redis-cli -h 127.0.0.1 -p {port}"
    
    # Decompress if needed
    if local_backup_file.endswith(".gz"):
        import gzip
        decompressed_file = local_backup_file.replace(".gz", "")
        with gzip.open(local_backup_file, "rb") as f_in:
            with open(decompressed_file, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
        local_backup_file = decompressed_file
    
    # Copy backup file to remote server
    remote_identity = f"{ssh_user}@{host}"
    remote_temp_file = f"/tmp/restore_{restore_run_id[:8]}.rdb"
    
    scp_cmd = _build_scp_command(ssh_config, local_backup_file, f"{remote_identity}:{remote_temp_file}", recursive=False)
    scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
    
    if scp_result.returncode != 0:
        return {
            "status": "failed",
            "error": f"Failed to copy backup file to remote server: {scp_result.stderr}",
        }
    
    # Flush Redis if requested
    flush_before = payload.get("flush_before_restore", True)
    
    # Restore script
    script = (
        f"# Stop Redis if running (optional, depends on configuration)\n"
        f"# sudo systemctl stop redis || true\n"
        f"# Backup existing RDB if it exists\n"
        f"if [ -f {shlex.quote(rdb_path)} ]; then\n"
        f"  sudo mv {shlex.quote(rdb_path)} {shlex.quote(rdb_path)}.backup.$(date +%s)\n"
        f"fi\n"
    )
    
    if flush_before:
        script += (
            f"# Flush all data\n"
            f"{redis_cli_cmd} FLUSHALL 2>&1 || true\n"
        )
    
    script += (
        f"# Copy backup file to Redis data directory\n"
        f"sudo cp {shlex.quote(remote_temp_file)} {shlex.quote(rdb_path)}\n"
        f"sudo chown redis:redis {shlex.quote(rdb_path)} || sudo chown $(whoami):$(whoami) {shlex.quote(rdb_path)}\n"
        f"sudo chmod 644 {shlex.quote(rdb_path)}\n"
        f"# Restart Redis to load RDB\n"
        f"sudo systemctl restart redis || sudo systemctl restart redis-server || true\n"
        f"# Cleanup temp file\n"
        f"rm -f {shlex.quote(remote_temp_file)}\n"
        f"echo 'RESTORE_COMPLETE'\n"
    )
    
    ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
    result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
    
    if result.returncode != 0:
        return {
            "status": "failed",
            "error": f"Restore failed: {result.stderr or result.stdout}",
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    
    # Verify restore if requested
    verify_after = payload.get("verify_after_restore", True)
    if verify_after:
        # Wait a bit for Redis to start
        import time
        time.sleep(2)
        
        verify_script = f"{redis_cli_cmd} PING 2>&1"
        verify_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(verify_script)])
        verify_result = subprocess.run(verify_cmd, capture_output=True, text=True, timeout=30)
        
        if "PONG" not in verify_result.stdout:
            return {
                "status": "failed",
                "error": f"Redis verification failed after restore: {verify_result.stderr or verify_result.stdout}",
            }
    
    return {
        "status": "succeeded",
        "output": result.stdout,
        "details": {
            "method": "redis-rdb",
            "target_host": host,
            "rdb_path": rdb_path,
        }
    }


def execute_restore_redis_aof(
    cluster: Cluster,
    restore_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute Redis AOF restore."""
    try:
        host, port = _resolve_redis_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    
    password = _resolve_redis_credentials(cluster, db)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "redis"
    
    # Get backup file
    backup_file = payload.get("backup_file")
    backup_run_id = payload.get("backup_run_id")
    
    if not backup_file and backup_run_id:
        backup_run = db.query(BackupRun).filter(BackupRun.id == backup_run_id).first()
        if backup_run and backup_run.artifact_uri:
            backup_file = backup_run.artifact_uri
        else:
            return {"status": "failed", "error": f"Backup run {backup_run_id} not found or has no artifact URI"}
    
    if not backup_file:
        return {"status": "failed", "error": "No backup file specified"}
    
    # Resolve backup file path
    if backup_file.startswith("file://"):
        local_backup_file = backup_file.replace("file://", "")
    else:
        local_backup_file = backup_file
    
    if not os.path.exists(local_backup_file):
        return {"status": "failed", "error": f"Backup file not found: {local_backup_file}"}
    
    # Get Redis data directory
    redis_data_dir = "/var/lib/redis"
    if hasattr(cluster, "nodes") and cluster.nodes:
        for node in cluster.nodes:
            if isinstance(node.labels, dict):
                node_data_dir = node.labels.get("redis_data_dir")
                if node_data_dir:
                    redis_data_dir = node_data_dir
                    break
    
    if isinstance(cluster.labels, dict):
        cluster_data_dir = cluster.labels.get("redis_data_dir")
        if cluster_data_dir:
            redis_data_dir = cluster_data_dir
    
    aof_filename = "appendonly.aof"
    aof_path = f"{redis_data_dir}/{aof_filename}"
    
    # Build redis-cli command
    if password:
        redis_cli_cmd = f"REDISCLI_AUTH={shlex.quote(password)} redis-cli -h 127.0.0.1 -p {port}"
    else:
        redis_cli_cmd = f"redis-cli -h 127.0.0.1 -p {port}"
    
    # Decompress if needed
    if local_backup_file.endswith(".gz"):
        import gzip
        decompressed_file = local_backup_file.replace(".gz", "")
        with gzip.open(local_backup_file, "rb") as f_in:
            with open(decompressed_file, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
        local_backup_file = decompressed_file
    
    # Copy backup file to remote server
    remote_identity = f"{ssh_user}@{host}"
    remote_temp_file = f"/tmp/restore_{restore_run_id[:8]}.aof"
    
    scp_cmd = _build_scp_command(ssh_config, local_backup_file, f"{remote_identity}:{remote_temp_file}", recursive=False)
    scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
    
    if scp_result.returncode != 0:
        return {
            "status": "failed",
            "error": f"Failed to copy backup file to remote server: {scp_result.stderr}",
        }
    
    # Restore script
    flush_before = payload.get("flush_before_restore", True)
    
    script = (
        f"# Stop Redis\n"
        f"sudo systemctl stop redis || sudo systemctl stop redis-server || true\n"
        f"# Backup existing AOF if it exists\n"
        f"if [ -f {shlex.quote(aof_path)} ]; then\n"
        f"  sudo mv {shlex.quote(aof_path)} {shlex.quote(aof_path)}.backup.$(date +%s)\n"
        f"fi\n"
    )
    
    if flush_before:
        script += (
            f"# Flush all data (will be done when Redis starts with AOF)\n"
        )
    
    script += (
        f"# Copy backup file to Redis data directory\n"
        f"sudo cp {shlex.quote(remote_temp_file)} {shlex.quote(aof_path)}\n"
        f"sudo chown redis:redis {shlex.quote(aof_path)} || sudo chown $(whoami):$(whoami) {shlex.quote(aof_path)}\n"
        f"sudo chmod 644 {shlex.quote(aof_path)}\n"
        f"# Restart Redis to load AOF\n"
        f"sudo systemctl start redis || sudo systemctl start redis-server || true\n"
        f"# Cleanup temp file\n"
        f"rm -f {shlex.quote(remote_temp_file)}\n"
        f"echo 'RESTORE_COMPLETE'\n"
    )
    
    ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
    result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
    
    if result.returncode != 0:
        return {
            "status": "failed",
            "error": f"Restore failed: {result.stderr or result.stdout}",
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    
    # Verify restore
    verify_after = payload.get("verify_after_restore", True)
    if verify_after:
        import time
        time.sleep(2)
        
        verify_script = f"{redis_cli_cmd} PING 2>&1"
        verify_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(verify_script)])
        verify_result = subprocess.run(verify_cmd, capture_output=True, text=True, timeout=30)
        
        if "PONG" not in verify_result.stdout:
            return {
                "status": "failed",
                "error": f"Redis verification failed after restore: {verify_result.stderr or verify_result.stdout}",
            }
    
    return {
        "status": "succeeded",
        "output": result.stdout,
        "details": {
            "method": "redis-aof",
            "target_host": host,
            "aof_path": aof_path,
        }
    }


def execute_restore_mongodb(
    cluster: Cluster,
    restore_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute MongoDB restore using mongorestore (from mongodump archive)."""
    try:
        host, port = _resolve_mongodb_primary(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    password = _resolve_mongodb_credentials(cluster)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "ubuntu"
    backup_file = payload.get("backup_file")
    backup_run_id = payload.get("backup_run_id")
    if not backup_file and backup_run_id:
        backup_run = db.query(BackupRun).filter(BackupRun.id == backup_run_id).first()
        if backup_run and backup_run.artifact_uri:
            backup_file = backup_run.artifact_uri
        else:
            return {"status": "failed", "error": f"Backup run {backup_run_id} not found or has no artifact URI"}
    if not backup_file:
        return {"status": "failed", "error": "No backup file or backup_run_id specified"}
    if backup_file.startswith("file://"):
        local_backup_file = backup_file.replace("file://", "")
    else:
        local_backup_file = backup_file
    if ":" in local_backup_file and not local_backup_file.startswith("/"):
        return {"status": "failed", "error": "MongoDB restore from node-stored backup (file://host:path) not supported; use controller-stored backup"}
    if not os.path.exists(local_backup_file):
        return {"status": "failed", "error": f"Backup file not found: {local_backup_file}"}
    from urllib.parse import quote_plus
    if password:
        uri = f"mongodb://{quote_plus('admin')}:{quote_plus(password)}@{host}:{port}/?authSource=admin"
    else:
        uri = f"mongodb://{host}:{port}/"
    remote_identity = f"{ssh_user}@{host}"
    remote_archive = f"/tmp/mongorestore_{restore_run_id[:8]}.archive"
    if local_backup_file.endswith(".gz"):
        remote_archive += ".gz"
    scp_cmd = _build_scp_command(ssh_config, local_backup_file, f"{remote_identity}:{remote_archive}", recursive=False)
    scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
    if scp_result.returncode != 0:
        return {"status": "failed", "error": f"Failed to copy backup to primary: {scp_result.stderr or scp_result.stdout}"}
    drop = payload.get("drop", False)
    gzip_flag = " --gzip" if (local_backup_file.endswith(".gz") or remote_archive.endswith(".gz")) else ""
    drop_flag = " --drop" if drop else ""
    script = f"mongorestore --uri={shlex.quote(uri)} --archive={shlex.quote(remote_archive)}{gzip_flag}{drop_flag} 2>&1; echo __EXIT__$?; rm -f {shlex.quote(remote_archive)}"
    ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
    result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    exit_marker = "__EXIT__"
    exit_code = result.returncode
    for line in stdout.splitlines():
        if line.startswith(exit_marker):
            try:
                exit_code = int(line.replace(exit_marker, "", 1).strip())
            except (TypeError, ValueError):
                pass
            break
    if exit_code != 0:
        return {
            "status": "failed",
            "error": stderr or stdout or f"mongorestore failed with code {exit_code}",
            "stdout": stdout,
            "stderr": stderr,
        }
    return {
        "status": "succeeded",
        "output": stdout,
        "details": {"method": "mongorestore", "target_host": host, "mongodb_port": port},
    }


def execute_restore_clickhouse(
    cluster: Cluster,
    restore_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute ClickHouse restore using native RESTORE FROM File."""
    try:
        host, port = _resolve_clickhouse_primary(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "ubuntu"
    backup_file = payload.get("backup_file")
    backup_run_id = payload.get("backup_run_id")
    if not backup_file and backup_run_id:
        backup_run = db.query(BackupRun).filter(BackupRun.id == backup_run_id).first()
        if backup_run and backup_run.artifact_uri:
            backup_file = backup_run.artifact_uri
        else:
            return {"status": "failed", "error": f"Backup run {backup_run_id} not found or has no artifact URI"}
    if not backup_file:
        return {"status": "failed", "error": "No backup file or backup_run_id specified"}
    if backup_file.startswith("file://"):
        local_backup_file = backup_file.replace("file://", "")
    else:
        local_backup_file = backup_file
    if ":" in local_backup_file and not local_backup_file.startswith("/"):
        return {"status": "failed", "error": "ClickHouse restore from node-stored backup (file://host:path) not supported; use controller-stored backup"}
    if not os.path.exists(local_backup_file):
        return {"status": "failed", "error": f"Backup file not found: {local_backup_file}"}
    remote_archive = f"/tmp/clickhouse_restore_{restore_run_id[:12].replace('-', '_')}.zip"
    remote_identity = f"{ssh_user}@{host}"
    scp_cmd = _build_scp_command(ssh_config, local_backup_file, f"{remote_identity}:{remote_archive}", recursive=False)
    scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
    if scp_result.returncode != 0:
        return {"status": "failed", "error": f"Failed to copy backup to primary: {scp_result.stderr or scp_result.stdout}"}
    restore_query = f"RESTORE DATABASE default FROM File('{remote_archive}')"
    script = f"clickhouse-client -h 127.0.0.1 --port {port} -q {shlex.quote(restore_query)} 2>&1; echo __EXIT__$?; rm -f {shlex.quote(remote_archive)}"
    ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
    result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
    stdout = (result.stdout or "").strip()
    stderr = (result.stderr or "").strip()
    exit_code = result.returncode
    for line in stdout.splitlines():
        if line.startswith("__EXIT__"):
            try:
                exit_code = int(line.replace("__EXIT__", "", 1).strip())
            except (TypeError, ValueError):
                pass
            break
    if exit_code != 0:
        return {
            "status": "failed",
            "error": stderr or stdout or f"ClickHouse RESTORE failed with code {exit_code}",
            "stdout": stdout,
            "stderr": stderr,
        }
    return {
        "status": "succeeded",
        "output": stdout,
        "details": {"method": "clickhouse-native", "target_host": host, "clickhouse_port": port},
    }
































