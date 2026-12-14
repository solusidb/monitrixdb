import asyncio
import json
from datetime import datetime, timezone
import gzip
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from typing import Any, Dict, List, Optional, Tuple
import logging

from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import flag_modified

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import BackupPlan, Job, BackupRun, Cluster
from ..services.ansible_runner import AnsibleRunner
from ..services.metrics import write_backup_metrics_snapshot
from ..services.notifications import notify_backup_event
from ..services.prometheus_client import PrometheusClient
from ..services.schedule_utils import (
    CronExpressionError,
    compute_next_run,
)
from ..services.backup_crypto import maybe_encrypt_local_artifact


logger = logging.getLogger(__name__)
UTC = timezone.utc


def _apply_local_encryption(
    artifact_path: Path,
    advanced: Dict[str, Any],
    details: Dict[str, Any],
    artifact_uri_prefix: str = "file://",
) -> Tuple[Optional[str], Dict[str, Any], Optional[str]]:
    """
    Encrypt controller-local artifact when requested.
    Returns (artifact_uri, updated_details, error_message).
    """
    try:
        out, crypto = maybe_encrypt_local_artifact(Path(artifact_path), advanced or {})
    except Exception as exc:
        return None, details, str(exc)
    updated = {**details, "encryption": crypto, "target_path": str(out)}
    return f"{artifact_uri_prefix}{out}", updated, None


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _plan_settings(plan: BackupPlan) -> Dict[str, Any]:
    try:
        return json.loads(plan.encryption_policy or "{}")
    except json.JSONDecodeError:
        return {}


def _build_plan_payload(plan: BackupPlan) -> Dict[str, Any]:
    settings = _plan_settings(plan)
    payload = {
        "method": settings.get("method", "pg_basebackup"),
        "backup_host": settings.get("backup_host"),
        "databases": settings.get("databases"),
        "include_all_databases": settings.get("include_all_databases", True),
        "notes": settings.get("notes"),
        "advanced": settings.get("advanced") or {},
        "storage": settings.get("storage") or {},
        "plan_id": str(plan.id),
        "schedule_name": settings.get("name"),
    }
    starts_at = settings.get("starts_at")
    if starts_at:
        payload["starts_at"] = starts_at
    return payload


def _cluster_prometheus_online(cluster: Cluster) -> bool:
    """
    Check if cluster exporters are online in Prometheus.
    For Redis clusters, we skip this check and return True (Redis backup doesn't require Prometheus).
    For PostgreSQL clusters, we check if postgres_exporter is online.
    """
    # Check engine type
    engine_raw = cluster.engine
    engine_lower = str(engine_raw).lower() if engine_raw else ""
    is_redis = False
    if engine_lower:
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
    
    # For Redis, ClickHouse, and MongoDB clusters, we don't need Prometheus check for backup
    if is_redis:
        return True
    if engine_lower == "clickhouse":
        return True
    if "mongodb" in engine_lower:
        return True

    # For PostgreSQL clusters, check if postgres_exporter is online
    nodes = getattr(cluster, "nodes", None) or []
    if not nodes:
        return False

    node_info: List[Dict[str, Any]] = []
    for node in nodes:
        labels = node.labels if isinstance(getattr(node, "labels", None), dict) else {}
        port = labels.get("port") or labels.get("server_port") or labels.get("postgres_port") or 5432
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = 5432
        node_info.append(
            {
                "ip": getattr(node, "ip", None) or getattr(node, "hostname", None),
                "port": port,
                "instance": f"{getattr(node, 'ip', None) or getattr(node, 'hostname', '')}:{port}",
            }
        )

    node_info = [entry for entry in node_info if entry["ip"]]
    if not node_info:
        return False

    client = PrometheusClient()

    async def _fetch() -> List[Dict[str, Any]]:
        return await client.get_postgresql_metrics(str(cluster.id), node_info)

    try:
        results = asyncio.run(_fetch())
    except Exception:
        return False

    return any(entry.get("status") == "running" for entry in results)


def _prepare_next_run(plan: BackupPlan, baseline: Optional[datetime] = None) -> Optional[datetime]:
    if not plan.enabled:
        return None
    reference = baseline or plan.next_run_at or _now_utc()
    try:
        return compute_next_run(plan.schedule, from_time=reference)
    except CronExpressionError as exc:
        plan.enabled = False
        plan.last_status = "error"
        plan.last_error = f"Invalid cron expression: {exc}"
        return None


@celery_app.task(name="tasks.backup.evaluate_backup_schedules")
def evaluate_backup_schedules() -> None:
    session: Session = SessionLocal()
    try:
        now = _now_utc()
        plans = (
            session.query(BackupPlan)
            .filter(BackupPlan.enabled.is_(True))
            .filter(BackupPlan.next_run_at.isnot(None))
            .filter(BackupPlan.next_run_at <= now)
            .options(selectinload(BackupPlan.cluster).selectinload(Cluster.nodes))
            .with_for_update(skip_locked=True)
            .all()
        )

        for plan in plans:
            cluster = plan.cluster
            plan.last_run_at = now
            plan.updated_at = now

            try:
                next_run_candidate = compute_next_run(plan.schedule, from_time=now)
            except CronExpressionError as exc:
                plan.enabled = False
                plan.last_status = "error"
                plan.last_error = f"Invalid cron expression: {exc}"
                plan.next_run_at = None
                session.commit()
                continue

            if not cluster:
                plan.last_status = "error"
                plan.last_error = "Cluster reference missing"
                plan.enabled = False
                plan.next_run_at = None
                session.commit()
                continue

            if cluster.status in ("deleting", "deleted"):
                plan.last_status = "skipped"
                plan.last_error = f"Cluster status '{cluster.status}'"
                plan.next_run_at = next_run_candidate
                session.commit()
                continue

            if _plan_settings(plan).get("kind") == "logical_sql":
                import uuid
                from app.routers.clusters import _append_job_log, _cloud_job_log_path

                settings = _plan_settings(plan)
                job_id = str(uuid.uuid4())
                log_path = _cloud_job_log_path(job_id)
                _append_job_log(log_path, f"Queued scheduled SQL backup {settings.get('name') or plan.id}.")
                session.add(Job(
                    id=job_id,
                    type="logical_sql_backup",
                    cluster_id=plan.cluster_id,
                    payload={
                        "plan_id": str(plan.id),
                        "databases": settings.get("databases") or [],
                        "tables": settings.get("tables") or [],
                        "mode": settings.get("mode") or "full",
                        "s3_bucket": settings.get("s3_bucket"),
                        "cloud_managed": True,
                    },
                    status="queued",
                    logs_uri=f"/tasks/{job_id}/logs",
                ))
                plan.last_status = "queued"
                plan.last_error = None
                plan.next_run_at = next_run_candidate
                session.commit()
                celery_app.send_task("tasks.logical_backup.run_plan", args=[str(plan.id), job_id])
                continue

            if not _cluster_prometheus_online(cluster):
                plan.last_status = "skipped"
                plan.last_error = "Cluster exporters are offline"
                plan.next_run_at = next_run_candidate
                session.commit()
                continue

            payload = _build_plan_payload(plan)
            job = Job(type="backup_run", cluster_id=plan.cluster_id, status="queued", payload=payload)
            session.add(job)

            plan.last_status = "queued"
            plan.last_error = None
            plan.next_run_at = next_run_candidate

            session.commit()
            celery_app.send_task("tasks.backup.run_backup", args=[job.id])
    finally:
        session.close()


def _extract_ssh_host(cluster: Cluster, payload: dict) -> str:
    """
    Determine which host to SSH into for running pgBackRest.
    Priority:
      1. Explicit backup_host provided in payload (host[:port])
      2. Primary node from cluster metadata
      3. First available node
      4. Read/write endpoint from cluster labels/endpoints
    """
    backup_host = (payload or {}).get("backup_host")
    if backup_host:
        return backup_host.split(":")[0]

    primary_node = None
    if hasattr(cluster, "nodes") and cluster.nodes:
        primary_node = next(
            (
                node
                for node in cluster.nodes
                if str(getattr(node, "role", "")).lower() in ("primary", "leader")
            ),
            None,
        )
        candidate_node = primary_node or cluster.nodes[0]
        if candidate_node:
            host = getattr(candidate_node, "ip", None) or getattr(candidate_node, "hostname", None)
            if host:
                return str(host)

    endpoints = getattr(cluster, "endpoints", None)
    if isinstance(endpoints, dict):
        for key in ("read_write", "primary", "write", "rw"):
            value = endpoints.get(key)
            if isinstance(value, str) and value:
                return value.split(":")[0]
    elif isinstance(endpoints, str) and endpoints:
        return endpoints.split(":")[0]

    return ""


def _extract_cluster_hosts(cluster: Cluster, payload: Dict[str, Any]) -> Tuple[list, Optional[str]]:
    host, port = _split_host_and_port(payload.get("backup_host"))
    if host:
        return [host], host

    nodes: list = []
    if hasattr(cluster, "nodes"):
        for node in cluster.nodes or []:
            addr = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if addr and addr not in nodes:
                nodes.append(addr)

    if nodes:
        return nodes, nodes[0]

    fallback_host, _ = _extract_primary_endpoint_local(cluster)
    if fallback_host:
        return [fallback_host], fallback_host

    return [], None


