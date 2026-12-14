import os
import yaml
from typing import Dict, List, Tuple

from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.prom_sd import PromSDSync, default_prom_sd_dir
from ..tasks.provision import probe_exporter_port

DEFAULT_EXPORTER_PORT = 9187


def _ensure_dict(value) -> Dict:
    if isinstance(value, dict):
        return value
    return {}


def _determine_exporter_port(node: Node, default_port: int) -> int:
    """
    Determine the exporter port for a node.
    
    IMPORTANT: Do NOT use "port" label as it typically contains PostgreSQL port (5432),
    not the exporter port (9187). Only use exporter-specific labels.
    """
    labels = _ensure_dict(node.labels)
    preferred = None
    # Only check exporter-specific labels, NOT "port" which is PostgreSQL port
    for key in ("exporter_port", "postgres_exporter_port"):
        value = labels.get(key)
        if not value:
            continue
        preferred = value
        break

    try:
        preferred_port = int(preferred) if preferred is not None else default_port
    except (TypeError, ValueError):
        preferred_port = default_port
    
    # Ensure we're not using PostgreSQL port (5432) by mistake
    if preferred_port == 5432:
        print(f"   [WARN] Node {node.ip}: Detected PostgreSQL port (5432) in labels, ignoring and using default exporter port {default_port}")
        preferred_port = default_port

    # Probe the actual port by trying to connect (checks 9187, 9188, etc.)
    detected_port = probe_exporter_port(node.ip, preferred_port)
    if detected_port != preferred_port:
        print(f"   [INFO] Node {node.ip}: Port {preferred_port} not accessible, using detected port {detected_port}")
    
    # Final safety check: ensure we're not returning PostgreSQL port
    if detected_port == 5432:
        print(f"   [ERROR] Node {node.ip}: probe_exporter_port returned PostgreSQL port (5432), forcing default {default_port}")
        detected_port = default_port
    
    return detected_port


def _normalize_role(node: Node) -> str:
    labels = _ensure_dict(node.labels)
    raw_role = (node.role or labels.get("role") or "").lower()
    if raw_role in ("primary", "leader", "master"):
        return "primary"
    if raw_role in ("replica", "standby", "secondary", "follower"):
        return "replica"
    if raw_role in ("pgbouncer", "haproxy", "load_balancer", "proxysql", "etcd"):
        return raw_role if raw_role != "load_balancer" else "haproxy"
    return "unknown"


def _ip_from_etcd_entry(entry) -> str:
    if isinstance(entry, dict):
        return (entry.get("ip") or entry.get("host") or entry.get("hostname") or "").strip()
    if isinstance(entry, str):
        return entry.split(":")[0].strip()
    return ""


def _cluster_uses_patroni(cluster: Cluster, nodes: List[Node], cluster_labels: Dict) -> bool:
    if cluster_labels.get("patroni"):
        return True
    if "patroni" in (cluster.topology or "").lower():
        return True
    for node in nodes:
        labels = _ensure_dict(node.labels)
        if labels.get("patroni"):
            return True
    return False


def _collect_etcd_targets(
    cluster: Cluster,
    nodes: List[Node],
    cluster_labels: Dict,
    cluster_endpoints: Dict,
) -> Tuple[List[str], Dict[str, Dict[str, str]]]:
    """
    Build etcd scrape targets (native Prometheus metrics on :2379/metrics).
    Sources: labels.etcd_hosts, endpoints.etcd, node role=etcd, else Patroni primary IPs.
    """
    etcd_port = 2379
    try:
        etcd_port = int(cluster_labels.get("etcd_metrics_port") or cluster_labels.get("etcd_port") or 2379)
    except (TypeError, ValueError):
        etcd_port = 2379

    ips: List[str] = []
    raw_hosts = cluster_labels.get("etcd_hosts")
    if isinstance(raw_hosts, list):
        for entry in raw_hosts:
            ip = _ip_from_etcd_entry(entry)
            if ip:
                ips.append(ip)
    elif isinstance(raw_hosts, str) and raw_hosts.strip():
        for part in raw_hosts.split(","):
            ip = part.split(":")[0].strip()
            if ip:
                ips.append(ip)

    etcd_ep = cluster_endpoints.get("etcd") or cluster_endpoints.get("etcd_hosts")
    if isinstance(etcd_ep, list):
        for entry in etcd_ep:
            ip = _ip_from_etcd_entry(entry)
            if ip:
                ips.append(ip)
    elif isinstance(etcd_ep, str) and etcd_ep.strip():
        for part in etcd_ep.split(","):
            ip = part.split(":")[0].strip()
            if ip:
                ips.append(ip)

    for node in nodes:
        role = (node.role or "").lower()
        if role == "etcd" and node.ip:
            ips.append(node.ip)

    # Fallback only for Patroni clusters whose etcd members were not recorded explicitly.
    if not ips and _cluster_uses_patroni(cluster, nodes, cluster_labels):
        engine = (cluster.engine or "").lower()
        if "postgres" in engine or "timescale" in engine:
            for node in nodes:
                if node.ip and (node.role or "").lower() not in ("pgbouncer", "haproxy", "load_balancer"):
                    ips.append(node.ip)

    if not ips:
        return [], {}

    # Deduplicate preserving order
    seen = set()
    uniq_ips = []
    for ip in ips:
        if ip and ip not in seen:
            seen.add(ip)
            uniq_ips.append(ip)

    targets = [f"{ip}:{etcd_port}" for ip in uniq_ips]
    target_labels = {
        t: {"node_ip": t.split(":")[0], "node_role": "etcd"}
        for t in targets
    }
    return targets, target_labels


