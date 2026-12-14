"""
Celery tasks for Redis cluster provisioning.
Supports: Redis Replica, Redis Sentinel, Redis Cluster
"""
import logging
import os
import sys
from datetime import datetime
from typing import Dict, Any, List, Optional
from uuid import uuid4

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..services.prom_sd import PromSDSync, default_prom_sd_dir

logger = logging.getLogger(__name__)


def _normalize_redis_nodes(nodes_config) -> List[Dict[str, Any]]:
    """Accept either a list of node dicts or {primary: [...], replica: [...]} from the API."""
    if isinstance(nodes_config, dict):
        out: List[Dict[str, Any]] = []
        for role_key, role_name in (("primary", "primary"), ("replica", "replica")):
            for item in nodes_config.get(role_key) or []:
                if isinstance(item, str):
                    out.append({"ip": item, "role": role_name})
                elif isinstance(item, dict):
                    ip = item.get("ip") or item.get("host")
                    if ip:
                        out.append({**item, "ip": ip, "role": item.get("role") or role_name})
        return out
    if isinstance(nodes_config, list):
        return nodes_config
    return []


@celery_app.task(name="tasks.provision_redis.provision_redis_cluster")
def provision_redis_cluster(job_id: str) -> str:
    """
    Provision a Redis cluster with the specified topology.
    
    Supported topologies:
    - redis-replica: Master-Slave replication
    - redis-sentinel: High availability with Sentinel
    - redis-cluster: Sharded cluster
    """
    db: Session = SessionLocal()
    job = None
    cluster = None
    
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            raise ValueError(f"Job {job_id} not found")
        
        job.status = "running"
        job.started_at = datetime.utcnow()
        db.commit()
        
        payload = job.payload or {}
        
        print(f"\n{'='*80}")
        print(f"🚀 REDIS CLUSTER PROVISIONING STARTED")
        print(f"{'='*80}")
        print(f"Job ID: {job_id}")
        sys.stdout.flush()
        
        # Get or create cluster
        cluster_id = job.cluster_id
        if cluster_id:
            cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
        
        if not cluster:
            # Create new cluster
            cluster = Cluster(
                id=str(uuid4()),
                project_id=payload.get("project_id"),
                name=payload.get("cluster_name", f"redis-{datetime.now().strftime('%Y%m%d%H%M%S')}"),
                engine=payload.get("engine", "redis"),
                version=payload.get("version", "7.2"),
                topology=payload.get("topology", "redis-replica"),
                environment=payload.get("environment", "production"),
                status="provisioning",
                labels=payload.get("labels", {}),
            )
            db.add(cluster)
            db.commit()
            job.cluster_id = cluster.id
            db.commit()
        else:
            cluster.status = "provisioning"
            db.commit()
        
        print(f"\n📋 Cluster Configuration:")
        print(f"   Name: {cluster.name}")
        print(f"   Engine: {cluster.engine}")
        print(f"   Version: {cluster.version}")
        print(f"   Topology: {cluster.topology}")
        sys.stdout.flush()
        
        # Get node configurations (list or primary/replica map from Create Cluster API)
        nodes_config = _normalize_redis_nodes(payload.get("nodes", []))
        if not nodes_config:
            raise ValueError("No nodes specified for Redis cluster")
        
        # Get SSH config
        ssh_config = payload.get("ssh_config", {})
        
        # Get Redis-specific config (with safe port normalization)
        node_config = payload.get("node_config") or {}
        redis_password = payload.get("redis_password") or node_config.get("db_password") or ""
        redis_maxmemory = payload.get("redis_maxmemory", "1gb")

        # Normalize Redis port: ensure valid int and non-privileged range
        raw_redis_port = payload.get("redis_port")
        try:
            redis_port = int(raw_redis_port) if raw_redis_port is not None else 6379
        except (TypeError, ValueError):
            redis_port = 6379
        # Avoid privileged/invalid ports – fall back to 6379 if out of range
        if redis_port < 1024 or redis_port > 65535:
            print(f"⚠️  Invalid redis_port '{raw_redis_port}' resolved to {redis_port}, falling back to 6379")
            redis_port = 6379
        
        # Determine which role to use based on topology
        topology = cluster.topology.lower()
        
        if topology in ["redis-replica", "redis", "redis-replication"]:
            result = _provision_redis_replica(
                db, cluster, nodes_config, ssh_config,
                redis_password, redis_maxmemory, redis_port
            )
        elif topology in ["redis-sentinel", "sentinel"]:
            result = _provision_redis_sentinel(
                db, cluster, nodes_config, ssh_config,
                redis_password, redis_maxmemory, redis_port,
                sentinel_quorum=payload.get("sentinel_quorum", 2),
                sentinel_port=payload.get("sentinel_port", 26379),
                master_name=payload.get("sentinel_master_name", "mymaster")
            )
        elif topology in ["redis-cluster", "cluster"]:
            result = _provision_redis_cluster_sharded(
                db, cluster, nodes_config, ssh_config,
                redis_password, redis_maxmemory, redis_port,
                cluster_replicas=payload.get("cluster_replicas", 1)
            )
        else:
            raise ValueError(f"Unsupported Redis topology: {topology}")
        
        if result.get("success"):
            cluster.status = "ready"
            
            # Copy labels. In-place mutation of the JSON dict is not persisted.
            labels = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
            if ssh_config:
                labels["ssh_config"] = ssh_config
                print(f"📝 Stored SSH config in cluster labels for future operations")
            if redis_password:
                labels["redis_password"] = redis_password
                print(f"📝 Stored Redis password in cluster labels for future operations")

            is_sentinel = topology in ("redis-sentinel", "sentinel")
            sentinel_port = 26379
            if is_sentinel:
                try:
                    sentinel_port = int(payload.get("sentinel_port") or 26379)
                except (TypeError, ValueError):
                    sentinel_port = 26379
                try:
                    sentinel_quorum = int(payload.get("sentinel_quorum") or 2)
                except (TypeError, ValueError):
                    sentinel_quorum = 2
                master_name = payload.get("sentinel_master_name") or "mymaster"
                sentinel_hosts = []
                for node in cluster.nodes or []:
                    if not node.ip:
                        continue
                    nlabels = dict(node.labels or {})
                    nlabels["sentinel"] = True
                    nlabels["sentinel_port"] = sentinel_port
                    node.labels = nlabels
                    flag_modified(node, "labels")
                    sentinel_hosts.append({
                        "ip": node.ip,
                        "hostname": node.hostname or node.ip,
                        "port": sentinel_port,
                        "master_name": master_name,
                        "quorum": sentinel_quorum,
                    })
                labels["sentinel_hosts"] = sentinel_hosts
                labels["sentinel_port"] = sentinel_port
                labels["sentinel_master_name"] = master_name
                labels["sentinel_quorum"] = sentinel_quorum

            cluster.labels = labels
            flag_modified(cluster, "labels")
            
            job.status = "succeeded"
            
            # Set cluster endpoints with the same normalized Redis port
            master_nodes = [n for n in (cluster.nodes or []) if n.role == "primary"]
            replica_nodes = [n for n in (cluster.nodes or []) if n.role == "replica"]
            
            if master_nodes and master_nodes[0].ip:
                read_write_endpoint = f"{master_nodes[0].ip}:{redis_port}"
                
                if replica_nodes:
                    if len(replica_nodes) > 1:
                        read_only_endpoints = [f"{n.ip}:{redis_port}" for n in replica_nodes if n.ip]
                    else:
                        read_only_endpoints = f"{replica_nodes[0].ip}:{redis_port}" if replica_nodes[0].ip else None
                else:
                    read_only_endpoints = read_write_endpoint
                
                endpoints = {
                    "read_write": read_write_endpoint,
                    "read_only": read_only_endpoints,
                }
                if is_sentinel:
                    endpoints["sentinel"] = f"{master_nodes[0].ip}:{sentinel_port}"
                cluster.endpoints = endpoints
                flag_modified(cluster, "endpoints")
                print(f"📝 Cluster endpoints set: read_write={read_write_endpoint}, read_only={read_only_endpoints}")
            
            # Update Prometheus service discovery for redis_exporter and node_exporter
            try:
                prom_sd_dir = default_prom_sd_dir()
                prom_sd = PromSDSync(base_dir=prom_sd_dir)
                
                # redis_exporter runs on port 9121 (default)
                redis_exporter_port = payload.get("redis_exporter_port", 9121)
                
                # Get all Redis nodes
                redis_nodes = cluster.nodes or []
                redis_exporter_targets = []
                node_exporter_targets = []
                
                for node in redis_nodes:
                    if node.ip:
                        redis_exporter_target = f"{node.ip}:{redis_exporter_port}"
                        redis_exporter_targets.append(redis_exporter_target)
                        # node_exporter runs on port 9100 (mandatory for all nodes)
                        node_exporter_target = f"{node.ip}:9100"
                        node_exporter_targets.append(node_exporter_target)
                
                if redis_exporter_targets:
                    # Write redis_exporter targets to Prometheus service discovery
                    # File name pattern: cluster_{cluster_id}_redis_targets.yml (matches prometheus.yml pattern)
                    prom_sd.write_targets(
                        job_name=f"cluster_{cluster.id}_redis",
                        targets=redis_exporter_targets,
                        labels={
                            "cluster_id": str(cluster.id),
                            "cluster_name": cluster.name or str(cluster.id),
                            "exporter": "redis_exporter",
                            "engine": cluster.engine or "redis",
                        },
                    )
                    print(f"📊 Added {len(redis_exporter_targets)} redis_exporter target(s) to Prometheus service discovery")
                    print(f"   Targets: {', '.join(redis_exporter_targets)}")
                else:
                    print(f"⚠️  No nodes found for redis_exporter service discovery")
                
                if node_exporter_targets:
                    # Write node_exporter targets to Prometheus service discovery
                    # Use refresh_cluster_targets to ensure proper integration with existing logic
                    try:
                        from ..scripts.refresh_prom_sd import refresh_cluster_targets
                        result = refresh_cluster_targets(db, cluster, prom_sd_dir)
                        if result.get("updated"):
                            print(f"📊 Updated Prometheus service discovery (including node_exporter for Redis nodes)")
                        else:
                            # Fallback: write node_exporter targets manually
                            node_exporter_target_labels = {}
                            for target in node_exporter_targets:
                                ip = target.split(':')[0]
                                node = next((n for n in redis_nodes if n.ip == ip), None)
                                role = (node.role or "unknown").lower() if node else "unknown"
                                node_exporter_target_labels[target] = {
                                    "cluster_id": str(cluster.id),
                                    "cluster_name": cluster.name or str(cluster.id),
                                    "exporter": "node_exporter",
                                    "node_ip": ip,
                                    "node_role": role,
                                    "engine": cluster.engine or "redis",
                                }
                            
                            prom_sd.write_targets(
                                job_name=f"cluster_{cluster.id}_node_exporter",
                                targets=node_exporter_targets,
                                labels={
                                    "cluster_id": str(cluster.id),
                                    "cluster_name": cluster.name or str(cluster.id),
                                },
                                target_labels=node_exporter_target_labels,
                            )
                            print(f"📊 Added {len(node_exporter_targets)} node_exporter target(s) for Redis nodes")
                            print(f"   Targets: {', '.join(node_exporter_targets)}")
                    except Exception as refresh_error:
                        print(f"⚠️  Failed to use refresh_cluster_targets, using manual method: {refresh_error}")
                        # Fallback: write node_exporter targets manually
                        node_exporter_target_labels = {}
                        for target in node_exporter_targets:
                            ip = target.split(':')[0]
                            node = next((n for n in redis_nodes if n.ip == ip), None)
                            role = (node.role or "unknown").lower() if node else "unknown"
                            node_exporter_target_labels[target] = {
                                "cluster_id": str(cluster.id),
                                "cluster_name": cluster.name or str(cluster.id),
                                "exporter": "node_exporter",
                                "node_ip": ip,
                                "node_role": role,
                                "engine": cluster.engine or "redis",
                            }
                        
                        prom_sd.write_targets(
                            job_name=f"cluster_{cluster.id}_node_exporter",
                            targets=node_exporter_targets,
                            labels={
                                "cluster_id": str(cluster.id),
                                "cluster_name": cluster.name or str(cluster.id),
                            },
                            target_labels=node_exporter_target_labels,
                        )
                        print(f"📊 Added {len(node_exporter_targets)} node_exporter target(s) for Redis nodes (manual)")
                        print(f"   Targets: {', '.join(node_exporter_targets)}")
                else:
                    print(f"⚠️  No nodes found for node_exporter service discovery")
            except Exception as e:
                print(f"⚠️  Failed to update Prometheus service discovery: {e}")
                import traceback
                traceback.print_exc()
            
            print(f"\n✅ Redis cluster provisioning completed successfully!")
        else:
            cluster.status = "error"
            job.status = "failed"
            job.error_message = result.get("error", "Unknown error")
            print(f"\n❌ Redis cluster provisioning failed: {job.error_message}")
        
        job.completed_at = datetime.utcnow()
        db.commit()
        
        return job.status
        
    except Exception as e:
        logger.error(f"Redis provisioning failed: {e}", exc_info=True)
        if job:
            job.status = "failed"
            job.error_message = str(e)
            job.completed_at = datetime.utcnow()
        if cluster:
            cluster.status = "error"
        db.commit()
        raise
    finally:
        db.close()


