from datetime import datetime
from sqlalchemy.orm import Session
import os
import sys
import io
import socket
import re
import secrets
import string
from urllib.parse import quote_plus
def probe_exporter_port(node_ip: str, preferred_port: int) -> int:
    """
    Try to determine the active postgres_exporter port by attempting TCP connects.
    Prioritises the preferred_port, then common defaults (9187, 9188).
    """
    candidates = []
    for port in (preferred_port, 9187, 9188):
        if port not in candidates:
            candidates.append(port)

    for port in candidates:
        try:
            with socket.create_connection((node_ip, port), timeout=2.0):
                return port
        except OSError:
            continue
    return preferred_port

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, InfrastructureProfile, ProfileConfig, CredentialRef, Node
from ..services.terraform_runner import TerraformRunner
from ..services.ansible_runner import AnsibleRunner
from ..services.prom_sd import PromSDSync, default_prom_sd_dir
from ..services.vault_client import get_vault_client
from ..services.postgres_client import ensure_postgres_client
from ..services.topology import (
    normalize_topology,
    is_pg_standalone,
    is_pg_pgedge,
    postgres_ansible_role,
    apply_postgres_mode_labels,
)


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
            # Create log file immediately and open for writing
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


@celery_app.task(name="tasks.provision.provision_cluster")
def provision_cluster(job_id: str) -> str:
    """Provision a database cluster"""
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
        print("🚀🚀🚀 PROVISION_CLUSTER TASK STARTED 🚀🚀🚀")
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
            # Access type attribute - Job model has 'type' column, not 'job_type'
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
            print(f"   Environment: {getattr(cluster, 'environment', 'N/A')}")
            print(f"   Version: {cluster.version}")
            
            payload = job.payload or {}
            print(f"\n📦 Payload keys: {list(payload.keys())}")
            print(f"📦 Payload topology: {payload.get('topology', 'NOT PROVIDED')}")
            
            # Determine deployment type
            environment = payload.get("environment", cluster.environment if hasattr(cluster, 'environment') else "onprem")
            print(f"🌍 Environment: {environment}")
            
            if environment == "onprem":
                print(f"\n🏠 On-premise deployment detected")
                
                # Extract nodes from payload
                nodes_config = payload.get("nodes", {})
                print(f"   Nodes config type: {type(nodes_config)}")
                print(f"   Nodes config: {nodes_config}")
                
                primary_nodes = nodes_config.get("primary", [])
                replica_nodes = nodes_config.get("replica", [])
                
                # Handle list or dict format
                if isinstance(primary_nodes, dict):
                    primary_nodes = list(primary_nodes.keys()) if primary_nodes else []
                if isinstance(replica_nodes, dict):
                    replica_nodes = list(replica_nodes.keys()) if replica_nodes else []
                
                if not primary_nodes:
                    raise ValueError("No primary nodes specified for on-premise deployment")
                
                print(f"\n📦 Nodes extracted:")
                print(f"   Primary nodes: {primary_nodes}")
                print(f"   Replica nodes: {replica_nodes}")
                print(f"   Total nodes: {len(primary_nodes) + len(replica_nodes)} ({len(primary_nodes)} primary, {len(replica_nodes)} replica)")
                
                # Get SSH configuration
                ssh_config = payload.get("ssh_config", {})
                print(f"\n🔑 SSH User: {ssh_config.get('user', 'N/A')}")
                
                # Get deployment options
                options = payload.get("options", {})
                print(f"\n⚙️  Options:")
                print(f"   install_software: {options.get('install_software', True)}")
                print(f"   disable_firewall: {options.get('disable_firewall', False)}")
                print(f"   disable_selinux: {options.get('disable_selinux', False)}")
                
                # Log cluster name and labels (tags)
                print(f"\n📋 Cluster Information:")
                print(f"   Name: {cluster.name}")
                print(f"   Labels (Tags): {cluster.labels if isinstance(cluster.labels, dict) else {}}")
                
                # Get node configuration
                node_config = payload.get("node_config", {})
                print(f"\n🗄️  Node Config: port={node_config.get('server_port', 5432)}, user={node_config.get('db_user', 'postgres')}")
                
                # Extract passwords from node_config with safe defaults
                # Ensure postgres_password is always a non-empty string
                try:
                    postgres_password_raw = node_config.get('db_password')
                    # Handle None, empty string, or any falsy value
                    if not postgres_password_raw or (isinstance(postgres_password_raw, str) and not postgres_password_raw.strip()):
                        postgres_password = 'postgres'
                    else:
                        # Convert to string and strip whitespace
                        postgres_password = str(postgres_password_raw).strip()
                        # If empty after conversion/strip, use default
                        if not postgres_password:
                            postgres_password = 'postgres'
                except Exception as e:
                    print(f"⚠️  Error extracting db_password: {e}, using default")
                    postgres_password = 'postgres'
                
                # Final validation - ensure postgres_password is always a valid non-empty string
                if not isinstance(postgres_password, str):
                    print(f"⚠️  postgres_password is not a string (type: {type(postgres_password)}), converting...")
                    postgres_password = str(postgres_password) if postgres_password is not None else 'postgres'
                
                if not postgres_password or len(postgres_password) == 0:
                    print(f"⚠️  postgres_password is empty, using default")
                    postgres_password = 'postgres'
                
                # Final assertion
                assert isinstance(postgres_password, str), f"postgres_password must be str, got {type(postgres_password)}"
                assert len(postgres_password) > 0, "postgres_password must not be empty"
                
                # Only set replication_password if there are replica nodes
                # If no replicas, use postgres_password as fallback (Patroni still needs it in config)
                has_replicas = len(replica_nodes) > 0
                if has_replicas:
                    try:
                        replication_password_raw = node_config.get('replication_password')
                        # Handle None, empty string, or any falsy value
                        if not replication_password_raw or (isinstance(replication_password_raw, str) and not replication_password_raw.strip()):
                            replication_password = postgres_password
                        else:
                            # Convert to string and strip whitespace
                            replication_password = str(replication_password_raw).strip()
                            # If empty after conversion/strip, use postgres_password
                            if not replication_password:
                                replication_password = postgres_password
                    except Exception as e:
                        print(f"⚠️  Error extracting replication_password: {e}, using postgres_password")
                        replication_password = postgres_password
                    
                    # Final validation
                    if not isinstance(replication_password, str):
                        print(f"⚠️  replication_password is not a string (type: {type(replication_password)}), using postgres_password")
                        replication_password = postgres_password
                    
                    if not replication_password or len(replication_password) == 0:
                        print(f"⚠️  replication_password is empty, using postgres_password")
                        replication_password = postgres_password
                    
                    # Final assertion
                    assert isinstance(replication_password, str), f"replication_password must be str, got {type(replication_password)}"
                    assert len(replication_password) > 0, "replication_password must not be empty"
                    
                    print(f"\n🔐 Passwords configured (with replicas): postgres_password={'*' * len(postgres_password)}, replication_password={'*' * len(replication_password)}")
                else:
                    # No replicas - use postgres_password for replication (Patroni config still requires it)
                    replication_password = postgres_password
                    print(f"\n🔐 Passwords configured (single node, no replicas): postgres_password={'*' * len(postgres_password)}, replication_password=same as postgres")
                
                # Prepare all nodes for Ansible
                all_nodes = primary_nodes + replica_nodes
                
                # Validate that we have valid remote node IPs
                validated_nodes = []
                for node in all_nodes:
                    if node and node.strip():
                        node_clean = node.strip()
                        # Ensure it's not localhost
                        if node_clean not in ["127.0.0.1", "localhost", "::1", "0.0.0.0"]:
                            validated_nodes.append(node_clean)
                
                if not validated_nodes:
                    error_msg = "No valid remote node IPs found. Cannot deploy to localhost. Please provide valid node IP addresses."
                    print(f"\n❌ {error_msg}")
                    print(f"   Primary nodes provided: {primary_nodes}")
                    print(f"   Replica nodes provided: {replica_nodes}")
                    raise ValueError(error_msg)
                
                if len(validated_nodes) != len(all_nodes):
                    print(f"\n⚠️  Warning: Some node IPs were filtered out as localhost/invalid")
                    print(f"   Original nodes: {all_nodes}")
                    print(f"   Validated nodes: {validated_nodes}")
                
                all_nodes = validated_nodes
                print(f"\n✅ Validated remote nodes for deployment: {all_nodes}")
                
                # Map engine to Ansible role
                # Check if topology is master-master for PostgreSQL (use pgedge)
                # Priority: payload topology > cluster topology > default "single"
                topology = payload.get("topology") or getattr(cluster, 'topology', None) or "single"
                
                # CRITICAL: Force immediate output to ensure visibility
                print("\n" + "="*80)
                print("🔍 TOPOLOGY DETECTION - CRITICAL SECTION")
                print("="*80)
                print(f"   From payload: {payload.get('topology', 'NOT PROVIDED')}")
                print(f"   From cluster: {getattr(cluster, 'topology', 'NOT SET')}")
                print(f"   Final topology: {topology}")
                print(f"   Engine: {cluster.engine}")
                print("="*80)
                
                # Normalize topology string (strip whitespace, handle variations)
                topology_normalized = normalize_topology(topology)
                use_pgedge = is_pg_pgedge(
                    engine=cluster.engine,
                    topology=topology_normalized,
                    labels=cluster.labels,
                )
                # Single-node PostgreSQL without Patroni/etcd
                use_standalone = is_pg_standalone(
                    engine=cluster.engine,
                    topology=topology_normalized,
                    labels=cluster.labels,
                )
                
                # Detect MySQL topology for role selection
                is_mysql_replication = (
                    cluster.engine.lower() in ["mysql", "mariadb", "percona"] and
                    topology_normalized in ["primary-replica", "replication", "master-slave", "master-replica"]
                )
                
                # Detect MySQL Galera topology
                is_mysql_galera = (
                    cluster.engine.lower() in ["mysql", "mariadb", "percona"] and
                    topology_normalized in ["galera", "mysql-galera", "ha", "multi-master", "wsrep"]
                )
                # Prefer explicit ansible_role label when wizard/day-2 set it
                _label_role = ""
                if isinstance(cluster.labels, dict):
                    _label_role = str(cluster.labels.get("ansible_role") or "").strip()
                if _label_role == "mysql_galera":
                    is_mysql_galera = True
                
                engine_role_map = {
                    # Standalone/single/default → mysql_replication (1+ nodes).
                    # Explicit orchestrator/proxysql topology opts into Orchestrator+ProxySQL.
                    "postgresql": postgres_ansible_role(
                        engine=cluster.engine,
                        topology=topology_normalized,
                        labels=cluster.labels,
                    ),
                    "mysql": (
                        "mysql_galera" if is_mysql_galera
                        else (
                            "mysql_orchestrator_proxysql"
                            if topology_normalized in (
                                "orchestrator",
                                "proxysql",
                                "orchestrator-proxysql",
                                "mysql-orchestrator",
                            )
                            else "mysql_replication"
                        )
                    ),
                    "mariadb": (
                        "mysql_galera" if is_mysql_galera
                        else (
                            "mysql_orchestrator_proxysql"
                            if topology_normalized in (
                                "orchestrator",
                                "proxysql",
                                "orchestrator-proxysql",
                                "mysql-orchestrator",
                            )
                            else "mysql_replication"
                        )
                    ),
                    "percona": (
                        "mysql_galera" if is_mysql_galera
                        else (
                            "mysql_orchestrator_proxysql"
                            if topology_normalized in (
                                "orchestrator",
                                "proxysql",
                                "orchestrator-proxysql",
                                "mysql-orchestrator",
                            )
                            else "mysql_replication"
                        )
                    ),
                    "timescaledb": "postgresql_patroni",
                    "redis": "redis_sentinel",
                    "clickhouse": "clickhouse",
                    "mssql": "mssql",
                    "sqlserver": "mssql",
                    "elasticsearch": "elasticsearch",
                    "opensearch": "elasticsearch",
                }
                engine_role = engine_role_map.get(cluster.engine.lower(), f"{cluster.engine}_patroni")
                if _label_role in (
                    "mysql_galera",
                    "mysql_orchestrator_proxysql",
                    "mysql_replication",
                    "elasticsearch",
                    "mongodb_shard",
                    "mongodb_replicaset",
                ):
                    engine_role = _label_role
                
                # CRITICAL: Force immediate output to ensure visibility
                print("\n" + "="*80)
                print("🔍 ENGINE & ROLE DETECTION - CRITICAL SECTION")
                print("="*80)
                print(f"   Engine (raw): {cluster.engine}")
                print(f"   Engine (lower): {cluster.engine.lower()}")
                print(f"   Topology (raw): {topology}")
                print(f"   Topology (normalized): {topology_normalized}")
                print(f"   use_pgedge: {use_pgedge}")
                print(f"   use_standalone: {use_standalone}")
                print(f"   is_mysql_replication: {is_mysql_replication}")
                print(f"   is_mysql_galera: {is_mysql_galera}")
                print(f"   Selected role: {engine_role}")
                if use_standalone:
                    print("   MODE: postgresql_standalone — no Patroni, no etcd")
                print(f"   Engine role map:")
                for eng, role in engine_role_map.items():
                    print(f"     - {eng}: {role}")
                print("="*80)
                
                if use_pgedge:
                    print(f"\n🔄 Using pgedge for master-master PostgreSQL topology")
                    print(f"   Topology: {topology}")
                    # For master-master, all nodes should be treated as primary
                    # Combine primary and replica nodes as all masters
                    all_master_nodes = primary_nodes + replica_nodes
                    print(f"   All nodes will be configured as master nodes: {all_master_nodes}")
                    # Update primary_nodes to include all nodes for pgedge
                    primary_nodes = all_master_nodes
                    replica_nodes = []  # No replicas in master-master setup
                
                # Extract port from node_config
                _default_port = 5432
                if cluster.engine.lower().startswith('postgres'):
                    _default_port = 5432
                elif cluster.engine.lower() in ["mysql", "mariadb", "percona"]:
                    _default_port = 3306
                elif cluster.engine.lower() == "clickhouse":
                    _default_port = 8123
                elif cluster.engine.lower() in ("mssql", "sqlserver"):
                    _default_port = 1433
                else:
                    _default_port = 3306
                server_port = node_config.get('server_port', _default_port)
                
                # Initialize variables to avoid UnboundLocalError
                postgresql_port = None
                exporter_port = None
                mysql_port = None
                mysql_exporter_port = None
                postgresql_version = None
                mysql_version = None
                mysql_vendor = None
                
                # PostgreSQL-specific configuration
                if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    postgresql_port = server_port
                    exporter_port_value = (
                        payload.get("postgres_exporter_port")
                        or node_config.get("exporter_port")
                        or (cluster.labels.get("postgres_exporter_port") if isinstance(cluster.labels, dict) else None)
                    )
                    try:
                        exporter_port = int(exporter_port_value) if exporter_port_value is not None else 9187
                    except (TypeError, ValueError):
                        exporter_port = 9187
                    node_config.setdefault("exporter_port", exporter_port)
                    
                    # TimescaleDB 2.30 is not a PostgreSQL major. The form sends the PostgreSQL major separately.
                    if cluster.engine.lower() in ("timescaledb", "timescale"):
                        pg_major = str(node_config.get("postgresql_version") or "16").split(".")[0]
                        postgresql_version = pg_major if pg_major in ("14", "15", "16", "17", "18") else "16"
                    else:
                        # Extract PostgreSQL version - use major version number for package installation
                        postgresql_version = cluster.version.split('.')[0] if '.' in cluster.version else cluster.version
                        postgresql_version = ''.join(filter(str.isdigit, postgresql_version)) or '14'
                
                # MySQL-specific configuration
                if cluster.engine.lower() in ["mysql", "mariadb", "percona"]:
                    mysql_port = server_port
                    mysql_vendor = payload.get("vendor", "mysql").lower()
                    if mysql_vendor not in ["mysql", "mariadb", "percona"]:
                        mysql_vendor = "mysql"
                    
                    # Keep the selected line (8.4, 11.4, 10.11). Do not collapse it to a single digit.
                    mysql_version = (cluster.version or "").strip() or "8.4"
                    
                    # MySQL exporter port configuration
                    mysql_exporter_port_value = (
                        payload.get("mysql_exporter_port")
                        or node_config.get("exporter_port")
                        or (cluster.labels.get("mysql_exporter_port") if isinstance(cluster.labels, dict) else None)
                    )
                    try:
                        mysql_exporter_port = int(mysql_exporter_port_value) if mysql_exporter_port_value is not None else 9104
                    except (TypeError, ValueError):
                        mysql_exporter_port = 9104  # Default MySQL exporter port
                    node_config.setdefault("exporter_port", mysql_exporter_port)
                
                # Stamp durable mode labels + decide etcd (Patroni only)
                etcd_hosts = None
                from sqlalchemy.orm.attributes import flag_modified as _flag_labels
                if use_pgedge:
                    print(f"\n📋 pgedge master-master topology - etcd/Patroni not required")
                    cluster.labels = apply_postgres_mode_labels(cluster.labels, mode="pgedge")
                    _flag_labels(cluster, "labels")
                    db.commit()
                elif use_standalone:
                    print(f"\n📋 PostgreSQL standalone topology - etcd/Patroni not required")
                    print("   Skipping etcd_hosts (standalone systemd PostgreSQL only)")
                    cluster.labels = apply_postgres_mode_labels(cluster.labels, mode="standalone")
                    _flag_labels(cluster, "labels")
                    db.commit()
                elif cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    cluster.labels = apply_postgres_mode_labels(cluster.labels, mode="patroni")
                    _flag_labels(cluster, "labels")
                    db.commit()
                    etcd_hosts = payload.get("etcd_hosts")
                    if not etcd_hosts:
                        etcd_hosts = [{"ip": node} for node in primary_nodes]
                        print(f"\n📋 etcd_hosts not provided, using primary nodes: {etcd_hosts}")
                    else:
                        print(f"\n📋 etcd_hosts from payload: {etcd_hosts}")
                
                # Extract additional options from node_config
                use_vendor_repos = node_config.get("use_vendor_repos", True)
                enable_ssl = node_config.get("enable_ssl", False)
                
                # PostgreSQL-specific version configuration
                if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    print(f"\n📋 PostgreSQL Version Configuration:")
                    print(f"   Cluster version (from form): {cluster.version}")
                    print(f"   PostgreSQL version (for package): {postgresql_version}")
                    try:
                        # Try with fallback enabled - will use any available pg_basebackup if exact version not found
                        client_binary = ensure_postgres_client(cluster.version, logger=print, allow_fallback=True)
                        print(f"   PostgreSQL client binary ensured at: {client_binary}")
                    except RuntimeError as client_error:
                        print(f"   ⚠️  Unable to ensure PostgreSQL client binaries: {client_error}")
                        # For on-premise deployments, we can continue if client is not critical
                        # (pg_basebackup is mainly used for backups, which can be done on remote nodes)
                        print(f"   ⚠️  Continuing provisioning - PostgreSQL client will be installed on cluster nodes via Ansible")
                        print(f"   ⚠️  Note: Local pg_basebackup may be needed for controller-based backups")
                        client_binary = None  # Set to None to indicate not available locally
                else:
                    # For MySQL and other engines, no PostgreSQL client needed
                    client_binary = None
                    print(f"\n📋 {cluster.engine.capitalize()} Version Configuration:")
                    print(f"   Cluster version (from form): {cluster.version}")
                
                # Determine Prometheus deployment parameters
                # Extensions are only relevant for PostgreSQL
                extensions = []
                if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    extensions = payload.get("extensions") or []
                    if not isinstance(extensions, list):
                        extensions = [extensions]
                    required_extensions = ["pg_stat_statements"]
                    for required_extension in required_extensions:
                        if required_extension not in extensions:
                            extensions.append(required_extension)
                    if cluster.engine.lower() in ("timescaledb", "timescale") and "timescaledb" not in extensions:
                        extensions.append("timescaledb")

                # Resolve default data directory based on engine
                default_data_directory = node_config.get("data_directory")
                if not default_data_directory:
                    if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                        # PostgreSQL default data directory
                        default_data_directory = f"/var/lib/postgresql/{postgresql_version}/main"
                    elif cluster.engine.lower() in ["mysql", "mariadb", "percona"]:
                        # MySQL/MariaDB/Percona default data directory
                        default_data_directory = "/var/lib/mysql"
                    elif cluster.engine.lower() == "clickhouse":
                        default_data_directory = "/var/lib/clickhouse"
                    elif cluster.engine.lower() in ("mssql", "sqlserver"):
                        default_data_directory = "/var/opt/mssql"
                    else:
                        # Fallback for other engines
                        default_data_directory = node_config.get("data_directory", "/var/lib/data")

                # Standalone must use Debian pg_createcluster path — wizard often sends
                # Patroni default /var/lib/postgresql/data which is not a cluster dir.
                if use_standalone and (
                    not default_data_directory
                    or str(default_data_directory).rstrip("/") == "/var/lib/postgresql/data"
                    or str(default_data_directory).startswith("/var/lib/postgresql/data/")
                ):
                    default_data_directory = f"/var/lib/postgresql/{postgresql_version}/main"
                    print(f"   standalone data_directory forced → {default_data_directory}")

                # Derive backup configuration for pgBackRest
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

                # Prepare Ansible variables
                ansible_vars = {
                    "cluster_id": str(cluster.id),
                    "cluster_name": cluster.name,
                    "engine": cluster.engine,
                    "vendor": payload.get("vendor", cluster.engine),
                    "version": cluster.version,
                    "topology": topology,  # Use detected topology (not from payload directly)
                    "primary_nodes": primary_nodes,
                    "replica_nodes": replica_nodes,
                    "node_config": node_config,
                    "install_software": options.get("install_software", True),
                    "disable_firewall": options.get("disable_firewall", False),
                    "disable_selinux": options.get("disable_selinux", False),
                    "use_vendor_repos": use_vendor_repos,  # Use vendor repositories
                    "enable_ssl": enable_ssl,  # Enable SSL/TLS encryption
                    "ssh_config": ssh_config,
                    "backup_storage_type": backup_storage_type,
                    "backup_bucket": backup_settings.get("backup_bucket") or backup_settings.get("bucket"),
                    "backup_s3_endpoint": backup_settings.get("backup_s3_endpoint") or backup_settings.get("s3_endpoint"),
                    "backup_region": backup_settings.get("backup_region") or backup_settings.get("region"),
                    "backup_aws_access_key": backup_settings.get("backup_aws_access_key"),
                    "backup_aws_secret_key": backup_settings.get("backup_aws_secret_key"),
                    "backup_gcs_key": backup_settings.get("backup_gcs_key"),
                    "enable_encryption": bool(backup_settings.get("enable_encryption", False)),
                    "encryption_passphrase": backup_settings.get("encryption_passphrase"),
                    # Cleanup options - remove existing packages/data for fresh install
                    "force_clean_install": options.get("force_clean_install", True),  # Default to True for new clusters
                    "import_existing": options.get("import_existing", False),  # Set to True when importing existing cluster
                }
                
                # Add PostgreSQL-specific variables
                if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    encoded_pg_password = quote_plus(postgres_password)
                    ansible_vars.update({
                        "postgresql_version": postgresql_version,
                        "timescaledb_version": cluster.version if cluster.engine.lower() in ("timescaledb", "timescale") else "",
                        "postgresql_port": postgresql_port,
                        "postgres_exporter_port": exporter_port,
                        "postgres_exporter_data_source": f"postgresql://postgres:{encoded_pg_password}@127.0.0.1:{postgresql_port}/postgres?sslmode=disable",
                        "postgres_exporter_custom_queries": True,
                        "postgres_exporter_database_include_regex": ".*",
                        # Required for prometheus_exporters role (Patroni/pgedge set this in-role;
                        # standalone has no nested include — must pass from provision).
                        "prometheus_exporter_install_postgres": True,
                        "postgres_password": postgres_password,
                        "replication_password": replication_password,
                        "extensions": extensions,
                        "data_directory": default_data_directory,
                    })
                    if use_standalone:
                        ansible_vars["postgresql_listen_addresses"] = "0.0.0.0"
                        print("   prometheus_exporter_install_postgres: True (standalone)")
                        print("   postgresql_listen_addresses: 0.0.0.0")
                
                # Add MySQL-specific variables
                if cluster.engine.lower() in ["mysql", "mariadb", "percona"]:
                    # Extract MySQL credentials
                    mysql_root_password = node_config.get('db_password', 'root')
                    mysql_replication_password = node_config.get('replication_password', mysql_root_password)
                    
                    # Determine data directory (use from form input, default to /var/lib/mysql)
                    mysql_data_directory = node_config.get("data_directory", "/var/lib/mysql")
                    
                    # MySQL exporter port (default 9104; never use 0)
                    try:
                        mysql_exporter_port = int(node_config.get("exporter_port") or 9104)
                        if mysql_exporter_port <= 0:
                            mysql_exporter_port = 9104
                    except (TypeError, ValueError):
                        mysql_exporter_port = 9104
                    
                    # MySQL exporter password (can be different from root password for security)
                    mysql_exporter_password = node_config.get("exporter_password", "exporter_password")
                    
                    # Generate strong random passwords for auto-generated users
                    # Monitoring: MUST avoid # ! & ? @ : so mysqld_exporter .my.cnf/DSN works (see prometheus/mysqld_exporter#761)
                    monitoring_alphabet = string.ascii_letters + string.digits + "-_"
                    # Advisor/management: can use broader alphabet (used from backend with proper escaping)
                    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
                    
                    # Monitoring user: for mysqld_exporter, Health Score; alphanumeric + - _ only so DSN does not break
                    mysql_monitoring_password = ''.join(secrets.choice(monitoring_alphabet) for _ in range(32))
                    
                    # Advisor user: for query analysis, index suggestions, schema analysis
                    mysql_advisor_password = ''.join(secrets.choice(alphabet) for _ in range(32))
                    
                    # Management user: for DDL, DML, grant/revoke privileges, change password, backup/restore
                    mysql_management_password = ''.join(secrets.choice(alphabet) for _ in range(32))
                    
                    # Backend server IP(s) to grant monitoring/advisor/management users (avoids "unauthenticated" / Aborted connection in MySQL logs).
                    # Backend IPs dari .env (BACKEND_SERVER_IP, BACKEND_PUBLIC_IP) atau payload backend_server_ips.
                    from app.config import get_backend_server_ips
                    mysql_backend_server_ips = list(get_backend_server_ips())
                    # Allow payload to override or add more IPs
                    payload_backend_ips = payload.get("backend_server_ips") or node_config.get("backend_server_ips")
                    if isinstance(payload_backend_ips, list) and payload_backend_ips:
                        mysql_backend_server_ips = list(dict.fromkeys(mysql_backend_server_ips + [x.strip() for x in payload_backend_ips if isinstance(x, str) and x.strip()]))
                    elif isinstance(payload_backend_ips, str) and payload_backend_ips.strip():
                        if payload_backend_ips.strip() not in mysql_backend_server_ips:
                            mysql_backend_server_ips.append(payload_backend_ips.strip())
                    # Single IP for backward compatibility (first in list, or None if none set)
                    mysql_monitoring_backend_ip = mysql_backend_server_ips[0] if mysql_backend_server_ips else None

                    ansible_vars.update({
                        "mysql_version": mysql_version,
                        "mysql_vendor": mysql_vendor,
                        "mysql_port": mysql_port,
                        "mysql_data_directory": mysql_data_directory,
                        "mysql_root_password": mysql_root_password,
                        "mysql_replication_user": node_config.get("replication_user", "replicator"),
                        "mysql_replication_password": mysql_replication_password,
                        "mysql_use_vendor_repos": use_vendor_repos,
                        "mysql_install_software": options.get("install_software", True),
                        "mysql_exporter_port": mysql_exporter_port,
                        "mysql_exporter_password": mysql_exporter_password,
                        "mysql_exporter_data_source": f"exporter:{mysql_exporter_password}@tcp(127.0.0.1:{mysql_port})/",
                        "mysql_monitoring_password": mysql_monitoring_password,
                        "mysql_monitoring_backend_ip": mysql_monitoring_backend_ip,
                        "mysql_backend_server_ips": mysql_backend_server_ips,
                        "mysql_advisor_password": mysql_advisor_password,
                        "mysql_management_password": mysql_management_password,
                    })
                
                # Add Galera-specific variables if Galera cluster
                if is_mysql_galera:
                    # For Galera, all nodes are primary nodes
                    ansible_vars.update({
                        "mysql_galera_cluster": True,
                        "mysql_galera_cluster_name": cluster.name.replace(" ", "_").lower()[:50],  # Cluster name as Galera cluster name
                        "mysql_galera_nodes": primary_nodes,  # All nodes for Galera cluster
                        "mysql_role": "primary",  # All nodes are primary in Galera
                    })
                    print(f"\n🔗 Galera Cluster Configuration:")
                    print(f"   Cluster name: {ansible_vars['mysql_galera_cluster_name']}")
                    print(f"   Nodes: {primary_nodes}")
                    print(f"   Total nodes: {len(primary_nodes)}")
                    if mysql_backend_server_ips:
                        print(f"   Backend IPs (monitoring/management): {mysql_backend_server_ips}")
                    else:
                        print(f"   Backend IPs: none set (set BACKEND_SERVER_IP or payload backend_server_ips so control-plane can connect)")
                
                # Add pgedge-specific variables if using pgedge
                if use_pgedge:
                    ansible_vars["pgedge_home"] = payload.get("pgedge_home", "/opt/pgedge")
                    ansible_vars["pgedge_version"] = payload.get("pgedge_version", "latest")
                    ansible_vars["replication_user"] = payload.get("replication_user", "replicator")
                    print(f"\n📦 pgedge Configuration:")
                    print(f"   pgedge_home: {ansible_vars['pgedge_home']}")
                    print(f"   pgedge_version: {ansible_vars['pgedge_version']}")
                    print(f"   replication_user: {ansible_vars['replication_user']}")
                
                # Add ClickHouse-specific variables
                if cluster.engine.lower() == "clickhouse":
                    clickhouse_http_port = int(node_config.get("server_port") or server_port or 8123)
                    clickhouse_tcp_port = int(node_config.get("clickhouse_tcp_port") or 9000)
                    clickhouse_data_dir = default_data_directory
                    # Version for repo: use stable or version from cluster (e.g. 24.8 -> use in repo)
                    clickhouse_version = (cluster.version or "24.8").strip()
                    # nodes payload is {primary, replica}, and those values are the inventory hostnames
                    node_hosts = [str(host) for host in (primary_nodes + replica_nodes) if host]
                    enable_keeper = len(node_hosts) >= 3
                    ansible_vars.update({
                        "clickhouse_http_port": clickhouse_http_port,
                        "clickhouse_tcp_port": clickhouse_tcp_port,
                        "clickhouse_data_dir": clickhouse_data_dir,
                        "clickhouse_version": clickhouse_version,
                        "data_directory": default_data_directory,
                        "clickhouse_enable_keeper": enable_keeper,
                        "clickhouse_keeper_nodes": node_hosts[:3],
                        # For prometheus_exporters role (clickhouse_exporter)
                        "prometheus_exporter_install_clickhouse": True,
                        "clickhouse_exporter_scrape_uri": f"http://127.0.0.1:{clickhouse_http_port}",
                        "clickhouse_exporter_port": 9363,
                    })
                    print(f"\n📦 ClickHouse Configuration:")
                    print(f"   HTTP port: {clickhouse_http_port}, TCP port: {clickhouse_tcp_port}")
                    print(f"   Data dir: {clickhouse_data_dir}, version: {clickhouse_version}")

                # Add Microsoft SQL Server (Linux) variables
                if cluster.engine.lower() in ("elasticsearch", "opensearch"):
                    es_http = int(node_config.get("server_port") or server_port or 9200)
                    es_seeds = [h for h in (primary_nodes + replica_nodes) if h]
                    ansible_vars.update({
                        "elasticsearch_version": (cluster.version or "8.15.0").strip(),
                        "elasticsearch_major": str((cluster.version or "8").strip().split(".")[0] or "8"),
                        "elasticsearch_cluster_name": cluster.name.replace(" ", "-").lower()[:40] or "dbone-es",
                        "elasticsearch_http_port": es_http,
                        "elasticsearch_seed_hosts": es_seeds if len(es_seeds) > 1 else [],
                        "elasticsearch_initial_master_nodes": es_seeds if len(es_seeds) > 1 else [],
                        "elasticsearch_data_dir": default_data_directory or "/var/lib/elasticsearch",
                        "prometheus_exporter_install_node": True,
                    })
                    print(f"   Elasticsearch http={es_http} seeds={es_seeds}")

                if cluster.engine.lower() in ("mssql", "sqlserver"):
                    mssql_port = int(node_config.get("server_port") or server_port or 1433)
                    mssql_version = (cluster.version or "2022").strip()
                    mssql_sa_password = (
                        node_config.get("db_password")
                        or postgres_password
                        or ""
                    )
                    ansible_vars.update({
                        "mssql_port": mssql_port,
                        "mssql_version": mssql_version,
                        "mssql_sa_password": mssql_sa_password,
                        "mssql_pid": node_config.get("mssql_pid") or payload.get("mssql_pid") or "Developer",
                        "mssql_data_dir": default_data_directory or "/var/opt/mssql",
                        "data_directory": default_data_directory or "/var/opt/mssql",
                        # Skip engine exporter for MVP; node_exporter still installed
                        "prometheus_exporter_install_mssql": False,
                    })
                    print(f"\n📦 SQL Server Configuration:")
                    print(f"   Port: {mssql_port}, version: {mssql_version}, data: {default_data_directory}")
                
                print(f"\n⚙️  All Options:")
                print(f"   install_software: {ansible_vars['install_software']}")
                print(f"   disable_firewall: {ansible_vars['disable_firewall']}")
                print(f"   disable_selinux: {ansible_vars['disable_selinux']}")
                print(f"   use_vendor_repos: {ansible_vars['use_vendor_repos']}")
                print(f"   enable_ssl: {ansible_vars['enable_ssl']}")
                if 'extensions' in ansible_vars:
                    print(f"   extensions: {ansible_vars['extensions']}")
                print(f"   force_clean_install: {ansible_vars['force_clean_install']}")
                print(f"   import_existing: {ansible_vars['import_existing']}")
                
                # Print version info based on engine
                if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    print(f"\n📦 PostgreSQL Version Info:")
                    print(f"   Cluster version (from form): {ansible_vars['version']}")
                    print(f"   PostgreSQL version (for package): {ansible_vars.get('postgresql_version', 'N/A')}")
                    print(f"   Package name will be: postgresql-{ansible_vars.get('postgresql_version', 'N/A')}")
                elif cluster.engine.lower() in ["mysql", "mariadb", "percona"]:
                    print(f"\n📦 {cluster.engine.capitalize()} Version Info:")
                    print(f"   Cluster version (from form): {ansible_vars['version']}")
                    print(f"   {cluster.engine.capitalize()} version (for package): {ansible_vars.get('mysql_version', 'N/A')}")
                    print(f"   Vendor: {ansible_vars.get('mysql_vendor', 'mysql')}")
                    print(f"   Package name will be: {ansible_vars.get('mysql_vendor', 'mysql')}-server-{ansible_vars.get('mysql_version', 'N/A')}")
                elif cluster.engine.lower() == "clickhouse":
                    print(f"\n📦 ClickHouse Version Info:")
                    print(f"   Cluster version (from form): {ansible_vars['version']}")
                    print(f"   ClickHouse version (for repo): {ansible_vars.get('clickhouse_version', 'N/A')}")
                elif cluster.engine.lower() in ("mssql", "sqlserver"):
                    print(f"\n📦 SQL Server Version Info:")
                    print(f"   Cluster version (from form): {ansible_vars['version']}")
                    print(f"   MSSQL version (for repo): {ansible_vars.get('mssql_version', 'N/A')}")
                
                print(f"\n📋 Summary of All Configuration:")
                print(f"   ✅ Cluster Name: {cluster.name}")
                print(f"   ✅ Tags (Labels): {list(cluster.labels.keys()) if isinstance(cluster.labels, dict) else []}")
                print(f"   ✅ Install Software: {ansible_vars['install_software']}")
                print(f"   ✅ Disable Firewall: {ansible_vars['disable_firewall']}")
                print(f"   ✅ Disable SELinux/AppArmor: {ansible_vars['disable_selinux']}")
                
                print(f"\n🎬 Starting Ansible configuration...")
                print(f"   Installing software: {ansible_vars['install_software']}")
                print(f"   Engine: {cluster.engine}")
                print(f"   ✅ Adding engine role: {engine_role}")
                print(f"   📋 Ansible vars keys: {list(ansible_vars.keys())}")
                print(f"   🔐 Has postgres_password: {'postgres_password' in ansible_vars}")
                print(f"   🔐 Has replication_password: {'replication_password' in ansible_vars}")
                if not use_pgedge and not use_standalone:
                    print(f"   📡 etcd_hosts: {etcd_hosts}")
                    ansible_vars["etcd_hosts"] = etcd_hosts  # Only add etcd_hosts for Patroni
                    # Persist for Prometheus SD (etcd metrics scrape) on later refresh
                    if not isinstance(cluster.labels, dict) or cluster.labels is None:
                        cluster.labels = {}
                    cluster.labels["etcd_hosts"] = etcd_hosts
                    from sqlalchemy.orm.attributes import flag_modified
                    flag_modified(cluster, "labels")
                elif use_standalone:
                    ansible_vars["install_haproxy"] = False
                    ansible_vars["install_pgbouncer"] = False
                
                # Print version info based on engine
                if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    print(f"   📦 PostgreSQL version in ansible_vars: {ansible_vars.get('postgresql_version', 'NOT SET')}")
                elif cluster.engine.lower() in ["mysql", "mariadb", "percona"]:
                    print(f"   📦 {cluster.engine.capitalize()} version in ansible_vars: {ansible_vars.get('mysql_version', 'NOT SET')}")
                    print(f"   📦 {cluster.engine.capitalize()} vendor in ansible_vars: {ansible_vars.get('mysql_vendor', 'NOT SET')}")
                elif cluster.engine.lower() == "clickhouse":
                    print(f"   📦 ClickHouse version in ansible_vars: {ansible_vars.get('clickhouse_version', 'NOT SET')}")
                print(f"   📦 Version in ansible_vars: {ansible_vars.get('version', 'NOT SET')}")
                
                # Determine roles to run
                roles_to_run = []
                roles_to_run.append("os_baseline")
                if options.get("install_software", True):
                    roles_to_run.append(engine_role)
                if cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge"):
                    roles_to_run.append("pgbackrest")
                # ClickHouse lab/multipass often fails on clickhouse_exporter GitHub/Go build;
                # keep sizing/membership reliable (add_replica already skips exporters for CH).
                if cluster.engine.lower() != "clickhouse":
                    roles_to_run.append("prometheus_exporters")
                else:
                    print("   ⏭️  Skipping prometheus_exporters for ClickHouse (exporter builds are flaky in lab)")
                
                print(f"\n📋 Roles to execute: {roles_to_run}")
                print(f"\n🎬 Starting Ansible execution...")
                print(f"   Target nodes: {all_nodes}")
                print(f"   Number of roles: {len(roles_to_run)}")
                sys.stdout.flush()  # Ensure output is flushed before Ansible starts
                
                # MySQL Replication requires separate provisioning for primary and replica
                if is_mysql_replication and len(primary_nodes) > 0 and len(replica_nodes) > 0:
                    print(f"\n📦 MySQL Replication detected - provisioning primary first, then replicas")
                    
                    # Provision primary node(s) first
                    print(f"\n🔧 Configuring MySQL Primary: {primary_nodes}")
                    primary_vars = ansible_vars.copy()
                    primary_vars["mysql_role"] = "primary"
                    primary_vars["mysql_server_id"] = 1
                    
                    ans = AnsibleRunner(inventory=primary_nodes)
                    result = ans.configure(roles=roles_to_run, vars=primary_vars)
                    
                    if not result.get("configured", False):
                        error_msg = result.get("error", "Failed to configure MySQL primary")
                        print(f"\n❌ MySQL primary configuration failed: {error_msg}")
                        job.status = "failed"
                        job.error_message = error_msg
                        job.completed_at = datetime.utcnow()
                        cluster.status = "failed"
                        db.commit()
                        return job.id
                    
                    print(f"\n✅ MySQL primary configuration completed")
                    
                    # Wait a bit for primary to be fully ready
                    import time
                    time.sleep(5)
                    
                    # Provision replica nodes
                    print(f"\n🔧 Configuring MySQL Replicas: {replica_nodes}")
                    primary_ip = primary_nodes[0]  # Use first primary as replication source
                    
                    for idx, replica_ip in enumerate(replica_nodes):
                        print(f"\n   Configuring replica {idx + 1}/{len(replica_nodes)}: {replica_ip}")
                        replica_vars = ansible_vars.copy()
                        replica_vars["mysql_role"] = "replica"
                        replica_vars["mysql_server_id"] = idx + 2  # Unique server ID for each replica
                        replica_vars["mysql_primary_host"] = primary_ip
                        replica_vars["mysql_primary_port"] = mysql_port
                        
                        ans = AnsibleRunner(inventory=[replica_ip])
                        result = ans.configure(roles=roles_to_run, vars=replica_vars)
                        
                        if not result.get("configured", False):
                            error_msg = result.get("error", f"Failed to configure MySQL replica {replica_ip}")
                            print(f"\n❌ MySQL replica configuration failed: {error_msg}")
                            job.status = "failed"
                            job.error_message = error_msg
                            job.completed_at = datetime.utcnow()
                            cluster.status = "failed"
                            db.commit()
                            return job.id
                        
                        print(f"\n✅ MySQL replica {replica_ip} configuration completed")
                    
                    print(f"\n✅ All MySQL replication nodes configured successfully")
                else:
                    # Standard provisioning for all nodes at once (PostgreSQL, Redis, etc.)
                    ans = AnsibleRunner(inventory=all_nodes)
                    print(f"   AnsibleRunner initialized successfully")
                    print(f"   Executing Ansible playbook...")
                    sys.stdout.flush()  # Flush before starting Ansible execution
                    
                    result = ans.configure(
                        roles=roles_to_run,
                        vars=ansible_vars,
                    )
                    
                    print(f"\n📊 Ansible execution completed")
                    sys.stdout.flush()  # Flush after Ansible execution
                    
                    if not result.get("configured", False):
                        error_msg = result.get("error", "Ansible configuration failed")
                        print(f"\n❌ Ansible configuration failed: {error_msg}")
                        # Long Ansible runs can drop idle DB connections — refresh before write.
                        failed_cluster_id = getattr(cluster, "id", None) or getattr(job, "cluster_id", None)
                        try:
                            db.rollback()
                        except Exception:
                            pass
                        try:
                            db.close()
                        except Exception:
                            pass
                        db = SessionLocal()
                        job = db.query(Job).filter(Job.id == job_id).one()
                        cluster = db.query(Cluster).filter(Cluster.id == failed_cluster_id).one()
                        job.status = "failed"
                        job.error_message = error_msg
                        job.completed_at = datetime.utcnow()
                        cluster.status = "failed"
                        db.commit()
                        return job.id
                    
                    print(f"\n✅ Ansible configuration completed successfully")
                    # Refresh DB session after long Ansible run (idle connections may have been dropped).
                    ready_cluster_id = cluster.id
                    try:
                        db.rollback()
                    except Exception:
                        pass
                    try:
                        db.close()
                    except Exception:
                        pass
                    db = SessionLocal()
                    job = db.query(Job).filter(Job.id == job_id).one()
                    cluster = db.query(Cluster).filter(Cluster.id == ready_cluster_id).one()
                print(f"   DEBUG: About to save nodes...")
                print(f"   DEBUG: primary_nodes = {primary_nodes}")
                print(f"   DEBUG: replica_nodes = {replica_nodes}")
                
                

                # Save nodes to database - CRITICAL: Use separate session to ensure nodes are saved even if main transaction fails
                print(f"\n💾💾💾 SAVING NODES TO DATABASE 💾💾💾")
                print(f"   Primary nodes to save: {primary_nodes}")
                print(f"   Primary nodes type: {type(primary_nodes)}")
                print(f"   Primary nodes length: {len(primary_nodes) if primary_nodes else 0}")
                print(f"   Replica nodes to save: {replica_nodes}")
                print(f"   Replica nodes type: {type(replica_nodes)}")
                print(f"   Replica nodes length: {len(replica_nodes) if replica_nodes else 0}")
                print(f"   Cluster ID: {cluster.id}")
                print(f"   Cluster name: {cluster.name}")
                
                # Use a completely separate database session for nodes to ensure they are committed independently
                from ..database import SessionLocal as NodeSessionLocal
                node_db = NodeSessionLocal()
                nodes_saved = 0
                try:
                    # Determine port and exporter port based on engine
                    is_postgres = cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge")
                    is_mysql = cluster.engine.lower() in ["mysql", "mariadb", "percona"]
                    is_clickhouse = cluster.engine.lower() == "clickhouse"
                    is_mssql = cluster.engine.lower() in ("mssql", "sqlserver")
                    
                    # Get server port - use node_config as source of truth (safer than checking locals())
                    if is_postgres:
                        db_port = node_config.get('server_port', 5432)
                    elif is_mysql:
                        db_port = node_config.get('server_port', 3306)
                    elif is_clickhouse:
                        db_port = node_config.get('server_port', 8123)
                    elif is_mssql:
                        db_port = node_config.get('server_port', 1433)
                    else:
                        db_port = node_config.get('server_port', 5432)
                    
                    # Get exporter port - use node_config as source of truth (safer than checking locals())
                    if is_postgres:
                        db_exporter_port = node_config.get('exporter_port') or node_config.get('postgres_exporter_port', 9187)
                        exporter_label_key = "postgres_exporter_port"
                    elif is_mysql:
                        db_exporter_port = node_config.get('exporter_port') or node_config.get('mysql_exporter_port', 9104)
                        exporter_label_key = "mysql_exporter_port"
                    elif is_clickhouse or is_mssql:
                        db_exporter_port = node_config.get('exporter_port', 9100)  # node_exporter only
                        exporter_label_key = "exporter_port"
                    else:
                        db_exporter_port = node_config.get('exporter_port', 9187)
                        exporter_label_key = "exporter_port"
                    
                    # Clear existing nodes for this cluster (in case of re-provisioning)
                    existing_nodes_count = node_db.query(Node).filter(Node.cluster_id == cluster.id).count()
                    if existing_nodes_count > 0:
                        print(f"   Clearing {existing_nodes_count} existing nodes...")
                        node_db.query(Node).filter(Node.cluster_id == cluster.id).delete()
                        node_db.flush()  # Flush delete before adding new nodes
                    
                    # Create and save primary nodes
                    if primary_nodes and len(primary_nodes) > 0:
                        for idx, node_ip in enumerate(primary_nodes):
                            if not node_ip or not node_ip.strip():
                                print(f"   ⚠️  Skipping empty primary node at index {idx}")
                                continue
                            
                            # Build labels based on engine
                            node_labels = {
                                "port": str(db_port),
                                "server_port": str(db_port),
                                "exporter_port": str(db_exporter_port),
                                exporter_label_key: str(db_exporter_port),
                            }
                            
                            # Add PostgreSQL-specific labels
                            if is_postgres:
                                node_labels["patroni_rest_port"] = "8008"  # Default Patroni REST API port
                            # Add ClickHouse-specific labels
                            if is_clickhouse:
                                node_labels["clickhouse_http_port"] = str(db_port)
                                node_labels["clickhouse_tcp_port"] = str(node_config.get("clickhouse_tcp_port", 9000))
                            
                            node = Node(
                                cluster_id=cluster.id,
                                ip=node_ip.strip(),
                                hostname=node_ip.strip(),  # Use IP as hostname if not provided
                                role="primary",
                                state="ready",
                                labels=node_labels
                            )
                            node_db.add(node)
                            nodes_saved += 1
                            print(f"   ✅ Added primary node to session: {node_ip.strip()}")
                    else:
                        print(f"   ⚠️  No primary nodes to save")
                    
                    # Create and save replica nodes
                    if replica_nodes and len(replica_nodes) > 0:
                        for idx, node_ip in enumerate(replica_nodes):
                            if not node_ip or not node_ip.strip():
                                print(f"   ⚠️  Skipping empty replica node at index {idx}")
                                continue
                            
                            # Build labels based on engine
                            node_labels = {
                                "port": str(db_port),
                                "server_port": str(db_port),
                                "exporter_port": str(db_exporter_port),
                                exporter_label_key: str(db_exporter_port),
                            }
                            
                            # Add PostgreSQL-specific labels
                            if is_postgres:
                                node_labels["patroni_rest_port"] = "8008"  # Default Patroni REST API port
                            # Add ClickHouse-specific labels
                            if is_clickhouse:
                                node_labels["clickhouse_http_port"] = str(db_port)
                                node_labels["clickhouse_tcp_port"] = str(node_config.get("clickhouse_tcp_port", 9000))
                            
                            node = Node(
                                cluster_id=cluster.id,
                                ip=node_ip.strip(),
                                hostname=node_ip.strip(),  # Use IP as hostname if not provided
                                role="replica",
                                state="ready",
                                labels=node_labels
                            )
                            node_db.add(node)
                            nodes_saved += 1
                            print(f"   ✅ Added replica node to session: {node_ip.strip()}")
                    else:
                        print(f"   ℹ️  No replica nodes to save (this is normal for single-node clusters)")
                    
                    if nodes_saved > 0:
                        # Flush and commit nodes immediately in a separate transaction
                        node_db.flush()  # Flush to get IDs if needed
                        print(f"   💾 Committing {nodes_saved} node(s) to database in separate session...")
                        node_db.commit()  # Commit nodes to database - this is a final commit in separate session
                        print(f"   ✅ Total nodes saved and committed: {nodes_saved} ({len(primary_nodes) if primary_nodes else 0} primary, {len(replica_nodes) if replica_nodes else 0} replica)")
                        
                        # Verify nodes were saved by querying in a fresh session
                        from ..database import SessionLocal as VerifySessionLocal
                        verify_db = VerifySessionLocal()
                        try:
                            saved_count = verify_db.query(Node).filter(Node.cluster_id == cluster.id).count()
                            print(f"   ✅ Verified: {saved_count} node(s) in database for cluster {cluster.id}")
                            if saved_count != nodes_saved:
                                print(f"   ⚠️  WARNING: Expected {nodes_saved} nodes but found {saved_count} in database!")
                            else:
                                print(f"   ✅✅✅ NODES SUCCESSFULLY SAVED TO DATABASE ✅✅✅")
                        except Exception as verify_error:
                            print(f"   ⚠️  Could not verify nodes: {verify_error}")
                        finally:
                            verify_db.close()
                    else:
                        print(f"   ⚠️  No nodes were saved (all nodes were empty or invalid)")
                except Exception as e:
                    print(f"   ❌ Failed to save nodes to database: {e}")
                    import traceback
                    traceback.print_exc()
                    # Try to rollback only if commit hasn't happened yet
                    try:
                        node_db.rollback()
                        print(f"   ⚠️  Rolled back node session due to error")
                    except Exception as rollback_error:
                        print(f"   ⚠️  Failed to rollback node session: {rollback_error}")
                    # Don't fail the entire provisioning if node saving fails
                finally:
                    # Always close the node database session
                    try:
                        node_db.close()
                    except:
                        pass
                
                # Update cluster status and endpoints
                cluster.status = "ready"
                # Persist ansible role for day-2 repair / actions
                if not isinstance(cluster.labels, dict) or cluster.labels is None:
                    cluster.labels = {}
                if engine_role and not cluster.labels.get("ansible_role"):
                    cluster.labels["ansible_role"] = engine_role
                    if is_mysql_galera:
                        cluster.labels["ha_mode"] = "galera"
                    elif engine_role == "mysql_orchestrator_proxysql":
                        cluster.labels["ha_mode"] = "orchestrator-proxysql"
                if hasattr(cluster, 'endpoints'):
                    eng_l = (cluster.engine or "").lower()
                    if eng_l in ["mysql", "mariadb", "percona"]:
                        default_port = 3306
                    elif eng_l == "clickhouse":
                        default_port = 8123
                    elif eng_l in ("elasticsearch", "opensearch"):
                        default_port = 9200
                    elif eng_l in ("mssql", "sqlserver"):
                        default_port = 1433
                    else:
                        default_port = 5432
                    server_port = node_config.get('server_port', default_port)
                    
                    if is_mysql_galera and primary_nodes:
                        # Galera: all nodes can read and write (multi-master)
                        all_endpoints_str = ", ".join(f"{ip}:{server_port}" for ip in primary_nodes)
                        cluster.endpoints = {
                            "read_write": all_endpoints_str,
                            "read_only": all_endpoints_str,
                        }
                        print(f"📝 Cluster endpoints set (Galera, all nodes R/W): read_write={all_endpoints_str}, read_only={all_endpoints_str}")
                    else:
                        # Read-write endpoint: use primary node
                        read_write_endpoint = f"{primary_nodes[0]}:{server_port}"
                        
                        # Read-only endpoints: use all replica nodes (array if multiple, string if single)
                        if replica_nodes:
                            if len(replica_nodes) > 1:
                                read_only_endpoints = [f"{node}:{server_port}" for node in replica_nodes]
                            else:
                                read_only_endpoints = f"{replica_nodes[0]}:{server_port}"
                        else:
                            read_only_endpoints = f"{primary_nodes[0]}:{server_port}"
                            print(f"⚠️  No replica nodes found, using primary as read-only endpoint: {read_only_endpoints}")
                        
                        cluster.endpoints = {
                            "read_write": read_write_endpoint,
                            "read_only": read_only_endpoints,
                        }
                        print(f"📝 Cluster endpoints set: read_write={read_write_endpoint}, read_only={read_only_endpoints}")
                
                # Update Prometheus service discovery
                # Ensure cluster.labels has exporter port BEFORE sync so refresh_cluster_targets uses correct port
                if not isinstance(cluster.labels, dict) or cluster.labels is None:
                    cluster.labels = {}
                if (cluster.engine or "").lower() in ["mysql", "mariadb", "percona"]:
                    cluster.labels["mysql_exporter_port"] = str(node_config.get("exporter_port") or node_config.get("mysql_exporter_port", 9104))
                # Use refresh_prom_sd script to ensure all service discovery files are created correctly
                try:
                    db.refresh(cluster)  # ensure cluster.nodes is loaded after nodes were committed
                    from ..scripts.refresh_prom_sd import refresh_cluster_targets
                    base_dir = default_prom_sd_dir()
                    result = refresh_cluster_targets(db, cluster, base_dir)
                    if result.get("updated"):
                        targets = result.get("targets", [])
                        print(f"✅ Prometheus service discovery updated: {len(targets)} target(s)")
                        print(f"   Files written to {base_dir}: cluster_{cluster.id}_mysql_targets.yml, cluster_{cluster.id}_node_exporter_targets.yml")
                        print(f"   If Health Score stays 0: ensure Prometheus reads this path (file_sd_configs) and can reach nodes on 9104/9100")
                    else:
                        print(f"⚠️  Prometheus service discovery update returned no changes: {result.get('reason', 'unknown')}")
                except Exception as e:
                    print(f"⚠️  Failed to update Prometheus service discovery: {e}")
                    import traceback
                    traceback.print_exc()
                    # Fallback to basic service discovery if refresh_prom_sd fails
                    try:
                        prom_sd = PromSDSync(base_dir=default_prom_sd_dir())
                        resolved_targets = []
                        target_labels = {}
                        primary_exporter_port = None
                        
                        # Determine exporter port based on engine - use node_config as source of truth
                        is_postgres = cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge")
                        is_mysql = cluster.engine.lower() in ["mysql", "mariadb", "percona"]
                        
                        if is_postgres:
                            probe_port = node_config.get('exporter_port') or node_config.get('postgres_exporter_port', 9187)
                            job_name_suffix = "postgres"
                        elif is_mysql:
                            probe_port = node_config.get('exporter_port') or node_config.get('mysql_exporter_port', 9104)
                            job_name_suffix = "mysql"
                        else:
                            probe_port = node_config.get('exporter_port', 9187)
                            job_name_suffix = "db"

                        for node_ip in all_nodes:
                            role = "primary" if node_ip in primary_nodes else "replica"
                            resolved_port = probe_exporter_port(node_ip, probe_port)
                            target = f"{node_ip}:{resolved_port}"
                            resolved_targets.append(target)
                            target_labels[target] = {"role": role}
                            if role == "primary" and primary_exporter_port is None:
                                primary_exporter_port = resolved_port

                        prom_sd.write_targets(
                            job_name=f"cluster_{cluster.id}_{job_name_suffix}",
                            targets=resolved_targets,
                            labels={
                                "cluster_id": str(cluster.id),
                                "cluster": cluster.name,  # Dashboard uses 'cluster' label
                                "cluster_name": cluster.name,  # Also include for backward compatibility
                                "engine": cluster.engine,
                            },
                            target_labels=target_labels,
                        )
                        print(f"✅ Basic Prometheus service discovery updated (fallback)")
                    except Exception as fallback_error:
                        print(f"⚠️  Fallback Prometheus service discovery also failed: {fallback_error}")
                
                # Final commit for cluster status and endpoints (nodes already committed separately)
                # CRITICAL: Ensure cluster.status = "ready" is committed even if other updates fail
                try:
                    if not isinstance(cluster.labels, dict) or cluster.labels is None:
                        cluster.labels = {}
                    
                    # Determine engine type for exporter port label
                    is_postgres = cluster.engine.lower().startswith("postgres") or cluster.engine.lower() in ("timescaledb", "pgedge")
                    is_mysql = cluster.engine.lower() in ["mysql", "mariadb", "percona"]
                    
                    # Set exporter port label based on engine - use node_config as source of truth
                    if is_postgres:
                        # Try primary_exporter_port first (from Prometheus probe), then node_config
                        try:
                            if 'primary_exporter_port' in locals() and primary_exporter_port:
                                effective_port = primary_exporter_port
                            else:
                                effective_port = node_config.get('exporter_port') or node_config.get('postgres_exporter_port', 9187)
                        except (NameError, UnboundLocalError):
                            effective_port = node_config.get('exporter_port') or node_config.get('postgres_exporter_port', 9187)
                        cluster.labels["postgres_exporter_port"] = str(effective_port)
                        # Keep etcd_hosts on labels for Prom SD (Patroni DCS metrics)
                        if 'etcd_hosts' in locals() and etcd_hosts and not cluster.labels.get("etcd_hosts"):
                            cluster.labels["etcd_hosts"] = etcd_hosts
                        # Users in labels; passwords go to Vault (labels only if ALLOW_LABEL_DB_PASSWORDS)
                        from ..services.connection_manager import allow_label_db_passwords, strip_password_labels

                        if node_config.get('db_user'):
                            cluster.labels["postgres_user"] = node_config.get('db_user')
                            cluster.labels["db_user"] = node_config.get('db_user')
                        if node_config.get('db_password') and allow_label_db_passwords():
                            cluster.labels["postgres_password"] = node_config.get('db_password')
                            cluster.labels["db_password"] = node_config.get('db_password')
                        # Store PostgreSQL passwords to Vault (engine path + canonical db path)
                        vault = get_vault_client()
                        if vault:
                            vault_path = f"clusters/{cluster.id}/postgresql/passwords"
                            vault_data = {}
                            
                            if node_config.get('db_password'):
                                vault_data["postgres_password"] = node_config.get('db_password')
                                vault_data["postgres_root_password"] = node_config.get('db_password')  # Alias for compatibility
                                vault_data["password"] = node_config.get('db_password')
                                vault_data["username"] = node_config.get('db_user') or "postgres"
                            
                            # Store replication password if available
                            if 'replication_password' in locals() and replication_password:
                                vault_data["replication_password"] = replication_password
                            
                            if vault_data:
                                if vault.put_secret(vault_path, vault_data):
                                    print(f"✅ Stored PostgreSQL passwords to Vault at {vault_path}")
                                else:
                                    print(f"⚠️  Failed to store PostgreSQL passwords to Vault")
                                # Canonical path used by import/cloud/QAN
                                canon = f"clusters/{cluster.id}/database"
                                if vault.put_secret(canon, {
                                    "username": vault_data.get("username") or "postgres",
                                    "password": vault_data.get("password") or node_config.get("db_password"),
                                    "database": node_config.get("db_name") or node_config.get("database") or "postgres",
                                    "engine": cluster.engine,
                                }):
                                    cluster.labels["db_secret_path"] = canon
                                    print(f"✅ Stored canonical DB secret at {canon}")
                        else:
                            print(f"⚠️  Vault not available; set ALLOW_LABEL_DB_PASSWORDS=true for lab-only label storage")
                        if not allow_label_db_passwords():
                            cluster.labels = strip_password_labels(dict(cluster.labels or {}))
                    elif is_mysql:
                        # Try primary_exporter_port first (from Prometheus probe), then node_config
                        try:
                            if 'primary_exporter_port' in locals() and primary_exporter_port:
                                effective_port = primary_exporter_port
                            else:
                                effective_port = node_config.get('exporter_port') or node_config.get('mysql_exporter_port', 9104)
                        except (NameError, UnboundLocalError):
                            effective_port = node_config.get('exporter_port') or node_config.get('mysql_exporter_port', 9104)
                        cluster.labels["mysql_exporter_port"] = str(effective_port)
                        from ..services.connection_manager import allow_label_db_passwords, strip_password_labels

                        if node_config.get('db_user'):
                            cluster.labels["mysql_user"] = node_config.get('db_user')
                            cluster.labels["db_user"] = node_config.get('db_user')
                        if node_config.get('db_password') and allow_label_db_passwords():
                            cluster.labels["mysql_password"] = node_config.get('db_password')
                            cluster.labels["mysql_root_password"] = node_config.get('db_password')
                            cluster.labels["db_password"] = node_config.get('db_password')
                        
                        # CRITICAL: Get mysql_monitoring_password from ansible_vars if it was set during provisioning
                        # This ensures we can access it even if it was created in a different scope
                        mysql_monitoring_password_from_vars = None
                        if 'ansible_vars' in locals() and isinstance(ansible_vars, dict):
                            mysql_monitoring_password_from_vars = ansible_vars.get('mysql_monitoring_password')
                        
                        # Store all MySQL passwords to Vault
                        vault = get_vault_client()
                        if vault:
                            vault_path = f"clusters/{cluster.id}/mysql/passwords"
                            vault_data = {}
                            
                            # Store root password
                            if mysql_root_password:
                                vault_data["mysql_root_password"] = mysql_root_password
                            
                            # Store replication password (from locals or ansible_vars)
                            mysql_replication_password_to_store = None
                            if 'mysql_replication_password' in locals() and mysql_replication_password:
                                mysql_replication_password_to_store = mysql_replication_password
                            elif 'ansible_vars' in locals() and isinstance(ansible_vars, dict):
                                mysql_replication_password_to_store = ansible_vars.get('mysql_replication_password')
                            if mysql_replication_password_to_store:
                                vault_data["mysql_replication_password"] = mysql_replication_password_to_store
                            
                            # Store exporter password (from locals or ansible_vars)
                            mysql_exporter_password_to_store = None
                            if 'mysql_exporter_password' in locals() and mysql_exporter_password:
                                mysql_exporter_password_to_store = mysql_exporter_password
                            elif 'ansible_vars' in locals() and isinstance(ansible_vars, dict):
                                mysql_exporter_password_to_store = ansible_vars.get('mysql_exporter_password')
                            if mysql_exporter_password_to_store:
                                vault_data["mysql_exporter_password"] = mysql_exporter_password_to_store
                            
                            # Store advisor password (from locals or ansible_vars)
                            mysql_advisor_password_to_store = None
                            if 'mysql_advisor_password' in locals() and mysql_advisor_password:
                                mysql_advisor_password_to_store = mysql_advisor_password
                            elif 'ansible_vars' in locals() and isinstance(ansible_vars, dict):
                                mysql_advisor_password_to_store = ansible_vars.get('mysql_advisor_password')
                            if mysql_advisor_password_to_store:
                                vault_data["mysql_advisor_password"] = mysql_advisor_password_to_store
                                print(f"✅ Found mysql_advisor_password in ansible_vars, storing to Vault")
                            else:
                                print(f"⚠️  mysql_advisor_password not found in locals() or ansible_vars")
                            
                            # Store monitoring password (from locals or ansible_vars)
                            mysql_monitoring_password_to_store = None
                            if 'mysql_monitoring_password' in locals() and mysql_monitoring_password:
                                mysql_monitoring_password_to_store = mysql_monitoring_password
                            elif mysql_monitoring_password_from_vars:
                                mysql_monitoring_password_to_store = mysql_monitoring_password_from_vars
                            if mysql_monitoring_password_to_store:
                                vault_data["mysql_monitoring_password"] = mysql_monitoring_password_to_store
                                print(f"✅ Found mysql_monitoring_password in ansible_vars, storing to Vault")
                            else:
                                print(f"⚠️  mysql_monitoring_password not found in locals() or ansible_vars")
                            
                            # Store management password (from locals or ansible_vars)
                            mysql_management_password_to_store = None
                            if 'mysql_management_password' in locals() and mysql_management_password:
                                mysql_management_password_to_store = mysql_management_password
                            elif 'ansible_vars' in locals() and isinstance(ansible_vars, dict):
                                mysql_management_password_to_store = ansible_vars.get('mysql_management_password')
                            if mysql_management_password_to_store:
                                vault_data["mysql_management_password"] = mysql_management_password_to_store
                                print(f"✅ Found mysql_management_password in ansible_vars, storing to Vault")
                            else:
                                print(f"⚠️  mysql_management_password not found in locals() or ansible_vars")
                            
                            # Store backup password (same as root for now, but can be different in future)
                            if mysql_root_password:
                                vault_data["mysql_backup_password"] = mysql_root_password
                                vault_data["password"] = mysql_root_password
                                vault_data["username"] = node_config.get("db_user") or "root"

                            # Lab-only: mirror role passwords into labels when explicitly allowed
                            passwords_to_store = {}
                            if allow_label_db_passwords():
                                if mysql_monitoring_password_to_store:
                                    passwords_to_store["mysql_monitoring_password"] = mysql_monitoring_password_to_store
                                if mysql_management_password_to_store:
                                    passwords_to_store["mysql_management_password"] = mysql_management_password_to_store
                                if mysql_advisor_password_to_store:
                                    passwords_to_store["mysql_advisor_password"] = mysql_advisor_password_to_store
                                if mysql_root_password:
                                    passwords_to_store["mysql_root_password"] = mysql_root_password
                                    passwords_to_store["mysql_password"] = mysql_root_password
                                    passwords_to_store["db_password"] = mysql_root_password
                                for key, value in passwords_to_store.items():
                                    cluster.labels[key] = value
                                if passwords_to_store:
                                    print(f"🔐 ALLOW_LABEL_DB_PASSWORDS: stored {list(passwords_to_store)} on labels")

                            # Store all passwords to Vault (if available)
                            if vault_data:
                                if vault.put_secret(vault_path, vault_data):
                                    print(f"✅ Stored MySQL passwords to Vault at {vault_path}")
                                else:
                                    print(f"⚠️  Failed to store MySQL passwords to Vault")
                                canon = f"clusters/{cluster.id}/database"
                                if vault.put_secret(canon, {
                                    "username": vault_data.get("username") or node_config.get("db_user") or "root",
                                    "password": vault_data.get("password") or mysql_root_password,
                                    "database": node_config.get("db_name") or node_config.get("database") or "mysql",
                                    "engine": cluster.engine,
                                    "mysql_root_password": mysql_root_password,
                                    "mysql_monitoring_password": mysql_monitoring_password_to_store,
                                    "mysql_management_password": mysql_management_password_to_store,
                                }):
                                    cluster.labels["db_secret_path"] = canon
                                    print(f"✅ Stored canonical DB secret at {canon}")
                            else:
                                print(f"⚠️  No passwords to store to Vault (vault_data is empty)")
                            if not allow_label_db_passwords():
                                cluster.labels = strip_password_labels(dict(cluster.labels or {}))
                                if "db_secret_path" not in (cluster.labels or {}) and vault_data:
                                    cluster.labels["db_secret_path"] = f"clusters/{cluster.id}/database"
                        else:
                            print(f"⚠️  Vault not available")
                            if not allow_label_db_passwords():
                                print(
                                    "⚠️  Passwords not persisted. Enable Vault or set "
                                    "ALLOW_LABEL_DB_PASSWORDS=true for lab-only label storage."
                                )
                            else:
                                # Lab escape hatch only
                                if mysql_root_password:
                                    cluster.labels["mysql_root_password"] = mysql_root_password
                                    cluster.labels["mysql_password"] = mysql_root_password
                                    cluster.labels["db_password"] = mysql_root_password
                                for _src_key, _label_key in (
                                    ("mysql_replication_password", "mysql_replication_password"),
                                    ("mysql_exporter_password", "mysql_exporter_password"),
                                    ("mysql_monitoring_password", "mysql_monitoring_password"),
                                    ("mysql_advisor_password", "mysql_advisor_password"),
                                    ("mysql_management_password", "mysql_management_password"),
                                ):
                                    val = None
                                    if _src_key in locals() and locals().get(_src_key):
                                        val = locals().get(_src_key)
                                    elif 'ansible_vars' in locals() and isinstance(ansible_vars, dict):
                                        val = ansible_vars.get(_src_key)
                                    if _src_key == "mysql_monitoring_password" and not val:
                                        val = mysql_monitoring_password_from_vars
                                    if val:
                                        cluster.labels[_label_key] = val
                                from sqlalchemy.orm.attributes import flag_modified
                                flag_modified(cluster, "labels")
                                print("✅ Lab mode: MySQL passwords stored on cluster labels (Vault unavailable)")
                    else:
                        # Try primary_exporter_port first, then node_config
                        try:
                            if 'primary_exporter_port' in locals() and primary_exporter_port:
                                effective_port = primary_exporter_port
                            else:
                                effective_port = node_config.get('exporter_port', 9187)
                        except (NameError, UnboundLocalError):
                            effective_port = node_config.get('exporter_port', 9187)
                        cluster.labels["exporter_port"] = str(effective_port)
                    
                    db.commit()
                    print(f"✅ Cluster status and endpoints committed to database")
                except Exception as e:
                    print(f"⚠️  Failed to commit cluster status: {e}")
                    import traceback
                    traceback.print_exc()
                    # CRITICAL: Even if labels update fails, ensure cluster.status = "ready" is committed
                    try:
                        db.rollback()
                        # Re-set cluster status to ready and commit it separately
                        cluster.status = "ready"
                        db.commit()
                        print(f"✅ Cluster status set to 'ready' (labels update may have failed)")
                    except Exception as commit_error:
                        print(f"⚠️  Failed to commit cluster status even after rollback: {commit_error}")
                        # Re-commit nodes if cluster commit failed (nodes should not be lost)
                        try:
                            saved_nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
                            if saved_nodes:
                                print(f"   ✅ Nodes are still in database: {len(saved_nodes)} node(s)")
                            else:
                                print(f"   ⚠️  WARNING: Nodes were lost due to rollback!")
                        except:
                            pass
                        
                        # For MySQL clusters, sync node roles from actual replication status
                        if is_mysql:
                            print(f"\n🔍 Syncing MySQL node roles from replication status...")
                            try:
                                from ..services.mysql_role_detector import sync_mysql_node_roles
                                
                                # Get all nodes for this cluster
                                all_nodes = node_db.query(Node).filter(Node.cluster_id == cluster.id).all()
                                
                                if all_nodes and ssh_config:
                                    sync_results = sync_mysql_node_roles(
                                        cluster, all_nodes, ssh_config, node_db
                                    )
                                    
                                    if sync_results["updated"]:
                                        node_db.commit()
                                        print(f"   ✅ Updated {len(sync_results['updated'])} node role(s) from replication status:")
                                        for update in sync_results["updated"]:
                                            print(f"      {update['node_ip']}: {update['old_role']} -> {update['new_role']}")
                                    else:
                                        print(f"   ✅ All node roles are already correct")
                                    
                                    if sync_results["errors"]:
                                        print(f"   ⚠️  Could not detect role for {len(sync_results['errors'])} node(s)")
                            except Exception as sync_error:
                                print(f"   ⚠️  Failed to sync MySQL node roles: {sync_error}")
                                # Don't fail provisioning if role sync fails
                
            else:
                # Cloud deployment (GCP, etc.) — not implemented; fail the job clearly
                print(f"\n☁️  Cloud deployment detected: {environment}")
                raise NotImplementedError(
                    f"Cloud deployment for environment '{environment}' is not implemented. "
                    "Create the cluster with environment='onprem' and provide SSH-reachable nodes, "
                    "or wait for cloud Terraform provisioning support."
                )
            
            # Auto-install HAProxy and PgBouncer if requested (only for PostgreSQL)
            if cluster.engine.lower() == "postgresql":
                install_haproxy = job.payload.get("install_haproxy", False) if job.payload else False
                install_pgbouncer = job.payload.get("install_pgbouncer", False) if job.payload else False
                
                if install_haproxy or install_pgbouncer:
                    print(f"\n🔧 Auto-installing additional services...")
                    print(f"   HAProxy: {'Yes' if install_haproxy else 'No'}")
                    print(f"   PgBouncer: {'Yes' if install_pgbouncer else 'No'}")
                    
                    # Install HAProxy if requested
                    if install_haproxy:
                        try:
                            print(f"\n📦 Creating HAProxy installation job...")
                            from ..models import Job as JobModel
                            from uuid import uuid4
                            
                            haproxy_node_ip = job.payload.get("haproxy_node_ip") if job.payload else None
                            node_config = job.payload.get("node_config", {}) if job.payload else {}
                            if not haproxy_node_ip:
                                haproxy_node_ip = node_config.get("haproxy_node_ip")
                            
                            haproxy_payload = {
                                "lb_type": "internal",
                                "health_check_path": "/patroni",
                            }
                            
                            # If user specified HAProxy node IP, use it
                            if haproxy_node_ip:
                                print(f"   Using user-specified HAProxy node IP: {haproxy_node_ip}")
                                haproxy_payload["lb_node_ip"] = haproxy_node_ip
                                
                                # Copy SSH config from original provision job
                                ssh_config = job.payload.get("ssh_config") if job.payload else None
                                if ssh_config:
                                    haproxy_payload["ssh_config"] = ssh_config
                            else:
                                # Auto-select primary node
                                primary_node = db.query(Node).filter(
                                    Node.cluster_id == cluster.id,
                                    Node.role == "primary"
                                ).first()
                                
                                if primary_node:
                                    print(f"   Auto-selecting primary node for HAProxy: {primary_node.ip or primary_node.hostname}")
                                    haproxy_payload["node_id"] = str(primary_node.id)
                                else:
                                    print(f"⚠️  No primary node found - skipping HAProxy auto-installation")
                            
                            # Only create job if we have either node_id or lb_node_ip
                            if "node_id" in haproxy_payload or "lb_node_ip" in haproxy_payload:
                                haproxy_job = JobModel(
                                    id=str(uuid4()),
                                    type="add_load_balancer",
                                    cluster_id=cluster.id,
                                    payload=haproxy_payload,
                                    status="queued",
                                )
                                db.add(haproxy_job)
                                db.commit()
                                
                                # Dispatch Celery task
                                from ..celery_app import celery_app
                                celery_app.send_task("tasks.load_balancer.add_load_balancer", args=[str(haproxy_job.id)])
                                print(f"✅ HAProxy installation job created: {haproxy_job.id}")
                        except Exception as haproxy_error:
                            print(f"⚠️  Failed to create HAProxy installation job: {haproxy_error}")
                            import traceback
                            traceback.print_exc()
                            # Don't fail the provision task - cluster is already provisioned
                    
                    # Install PgBouncer if requested
                    if install_pgbouncer:
                        try:
                            print(f"\n📦 Creating PgBouncer installation job...")
                            from ..models import Job as JobModel
                            from uuid import uuid4
                            
                            pgbouncer_node_ip = job.payload.get("pgbouncer_node_ip") if job.payload else None
                            node_config = job.payload.get("node_config", {}) if job.payload else {}
                            if not pgbouncer_node_ip:
                                pgbouncer_node_ip = node_config.get("pgbouncer_node_ip")
                            
                            pgbouncer_payload = {
                                "pool_mode": "transaction",
                                "pgbouncer_port": 6432,
                                "max_client_conn": 1000,
                                "default_pool_size": 25,
                                "min_pool_size": 5,
                            }
                            
                            # If user specified PgBouncer node IP, use it
                            if pgbouncer_node_ip:
                                print(f"   Using user-specified PgBouncer node IP: {pgbouncer_node_ip}")
                                pgbouncer_payload["pgbouncer_node_ip"] = pgbouncer_node_ip
                                
                                # Copy SSH config from original provision job
                                ssh_config = job.payload.get("ssh_config") if job.payload else None
                                if ssh_config:
                                    pgbouncer_payload["ssh_config"] = ssh_config
                            else:
                                # Auto-select primary node
                                primary_node = db.query(Node).filter(
                                    Node.cluster_id == cluster.id,
                                    Node.role == "primary"
                                ).first()
                                
                                if primary_node:
                                    print(f"   Auto-selecting primary node for PgBouncer: {primary_node.ip or primary_node.hostname}")
                                    pgbouncer_payload["node_id"] = str(primary_node.id)
                                else:
                                    print(f"⚠️  No primary node found - skipping PgBouncer auto-installation")
                                    # Skip creating job if no primary node found
                                    pass
                            
                            # Only create job if we have either node_id or pgbouncer_node_ip
                            if "node_id" in pgbouncer_payload or "pgbouncer_node_ip" in pgbouncer_payload:
                                pgbouncer_job = JobModel(
                                    id=str(uuid4()),
                                    type="add_pgbouncer",
                                    cluster_id=cluster.id,
                                    payload=pgbouncer_payload,
                                    status="queued",
                                )
                                db.add(pgbouncer_job)
                                db.commit()
                                
                                # Dispatch Celery task
                                from ..celery_app import celery_app
                                celery_app.send_task("tasks.pgbouncer.add_pgbouncer", args=[str(pgbouncer_job.id)])
                                print(f"✅ PgBouncer installation job created: {pgbouncer_job.id}")
                        except Exception as pgbouncer_error:
                            print(f"⚠️  Failed to create PgBouncer installation job: {pgbouncer_error}")
                            import traceback
                            traceback.print_exc()
                            # Don't fail the provision task - cluster is already provisioned
            
            # CRITICAL: Verify cluster status is "ready" before marking job as succeeded
            # This ensures cluster status is always correct when job completes
            db.refresh(cluster)
            if cluster.status != "ready":
                print(f"⚠️  Cluster status is '{cluster.status}', expected 'ready'. Updating to 'ready'...")
                cluster.status = "ready"
                try:
                    db.commit()
                    print(f"✅ Cluster status updated to 'ready'")
                except Exception as status_fix_error:
                    print(f"⚠️  Failed to update cluster status: {status_fix_error}")
                    # Try one more time with rollback
                    try:
                        db.rollback()
                        cluster.status = "ready"
                        db.commit()
                        print(f"✅ Cluster status updated to 'ready' (after rollback)")
                    except Exception as final_status_error:
                        print(f"❌ CRITICAL: Failed to update cluster status even after rollback: {final_status_error}")
                        # Log but don't fail - job will still be marked as succeeded
                        # Script fix_cluster_status.py can fix this later
            
            # Update job status
            job.status = "succeeded"
            job.completed_at = datetime.utcnow()
            
            # Update logs URI
            job.logs_uri = f"/api/tasks/{job_id}/logs"
            print(f"✅ Logs written to: {log_file_path}")
            
            # Final commit for job status
            try:
                db.commit()
                # Refresh job object to ensure status is current
                db.refresh(job)
                print(f"✅ Job status committed to database: {job.status}")
                print(f"✅ Job completed_at: {job.completed_at}")
            except Exception as e:
                print(f"⚠️  Failed to commit job status: {e}")
                # Don't rollback - nodes and cluster status should remain
                import traceback
                traceback.print_exc()
            print(f"\n✅✅✅ PROVISION_CLUSTER TASK COMPLETED SUCCESSFULLY ✅✅✅")
            return job.id
            
        except Exception as e:
            error_msg = f"Provisioning failed: {str(e)}"
            print(f"\n❌❌❌ PROVISION_CLUSTER TASK FAILED ❌❌❌")
            print(f"   Error: {error_msg}")
            import traceback
            traceback.print_exc()
            
            # Always try to update job status, even if db connection failed
            # IMPORTANT: Don't rollback here - nodes might have been committed already
            try:
                if db:
                    # Check if nodes were saved before rolling back
                    if 'cluster' in locals() and cluster:
                        from ..database import SessionLocal as CheckSessionLocal
                        check_db = CheckSessionLocal()
                        try:
                            nodes_count = check_db.query(Node).filter(Node.cluster_id == cluster.id).count()
                            if nodes_count > 0:
                                print(f"   ℹ️  Found {nodes_count} node(s) in database - preserving them")
                        except:
                            pass
                        finally:
                            check_db.close()
                    
                    # Only rollback if we haven't committed nodes yet
                    # If nodes were committed, they should remain in database
                    db.rollback()
                    
                    # Try to get job from database
                    try:
                        job = db.query(Job).filter(Job.id == job_id).one_or_none()
                        if job:
                            job.status = "failed"
                            job.error_message = error_msg
                            job.completed_at = datetime.utcnow()
                            if log_file_path:
                                job.logs_uri = f"/api/tasks/{job_id}/logs"
                            
                            # Update cluster status to failed if cluster exists
                            if 'cluster' in locals() and cluster:
                                cluster.status = "failed"
                            
                            db.commit()
                    except Exception as db_error:
                        print(f"⚠️  Failed to update job status in database: {db_error}")
            except Exception as update_error:
                print(f"⚠️  Failed to update job status: {update_error}")
            
            raise e
        finally:
            # Always close database connection if it exists
            if db:
                try:
                    db.close()
                except:
                    pass


