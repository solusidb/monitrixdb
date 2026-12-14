"""
Import Existing Cluster API (brownfield register).

Self-managed import always ensures Prometheus exporters are present (detect → install
missing). The dashboard requires node_exporter + engine exporter for health/metrics.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Cluster, Job, Organization, Project
from ..services.cluster_discovery import (
    ClusterDiscoveryService,
    PARAMIKO_AVAILABLE,
    PSYCOPG_AVAILABLE,
)
from ..services.cloud_import import (
    delete_secret,
    discover_cloud,
    discovery_secret_path,
    from_connection_url,
    load_secret,
    normalize_cloud_api,
    normalize_cloud_database,
    public_endpoint,
    scrub,
    store_secret,
    cluster_api_secret_path,
    cluster_db_secret_path,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/clusters/import", tags=["cluster-import"])

DEFAULT_PROJECT_ID = os.getenv("DEFAULT_PROJECT_ID", "1e096a71-08bc-45bc-ad87-a4cec1f4330a")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class SSHConfigIn(BaseModel):
    user: str
    key_path: Optional[str] = None
    password: Optional[str] = None
    port: int = 22
    sudo_password: Optional[str] = None


class NodeIn(BaseModel):
    ip: Optional[str] = None
    hostname: Optional[str] = None
    role: Optional[str] = None
    port: Optional[int] = None
    data_directory: Optional[str] = None


class CloudDatabaseIn(BaseModel):
    engine: str
    host: str
    port: Optional[int] = None
    database: str
    username: str
    password: str
    reader_host: Optional[str] = None
    reader_port: Optional[int] = None


class CloudApiIn(BaseModel):
    aws_access_key_id: Optional[str] = None
    aws_secret_access_key: Optional[str] = None
    aws_region: Optional[str] = None
    gcp_service_account_json: Optional[str] = None
    azure_tenant_id: Optional[str] = None
    azure_client_id: Optional[str] = None
    azure_client_secret: Optional[str] = None


class DiscoverRequest(BaseModel):
    name: Optional[str] = "imported-cluster"
    nodes: Optional[List[NodeIn]] = None
    ssh_config: Optional[SSHConfigIn] = None
    connection_string: Optional[str] = None
    cloud_database: Optional[CloudDatabaseIn] = None
    cloud_provider: Optional[str] = None
    engine: Optional[str] = None  # optional hint


class ImportOptions(BaseModel):
    # Dashboard requires exporters; self-managed import installs any that are missing.
    install_exporters: bool = True
    enable_monitoring: bool = True
    enable_backups: bool = False
    preserve_existing_config: bool = True


class ImportRequest(BaseModel):
    discovery_id: str
    name: str
    environment: str = "production"
    region: Optional[str] = None
    tags: Optional[Dict[str, str]] = None
    engine: Optional[str] = None
    version: Optional[str] = None
    options: Optional[ImportOptions] = None
    corrections: Optional[Dict[str, Any]] = None
    # May be echoed from UI even if already in discovery:
    nodes: Optional[List[NodeIn]] = None
    ssh_config: Optional[SSHConfigIn] = None
    connection_string: Optional[str] = None
    replica_connections: Optional[List[str]] = None
    cloud_database: Optional[CloudDatabaseIn] = None
    cloud_api: Optional[CloudApiIn] = None
    cloud_provider: Optional[str] = None
    db_user: Optional[str] = None
    db_password: Optional[str] = None
    database: Optional[str] = None
    project_id: Optional[str] = None


def _resolve_project_id(db: Session, project_id: Optional[str]) -> str:
    if project_id:
        p = db.query(Project).filter(Project.id == project_id).first()
        if not p:
            raise HTTPException(status_code=400, detail=f"Project not found: {project_id}")
        return str(p.id)
    p = db.query(Project).filter(Project.id == DEFAULT_PROJECT_ID).first()
    if p:
        return str(p.id)
    p = db.query(Project).first()
    if not p:
        raise HTTPException(status_code=400, detail="No project available; create a project first")
    return str(p.id)


def _get_discovery_job(db: Session, discovery_id: str) -> Job:
    job = db.query(Job).filter(Job.id == discovery_id, Job.type == "discover_cluster").first()
    if not job:
        raise HTTPException(status_code=404, detail="Discovery result not found or expired")
    return job


@router.post("/discover")
def discover_cluster(req: DiscoverRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Read-only discovery of an existing cluster (SSH or connection string)."""
    warnings: List[str] = []
    recommendations: List[str] = [
        "Self-managed import detects exporters per node and installs any that are missing "
        "(node_exporter + postgres_exporter/mysqld_exporter). Database engines are never reinstalled.",
        "Exporters are required for dashboard health, alerts, and metrics.",
    ]

    try:
        ssh_config: Optional[Dict[str, Any]] = None
        cloud_secret: Optional[Dict[str, Any]] = None
        if req.cloud_database or req.connection_string:
            try:
                if req.cloud_database:
                    cloud_secret = normalize_cloud_database(req.cloud_database.model_dump())
                else:
                    cloud_secret = from_connection_url(req.connection_string or "", req.engine)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            provider = (req.cloud_provider or "").strip().lower()
            if provider and provider not in ("aws", "gcp", "azure"):
                raise HTTPException(status_code=400, detail="Cloud provider must be aws, gcp, or azure")
            try:
                cluster_info = discover_cloud(cloud_secret, provider or None)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            cluster_type = "cloud_managed"
        else:
            if not req.nodes:
                raise HTTPException(status_code=400, detail="nodes are required for self-managed discovery")
            if not req.ssh_config:
                raise HTTPException(status_code=400, detail="ssh_config is required for self-managed discovery")
            if not req.ssh_config.key_path and not req.ssh_config.password:
                raise HTTPException(status_code=400, detail="ssh_config.key_path or password is required")
            if not PARAMIKO_AVAILABLE:
                raise HTTPException(status_code=500, detail="paramiko is required for SSH-based discovery")

            nodes = [n.model_dump(exclude_none=True) for n in req.nodes]
            ssh_config = req.ssh_config.model_dump(exclude_none=True)
            if ssh_config.get("key_path"):
                ssh_config["key_path"] = os.path.expanduser(ssh_config["key_path"])

            cluster_info = ClusterDiscoveryService.discover_via_ssh(nodes, ssh_config)
            cluster_type = "self_managed"
            # Persist request bits for the subsequent import call
            cluster_info["_request"] = {
                "nodes": nodes,
                "ssh_config": ssh_config,
                "name": req.name,
            }

        if req.engine and cluster_info.get("engine") and req.engine.lower() != str(cluster_info["engine"]).lower():
            warnings.append(
                f"Requested engine hint '{req.engine}' differs from detected '{cluster_info.get('engine')}'."
            )

        warnings.extend(cluster_info.pop("warnings", []) or [])
        recommendations.extend(cluster_info.pop("recommendations", []) or [])
        cluster_info["cluster_type"] = cluster_info.get("cluster_type") or cluster_type

        # Self-managed: probe exporters so review UI shows what will be installed
        if cluster_type == "self_managed" and ssh_config:
            from ..tasks.import_cluster import _detect_existing_exporters

            engine = (cluster_info.get("engine") or req.engine or "postgresql").lower()
            exporter_report: List[Dict[str, Any]] = []
            missing_any = False
            for n in cluster_info.get("nodes") or []:
                nip = n.get("ip") or n.get("hostname")
                if not nip:
                    continue
                det = _detect_existing_exporters(nip, ssh_config, engine)
                required = ["node_exporter"]
                if "postgres" in engine or "timescale" in engine:
                    required.append("postgres_exporter")
                elif any(x in engine for x in ("mysql", "mariadb", "percona", "galera")):
                    required.append("mysqld_exporter")
                elif "redis" in engine or "valkey" in engine:
                    required.append("redis_exporter")
                missing = [e for e in required if not det.get(e)]
                if missing:
                    missing_any = True
                row = {
                    "ip": nip,
                    "role": n.get("role"),
                    "present": {e: bool(det.get(e)) for e in required},
                    "missing": missing,
                    "binding_addresses": det.get("binding_addresses") or {},
                    "ports": det.get("existing_ports") or {},
                }
                n["exporters"] = row
                exporter_report.append(row)
            cluster_info["exporters"] = {
                "nodes": exporter_report,
                "missing_any": missing_any,
                "will_install_on_import": True,
            }
            if missing_any:
                missing_summary = ", ".join(
                    f"{r['ip']}: {', '.join(r['missing'])}" for r in exporter_report if r["missing"]
                )
                warnings.append(
                    f"Missing exporters (will be installed on import): {missing_summary}"
                )
                recommendations.append(
                    "Import will install missing exporters via Ansible (node_exporter + engine exporter). "
                    "Database services are not restarted."
                )
            else:
                recommendations.append(
                    "All required exporters are already present; import will only rebind localhost listeners if needed."
                )

        discovery_id = str(uuid.uuid4())
        if cloud_secret is not None:
            try:
                store_secret(discovery_secret_path(discovery_id), cloud_secret)
            except RuntimeError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        safe_request = scrub(req.model_dump(exclude_none=True))
        if cloud_secret is not None:
            safe_request["cloud_endpoint"] = public_endpoint(cloud_secret)
            safe_request["credentials_stored"] = True
        job = Job(
            id=discovery_id,
            type="discover_cluster",
            cluster_id=None,
            status="completed",
            payload={
                "request": safe_request,
                "cluster_info": scrub(cluster_info),
                "warnings": warnings,
                "recommendations": recommendations,
            },
            started_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
        )
        db.add(job)
        db.commit()

        return {
            "discovery_id": discovery_id,
            "status": "completed",
            "cluster_info": cluster_info,
            "warnings": warnings,
            "recommendations": recommendations,
        }
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Discovery failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Discovery failed: {exc}") from exc


