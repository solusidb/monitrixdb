"""
Import Cluster Task
Handles importing existing clusters (self-managed or cloud-managed) into the platform
"""
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
import os
import sys
import io
import logging
import uuid
from typing import Dict, Any, Optional
from urllib.parse import quote_plus

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.prom_sd import PromSDSync
from ..services.cluster_discovery import ClusterDiscoveryService, PARAMIKO_AVAILABLE as DISCOVERY_PARAMIKO_AVAILABLE
from ..services.ansible_runner import AnsibleRunner
from ..models import Node

logger = logging.getLogger(__name__)


def _is_redis_engine(engine: Optional[str]) -> bool:
    e = (engine or "").lower()
    return e in ("redis", "valkey") or e.startswith("redis-") or e.startswith("valkey-")


def _is_mysql_engine(engine: Optional[str]) -> bool:
    e = (engine or "").lower()
    return any(x in e for x in ("mysql", "mariadb", "percona", "galera"))


def _default_db_port(engine: Optional[str]) -> int:
    e = (engine or "").lower()
    if "postgres" in e or "timescale" in e:
        return 5432
    if _is_mysql_engine(e):
        return 3306
    if "redis" in e or "valkey" in e:
        return 6379
    if "clickhouse" in e:
        return 9000
    if "mongo" in e:
        return 27017
    if e in ("mssql", "sqlserver") or "mssql" in e:
        return 1433
    return 5432


def _node_runs_haproxy(node, cluster) -> bool:
    labels = node.labels if isinstance(getattr(node, "labels", None), dict) else {}
    if labels.get("haproxy") or (node.role or "").lower() in ("haproxy", "load_balancer"):
        return True
    clabels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    hosts = clabels.get("haproxy_hosts") or []
    if isinstance(hosts, list):
        for entry in hosts:
            ip = entry.get("ip") if isinstance(entry, dict) else entry
            if ip and ip == node.ip:
                return True
    ha = clabels.get("haproxy")
    if isinstance(ha, dict) and (ha.get("ip") or ha.get("node_ip")) == node.ip:
        return True
    return False


def _haproxy_stats_port(node, cluster) -> int:
    clabels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    hosts = clabels.get("haproxy_hosts") or []
    if isinstance(hosts, list):
        for entry in hosts:
            if isinstance(entry, dict) and entry.get("ip") == node.ip and entry.get("stats_port"):
                try:
                    return int(entry["stats_port"])
                except (TypeError, ValueError):
                    break
    return 8404


def _node_runs_pgbouncer(node, cluster) -> bool:
    labels = node.labels if isinstance(getattr(node, "labels", None), dict) else {}
    if labels.get("pgbouncer") or (node.role or "").lower() == "pgbouncer":
        return True
    clabels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    hosts = clabels.get("pgbouncer_hosts") or []
    if isinstance(hosts, list):
        for entry in hosts:
            ip = entry.get("ip") if isinstance(entry, dict) else entry
            if ip and ip == node.ip:
                return True
    pb = clabels.get("pgbouncer")
    if isinstance(pb, dict) and (pb.get("ip") or pb.get("node_ip")) == node.ip:
        return True
    return False


def _pgbouncer_listen_port(node, cluster) -> int:
    labels = node.labels if isinstance(getattr(node, "labels", None), dict) else {}
    if labels.get("pgbouncer_port"):
        try:
            return int(labels["pgbouncer_port"])
        except (TypeError, ValueError):
            pass
    clabels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    hosts = clabels.get("pgbouncer_hosts") or []
    if isinstance(hosts, list):
        for entry in hosts:
            if isinstance(entry, dict) and entry.get("ip") == node.ip and entry.get("listen_port"):
                try:
                    return int(entry["listen_port"])
                except (TypeError, ValueError):
                    break
    pb = clabels.get("pgbouncer") if isinstance(clabels.get("pgbouncer"), dict) else {}
    owner = pb.get("ip") or pb.get("node_ip")
    if pb.get("listen_port") and (not owner or owner == node.ip):
        try:
            return int(pb["listen_port"])
        except (TypeError, ValueError):
            pass
    return 6432


def _pgbouncer_exporter_dsn(node, cluster, payload) -> str:
    payload = payload or {}
    clabels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    user = (
        payload.get("db_user")
        or clabels.get("postgres_user")
        or clabels.get("db_user")
        or "postgres"
    )
    try:
        from ..services.connection_manager import resolve_db_password, load_cluster_db_secret

        secret = load_cluster_db_secret(cluster)
        if secret and secret.get("username"):
            user = secret.get("username") or user
        password = resolve_db_password(cluster, payload) or ""
    except Exception:
        password = payload.get("db_password") or ""
    port = _pgbouncer_listen_port(node, cluster)
    user_q = quote_plus(str(user))
    auth = f"{user_q}:{quote_plus(str(password))}" if password else user_q
    return f"postgres://{auth}@127.0.0.1:{port}/pgbouncer?sslmode=disable"


class TeeOutput:
    """Write to multiple outputs simultaneously"""
    def __init__(self, *outputs):
        self.outputs = outputs
    
    def write(self, text):
        for output in self.outputs:
            output.write(text)
            output.flush()
    
    def flush(self):
        for output in self.outputs:
            output.flush()


class LogCapture:
    """Capture stdout and stderr to both console, string buffer, and log file"""
    def __init__(self, log_file_path=None):
        self.stdout_buffer = io.StringIO()
        self.stderr_buffer = io.StringIO()
        self.original_stdout = sys.stdout
        self.original_stderr = sys.stderr
        self.log_file_path = log_file_path
        self.log_file = None
        if log_file_path:
            os.makedirs(os.path.dirname(log_file_path), exist_ok=True)
            self.log_file = open(log_file_path, 'w', encoding='utf-8')
    
    def __enter__(self):
        outputs = [self.original_stdout, self.stdout_buffer]
        if self.log_file:
            outputs.append(self.log_file)
        sys.stdout = TeeOutput(*outputs)
        
        outputs_err = [self.original_stderr, self.stderr_buffer]
        if self.log_file:
            outputs_err.append(self.log_file)
        sys.stderr = TeeOutput(*outputs_err)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        sys.stdout = self.original_stdout
        sys.stderr = self.original_stderr
        if self.log_file:
            self.log_file.flush()
            self.log_file.close()
    
    def get_logs(self) -> str:
        return self.stdout_buffer.getvalue() + self.stderr_buffer.getvalue()


@celery_app.task(name="tasks.import_cluster.import_cluster")
def import_cluster(job_id: str) -> str:
    """Import an existing cluster into the platform"""
    db: Session = None
    log_file_path = None
    log_capture = None
    
    try:
        # Setup logging
        log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"))
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"import_job_{job_id}.log")
        log_capture = LogCapture(log_file_path)
        
        with log_capture:
            print(f"[{datetime.now()}] Starting cluster import job {job_id}")
            
            # Get database session
            db = SessionLocal()
            
            # Get job
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            job.status = "running"
            job.started_at = datetime.now(timezone.utc)
            job.logs_uri = f"/logs/jobs/{job_id}"
            db.commit()
            
            payload = job.payload or {}
            cluster_id = payload.get("cluster_id")
            cluster_type = payload.get("cluster_type", "self_managed")
            engine = payload.get("engine", "postgresql")
            
            # Get cluster
            cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
            if not cluster:
                raise ValueError(f"Cluster {cluster_id} not found")
            
            print(f"[{datetime.now()}] Importing cluster {cluster.name} (type: {cluster_type})")
            
            if cluster_type == "cloud_managed":
                # Cloud-managed import
                _import_cloud_managed_cluster(db, cluster, payload, log_capture)
            elif cluster_type == "self_managed":
                # Self-managed import (SSH-based)
                _import_self_managed_cluster(db, cluster, payload, log_capture)
            else:
                raise ValueError(f"Unknown cluster type: {cluster_type}")
            
            # Update cluster status
            cluster.status = "ready"
            db.commit()
            
            # Update job status
            job.status = "completed"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            
            print(f"[{datetime.now()}] Cluster import completed successfully")
            return f"Cluster {cluster.name} imported successfully"
            
    except Exception as e:
        error_msg = str(e)
        logger.error(f"Error importing cluster: {error_msg}", exc_info=True)
        
        if db:
            try:
                job = db.query(Job).filter(Job.id == job_id).first()
                if job:
                    job.status = "failed"
                    job.completed_at = datetime.now(timezone.utc)
                    job.error_message = error_msg
                    db.commit()
                
                cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
                if cluster:
                    cluster.status = "import_failed"
                    db.commit()
            except Exception as db_error:
                logger.error(f"Error updating job/cluster status: {db_error}", exc_info=True)
        
        if log_capture:
            print(f"[{datetime.now()}] ERROR: {error_msg}", file=sys.stderr)
        
        raise
    
    finally:
        if db:
            db.close()
        if log_capture:
            logs = log_capture.get_logs()
            if db:
                try:
                    job = db.query(Job).filter(Job.id == job_id).first()
                    if job:
                        # Store logs in job if needed
                        pass
                except:
                    pass


def _import_cloud_managed_cluster(
    db: Session,
    cluster: Cluster,
    payload: Dict[str, Any],
    log_capture: LogCapture
):
    """Register a cloud endpoint. Credentials stay in Vault."""
    print(f"[{datetime.now()}] Setting up cloud-managed cluster...")

    meta = payload.get("cloud_endpoint") if isinstance(payload.get("cloud_endpoint"), dict) else {}
    host = (meta.get("host") or "").strip()
    if not host:
        legacy = payload.get("connection_string") or ""
        from urllib.parse import urlparse
        host = urlparse(legacy).hostname or ""
    if not host:
        raise ValueError("Cloud database host is missing")
    try:
        port = int(meta.get("port") or 5432)
    except (TypeError, ValueError):
        port = 5432
    cloud_provider = payload.get("cloud_provider")
    reader_host = (meta.get("reader_host") or "").strip()
    try:
        reader_port = int(meta.get("reader_port") or port)
    except (TypeError, ValueError):
        reader_port = port

    def _node(hostname: str, node_port: int, role: str) -> Node:
        return Node(
            id=str(uuid.uuid4()),
            cluster_id=cluster.id,
            ip=hostname,
            hostname=hostname,
            role=role,
            state="ready",
            labels={
                "port": str(node_port),
                "sslmode": "require",
                "cloud_provider": cloud_provider,
            },
        )

    existing = {n.ip: n for n in (cluster.nodes or []) if n.ip}
    if host not in existing:
        db.add(_node(host, port, "primary"))
    if reader_host and reader_host not in existing:
        db.add(_node(reader_host, reader_port, "replica"))
    db.commit()

    labels = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
    labels.pop("primary_connection_string", None)
    labels.pop("replica_connection_strings", None)
    labels["cluster_type"] = "cloud_managed"
    labels["sslmode"] = "require"
    if meta.get("username"):
        labels["db_user"] = meta["username"]
    if meta.get("database"):
        labels["database"] = meta["database"]
    labels["db_secret_path"] = f"clusters/{cluster.id}/database"
    cluster.labels = labels
    endpoints = dict(cluster.endpoints) if isinstance(cluster.endpoints, dict) else {}
    endpoints["read_write"] = f"{host}:{port}"
    if reader_host:
        endpoints["read_only"] = f"{reader_host}:{reader_port}"
    cluster.endpoints = endpoints
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(cluster, "labels")
    flag_modified(cluster, "endpoints")
    db.commit()

    print(f"[{datetime.now()}] Cloud-managed cluster setup complete")
    print(f"[{datetime.now()}] Database credentials remain in Vault.")