def _collect_proxysql_targets(
    nodes: List[Node],
    cluster_labels: Dict,
    cluster_endpoints: Dict,
) -> Tuple[List[str], Dict[str, Dict[str, str]]]:
    """ProxySQL Prometheus REST API default :6070/metrics (admin-restapi)."""
    try:
        metrics_port = int(cluster_labels.get("proxysql_metrics_port") or 6070)
    except (TypeError, ValueError):
        metrics_port = 6070

    ips: List[str] = []
    for node in nodes:
        role = (node.role or "").lower()
        if role == "proxysql" and node.ip:
            ips.append(node.ip)
        labels = _ensure_dict(node.labels)
        if labels.get("proxysql") and node.ip:
            ips.append(node.ip)

    for key in ("proxysql", "proxy"):
        ep = cluster_endpoints.get(key)
        if isinstance(ep, str) and ":" in ep:
            ips.append(ep.split(":")[0].strip())
        elif isinstance(ep, dict):
            ip = ep.get("ip") or ep.get("host")
            if ip:
                ips.append(str(ip))

    label_hosts = cluster_labels.get("proxysql_hosts")
    if isinstance(label_hosts, list):
        for entry in label_hosts:
            ip = _ip_from_etcd_entry(entry)
            if ip:
                ips.append(ip)

    seen = set()
    uniq = []
    for ip in ips:
        if ip and ip not in seen:
            seen.add(ip)
            uniq.append(ip)

    targets = [f"{ip}:{metrics_port}" for ip in uniq]
    target_labels = {
        t: {"node_ip": t.split(":")[0], "node_role": "proxysql"}
        for t in targets
    }
    return targets, target_labels


