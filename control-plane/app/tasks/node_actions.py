import os
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..services.maintenance_metrics import write_node_maintenance_metric
from ..services.prom_sd import PromSDSync, default_prom_sd_dir
from .alert_monitor import fire_node_offline_alert, resolve_node_offline_alert
from .provision import LogCapture

DEFAULT_PG_VERSION = "14"
DEFAULT_EXPORTER_PORT = 9187


def _ensure_dict(value: Optional[Dict]) -> Dict[str, any]:
    if isinstance(value, dict):
        return value
    return {}


def _fire_node_offline_alert(db: Session, cluster: Cluster, node: Node) -> None:
    try:
        created = fire_node_offline_alert(db, cluster, node, notify=True)
        host = node.hostname or node.ip or str(node.id)
        print(f"🔔 {'Fired' if created else 'Refreshed'} availability alert for stopped node {host}")
    except Exception as exc:
        print(f"⚠️  Failed to fire node offline alert: {exc}")


def _resolve_node_offline_alert(db: Session, cluster: Cluster, node: Node) -> None:
    try:
        resolved = resolve_node_offline_alert(db, cluster, node)
        if resolved:
            host = node.hostname or node.ip or str(node.id)
            print(f"✅ Resolved {resolved} offline alert(s) for {host}")
    except Exception as exc:
        print(f"⚠️  Failed to resolve node offline alert: {exc}")


def _extract_major_version(version: Optional[str]) -> str:
    if not version:
        return DEFAULT_PG_VERSION
    cleaned = "".join(ch for ch in str(version) if ch.isdigit() or ch == ".")
    if not cleaned:
        return DEFAULT_PG_VERSION
    return cleaned.split(".")[0] or DEFAULT_PG_VERSION


def _determine_postgres_data_dir(node: Node, major_version: str, port: int) -> str:
    labels = _ensure_dict(node.labels)
    data_dir = labels.get("data_directory") or labels.get("pg_data_dir")
    if isinstance(data_dir, str) and data_dir.strip():
        return data_dir.strip()
    return f"/var/lib/postgresql/{major_version}/main"


def _determine_exporter_port(node: Node, default_port: int) -> int:
    """
    Determine the exporter port for a node.
    
    IMPORTANT: Do NOT use "port" or "server_port" labels as they typically contain 
    PostgreSQL port (5432), not the exporter port (9187). Only use exporter-specific labels.
    """
    labels = _ensure_dict(node.labels)
    # Only check exporter-specific labels, NOT "port" or "server_port" which are PostgreSQL ports
    for key in ("exporter_port", "postgres_exporter_port"):
        value = labels.get(key)
        if not value:
            continue
        try:
            port = int(value)
            # Safety check: ensure we're not using PostgreSQL port
            if port == 5432:
                print(f"   [WARN] Node {node.ip}: Detected PostgreSQL port (5432) in {key}, ignoring and using default {default_port}")
                continue
            return port
        except (TypeError, ValueError):
            continue
    return default_port


def _determine_node_role(node: Node) -> str:
    labels = _ensure_dict(node.labels)
    role = (node.role or labels.get("role") or "unknown").lower()
    if role in ("leader", "primary", "master"):
        return "primary"
    if role in ("replica", "standby", "secondary", "follower"):
        return "replica"
    return "unknown"


def _resolve_mysql_root_password(cluster: Cluster, node: Node) -> str:
    """Resolve MySQL root password from Vault, then labels (lab only)."""
    node_labels = _ensure_dict(node.labels)
    cluster_labels = _ensure_dict(cluster.labels)
    try:
        from ..services.connection_manager import (
            load_cluster_db_secret,
            password_from_labels,
            resolve_db_password,
        )

        secret = load_cluster_db_secret(cluster) or {}
        password = (
            resolve_db_password(cluster)
            or secret.get("mysql_root_password")
            or secret.get("mysql_password")
            or password_from_labels(
                cluster_labels,
                "mysql_root_password",
                "mysql_password",
                "db_password",
            )
            or password_from_labels(
                node_labels,
                "mysql_root_password",
                "mysql_password",
                "db_password",
                "root_password",
            )
        )
        if password:
            return str(password)
    except Exception as exc:
        print(f"⚠️  Vault MySQL password lookup failed: {exc}")
    return (
        node_labels.get("mysql_root_password")
        or node_labels.get("root_password")
        or cluster_labels.get("mysql_root_password")
        or cluster_labels.get("mysql_password")
        or ""
    )


def _is_galera_cluster_obj(cluster: Cluster) -> bool:
    try:
        from ..services.engine_support import is_galera_cluster

        return bool(is_galera_cluster(cluster))
    except Exception:
        topo = (cluster.topology or "").lower()
        engine = (cluster.engine or "").lower()
        labels = _ensure_dict(cluster.labels)
        return (
            "galera" in topo
            or "galera" in engine
            or bool(labels.get("galera"))
            or str(labels.get("cluster_type") or "").lower() == "galera"
            or topo in ("ha", "multi-master", "wsrep")
        )


def _mysql_action_vars(
    cluster: Cluster,
    node: Node,
    metadata: Dict[str, Any],
    *,
    action: str,
) -> Dict[str, Any]:
    """Common Ansible vars for MySQL/MariaDB/Percona/Galera start/stop/restart."""
    node_labels = _ensure_dict(node.labels)
    cluster_labels = _ensure_dict(cluster.labels)
    mysql_port = int(
        metadata.get("node_port")
        or node_labels.get("server_port")
        or node_labels.get("port")
        or node_labels.get("mysql_port")
        or cluster_labels.get("mysql_port")
        or 3306
    )
    engine_lower = (cluster.engine or "").lower()
    mysql_vendor = (
        node_labels.get("mysql_vendor")
        or node_labels.get("vendor")
        or cluster_labels.get("mysql_vendor")
        or ("mariadb" if "mariadb" in engine_lower else "mysql")
    )
    is_galera = _is_galera_cluster_obj(cluster)
    # Galera IST/SST can take several minutes after a stop/start
    default_wait = 600 if is_galera else 180
    default_retries = 60 if is_galera else 12
    default_delay = 10 if is_galera else 5
    wait_timeout = max(60, _coerce_int(metadata.get("wait_for_mysql_timeout"), default_wait))
    mysql_ping_retries = max(3, _coerce_int(metadata.get("mysql_ping_retries"), default_retries))
    mysql_ping_delay = max(2, _coerce_int(metadata.get("mysql_ping_delay"), default_delay))
    mysql_root_password = _resolve_mysql_root_password(cluster, node)

    print(f"\n📦 MySQL {action} parameters:")
    print(f"   MySQL vendor             : {mysql_vendor}")
    print(f"   MySQL port               : {mysql_port}")
    print(f"   Galera                   : {is_galera}")
    print(f"   Root password resolved   : {'yes' if mysql_root_password else 'no (socket/debian.cnf fallback)'}")
    print(f"   Wait timeout (seconds)   : {wait_timeout}")
    print(f"   Ping retries/delay       : {mysql_ping_retries}/{mysql_ping_delay}")

    return {
        "mysql_port": mysql_port,
        "mysql_vendor": mysql_vendor,
        "mysql_root_password": mysql_root_password,
        "galera_cluster": is_galera,
        "wait_for_mysql_timeout": wait_timeout,
        "mysql_ping_retries": mysql_ping_retries,
        "mysql_ping_delay": mysql_ping_delay,
        "wsrep_synced_retries": max(3, _coerce_int(metadata.get("wsrep_synced_retries"), default_retries)),
        "wsrep_synced_delay": max(2, _coerce_int(metadata.get("wsrep_synced_delay"), default_delay)),
    }


def _coerce_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _coerce_int(value: Any, default: int) -> int:
    try:
        coerced = int(value)
        return coerced
    except (TypeError, ValueError):
        return default


def _resolve_cluster_ssh_config_from_jobs(db: Session, cluster: Cluster) -> Dict[str, Any]:
    # 1) Prefer SSH data persisted directly on cluster labels.
    if isinstance(cluster.labels, dict):
        label_ssh = cluster.labels.get("ssh_config")
        if isinstance(label_ssh, dict) and label_ssh:
            return label_ssh

        candidate = {
            "user": cluster.labels.get("ssh_user"),
            "password": cluster.labels.get("ssh_password"),
            "key_path": cluster.labels.get("ssh_key_path"),
            "port": cluster.labels.get("ssh_port"),
            "sudo_password": cluster.labels.get("sudo_password"),
        }
        candidate = {k: v for k, v in candidate.items() if v is not None and v != ""}
        if "port" in candidate:
            try:
                candidate["port"] = int(candidate["port"])
            except (TypeError, ValueError):
                candidate.pop("port", None)
        if candidate:
            return candidate

    # 2) Fallback to latest known provision jobs across engines.
    latest_provision: Optional[Job] = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster.id,
            Job.type.in_([
                "provision_cluster",
                "provision_redis_cluster",
                "provision_mongodb_replicaset",
                "provision_mongodb_shard",
                "import_cluster",
            ]),
        )
        .order_by(Job.started_at.desc())
        .first()
    )
    if latest_provision and isinstance(latest_provision.payload, dict):
        payload = latest_provision.payload
        ssh_config = payload.get("ssh_config")
        if isinstance(ssh_config, dict) and ssh_config:
            return ssh_config

        # Some payloads persist ssh fields at root level.
        root_level_config = {
            "user": payload.get("sshUser") or payload.get("ssh_user"),
            "key_path": payload.get("sshKeyPath") or payload.get("ssh_key_path"),
            "password": payload.get("sshPassword") or payload.get("ssh_password"),
            "port": payload.get("sshPort") or payload.get("ssh_port"),
            "sudo_password": payload.get("sudoPassword") or payload.get("sudo_password"),
        }
        root_level_config = {k: v for k, v in root_level_config.items() if v is not None and v != ""}
        if "port" in root_level_config:
            try:
                root_level_config["port"] = int(root_level_config["port"])
            except (TypeError, ValueError):
                root_level_config.pop("port", None)
        if root_level_config:
            return root_level_config

    raise ValueError("SSH configuration for this cluster could not be located.")