def _import_self_managed_cluster(
    db: Session,
    cluster: Cluster,
    payload: Dict[str, Any],
    log_capture: LogCapture
):
    """Import self-managed cluster via SSH"""
    import uuid
    
    print(f"[{datetime.now()}] Setting up self-managed cluster...")
    
    nodes_info = payload.get("nodes", [])
    ssh_config = payload.get("ssh_config")
    engine = payload.get("engine", "postgresql")
    
    if not nodes_info or not ssh_config:
        raise ValueError("Nodes and SSH config are required for self-managed import")
    
    # Create node records (idempotent if job is retried)
    existing_nodes = {n.ip: n for n in (cluster.nodes or []) if n.ip}
    nodes = []
    primary_count = 0
    replica_count = 0

    for node_info in nodes_info:
        node_ip = node_info.get("ip") or node_info.get("hostname")
        node_hostname = node_info.get("hostname") or node_ip
        if not node_ip:
            continue

        # Determine role - default to primary for first node if not specified
        node_role = node_info.get("role") or ("primary" if len(nodes) == 0 else "replica")
        if node_role in ("primary", "master"):
            primary_count += 1
        elif node_role in ("replica", "standby", "secondary", "slave"):
            replica_count += 1

        default_port = _default_db_port(engine)
        px = node_info.get("proxysql") if isinstance(node_info.get("proxysql"), dict) else {}
        ha = node_info.get("haproxy") if isinstance(node_info.get("haproxy"), dict) else {}
        pb = node_info.get("pgbouncer") if isinstance(node_info.get("pgbouncer"), dict) else {}
        if node_ip in existing_nodes:
            node = existing_nodes[node_ip]
            node.hostname = node_hostname
            node.role = node_role
            node.state = "running"
            nlabels = dict(node.labels or {})
            nlabels["port"] = str(node_info.get("port") or default_port)
            if node_info.get("data_directory"):
                nlabels["data_directory"] = node_info.get("data_directory")
            if px.get("present"):
                nlabels["proxysql"] = True
                nlabels["proxysql_metrics_port"] = px.get("metrics_port") or 6070
            if ha.get("present"):
                nlabels["haproxy"] = True
                nlabels["haproxy_exporter_port"] = ha.get("exporter_port") or 9101
            if pb.get("present"):
                nlabels["pgbouncer"] = True
                nlabels["pgbouncer_port"] = pb.get("listen_port") or 6432
                nlabels["pgbouncer_exporter_port"] = pb.get("exporter_port") or 9127
            if node_info.get("patroni"):
                nlabels["patroni"] = True
            et = node_info.get("etcd") if isinstance(node_info.get("etcd"), dict) else {}
            if et.get("present"):
                nlabels["etcd"] = True
                nlabels["etcd_client_port"] = et.get("client_port") or 2379
            sent = node_info.get("sentinel") if isinstance(node_info.get("sentinel"), dict) else {}
            if sent.get("present"):
                nlabels["sentinel"] = True
                nlabels["sentinel_port"] = sent.get("port") or 26379
            if node_info.get("galera"):
                nlabels["galera"] = True
            if node_info.get("http_port"):
                nlabels["clickhouse_http_port"] = node_info["http_port"]
            if node_info.get("native_port"):
                nlabels["clickhouse_tcp_port"] = node_info["native_port"]
            if node_info.get("repl_set_name"):
                nlabels["repl_set_name"] = node_info["repl_set_name"]
            node.labels = nlabels
            flag_modified(node, "labels")
            nodes.append(node)
            continue

        nlabels = {
            "port": str(node_info.get("port") or default_port),
            "data_directory": node_info.get("data_directory") or "",
        }
        if px.get("present"):
            nlabels["proxysql"] = True
            nlabels["proxysql_metrics_port"] = px.get("metrics_port") or 6070
        if ha.get("present"):
            nlabels["haproxy"] = True
            nlabels["haproxy_exporter_port"] = ha.get("exporter_port") or 9101
        if pb.get("present"):
            nlabels["pgbouncer"] = True
            nlabels["pgbouncer_port"] = pb.get("listen_port") or 6432
            nlabels["pgbouncer_exporter_port"] = pb.get("exporter_port") or 9127
        if node_info.get("patroni"):
            nlabels["patroni"] = True
        et = node_info.get("etcd") if isinstance(node_info.get("etcd"), dict) else {}
        if et.get("present"):
            nlabels["etcd"] = True
            nlabels["etcd_client_port"] = et.get("client_port") or 2379
        sent = node_info.get("sentinel") if isinstance(node_info.get("sentinel"), dict) else {}
        if sent.get("present"):
            nlabels["sentinel"] = True
            nlabels["sentinel_port"] = sent.get("port") or 26379
        if node_info.get("galera"):
            nlabels["galera"] = True
        if node_info.get("http_port"):
            nlabels["clickhouse_http_port"] = node_info["http_port"]
        if node_info.get("native_port"):
            nlabels["clickhouse_tcp_port"] = node_info["native_port"]
        if node_info.get("repl_set_name"):
            nlabels["repl_set_name"] = node_info["repl_set_name"]
        node = Node(
            id=str(uuid.uuid4()),
            cluster_id=cluster.id,
            ip=node_ip,
            hostname=node_hostname,
            role=node_role,
            state="running",
            labels=nlabels,
        )
        db.add(node)
        nodes.append(node)

    db.commit()

    # Update cluster topology based on nodes (preserve galera if already set by API)
    is_galera = any(
        (isinstance(n, dict) and n.get("galera"))
        or (getattr(n, "labels", None) or {}).get("galera")
        for n in (nodes_info or [])
    ) or (cluster.topology or "").lower() == "galera"
    has_patroni_evidence = any(
        isinstance(n, dict) and n.get("patroni")
        for n in (nodes_info or [])
    ) or any(
        isinstance(n, dict)
        and isinstance(n.get("etcd"), dict)
        and n["etcd"].get("present")
        for n in (nodes_info or [])
    )
    payload_topo = str(
        payload.get("topology")
        or payload.get("ha_mode")
        or (cluster.topology or "")
    ).strip().lower().replace("_", "-")
    payload_wants_patroni = payload_topo in ("ha", "patroni", "primary-replica", "replication")
    payload_wants_pgedge = payload_topo in ("pgedge", "master-master", "multi-master")
    payload_wants_standalone = payload_topo in ("single", "standalone")

    if is_galera:
        cluster.topology = "galera"
    elif any(
        isinstance(n, dict) and n.get("repl_set_name")
        for n in (nodes_info or [])
    ):
        cluster.topology = "mongodb-replicaset"
    elif _is_redis_engine(engine) and (
        (cluster.topology or "").lower() in ("redis-sentinel", "sentinel")
        or any(
            isinstance(n, dict) and isinstance(n.get("sentinel"), dict) and n["sentinel"].get("present")
            for n in (nodes_info or [])
        )
    ):
        cluster.topology = "redis-sentinel"
    elif primary_count > 0 and replica_count > 0:
        # Streaming primary/replica — product default is Patroni HA unless payload says otherwise
        cluster.topology = "primary-replica" if not payload_wants_standalone else "standalone"
    elif payload_wants_pgedge or (
        "postgres" in (engine or "").lower()
        and primary_count > 1
        and not has_patroni_evidence
        and (engine or "").lower() == "pgedge"
    ):
        cluster.topology = "master-master"
    elif has_patroni_evidence or payload_wants_patroni:
        cluster.topology = "ha"
    elif primary_count > 1:
        # Multi-primary without Patroni/etcd evidence — do NOT invent HA/Patroni
        cluster.topology = payload_topo if payload_topo in ("master-master", "pgedge", "multi-node") else "multi-node"
    else:
        cluster.topology = "standalone"
    db.commit()

    # Store DB credentials / import metadata on cluster labels.
    # Copy first: mutating the mapped JSON object in place is not persisted.
    labels = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
    # Stamp durable Postgres mode labels from evidence — never auto-Patroni without HA signals
    if "postgres" in (engine or "").lower() or (engine or "").lower() in ("timescaledb", "timescale", "pgedge"):
        from ..services.topology import apply_postgres_mode_labels, is_pg_pgedge, is_pg_standalone
        if is_pg_pgedge(engine=engine, topology=cluster.topology, labels=labels) or payload_wants_pgedge:
            labels = apply_postgres_mode_labels(labels, mode="pgedge")
        elif (
            has_patroni_evidence
            or payload_wants_patroni
            or (cluster.topology or "").lower() in ("ha", "patroni", "primary-replica", "replication")
        ):
            labels = apply_postgres_mode_labels(labels, mode="patroni")
        elif is_pg_standalone(engine=engine, topology=cluster.topology, labels=labels) or (
            primary_count <= 1 and replica_count == 0
        ) or payload_wants_standalone:
            labels = apply_postgres_mode_labels(labels, mode="standalone")
        else:
            # Multi-node without HA evidence: leave unlabeled as Patroni; keep topology only
            print(
                f"[{datetime.now()}] Postgres import: multi-node without Patroni evidence — "
                f"not stamping ha_mode=patroni (topology={cluster.topology})"
            )
    labels["ssh_config"] = ssh_config
    labels["imported"] = True
    if payload.get("db_user"):
        labels["db_user"] = payload["db_user"]
        if "postgres" in (engine or "").lower():
            labels["postgres_user"] = payload["db_user"]
        elif _is_mysql_engine(engine):
            labels["mysql_user"] = payload["db_user"]
    # Passwords stay in Vault (db_secret_path). Never re-materialize into labels
    # for PG/MySQL-family/CH/Mongo/MSSQL. Redis may still use labels until Vaultized.
    if payload.get("db_password") and _is_redis_engine(engine):
        labels["redis_password"] = payload["db_password"]
        labels["db_password"] = payload["db_password"]
    # Ensure Vault path is recorded when API already stored the secret
    if not labels.get("db_secret_path") and getattr(cluster, "id", None):
        labels["db_secret_path"] = f"clusters/{cluster.id}/database"
    if payload.get("db_user") and "clickhouse" in (engine or "").lower():
        labels["clickhouse_user"] = payload["db_user"]
    if payload.get("db_user") and "mongo" in (engine or "").lower():
        labels["mongodb_user"] = payload["db_user"]
    if payload.get("db_user") and (
        (engine or "").lower() in ("mssql", "sqlserver") or "mssql" in (engine or "").lower()
    ):
        labels["mssql_user"] = payload["db_user"]
    repl_names = [
        n.get("repl_set_name")
        for n in (nodes_info or [])
        if isinstance(n, dict) and n.get("repl_set_name")
    ]
    if repl_names:
        labels["repl_set_name"] = repl_names[0]
    if payload.get("database"):
        labels["database"] = payload["database"]

    # Register co-located ProxySQL / HAProxy for Prom SD (same IP as DB node OK)
    proxysql_hosts = []
    haproxy_hosts = []
    pgbouncer_hosts = []
    for ni in nodes_info or []:
        if not isinstance(ni, dict):
            continue
        nip = ni.get("ip") or ni.get("hostname")
        if not nip:
            continue
        px = ni.get("proxysql") if isinstance(ni.get("proxysql"), dict) else {}
        ha = ni.get("haproxy") if isinstance(ni.get("haproxy"), dict) else {}
        pb = ni.get("pgbouncer") if isinstance(ni.get("pgbouncer"), dict) else {}
        if px.get("present"):
            proxysql_hosts.append(
                {
                    "ip": nip,
                    "hostname": ni.get("hostname"),
                    "mysql_port": px.get("mysql_port") or 6033,
                    "admin_port": px.get("admin_port") or 6032,
                    "metrics_port": px.get("metrics_port") or 6070,
                }
            )
        if ha.get("present"):
            haproxy_hosts.append(
                {
                    "ip": nip,
                    "hostname": ni.get("hostname"),
                    "exporter_port": ha.get("exporter_port") or 9101,
                    "stats_port": ha.get("stats_port") or 8404,
                }
            )
        if pb.get("present") or (ni.get("role") or "").lower() == "pgbouncer":
            pgbouncer_hosts.append(
                {
                    "ip": nip,
                    "hostname": ni.get("hostname"),
                    "listen_port": pb.get("listen_port") or 6432,
                    "exporter_port": pb.get("exporter_port") or 9127,
                }
            )
    if proxysql_hosts:
        labels["proxysql_hosts"] = proxysql_hosts
        labels["proxysql_metrics_port"] = proxysql_hosts[0].get("metrics_port") or 6070
        print(f"[{datetime.now()}] Registered ProxySQL on {len(proxysql_hosts)} host(s)")
    if haproxy_hosts:
        labels["haproxy_hosts"] = haproxy_hosts
        labels["haproxy"] = {
            "ip": haproxy_hosts[0]["ip"],
            "node_ip": haproxy_hosts[0]["ip"],
            "exporter_port": haproxy_hosts[0].get("exporter_port") or 9101,
        }
        print(f"[{datetime.now()}] Registered HAProxy on {len(haproxy_hosts)} host(s)")
    if pgbouncer_hosts:
        labels["pgbouncer_hosts"] = pgbouncer_hosts
        labels["pgbouncer_exporter_port"] = pgbouncer_hosts[0].get("exporter_port") or 9127
        labels["pgbouncer"] = {
            "ip": pgbouncer_hosts[0]["ip"],
            "node_ip": pgbouncer_hosts[0]["ip"],
            "listen_port": pgbouncer_hosts[0].get("listen_port") or 6432,
            "exporter_port": pgbouncer_hosts[0].get("exporter_port") or 9127,
        }
        print(f"[{datetime.now()}] Registered PgBouncer on {len(pgbouncer_hosts)} host(s)")
    etcd_hosts = []
    if any(isinstance(n, dict) and n.get("patroni") for n in (nodes_info or [])):
        labels["patroni"] = True
        etcd_hosts = ClusterDiscoveryService.etcd_hosts_from_nodes(nodes_info)
        if etcd_hosts:
            labels["etcd_hosts"] = etcd_hosts
            labels["etcd_port"] = etcd_hosts[0].get("client_port") or 2379
            print(
                f"[{datetime.now()}] Registered Patroni etcd on "
                f"{[h['ip'] for h in etcd_hosts]} (:2379 metrics, not installed)"
            )
    sentinel_hosts = ClusterDiscoveryService.sentinel_hosts_from_nodes(nodes_info)
    if sentinel_hosts:
        labels["sentinel_hosts"] = sentinel_hosts
        labels["sentinel_port"] = sentinel_hosts[0].get("port") or 26379
        labels["sentinel_master_name"] = sentinel_hosts[0].get("master_name") or "mymaster"
        if sentinel_hosts[0].get("quorum") is not None:
            labels["sentinel_quorum"] = sentinel_hosts[0]["quorum"]
        print(
            f"[{datetime.now()}] Registered Redis Sentinel on "
            f"{[h['ip'] for h in sentinel_hosts]} (:{labels['sentinel_port']}, not installed)"
        )

    cluster.labels = labels
    flag_modified(cluster, "labels")
    db.commit()

    # Endpoints for UI / connection helpers
    endpoints = cluster.endpoints if isinstance(cluster.endpoints, dict) else {}
    primary = next((n for n in nodes if (n.role or "").lower() in ("primary", "master")), None)
    if primary and primary.ip:
        port = (primary.labels or {}).get("port") or _default_db_port(engine)
        endpoints["read_write"] = f"{primary.ip}:{port}"
    replica = next((n for n in nodes if (n.role or "").lower() in ("replica", "standby", "secondary")), None)
    if replica and replica.ip:
        port = (replica.labels or {}).get("port") or _default_db_port(engine)
        endpoints["read_only"] = f"{replica.ip}:{port}"
    if is_galera and nodes:
        endpoints["galera_nodes"] = [n.ip for n in nodes if n.ip]
    if proxysql_hosts:
        px0 = proxysql_hosts[0]
        endpoints["proxysql"] = f"{px0['ip']}:{px0.get('mysql_port') or 6033}"
        endpoints["proxysql_admin"] = f"{px0['ip']}:{px0.get('admin_port') or 6032}"
        endpoints["proxysql_metrics"] = f"{px0['ip']}:{px0.get('metrics_port') or 6070}"
    if haproxy_hosts:
        ha0 = haproxy_hosts[0]
        endpoints["load_balancer"] = f"{ha0['ip']}:{ha0.get('stats_port') or 8404}"
        endpoints["haproxy"] = endpoints["load_balancer"]
    if pgbouncer_hosts:
        pb0 = pgbouncer_hosts[0]
        endpoints["pgbouncer"] = f"{pb0['ip']}:{pb0.get('listen_port') or 6432}"
        endpoints["pooler"] = endpoints["pgbouncer"]
    if etcd_hosts:
        endpoints["etcd"] = [
            f"{h['ip']}:{h.get('client_port') or 2379}" for h in etcd_hosts
        ]
    if sentinel_hosts:
        s0 = sentinel_hosts[0]
        endpoints["sentinel"] = f"{s0['ip']}:{s0.get('port') or 26379}"
    if "clickhouse" in (engine or "").lower() and primary and primary.ip:
        http_port = (primary.labels or {}).get("clickhouse_http_port") or 8123
        native_port = (primary.labels or {}).get("clickhouse_tcp_port") or (primary.labels or {}).get("port") or 9000
        endpoints["clickhouse_http"] = f"{primary.ip}:{http_port}"
        endpoints["clickhouse_native"] = f"{primary.ip}:{native_port}"
        endpoints["read_write"] = endpoints["clickhouse_http"]
        if replica and replica.ip:
            r_http = (replica.labels or {}).get("clickhouse_http_port") or 8123
            endpoints["read_only"] = f"{replica.ip}:{r_http}"
    if "mongo" in (engine or "").lower() and primary and primary.ip:
        rs_name = (primary.labels or {}).get("repl_set_name") or (cluster.labels or {}).get("repl_set_name")
        if rs_name:
            endpoints["repl_set"] = rs_name
    cluster.endpoints = endpoints
    flag_modified(cluster, "endpoints")
    db.commit()

    # Self-managed: detect exporters and install any that are missing (dashboard requires them).
    options = payload.get("options") or {}
    cluster_type = (payload.get("cluster_type") or "").lower()
    install_exporters = bool(options.get("install_exporters", cluster_type != "cloud_managed"))
    if cluster_type == "self_managed" or (not cluster_type and ssh_config):
        install_exporters = True
    if install_exporters and ssh_config:
        print(f"[{datetime.now()}] Detecting exporters; installing any that are missing...")
        _install_exporters(db, cluster, nodes, ssh_config, engine, log_capture, payload=payload)
    else:
        print(
            f"[{datetime.now()}] Skipping exporter install "
            f"(cluster_type={cluster_type or 'unknown'}, install_exporters={install_exporters})."
        )

    # Setup Prometheus service discovery (control-plane filesystem only)
    print(f"[{datetime.now()}] Setting up Prometheus service discovery...")
    try:
        prom_sd = PromSDSync()
        prom_sd.sync_cluster(cluster, db)
        print(f"[{datetime.now()}] Prometheus service discovery configured")
    except Exception as e:
        print(f"[{datetime.now()}] WARNING: Failed to setup Prometheus SD: {e}")
        logger.warning(f"Failed to setup Prometheus SD: {e}")

    print(f"[{datetime.now()}] Self-managed cluster setup complete (register-only={not install_exporters})")


