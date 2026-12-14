"""
Celery tasks for Point-in-Time Recovery (PITR) management.
"""
import logging
import os
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from sqlalchemy.orm import Session

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import (
    Job, Cluster, Node, PITRConfiguration, PITRRestorePoint,
    BackupRun, RestoreRun
)
from ..services.ansible_runner import AnsibleRunner

logger = logging.getLogger(__name__)


def _postgres_pitr_path_vars(cluster: Cluster, primary_node: Optional[Node] = None) -> Dict[str, Any]:
    """
    Hints for path-aware PITR Ansible (postgresql@VER-main + data dir).
    Standalone clusters must not rely on the generic postgresql.service unit.
    """
    labels = dict(cluster.labels) if isinstance(cluster.labels, dict) else {}
    node_labels = dict(primary_node.labels) if primary_node and isinstance(primary_node.labels, dict) else {}

    version_raw = (
        labels.get("postgresql_version")
        or labels.get("version")
        or (cluster.version or "")
        or "16"
    )
    version_major = "".join(ch for ch in str(version_raw).split(".")[0] if ch.isdigit()) or "16"

    data_directory = (
        labels.get("data_directory")
        or node_labels.get("data_directory")
        or f"/var/lib/postgresql/{version_major}/main"
    )

    from ..services.topology import is_pg_standalone, is_pg_patroni

    standalone = is_pg_standalone(engine=cluster.engine, topology=cluster.topology, labels=labels)
    patroni = is_pg_patroni(engine=cluster.engine, topology=cluster.topology, labels=labels)

    if patroni:
        pg_service_unit = "patroni"
    elif standalone:
        pg_service_unit = f"postgresql@{version_major}-main"
    else:
        # Prefer versioned cluster unit; Ansible still auto-detects on host
        pg_service_unit = f"postgresql@{version_major}-main"

    return {
        "postgresql_version": version_major,
        "data_directory": data_directory,
        "pg_is_standalone": standalone,
        "pg_service_unit": pg_service_unit,
    }


@celery_app.task(name="tasks.pitr.configure_pitr")
def configure_pitr(job_id: str) -> str:
    """Configure PITR/WAL archiving for a cluster."""
    db: Session = SessionLocal()
    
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
            pitr_engine = "mysql"
        elif is_postgres_family(cluster):
            pitr_engine = "postgresql"
        else:
            raise ValueError(f"PITR is not supported for engine '{cluster.engine}'")

        print(f"⏰ Configuring PITR for cluster: {cluster.name} ({pitr_engine})")

        payload = job.payload or {}

        # Get primary node (MySQL Galera: any node / primary role)
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster.id,
            Node.role.in_(["primary", "leader", "master"]),
        ).first()
        if not primary_node:
            primary_node = (
                db.query(Node).filter(Node.cluster_id == cluster.id).first()
            )

        if not primary_node:
            raise ValueError("No primary node found")

        node_ip = primary_node.ip or primary_node.hostname

        storage_type = payload.get("storage_type") or "local"
        if pitr_engine == "mysql":
            storage_path = payload.get("storage_path") or "/var/lib/mysql/binlog_archive"
        else:
            storage_path = payload.get("storage_path") or "/var/lib/postgresql/wal_archive"

        ansible_vars = {
            "pitr_engine": pitr_engine,
            "archive_mode": payload.get("archive_mode") or "on",
            "archive_timeout": payload.get("archive_timeout") or 60,
            "wal_keep_size": payload.get("wal_keep_size") or "1GB",
            "max_wal_senders": payload.get("max_wal_senders") or 10,
            "storage_type": storage_type,
            "storage_path": storage_path,
            "retention_days": payload.get("retention_days") or 7,
        }

        if pitr_engine == "postgresql":
            if storage_type == "local":
                archive_command = f"test ! -f {storage_path}/%f && cp %p {storage_path}/%f"
                restore_command = f"cp {storage_path}/%f %p"
            elif storage_type == "s3":
                archive_command = f"aws s3 cp %p s3://{storage_path}/%f"
                restore_command = f"aws s3 cp s3://{storage_path}/%f %p"
            elif storage_type == "gcs":
                archive_command = f"gsutil cp %p gs://{storage_path}/%f"
                restore_command = f"gsutil cp gs://{storage_path}/%f %p"
            else:
                archive_command = f"test ! -f {storage_path}/%f && cp %p {storage_path}/%f"
                restore_command = f"cp {storage_path}/%f %p"
            ansible_vars["archive_command"] = archive_command
            ansible_vars["restore_command"] = restore_command
            ansible_vars.update(_postgres_pitr_path_vars(cluster, primary_node))

        print(f"📋 Engine: {pitr_engine}")
        print(f"📋 Storage type: {storage_type}")
        print(f"📋 Storage path: {storage_path}")
        if pitr_engine == "postgresql":
            print(
                f"📋 PG unit hint: {ansible_vars.get('pg_service_unit')} "
                f"datadir={ansible_vars.get('data_directory')} ver={ansible_vars.get('postgresql_version')}"
            )

        ssh_config = _get_ssh_config(db, cluster)
        ansible_vars["ssh_config"] = ssh_config

        # For Galera: apply binlog config on all DB nodes so donors stay consistent
        inventory = [node_ip]
        if pitr_engine == "mysql":
            all_nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
            inventory = [n.ip or n.hostname for n in all_nodes if n.ip or n.hostname] or [node_ip]

        runner = AnsibleRunner(inventory=inventory)

        result = runner.configure(
            roles=["configure_pitr"],
            vars=ansible_vars,
        )
        
        if result.get("configured"):
            # Update PITR configuration with current time as earliest recoverable
            config = db.query(PITRConfiguration).filter(
                PITRConfiguration.cluster_id == cluster.id
            ).first()
            
            if config:
                config.earliest_recoverable_time = datetime.now(timezone.utc)
                config.latest_recoverable_time = datetime.now(timezone.utc)
            
            job.status = "succeeded"
            print(f"✅ PITR configuration applied successfully")
        else:
            job.status = "failed"
            job.error_message = result.get("error", "Unknown error")
            print(f"❌ PITR configuration failed: {job.error_message}")
        
        job.completed_at = datetime.utcnow()
        db.commit()
        
        return job.status
        
    except Exception as e:
        logger.error(f"PITR configuration failed: {e}", exc_info=True)
        if job:
            job.status = "failed"
            job.error_message = str(e)
            job.completed_at = datetime.utcnow()
            db.commit()
        raise
    finally:
        db.close()