def _resolve_ssh_config(metadata: Dict[str, any]) -> Dict[str, any]:
    ssh_config = metadata.get("ssh_config") if isinstance(metadata, dict) else None
    if ssh_config and isinstance(ssh_config, dict):
        return ssh_config
    raise ValueError("SSH configuration missing for node action task.")


def _refresh_prom_sd(cluster: Cluster, db: Session, base_dir: str, removed_node_id: Optional[str] = None) -> None:
    remaining_nodes: List[Node] = (
        db.query(Node).filter(Node.cluster_id == cluster.id).all()
    )
    targets: List[str] = []
    target_labels: Dict[str, Dict[str, str]] = {}

    default_exporter_port = DEFAULT_EXPORTER_PORT
    labels = _ensure_dict(cluster.labels)
    if labels.get("postgres_exporter_port"):
        try:
            default_exporter_port = int(labels.get("postgres_exporter_port"))
        except (TypeError, ValueError):
            pass

    for node in remaining_nodes:
        port = _determine_exporter_port(node, default_exporter_port)
        target = f"{node.ip}:{port}"
        targets.append(target)
        target_labels[target] = {"role": _determine_node_role(node)}

    prom_sd = PromSDSync(base_dir=base_dir)
    prom_sd.write_targets(
        job_name=f"cluster_{cluster.id}",
        targets=targets,
        labels={
            "cluster_id": str(cluster.id),
            "cluster_name": cluster.name,
            "engine": cluster.engine,
        },
        target_labels=target_labels,
    )


def _perform_remove_node(
    db: Session,
    job: Job,
    cluster: Cluster,
    node: Node,
    metadata: Dict[str, Any],
    job_id: str,
) -> str:
    node_role_lower = (node.role or "").lower()
    is_pgbouncer = node_role_lower == "pgbouncer"
    is_haproxy = node_role_lower in ("haproxy", "load_balancer")
    
    if is_pgbouncer:
        print("\n🗑️  Executing PgBouncer node removal workflow...")
    elif is_haproxy:
        print("\n🗑️  Executing HAProxy node removal workflow...")
    else:
        print("\n🗑️  Executing replica decommission workflow...")
    
    ssh_config = _resolve_ssh_config(metadata)
    print(f"🔐 SSH configuration resolved for user: {ssh_config.get('user')}")

    major_version = _extract_major_version(cluster.version)
    node_labels = _ensure_dict(node.labels)
    postgresql_port = int(
        metadata.get("node_port")
        or node_labels.get("server_port")
        or node_labels.get("port")
        or 5432
    )
    data_directory = _determine_postgres_data_dir(node, major_version, postgresql_port)
    patroni_config_path = node_labels.get("patroni_config_path") or f"/etc/patroni/patroni-{postgresql_port}.yml"

    print("\n📦 Removal parameters:")
    if not is_pgbouncer and not is_haproxy:
        print(f"   PostgreSQL major version : {major_version}")
        print(f"   PostgreSQL port          : {postgresql_port}")
        print(f"   Data directory           : {data_directory}")
        print(f"   Patroni config           : {patroni_config_path}")
    else:
        print(f"   Node role                : {node_role_lower}")
        print(f"   Node IP                  : {node.ip}")
        print(f"   Node hostname            : {node.hostname or 'N/A'}")

    cluster_labels = _ensure_dict(cluster.labels)
    node_role_lower = (node.role or "").lower()
    is_pgbouncer = node_role_lower == "pgbouncer"
    is_haproxy = node_role_lower in ("haproxy", "load_balancer")
    
    # Build node_role_map for cleanup_cluster role
    node_role_map = {}
    if node.ip:
        node_role_map[node.ip] = node_role_lower
    
    cleanup_vars = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "cluster_scope": cluster_labels.get("scope") or cluster.name,
        "engine": cluster.engine,
        "version": cluster.version,
        "postgresql_version": major_version,
        "postgresql_port": postgresql_port,
        "data_directory": data_directory,
        "patroni_config_path": patroni_config_path,
        "cleanup_etcd": False,
        "backup_before_delete": False,
        "ssh_config": ssh_config,
        "node_exporter_binary_path": metadata.get("node_exporter_binary_path"),
        "postgres_exporter_binary_path": metadata.get("postgres_exporter_binary_path"),
        "node_role_map": node_role_map,  # Pass role mapping for conditional cleanup
    }

    ans = AnsibleRunner(inventory=[node.ip])
    if is_pgbouncer:
        print("\n🚀 Executing cleanup playbook on PgBouncer node...")
    elif is_haproxy:
        print("\n🚀 Executing cleanup playbook on HAProxy node...")
    else:
        print("\n🚀 Executing cleanup playbook on replica node...")
    result = ans.configure(
        roles=["cleanup_cluster"],
        vars=cleanup_vars,
    )

    if not result.get("configured", False):
        error_msg = result.get("error", "Cleanup role execution failed")
        print(f"\n❌ Cleanup role failed: {error_msg}")
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id

    print("\n✅ Cleanup role completed successfully. Removing node from metadata store...")

    removed_node_uuid = str(node.id) if node.id else None
    node_ip_snapshot = (node.ip or "").strip()
    node_role_lower = (node.role or "").lower()
    is_pgbouncer = node_role_lower == "pgbouncer"
    is_haproxy = node_role_lower in ("haproxy", "load_balancer")
    is_external_node = node.id is None  # External nodes don't have database ID
    cluster_read_only = cluster.endpoints.get("read_only") if isinstance(cluster.endpoints, dict) else None

    # Only delete from database if it's not an external node
    if not is_external_node:
        db.delete(node)
        db.flush()
        db.expire(cluster, ["nodes"])
        db.refresh(cluster)
    else:
        # For external nodes, just refresh cluster to get latest state
        db.refresh(cluster)

    # Update cluster endpoints based on node type
    if isinstance(cluster.endpoints, dict):
        # For PostgreSQL replica nodes, update read_only endpoints
        if not is_pgbouncer and not is_haproxy:
            read_only = cluster.endpoints.get("read_only")
            if isinstance(read_only, list):
                cluster.endpoints["read_only"] = [ep for ep in read_only if node_ip_snapshot not in ep]
            elif isinstance(read_only, str) and node_ip_snapshot and node_ip_snapshot in read_only:
                cluster.endpoints["read_only"] = ""
            elif isinstance(cluster_read_only, list) and not read_only:
                cluster.endpoints["read_only"] = [
                    ep for ep in cluster_read_only if node_ip_snapshot not in ep
                ]
        
        # For PgBouncer nodes, remove pgbouncer endpoint
        if is_pgbouncer:
            if "pgbouncer" in cluster.endpoints:
                pgbouncer_endpoint = cluster.endpoints.get("pgbouncer") or cluster.endpoints.get("pooler")
                if pgbouncer_endpoint and node_ip_snapshot in pgbouncer_endpoint:
                    cluster.endpoints.pop("pgbouncer", None)
                    cluster.endpoints.pop("pooler", None)
        
        # For HAProxy nodes, remove load_balancer endpoints
        if is_haproxy:
            for key in ["load_balancer", "internal_lb", "external_lb", "load_balancer_hostname"]:
                if key in cluster.endpoints:
                    lb_endpoint = cluster.endpoints.get(key)
                    if lb_endpoint and node_ip_snapshot in lb_endpoint:
                        cluster.endpoints.pop(key, None)
        
        flag_modified(cluster, "endpoints")
        
        # Update cluster labels to remove PgBouncer or HAProxy info
        if isinstance(cluster.labels, dict):
            if is_pgbouncer and "pgbouncer" in cluster.labels:
                pgbouncer_info = cluster.labels.get("pgbouncer")
                if isinstance(pgbouncer_info, dict):
                    pgbouncer_node_ip = pgbouncer_info.get("node_ip")
                    if pgbouncer_node_ip == node_ip_snapshot:
                        cluster.labels.pop("pgbouncer", None)
                        flag_modified(cluster, "labels")
            
            if is_haproxy and "load_balancer" in cluster.labels:
                lb_info = cluster.labels.get("load_balancer")
                if isinstance(lb_info, dict):
                    lb_node_ip = lb_info.get("node_ip")
                    if lb_node_ip == node_ip_snapshot:
                        cluster.labels.pop("load_balancer", None)
                        flag_modified(cluster, "labels")

    cluster.status = "ready"
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    db.commit()

    print("\n🔄 Updating Prometheus service discovery targets...")
    try:
        prom_sd_dir = default_prom_sd_dir()
        _refresh_prom_sd(cluster, db, prom_sd_dir, removed_node_id=removed_node_uuid)
        print("✅ Prometheus service discovery refreshed.")
    except Exception as exc:
        print(f"⚠️  Failed to refresh Prometheus SD: {exc}")

    print("\n✅✅✅ NODE REMOVAL COMPLETED SUCCESSFULLY ✅✅✅")
    return job.id