def refresh_cluster_targets(session: Session, cluster: Cluster, base_dir: str) -> Dict[str, any]:
    nodes: List[Node] = cluster.nodes or []
    cluster_endpoints = _ensure_dict(cluster.endpoints)
    cluster_labels = _ensure_dict(cluster.labels)
    
    # Check if this is a Redis cluster
    engine_lower = (cluster.engine or "").lower()
    is_redis = engine_lower.startswith("redis") or engine_lower == "valkey"
    is_mysql = engine_lower in ["mysql", "mariadb", "percona"] or "mysql" in engine_lower
    is_clickhouse = engine_lower == "clickhouse"
    is_mongodb = "mongodb" in engine_lower
    is_elasticsearch = engine_lower in ("elasticsearch", "opensearch") or "elasticsearch" in engine_lower
    
    # Check if we have any nodes or external services
    has_nodes = len(nodes) > 0
    has_pgbouncer = "pgbouncer" in cluster_endpoints or "pooler" in cluster_endpoints
    has_haproxy = any(key in cluster_endpoints for key in ["load_balancer", "internal_lb", "external_lb"])
    
    if not (has_nodes or has_pgbouncer or has_haproxy):
        return {
            "cluster_id": str(cluster.id),
            "updated": False,
            "reason": "No nodes or external services attached. Add nodes to this cluster (or configure PgBouncer/HAProxy endpoints) then sync again.",
        }

    # Handle Redis clusters
    if is_redis:
        return refresh_redis_cluster_targets(session, cluster, base_dir, nodes, cluster_labels)
    
    # Handle MySQL clusters
    if is_mysql:
        return refresh_mysql_cluster_targets(session, cluster, base_dir, nodes, cluster_labels)
    
    # Handle ClickHouse clusters
    if is_clickhouse:
        return refresh_clickhouse_cluster_targets(session, cluster, base_dir, nodes, cluster_labels)
    
    # Handle MongoDB clusters
    if is_mongodb:
        return refresh_mongodb_cluster_targets(session, cluster, base_dir, nodes, cluster_labels)

    # Handle Elasticsearch clusters (node_exporter until dedicated ES exporter is installed)
    if is_elasticsearch:
        return refresh_elasticsearch_cluster_targets(session, cluster, base_dir, nodes, cluster_labels)
    
    # Handle PostgreSQL clusters
    exporter_port_label = cluster_labels.get("postgres_exporter_port")
    try:
        default_port = int(exporter_port_label)
    except (TypeError, ValueError):
        default_port = DEFAULT_EXPORTER_PORT

    print(f"   [INFO] Refreshing Prometheus targets for cluster {cluster.name} ({cluster.id})")
    print(f"   [INFO] Default exporter port from cluster labels: {default_port}")
    
    # Process PostgreSQL nodes (postgres_exporter and node_exporter)
    targets: List[str] = []
    target_labels: Dict[str, Dict[str, str]] = {}
    haproxy_nodes_in_db: List[str] = []  # Track HAProxy nodes in database
    pgbouncer_nodes_in_db: List[str] = []  # Track PgBouncer nodes in database
    postgres_node_ips: List[str] = []  # Track PostgreSQL node IPs for node_exporter
    pgbouncer_exporter_targets: List[str] = []
    pgbouncer_exporter_target_labels: Dict[str, Dict[str, str]] = {}
    haproxy_exporter_targets: List[str] = []
    haproxy_exporter_target_labels: Dict[str, Dict[str, str]] = {}
    pgbouncer_exporter_port = int(cluster_labels.get("pgbouncer_exporter_port", 9127) or 9127)
    
    for node in nodes:
        node_role_lower = (node.role or "").lower()
        
        # Track HAProxy and PgBouncer nodes in database
        if node_role_lower in ["haproxy", "load_balancer"]:
            haproxy_nodes_in_db.append(node.ip)
            # Track for node_exporter (will be written together with PostgreSQL nodes)
            postgres_node_ips.append(node.ip)  # Add to list so it gets included in the final write
            haproxy_exporter_target = f"{node.ip}:9101"
            haproxy_exporter_targets.append(haproxy_exporter_target)
            haproxy_exporter_target_labels[haproxy_exporter_target] = {
                "node_ip": node.ip,
                "node_role": "haproxy",
            }
            print(f"   [INFO] ✅ Tracked HAProxy node for node_exporter and haproxy_exporter: {node.ip}")
            continue
        
        if node_role_lower in ["pgbouncer"]:
            pgbouncer_nodes_in_db.append(node.ip)
            # Track for node_exporter (will be written together with PostgreSQL nodes)
            postgres_node_ips.append(node.ip)  # Add to list so it gets included in the final write
            pgbouncer_target = f"{node.ip}:{pgbouncer_exporter_port}"
            pgbouncer_exporter_targets.append(pgbouncer_target)
            pgbouncer_exporter_target_labels[pgbouncer_target] = {
                "node_ip": node.ip,
                "node_role": "pgbouncer",
            }
            print(f"   [INFO] ✅ Tracked PgBouncer node for node_exporter + pgbouncer_exporter: {node.ip}")
            continue        
        # Regular PostgreSQL nodes
        port = _determine_exporter_port(node, default_port)
        target = f"{node.ip}:{port}"
        targets.append(target)
        role = _normalize_role(node)
        target_labels[target] = {"role": role}
        postgres_node_ips.append(node.ip)  # Track for node_exporter
        print(f"   [INFO] Node {node.ip}: Using port {port}, role: {role}")

    # Write postgres_exporter targets (use _postgres_targets.yml to avoid conflict with haproxy_targets.yml)
    if targets:
        print(f"   [INFO] Writing {len(targets)} postgres_exporter target(s) to service discovery file")
        prom_sd = PromSDSync(base_dir=base_dir)
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_postgres",
            targets=targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster": cluster.name,  # Dashboard uses 'cluster' label
                "cluster_name": cluster.name,  # Also include for backward compatibility
                "engine": cluster.engine,
            },
            target_labels=target_labels,
        )
        print(f"   [INFO] ✅ postgres_exporter service discovery file updated: cluster_{cluster.id}_postgres_targets.yml")
    
    # NOTE: Patroni targets are NOT added to Prometheus service discovery
    # Patroni REST API doesn't expose Prometheus metrics format (only JSON)
    # Patroni health and status are monitored directly via REST API from the backend
    # The postgres_exporter already provides PostgreSQL metrics which are managed by Patroni
    
    # Remove any existing Patroni targets file to prevent Prometheus from trying to scrape them
    prom_sd = PromSDSync(base_dir=base_dir)
    if prom_sd.remove_targets(f"cluster_{cluster.id}_patroni"):
        print(f"   [INFO] ✅ Removed Patroni targets file (Patroni is monitored via REST API, not Prometheus)")

    # Collect external PgBouncer / HAProxy BEFORE writing node_exporter (so they are included)
    pgbouncer_info = cluster_labels.get("pgbouncer", {})
    if isinstance(pgbouncer_info, dict):
        pgbouncer_ip = pgbouncer_info.get("node_ip")
        if pgbouncer_ip and pgbouncer_ip not in pgbouncer_nodes_in_db:
            is_external = pgbouncer_info.get("external_node", True)
            if is_external or pgbouncer_ip not in [n.ip for n in nodes]:
                if pgbouncer_ip not in postgres_node_ips:
                    postgres_node_ips.append(pgbouncer_ip)
                    print(f"   [INFO] ✅ Tracked external PgBouncer node for node_exporter: {pgbouncer_ip}")
                ext_port = int(
                    pgbouncer_info.get("exporter_port")
                    or pgbouncer_exporter_port
                    or 9127
                )
                pgbouncer_target = f"{pgbouncer_ip}:{ext_port}"
                if pgbouncer_target not in pgbouncer_exporter_targets:
                    pgbouncer_exporter_targets.append(pgbouncer_target)
                    pgbouncer_exporter_target_labels[pgbouncer_target] = {
                        "node_ip": pgbouncer_ip,
                        "node_role": "pgbouncer",
                    }
                    print(f"   [INFO] ✅ Added pgbouncer_exporter target for external PgBouncer: {pgbouncer_target}")

    # Also accept pooler/pgbouncer endpoint strings (host:port)
    for key in ("pgbouncer", "pooler"):
        endpoint = cluster_endpoints.get(key)
        if not endpoint or not isinstance(endpoint, str) or ":" not in endpoint:
            continue
        pool_ip = endpoint.split(":")[0].strip()
        if not pool_ip:
            continue
        if pool_ip not in postgres_node_ips:
            postgres_node_ips.append(pool_ip)
        pgbouncer_target = f"{pool_ip}:{pgbouncer_exporter_port}"
        if pgbouncer_target not in pgbouncer_exporter_targets:
            pgbouncer_exporter_targets.append(pgbouncer_target)
            pgbouncer_exporter_target_labels[pgbouncer_target] = {
                "node_ip": pool_ip,
                "node_role": "pgbouncer",
            }

    # labels.haproxy / labels.load_balancer (same pattern as pgbouncer)
    haproxy_info = cluster_labels.get("haproxy") or cluster_labels.get("load_balancer")
    if isinstance(haproxy_info, dict):
        haproxy_ip = haproxy_info.get("node_ip") or haproxy_info.get("ip")
        if haproxy_ip and haproxy_ip not in haproxy_nodes_in_db:
            if haproxy_ip not in postgres_node_ips:
                postgres_node_ips.append(haproxy_ip)
                print(f"   [INFO] ✅ Tracked HAProxy from labels for node_exporter: {haproxy_ip}")
            haproxy_exporter_target = f"{haproxy_ip}:9101"
            if haproxy_exporter_target not in haproxy_exporter_targets:
                haproxy_exporter_targets.append(haproxy_exporter_target)
                haproxy_exporter_target_labels[haproxy_exporter_target] = {
                    "node_ip": haproxy_ip,
                    "node_role": "haproxy",
                }
                print(f"   [INFO] ✅ Added haproxy_exporter target from labels: {haproxy_exporter_target}")

    haproxy_endpoints = []
    for key in ["load_balancer", "internal_lb", "external_lb", "haproxy"]:
        endpoint = cluster_endpoints.get(key)
        if endpoint:
            haproxy_endpoints.append(endpoint)

    for endpoint in haproxy_endpoints:
        ep = str(endpoint).strip()
        if not ep:
            continue
        haproxy_ip = ep.split(":")[0].strip() if ":" in ep else ep
        if not haproxy_ip or haproxy_ip in haproxy_nodes_in_db:
            continue
        if haproxy_ip not in postgres_node_ips:
            postgres_node_ips.append(haproxy_ip)
            print(f"   [INFO] ✅ Tracked external HAProxy node for node_exporter: {haproxy_ip}")
        haproxy_exporter_target = f"{haproxy_ip}:9101"
        if haproxy_exporter_target not in haproxy_exporter_targets:
            haproxy_exporter_targets.append(haproxy_exporter_target)
            haproxy_exporter_target_labels[haproxy_exporter_target] = {
                "node_ip": haproxy_ip,
                "node_role": "haproxy",
            }
            print(f"   [INFO] ✅ Added haproxy_exporter target for external HAProxy: {haproxy_exporter_target}")

    # etcd (Patroni DCS) — scrape native /metrics on client port 2379
    etcd_targets, etcd_target_labels = _collect_etcd_targets(cluster, nodes, cluster_labels, cluster_endpoints)
    for t in etcd_targets:
        ip = t.split(":")[0]
        if ip and ip not in postgres_node_ips:
            postgres_node_ips.append(ip)

    # Write node_exporter after all IPs (DB + external pooler/LB/etcd) are known
    if postgres_node_ips:
        node_exporter_targets = [f"{ip}:9100" for ip in postgres_node_ips]
        prom_sd = PromSDSync(base_dir=base_dir)
        node_exporter_target_labels = {}
        for target in node_exporter_targets:
            ip = target.split(":")[0]
            node = next((n for n in nodes if n.ip == ip), None)
            if node:
                role = _normalize_role(node)
            elif any(t.startswith(f"{ip}:") for t in pgbouncer_exporter_targets):
                role = "pgbouncer"
            elif any(t.startswith(f"{ip}:") for t in haproxy_exporter_targets):
                role = "haproxy"
            elif any(t.startswith(f"{ip}:") for t in etcd_targets):
                role = "etcd"
            else:
                role = "unknown"
            node_exporter_target_labels[target] = {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "node_exporter",
                "node_ip": ip,
                "node_role": role,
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
        print(f"   [INFO] ✅ Added {len(node_exporter_targets)} node_exporter target(s)")

    if pgbouncer_exporter_targets:
        prom_sd = PromSDSync(base_dir=base_dir)
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_pgbouncer",
            targets=pgbouncer_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "pgbouncer_exporter",
                "engine": cluster.engine or "postgresql",
            },
            target_labels=pgbouncer_exporter_target_labels,
        )
        print(f"   [INFO] ✅ Wrote {len(pgbouncer_exporter_targets)} pgbouncer_exporter target(s)")

    if haproxy_exporter_targets:
        prom_sd = PromSDSync(base_dir=base_dir)
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_haproxy",
            targets=haproxy_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "haproxy_exporter",
            },
            target_labels=haproxy_exporter_target_labels,
        )
        print(f"   [INFO] ✅ Wrote {len(haproxy_exporter_targets)} haproxy_exporter target(s)")

    if etcd_targets:
        prom_sd = PromSDSync(base_dir=base_dir)
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_etcd",
            targets=etcd_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "etcd",
                "engine": cluster.engine or "postgresql",
            },
            target_labels=etcd_target_labels,
        )
        print(f"   [INFO] ✅ Wrote {len(etcd_targets)} etcd metrics target(s)")

    total_targets = (
        len(targets)
        + len(pgbouncer_exporter_targets)
        + len(haproxy_exporter_targets)
        + len(etcd_targets)
    )
    return {
        "cluster_id": str(cluster.id),
        "updated": True,
        "target_count": total_targets,
        "targets": targets,
    }


