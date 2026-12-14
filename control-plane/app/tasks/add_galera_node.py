"""
Add node(s) to an existing Galera / MariaDB / Percona cluster.
Runs Ansible mysql_galera role on the new host(s) with mysql_galera_nodes = existing + new.
"""

from datetime import datetime
import os
import sys

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..tasks.provision import LogCapture


def _get_galera_vars_from_cluster(cluster: Cluster, db) -> dict:
    """Build Ansible vars for Galera from cluster labels or latest provision job."""
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    mysql_version = (cluster.version or "10.11").strip()
    mysql_vendor = (cluster.engine or "mariadb").lower()
    if mysql_vendor not in ("mariadb", "mysql", "percona"):
        mysql_vendor = "mariadb"
    mysql_root_password = (labels.get("mysql_root_password") or labels.get("mysql_password") or "root").strip()
    mysql_port = int(labels.get("mysql_port") or 3306)
    mysql_exporter_port = int(labels.get("mysql_exporter_port") or labels.get("exporter_port") or 9104)

    # From latest provision job if needed
    prov = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster.id,
            Job.type.in_(["provision_cluster", "provision_redis_cluster"]),
        )
        .order_by(Job.started_at.desc().nullslast())
        .first()
    )
    if prov and isinstance(getattr(prov, "payload", None), dict):
        p = prov.payload
        mysql_root_password = (p.get("mysql_root_password") or p.get("node_config", {}).get("mysql_root_password") or mysql_root_password)
        if isinstance(mysql_root_password, str):
            mysql_root_password = mysql_root_password.strip()
        nc = p.get("node_config") or {}
        mysql_port = int(nc.get("server_port") or nc.get("mysql_port") or mysql_port)
        mysql_exporter_port = int(nc.get("mysql_exporter_port") or nc.get("exporter_port") or mysql_exporter_port)

    try:
        from app.config import get_backend_server_ips
        backend_ips = list(get_backend_server_ips() or [])
    except Exception:
        backend_ips = []
    mysql_monitoring_backend_ip = backend_ips[0] if backend_ips else None

    return {
        "mysql_version": mysql_version,
        "mysql_vendor": mysql_vendor,
        "mysql_port": mysql_port,
        "mysql_root_password": mysql_root_password,
        "mysql_galera_cluster": True,
        "mysql_galera_cluster_name": cluster.name.replace(" ", "_").lower()[:50],
        "mysql_role": "primary",
        "mysql_install_software": True,
        "mysql_use_vendor_repos": True,
        "mysql_exporter_port": mysql_exporter_port,
        "mysql_exporter_password": labels.get("mysql_exporter_password") or "exporter_password",
        "mysql_monitoring_backend_ip": mysql_monitoring_backend_ip,
        "mysql_backend_server_ips": backend_ips,
    }


@celery_app.task(name="tasks.add_galera_node.add_galera_nodes")
def add_galera_nodes(job_id: str) -> str:
    """Add one or more nodes to an existing Galera cluster via Ansible."""
    db = SessionLocal()
    log_file_path = None
    log_capture = None

    try:
        log_dir = os.getenv("JOB_LOGS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "logs"))
        os.makedirs(log_dir, exist_ok=True)
        log_file_path = os.path.join(log_dir, f"job_{job_id}.log")
        log_capture = LogCapture(log_file_path=log_file_path)
    except Exception as e:
        try:
            os.makedirs(os.path.join(os.getcwd(), "logs", "jobs"), exist_ok=True)
            log_file_path = os.path.join(os.getcwd(), "logs", "jobs", f"job_{job_id}.log")
            with open(log_file_path, "w", encoding="utf-8") as f:
                f.write(f"Init error: {e}\n")
        except Exception:
            pass
        raise

    with log_capture:
        print("=" * 60)
        print("Add Galera node(s) task started")
        print(f"   Job ID: {job_id}")
        print("=" * 60)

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

            payload = job.payload or {}
            new_hosts = [n.get("host", "").strip() for n in payload.get("nodes", []) if (n.get("host") or n.get("ip", "")).strip()]
            existing_ips = list(payload.get("existing_ips") or [])
            ssh_config = payload.get("ssh_config") or {}

            if not new_hosts:
                raise ValueError("No new node host(s) in job payload")
            all_ips = existing_ips + new_hosts

            print(f"   Cluster: {cluster.name}")
            print(f"   Existing nodes: {existing_ips}")
            print(f"   New nodes: {new_hosts}")
            print(f"   All nodes (for wsrep): {all_ips}")

            vars_from_cluster = _get_galera_vars_from_cluster(cluster, db)
            ansible_vars = {
                **vars_from_cluster,
                "mysql_galera_nodes": all_ips,
                "ansible_user": ssh_config.get("user", "root"),
                "ansible_port": int(ssh_config.get("port") or 22),
            }
            if ssh_config.get("key_path"):
                ansible_vars["ansible_ssh_private_key_file"] = ssh_config.get("key_path")
            if ssh_config.get("password"):
                ansible_vars["ansible_ssh_pass"] = ssh_config.get("password")
            # Remove None values that might break Ansible
            ansible_vars = {k: v for k, v in ansible_vars.items() if v is not None}

            roles = ["os_baseline", "mysql_galera", "prometheus_exporters"]
            print(f"   Running roles: {roles}")
            sys.stdout.flush()

            runner = AnsibleRunner(inventory=new_hosts)
            result = runner.configure(roles=roles, vars=ansible_vars)

            if not result.get("configured", False):
                err = result.get("error", "Ansible configuration failed")
                job.status = "failed"
                job.error_message = err
                job.completed_at = datetime.utcnow()
                db.commit()
                return f"Add Galera node failed: {err}"

            # Persist new nodes in DB
            next_index = db.query(Node).filter(Node.cluster_id == cluster.id).count() + 1
            for i, host in enumerate(new_hosts):
                node = Node(
                    cluster_id=cluster.id,
                    hostname=f"galera-node{next_index + i}",
                    ip=host,
                    role="primary",
                    state="ready",
                    labels={},
                )
                db.add(node)
            db.flush()

            # Update cluster endpoints (all nodes R/W)
            default_port = int(vars_from_cluster.get("mysql_port", 3306))
            all_endpoints = ", ".join(f"{ip}:{default_port}" for ip in all_ips)
            if hasattr(cluster, "endpoints") and isinstance(cluster.endpoints, dict):
                cluster.endpoints["read_write"] = all_endpoints
                cluster.endpoints["read_only"] = all_endpoints
            else:
                cluster.endpoints = {"read_write": all_endpoints, "read_only": all_endpoints}

            job.status = "completed"
            job.completed_at = datetime.utcnow()
            db.commit()

            print("Add Galera node(s) completed successfully.")
            return f"Added {len(new_hosts)} node(s) to Galera cluster."

        except Exception as e:
            print(f"Add Galera node failed: {e}")
            job.status = "failed"
            job.completed_at = datetime.utcnow()
            job.error_message = str(e)
            db.commit()
            raise
        finally:
            db.close()