def _perform_start_node(
    db: Session,
    job: Job,
    cluster: Cluster,
    node: Node,
    metadata: Dict[str, Any],
    job_id: str,
    original_status: str,
) -> str:
    """Start a stopped node"""
    print("\n▶️  Executing node start workflow...")
    ssh_config = _resolve_ssh_config(metadata)
    print(f"🔐 SSH configuration resolved for user: {ssh_config.get('user')}")

    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = (
        engine_lower in ("mysql", "mariadb", "percona")
        or "mariadb" in engine_lower
        or "percona" in engine_lower
        or engine_lower.startswith("mysql")
    )
    is_redis = engine_lower in ("redis", "valkey") or engine_lower.startswith("redis")

    major_version = _extract_major_version(cluster.version)
    node_labels = _ensure_dict(node.labels)
    start_exporters = _coerce_bool(metadata.get("start_exporters"), True)
    start_node_exporter = _coerce_bool(metadata.get("start_node_exporter"), False)

    engine_value = cluster.engine or "postgresql"
    _clabels = cluster.labels if isinstance(cluster.labels, dict) else {}
    start_vars: Dict[str, Any] = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "engine": engine_value,
        "topology": getattr(cluster, "topology", None) or "",
        "ha_mode": str(_clabels.get("ha_mode") or getattr(cluster, "topology", None) or ""),
        "ansible_role": str(_clabels.get("ansible_role") or ""),
        "ssh_config": ssh_config,
        "start_exporters": start_exporters,
        "start_node_exporter": start_node_exporter,
    }

    if is_postgres:
        postgresql_port = int(
            metadata.get("node_port")
            or node_labels.get("server_port")
            or node_labels.get("port")
            or 5432
        )
        data_directory = _determine_postgres_data_dir(node, major_version, postgresql_port)
        patroni_config_path = (
            node_labels.get("patroni_config_path") or f"/etc/patroni/patroni-{postgresql_port}.yml"
        )
        wait_timeout = max(60, _coerce_int(metadata.get("wait_for_postgres_timeout"), 180))
        pg_isready_retries = max(3, _coerce_int(metadata.get("pg_isready_retries"), 6))
        pg_isready_delay = max(2, _coerce_int(metadata.get("pg_isready_delay"), 5))

        print("\n📦 PostgreSQL start parameters:")
        print(f"   PostgreSQL major version : {major_version}")
        print(f"   PostgreSQL port          : {postgresql_port}")
        print(f"   Patroni config           : {patroni_config_path}")
        print(f"   Start exporters          : {start_exporters}")
        print(f"   Start node exporter      : {start_node_exporter}")
        print(f"   Wait timeout (seconds)   : {wait_timeout}")

        start_vars.update(
            {
                "postgresql_version": major_version,
                "postgresql_port": postgresql_port,
                "data_directory": data_directory,
                "patroni_config_path": patroni_config_path,
                "wait_for_postgres_timeout": wait_timeout,
                "pg_isready_retries": pg_isready_retries,
                "pg_isready_delay": pg_isready_delay,
            }
        )
    elif is_mysql:
        start_vars.update(_mysql_action_vars(cluster, node, metadata, action="start"))
    elif is_redis:
        redis_port = int(
            metadata.get("node_port")
            or node_labels.get("server_port")
            or node_labels.get("port")
            or node_labels.get("redis_port")
            or 6379
        )
        start_vars.update(
            {
                "redis_port": redis_port,
                "redis_password": node_labels.get("redis_password")
                or node_labels.get("password")
                or "",
            }
        )

    try:
        write_node_maintenance_metric(
            cluster_id=str(cluster.id),
            cluster_name=cluster.name,
            node_id=str(node.id),
            node_ip=node.ip,
            node_hostname=node.hostname,
            action="start_node",
            active=True,
        )
    except Exception as metric_exc:
        print(f"⚠️  Failed to set maintenance metric (activate): {metric_exc}")

    service_name = (
        "Patroni/PostgreSQL"
        if is_postgres
        else "MySQL/Galera"
        if is_mysql
        else "Redis"
        if is_redis
        else "Database"
    )
    ans = AnsibleRunner(inventory=[node.ip])
    print(f"\n🚀 Starting {service_name} services...")
    try:
        result = ans.configure(
            roles=["start_node"],
            vars=start_vars,
        )

        if not result.get("configured", False):
            error_msg = result.get("error", "Start role execution failed")
            print(f"\n❌ Start role failed: {error_msg}")
            cluster.status = original_status
            job.status = "failed"
            job.error_message = error_msg
            job.completed_at = datetime.utcnow()
            db.commit()
            return job.id

        print("\n✅ Start role completed successfully. Validating cluster state...")

        # Update node state to 'operational' after successful start
        # Note: Node model uses 'state' field, not 'status'
        print(f"\n🔄 Updating node state to 'operational'...")
        # Refresh node from database to ensure we have the latest state
        db.refresh(node)
        node.state = "operational"
        node.updated_at = datetime.utcnow()
        db.commit()
        # Refresh again to verify the update
        db.refresh(node)
        print(f"   ✅ Node {node.ip or node.hostname} state updated to: {node.state}")

        _resolve_node_offline_alert(db, cluster, node)

        cluster.status = original_status
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()

        print("\n✅✅✅ NODE START COMPLETED SUCCESSFULLY ✅✅✅")
        return job.id
    finally:
        try:
            write_node_maintenance_metric(
                cluster_id=str(cluster.id),
                cluster_name=cluster.name,
                node_id=str(node.id),
                node_ip=node.ip,
                node_hostname=node.hostname,
                action="start_node",
                active=False,
            )
        except Exception as metric_exc:
            print(f"⚠️  Failed to set maintenance metric (deactivate): {metric_exc}")


def _perform_stop_node(
    db: Session,
    job: Job,
    cluster: Cluster,
    node: Node,
    metadata: Dict[str, Any],
    job_id: str,
    original_status: str,
) -> str:
    """Stop a running node"""
    print("\n⏹️  Executing node stop workflow...")
    ssh_config = _resolve_ssh_config(metadata)
    print(f"🔐 SSH configuration resolved for user: {ssh_config.get('user')}")

    # Detect engine
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_redis = engine_lower in ("redis", "valkey")

    print(f"\n📦 Engine detection:")
    print(f"   Engine: {cluster.engine}")
    print(f"   Is PostgreSQL: {is_postgres}")
    print(f"   Is MySQL: {is_mysql}")
    print(f"   Is Redis: {is_redis}")

    major_version = _extract_major_version(cluster.version)
    node_labels = _ensure_dict(node.labels)
    stop_exporters = _coerce_bool(metadata.get("stop_exporters"), False)
    stop_node_exporter = _coerce_bool(metadata.get("stop_node_exporter"), False)

    # Build stop_vars based on engine
    # Ensure engine is always a string, never None
    engine_value = cluster.engine or "postgresql"
    _clabels = cluster.labels if isinstance(cluster.labels, dict) else {}
    stop_vars = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "engine": engine_value,
        "topology": getattr(cluster, "topology", None) or "",
        "ha_mode": str(_clabels.get("ha_mode") or getattr(cluster, "topology", None) or ""),
        "ansible_role": str(_clabels.get("ansible_role") or ""),
        "ssh_config": ssh_config,
        "stop_exporters": stop_exporters,
        "stop_node_exporter": stop_node_exporter,
    }

    if is_postgres:
        postgresql_port = int(
            metadata.get("node_port")
            or node_labels.get("server_port")
            or node_labels.get("port")
            or 5432
        )
        data_directory = _determine_postgres_data_dir(node, major_version, postgresql_port)
        patroni_config_path = node_labels.get("patroni_config_path") or f"/etc/patroni/patroni-{postgresql_port}.yml"

        print("\n📦 PostgreSQL stop parameters:")
        print(f"   PostgreSQL major version : {major_version}")
        print(f"   PostgreSQL port          : {postgresql_port}")
        print(f"   Patroni config           : {patroni_config_path}")
        print(f"   Stop exporters           : {stop_exporters}")

        stop_vars.update({
            "postgresql_version": major_version,
            "postgresql_port": postgresql_port,
            "data_directory": data_directory,
            "patroni_config_path": patroni_config_path,
        })

    elif is_mysql:
        print(f"   Stop exporters           : {stop_exporters}")
        stop_vars.update(_mysql_action_vars(cluster, node, metadata, action="stop"))

    elif is_redis:
        redis_port = int(
            metadata.get("node_port")
            or node_labels.get("server_port")
            or node_labels.get("port")
            or node_labels.get("redis_port")
            or 6379
        )

        print("\n📦 Redis stop parameters:")
        print(f"   Redis port               : {redis_port}")
        print(f"   Stop exporters           : {stop_exporters}")

        stop_vars.update({
            "redis_port": redis_port,
        })

    try:
        write_node_maintenance_metric(
            cluster_id=str(cluster.id),
            cluster_name=cluster.name,
            node_id=str(node.id),
            node_ip=node.ip,
            node_hostname=node.hostname,
            action="stop_node",
            active=True,
        )
    except Exception as metric_exc:
        print(f"⚠️  Failed to set maintenance metric (activate): {metric_exc}")

    ans = AnsibleRunner(inventory=[node.ip])
    service_name = "Patroni/PostgreSQL" if is_postgres else "MySQL" if is_mysql else "Redis" if is_redis else "Database"
    print(f"\n🚀 Stopping {service_name} services...")
    try:
        result = ans.configure(
            roles=["stop_node"],
            vars=stop_vars,
        )

        if not result.get("configured", False):
            error_msg = result.get("error", "Stop role execution failed")
            print(f"\n❌ Stop role failed: {error_msg}")
            cluster.status = original_status
            job.status = "failed"
            job.error_message = error_msg
            job.completed_at = datetime.utcnow()
            db.commit()
            return job.id

        print("\n✅ Stop role completed successfully.")

        # Update node state to 'offline' after successful stop
        # Note: Node model uses 'state' field, not 'status'
        print(f"\n🔄 Updating node state to 'offline'...")
        # Refresh node from database to ensure we have the latest state
        db.refresh(node)
        node.state = "offline"
        node.updated_at = datetime.utcnow()
        db.commit()
        # Refresh again to verify the update
        db.refresh(node)
        print(f"   ✅ Node {node.ip or node.hostname} state updated to: {node.state}")

        _fire_node_offline_alert(db, cluster, node)

        cluster.status = original_status
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()

        print("\n✅✅✅ NODE STOP COMPLETED SUCCESSFULLY ✅✅✅")
        return job.id
    finally:
        try:
            write_node_maintenance_metric(
                cluster_id=str(cluster.id),
                cluster_name=cluster.name,
                node_id=str(node.id),
                node_ip=node.ip,
                node_hostname=node.hostname,
                action="stop_node",
                active=False,
            )
        except Exception as metric_exc:
            print(f"⚠️  Failed to set maintenance metric (deactivate): {metric_exc}")


