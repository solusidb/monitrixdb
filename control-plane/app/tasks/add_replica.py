from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
import os
from typing import Dict, Optional
from urllib.parse import quote_plus

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..tasks.provision import LogCapture, probe_exporter_port
from ..services.postgres_client import ensure_postgres_client


def _add_clickhouse_replicas(db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id: str) -> str:
    """Install ClickHouse on the new hosts and register every member in remote_servers."""
    import uuid

    existing = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    data_directory = data_directory or "/var/lib/clickhouse"
    try:
        tcp_port = int(port or 9000)
    except (TypeError, ValueError):
        tcp_port = 9000
    http_port = 8123
    created = []
    new_hosts = []
    for node_config in nodes:
        host = (node_config.get("host") or "").strip()
        if not host:
            continue
        node = next((item for item in existing if item.ip == host), None)
        if node is None:
            node = Node(
                id=str(uuid.uuid4()),
                cluster_id=cluster.id,
                ip=host,
                hostname=host,
                role="replica",
                state="provisioning",
                labels={"port": tcp_port, "data_directory": data_directory, "exporter_port": "9363"},
            )
            db.add(node)
        else:
            node.role = node.role or "replica"
            node.state = "provisioning"
            labels = node.labels if isinstance(node.labels, dict) else {}
            labels.update({"port": tcp_port, "data_directory": data_directory, "exporter_port": "9363"})
            node.labels = labels
        created.append(node)
        new_hosts.append(host)
    if not new_hosts:
        raise ValueError("No ClickHouse replica hosts were provided")
    db.commit()

    all_hosts = []
    for host in [node.ip for node in existing if node.ip] + new_hosts:
        if host and host not in all_hosts:
            all_hosts.append(host)
    enable_keeper = len(all_hosts) >= 3
    ansible_vars = {
        "clickhouse_http_port": http_port,
        "clickhouse_tcp_port": tcp_port,
        "clickhouse_data_dir": data_directory,
        "clickhouse_version": (version or cluster.version or "26.8").strip(),
        "data_directory": data_directory,
        "clickhouse_enable_keeper": enable_keeper,
        "clickhouse_keeper_nodes": all_hosts[:3],
        "clickhouse_cluster_nodes": all_hosts,
        "install_software": True,
        "ssh_config": ssh_config,
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "engine": "clickhouse",
        # Lab/multipass often cannot download GitHub exporter tarballs; CH sizing still applies.
        "prometheus_exporter_install_clickhouse": False,
        "prometheus_exporter_install_node": False,
        "clickhouse_exporter_scrape_uri": f"http://127.0.0.1:{http_port}",
        "clickhouse_exporter_port": 9363,
    }
    print(f"\nInstalling ClickHouse {ansible_vars['clickhouse_version']} on {new_hosts}")
    print(f"Cluster members: {all_hosts}. Keeper: {enable_keeper}")
    install = AnsibleRunner(inventory=new_hosts)
    # Skip prometheus_exporters on Add Replica — keep ClickHouse install/sizing reliable.
    result = install.configure(
        roles=["clickhouse", "clickhouse_membership"],
        vars=ansible_vars,
    )
    if not result.get("configured", False):
        error_msg = result.get("error", "ClickHouse replica installation failed")
        for node in created:
            node.state = "failed"
        job.status = "failed"
        job.error_message = error_msg
        job.completed_at = datetime.utcnow()
        job.logs_uri = f"/api/tasks/{job_id}/logs"
        db.commit()
        return job.id

    existing_hosts = [host for host in all_hosts if host not in new_hosts]
    if existing_hosts:
        print(f"Updating ClickHouse membership on existing nodes: {existing_hosts}")
        membership = AnsibleRunner(inventory=existing_hosts)
        membership_result = membership.configure(roles=["clickhouse_membership"], vars=ansible_vars)
        if not membership_result.get("configured", False):
            error_msg = membership_result.get("error", "Failed to register the new replica on existing ClickHouse nodes")
            for node in created:
                node.state = "failed"
            job.status = "failed"
            job.error_message = error_msg
            job.completed_at = datetime.utcnow()
            job.logs_uri = f"/api/tasks/{job_id}/logs"
            db.commit()
            return job.id

    for node in created:
        node.state = "ready"
    cluster.status = "ready"
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    job.logs_uri = f"/api/tasks/{job_id}/logs"
    job.success_message = f"Added {len(created)} ClickHouse replica node(s)"
    db.commit()
    print(f"ClickHouse replica nodes are ready: {new_hosts}")
    return job.id


def _original_payload(db, cluster) -> Dict:
    job = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster.id,
            Job.type.in_(
                [
                    "provision_cluster",
                    "provision_redis_cluster",
                    "provision_mongodb_replicaset",
                    "provision_redis",
                    "import_cluster",
                ]
            ),
        )
        .order_by(Job.created_at.desc())
        .first()
    )
    return job.payload if job and isinstance(job.payload, dict) else {}


def _upsert_replica_nodes(db, cluster, nodes, port: int, data_directory: str, labels: Dict):
    import uuid

    existing = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    created = []
    hosts = []
    for node_config in nodes:
        host = (node_config.get("host") or node_config.get("ip") or "").strip()
        if not host:
            continue
        node = next((item for item in existing if item.ip == host), None)
        node_labels = {"port": port, "data_directory": data_directory}
        node_labels.update(labels)
        if node is None:
            node = Node(
                id=str(uuid.uuid4()),
                cluster_id=cluster.id,
                ip=host,
                hostname=host,
                role="replica",
                state="provisioning",
                labels=node_labels,
            )
            db.add(node)
            existing.append(node)
        else:
            node.role = node.role or "replica"
            node.state = "provisioning"
            merged = dict(node.labels) if isinstance(node.labels, dict) else {}
            merged.update(node_labels)
            node.labels = merged
            flag_modified(node, "labels")
        created.append(node)
        hosts.append(host)
    db.commit()
    return created, hosts


def _fail_added_nodes(db, job, cluster, created, job_id: str, error_msg: str) -> str:
    for node in created:
        node.state = "failed"
    job.status = "failed"
    job.error_message = error_msg
    job.completed_at = datetime.utcnow()
    job.logs_uri = f"/api/tasks/{job_id}/logs"
    if cluster.status == "provisioning":
        cluster.status = "ready"
    db.commit()
    print(error_msg)
    return job.id