@celery_app.task(name="tasks.pitr.create_restore_point")
def create_restore_point(job_id: str) -> str:
    """Create a named restore point using pg_create_restore_point()."""
    db: Session = SessionLocal()
    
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
        
        payload = job.payload or {}
        restore_point_name = payload.get("name", f"rp_{datetime.now().strftime('%Y%m%d_%H%M%S')}")

        from ..services.engine_support import is_mysql_family

        print(f"📍 Creating restore point '{restore_point_name}' for cluster: {cluster.name}")

        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster.id,
            Node.role.in_(["primary", "leader", "master"]),
        ).first()
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster.id).first()

        if not primary_node:
            raise ValueError("No primary node found")

        node_ip = primary_node.ip or primary_node.hostname
        ssh_config = _get_ssh_config(db, cluster)

        import subprocess

        if is_mysql_family(cluster):
            # FLUSH BINARY LOGS + record SHOW MASTER STATUS as named point
            remote_cmd = (
                "mysql -N -e \"FLUSH BINARY LOGS; "
                f"SELECT CONCAT('binlog:', COALESCE(@@GLOBAL.log_bin_basename,'mysql-bin'), ' @ ', "
                f"'{restore_point_name}'); SHOW MASTER STATUS\\G\" "
                "2>/dev/null || mysql -uroot -N -e \"FLUSH BINARY LOGS; SHOW MASTER STATUS\\G\""
            )
        else:
            remote_cmd = (
                f"psql -U postgres -c \"SELECT pg_create_restore_point('{restore_point_name}');\""
            )

        ssh_cmd = _build_ssh_command(node_ip, ssh_config, remote_cmd)
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=60)

        if result.returncode == 0:
            output = result.stdout
            lsn = None
            if is_mysql_family(cluster):
                # Capture File/Position from SHOW MASTER STATUS
                file_name = None
                position = None
                for line in output.split("\n"):
                    if "File:" in line:
                        file_name = line.split(":", 1)[-1].strip()
                    if "Position:" in line:
                        position = line.split(":", 1)[-1].strip()
                if file_name and position:
                    lsn = f"{file_name}:{position}"
            else:
                for line in output.split("\n"):
                    if "/" in line and line.strip():
                        lsn = line.strip()
                        break

            restore_point = PITRRestorePoint(
                id=str(uuid4()),
                cluster_id=cluster.id,
                restore_type="named",
                name=restore_point_name,
                lsn=lsn,
                restore_timestamp=datetime.now(timezone.utc),
                is_consistent=True,
            )
            db.add(restore_point)

            job.status = "succeeded"
            print(f"✅ Restore point '{restore_point_name}' created (marker={lsn})")
        else:
            job.status = "failed"
            job.error_message = result.stderr or "Failed to create restore point"
            print(f"❌ Failed to create restore point: {job.error_message}")
        
        job.completed_at = datetime.utcnow()
        db.commit()
        
        return job.status
        
    except Exception as e:
        logger.error(f"Create restore point failed: {e}", exc_info=True)
        if job:
            job.status = "failed"
            job.error_message = str(e)
            job.completed_at = datetime.utcnow()
            db.commit()
        raise
    finally:
        db.close()