def _discover_ssh_config(cluster: Cluster, db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    ssh_config = payload.get("ssh_config") or {}

    if not ssh_config and isinstance(cluster.labels, dict):
        label_config = cluster.labels.get("ssh_config")
        if isinstance(label_config, dict):
            ssh_config = label_config
        else:
            candidate = {
                "user": cluster.labels.get("ssh_user"),
                "password": cluster.labels.get("ssh_password"),
                "key_path": cluster.labels.get("ssh_key_path"),
                "port": cluster.labels.get("ssh_port"),
                "sudo_password": cluster.labels.get("sudo_password"),
            }
            if any(candidate.values()):
                ssh_config = {k: v for k, v in candidate.items() if v is not None}

    if not ssh_config:
        # Try to get SSH config from the latest provision/import job
        # IMPORTANT for Redis: use provision_redis_cluster as well,
        # so we reuse the same SSH user used during provisioning.
        provision_job = (
            db.query(Job)
            .filter(
                Job.cluster_id == cluster.id,
                Job.type.in_(["provision_cluster", "provision_redis_cluster", "import_cluster"]),
            )
            .order_by(Job.started_at.desc().nullslast())
            .first()
        )
        if provision_job and isinstance(provision_job.payload, dict):
            print(f"📋 Found provision job: {provision_job.id}")
            print(f"   Payload keys: {list(provision_job.payload.keys())[:20]}...")  # Show first 20 keys for debugging
            
            payload_config = provision_job.payload.get("ssh_config")
            if isinstance(payload_config, dict):
                ssh_config = payload_config
                print(f"✅ Found SSH config dict from provision job: {provision_job.id}")
                print(f"   SSH config keys: {list(ssh_config.keys())}")
            else:
                # Try to extract SSH config from root level of payload
                # Check multiple possible field names for SSH config
                # Also check if ssh_config is nested in the payload
                ssh_user_from_payload = (
                    provision_job.payload.get("sshUser") or 
                    provision_job.payload.get("ssh_user") or
                    provision_job.payload.get("user")
                )
                ssh_key_from_payload = (
                    provision_job.payload.get("sshKeyPath") or 
                    provision_job.payload.get("ssh_key_path")
                )
                
                # Also check nested ssh_config if it exists
                nested_ssh_config = provision_job.payload.get("ssh_config")
                if isinstance(nested_ssh_config, dict):
                    ssh_user_from_payload = ssh_user_from_payload or nested_ssh_config.get("user")
                    ssh_key_from_payload = ssh_key_from_payload or nested_ssh_config.get("key_path")
                    print(f"   Found nested ssh_config with keys: {list(nested_ssh_config.keys())}")
                
                candidate = {
                    "user": ssh_user_from_payload,
                    "password": (
                        provision_job.payload.get("sshPassword") or 
                        provision_job.payload.get("ssh_password") or
                        (nested_ssh_config.get("password") if isinstance(nested_ssh_config, dict) else None)
                    ),
                    "key_path": ssh_key_from_payload,
                    "port": (
                        provision_job.payload.get("sshPort") or 
                        provision_job.payload.get("ssh_port") or
                        (nested_ssh_config.get("port") if isinstance(nested_ssh_config, dict) else None)
                    ),
                    "sudo_password": (
                        provision_job.payload.get("sshSudoPassword") or 
                        provision_job.payload.get("ssh_sudo_password") or
                        (nested_ssh_config.get("sudo_password") if isinstance(nested_ssh_config, dict) else None)
                    ),
                }
                if any(candidate.values()):
                    ssh_config = {k: v for k, v in candidate.items() if v is not None}
                    print(f"📋 Extracted SSH config from provision job payload: {provision_job.id}")
                    print(f"   SSH User found: {candidate.get('user') or 'None'}")
                    print(f"   SSH Key Path found: {candidate.get('key_path') or 'None'}")
                else:
                    print(f"⚠️ No SSH config found in provision job payload")
        else:
            print(f"⚠️ No provision job found for cluster {cluster.id}")

    sanitized = {}
    for key in ("user", "password", "key_path", "port", "sudo_password"):
        value = ssh_config.get(key) if isinstance(ssh_config, dict) else None
        if value is not None:
            sanitized[key] = value
    
    # If no key_path is set, try to find default SSH keys
    if not sanitized.get("key_path"):
        default_keys = [
            os.path.expanduser("~/.ssh/id_ed25519"),
            os.path.expanduser("~/.ssh/id_rsa"),
            os.path.expanduser("~/.ssh/id_dsa"),
        ]
        for key_path in default_keys:
            if os.path.exists(key_path):
                sanitized["key_path"] = key_path
                print(f"🔑 Using default SSH key: {key_path}")
                break
    
    if "port" in sanitized:
        try:
            sanitized["port"] = int(sanitized["port"])
        except (TypeError, ValueError):
            sanitized.pop("port", None)
    return sanitized


POSTGRES_PATH_EXPORT = (
    "export PATH=/usr/lib/postgresql/17/bin:/usr/lib/postgresql/16/bin:/usr/lib/postgresql/15/bin:"
    "/usr/lib/postgresql/14/bin:/usr/lib/postgresql/13/bin:/usr/lib/postgresql/12/bin:"
    "/usr/pgsql-17/bin:/usr/pgsql-16/bin:/usr/pgsql-15/bin:/usr/pgsql-14/bin:/usr/pgsql-13/bin:"
    "/usr/pgsql-12/bin:/usr/local/pgsql/bin:/usr/local/bin:/usr/bin:$PATH"
)


def _prepare_ssh_connection(cluster: Cluster, db: Session, payload: Dict[str, Any]) -> Dict[str, Any]:
    print(f"🔍 Discovering SSH config for cluster {cluster.id}...")
    ssh_config = dict(_discover_ssh_config(cluster, db, payload) or {})
    print(f"📋 Discovered SSH config keys: {list(ssh_config.keys())}")
    
    # IMPORTANT: Use the user from SSH config (from provision job) if available
    # This ensures we use the same user that was used during provisioning
    # Only fallback to engine-specific default if no user is found in config
    user = ssh_config.get("user")
    if not user:
        # Try to infer user from SSH key path (e.g., ~/.ssh/id_rsa -> username)
        key_path = ssh_config.get("key_path")
        if key_path:
            # Extract username from key path if it's in home directory format
            key_path_str = str(key_path)
            if "/Users/" in key_path_str:
                # Extract username from /Users/username/.ssh/...
                parts = key_path_str.split("/Users/")
                if len(parts) > 1:
                    potential_user = parts[1].split("/")[0]
                    if potential_user:
                        user = potential_user
                        print(f"🔍 Inferred SSH user from key path: {user}")
        
        # If still no user, use engine-specific default
        if not user:
            engine_lower = (cluster.engine or "").lower()
            is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
            default_user = "redis" if is_redis else "postgres"
            user = default_user
            print(f"⚠️ No SSH user found in config, using engine default: {user}")
            print(f"   Note: This may cause 'Permission denied' if provisioning used a different user!")
            print(f"   Suggestion: Ensure SSH user is stored in provision job payload or cluster labels")
    else:
        print(f"✅ Using SSH user from provision job/config: {user}")
    
    ssh_config["user"] = str(user)

    key_path = ssh_config.get("key_path")
    if key_path:
        expanded_path = os.path.expanduser(str(key_path))
        ssh_config["key_path"] = expanded_path
        print(f"🔑 Expanded SSH key path: {expanded_path}")

    port = ssh_config.get("port")
    if port is not None:
        try:
            ssh_config["port"] = int(port)
        except (TypeError, ValueError):
            ssh_config.pop("port", None)

    return ssh_config


def _build_ssh_command(
    host: str,
    ssh_config: Dict[str, Any],
    remote_args: Optional[List[str]] = None,
    ssh_binary: str = "/usr/bin/ssh",
) -> List[str]:
    """
    Build SSH command.
    
    ssh_binary parameter allows us to force a full path (e.g., /usr/bin/ssh) in environments
    where PATH might not include the ssh client (such as Celery workers under systemd).
    """
    cmd: List[str] = [ssh_binary, "-o", "StrictHostKeyChecking=no", "-o", "BatchMode=yes"]
    key_path = ssh_config.get("key_path")
    if key_path and os.path.exists(key_path):
        cmd.extend(["-i", str(key_path)])
    elif ssh_config.get("password"):
        # If password is provided, use sshpass (if available) or expect script
        # For now, just remove BatchMode to allow password prompt
        cmd = [ssh_binary, "-o", "StrictHostKeyChecking=no"]
        if key_path:
            cmd.extend(["-i", str(key_path)])
    port = ssh_config.get("port")
    if port:
        cmd.extend(["-p", str(port)])
    user = ssh_config.get("user") or "postgres"
    cmd.append(f"{user}@{host}")
    if remote_args:
        cmd.extend(remote_args)
    return cmd


def _build_scp_command(ssh_config: Dict[str, Any], source: str, destination: str, recursive: bool = False) -> List[str]:
    cmd: List[str] = ["scp", "-o", "StrictHostKeyChecking=no"]
    if recursive:
        cmd.append("-r")
    key_path = ssh_config.get("key_path")
    if key_path:
        cmd.extend(["-i", str(key_path)])
    port = ssh_config.get("port")
    if port:
        cmd.extend(["-P", str(port)])
    cmd.extend([source, destination])
    return cmd


def _split_host_and_port(value: Optional[str]) -> Tuple[Optional[str], Optional[int]]:
    if not value:
        return None, None
    value = value.strip()
    if not value:
        return None, None
    if ":" in value:
        host, port_str = value.rsplit(":", 1)
        host = host.strip() or None
        try:
            port = int(port_str)
        except (TypeError, ValueError):
            port = None
        return host, port
    return value, None


def _extract_primary_endpoint_local(cluster: Cluster) -> Tuple[Optional[str], Optional[int]]:
    endpoints = getattr(cluster, "endpoints", None)
    if endpoints:
        parsed = endpoints
        if isinstance(parsed, str):
            try:
                import json
                parsed = json.loads(parsed)
            except (json.JSONDecodeError, TypeError):
                host, port = _split_host_and_port(parsed)
                return host, port
        if isinstance(parsed, dict):
            for key in ("read_write", "primary", "write", "rw"):
                host, port = _split_host_and_port(parsed.get(key))
                if host:
                    return host, port

    if hasattr(cluster, "nodes") and cluster.nodes:
        # Determine engine to look for appropriate role
        engine_lower = (cluster.engine or "").lower()
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
        primary_roles = ("master", "primary", "leader") if is_redis else ("primary", "leader")
        
        primary_node = next(
            (
                node
                for node in cluster.nodes
                if str(getattr(node, "role", "")).lower() in primary_roles
            ),
            None,
        )
        candidates = [primary_node] if primary_node else list(cluster.nodes)
        for node in candidates:
            if not node:
                continue
            host = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if not host:
                continue
            labels = getattr(node, "labels", {}) if isinstance(getattr(node, "labels", None), dict) else {}
            # For Redis, check redis_port; for PostgreSQL, check postgres_port
            if is_redis:
                port_value = labels.get("port") or labels.get("server_port") or labels.get("redis_port")
            else:
                port_value = labels.get("port") or labels.get("server_port") or labels.get("postgres_port")
            try:
                port = int(port_value) if port_value else None
            except (TypeError, ValueError):
                port = None
            return host, port

    return None, None


def _resolve_mysql_credentials(cluster: Cluster, db: Session) -> Tuple[str, str, str]:
    """Resolve MySQL credentials for backup tasks.
    
    Prefers 'backup' user over 'root' for XtraBackup compatibility.
    The 'backup' user is created during provisioning with mysql_native_password.
    """
    username = "backup"  # Prefer backup user for XtraBackup
    password: Optional[str] = None
    database_name = "mysql"

    # Try to get password from Vault first
    try:
        from ..services.vault_client import get_vault_client
        vault = get_vault_client()
        if vault:
            vault_path = f"clusters/{cluster.id}/mysql/passwords"
            vault_secrets = vault.get_secret(vault_path)
            if vault_secrets:
                password = vault_secrets.get("mysql_backup_password") or vault_secrets.get("mysql_root_password") or vault_secrets.get("mysql_password")
                if password:
                    logger.debug(f"Retrieved MySQL backup password from Vault at {vault_path}")
    except Exception as vault_error:
        logger.debug(f"Could not get password from Vault: {vault_error}")

    # Canonical Vault path (import/cloud) + label fallback only when allowed
    if not password:
        try:
            from ..services.connection_manager import (
                load_cluster_db_secret,
                password_from_labels,
                allow_label_db_passwords,
            )

            secret = load_cluster_db_secret(cluster)
            if secret:
                password = (
                    secret.get("mysql_backup_password")
                    or secret.get("mysql_root_password")
                    or secret.get("mysql_password")
                    or secret.get("password")
                )
            if not password:
                password = password_from_labels(
                    cluster.labels,
                    "mysql_password",
                    "mysql_root_password",
                    "db_password",
                )
            if isinstance(cluster.labels, dict):
                database_name = (
                    cluster.labels.get("mysql_database")
                    or cluster.labels.get("db_database")
                    or database_name
                )
            if not password and allow_label_db_passwords():
                provision_job = (
                    db.query(Job)
                    .filter(
                        Job.cluster_id == cluster.id,
                        Job.type == "provision_cluster",
                    )
                    .order_by(Job.started_at.desc().nullslast())
                    .first()
                )
                if provision_job and isinstance(provision_job.payload, dict):
                    node_config = provision_job.payload.get("node_config", {})
                    password = (
                        node_config.get("db_password")
                        or node_config.get("mysql_root_password")
                        or node_config.get("mysql_password")
                    )
        except Exception as cred_err:
            logger.debug("MySQL credential resolve fallback failed: %s", cred_err)

    # Prefer backup user (mysql_native_password); password may still be root's
    return username, password or "", database_name


def _resolve_postgres_credentials(cluster: Cluster, db: Session) -> Tuple[str, str, str]:
    username = "postgres"
    password: Optional[str] = None
    database_name = "postgres"

    try:
        from ..services.connection_manager import (
            load_cluster_db_secret,
            password_from_labels,
            allow_label_db_passwords,
        )

        secret = load_cluster_db_secret(cluster)
        if secret:
            password = (
                secret.get("postgres_password")
                or secret.get("postgres_root_password")
                or secret.get("password")
            )
            username = secret.get("username") or username
            if secret.get("database"):
                database_name = secret.get("database") or database_name
        if isinstance(cluster.labels, dict):
            username = cluster.labels.get("postgres_user", username) or username
            database_name = cluster.labels.get("postgres_database") or database_name
            if not password:
                password = password_from_labels(cluster.labels, "postgres_password", "db_password")
        if not password and allow_label_db_passwords():
            provision_job = (
                db.query(Job)
                .filter(Job.cluster_id == cluster.id, Job.type == "provision_cluster")
                .order_by(Job.started_at.desc().nullslast())
                .first()
            )
            if provision_job and isinstance(provision_job.payload, dict):
                node_config = provision_job.payload.get("node_config") or {}
                username = node_config.get("db_user") or username
                password = node_config.get("db_password") or password
                database_name = (
                    node_config.get("db_name") or node_config.get("database") or database_name
                )
    except Exception as vault_error:
        logger.debug("PostgreSQL credential resolve failed: %s", vault_error)

    if not password:
        password = "postgres"

    return username, password, database_name or "postgres"


def _render_backup_subdirectory(template: Optional[str], cluster: Cluster, backup_run_id: str) -> str:
    now = datetime.utcnow()
    base = template or f"{cluster.name}-{now.strftime('%Y%m%d-%H%M%S')}"
    replacements = {
        "%I": backup_run_id,
        "%N": cluster.name,
        "%Y%m%d%H%M%S": now.strftime("%Y%m%d%H%M%S"),
        "%Y%m%d": now.strftime("%Y%m%d"),
        "%H%M%S": now.strftime("%H%M%S"),
    }
    for token, replacement in replacements.items():
        base = base.replace(token, replacement)
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", base).strip("-")
    return slug or backup_run_id


def _resolve_backup_target(cluster: Cluster, payload: Dict[str, Any]) -> Tuple[str, int]:
    host, port = _split_host_and_port((payload or {}).get("backup_host"))
    if not host:
        fallback_host, fallback_port = _extract_primary_endpoint_local(cluster)
        host = fallback_host
        port = port or fallback_port
    if not host:
        raise ValueError("No backup host available. Provide backup_host or configure cluster endpoints.")
    
    # Determine default port based on engine
    engine_lower = (cluster.engine or "").lower()
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    default_port = 3306 if is_mysql else 5432
    
    return host, int(port or default_port)


def _mask_command_secret(command: str, secret: Optional[str]) -> str:
    if not secret:
        return command
    masked = command
    for token in {secret, shlex.quote(secret)}:
        masked = masked.replace(token, "******")
    return masked


def _normalize_compression_settings(settings: Optional[Dict[str, Any]]) -> Tuple[bool, int]:
    if not isinstance(settings, dict):
        return False, 0
    enabled = bool(settings.get("compression_enabled"))
    level = settings.get("compression_level")
    try:
        level_int = int(level)
    except (TypeError, ValueError):
        level_int = 0
    if enabled:
        if level_int <= 0 or level_int > 9:
            level_int = 6
    else:
        level_int = 0
    return enabled, level_int


def execute_backup_pgbackrest(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    backup_type: Optional[str],
    db: Session,
) -> Dict[str, Any]:
    """Execute pgBackRest backup via SSH."""
    ssh_host = _extract_ssh_host(cluster, payload)
    if not ssh_host:
        host, _ = _extract_primary_endpoint_local(cluster)
        ssh_host = host
    if not ssh_host:
        return {
            "status": "failed",
            "error": "Unable to determine backup host for pgBackRest execution",
        }

    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "postgres"
    type_flag = backup_type or "incr"
    remote_command = (
        f"{POSTGRES_PATH_EXPORT}; "
        f"sudo -u postgres env PATH=\"$PATH\" "
        f"pgbackrest --stanza={shlex.quote(cluster.name)} --type={shlex.quote(type_flag)} backup"
    )
    cmd = _build_ssh_command(ssh_host, ssh_config, ["bash", "-lc", shlex.quote(remote_command)])
    command_display = " ".join(shlex.quote(part) for part in cmd)

    base_details = {
        "method": f"pgbackrest:{type_flag}",
        "target_host": ssh_host,
        "ssh_user": ssh_user,
    }

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        
        if result.returncode == 0:
            artifact_uri = f"s3://{os.getenv('BACKUP_BUCKET', 'dbaas-backups')}/pgbackrest/{cluster.name}/{backup_run_id}"
            return {
                "status": "succeeded",
                "artifact_uri": artifact_uri,
                "output": stdout,
                "command": command_display,
                "details": base_details,
            }

        error_message = stderr or stdout or f"pgBackRest command exited with code {result.returncode}"
        return {
            "status": "failed",
            "error": error_message,
            "command": command_display,
            "stdout": stdout,
            "stderr": stderr,
            "details": base_details,
        }
    except subprocess.TimeoutExpired:
        return {
            "status": "failed",
            "error": "Backup timeout after 1 hour",
            "command": command_display,
            "details": base_details,
        }
    except Exception as exc:
        return {
            "status": "failed",
            "error": str(exc),
            "command": command_display,
            "details": base_details,
        }


def execute_backup_pg_basebackup(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    try:
        host, port = _resolve_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}

    username, password, _ = _resolve_postgres_credentials(cluster, db)
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, compression_level = _normalize_compression_settings(advanced)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "postgres"

    location = (storage.get("location") or "controller").lower()
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    base_details: Dict[str, Any] = {
        "method": "pg_basebackup",
        "storage_location": location,
        "target_host": host,
        "ssh_user": ssh_user,
    }

    if location == "controller":
        base_directory = storage.get("directory") or "/var/lib/postgresql/backups"
        target_dir = (Path(base_directory).expanduser() / subdir_name).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        if any(target_dir.iterdir()):
            return {
                "status": "failed",
                "error": f"Backup destination '{target_dir}' must be empty for pg_basebackup tar output.",
                "details": {**base_details, "target_path": str(target_dir)},
            }

        compression_flags = ""
        if compression_enabled:
            compression_flags += " -z"
            if compression_level:
                compression_flags += f" -Z {compression_level}"

        remote_identifier = f"pgbasebackup-{backup_run_id[:8]}"
        script = (
            "set -e;"
            f"{POSTGRES_PATH_EXPORT};"
            "TMP_DIR=$(mktemp -d /tmp/" + remote_identifier + "-XXXXXX);"
            f"export PGPASSWORD={shlex.quote(password or '')};"
            f"pg_basebackup -h 127.0.0.1 -p {port} -U {shlex.quote(username)} "
            f"-D \"$TMP_DIR\" -F tar -X stream --progress{compression_flags};"
            "echo \"__TMP_DIR__$TMP_DIR\""
        )
        # Use explicit ssh binary path to avoid PATH issues in Celery environment
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)], ssh_binary="/usr/bin/ssh")

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"pg_basebackup exited with code {result.returncode}",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": str(target_dir)},
            }

        tmp_dir = None
        for line in stdout.splitlines()[::-1]:
            if line.startswith("__TMP_DIR__"):
                tmp_dir = line.replace("__TMP_DIR__", "", 1).strip()
                break
        if not tmp_dir:
            return {
                "status": "failed",
                "error": "Failed to determine remote temporary directory for pg_basebackup output.",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": str(target_dir)},
            }

        target_dir.mkdir(parents=True, exist_ok=True)
        remote_identity = f"{ssh_user}@{host}"
        scp_cmd = _build_scp_command(
            ssh_config,
            f"{remote_identity}:{tmp_dir}/",
            str(target_dir),
            recursive=True,
        )
        scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
        scp_stdout = (scp_result.stdout or "").strip()
        scp_stderr = (scp_result.stderr or "").strip()
        scp_display = " ".join(shlex.quote(part) for part in scp_cmd)

        cleanup_cmd = _build_ssh_command(host, ssh_config, ["rm", "-rf", tmp_dir])
        subprocess.run(cleanup_cmd, capture_output=True, text=True, timeout=300)

        if scp_result.returncode != 0:
            shutil.rmtree(target_dir, ignore_errors=True)
            return {
                "status": "failed",
                "error": scp_stderr or scp_stdout or f"Failed to copy backup files from {host}",
                "command": f"{command_display}; {scp_display}",
                "stdout": "\n".join(filter(None, [stdout, scp_stdout])),
                "stderr": "\n".join(filter(None, [stderr, scp_stderr])),
                "details": {**base_details, "target_path": str(target_dir)},
            }

        copied_dir = target_dir / Path(tmp_dir).name
        if copied_dir.exists() and copied_dir.is_dir():
            for item in list(copied_dir.iterdir()):
                shutil.move(str(item), target_dir)
            shutil.rmtree(copied_dir, ignore_errors=True)

        artifact_uri = f"file://{target_dir}"
        combined_stdout = "\n".join(filter(None, [stdout, scp_stdout]))
        combined_stderr = "\n".join(filter(None, [stderr, scp_stderr]))
        success_details = {
            **base_details,
            "target_path": str(target_dir),
            "source_host": remote_identity,
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }
        enc_uri, success_details, enc_err = _apply_local_encryption(
            target_dir, advanced, success_details
        )
        if enc_err:
            shutil.rmtree(target_dir, ignore_errors=True)
            return {
                "status": "failed",
                "error": f"Backup encryption failed: {enc_err}",
                "details": success_details,
            }
        if enc_uri:
            artifact_uri = enc_uri
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": combined_stdout,
            "command": f"{command_display}; {scp_display}",
            "details": success_details,
            "stderr": combined_stderr or None,
        }

    if location == "node":
        ssh_host = _extract_ssh_host(cluster, payload) or host
        if not ssh_host:
            return {
                "status": "failed",
                "error": "Unable to determine target node for pg_basebackup execution.",
                "details": base_details,
            }

        remote_root = storage.get("node_directory") or "/var/lib/postgresql/backups"
        remote_target_dir = f"{remote_root.rstrip('/')}/{subdir_name}"
        compression_flags = ""
        if compression_enabled:
            compression_flags += " -z"
            if compression_level:
                compression_flags += f" -Z {compression_level}"

        script_lines = [
            "set -e",
            POSTGRES_PATH_EXPORT,
            f"rm -rf {shlex.quote(remote_target_dir)}",
            f"mkdir -p {shlex.quote(remote_target_dir)}",
            f"export PGPASSWORD={shlex.quote(password or '')}",
            (
                f"pg_basebackup -h 127.0.0.1 -p {port} -U {shlex.quote(username)} "
                f"-D {shlex.quote(remote_target_dir)} -F tar -X stream --progress{compression_flags}"
            ),
        ]
        script = " && ".join(script_lines)
        ssh_cmd = _build_ssh_command(ssh_host, ssh_config, ["bash", "-lc", shlex.quote(script)])

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        node_details = {
            **base_details,
            "target_host": ssh_host,
            "target_path": remote_target_dir,
            "source_host": f"{ssh_user}@{ssh_host}",
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }

        if result.returncode == 0:
            artifact_uri = f"ssh://{ssh_user}@{ssh_host}{remote_target_dir}"
            return {
                "status": "succeeded",
                "artifact_uri": artifact_uri,
                "output": stdout,
                "command": command_display,
                "details": node_details,
            }

        error_message = stderr or stdout or f"pg_basebackup exited with code {result.returncode}"
        return {
            "status": "failed",
            "error": error_message,
            "command": command_display,
            "stdout": stdout,
            "stderr": stderr,
            "details": node_details,
        }

    return {
        "status": "failed",
        "error": f"Unsupported storage location '{location}' for pg_basebackup",
        "details": base_details,
    }