def refresh_redis_cluster_targets(
    session: Session,
    cluster: Cluster,
    base_dir: str,
    nodes: List[Node],
    cluster_labels: Dict,
) -> Dict[str, any]:
    """Refresh Prometheus service discovery targets for Redis clusters"""
    print(f"   [INFO] Refreshing Prometheus targets for Redis cluster {cluster.name} ({cluster.id})")
    
    prom_sd = PromSDSync(base_dir=base_dir)
    
    # redis_exporter runs on port 9121 (default)
    redis_exporter_port = cluster_labels.get("redis_exporter_port", 9121)
    try:
        redis_exporter_port = int(redis_exporter_port)
    except (TypeError, ValueError):
        redis_exporter_port = 9121
    
    # Get all Redis nodes
    redis_exporter_targets = []
    node_exporter_targets = []
    
    for node in nodes:
        if node.ip:
            # Add redis_exporter target
            redis_exporter_target = f"{node.ip}:{redis_exporter_port}"
            redis_exporter_targets.append(redis_exporter_target)
            
            # Also add node_exporter target
            node_exporter_target = f"{node.ip}:9100"
            node_exporter_targets.append(node_exporter_target)
    
    # Write redis_exporter targets
    if redis_exporter_targets:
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
        print(f"   [INFO] ✅ Added {len(redis_exporter_targets)} redis_exporter target(s): {redis_exporter_targets}")
    else:
        print(f"   [WARN] No nodes found for redis_exporter service discovery")
    
    # Write node_exporter targets for Redis nodes
    if node_exporter_targets:
        node_exporter_target_labels = {}
        for target in node_exporter_targets:
            ip = target.split(':')[0]
            node = next((n for n in nodes if n.ip == ip), None)
            role = (node.role or "unknown").lower() if node else "unknown"
            node_exporter_target_labels[target] = {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "node_exporter",
                "node_ip": ip,
                "node_role": role,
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
        print(f"   [INFO] ✅ Added {len(node_exporter_targets)} node_exporter target(s) for Redis nodes: {node_exporter_targets}")
    
    total_targets = len(redis_exporter_targets) + len(node_exporter_targets)
    return {
        "cluster_id": str(cluster.id),
        "updated": True,
        "target_count": total_targets,
        "targets": redis_exporter_targets,
    }


def refresh_elasticsearch_cluster_targets(
    session: Session,
    cluster: Cluster,
    base_dir: str,
    nodes: List[Node],
    cluster_labels: Dict,
) -> Dict[str, any]:
    """Refresh Prometheus SD for Elasticsearch (node_exporter + optional ES exporter)."""
    print(f"   [INFO] Refreshing Prometheus targets for Elasticsearch cluster {cluster.name} ({cluster.id})")
    prom_sd = PromSDSync(base_dir=base_dir)
    es_exporter_port = int(cluster_labels.get("elasticsearch_exporter_port") or 9114)
    es_exporter_targets = []
    node_exporter_targets = []
    for node in nodes:
        if node.ip:
            es_exporter_targets.append(f"{node.ip}:{es_exporter_port}")
            node_exporter_targets.append(f"{node.ip}:9100")
    if es_exporter_targets:
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_elasticsearch",
            targets=es_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "elasticsearch_exporter",
                "engine": cluster.engine or "elasticsearch",
            },
        )
        print(f"   [INFO] ✅ Added {len(es_exporter_targets)} elasticsearch_exporter target(s)")
    if node_exporter_targets:
        target_labels = {}
        for t in node_exporter_targets:
            ip = t.split(":")[0]
            n = next((x for x in nodes if x.ip == ip), None)
            role = (n.role or "unknown").lower() if n else "unknown"
            target_labels[t] = {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "node_exporter",
                "node_ip": ip,
                "node_role": role,
            }
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_node_exporter",
            targets=node_exporter_targets,
            labels={"cluster_id": str(cluster.id), "cluster_name": cluster.name or str(cluster.id)},
            target_labels=target_labels,
        )
        print(f"   [INFO] ✅ Added {len(node_exporter_targets)} node_exporter target(s) for Elasticsearch nodes")
    return {
        "cluster_id": str(cluster.id),
        "updated": True,
        "target_count": len(es_exporter_targets) + len(node_exporter_targets),
        "targets": es_exporter_targets,
    }