def _detect_existing_exporters(
    node_ip: str,
    ssh_config: Dict[str, Any],
    engine: str
) -> Dict[str, Any]:
    """
    Detect existing exporters on a node (including PMM agents).
    
    Returns:
        Dictionary with exporter detection results
    """
    if not DISCOVERY_PARAMIKO_AVAILABLE:
        return {
            "node_exporter": False,
            "postgres_exporter": False,
            "mysqld_exporter": False,
            "redis_exporter": False,
            "clickhouse_exporter": False,
            "mongodb_exporter": False,
            "haproxy_exporter": False,
            "pgbouncer_exporter": False,
        }
    
    try:
        import paramiko
        import os
        
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            'hostname': node_ip,
            'port': ssh_config.get('port', 22),
            'username': ssh_config.get('user'),
            'timeout': 10,
        }
        
        if ssh_config.get('key_path'):
            key_path = os.path.expanduser(ssh_config['key_path'])
            if os.path.exists(key_path):
                connect_kwargs['key_filename'] = key_path
        elif ssh_config.get('password'):
            connect_kwargs['password'] = ssh_config['password']
        
        ssh.connect(**connect_kwargs)
        
        result = {
            "node_exporter": False,
            "postgres_exporter": False,
            "mysqld_exporter": False,
            "redis_exporter": False,
            "clickhouse_exporter": False,
            "mongodb_exporter": False,
            "haproxy_exporter": False,
            "pgbouncer_exporter": False,
            "pmm_agent": False,
            "existing_ports": {},
            "binding_addresses": {}
        }
        
        try:
            # Check for PMM agent
            pmm_check = "systemctl is-active pmm-agent 2>/dev/null || echo 'inactive'"
            stdin, stdout, stderr = ssh.exec_command(pmm_check, timeout=5)
            pmm_status = stdout.read().decode('utf-8').strip()
            if pmm_status == 'active':
                result["pmm_agent"] = True
                # PMM typically uses port 42000
                result["existing_ports"]["pmm"] = 42000
                result["binding_addresses"]["pmm"] = "127.0.0.1"
            
            def _listen_info(port: int) -> tuple:
                """Return (listening, bind_addr) for a TCP port via ss/netstat."""
                cmd = (
                    f"ss -lnt 2>/dev/null | awk '$4 ~ /:{port}$/ {{print $4; exit}}' || "
                    f"netstat -lnt 2>/dev/null | awk '$4 ~ /:{port}$/ {{print $4; exit}}' || true"
                )
                stdin, stdout, stderr = ssh.exec_command(cmd, timeout=5)
                addr = (stdout.read().decode("utf-8") or "").strip()
                if not addr:
                    # Process name fallback
                    pcmd = (
                        f"(ss -lntp 2>/dev/null || netstat -lntp 2>/dev/null) | "
                        f"grep -E ':{port}\\b' | head -1 || true"
                    )
                    stdin, stdout, stderr = ssh.exec_command(pcmd, timeout=5)
                    line = (stdout.read().decode("utf-8") or "").strip()
                    if not line:
                        return False, None
                    # Extract host:port from line
                    import re
                    m = re.search(rf"([\\w\\[\\]\\.\\*:]+):{port}\\b", line)
                    addr = m.group(0) if m else f"0.0.0.0:{port}"
                host = addr.rsplit(":", 1)[0].strip("[]") if ":" in addr else addr
                if host in ("*", "::", "[::]"):
                    host = "0.0.0.0"
                return True, host or "0.0.0.0"

            # Check for node_exporter (systemd or port 9100)
            node_exp_check = (
                "systemctl is-active prometheus-node-exporter 2>/dev/null || "
                "systemctl is-active node_exporter 2>/dev/null || echo 'inactive'"
            )
            stdin, stdout, stderr = ssh.exec_command(node_exp_check, timeout=5)
            _node_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
            node_exp_status = _node_lines[0] if _node_lines else "inactive"
            node_listening, node_bind = _listen_info(9100)
            if node_exp_status == "active" or node_listening:
                result["node_exporter"] = True
                result["existing_ports"]["node_exporter"] = 9100
                result["binding_addresses"]["node_exporter"] = node_bind or "127.0.0.1"
            
            # Check for postgres_exporter (PostgreSQL only)
            if "postgres" in engine.lower() or "timescale" in engine.lower():
                pg_exp_check = (
                    "systemctl is-active prometheus-postgres-exporter 2>/dev/null || "
                    "systemctl is-active postgres_exporter 2>/dev/null || echo 'inactive'"
                )
                stdin, stdout, stderr = ssh.exec_command(pg_exp_check, timeout=5)
                _pg_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                pg_exp_status = _pg_lines[0] if _pg_lines else "inactive"
                pg_listening, pg_bind = _listen_info(9187)
                if pg_exp_status == "active" or pg_listening:
                    result["postgres_exporter"] = True
                    result["existing_ports"]["postgres_exporter"] = 9187
                    result["binding_addresses"]["postgres_exporter"] = pg_bind or "127.0.0.1"
            
            # Check for mysqld_exporter (MySQL / MariaDB / Percona / Galera)
            if _is_mysql_engine(engine):
                my_exp_check = (
                    "systemctl is-active mysqld_exporter 2>/dev/null || "
                    "systemctl is-active prometheus-mysqld-exporter 2>/dev/null || echo 'inactive'"
                )
                stdin, stdout, stderr = ssh.exec_command(my_exp_check, timeout=5)
                _my_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                my_exp_status = _my_lines[0] if _my_lines else "inactive"
                my_listening, my_bind = _listen_info(9104)
                if my_exp_status == "active" or my_listening:
                    result["mysqld_exporter"] = True
                    result["existing_ports"]["mysqld_exporter"] = 9104
                    result["binding_addresses"]["mysqld_exporter"] = my_bind or "127.0.0.1"

            # Check for redis_exporter (Redis only)
            if _is_redis_engine(engine):
                redis_exp_check = "systemctl is-active redis_exporter 2>/dev/null || echo 'inactive'"
                stdin, stdout, stderr = ssh.exec_command(redis_exp_check, timeout=5)
                _redis_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                redis_exp_status = _redis_lines[0] if _redis_lines else "inactive"
                redis_listening, redis_bind = _listen_info(9121)
                if redis_exp_status == "active" or redis_listening:
                    result["redis_exporter"] = True
                    result["existing_ports"]["redis_exporter"] = 9121
                    result["binding_addresses"]["redis_exporter"] = redis_bind or "127.0.0.1"

            if "clickhouse" in engine.lower():
                ch_exp_check = "systemctl is-active clickhouse_exporter 2>/dev/null || echo 'inactive'"
                stdin, stdout, stderr = ssh.exec_command(ch_exp_check, timeout=5)
                _ch_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                ch_exp_status = _ch_lines[0] if _ch_lines else "inactive"
                ch_listening, ch_bind = _listen_info(9363)
                if ch_exp_status == "active" or ch_listening:
                    result["clickhouse_exporter"] = True
                    result["existing_ports"]["clickhouse_exporter"] = 9363
                    result["binding_addresses"]["clickhouse_exporter"] = ch_bind or "127.0.0.1"

            if "mongo" in engine.lower():
                mongo_exp_check = "systemctl is-active mongodb_exporter 2>/dev/null || echo 'inactive'"
                stdin, stdout, stderr = ssh.exec_command(mongo_exp_check, timeout=5)
                _mg_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                mg_exp_status = _mg_lines[0] if _mg_lines else "inactive"
                mg_listening, mg_bind = _listen_info(9216)
                if mg_exp_status == "active" or mg_listening:
                    result["mongodb_exporter"] = True
                    result["existing_ports"]["mongodb_exporter"] = 9216
                    result["binding_addresses"]["mongodb_exporter"] = mg_bind or "127.0.0.1"

            ha_exp_check = (
                "systemctl is-active haproxy_exporter 2>/dev/null || "
                "systemctl is-active prometheus-haproxy-exporter 2>/dev/null || echo 'inactive'"
            )
            stdin, stdout, stderr = ssh.exec_command(ha_exp_check, timeout=5)
            _ha_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
            ha_exp_status = _ha_lines[0] if _ha_lines else "inactive"
            ha_listening, ha_bind = _listen_info(9101)
            if ha_exp_status == "active" or ha_listening:
                result["haproxy_exporter"] = True
                result["existing_ports"]["haproxy_exporter"] = 9101
                result["binding_addresses"]["haproxy_exporter"] = ha_bind or "127.0.0.1"

            pgb_exp_check = "systemctl is-active pgbouncer_exporter 2>/dev/null || echo 'inactive'"
            stdin, stdout, stderr = ssh.exec_command(pgb_exp_check, timeout=5)
            _pgb_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
            pgb_exp_status = _pgb_lines[0] if _pgb_lines else "inactive"
            pgb_listening, pgb_bind = _listen_info(9127)
            if pgb_exp_status == "active" or pgb_listening:
                result["pgbouncer_exporter"] = True
                result["existing_ports"]["pgbouncer_exporter"] = 9127
                result["binding_addresses"]["pgbouncer_exporter"] = pgb_bind or "127.0.0.1"
        
        finally:
            ssh.close()
        
        return result
        
    except Exception as e:
        logger.warning(f"Failed to detect existing exporters on {node_ip}: {e}")
        return {
            "node_exporter": False,
            "postgres_exporter": False,
            "mysqld_exporter": False,
            "redis_exporter": False,
            "clickhouse_exporter": False,
            "mongodb_exporter": False,
            "haproxy_exporter": False,
            "pgbouncer_exporter": False,
            "pmm_agent": False,
        }