def _resolve_redis_credentials(cluster: Cluster, db: Session) -> Optional[str]:
    """
    Resolve Redis password for backup tasks.
    
    Delegates to the central helper in clusters router, which:
      - Prefers Vault (redis_secret_path or default kv/dbone/redis/{cluster.id})
      - Falls back to legacy sources (labels, jobs, node labels)
    """
    try:
        from ..routers.clusters import _get_redis_password
        return _get_redis_password(cluster, db)
    except Exception as e:
        logger.warning(f"Failed to resolve Redis credentials via _get_redis_password: {e}")
        return None


def _resolve_redis_backup_target(cluster: Cluster, payload: Dict[str, Any]) -> Tuple[str, int]:
    """Resolve Redis backup target host and port."""
    host, port = _split_host_and_port((payload or {}).get("backup_host"))
    if not host:
        fallback_host, fallback_port = _extract_primary_endpoint_local(cluster)
        host = fallback_host
        port = port or fallback_port
    if not host:
        raise ValueError("No backup host available. Provide backup_host or configure cluster endpoints.")
    
    # Default Redis port is 6379
    default_port = 6379
    if hasattr(cluster, "nodes") and cluster.nodes:
        for node in cluster.nodes:
            if isinstance(node.labels, dict):
                node_port = node.labels.get("redis_port")
                if node_port:
                    try:
                        default_port = int(node_port)
                        break
                    except (TypeError, ValueError):
                        pass
    
    if isinstance(cluster.labels, dict):
        cluster_port = cluster.labels.get("redis_port")
        if cluster_port:
            try:
                default_port = int(cluster_port)
            except (TypeError, ValueError):
                pass
    
    return host, int(port or default_port)


def _resolve_mongodb_primary(cluster: Cluster, payload: Dict[str, Any]) -> Tuple[str, int]:
    """Resolve MongoDB primary host and port for backup/restore."""
    host, port = _split_host_and_port((payload or {}).get("backup_host"))
    if host:
        return host, int(port or 27017)
    endpoints = getattr(cluster, "endpoints", None)
    if isinstance(endpoints, dict):
        rw = endpoints.get("read_write")
        if rw:
            h, p = _split_host_and_port(rw)
            if h:
                return h, int(p or 27017)
    if isinstance(endpoints, str):
        try:
            parsed = json.loads(endpoints)
            if isinstance(parsed, dict) and parsed.get("read_write"):
                h, p = _split_host_and_port(parsed["read_write"])
                if h:
                    return h, int(p or 27017)
        except (json.JSONDecodeError, TypeError):
            pass
    default_port = 27017
    if hasattr(cluster, "nodes") and cluster.nodes:
        engine_lower = (cluster.engine or "").lower()
        primary_roles = ("primary", "leader", "master")
        for node in cluster.nodes:
            if str(getattr(node, "role", "")).lower() not in primary_roles:
                continue
            h = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if not h:
                continue
            labels = getattr(node, "labels", {}) if isinstance(getattr(node, "labels", None), dict) else {}
            p = labels.get("mongodb_port") or labels.get("port") or labels.get("server_port")
            try:
                default_port = int(p) if p else 27017
            except (TypeError, ValueError):
                default_port = 27017
            return h, default_port
        # No primary found, use first node
        node = cluster.nodes[0]
        h = getattr(node, "ip", None) or getattr(node, "hostname", None)
        if h:
            labels = getattr(node, "labels", {}) if isinstance(getattr(node, "labels", None), dict) else {}
            p = labels.get("mongodb_port") or labels.get("port") or labels.get("server_port")
            try:
                default_port = int(p) if p else 27017
            except (TypeError, ValueError):
                default_port = 27017
            return h, default_port
    raise ValueError("No MongoDB primary host available. Configure cluster endpoints or nodes.")


def _resolve_mongodb_credentials(cluster: Cluster) -> Optional[str]:
    """Resolve MongoDB password from cluster labels (if auth was configured)."""
    if not isinstance(getattr(cluster, "labels", None), dict):
        return None
    return cluster.labels.get("mongodb_password") or None


def _resolve_clickhouse_primary(cluster: Cluster, payload: Dict[str, Any]) -> Tuple[str, int]:
    """Resolve ClickHouse primary host and native port (9000) for backup."""
    backup_host = (payload or {}).get("backup_host")
    if backup_host:
        host, port = _split_host_and_port(backup_host)
        if host:
            p = int(port or 9000)
            # UI often sends node with Postgres port 5432; force ClickHouse native port
            if p == 5432 or p == 8123:
                p = 9000
            return host, p
    endpoints = getattr(cluster, "endpoints", None)
    if isinstance(endpoints, dict):
        rw = endpoints.get("read_write")
        if rw:
            h, p = _split_host_and_port(rw)
            if h:
                return h, int(p or 9000)
    if hasattr(cluster, "nodes") and cluster.nodes:
        primary_roles = ("primary", "leader", "master")
        for node in cluster.nodes:
            if str(getattr(node, "role", "")).lower() not in primary_roles:
                continue
            h = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if not h:
                continue
            labels = getattr(node, "labels", {}) if isinstance(getattr(node, "labels", None), dict) else {}
            # clickhouse-client uses native port 9000
            p = labels.get("clickhouse_tcp_port") or labels.get("port") or labels.get("server_port")
            try:
                port = int(p) if p else 9000
            except (TypeError, ValueError):
                port = 9000
            return h, port
        node = cluster.nodes[0]
        h = getattr(node, "ip", None) or getattr(node, "hostname", None)
        if h:
            labels = getattr(node, "labels", {}) if isinstance(getattr(node, "labels", None), dict) else {}
            p = labels.get("clickhouse_tcp_port") or labels.get("port") or labels.get("server_port")
            try:
                port = int(p) if p else 9000
            except (TypeError, ValueError):
                port = 9000
            return h, port
    raise ValueError("No ClickHouse primary host available. Configure cluster endpoints or nodes.")


def _clickhouse_version_tuple(version: str) -> Tuple[int, ...]:
    parts: list = []
    for piece in (version or "").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts[:3])


def _clickhouse_remote_version(host: str, port: int, ssh_config: Dict[str, Any]) -> str:
    script = f"clickhouse-client -h 127.0.0.1 --port {int(port)} -q 'SELECT version()'"
    cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    line = ((result.stdout or "").strip().splitlines() or [""])[0].strip()
    return line if result.returncode == 0 else ""


def _clickhouse_legacy_dump_script(port: int, dest_path: str) -> str:
    """Schema plus data dump for ClickHouse versions that have no BACKUP statement."""
    dest = shlex.quote(dest_path)
    dest_dir = shlex.quote(str(Path(dest_path).parent))
    work = shlex.quote(dest_path + ".work")
    return (
        "set -eu; "
        f"rm -rf {work}; mkdir -p {work}/schema {work}/data {dest_dir}; "
        f"clickhouse-client -h 127.0.0.1 --port {int(port)} -q "
        "\"SELECT name FROM system.databases WHERE name NOT IN ('system','INFORMATION_SCHEMA','information_schema') FORMAT TSV\" "
        f"> {work}/databases.list; "
        f"while IFS= read -r db; do "
        "[ -z \"$db\" ] && continue; "
        f"mkdir -p {work}/schema/\"$db\" {work}/data/\"$db\"; "
        f"clickhouse-client -h 127.0.0.1 --port {int(port)} -q \"SHOW CREATE DATABASE \\`$db\\`\" "
        f"> {work}/schema/\"$db\"/database.sql || true; "
        f"clickhouse-client -h 127.0.0.1 --port {int(port)} -q "
        "\"SELECT name FROM system.tables WHERE database='$db' AND engine NOT LIKE '%View%' FORMAT TSV\" "
        f"| while IFS= read -r tbl; do "
        "[ -z \"$tbl\" ] && continue; "
        f"clickhouse-client -h 127.0.0.1 --port {int(port)} -q \"SHOW CREATE TABLE \\`$db\\`.\\`$tbl\\`\" "
        f"> {work}/schema/\"$db\"/\"$tbl\".sql; "
        f"clickhouse-client -h 127.0.0.1 --port {int(port)} -q \"SELECT * FROM \\`$db\\`.\\`$tbl\\` FORMAT TabSeparatedWithNames\" "
        f"> {work}/data/\"$db\"/\"$tbl\".tsv; "
        "done; "
        "done < " + work + "/databases.list; "
        f"tar -C {work} -cf {dest} schema data databases.list; "
        f"chmod 644 {dest}; rm -rf {work}; "
        f"echo OK:{dest_path}"
    )


def _clickhouse_backup_collect_script(archive_name: str, dest_path: str) -> str:
    """Find a ClickHouse File() backup as root and copy it to dest_path.

    user_files is owned by the clickhouse user, so the SSH user cannot see it.
    A directory backup is packed into dest_path.tar.
    """
    name = shlex.quote(archive_name)
    dest = shlex.quote(dest_path)
    dest_dir = shlex.quote(str(Path(dest_path).parent))
    return (
        "set -eu; "
        f"sudo -n mkdir -p {dest_dir}; "
        "F=$(sudo -n find /var/lib/clickhouse -name " + name + " -print -quit 2>/dev/null || true); "
        'if [ -z "$F" ] || ! sudo -n test -e "$F"; then '
        "echo NOFILE; "
        "sudo -n find /var/lib/clickhouse -maxdepth 4 -name 'clickhouse_backup_*' -printf '%y %p\\n' 2>/dev/null | head -n 20 || true; "
        "exit 1; "
        "fi; "
        'if sudo -n test -d "$F"; then '
        f"sudo -n tar -C \"$(dirname \"$F\")\" -cf {dest}.tar \"$(basename \"$F\")\"; "
        f"sudo -n chmod 644 {dest}.tar; "
        'sudo -n rm -rf "$F"; '
        f"echo OK:{dest_path}.tar; "
        "else "
        f"sudo -n cp -a \"$F\" {dest}; "
        f"sudo -n chmod 644 {dest}; "
        f"if [ \"$F\" != {dest} ]; then sudo -n rm -f \"$F\"; fi; "
        f"echo OK:{dest_path}; "
        "fi"
    )