def _provision_redis_replica(
    db: Session,
    cluster: Cluster,
    nodes_config: List[Dict],
    ssh_config: Dict,
    redis_password: str,
    redis_maxmemory: str,
    redis_port: int
) -> Dict[str, Any]:
    """Provision Redis with Master-Slave replication."""
    print(f"\n📦 Setting up Redis Replica (Master-Slave)")
    print(f"   Nodes: {len(nodes_config)}")
    sys.stdout.flush()
    
    # First node is master, rest are replicas
    master_node = nodes_config[0]
    replica_nodes = nodes_config[1:] if len(nodes_config) > 1 else []
    
    # Create node records
    all_nodes = []
    
    # Create master node record
    master_db_node = Node(
        id=str(uuid4()),
        cluster_id=cluster.id,
        hostname=master_node.get("hostname", master_node.get("ip")),
        ip=master_node.get("ip"),
        role="primary",
        state="provisioning",
        labels={"redis_port": redis_port},
    )
    db.add(master_db_node)
    all_nodes.append(master_node.get("ip"))
    
    # Create replica node records
    for idx, replica in enumerate(replica_nodes):
        replica_db_node = Node(
            id=str(uuid4()),
            cluster_id=cluster.id,
            hostname=replica.get("hostname", replica.get("ip")),
            ip=replica.get("ip"),
            role="replica",
            state="provisioning",
            labels={"redis_port": redis_port},
        )
        db.add(replica_db_node)
        all_nodes.append(replica.get("ip"))
    
    db.commit()
    
    # Prepare Ansible variables
    base_vars = {
        "redis_port": redis_port,
        "redis_password": redis_password,
        "redis_maxmemory": redis_maxmemory,
        "redis_bind": "0.0.0.0",
        "redis_version": cluster.version,
        "ssh_config": ssh_config,
    }
    
    # Configure master first
    print(f"\n🔧 Configuring Redis Master: {master_node.get('ip')}")
    sys.stdout.flush()
    
    master_vars = {
        **base_vars,
        "redis_role": "master",
    }
    
    runner = AnsibleRunner(inventory=[master_node.get("ip")])
    result = runner.configure(roles=["redis_replica"], vars=master_vars)
    
    if not result.get("configured"):
        return {"success": False, "error": f"Failed to configure master: {result.get('error')}"}
    
    # Update master node status
    master_db_node.state = "running"
    db.commit()
    
    # Configure replicas
    for replica in replica_nodes:
        print(f"\n🔧 Configuring Redis Replica: {replica.get('ip')}")
        sys.stdout.flush()
        
        replica_vars = {
            **base_vars,
            "redis_role": "replica",
            "redis_master_host": master_node.get("ip"),
            "redis_master_port": redis_port,
        }
        
        runner = AnsibleRunner(inventory=[replica.get("ip")])
        result = runner.configure(roles=["redis_replica"], vars=replica_vars)
        
        if not result.get("configured"):
            return {"success": False, "error": f"Failed to configure replica {replica.get('ip')}: {result.get('error')}"}
        
        # Update replica node status
        replica_node_db = db.query(Node).filter(
            Node.cluster_id == cluster.id,
            Node.ip == replica.get("ip")
        ).first()
        if replica_node_db:
            replica_node_db.state = "running"
        db.commit()
    
    return {"success": True}