def _reconfigure_exporter_binding(
    node_ip: str,
    ssh_config: Dict[str, Any],
    exporter_type: str,
    current_bind: str,
    target_bind: str = "0.0.0.0",
    current_port: Optional[int] = None,
    target_port: Optional[int] = None
) -> bool:
    """
    Reconfigure exporter to bind to 0.0.0.0 instead of localhost.
    
    Args:
        node_ip: Node IP address
        ssh_config: SSH configuration
        exporter_type: Type of exporter (node_exporter, postgres_exporter, redis_exporter)
        current_bind: Current binding address
        target_bind: Target binding address (default: 0.0.0.0)
        current_port: Current port (optional)
        target_port: Target port (optional)
    
    Returns:
        True if reconfiguration successful, False otherwise
    """
    if current_bind == target_bind or current_bind == "0.0.0.0":
        return True  # Already bound to correct address
    
    if not DISCOVERY_PARAMIKO_AVAILABLE:
        return False
    
    try:
        import paramiko
        import os
        
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            'hostname': node_ip,
            'port': ssh_config.get('port', 22),
            'username': ssh_config.get('user'),
            'timeout': 10,
        }
        
        if ssh_config.get('key_path'):
            key_path = os.path.expanduser(ssh_config['key_path'])
            if os.path.exists(key_path):
                connect_kwargs['key_filename'] = key_path
        elif ssh_config.get('password'):
            connect_kwargs['password'] = ssh_config['password']
        
        ssh.connect(**connect_kwargs)
        
        try:
            # Determine service name
            service_name_map = {
                "node_exporter": "prometheus-node-exporter",
                "postgres_exporter": "prometheus-postgres-exporter",
                "mysqld_exporter": "mysqld_exporter",
                "redis_exporter": "redis_exporter"
            }
            service_name = service_name_map.get(exporter_type, exporter_type)
            
            # Get systemd service file path
            service_file = f"/etc/systemd/system/{service_name}.service"
            alt_service_file = f"/lib/systemd/system/{service_name}.service"
            
            # Check which file exists
            check_cmd = f"test -f {service_file} && echo '{service_file}' || (test -f {alt_service_file} && echo '{alt_service_file}' || echo '')"
            stdin, stdout, stderr = ssh.exec_command(check_cmd, timeout=5)
            actual_service_file = stdout.read().decode('utf-8').strip()
            
            if not actual_service_file:
                logger.warning(f"Service file not found for {exporter_type} on {node_ip}")
                return False
            
            # Read current service file
            read_cmd = f"sudo cat {actual_service_file}"
            stdin, stdout, stderr = ssh.exec_command(read_cmd, timeout=5)
            service_content = stdout.read().decode('utf-8')
            
            # Modify ExecStart to bind to 0.0.0.0
            # For node_exporter: --web.listen-address=0.0.0.0:9100
            # For postgres_exporter: --web.listen-address=0.0.0.0:9187
            # For redis_exporter: --web.listen-address=0.0.0.0:9121
            
            new_content = service_content
            port_to_use = target_port or current_port or (
                9100 if exporter_type == "node_exporter"
                else 9187 if exporter_type == "postgres_exporter"
                else 9104 if exporter_type == "mysqld_exporter"
                else 9121
            )
            
            # Replace localhost/127.0.0.1 binding with 0.0.0.0
            import re
            # Pattern for --web.listen-address=127.0.0.1:PORT or --web.listen-address=localhost:PORT
            pattern = r'--web\.listen-address=([^\s]+)'
            replacement = f'--web.listen-address={target_bind}:{port_to_use}'
            
            if re.search(pattern, new_content):
                new_content = re.sub(pattern, replacement, new_content)
            else:
                # If no --web.listen-address found, add it
                # Find ExecStart line and add the flag
                execstart_pattern = r'(ExecStart=[^\n]+)'
                if re.search(execstart_pattern, new_content):
                    new_content = re.sub(
                        execstart_pattern,
                        lambda m: m.group(1) + f' --web.listen-address={target_bind}:{port_to_use}',
                        new_content
                    )
            
            # Write modified service file
            import tempfile
            with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.service') as tmp_file:
                tmp_file.write(new_content)
                tmp_file_path = tmp_file.name
            
            # Copy to remote
            sftp = ssh.open_sftp()
            remote_tmp = f"/tmp/{service_name}.service.new"
            sftp.put(tmp_file_path, remote_tmp)
            sftp.close()
            os.unlink(tmp_file_path)
            
            # Move to final location
            move_cmd = f"sudo mv {remote_tmp} {actual_service_file}"
            stdin, stdout, stderr = ssh.exec_command(move_cmd, timeout=5)
            exit_status = stdout.channel.recv_exit_status()
            
            if exit_status != 0:
                error = stderr.read().decode('utf-8')
                logger.warning(f"Failed to update service file: {error}")
                return False
            
            # Reload systemd and restart service
            reload_cmd = "sudo systemctl daemon-reload"
            stdin, stdout, stderr = ssh.exec_command(reload_cmd, timeout=5)
            
            restart_cmd = f"sudo systemctl restart {service_name}"
            stdin, stdout, stderr = ssh.exec_command(restart_cmd, timeout=10)
            exit_status = stdout.channel.recv_exit_status()
            
            if exit_status == 0:
                print(f"[{datetime.now()}] ✅ Reconfigured {exporter_type} on {node_ip} to bind to {target_bind}:{port_to_use}")
                return True
            else:
                error = stderr.read().decode('utf-8')
                logger.warning(f"Failed to restart {exporter_type} on {node_ip}: {error}")
                return False
        
        finally:
            ssh.close()
        
    except Exception as e:
        logger.warning(f"Failed to reconfigure {exporter_type} on {node_ip}: {e}")
        return False


