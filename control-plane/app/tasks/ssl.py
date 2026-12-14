"""
Celery tasks for SSL/TLS configuration management.
Supports PostgreSQL and MySQL-family (MariaDB/Percona/Galera) via roles/apply_ssl.
"""
import logging
from datetime import datetime
from typing import Dict, Any

from sqlalchemy.orm import Session

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node, SSLCertificate, SSLConfiguration
from ..services.ansible_runner import AnsibleRunner

logger = logging.getLogger(__name__)


@celery_app.task(name="tasks.ssl.apply_ssl_config")
def apply_ssl_config(job_id: str) -> str:
    """Apply SSL configuration to cluster nodes."""
    db: Session = SessionLocal()
    job = None

    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            raise ValueError(f"Job {job_id} not found")

        job.status = "running"
        job.started_at = datetime.utcnow()
        db.commit()

        cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).first()
        if not cluster:
            raise ValueError(f"Cluster {job.cluster_id} not found")

        from ..services.engine_support import is_mysql_family, is_postgres_family

        if is_mysql_family(cluster):
            ssl_engine = "mysql"
        elif is_postgres_family(cluster):
            ssl_engine = "postgresql"
        else:
            raise ValueError(f"SSL apply is not supported for engine '{cluster.engine}'.")

        print(f"🔐 Applying SSL configuration to cluster: {cluster.name} ({ssl_engine})")

        ssl_config = db.query(SSLConfiguration).filter(
            SSLConfiguration.cluster_id == cluster.id
        ).first()

        if not ssl_config:
            raise ValueError("SSL configuration not found")

        ca_cert = None
        server_cert = None

        if ssl_config.ca_cert_id:
            ca_cert = db.query(SSLCertificate).filter(
                SSLCertificate.id == ssl_config.ca_cert_id
            ).first()

        if ssl_config.server_cert_id:
            server_cert = db.query(SSLCertificate).filter(
                SSLCertificate.id == ssl_config.server_cert_id
            ).first()

        if not ca_cert or not server_cert:
            raise ValueError("CA and server certificates are required")

        private_key_pem = None
        if server_cert.private_key_vault_path:
            try:
                from ..services.vault_client import get_vault_client

                vault = get_vault_client()
                data = vault.get_secret(server_cert.private_key_vault_path) if vault else None
                if isinstance(data, dict):
                    private_key_pem = (
                        data.get("private_key_pem")
                        or data.get("key")
                        or data.get("private_key")
                    )
            except Exception as exc:
                logger.warning("Could not load SSL private key from Vault: %s", exc)

        if not private_key_pem and getattr(server_cert, "private_key_pem", None):
            private_key_pem = server_cert.private_key_pem

        nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
        db_nodes = [
            n
            for n in nodes
            if (n.role or "").lower()
            in ("primary", "replica", "leader", "standby", "master", "secondary", "node")
            or not n.role
        ]
        if not db_nodes:
            db_nodes = [n for n in nodes if n.ip or n.hostname]
        if not db_nodes:
            raise ValueError("No database nodes found")

        ansible_vars = {
            "ssl_engine": ssl_engine,
            "ssl_enabled": True,
            "ssl_mode": ssl_config.ssl_mode,
            "require_client_cert": ssl_config.require_client_cert,
            "min_tls_version": ssl_config.min_tls_version,
            "cipher_suites": ssl_config.cipher_suites,
            "ca_certificate": ca_cert.certificate_pem,
            "server_certificate": server_cert.certificate_pem,
            "ssl_cert_content": server_cert.certificate_pem,
            "ssl_ca_content": ca_cert.certificate_pem,
            "ssl_key_content": private_key_pem,
        }
        if ssl_engine == "postgresql":
            ansible_vars.update(
                {
                    "ssl_key_file": "/etc/postgresql/ssl/server.key",
                    "ssl_cert_file": "/etc/postgresql/ssl/server.crt",
                    "ssl_ca_file": "/etc/postgresql/ssl/root.crt",
                }
            )
        else:
            ansible_vars.update(
                {
                    "mysql_ssl_dir": "/etc/mysql/ssl",
                    "ssl_key_file": "/etc/mysql/ssl/server-key.pem",
                    "ssl_cert_file": "/etc/mysql/ssl/server-cert.pem",
                    "ssl_ca_file": "/etc/mysql/ssl/ca.pem",
                }
            )

        inventory = []
        for node in db_nodes:
            node_ip = node.ip or node.hostname
            if node_ip:
                inventory.append(node_ip)

        print(f"📋 Target nodes: {inventory}")
        print(f"📋 SSL mode: {ssl_config.ssl_mode}")

        ssh_config = _get_ssh_config(db, cluster)
        ansible_vars["ssh_config"] = ssh_config

        runner = AnsibleRunner(inventory=inventory)
        result = runner.configure(
            roles=["apply_ssl"],
            vars=ansible_vars,
        )

        if result.get("configured"):
            job.status = "succeeded"
            labels = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
            labels["ssl_applied"] = True
            labels["ssl_engine"] = ssl_engine
            labels["ssl_mode"] = ssl_config.ssl_mode
            cluster.labels = labels
            from sqlalchemy.orm.attributes import flag_modified

            flag_modified(cluster, "labels")
            print("✅ SSL configuration applied successfully")
        else:
            job.status = "failed"
            job.error_message = result.get("error", "Unknown error")
            print(f"❌ SSL configuration failed: {job.error_message}")

        job.completed_at = datetime.utcnow()
        db.commit()

        return job.status

    except Exception as e:
        logger.error(f"SSL configuration failed: {e}", exc_info=True)
        if job:
            job.status = "failed"
            job.error_message = str(e)
            job.completed_at = datetime.utcnow()
            db.commit()
        raise
    finally:
        db.close()


def _get_ssh_config(db: Session, cluster: Cluster) -> Dict[str, Any]:
    """Get SSH configuration for cluster (provision or import)."""
    from sqlalchemy import desc

    if cluster.labels:
        ssh_config = cluster.labels.get("ssh_config")
        if ssh_config:
            return ssh_config

    latest_job = (
        db.query(Job)
        .filter(
            Job.cluster_id == cluster.id,
            Job.type.in_(["provision_cluster", "import_cluster"]),
        )
        .order_by(desc(Job.started_at))
        .first()
    )

    if latest_job and latest_job.payload:
        ssh_config = latest_job.payload.get("ssh_config")
        if ssh_config:
            return ssh_config

    return {"user": "root"}