def refresh_clickhouse_cluster_targets(
    session: Session,
    cluster: Cluster,
    base_dir: str,
    nodes: List[Node],
    cluster_labels: Dict,
) -> Dict[str, any]:
    """Refresh Prometheus service discovery targets for ClickHouse clusters"""
    print(f"   [INFO] Refreshing Prometheus targets for ClickHouse cluster {cluster.name} ({cluster.id})")
    prom_sd = PromSDSync(base_dir=base_dir)
    clickhouse_exporter_port = 9363
    clickhouse_exporter_targets = []
    node_exporter_targets = []
    for node in nodes:
        if node.ip:
            clickhouse_exporter_targets.append(f"{node.ip}:{clickhouse_exporter_port}")
            node_exporter_targets.append(f"{node.ip}:9100")
    if clickhouse_exporter_targets:
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_clickhouse",
            targets=clickhouse_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "clickhouse_exporter",
                "engine": cluster.engine or "clickhouse",
            },
        )
        print(f"   [INFO] ✅ Added {len(clickhouse_exporter_targets)} clickhouse_exporter target(s)")
    if node_exporter_targets:
        target_labels = {}
        for t in node_exporter_targets:
            ip = t.split(":")[0]
            n = next((x for x in nodes if x.ip == ip), None)
            role = (n.role or "unknown").lower() if n else "unknown"
            target_labels[t] = {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "node_exporter",
                "node_ip": ip,
                "node_role": role,
            }
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_node_exporter",
            targets=node_exporter_targets,
            labels={"cluster_id": str(cluster.id), "cluster_name": cluster.name or str(cluster.id)},
            target_labels=target_labels,
        )
        print(f"   [INFO] ✅ Added {len(node_exporter_targets)} node_exporter target(s) for ClickHouse nodes")
    return {
        "cluster_id": str(cluster.id),
        "updated": True,
        "target_count": len(clickhouse_exporter_targets) + len(node_exporter_targets),
        "targets": clickhouse_exporter_targets,
    }