@celery_app.task(name="tasks.provision.delete_cluster")
def delete_cluster(job_id: str) -> str:
    """Delete a database cluster - stops services, removes data, and cleans up infrastructure"""
    db: Session = None
    log_file_path = None
    log_capture = None
    
    try:
        # Setup log file immediately
        log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"))
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"job_{job_id}.log")
        
        # Create log capture with file path
        log_capture = LogCapture(log_file_path=log_file_path)
        
        # Open database connection
        db = SessionLocal()
        
    except Exception as early_error:
        # Fallback log directory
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
        try:
            job = db.query(Job).filter(Job.id == job_id).one_or_none()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            
            cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).one_or_none()
            if not cluster:
                raise ValueError(f"Cluster {job.cluster_id} not found")
            
            job.status = "running"
            job.started_at = datetime.utcnow()
            db.commit()
            
            print(f"\n🗑️  Starting cluster deletion for: {cluster.name} (ID: {cluster.id})")
            print(f"   Environment: {cluster.environment}")
            print(f"   Engine: {cluster.engine}")
            print(f"   Version: {cluster.version}")

            labels = cluster.labels if isinstance(cluster.labels, dict) else {}
            if labels.get("cluster_type") == "cloud_managed":
                print("   Cloud-managed cluster. Host cleanup is skipped. The cloud database is not deleted.")
                from ..services.cloud_import import forget_cluster_secrets
                from ..routers.clusters import unregister_cluster
                forget_cluster_secrets(cluster)
                unregister_cluster(str(cluster.id), db)
                finished = db.query(Job).filter(Job.id == job_id).one_or_none()
                if finished:
                    finished.status = "succeeded"
                    finished.completed_at = datetime.utcnow()
                    finished.error_message = None
                    db.commit()
                return str(job_id)
            
            payload = job.payload or {}
            ssh_config = payload.get("ssh_config") or {}
            if not isinstance(ssh_config, dict):
                ssh_config = {}
            
            # Debug: Check if SSH config is available
            print(f"\n🔍 Checking SSH config availability...")
            print(f"   SSH config in payload: {bool(ssh_config)}")
            if ssh_config:
                print(f"   SSH user: {ssh_config.get('user', 'N/A')}")
                print(f"   SSH key_path: {bool(ssh_config.get('key_path'))}")
                print(f"   SSH password: {bool(ssh_config.get('password'))}")
            else:
                print(f"   ⚠️  No SSH config in delete job payload")
                print(f"   Attempting to retrieve from original provision job...")
                
                # Try to get SSH config from original provision/import job
                provision_job = db.query(Job).filter(
                    Job.cluster_id == cluster.id,
                    Job.type.in_([
                        "provision_cluster",
                        "provision_redis_cluster",
                        "provision_mongodb_replicaset",
                        "provision_mongodb_shard",
                        "import_cluster",
                    ])
                ).order_by(Job.started_at.desc()).first()
                
                if provision_job and provision_job.payload:
                    original_payload = provision_job.payload
                    raw_ssh = original_payload.get("ssh_config")
                    ssh_config = raw_ssh if isinstance(raw_ssh, dict) else {}
                    if ssh_config:
                        print(f"   ✅ Found SSH config in original provision/import job")
                        # Update payload for logging
                        payload["ssh_config"] = ssh_config
                    else:
                        print(f"   ⚠️  No SSH config in original provision/import job payload")
                else:
                    print(f"   ⚠️  No original provision/import job found")

                # Fallback: try to get SSH config from cluster labels (used by Redis provisioning)
                if (not ssh_config) and isinstance(cluster.labels, dict):
                    label_ssh = cluster.labels.get("ssh_config")
                    if isinstance(label_ssh, dict) and label_ssh:
                        ssh_config = label_ssh
                        payload["ssh_config"] = ssh_config
                        print(f"   ✅ Found SSH config in cluster.labels['ssh_config']")
            
            # Detect engine type early for conditional logic
            engine_lower = (cluster.engine or "").lower()
            is_mysql = engine_lower in ["mysql", "mariadb", "percona"]
            is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
            
            # Get nodes from database
            nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
            if not nodes:
                print(f"⚠️  No nodes found in database, trying to extract from endpoints...")
                # Try to extract node IPs from endpoints
                if cluster.endpoints and isinstance(cluster.endpoints, dict):
                    read_write = cluster.endpoints.get("read_write", "")
                    read_only = cluster.endpoints.get("read_only", "")
                    # Only check PgBouncer endpoint for PostgreSQL clusters
                    pgbouncer_endpoint = (cluster.endpoints.get("pgbouncer") or cluster.endpoints.get("pooler")) if is_postgres else None
                    
                    node_ips_raw = []
                    node_role_map_from_endpoints = {}
                    
                    # Extract from read_write (primary)
                    if read_write:
                        ip_match = re.search(r'(\d+\.\d+\.\d+\.\d+)', read_write)
                        if ip_match:
                            extracted_ip = ip_match.group(1)
                            # Filter out localhost IPs immediately
                            if extracted_ip and extracted_ip != "127.0.0.1" and extracted_ip != "localhost":
                                node_ips_raw.append(extracted_ip)
                                node_role_map_from_endpoints[extracted_ip] = 'primary'
                    
                    # Extract from read_only (replica)
                    if read_only:
                        if isinstance(read_only, list):
                            for endpoint in read_only:
                                ip_match = re.search(r'(\d+\.\d+\.\d+\.\d+)', endpoint)
                                if ip_match:
                                    extracted_ip = ip_match.group(1)
                                    # Filter out localhost IPs immediately
                                    if extracted_ip and extracted_ip != "127.0.0.1" and extracted_ip != "localhost":
                                        if extracted_ip not in node_ips_raw:
                                            node_ips_raw.append(extracted_ip)
                                            node_role_map_from_endpoints[extracted_ip] = 'replica'
                        else:
                            ip_match = re.search(r'(\d+\.\d+\.\d+\.\d+)', read_only)
                            if ip_match:
                                extracted_ip = ip_match.group(1)
                                # Filter out localhost IPs immediately
                                if extracted_ip and extracted_ip != "127.0.0.1" and extracted_ip != "localhost":
                                    if extracted_ip not in node_ips_raw:
                                        node_ips_raw.append(extracted_ip)
                                        node_role_map_from_endpoints[extracted_ip] = 'replica'
                    
                    # Extract from PgBouncer endpoint
                    if pgbouncer_endpoint:
                        ip_match = re.search(r'(\d+\.\d+\.\d+\.\d+)', pgbouncer_endpoint)
                        if ip_match:
                            extracted_ip = ip_match.group(1)
                            # Filter out localhost IPs immediately
                            if extracted_ip and extracted_ip != "127.0.0.1" and extracted_ip != "localhost":
                                if extracted_ip not in node_ips_raw:
                                    node_ips_raw.append(extracted_ip)
                                    node_role_map_from_endpoints[extracted_ip] = 'pgbouncer'
                    
                    # Extract from HAProxy/Load Balancer endpoint
                    haproxy_endpoint = cluster.endpoints.get("load_balancer") or cluster.endpoints.get("internal_lb") or cluster.endpoints.get("external_lb")
                    if haproxy_endpoint:
                        ip_match = re.search(r'(\d+\.\d+\.\d+\.\d+)', haproxy_endpoint)
                        if ip_match:
                            extracted_ip = ip_match.group(1)
                            # Filter out localhost IPs immediately
                            if extracted_ip and extracted_ip != "127.0.0.1" and extracted_ip != "localhost":
                                if extracted_ip not in node_ips_raw:
                                    node_ips_raw.append(extracted_ip)
                                    node_role_map_from_endpoints[extracted_ip] = 'haproxy'
                    
                    # Also check cluster labels for PgBouncer and HAProxy node IPs
                    if cluster.labels and isinstance(cluster.labels, dict):
                        # Check for PgBouncer info in labels (only for PostgreSQL clusters)
                        if is_postgres:
                            pgbouncer_info = cluster.labels.get("pgbouncer")
                            if isinstance(pgbouncer_info, dict):
                                pgbouncer_node_ip = pgbouncer_info.get("node_ip")
                                if pgbouncer_node_ip and pgbouncer_node_ip not in node_ips_raw:
                                    # Validate IP format
                                    if re.match(r'^\d+\.\d+\.\d+\.\d+$', pgbouncer_node_ip.strip()):
                                        node_ips_raw.append(pgbouncer_node_ip.strip())
                                        node_role_map_from_endpoints[pgbouncer_node_ip.strip()] = 'pgbouncer'
                        
                        # Check for HAProxy info in labels (if exists)
                        haproxy_info = cluster.labels.get("haproxy") or cluster.labels.get("load_balancer")
                        if isinstance(haproxy_info, dict):
                            haproxy_node_ip = haproxy_info.get("node_ip") or haproxy_info.get("ip")
                            if haproxy_node_ip and haproxy_node_ip not in node_ips_raw:
                                # Validate IP format
                                if re.match(r'^\d+\.\d+\.\d+\.\d+$', haproxy_node_ip.strip()):
                                    node_ips_raw.append(haproxy_node_ip.strip())
                                    node_role_map_from_endpoints[haproxy_node_ip.strip()] = 'haproxy'
                    
                    if node_ips_raw:
                        print(f"   Found {len(node_ips_raw)} node(s) from endpoints: {node_ips_raw}")
                        print(f"   Node roles from endpoints: {node_role_map_from_endpoints}")
                        # Create temporary node objects with roles
                        for ip in node_ips_raw:
                            role = node_role_map_from_endpoints.get(ip, 'unknown')
                            nodes.append(type('Node', (), {'ip': ip, 'hostname': ip, 'role': role, 'labels': {}})())
                    else:
                        print(f"   ⚠️  No valid node IPs extracted from endpoints (filtered out localhost)")
                else:
                    print(f"⚠️  No endpoints found, cannot determine nodes for cleanup")
            
            # Final fallback: extract nodes from original provision job payload
            if not nodes:
                print(f"⚠️  No nodes found via database or endpoints.")
                print(f"   Attempting final fallback: extract from original provision job payload...")
                
                # Try to get node information from original provision job
                provision_job = db.query(Job).filter(
                    Job.cluster_id == cluster.id,
                    Job.type.in_([
                        "provision_cluster",
                        "provision_redis_cluster",
                        "provision_mongodb_replicaset",
                        "provision_mongodb_shard",
                        "import_cluster",
                    ])
                ).order_by(Job.started_at.desc()).first()
                
                if provision_job and provision_job.payload:
                    payload_nodes_config = provision_job.payload.get("nodes", {})
                    print(f"   Found original provision job payload with nodes config: {bool(payload_nodes_config)}")
                    
                    # Extract primary and replica nodes from payload
                    payload_primary = payload_nodes_config.get("primary", []) if isinstance(payload_nodes_config, dict) else []
                    payload_replica = payload_nodes_config.get("replica", []) if isinstance(payload_nodes_config, dict) else []
                    
                    # Handle flat list format too (for Redis clusters)
                    if isinstance(payload_nodes_config, list):
                        payload_primary = [node.get("ip") for node in payload_nodes_config if node.get("role") == "primary"]
                        payload_replica = [node.get("ip") for node in payload_nodes_config if node.get("role") == "replica"]
                    
                    all_node_addresses = []
                    node_role_map_from_payload = {}
                    
                    # Process primary nodes
                    if payload_primary:
                        for node_addr in payload_primary:
                            if node_addr and node_addr.strip():
                                all_node_addresses.append(node_addr.strip())
                                node_role_map_from_payload[node_addr.strip()] = 'primary'
                    
                    # Process replica nodes  
                    if payload_replica:
                        for node_addr in payload_replica:
                            if node_addr and node_addr.strip():
                                all_node_addresses.append(node_addr.strip())
                                node_role_map_from_payload[node_addr.strip()] = 'replica'
                    
                    print(f"   Extracted from payload: {len(all_node_addresses)} node address(es)")
                    print(f"   Node addresses: {all_node_addresses}")
                    
                    # Resolve hostnames to IPs and validate
                    resolved_nodes = []
                    for node_addr in all_node_addresses:
                        # Check if it's already an IP
                        if re.match(r'^\d+\.\d+\.\d+\.\d+$', node_addr):
                            if node_addr != "127.0.0.1" and node_addr != "localhost":
                                resolved_nodes.append(node_addr)
                                print(f"   ✅ Using IP address: {node_addr}")
                            else:
                                print(f"   ⚠️  Skipping localhost IP: {node_addr}")
                        else:
                            # Try to resolve hostname to IP
                            try:
                                import socket
                                ip_addr = socket.gethostbyname(node_addr)
                                if ip_addr and ip_addr != "127.0.0.1":
                                    resolved_nodes.append(ip_addr)
                                    node_role_map_from_payload[ip_addr] = node_role_map_from_payload.get(node_addr, 'unknown')
                                    print(f"   ✅ Resolved hostname {node_addr} → {ip_addr}")
                                else:
                                    print(f"   ⚠️  Hostname {node_addr} resolved to localhost, skipping")
                            except Exception as resolve_error:
                                print(f"   ⚠️  Failed to resolve hostname {node_addr}: {resolve_error}")
                                # If hostname resolution fails, try using the hostname directly
                                # (Ansible might be able to resolve it)
                                resolved_nodes.append(node_addr)
                                print(f"   ⚠️  Using hostname directly (Ansible will try to resolve): {node_addr}")
                    
                    if resolved_nodes:
                        print(f"   ✅ Successfully extracted {len(resolved_nodes)} node(s) from provision job payload")
                        # Create temporary node objects
                        for node_addr in resolved_nodes:
                            role = node_role_map_from_payload.get(node_addr, 'unknown')
                            nodes.append(type('Node', (), {'ip': node_addr, 'hostname': node_addr, 'role': role, 'labels': {}})())
                        print(f"   Created temporary node objects for cleanup")
                    else:
                        print(f"   ⚠️  No valid node addresses could be extracted or resolved")
                else:
                    print(f"   ⚠️  No original provision job found or payload is empty")
            
            if not nodes:
                print(f"⚠️  No nodes found for cleanup. Proceeding with database cleanup only.")
            else:
                print(f"📋 Found {len(nodes)} node(s) to cleanup")
                
                # Extract node information and validate addresses (IPs and hostnames)
                node_addresses_raw = [node.ip for node in nodes if node.ip]
                node_addresses = []
                for addr in node_addresses_raw:
                    # Validate address - filter out localhost and invalid addresses
                    if addr and addr.strip() and addr.strip() != "127.0.0.1" and addr.strip() != "localhost":
                        addr = addr.strip()
                        # Accept both IP addresses and hostnames
                        if re.match(r'^\d+\.\d+\.\d+\.\d+$', addr):
                            # Valid IP address
                            node_addresses.append(addr)
                            print(f"   ✅ Using IP address: {addr}")
                        elif re.match(r'^[a-zA-Z0-9][a-zA-Z0-9.-]*[a-zA-Z0-9]$', addr) and '.' in addr:
                            # Valid hostname/FQDN pattern
                            node_addresses.append(addr)
                            print(f"   ✅ Using hostname: {addr}")
                        else:
                            print(f"   ⚠️  Skipping invalid address format: {addr}")
                    else:
                        print(f"   ⚠️  Skipping invalid/localhost address: {addr}")
                
                print(f"   Validated node addresses: {node_addresses} (from {len(node_addresses_raw)} raw addresses)")
                
                # Use node_addresses instead of node_ips for compatibility
                node_ips = node_addresses
                
                # Filter primary and replica nodes to only include validated addresses
                primary_nodes = [addr for addr in node_addresses if any(node.ip == addr and (node.role == 'primary' or node.role == 'leader') for node in nodes)]
                replica_nodes = [addr for addr in node_addresses if any(node.ip == addr and (node.role == 'replica' or node.role == 'standby') for node in nodes)]
                # Only check PgBouncer nodes for PostgreSQL clusters
                pgbouncer_nodes = [addr for addr in node_addresses if any(node.ip == addr and node.role == 'pgbouncer' for node in nodes)] if is_postgres else []
                haproxy_nodes = [addr for addr in node_addresses if any(node.ip == addr and (node.role == 'haproxy' or node.role == 'load_balancer') for node in nodes)]
                
                # Build node role mapping for cleanup
                node_role_map = {}
                for node in nodes:
                    if node.ip and node.ip in node_addresses:
                        node_role_map[node.ip] = node.role or 'unknown'
                
                if not primary_nodes and node_addresses:
                    # If no primary found, use first validated node as primary (only if not pgbouncer or haproxy)
                    non_service_nodes = [addr for addr in node_addresses if node_role_map.get(addr) not in ['pgbouncer', 'haproxy', 'load_balancer']]
                    if non_service_nodes:
                        primary_nodes = [non_service_nodes[0]]
                    else:
                        primary_nodes = [node_addresses[0]]
                
                # Get node config from payload or use defaults
                node_config = payload.get("node_config", {})
                
                # Get port and version based on engine type
                server_port = node_config.get("server_port")
                if is_postgres:
                    postgresql_port = server_port if server_port else 5432
                    postgresql_version = cluster.version.split('.')[0] if '.' in cluster.version else cluster.version
                    mysql_port = None
                    mysql_data_directory = None
                    mysql_log_directory = None
                elif is_mysql:
                    mysql_port = server_port if server_port else 3306
                    mysql_data_directory = node_config.get("data_directory") or "/var/lib/mysql"
                    mysql_log_directory = node_config.get("log_directory") or "/var/log/mysql"
                    postgresql_port = None
                    postgresql_version = None
                else:
                    # Unknown engine type, use defaults based on common patterns
                    postgresql_port = server_port if server_port else 5432
                    postgresql_version = cluster.version.split('.')[0] if '.' in cluster.version else cluster.version
                    mysql_port = server_port if server_port else 3306
                    mysql_data_directory = node_config.get("data_directory") or "/var/lib/mysql"
                    mysql_log_directory = node_config.get("log_directory") or "/var/log/mysql"
                
                # Extract cluster scope from labels or use cluster name
                cluster_scope = cluster.labels.get("scope") if isinstance(cluster.labels, dict) else None
                if not cluster_scope:
                    cluster_scope = cluster.name
                
                # Get etcd hosts from payload or use primary nodes (only for PostgreSQL/Patroni)
                etcd_hosts = payload.get("etcd_hosts")
                if not etcd_hosts and is_postgres:
                    etcd_hosts = [{"ip": ip} for ip in primary_nodes] if primary_nodes else []
                elif not is_postgres:
                    etcd_hosts = []
                
                force_cleanup = payload.get("force_cleanup", False)
                pg_standalone_cleanup = bool(
                    is_postgres
                    and is_pg_standalone(
                        engine=cluster.engine,
                        topology=getattr(cluster, "topology", None),
                        labels=cluster.labels,
                    )
                )
                pg_pgedge_cleanup = bool(
                    is_postgres
                    and is_pg_pgedge(
                        engine=cluster.engine,
                        topology=getattr(cluster, "topology", None),
                        labels=cluster.labels,
                    )
                )

                # Prepare Ansible variables for cleanup
                _labels = cluster.labels if isinstance(cluster.labels, dict) else {}
                _topo = (getattr(cluster, "topology", None) or "").lower()
                _label_ha = str(_labels.get("ha_mode") or "").strip().lower()
                _ansible_role = str(_labels.get("ansible_role") or "").strip()
                if is_postgres:
                    _ha_mode = (
                        "standalone" if pg_standalone_cleanup
                        else ("pgedge" if pg_pgedge_cleanup else "patroni")
                    )
                elif _label_ha:
                    _ha_mode = _label_ha
                elif _ansible_role == "mysql_orchestrator_proxysql" or _topo in (
                    "orchestrator-proxysql", "orchestrator", "proxysql", "mysql-orchestrator"
                ):
                    _ha_mode = "orchestrator-proxysql"
                elif _ansible_role == "mysql_galera" or _topo in ("galera", "mysql-galera", "wsrep"):
                    _ha_mode = "galera"
                elif _ansible_role == "mongodb_shard" or _topo in ("mongodb-shard", "shard", "sharded"):
                    _ha_mode = "mongodb-shard"
                else:
                    _ha_mode = _topo or "unknown"

                ansible_vars = {
                    "cluster_id": str(cluster.id),
                    "cluster_name": cluster.name,
                    "cluster_scope": cluster_scope,
                    "engine": cluster.engine,
                    "topology": getattr(cluster, "topology", None) or "",
                    "version": cluster.version,
                    "data_directory": node_config.get("data_directory") or (f"/var/lib/postgresql/{postgresql_version}/main" if is_postgres and postgresql_version else (mysql_data_directory or "/var/lib/mysql")),
                    # Standalone / pgedge never used control-plane etcd for HA
                    "cleanup_etcd": (
                        False
                        if (pg_standalone_cleanup or pg_pgedge_cleanup)
                        else (payload.get("cleanup_etcd", True) if is_postgres else False)
                    ),
                    "is_postgresql_standalone": pg_standalone_cleanup,
                    "ha_mode": _ha_mode,
                    "ansible_role": _ansible_role,
                    "backup_before_delete": payload.get("backup_before_delete", False),
                    "ssh_config": ssh_config,
                    "node_exporter_binary_path": payload.get("node_exporter_binary_path", "/usr/local/bin/node_exporter"),
                    "node_role_map": node_role_map,  # Map IP -> role for conditional cleanup
                }
                
                # Add PostgreSQL-specific variables only for PostgreSQL clusters
                if is_postgres:
                    ansible_vars.update({
                        "postgresql_version": postgresql_version,
                        "postgresql_port": postgresql_port,
                        "patroni_config_path": f"/etc/patroni/patroni-{postgresql_port}.yml",
                        "etcd_hosts": [] if (pg_standalone_cleanup or pg_pgedge_cleanup) else etcd_hosts,
                        "etcd_namespace": "/patroni",
                        "postgres_exporter_binary_path": payload.get("postgres_exporter_binary_path", "/usr/local/bin/postgres_exporter"),
                    })
                
                # Add MySQL-specific variables only for MySQL clusters
                if is_mysql:
                    ansible_vars.update({
                        "mysql_port": mysql_port,
                        "mysql_data_directory": mysql_data_directory,
                        "mysql_log_directory": mysql_log_directory,
                        "mysql_vendor": "mariadb" if "mariadb" in engine_lower else ("percona" if "percona" in engine_lower else "mysql"),
                    })
                
                print(f"\n🧹 Starting infrastructure cleanup...")
                print(f"   Engine: {cluster.engine}")
                print(f"   Nodes to cleanup: {len(node_addresses)}")
                print(f"   Primary nodes: {primary_nodes}")
                print(f"   Replica nodes: {replica_nodes}")
                if is_postgres:
                    print(f"   PgBouncer nodes: {pgbouncer_nodes}")
                    print(f"   PostgreSQL version: {postgresql_version}")
                    print(f"   PostgreSQL port: {postgresql_port}")
                elif is_mysql:
                    print(f"   MySQL port: {mysql_port}")
                    print(f"   MySQL data directory: {mysql_data_directory}")
                print(f"   HAProxy nodes: {haproxy_nodes}")
                print(f"   Node roles: {node_role_map}")
                print(f"   Cluster scope: {cluster_scope}")
                
                # node_addresses are already validated above, use them directly
                valid_node_addresses = node_addresses
                
                # Run Ansible cleanup on all nodes
                if not valid_node_addresses:
                    print(f"\n⚠️  No valid node addresses found, skipping infrastructure cleanup")
                    print(f"   Original node_addresses: {node_addresses}")
                    print(f"   Valid node_addresses: {valid_node_addresses}")
                elif not ssh_config:
                    print(f"\n⚠️  No SSH config available, skipping infrastructure cleanup")
                    print(f"   Node addresses: {valid_node_addresses}")
                    print(f"   SSH config: {ssh_config}")
                    print(f"   ⚠️  WARNING: Services are still running on the server!")
                    print(f"   ⚠️  Manual cleanup required:")
                    if pg_standalone_cleanup:
                        print(f"      - Stop PostgreSQL: systemctl stop postgresql@{postgresql_version}-main")
                        print(f"      - Stop exporter: systemctl stop postgres_exporter prometheus-postgres-exporter")
                    else:
                        print(f"      - Stop Patroni: systemctl stop patroni-{postgresql_port}")
                        print(f"      - Stop PostgreSQL: systemctl stop postgresql@{postgresql_version}-main")
                        if not pg_pgedge_cleanup:
                            print(f"      - Stop Etcd: systemctl stop etcd")
                    print(f"      - Remove data: rm -rf {ansible_vars.get('data_directory', '/var/lib/postgresql/*/main')}")
                    if not force_cleanup:
                        print(f"   ⚠️  Proceeding with database cleanup only due to missing SSH configuration.")
                        print(f"   ⚠️  Pass force_cleanup=true to attempt infrastructure cleanup bypass (not recommended).")
                    else:
                        print(f"   ⚠️  Force flag detected. Proceeding despite missing SSH configuration.")
                else:
                    print(f"\n🧹 Running Ansible cleanup on {len(valid_node_addresses)} node(s)...")
                    print(f"   Node addresses: {valid_node_addresses}")
                    print(f"   SSH config: user={ssh_config.get('user')}, key_path={bool(ssh_config.get('key_path'))}")
                    if pg_standalone_cleanup:
                        cleanup_steps = [
                            "Stop PostgreSQL (systemd) and exporters",
                            "Remove Prometheus exporters (packages/binaries)",
                            "Remove PostgreSQL packages (no Patroni/etcd)",
                            "Remove data directories, config files, and systemd units",
                        ]
                    else:
                        cleanup_steps = [
                            "Stop Patroni/PostgreSQL/Etcd/PgBouncer services",
                            "Remove Prometheus exporters (packages/binaries)",
                            "Remove PostgreSQL/Patroni packages",
                            "Remove data directories, config files, and systemd units",
                        ]
                    print(f"   Planned cleanup steps:")
                    for idx, step in enumerate(cleanup_steps, 1):
                        print(f"     [{idx}/{len(cleanup_steps)}] {step}")
                    try:
                        # AnsibleRunner will validate inventory and raise ValueError if all hosts are invalid
                        try:
                            ans = AnsibleRunner(inventory=valid_node_addresses)
                        except ValueError as inv_error:
                            # All hosts were filtered out as invalid
                            print(f"\n⚠️  AnsibleRunner validation failed: {inv_error}")
                            print(f"   All hosts in inventory were filtered out (localhost/invalid IPs)")
                            print(f"   Skipping infrastructure cleanup")
                            if force_cleanup:
                                print(f"   ⚠️  Force flag detected. Continuing with database cleanup only.")
                            else:
                                print(f"   ⚠️  Proceeding with database cleanup only.")
                                print(f"   ⚠️  Pass force_cleanup=true to skip infrastructure cleanup.")
                            # Skip Ansible execution
                            cleanup_successful = False
                            ans = None
                        
                        if ans:
                            # Cleanup operations don't require facts, skip to prevent OOM
                            result = ans.configure(
                                roles=["cleanup_cluster"],
                                vars=ansible_vars,
                                gather_facts=False,  # Skip facts to prevent OOM on low-memory systems
                            )
                            cleanup_successful = result.get("configured", False)
                            # Check for partial success (some hosts unreachable but no failures)
                            is_partial_success = result.get("partial", False)
                            if is_partial_success:
                                warning_msg = result.get("warning", "Partial cleanup success")
                                successful_hosts = result.get("successful_hosts", [])
                                unreachable_hosts = result.get("unreachable_hosts", [])
                                print(f"\n⚠️  {warning_msg}")
                                print(f"   ✅ Cleanup succeeded on {len(successful_hosts)} host(s): {', '.join(successful_hosts)}")
                                print(f"   ⚠️  {len(unreachable_hosts)} host(s) unreachable: {', '.join(unreachable_hosts)}")
                                print(f"   ℹ️  Continuing with database cleanup (unreachable hosts may need manual cleanup)")
                                # Treat partial success as success for cleanup
                                cleanup_successful = True
                        else:
                            # AnsibleRunner was not created due to invalid inventory
                            cleanup_successful = False
                            result = {"configured": False, "error": "No valid hosts in inventory"}
                        
                        if not cleanup_successful:
                            if ans is None:
                                # AnsibleRunner was not created due to invalid inventory
                                # Skip error handling, just proceed with database cleanup
                                print(f"\n⚠️  Skipping infrastructure cleanup due to invalid inventory")
                                print(f"   Proceeding with database cleanup only")
                            else:
                                error_msg = result.get("error", "Ansible cleanup failed")
                                
                                # Check if error is OOM - be more specific to avoid false positives
                                # Only detect OOM if we have explicit OOM indicators
                                is_oom_error = (
                                    "OOM" in error_msg or 
                                    ("out of memory" in error_msg.lower()) or
                                    ("cannot allocate memory" in error_msg.lower() and "errno 12" in error_msg.lower())
                                )
                                
                                if is_oom_error:
                                    print(f"\n⚠️  Server appears to be out of memory (OOM)")
                                    print(f"   Error: {error_msg}")
                                    print(f"   Retrying cleanup without gathering facts (to reduce memory usage)...")
                                    
                                    # Retry without gathering facts to reduce memory usage
                                    try:
                                        result = ans.configure(
                                            roles=["cleanup_cluster"],
                                            vars=ansible_vars,
                                            gather_facts=False,  # Skip facts to reduce memory usage
                                        )
                                        cleanup_successful = result.get("configured", False)
                                        
                                        if cleanup_successful:
                                            print(f"\n✅ Infrastructure cleanup completed successfully (without facts)")
                                            print(f"   All services stopped and data removed")
                                        else:
                                            retry_error = result.get("error", "Ansible cleanup failed on retry")
                                            print(f"\n❌ Ansible cleanup failed even without facts: {retry_error}")
                                            if force_cleanup:
                                                print(f"   ⚠️  Force flag detected. Continuing with database cleanup despite cleanup error.")
                                            else:
                                                raise RuntimeError(f"Infrastructure cleanup failed (OOM retry): {retry_error}")
                                    except Exception as retry_error:
                                        print(f"\n❌ Ansible cleanup retry failed: {retry_error}")
                                        if force_cleanup:
                                            print(f"   ⚠️  Force flag detected. Continuing with database cleanup despite cleanup error.")
                                        else:
                                            raise RuntimeError(f"Infrastructure cleanup failed (OOM): {str(retry_error)}")
                                else:
                                    # Non-OOM error
                                    print(f"\n❌ Ansible cleanup failed: {error_msg}")
                                    if force_cleanup:
                                        print(f"   ⚠️  Force flag detected. Continuing with database cleanup despite cleanup error.")
                                    else:
                                        is_unreachable = "unreachable" in (error_msg or "").lower()
                                        final_msg = f"Infrastructure cleanup failed: {error_msg}"
                                        if is_unreachable:
                                            final_msg += "\n\nUse force=true to remove the cluster from the control plane anyway (skip infrastructure cleanup)."
                                        raise RuntimeError(final_msg)
                        else:
                            print(f"\n✅ Infrastructure cleanup completed successfully")
                            print(f"   All services stopped and data removed")
                    except Exception as ansible_error:
                        error_str = str(ansible_error)
                        # Check if error is OOM - be more specific to avoid false positives
                        # Only detect OOM if we have explicit OOM indicators
                        is_oom_error = (
                            "OOM" in error_str or 
                            ("out of memory" in error_str.lower()) or
                            ("cannot allocate memory" in error_str.lower() and "errno 12" in error_str.lower())
                        )
                        
                        if is_oom_error:
                            print(f"\n⚠️  Server appears to be out of memory (OOM)")
                            print(f"   Error: {error_str}")
                            print(f"   ⚠️  Server may need manual cleanup or restart")
                            print(f"   ⚠️  Consider:")
                            print(f"      - Freeing memory on server")
                            print(f"      - Restarting server to clear memory")
                            print(f"      - Using force_cleanup flag to skip infrastructure cleanup")
                            
                            if force_cleanup:
                                print(f"   ⚠️  Force flag detected. Continuing with database cleanup despite OOM error.")
                            else:
                                print(f"   ⚠️  Raising error. Use force_cleanup=true to proceed with database cleanup only.")
                                raise RuntimeError(f"Infrastructure cleanup failed due to OOM: {error_str}")
                        else:
                            print(f"\n❌ Ansible cleanup exception: {ansible_error}")
                            if force_cleanup:
                                print(f"   ⚠️  Force flag detected. Continuing with database cleanup despite cleanup exception.")
                            else:
                                import traceback
                                traceback.print_exc()
                                err_str = str(ansible_error)
                                if "unreachable" in err_str.lower():
                                    err_str += "\n\nUse force=true to remove the cluster from the control plane anyway (skip infrastructure cleanup)."
                                raise RuntimeError(f"Infrastructure cleanup failed: {err_str}") from ansible_error
            
            # Cleanup Prometheus service discovery
            try:
                prom_sd = PromSDSync(base_dir=default_prom_sd_dir())
                removed_sd = prom_sd.remove_cluster_targets(cluster.id)
                print(f"   PromSD files removed: {removed_sd}")
                print(f"✅ Prometheus service discovery cleaned")
            except Exception as e:
                print(f"⚠️  Failed to cleanup Prometheus service discovery: {e}")
            
            # Store cluster info before deletion (for logging)
            cluster_name = cluster.name
            cluster_id_str = str(cluster.id)
            
            # Cleanup database records
            print(f"\n🗄️  Cleaning up database records...")
            try:
                # Delete cluster SLO configs FIRST (FK to clusters) - must run before cluster delete
                from ..models import ClusterSLOConfig
                slo_configs = db.query(ClusterSLOConfig).filter(ClusterSLOConfig.cluster_id == cluster.id).all()
                for slo_cfg in slo_configs:
                    db.delete(slo_cfg)
                if slo_configs:
                    db.flush()
                    print(f"   ✅ Deleted {len(slo_configs)} cluster SLO config(s)")
                
                # Delete alert_instances and alert_rules BEFORE nodes (alert_instances.node_id FK to nodes)
                from ..models import AlertRule, AlertInstance
                nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
                node_ids = [n.id for n in nodes]
                alert_instances = db.query(AlertInstance).filter(AlertInstance.cluster_id == cluster.id).all()
                for ai in alert_instances:
                    db.delete(ai)
                if alert_instances:
                    db.flush()
                    print(f"   ✅ Deleted {len(alert_instances)} alert instance(s)")
                if node_ids:
                    by_node = db.query(AlertInstance).filter(AlertInstance.node_id.in_(node_ids)).all()
                    for ai in by_node:
                        db.delete(ai)
                    if by_node:
                        db.flush()
                        print(f"   ✅ Deleted {len(by_node)} alert instance(s) by node_id")
                rule_ids = [r.id for r in db.query(AlertRule).filter(AlertRule.cluster_id == cluster.id).all()]
                if rule_ids:
                    orphan_instances = db.query(AlertInstance).filter(AlertInstance.rule_id.in_(rule_ids)).all()
                    for ai in orphan_instances:
                        db.delete(ai)
                    if orphan_instances:
                        db.flush()
                        print(f"   ✅ Deleted {len(orphan_instances)} alert instance(s) by rule_id")
                alert_rules = db.query(AlertRule).filter(AlertRule.cluster_id == cluster.id).all()
                for rule in alert_rules:
                    db.delete(rule)
                if alert_rules:
                    db.flush()
                    print(f"   ✅ Deleted {len(alert_rules)} alert rule(s)")
                # Force any remaining alert_instances referencing these nodes to drop the FK (raw SQL so it runs before node DELETEs)
                if node_ids:
                    from sqlalchemy import text
                    for nid in node_ids:
                        db.execute(text("UPDATE alert_instances SET node_id = NULL WHERE node_id = :id"), {"id": nid})
                    db.flush()
                
                # Delete nodes (after all alert_instances referencing them are gone)
                for node in nodes:
                    db.delete(node)
                print(f"   ✅ Deleted {len(nodes)} node(s)")
                
                from ..models import BackupPlan, BackupRun, RestoreRun, BackupVerification, PITRRestorePoint
                
                # MUST delete backup_verifications and PITR restore points BEFORE any backup_runs
                # (both have FK to backup_runs)
                backup_verifications = db.query(BackupVerification).filter(BackupVerification.cluster_id == cluster.id).all()
                for verification in backup_verifications:
                    db.delete(verification)
                if backup_verifications:
                    db.flush()
                    print(f"   ✅ Deleted {len(backup_verifications)} backup verification(s)")
                
                # All backup_run IDs for this cluster (via plans or direct cluster_id)
                plan_ids = [p.id for p in db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster.id).all()]
                run_ids_from_plans = []
                if plan_ids:
                    run_ids_from_plans = [r.id for r in db.query(BackupRun).filter(BackupRun.plan_id.in_(plan_ids)).all()]
                run_ids_direct = [r.id for r in db.query(BackupRun).filter(BackupRun.cluster_id == cluster.id).all()]
                all_backup_run_ids = list(set(run_ids_from_plans) | set(run_ids_direct))
                if all_backup_run_ids:
                    orphan_verifications = db.query(BackupVerification).filter(
                        BackupVerification.backup_run_id.in_(all_backup_run_ids)
                    ).all()
                    for verification in orphan_verifications:
                        db.delete(verification)
                    if orphan_verifications:
                        db.flush()
                        print(f"   ✅ Deleted {len(orphan_verifications)} backup verification(s) by backup_run_id")
                
                pitr_restore_points = db.query(PITRRestorePoint).filter(PITRRestorePoint.cluster_id == cluster.id).all()
                for pitr_point in pitr_restore_points:
                    db.delete(pitr_point)
                print(f"   ✅ Deleted {len(pitr_restore_points)} PITR restore point(s)")
                
                # Now safe to delete backup plans and their backup runs
                backup_plans = db.query(BackupPlan).filter(BackupPlan.cluster_id == cluster.id).all()
                for plan in backup_plans:
                    backup_runs = db.query(BackupRun).filter(BackupRun.plan_id == plan.id).all()
                    for run in backup_runs:
                        restore_runs = db.query(RestoreRun).filter(RestoreRun.source_run_id == run.id).all()
                        for restore in restore_runs:
                            db.delete(restore)
                        db.delete(run)
                    db.delete(plan)
                print(f"   ✅ Deleted {len(backup_plans)} backup plan(s)")
                
                # Delete backup runs directly linked to cluster
                backup_runs = db.query(BackupRun).filter(BackupRun.cluster_id == cluster.id).all()
                for run in backup_runs:
                    restore_runs = db.query(RestoreRun).filter(RestoreRun.source_run_id == run.id).all()
                    for restore in restore_runs:
                        db.delete(restore)
                    db.delete(run)
                print(f"   ✅ Deleted {len(backup_runs)} backup run(s)")
                
                # Delete restore runs directly linked to cluster
                restore_runs = db.query(RestoreRun).filter(RestoreRun.cluster_id == cluster.id).all()
                for restore in restore_runs:
                    db.delete(restore)
                print(f"   ✅ Deleted {len(restore_runs)} restore run(s)")
                
                # Delete query performance baselines
                from ..models import QueryPerformanceBaseline
                baselines = db.query(QueryPerformanceBaseline).filter(QueryPerformanceBaseline.cluster_id == cluster.id).all()
                for baseline in baselines:
                    db.delete(baseline)
                print(f"   ✅ Deleted {len(baselines)} query performance baseline(s)")
                
                # Delete SSL configurations and certificates
                from ..models import SSLConfiguration, SSLCertificate
                ssl_configs = db.query(SSLConfiguration).filter(SSLConfiguration.cluster_id == cluster.id).all()
                for ssl_config in ssl_configs:
                    db.delete(ssl_config)
                print(f"   ✅ Deleted {len(ssl_configs)} SSL configuration(s)")
                
                # Delete SSL certificates (must be deleted after SSL configurations due to FK)
                ssl_certs = db.query(SSLCertificate).filter(SSLCertificate.cluster_id == cluster.id).all()
                for ssl_cert in ssl_certs:
                    db.delete(ssl_cert)
                print(f"   ✅ Deleted {len(ssl_certs)} SSL certificate(s)")
                
                # Delete PITR configurations (PITR restore points already deleted earlier)
                from ..models import PITRConfiguration
                try:
                    # Use str() to ensure UUID comparison works correctly
                    cluster_id_str = str(cluster.id)
                    pitr_configs = db.query(PITRConfiguration).filter(PITRConfiguration.cluster_id == cluster.id).all()
                    print(f"   [DEBUG] Found {len(pitr_configs)} PITR configuration(s) for cluster {cluster_id_str}")
                    if pitr_configs:
                        for pitr_config in pitr_configs:
                            print(f"   [DEBUG] Deleting PITR configuration {pitr_config.id} (cluster_id: {pitr_config.cluster_id})")
                            db.delete(pitr_config)
                        db.flush()  # Ensure deletions are flushed before commit
                        # Verify deletion
                        remaining = db.query(PITRConfiguration).filter(PITRConfiguration.cluster_id == cluster.id).count()
                        if remaining == 0:
                            print(f"   ✅ Deleted {len(pitr_configs)} PITR configuration(s) (verified)")
                        else:
                            print(f"   ⚠️  Warning: {remaining} PITR configuration(s) still remain after deletion")
                    else:
                        print(f"   ℹ️  No PITR configurations to delete")
                except Exception as pitr_error:
                    print(f"   ⚠️  Error deleting PITR configurations: {pitr_error}")
                    import traceback
                    traceback.print_exc()
                    # Try to continue anyway
                
                # Detach jobs for this cluster (keep history but drop FK link)
                other_jobs = db.query(Job).filter(
                    Job.cluster_id == cluster.id,
                    Job.id != job.id
                ).all()
                detached_count = 0
                for other_job in other_jobs:
                    other_job.cluster_id = None
                    detached_count += 1
                if job.cluster_id == cluster.id:
                    job.cluster_id = None
                    detached_count += 1
                db.flush()
                print(f"   ✅ Detached {detached_count} job(s) from cluster (cluster_id set to NULL)")
                
                # Final check: Ensure all FK dependencies are deleted
                # Re-query PITR configurations to make sure they're gone
                try:
                    remaining_pitr = db.query(PITRConfiguration).filter(PITRConfiguration.cluster_id == cluster.id).count()
                    print(f"   [DEBUG] Final check: {remaining_pitr} PITR configuration(s) remaining")
                    if remaining_pitr > 0:
                        print(f"   ⚠️  Warning: {remaining_pitr} PITR configuration(s) still exist, force deleting...")
                        remaining_pitr_configs = db.query(PITRConfiguration).filter(PITRConfiguration.cluster_id == cluster.id).all()
                        for pitr_config in remaining_pitr_configs:
                            print(f"   [DEBUG] Force deleting PITR configuration {pitr_config.id}")
                            db.delete(pitr_config)
                        db.flush()
                        print(f"   ✅ Force deleted {remaining_pitr} remaining PITR configuration(s)")
                except Exception as final_check_error:
                    print(f"   ⚠️  Error in final PITR check: {final_check_error}")
                    import traceback
                    traceback.print_exc()
                
                # Final pass: ensure no ClusterSLOConfig left (FK to clusters)
                remaining_slo = db.query(ClusterSLOConfig).filter(ClusterSLOConfig.cluster_id == cluster.id).all()
                for slo_cfg in remaining_slo:
                    db.delete(slo_cfg)
                if remaining_slo:
                    db.flush()
                    print(f"   ✅ Deleted {len(remaining_slo)} remaining cluster SLO config(s)")
                
                # Reports are NOT NULL on cluster_id. ORM would null the FK on cluster delete.
                from ..models import ClusterReport
                reports = db.query(ClusterReport).filter(ClusterReport.cluster_id == cluster.id).all()
                for report in reports:
                    db.delete(report)
                if reports:
                    db.flush()
                    print(f"   ✅ Deleted {len(reports)} cluster report(s)")

                # Now delete the cluster
                db.delete(cluster)
                print(f"   ✅ Deleted cluster record")
                
                # Commit all deletions
                db.commit()
                
            except Exception as db_cleanup_error:
                print(f"   ⚠️  Database cleanup error: {db_cleanup_error}")
                import traceback
                traceback.print_exc()
                # Rollback the transaction to allow retry
                try:
                    db.rollback()
                    print(f"   ✅ Rolled back transaction")
                except Exception as rollback_error:
                    print(f"   ⚠️  Rollback error: {rollback_error}")
                # Try to update cluster status to failed if it still exists
                try:
                    db.refresh(cluster)
                    cluster.status = "failed"
                    db.commit()
                except:
                    pass  # Cluster might already be deleted or transaction is broken
                # Re-raise the error so it can be handled by outer exception handler
                raise db_cleanup_error
            
            # Update job status
            job.status = "succeeded"
            job.completed_at = datetime.utcnow()
            job.logs_uri = f"/api/tasks/{job_id}/logs"
            
            # Final commit for job status
            try:
                db.commit()
            except:
                pass  # Cluster might be deleted, but job update should still work
            
            print(f"\n✅✅✅ CLUSTER DELETION COMPLETED SUCCESSFULLY ✅✅✅")
            print(f"   Cluster: {cluster_name} (ID: {cluster_id_str})")
            print(f"   Logs: {log_file_path}")
            
            return job.id
            
        except Exception as e:
            error_msg = f"Cluster deletion failed: {str(e)}"
            print(f"\n❌❌❌ CLUSTER DELETION FAILED ❌❌❌")
            print(f"   Error: {error_msg}")
            import traceback
            traceback.print_exc()
            
            # Always try to update job status
            try:
                if db:
                    db.rollback()
                    try:
                        job = db.query(Job).filter(Job.id == job_id).one_or_none()
                        if job:
                            job.status = "failed"
                            job.error_message = error_msg
                            job.completed_at = datetime.utcnow()
                            if log_file_path:
                                job.logs_uri = f"/api/tasks/{job_id}/logs"
                            
                            # Update cluster status to failed (not deleted)
                            if 'cluster' in locals() and cluster:
                                cluster.status = "failed"
                            
                            db.commit()
                    except Exception as db_error:
                        print(f"⚠️  Failed to update job status in database: {db_error}")
            except Exception as update_error:
                print(f"⚠️  Failed to update job status: {update_error}")
            
            raise e
        finally:
            # Always close database connection
            if db:
                try:
                    db.close()
                except:
                    pass