@router.get("/{discovery_id}/status")
def discovery_status(discovery_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    job = _get_discovery_job(db, discovery_id)
    payload = job.payload if isinstance(job.payload, dict) else {}
    return {
        "discovery_id": str(job.id),
        "status": job.status,
        "cluster_info": payload.get("cluster_info"),
        "warnings": payload.get("warnings") or [],
        "recommendations": payload.get("recommendations") or [],
        "error": job.error_message,
    }


@router.post("")
def import_cluster_api(req: ImportRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Register an existing cluster from a prior discovery (async job)."""
    from ..services import tenancy as tenancy_svc
    from ..services.tenant_license import require_feature

    # Soft-gate: import_cluster license feature (best-effort via project org)
    project_id_preview = getattr(req, "project_id", None)
    org = None
    if project_id_preview:
        project = db.query(Project).filter(Project.id == project_id_preview).first()
        if project:
            org = db.query(Organization).filter(Organization.id == project.organization_id).first()
    if org is None and tenancy_svc.is_multi_tenant_enabled(db):
        org, _ = tenancy_svc.get_or_create_primary_org(db)
    require_feature(org, "import_cluster")

    discovery = _get_discovery_job(db, req.discovery_id)
    if discovery.status != "completed":
        raise HTTPException(status_code=400, detail=f"Discovery not completed (status={discovery.status})")

    disc_payload = discovery.payload if isinstance(discovery.payload, dict) else {}
    cluster_info = disc_payload.get("cluster_info") or {}
    disc_request = disc_payload.get("request") or {}

    engine = (req.engine or cluster_info.get("engine") or "postgresql").lower()
    version = req.version or cluster_info.get("version") or "unknown"
    cluster_type = cluster_info.get("cluster_type") or (
        "cloud_managed" if req.connection_string or disc_request.get("connection_string") else "self_managed"
    )

    # Prevent accidental duplicate names
    existing = db.query(Cluster).filter(Cluster.name == req.name, Cluster.status != "deleted").first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Cluster name '{req.name}' already exists ({existing.id}). Choose another name.",
        )

    options = (req.options or ImportOptions()).model_dump()
    # Self-managed: exporters are required for the dashboard — always install/reconfigure missing ones.
    if cluster_type == "self_managed":
        options["install_exporters"] = True
    elif "install_exporters" not in (req.options.model_dump(exclude_unset=True) if req.options else {}):
        options["install_exporters"] = False

    project_id = _resolve_project_id(db, req.project_id)

    # Topology from discovered roles
    nodes_src = req.nodes or cluster_info.get("nodes") or disc_request.get("nodes") or []
    node_dicts: List[Dict[str, Any]] = []
    for n in nodes_src:
        if hasattr(n, "model_dump"):
            node_dicts.append(n.model_dump(exclude_none=True))
        elif isinstance(n, dict):
            node_dicts.append({k: v for k, v in n.items() if v is not None})
    # The import form echoes NodeIn (ip/role/port only). Keep sidecars from discovery.
    discovered_by_ip: Dict[str, Dict[str, Any]] = {}
    for n in (cluster_info.get("nodes") or []) if isinstance(cluster_info, dict) else []:
        if not isinstance(n, dict):
            continue
        key = (n.get("ip") or n.get("hostname") or "").strip()
        if key:
            discovered_by_ip[key] = n
    sidecar_keys = (
        "sentinel", "proxysql", "haproxy", "pgbouncer", "etcd", "patroni",
        "galera", "repl_set_name", "http_port", "native_port",
    )
    for nd in node_dicts:
        src = discovered_by_ip.get((nd.get("ip") or nd.get("hostname") or "").strip()) or {}
        for key in sidecar_keys:
            if nd.get(key) is None and src.get(key) is not None:
                nd[key] = src[key]

    roles = [(n.get("role") or "").lower() for n in node_dicts]
    primary_n = sum(1 for r in roles if r in ("primary", "master", ""))
    replica_n = sum(1 for r in roles if r in ("replica", "standby", "secondary", "slave"))
    repl_meta = (cluster_info.get("replication") or {}) if isinstance(cluster_info, dict) else {}
    is_galera = bool(repl_meta.get("galera") or (repl_meta.get("type") or "").lower() == "galera")
    is_galera = is_galera or any(n.get("galera") for n in node_dicts if isinstance(n, dict))
    if is_galera:
        topology = "galera"
    elif "mongo" in engine and any(n.get("repl_set_name") for n in node_dicts if isinstance(n, dict)):
        topology = "mongodb-replicaset"
    elif (
        engine in ("redis", "valkey")
        or engine.startswith("redis-")
        or engine.startswith("valkey-")
    ) and (
        (repl_meta.get("type") or "").lower() == "redis_sentinel"
        or repl_meta.get("sentinel")
        or any(isinstance(n.get("sentinel"), dict) and n["sentinel"].get("present") for n in node_dicts)
    ):
        topology = "redis-sentinel"
    elif primary_n and replica_n:
        topology = "primary-replica"
    elif len(node_dicts) > 1:
        topology = "ha"
    else:
        topology = "standalone"

    labels: Dict[str, Any] = {
        "imported": True,
        "import_mode": "install_exporters" if options.get("install_exporters") else "register_only",
        "cluster_type": cluster_type,
        "discovery_id": req.discovery_id,
        "tags": req.tags or {},
        "preserve_existing_config": options.get("preserve_existing_config", True),
    }
    if req.db_user:
        if "postgres" in engine:
            labels["postgres_user"] = req.db_user
        elif engine in ("mysql", "mariadb", "percona"):
            labels["mysql_user"] = req.db_user
        elif engine in ("mssql", "sqlserver"):
            labels["mssql_user"] = req.db_user
        labels["db_user"] = req.db_user
    # Passwords go to Vault (never persist in labels for PG/MySQL-family).
    # Redis/others may still need label fallback until their Vault paths are universal.
    pending_vault_password = None
    if req.db_password:
        if (
            "postgres" in engine
            or engine in ("mysql", "mariadb", "percona")
            or engine == "clickhouse"
            or "mongo" in engine
            or engine in ("mssql", "sqlserver")
        ):
            pending_vault_password = req.db_password
        elif engine in ("redis", "valkey") or engine.startswith("redis-") or engine.startswith("valkey-"):
            labels["redis_password"] = req.db_password
            labels["db_password"] = req.db_password
        else:
            labels["db_password"] = req.db_password
    if req.db_user and engine == "clickhouse":
        labels["clickhouse_user"] = req.db_user
    if req.db_user and "mongo" in engine:
        labels["mongodb_user"] = req.db_user
    if req.database:
        labels["database"] = req.database

    # Pre-register ProxySQL / HAProxy from discovery (Prom SD + UI endpoints)
    infra = cluster_info.get("infra") if isinstance(cluster_info, dict) else {}
    disc_px = (infra or {}).get("proxysql_hosts") or []
    disc_ha = (infra or {}).get("haproxy_hosts") or []
    disc_pb = (infra or {}).get("pgbouncer_hosts") or []
    if not disc_px:
        disc_px = [
            {"ip": n.get("ip"), "hostname": n.get("hostname"), **(n.get("proxysql") or {})}
            for n in node_dicts
            if isinstance(n.get("proxysql"), dict) and n["proxysql"].get("present")
        ]
    if not disc_ha:
        disc_ha = [
            {"ip": n.get("ip"), "hostname": n.get("hostname"), **(n.get("haproxy") or {})}
            for n in node_dicts
            if isinstance(n.get("haproxy"), dict) and n["haproxy"].get("present")
        ]
    if not disc_pb:
        disc_pb = [
            {"ip": n.get("ip"), "hostname": n.get("hostname"), **(n.get("pgbouncer") or {})}
            for n in node_dicts
            if isinstance(n.get("pgbouncer"), dict) and n["pgbouncer"].get("present")
        ]
    if disc_px:
        labels["proxysql_hosts"] = disc_px
        labels["proxysql_metrics_port"] = (disc_px[0] or {}).get("metrics_port") or 6070
    if disc_ha:
        labels["haproxy_hosts"] = disc_ha
        labels["haproxy"] = {
            "ip": disc_ha[0].get("ip"),
            "node_ip": disc_ha[0].get("ip"),
            "exporter_port": disc_ha[0].get("exporter_port") or 9101,
        }
    if disc_pb:
        labels["pgbouncer_hosts"] = disc_pb
        labels["pgbouncer_exporter_port"] = (disc_pb[0] or {}).get("exporter_port") or 9127
        labels["pgbouncer"] = {
            "ip": disc_pb[0].get("ip"),
            "node_ip": disc_pb[0].get("ip"),
            "listen_port": disc_pb[0].get("listen_port") or 6432,
            "exporter_port": disc_pb[0].get("exporter_port") or 9127,
        }
    disc_etcd = (infra or {}).get("etcd_hosts") or []
    uses_patroni = bool((cluster_info.get("replication") or {}).get("patroni")) or any(
        isinstance(n, dict) and n.get("patroni") for n in node_dicts
    )
    if uses_patroni:
        labels["patroni"] = True
        if not disc_etcd:
            disc_etcd = ClusterDiscoveryService.etcd_hosts_from_nodes(node_dicts)
        if disc_etcd:
            labels["etcd_hosts"] = disc_etcd
            labels["etcd_port"] = (disc_etcd[0] or {}).get("client_port") or 2379
    disc_sentinel = (infra or {}).get("sentinel_hosts") or []
    if not disc_sentinel:
        disc_sentinel = ClusterDiscoveryService.sentinel_hosts_from_nodes(node_dicts)
    if disc_sentinel:
        labels["sentinel_hosts"] = disc_sentinel
        labels["sentinel_port"] = (disc_sentinel[0] or {}).get("port") or 26379
        labels["sentinel_master_name"] = (disc_sentinel[0] or {}).get("master_name") or "mymaster"
        if (disc_sentinel[0] or {}).get("quorum") is not None:
            labels["sentinel_quorum"] = disc_sentinel[0]["quorum"]

    ssh_config = None
    if req.ssh_config:
        ssh_config = req.ssh_config.model_dump(exclude_none=True)
    elif disc_request.get("ssh_config"):
        ssh_config = dict(disc_request["ssh_config"])
    if ssh_config:
        if ssh_config.get("key_path"):
            ssh_config["key_path"] = os.path.expanduser(ssh_config["key_path"])
        labels["ssh_config"] = ssh_config

    connection_string = None
    cloud_secret = None
    endpoints: Dict[str, Any] = {}
    if cluster_type == "cloud_managed":
        cloud_secret = load_secret(discovery_secret_path(req.discovery_id))
        if not cloud_secret and req.cloud_database:
            try:
                cloud_secret = normalize_cloud_database(req.cloud_database.model_dump())
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not cloud_secret and req.connection_string:
            try:
                cloud_secret = from_connection_url(req.connection_string, engine)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not cloud_secret:
            raise HTTPException(
                status_code=400,
                detail="Cloud database credentials expired. Discover the endpoint again.",
            )
        for secret_key in (
            "db_password",
            "postgres_password",
            "mysql_password",
            "primary_connection_string",
            "replica_connection_strings",
        ):
            labels.pop(secret_key, None)
        labels["cluster_type"] = "cloud_managed"
        labels["db_user"] = cloud_secret["username"]
        labels["database"] = cloud_secret["database"]
        labels["sslmode"] = "require"
        provider = (
            req.cloud_provider
            or disc_request.get("cloud_provider")
            or (cluster_info.get("cloud_provider") if isinstance(cluster_info, dict) else None)
        )
        if provider:
            labels["cloud_provider"] = str(provider).lower()
        endpoints["read_write"] = f"{cloud_secret['host']}:{cloud_secret['port']}"
        if cloud_secret.get("reader_host"):
            endpoints["read_only"] = (
                f"{cloud_secret['reader_host']}:{cloud_secret.get('reader_port') or cloud_secret['port']}"
            )
    else:
        connection_string = req.connection_string or disc_request.get("connection_string")
        if connection_string:
            labels["primary_connection_string"] = connection_string
    if req.cloud_provider or disc_request.get("cloud_provider"):
        labels["cloud_provider"] = req.cloud_provider or disc_request.get("cloud_provider")

    # Endpoints (best-effort from discovered nodes). Cloud values set above are kept
    # when a node does not supply a replacement.
    primary = next((n for n in node_dicts if (n.get("role") or "").lower() in ("primary", "master", "")), None)
    if not primary and node_dicts:
        primary = node_dicts[0]
    if primary:
        default_port = (
            5432 if "postgres" in engine
            else 6379 if engine in ("redis", "valkey")
            else 8123 if engine == "clickhouse"
            else 27017 if "mongo" in engine
            else 1433 if engine in ("mssql", "sqlserver")
            else 3306
        )
        port = primary.get("http_port") or primary.get("port") or default_port
        ip = primary.get("ip") or primary.get("hostname")
        if ip:
            endpoints["read_write"] = f"{ip}:{port}"
    replicas = [n for n in node_dicts if (n.get("role") or "").lower() in ("replica", "standby", "secondary", "slave")]
    if replicas:
        r0 = replicas[0]
        default_port = (
            5432 if "postgres" in engine
            else 6379 if engine in ("redis", "valkey")
            else 8123 if engine == "clickhouse"
            else 27017 if "mongo" in engine
            else 1433 if engine in ("mssql", "sqlserver")
            else 3306
        )
        rport = r0.get("http_port") or r0.get("port") or default_port
        rip = r0.get("ip") or r0.get("hostname")
        if rip:
            endpoints["read_only"] = f"{rip}:{rport}"
    if disc_px:
        px0 = disc_px[0]
        px_ip = px0.get("ip")
        if px_ip:
            endpoints["proxysql"] = f"{px_ip}:{px0.get('mysql_port') or 6033}"
            endpoints["proxysql_admin"] = f"{px_ip}:{px0.get('admin_port') or 6032}"
            endpoints["proxysql_metrics"] = f"{px_ip}:{px0.get('metrics_port') or 6070}"
    if disc_ha:
        ha0 = disc_ha[0]
        ha_ip = ha0.get("ip")
        if ha_ip:
            endpoints["load_balancer"] = f"{ha_ip}:{ha0.get('stats_port') or 8404}"
            endpoints["haproxy"] = endpoints["load_balancer"]
    if disc_pb:
        pb0 = disc_pb[0]
        pb_ip = pb0.get("ip")
        if pb_ip:
            endpoints["pgbouncer"] = f"{pb_ip}:{pb0.get('listen_port') or 6432}"
            endpoints["pooler"] = endpoints["pgbouncer"]
    if uses_patroni and disc_etcd:
        endpoints["etcd"] = [
            f"{h.get('ip')}:{h.get('client_port') or 2379}"
            for h in disc_etcd
            if isinstance(h, dict) and h.get("ip")
        ]
    if disc_sentinel:
        s0 = disc_sentinel[0]
        if isinstance(s0, dict) and s0.get("ip"):
            endpoints["sentinel"] = f"{s0['ip']}:{s0.get('port') or 26379}"

    cluster = Cluster(
        id=str(uuid.uuid4()),
        project_id=project_id,
        name=req.name,
        engine=engine,
        version=str(version),
        topology=topology,
        environment=req.environment or "production",
        region=req.region or "local",
        status="importing",
        endpoints=endpoints,
        labels=labels,
    )
    # Self-managed / VM import: store DB password in Vault (parity with cloud import)
    if cloud_secret is None and pending_vault_password:
        secret_path = cluster_db_secret_path(cluster.id)
        vault_payload = {
            "username": req.db_user or labels.get("db_user") or labels.get("postgres_user") or labels.get("mysql_user"),
            "password": pending_vault_password,
            "database": req.database or labels.get("database") or ("postgres" if "postgres" in engine else "mysql"),
            "engine": engine,
        }
        try:
            store_secret(secret_path, vault_payload)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Vault is required to store import credentials: {exc}",
            ) from exc
        labels = dict(labels)
        labels["db_secret_path"] = secret_path
        for secret_key in (
            "db_password",
            "postgres_password",
            "mysql_password",
            "mysql_root_password",
            "clickhouse_password",
            "mongodb_password",
            "mssql_password",
            "mssql_sa_password",
        ):
            labels.pop(secret_key, None)
        cluster.labels = labels

    if cloud_secret is not None:
        labels = dict(labels)
        labels["db_secret_path"] = cluster_db_secret_path(cluster.id)
        try:
            api_secret = normalize_cloud_api(
                req.cloud_api.model_dump() if req.cloud_api else None,
                str(labels.get("cloud_provider") or ""),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        provider = str(labels.get("cloud_provider") or "").lower()
        if provider == "aws" and not api_secret:
            raise HTTPException(
                status_code=400,
                detail="AWS access key id and secret access key are required when importing an RDS or Aurora database.",
            )
        if provider == "aws" and api_secret:
            from ..services.cloud_host_metrics import probe_aws
            try:
                probe_aws(api_secret, str(cloud_secret.get("host") or ""))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if api_secret:
            labels["cloud_api_stored"] = True
        cluster.labels = labels
        try:
            store_secret(cluster_db_secret_path(cluster.id), cloud_secret)
            if api_secret:
                store_secret(cluster_api_secret_path(cluster.id), api_secret)
        except RuntimeError as exc:
            delete_secret(cluster_db_secret_path(cluster.id))
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        delete_secret(discovery_secret_path(req.discovery_id))
    db.add(cluster)
    db.commit()
    db.refresh(cluster)

    cloud_public = public_endpoint(cloud_secret) if cloud_secret else None
    job_payload: Dict[str, Any] = {
        "cluster_id": str(cluster.id),
        "cluster_type": cluster_type,
        "engine": engine,
        "version": str(version),
        "nodes": scrub(node_dicts),
        "ssh_config": ssh_config,
        "connection_string": None if cloud_secret else connection_string,
        "cloud_endpoint": cloud_public,
        "replica_connections": [] if cloud_secret else (
            req.replica_connections or disc_request.get("replica_connections") or []
        ),
        "cloud_provider": labels.get("cloud_provider"),
        "options": options,
        "db_user": None if cloud_secret else req.db_user,
        # Password lives in Vault (db_secret_path); never keep plaintext on the job payload.
        "db_password": None,
        "database": cloud_public.get("database") if cloud_public else req.database,
        "discovery_id": req.discovery_id,
        "corrections": req.corrections or {},
    }

    job = Job(
        id=str(uuid.uuid4()),
        type="import_cluster",
        cluster_id=cluster.id,
        status="queued",
        payload=job_payload,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        celery_app.send_task("tasks.import_cluster.import_cluster", args=[str(job.id)])
    except Exception as exc:
        logger.warning("Failed to enqueue import task (will remain queued): %s", exc)
        # Fall back to inline sync import if celery is unavailable
        try:
            from ..tasks.import_cluster import import_cluster as import_task

            import_task(str(job.id))
        except Exception as inline_exc:
            cluster.status = "import_failed"
            flag_modified(cluster, "labels")
            job.status = "failed"
            job.error_message = str(inline_exc)
            db.commit()
            raise HTTPException(status_code=500, detail=f"Import failed to start: {inline_exc}") from inline_exc

    return {
        "cluster_id": str(cluster.id),
        "job_id": str(job.id),
        "status": "importing",
        "estimated_time": "1-3 minutes" if options.get("install_exporters") else "under 1 minute",
        "mode": "install_exporters" if options.get("install_exporters") else "register_only",
    }