def execute_backup_clickhouse(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute ClickHouse backup using native BACKUP TO File (ClickHouse 22.8+)."""
    try:
        host, port = _resolve_clickhouse_primary(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "ubuntu"
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, _ = _normalize_compression_settings(advanced)
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    short_id = backup_run_id[:12].replace("-", "_")
    base_details: Dict[str, Any] = {
        "method": "clickhouse-native",
        "storage_location": (storage.get("location") or "controller").lower(),
        "target_host": host,
        "clickhouse_port": port,
        "ssh_user": ssh_user,
    }
    if not ssh_config.get("key_path") and not ssh_config.get("password"):
        return {
            "status": "failed",
            "error": "SSH authentication not configured for ClickHouse backup.",
            "details": base_details,
        }
    server_version = _clickhouse_remote_version(host, port, ssh_config)
    base_details["clickhouse_version"] = server_version or "unknown"
    use_native_backup = _clickhouse_version_tuple(server_version) >= (22, 8)
    # ClickHouse writes File() to user_files_path (often /var/lib/clickhouse/user_files/).
    # - storage "node": find file on node and move to node_directory. No SCP.
    # - storage "controller": find file, copy to /tmp on node (so ssh_user can read), then SCP to controller.
    location = (storage.get("location") or "controller").lower()
    node_directory = storage.get("node_directory") or "/var/lib/clickhouse/backups"
    remote_dir = f"{node_directory}/{subdir_name}"
    archive_name = (
        f"clickhouse_backup_{short_id}.zip"
        if use_native_backup
        else f"clickhouse_backup_{short_id}.tar"
    )
    user_files_name = archive_name
    remote_file = f"/tmp/{archive_name}"
    dest_on_node = f"{remote_dir}/{archive_name}"
    if not use_native_backup:
        dump_dest = dest_on_node if location == "node" else remote_file
        dump_cmd = _build_ssh_command(
            host, ssh_config, ["bash", "-lc", shlex.quote(_clickhouse_legacy_dump_script(port, dump_dest))]
        )
        dump_result = subprocess.run(dump_cmd, capture_output=True, text=True, timeout=7200)
        dump_out = (dump_result.stdout or "").strip()
        saved_path = next((line[3:].strip() for line in dump_out.splitlines() if line.startswith("OK:")), "")
        base_details["method"] = "clickhouse-logical"
        if dump_result.returncode != 0 or not saved_path:
            return {
                "status": "failed",
                "error": (
                    f"ClickHouse {server_version or 'unknown'} has no BACKUP statement (added in 22.8). "
                    "A table dump was attempted instead and failed. "
                    f"(stdout={dump_out!r}, stderr={(dump_result.stderr or '').strip()!r})"
                ),
                "details": base_details,
                "stdout": dump_out,
            }
        if location == "node":
            return {
                "status": "succeeded",
                "artifact_uri": f"file://{host}:{saved_path}",
                "output": dump_out,
                "details": {**base_details, "target_path": saved_path, "storage_location": "node"},
            }
        storage = {**storage, "directory": storage.get("directory") or "/var/lib/clickhouse/backups"}
        # Hand the archive to the controller copy path below.
        stdout = dump_out
        copy_out = dump_out
        copy_result_returncode = 0
    else:
        stdout = ""
        copy_out = ""
        copy_result_returncode = None
    backup_query = f"BACKUP DATABASE default TO File('{user_files_name}')"
    script = (
        f"out=$(clickhouse-client -h 127.0.0.1 --port {port} -q {shlex.quote(backup_query)} 2>&1); "
        "rc=$?; printf '%s\\n' \"$out\"; "
        "if [ \"$rc\" -ne 0 ]; then exit \"$rc\"; fi; "
        "echo __CH_DONE__"
    )
    if use_native_backup:
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"ClickHouse BACKUP failed with code {result.returncode}",
                "details": base_details,
                "stdout": stdout,
                "stderr": stderr,
            }
    discover_script = _clickhouse_backup_collect_script(archive_name, dest_on_node if location == "node" else remote_file)

    if location == "node" and use_native_backup:
        discover_and_move = discover_script
        move_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(discover_and_move)])
        move_result = subprocess.run(move_cmd, capture_output=True, text=True, timeout=120)
        move_out = (move_result.stdout or "").strip()
        saved_path = next((line[3:].strip() for line in move_out.splitlines() if line.startswith("OK:")), "")
        if move_result.returncode != 0 or not saved_path:
            return {
                "status": "failed",
                "error": "ClickHouse backup file not found on node after BACKUP. "
                "The file is owned by the clickhouse user, so it is read with sudo. "
                "(stdout=%r, stderr=%r)" % (move_out, (move_result.stderr or "").strip()),
                "details": base_details,
                "stdout": stdout,
            }
        artifact_uri = f"file://{host}:{saved_path}"
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": stdout,
            "details": {**base_details, "target_path": saved_path, "storage_location": "node"},
        }

    if use_native_backup:
        discover_and_copy = discover_script
        copy_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(discover_and_copy)])
        copy_result = subprocess.run(copy_cmd, capture_output=True, text=True, timeout=120)
        copy_out = (copy_result.stdout or "").strip()
        copy_result_returncode = copy_result.returncode
    if copy_result_returncode != 0 or "OK:" not in copy_out:
        return {
            "status": "failed",
            "error": "ClickHouse backup file not found after BACKUP (controller storage needs file on node to SCP). "
            "Use storage location 'node' so backup stays on the ClickHouse server and no SCP is needed. "
            "Or ensure user_files_path is readable and sudo works. (copy_stdout=%r, copy_stderr=%r)"
            % (copy_out, (copy_result.stderr or "").strip()),
            "details": base_details,
            "stdout": stdout,
            "copy_stdout": copy_out,
            "copy_stderr": (copy_result.stderr or "").strip(),
        }
    scp_source = remote_file
    for line in copy_out.splitlines():
        if line.startswith("OK:"):
            scp_source = line[3:].strip()
            break
    base_directory = storage.get("directory") or "/var/lib/clickhouse/backups"
    target_dir = (Path(base_directory).expanduser() / subdir_name).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / Path(scp_source).name
    remote_identity = f"{ssh_user}@{host}"
    scp_cmd = _build_scp_command(ssh_config, f"{remote_identity}:{scp_source}", str(target_file), recursive=False)
    scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
    cleanup_cmd = _build_ssh_command(host, ssh_config, ["rm", "-f", scp_source])
    subprocess.run(cleanup_cmd, capture_output=True, text=True, timeout=30)
    if scp_result.returncode != 0:
        return {
            "status": "failed",
            "error": (scp_result.stderr or scp_result.stdout or "Failed to copy ClickHouse backup from node")
            + ". Tip: use storage location 'node' to keep backup on the server (no SCP).",
            "details": base_details,
        }
    if not target_file.exists():
        return {
            "status": "failed",
            "error": f"Backup file was not created at {target_file}",
            "details": base_details,
        }
    file_size = target_file.stat().st_size
    artifact_uri = f"file://{target_file}"
    return {
        "status": "succeeded",
        "artifact_uri": artifact_uri,
        "output": stdout,
        "details": {
            **base_details,
            "target_path": str(target_file),
            "file_size_bytes": file_size,
        },
    }


def execute_backup_mongodump(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute MongoDB backup using mongodump (archive to primary, then copy to controller or node)."""
    try:
        host, port = _resolve_mongodb_primary(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    password = _resolve_mongodb_credentials(cluster)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "ubuntu"
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, compression_level = _normalize_compression_settings(advanced)
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    base_details: Dict[str, Any] = {
        "method": "mongodump",
        "storage_location": (storage.get("location") or "controller").lower(),
        "target_host": host,
        "mongodb_port": port,
        "ssh_user": ssh_user,
    }
    if not ssh_config.get("key_path") and not ssh_config.get("password"):
        return {
            "status": "failed",
            "error": "SSH authentication not configured. Configure SSH key or password in cluster labels or backup payload.",
            "details": base_details,
        }
    # Build MongoDB URI (no auth if no password)
    if password:
        from urllib.parse import quote_plus
        uri = f"mongodb://{quote_plus('admin')}:{quote_plus(password)}@{host}:{port}/?authSource=admin"
    else:
        uri = f"mongodb://{host}:{port}/"
    location = (storage.get("location") or "controller").lower()
    if location == "controller":
        base_directory = storage.get("directory") or "/var/lib/postgresql/backups"
        target_dir = (Path(base_directory).expanduser() / subdir_name).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        archive_name = f"mongodump-{backup_run_id[:8]}.archive"
        if compression_enabled:
            archive_name += ".gz"
        remote_archive = f"/tmp/{archive_name}"
        # Run mongodump on primary: --uri and --archive (optionally gzip)
        gzip_suffix = " --gzip" if compression_enabled else ""
        script = (
            f"mongodump --uri={shlex.quote(uri)} --archive={shlex.quote(remote_archive)}{gzip_suffix} 2>&1; "
            f"echo __ARCHIVE__{remote_archive}"
        )
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"mongodump failed with code {result.returncode}",
                "details": base_details,
                "stdout": stdout,
                "stderr": stderr,
            }
        actual_archive = remote_archive
        for line in stdout.splitlines():
            if line.startswith("__ARCHIVE__"):
                actual_archive = line.replace("__ARCHIVE__", "", 1).strip()
                break
        target_file = target_dir / archive_name
        remote_identity = f"{ssh_user}@{host}"
        scp_cmd = _build_scp_command(ssh_config, f"{remote_identity}:{actual_archive}", str(target_file), recursive=False)
        scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
        cleanup_cmd = _build_ssh_command(host, ssh_config, ["rm", "-f", actual_archive])
        subprocess.run(cleanup_cmd, capture_output=True, text=True, timeout=30)
        if scp_result.returncode != 0:
            return {
                "status": "failed",
                "error": scp_result.stderr or scp_result.stdout or "Failed to copy mongodump archive from node",
                "details": base_details,
            }
        if not target_file.exists():
            return {
                "status": "failed",
                "error": f"Backup file was not created at {target_file}",
                "details": base_details,
            }
        file_size = target_file.stat().st_size
        artifact_uri = f"file://{target_file}"
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": stdout,
            "details": {
                **base_details,
                "target_path": str(target_file),
                "file_size_bytes": file_size,
                "compression": {"enabled": compression_enabled, "level": compression_level if compression_enabled else None},
            },
        }
    else:
        node_directory = storage.get("node_directory") or "/var/lib/mongodb/backups"
        remote_dir = f"{node_directory}/{subdir_name}"
        remote_archive = f"{remote_dir}/mongodump-{backup_run_id[:8]}.archive"
        if compression_enabled:
            remote_archive += ".gz"
        gzip_suffix = " --gzip" if compression_enabled else ""
        script = (
            f"mkdir -p {shlex.quote(remote_dir)} && "
            f"mongodump --uri={shlex.quote(uri)} --archive={shlex.quote(remote_archive)}{gzip_suffix} 2>&1; "
            f"echo __ARCHIVE__{remote_archive}"
        )
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"mongodump failed with code {result.returncode}",
                "details": base_details,
                "stdout": stdout,
                "stderr": stderr,
            }
        artifact_uri = f"file://{host}:{remote_archive}"
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": stdout,
            "details": {
                **base_details,
                "target_path": remote_archive,
                "storage_location": "node",
            },
        }