@celery_app.task(name="tasks.pitr.pitr_restore")
def pitr_restore(job_id: str) -> str:
    """Perform Point-in-Time Recovery restore."""
    db: Session = SessionLocal()
    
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
        
        payload = job.payload or {}
        restore_type = payload.get("restore_type", "time")
        target_time = payload.get("target_time")
        target_lsn = payload.get("target_lsn")
        target_name = payload.get("target_name")
        restore_run_id = payload.get("restore_run_id")
        
        from ..services.engine_support import is_mysql_family, is_postgres_family

        if is_mysql_family(cluster):
            pitr_engine = "mysql"
        elif is_postgres_family(cluster):
            pitr_engine = "postgresql"
        else:
            raise ValueError(f"PITR restore is not supported for engine '{cluster.engine}'")

        print(f"⏪ Initiating PITR restore for cluster: {cluster.name} ({pitr_engine})")
        print(f"📋 Restore type: {restore_type}")

        restore_run = None
        # Update restore run status
        if restore_run_id:
            restore_run = db.query(RestoreRun).filter(RestoreRun.id == restore_run_id).first()
            if restore_run:
                restore_run.status = "running"
                db.commit()

        # Get PITR configuration
        pitr_config = db.query(PITRConfiguration).filter(
            PITRConfiguration.cluster_id == cluster.id
        ).first()

        if not pitr_config:
            raise ValueError("PITR is not configured for this cluster")

        if pitr_engine == "mysql" and restore_type == "lsn":
            raise ValueError(
                "MySQL binlog PITR does not use LSN. Use restore_type=time (or name after FLUSH LOGS)."
            )

        # Build recovery target parameters
        recovery_target = {}
        if restore_type == "time" and target_time:
            recovery_target["recovery_target_time"] = target_time
        elif restore_type == "lsn" and target_lsn:
            recovery_target["recovery_target_lsn"] = target_lsn
        elif restore_type == "name" and target_name:
            recovery_target["recovery_target_name"] = target_name
        else:
            if pitr_engine == "mysql":
                raise ValueError("MySQL binlog PITR requires restore_type=time with target_time")
            recovery_target["recovery_target"] = "immediate"

        default_path = (
            "/var/lib/mysql/binlog_archive"
            if pitr_engine == "mysql"
            else "/var/lib/postgresql/wal_archive"
        )
        ansible_vars = {
            "pitr_engine": pitr_engine,
            "restore_type": restore_type,
            "recovery_target": recovery_target,
            "storage_type": pitr_config.storage_type or "local",
            "storage_path": pitr_config.storage_path or default_path,
            "cluster_name": cluster.name,
        }

        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster.id,
            Node.role.in_(["primary", "leader", "master"]),
        ).first()
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster.id).first()

        if not primary_node:
            raise ValueError("No primary node found")

        node_ip = primary_node.ip or primary_node.hostname

        if pitr_engine == "postgresql":
            ansible_vars.update(_postgres_pitr_path_vars(cluster, primary_node))
            print(
                f"📋 PG unit hint: {ansible_vars.get('pg_service_unit')} "
                f"datadir={ansible_vars.get('data_directory')} ver={ansible_vars.get('postgresql_version')}"
            )

        ssh_config = _get_ssh_config(db, cluster)
        ansible_vars["ssh_config"] = ssh_config

        runner = AnsibleRunner(inventory=[node_ip])

        result = runner.configure(
            roles=["pitr_restore"],
            vars=ansible_vars,
        )
        
        if result.get("configured"):
            job.status = "succeeded"
            if restore_run:
                restore_run.status = "succeeded"
            print(f"✅ PITR restore completed successfully")
        else:
            job.status = "failed"
            job.error_message = result.get("error", "Unknown error")
            if restore_run:
                restore_run.status = "failed"
            print(f"❌ PITR restore failed: {job.error_message}")
        
        job.completed_at = datetime.utcnow()
        db.commit()
        
        return job.status
        
    except Exception as e:
        logger.error(f"PITR restore failed: {e}", exc_info=True)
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


def _build_ssh_command(host: str, ssh_config: Dict[str, Any], remote_cmd: str) -> list:
    """Build SSH command."""
    cmd = ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10"]
    
    if ssh_config.get("key_path"):
        cmd.extend(["-i", os.path.expanduser(ssh_config["key_path"])])
    
    if ssh_config.get("port"):
        cmd.extend(["-p", str(ssh_config["port"])])
    
    user = ssh_config.get("user", "root")
    cmd.append(f"{user}@{host}")
    cmd.append(remote_cmd)
    
    return cmd


# Import uuid4 at module level
from uuid import uuid4