def _perform_restart_node(
    db: Session,
    job: Job,
    cluster: Cluster,
    node: Node,
    metadata: Dict[str, Any],
    job_id: str,
    original_status: str,
) -> str:
    print("\n🔁 Executing service restart workflow...")
    ssh_config = _resolve_ssh_config(metadata)
    print(f"🔐 SSH configuration resolved for user: {ssh_config.get('user')}")

    # Detect engine
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_redis = engine_lower in ("redis", "valkey")

    print(f"\n📦 Engine detection:")
    print(f"   Engine: {cluster.engine}")
    print(f"   Is PostgreSQL: {is_postgres}")
    print(f"   Is MySQL: {is_mysql}")
    print(f"   Is Redis: {is_redis}")

    major_version = _extract_major_version(cluster.version)
    node_labels = _ensure_dict(node.labels)
    restart_exporters = _coerce_bool(metadata.get("restart_exporters"), True)
    restart_node_exporter = _coerce_bool(metadata.get("restart_node_exporter"), False)

    # Build restart_vars based on engine
    # Ensure engine is always a string, never None
    engine_value = cluster.engine or "postgresql"
    _clabels = cluster.labels if isinstance(cluster.labels, dict) else {}
    restart_vars = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "engine": engine_value,
        "topology": getattr(cluster, "topology", None) or "",
        "ha_mode": str(_clabels.get("ha_mode") or getattr(cluster, "topology", None) or ""),
        "ansible_role": str(_clabels.get("ansible_role") or ""),
        "ssh_config": ssh_config,
        "restart_exporters": restart_exporters,
        "restart_node_exporter": restart_node_exporter,
    }

    if is_postgres:
        postgresql_port = int(
            metadata.get("node_port")
            or node_labels.get("server_port")
            or node_labels.get("port")
            or 5432
        )
        data_directory = _determine_postgres_data_dir(node, major_version, postgresql_port)
        patroni_config_path = node_labels.get("patroni_config_path") or f"/etc/patroni/patroni-{postgresql_port}.yml"
        wait_timeout = max(60, _coerce_int(metadata.get("wait_for_postgres_timeout"), 180))
        pg_isready_retries = max(3, _coerce_int(metadata.get("pg_isready_retries"), 6))
        pg_isready_delay = max(2, _coerce_int(metadata.get("pg_isready_delay"), 5))

        print("\n📦 PostgreSQL restart parameters:")
        print(f"   PostgreSQL major version : {major_version}")
        print(f"   PostgreSQL port          : {postgresql_port}")
        print(f"   Patroni config           : {patroni_config_path}")
        print(f"   Restart exporters        : {restart_exporters}")
        print(f"   Restart node exporter    : {restart_node_exporter}")
        print(f"   Wait timeout (seconds)   : {wait_timeout}")

        restart_vars.update({
            "postgresql_version": major_version,
            "postgresql_port": postgresql_port,
            "data_directory": data_directory,
            "patroni_config_path": patroni_config_path,
            "wait_for_postgres_timeout": wait_timeout,
            "pg_isready_retries": pg_isready_retries,
            "pg_isready_delay": pg_isready_delay,
        })

    elif is_mysql:
        print(f"   Restart exporters        : {restart_exporters}")
        print(f"   Restart node exporter    : {restart_node_exporter}")
        restart_vars.update(_mysql_action_vars(cluster, node, metadata, action="restart"))

    elif is_redis:
        redis_port = int(
            metadata.get("node_port")
            or node_labels.get("server_port")
            or node_labels.get("port")
            or node_labels.get("redis_port")
            or 6379
        )
        redis_password = node_labels.get("redis_password") or node_labels.get("password") or ""
        wait_timeout = max(60, _coerce_int(metadata.get("wait_for_redis_timeout"), 180))
        redis_ping_retries = max(3, _coerce_int(metadata.get("redis_ping_retries"), 6))
        redis_ping_delay = max(2, _coerce_int(metadata.get("redis_ping_delay"), 5))

        print("\n📦 Redis restart parameters:")
        print(f"   Redis port               : {redis_port}")
        print(f"   Restart exporters        : {restart_exporters}")
        print(f"   Restart node exporter    : {restart_node_exporter}")
        print(f"   Wait timeout (seconds)   : {wait_timeout}")

        restart_vars.update({
            "redis_port": redis_port,
            "redis_password": redis_password,
            "wait_for_redis_timeout": wait_timeout,
            "redis_ping_retries": redis_ping_retries,
            "redis_ping_delay": redis_ping_delay,
        })

    try:
        write_node_maintenance_metric(
            cluster_id=str(cluster.id),
            cluster_name=cluster.name,
            node_id=str(node.id),
            node_ip=node.ip,
            node_hostname=node.hostname,
            action="restart_node",
            active=True,
        )
    except Exception as metric_exc:
        print(f"⚠️  Failed to set maintenance metric (activate): {metric_exc}")

    ans = AnsibleRunner(inventory=[node.ip])
    service_name = "Patroni/PostgreSQL" if is_postgres else "MySQL" if is_mysql else "Redis" if is_redis else "Database"
    print(f"\n🚀 Restarting {service_name} services...")
    try:
        result = ans.configure(
            roles=["restart_node"],
            vars=restart_vars,
        )

        if not result.get("configured", False):
            error_msg = result.get("error", "Restart role execution failed")
            print(f"\n❌ Restart role failed: {error_msg}")
            cluster.status = original_status
            job.status = "failed"
            job.error_message = error_msg
            job.completed_at = datetime.utcnow()
            db.commit()
            return job.id

        print("\n✅ Restart role completed successfully. Validating cluster state...")

        cluster.status = original_status
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()

        print("\n✅✅✅ NODE RESTART COMPLETED SUCCESSFULLY ✅✅✅")
        return job.id
    finally:
        try:
            write_node_maintenance_metric(
                cluster_id=str(cluster.id),
                cluster_name=cluster.name,
                node_id=str(node.id),
                node_ip=node.ip,
                node_hostname=node.hostname,
                action="restart_node",
                active=False,
            )
        except Exception as metric_exc:
            print(f"⚠️  Failed to set maintenance metric (deactivate): {metric_exc}")


