"""
Celery task for adding PgBouncer to cluster.
"""
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Job, Cluster, Node
from ..services.ansible_runner import AnsibleRunner
from ..services.vault_client import get_vault_client
from ..services.prom_sd import PromSDSync, default_prom_sd_dir

logger = logging.getLogger(__name__)


def _resolve_cluster_ssh_config_from_jobs(db: Session, cluster: Cluster) -> Dict[str, Any]:
    """Resolve SSH config from cluster labels or latest provision job."""
    # First, try to get from cluster labels
    if isinstance(cluster.labels, dict):
        label_config = cluster.labels.get("ssh_config")
        if isinstance(label_config, dict) and label_config:
            return label_config
        
        # Try individual SSH fields in labels
        candidate = {
            "user": cluster.labels.get("ssh_user"),
            "password": cluster.labels.get("ssh_password"),
            "key_path": cluster.labels.get("ssh_key_path"),
            "port": cluster.labels.get("ssh_port"),
            "sudo_password": cluster.labels.get("sudo_password"),
        }
        if any(value is not None for value in candidate.values()):
            config = {k: v for k, v in candidate.items() if v is not None}
            if "port" in config:
                try:
                    config["port"] = int(config["port"])
                except (TypeError, ValueError):
                    config.pop("port", None)
            if config:
                return config
    
    # Try to get from latest provision job
    from sqlalchemy import desc
    latest_provision: Optional[Job] = (
        db.query(Job)
        .filter(Job.cluster_id == cluster.id, Job.type == "provision_cluster")
        .order_by(desc(Job.started_at))
        .first()
    )
    if latest_provision and isinstance(latest_provision.payload, dict):
        ssh_config = latest_provision.payload.get("ssh_config")
        if isinstance(ssh_config, dict) and ssh_config:
            return ssh_config
    raise ValueError("SSH configuration for this cluster could not be located.")


def _resolve_cluster_passwords_from_jobs(db: Session, cluster: Cluster) -> Dict[str, str]:
    """Resolve database passwords from latest provision job."""
    from sqlalchemy import desc
    latest_provision: Optional[Job] = (
        db.query(Job)
        .filter(Job.cluster_id == cluster.id, Job.type == "provision_cluster")
        .order_by(desc(Job.started_at))
        .first()
    )
    
    if latest_provision and isinstance(latest_provision.payload, dict):
        node_config = latest_provision.payload.get("node_config", {})
        
        # Extract postgres_password
        postgres_password_raw = node_config.get('db_password')
        if not postgres_password_raw or (isinstance(postgres_password_raw, str) and not postgres_password_raw.strip()):
            postgres_password = 'postgres'
        else:
            postgres_password = str(postgres_password_raw).strip()
            if not postgres_password:
                postgres_password = 'postgres'
        
        # Extract replication_password (fallback to postgres_password if not provided)
        replication_password_raw = node_config.get('replication_password')
        if not replication_password_raw or (isinstance(replication_password_raw, str) and not replication_password_raw.strip()):
            replication_password = postgres_password
        else:
            replication_password = str(replication_password_raw).strip()
            if not replication_password:
                replication_password = postgres_password
        
        return {
            "postgres_password": postgres_password,
            "replication_password": replication_password,
        }
    
    # Default fallback if no provision job found
    return {
        "postgres_password": "postgres",
        "replication_password": "postgres",
    }


def _get_primary_node(nodes: List[Node]) -> Optional[Node]:
    """Get primary/leader node from cluster nodes."""
    for node in nodes:
        role = (node.role or "").lower()
        if role in ("primary", "leader", "master"):
            return node
    # Fallback to first node if no primary found
    return nodes[0] if nodes else None