def _install_exporters(
    db: Session,
    cluster: Cluster,
    nodes: list,
    ssh_config: Dict[str, Any],
    engine: str,
    log_capture: LogCapture,
    payload: Optional[Dict[str, Any]] = None,
    *,
    strict: bool = False,
):
    """
    Install or reconfigure monitoring exporters on nodes.
    
    This will:
    1. Detect existing exporters (including PMM agents)
    2. Reconfigure existing exporters to bind to 0.0.0.0 if they're bound to localhost
    3. Install missing exporters using Ansible
    
    Uses AnsibleRunner to ensure consistent installation method with provisioned clusters.
    """
    print(f"[{datetime.now()}] Checking and configuring monitoring exporters...")
    payload = payload or {}
    
    try:
        # Get node IPs
        node_ips = [node.ip for node in nodes if node.ip]
        if not node_ips:
            print(f"[{datetime.now()}] WARNING: No valid node IPs found, skipping exporter installation")
            return
        
        print(f"[{datetime.now()}] Target nodes: {node_ips}")
        
        # Step 1: Detect existing exporters on each node
        exporters_to_install = {
            "node_exporter": [],
            "postgres_exporter": [],
            "mysqld_exporter": [],
            "redis_exporter": [],
            "clickhouse_exporter": [],
            "mongodb_exporter": [],
            "haproxy_exporter": [],
            "pgbouncer_exporter": [],
        }
        exporters_to_reconfigure = []
        
        for node in nodes:
            if not node.ip:
                continue
            
            print(f"[{datetime.now()}] Detecting exporters on node {node.ip}...")
            detection = _detect_existing_exporters(node.ip, ssh_config, engine)
            
            # Check if PMM agent is running
            if detection.get("pmm_agent"):
                print(f"[{datetime.now()}] ⚠️  PMM agent detected on {node.ip} (port 42000, binding to localhost)")
                print(f"[{datetime.now()}]    Note: PMM exporters are typically managed by PMM server.")
                print(f"[{datetime.now()}]    Consider using PMM exporters or installing standalone exporters.")
            
            # Check node_exporter
            if detection.get("node_exporter"):
                bind_addr = detection.get("binding_addresses", {}).get("node_exporter", "127.0.0.1")
                port = detection.get("existing_ports", {}).get("node_exporter", 9100)
                if bind_addr in ["127.0.0.1", "localhost"]:
                    print(f"[{datetime.now()}]   Found node_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9100")
                    exporters_to_reconfigure.append({
                        "node": node,
                        "type": "node_exporter",
                        "current_bind": bind_addr,
                        "current_port": port,
                        "target_port": 9100
                    })
                else:
                    print(f"[{datetime.now()}]   ✅ node_exporter already bound to {bind_addr}:{port}")
            else:
                exporters_to_install["node_exporter"].append(node)
            
            # Check postgres_exporter (PostgreSQL only). A dedicated PgBouncer node
            # has no local postmaster, so it gets pgbouncer_exporter instead.
            if ("postgres" in engine.lower() or "timescale" in engine.lower()) and (node.role or "").lower() != "pgbouncer":
                if detection.get("postgres_exporter"):
                    bind_addr = detection.get("binding_addresses", {}).get("postgres_exporter", "127.0.0.1")
                    port = detection.get("existing_ports", {}).get("postgres_exporter", 9187)
                    if bind_addr in ["127.0.0.1", "localhost"]:
                        print(f"[{datetime.now()}]   Found postgres_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9187")
                        exporters_to_reconfigure.append({
                            "node": node,
                            "type": "postgres_exporter",
                            "current_bind": bind_addr,
                            "current_port": port,
                            "target_port": 9187
                        })
                    else:
                        print(f"[{datetime.now()}]   ✅ postgres_exporter already bound to {bind_addr}:{port}")
                else:
                    exporters_to_install["postgres_exporter"].append(node)

            # Check mysqld_exporter (MySQL family)
            if _is_mysql_engine(engine):
                if detection.get("mysqld_exporter"):
                    bind_addr = detection.get("binding_addresses", {}).get("mysqld_exporter", "127.0.0.1")
                    port = detection.get("existing_ports", {}).get("mysqld_exporter", 9104)
                    if bind_addr in ["127.0.0.1", "localhost"]:
                        print(f"[{datetime.now()}]   Found mysqld_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9104")
                        exporters_to_reconfigure.append({
                            "node": node,
                            "type": "mysqld_exporter",
                            "current_bind": bind_addr,
                            "current_port": port,
                            "target_port": 9104
                        })
                    else:
                        print(f"[{datetime.now()}]   ✅ mysqld_exporter already bound to {bind_addr}:{port}")
                else:
                    exporters_to_install["mysqld_exporter"].append(node)
            
            # Check redis_exporter (Redis only)
            if _is_redis_engine(engine):
                if detection.get("redis_exporter"):
                    bind_addr = detection.get("binding_addresses", {}).get("redis_exporter", "127.0.0.1")
                    port = detection.get("existing_ports", {}).get("redis_exporter", 9121)
                    if bind_addr in ["127.0.0.1", "localhost"]:
                        print(f"[{datetime.now()}]   Found redis_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9121")
                        exporters_to_reconfigure.append({
                            "node": node,
                            "type": "redis_exporter",
                            "current_bind": bind_addr,
                            "current_port": port,
                            "target_port": 9121
                        })
                    else:
                        print(f"[{datetime.now()}]   ✅ redis_exporter already bound to {bind_addr}:{port}")
                else:
                    exporters_to_install["redis_exporter"].append(node)

            if "clickhouse" in engine.lower():
                if detection.get("clickhouse_exporter"):
                    bind_addr = detection.get("binding_addresses", {}).get("clickhouse_exporter", "127.0.0.1")
                    port = detection.get("existing_ports", {}).get("clickhouse_exporter", 9363)
                    if bind_addr in ["127.0.0.1", "localhost"]:
                        print(f"[{datetime.now()}]   Found clickhouse_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9363")
                        exporters_to_reconfigure.append({
                            "node": node,
                            "type": "clickhouse_exporter",
                            "current_bind": bind_addr,
                            "current_port": port,
                            "target_port": 9363,
                        })
                    else:
                        print(f"[{datetime.now()}]   ✅ clickhouse_exporter already bound to {bind_addr}:{port}")
                else:
                    exporters_to_install["clickhouse_exporter"].append(node)

            if "mongo" in engine.lower():
                if detection.get("mongodb_exporter"):
                    bind_addr = detection.get("binding_addresses", {}).get("mongodb_exporter", "127.0.0.1")
                    port = detection.get("existing_ports", {}).get("mongodb_exporter", 9216)
                    if bind_addr in ["127.0.0.1", "localhost"]:
                        print(f"[{datetime.now()}]   Found mongodb_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9216")
                        exporters_to_reconfigure.append({
                            "node": node,
                            "type": "mongodb_exporter",
                            "current_bind": bind_addr,
                            "current_port": port,
                            "target_port": 9216,
                        })
                    else:
                        print(f"[{datetime.now()}]   ✅ mongodb_exporter already bound to {bind_addr}:{port}")
                else:
                    exporters_to_install["mongodb_exporter"].append(node)

            if _node_runs_haproxy(node, cluster):
                if detection.get("haproxy_exporter"):
                    bind_addr = detection.get("binding_addresses", {}).get("haproxy_exporter", "127.0.0.1")
                    port = detection.get("existing_ports", {}).get("haproxy_exporter", 9101)
                    if bind_addr in ["127.0.0.1", "localhost"]:
                        print(f"[{datetime.now()}]   Found haproxy_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9101")
                        exporters_to_reconfigure.append({
                            "node": node,
                            "type": "haproxy_exporter",
                            "current_bind": bind_addr,
                            "current_port": port,
                            "target_port": 9101,
                        })
                    else:
                        print(f"[{datetime.now()}]   ✅ haproxy_exporter already bound to {bind_addr}:{port}")
                else:
                    print(f"[{datetime.now()}]   HAProxy present on {node.ip} but :9101 is not listening; will install haproxy_exporter")
                    exporters_to_install["haproxy_exporter"].append(node)

            if _node_runs_pgbouncer(node, cluster):
                if detection.get("pgbouncer_exporter"):
                    bind_addr = detection.get("binding_addresses", {}).get("pgbouncer_exporter", "127.0.0.1")
                    port = detection.get("existing_ports", {}).get("pgbouncer_exporter", 9127)
                    if bind_addr in ["127.0.0.1", "localhost"]:
                        print(f"[{datetime.now()}]   Found pgbouncer_exporter bound to {bind_addr}:{port}, will reconfigure to 0.0.0.0:9127")
                        exporters_to_reconfigure.append({
                            "node": node,
                            "type": "pgbouncer_exporter",
                            "current_bind": bind_addr,
                            "current_port": port,
                            "target_port": 9127,
                        })
                    else:
                        print(f"[{datetime.now()}]   ✅ pgbouncer_exporter already bound to {bind_addr}:{port}")
                else:
                    print(f"[{datetime.now()}]   PgBouncer present on {node.ip} but :9127 is not listening; will install pgbouncer_exporter")
                    exporters_to_install["pgbouncer_exporter"].append(node)
        
        # Step 2: Reconfigure existing exporters that are bound to localhost
        for reconf in exporters_to_reconfigure:
            print(f"[{datetime.now()}] Reconfiguring {reconf['type']} on {reconf['node'].ip}...")
            success = _reconfigure_exporter_binding(
                reconf['node'].ip,
                ssh_config,
                reconf['type'],
                reconf['current_bind'],
                target_bind="0.0.0.0",
                current_port=reconf['current_port'],
                target_port=reconf['target_port']
            )
            if not success:
                print(f"[{datetime.now()}] ⚠️  Failed to reconfigure {reconf['type']} on {reconf['node'].ip}, will try to install new one")
                exporters_to_install[reconf['type']].append(reconf['node'])
        
        # Step 3: Install missing exporters
        mysql_nodes = list(exporters_to_install.get("mysqld_exporter") or [])
        redis_nodes = list(exporters_to_install.get("redis_exporter") or [])
        clickhouse_nodes = list(exporters_to_install.get("clickhouse_exporter") or [])
        mongo_nodes = list(exporters_to_install.get("mongodb_exporter") or [])
        haproxy_nodes = list(exporters_to_install.get("haproxy_exporter") or [])
        pgbouncer_nodes = list(exporters_to_install.get("pgbouncer_exporter") or [])
        # redis_exporter and mongodb_exporter are installed via SSH
        ansible_needed = bool(
            exporters_to_install.get("node_exporter")
            or exporters_to_install.get("postgres_exporter")
            or clickhouse_nodes
            or haproxy_nodes
            or pgbouncer_nodes
        )

        if not ansible_needed and not mysql_nodes and not redis_nodes and not mongo_nodes:
            print(f"[{datetime.now()}] ✅ All exporters are already installed and properly configured")
            return

        exporter_vars: Dict[str, Any] = {
            "prometheus_exporter_install_node": bool(exporters_to_install.get("node_exporter")),
            "prometheus_exporter_install_postgres": False,
            "prometheus_exporter_install_redis": False,
            "node_exporter_enable_systemd_collector": True,
        }
        # If postgres/redis exporters missing, install via Ansible role (includes node if needed)
        if exporters_to_install.get("postgres_exporter") or (
            ("postgres" in engine.lower() or "timescale" in engine.lower())
            and exporters_to_install.get("node_exporter")
        ):
            # When installing PG exporter, also ensure node_exporter on those hosts
            if exporters_to_install.get("postgres_exporter") or exporters_to_install.get("node_exporter"):
                exporter_vars["prometheus_exporter_install_node"] = True
        if exporters_to_install.get("node_exporter") and (
            _is_mysql_engine(engine)
            or "clickhouse" in engine.lower()
            or "mongo" in engine.lower()
            or _is_redis_engine(engine)
        ):
            exporter_vars["prometheus_exporter_install_node"] = True

        if "postgres" in engine.lower() or "timescale" in engine.lower():
            exporter_vars["prometheus_exporter_install_postgres"] = bool(
                exporters_to_install.get("postgres_exporter")
            )
            db_port = 5432
            db_user = (
                payload.get("db_user")
                or (cluster.labels or {}).get("db_user")
                or (cluster.labels or {}).get("postgres_user")
                or "postgres"
            )
            try:
                from ..services.connection_manager import resolve_db_password, load_cluster_db_secret

                secret = load_cluster_db_secret(cluster)
                if secret:
                    db_user = secret.get("username") or db_user
                    if secret.get("database"):
                        db_name_from_vault = secret.get("database")
                    else:
                        db_name_from_vault = None
                else:
                    db_name_from_vault = None
                db_password = resolve_db_password(cluster, payload) or ""
            except Exception:
                db_password = payload.get("db_password") or ""
                db_name_from_vault = None
            db_name = (
                db_name_from_vault
                or payload.get("database")
                or (cluster.labels or {}).get("database")
                or "postgres"
            )
            if nodes and isinstance(getattr(nodes[0], "labels", None), dict):
                db_port = int(nodes[0].labels.get("port", db_port) or db_port)

            user_q = quote_plus(str(db_user))
            pass_q = quote_plus(str(db_password)) if db_password else ""
            auth = f"{user_q}:{pass_q}" if pass_q else user_q
            exporter_vars["postgres_exporter_data_source"] = (
                f"postgresql://{auth}@localhost:{db_port}/{db_name}?sslmode=disable"
            )
            exporter_vars["postgres_exporter_port"] = 9187
            if exporter_vars["prometheus_exporter_install_postgres"] and not db_password:
                print(
                    f"[{datetime.now()}] WARNING: No DB password for postgres_exporter DSN; "
                    "pg_up may stay 0 until credentials are set."
                )
        elif _is_redis_engine(engine):
            if exporters_to_install.get("redis_exporter"):
                exporter_vars["prometheus_exporter_install_redis"] = True
            redis_port = 6379
            if nodes and hasattr(nodes[0], "labels") and isinstance(nodes[0].labels, dict):
                redis_port = int(nodes[0].labels.get("port", 6379))
            clabels = cluster.labels if isinstance(cluster.labels, dict) else {}
            redis_password = (
                payload.get("db_password")
                or payload.get("redis_password")
                or clabels.get("redis_password")
                or clabels.get("db_password")
                or ""
            )
            exporter_vars["redis_exporter_port"] = 9121
            exporter_vars["redis_port"] = redis_port
            exporter_vars["redis_password"] = redis_password
            if redis_password:
                print(f"[{datetime.now()}] redis_exporter will use AUTH (password set)")
            else:
                print(f"[{datetime.now()}] redis_exporter: no password (open Redis or set db_password on import)")
        elif "clickhouse" in engine.lower():
            if clickhouse_nodes:
                exporter_vars["prometheus_exporter_install_clickhouse"] = True
            clabels = cluster.labels if isinstance(cluster.labels, dict) else {}
            ch_user = (
                payload.get("db_user")
                or clabels.get("clickhouse_user")
                or clabels.get("db_user")
                or "default"
            )
            ch_password = (
                payload.get("db_password")
                or clabels.get("clickhouse_password")
                or clabels.get("db_password")
                or ""
            )
            http_port = 8123
            if nodes and isinstance(getattr(nodes[0], "labels", None), dict):
                http_port = int(nodes[0].labels.get("clickhouse_http_port") or http_port)
            user_q = quote_plus(str(ch_user))
            if ch_password:
                scrape = f"http://{user_q}:{quote_plus(str(ch_password))}@127.0.0.1:{http_port}"
            elif ch_user and ch_user != "default":
                scrape = f"http://{user_q}@127.0.0.1:{http_port}"
            else:
                scrape = f"http://127.0.0.1:{http_port}"
            exporter_vars["clickhouse_exporter_scrape_uri"] = scrape
            exporter_vars["clickhouse_exporter_port"] = 9363
            print(f"[{datetime.now()}] clickhouse_exporter scrape {scrape.split('@')[-1]}")

        if haproxy_nodes:
            exporter_vars["prometheus_exporter_install_haproxy"] = True
            stats_port = _haproxy_stats_port(haproxy_nodes[0], cluster)
            exporter_vars["haproxy_exporter_scrape_uri"] = f"http://127.0.0.1:{stats_port}/stats;csv"
            exporter_vars["haproxy_exporter_port"] = 9101
            print(
                f"[{datetime.now()}] haproxy_exporter on {[n.ip for n in haproxy_nodes]} "
                f"scrape :{stats_port}/stats"
            )

        pgbouncer_host_vars: Dict[str, Dict[str, Any]] = {}
        if pgbouncer_nodes:
            for n in pgbouncer_nodes:
                if not n.ip:
                    continue
                pgbouncer_host_vars[n.ip] = {
                    "prometheus_exporter_install_pgbouncer": True,
                    "pgbouncer_exporter_port": 9127,
                    "pgbouncer_exporter_connection_string": _pgbouncer_exporter_dsn(n, cluster, payload),
                }
            print(
                f"[{datetime.now()}] pgbouncer_exporter on {list(pgbouncer_host_vars)} "
                f"pool :{_pgbouncer_listen_port(pgbouncer_nodes[0], cluster)}"
            )

        if ansible_needed:
            ansible_vars = {
                "ansible_user": ssh_config.get("user", "root"),
                "ansible_ssh_private_key_file": os.path.expanduser(ssh_config["key_path"])
                if ssh_config.get("key_path")
                else None,
                "ansible_ssh_pass": ssh_config.get("password"),
                "ansible_ssh_port": ssh_config.get("port", 22),
                "ansible_become": True,
                "ansible_become_method": "sudo",
            }
            ansible_vars = {k: v for k, v in ansible_vars.items() if v is not None}
            ansible_vars.update(exporter_vars)

            # Inventory: hosts that need ansible-managed exporters
            ansible_hosts = sorted(
                {
                    n.ip
                    for key in ("node_exporter", "postgres_exporter", "redis_exporter", "clickhouse_exporter", "haproxy_exporter", "pgbouncer_exporter")
                    for n in (exporters_to_install.get(key) or [])
                    if n.ip
                }
            )
            if not ansible_hosts:
                ansible_hosts = node_ips

            print(f"[{datetime.now()}] Installing via Ansible on: {ansible_hosts}")
            print(f"   - node_exporter: {exporter_vars['prometheus_exporter_install_node']}")
            if exporter_vars.get("prometheus_exporter_install_postgres"):
                print(f"   - postgres_exporter: True")
            if exporter_vars.get("prometheus_exporter_install_clickhouse"):
                print(f"   - clickhouse_exporter: True")
            if exporter_vars.get("prometheus_exporter_install_haproxy"):
                print(f"   - haproxy_exporter: True")
            if pgbouncer_host_vars:
                print(f"   - pgbouncer_exporter: {list(pgbouncer_host_vars)}")

            ans = AnsibleRunner(inventory=ansible_hosts)
            result = ans.configure(
                roles=["prometheus_exporters"],
                vars=ansible_vars,
                host_vars=pgbouncer_host_vars or None,
            )
            if not result.get("configured", False):
                error_msg = result.get("error", "Ansible exporter installation failed")
                print(f"[{datetime.now()}] WARNING: Failed to install exporters: {error_msg}")
                logger.warning(f"Failed to install exporters: {error_msg}")
                if strict:
                    raise RuntimeError(error_msg)
            else:
                print(f"[{datetime.now()}] ✅ Ansible exporters installed successfully")
                dsn = exporter_vars.get("postgres_exporter_data_source")
                if dsn and ("postgres" in engine.lower() or "timescale" in engine.lower()):
                    for nip in ansible_hosts:
                        ok = _apply_postgres_exporter_dsn(nip, ssh_config, dsn)
                        print(
                            f"[{datetime.now()}] postgres_exporter DSN on {nip}: "
                            f"{'ok' if ok else 'FAILED'}"
                        )

        # Step 4: mysqld_exporter via SSH (not in prometheus_exporters role)
        if mysql_nodes:
            mon_user = "monitoring"
            try:
                from ..services.connection_manager import resolve_db_password, load_cluster_db_secret

                vault_secret = load_cluster_db_secret(cluster) or {}
                admin_pass = (
                    resolve_db_password(cluster, payload)
                    or ""
                )
                mon_pass = (
                    payload.get("monitoring_password")
                    or vault_secret.get("mysql_monitoring_password")
                    or (cluster.labels or {}).get("monitoring_password")
                    or admin_pass
                    or ""
                )
                admin_user = (
                    payload.get("db_user")
                    or vault_secret.get("username")
                    or (cluster.labels or {}).get("db_user")
                    or (cluster.labels or {}).get("mysql_user")
                    or "root"
                )
            except Exception:
                mon_pass = (
                    payload.get("monitoring_password")
                    or payload.get("db_password")
                    or ""
                )
                admin_user = (
                    payload.get("db_user")
                    or (cluster.labels or {}).get("db_user")
                    or (cluster.labels or {}).get("mysql_user")
                    or "root"
                )
                admin_pass = payload.get("db_password") or ""
            mysql_port = _default_db_port(engine)
            if nodes and isinstance(getattr(nodes[0], "labels", None), dict):
                mysql_port = int(nodes[0].labels.get("port", mysql_port) or mysql_port)

            print(f"[{datetime.now()}] Installing mysqld_exporter on {[n.ip for n in mysql_nodes]}")
            for node in mysql_nodes:
                ok = _install_mysqld_exporter_ssh(
                    node.ip,
                    ssh_config,
                    admin_user=admin_user,
                    admin_password=admin_pass,
                    monitoring_user=mon_user,
                    monitoring_password=mon_pass or admin_pass,
                    mysql_port=mysql_port,
                )
                print(
                    f"[{datetime.now()}] mysqld_exporter on {node.ip}: "
                    f"{'ok' if ok else 'FAILED'}"
                )

        # Step 5: redis_exporter via SSH (role has no Redis install tasks)
        if redis_nodes:
            clabels = cluster.labels if isinstance(cluster.labels, dict) else {}
            redis_password = (
                payload.get("db_password")
                or payload.get("redis_password")
                or clabels.get("redis_password")
                or clabels.get("db_password")
                or ""
            )
            if not (redis_password or "").strip():
                redis_password = _read_redis_requirepass(redis_nodes[0].ip, ssh_config)
                if redis_password and not (clabels.get("redis_password") or clabels.get("db_password")):
                    saved = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
                    saved["redis_password"] = redis_password
                    cluster.labels = saved
                    flag_modified(cluster, "labels")
                    db.commit()
                    clabels = saved
                    print(f"[{datetime.now()}] Stored Redis requirepass from the host for later operations")
            redis_port = 6379
            if nodes and isinstance(getattr(nodes[0], "labels", None), dict):
                redis_port = int(nodes[0].labels.get("port", redis_port) or redis_port)
            print(f"[{datetime.now()}] Installing redis_exporter on {[n.ip for n in redis_nodes]}")
            for node in redis_nodes:
                ok = _install_redis_exporter_ssh(
                    node.ip,
                    ssh_config,
                    redis_port=redis_port,
                    redis_password=redis_password,
                )
                print(
                    f"[{datetime.now()}] redis_exporter on {node.ip}: "
                    f"{'ok' if ok else 'FAILED'}"
                )
                if strict and not ok:
                    raise RuntimeError(f"redis_exporter install failed on {node.ip}")

        # Step 6: mongodb_exporter via SSH (replicaset role would reinstall mongod)
        if mongo_nodes:
            clabels = cluster.labels if isinstance(cluster.labels, dict) else {}
            mongo_user = (
                payload.get("db_user")
                or clabels.get("mongodb_user")
                or clabels.get("db_user")
                or ""
            )
            mongo_password = (
                payload.get("db_password")
                or clabels.get("mongodb_password")
                or clabels.get("db_password")
                or ""
            )
            mongo_port = 27017
            if nodes and isinstance(getattr(nodes[0], "labels", None), dict):
                mongo_port = int(nodes[0].labels.get("port", mongo_port) or mongo_port)
            print(f"[{datetime.now()}] Installing mongodb_exporter on {[n.ip for n in mongo_nodes]}")
            for node in mongo_nodes:
                ok = _install_mongodb_exporter_ssh(
                    node.ip,
                    ssh_config,
                    mongo_port=mongo_port,
                    mongo_user=mongo_user,
                    mongo_password=mongo_password,
                )
                print(
                    f"[{datetime.now()}] mongodb_exporter on {node.ip}: "
                    f"{'ok' if ok else 'FAILED'}"
                )
                if strict and not ok:
                    raise RuntimeError(f"mongodb_exporter install failed on {node.ip}")
        
    except Exception as e:
        print(f"[{datetime.now()}] WARNING: Failed to install exporters: {e}")
        logger.warning(f"Failed to install exporters: {e}", exc_info=True)
        if strict:
            raise
        # Don't fail the import if exporters fail - cluster can still be imported


