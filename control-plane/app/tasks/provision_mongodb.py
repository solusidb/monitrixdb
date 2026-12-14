"""
Celery tasks for MongoDB replica set and sharded cluster provisioning.
Supports: mongodb-replicaset, mongodb-shard (mongodb and percona-mongodb).
"""
import logging
import os
import sys
from datetime import datetime
from typing import Dict, Any, List
from uuid import uuid4

from sqlalchemy.orm import Session

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..services.prom_sd import PromSDSync, default_prom_sd_dir

logger = logging.getLogger(__name__)


def _normalize_nodes(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Convert payload nodes to list of {ip, role}. Accepts dict(primary/replica) or list."""
    nodes_raw = payload.get("nodes")
    if not nodes_raw:
        return []
    if isinstance(nodes_raw, list):
        out = []
        for n in nodes_raw:
            ip = n.get("ip") or n.get("host") or (n if isinstance(n, str) else None)
            if not ip:
                continue
            role = (n.get("role") or "primary").lower()
            if role not in ("primary", "replica", "secondary"):
                role = "replica" if out else "primary"
            out.append({"ip": ip.strip(), "role": role})
        return out
    if isinstance(nodes_raw, dict):
        primary = nodes_raw.get("primary") or []
        replica = nodes_raw.get("replica") or []
        if isinstance(primary, str):
            primary = [primary]
        if isinstance(replica, str):
            replica = [replica]
        out = [{"ip": (p.strip() if isinstance(p, str) else p.get("ip") or p.get("host")), "role": "primary"} for p in primary if p]
        out += [{"ip": (r.strip() if isinstance(r, str) else r.get("ip") or r.get("host")), "role": "replica"} for r in replica if r]
        return out
    return []


@celery_app.task(name="tasks.provision_mongodb.provision_mongodb_replicaset")
def provision_mongodb_replicaset(job_id: str) -> str:
    """
    Provision a MongoDB replica set.
    First node = primary, rest = secondaries. Replica set is initialized on the primary.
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
        print("🚀 MONGODB REPLICA SET PROVISIONING STARTED")
        print(f"{'='*80}")
        print(f"Job ID: {job_id}")
        sys.stdout.flush()

        cluster_id = job.cluster_id
        if cluster_id:
            cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()

        if not cluster:
            cluster = Cluster(
                id=str(uuid4()),
                project_id=payload.get("project_id"),
                name=payload.get("name") or payload.get("cluster_name") or f"mongodb-{datetime.now().strftime('%Y%m%d%H%M%S')}",
                engine=payload.get("engine", "mongodb"),
                version=payload.get("version", "7.0"),
                topology=payload.get("topology", "mongodb-replicaset"),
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

        print(f"\n📋 Cluster: {cluster.name} | Engine: {cluster.engine} | Version: {cluster.version}")
        sys.stdout.flush()

        nodes_config = _normalize_nodes(payload)
        if not nodes_config:
            raise ValueError("No nodes specified for MongoDB replica set")

        # First node = primary, rest = replica
        primary_node = nodes_config[0]
        replica_nodes = nodes_config[1:]

        ssh_config = payload.get("ssh_config", {})
        mongo_port = int(payload.get("mongo_port") or payload.get("node_config", {}).get("server_port") or 27017)
        repl_set_name = str(payload.get("mongo_repl_set_name") or "rs0").strip() or "rs0"
        node_config = payload.get("node_config") or {}
        # MongoDB repo and GPG use full version (e.g. 7.0), not major-only (7)
        _v = (cluster.version or "7.0").strip()
        mongodb_version = _v if "." in _v else f"{_v}.0"

        # Build members list for rs.initiate: "ip:port"
        all_ips = [primary_node["ip"]] + [n["ip"] for n in replica_nodes]
        members_list = [f"{ip}:{mongo_port}" for ip in all_ips]

        # Create Node records
        primary_db_node = Node(
            id=str(uuid4()),
            cluster_id=cluster.id,
            hostname=primary_node.get("hostname", primary_node["ip"]),
            ip=primary_node["ip"],
            role="primary",
            state="provisioning",
            labels={"mongodb_port": mongo_port, "repl_set_name": repl_set_name},
        )
        db.add(primary_db_node)
        for n in replica_nodes:
            replica_db_node = Node(
                id=str(uuid4()),
                cluster_id=cluster.id,
                hostname=n.get("hostname", n["ip"]),
                ip=n["ip"],
                role="replica",
                state="provisioning",
                labels={"mongodb_port": mongo_port, "repl_set_name": repl_set_name},
            )
            db.add(replica_db_node)
        db.commit()

        base_vars = {
            "mongodb_version": mongodb_version,
            "mongodb_port": mongo_port,
            "mongodb_repl_set_name": repl_set_name,
            "mongodb_replicaset_members": members_list,
            "ssh_config": ssh_config,
            "prometheus_exporter_install_node": True,
            "mongodb_exporter_install": True,
        }

        # Step 1: Install and configure mongod on all nodes (no init)
        all_inventory = [primary_node["ip"]] + [n["ip"] for n in replica_nodes]
        print(f"\n🔧 Configuring MongoDB on all nodes: {all_inventory}")
        sys.stdout.flush()

        runner = AnsibleRunner(inventory=all_inventory)
        result = runner.configure(
            roles=["mongodb_replicaset"],
            vars={**base_vars, "mongodb_replicaset_do_init": False},
        )
        if not result.get("configured"):
            job.status = "failed"
            job.error_message = result.get("error", "MongoDB install/configure failed")
            job.completed_at = datetime.utcnow()
            cluster.status = "failed"
            db.commit()
            return job.id

        for node in (cluster.nodes or []):
            if node.state == "provisioning":
                node.state = "running"
        db.commit()

        # Step 2: Initialize replica set on primary only
        print(f"\n🔧 Initializing replica set on primary {primary_node['ip']}")
        sys.stdout.flush()

        runner_primary = AnsibleRunner(inventory=[primary_node["ip"]])
        result_init = runner_primary.configure(
            roles=["mongodb_replicaset"],
            vars={
                **base_vars,
                "mongodb_replicaset_do_init": True,
                "mongodb_replicaset_members": members_list,
            },
        )
        if not result_init.get("configured"):
            job.status = "failed"
            job.error_message = result_init.get("error", "Replica set init failed")
            job.completed_at = datetime.utcnow()
            cluster.status = "failed"
            db.commit()
            return job.id

        cluster.status = "ready"
        job.status = "succeeded"

        # Endpoints: primary for read_write; connection string for replica set
        primary_ip = primary_node["ip"]
        cluster.endpoints = {
            "read_write": f"{primary_ip}:{mongo_port}",
            "read_only": f"{primary_ip}:{mongo_port}",  # apps use replicaSet for read preference
            "connection_string": f"mongodb://{','.join(members_list)}/?replicaSet={repl_set_name}",
        }

        # Store SSH and optional auth in labels
        labels = dict(cluster.labels or {})
        if ssh_config:
            labels["ssh_config"] = ssh_config
        if node_config.get("db_password"):
            labels["mongodb_password"] = node_config["db_password"]
        cluster.labels = labels
        db.commit()

        # Prometheus: node_exporter targets
        try:
            prom_sd_dir = default_prom_sd_dir()
            prom_sd = PromSDSync(base_dir=prom_sd_dir)
            node_exporter_targets = [f"{n.ip}:9100" for n in (cluster.nodes or []) if n.ip]
            if node_exporter_targets:
                prom_sd.write_targets(
                    job_name=f"cluster_{cluster.id}_mongodb",
                    targets=node_exporter_targets,
                    labels={"cluster_id": str(cluster.id), "cluster_name": cluster.name or str(cluster.id)},
                )
        except Exception as e:
            print(f"⚠️ Prometheus SD update failed: {e}")

        job.completed_at = datetime.utcnow()
        db.commit()
        print("\n✅ MongoDB replica set provisioning completed successfully!")
        return job.id

    except Exception as e:
        logger.exception("MongoDB replica set provisioning failed")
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


@celery_app.task(name="tasks.provision_mongodb.provision_mongodb_shard")
def provision_mongodb_shard(job_id: str) -> str:
    """
    Provision a compact MongoDB sharded cluster.
    Layout (3+ nodes):
      - first 3 nodes: configsvr (:27019) + shardsvr (:27018)
      - first 1–2 nodes: mongos (:27017)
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
        print(f"\n{'='*80}\n🚀 MONGODB SHARD PROVISIONING\n{'='*80}\nJob: {job_id}")
        sys.stdout.flush()

        cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).first() if job.cluster_id else None
        if not cluster:
            cluster = Cluster(
                id=str(uuid4()),
                project_id=payload.get("project_id"),
                name=payload.get("name") or f"mongodb-shard-{datetime.now().strftime('%Y%m%d%H%M%S')}",
                engine=payload.get("engine", "mongodb"),
                version=payload.get("version", "7.0"),
                topology="mongodb-shard",
                environment=payload.get("environment", "production"),
                status="provisioning",
                labels=payload.get("labels") or {},
            )
            db.add(cluster)
            db.commit()
            job.cluster_id = cluster.id
            db.commit()
        else:
            cluster.status = "provisioning"
            db.commit()

        nodes_config = _normalize_nodes(payload)
        if len(nodes_config) < 3:
            raise ValueError("MongoDB shard requires at least 3 nodes (config + shard replica set)")

        ssh_config = payload.get("ssh_config") or {}
        node_config = payload.get("node_config") or {}
        _v = (cluster.version or "7.0").strip()
        mongodb_version = _v if "." in _v else f"{_v}.0"

        config_port = int(payload.get("mongo_config_port") or 27019)
        shard_port = int(payload.get("mongo_shard_port") or 27018)
        mongos_port = int(payload.get("mongo_port") or payload.get("mongo_mongos_port") or 27017)

        core = nodes_config[:3]
        mongos_nodes = nodes_config[: min(2, len(nodes_config))]
        core_ips = [n["ip"] for n in core]
        config_members = [f"{ip}:{config_port}" for ip in core_ips]
        shard_members = [f"{ip}:{shard_port}" for ip in core_ips]

        # Persist nodes
        for i, n in enumerate(nodes_config):
            roles = []
            if i < 3:
                roles.extend(["config", "shard"])
            if i < len(mongos_nodes):
                roles.append("mongos")
            db.add(
                Node(
                    id=str(uuid4()),
                    cluster_id=cluster.id,
                    hostname=n.get("hostname", n["ip"]),
                    ip=n["ip"],
                    role="mongos" if "mongos" in roles and i == 0 else ("primary" if i == 0 else "replica"),
                    state="provisioning",
                    labels={
                        "mongodb_roles": ",".join(roles),
                        "mongodb_mongos_port": mongos_port,
                        "mongodb_config_port": config_port,
                        "mongodb_shard_port": shard_port,
                    },
                )
            )
        db.commit()

        base_vars = {
            "mongodb_version": mongodb_version,
            "mongodb_shard_config_port": config_port,
            "mongodb_shard_shard_port": shard_port,
            "mongodb_shard_mongos_port": mongos_port,
            "mongodb_shard_config_members": config_members,
            "mongodb_shard_shard_members": shard_members,
            "mongodb_shard_mongos_hosts": [n["ip"] for n in mongos_nodes],
            "ssh_config": ssh_config,
            "prometheus_exporter_install_node": True,
        }

        # Phase 1: install config+shard on core 3 (no init, no mongos yet)
        print(f"\n🔧 Phase 1: config+shard on {core_ips}")
        sys.stdout.flush()
        r1 = AnsibleRunner(inventory=core_ips).configure(
            roles=["mongodb_shard"],
            vars={
                **base_vars,
                "mongodb_shard_run_config": True,
                "mongodb_shard_run_shard": True,
                "mongodb_shard_run_mongos": False,
            },
        )
        if not r1.get("configured"):
            raise RuntimeError(r1.get("error") or "MongoDB shard phase1 failed")

        # Phase 2: init CSRS + shard RS on first core node
        print(f"\n🔧 Phase 2: init CSRS + shard RS on {core_ips[0]}")
        sys.stdout.flush()
        r2 = AnsibleRunner(inventory=[core_ips[0]]).configure(
            roles=["mongodb_shard"],
            vars={
                **base_vars,
                "mongodb_shard_run_config": True,
                "mongodb_shard_run_shard": True,
                "mongodb_shard_run_mongos": False,
                "mongodb_shard_do_init_config": True,
                "mongodb_shard_do_init_shard": True,
            },
        )
        if not r2.get("configured"):
            raise RuntimeError(r2.get("error") or "MongoDB shard init failed")

        # Phase 3: mongos + addShard
        mongos_ips = [n["ip"] for n in mongos_nodes]
        print(f"\n🔧 Phase 3: mongos on {mongos_ips}")
        sys.stdout.flush()
        r3 = AnsibleRunner(inventory=mongos_ips).configure(
            roles=["mongodb_shard"],
            vars={
                **base_vars,
                "mongodb_shard_run_config": False,
                "mongodb_shard_run_shard": False,
                "mongodb_shard_run_mongos": True,
                "mongodb_shard_do_add_shard": False,
            },
        )
        if not r3.get("configured"):
            raise RuntimeError(r3.get("error") or "MongoDB mongos deploy failed")

        r4 = AnsibleRunner(inventory=[mongos_ips[0]]).configure(
            roles=["mongodb_shard"],
            vars={
                **base_vars,
                "mongodb_shard_run_mongos": True,
                "mongodb_shard_do_add_shard": True,
            },
        )
        if not r4.get("configured"):
            raise RuntimeError(r4.get("error") or "MongoDB addShard failed")

        for node in cluster.nodes or []:
            if node.state == "provisioning":
                node.state = "running"

        mongos_endpoints = [f"{ip}:{mongos_port}" for ip in mongos_ips]
        cluster.endpoints = {
            "read_write": mongos_endpoints[0],
            "mongos": mongos_endpoints,
            "connection_string": f"mongodb://{','.join(mongos_endpoints)}",
            "config_servers": config_members,
            "shard0": shard_members,
        }
        labels = dict(cluster.labels or {})
        labels.update(
            {
                "ha_mode": "mongodb-shard",
                "ansible_role": "mongodb_shard",
                "mongodb_mongos_port": mongos_port,
                "ssh_config": ssh_config,
            }
        )
        if node_config.get("db_password"):
            labels["mongodb_password"] = node_config["db_password"]
        cluster.labels = labels
        cluster.status = "ready"
        job.status = "succeeded"
        job.completed_at = datetime.utcnow()
        db.commit()

        try:
            prom_sd = PromSDSync(base_dir=default_prom_sd_dir())
            targets = [f"{n.ip}:9100" for n in (cluster.nodes or []) if n.ip]
            if targets:
                prom_sd.write_targets(
                    job_name=f"cluster_{cluster.id}_mongodb_shard",
                    targets=targets,
                    labels={"cluster_id": str(cluster.id), "cluster_name": cluster.name or str(cluster.id)},
                )
        except Exception as e:
            print(f"⚠️ Prometheus SD update failed: {e}")

        print("\n✅ MongoDB shard provisioning completed")
        return job.id
    except Exception as e:
        logger.exception("MongoDB shard provisioning failed")
        if job:
            job.status = "failed"
            job.error_message = str(e)
            job.completed_at = datetime.utcnow()
        if cluster:
            cluster.status = "failed"
        db.commit()
        raise
    finally:
        db.close()