def _redis_sentinel_settings(cluster, original: Dict) -> tuple:
    """Prefer cluster labels. Import stores Sentinel there, not on the job payload."""
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}

    def _pick(key: str, default):
        for source in (labels, original or {}):
            value = source.get(key) if isinstance(source, dict) else None
            if value not in (None, ""):
                return value
        return default

    try:
        port = int(_pick("sentinel_port", 26379))
    except (TypeError, ValueError):
        port = 26379
    try:
        quorum = int(_pick("sentinel_quorum", 2))
    except (TypeError, ValueError):
        quorum = 2
    master_name = str(_pick("sentinel_master_name", "mymaster") or "mymaster")
    return port, quorum, master_name


def _append_read_only(cluster, hosts, port: int) -> None:
    from sqlalchemy.orm.attributes import flag_modified

    endpoints = dict(cluster.endpoints or {})
    existing = endpoints.get("read_only")
    values = []
    if isinstance(existing, list):
        values = [str(item) for item in existing if item]
    elif isinstance(existing, str) and existing.strip():
        values = [part.strip() for part in existing.split(",") if part.strip()]
    for host in hosts:
        entry = f"{host}:{port}"
        if entry not in values:
            values.append(entry)
    endpoints["read_only"] = values[0] if len(values) == 1 else values
    cluster.endpoints = endpoints
    flag_modified(cluster, "endpoints")


def _add_mysql_replicas(db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id: str, primary_ip: str) -> str:
    topology = (cluster.topology or "").lower()
    if topology in ("galera", "ha", "multi-master", "wsrep"):
        raise ValueError("Galera clusters add members with Add Node, not Add Replica.")
    try:
        mysql_port = int(port or 3306)
    except (TypeError, ValueError):
        mysql_port = 3306
    data_directory = data_directory or "/var/lib/mysql"
    original = _original_payload(db, cluster)
    node_config = original.get("node_config") if isinstance(original.get("node_config"), dict) else {}
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    root_password = labels.get("mysql_root_password") or node_config.get("db_password") or "root"
    replication_user = node_config.get("replication_user") or "replicator"
    replication_password = labels.get("mysql_replication_password") or node_config.get("replication_password") or root_password
    engine_name = (cluster.engine or "mysql").lower()
    if "maria" in engine_name:
        vendor = "mariadb"
    elif "percona" in engine_name:
        vendor = "percona"
    else:
        vendor = "mysql"
    existing_replicas = db.query(Node).filter(Node.cluster_id == cluster.id, Node.role == "replica").count()
    created, new_hosts = _upsert_replica_nodes(
        db,
        cluster,
        nodes,
        mysql_port,
        data_directory,
        {"server_port": str(mysql_port), "mysql_exporter_port": "9104", "exporter_port": "9104"},
    )
    if not new_hosts:
        raise ValueError("No MySQL replica hosts were provided")
    if not primary_ip:
        raise ValueError("MySQL primary node is required before a replica can be added")

    source_vars = {
        "ssh_config": ssh_config,
        "mysql_root_password": root_password,
        "mysql_replication_user": replication_user,
        "mysql_replication_password": replication_password,
        "mysql_vendor": vendor,
    }
    print(f"Preparing MySQL primary {primary_ip} to accept replicas")
    source = AnsibleRunner(inventory=[primary_ip])
    source_result = source.configure(roles=["mysql_replication_source"], vars=source_vars)
    if not source_result.get("configured", False):
        return _fail_added_nodes(
            db, job, cluster, created, job_id,
            source_result.get("error", "Failed to prepare the MySQL primary for replication"),
        )

    for offset, host in enumerate(new_hosts):
        replica_vars = {
            "ssh_config": ssh_config,
            "mysql_role": "replica",
            "mysql_server_id": existing_replicas + offset + 2,
            "mysql_primary_host": primary_ip,
            "mysql_primary_port": mysql_port,
            "mysql_port": mysql_port,
            "mysql_version": (version or cluster.version or "8.4").strip(),
            "mysql_vendor": vendor,
            "mysql_data_directory": data_directory,
            "mysql_root_password": root_password,
            "mysql_replication_user": replication_user,
            "mysql_replication_password": replication_password,
            "mysql_install_software": True,
            "force_clean_install": False,
            "cluster_id": str(cluster.id),
            "cluster_name": cluster.name,
            "engine": cluster.engine,
        }
        print(f"Installing MySQL replica {host} from {primary_ip}:{mysql_port}")
        install = AnsibleRunner(inventory=[host])
        # Skip prometheus_exporters on Add Replica — GitHub downloads often fail in lab
        # and would abort before my.cnf / buffer pool sizing is applied.
        result = install.configure(roles=["mysql_replication"], vars=replica_vars)
        if not result.get("configured", False):
            return _fail_added_nodes(
                db, job, cluster, created, job_id,
                result.get("error", f"MySQL replica installation failed on {host}"),
            )

    for node in created:
        node.state = "ready"
    _append_read_only(cluster, new_hosts, mysql_port)
    cluster.status = "ready"
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    job.logs_uri = f"/api/tasks/{job_id}/logs"
    db.commit()
    print(f"MySQL replica nodes are ready: {new_hosts}")
    return job.id


