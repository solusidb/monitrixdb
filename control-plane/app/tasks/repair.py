from datetime import datetime
from sqlalchemy.orm import Session
import os
import sys
import io

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..tasks.provision import LogCapture, TeeOutput


@celery_app.task(name="tasks.repair.repair_cluster")
def repair_cluster(job_id: str) -> str:
    """Repair an existing cluster - fix configuration issues without reinstalling"""
    db: Session = SessionLocal()
    
    try:
        job = db.query(Job).filter(Job.id == job_id).one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found in database")
        
        if job.status not in ["queued", "running"]:
            raise ValueError(f"Job {job_id} is not in a valid state for repair (status: {job.status})")
        
        cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {job.cluster_id} not found")
        
        job.status = "running"
        job.started_at = datetime.utcnow()
        db.commit()
        
        log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"))
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"job_{job_id}.log")
        
        log_capture = LogCapture(log_file_path=log_file_path)
        
        with log_capture:
            print(f"\n🔧 Starting cluster repair for: {cluster.name}")
            print(f"   Cluster ID: {cluster.id}")
            print(f"   Engine: {cluster.engine}")
            print(f"   Version: {cluster.version}")
            print(f"   Current status: {cluster.status}")
            
            payload = job.payload if isinstance(job.payload, dict) else {}
            
            primary_nodes = payload.get("primary_nodes", [])
            replica_nodes = payload.get("replica_nodes", [])
            
            if not primary_nodes:
                nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
                primary_nodes = [node.ip or node.hostname for node in nodes if node.role == "primary" or node.role is None]
                replica_nodes = [node.ip or node.hostname for node in nodes if node.role == "replica"]
            
            if not primary_nodes:
                raise ValueError("No primary nodes found. Cannot proceed with repair.")
            
            all_nodes = primary_nodes + replica_nodes
            print(f"\n📦 Nodes for repair:")
            print(f"   Primary nodes: {primary_nodes}")
            print(f"   Replica nodes: {replica_nodes}")
            
            ssh_config = payload.get("ssh_config", {})
            if not ssh_config:
                raise ValueError("SSH configuration required for repair")
            
            print(f"\n🔑 SSH User: {ssh_config.get('user', 'N/A')}")
            
            node_config = payload.get("node_config", {})
            if not node_config:
                endpoints = cluster.endpoints if hasattr(cluster, 'endpoints') and cluster.endpoints else {}
                read_write = endpoints.get("read_write", "")
                if ":" in read_write:
                    host, port = read_write.rsplit(":", 1)
                    node_config = {
                        "server_port": int(port),
                        "db_user": "postgres",
                        "db_password": "postgres",
                    }
                else:
                    node_config = {
                        "server_port": 5432,
                        "db_user": "postgres",
                        "db_password": "postgres",
                    }
            
            print(f"\n🗄️  Node Config: port={node_config.get('server_port', 5432)}")
            
            postgres_password = node_config.get('db_password', 'postgres')
            replication_password = node_config.get('replication_password', postgres_password)
            
            etcd_hosts = payload.get('etcd_hosts', [{"ip": node} for node in primary_nodes])
            
            # Extract port from node_config for postgresql_port variable
            postgresql_port = node_config.get('server_port', 5432)

            extensions = payload.get("extensions") or []
            if not isinstance(extensions, list):
                extensions = [extensions]
            if "pg_stat_statements" not in extensions:
                extensions.append("pg_stat_statements")
            
            ansible_vars = {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name,
                "engine": cluster.engine,
                "version": cluster.version,
                "topology": payload.get("topology", cluster.topology or "single"),
                "primary_nodes": primary_nodes,
                "replica_nodes": replica_nodes,
                "node_config": node_config,
                "postgresql_port": postgresql_port,  # Add this for Ansible tasks
                "postgres_password": postgres_password,
                "replication_password": replication_password,
                "etcd_hosts": etcd_hosts,
                "extensions": extensions,
                "install_software": False,
                "repair_mode": True,
                "ssh_config": ssh_config,
            }
            
            from ..services.topology import (
                normalize_topology,
                is_pg_standalone,
                is_postgres_engine,
                postgres_ansible_role,
                apply_postgres_mode_labels,
            )
            from sqlalchemy.orm.attributes import flag_modified

            # Prefer cluster topology/labels over payload; never default Postgres to Patroni HA.
            topology_norm = normalize_topology(
                payload.get("topology")
                or getattr(cluster, "topology", None)
                or "single"
            )
            use_standalone = is_pg_standalone(
                engine=cluster.engine,
                topology=topology_norm,
                labels=cluster.labels,
            )
            if is_postgres_engine(cluster.engine):
                engine_role = postgres_ansible_role(
                    engine=cluster.engine,
                    topology=topology_norm,
                    labels=cluster.labels,
                )
            else:
                eng = (cluster.engine or "").lower()
                labels = cluster.labels if isinstance(cluster.labels, dict) else {}
                ansible_role_label = str(labels.get("ansible_role") or "").strip()
                if ansible_role_label in (
                    "mysql_galera",
                    "mysql_orchestrator_proxysql",
                    "mysql_replication",
                    "elasticsearch",
                    "mongodb_shard",
                    "mongodb_replicaset",
                ):
                    engine_role = ansible_role_label
                elif topology_norm in ("galera", "ha", "multi-master", "wsrep") and eng in (
                    "mysql",
                    "mariadb",
                    "percona",
                ):
                    engine_role = "mysql_galera"
                elif topology_norm in (
                    "orchestrator",
                    "proxysql",
                    "orchestrator-proxysql",
                    "mysql-orchestrator",
                ) and eng in ("mysql", "mariadb", "percona"):
                    engine_role = "mysql_orchestrator_proxysql"
                elif eng in ("mysql", "mariadb", "percona"):
                    engine_role = "mysql_replication"
                elif eng in ("elasticsearch", "opensearch"):
                    engine_role = "elasticsearch"
                elif eng in ("mongodb", "percona-mongodb"):
                    if topology_norm in ("mongodb-shard", "shard", "sharded"):
                        engine_role = "mongodb_shard"
                    else:
                        engine_role = "mongodb_replicaset"
                else:
                    engine_role = {
                        "redis": "redis_sentinel",
                        "valkey": "redis_sentinel",
                    }.get(eng, f"{eng}_patroni")

            if is_postgres_engine(cluster.engine):
                mode = "standalone" if use_standalone else (
                    "pgedge" if engine_role == "postgresql_pgedge" else "patroni"
                )
                cluster.labels = apply_postgres_mode_labels(cluster.labels, mode=mode)
                flag_modified(cluster, "labels")
                ansible_vars["topology"] = topology_norm
                if use_standalone:
                    ansible_vars["prometheus_exporter_install_postgres"] = True
                    ansible_vars["postgresql_listen_addresses"] = "0.0.0.0"
                    ansible_vars.pop("etcd_hosts", None)
            
            print(f"\n🔧 Repair mode: Configuration fixes only (no reinstallation)")
            print(f"   Engine role: {engine_role}")
            print(f"   use_standalone: {use_standalone}")
            
            roles_to_run = []
            if engine_role:
                roles_to_run.append(engine_role)
            if is_postgres_engine(cluster.engine) and use_standalone:
                roles_to_run.append("prometheus_exporters")
            if not roles_to_run:
                raise RuntimeError(f"No repair role resolved for engine={cluster.engine} topology={topology_norm}")
            
            ans = AnsibleRunner(inventory=all_nodes)
            result = ans.configure(
                roles=roles_to_run,
                vars=ansible_vars,
            )
            
            if not result.get("configured", False):
                error_msg = result.get("error", "Repair configuration failed")
                print(f"\n❌ Repair configuration failed: {error_msg}")
                job.status = "failed"
                job.error_message = error_msg
                job.completed_at = datetime.utcnow()
                db.commit()
                return job.id
            
            print(f"\n✅ Repair configuration completed successfully")
            
            # Always update cluster endpoints with correct values (replace empty or missing)
            current_read_write = cluster.endpoints.get("read_write", "") if cluster.endpoints else ""
            if not cluster.endpoints or not current_read_write or current_read_write.strip() == "":
                cluster.endpoints = {
                    "read_write": f"{primary_nodes[0]}:{node_config.get('server_port', 5432)}",
                    "read_only": (
                        [f"{node}:{node_config.get('server_port', 5432)}" for node in replica_nodes] 
                        if replica_nodes and len(replica_nodes) > 1 
                        else (f"{replica_nodes[0]}:{node_config.get('server_port', 5432)}" if replica_nodes else f"{primary_nodes[0]}:{node_config.get('server_port', 5432)}")
                    ),
                }
                db.commit()
                print(f"✅ Cluster endpoints updated: {cluster.endpoints}")
            else:
                print(f"ℹ️  Cluster endpoints already set: {cluster.endpoints}")
            
            cluster.status = "ready"
            
            job.status = "succeeded"
            job.completed_at = datetime.utcnow()
            job.logs_uri = f"/api/tasks/{job_id}/logs"
            
            db.commit()
            print(f"\n✅✅✅ REPAIR_CLUSTER TASK COMPLETED SUCCESSFULLY ✅✅✅")
            return job.id
            
    except Exception as e:
        db.rollback()
        error_msg = f"Repair failed: {str(e)}"
        print(f"\n❌❌❌ REPAIR_CLUSTER TASK FAILED ❌❌❌")
        print(f"   Error: {error_msg}")
        import traceback
        traceback.print_exc()
        
        if 'job' in locals():
            job.status = "failed"
            job.error_message = error_msg
            job.completed_at = datetime.utcnow()
            db.commit()
        
        raise
    finally:
        db.close()