def refresh_mongodb_cluster_targets(
    session: Session,
    cluster: Cluster,
    base_dir: str,
    nodes: List[Node],
    cluster_labels: Dict,
) -> Dict[str, any]:
    """Refresh Prometheus service discovery targets for MongoDB clusters"""
    print(f"   [INFO] Refreshing Prometheus targets for MongoDB cluster {cluster.name} ({cluster.id})")
    prom_sd = PromSDSync(base_dir=base_dir)
    mongodb_exporter_port = int(cluster_labels.get("mongodb_exporter_port", 9216))
    mongodb_exporter_targets = []
    node_exporter_targets = []
    for node in nodes:
        if node.ip:
            mongodb_exporter_targets.append(f"{node.ip}:{mongodb_exporter_port}")
            node_exporter_targets.append(f"{node.ip}:9100")
    if mongodb_exporter_targets:
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_mongodb",
            targets=mongodb_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "mongodb_exporter",
                "engine": cluster.engine or "mongodb",
            },
        )
        print(f"   [INFO] ✅ Added {len(mongodb_exporter_targets)} mongodb_exporter target(s)")
    if node_exporter_targets:
        target_labels = {}
        for t in node_exporter_targets:
            ip = t.split(":")[0]
            n = next((x for x in nodes if x.ip == ip), None)
            role = (n.role or "unknown").lower() if n else "unknown"
            target_labels[t] = {
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "node_exporter",
                "node_ip": ip,
                "node_role": role,
            }
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_node_exporter",
            targets=node_exporter_targets,
            labels={"cluster_id": str(cluster.id), "cluster_name": cluster.name or str(cluster.id)},
            target_labels=target_labels,
        )
        print(f"   [INFO] ✅ Added {len(node_exporter_targets)} node_exporter target(s) for MongoDB nodes")
    return {
        "cluster_id": str(cluster.id),
        "updated": True,
        "target_count": len(mongodb_exporter_targets) + len(node_exporter_targets),
        "targets": mongodb_exporter_targets,
    }