def _add_mongodb_replicas(db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id: str, primary_ip: str) -> str:
    data_directory = data_directory or "/var/lib/mongodb"
    try:
        mongo_port = int(port or 27017)
    except (TypeError, ValueError):
        mongo_port = 27017
    original = _original_payload(db, cluster)
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    repl_set_name = str(original.get("mongo_repl_set_name") or labels.get("repl_set_name") or "rs0").strip() or "rs0"
    raw_version = (version or cluster.version or "7.0").strip()
    mongodb_version = raw_version if "." in raw_version else f"{raw_version}.0"
    created, new_hosts = _upsert_replica_nodes(
        db,
        cluster,
        nodes,
        mongo_port,
        data_directory,
        {"mongodb_port": mongo_port, "repl_set_name": repl_set_name, "exporter_port": "9216"},
    )
    if not new_hosts:
        raise ValueError("No MongoDB replica hosts were provided")
    if not primary_ip:
        raise ValueError("MongoDB primary node is required before a replica can be added")

    existing = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    members = []
    for node in existing:
        if node.ip and f"{node.ip}:{mongo_port}" not in members:
            members.append(f"{node.ip}:{mongo_port}")
    ansible_vars = {
        "ssh_config": ssh_config,
        "mongodb_version": mongodb_version,
        "mongodb_port": mongo_port,
        "mongodb_repl_set_name": repl_set_name,
        "mongodb_data_dir": data_directory,
        "mongodb_replicaset_do_init": False,
        # Lab/multipass often cannot download GitHub exporter tarballs; mongod sizing still applies.
        "mongodb_exporter_install": False,
        "prometheus_exporter_install_node": False,
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
    }
    print(f"Installing MongoDB {mongodb_version} on {new_hosts}")
    install = AnsibleRunner(inventory=new_hosts)
    # Skip prometheus_exporters on Add Replica — GitHub downloads often fail in lab
    # and would abort before mongod config/sizing is applied.
    result = install.configure(roles=["mongodb_replicaset"], vars=ansible_vars)
    if not result.get("configured", False):
        return _fail_added_nodes(
            db, job, cluster, created, job_id,
            result.get("error", "MongoDB replica installation failed"),
        )

    print(f"Registering {new_hosts} on replica set {repl_set_name} via {primary_ip}")
    # Include known peers so initiate (if needed) always maps to this primary.
    peers = [
        f"{node.ip}:{mongo_port}"
        for node in existing
        if node.ip and node.ip not in new_hosts and f"{node.ip}:{mongo_port}"
    ]
    register = AnsibleRunner(inventory=[primary_ip])
    registered = register.configure(
        roles=["mongodb_add_member"],
        vars={
            "ssh_config": ssh_config,
            "mongodb_port": mongo_port,
            "mongodb_repl_set_name": repl_set_name,
            "mongodb_primary_host": f"{primary_ip}:{mongo_port}",
            # New hosts only for rs.add; primary is passed separately for initiate.
            "mongodb_new_members": [f"{host}:{mongo_port}" for host in new_hosts]
            + [p for p in peers if p != f"{primary_ip}:{mongo_port}"],
        },
    )
    if not registered.get("configured", False):
        return _fail_added_nodes(
            db, job, cluster, created, job_id,
            registered.get("error", "Failed to add the replica to the MongoDB replica set"),
        )

    for node in created:
        node.state = "ready"
    endpoints = dict(cluster.endpoints or {})
    if not endpoints.get("read_write"):
        endpoints["read_write"] = f"{primary_ip}:{mongo_port}"
    endpoints["connection_string"] = f"mongodb://{','.join(members)}/?replicaSet={repl_set_name}"
    cluster.endpoints = endpoints
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(cluster, "endpoints")
    _append_read_only(cluster, new_hosts, mongo_port)
    cluster.status = "ready"
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    job.logs_uri = f"/api/tasks/{job_id}/logs"
    db.commit()
    print(f"MongoDB replica nodes are ready: {new_hosts}")
    return job.id


def _add_redis_replicas(db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id: str, primary_ip: str) -> str:
    topology = (cluster.topology or "").lower().replace("_", "-")
    if "cluster" in topology and "sentinel" not in topology and "replica" not in topology:
        raise ValueError(
            "Adding a node to a sharded Redis Cluster is not supported by Add Replica. "
            "Use this action for Redis replica and Redis Sentinel."
        )
    try:
        redis_port = int(port or 6379)
    except (TypeError, ValueError):
        redis_port = 6379
    if redis_port < 1024 or redis_port > 65535:
        redis_port = 6379
    data_directory = data_directory or "/var/lib/redis"
    original = _original_payload(db, cluster)
    from ..routers.clusters import _get_redis_password
    redis_password = _get_redis_password(cluster, db) or original.get("redis_password") or ""
    redis_maxmemory = original.get("redis_maxmemory") or "1gb"
    use_sentinel = "sentinel" in topology
    sentinel_port, sentinel_quorum, sentinel_master = (26379, 2, "mymaster")
    node_labels = {"redis_port": redis_port, "exporter_port": "9121"}
    if use_sentinel:
        sentinel_port, sentinel_quorum, sentinel_master = _redis_sentinel_settings(cluster, original)
        node_labels["sentinel"] = True
        node_labels["sentinel_port"] = sentinel_port
    created, new_hosts = _upsert_replica_nodes(
        db,
        cluster,
        nodes,
        redis_port,
        data_directory,
        node_labels,
    )
    if not new_hosts:
        raise ValueError("No Redis replica hosts were provided")
    if not primary_ip:
        raise ValueError("Redis primary node is required before a replica can be added")

    base_vars = {
        "ssh_config": ssh_config,
        "redis_port": redis_port,
        "redis_password": redis_password,
        # "1gb"/"auto" triggers RAM sizing via redis_maxmemory_effective (extra-vars
        # cannot override set_fact for the same name).
        "redis_maxmemory": redis_maxmemory if redis_maxmemory not in ("", None) else "1gb",
        "redis_bind": "0.0.0.0",
        "redis_version": (version or cluster.version or "7.2").strip(),
        "redis_data_dir": data_directory,
        "redis_role": "replica",
        "redis_master_host": primary_ip,
        "redis_master_port": redis_port,
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
    }
    if use_sentinel:
        base_vars.update({
            "redis_sentinel_port": sentinel_port,
            "redis_sentinel_quorum": sentinel_quorum,
            "redis_sentinel_master_name": sentinel_master,
        })
    role_name = "redis_sentinel" if use_sentinel else "redis_replica"
    for host in new_hosts:
        print(f"Installing Redis replica {host} from {primary_ip}:{redis_port}")
        install = AnsibleRunner(inventory=[host])
        result = install.configure(roles=[role_name], vars=base_vars)
        if not result.get("configured", False):
            return _fail_added_nodes(
                db, job, cluster, created, job_id,
                result.get("error", f"Redis replica installation failed on {host}"),
            )

    for node in created:
        node.state = "ready"
    _append_read_only(cluster, new_hosts, redis_port)
    if use_sentinel:
        saved = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
        hosts = saved.get("sentinel_hosts")
        if not isinstance(hosts, list):
            hosts = []
        known = {item.get("ip") for item in hosts if isinstance(item, dict)}
        for host in new_hosts:
            if host in known:
                continue
            hosts.append({
                "ip": host,
                "hostname": host,
                "port": sentinel_port,
                "master_name": sentinel_master,
                "quorum": sentinel_quorum,
            })
        saved["sentinel_hosts"] = hosts
        saved["sentinel_port"] = sentinel_port
        saved["sentinel_master_name"] = sentinel_master
        saved["sentinel_quorum"] = sentinel_quorum
        cluster.labels = saved
        flag_modified(cluster, "labels")
    cluster.status = "ready"
    job.status = "succeeded"
    job.completed_at = datetime.utcnow()
    job.logs_uri = f"/api/tasks/{job_id}/logs"
    db.commit()
    print(f"Redis replica nodes are ready: {new_hosts}")
    return job.id