def _exporter_os_prelude(service_user: str) -> str:
    """
    Shell that detects the host OS and init system, installs curl/tar with that
    distro's package manager, and creates the exporter system user.
    Sets OS_FAMILY (debian|redhat|suse|alpine|unknown) and INIT_SYSTEM
    (systemd|openrc|sysv|unknown).
    """
    user = service_user.replace("'", "")
    return f"""
if [ -r /etc/os-release ]; then
  . /etc/os-release
fi
ID_L=$(printf '%s %s' "${{ID:-}}" "${{ID_LIKE:-}}" | tr '[:upper:]' '[:lower:]')
case "$ID_L" in
  *debian*|*ubuntu*|*raspbian*|*linuxmint*) OS_FAMILY=debian ;;
  *rhel*|*centos*|*fedora*|*rocky*|*alma*|*amazon*|*ol*) OS_FAMILY=redhat ;;
  *suse*|*sles*|*opensuse*) OS_FAMILY=suse ;;
  *alpine*) OS_FAMILY=alpine ;;
  *) OS_FAMILY=unknown ;;
esac
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  INIT_SYSTEM=systemd
elif command -v rc-service >/dev/null 2>&1; then
  INIT_SYSTEM=openrc
elif [ -d /etc/init.d ]; then
  INIT_SYSTEM=sysv
else
  INIT_SYSTEM=unknown
fi
echo "DETECTED_OS family=$OS_FAMILY init=$INIT_SYSTEM id=${{ID:-unknown}} version=${{VERSION_ID:-unknown}} arch=$(uname -m)"

_have_fetch() {{ command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1; }}
if ! _have_fetch || ! command -v tar >/dev/null 2>&1; then
  case "$OS_FAMILY" in
    debian)
      sudo DEBIAN_FRONTEND=noninteractive apt-get update -qq
      sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl tar ca-certificates
      ;;
    redhat)
      if command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y curl tar ca-certificates
      else
        sudo yum install -y curl tar ca-certificates
      fi
      ;;
    suse)
      sudo zypper --non-interactive install -y curl tar ca-certificates
      ;;
    alpine)
      sudo apk add --no-cache curl tar ca-certificates
      ;;
    *)
      echo "Unsupported OS for exporter prerequisites (id=${{ID:-unknown}}). Need curl and tar." >&2
      exit 1
      ;;
  esac
fi

if ! id '{user}' >/dev/null 2>&1; then
  if [ "$OS_FAMILY" = alpine ]; then
    sudo adduser -S -D -H -s /sbin/nologin '{user}' || true
  else
    sudo useradd --system --no-create-home --shell /usr/sbin/nologin '{user}' || true
  fi
fi
"""


