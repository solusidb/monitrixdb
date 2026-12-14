from datetime import datetime
from sqlalchemy.orm import Session
import os
import sys
import io
import socket
from typing import Dict, Optional
from urllib.parse import quote_plus
import uuid

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node, InfrastructureProfile, ProfileConfig, CredentialRef
from ..services.terraform_runner import TerraformRunner
from ..services.ansible_runner import AnsibleRunner
from ..services.prom_sd import PromSDSync, default_prom_sd_dir
from ..services.postgres_client import ensure_postgres_client
from ..services.vault_client import get_vault_client
from ..tasks.provision import LogCapture, probe_exporter_port


@celery_app.task(name="tasks.provision_replica_cluster.provision_replica_cluster")
def provision_replica_cluster(job_id: str) -> str:
    """Provision a replica cluster (read replica) from source cluster"""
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
        print("🚀🚀🚀 PROVISION REPLICA CLUSTER TASK STARTED 🚀🚀🚀")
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
            
            # Get replica cluster
            replica_cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).one_or_none()
            if not replica_cluster:
                raise ValueError(f"Replica cluster {job.cluster_id} not found")
            
            print(f"\n📋 Replica Cluster details:")
            print(f"   Name: {replica_cluster.name}")
            print(f"   Engine: {replica_cluster.engine}")
            print(f"   Version: {replica_cluster.version}")
            print(f"   Region: {replica_cluster.region}")
            print(f"   Status: {replica_cluster.status}")
            
            # Get source cluster ID from labels
            payload = job.payload or {}
            
            print(f"\n📋 Job Payload Debug (Early):")
            print(f"   Payload type: {type(payload)}")
            print(f"   Payload keys: {list(payload.keys()) if isinstance(payload, dict) else 'N/A'}")
            if isinstance(payload, dict):
                for key, value in payload.items():
                    if key == "nodes":
                        print(f"   {key}: {value} (type: {type(value)})")
                    elif key == "ssh_config":
                        print(f"   {key}: {value} (type: {type(value)})")
                    else:
                        print(f"   {key}: {value}")
            
            source_cluster_id = payload.get("source_cluster_id")
            if not source_cluster_id:
                # Try to get from replica cluster labels
                if isinstance(replica_cluster.labels, dict):
                    source_cluster_id = replica_cluster.labels.get("source_cluster_id")
            
            if not source_cluster_id:
                raise ValueError("Source cluster ID not found in job payload or replica cluster labels")
            
            print(f"\n📋 Source Cluster ID: {source_cluster_id}")
            
            # Get source cluster
            source_cluster = db.query(Cluster).filter(Cluster.id == source_cluster_id).one_or_none()
            if not source_cluster:
                raise ValueError(f"Source cluster {source_cluster_id} not found")
            
            print(f"\n📋 Source Cluster details:")
            print(f"   Name: {source_cluster.name}")
            print(f"   Engine: {source_cluster.engine}")
            print(f"   Version: {source_cluster.version}")
            print(f"   Region: {source_cluster.region}")
            print(f"   Status: {source_cluster.status}")
            
            # Validate source cluster is ready
            if source_cluster.status != "ready":
                raise ValueError(f"Source cluster must be in 'ready' status, current status: {source_cluster.status}")
            
            # Get primary node from source cluster
            source_primary_node = db.query(Node).filter(
                Node.cluster_id == source_cluster.id,
                Node.role.in_(["primary", "leader", None])
            ).first()
            
            if not source_primary_node:
                # Try to get any node from source cluster
                source_primary_node = db.query(Node).filter(
                    Node.cluster_id == source_cluster.id
                ).first()
            
            if not source_primary_node:
                raise ValueError(f"No nodes found in source cluster {source_cluster_id}")
            
            print(f"\n📋 Source Primary Node:")
            print(f"   IP: {source_primary_node.ip}")
            print(f"   Hostname: {source_primary_node.hostname}")
            print(f"   Role: {source_primary_node.role}")
            
            # Get source node port
            source_port = 5432
            if isinstance(source_primary_node.labels, dict):
                source_port = int(source_primary_node.labels.get("port", 5432))
            
            print(f"   Port: {source_port}")
            
            # Determine deployment type for replica cluster
            # Priority: payload environment > replica cluster environment > source cluster environment
            replica_environment = (
                payload.get("environment") or 
                (replica_cluster.environment if hasattr(replica_cluster, 'environment') else None) or
                source_cluster.environment or
                "onprem"
            )
            source_environment = source_cluster.environment if hasattr(source_cluster, 'environment') else "onprem"
            
            print(f"\n🌍 Environment:")
            print(f"   Source: {source_environment}")
            print(f"   Replica: {replica_environment}")
            print(f"   Payload has nodes: {bool(payload.get('nodes'))}")
            print(f"   Payload has ssh_config: {bool(payload.get('ssh_config'))}")
            print(f"   Payload has machine_type: {bool(payload.get('machine_type'))}")
            
            # Auto-detect deployment type based on payload
            # Priority: explicit environment > GCP config > onprem config
            if payload.get("environment"):
                print(f"   ✅ Using explicit environment from payload: {payload.get('environment')}")
                replica_environment = payload.get("environment")
            # If payload has machine_type or storage_gb but no nodes, assume GCP
            elif not payload.get("nodes") and (payload.get("machine_type") or payload.get("storage_gb")):
                print(f"   🔄 Auto-detecting: Payload has GCP config (machine_type/storage_gb) but no nodes, switching to GCP")
                replica_environment = "gcp"
            # If payload has nodes or ssh_config, assume onprem
            elif payload.get("nodes") or payload.get("ssh_config"):
                print(f"   🔄 Auto-detecting: Payload has onprem config (nodes/ssh_config), using onprem")
                replica_environment = "onprem"
            # If replica environment is onprem but no nodes provided, check if we can use GCP
            elif replica_environment == "onprem" and not payload.get("nodes") and not payload.get("ssh_config"):
                # Check if source cluster has profile_id (GCP profile)
                if source_cluster.profile_id:
                    profile = db.query(InfrastructureProfile).filter(InfrastructureProfile.id == source_cluster.profile_id).first()
                    if profile and profile.provider_type == "gcp":
                        print(f"   🔄 Auto-detecting: Source cluster has GCP profile but no nodes provided, switching to GCP")
                        replica_environment = "gcp"
                    else:
                        print(f"   ⚠️  Warning: Replica environment is onprem but no nodes provided. Will fail if nodes are required.")
            # If still not determined, use replica cluster environment
            else:
                print(f"   ℹ️  Using replica cluster environment: {replica_environment}")
            
            # Get replica cluster configuration from payload or use defaults from source
            replica_region = payload.get("region") or replica_cluster.region or source_cluster.region
            replica_node_count = payload.get("node_count", 1)  # Default to 1 node for replica cluster
            
            print(f"\n📋 Replica Cluster Configuration:")
            print(f"   Region: {replica_region}")
            print(f"   Node Count: {replica_node_count}")
            
            # Get node configuration from source cluster's original job
            source_node_config = {}
            source_job = db.query(Job).filter(
                Job.cluster_id == source_cluster.id,
                Job.type == "provision_cluster"
            ).order_by(Job.started_at.desc()).first()
            
            if source_job and source_job.payload:
                source_payload = source_job.payload
                source_node_config = source_payload.get("node_config", {})
                print(f"\n📋 Retrieved node config from source cluster")
            
            # Extract passwords from source node config
            postgres_password = source_node_config.get("db_password", "postgres")
            replication_password = source_node_config.get("replication_password", postgres_password)
            
            print(f"\n🔐 Passwords configured:")
            print(f"   postgres_password: {'*' * len(str(postgres_password))}")
            print(f"   replication_password: {'*' * len(str(replication_password))}")
            
            # Extract PostgreSQL version
            postgresql_version = replica_cluster.version.split('.')[0] if '.' in replica_cluster.version else replica_cluster.version
            postgresql_version = ''.join(filter(str.isdigit, postgresql_version)) or '14'
            
            print(f"\n📦 PostgreSQL Version: {postgresql_version}")
            
            # Ensure PostgreSQL client binary
            try:
                client_binary = ensure_postgres_client(replica_cluster.version, logger=print)
                print(f"   PostgreSQL client binary ensured at: {client_binary}")
            except RuntimeError as client_error:
                print(f"   ⚠️  Unable to ensure PostgreSQL client binaries: {client_error}")
                raise
            
            # Get exporter port
            exporter_port_value = (
                payload.get("postgres_exporter_port")
                or source_node_config.get("exporter_port")
                or (replica_cluster.labels.get("postgres_exporter_port") if isinstance(replica_cluster.labels, dict) else None)
                or 9187
            )
            try:
                exporter_port = int(exporter_port_value) if exporter_port_value is not None else 9187
            except (TypeError, ValueError):
                exporter_port = 9187
            
            # Determine etcd hosts - use source cluster's primary node
            etcd_hosts = [{"ip": source_primary_node.ip}]
            
            print(f"\n📡 etcd_hosts: {etcd_hosts}")
            
            # Handle infrastructure provisioning based on environment
            replica_node_ips = []
            
            if replica_environment == "gcp":
                print(f"\n☁️  GCP deployment detected for replica cluster")
                
                # Get infrastructure profile from replica cluster or source cluster
                profile_id = replica_cluster.profile_id or source_cluster.profile_id
                if not profile_id:
                    raise ValueError("Infrastructure profile is required for GCP deployment. Please set profile_id on cluster.")
                
                print(f"\n📋 Loading infrastructure profile: {profile_id}")
                profile = db.query(InfrastructureProfile).filter(InfrastructureProfile.id == profile_id).first()
                if not profile:
                    raise ValueError(f"Infrastructure profile {profile_id} not found")
                
                if profile.provider_type != "gcp":
                    raise ValueError(f"Profile {profile_id} is not a GCP profile (type: {profile.provider_type})")
                
                # Get profile config
                profile_configs = db.query(ProfileConfig).filter(ProfileConfig.profile_id == profile.id).all()
                profile_config = {cfg.key: cfg.value for cfg in profile_configs}
                
                if not profile_config.get("projectId") and not profile_config.get("project_id"):
                    raise ValueError("GCP project ID not found in profile config")
                
                project_id = profile_config.get("projectId") or profile_config.get("project_id")
                print(f"   GCP Project ID: {project_id}")
                
                # Get credentials from Vault
                cred_ref = db.query(CredentialRef).filter(CredentialRef.profile_id == profile.id).first()
                if not cred_ref:
                    raise ValueError(f"Credentials not found in Vault for profile {profile_id}")
                
                print(f"   Vault path: {cred_ref.vault_path}")
                vault = get_vault_client()
                credentials = vault.get_secret(cred_ref.vault_path)
                
                if not credentials:
                    raise ValueError(f"Failed to retrieve credentials from Vault at {cred_ref.vault_path}")
                
                print(f"   ✅ Credentials retrieved from Vault")
                
                # Use Terraform to provision infrastructure
                tf_workdir = os.path.join(
                    os.getenv("TERRAFORM_WORKDIR", "/tmp/terraform"),
                    f"replica_cluster_{replica_cluster.id}"
                )
                
                cluster_config = {
                    "name": replica_cluster.name,
                    "region": replica_region,
                    "labels": {
                        "node_count": str(replica_node_count),
                        "machine_type": payload.get("machine_type", "n2-standard-2"),
                        "storage_gb": str(payload.get("storage_gb", 200)),
                    },
                    "profile": {
                        "provider_type": "gcp",
                        "config": profile_config,
                        "credentials": credentials,
                    },
                }
                
                tf_runner = TerraformRunner(workdir=tf_workdir, cluster_config=cluster_config)
                
                print(f"\n📋 Running Terraform plan...")
                plan_result = tf_runner.plan(variables={})
                
                if not plan_result.get("planned", False):
                    error_msg = plan_result.get("error", "Terraform plan failed")
                    raise ValueError(f"Terraform plan failed: {error_msg}")
                
                print(f"\n📋 Running Terraform apply...")
                apply_result = tf_runner.apply(variables={})
                
                if "error" in apply_result:
                    error_msg = apply_result.get("error", "Terraform apply failed")
                    raise ValueError(f"Terraform apply failed: {error_msg}")
                
                replica_node_ips = apply_result.get("instance_ips", [])
                print(f"\n✅ Terraform provisioning completed:")
                print(f"   Instance IPs: {replica_node_ips}")
                
            else:
                # On-premise deployment - get nodes from payload
                print(f"\n🏠 On-premise deployment detected for replica cluster")
                
                nodes_config = payload.get("nodes", {})
                print(f"   Raw nodes_config: {nodes_config}")
                print(f"   nodes_config type: {type(nodes_config)}")
                
                if isinstance(nodes_config, dict):
                    replica_node_ips = list(nodes_config.keys()) if nodes_config else []
                    print(f"   Extracted IPs from dict keys: {replica_node_ips}")
                elif isinstance(nodes_config, list):
                    replica_node_ips = nodes_config
                    print(f"   Using list directly: {replica_node_ips}")
                elif nodes_config is None:
                    print(f"   ⚠️  Warning: nodes_config is None, checking for alternative format...")
                    # Try to get nodes from alternative format
                    if "replica_nodes" in payload:
                        nodes_config = payload.get("replica_nodes", [])
                        if isinstance(nodes_config, list):
                            replica_node_ips = [node.get("ip") or node.get("host") or str(node) for node in nodes_config if node]
                        else:
                            replica_node_ips = []
                    else:
                        replica_node_ips = []
                else:
                    raise ValueError(f"Nodes must be provided for on-premise replica cluster deployment. Got type: {type(nodes_config)}")
                
                print(f"\n📋 Replica nodes from payload: {replica_node_ips}")
                
                # Validate nodes are provided for on-premise
                if not replica_node_ips:
                    raise ValueError(
                        "No replica nodes available for on-premise deployment. "
                        "Please provide nodes in the request payload, or use GCP deployment type "
                        "by specifying machine_type and storage_gb in the request."
                    )
            
            # Validate we have nodes before proceeding
            if not replica_node_ips:
                error_msg = (
                    f"No replica nodes available for provisioning. "
                    f"Environment: {replica_environment}, "
                    f"Payload has nodes: {bool(payload.get('nodes'))}, "
                    f"Payload has machine_type: {bool(payload.get('machine_type'))}, "
                    f"Payload has storage_gb: {bool(payload.get('storage_gb'))}. "
                    f"For GCP deployment, ensure Infrastructure Profile is configured. "
                    f"For on-premise deployment, provide nodes in the request."
                )
                raise ValueError(error_msg)
            
            # Create Node records in database
            print(f"\n💾 Creating node records in database...")
            print(f"   Total nodes to create: {len(replica_node_ips)}")
            created_nodes = []
            for node_ip in replica_node_ips:
                # Check if node already exists
                existing_node = db.query(Node).filter(
                    Node.cluster_id == replica_cluster.id,
                    Node.ip == node_ip
                ).first()
                
                if existing_node:
                    node = existing_node
                    node.state = "provisioning"
                    print(f"   ✅ Updated existing node: {node_ip}")
                else:
                    node = Node(
                        id=str(uuid.uuid4()),
                        cluster_id=replica_cluster.id,
                        ip=node_ip,
                        hostname=node_ip,
                        role="replica",
                        state="provisioning",
                        labels={
                            "port": 5432,
                            "data_directory": f"/var/lib/postgresql/{postgresql_version}/main",
                            "exporter_port": str(exporter_port),
                            "postgres_exporter_port": str(exporter_port),
                        }
                    )
                    db.add(node)
                    print(f"   ✅ Created new node: {node_ip}")
                
                db.flush()
                created_nodes.append(node)
            
            db.commit()
            print(f"   ✅ Total {len(created_nodes)} node(s) created")
            
            # Get SSH configuration
            ssh_config = payload.get("ssh_config", {})
            if not ssh_config and replica_environment == "onprem":
                raise ValueError("SSH configuration is required for on-premise deployment")
            
            # Prepare Ansible variables for replica cluster
            encoded_pg_password = quote_plus(str(postgres_password))
            ansible_vars = {
                "cluster_id": str(replica_cluster.id),
                "cluster_name": replica_cluster.name,
                "postgresql_version": postgresql_version,
                "pg_version": postgresql_version,
                "postgresql_port": 5432,
                "data_directory": f"/var/lib/postgresql/{postgresql_version}/main",
                "primary_node": source_primary_node.ip,  # Source cluster's primary
                "replica_nodes": [
                    {
                        "host": node.ip,
                        "port": 5432,
                        "data_directory": f"/var/lib/postgresql/{postgresql_version}/main",
                    }
                    for node in created_nodes
                ],
                "replication_password": str(replication_password),
                "postgres_password": str(postgres_password),
                "etcd_hosts": etcd_hosts,  # Use source cluster's etcd
                "install_software": payload.get("install_software", True),
                "ssh_config": ssh_config,
                "is_replica": True,
                "replica_mode": "create_new",
                "clonefrom": True,  # Enable clonefrom for replica nodes
                "extensions": payload.get("extensions", ["pg_stat_statements"]),
                "postgres_exporter_port": exporter_port,
                "postgres_exporter_data_source": f"postgresql://postgres:{encoded_pg_password}@127.0.0.1:5432/postgres?sslmode=disable",
                "source_cluster_name": source_cluster.name,
                "source_cluster_id": str(source_cluster.id),
                # Cleanup options - remove existing packages/data for fresh install
                "force_clean_install": payload.get("force_clean_install", True),
                "import_existing": False,  # Replica clusters are always fresh installs
            }
            
            # Add backup configuration from source cluster
            if isinstance(source_cluster.labels, dict):
                backup_settings = {}
                label_backup = source_cluster.labels.get("backup")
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
                    if source_cluster.labels.get(key) is not None:
                        backup_settings.setdefault(key, source_cluster.labels.get(key))
                
                backup_storage_type = backup_settings.get("backup_storage_type", "local")
                ansible_vars.update({
                    "backup_storage_type": backup_storage_type,
                    "backup_bucket": backup_settings.get("backup_bucket"),
                    "backup_s3_endpoint": backup_settings.get("backup_s3_endpoint"),
                    "backup_region": backup_settings.get("backup_region"),
                    "backup_aws_access_key": backup_settings.get("backup_aws_access_key"),
                    "backup_aws_secret_key": backup_settings.get("backup_aws_secret_key"),
                    "backup_gcs_key": backup_settings.get("backup_gcs_key"),
                    "enable_encryption": bool(backup_settings.get("enable_encryption", False)),
                    "encryption_passphrase": backup_settings.get("encryption_passphrase"),
                })
            
            print(f"\n📋 Running Ansible playbook for replica cluster...")
            print(f"  Roles: postgresql_patroni, pgbackrest")
            print(f"  Target: {replica_node_ips}")
            print("")
            
            # Run Ansible playbook
            ans = AnsibleRunner(inventory=replica_node_ips)
            result = ans.configure(
                roles=["postgresql_patroni", "pgbackrest"],
                vars=ansible_vars,
            )
            
            if not result.get("configured", False):
                error_msg = result.get("error", "Ansible configuration failed")
                print(f"\n❌ Ansible configuration failed: {error_msg}")
                
                # Update node states to failed
                for node in created_nodes:
                    node.state = "failed"
                
                job.status = "failed"
                job.error_message = error_msg
                job.completed_at = datetime.utcnow()
                job.logs_uri = f"/api/tasks/{job_id}/logs"
                replica_cluster.status = "failed"
                db.commit()
                return job.id
            
            print(f"\n✅ Ansible configuration completed successfully")
            
            # Setup Prometheus exporters
            if replica_node_ips:
                print(f"\n📋 Ensuring Prometheus exporters on replica nodes: {replica_node_ips}")
                exporter_vars = {
                    "cluster_id": str(replica_cluster.id),
                    "cluster_name": replica_cluster.name,
                    "engine": replica_cluster.engine,
                    "postgresql_version": replica_cluster.version,
                    "ssh_config": ssh_config,
                    "prometheus_exporter_install_method": payload.get("prometheus_exporter_install_method", "auto"),
                }
                
                exporter_runner = AnsibleRunner(inventory=replica_node_ips)
                exporter_result = exporter_runner.configure(
                    roles=["prometheus_exporters"],
                    vars=exporter_vars,
                )
                
                if not exporter_result.get("configured", False):
                    error_msg = exporter_result.get("error", "Prometheus exporter configuration failed")
                    print(f"\n❌ Prometheus exporter configuration failed: {error_msg}")
                    for node in created_nodes:
                        node.state = "failed"
                    job.status = "failed"
                    job.error_message = error_msg
                    job.completed_at = datetime.utcnow()
                    job.logs_uri = f"/api/tasks/{job_id}/logs"
                    replica_cluster.status = "failed"
                    db.commit()
                    return job.id
                
                print(f"✅ Prometheus exporters configured successfully")
            
            # Update node states to ready
            for node in created_nodes:
                node.state = "ready"
                existing_labels = node.labels if isinstance(node.labels, dict) else {}
                updated_labels = dict(existing_labels) if isinstance(existing_labels, dict) else {}
                updated_labels["exporter_port"] = str(exporter_port)
                updated_labels["postgres_exporter_port"] = str(exporter_port)
                node.labels = updated_labels
            
            # Update replica cluster endpoints
            if not replica_cluster.endpoints or not isinstance(replica_cluster.endpoints, dict):
                replica_cluster.endpoints = {}
            
            # Read-only endpoints: use all replica nodes
            if created_nodes:
                replica_endpoints = []
                for node in created_nodes:
                    node_port = node.labels.get("port") if isinstance(node.labels, dict) and "port" in node.labels else 5432
                    replica_endpoints.append(f"{node.ip}:{node_port}")
                
                replica_cluster.endpoints["read_only"] = replica_endpoints if len(replica_endpoints) > 1 else replica_endpoints[0]
                print(f"📝 Updated read-only endpoints: {replica_cluster.endpoints['read_only']}")
            
            # Update Prometheus service discovery
            try:
                prom_sd = PromSDSync(base_dir=default_prom_sd_dir())
                
                # Get all nodes for replica cluster
                all_nodes = db.query(Node).filter(
                    Node.cluster_id == replica_cluster.id,
                    Node.state == "ready"
                ).all()
                
                # Build targets list
                targets = []
                target_labels_map: Dict[str, Dict[str, str]] = {}
                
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
                    
                    target_labels_map[target] = {"role": "replica"}
                    
                    if isinstance(node_labels, dict):
                        node_labels["postgres_exporter_port"] = str(resolved_port)
                        node.labels = node_labels
                
                prom_sd.write_targets(
                    job_name=f"cluster_{replica_cluster.id}",
                    targets=targets,
                    labels={
                        "cluster_id": str(replica_cluster.id),
                        "engine": replica_cluster.engine,
                        "cluster_name": replica_cluster.name,
                        "replica_type": "read_replica",
                        "source_cluster_id": str(source_cluster.id),
                    },
                    target_labels=target_labels_map,
                )
                print(f"✅ Prometheus service discovery updated with {len(targets)} target(s)")
                
                if isinstance(replica_cluster.labels, dict):
                    replica_cluster.labels["postgres_exporter_port"] = str(exporter_port)
            except Exception as e:
                print(f"⚠️  Failed to update Prometheus service discovery: {e}")
            
            # Update replica cluster status
            replica_cluster.status = "ready"
            job.status = "succeeded"
            job.completed_at = datetime.utcnow()
            job.logs_uri = f"/api/tasks/{job_id}/logs"
            job.success_message = f"Successfully provisioned replica cluster with {len(created_nodes)} node(s)"
            
            db.commit()
            print(f"\n✅ Logs written to: {log_file_path}")
            print(f"\n✅✅✅ PROVISION REPLICA CLUSTER TASK COMPLETED SUCCESSFULLY ✅✅✅")
            return job.id
            
        except Exception as e:
            db.rollback()
            error_msg = f"Failed to provision replica cluster: {str(e)}"
            print(f"\n❌❌❌ PROVISION REPLICA CLUSTER TASK FAILED ❌❌❌")
            print(f"   Error: {error_msg}")
            print(f"   Error type: {type(e).__name__}")
            print(f"   Error location: {e.__traceback__.tb_frame.f_code.co_filename}:{e.__traceback__.tb_lineno}")
            import traceback
            traceback.print_exc()
            
            if 'job' in locals():
                job.status = "failed"
                job.error_message = error_msg
                job.completed_at = datetime.utcnow()
                job.logs_uri = f"/api/tasks/{job_id}/logs" if log_file_path else None
                if 'replica_cluster' in locals():
                    replica_cluster.status = "failed"
                if 'created_nodes' in locals():
                    for node in created_nodes:
                        node.state = "failed"
                db.commit()
            
            raise e
        finally:
            if db:
                db.close()