def execute_backup_redis_rdb(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute Redis RDB backup using BGSAVE command."""
    try:
        host, port = _resolve_redis_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    
    password = _resolve_redis_credentials(cluster, db)
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, compression_level = _normalize_compression_settings(advanced)
    
    print(f"🔍 Preparing SSH connection for Redis backup...")
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    # Prefer SSH user from provisioning config; fallback is what provision used
    ssh_user = ssh_config.get("user") or cluster.labels.get("ssh_user") if isinstance(cluster.labels, dict) else None
    if not ssh_user:
        # Final fallback based on engine type
        engine_lower = (cluster.engine or "").lower()
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
        ssh_user = "redis" if is_redis else "postgres"
    
    # Log SSH configuration for debugging
    print(f"🔐 SSH Configuration for Redis backup:")
    print(f"   User: {ssh_user}")
    print(f"   Key Path: {ssh_config.get('key_path') or 'Not set (will use default or password)'}")
    print(f"   Port: {ssh_config.get('port') or '22 (default)'}")
    print(f"   Has Password: {'Yes' if ssh_config.get('password') else 'No'}")
    
    # Check if SSH key exists or if we have password
    key_path = ssh_config.get("key_path")
    has_password = bool(ssh_config.get("password"))
    
    print(f"🔍 SSH Validation:")
    print(f"   Key Path: {key_path or 'None'}")
    print(f"   Has Password: {has_password}")
    print(f"   Key Path exists: {os.path.exists(key_path) if key_path else False}")
    
    # Validate SSH authentication before proceeding
    if not key_path and not has_password:
        print(f"⚠️ WARNING: No SSH key or password found! This will cause 'Permission denied (publickey)' error.")
        # No SSH key and no password - this will fail
        error_msg = f"SSH authentication not configured. No SSH key path or password found. Please configure SSH in cluster labels or ensure provision job payload contains SSH configuration."
        print(f"❌ SSH Validation Failed: {error_msg}")
        print(f"   Returning error before attempting SSH connection...")
        return {
            "status": "failed",
            "error": error_msg,
            "details": {
                "ssh_user": ssh_user,
                "target_host": host,
                "checked_locations": [
                    "backup request payload",
                    "cluster labels",
                    "provision job payload",
                    "default SSH keys (~/.ssh/id_ed25519, ~/.ssh/id_rsa)"
                ],
                "suggestion": "Ensure SSH key path or password is configured in cluster labels or provision job payload. For Redis clusters, SSH config should be stored during cluster provisioning."
            }
        }
    
    print(f"✅ SSH Validation passed. Proceeding with backup...")
    
    if key_path and not os.path.exists(key_path):
        print(f"⚠️ Warning: SSH key path specified but file does not exist: {key_path}")
        # Try to use password if available
        if not has_password:
            return {
                "status": "failed",
                "error": f"SSH key not found at {key_path} and no password provided. Please check SSH configuration in cluster labels or provision job payload.",
                "details": {
                    "ssh_key_path": key_path,
                    "ssh_user": ssh_user,
                    "target_host": host,
                    "suggestion": "Ensure SSH key path is correct, or provide SSH password in cluster configuration"
                }
            }
    
    location = (storage.get("location") or "controller").lower()
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    base_details: Dict[str, Any] = {
        "method": "redis-rdb",
        "storage_location": location,
        "target_host": host,
        "redis_port": port,
        "ssh_user": ssh_user,
    }
    
    # Redis data directory (default: /var/lib/redis)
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
    
    # RDB filename (default: dump.rdb)
    rdb_filename = "dump.rdb"
    rdb_path = f"{redis_data_dir}/{rdb_filename}"
    
    # Build redis-cli command with authentication
    # Note: redis-cli with password - use environment variable for better security
    if password:
        # Use REDISCLI_AUTH environment variable to avoid password in command line
        redis_cli_cmd = f"REDISCLI_AUTH={shlex.quote(password)} redis-cli -h 127.0.0.1 -p {port}"
    else:
        redis_cli_cmd = f"redis-cli -h 127.0.0.1 -p {port}"
    
    if location == "controller":
        # Backup RDB file to controller node: copy from Redis node to local filesystem
        base_directory = storage.get("directory") or "/home/ubuntu/backups"
        target_dir = (Path(base_directory).expanduser() / subdir_name).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        
        # Trigger BGSAVE and wait for completion on Redis node
        script = (
            f"LASTSAVE_BEFORE=$({redis_cli_cmd} LASTSAVE 2>/dev/null | tail -1 || echo '0');"
            f"BGSAVE_OUTPUT=$({redis_cli_cmd} BGSAVE 2>&1);"
            f"echo \"BGSAVE output: $BGSAVE_OUTPUT\";"
            f"if echo \"$BGSAVE_OUTPUT\" | grep -q 'Background saving already in progress'; then"
            f"  echo 'BGSAVE already in progress, waiting for completion...';"
            f"elif echo \"$BGSAVE_OUTPUT\" | grep -q 'Background saving started'; then"
            f"  echo 'BGSAVE started, waiting for completion...';"
            f"fi;"
            f"TIMEOUT=60;"
            f"COUNTER=0;"
            f"while [ $COUNTER -lt $TIMEOUT ]; do"
            f"  BGSAVE_STATUS=$({redis_cli_cmd} INFO persistence 2>/dev/null | grep 'rdb_bgsave_in_progress' | cut -d: -f2 | tr -d '\\r\\n' || echo '0');"
            f"  LASTSAVE_NOW=$({redis_cli_cmd} LASTSAVE 2>/dev/null | tail -1 || echo '0');"
            f"  if [ \"$BGSAVE_STATUS\" = \"0\" ] && [ \"$LASTSAVE_NOW\" != \"$LASTSAVE_BEFORE\" ] && [ \"$LASTSAVE_NOW\" != \"0\" ]; then"
            f"    echo 'BGSAVE completed (LASTSAVE changed from $LASTSAVE_BEFORE to $LASTSAVE_NOW)';"
            f"    break;"
            f"  fi;"
            f"  if [ \"$BGSAVE_STATUS\" = \"0\" ] && [ $COUNTER -ge 3 ]; then"
            f"    if [ -f {shlex.quote(rdb_path)} ]; then"
            f"      echo 'BGSAVE completed (RDB file exists)';"
            f"      break;"
            f"    fi;"
            f"  fi;"
            f"  sleep 1;"
            f"  COUNTER=$((COUNTER + 1));"
            f"done;"
            f"if [ \"$BGSAVE_STATUS\" = \"1\" ] && [ $COUNTER -ge $TIMEOUT ]; then"
            f"  echo 'BGSAVE still in progress after initial timeout, waiting up to 240 more seconds...';"
            f"  EXTRA_TIMEOUT=240;"
            f"  EXTRA_COUNTER=0;"
            f"  while [ $EXTRA_COUNTER -lt $EXTRA_TIMEOUT ]; do"
            f"    BGSAVE_STATUS=$({redis_cli_cmd} INFO persistence 2>/dev/null | grep 'rdb_bgsave_in_progress' | cut -d: -f2 | tr -d '\\r\\n' || echo '0');"
            f"    if [ \"$BGSAVE_STATUS\" = \"0\" ]; then"
            f"      echo 'BGSAVE completed after extended wait';"
            f"      break;"
            f"    fi;"
            f"    sleep 2;"
            f"    EXTRA_COUNTER=$((EXTRA_COUNTER + 2));"
            f"  done;"
            f"fi;"
            f"if [ ! -f {shlex.quote(rdb_path)} ]; then"
            f"  echo 'ERROR: RDB file not found at " + rdb_path + "' >&2;"
            f"  exit 1;"
            f"fi;"
            f"echo \"__RDB_PATH__{rdb_path}\""
        )
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
        
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)
        
        if result.returncode != 0:
            error_msg = stderr or stdout or f"Redis BGSAVE failed with code {result.returncode}"
            # Add more context to error message
            if "Permission denied" in stderr or "Permission denied" in stdout or "publickey" in stderr.lower():
                error_msg = f"SSH authentication failed: Permission denied (publickey). No SSH key or password configured. Please configure SSH key path or password in cluster labels or provision job payload. Original error: {error_msg}"
            elif "ERROR: RDB file not found" in stderr or "ERROR: RDB file not found" in stdout:
                error_msg = f"RDB file not found at {rdb_path}. Check Redis data directory and permissions. {error_msg}"
            elif "Connection refused" in stderr or "Connection refused" in stdout:
                error_msg = f"Cannot connect to Redis on {host}:{port}. Check if Redis is running. {error_msg}"
            elif "NOAUTH" in stderr or "NOAUTH" in stdout or "invalid password" in stderr.lower():
                error_msg = f"Redis authentication failed. Check password configuration. {error_msg}"
            
            return {
                "status": "failed",
                "error": error_msg,
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {
                    **base_details, 
                    "target_path": str(target_dir), 
                    "rdb_path": rdb_path,
                    "ssh_config_used": {
                        "user": ssh_user,
                        "key_path": ssh_config.get("key_path"),
                        "has_password": bool(ssh_config.get("password")),
                        "port": ssh_config.get("port"),
                    }
                },
            }
        
        # Extract RDB path from stdout
        rdb_path_actual = rdb_path
        for line in stdout.splitlines():
            if line.startswith("__RDB_PATH__"):
                rdb_path_actual = line.replace("__RDB_PATH__", "", 1).strip()
                break
        
        # Copy RDB file to controller
        remote_identity = f"{ssh_user}@{host}"
        backup_filename = f"redis-rdb-{backup_run_id[:8]}.rdb"
        target_file = target_dir / backup_filename
        
        # Try to copy with sudo if needed (Redis files are usually owned by redis user)
        scp_cmd = _build_scp_command(ssh_config, f"{remote_identity}:{rdb_path_actual}", str(target_file), recursive=False)
        scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
        scp_stdout = (scp_result.stdout or "").strip()
        scp_stderr = (scp_result.stderr or "").strip()
        scp_display = " ".join(shlex.quote(part) for part in scp_cmd)
        
        # If direct copy fails, try with sudo
        if scp_result.returncode != 0:
            # Try copying via temporary location with sudo
            temp_copy_script = (
                f"sudo cp {shlex.quote(rdb_path_actual)} /tmp/redis_backup_{backup_run_id[:8]}.rdb && "
                f"sudo chmod 644 /tmp/redis_backup_{backup_run_id[:8]}.rdb && "
                f"echo '__TEMP_RDB__/tmp/redis_backup_{backup_run_id[:8]}.rdb'"
            )
            temp_ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(temp_copy_script)])
            temp_result = subprocess.run(temp_ssh_cmd, capture_output=True, text=True, timeout=60)
            temp_stdout = (temp_result.stdout or "").strip()
            
            if temp_result.returncode == 0:
                temp_rdb_path = None
                for line in temp_stdout.splitlines():
                    if line.startswith("__TEMP_RDB__"):
                        temp_rdb_path = line.replace("__TEMP_RDB__", "", 1).strip()
                        break
                
                if temp_rdb_path:
                    scp_cmd = _build_scp_command(ssh_config, f"{remote_identity}:{temp_rdb_path}", str(target_file), recursive=False)
                    scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
                    scp_stdout = (scp_result.stdout or "").strip()
                    scp_stderr = (scp_result.stderr or "").strip()
                    scp_display = " ".join(shlex.quote(part) for part in scp_cmd)
                    
                    # Cleanup temp file
                    cleanup_cmd = _build_ssh_command(host, ssh_config, ["rm", "-f", temp_rdb_path])
                    subprocess.run(cleanup_cmd, capture_output=True, text=True, timeout=30)
        
        if scp_result.returncode != 0:
            return {
                "status": "failed",
                "error": scp_stderr or scp_stdout or f"Failed to copy RDB file from {host}. Original error: {stderr or stdout}",
                "command": f"{command_display}; {scp_display}",
                "stdout": "\n".join(filter(None, [stdout, scp_stdout])),
                "stderr": "\n".join(filter(None, [stderr, scp_stderr])),
                "details": {**base_details, "target_path": str(target_dir), "rdb_path": rdb_path_actual},
            }
        
        # Compress if enabled
        if compression_enabled:
            compressed_file = target_file.with_suffix(".rdb.gz")
            with open(target_file, "rb") as f_in:
                with gzip.open(compressed_file, "wb", compresslevel=compression_level or 6) as f_out:
                    shutil.copyfileobj(f_in, f_out)
            target_file.unlink()
            target_file = compressed_file
        
        # Verify file exists and get size
        if not target_file.exists():
            return {
                "status": "failed",
                "error": f"Backup file was not created at {target_file}",
                "command": f"{command_display}; {scp_display}",
                "stdout": "\n".join(filter(None, [stdout, scp_stdout])),
                "stderr": "\n".join(filter(None, [stderr, scp_stderr])),
                "details": {**base_details, "target_path": str(target_file), "rdb_path": rdb_path_actual},
            }
        
        file_size = target_file.stat().st_size
        print(f"✅ Redis RDB backup file created: {target_file} ({file_size} bytes)")
        
        artifact_uri = f"file://{target_file}"
        combined_stdout = "\n".join(filter(None, [stdout, scp_stdout]))
        combined_stderr = "\n".join(filter(None, [stderr, scp_stderr]))
        success_details = {
            **base_details,
            "target_path": str(target_file),
            "source_host": remote_identity,
            "file_size_bytes": file_size,
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": combined_stdout,
            "command": f"{command_display}; {scp_display}",
            "details": success_details,
        }
    else:
        # Store on node
        node_directory = storage.get("node_directory") or f"{redis_data_dir}/backups"
        target_path = f"{node_directory}/{subdir_name}/{backup_run_id[:8]}.rdb"
        
        # Use sudo for mkdir if directory is in /var/lib/redis (requires root/redis user permissions)
        needs_sudo = node_directory.startswith("/var/lib/redis") or node_directory.startswith("/var/")
        
        if needs_sudo:
            mkdir_cmd = f"if [ ! -d {shlex.quote(node_directory)}/{shlex.quote(subdir_name)} ]; then sudo mkdir -p {shlex.quote(node_directory)}/{shlex.quote(subdir_name)}; fi;"
        else:
            mkdir_cmd = f"if [ ! -d {shlex.quote(node_directory)}/{shlex.quote(subdir_name)} ]; then mkdir -p {shlex.quote(node_directory)}/{shlex.quote(subdir_name)}; fi;"
        
        script = (
            mkdir_cmd +
            f"LASTSAVE_BEFORE=$({redis_cli_cmd} LASTSAVE 2>/dev/null | tail -1 || echo '0');"
            f"BGSAVE_OUTPUT=$({redis_cli_cmd} BGSAVE 2>&1);"
            f"echo \"BGSAVE output: $BGSAVE_OUTPUT\";"
            f"if echo \"$BGSAVE_OUTPUT\" | grep -q 'Background saving already in progress'; then"
            f"  echo 'BGSAVE already in progress, waiting for completion...';"
            f"elif echo \"$BGSAVE_OUTPUT\" | grep -q 'Background saving started'; then"
            f"  echo 'BGSAVE started, waiting for completion...';"
            f"fi;"
            f"TIMEOUT=60;"
            f"COUNTER=0;"
            f"while [ $COUNTER -lt $TIMEOUT ]; do"
            f"  BGSAVE_STATUS=$({redis_cli_cmd} INFO persistence 2>/dev/null | grep 'rdb_bgsave_in_progress' | cut -d: -f2 | tr -d '\\r\\n' || echo '0');"
            f"  LASTSAVE_NOW=$({redis_cli_cmd} LASTSAVE 2>/dev/null | tail -1 || echo '0');"
            f"  if [ \"$BGSAVE_STATUS\" = \"0\" ] && [ \"$LASTSAVE_NOW\" != \"$LASTSAVE_BEFORE\" ] && [ \"$LASTSAVE_NOW\" != \"0\" ]; then"
            f"    echo 'BGSAVE completed (LASTSAVE changed from $LASTSAVE_BEFORE to $LASTSAVE_NOW)';"
            f"    break;"
            f"  fi;"
            f"  if [ \"$BGSAVE_STATUS\" = \"0\" ] && [ $COUNTER -ge 3 ]; then"
            f"    if [ -f {shlex.quote(rdb_path)} ]; then"
            f"      echo 'BGSAVE completed (RDB file exists)';"
            f"      break;"
            f"    fi;"
            f"  fi;"
            f"  sleep 1;"
            f"  COUNTER=$((COUNTER + 1));"
            f"done;"
            f"if [ \"$BGSAVE_STATUS\" = \"1\" ] && [ $COUNTER -ge $TIMEOUT ]; then"
            f"  echo 'BGSAVE still in progress after initial timeout, waiting up to 240 more seconds...';"
            f"  EXTRA_TIMEOUT=240;"
            f"  EXTRA_COUNTER=0;"
            f"  while [ $EXTRA_COUNTER -lt $EXTRA_TIMEOUT ]; do"
            f"    BGSAVE_STATUS=$({redis_cli_cmd} INFO persistence 2>/dev/null | grep 'rdb_bgsave_in_progress' | cut -d: -f2 | tr -d '\\r\\n' || echo '0');"
            f"    if [ \"$BGSAVE_STATUS\" = \"0\" ]; then"
            f"      echo 'BGSAVE completed after extended wait';"
            f"      break;"
            f"    fi;"
            f"    sleep 2;"
            f"    EXTRA_COUNTER=$((EXTRA_COUNTER + 2));"
            f"  done;"
            f"fi;"
            f"if [ ! -f {shlex.quote(rdb_path)} ]; then"
            f"  echo 'ERROR: RDB file not found at " + rdb_path + "' >&2;"
            f"  exit 1;"
            f"fi;"
            f"cp {shlex.quote(rdb_path)} {shlex.quote(target_path)};"
            f"echo \"__TARGET_PATH__{target_path}\""
        )
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
        
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)
        
        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"Redis backup failed with code {result.returncode}",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": target_path},
            }
        
        artifact_uri = f"file://{target_path}"
        success_details = {
            **base_details,
            "target_path": target_path,
            "source_host": f"{ssh_user}@{host}",
        }
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": stdout,
            "command": command_display,
            "details": success_details,
        }


def execute_backup_redis_aof(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute Redis AOF backup by copying appendonly.aof file."""
    try:
        host, port = _resolve_redis_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}
    
    password = _resolve_redis_credentials(cluster, db)
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, compression_level = _normalize_compression_settings(advanced)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    # Use the user from SSH config (should be from provision job)
    ssh_user = ssh_config.get("user")
    if not ssh_user:
        # Fallback to engine-specific default only if not found in config
        engine_lower = (cluster.engine or "").lower()
        is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
        ssh_user = "redis" if is_redis else "postgres"
        print(f"⚠️ No SSH user in config, using fallback: {ssh_user}")
    
    location = (storage.get("location") or "controller").lower()
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    base_details: Dict[str, Any] = {
        "method": "redis-aof",
        "storage_location": location,
        "target_host": host,
        "redis_port": port,
        "ssh_user": ssh_user,
    }
    
    # Redis data directory (default: /var/lib/redis)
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
    
    # AOF filename (default: appendonly.aof)
    aof_filename = "appendonly.aof"
    aof_path = f"{redis_data_dir}/{aof_filename}"
    
    if location == "controller":
        base_directory = storage.get("directory") or "/home/ubuntu/backups"
        target_dir = (Path(base_directory).expanduser() / subdir_name).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        
        # Copy AOF file to controller
        remote_identity = f"{ssh_user}@{host}"
        backup_filename = f"redis-aof-{backup_run_id[:8]}.aof"
        target_file = target_dir / backup_filename
        
        scp_cmd = _build_scp_command(ssh_config, f"{remote_identity}:{aof_path}", str(target_file), recursive=False)
        scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
        scp_stdout = (scp_result.stdout or "").strip()
        scp_stderr = (scp_result.stderr or "").strip()
        scp_display = " ".join(shlex.quote(part) for part in scp_cmd)
        
        if scp_result.returncode != 0:
            return {
                "status": "failed",
                "error": scp_stderr or scp_stdout or f"Failed to copy AOF file from {host}",
                "command": scp_display,
                "stdout": scp_stdout,
                "stderr": scp_stderr,
                "details": {**base_details, "target_path": str(target_dir)},
            }
        
        # Compress if enabled
        if compression_enabled:
            compressed_file = target_file.with_suffix(".aof.gz")
            with open(target_file, "rb") as f_in:
                with gzip.open(compressed_file, "wb", compresslevel=compression_level or 6) as f_out:
                    shutil.copyfileobj(f_in, f_out)
            target_file.unlink()
            target_file = compressed_file
        
        artifact_uri = f"file://{target_file}"
        success_details = {
            **base_details,
            "target_path": str(target_file),
            "source_host": remote_identity,
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": scp_stdout,
            "command": scp_display,
            "details": success_details,
        }
    else:
        # Store on node
        node_directory = storage.get("node_directory") or f"{redis_data_dir}/backups"
        target_path = f"{node_directory}/{subdir_name}/{backup_run_id[:8]}.aof"
        
        # Use sudo for mkdir and cp if directory is in /var/lib/redis (requires root/redis user permissions)
        needs_sudo = node_directory.startswith("/var/lib/redis") or node_directory.startswith("/var/")
        
        # First, check if AOF file exists and get its actual path
        # Check AOF configuration in Redis
        redis_cli_cmd = f"REDISCLI_AUTH={shlex.quote(password)} redis-cli -h 127.0.0.1 -p {port}" if password else f"redis-cli -h 127.0.0.1 -p {port}"
        
        check_aof_script = (
            f"AOF_ENABLED=$({redis_cli_cmd} CONFIG GET appendonly 2>/dev/null | tail -1 || echo 'no');"
            f"if [ \"$AOF_ENABLED\" = \"yes\" ]; then"
            f"  AOF_PATH=$({redis_cli_cmd} CONFIG GET dir 2>/dev/null | tail -1 || echo '{redis_data_dir}');"
            f"  AOF_FILENAME=$({redis_cli_cmd} CONFIG GET appendfilename 2>/dev/null | tail -1 || echo 'appendonly.aof');"
            f"  AOF_FILE=\"$AOF_PATH/$AOF_FILENAME\";"
            f"  if [ -f \"$AOF_FILE\" ]; then"
            f"    echo \"__AOF_FILE__$AOF_FILE\";"
            f"  else"
            f"    echo \"__AOF_ERROR__AOF file not found at $AOF_FILE\" >&2;"
            f"    exit 1;"
            f"  fi;"
            f"else"
            f"  echo \"__AOF_ERROR__AOF is not enabled in Redis configuration (appendonly=no)\" >&2;"
            f"  exit 1;"
            f"fi"
        )
        
        check_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(check_aof_script)])
        check_result = subprocess.run(check_cmd, capture_output=True, text=True, timeout=30)
        check_stdout = (check_result.stdout or "").strip()
        check_stderr = (check_result.stderr or "").strip()
        
        # Extract AOF file path from output
        aof_file_actual = aof_path
        if check_result.returncode == 0:
            for line in check_stdout.splitlines():
                if line.startswith("__AOF_FILE__"):
                    aof_file_actual = line.replace("__AOF_FILE__", "", 1).strip()
                    print(f"✅ Found AOF file at: {aof_file_actual}")
                    break
        else:
            # Check if error message contains AOF status
            aof_error = None
            for line in (check_stdout + check_stderr).splitlines():
                if "__AOF_ERROR__" in line:
                    aof_error = line.replace("__AOF_ERROR__", "", 1).strip()
                    break
            
            if aof_error:
                return {
                    "status": "failed",
                    "error": aof_error,
                    "command": " ".join(shlex.quote(part) for part in check_cmd),
                    "stdout": check_stdout,
                    "stderr": check_stderr,
                    "details": {
                        **base_details,
                        "target_path": target_path,
                        "checked_path": aof_path,
                        "suggestion": "Enable AOF in Redis configuration with 'CONFIG SET appendonly yes' or use redis-rdb backup method instead."
                    },
                }
            else:
                # Fallback: try to use the default path anyway
                print(f"⚠️ Could not determine AOF file path from Redis config, using default: {aof_path}")
                aof_file_actual = aof_path
        
        # Now copy the AOF file
        # Check if directory exists first, only create if it doesn't exist
        if needs_sudo:
            script = (
                f"if [ ! -d {shlex.quote(node_directory)}/{shlex.quote(subdir_name)} ]; then"
                f"  sudo mkdir -p {shlex.quote(node_directory)}/{shlex.quote(subdir_name)};"
                f"fi && "
                f"sudo test -f {shlex.quote(aof_file_actual)} && "
                f"sudo cp {shlex.quote(aof_file_actual)} {shlex.quote(target_path)} && "
                f"sudo chmod 644 {shlex.quote(target_path)} && "
                f"echo \"__TARGET_PATH__{target_path}\""
            )
        else:
            script = (
                f"if [ ! -d {shlex.quote(node_directory)}/{shlex.quote(subdir_name)} ]; then"
                f"  mkdir -p {shlex.quote(node_directory)}/{shlex.quote(subdir_name)};"
                f"fi && "
                f"test -f {shlex.quote(aof_file_actual)} && "
                f"cp {shlex.quote(aof_file_actual)} {shlex.quote(target_path)} && "
                f"echo \"__TARGET_PATH__{target_path}\""
            )
        
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
        
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        
        if result.returncode != 0:
            # If direct copy failed and we didn't use sudo, try with sudo as fallback
            if not needs_sudo and ("Permission denied" in stderr or "permission denied" in stderr.lower()):
                print(f"⚠️ Permission denied, retrying with sudo...")
                script = (
                    f"if [ ! -d {shlex.quote(node_directory)}/{shlex.quote(subdir_name)} ]; then"
                    f"  sudo mkdir -p {shlex.quote(node_directory)}/{shlex.quote(subdir_name)};"
                    f"fi && "
                    f"sudo test -f {shlex.quote(aof_file_actual)} && "
                    f"sudo cp {shlex.quote(aof_file_actual)} {shlex.quote(target_path)} && "
                    f"sudo chmod 644 {shlex.quote(target_path)} && "
                    f"echo \"__TARGET_PATH__{target_path}\""
                )
                ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
                result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
                stdout = (result.stdout or "").strip()
                stderr = (result.stderr or "").strip()
                command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
            
            if result.returncode != 0:
                error_msg = stderr or stdout or f"Redis AOF backup failed with code {result.returncode}"
                if "No such file or directory" in error_msg or "cannot stat" in error_msg:
                    error_msg = f"AOF file not found at {aof_file_actual}. AOF may not be enabled in Redis. " \
                               f"Enable AOF with 'CONFIG SET appendonly yes' or use redis-rdb backup method instead."
                
                return {
                    "status": "failed",
                    "error": error_msg,
                    "command": command_display,
                    "stdout": stdout,
                    "stderr": stderr,
                    "details": {
                        **base_details,
                        "target_path": target_path,
                        "aof_file_path": aof_file_actual,
                        "suggestion": "Enable AOF in Redis configuration with 'CONFIG SET appendonly yes' or use redis-rdb backup method instead."
                    },
                }
        
        artifact_uri = f"file://{target_path}"
        success_details = {
            **base_details,
            "target_path": target_path,
            "source_host": f"{ssh_user}@{host}",
        }
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "output": stdout,
            "command": command_display,
            "details": success_details,
        }