def _provision_redis_sentinel(
    db: Session,
    cluster: Cluster,
    nodes_config: List[Dict],
    ssh_config: Dict,
    redis_password: str,
    redis_maxmemory: str,
    redis_port: int,
    sentinel_quorum: int,
    sentinel_port: int,
    master_name: str
) -> Dict[str, Any]:
    """Provision Redis with Sentinel for high availability."""
    print(f"\n📦 Setting up Redis Sentinel (High Availability)")
    print(f"   Nodes: {len(nodes_config)}")
    print(f"   Sentinel Quorum: {sentinel_quorum}")
    print(f"   Master Name: {master_name}")
    sys.stdout.flush()
    
    # First node is master, rest are replicas (all run Sentinel)
    master_node = nodes_config[0]
    replica_nodes = nodes_config[1:] if len(nodes_config) > 1 else []
    
    # Create node records
    all_nodes_ips = []
    
    # Create master node record
    master_db_node = Node(
        id=str(uuid4()),
        cluster_id=cluster.id,
        hostname=master_node.get("hostname", master_node.get("ip")),
        ip=master_node.get("ip"),
        role="primary",
        state="provisioning",
        labels={"redis_port": redis_port, "sentinel": True, "sentinel_port": sentinel_port},
    )
    db.add(master_db_node)
    all_nodes_ips.append(master_node.get("ip"))
    
    # Create replica node records
    for replica in replica_nodes:
        replica_db_node = Node(
            id=str(uuid4()),
            cluster_id=cluster.id,
            hostname=replica.get("hostname", replica.get("ip")),
            ip=replica.get("ip"),
            role="replica",
            state="provisioning",
            labels={"redis_port": redis_port, "sentinel": True, "sentinel_port": sentinel_port},
        )
        db.add(replica_db_node)
        all_nodes_ips.append(replica.get("ip"))
    
    db.commit()
    
    # Base variables
    base_vars = {
        "redis_port": redis_port,
        "redis_password": redis_password,
        "redis_maxmemory": redis_maxmemory,
        "redis_bind": "0.0.0.0",
        "redis_version": cluster.version,
        "redis_sentinel_port": sentinel_port,
        "redis_sentinel_quorum": sentinel_quorum,
        "redis_sentinel_master_name": master_name,
        "redis_master_host": master_node.get("ip"),
        "redis_master_port": redis_port,
        "ssh_config": ssh_config,
    }
    
    # Configure master first
    print(f"\n🔧 Configuring Redis Master + Sentinel: {master_node.get('ip')}")
    sys.stdout.flush()
    
    master_vars = {
        **base_vars,
        "redis_role": "master",
    }
    
    runner = AnsibleRunner(inventory=[master_node.get("ip")])
    result = runner.configure(roles=["redis_sentinel"], vars=master_vars)
    
    if not result.get("configured"):
        return {"success": False, "error": f"Failed to configure master: {result.get('error')}"}
    
    master_db_node.state = "running"
    db.commit()
    
    # Configure replicas with Sentinel
    for replica in replica_nodes:
        print(f"\n🔧 Configuring Redis Replica + Sentinel: {replica.get('ip')}")
        sys.stdout.flush()
        
        replica_vars = {
            **base_vars,
            "redis_role": "replica",
        }
        
        runner = AnsibleRunner(inventory=[replica.get("ip")])
        result = runner.configure(roles=["redis_sentinel"], vars=replica_vars)
        
        if not result.get("configured"):
            return {"success": False, "error": f"Failed to configure replica {replica.get('ip')}: {result.get('error')}"}
        
        replica_node_db = db.query(Node).filter(
            Node.cluster_id == cluster.id,
            Node.ip == replica.get("ip")
        ).first()
        if replica_node_db:
            replica_node_db.state = "running"
        db.commit()
    
    return {"success": True}