def _enable_exporter_service_shell(
    name: str,
    exec_start: str,
    user: str,
    *,
    after: str = "network-online.target",
    extra_unit_lines: str = "",
) -> str:
    """Shell that enables an exporter unit on systemd or OpenRC."""
    return f"""
enable_exporter_{name}() {{
  if [ "$INIT_SYSTEM" = systemd ]; then
    sudo tee /etc/systemd/system/{name}.service >/dev/null <<'UNIT'
[Unit]
Description=Prometheus {name}
Wants=network-online.target
After={after}

[Service]
User={user}
Group={user}
Type=simple
{extra_unit_lines}ExecStart={exec_start}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
    sudo systemctl daemon-reload
    sudo systemctl enable {name}
    sudo systemctl restart {name}
    systemctl is-active {name}
  elif [ "$INIT_SYSTEM" = openrc ]; then
    sudo tee /etc/init.d/{name} >/dev/null <<'EOF'
#!/sbin/openrc-run
name="{name}"
description="Prometheus {name}"
command="{exec_start.split()[0]}"
command_args="{exec_start.split(' ', 1)[1] if ' ' in exec_start else ''}"
command_user="{user}"
command_background=true
pidfile="/run/{name}.pid"
depend() {{
  need net
}}
EOF
    sudo chmod 755 /etc/init.d/{name}
    sudo rc-update add {name} default || true
    sudo rc-service {name} restart
    sudo rc-service {name} status
  else
    echo "No supported service manager (init=$INIT_SYSTEM) on this OS" >&2
    exit 1
  fi
}}
enable_exporter_{name}
"""


def _install_mysqld_exporter_ssh(
    node_ip: str,
    ssh_config: Dict[str, Any],
    *,
    admin_user: str,
    admin_password: str,
    monitoring_user: str = "monitoring",
    monitoring_password: str,
    mysql_port: int = 3306,
    exporter_port: int = 9104,
) -> bool:
    """
    Install mysqld_exporter on a host: create monitoring user (best-effort),
    download binary, write .my.cnf, enable systemd unit.
    """
    if not DISCOVERY_PARAMIKO_AVAILABLE:
        return False
    try:
        import paramiko
        import shlex

        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs = {
            "hostname": node_ip,
            "port": ssh_config.get("port", 22),
            "username": ssh_config.get("user"),
            "timeout": 20,
        }
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config["key_path"])
            if os.path.exists(key_path):
                connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        ssh.connect(**connect_kwargs)
        try:
            mon_pass_sql = (monitoring_password or "").replace("\\", "\\\\").replace("'", "''")
            admin_pass_q = shlex.quote(admin_password or "")
            admin_user_q = shlex.quote(admin_user or "root")
            # Prefer TCP with provided admin creds; fall back to sudo socket.
            prelude = _exporter_os_prelude("prometheus")
            exporter_bin = (
                f"/usr/local/bin/mysqld_exporter "
                f"--config.my-cnf=/var/lib/prometheus/.my.cnf "
                f"--web.listen-address=0.0.0.0:{exporter_port}"
            )
            enable_unit = _enable_exporter_service_shell(
                "mysqld_exporter",
                exporter_bin,
                "prometheus",
                extra_unit_lines="WorkingDirectory=/var/lib/prometheus\n",
            )
            script = f"""
set -eu
{prelude}
ARCH=$(uname -m)
case "$ARCH" in
  aarch64|arm64) EXP_ARCH=arm64 ;;
  x86_64|amd64) EXP_ARCH=amd64 ;;
  *) echo "Unsupported CPU arch $ARCH" >&2; exit 1 ;;
esac
VER=0.15.1
URL="https://github.com/prometheus/mysqld_exporter/releases/download/v${{VER}}/mysqld_exporter-${{VER}}.linux-${{EXP_ARCH}}.tar.gz"
TMP=/tmp/mysqld_exporter_${{VER}}
sudo mkdir -p "$TMP" /var/lib/prometheus /usr/local/bin
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$URL" -o /tmp/mysqld_exporter.tgz
else
  wget -qO /tmp/mysqld_exporter.tgz "$URL"
fi
sudo tar -xzf /tmp/mysqld_exporter.tgz -C "$TMP" --strip-components=1
sudo install -m 0755 "$TMP/mysqld_exporter" /usr/local/bin/mysqld_exporter
sudo chown prometheus:prometheus /var/lib/prometheus || true

# Ensure monitoring user (best-effort)
run_mysql() {{
  if [ -n {admin_pass_q} ]; then
    mysql -h 127.0.0.1 -P {mysql_port} -u {admin_user_q} -p{admin_pass_q} "$@" 
  else
    sudo mysql "$@" || sudo mariadb "$@"
  fi
}}
run_mysql -e "CREATE USER IF NOT EXISTS '{monitoring_user}'@'localhost' IDENTIFIED BY '{mon_pass_sql}';" || true
run_mysql -e "CREATE USER IF NOT EXISTS '{monitoring_user}'@'127.0.0.1' IDENTIFIED BY '{mon_pass_sql}';" || true
run_mysql -e "ALTER USER '{monitoring_user}'@'localhost' IDENTIFIED BY '{mon_pass_sql}';" || true
run_mysql -e "ALTER USER '{monitoring_user}'@'127.0.0.1' IDENTIFIED BY '{mon_pass_sql}';" || true
run_mysql -e "GRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO '{monitoring_user}'@'localhost';" || true
run_mysql -e "GRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO '{monitoring_user}'@'127.0.0.1';" || true
run_mysql -e "FLUSH PRIVILEGES;" || true

sudo tee /var/lib/prometheus/.my.cnf >/dev/null <<CNF
[client]
user={monitoring_user}
password="{mon_pass_sql}"
host=127.0.0.1
port={mysql_port}
CNF
sudo chown prometheus:prometheus /var/lib/prometheus/.my.cnf
sudo chmod 600 /var/lib/prometheus/.my.cnf

{enable_unit}
sleep 2
curl -sf "http://127.0.0.1:{exporter_port}/metrics" >/tmp/mysqld_exporter_metrics.out || true
grep -q 'mysql_up' /tmp/mysqld_exporter_metrics.out && echo METRICS_OK || echo METRICS_WAIT
"""
            stdin, stdout, stderr = ssh.exec_command(script, timeout=180)
            code = stdout.channel.recv_exit_status()
            out = (stdout.read() or b"").decode("utf-8", errors="replace")
            err = (stderr.read() or b"").decode("utf-8", errors="replace")
            if code != 0:
                logger.warning("mysqld_exporter install on %s failed (%s): %s %s", node_ip, code, out, err)
                return False
            return "active" in out
        finally:
            ssh.close()
    except Exception as e:
        logger.warning("mysqld_exporter install on %s error: %s", node_ip, e)
        return False


def _apply_postgres_exporter_dsn(
    node_ip: str,
    ssh_config: Dict[str, Any],
    dsn: str,
) -> bool:
    """Force DATA_SOURCE_NAME on remote postgres_exporter (systemd + /etc/default)."""
    if not DISCOVERY_PARAMIKO_AVAILABLE or not dsn:
        return False
    try:
        import paramiko

        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs = {
            "hostname": node_ip,
            "port": ssh_config.get("port", 22),
            "username": ssh_config.get("user"),
            "timeout": 15,
        }
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config["key_path"])
            if os.path.exists(key_path):
                connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        ssh.connect(**connect_kwargs)
        try:
            # Escape for single-quoted remote shell
            dsn_q = dsn.replace("'", "'\"'\"'")
            script = f"""
set -e
DSN='{dsn_q}'
if [ -r /etc/os-release ]; then . /etc/os-release; fi
ID_L=$(printf '%s %s' "${{ID:-}}" "${{ID_LIKE:-}}" | tr '[:upper:]' '[:lower:]')
case "$ID_L" in
  *rhel*|*centos*|*fedora*|*rocky*|*alma*|*amazon*) ENV_FILE=/etc/sysconfig/prometheus-postgres-exporter ;;
  *) ENV_FILE=/etc/default/prometheus-postgres-exporter ;;
esac
sudo mkdir -p "$(dirname "$ENV_FILE")"
if [ -f "$ENV_FILE" ] && grep -q '^DATA_SOURCE_NAME=' "$ENV_FILE"; then
  sudo sed -i "s|^DATA_SOURCE_NAME=.*|DATA_SOURCE_NAME=\\"$DSN\\"|" "$ENV_FILE"
else
  echo "DATA_SOURCE_NAME=\\"$DSN\\"" | sudo tee -a "$ENV_FILE" >/dev/null
fi
UNIT=$(systemctl list-units --all --type=service --no-legend 2>/dev/null | awk '/postgres.exporter|postgres_exporter/{{print $1; exit}}')
UNIT=${{UNIT:-prometheus-postgres-exporter.service}}
sudo mkdir -p /etc/systemd/system/${{UNIT}}.d
printf '[Service]\\nEnvironment=\\nEnvironment="DATA_SOURCE_NAME=%s"\\n' "$DSN" | sudo tee /etc/systemd/system/${{UNIT}}.d/dsn.conf >/dev/null
sudo systemctl daemon-reload
sudo systemctl restart "$UNIT"
sleep 1
systemctl is-active "$UNIT"
"""
            stdin, stdout, stderr = ssh.exec_command(script, timeout=60)
            exit_status = stdout.channel.recv_exit_status()
            out = (stdout.read() or b"").decode("utf-8", errors="replace")
            err = (stderr.read() or b"").decode("utf-8", errors="replace")
            if exit_status != 0:
                logger.warning("apply DSN on %s failed: %s %s", node_ip, out, err)
                return False
            return "active" in out
        finally:
            ssh.close()
    except Exception as e:
        logger.warning("apply DSN on %s error: %s", node_ip, e)
        return False