def execute_backup_pgdumpall(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    if not payload.get("include_all_databases", True):
        return {
            "status": "failed",
            "error": "pg_dumpall requires include_all_databases=true.",
        }

    try:
        host, port = _resolve_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}

    username, password, _ = _resolve_postgres_credentials(cluster, db)
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, compression_level = _normalize_compression_settings(advanced)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "postgres"

    location = (storage.get("location") or "controller").lower()
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    base_filename = subdir_name or f"dump-{backup_run_id}"
    base_details: Dict[str, Any] = {
        "method": "pg_dumpall",
        "storage_location": location,
        "target_host": host,
        "ssh_user": ssh_user,
    }

    if location == "controller":
        base_directory = storage.get("directory") or "/var/lib/postgresql/backups"
        target_dir = Path(base_directory).expanduser().resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{base_filename}.sql"
        if compression_enabled:
            filename += ".gz"
        target_file = (target_dir / filename).resolve()
        if target_file.exists():
            return {
                "status": "failed",
                "error": f"Backup file '{target_file}' already exists.",
                "details": {**base_details, "target_path": str(target_file)},
            }

        gzip_stage = ""
        if compression_enabled:
            gzip_stage = f" | gzip -{compression_level or 6}"

        remote_tmp = f"/tmp/pgdumpall-{backup_run_id[:8]}-{base_filename}.sql"
        if compression_enabled:
            remote_tmp += ".gz"
        script = (
            "set -e;"
            f"{POSTGRES_PATH_EXPORT};"
            f"TMP_FILE={shlex.quote(remote_tmp)};"
            f"export PGPASSWORD={shlex.quote(password or '')};"
            f"pg_dumpall -h 127.0.0.1 -p {port} -U {shlex.quote(username)}{gzip_stage} > \"$TMP_FILE\";"
            "echo \"__TMP_FILE__$TMP_FILE\""
        )
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"pg_dumpall exited with code {result.returncode}",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": str(target_file)},
            }

        tmp_file = None
        for line in stdout.splitlines()[::-1]:
            if line.startswith("__TMP_FILE__"):
                tmp_file = line.replace("__TMP_FILE__", "", 1).strip()
                break
        if not tmp_file:
            return {
                "status": "failed",
                "error": "Failed to determine remote dump file path.",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": str(target_file)},
            }

        remote_identity = f"{ssh_user}@{host}"
        scp_cmd = _build_scp_command(
            ssh_config,
            f"{remote_identity}:{tmp_file}",
            str(target_file),
            recursive=False,
        )
        scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
        scp_stdout = (scp_result.stdout or "").strip()
        scp_stderr = (scp_result.stderr or "").strip()
        scp_display = " ".join(shlex.quote(part) for part in scp_cmd)

        cleanup_cmd = _build_ssh_command(host, ssh_config, ["rm", "-f", tmp_file])
        subprocess.run(cleanup_cmd, capture_output=True, text=True, timeout=300)

        if scp_result.returncode != 0:
            if target_file.exists():
                try:
                    target_file.unlink()
                except OSError:
                    pass
            return {
                "status": "failed",
                "error": scp_stderr or scp_stdout or f"Failed to copy dump file from {host}",
                "command": f"{command_display}; {scp_display}",
                "stdout": "\n".join(filter(None, [stdout, scp_stdout])),
                "stderr": "\n".join(filter(None, [stderr, scp_stderr])),
                "details": {**base_details, "target_path": str(target_file)},
            }

        artifact_uri = f"file://{target_file}"
        combined_stdout = "\n".join(filter(None, [stdout, scp_stdout]))
        combined_stderr = "\n".join(filter(None, [stderr, scp_stderr]))
        success_details = {
            **base_details,
            "target_path": str(target_file),
            "source_host": remote_identity,
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }
        enc_uri, success_details, enc_err = _apply_local_encryption(
            target_file, advanced, success_details
        )
        if enc_err:
            try:
                target_file.unlink(missing_ok=True)
            except OSError:
                pass
            return {
                "status": "failed",
                "error": f"Backup encryption failed: {enc_err}",
                "details": success_details,
            }
        if enc_uri:
            artifact_uri = enc_uri
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "command": f"{command_display}; {scp_display}",
            "output": combined_stdout,
            "stderr": combined_stderr or None,
            "details": success_details,
        }

    if location == "node":
        ssh_host = _extract_ssh_host(cluster, payload) or host
        if not ssh_host:
            return {
                "status": "failed",
                "error": "Unable to determine target node for pg_dumpall execution.",
                "details": base_details,
            }

        remote_root = storage.get("node_directory") or "/var/lib/postgresql/backups"
        extension = ".sql.gz" if compression_enabled else ".sql"
        remote_file = f"{remote_root.rstrip('/')}/{base_filename}{extension}"
        gzip_stage = ""
        if compression_enabled:
            gzip_stage = f" | gzip -{compression_level or 6}"

        dump_cmd = (
            f"PGPASSWORD={shlex.quote(password or '')} pg_dumpall "
            f"-h 127.0.0.1 -p {port} -U {shlex.quote(username)}"
        )
        dump_cmd = f"{dump_cmd}{gzip_stage} > {shlex.quote(remote_file)}"

        script_lines = [
            "set -e",
            POSTGRES_PATH_EXPORT,
            f"mkdir -p {shlex.quote(os.path.dirname(remote_file))}",
            f"rm -f {shlex.quote(remote_file)}",
            dump_cmd,
        ]
        script = " && ".join(script_lines)
        ssh_cmd = _build_ssh_command(ssh_host, ssh_config, ["bash", "-lc", shlex.quote(script)])

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        node_details = {
            **base_details,
            "target_host": ssh_host,
            "target_path": remote_file,
            "source_host": f"{ssh_user}@{ssh_host}",
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }

        if result.returncode == 0:
            artifact_uri = f"ssh://{ssh_user}@{ssh_host}{remote_file}"
            return {
                "status": "succeeded",
                "artifact_uri": artifact_uri,
                "output": stdout,
                "command": command_display,
                "details": node_details,
            }

        error_message = stderr or stdout or f"pg_dumpall exited with code {result.returncode}"
        return {
            "status": "failed",
            "error": error_message,
            "command": command_display,
            "stdout": stdout,
            "stderr": stderr,
            "details": node_details,
        }

    return {
        "status": "failed",
        "error": f"Unsupported storage location '{location}' for pg_dumpall",
        "details": base_details,
        }