def _provision_redis_cluster_sharded(
    db: Session,
    cluster: Cluster,
    nodes_config: List[Dict],
    ssh_config: Dict,
    redis_password: str,
    redis_maxmemory: str,
    redis_port: int,
    cluster_replicas: int
) -> Dict[str, Any]:
    """Provision Redis Cluster (sharded) with automatic slot distribution."""
    print(f"\n📦 Setting up Redis Cluster (Sharded)")
    print(f"   Nodes: {len(nodes_config)}")
    print(f"   Replicas per Master: {cluster_replicas}")
    sys.stdout.flush()
    
    # Minimum 3 master nodes for Redis Cluster
    if len(nodes_config) < 3:
        return {"success": False, "error": "Redis Cluster requires at least 3 nodes"}
    
    # Create node records
    cluster_nodes = []
    for idx, node in enumerate(nodes_config):
        node_db = Node(
            id=str(uuid4()),
            cluster_id=cluster.id,
            hostname=node.get("hostname", node.get("ip")),
            ip=node.get("ip"),
            role="cluster_node",
            state="provisioning",
            labels={"redis_port": redis_port},
        )
        db.add(node_db)
        cluster_nodes.append({
            "host": node.get("ip"),
            "port": redis_port
        })
    
    db.commit()
    
    # Base variables
    base_vars = {
        "redis_port": redis_port,
        "redis_password": redis_password,
        "redis_maxmemory": redis_maxmemory,
        "redis_bind": "0.0.0.0",
        "redis_version": cluster.version,
        "redis_cluster_enabled": True,
        "redis_cluster_node_timeout": 5000,
        "redis_cluster_nodes": cluster_nodes,
        "redis_cluster_replicas": cluster_replicas,
        "ssh_config": ssh_config,
    }
    
    # Configure all nodes first (without cluster init)
    all_ips = [n.get("ip") for n in nodes_config]
    
    for idx, node in enumerate(nodes_config):
        print(f"\n🔧 Configuring Redis Cluster Node {idx+1}/{len(nodes_config)}: {node.get('ip')}")
        sys.stdout.flush()
        
        node_vars = {
            **base_vars,
            "redis_announce_ip": node.get("ip"),
            "redis_cluster_init": False,  # Don't init yet
        }
        
        runner = AnsibleRunner(inventory=[node.get("ip")])
        result = runner.configure(roles=["redis_cluster"], vars=node_vars)
        
        if not result.get("configured"):
            return {"success": False, "error": f"Failed to configure node {node.get('ip')}: {result.get('error')}"}
        
        node_db = db.query(Node).filter(
            Node.cluster_id == cluster.id,
            Node.ip == node.get("ip")
        ).first()
        if node_db:
            node_db.state = "running"
        db.commit()
    
    # Initialize cluster from first node
    print(f"\n🔧 Initializing Redis Cluster from {nodes_config[0].get('ip')}")
    sys.stdout.flush()
    
    init_vars = {
        **base_vars,
        "redis_announce_ip": nodes_config[0].get("ip"),
        "redis_cluster_init": True,
    }
    
    runner = AnsibleRunner(inventory=[nodes_config[0].get("ip")])
    result = runner.configure(roles=["redis_cluster"], vars=init_vars)
    
    if not result.get("configured"):
        print(f"⚠️ Cluster initialization may need manual intervention: {result.get('error')}")
    
    return {"success": True}