def refresh_mysql_cluster_targets(
    session: Session,
    cluster: Cluster,
    base_dir: str,
    nodes: List[Node],
    cluster_labels: Dict,
) -> Dict[str, any]:
    """Refresh Prometheus service discovery targets for MySQL clusters"""
    print(f"   [INFO] Refreshing Prometheus targets for MySQL cluster {cluster.name} ({cluster.id})")
    
    prom_sd = PromSDSync(base_dir=base_dir)
    
    # mysql_exporter runs on port 9104 (default)
    mysql_exporter_port = cluster_labels.get("mysql_exporter_port", 9104)
    try:
        mysql_exporter_port = int(mysql_exporter_port)
    except (TypeError, ValueError):
        mysql_exporter_port = 9104
    
    # Get all MySQL nodes
    mysql_exporter_targets = []
    node_exporter_targets = []
    target_labels: Dict[str, Dict[str, str]] = {}
    
    cluster_endpoints = _ensure_dict(cluster.endpoints)
    proxysql_targets, proxysql_target_labels = _collect_proxysql_targets(
        nodes, cluster_labels, cluster_endpoints
    )

    # HAProxy co-located or dedicated (labels / endpoints / node role / node.labels.haproxy)
    haproxy_exporter_targets: List[str] = []
    haproxy_exporter_target_labels: Dict[str, Dict[str, str]] = {}
    haproxy_ips: List[str] = []
    for node in nodes:
        if not node.ip:
            continue
        nlab = _ensure_dict(node.labels)
        role_l = (node.role or "").lower()
        if role_l in ("haproxy", "load_balancer") or nlab.get("haproxy"):
            haproxy_ips.append(node.ip)
    for key in ("haproxy_hosts",):
        hosts = cluster_labels.get(key)
        if isinstance(hosts, list):
            for entry in hosts:
                ip = _ip_from_etcd_entry(entry) if not isinstance(entry, str) else entry
                if isinstance(entry, dict):
                    ip = entry.get("ip") or entry.get("host") or ip
                if ip:
                    haproxy_ips.append(str(ip))
    ha_info = cluster_labels.get("haproxy") or cluster_labels.get("load_balancer")
    if isinstance(ha_info, dict):
        hip = ha_info.get("node_ip") or ha_info.get("ip")
        if hip:
            haproxy_ips.append(str(hip))
    for key in ("load_balancer", "internal_lb", "external_lb", "haproxy"):
        ep = cluster_endpoints.get(key)
        if isinstance(ep, str) and ep:
            haproxy_ips.append(ep.split(":")[0].strip())
    seen_ha = set()
    for hip in haproxy_ips:
        if not hip or hip in seen_ha:
            continue
        seen_ha.add(hip)
        t = f"{hip}:9101"
        haproxy_exporter_targets.append(t)
        haproxy_exporter_target_labels[t] = {"node_ip": hip, "node_role": "haproxy"}

    for node in nodes:
        if node.ip:
            # Determine role
            node_role_lower = (node.role or "").lower()
            if node_role_lower in ("proxysql", "haproxy", "load_balancer"):
                # Infra nodes: still scrape node_exporter; skip mysqld_exporter
                node_exporter_targets.append(f"{node.ip}:9100")
                continue
            role = "primary" if node_role_lower in ["primary", "master"] else "replica"
            
            # Get exporter port from node labels if available
            node_labels = _ensure_dict(node.labels)
            node_exporter_port = node_labels.get("mysql_exporter_port") or node_labels.get("exporter_port")
            if node_exporter_port:
                try:
                    preferred_port = int(node_exporter_port)
                except (TypeError, ValueError):
                    preferred_port = mysql_exporter_port
            else:
                preferred_port = mysql_exporter_port
            
            # Probe the actual port by trying to connect (checks 9104, 32865, 9105, etc.)
            # MySQL exporter might be running on a different port than configured
            # Also check for random ports (if exporter uses --web.listen-address=:0)
            import socket
            mysql_port_candidates = [preferred_port, 9104, 46487, 32865, 37859, 9105]
            # Don't include 3306 as it's MySQL port, not exporter port
            detected_port = preferred_port
            
            # Try to detect port by checking if /metrics endpoint responds
            for port in mysql_port_candidates:
                try:
                    # Try HTTP connection to /metrics endpoint
                    import urllib.request
                    import urllib.error
                    try:
                        with urllib.request.urlopen(f"http://{node.ip}:{port}/metrics", timeout=2.0) as response:
                            if response.status == 200:
                                detected_port = port
                                if detected_port != preferred_port:
                                    print(f"   [INFO] Node {node.ip}: MySQL exporter port {preferred_port} not accessible, using detected port {detected_port}")
                                break
                    except (urllib.error.URLError, urllib.error.HTTPError, OSError):
                        # Try TCP connection as fallback
                        try:
                            with socket.create_connection((node.ip, port), timeout=2.0):
                                detected_port = port
                                if detected_port != preferred_port:
                                    print(f"   [INFO] Node {node.ip}: MySQL exporter port {preferred_port} not accessible, using detected port {detected_port}")
                                break
                        except (OSError, socket.error):
                            continue
                except Exception as e:
                    print(f"   [WARN] Node {node.ip}: Error probing port {port}: {e}")
                    continue
            
            # If still not found, try to get port from SSH (for random ports like 37859)
            if detected_port == preferred_port:
                # Try to get port from SSH command (check netstat or ss)
                try:
                    import paramiko
                    import os
                    # Get SSH config from environment or use default
                    ssh_user = os.getenv("SSH_USER", "ubuntu")
                    ssh_key_path = os.getenv("SSH_KEY_PATH", os.path.expanduser("~/.ssh/id_rsa"))
                    
                    ssh = paramiko.SSHClient()
                    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
                    try:
                        # Try with key file
                        if os.path.exists(ssh_key_path):
                            ssh.connect(node.ip, username=ssh_user, key_filename=ssh_key_path, timeout=5)
                        else:
                            # Try without key (use password or default key)
                            ssh.connect(node.ip, username=ssh_user, timeout=5)
                        
                        # Check netstat or ss for mysqld_exporter port
                        stdin, stdout, stderr = ssh.exec_command("sudo netstat -tpln 2>/dev/null | grep mysqld_exporter | awk '{print $4}' | cut -d: -f2 | head -1 || ss -tpln 2>/dev/null | grep mysqld_exporter | awk '{print $4}' | cut -d: -f2 | head -1 || echo ''")
                        port_output = stdout.read().decode().strip()
                        if port_output and port_output.isdigit():
                            detected_port = int(port_output)
                            print(f"   [INFO] Node {node.ip}: Detected MySQL exporter port {detected_port} via SSH")
                        ssh.close()
                    except Exception as e:
                        try:
                            ssh.close()
                        except:
                            pass
                        print(f"   [WARN] Node {node.ip}: Could not detect port via SSH: {e}")
                except ImportError:
                    print(f"   [WARN] paramiko not available, skipping SSH port detection")
                except Exception as e:
                    print(f"   [WARN] Node {node.ip}: Error in SSH port detection: {e}")
            
            node_mysql_port = detected_port
            
            # Add mysql_exporter target
            mysql_exporter_target = f"{node.ip}:{node_mysql_port}"
            mysql_exporter_targets.append(mysql_exporter_target)
            target_labels[mysql_exporter_target] = {"role": role}
            
            # Also add node_exporter target
            node_exporter_target = f"{node.ip}:9100"
            node_exporter_targets.append(node_exporter_target)
    
    # Write mysql_exporter targets (job name: cluster_*_mysql)
    if mysql_exporter_targets:
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_mysql",
            targets=mysql_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "mysqld_exporter",
                "engine": cluster.engine or "mysql",
            },
            target_labels=target_labels,
        )
        print(f"   [INFO] ✅ Added {len(mysql_exporter_targets)} mysql_exporter target(s): {mysql_exporter_targets}")
    else:
        print(f"   [WARN] No nodes found for mysql_exporter service discovery")
    
    # Include ProxySQL hosts in node_exporter set
    for t in proxysql_targets:
        ip = t.split(":")[0]
        ne = f"{ip}:9100"
        if ne not in node_exporter_targets:
            node_exporter_targets.append(ne)

    # Write node_exporter targets for MySQL nodes
    if node_exporter_targets:
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_node_exporter",
            targets=node_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "node_exporter",
                "engine": cluster.engine or "mysql",
            },
        )
        print(f"   [INFO] ✅ Added {len(node_exporter_targets)} node_exporter target(s) for MySQL nodes")

    if proxysql_targets:
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_proxysql",
            targets=proxysql_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "proxysql",
                "engine": cluster.engine or "mysql",
            },
            target_labels=proxysql_target_labels,
        )
        print(f"   [INFO] ✅ Wrote {len(proxysql_targets)} ProxySQL metrics target(s)")

    for t in haproxy_exporter_targets:
        ip = t.split(":")[0]
        ne = f"{ip}:9100"
        if ne not in node_exporter_targets:
            node_exporter_targets.append(ne)
    if haproxy_exporter_targets:
        # Re-write node_exporter if we added HAProxy-only IPs after the first write
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_node_exporter",
            targets=node_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "node_exporter",
                "engine": cluster.engine or "mysql",
            },
        )
        prom_sd.write_targets(
            job_name=f"cluster_{cluster.id}_haproxy",
            targets=haproxy_exporter_targets,
            labels={
                "cluster_id": str(cluster.id),
                "cluster_name": cluster.name or str(cluster.id),
                "exporter": "haproxy_exporter",
                "engine": cluster.engine or "mysql",
            },
            target_labels=haproxy_exporter_target_labels,
        )
        print(f"   [INFO] ✅ Wrote {len(haproxy_exporter_targets)} haproxy_exporter target(s)")
    
    return {
        "cluster_id": str(cluster.id),
        "updated": True,
        "target_count": (
            len(mysql_exporter_targets)
            + len(node_exporter_targets)
            + len(proxysql_targets)
            + len(haproxy_exporter_targets)
        ),
        "targets": (
            mysql_exporter_targets
            + node_exporter_targets
            + proxysql_targets
            + haproxy_exporter_targets
        ),
    }


def main():
    base_dir = default_prom_sd_dir()
    session: Session = SessionLocal()

    results = []
    try:
        clusters = session.query(Cluster).all()
        for cluster in clusters:
            result = refresh_cluster_targets(session, cluster, base_dir)
            results.append(result)
            if result.get("updated"):
                print(
                    f"[OK] cluster {cluster.name} ({cluster.id}) -> {result.get('target_count')} target(s) refreshed"
                )
            else:
                print(f"[SKIP] cluster {cluster.name} ({cluster.id}): {result.get('reason')}")
    finally:
        session.close()

    updated = sum(1 for r in results if r.get("updated"))
    print(f"\nSummary: {updated}/{len(results)} cluster(s) refreshed")


if __name__ == "__main__":
    main()