def _perform_reboot_host(
    db: Session,
    job: Job,
    cluster: Cluster,
    node: Node,
    metadata: Dict[str, Any],
    job_id: str,
    original_status: str,
) -> str:
    print("\n🔄 Executing host reboot workflow...")
    ssh_config = _resolve_ssh_config(metadata)
    print(f"🔐 SSH configuration resolved for user: {ssh_config.get('user')}")

    reboot_timeout = max(300, _coerce_int(metadata.get("reboot_timeout"), 600))  # Default 10 minutes
    wait_for_postgres_after_reboot = _coerce_bool(metadata.get("wait_for_postgres_after_reboot"), True)
    
    major_version = _extract_major_version(cluster.version)
    node_labels = _ensure_dict(node.labels)
    postgresql_port = int(
        metadata.get("node_port")
        or node_labels.get("server_port")
        or node_labels.get("port")
        or 5432
    )
    
    print("\n📦 Reboot parameters:")
    print(f"   Target host              : {node.ip or node.hostname}")
    print(f"   Reboot timeout (seconds) : {reboot_timeout}")
    print(f"   Wait for PostgreSQL      : {wait_for_postgres_after_reboot}")
    if wait_for_postgres_after_reboot:
        print(f"   PostgreSQL port          : {postgresql_port}")
    
    # Check if this is a PostgreSQL cluster with Patroni HA
    is_postgres_patroni = (
        "postgres" in (cluster.engine or "").lower() and
        cluster.status not in ("deleting", "deleted")
    )
    
    # Check if node is primary and needs failover before reboot
    node_role = _determine_node_role(node)
    is_primary = node_role == "primary"
    
    print(f"\n🔍 Node role check:")
    print(f"   Database role: {node.role}")
    print(f"   Determined role: {node_role}")
    print(f"   Is primary: {is_primary}")
    print(f"   Is PostgreSQL Patroni: {is_postgres_patroni}")
    
    if is_postgres_patroni and is_primary:
        print("\n⚠️  WARNING: Target node is a PRIMARY node in a PostgreSQL Patroni cluster.")
        print("   Performing failover to a replica before reboot to ensure high availability...")
        
        # Get all nodes to find replicas
        from sqlalchemy.orm import selectinload
        all_nodes = db.query(Node).options(selectinload(Node.cluster)).filter(
            Node.cluster_id == cluster.id
        ).all()
        
        # Find available replicas
        replicas = [n for n in all_nodes if _determine_node_role(n) == "replica" and n.id != node.id]
        
        if not replicas:
            print("\n❌ ERROR: No replica nodes available for failover!")
            print("   Cannot reboot primary node without available replicas.")
            cluster.status = original_status
            job.status = "failed"
            job.error_message = "Cannot reboot primary node: No replica nodes available for failover"
            job.completed_at = datetime.utcnow()
            db.commit()
            return job.id
        
        # Select best replica (prefer first available)
        target_replica = replicas[0]
        print(f"   Selected replica for failover: {target_replica.ip or target_replica.hostname} ({target_replica.id})")
        
        # Trigger failover before reboot
        try:
            from ..tasks.failover import (
                _get_cluster_members,
                _call_patroni_api,
                _get_patroni_rest_port,
                _find_primary_node,
                _wait_for_role_change,
            )
            
            # IMPORTANT: Use replica node (not primary) to call Patroni API
            # Primary node might be unreachable during failover
            api_node = target_replica
            if not (api_node.ip or api_node.hostname):
                # Fallback to any other node (not the one being rebooted)
                api_node = next((n for n in all_nodes if n.id != node.id), node)
            
            print(f"   Using API node for Patroni calls: {api_node.ip or api_node.hostname}")
            
            # Get current cluster status
            try:
                members = _get_cluster_members(api_node)
                current_primary = next((m for m in members if m.get("role", "").lower() in ("leader", "primary")), None)
                
                if current_primary:
                    primary_name = current_primary.get("name")
                    print(f"   Current primary in Patroni: {primary_name}")
                    
                    # Find replica in Patroni members
                    replica_member = None
                    for member in members:
                        member_role = member.get("role", "").lower()
                        member_name = member.get("name", "")
                        member_host = member.get("host", "")
                        
                        # Match by IP or hostname
                        if member_role in ("replica", "standby", "secondary", "follower"):
                            # Extract IP from host if needed
                            member_ip = member_host.split(":")[0] if ":" in member_host else member_host
                            
                            if (target_replica.ip and member_ip == target_replica.ip) or \
                               (target_replica.hostname and target_replica.hostname in member_name):
                                replica_member = member
                                break
                    
                    if replica_member:
                        replica_name = replica_member.get("name")
                        print(f"   Initiating failover to replica: {replica_name}")
                        
                        # Prepare failover request
                        failover_data = {
                            "leader": primary_name,
                            "candidate": replica_name,
                        }
                        
                        # Call Patroni failover API
                        try:
                            failover_response = _call_patroni_api(api_node, "/failover", method="POST", data=failover_data)
                            print(f"   ✅ Failover initiated successfully: {failover_response}")
                            
                            # Wait for failover to complete with proper verification
                            import time
                            print("   Waiting for failover to complete (up to 60 seconds)...")
                            
                            # Wait and verify failover with retries
                            failover_success = False
                            for attempt in range(12):  # 12 attempts * 5 seconds = 60 seconds max
                                time.sleep(5)
                                try:
                                    updated_members = _get_cluster_members(api_node)
                                    new_primary = next((m for m in updated_members if m.get("role", "").lower() in ("leader", "primary")), None)
                                    
                                    if new_primary:
                                        new_primary_name = new_primary.get("name")
                                        # Check if replica became primary
                                        if new_primary_name == replica_name:
                                            print(f"   ✅ Failover completed! New primary: {replica_name}")
                                            failover_success = True
                                            
                                            # Update node roles in database
                                            for n in all_nodes:
                                                if str(n.id) == str(target_replica.id):
                                                    n.role = "primary"
                                                    print(f"   ✅ Updated node {n.ip or n.hostname} role to primary in database")
                                                elif str(n.id) == str(node.id):
                                                    n.role = "replica"
                                                    print(f"   ✅ Updated node {node.ip or node.hostname} role to replica in database")
                                            db.commit()
                                            break
                                        else:
                                            print(f"   ⏳ Attempt {attempt + 1}/12: Primary is still {new_primary_name}, waiting...")
                                    else:
                                        print(f"   ⏳ Attempt {attempt + 1}/12: No primary found yet, waiting...")
                                except Exception as verify_exc:
                                    print(f"   ⏳ Attempt {attempt + 1}/12: Error verifying failover: {verify_exc}, retrying...")
                            
                            if not failover_success:
                                print(f"   ⚠️  WARNING: Could not verify failover completion after 60 seconds.")
                                print(f"   ⚠️  Proceeding with reboot. Patroni should handle automatic failover when primary goes down.")
                            else:
                                print(f"   ✅ Failover verified successfully. Safe to proceed with reboot.")
                        except Exception as failover_exc:
                            print(f"   ⚠️  Failed to trigger failover: {failover_exc}")
                            print("   ⚠️  Proceeding with reboot anyway. Patroni should handle automatic failover.")
                    else:
                        print(f"   ⚠️  Could not find replica in Patroni members. Proceeding with reboot.")
                else:
                    print(f"   ⚠️  Could not determine current primary from Patroni. Proceeding with reboot.")
            except Exception as status_exc:
                print(f"   ⚠️  Could not get cluster status from Patroni: {status_exc}")
                print("   ⚠️  Proceeding with reboot. Patroni should handle automatic failover when primary goes down.")
        except Exception as failover_prep_exc:
            print(f"   ⚠️  Error preparing failover: {failover_prep_exc}")
            print("   ⚠️  Proceeding with reboot. Patroni should handle automatic failover when primary goes down.")

    try:
        write_node_maintenance_metric(
            cluster_id=str(cluster.id),
            cluster_name=cluster.name,
            node_id=str(node.id),
            node_ip=node.ip,
            node_hostname=node.hostname,
            action="reboot_host",
            active=True,
        )
    except Exception as metric_exc:
        print(f"⚠️  Failed to set maintenance metric (activate): {metric_exc}")

    reboot_vars = {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "engine": cluster.engine,
        "ssh_config": ssh_config,
        "reboot_timeout": reboot_timeout,
        "wait_for_postgres_after_reboot": wait_for_postgres_after_reboot,
        "postgresql_version": major_version,
        "postgresql_port": postgresql_port if wait_for_postgres_after_reboot else None,
    }

    ans = AnsibleRunner(inventory=[node.ip])
    print("\n🚀 Rebooting host...")
    try:
        result = ans.configure(
            roles=["reboot_host"],
            vars=reboot_vars,
        )

        if not result.get("configured", False):
            error_msg = result.get("error", "Reboot role execution failed")
            print(f"\n❌ Reboot role failed: {error_msg}")
            cluster.status = original_status
            job.status = "failed"
            job.error_message = error_msg
            job.completed_at = datetime.utcnow()
            db.commit()
            return job.id

        print("\n✅ Reboot role completed successfully.")
        
        # After reboot, verify and update node roles if this was a primary node that was failed over
        if is_postgres_patroni and is_primary:
            print("\n🔍 Verifying cluster state after reboot...")
            try:
                from ..tasks.failover import _get_cluster_members
                from sqlalchemy.orm import selectinload
                
                # Get updated node list
                updated_nodes = db.query(Node).options(selectinload(Node.cluster)).filter(
                    Node.cluster_id == cluster.id
                ).all()
                
                # Use a replica node (not the rebooted node) to check Patroni status
                check_node = next((n for n in updated_nodes if _determine_node_role(n) == "replica" and n.id != node.id), None)
                if not check_node:
                    check_node = next((n for n in updated_nodes if n.id != node.id), None)
                
                if check_node:
                    try:
                        members = _get_cluster_members(check_node)
                        print(f"   Retrieved cluster members from Patroni via {check_node.ip or check_node.hostname}")
                        
                        # Update all node roles based on Patroni status
                        for member in members:
                            member_role = member.get("role", "").lower()
                            member_name = member.get("name", "")
                            member_host = member.get("host", "")
                            
                            # Map Patroni roles
                            if member_role in ("leader", "primary", "master"):
                                db_role = "primary"
                            elif member_role in ("replica", "standby", "secondary", "follower"):
                                db_role = "replica"
                            else:
                                continue
                            
                            # Extract IP from host if needed
                            member_ip = member_host.split(":")[0] if ":" in member_host else member_host
                            
                            # Find corresponding node in DB
                            for n in updated_nodes:
                                node_matched = False
                                if n.ip and member_ip == n.ip:
                                    node_matched = True
                                elif n.hostname and (n.hostname in member_name or member_name in n.hostname):
                                    node_matched = True
                                
                                if node_matched and n.role != db_role:
                                    old_role = n.role
                                    n.role = db_role
                                    print(f"   ✅ Updated node {n.ip or n.hostname} role: {old_role} → {db_role}")
                        
                        db.commit()
                        print("   ✅ Cluster roles synchronized with Patroni after reboot")
                    except Exception as verify_exc:
                        print(f"   ⚠️  Could not verify cluster state after reboot: {verify_exc}")
                else:
                    print("   ⚠️  No suitable node available to verify cluster state")
            except Exception as post_reboot_exc:
                print(f"   ⚠️  Error verifying cluster state after reboot: {post_reboot_exc}")

        cluster.status = original_status
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()

        print("\n✅✅✅ HOST REBOOT COMPLETED SUCCESSFULLY ✅✅✅")
        return job.id
    finally:
        try:
            write_node_maintenance_metric(
                cluster_id=str(cluster.id),
                cluster_name=cluster.name,
                node_id=str(node.id),
                node_ip=node.ip,
                node_hostname=node.hostname,
                action="reboot_host",
                active=False,
            )
        except Exception as metric_exc:
            print(f"⚠️  Failed to set maintenance metric (deactivate): {metric_exc}")


def _perform_schedule_maintenance(
    db: Session,
    job: Job,
    cluster: Cluster,
    node: Node,
    metadata: Dict[str, Any],
    job_id: str,
    original_status: str,
) -> str:
    """Schedule a maintenance window for a specific node."""
    print("\n📅 Executing schedule maintenance workflow...")
    
    # Get maintenance window details from metadata
    # Support both formats: window_start/window_end or scheduled_at (with default duration)
    window_start_str = metadata.get("window_start")
    window_end_str = metadata.get("window_end")
    scheduled_at_str = metadata.get("scheduled_at")
    duration_minutes = _coerce_int(metadata.get("duration_minutes"), 60)  # Default 1 hour
    description = metadata.get("description", f"Scheduled maintenance for node {node.ip or node.hostname}")
    
    # If scheduled_at is provided but window_start/window_end are not, create window from scheduled_at
    if scheduled_at_str and not window_start_str:
        try:
            from datetime import timedelta, timezone
            window_start = datetime.fromisoformat(scheduled_at_str.replace('Z', '+00:00'))
            window_end = window_start + timedelta(minutes=duration_minutes)
            window_start_str = window_start.isoformat()
            window_end_str = window_end.isoformat()
            print(f"   Using scheduled_at ({scheduled_at_str}) with default duration of {duration_minutes} minutes")
        except ValueError as e:
            error_msg = f"Invalid scheduled_at format: {e}"
            print(f"\n❌ {error_msg}")
            cluster.status = original_status
            job.status = "failed"
            job.error_message = error_msg
            job.completed_at = datetime.utcnow()
            db.commit()
            return job.id
    
    if not window_start_str or not window_end_str:
        error_msg = (
            "Maintenance window requires either:\n"
            "  - 'window_start' and 'window_end' in ISO format, OR\n"
            "  - 'scheduled_at' in ISO format (will create 1-hour window by default)"
        )
        print(f"\n❌ {error_msg}")
        cluster.status = original_status
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    
    try:
        # Parse datetime strings
        from datetime import timezone, timedelta
        window_start = datetime.fromisoformat(window_start_str.replace('Z', '+00:00'))
        window_end = datetime.fromisoformat(window_end_str.replace('Z', '+00:00'))
    except ValueError as e:
        error_msg = f"Invalid datetime format: {e}"
        print(f"\n❌ {error_msg}")
        cluster.status = original_status
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    
    if window_end <= window_start:
        error_msg = "Window end must be after window start"
        print(f"\n❌ {error_msg}")
        cluster.status = original_status
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.utcnow()
        db.commit()
        return job.id
    
    print(f"\n📦 Maintenance window details:")
    print(f"   Node: {node.ip or node.hostname} ({node.id})")
    print(f"   Window start: {window_start}")
    print(f"   Window end: {window_end}")
    print(f"   Description: {description}")
    print(f"   Duration: {(window_end - window_start).total_seconds() / 60:.1f} minutes")
    
    # Create a maintenance window job
    # This is a scheduling action, so we mark it as succeeded immediately
    # The actual maintenance will be handled by a separate scheduled job
    
    # Store maintenance window info in job payload
    job.payload = {
        "node_id": str(node.id),
        "node_ip": node.ip,
        "node_hostname": node.hostname,
        "window_start": window_start_str,
        "window_end": window_end_str,
        "description": description,
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
    }
    flag_modified(job, "payload")
    
    # Set job scheduled start time
    job.started_at = window_start
    
    # Keep job as 'queued' so it appears in scheduled maintenance list
    # The job will be executed when the scheduled time arrives
    cluster.status = original_status
    job.status = "queued"  # Keep as queued so it shows in scheduled maintenance
    # Don't set completed_at - this is a scheduled job, not a completed one
    db.commit()
    
    print("\n✅✅✅ MAINTENANCE WINDOW SCHEDULED SUCCESSFULLY ✅✅✅")
    print(f"   Maintenance window scheduled for {window_start} to {window_end}")
    print(f"   Job status: queued (will appear in scheduled maintenance list)")
    print(f"   Note: Actual maintenance operations should be scheduled separately.")
    
    return job.id