def _read_redis_requirepass(node_ip: str, ssh_config: Dict[str, Any]) -> str:
    """Read requirepass from redis.conf. Empty when Redis has no password."""
    if not DISCOVERY_PARAMIKO_AVAILABLE or not node_ip:
        return ""
    import paramiko

    ssh = None
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs: Dict[str, Any] = {
            "hostname": node_ip,
            "username": ssh_config.get("user", "ubuntu"),
            "port": int(ssh_config.get("port") or 22),
            "timeout": 20,
            "allow_agent": True,
            "look_for_keys": True,
        }
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config["key_path"])
            if os.path.exists(key_path):
                connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        ssh.connect(**connect_kwargs)
        _, stdout, _ = ssh.exec_command(
            "sudo awk '/^requirepass[[:space:]]/{print $2; exit}' "
            "/etc/redis/redis.conf /etc/valkey/valkey.conf 2>/dev/null",
            timeout=10,
        )
        return (stdout.read() or b"").decode("utf-8", errors="replace").strip()
    except Exception as e:
        logger.warning("Could not read Redis requirepass on %s: %s", node_ip, e)
        return ""
    finally:
        if ssh:
            ssh.close()


def _install_redis_exporter_ssh(
    node_ip: str,
    ssh_config: Dict[str, Any],
    *,
    redis_port: int = 6379,
    redis_password: str = "",
    exporter_port: int = 9121,
) -> bool:
    """Install oliver006/redis_exporter via SSH (systemd)."""
    if not DISCOVERY_PARAMIKO_AVAILABLE:
        return False
    import paramiko

    version = os.getenv("REDIS_EXPORTER_VERSION", "v1.62.0")
    ver = version.lstrip("v")
    ssh = None
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs: Dict[str, Any] = {
            "hostname": node_ip,
            "username": ssh_config.get("user", "ubuntu"),
            "port": int(ssh_config.get("port") or 22),
            "timeout": 20,
            "allow_agent": True,
            "look_for_keys": True,
        }
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config["key_path"])
            if os.path.exists(key_path):
                connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        ssh.connect(**connect_kwargs)
        if not (redis_password or "").strip():
            _, stdout, _ = ssh.exec_command(
                "sudo awk '/^requirepass[[:space:]]/{print $2; exit}' "
                "/etc/redis/redis.conf /etc/valkey/valkey.conf 2>/dev/null",
                timeout=10,
            )
            redis_password = (stdout.read() or b"").decode("utf-8", errors="replace").strip()
        pw = (redis_password or "").replace("'", "'\"'\"'")
        redis_addr = f"redis://127.0.0.1:{int(redis_port)}"
        pw_flag = f"--redis.password={pw}" if pw else ""
        exec_start = (
            f"/usr/local/bin/redis_exporter --web.listen-address=0.0.0.0:{exporter_port} "
            f"--redis.addr={redis_addr} {pw_flag}"
        ).strip()
        prelude = _exporter_os_prelude("redis_exporter")
        enable = _enable_exporter_service_shell(
            "redis_exporter",
            exec_start,
            "redis_exporter",
            after="network.target",
        )
        script = f"""
set -e
{prelude}
ARCH=$(uname -m)
case "$ARCH" in
  aarch64|arm64) ARCH=arm64 ;;
  x86_64|amd64) ARCH=amd64 ;;
  *) echo "Unsupported CPU arch $ARCH" >&2; exit 1 ;;
esac
VER="{ver}"
URL="https://github.com/oliver006/redis_exporter/releases/download/v${{VER}}/redis_exporter-v${{VER}}.linux-${{ARCH}}.tar.gz"
TMP=$(mktemp -d)
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$URL" -o "$TMP/re.tgz"
else
  wget -qO "$TMP/re.tgz" "$URL"
fi
tar -xzf "$TMP/re.tgz" -C "$TMP"
BIN=$(find "$TMP" -type f -name redis_exporter | head -1)
sudo install -m 0755 "$BIN" /usr/local/bin/redis_exporter
rm -rf "$TMP"
{enable}
sleep 2
curl -sf "http://127.0.0.1:{exporter_port}/metrics" | head -c 200 || true
"""
        stdin, stdout, stderr = ssh.exec_command(script, timeout=180)
        code = stdout.channel.recv_exit_status()
        out = (stdout.read() or b"").decode("utf-8", errors="replace")
        err = (stderr.read() or b"").decode("utf-8", errors="replace")
        if code != 0:
            logger.warning("redis_exporter install on %s failed (%s): %s %s", node_ip, code, out, err)
            return False
        return "active" in out
    except Exception as e:
        logger.warning("redis_exporter install on %s error: %s", node_ip, e)
        return False
    finally:
        if ssh:
            ssh.close()


def _install_mongodb_exporter_ssh(
    node_ip: str,
    ssh_config: Dict[str, Any],
    *,
    mongo_port: int = 27017,
    mongo_user: str = "",
    mongo_password: str = "",
    exporter_port: int = 9216,
) -> bool:
    """Install Percona mongodb_exporter via SSH. Does not touch mongod."""
    if not DISCOVERY_PARAMIKO_AVAILABLE:
        return False
    import paramiko

    version = os.getenv("MONGODB_EXPORTER_VERSION", "0.49.0").lstrip("v")
    user_q = quote_plus(mongo_user) if mongo_user else ""
    pass_q = quote_plus(mongo_password) if mongo_password else ""
    if user_q and pass_q:
        mongo_uri = f"mongodb://{user_q}:{pass_q}@127.0.0.1:{int(mongo_port)}/?authSource=admin"
    elif user_q:
        mongo_uri = f"mongodb://{user_q}@127.0.0.1:{int(mongo_port)}/?authSource=admin"
    else:
        mongo_uri = f"mongodb://127.0.0.1:{int(mongo_port)}"
    exec_start = (
        f"/usr/local/bin/mongodb_exporter --mongodb.uri={mongo_uri} "
        f"--web.listen-address=0.0.0.0:{int(exporter_port)} --collect-all"
    )
    prelude = _exporter_os_prelude("prometheus")
    enable = _enable_exporter_service_shell(
        "mongodb_exporter",
        exec_start,
        "prometheus",
        after="network-online.target mongod.service",
    )
    ssh = None
    try:
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        connect_kwargs: Dict[str, Any] = {
            "hostname": node_ip,
            "username": ssh_config.get("user", "ubuntu"),
            "port": int(ssh_config.get("port") or 22),
            "timeout": 20,
            "allow_agent": True,
            "look_for_keys": True,
        }
        if ssh_config.get("key_path"):
            key_path = os.path.expanduser(ssh_config["key_path"])
            if os.path.exists(key_path):
                connect_kwargs["key_filename"] = key_path
        elif ssh_config.get("password"):
            connect_kwargs["password"] = ssh_config["password"]
        ssh.connect(**connect_kwargs)
        script = f"""
set -e
{prelude}
ARCH=$(uname -m)
case "$ARCH" in
  aarch64|arm64) ARCH=arm64 ;;
  x86_64|amd64) ARCH=amd64 ;;
  *) echo "Unsupported CPU arch $ARCH" >&2; exit 1 ;;
esac
VER="{version}"
URL="https://github.com/percona/mongodb_exporter/releases/download/v${{VER}}/mongodb_exporter-${{VER}}.linux-${{ARCH}}.tar.gz"
TMP=$(mktemp -d)
if command -v curl >/dev/null 2>&1; then
  curl -fsSL "$URL" -o "$TMP/mg.tgz"
else
  wget -qO "$TMP/mg.tgz" "$URL"
fi
tar -xzf "$TMP/mg.tgz" -C "$TMP"
BIN=$(find "$TMP" -type f -name mongodb_exporter | head -1)
sudo install -m 0755 "$BIN" /usr/local/bin/mongodb_exporter
rm -rf "$TMP"
{enable}
sleep 2
curl -sf "http://127.0.0.1:{int(exporter_port)}/metrics" | head -c 200 || true
"""
        stdin, stdout, stderr = ssh.exec_command(script, timeout=180)
        code = stdout.channel.recv_exit_status()
        out = (stdout.read() or b"").decode("utf-8", errors="replace")
        err = (stderr.read() or b"").decode("utf-8", errors="replace")
        if code != 0:
            logger.warning("mongodb_exporter install on %s failed (%s): %s %s", node_ip, code, out, err)
            return False
        return "active" in out or "started" in out
    except Exception as e:
        logger.warning("mongodb_exporter install on %s error: %s", node_ip, e)
        return False
    finally:
        if ssh:
            ssh.close()


@celery_app.task(name="tasks.import_cluster.install_exporters")
def install_exporters_task(job_id: str) -> str:
    """Async repair/install of monitoring exporters (detect → install missing → Prom SD)."""
    db: Session = None
    log_capture = None
    try:
        log_dir = os.getenv(
            "JOB_LOGS_DIR",
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"),
        )
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"install_exporters_{job_id}.log")
        log_capture = LogCapture(log_file_path)

        with log_capture:
            print(f"[{datetime.now()}] Starting install_exporters job {job_id}")
            db = SessionLocal()
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")

            job.status = "running"
            job.started_at = datetime.now(timezone.utc)
            job.logs_uri = f"/logs/jobs/{job_id}"
            db.commit()

            payload = job.payload or {}
            cluster_id = payload.get("cluster_id") or job.cluster_id
            cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
            if not cluster:
                raise ValueError(f"Cluster {cluster_id} not found")

            nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
            if not nodes:
                raise ValueError("No nodes found for this cluster")

            labels = cluster.labels if isinstance(cluster.labels, dict) else {}
            ssh_config = payload.get("ssh_config") or labels.get("ssh_config")
            if not ssh_config:
                raise ValueError("SSH configuration not found")

            engine = payload.get("engine") or cluster.engine or "postgresql"
            print(
                f"[{datetime.now()}] Repairing exporters on {len(nodes)} node(s) "
                f"for cluster {cluster.name} ({engine})"
            )
            _install_exporters(
                db, cluster, nodes, ssh_config, engine, log_capture, payload=payload, strict=True
            )

            try:
                from ..services.prom_sd import PromSDSync
                PromSDSync().sync_cluster(cluster, db)
                print(f"[{datetime.now()}] Prometheus service discovery synced")
            except Exception as e:
                print(f"[{datetime.now()}] WARNING: Prom SD sync failed: {e}")
                logger.warning("Prom SD sync after install_exporters failed: %s", e)

            job.status = "completed"
            job.completed_at = datetime.now(timezone.utc)
            job.error_message = None
            db.commit()
            print(f"[{datetime.now()}] install_exporters job {job_id} completed")
            return job_id
    except Exception as e:
        logger.exception("install_exporters job %s failed", job_id)
        if db:
            try:
                job = db.query(Job).filter(Job.id == job_id).first()
                if job:
                    job.status = "failed"
                    job.error_message = str(e)
                    job.completed_at = datetime.now(timezone.utc)
                    db.commit()
            except Exception:
                db.rollback()
        raise
    finally:
        if db:
            db.close()