@celery_app.task(name="tasks.add_replica.add_replica_nodes")
def add_replica_nodes(job_id: str) -> str:
    """Add replica nodes to an existing cluster"""
    db: Session = None
    log_file_path = None
    log_capture = None
    
    try:
        # Setup log file immediately - BEFORE any other operations
        log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"))
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"job_{job_id}.log")
        
        # Create log capture with file path - file will be created immediately
        log_capture = LogCapture(log_file_path=log_file_path)
        
        # Open database connection
        db = SessionLocal()
        
    except Exception as early_error:
        # If we can't even create log file, write to a fallback location
        try:
            fallback_log_dir = os.path.join(os.getcwd(), "logs", "jobs")
            os.makedirs(fallback_log_dir, exist_ok=True)
            log_file_path = os.path.join(fallback_log_dir, f"job_{job_id}.log")
            with open(log_file_path, 'w', encoding='utf-8') as f:
                f.write(f"CRITICAL: Failed to initialize logging: {early_error}\n")
                f.write(f"Job ID: {job_id}\n")
                f.write(f"Timestamp: {datetime.utcnow()}\n")
        except:
            pass  # If even fallback fails, we can't do anything
        raise early_error
    
    # Now enter the log capture context
    with log_capture:
        print("=" * 80)
        print("🚀🚀🚀 ADD REPLICA NODES TASK STARTED 🚀🚀🚀")
        print(f"   Job ID: {job_id}")
        print(f"   Timestamp: {datetime.utcnow()}")
        print(f"   Log file: {log_file_path}")
        print("=" * 80)
        
        try:
            # Get job from database
            job = db.query(Job).filter(Job.id == job_id).one_or_none()
            if not job:
                raise ValueError(f"Job {job_id} not found in database")
            
            print(f"\n✅ Job found in database:")
            print(f"   Type: {job.type}")
            print(f"   Cluster ID: {job.cluster_id}")
            print(f"   Current status: {job.status}")
            print(f"   Payload present: {job.payload is not None}")
            
            # Update job status
            job.status = "running"
            job.started_at = datetime.utcnow()
            db.commit()
            
            # Get cluster
            cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).one_or_none()
            if not cluster:
                raise ValueError(f"Cluster {job.cluster_id} not found")
            
            print(f"\n📋 Cluster details:")
            print(f"   Name: {cluster.name}")
            print(f"   Engine: {cluster.engine}")
            print(f"   Version: {cluster.version}")
            print(f"   Status: {cluster.status}")
            
            payload = job.payload or {}
            print(f"\n📦 Payload keys: {list(payload.keys())}")
            
            nodes = payload.get("nodes", [])
            ssh_config = payload.get("ssh_config", {})
            primary_node = payload.get("primary_node", {})
            engine_lower = (cluster.engine or "").lower()
            is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
            if "mongo" in engine_lower:
                default_port, default_dir = 27017, "/var/lib/mongodb"
            elif "redis" in engine_lower or engine_lower == "valkey":
                default_port, default_dir = 6379, "/var/lib/redis"
            elif engine_lower == "clickhouse":
                default_port, default_dir = 9000, "/var/lib/clickhouse"
            elif engine_lower in ("mysql", "mariadb", "percona") or "mysql" in engine_lower:
                default_port, default_dir = 3306, "/var/lib/mysql"
            else:
                major = (cluster.version or "16").split(".")[0]
                default_port, default_dir = 5432, f"/var/lib/postgresql/{major}/main"
            port = payload.get("port", default_port)
            if not payload.get("data_directory"):
                payload["data_directory"] = default_dir
            data_directory = payload.get("data_directory")
            version = payload.get("version", cluster.version)
            install_software = payload.get("install_software", True)
            include_in_load_balancer = payload.get("include_in_load_balancer", False)
            synchronous_replication = payload.get("synchronous_replication", False)
            replica_mode = payload.get("replica_mode", "create_new")  # "create_new" or "import_existing"
            exporter_port_value = (
                payload.get("postgres_exporter_port")
                or (payload.get("node_config", {}) or {}).get("exporter_port")
                or (cluster.labels.get("postgres_exporter_port") if isinstance(cluster.labels, dict) else None)
            )
            try:
                exporter_port = int(exporter_port_value) if exporter_port_value is not None else 9187
            except (TypeError, ValueError):
                exporter_port = 9187
            if is_postgres:
                if not isinstance(cluster.labels, dict) or cluster.labels is None:
                    cluster.labels = {}
                cluster.labels["postgres_exporter_port"] = str(exporter_port)
            
            # For import_existing mode
            existing_postgresql_version = payload.get("existing_postgresql_version")
            existing_postgresql_port = payload.get("existing_postgresql_port")
            existing_data_directory = payload.get("existing_data_directory")

            print(f"\n📋 Replica Configuration:")
            print(f"   Primary Node: {primary_node.get('ip', 'N/A')}")
            print(f"   Replica Mode: {replica_mode}")
            print(f"   Nodes to add: {len(nodes)}")
            print(f"   Port: {port}")
            print(f"   Version: {version}")
            print(f"   Install Software: {install_software}")
            primary_ip = (primary_node.get("ip") or "").strip()
            if engine_lower == "clickhouse":
                return _add_clickhouse_replicas(
                    db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id,
                )
            if "mongo" in engine_lower:
                return _add_mongodb_replicas(
                    db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id, primary_ip,
                )
            if "redis" in engine_lower or engine_lower == "valkey":
                return _add_redis_replicas(
                    db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id, primary_ip,
                )
            if engine_lower in ("mysql", "mariadb", "percona") or ("mysql" in engine_lower and "mongo" not in engine_lower):
                return _add_mysql_replicas(
                    db, job, cluster, nodes, ssh_config, port, data_directory, version, job_id, primary_ip,
                )
            if not is_postgres:
                raise ValueError(
                    f"Adding a replica for {cluster.engine} cannot use the PostgreSQL installer. "
                    f"This cluster expects port {port} and data directory {data_directory}."
                )

            # TimescaleDB 2.x is not a PostgreSQL major. Resolve the PG major separately.
            timescaledb_version = ""
            node_config_payload = payload.get("node_config") if isinstance(payload.get("node_config"), dict) else {}
            original_job = db.query(Job).filter(
                Job.cluster_id == cluster.id,
                Job.type.in_(["provision_cluster", "import_cluster"]),
            ).order_by(Job.created_at.desc()).first()
            original_payload = original_job.payload if original_job and isinstance(original_job.payload, dict) else {}
            original_node_config = original_payload.get("node_config") if isinstance(original_payload.get("node_config"), dict) else {}
            if engine_lower in ("timescaledb", "timescale"):
                timescaledb_version = str(cluster.version or version or "").strip()
                pg_major = str(
                    node_config_payload.get("postgresql_version")
                    or original_node_config.get("postgresql_version")
                    or "16"
                ).split(".")[0]
                if pg_major not in ("14", "15", "16", "17", "18"):
                    pg_major = "16"
                version = pg_major
                print(f"   TimescaleDB {timescaledb_version} replica will use PostgreSQL {version}")
            try:
                client_binary = ensure_postgres_client(version, logger=print)
                print(f"   PostgreSQL client binary ensured at: {client_binary}")
            except RuntimeError as client_error:
                print(f"   ⚠️  Unable to ensure PostgreSQL client binaries: {client_error}")
                raise
            
            # Get existing nodes from database
            existing_nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
            created_nodes = []
            
            print(f"\n💾 Creating node records in database...")
            # Create Node records in database
            for node_config in nodes:
                node_host = node_config.get("host", "").strip()
                # IMPORTANT: Use port from node_config if provided, otherwise use default port from payload
                node_port = node_config.get("port")
                if node_port is None:
                    node_port = port
                else:
                    # Ensure port is an integer
                    try:
                        node_port = int(node_port)
                    except (ValueError, TypeError):
                        node_port = port
                node_data_dir = node_config.get("data_directory", data_directory)

                # Check if node already exists (check by IP and port)
                # For same server, we need to check both IP and port to distinguish nodes
                existing_node = None
                for n in existing_nodes:
                    node_labels = n.labels if isinstance(n.labels, dict) else {}
                    existing_node_port = node_labels.get("port", None)
                    # Match if same IP and (no port info in existing node or same port)
                    if n.ip == node_host:
                        if existing_node_port is None or str(existing_node_port) == str(node_port):
                            existing_node = n
                            break
                
                if existing_node:
                    node = existing_node
                    node.state = "provisioning"
                    # Update labels with port info
                    if not isinstance(node.labels, dict):
                        node.labels = {}
                    node.labels["port"] = node_port
                    node.labels["data_directory"] = node_data_dir
                    node.labels["exporter_port"] = str(exporter_port)
                    node.labels["postgres_exporter_port"] = str(exporter_port)
                    node.labels["patroni_rest_port"] = "8008"  # Default Patroni REST API port
                    print(f"   ✅ Updated existing node: {node_host}:{node_port}")
                else:
                    import uuid
                    node = Node(
                        id=str(uuid.uuid4()),
                        cluster_id=cluster.id,
                        ip=node_host,
                        hostname=node_host,
                        role="replica",
                        state="provisioning",
                        labels={
                            "port": node_port,
                            "data_directory": node_data_dir,
                            "exporter_port": str(exporter_port),
                            "postgres_exporter_port": str(exporter_port),
                            "patroni_rest_port": "8008",  # Default Patroni REST API port
                        }
                    )
                    db.add(node)
                    print(f"   ✅ Created new node: {node_host}:{node_port}")
                
                db.flush()
                created_nodes.append({
                    "node": node,
                    "host": node_host,
                    "port": node_port,
                    "data_directory": node_data_dir,
                    "exporter_port": exporter_port,
                })

            db.commit()
            print(f"   ✅ Total {len(created_nodes)} node(s) ready for provisioning")
            
            print(f"\n{'='*80}")
            print(f"🚀 STARTING ADD REPLICA NODES TASK")
            print(f"{'='*80}")
            print(f"Cluster ID: {cluster.id}")
            print(f"Cluster Name: {cluster.name}")
            print(f"Version: {version}")
            print(f"Primary Node: {primary_node.get('ip', 'N/A')}")
            print(f"Replica Mode: {replica_mode}")
            print(f"Replica Nodes to add: {len(created_nodes)}")
            
            if replica_mode == "import_existing":
                print(f"Import Mode: Existing PostgreSQL will be joined to cluster")
                print(f"  Existing PostgreSQL Version: {existing_postgresql_version or 'N/A'}")
                print(f"  Existing PostgreSQL Port: {existing_postgresql_port or 'N/A'}")
                print(f"  Existing Data Directory: {existing_data_directory or 'N/A'}")
            
            print(f"{'='*80}\n")

            # Extract PostgreSQL version number for directory (for template calculation only)
            if 'R' in version.upper():
                pg_version_dir = version.upper().replace('.', '').replace('R', 'R')
                pg_version_num = ''.join(filter(str.isdigit, version.split('.')[0]))
                data_dir_template = f"/var/lib/postgresql/{pg_version_num}R/main"
            else:
                pg_version_dir = version.split('.')[0] if '.' in version else version
                data_dir_template = f"/var/lib/postgresql/{pg_version_dir}/main"
            
            # Use data_directory from payload if provided, otherwise use template
            # NOTE: Each node in the nodes array can have its own data_directory
            # The final_data_directory here is just the default for logging
            final_data_directory = data_directory or data_dir_template

            # Debug: Log raw values from payload
            print(f"\n📋 Raw Values from Payload:")
            print(f"  install_software (raw): {payload.get('install_software')}")
            print(f"  replica_mode (raw): {replica_mode}")
            print(f"  install_software (after logic): {install_software}")
            print("")
            
            print(f"📋 Configuration:")
            print(f"  PostgreSQL Version: {version} (directory: {pg_version_dir})")
            print(f"  Default Data Directory: {final_data_directory}")
            print(f"  Port: {port}")
            print(f"  Install Software: {install_software} (replica_mode: {replica_mode})")
            print(f"  Include in Load Balancer: {include_in_load_balancer}")
            print(f"  Synchronous Replication: {synchronous_replication}")
            print("")
            print(f"📋 Replica Nodes Configuration:")
            for idx, node_info in enumerate(created_nodes):
                print(f"  Node {idx + 1}: {node_info['host']}:{node_info['port']}")
                print(f"    Data Directory: {node_info['data_directory']}")
                print(f"    Port (from form): {node_info['port']} (type: {type(node_info['port']).__name__})")
            print("")

            # Prepare Ansible variables
            replica_hosts = [node["host"] for node in created_nodes]
            all_hosts = [primary_node.get("ip")] + replica_hosts if primary_node.get("ip") else replica_hosts
            
            print(f"📋 Target Hosts:")
            for host in all_hosts:
                print(f"  - {host}")
            print("")

            # Get node config for passwords
            # If node_config not provided in request, try to get from cluster's original job
            # Otherwise use defaults
            node_config = dict(node_config_payload or {})
            
            # If passwords not provided, try to get from cluster's original provision job
            if not node_config.get("db_password") or not node_config.get("replication_password"):
                print("📋 Password not provided in request, attempting to retrieve from cluster's original configuration...")
                if original_node_config:
                    # Use original passwords if not provided in current request
                    if not node_config.get("db_password") and original_node_config.get("db_password"):
                        node_config["db_password"] = original_node_config["db_password"]
                        print("  ✓ Retrieved db_password from cluster's original configuration")
                    
                    if not node_config.get("replication_password") and original_node_config.get("replication_password"):
                        node_config["replication_password"] = original_node_config["replication_password"]
                        print("  ✓ Retrieved replication_password from cluster's original configuration")
                    elif not node_config.get("replication_password"):
                        # If replication_password not in original, use db_password
                        node_config["replication_password"] = node_config.get("db_password", "postgres")
                        print("  ℹ Using db_password for replication_password (not found in original config)")
            
            # Extract passwords with safe defaults
            postgres_password = node_config.get("db_password")
            if not postgres_password or postgres_password is None:
                postgres_password = 'postgres'
            postgres_password = str(postgres_password)
            
            replication_password = node_config.get("replication_password")
            if not replication_password or replication_password is None:
                # If no replication_password, use postgres_password
                replication_password = postgres_password
            replication_password = str(replication_password)
            
            print(f"\n🔐 Passwords configured for replica nodes:")
            print(f"   postgres_password: {'*' * len(postgres_password)}")
            print(f"   replication_password: {'*' * len(replication_password)}")
            
            # Get etcd hosts from primary node or cluster
            # For replica nodes, we need to get etcd hosts from the primary node's cluster
            # For now, we'll use the primary node IP as etcd host (assuming etcd is on primary)
            etcd_hosts = [{"ip": primary_node.get("ip")}]
            
            # Determine if any node is on same server as primary
            primary_ip = primary_node.get("ip")
            same_server_nodes = []
            new_server_nodes = []
            
            for node_info in created_nodes:
                node_host = node_info["host"]
                # Check if node is on same server as primary
                if node_host == primary_ip:
                    same_server_nodes.append(node_info)
                    print(f"📌 Node {node_host} is on same server as primary - will use different port/directory")
                else:
                    new_server_nodes.append(node_info)
            
            extensions = payload.get("extensions") or original_payload.get("extensions") or []
            if not isinstance(extensions, list):
                extensions = [extensions]
            if "pg_stat_statements" not in extensions:
                extensions.append("pg_stat_statements")
            if engine_lower in ("timescaledb", "timescale") and "timescaledb" not in extensions:
                extensions.append("timescaledb")

            # Prepare Ansible variables for replica nodes
            encoded_pg_password = quote_plus(postgres_password)
            ansible_vars = {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name,
                "postgresql_version": version,
                "timescaledb_version": timescaledb_version,
                "pg_version": pg_version_dir,  # Version number without R for directory
                "postgresql_port": port,
                "data_directory": final_data_directory,  # Default data directory (can be overridden per node)
                "primary_node": primary_node.get("ip"),
                # Patroni/etcd role expects IP strings (not node dicts) for membership checks
                # and ETCD_INITIAL_CLUSTER. Per-node port/dir stay in host_vars / *_server_nodes.
                "primary_nodes": [primary_ip],
                "replica_nodes": [node["host"] for node in created_nodes],
                "same_server_nodes": [
                    {
                        "host": node["host"],
                        "port": node["port"],
                        "data_directory": node["data_directory"],
                    }
                    for node in same_server_nodes
                ],
                "new_server_nodes": [
                    {
                        "host": node["host"],
                        "port": node["port"],
                        "data_directory": node["data_directory"],
                    }
                    for node in new_server_nodes
                ],
                "replication_password": replication_password,
                "postgres_password": postgres_password,
                "etcd_hosts": etcd_hosts,
                "install_software": install_software if replica_mode == "create_new" else False,  # Don't install for import_existing
                "include_in_load_balancer": include_in_load_balancer,
                "synchronous_replication": synchronous_replication,
                "ssh_config": ssh_config,
                "is_replica": True,  # Flag to indicate this is a replica node setup
                "replica_mode": replica_mode,  # "create_new" or "import_existing"
                "clonefrom": True,  # Enable clonefrom for replica nodes (Patroni will clone from primary)
                "extensions": extensions,
                "postgres_exporter_port": exporter_port,
                "postgres_exporter_data_source": f"postgresql://postgres:{encoded_pg_password}@127.0.0.1:{port}/postgres?sslmode=disable",
                # Cleanup options - for replica nodes, clean install by default when creating new
                "force_clean_install": replica_mode == "create_new",
                "import_existing": replica_mode == "import_existing",
            }
            
            # Add import_existing specific variables
            if replica_mode == "import_existing":
                ansible_vars["existing_postgresql_version"] = existing_postgresql_version or version
                ansible_vars["existing_postgresql_port"] = existing_postgresql_port or port
                ansible_vars["existing_data_directory"] = existing_data_directory
                ansible_vars["import_existing"] = True

            # Add node config if available
            if node_config:
                ansible_vars["node_config"] = node_config

            # Merge backup configuration for pgBackRest role
            backup_settings = {}
            if isinstance(cluster.labels, dict):
                label_backup = cluster.labels.get("backup")
                if isinstance(label_backup, dict):
                    backup_settings.update(label_backup)
                for key in (
                    "backup_storage_type",
                    "backup_bucket",
                    "backup_s3_endpoint",
                    "backup_region",
                    "backup_aws_access_key",
                    "backup_aws_secret_key",
                    "backup_gcs_key",
                    "enable_encryption",
                    "encryption_passphrase",
                ):
                    if cluster.labels.get(key) is not None:
                        backup_settings.setdefault(key, cluster.labels.get(key))
            for key in ("backup", "backup_settings"):
                value = payload.get(key)
                if isinstance(value, dict):
                    backup_settings.update({k: v for k, v in value.items() if v is not None})

            backup_storage_type = (
                payload.get("backup_storage_type")
                or backup_settings.get("backup_storage_type")
                or backup_settings.get("storage_type")
                or "local"
            )
            if backup_storage_type not in ("local", "s3", "gcs"):
                backup_storage_type = "local"

            ansible_vars.update(
                {
                    "backup_storage_type": backup_storage_type,
                    "backup_bucket": backup_settings.get("backup_bucket") or backup_settings.get("bucket"),
                    "backup_s3_endpoint": backup_settings.get("backup_s3_endpoint") or backup_settings.get("s3_endpoint"),
                    "backup_region": backup_settings.get("backup_region") or backup_settings.get("region"),
                    "backup_aws_access_key": backup_settings.get("backup_aws_access_key"),
                    "backup_aws_secret_key": backup_settings.get("backup_aws_secret_key"),
                    "backup_gcs_key": backup_settings.get("backup_gcs_key"),
                    "enable_encryption": bool(backup_settings.get("enable_encryption", False)),
                    "encryption_passphrase": backup_settings.get("encryption_passphrase"),
                }
            )

            print(f"\n📋 Running Ansible playbook for replica nodes...")
            print(f"  Roles: postgresql_patroni, pgbackrest")
            print(f"  Target: {replica_hosts}")
            print("")

            # Create host_vars for per-host data_directory and port
            # IMPORTANT: For same server nodes, skip install_software (PostgreSQL already installed)
            host_vars = {}
            for node_info in created_nodes:
                host = node_info["host"]
                is_same_server = host == primary_ip
                
                # For same server: skip install, only init database and setup service
                # For new server: install PostgreSQL first
                node_install_software = install_software if not is_same_server else False
                
                # Ensure postgresql_port is an integer (not string)
                # This is critical - Ansible expects integer for port calculations
                postgresql_port = node_info["port"]
                if isinstance(postgresql_port, str):
                    try:
                        postgresql_port = int(postgresql_port)
                    except ValueError:
                        postgresql_port = 5432
                elif not isinstance(postgresql_port, int):
                    postgresql_port = int(postgresql_port) if postgresql_port else 5432
                
                host_vars[host] = {
                    "data_directory": node_info["data_directory"],
                    "postgresql_port": postgresql_port,
                    "install_software": node_install_software,
                    "is_same_server": is_same_server,
                    "postgres_exporter_port": exporter_port,
                }
                
                if is_same_server:
                    print(f"  Host {host}: SAME SERVER - skip install, only init service")
                    print(f"    data_directory={node_info['data_directory']}, postgresql_port={postgresql_port} (type: {type(postgresql_port).__name__})")
                else:
                    print(f"  Host {host}: NEW SERVER - install PostgreSQL + setup")
                    print(f"    data_directory={node_info['data_directory']}, postgresql_port={postgresql_port} (type: {type(postgresql_port).__name__})")
            print("")

            # Run Ansible playbook
            ans = AnsibleRunner(inventory=replica_hosts)
            result = ans.configure(
                roles=["postgresql_patroni", "pgbackrest"],
                vars=ansible_vars,
                host_vars=host_vars,
            )

            if not result.get("configured", False):
                error_msg = result.get("error", "Ansible configuration failed")
                print(f"\n❌ Ansible configuration failed: {error_msg}")
                
                # Update node states to failed
                for node_info in created_nodes:
                    node_info["node"].state = "failed"
                
                job.status = "failed"
                job.error_message = error_msg
                job.completed_at = datetime.utcnow()
                job.logs_uri = f"/api/tasks/{job_id}/logs"
                db.commit()
                return job.id

            print(f"\n✅ Ansible configuration completed successfully")

            # Ensure Prometheus exporters are present on replica hosts
            exporter_hosts = list({node["host"] for node in created_nodes if node.get("host")})
            if exporter_hosts:
                print(f"\n📋 Ensuring Prometheus exporters on replica hosts: {exporter_hosts}")
                exporter_vars = {
                    "cluster_id": str(cluster.id),
                    "cluster_name": cluster.name,
                    "engine": cluster.engine,
                    "postgresql_version": version,
                    "timescaledb_version": timescaledb_version,
                    "ssh_config": ssh_config,
                    "prometheus_exporter_install_method": payload.get("prometheus_exporter_install_method", "auto"),
                }

                exporter_runner = AnsibleRunner(inventory=exporter_hosts)
                exporter_result = exporter_runner.configure(
                    roles=["prometheus_exporters"],
                    vars=exporter_vars,
                )

                if not exporter_result.get("configured", False):
                    error_msg = exporter_result.get("error", "Prometheus exporter configuration failed")
                    print(f"\n❌ Prometheus exporter configuration failed: {error_msg}")
                    for node_info in created_nodes:
                        node_info["node"].state = "failed"
                    job.status = "failed"
                    job.error_message = error_msg
                    job.completed_at = datetime.utcnow()
                    job.logs_uri = f"/api/tasks/{job_id}/logs"
                    db.commit()
                    return job.id

                print(f"✅ Prometheus exporters configured successfully on replica hosts")

            # Update node states to ready
            for node_info in created_nodes:
                node_obj = node_info["node"]
                node_obj.state = "ready"
                existing_labels = node_obj.labels if isinstance(node_obj.labels, dict) else {}
                updated_labels = dict(existing_labels) if isinstance(existing_labels, dict) else {}
                updated_labels["exporter_port"] = str(exporter_port)
                updated_labels["postgres_exporter_port"] = str(exporter_port)
                node_obj.labels = updated_labels
            
            # Update cluster endpoints with replica nodes for read-only
            # Get all replica nodes (including newly added ones)
            all_replica_nodes = db.query(Node).filter(
                Node.cluster_id == cluster.id,
                Node.role == "replica",
                Node.state == "ready"
            ).all()
            
            # Get primary node for read_write endpoint
            primary_node = db.query(Node).filter(
                Node.cluster_id == cluster.id,
                Node.role.in_(["primary", None])
            ).first()
            
            # Update endpoints
            if not cluster.endpoints or not isinstance(cluster.endpoints, dict):
                cluster.endpoints = {}
            
            # Read-write endpoint: use primary node
            if primary_node:
                primary_port = primary_node.labels.get("port") if isinstance(primary_node.labels, dict) and "port" in primary_node.labels else 5432
                cluster.endpoints["read_write"] = f"{primary_node.ip}:{primary_port}"
            
            # Read-only endpoints: use all replica nodes (comma-separated or array)
            if all_replica_nodes:
                replica_endpoints = []
                for replica_node in all_replica_nodes:
                    replica_port = replica_node.labels.get("port") if isinstance(replica_node.labels, dict) and "port" in replica_node.labels else 5432
                    replica_endpoints.append(f"{replica_node.ip}:{replica_port}")
                
                # Store as array for multiple replica endpoints
                cluster.endpoints["read_only"] = replica_endpoints if len(replica_endpoints) > 1 else replica_endpoints[0]
                print(f"📝 Updated read-only endpoints: {cluster.endpoints['read_only']}")
            else:
                # If no replica nodes, read_only should be empty or use primary as fallback
                if primary_node:
                    primary_port = primary_node.labels.get("port") if isinstance(primary_node.labels, dict) and "port" in primary_node.labels else 5432
                    cluster.endpoints["read_only"] = f"{primary_node.ip}:{primary_port}"
                    print(f"⚠️  No replica nodes found, using primary as read-only endpoint: {cluster.endpoints['read_only']}")
            
            # Update Prometheus service discovery with all nodes (including new replicas)
            try:
                from ..services.prom_sd import PromSDSync, default_prom_sd_dir
                prom_sd = PromSDSync(base_dir=default_prom_sd_dir())
                
                # Get all nodes for this cluster (primary + replicas)
                all_nodes = db.query(Node).filter(
                    Node.cluster_id == cluster.id,
                    Node.state == "ready"
                ).all()
                
                # Build targets list with detected postgres_exporter ports
                targets = []
                target_labels_map: Dict[str, Dict[str, str]] = {}
                primary_exporter_port: Optional[int] = None

                for node in all_nodes:
                    node_labels = node.labels if isinstance(node.labels, dict) else {}
                    preferred_port = (
                        node_labels.get("exporter_port")
                        or node_labels.get("postgres_exporter_port")
                        or exporter_port
                    )
                    try:
                        preferred_port = int(preferred_port)
                    except (TypeError, ValueError):
                        preferred_port = exporter_port

                    resolved_port = probe_exporter_port(node.ip, preferred_port)
                    target = f"{node.ip}:{resolved_port}"
                    targets.append(target)

                    role_value = (node.role or node_labels.get("role") or "unknown").lower()
                    if role_value in ("leader", "primary"):
                        role_value = "primary"
                        if primary_exporter_port is None:
                            primary_exporter_port = resolved_port
                    elif role_value in ("replica", "standby", "secondary", "follower"):
                        role_value = "replica"
                    elif role_value not in ("primary", "replica"):
                        role_value = "unknown"
                    target_labels_map[target] = {"role": role_value}

                    if isinstance(node_labels, dict):
                        node_labels["postgres_exporter_port"] = str(resolved_port)
                        node.labels = node_labels
                
                prom_sd.write_targets(
                    job_name=f"cluster_{cluster.id}",
                    targets=targets,
                    labels={
                        "cluster_id": str(cluster.id),
                        "engine": cluster.engine,
                        "cluster_name": cluster.name,
                    },
                    target_labels=target_labels_map,
                )
                print(f"✅ Prometheus service discovery updated with {len(targets)} target(s)")

                if primary_exporter_port is not None:
                    cluster.labels["postgres_exporter_port"] = str(primary_exporter_port)
            except Exception as e:
                print(f"⚠️  Failed to update Prometheus service discovery: {e}")
            
            cluster.status = "ready"
            job.status = "succeeded"
            job.completed_at = datetime.utcnow()
            job.logs_uri = f"/api/tasks/{job_id}/logs"
            job.success_message = f"Successfully added {len(created_nodes)} replica node(s)"
            
            db.commit()
            print(f"\n✅ Logs written to: {log_file_path}")
            print(f"\n✅✅✅ ADD REPLICA NODES TASK COMPLETED SUCCESSFULLY ✅✅✅")
            return job.id

        except Exception as e:
            db.rollback()
            error_msg = f"Failed to add replica nodes: {str(e)}"
            print(f"\n❌❌❌ ADD REPLICA NODES TASK FAILED ❌❌❌")
            print(f"   Error: {error_msg}")
            import traceback
            traceback.print_exc()

            if 'job' in locals():
                job.status = "failed"
                job.error_message = error_msg
                job.completed_at = datetime.utcnow()
                job.logs_uri = f"/api/tasks/{job_id}/logs" if log_file_path else None
                if 'created_nodes' in locals():
                    for node_info in created_nodes:
                        node_info["node"].state = "failed"
                db.commit()
            
            raise e
        finally:
            if db:
                db.close()

