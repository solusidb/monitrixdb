"""
Celery task for adding load balancer to cluster.
"""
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
    """Resolve SSH config from latest provision job."""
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


def _get_primary_node(nodes: List[Node]) -> Optional[Node]:
    """Get primary/leader node from cluster nodes."""
    for node in nodes:
        role = (node.role or "").lower()
        if role in ("primary", "leader", "master"):
            return node
    # Fallback to first node if no primary found
    return nodes[0] if nodes else None


@celery_app.task(bind=True, name="tasks.load_balancer.add_load_balancer", max_retries=0)
def add_load_balancer(self, job_id: str) -> Dict[str, Any]:
    """
    Add load balancer (HAProxy) to cluster.
    
    This task will:
    1. Install and configure HAProxy on a selected node (prefer primary)
    2. Configure HAProxy to route traffic to all database nodes
    3. Update cluster endpoints with load balancer endpoint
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
        lb_type = payload.get("lb_type", "internal")
        health_check_path = payload.get("health_check_path")
        node_id = payload.get("node_id")
        lb_node_ip = payload.get("lb_node_ip")
        
        logger.info(f"Load balancer installation request - node_id: {node_id}, lb_node_ip: {lb_node_ip}, lb_type: {lb_type}")
        
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
        if not cluster:
            raise ValueError(f"Cluster {cluster_id} not found")
        
        logger.info(f"Adding load balancer to cluster {cluster_id}, type: {lb_type}")
        
        # Get all nodes for this cluster
        nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
        if not nodes:
            raise ValueError(f"No nodes found for cluster {cluster_id}")
        
        # Log all available nodes for debugging
        logger.info(f"Available cluster nodes: {[(str(n.id), n.ip, n.hostname, n.role) for n in nodes]}")
        
        # Select node for HAProxy based on user preference or auto-select
        # CRITICAL: If lb_node_ip is explicitly provided, always use it as target_host (for external servers)
        # Only use node_id or auto-select if lb_node_ip is NOT provided
        lb_node = None
        target_host = None
        
        # Priority 1: If lb_node_ip is explicitly provided, use it directly (external server or specific IP)
        if lb_node_ip:
            target_host = lb_node_ip
            logger.info(f"✅ User specified lb_node_ip: {target_host} - will install HAProxy on this host")
            # Check if this IP belongs to a cluster node (for metadata/logging purposes)
            lb_node = next(
                (n for n in nodes if (n.ip == lb_node_ip or n.hostname == lb_node_ip)),
                None
            )
            if lb_node:
                logger.info(f"   Note: IP {target_host} matches cluster node {lb_node.id} ({lb_node.hostname}, role: {lb_node.role})")
            else:
                logger.info(f"   Note: IP {target_host} is external (not in cluster nodes)")
        elif node_id:
            # Priority 2: User specified node_id - use IP from that node
            logger.info(f"Looking for node with ID: {node_id}")
            logger.info(f"Comparing with node IDs: {[str(n.id) for n in nodes]}")
            lb_node = next((n for n in nodes if str(n.id) == node_id), None)
            if not lb_node:
                available_ids = [str(n.id) for n in nodes]
                available_ips = [n.ip for n in nodes if n.ip]
                raise ValueError(f"Node {node_id} not found in cluster. Available node IDs: {available_ids}, Available IPs: {available_ips}")
            target_host = lb_node.ip or lb_node.hostname
            logger.info(f"✅ Using specified node {target_host} ({lb_node.hostname}, role: {lb_node.role}) for load balancer")
        else:
            # Priority 3: Auto-select: prefer primary node, fallback to first node
            lb_node = _get_primary_node(nodes)
            if not lb_node:
                lb_node = nodes[0]
            target_host = lb_node.ip or lb_node.hostname
            logger.info(f"Auto-selected node {target_host} ({lb_node.hostname}) for load balancer")
        
        # Final validation
        if not target_host:
            raise ValueError("Cannot determine target host for load balancer installation. Please provide lb_node_ip, node_id, or ensure cluster has nodes for auto-selection.")
        
        # Final validation: ensure target_host matches user's expectation
        if node_id and lb_node:
            expected_ip = lb_node.ip
            if target_host != expected_ip:
                logger.warning(f"⚠️  WARNING: target_host ({target_host}) does not match selected node IP ({expected_ip})")
        
        # CRITICAL: If lb_node_ip was provided, verify target_host matches it exactly
        if lb_node_ip and target_host != lb_node_ip:
            logger.error(f"❌ ERROR: target_host ({target_host}) does not match user-specified lb_node_ip ({lb_node_ip})!")
            logger.error(f"   This should not happen - lb_node_ip should take priority. Fixing by using lb_node_ip...")
            target_host = lb_node_ip
            logger.info(f"   ✅ Corrected target_host to: {target_host}")
        
        logger.info(f"🚀 Installing HAProxy on target host: {target_host}")
        logger.info(f"   📋 Final target_host: {target_host}")
        logger.info(f"   📋 lb_node_ip parameter: {lb_node_ip}")
        logger.info(f"   📋 node_id parameter: {node_id}")
        
        # Get SSH config - prefer from payload (for external servers), fallback to provision job
        ssh_config = None
        if isinstance(payload, dict) and payload.get("ssh_config"):
            ssh_config = payload.get("ssh_config")
            logger.info("Using SSH config from request payload (external server)")
        
        if not ssh_config:
            try:
                ssh_config = _resolve_cluster_ssh_config_from_jobs(db, cluster)
                logger.info("Using SSH config from cluster provision job")
            except ValueError as e:
                raise ValueError(f"Cannot proceed without SSH config: {e}")
        
        # Prepare Ansible inventory - CRITICAL: Only install on the selected target_host
        inventory = [target_host]
        logger.info(f"📦 Ansible inventory prepared: {inventory}")
        logger.info(f"⚠️  CRITICAL: HAProxy will be installed ONLY on {target_host} (user selected node IP)")
        logger.info(f"⚠️  If this is incorrect, verify that node_id={node_id} maps to IP={target_host}")
        
        # Detect MySQL / MariaDB / Galera vs PostgreSQL
        engine = (getattr(cluster, "engine", None) or "").lower()
        topology = (getattr(cluster, "topology", None) or "").lower()
        is_mysql = engine in ("mysql", "mariadb", "percona") or topology in ("galera", "mysql", "group_replication")
        default_db_port = 3306 if is_mysql else 5432
        logger.info(
            f"Cluster engine={engine or 'unknown'} topology={topology or 'unknown'} "
            f"→ {'MySQL/Galera' if is_mysql else 'PostgreSQL'} backends (default port {default_db_port})"
        )

        # Prepare backend nodes (all database nodes)
        # Separate primary and replica nodes for proper HAProxy configuration
        all_backend_nodes = []
        primary_node = None
        replica_nodes = []
        
        for node in nodes:
            node_ip = node.ip or node.hostname
            if node_ip:
                # Skip non-DB roles (poolers / existing LBs)
                role = (node.role or "").lower()
                if role in ("haproxy", "load_balancer", "pgbouncer", "pooler", "proxysql", "etcd", "sentinel"):
                    continue

                db_port = default_db_port
                if node.labels and isinstance(node.labels, dict):
                    port = (
                        node.labels.get("port")
                        or node.labels.get("server_port")
                        or node.labels.get("mysql_port")
                        or node.labels.get("mariadb_port")
                        or node.labels.get("postgresql_port")
                    )
                    if port:
                        try:
                            db_port = int(port)
                        except (TypeError, ValueError):
                            pass
                
                node_info = {
                    "host": node_ip,
                    "port": db_port,
                    "role": role,
                }
                
                # Identify primary node (Galera: all nodes are writable; still track one)
                if role in ("primary", "leader", "master") or (is_mysql and topology == "galera"):
                    if primary_node is None:
                        primary_node = node_info
                        logger.info(f"Identified primary/galera node: {node_ip}:{db_port}")
                    else:
                        replica_nodes.append(node_info)
                else:
                    replica_nodes.append(node_info)
                
                all_backend_nodes.append(node_info)
        
        # If no primary found, use first node as primary (fallback)
        if not primary_node and all_backend_nodes:
            primary_node = all_backend_nodes[0]
            logger.warning(f"No primary node found, using first node as primary: {primary_node['host']}:{primary_node['port']}")
        
        if not all_backend_nodes:
            raise ValueError("No backend nodes found for load balancer configuration")
        
        logger.info(f"Configuring HAProxy with {len(all_backend_nodes)} backend nodes (1 primary, {len(replica_nodes)} replicas)")
        
        # Prepare Ansible variables for HAProxy role
        # Template supports both "host:port" format or just "host"
        # Order: primary first, then replicas (for balance first method)
        pg_backends_ordered = []
        if primary_node:
            pg_backends_ordered.append(f"{primary_node['host']}:{primary_node['port']}")
        for replica in replica_nodes:
            pg_backends_ordered.append(f"{replica['host']}:{replica['port']}")
        
        # Use ordered list (primary first) for HAProxy
        pg_backends_list = pg_backends_ordered if pg_backends_ordered else [f"{b['host']}:{b['port']}" for b in all_backend_nodes]
        # For Galera, include every node once (multi-master) — avoid primary duplication
        if is_mysql and topology == "galera":
            seen = set()
            mysql_backends_list = []
            for b in all_backend_nodes:
                key = f"{b['host']}:{b['port']}"
                if key not in seen:
                    seen.add(key)
                    mysql_backends_list.append(key)
            pg_backends_list = mysql_backends_list
        pg_primary_backend = f"{primary_node['host']}:{primary_node['port']}" if primary_node else None
        
        # Get default DB port (most common port from nodes)
        default_pg_port = default_db_port
        if all_backend_nodes:
            ports = [b['port'] for b in all_backend_nodes]
            if ports:
                from collections import Counter
                port_counts = Counter(ports)
                default_pg_port = port_counts.most_common(1)[0][0]
        
        # Determine HAProxy listening port
        # Separate server: use native DB port (3306 / 5432). Co-located: use alt port.
        if is_mysql:
            haproxy_listen_port = 3307 if lb_node else 3306
        else:
            haproxy_listen_port = 5433 if lb_node else 5432
        logger.info(
            f"Installing HAProxy on {'cluster' if lb_node else 'separate'} host, "
            f"listening on port {haproxy_listen_port}"
        )
        
        # ============================================================
        # Check if PgBouncer exists in the cluster (PostgreSQL only)
        # Architecture: HAProxy → PgBouncer → PostgreSQL
        # ============================================================
        use_pgbouncer = False
        pgbouncer_port = 6432
        pgbouncer_host_for_haproxy = "127.0.0.1"  # Default to localhost if on same node
        
        if not is_mysql and cluster.endpoints and isinstance(cluster.endpoints, dict):
            pgbouncer_endpoint = cluster.endpoints.get("pgbouncer") or cluster.endpoints.get("pooler")
            if pgbouncer_endpoint:
                pgbouncer_host = pgbouncer_endpoint.split(":")[0] if ":" in pgbouncer_endpoint else pgbouncer_endpoint
                if ":" in pgbouncer_endpoint:
                    try:
                        pgbouncer_port = int(pgbouncer_endpoint.split(":")[1])
                    except Exception:
                        pgbouncer_port = 6432
                
                if pgbouncer_host == target_host:
                    use_pgbouncer = True
                    pgbouncer_host_for_haproxy = "127.0.0.1"
                    logger.info(f"✅ PgBouncer detected on SAME node ({target_host}), using localhost:6432")
                else:
                    use_pgbouncer = True
                    pgbouncer_host_for_haproxy = pgbouncer_host
                    logger.info(f"✅ PgBouncer detected on DIFFERENT node ({pgbouncer_host}), routing to {pgbouncer_host}:{pgbouncer_port}")
                
                logger.info(f"🔗 Enabling HAProxy → PgBouncer → PostgreSQL architecture")
        
        if not is_mysql and lb_node and lb_node.role in ['pgbouncer', 'pooler']:
            use_pgbouncer = True
            pgbouncer_host_for_haproxy = "127.0.0.1"
            logger.info(f"✅ Node role is {lb_node.role}, enabling HAProxy → PgBouncer (localhost) → PostgreSQL")
        
        ansible_vars = {
            "pg_backends": pg_backends_list,
            "mysql_backends": pg_backends_list if is_mysql else [],
            "pg_primary_backend": pg_primary_backend,
            "postgresql_port": default_pg_port if not is_mysql else 5432,
            "mysql_port": default_pg_port if is_mysql else 3306,
            "db_engine": "galera" if topology == "galera" else ("mariadb" if is_mysql else "postgresql"),
            "use_mysql_backends": is_mysql,
            "haproxy_port": haproxy_listen_port,
            "haproxy_readonly_port": haproxy_listen_port + 1,
            "haproxy_direct_port": haproxy_listen_port + 2,
            "haproxy_stats_port": 8404,
            "haproxy_balance": "roundrobin",
            "enable_stats": True,
            "use_pgbouncer": use_pgbouncer,
            "pgbouncer_port": pgbouncer_port,
            "pgbouncer_host": pgbouncer_host_for_haproxy,
            "primary_nodes": [n['host'] for n in all_backend_nodes if n.get('role') in ['primary', 'leader', 'master']],
            "replica_nodes": [n['host'] for n in all_backend_nodes if n.get('role') in ['replica', 'standby', 'slave']],
            "patroni_rest_port": 8008,
            "ssh_config": ssh_config,
        }
        
        if is_mysql:
            logger.info(f"🔗 HAProxy configuration: HAProxy:{haproxy_listen_port} → MySQL/Galera {pg_backends_list}")
        elif use_pgbouncer:
            logger.info(f"🔗 HAProxy configuration: HAProxy:{haproxy_listen_port} → PgBouncer:{pgbouncer_host_for_haproxy}:{pgbouncer_port} → PostgreSQL")
        else:
            logger.info(f"🔗 HAProxy configuration: HAProxy:{haproxy_listen_port} → PostgreSQL (direct, no pooling)")
        
        # Run Ansible playbook
        runner = AnsibleRunner(inventory)
        
        logger.info("Executing Ansible playbook for HAProxy installation...")
        result = runner.configure(
            roles=["haproxy"],
            vars=ansible_vars,
        )
        
        if not result.get("configured", False):
            error_msg = result.get("error", "Ansible playbook execution failed")
            raise Exception(f"HAProxy installation failed: {error_msg}")
        
        logger.info("HAProxy installed and configured successfully")
        
        # Update Prometheus service discovery for haproxy_exporter
        try:
            prom_sd_dir = default_prom_sd_dir()
            prom_sd = PromSDSync(base_dir=prom_sd_dir)
            
            # haproxy_exporter runs on port 9101 (default from prometheus_exporters role)
            haproxy_exporter_port = 9101
            haproxy_exporter_target = f"{target_host}:{haproxy_exporter_port}"
            
            # node_exporter runs on port 9100 (default)
            node_exporter_port = 9100
            node_exporter_target = f"{target_host}:{node_exporter_port}"
            
            # Write haproxy_exporter target to Prometheus service discovery
            # File name pattern: cluster_{cluster_id}_haproxy_targets.yml (matches prometheus.yml pattern)
            prom_sd.write_targets(
                job_name=f"cluster_{cluster_id}_haproxy",
                targets=[haproxy_exporter_target],
                labels={
                    "cluster_id": cluster_id,
                    "cluster_name": cluster.name or cluster_id,
                    "exporter": "haproxy_exporter",
                    "node_ip": target_host,
                    "node_role": "haproxy",
                },
            )
            logger.info(f"✅ Added haproxy_exporter target to Prometheus service discovery: {haproxy_exporter_target}")
            
            # Also add node_exporter target if this is an external node
            if not lb_node:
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
                        "node_role": "haproxy",
                    },
                )
                logger.info(f"✅ Added node_exporter target for external HAProxy node to Prometheus service discovery: {node_exporter_target}")
            else:
                # Co-located node - node_exporter should already be in cluster targets
                logger.info(f"✅ HAProxy is co-located on cluster node, node_exporter should already be in Prometheus service discovery")
        except Exception as prom_sd_error:
            logger.warning(f"⚠️  Failed to update Prometheus service discovery for haproxy_exporter: {prom_sd_error}")
            # Don't fail the task - HAProxy is installed, just monitoring might not work immediately
        
        # Update cluster endpoints with load balancer endpoint
        lb_host = target_host
        haproxy_port = ansible_vars.get('haproxy_port', 5432)
        lb_endpoint = f"{lb_host}:{haproxy_port}"
        lb_endpoint_hostname = lb_endpoint
        if lb_node and lb_node.hostname:
            lb_endpoint_hostname = f"{lb_node.hostname}:{haproxy_port}"
        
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
        
        # Merge with existing endpoints (don't replace)
        endpoints = existing_endpoints.copy()
        endpoints["load_balancer"] = lb_endpoint
        endpoints["load_balancer_hostname"] = lb_endpoint_hostname
        if lb_type == "internal":
            endpoints["internal_lb"] = lb_endpoint
        else:
            endpoints["external_lb"] = lb_endpoint
        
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
        
        # Merge with existing labels (don't replace)
        labels = existing_labels.copy()
        lb_info = {
            "type": lb_type,
            "endpoint": lb_endpoint,
            "stats_port": ansible_vars["haproxy_stats_port"],
            "stats_url": f"http://{lb_host}:{ansible_vars['haproxy_stats_port']}/stats",
        }
        if lb_node:
            lb_info["node_id"] = str(lb_node.id)
            lb_info["node_ip"] = lb_node.ip
            lb_info["node_hostname"] = lb_node.hostname
        else:
            lb_info["node_ip"] = lb_host
            lb_info["external_node"] = True
        if health_check_path:
            lb_info["health_check_path"] = health_check_path
        labels["load_balancer"] = lb_info
        # Also save to "haproxy" key for consistency with TopologyDiagram
        labels["haproxy"] = lb_info
        
        logger.info(f"Updating labels: existing={existing_labels}, new={labels}")
        
        # SQLAlchemy JSON column stores dict directly
        # Use flag_modified to ensure SQLAlchemy detects the change
        try:
            cluster.endpoints = endpoints
            flag_modified(cluster, "endpoints")
            cluster.labels = labels
            flag_modified(cluster, "labels")
            cluster.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(cluster)  # Refresh to ensure data is persisted
            
            # Verify the data was saved
            logger.info(f"Updated cluster {cluster_id} endpoints with load balancer: {lb_endpoint}")
            logger.info(f"Cluster endpoints after update: {cluster.endpoints}")
            logger.info(f"Cluster labels after update: {cluster.labels}")
            
            # Double-check that endpoints contain load_balancer
            saved_endpoints = cluster.endpoints
            if isinstance(saved_endpoints, str):
                import json
                try:
                    saved_endpoints = json.loads(saved_endpoints)
                except (json.JSONDecodeError, TypeError):
                    saved_endpoints = {}
            
            if not isinstance(saved_endpoints, dict) or "load_balancer" not in saved_endpoints:
                logger.warning(f"WARNING: Load balancer endpoint not found in saved endpoints! Saved: {saved_endpoints}")
                # Don't raise exception - this is not critical, job can still succeed
                # Just log warning and continue
            else:
                logger.info(f"SUCCESS: Load balancer endpoint verified in saved endpoints: {saved_endpoints.get('load_balancer')}")
        except Exception as e:
            logger.error(f"Failed to save cluster endpoints/labels: {e}", exc_info=True)
            db.rollback()
            # Don't raise - allow job to succeed even if endpoint update fails
            # The HAProxy is still installed and working
            logger.warning(f"Continuing despite endpoint update failure - HAProxy is installed")

        # External LB host: persist as a Node so the UI node list matches topology
        if not lb_node and target_host:
            try:
                existing_lb = (
                    db.query(Node)
                    .filter(
                        Node.cluster_id == cluster.id,
                        Node.ip == target_host,
                    )
                    .first()
                )
                if existing_lb:
                    if (existing_lb.role or "").lower() not in ("haproxy", "load_balancer"):
                        existing_lb.role = "haproxy"
                    existing_lb.state = "ready"
                    existing_labels_n = existing_lb.labels if isinstance(existing_lb.labels, dict) else {}
                    existing_labels_n = dict(existing_labels_n or {})
                    existing_labels_n.update({
                        "port": str(haproxy_port),
                        "haproxy_port": str(haproxy_port),
                        "stats_port": str(ansible_vars.get("haproxy_stats_port", 8404)),
                        "external_node": True,
                        "haproxy": True,
                    })
                    existing_lb.labels = existing_labels_n
                    flag_modified(existing_lb, "labels")
                    db.commit()
                    lb_node = existing_lb
                    logger.info(f"✅ Updated existing node {target_host} as haproxy")
                else:
                    lb_node = Node(
                        cluster_id=cluster.id,
                        ip=target_host,
                        hostname=target_host,
                        role="haproxy",
                        state="ready",
                        labels={
                            "port": str(haproxy_port),
                            "haproxy_port": str(haproxy_port),
                            "stats_port": str(ansible_vars.get("haproxy_stats_port", 8404)),
                            "external_node": True,
                            "haproxy": True,
                        },
                    )
                    db.add(lb_node)
                    db.commit()
                    db.refresh(lb_node)
                    logger.info(f"✅ Added external HAProxy node to database: {target_host}")
                # Keep labels in sync with node_id
                if isinstance(cluster.labels, dict):
                    for key in ("load_balancer", "haproxy"):
                        info = cluster.labels.get(key)
                        if isinstance(info, dict):
                            info = dict(info)
                            info["node_id"] = str(lb_node.id)
                            info["node_ip"] = lb_node.ip
                            cluster.labels[key] = info
                    flag_modified(cluster, "labels")
                    db.commit()
            except Exception as node_err:
                logger.warning(f"⚠️  Failed to persist HAProxy as Node (list may rely on synthetic row): {node_err}")
                db.rollback()
        
        # Mark task as succeeded before updating job status
        task_succeeded = True
        
        # Update job status to succeeded
        try:
            # Refresh job to ensure we have latest state
            db.refresh(job)
            job.status = "succeeded"
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
            logger.info(f"Job {job_id} marked as succeeded")
        except Exception as commit_error:
            logger.error(f"Failed to update job status to succeeded: {commit_error}", exc_info=True)
            db.rollback()
            # Try one more time with fresh query
            try:
                job = db.query(Job).filter(Job.id == job_id).one_or_none()
                if job:
                    job.status = "succeeded"
                    job.completed_at = datetime.now(timezone.utc)
                    db.commit()
                    logger.info(f"Job {job_id} marked as succeeded (retry)")
                else:
                    logger.error(f"Job {job_id} not found during retry")
            except Exception as retry_error:
                logger.error(f"Failed to update job status on retry: {retry_error}", exc_info=True)
                db.rollback()
                # Last resort: create new session
                try:
                    db2 = SessionLocal()
                    job2 = db2.query(Job).filter(Job.id == job_id).one_or_none()
                    if job2:
                        job2.status = "succeeded"
                        job2.completed_at = datetime.now(timezone.utc)
                        db2.commit()
                        logger.info(f"Job {job_id} marked as succeeded (new session)")
                    db2.close()
                except Exception as last_error:
                    logger.error(f"Failed to update job status with new session: {last_error}", exc_info=True)
        
        result = {
            "status": "succeeded",
            "message": f"Load balancer added successfully on {lb_host}",
            "load_balancer_endpoint": lb_endpoint,
            "load_balancer_host": lb_host,
            "backend_nodes": all_backend_nodes,
        }
        if lb_node:
            result["load_balancer_node"] = {
                "id": str(lb_node.id),
                "ip": lb_node.ip,
                "hostname": lb_node.hostname,
            }
        else:
            result["load_balancer_node"] = {
                "ip": lb_host,
                "external": True,
            }
        return result
    
    except Exception as e:
        logger.error(f"Load balancer installation failed: {e}", exc_info=True)
        # Only update to failed if task didn't succeed
        if not task_succeeded:
            if job:
                try:
                    # Refresh job from database in case it was modified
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
                    # Try one more time
                    try:
                        job = db.query(Job).filter(Job.id == job_id).one_or_none()
                        if job:
                            job.status = "failed"
                            job.completed_at = datetime.now(timezone.utc)
                            if hasattr(job, 'error_message'):
                                job.error_message = str(e)
                            db.commit()
                            logger.info(f"Job {job_id} marked as failed (retry)")
                        else:
                            logger.error(f"Job {job_id} not found during retry")
                    except Exception as retry_error:
                        logger.error(f"Failed to update job status to failed on retry: {retry_error}", exc_info=True)
                        db.rollback()
                        # Last resort: create new session
                        try:
                            db2 = SessionLocal()
                            job2 = db2.query(Job).filter(Job.id == job_id).one_or_none()
                            if job2:
                                job2.status = "failed"
                                job2.completed_at = datetime.now(timezone.utc)
                                if hasattr(job2, 'error_message'):
                                    job2.error_message = str(e)
                                db2.commit()
                                logger.info(f"Job {job_id} marked as failed (new session)")
                            db2.close()
                        except Exception as last_error:
                            logger.error(f"Failed to update job status to failed with new session: {last_error}", exc_info=True)
        raise
    finally:
        # Final safety check: ensure job status is updated if task succeeded but status wasn't updated
        if task_succeeded:
            try:
                # Check if job status is still "running" - if so, update it
                final_check_db = SessionLocal()
                final_job = final_check_db.query(Job).filter(Job.id == job_id).one_or_none()
                if final_job and final_job.status == "running" and final_job.completed_at is None:
                    logger.warning(f"Job {job_id} still marked as running after task succeeded - updating now")
                    final_job.status = "succeeded"
                    final_job.completed_at = datetime.now(timezone.utc)
                    final_check_db.commit()
                    logger.info(f"Job {job_id} status corrected to succeeded in finally block")
                final_check_db.close()
            except Exception as final_error:
                logger.error(f"Error in finally block status check: {final_error}", exc_info=True)
        
        try:
            db.close()
        except Exception as close_error:
            logger.error(f"Error closing database connection: {close_error}")