SUPPORTED_NODE_ACTIONS = {"remove_node", "restart_node", "start_node", "stop_node", "reboot_host", "schedule_maintenance"}


@celery_app.task(name="tasks.node_actions.process_node_action")
def process_node_action(job_id: str) -> str:
    db: Session = SessionLocal()
    log_file_path: Optional[str] = None
    action_key: Optional[str] = None

    try:
        job: Optional[Job] = db.query(Job).filter(Job.id == job_id).one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found in database")

        if not job.type or not job.type.startswith("node_action:"):
            raise ValueError(f"Job {job_id} is not a node action job")

        action_key = job.type.split(":", 1)[1]
        # Normalize action_key early for consistent comparison
        action_key_normalized_global = str(action_key).strip().lower() if action_key else ""
        print(f"[Node Action] action_key: '{action_key}', normalized: '{action_key_normalized_global}'")
        
        # Check if action is supported (case-insensitive)
        supported_actions_lower = {a.lower() for a in SUPPORTED_NODE_ACTIONS}
        is_supported = (
            action_key in SUPPORTED_NODE_ACTIONS or 
            action_key_normalized_global in supported_actions_lower
        )
        
        if not is_supported:
            job.status = "failed"
            job.error_message = f"Unsupported node action '{action_key}'. Supported actions: {sorted(SUPPORTED_NODE_ACTIONS)}"
            job.completed_at = datetime.utcnow()
            db.commit()
            raise ValueError(f"Unsupported node action '{action_key}'. Supported actions: {sorted(SUPPORTED_NODE_ACTIONS)}")
        
        # Normalize action_key to match SUPPORTED_NODE_ACTIONS (case-sensitive match)
        if action_key not in SUPPORTED_NODE_ACTIONS:
            # Find the correct case from SUPPORTED_NODE_ACTIONS
            for supported_action in SUPPORTED_NODE_ACTIONS:
                if supported_action.lower() == action_key_normalized_global:
                    action_key = supported_action
                    print(f"[Node Action] Normalized action_key to: '{action_key}'")
                    break

        from sqlalchemy.orm import selectinload
        cluster: Optional[Cluster] = db.query(Cluster).options(selectinload(Cluster.nodes)).filter(Cluster.id == job.cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {job.cluster_id} not found")

        payload = job.payload if isinstance(job.payload, dict) else {}
        metadata = _ensure_dict(payload.get("metadata"))
        node_id = payload.get("node_id") or payload.get("node_ip") or payload.get("node_hostname")
        if not node_id:
            raise ValueError("Node identifier missing from job payload")

        node_uuid: Optional[UUID] = None
        try:
            node_uuid = UUID(node_id)
        except (TypeError, ValueError):
            node_uuid = None

        node: Optional[Node] = None
        if node_uuid:
            node = db.query(Node).filter(Node.id == node_uuid).one_or_none()
        if node is None:
            node = (
                db.query(Node)
                .filter(
                    Node.cluster_id == cluster.id,
                    (Node.ip == payload.get("node_ip")) | (Node.hostname == payload.get("node_hostname")),
                )
                .first()
            )
        
        # EARLY CHECK: For remove_node action, if node not found, immediately treat as external node
        # This prevents any "Node not found" errors for remove_node
        if node is None:
            action_key_check_early = str(action_key).strip().lower().replace(" ", "_") if action_key else ""
            # Check for both "remove_node" and "remove node" (with space)
            is_remove_node = (
                action_key == "remove_node" or 
                action_key == "remove node" or
                action_key_check_early == "remove_node" or
                "remove" in action_key_check_early and "node" in action_key_check_early
            )
            print(f"[Node Action] EARLY CHECK: node is None, action_key='{action_key}', normalized='{action_key_check_early}', is_remove_node={is_remove_node}")
            if is_remove_node:
                print(f"[Node Action] EARLY: Node not found, but action is remove_node - treating as external node immediately")
                node_ip_early = payload.get("node_ip") or payload.get("node_hostname") or node_id
                node_hostname_early = payload.get("node_hostname") or node_ip_early
                metadata_role_early = metadata.get("node_role", "").lower()
                
                # Determine role
                external_role_early = "pgbouncer"  # Default
                external_port_early = 6432
                if metadata_role_early in ("pgbouncer", "haproxy", "load_balancer"):
                    external_role_early = metadata_role_early
                    external_port_early = 6432 if metadata_role_early == "pgbouncer" else 5432
                elif "pgbouncer" in str(node_id).lower() or "pgbouncer" in str(node_ip_early).lower():
                    external_role_early = "pgbouncer"
                    external_port_early = 6432
                elif "haproxy" in str(node_id).lower() or "lb" in str(node_id).lower() or "haproxy" in str(node_ip_early).lower():
                    external_role_early = "haproxy"
                    external_port_early = 5432
                
                # Create external node immediately
                class ExternalNode:
                    def __init__(self, ip, hostname, role, cluster_id, port=None):
                        self.id = None
                        self.ip = ip
                        self.hostname = hostname
                        self.role = role
                        self.labels = {"port": port, "server_port": port} if port else {}
                        self.cluster_id = cluster_id
                
                node = ExternalNode(node_ip_early, node_hostname_early, external_role_early, cluster.id, external_port_early)
                print(f"✅ EARLY: Created external node immediately: {node_ip_early} (role: {external_role_early}, port: {external_port_early})")
        
        # If node still not found (for other actions), it might be an external node (PgBouncer/HAProxy)
        # For remove_node action, we should be more lenient and allow external nodes
        if node is None:
            node_ip = payload.get("node_ip") or payload.get("node_hostname") or node_id
            node_hostname = payload.get("node_hostname") or node_ip
            node_role = metadata.get("node_role", "unknown")
            
            print(f"[Node Action] Node not found in database. Checking if external node...")
            print(f"   node_id: {node_id}")
            print(f"   node_ip: {node_ip}")
            print(f"   node_hostname: {node_hostname}")
            print(f"   node_role from metadata: {node_role}")
            print(f"   action_key: {action_key}")
            print(f"   cluster.nodes count: {len(cluster.nodes or [])}")
            
            # For remove_node action, be more lenient - treat as external node if not in database
            # This allows removing external nodes (PgBouncer/HAProxy) that aren't in cluster.nodes
            print(f"   Checking action_key: '{action_key}' (type: {type(action_key)}, repr: {repr(action_key)})")
            # Normalize action_key for comparison (strip whitespace, lowercase, replace space with underscore)
            action_key_normalized = str(action_key).strip().lower().replace(" ", "_") if action_key else ""
            print(f"   Normalized action_key: '{action_key_normalized}'")
            # Check for remove_node in multiple formats
            is_remove_node_check = (
                action_key == "remove_node" or 
                action_key == "remove node" or
                action_key_normalized == "remove_node" or
                ("remove" in action_key_normalized and "node" in action_key_normalized)
            )
            print(f"   is_remove_node_check: {is_remove_node_check}")
            if is_remove_node_check:
                print(f"   ✅ Action is remove_node - treating as external node")
                # Treat as external node - determine role
                external_role = "pgbouncer"  # Default to pgbouncer (most common external node)
                external_port = 6432
                
                # Try to determine role from metadata or node_id
                metadata_role = metadata.get("node_role", "").lower()
                if metadata_role in ("pgbouncer", "haproxy", "load_balancer"):
                    external_role = metadata_role
                    external_port = 6432 if metadata_role == "pgbouncer" else 5432
                    print(f"   Using role from metadata: {external_role}")
                elif "pgbouncer" in str(node_id).lower() or "pgbouncer" in str(node_ip).lower():
                    external_role = "pgbouncer"
                    external_port = 6432
                    print(f"   Detected pgbouncer from node_id/node_ip")
                elif "haproxy" in str(node_id).lower() or "lb" in str(node_id).lower() or "haproxy" in str(node_ip).lower():
                    external_role = "haproxy"
                    external_port = 5432
                    print(f"   Detected haproxy from node_id/node_ip")
                else:
                    print(f"   Using default role: pgbouncer")
                
                # Create external node object
                class ExternalNode:
                    def __init__(self, ip, hostname, role, cluster_id, port=None):
                        self.id = None
                        self.ip = ip
                        self.hostname = hostname
                        self.role = role
                        self.labels = {"port": port, "server_port": port} if port else {}
                        self.cluster_id = cluster_id
                
                node = ExternalNode(node_ip, node_hostname, external_role, cluster.id, external_port)
                print(f"✅ Created external node object: {node_ip} (role: {external_role}, port: {external_port})")
                print(f"   Node object created: {node is not None}, node.ip: {node.ip}, node.role: {node.role}")
            else:
                print(f"   ⚠️  Action is NOT remove_node (action_key='{action_key}'), will try other detection methods")
            
            # If node still not found (for other actions), try to detect from endpoints/labels
            if node is None:
                # Get node IP and hostname for external node detection
                node_ip = payload.get("node_ip") or payload.get("node_hostname") or node_id
                node_hostname = payload.get("node_hostname") or node_ip
                
                # Check if this is an external node from cluster endpoints/labels
                is_external = False
                external_port = None
                
                if isinstance(cluster.endpoints, dict):
                    # Check PgBouncer endpoint
                    pgbouncer_endpoint = cluster.endpoints.get("pgbouncer") or cluster.endpoints.get("pooler")
                    if pgbouncer_endpoint:
                        # Endpoint format can be "host:port" or just "host"
                        if ":" in pgbouncer_endpoint:
                            pgbouncer_host = pgbouncer_endpoint.split(":")[0]
                            if pgbouncer_host == node_ip or pgbouncer_host == node_hostname:
                                is_external = True
                                node_role = "pgbouncer"
                                try:
                                    external_port = int(pgbouncer_endpoint.split(":")[1])
                                except (ValueError, IndexError):
                                    external_port = 6432
                        elif pgbouncer_endpoint == node_ip or pgbouncer_endpoint == node_hostname:
                            is_external = True
                            node_role = "pgbouncer"
                            external_port = 6432
                    
                    # Check HAProxy/Load Balancer endpoints
                    if not is_external:
                        for lb_key in ["load_balancer", "internal_lb", "external_lb"]:
                            lb_endpoint = cluster.endpoints.get(lb_key)
                            if lb_endpoint:
                                if ":" in lb_endpoint:
                                    lb_host = lb_endpoint.split(":")[0]
                                    if lb_host == node_ip or lb_host == node_hostname:
                                        is_external = True
                                        node_role = "haproxy"
                                        try:
                                            external_port = int(lb_endpoint.split(":")[1])
                                        except (ValueError, IndexError):
                                            external_port = 5432
                                        break
                                elif lb_endpoint == node_ip or lb_endpoint == node_hostname:
                                    is_external = True
                                    node_role = "haproxy"
                                    external_port = 5432
                                    break
                
                # Check cluster labels for PgBouncer/HAProxy info
                if not is_external and isinstance(cluster.labels, dict):
                    pgbouncer_info = cluster.labels.get("pgbouncer")
                    if isinstance(pgbouncer_info, dict):
                        pgbouncer_node_ip = pgbouncer_info.get("node_ip")
                        if pgbouncer_node_ip == node_ip or pgbouncer_node_ip == node_hostname:
                            is_external = True
                            node_role = "pgbouncer"
                            external_port = pgbouncer_info.get("port") or 6432
                    
                    if not is_external:
                        lb_info = cluster.labels.get("load_balancer")
                        if isinstance(lb_info, dict):
                            lb_node_ip = lb_info.get("node_ip")
                            if lb_node_ip == node_ip or lb_node_ip == node_hostname:
                                is_external = True
                                node_role = "haproxy"
                                external_port = lb_info.get("port") or 5432
                
                # Also check if node_role from metadata indicates it's an external node
                if not is_external:
                    node_role = metadata.get("node_role", "unknown")
                    if node_role in ("pgbouncer", "haproxy", "load_balancer"):
                        # If role is set to pgbouncer/haproxy but not found in endpoints/labels,
                        # still treat as external node (might be newly added or endpoint not updated yet)
                        print(f"   Node role '{node_role}' indicates external node, treating as external")
                        is_external = True
                        if not external_port:
                            external_port = 6432 if node_role == "pgbouncer" else 5432
                
                # Final fallback: If action is remove_node and node not found in database,
                # and IP doesn't match any cluster node, treat as external node
                # (This handles cases where endpoint/labels might not be updated yet)
                if not is_external and action_key == "remove_node":
                    # Check if IP exists in any cluster node
                    node_exists_in_cluster = any(
                        (n.ip == node_ip or n.hostname == node_ip or 
                         n.ip == node_hostname or n.hostname == node_hostname)
                        for n in cluster.nodes or []
                    )
                    
                    if not node_exists_in_cluster:
                        print(f"   Node {node_ip} not found in cluster nodes, treating as external node for remove_node action")
                        is_external = True
                        # Try to determine role from node_id or default to pgbouncer (most common external node)
                        if "pgbouncer" in str(node_id).lower() or "pgbouncer" in str(node_ip).lower():
                            node_role = "pgbouncer"
                            external_port = 6432
                        elif "haproxy" in str(node_id).lower() or "lb" in str(node_id).lower() or "haproxy" in str(node_ip).lower():
                            node_role = "haproxy"
                            external_port = 5432
                        else:
                            # Default to pgbouncer if we can't determine
                            node_role = "pgbouncer"
                            external_port = 6432
                
                if is_external:
                    # Create a temporary node-like object for external nodes
                    class ExternalNode:
                        def __init__(self, ip, hostname, role, cluster_id, port=None):
                            self.id = None
                            self.ip = ip
                            self.hostname = hostname
                            self.role = role
                            self.labels = {"port": port, "server_port": port} if port else {}
                            self.cluster_id = cluster_id
                    
                    node = ExternalNode(node_ip, node_hostname, node_role, cluster.id, external_port)
                    print(f"✅ Detected external node: {node_ip} (role: {node_role}, port: {external_port})")
                else:
                    # For remove_node action, we should never reach here because we already created external node above
                    # But if we do, it means action_key check failed - let's be extra safe
                    if action_key == "remove_node":
                        print(f"   ⚠️  WARNING: remove_node action but node still None, creating external node as fallback")
                        # Last resort: create external node anyway
                        node_role = "pgbouncer"
                        external_port = 6432
                        class ExternalNode:
                            def __init__(self, ip, hostname, role, cluster_id, port=None):
                                self.id = None
                                self.ip = ip
                                self.hostname = hostname
                                self.role = role
                                self.labels = {"port": port, "server_port": port} if port else {}
                                self.cluster_id = cluster_id
                        node = ExternalNode(node_ip, node_hostname, node_role, cluster.id, external_port)
                        print(f"✅ Created external node as fallback: {node_ip} (role: {node_role}, port: {external_port})")
                    else:
                        # For remove_node, we should never reach here, but if we do, create external node
                        if action_key == "remove_node":
                            print(f"   ⚠️  WARNING: remove_node but not detected as external, creating as fallback")
                            node_role = "pgbouncer"
                            external_port = 6432
                            class ExternalNode:
                                def __init__(self, ip, hostname, role, cluster_id, port=None):
                                    self.id = None
                                    self.ip = ip
                                    self.hostname = hostname
                                    self.role = role
                                    self.labels = {"port": port, "server_port": port} if port else {}
                                    self.cluster_id = cluster_id
                            node = ExternalNode(node_ip, node_hostname, node_role, cluster.id, external_port)
                            print(f"✅ Created external node as fallback: {node_ip} (role: {node_role}, port: {external_port})")
                        else:
                            # For remove_node, we should never reach here, but if we do, create external node
                            # Normalize action_key for comparison
                            action_key_check = str(action_key).strip().lower() if action_key else ""
                            if action_key == "remove_node" or action_key_check == "remove_node":
                                print(f"   ⚠️  WARNING: remove_node but not detected as external in else block, creating as fallback")
                                node_role = "pgbouncer"
                                external_port = 6432
                                class ExternalNode:
                                    def __init__(self, ip, hostname, role, cluster_id, port=None):
                                        self.id = None
                                        self.ip = ip
                                        self.hostname = hostname
                                        self.role = role
                                        self.labels = {"port": port, "server_port": port} if port else {}
                                        self.cluster_id = cluster_id
                                node = ExternalNode(node_ip, node_hostname, node_role, cluster.id, external_port)
                                print(f"✅ Created external node as fallback in else block: {node_ip} (role: {node_role}, port: {external_port})")
                            else:
                                # Final safety: if action is remove_node (any format), create external node
                                action_key_check_final = str(action_key).strip().lower().replace(" ", "_") if action_key else ""
                                is_remove_node_final = (
                                    action_key == "remove_node" or 
                                    action_key == "remove node" or
                                    action_key_check_final == "remove_node" or
                                    "remove" in action_key_check_final and "node" in action_key_check_final
                                )
                                if is_remove_node_final:
                                    print(f"   🚨 FINAL SAFETY: remove_node action detected, creating external node")
                                    node_role_final = "pgbouncer"
                                    external_port_final = 6432
                                    class ExternalNode:
                                        def __init__(self, ip, hostname, role, cluster_id, port=None):
                                            self.id = None
                                            self.ip = ip
                                            self.hostname = hostname
                                            self.role = role
                                            self.labels = {"port": port, "server_port": port} if port else {}
                                            self.cluster_id = cluster_id
                                    node = ExternalNode(node_ip, node_hostname, node_role_final, cluster.id, external_port_final)
                                    print(f"✅ Created external node in final safety: {node_ip} (role: {node_role_final}, port: {external_port_final})")
                                else:
                                    print(f"❌ Node {node_id} not found in cluster nodes and not detected as external node")
                                    print(f"   Cluster endpoints: {cluster.endpoints}")
                                    print(f"   Cluster labels keys: {list(cluster.labels.keys()) if isinstance(cluster.labels, dict) else 'N/A'}")
                                    raise ValueError(f"Node {node_id} not found for cluster {cluster.id}")

        # Final safety check: if node is still None and action is remove_node, create external node
        # Normalize action_key for comparison
        action_key_final_check = str(action_key).strip().lower() if action_key else ""
        if node is None and (action_key == "remove_node" or action_key_final_check == "remove_node"):
            print(f"   🚨 CRITICAL: Node still None for remove_node action, creating external node as last resort")
            node_ip = payload.get("node_ip") or payload.get("node_hostname") or node_id
            node_hostname = payload.get("node_hostname") or node_ip
            node_role = "pgbouncer"  # Default
            external_port = 6432
            class ExternalNode:
                def __init__(self, ip, hostname, role, cluster_id, port=None):
                    self.id = None
                    self.ip = ip
                    self.hostname = hostname
                    self.role = role
                    self.labels = {"port": port, "server_port": port} if port else {}
                    self.cluster_id = cluster_id
            node = ExternalNode(node_ip, node_hostname, node_role, cluster.id, external_port)
            print(f"✅ Created external node as last resort: {node_ip} (role: {node_role}, port: {external_port})")
        
        # Final check: if node is still None, raise error (except for remove_node which should never reach here)
        if node is None:
            action_key_final_check2 = str(action_key).strip().lower().replace(" ", "_") if action_key else ""
            is_remove_node_final2 = (
                action_key == "remove_node" or 
                action_key == "remove node" or
                action_key_final_check2 == "remove_node" or
                "remove" in action_key_final_check2 and "node" in action_key_final_check2
            )
            if is_remove_node_final2:
                # This should never happen, but if it does, create a default external node
                print(f"   🚨 CRITICAL FALLBACK: Node still None for remove_node, creating default external node")
                node_ip = payload.get("node_ip") or payload.get("node_hostname") or node_id
                node_hostname = payload.get("node_hostname") or node_ip
                class ExternalNode:
                    def __init__(self, ip, hostname, role, cluster_id, port=None):
                        self.id = None
                        self.ip = ip
                        self.hostname = hostname
                        self.role = role
                        self.labels = {"port": port, "server_port": port} if port else {}
                        self.cluster_id = cluster_id
                node = ExternalNode(node_ip, node_hostname, "pgbouncer", cluster.id, 6432)
            else:
                # One more safety check for remove_node
                action_key_final_check3 = str(action_key).strip().lower().replace(" ", "_") if action_key else ""
                is_remove_node_final3 = (
                    action_key == "remove_node" or 
                    action_key == "remove node" or
                    action_key_final_check3 == "remove_node" or
                    "remove" in action_key_final_check3 and "node" in action_key_final_check3
                )
                if is_remove_node_final3:
                    print(f"   🚨 LAST RESORT: remove_node action detected, creating external node")
                    node_ip_last = payload.get("node_ip") or payload.get("node_hostname") or node_id
                    node_hostname_last = payload.get("node_hostname") or node_ip_last
                    class ExternalNode:
                        def __init__(self, ip, hostname, role, cluster_id, port=None):
                            self.id = None
                            self.ip = ip
                            self.hostname = hostname
                            self.role = role
                            self.labels = {"port": port, "server_port": port} if port else {}
                            self.cluster_id = cluster_id
                    node = ExternalNode(node_ip_last, node_hostname_last, "pgbouncer", cluster.id, 6432)
                    print(f"✅ Created external node in last resort: {node_ip_last} (role: pgbouncer, port: 6432)")
                else:
                    raise ValueError(f"Node {node_id} not found for cluster {cluster.id}")

        # Final safety: if node is still None at this point and action is remove_node, create external node
        # This is a last-ditch effort to prevent errors
        if node is None:
            action_key_final_safety = str(action_key).strip().lower().replace(" ", "_") if action_key else ""
            is_remove_node_safety = (
                action_key == "remove_node" or 
                action_key == "remove node" or
                action_key_final_safety == "remove_node" or
                ("remove" in action_key_final_safety and "node" in action_key_final_safety)
            )
            if is_remove_node_safety:
                print(f"   🚨 ULTIMATE SAFETY: Node still None, but action is remove_node - creating external node")
                node_ip_safety = payload.get("node_ip") or payload.get("node_hostname") or node_id
                node_hostname_safety = payload.get("node_hostname") or node_ip_safety
                class ExternalNode:
                    def __init__(self, ip, hostname, role, cluster_id, port=None):
                        self.id = None
                        self.ip = ip
                        self.hostname = hostname
                        self.role = role
                        self.labels = {"port": port, "server_port": port} if port else {}
                        self.cluster_id = cluster_id
                node = ExternalNode(node_ip_safety, node_hostname_safety, "pgbouncer", cluster.id, 6432)
                print(f"✅ Created external node in ultimate safety: {node_ip_safety} (role: pgbouncer, port: 6432)")
            else:
                raise ValueError(f"Node {node_id} not found for cluster {cluster.id}")

        node_labels = _ensure_dict(node.labels)
        metadata.setdefault("node_ip", node.ip)
        metadata.setdefault("node_hostname", node.hostname)
        if "node_port" not in metadata or metadata.get("node_port") is None:
            metadata["node_port"] = (
                metadata.get("node_port")
                or node_labels.get("server_port")
                or node_labels.get("port")
                or 5432
            )

        if action_key == "remove_node":
            normalized_role = _determine_node_role(node)
            node_role_lower = (node.role or "").lower()
            is_pgbouncer = node_role_lower == "pgbouncer"
            is_haproxy = node_role_lower in ("haproxy", "load_balancer")
            is_replica = normalized_role == "replica"
            
            if normalized_role == "primary":
                raise ValueError("Node removal is only supported for replica, PgBouncer, and HAProxy nodes. Perform switchover before removing a primary node.")
            
            # For PgBouncer and HAProxy nodes, we need to pass node_role_map to cleanup
            if is_pgbouncer or is_haproxy:
                metadata["node_role"] = node_role_lower
                metadata["node_role_map"] = {node.ip: node_role_lower}

        requires_ssh = action_key in {"remove_node", "restart_node", "start_node", "stop_node", "reboot_host"}
        if requires_ssh and not metadata.get("ssh_config"):
            try:
                metadata["ssh_config"] = _resolve_cluster_ssh_config_from_jobs(db, cluster)
            except ValueError as exc:
                job.status = "failed"
                job.error_message = str(exc)
                job.completed_at = datetime.utcnow()
                db.commit()
                raise

        payload["metadata"] = metadata
        job.payload = payload
        flag_modified(job, "payload")
        db.commit()

        job.status = "running"
        job.started_at = datetime.utcnow()
        job.logs_uri = f"/api/tasks/{job_id}/logs"
        db.commit()

        log_dir = os.getenv(
            "JOB_LOGS_DIR",
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"),
        )
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"job_{job_id}.log")

        log_capture = LogCapture(log_file_path=log_file_path)

        action_label = action_key.replace("_", " ").title()
        result_job_id: Optional[str] = None

        with log_capture:
            print("=" * 80)
            print(f"⚙️  STARTING NODE ACTION: {action_label.upper()}")
            print(f"   Job ID: {job_id}")
            print(f"   Cluster: {cluster.name} ({cluster.id})")
            print(f"   Target node: {node.hostname or node.ip} ({node.id})")
            print("=" * 80)
            if action_key == "remove_node":
                result_job_id = _perform_remove_node(db, job, cluster, node, metadata, job_id)
            elif action_key == "restart_node":
                original_status = cluster.status or "ready"
                cluster.status = "maintenance"
                db.commit()
                try:
                    result_job_id = _perform_restart_node(
                        db,
                        job,
                        cluster,
                        node,
                        metadata,
                        job_id,
                        original_status,
                    )
                finally:
                    if cluster.status != original_status:
                        cluster.status = original_status
                        db.commit()
            elif action_key == "start_node":
                original_status = cluster.status or "ready"
                cluster.status = "maintenance"
                db.commit()
                try:
                    result_job_id = _perform_start_node(
                        db,
                        job,
                        cluster,
                        node,
                        metadata,
                        job_id,
                        original_status,
                    )
                finally:
                    if cluster.status != original_status:
                        cluster.status = original_status
                        db.commit()
            elif action_key == "stop_node":
                original_status = cluster.status or "ready"
                cluster.status = "maintenance"
                db.commit()
                try:
                    result_job_id = _perform_stop_node(
                        db,
                        job,
                        cluster,
                        node,
                        metadata,
                        job_id,
                        original_status,
                    )
                finally:
                    if cluster.status != original_status:
                        cluster.status = original_status
                        db.commit()
            elif action_key == "reboot_host":
                original_status = cluster.status or "ready"
                cluster.status = "maintenance"
                db.commit()
                try:
                    result_job_id = _perform_reboot_host(
                        db,
                        job,
                        cluster,
                        node,
                        metadata,
                        job_id,
                        original_status,
                    )
                finally:
                    if cluster.status != original_status:
                        cluster.status = original_status
                        db.commit()
            elif action_key == "schedule_maintenance":
                original_status = cluster.status or "ready"
                # Schedule maintenance doesn't require maintenance mode
                result_job_id = _perform_schedule_maintenance(
                    db,
                    job,
                    cluster,
                    node,
                    metadata,
                    job_id,
                    original_status,
                )

        return result_job_id or job.id

    except Exception as exc:
        db.rollback()
        action_label = (action_key or "unknown").replace("_", " ")
        error_message = f"Node action '{action_label}' failed: {exc}"
        print(f"\n❌❌❌ NODE ACTION FAILED ❌❌❌")
        print(f"   Error: {error_message}")
        if not log_file_path:
            try:
                log_dir = os.getenv(
                    "JOB_LOGS_DIR",
                    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"),
                )
                os.makedirs(log_dir, exist_ok=True)
                log_file_path = os.path.join(log_dir, f"job_{job_id}.log")
                with open(log_file_path, "a", encoding="utf-8") as f:
                    f.write("=" * 80 + "\n")
                    f.write("NODE ACTION FAILED\n")
                    f.write(f"Job ID: {job_id}\n")
                    f.write(f"Error: {error_message}\n")
                    f.write("=" * 80 + "\n")
            except Exception:
                pass
        if "job" in locals() and job:
            job.status = "failed"
            job.error_message = error_message
            job.completed_at = datetime.utcnow()
            if log_file_path:
                job.logs_uri = f"/api/tasks/{job_id}/logs"
            db.commit()
        raise
    finally:
        db.close()