def execute_backup_mysqldump(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute MySQL backup using mysqldump."""
    try:
        host, port = _resolve_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}

    username, password, _ = _resolve_mysql_credentials(cluster, db)
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, compression_level = _normalize_compression_settings(advanced)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "root"

    # Get databases to backup
    databases = payload.get("databases") or []
    include_all_databases = payload.get("include_all_databases", True)

    location = (storage.get("location") or "controller").lower()
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    base_filename = subdir_name or f"mysqldump-{backup_run_id}"
    base_details: Dict[str, Any] = {
        "method": "mysqldump",
        "storage_location": location,
        "target_host": host,
        "ssh_user": ssh_user,
    }

    if location == "controller":
        base_directory = storage.get("directory") or "/var/lib/mysql/backups"
        target_dir = Path(base_directory).expanduser().resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{base_filename}.sql"
        if compression_enabled:
            filename += ".gz"
        target_file = (target_dir / filename).resolve()
        if target_file.exists():
            return {
                "status": "failed",
                "error": f"Backup file '{target_file}' already exists.",
                "details": {**base_details, "target_path": str(target_file)},
            }

        # Build mysqldump command
        if include_all_databases:
            dump_cmd = f"mysqldump -h 127.0.0.1 -P {port} -u {shlex.quote(username)} -p{shlex.quote(password or '')} --all-databases --single-transaction --routines --triggers"
        elif databases:
            db_list = " ".join([shlex.quote(db) for db in databases])
            dump_cmd = f"mysqldump -h 127.0.0.1 -P {port} -u {shlex.quote(username)} -p{shlex.quote(password or '')} --single-transaction --routines --triggers {db_list}"
        else:
            return {
                "status": "failed",
                "error": "No databases specified and include_all_databases is false.",
                "details": base_details,
            }

        gzip_stage = ""
        if compression_enabled:
            gzip_stage = f" | gzip -{compression_level or 6}"

        remote_tmp = f"/tmp/mysqldump-{backup_run_id[:8]}-{base_filename}.sql"
        if compression_enabled:
            remote_tmp += ".gz"
        
        script = (
            "set -e;"
            f"TMP_FILE={shlex.quote(remote_tmp)};"
            f"{dump_cmd}{gzip_stage} > \"$TMP_FILE\";"
            "echo \"__TMP_FILE__$TMP_FILE\""
        )
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"mysqldump exited with code {result.returncode}",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": str(target_file)},
            }

        tmp_file = None
        for line in stdout.splitlines()[::-1]:
            if line.startswith("__TMP_FILE__"):
                tmp_file = line.replace("__TMP_FILE__", "", 1).strip()
                break
        if not tmp_file:
            return {
                "status": "failed",
                "error": "Failed to determine remote dump file path.",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": str(target_file)},
            }

        remote_identity = f"{ssh_user}@{host}"
        scp_cmd = _build_scp_command(
            ssh_config,
            f"{remote_identity}:{tmp_file}",
            str(target_file),
            recursive=False,
        )
        scp_result = subprocess.run(scp_cmd, capture_output=True, text=True, timeout=3600)
        scp_stdout = (scp_result.stdout or "").strip()
        scp_stderr = (scp_result.stderr or "").strip()
        scp_display = " ".join(shlex.quote(part) for part in scp_cmd)

        cleanup_cmd = _build_ssh_command(host, ssh_config, ["rm", "-f", tmp_file])
        subprocess.run(cleanup_cmd, capture_output=True, text=True, timeout=300)

        if scp_result.returncode != 0:
            if target_file.exists():
                try:
                    target_file.unlink()
                except OSError:
                    pass
            return {
                "status": "failed",
                "error": scp_stderr or scp_stdout or f"Failed to copy dump file from {host}",
                "command": f"{command_display}; {scp_display}",
                "stdout": "\n".join(filter(None, [stdout, scp_stdout])),
                "stderr": "\n".join(filter(None, [stderr, scp_stderr])),
                "details": {**base_details, "target_path": str(target_file)},
            }

        artifact_uri = f"file://{target_file}"
        combined_stdout = "\n".join(filter(None, [stdout, scp_stdout]))
        combined_stderr = "\n".join(filter(None, [stderr, scp_stderr]))
        success_details = {
            **base_details,
            "target_path": str(target_file),
            "source_host": remote_identity,
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }
        enc_uri, success_details, enc_err = _apply_local_encryption(
            target_file, advanced, success_details
        )
        if enc_err:
            try:
                target_file.unlink(missing_ok=True)
            except OSError:
                pass
            return {
                "status": "failed",
                "error": f"Backup encryption failed: {enc_err}",
                "details": success_details,
            }
        if enc_uri:
            artifact_uri = enc_uri
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "command": f"{command_display}; {scp_display}",
            "output": combined_stdout,
            "stderr": combined_stderr or None,
            "details": success_details,
        }

    if location == "node":
        ssh_host = _extract_ssh_host(cluster, payload) or host
        if not ssh_host:
            return {
                "status": "failed",
                "error": "Unable to determine target node for mysqldump execution.",
                "details": base_details,
            }

        remote_root = storage.get("node_directory") or "/var/lib/mysql/backups"
        extension = ".sql.gz" if compression_enabled else ".sql"
        remote_file = f"{remote_root.rstrip('/')}/{base_filename}{extension}"
        gzip_stage = ""
        if compression_enabled:
            gzip_stage = f" | gzip -{compression_level or 6}"

        # Build mysqldump command
        if include_all_databases:
            dump_cmd = f"mysqldump -h 127.0.0.1 -P {port} -u {shlex.quote(username)} -p{shlex.quote(password or '')} --all-databases --single-transaction --routines --triggers"
        elif databases:
            db_list = " ".join([shlex.quote(db) for db in databases])
            dump_cmd = f"mysqldump -h 127.0.0.1 -P {port} -u {shlex.quote(username)} -p{shlex.quote(password or '')} --single-transaction --routines --triggers {db_list}"
        else:
            return {
                "status": "failed",
                "error": "No databases specified and include_all_databases is false.",
                "details": base_details,
            }

        dump_cmd = f"{dump_cmd}{gzip_stage} > {shlex.quote(remote_file)}"

        script_lines = [
            "set -e",
            f"mkdir -p {shlex.quote(os.path.dirname(remote_file))}",
            f"rm -f {shlex.quote(remote_file)}",
            dump_cmd,
        ]
        script = " && ".join(script_lines)
        ssh_cmd = _build_ssh_command(ssh_host, ssh_config, ["bash", "-lc", shlex.quote(script)])

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=3600)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        node_details = {
            **base_details,
            "target_host": ssh_host,
            "target_path": remote_file,
            "source_host": f"{ssh_user}@{ssh_host}",
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }

        if result.returncode == 0:
            artifact_uri = f"ssh://{ssh_user}@{ssh_host}{remote_file}"
            return {
                "status": "succeeded",
                "artifact_uri": artifact_uri,
                "output": stdout,
                "command": command_display,
                "details": node_details,
            }

        error_message = stderr or stdout or f"mysqldump exited with code {result.returncode}"
        return {
            "status": "failed",
            "error": error_message,
            "command": command_display,
            "stdout": stdout,
            "stderr": stderr,
            "details": node_details,
        }

    return {
        "status": "failed",
        "error": f"Unsupported storage location '{location}' for mysqldump",
        "details": base_details,
    }


def execute_backup_xtrabackup(
    cluster: Cluster,
    backup_run_id: str,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """Execute MySQL backup using Percona XtraBackup."""
    try:
        host, port = _resolve_backup_target(cluster, payload)
    except ValueError as exc:
        return {"status": "failed", "error": str(exc)}

    username, password, _ = _resolve_mysql_credentials(cluster, db)
    storage = payload.get("storage") or {}
    advanced = payload.get("advanced") or {}
    compression_enabled, compression_level = _normalize_compression_settings(advanced)
    ssh_config = _prepare_ssh_connection(cluster, db, payload)
    ssh_user = ssh_config.get("user") or "root"

    location = (storage.get("location") or "controller").lower()
    subdir_name = _render_backup_subdirectory(storage.get("subdirectory"), cluster, backup_run_id)
    base_filename = subdir_name or f"xtrabackup-{backup_run_id}"
    base_details: Dict[str, Any] = {
        "method": "xtrabackup",
        "storage_location": location,
        "target_host": host,
        "ssh_user": ssh_user,
    }

    if location == "controller":
        base_directory = storage.get("directory") or "/var/lib/mysql/backups"
        target_dir = Path(base_directory).expanduser().resolve() / subdir_name
        target_dir.mkdir(parents=True, exist_ok=True)
        
        # Check if directory is empty (required for XtraBackup)
        if any(target_dir.iterdir()):
            return {
                "status": "failed",
                "error": f"Backup destination '{target_dir}' must be empty for XtraBackup.",
                "details": {**base_details, "target_path": str(target_dir)},
            }

        # Build XtraBackup command
        compression_flags = ""
        if compression_enabled:
            compression_flags = f" --compress --compress-threads={compression_level or 4}"
        
        # Use socket file for local connections (more reliable than TCP)
        # Create temporary .my.cnf file for password (XtraBackup doesn't read MYSQL_PWD)
        temp_cnf = f"/tmp/.my.cnf.xtrabackup.{backup_run_id[:8]}"
        # --defaults-file must be the first argument
        xtrabackup_cmd = (
            f"xtrabackup --defaults-file={shlex.quote(temp_cnf)} "
            f"--backup "
            f"--socket=/var/run/mysqld/mysqld.sock "
            f"--user={shlex.quote(username)} "
            f"--target-dir={shlex.quote(str(target_dir))} "
            f"--datadir=/var/lib/mysql "
            f"{compression_flags}"
        )

        # Create temporary .my.cnf file for password authentication
        # Use printf instead of heredoc to avoid quoting issues
        # Escape special characters in password for printf
        # Need to escape: backslash, dollar, backtick, double quote, single quote, newline
        escaped_password = (password or '').replace('\\', '\\\\').replace('$', '\\$').replace('`', '\\`').replace('"', '\\"').replace("'", "'\\''")
        script = (
            "set -e;"
            f"export PATH=/usr/bin:/usr/local/bin:$PATH;"
            f"TEMP_CNF={shlex.quote(temp_cnf)};"
            f"printf '[client]\\nuser={shlex.quote(username)}\\npassword={escaped_password}\\nsocket=/var/run/mysqld/mysqld.sock\\n' > \"$TEMP_CNF\";"
            f"chmod 600 \"$TEMP_CNF\";"
            f"{xtrabackup_cmd};"
            f"rm -f \"$TEMP_CNF\";"
            f"echo \"__BACKUP_DIR__{target_dir}\""
        )
        ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)  # 2 hours timeout for large backups
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        if result.returncode != 0:
            return {
                "status": "failed",
                "error": stderr or stdout or f"XtraBackup exited with code {result.returncode}",
                "command": command_display,
                "stdout": stdout,
                "stderr": stderr,
                "details": {**base_details, "target_path": str(target_dir)},
            }

        # If compression was used, prepare backup for restore
        if compression_enabled:
            # --defaults-file must be the first argument
            prepare_cmd = f"xtrabackup --defaults-file={shlex.quote(temp_cnf)} --decompress --target-dir={shlex.quote(str(target_dir))}"
            # Escape special characters in password for printf
            escaped_password = (password or '').replace('\\', '\\\\').replace('$', '\\$').replace('`', '\\`').replace('"', '\\"')
            prepare_script = (
                "set -e;"
                f"export PATH=/usr/bin:/usr/local/bin:$PATH;"
                f"TEMP_CNF={shlex.quote(temp_cnf)};"
                f"printf '[client]\\nuser={shlex.quote(username)}\\npassword={escaped_password}\\nsocket=/var/run/mysqld/mysqld.sock\\n' > \"$TEMP_CNF\";"
                f"chmod 600 \"$TEMP_CNF\";"
                f"{prepare_cmd};"
                f"rm -f \"$TEMP_CNF\""
            )
            prepare_ssh_cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(prepare_script)])
            prepare_result = subprocess.run(prepare_ssh_cmd, capture_output=True, text=True, timeout=3600)
            if prepare_result.returncode != 0:
                logger.warning(f"XtraBackup decompress failed: {prepare_result.stderr}")

        artifact_uri = f"file://{target_dir}"
        success_details = {
            **base_details,
            "target_path": str(target_dir),
            "source_host": f"{ssh_user}@{host}",
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }
        if (advanced or {}).get("encryption_enabled"):
            if not target_dir.exists():
                return {
                    "status": "failed",
                    "error": (
                        "XtraBackup encryption requires the backup directory on the control plane. "
                        "Use storage.location=controller with a path reachable locally, or disable encryption."
                    ),
                    "details": success_details,
                }
            enc_uri, success_details, enc_err = _apply_local_encryption(
                target_dir, advanced, success_details
            )
            if enc_err:
                return {
                    "status": "failed",
                    "error": f"Backup encryption failed: {enc_err}",
                    "details": success_details,
                }
            if enc_uri:
                artifact_uri = enc_uri
        return {
            "status": "succeeded",
            "artifact_uri": artifact_uri,
            "command": command_display,
            "output": stdout,
            "stderr": stderr or None,
            "details": success_details,
        }

    if location == "node":
        ssh_host = _extract_ssh_host(cluster, payload) or host
        if not ssh_host:
            return {
                "status": "failed",
                "error": "Unable to determine target node for XtraBackup execution.",
                "details": base_details,
            }

        remote_root = storage.get("node_directory") or "/var/lib/mysql/backups"
        remote_target_dir = f"{remote_root.rstrip('/')}/{subdir_name}"

        compression_flags = ""
        if compression_enabled:
            compression_flags = f" --compress --compress-threads={compression_level or 4}"

        # Use socket file for local connections (more reliable than TCP)
        # Create temporary .my.cnf file for password (XtraBackup doesn't read MYSQL_PWD)
        temp_cnf = f"/tmp/.my.cnf.xtrabackup.{backup_run_id[:8]}"
        # --defaults-file must be the first argument
        xtrabackup_cmd = (
            f"xtrabackup --defaults-file={shlex.quote(temp_cnf)} "
            f"--backup "
            f"--socket=/var/run/mysqld/mysqld.sock "
            f"--user={shlex.quote(username)} "
            f"--target-dir={shlex.quote(remote_target_dir)} "
            f"--datadir=/var/lib/mysql "
            f"{compression_flags}"
        )

        # Create temporary .my.cnf file for password authentication
        # Use printf instead of heredoc to avoid quoting issues
        # Escape special characters in password for printf
        escaped_password = (password or '').replace('\\', '\\\\').replace('$', '\\$').replace('`', '\\`').replace('"', '\\"')
        script_lines = [
            "set -e",
            "export PATH=/usr/bin:/usr/local/bin:$PATH",
            f"TEMP_CNF={shlex.quote(temp_cnf)}",
            f"printf '[client]\\nuser={shlex.quote(username)}\\npassword={escaped_password}\\nsocket=/var/run/mysqld/mysqld.sock\\n' > \"$TEMP_CNF\"",
            f"chmod 600 \"$TEMP_CNF\"",
            f"rm -rf {shlex.quote(remote_target_dir)}",
            f"mkdir -p {shlex.quote(remote_target_dir)}",
            xtrabackup_cmd,
            f"rm -f \"$TEMP_CNF\"",
        ]
        if compression_enabled:
            # --defaults-file must be the first argument
            script_lines.append(f"xtrabackup --defaults-file={shlex.quote(temp_cnf)} --decompress --target-dir={shlex.quote(remote_target_dir)}")
        
        script = " && ".join(script_lines)
        ssh_cmd = _build_ssh_command(ssh_host, ssh_config, ["bash", "-lc", shlex.quote(script)])

        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=7200)
        stdout = (result.stdout or "").strip()
        stderr = (result.stderr or "").strip()
        command_display = " ".join(shlex.quote(part) for part in ssh_cmd)
        command_display = _mask_command_secret(command_display, password)

        node_details = {
            **base_details,
            "target_host": ssh_host,
            "target_path": remote_target_dir,
            "source_host": f"{ssh_user}@{ssh_host}",
            "compression": {
                "enabled": compression_enabled,
                "level": compression_level if compression_enabled else None,
            },
        }

        if result.returncode == 0:
            artifact_uri = f"ssh://{ssh_user}@{ssh_host}{remote_target_dir}"
            return {
                "status": "succeeded",
                "artifact_uri": artifact_uri,
                "output": stdout,
                "command": command_display,
                "details": node_details,
            }

        error_message = stderr or stdout or f"XtraBackup exited with code {result.returncode}"
        return {
            "status": "failed",
            "error": error_message,
            "command": command_display,
            "stdout": stdout,
            "stderr": stderr,
            "details": node_details,
        }

    return {
        "status": "failed",
        "error": f"Unsupported storage location '{location}' for xtrabackup",
        "details": base_details,
    }


@celery_app.task(name="tasks.backup.run_backup")
def run_backup(job_id: str) -> str:
    print(f"\n{'='*80}")
    print(f"🔄 BACKUP TASK STARTED")
    print(f"{'='*80}")
    print(f"Job ID: {job_id}")
    
    db: Session = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).one()
        cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).one()
        
        print(f"Cluster: {cluster.name} ({cluster.id})")
        print(f"Engine: {cluster.engine}")
        print(f"Engine type: {type(cluster.engine)}")
        print(f"Engine repr: {repr(cluster.engine)}")
        
        # CRITICAL: Early engine detection for Redis and MySQL - USE THIS AS PRIMARY CHECK
        engine_early_check = str(cluster.engine).lower() if cluster.engine else ""
        is_redis_early = "redis" in engine_early_check or engine_early_check == "valkey"
        is_mysql_early = engine_early_check in ("mysql", "mariadb", "percona")
        print(f"🔍 EARLY ENGINE CHECK:")
        print(f"   Engine (early): {repr(engine_early_check)}")
        print(f"   Contains 'redis': {'redis' in engine_early_check if engine_early_check else False}")
        print(f"   Is Redis (early): {is_redis_early}")
        print(f"   Is MySQL (early): {is_mysql_early}")
        
        # If early check detects Redis or MySQL, set flag immediately
        if is_redis_early:
            print(f"✅ EARLY CHECK: Engine is Redis, will use Redis backup path")
        if is_mysql_early:
            print(f"✅ EARLY CHECK: Engine is MySQL, will use MySQL backup path")
        
        payload = dict(job.payload or {})
        method = payload.get("method", "pg_basebackup")
        print(f"Backup Method: {method}")
        
        plan_id = payload.get("plan_id")
        plan: Optional[BackupPlan] = None
        if plan_id:
            plan = db.query(BackupPlan).filter(BackupPlan.id == plan_id).one_or_none()

        job.status = "running"
        job.started_at = _now_utc()
        db.commit()
        
        print(f"✅ Job status updated to 'running'")

        backup = BackupRun(
            cluster_id=job.cluster_id,
            status="running",
            plan_id=plan_id,
        )
        backup.meta_data = payload
        db.add(backup)
        db.flush()
        backup_id = backup.id
        db.commit()

        # Execute backup based on engine
        # CRITICAL: Check engine FIRST before any other logic
        engine_raw = cluster.engine
        engine_str = str(engine_raw) if engine_raw else ""
        engine_lower = engine_str.lower() if engine_str else ""
        
        # ULTIMATE CHECK FIRST: Use early check result as primary, then add more checks
        is_redis = is_redis_early  # Start with early check result
        
        # Additional checks for robustness (only if early check didn't detect)
        if not is_redis and engine_raw:
            engine_check = str(engine_raw).lower()
            if "redis" in engine_check or engine_check == "valkey":
                is_redis = True
                print(f"✅ CRITICAL: Engine detected as Redis from raw value: {repr(engine_raw)}")
        
        # Additional explicit checks for robustness
        if not is_redis and engine_lower:
            if engine_lower.startswith("redis") or engine_lower == "valkey":
                is_redis = True
                print(f"✅ CRITICAL: Engine detected as Redis from lower value: {repr(engine_lower)}")
        
        # Additional check: if engine contains "redis" anywhere
        if not is_redis and engine_str and "redis" in engine_str.lower():
            is_redis = True
            print(f"✅ CRITICAL: Engine string contains 'redis', forcing is_redis=True: {repr(engine_str)}")
        
        # Check for MySQL
        is_mysql = is_mysql_early if 'is_mysql_early' in locals() else False
        if not is_mysql and engine_lower:
            is_mysql = engine_lower in ("mysql", "mariadb", "percona")
        
        # Check for PostgreSQL
        is_postgresql = False
        if engine_lower:
            is_postgresql = (engine_lower == "postgresql" or engine_lower.startswith("postgres"))
        
        # Check for MongoDB
        is_mongodb = False
        if engine_lower:
            is_mongodb = engine_lower in ("mongodb", "percona-mongodb") or "mongodb" in engine_lower
        
        # Check for ClickHouse
        is_clickhouse = engine_lower == "clickhouse" if engine_lower else False
        
        print(f"🔍 Engine detection:")
        print(f"   Engine (raw): {repr(engine_raw)}")
        print(f"   Engine (type): {type(engine_raw)}")
        print(f"   Engine (str): {repr(engine_str)}")
        print(f"   Engine (lower): {repr(engine_lower)}")
        print(f"   Engine (lower) startswith('redis'): {engine_lower.startswith('redis') if engine_lower else False}")
        print(f"   Engine (lower) == 'valkey': {engine_lower == 'valkey' if engine_lower else False}")
        print(f"   'redis' in engine_str.lower(): {'redis' in engine_str.lower() if engine_str else False}")
        print(f"   Is Redis: {is_redis}")
        print(f"   Is MySQL: {is_mysql}")
        print(f"   Is PostgreSQL: {is_postgresql}")
        print(f"   Is MongoDB: {is_mongodb}")
        print(f"   Is ClickHouse: {is_clickhouse}")
        
        # Force check if engine contains "redis" (fallback safety check)
        if not is_redis and engine_lower and "redis" in engine_lower:
            print(f"⚠️ WARNING: Engine contains 'redis' but is_redis is False!")
            print(f"   Forcing is_redis to True...")
            is_redis = True
            print(f"   Is Redis (after force): {is_redis}")
        
        # Additional safety check: if engine contains "redis" anywhere, force it
        if not is_redis and engine_raw and "redis" in str(engine_raw).lower():
            print(f"⚠️ Additional safety check: Engine string contains 'redis', forcing is_redis to True...")
            is_redis = True
        
        # Final verification and ultimate safety check
        print(f"✅ Final engine detection result (before ultimate check):")
        print(f"   Is Redis: {is_redis}")
        print(f"   Is MySQL: {is_mysql}")
        print(f"   Is PostgreSQL: {is_postgresql}")
        print(f"   Will execute: {'Redis backup' if is_redis else 'MySQL backup' if is_mysql else 'PostgreSQL backup' if is_postgresql else 'MongoDB backup' if is_mongodb else 'ClickHouse backup' if is_clickhouse else 'UNKNOWN - will fail!'}")
        
        # Ultimate safety check: if engine contains "redis" in ANY form, force Redis path
        if not is_redis and not is_mysql and not is_postgresql and not is_mongodb and not is_clickhouse:
            # Check all possible representations of engine
            engine_check_str = str(engine_raw).lower() if engine_raw else ""
            engine_check_lower = engine_lower if engine_lower else ""
            engine_check_original = str(cluster.engine).lower() if cluster.engine else ""
            
            if ("redis" in engine_check_str) or ("redis" in engine_check_lower) or ("redis" in engine_check_original):
                print(f"⚠️ ULTIMATE SAFETY CHECK: Engine contains 'redis' in any form, forcing Redis backup path")
                print(f"   engine_check_str: {repr(engine_check_str)}")
                print(f"   engine_check_lower: {repr(engine_check_lower)}")
                print(f"   engine_check_original: {repr(engine_check_original)}")
                is_redis = True
        
        print(f"✅ Final engine detection result (after ultimate check):")
        print(f"   Is Redis: {is_redis}")
        print(f"   Is MySQL: {is_mysql}")
        print(f"   Is PostgreSQL: {is_postgresql}")
        print(f"   Is MongoDB: {is_mongodb}")
        print(f"   Will execute: {'Redis backup' if is_redis else 'MySQL backup' if is_mysql else 'PostgreSQL backup' if is_postgresql else 'MongoDB backup' if is_mongodb else 'UNKNOWN - will fail!'}")
        
        if is_mysql:
            method = (payload.get("method") or "mysqldump").lower()
            if method == "mysqldump":
                result = execute_backup_mysqldump(cluster, backup_id, payload, db)
            elif method == "xtrabackup" or method == "percona-xtrabackup":
                result = execute_backup_xtrabackup(cluster, backup_id, payload, db)
            else:
                result = {
                    "status": "failed",
                    "error": f"Unsupported MySQL backup method '{method}'. Supported methods: mysqldump, xtrabackup",
                }
        elif is_postgresql:
            method = (payload.get("method") or "pg_basebackup").lower()
            if method == "pg_basebackup":
                result = execute_backup_pg_basebackup(cluster, backup_id, payload, db)
            elif method == "pgdumpall":
                result = execute_backup_pgdumpall(cluster, backup_id, payload, db)
            elif method.startswith("pgbackrest"):
                backrest_types = {
                    "pgbackrestfull": "full",
                    "pgbackrestdiff": "diff",
                    "pgbackrestincr": "incr",
                    "pgbackrest": "incr",
                }
                result = execute_backup_pgbackrest(
                    cluster,
                    backup_id,
                    payload,
                    backrest_types.get(method, "incr"),
                    db,
                )
            else:
                result = {
                    "status": "failed",
                    "error": f"Unsupported backup method '{method}'.",
                }
        elif is_mongodb:
            print(f"🔄 Executing MongoDB backup with method: mongodump")
            result = execute_backup_mongodump(cluster, backup_id, payload, db)
            if result.get("status") == "succeeded":
                print(f"✅ Backup artifact URI: {result.get('artifact_uri')}")
            else:
                print(f"❌ Backup failed: {result.get('error')}")
        elif is_clickhouse:
            print(f"🔄 Executing ClickHouse backup (native BACKUP TO File)")
            result = execute_backup_clickhouse(cluster, backup_id, payload, db)
            if result.get("status") == "succeeded":
                print(f"✅ Backup artifact URI: {result.get('artifact_uri')}")
            else:
                print(f"❌ Backup failed: {result.get('error')}")
        elif is_redis:
            method = (payload.get("method") or "redis-rdb").lower()
            print(f"🔄 Executing Redis backup with method: {method}")
            if method in ("redis-rdb", "redis-bgsave"):
                result = execute_backup_redis_rdb(cluster, backup_id, payload, db)
                print(f"📦 Redis RDB backup result: {result.get('status')}")
                if result.get("status") == "succeeded":
                    print(f"✅ Backup artifact URI: {result.get('artifact_uri')}")
                else:
                    print(f"❌ Backup failed: {result.get('error')}")
            elif method == "redis-aof":
                result = execute_backup_redis_aof(cluster, backup_id, payload, db)
                print(f"📦 Redis AOF backup result: {result.get('status')}")
                if result.get("status") == "succeeded":
                    print(f"✅ Backup artifact URI: {result.get('artifact_uri')}")
                else:
                    print(f"❌ Backup failed: {result.get('error')}")
            else:
                result = {
                    "status": "failed",
                    "error": f"Unsupported Redis backup method '{method}'. Supported methods: redis-rdb, redis-bgsave, redis-aof",
                }
        else:
            print(f"❌ Unknown engine type: {cluster.engine}")
            print(f"   Engine (raw): {repr(engine_raw)}")
            print(f"   Engine (str): {repr(engine_str)}")
            print(f"   Engine (lower): {repr(engine_lower)}")
            print(f"   Is Redis: {is_redis}")
            print(f"   Is MySQL: {is_mysql}")
            print(f"   Is PostgreSQL: {is_postgresql}")
            print(f"   Engine contains 'redis' (lower): {'redis' in engine_lower if engine_lower else False}")
            print(f"   Engine contains 'redis' (str): {'redis' in engine_str.lower() if engine_str else False}")
            print(f"   Engine contains 'redis' (raw): {'redis' in str(engine_raw).lower() if engine_raw else False}")
            
            # Last resort: if engine contains "redis" anywhere, treat it as Redis
            engine_contains_redis = False
            if engine_lower and "redis" in engine_lower:
                engine_contains_redis = True
            elif engine_str and "redis" in engine_str.lower():
                engine_contains_redis = True
            elif engine_raw and "redis" in str(engine_raw).lower():
                engine_contains_redis = True
            
            if engine_contains_redis:
                print(f"⚠️ Last resort: Engine contains 'redis', treating as Redis engine")
                is_redis = True
                method = (payload.get("method") or "redis-rdb").lower()
                print(f"🔄 Executing Redis backup with method: {method}")
                if method in ("redis-rdb", "redis-bgsave"):
                    result = execute_backup_redis_rdb(cluster, backup_id, payload, db)
                elif method == "redis-aof":
                    result = execute_backup_redis_aof(cluster, backup_id, payload, db)
                else:
                    result = {
                        "status": "failed",
                        "error": f"Unsupported Redis backup method '{method}'. Supported methods: redis-rdb, redis-bgsave, redis-aof",
                    }
            else:
                print(f"❌ Engine does not contain 'redis' in any form. Cannot determine engine type.")
                result = {
                    "status": "failed",
                    "error": f"Backup not implemented for engine: {cluster.engine}. Supported engines: postgresql, redis, valkey, mongodb, clickhouse"
                }

        # Update backup record
        backup.status = result.get("status", "failed")
        backup.completed_at = _now_utc()
        if result.get("artifact_uri"):
            backup.artifact_uri = result["artifact_uri"]
            print(f"💾 Backup artifact URI saved: {backup.artifact_uri}")
        
        # Ensure status is valid
        if backup.status not in ("succeeded", "failed", "running", "queued"):
            logger.warning(f"Invalid backup status '{backup.status}', setting to 'failed'")
            backup.status = "failed"
        metadata = backup.meta_data or {}
        for key in ("error", "command", "stdout", "stderr", "output", "details"):
            if key in result and result[key] not in (None, ""):
                metadata[key] = result[key]
        if result.get("artifact_uri"):
            metadata["artifact_uri"] = result["artifact_uri"]
        backup.meta_data = metadata
        flag_modified(backup, "meta_data")
        
        print(f"📊 Backup record updated:")
        print(f"   Status: {backup.status}")
        print(f"   Artifact URI: {backup.artifact_uri}")
        print(f"   Completed at: {backup.completed_at}")
        
        # Get size from file or result details
        if backup.artifact_uri and backup.status == "succeeded":
            # Try to get file size from details
            if result.get("details") and isinstance(result["details"], dict):
                file_size = result["details"].get("file_size_bytes")
                if file_size:
                    backup.size_bytes = file_size
                else:
                    # Try to read file size from artifact_uri if it's a file:// URI
                    artifact_uri = backup.artifact_uri
                    if artifact_uri.startswith("file://"):
                        file_path = Path(artifact_uri.replace("file://", ""))
                        if file_path.exists():
                            backup.size_bytes = file_path.stat().st_size
                            print(f"✅ Backup file size: {backup.size_bytes} bytes")
                    else:
                        backup.size_bytes = 0
            else:
                backup.size_bytes = 0
        else:
            backup.size_bytes = 0
        
        # Update job and plan state
        job_status = result.get("status", "failed")
        if job_status not in ("succeeded", "failed", "running", "queued"):
            logger.warning(f"Invalid job status '{job_status}', setting to 'failed'")
            job_status = "failed"
        
        job.status = job_status
        job.completed_at = _now_utc()
        if job_status == "failed" and result.get("error"):
            job.error_message = result.get("error")

        if plan:
            plan.last_status = result["status"]
            plan.last_run_at = backup.completed_at
            if backup.status == "succeeded":
                plan.last_success_at = backup.completed_at
                plan.last_error = None
            else:
                plan.last_error = metadata.get("error") or result.get("error")
            plan.next_run_at = _prepare_next_run(plan, baseline=plan.last_run_at)
            plan.updated_at = _now_utc()

        # CRITICAL: Commit all changes to database
        try:
            db.commit()
            print(f"✅ Database commit successful - Backup status: {backup.status}, Job status: {job.status}")
            logger.info(f"Backup {backup_id} completed with status: {backup.status}, Job {job_id} status: {job.status}")
        except Exception as commit_err:
            logger.error(f"Failed to commit backup/job status updates: {commit_err}")
            db.rollback()
            raise

        # Export metrics snapshot
        write_backup_metrics_snapshot(db)

        # Notify listeners
        try:
            backup_type = payload.get("method", "pg_basebackup")
            status = result["status"]
            size_str = None
            if backup.size_bytes:
                size_str = f"{backup.size_bytes / (1024*1024):.2f} MB"
            duration_str = None
            if backup.started_at and backup.completed_at:
                duration_seconds = (backup.completed_at - backup.started_at).total_seconds()
                duration_str = f"{duration_seconds:.1f}s"
            error_msg = metadata.get("error")
            
            asyncio.run(notify_backup_event(
                cluster_name=cluster.name,
                backup_type=backup_type,
                status=status,
                db=db,
                size=size_str,
                duration=duration_str,
                error=error_msg
            ))
        except Exception as notify_err:
            print(f"⚠️ Failed to send backup notification: {notify_err}")
            # Don't fail the backup job if notification fails
        
        return job.id
    except Exception as exc:  # pragma: no cover
        import traceback
        error_trace = traceback.format_exc()
        logger.error(f"Backup job {job_id} failed with exception: {exc}\n{error_trace}")
        
        try:
            db.rollback()
            
            # Reload job to ensure we have latest state
            try:
                job = db.query(Job).filter(Job.id == job_id).one()
            except Exception:
                logger.error(f"Could not reload job {job_id} for error update")
                raise exc
            
            # Update job status
            job.status = "failed"
            job.completed_at = _now_utc()
            job.error_message = str(exc)
            db.commit()
            
            # Update backup status if it exists
            try:
                backup = db.query(BackupRun).filter(BackupRun.cluster_id == job.cluster_id).order_by(BackupRun.started_at.desc()).first()
                if backup and backup.status in ("running", "queued"):
                    backup.status = "failed"
                    backup.completed_at = _now_utc()
                    metadata = backup.meta_data or {}
                    metadata["error"] = str(exc)
                    backup.meta_data = metadata
                    flag_modified(backup, "meta_data")
                    db.commit()
            except Exception as backup_err:
                logger.warning(f"Could not update backup status: {backup_err}")
            
            # Update plan status
            if 'plan' in locals() and plan is not None:
                try:
                    plan = db.query(BackupPlan).filter(BackupPlan.id == plan.id).first()
                    if plan:
                        plan.last_status = "failed"
                        plan.last_error = str(exc)
                        plan.last_run_at = _now_utc()
                        plan.next_run_at = _prepare_next_run(plan, baseline=plan.last_run_at) if plan.enabled else None
                        plan.updated_at = _now_utc()
                        db.commit()
                except Exception as plan_err:
                    logger.warning(f"Could not update plan status: {plan_err}")
        except Exception as update_err:
            logger.error(f"Failed to update job/backup status after error: {update_err}")
        
        # Try to send notification
        try:
            write_backup_metrics_snapshot(db)
        except Exception:
            pass
        try:
            backup_type = payload.get("method", "pg_basebackup") if 'payload' in locals() else "unknown"
            # Get cluster name - try from cluster variable first, then from plan
            cluster_name = "Unknown"
            if 'cluster' in locals() and cluster:
                cluster_name = cluster.name
            elif 'plan' in locals() and plan and hasattr(plan, 'cluster_id'):
                # Reload cluster from database if needed
                try:
                    cluster_obj = db.query(Cluster).filter(Cluster.id == plan.cluster_id).first()
                    if cluster_obj:
                        cluster_name = cluster_obj.name
                except Exception:
                    pass
            asyncio.run(notify_backup_event(
                cluster_name=cluster_name,
                backup_type=backup_type,
                status="failed",
                db=db,
                error=str(exc)
            ))
        except Exception as notify_err:
            logger.warning(f"Failed to send backup failure notification: {notify_err}")
            # Don't fail the backup job if notification fails
        
        raise exc
    finally:
        db.close()


@celery_app.task(name="tasks.backup.install_pgbackrest")
def install_pgbackrest(job_id: str) -> str:
    db: Session = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).one()
        cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).one()

        payload = dict(job.payload or {})
        hosts = payload.get("hosts") or []
        if not hosts:
            hosts, _ = _extract_cluster_hosts(cluster, payload)
        hosts = [host for host in hosts if host]
        if not hosts:
            raise ValueError("Unable to determine target hosts for pgBackRest installation")

        ssh_config = _discover_ssh_config(cluster, db, payload)
        if not ssh_config:
            raise ValueError("SSH configuration not available. Provide ssh_config or store it in cluster labels.")

        backup_storage_type = payload.get("backup_storage_type") or "local"
        if backup_storage_type not in ("local", "s3", "gcs"):
            backup_storage_type = "local"

        ansible_vars: Dict[str, Any] = {
            "cluster_name": cluster.name,
            "backup_storage_type": backup_storage_type,
            "ssh_config": ssh_config,
        }

        inventory = hosts
        ans = AnsibleRunner(inventory=inventory)
        result = ans.configure(roles=["pgbackrest"], vars=ansible_vars)

        if result.get("configured"):
            job.status = "succeeded"
        else:
            job.status = "failed"

        job.completed_at = datetime.utcnow()
        payload["ansible_result"] = result
        job.payload = payload
        if not result.get("configured") and result.get("error"):
            job.error_message = result.get("error")
        db.commit()
        return job.id
    except Exception as exc:  # pragma: no cover
        db.rollback()
        if 'job' in locals():
            job.status = "failed"
            job.error_message = str(exc)
            job.completed_at = datetime.utcnow()
            db.commit()
        raise exc
    finally:
        db.close()