@celery_app.task(bind=True, name="tasks.pgbouncer.add_pgbouncer", max_retries=0)
def add_pgbouncer(self, job_id: str) -> Dict[str, Any]:
    """
    Add PgBouncer connection pooler to cluster.
    
    This task will:
    1. Install and configure PgBouncer on a selected node
    2. Configure PgBouncer to connect to all database nodes
    3. Update cluster endpoints with PgBouncer endpoint
    """
    db: Session = SessionLocal()
    job: Optional[Job] = None
    task_succeeded = False
    
    try:
        job = db.query(Job).filter(Job.id == job_id).one_or_none()
        if not job:
            raise ValueError(f"Job {job_id} not found")
        
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()
        logger.info(f"Job {job_id} marked as running")
        
        payload = job.payload or {}
        cluster_id = str(job.cluster_id)
        pool_mode = payload.get("pool_mode", "transaction")
        node_id = payload.get("node_id")
        pgbouncer_node_ip = payload.get("pgbouncer_node_ip")
        pgbouncer_port = payload.get("pgbouncer_port", 6432)
        
        logger.info(f"PgBouncer installation request - node_id: {node_id}, pgbouncer_node_ip: {pgbouncer_node_ip}, pool_mode: {pool_mode}, port: {pgbouncer_port}")
        
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {cluster_id} not found")
        
        logger.info(f"Adding PgBouncer to cluster {cluster_id}, pool_mode: {pool_mode}")
        
        # Get all nodes for this cluster
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        if not nodes:
            raise ValueError(f"No nodes found for cluster {cluster_id}")
        
        # Log all available nodes for debugging
        logger.info(f"Available cluster nodes: {[(str(n.id), n.ip, n.hostname, n.role) for n in nodes]}")
        
        # Select node for PgBouncer based on user preference or auto-select
        # CRITICAL: If pgbouncer_node_ip is explicitly provided, always use it as target_host
        pgbouncer_node = None
        target_host = None
        
        # Priority 1: If pgbouncer_node_ip is explicitly provided, use it directly
        if pgbouncer_node_ip:
            target_host = pgbouncer_node_ip
            logger.info(f"✅ User specified pgbouncer_node_ip: {target_host} - will install PgBouncer on this host")
            # Check if this IP belongs to a cluster node
            pgbouncer_node = next(
                (n for n in nodes if (n.ip == pgbouncer_node_ip or n.hostname == pgbouncer_node_ip)),
                None
            )
            if pgbouncer_node:
                logger.info(f"   Note: IP {target_host} matches cluster node {pgbouncer_node.id} ({pgbouncer_node.hostname}, role: {pgbouncer_node.role})")
            else:
                logger.info(f"   Note: IP {target_host} is external (not in cluster nodes)")
        elif node_id:
            # Priority 2: User specified node_id - use IP from that node
            logger.info(f"Looking for node with ID: {node_id}")
            logger.info(f"Comparing with node IDs: {[str(n.id) for n in nodes]}")
            pgbouncer_node = next((n for n in nodes if str(n.id) == node_id), None)
            if not pgbouncer_node:
                available_ids = [str(n.id) for n in nodes]
                available_ips = [n.ip for n in nodes if n.ip]
                raise ValueError(f"Node {node_id} not found in cluster. Available node IDs: {available_ids}, Available IPs: {available_ips}")
            target_host = pgbouncer_node.ip or pgbouncer_node.hostname
            logger.info(f"✅ Using specified node {target_host} ({pgbouncer_node.hostname}, role: {pgbouncer_node.role}) for PgBouncer")
        else:
            # Priority 3: Auto-select: prefer primary node, fallback to first node
            pgbouncer_node = _get_primary_node(nodes)
            if not pgbouncer_node:
                pgbouncer_node = nodes[0]
            target_host = pgbouncer_node.ip or pgbouncer_node.hostname
            logger.info(f"Auto-selected node {target_host} ({pgbouncer_node.hostname}) for PgBouncer")
        
        # Final validation
        if not target_host:
            raise ValueError("Cannot determine target host for PgBouncer installation. Please provide pgbouncer_node_ip, node_id, or ensure cluster has nodes for auto-selection.")
        
        # CRITICAL: If pgbouncer_node_ip was provided, verify target_host matches it exactly
        if pgbouncer_node_ip and target_host != pgbouncer_node_ip:
            logger.error(f"❌ ERROR: target_host ({target_host}) does not match user-specified pgbouncer_node_ip ({pgbouncer_node_ip})!")
            logger.error(f"   This should not happen - pgbouncer_node_ip should take priority. Fixing by using pgbouncer_node_ip...")
            target_host = pgbouncer_node_ip
            logger.info(f"   ✅ Corrected target_host to: {target_host}")
        
        logger.info(f"🚀 Installing PgBouncer on target host: {target_host}")
        logger.info(f"   📋 Final target_host: {target_host}")
        logger.info(f"   📋 pgbouncer_node_ip parameter: {pgbouncer_node_ip}")
        logger.info(f"   📋 node_id parameter: {node_id}")
        
        # Get SSH config from provision job
        try:
            ssh_config = _resolve_cluster_ssh_config_from_jobs(db, cluster)
        except ValueError as e:
            raise ValueError(f"Cannot proceed without SSH config: {e}")
        
        # Get database passwords from provision job
        passwords = _resolve_cluster_passwords_from_jobs(db, cluster)
        postgres_password = passwords["postgres_password"]
        replication_password = passwords["replication_password"]
        logger.info(f"Retrieved database passwords from provision job (postgres_password={'*' * len(postgres_password)}, replication_password={'*' * len(replication_password)})")
        
        # Prepare Ansible inventory - CRITICAL: Only install on the selected target_host
        inventory = [target_host]
        logger.info(f"📦 Ansible inventory prepared: {inventory}")
        logger.info(f"⚠️  CRITICAL: PgBouncer will be installed ONLY on {target_host}")
        
        # Check if HAProxy is available - if yes, PgBouncer should connect to HAProxy
        # Flow: Application -> HAProxy -> PgBouncer -> Database Nodes
        haproxy_endpoint = None
        haproxy_host = None
        haproxy_port = 5432  # Default HAProxy port for PostgreSQL
        
        # Get existing endpoints and labels to check for HAProxy
        existing_endpoints = cluster.endpoints or {}
        if isinstance(existing_endpoints, str):
            try:
                existing_endpoints = json.loads(existing_endpoints)
            except (json.JSONDecodeError, TypeError):
                existing_endpoints = {}
        
        if not isinstance(existing_endpoints, dict):
            existing_endpoints = {}
        
        # Check for HAProxy endpoint (load_balancer, internal_lb, or external_lb)
        haproxy_endpoint = (
            existing_endpoints.get("load_balancer") or 
            existing_endpoints.get("internal_lb") or 
            existing_endpoints.get("external_lb")
        )
        
        if haproxy_endpoint and isinstance(haproxy_endpoint, str):
            if ":" in haproxy_endpoint:
                haproxy_host, port_str = haproxy_endpoint.rsplit(":", 1)
                try:
                    haproxy_port = int(port_str)
                except (ValueError, TypeError):
                    haproxy_port = 5432
            else:
                haproxy_host = haproxy_endpoint
            logger.info(f"✅ HAProxy detected: {haproxy_host}:{haproxy_port} - PgBouncer will connect to HAProxy")
        else:
            logger.info("⚠️  HAProxy not found - PgBouncer will connect directly to database nodes")
        
        # Prepare backend configuration for PgBouncer
        # If HAProxy exists: PgBouncer connects to HAProxy (single backend)
        # If HAProxy doesn't exist: PgBouncer connects directly to all database nodes
        backend_nodes = []
        pg_backends_list = []
        default_pg_port = 5432
        
        if haproxy_host:
            # HAProxy exists - PgBouncer should connect to HAProxy
            # HAProxy will handle failover and route to the active master
            backend_nodes.append({
                "host": haproxy_host,
                "port": haproxy_port,
            })
            pg_backends_list = [f"{haproxy_host}:{haproxy_port}"]
            default_pg_port = haproxy_port
            logger.info(f"Configuring PgBouncer to connect to HAProxy at {haproxy_host}:{haproxy_port}")
            logger.info("Flow: Application -> HAProxy -> PgBouncer -> Database Nodes (via HAProxy)")
        else:
            # HAProxy doesn't exist - PgBouncer connects directly to database nodes
            for node in nodes:
                node_ip = node.ip or node.hostname
                if node_ip:
                    # Get PostgreSQL port from node labels or default
                    pg_port = 5432
                    if node.labels and isinstance(node.labels, dict):
                        port = node.labels.get("port") or node.labels.get("server_port") or node.labels.get("postgresql_port")
                        if port:
                            try:
                                pg_port = int(port)
                            except (TypeError, ValueError):
                                pass
                    backend_nodes.append({
                        "host": node_ip,
                        "port": pg_port,
                    })
            
            if not backend_nodes:
                raise ValueError("No backend nodes found for PgBouncer configuration")
            
            # Prepare backend list for PgBouncer config
            # Format: "host:port" or just "host" (uses postgresql_port var)
            pg_backends_list = [f"{b['host']}:{b['port']}" for b in backend_nodes]
            
            # Get default PostgreSQL port
            if backend_nodes:
                ports = [b['port'] for b in backend_nodes]
                if ports:
                    from collections import Counter
                    port_counts = Counter(ports)
                    default_pg_port = port_counts.most_common(1)[0][0]
            
            logger.info(f"Configuring PgBouncer with {len(backend_nodes)} backend nodes (direct connection)")
            logger.info("Flow: Application -> PgBouncer -> Database Nodes (direct)")
        
        # Determine if using HAProxy (single backend) or direct connection (multiple backends)
        use_haproxy = haproxy_host is not None
        
        ansible_vars = {
            "pg_backends": pg_backends_list,
            "postgresql_port": default_pg_port,
            "pgbouncer_listen_port": pgbouncer_port,
            "pgbouncer_pool_mode": pool_mode,
            "pgbouncer_listen_addr": "0.0.0.0",
            "pgbouncer_auth_type": "md5",
            "pgbouncer_max_client_conn": payload.get("max_client_conn", 1000),
            "pgbouncer_default_pool_size": payload.get("default_pool_size", 25),
            "pgbouncer_min_pool_size": payload.get("min_pool_size", 5),
            "postgres_password": postgres_password,
            "replication_password": replication_password,
            "ssh_config": ssh_config,
            "use_haproxy": use_haproxy,  # Flag to indicate HAProxy usage
            "haproxy_host": haproxy_host,  # HAProxy host if available
            "haproxy_port": haproxy_port,  # HAProxy port if available
        }
        
        # Run Ansible playbook
        runner = AnsibleRunner(inventory)
        
        logger.info("Executing Ansible playbook for PgBouncer installation...")
        result = runner.configure(
            roles=["pgbouncer"],
            vars=ansible_vars,
        )
        
        if not result.get("configured", False):
            error_msg = result.get("error", "Ansible playbook execution failed")
            raise Exception(f"PgBouncer installation failed: {error_msg}")
        
        logger.info("PgBouncer installed and configured successfully")
        
        # Update Prometheus service discovery for node_exporter on PgBouncer node
        # Note: PgBouncer doesn't have a dedicated exporter, only node_exporter for system metrics
        try:
            prom_sd_dir = default_prom_sd_dir()
            prom_sd = PromSDSync(base_dir=prom_sd_dir)
            
            # node_exporter runs on port 9100 (default)
            node_exporter_port = 9100
            node_exporter_target = f"{target_host}:{node_exporter_port}"
            
            # Check if this node is already in the cluster's node_exporter targets
            # If it's an external node, we should add it separately
            if not pgbouncer_node:
                # External node - add node_exporter target separately
                # File name pattern: cluster_{cluster_id}_node_exporter_targets.yml (matches prometheus.yml pattern)
                prom_sd.write_targets(
                    job_name=f"cluster_{cluster_id}_node_exporter",
                    targets=[node_exporter_target],
                    labels={
                        "cluster_id": cluster_id,
                        "cluster_name": cluster.name or cluster_id,
                        "exporter": "node_exporter",
                        "node_ip": target_host,
                        "node_role": "pgbouncer",
                    },
                )
                logger.info(f"✅ Added node_exporter target for external PgBouncer node to Prometheus service discovery: {node_exporter_target}")
            else:
                # Co-located node - node_exporter should already be in cluster targets
                logger.info(f"✅ PgBouncer is co-located on cluster node, node_exporter should already be in Prometheus service discovery")
        except Exception as prom_sd_error:
            logger.warning(f"⚠️  Failed to update Prometheus service discovery for node_exporter: {prom_sd_error}")
            # Don't fail the task - PgBouncer is installed, just monitoring might not work immediately
        
        # Update cluster endpoints with PgBouncer endpoint
        pgbouncer_host = target_host
        pgbouncer_endpoint = f"{pgbouncer_host}:{pgbouncer_port}"
        pgbouncer_endpoint_hostname = pgbouncer_endpoint
        if pgbouncer_node and pgbouncer_node.hostname:
            pgbouncer_endpoint_hostname = f"{pgbouncer_node.hostname}:{pgbouncer_port}"
        
        # Get existing endpoints and ensure it's a dict
        existing_endpoints = cluster.endpoints or {}
        if isinstance(existing_endpoints, str):
            import json
            try:
                existing_endpoints = json.loads(existing_endpoints)
            except (json.JSONDecodeError, TypeError):
                existing_endpoints = {}
        
        if not isinstance(existing_endpoints, dict):
            existing_endpoints = {}
        
        # Merge with existing endpoints
        endpoints = existing_endpoints.copy()
        endpoints["pgbouncer"] = pgbouncer_endpoint
        endpoints["pooler"] = pgbouncer_endpoint  # Alias for compatibility
        if pgbouncer_node:
            endpoints["pgbouncer_hostname"] = pgbouncer_endpoint_hostname
        
        logger.info(f"Updating endpoints: existing={existing_endpoints}, new={endpoints}")
        
        # Get existing labels and ensure it's a dict
        existing_labels = cluster.labels or {}
        if isinstance(existing_labels, str):
            import json
            try:
                existing_labels = json.loads(existing_labels)
            except (json.JSONDecodeError, TypeError):
                existing_labels = {}
        
        if not isinstance(existing_labels, dict):
            existing_labels = {}
        
        # Merge with existing labels
        labels = existing_labels.copy()
        pgbouncer_info = {
            "endpoint": pgbouncer_endpoint,
            "pool_mode": pool_mode,
            "port": pgbouncer_port,
        }
        if pgbouncer_node:
            pgbouncer_info["node_id"] = str(pgbouncer_node.id)
            pgbouncer_info["node_ip"] = pgbouncer_node.ip
            pgbouncer_info["node_hostname"] = pgbouncer_node.hostname
        else:
            pgbouncer_info["node_ip"] = pgbouncer_host
            pgbouncer_info["external_node"] = True
        
        # Add HAProxy connection info if available
        if haproxy_host:
            pgbouncer_info["haproxy_backend"] = True
            pgbouncer_info["haproxy_host"] = haproxy_host
            pgbouncer_info["haproxy_port"] = haproxy_port
            pgbouncer_info["connection_flow"] = "Application -> HAProxy -> PgBouncer -> Database Nodes"
            logger.info(f"✅ PgBouncer configured to use HAProxy backend: {haproxy_host}:{haproxy_port}")
        else:
            pgbouncer_info["haproxy_backend"] = False
            pgbouncer_info["connection_flow"] = "Application -> PgBouncer -> Database Nodes (direct)"
            logger.info(f"⚠️  PgBouncer configured for direct connection to database nodes (HAProxy not available)")
        
        labels["pgbouncer"] = pgbouncer_info
        
        logger.info(f"Updating labels: existing={existing_labels}, new={labels}")
        
        # Update cluster
        try:
            cluster.endpoints = endpoints
            flag_modified(cluster, "endpoints")
            cluster.labels = labels
            flag_modified(cluster, "labels")
            cluster.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(cluster)
            
            logger.info(f"Updated cluster {cluster_id} endpoints with PgBouncer: {pgbouncer_endpoint}")
            logger.info(f"Cluster endpoints after update: {cluster.endpoints}")
            logger.info(f"Cluster labels after update: {cluster.labels}")
            
            # If PgBouncer is on external node (not in cluster nodes), add it as a Node for cleanup tracking
            if not pgbouncer_node:
                logger.info(f"PgBouncer is on external node {target_host} - adding as Node for cleanup tracking")
                try:
                    # Check if node already exists
                    existing_node = db.query(Node).filter(
                        Node.cluster_id == cluster_id,
                        (Node.ip == target_host) | (Node.hostname == target_host),
                        Node.role == 'pgbouncer'
                    ).first()
                    
                    if not existing_node:
                        pgbouncer_db_node = Node(
                            cluster_id=cluster.id,
                            ip=target_host,
                            hostname=target_host,
                            role="pgbouncer",
                            state="ready",
                            labels={
                                "port": str(pgbouncer_port),
                                "pgbouncer_port": str(pgbouncer_port),
                                "pool_mode": pool_mode,
                                "external_node": True,
                            }
                        )
                        db.add(pgbouncer_db_node)
                        db.commit()
                        logger.info(f"✅ Added PgBouncer external node to database for cleanup tracking: {target_host}")
                    else:
                        logger.info(f"PgBouncer node already exists in database: {existing_node.id}")
                except Exception as node_error:
                    logger.warning(f"Failed to add PgBouncer node to database (non-critical): {node_error}")
                    db.rollback()
                    # Don't fail the task - PgBouncer is installed, just cleanup tracking might not work
        except Exception as e:
            logger.error(f"Failed to save cluster endpoints/labels: {e}", exc_info=True)
            db.rollback()
            logger.warning(f"Continuing despite endpoint update failure - PgBouncer is installed")
        
        # ============================================================
        # Check if HAProxy exists and reconfigure to use PgBouncer
        # Scenario: DB → HAProxy → (now adding) PgBouncer
        # Result: HAProxy should be reconfigured to: HAProxy → PgBouncer → DB
        # ============================================================
        haproxy_reconfigured = False
        if haproxy_host and haproxy_port:
            logger.info(f"🔄 HAProxy exists at {haproxy_host}:{haproxy_port}, reconfiguring to route through PgBouncer...")
            try:
                # Prepare HAProxy reconfiguration
                haproxy_inventory = [haproxy_host]
                haproxy_runner = AnsibleRunner(haproxy_inventory)
                
                haproxy_reconfig_vars = {
                    "use_pgbouncer": True,
                    "pgbouncer_port": pgbouncer_port,
                    "pgbouncer_host": "127.0.0.1" if haproxy_host == target_host else target_host,
                    "haproxy_port": haproxy_port,
                    "haproxy_readonly_port": haproxy_port + 1,
                    "haproxy_direct_port": haproxy_port + 2,
                    "haproxy_stats_port": 8404,
                    "primary_nodes": [b.split(':')[0] for b in pg_backends_list] if pg_backends_list else [],
                    "replica_nodes": [],
                    "postgresql_port": default_pg_port,
                    "patroni_rest_port": 8008,
                    "ssh_config": ssh_config,
                }
                
                logger.info(f"Reconfiguring HAProxy with: use_pgbouncer=True, pgbouncer_port={pgbouncer_port}")
                haproxy_result = haproxy_runner.configure(
                    roles=["haproxy"],
                    vars=haproxy_reconfig_vars,
                )
                
                if haproxy_result.get("configured", False):
                    haproxy_reconfigured = True
                    logger.info(f"✅ HAProxy reconfigured to route through PgBouncer: HAProxy:{haproxy_port} → PgBouncer:{pgbouncer_port} → DB")
                    
                    # Update cluster labels with new connection flow
                    if cluster.labels and isinstance(cluster.labels, dict):
                        labels = cluster.labels.copy()
                        if "pgbouncer" in labels:
                            labels["pgbouncer"]["haproxy_backend"] = True
                            labels["pgbouncer"]["connection_flow"] = "Application -> HAProxy -> PgBouncer -> Database Nodes"
                        cluster.labels = labels
                        flag_modified(cluster, "labels")
                        db.commit()
                else:
                    logger.warning(f"⚠️ Failed to reconfigure HAProxy: {haproxy_result.get('error', 'Unknown error')}")
            except Exception as haproxy_error:
                logger.warning(f"⚠️ Error reconfiguring HAProxy (non-critical): {haproxy_error}")
                # Don't fail the task - PgBouncer is installed, HAProxy reconfiguration can be done manually
        
        # Mark task as succeeded
        task_succeeded = True
        
        # Update job status
        try:
            db.refresh(job)
            job.status = "succeeded"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            logger.info(f"Job {job_id} marked as succeeded")
        except Exception as commit_error:
            logger.error(f"Failed to update job status to succeeded: {commit_error}", exc_info=True)
            db.rollback()
        
        result = {
            "status": "succeeded",
            "message": f"PgBouncer added successfully on {pgbouncer_host}" + (" (HAProxy reconfigured)" if haproxy_reconfigured else ""),
            "pgbouncer_endpoint": pgbouncer_endpoint,
            "pgbouncer_host": pgbouncer_host,
            "backend_nodes": backend_nodes,
            "haproxy_reconfigured": haproxy_reconfigured,
        }
        if pgbouncer_node:
            result["pgbouncer_node"] = {
                "id": str(pgbouncer_node.id),
                "ip": pgbouncer_node.ip,
                "hostname": pgbouncer_node.hostname,
            }
        else:
            result["pgbouncer_node"] = {
                "ip": pgbouncer_host,
                "external": True,
            }
        return result
    
    except Exception as e:
        logger.error(f"PgBouncer installation failed: {e}", exc_info=True)
        if not task_succeeded:
            if job:
                try:
                    db.refresh(job)
                    job.status = "failed"
                    job.completed_at = datetime.now(timezone.utc)
                    if hasattr(job, 'error_message'):
                        job.error_message = str(e)
                    db.commit()
                    logger.info(f"Job {job_id} marked as failed")
                except Exception as commit_error:
                    logger.error(f"Failed to update job status to failed: {commit_error}", exc_info=True)
                    db.rollback()
        raise
    finally:
        try:
            db.close()
        except Exception as close_error:
            logger.error(f"Error closing database connection: {close_error}")

