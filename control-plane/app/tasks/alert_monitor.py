"""
Celery tasks for Alert Monitoring and Resource Usage Alerts.
"""
import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
from uuid import uuid4

from sqlalchemy.orm import Session

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import (
    AlertRule, AlertInstance, ResourceThreshold, Cluster, Node,
    WebhookEndpoint, Job,
)
from ..services.prometheus_client import PrometheusClient

logger = logging.getLogger(__name__)


# Prometheus queries for different metrics
METRIC_QUERIES = {
    "cpu_usage": '100 - (avg by (instance) (irate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)',
    "memory_usage": '(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100',
    "disk_usage": '(1 - (node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"})) * 100',
    "connections": '(dbone:pg:connections or pg_stat_activity_count)',
    "active_connections": 'pg_stat_activity_count{state="active"}',
    "replication_lag": '(dbone:pg:replication_lag_seconds or pg_replication_lag_seconds or pg_replication_lag)',
    "transaction_rate": '(dbone:pg:qps or (rate(pg_stat_database_xact_commit[5m]) + rate(pg_stat_database_xact_rollback[5m])))',
    "cache_hit_ratio": '((dbone:pg:cache_hit_ratio or (pg_stat_database_blks_hit / (pg_stat_database_blks_hit + pg_stat_database_blks_read + 1e-9))) * 100)',
    "deadlocks": 'rate(pg_stat_database_deadlocks[5m])',
    "locks_waiting": 'pg_stat_activity_count{wait_event_type="Lock"}',
    "freeable_memory_mb": 'node_memory_MemAvailable_bytes / 1024 / 1024',
    "swap_mb": '(node_memory_SwapTotal_bytes - node_memory_SwapFree_bytes) / 1024 / 1024',
    "temp_files": 'rate(pg_stat_database_temp_files[5m])',
    "mysql_up": "mysql_up{}",
    "mysql_galera_wsrep_ready": "mysql_global_status_wsrep_ready{}",
    "mysql_galera_local_state": "mysql_global_status_wsrep_local_state{}",
    "mysql_galera_cluster_size": "mysql_global_status_wsrep_cluster_size{}",
    "mysql_connections": '100 * mysql_global_status_threads_connected{} / (mysql_global_variables_max_connections{} + 0.001)',
    "mysql_replication_lag": 'mysql_slave_status_seconds_behind_master{}',
    "mysql_slow_queries": 'rate(mysql_global_status_slow_queries[5m])',
    "mysql_buffer_pool_hit": '(1 - (rate(mysql_global_status_innodb_buffer_pool_reads[5m]) / (rate(mysql_global_status_innodb_buffer_pool_read_requests[5m]) + 1e-9))) * 100',
    "mysql_deadlocks": 'rate(mysql_global_status_innodb_deadlocks[5m])',
    "mysql_aborted_connects": 'rate(mysql_global_status_aborted_connects[5m])',
    "mongodb_connections": '100 * mongodb_ss_connections{conn_type="current"} / (mongodb_ss_connections{conn_type="current"} + mongodb_ss_connections{conn_type="available"} + 0.001)',
    "mongodb_wiredtiger_cache": '100 * mongodb_ss_wt_cache_bytes_currently_in_the_cache{} / (mongodb_ss_wt_cache_maximum_bytes_configured{} + 0.001)',
    "mongodb_replication_lag": 'max(mongodb_mongod_replset_member_replication_lag{})',
    "mongodb_queued_ops": 'sum(mongodb_mongod_global_lock_current_queue) or sum(mongodb_ss_globalLock_currentQueue_total)',
    "clickhouse_connections": 'ClickHouseMetrics_TCPConnection{}',
    "clickhouse_replication_lag": 'max(ClickHouseAsyncMetrics_ReplicasMaxAbsoluteDelay{})',
    "redis_memory": '100 * redis_memory_used_bytes{} / (redis_memory_max_bytes{} + 0.001)',
    "redis_clients": '100 * redis_connected_clients{} / (redis_config_maxclients{} + 0.001)',
    "redis_evicted_keys": 'rate(redis_evicted_keys_total[5m])',
    "redis_rejected_connections": 'rate(redis_rejected_connections_total[5m])',
    "redis_fragmentation": 'redis_memory_fragmentation_ratio',
    "redis_hit_ratio": '100 * rate(redis_keyspace_hits_total[5m]) / (rate(redis_keyspace_hits_total[5m]) + rate(redis_keyspace_misses_total[5m]) + 1e-9)',
    "redis_replica_lag": 'max(redis_master_last_io_seconds_ago)',
}


def _parse_window_time(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def clusters_in_maintenance(db: Session, now: Optional[datetime] = None) -> set:
    """Cluster IDs whose maintenance window covers `now`."""
    now = now or datetime.now(timezone.utc)
    ids = set()
    jobs = db.query(Job).filter(
        Job.type.in_(["change_plan", "node_action:schedule_maintenance"]),
        Job.status.in_(["planned", "scheduled", "queued", "succeeded"]),
    ).all()
    for job in jobs:
        payload = job.payload if isinstance(job.payload, dict) else {}
        if job.type == "change_plan" and payload.get("change_type") not in (None, "maintenance"):
            continue
        schedule = payload.get("schedule") if isinstance(payload.get("schedule"), dict) else payload
        start = _parse_window_time(schedule.get("window_start"))
        end = _parse_window_time(schedule.get("window_end"))
        if start and end and start <= now <= end and job.cluster_id:
            ids.add(str(job.cluster_id))
    return ids


def _silence_firing_alerts(db: Session, cluster_ids: set) -> int:
    if not cluster_ids:
        return 0
    alerts = db.query(AlertInstance).filter(
        AlertInstance.cluster_id.in_(list(cluster_ids)),
        AlertInstance.status == "firing",
    ).all()
    now = datetime.now(timezone.utc)
    for alert in alerts:
        alert.status = "resolved"
        alert.resolved_at = now
        note = " (silenced: maintenance window)"
        if alert.message and note not in alert.message:
            alert.message = alert.message + note
    if alerts:
        db.commit()
    return len(alerts)


OFFLINE_NODE_STATES = frozenset({"offline", "stopped", "down"})
NODE_OFFLINE_RULE_NAME = "Database node offline"
_OFFLINE_MSG_MARKER = "stopped (state=offline)"


def _offline_rule_for_cluster(db: Session, cluster: Cluster) -> Optional[AlertRule]:
    """Prefer seeded MySQL-down rule; otherwise create a cluster-local offline rule."""
    engine = (cluster.engine or "").lower()
    preferred = [NODE_OFFLINE_RULE_NAME]
    if engine in ("mysql", "mariadb", "percona") or engine.startswith("mysql"):
        preferred.insert(0, "MySQL instance down")

    for name in preferred:
        rule = (
            db.query(AlertRule)
            .filter(
                AlertRule.cluster_id == cluster.id,
                AlertRule.name == name,
                AlertRule.enabled == True,  # noqa: E712
            )
            .first()
        )
        if rule is not None:
            return rule

    metric = "mysql_up"
    if engine.startswith("postgres") or engine in ("timescaledb", "pgedge"):
        metric = "connections"
    elif "redis" in engine or "valkey" in engine:
        metric = "redis_memory"

    rule = AlertRule(
        cluster_id=cluster.id,
        name=NODE_OFFLINE_RULE_NAME,
        description="Fired when a node is marked offline (stop_node / sync)",
        metric=metric,
        condition="lt",
        threshold=1.0,
        duration_seconds=0,
        severity="critical",
        enabled=True,
        labels={"source": "node_state", "engine": engine},
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


def fire_node_offline_alert(db: Session, cluster: Cluster, node: Node, *, notify: bool = True) -> bool:
    """Create/update a firing AlertInstance so Active Alerts + header bell show immediately."""
    rule = _offline_rule_for_cluster(db, cluster)
    if rule is None:
        return False
    host = node.hostname or node.ip or str(node.id)
    token = f" on {host}"
    existing = (
        db.query(AlertInstance)
        .filter(
            AlertInstance.rule_id == rule.id,
            AlertInstance.cluster_id == cluster.id,
            AlertInstance.status.in_(["firing", "pending"]),
            AlertInstance.message.like(f"%{token}"),
        )
        .first()
    )
    if existing is None and node.id is not None:
        existing = (
            db.query(AlertInstance)
            .filter(
                AlertInstance.rule_id == rule.id,
                AlertInstance.cluster_id == cluster.id,
                AlertInstance.node_id == node.id,
                AlertInstance.status.in_(["firing", "pending"]),
            )
            .first()
        )
    message = f"Node {host} {_OFFLINE_MSG_MARKER}{token}"
    now = datetime.now(timezone.utc)
    if existing is not None:
        existing.status = "firing"
        existing.node_id = node.id
        existing.current_value = 0.0
        existing.message = message
        existing.fired_at = existing.fired_at or now
        existing.resolved_at = None
        db.commit()
        return False

    alert = AlertInstance(
        id=str(uuid4()),
        rule_id=rule.id,
        cluster_id=cluster.id,
        node_id=node.id,
        status="firing",
        current_value=0.0,
        message=message,
        fired_at=now,
    )
    db.add(alert)
    db.commit()
    if notify:
        try:
            _send_alert_notification(alert, rule, db)
        except Exception as notify_exc:
            logger.warning("Alert notification failed for offline node %s: %s", host, notify_exc)
    return True


def resolve_node_offline_alert(db: Session, cluster: Cluster, node: Node) -> int:
    """Resolve stop/offline AlertInstances after start_node or when state recovers."""
    host = node.hostname or node.ip or str(node.id)
    token = f" on {host}"
    rows = (
        db.query(AlertInstance)
        .filter(
            AlertInstance.cluster_id == cluster.id,
            AlertInstance.status.in_(["firing", "pending"]),
        )
        .all()
    )
    now = datetime.now(timezone.utc)
    resolved = 0
    for alert in rows:
        msg = alert.message or ""
        by_node = alert.node_id is not None and str(alert.node_id) == str(node.id) and _OFFLINE_MSG_MARKER in msg
        by_msg = token in msg and _OFFLINE_MSG_MARKER in msg
        if not (by_node or by_msg):
            continue
        alert.status = "resolved"
        alert.resolved_at = now
        resolved += 1
    if resolved:
        db.commit()
    return resolved


def sync_offline_node_alerts(db: Session, cluster_id: Optional[str] = None) -> Dict[str, int]:
    """
    Mirror Node.state offline/stopped/down into AlertInstance rows.

    Active Alerts tab + topbar bell only read /alerts/instances — not Prometheus /alarms.
    Call this on list + periodic check so a stopped node shows up without waiting for Prom rules.
    """
    try:
        from ..services.alert_rule_seed import ensure_default_alert_rules
        ensure_default_alert_rules(db)
    except Exception as seed_err:
        logger.error("Failed seeding rules before offline sync: %s", seed_err)

    silenced = clusters_in_maintenance(db)
    q = db.query(Node)
    if cluster_id:
        q = q.filter(Node.cluster_id == cluster_id)
    nodes = q.all()

    created = 0
    refreshed = 0
    resolved = 0
    cluster_cache: Dict[str, Cluster] = {}

    def _cluster(cid) -> Optional[Cluster]:
        key = str(cid)
        if key not in cluster_cache:
            cluster_cache[key] = db.query(Cluster).filter(Cluster.id == cid).first()
        return cluster_cache.get(key)

    for node in nodes:
        cluster = _cluster(node.cluster_id)
        if cluster is None:
            continue
        if str(cluster.id) in silenced:
            continue
        labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        # Platform self-monitor / register-only entries are not ops DB nodes.
        if labels.get("platform_database") is True:
            resolved += resolve_node_offline_alert(db, cluster, node)
            continue
        host = (node.hostname or node.ip or "").strip().lower()
        if host in {"127.0.0.1", "localhost", "::1"}:
            continue
        state = str(node.state or "").lower()
        if state in OFFLINE_NODE_STATES:
            was_new = fire_node_offline_alert(db, cluster, node, notify=False)
            if was_new:
                created += 1
            else:
                refreshed += 1
        else:
            resolved += resolve_node_offline_alert(db, cluster, node)

    if created or resolved:
        logger.info(
            "Offline node alert sync: created=%s refreshed=%s resolved=%s cluster_id=%s",
            created, refreshed, resolved, cluster_id,
        )
    return {"created": created, "refreshed": refreshed, "resolved": resolved}


@celery_app.task(name="tasks.alert_monitor.check_alerts")
def check_alerts() -> Dict[str, Any]:
    """Check all alert rules and fire alerts as needed."""
    db: Session = SessionLocal()
    
    try:
        print("🔔 Running alert check...")
        try:
            from ..services.alert_rule_seed import ensure_default_alert_rules
            from ..services.analysis_rule_seed import ensure_default_analysis_rules
            seeded = ensure_default_alert_rules(db)
            if seeded:
                print(f"   Seeded {seeded} default alert rule(s)")
            analysis_seeded = ensure_default_analysis_rules(db)
            if analysis_seeded:
                print(f"   Seeded {analysis_seeded} default analysis rule(s)")
        except Exception as seed_err:
            logger.error(f"Failed to seed default alert/analysis rules: {seed_err}")
        silenced = clusters_in_maintenance(db)
        silenced_count = _silence_firing_alerts(db, silenced)
        if silenced:
            print(f"   Maintenance silence active for {len(silenced)} cluster(s), resolved {silenced_count} firing alert(s)")

        offline_sync = sync_offline_node_alerts(db)
        if offline_sync.get("created") or offline_sync.get("resolved"):
            print(
                f"   Offline node sync: created={offline_sync.get('created')} "
                f"resolved={offline_sync.get('resolved')}"
            )
        
        # Get all enabled alert rules
        rules = db.query(AlertRule).filter(AlertRule.enabled == True).all()
        
        if not rules:
            print("   No active alert rules")
            return {"alerts_checked": 0, "alerts_fired": offline_sync.get("created", 0)}
        
        alerts_fired = int(offline_sync.get("created") or 0)
        alerts_resolved = int(offline_sync.get("resolved") or 0)
        
        for rule in rules:
            try:
                result = _check_rule(rule, db, silenced)
                if result.get("fired"):
                    alerts_fired += 1
                if result.get("resolved"):
                    alerts_resolved += 1
            except Exception as e:
                logger.error(f"Error checking rule {rule.name}: {e}")
        
        print(f"✅ Alert check completed: {len(rules)} rules, {alerts_fired} fired, {alerts_resolved} resolved")
        
        return {
            "alerts_checked": len(rules),
            "alerts_fired": alerts_fired,
            "alerts_resolved": alerts_resolved,
            "offline_sync": offline_sync,
        }
        
    finally:
        db.close()


@celery_app.task(name="tasks.alert_monitor.check_resource_thresholds")
def check_resource_thresholds() -> Dict[str, Any]:
    """Check resource usage against defined thresholds."""
    db: Session = SessionLocal()
    
    try:
        print("📊 Checking resource thresholds...")
        silenced = clusters_in_maintenance(db)
        _silence_firing_alerts(db, silenced)
        
        # Get all clusters
        clusters = db.query(Cluster).filter(Cluster.status == "ready").all()
        silenced = clusters_in_maintenance(db)
        
        alerts_fired = 0
        
        for cluster in clusters:
            if str(cluster.id) in silenced:
                continue
            try:
                result = _check_cluster_resources(cluster, db)
                alerts_fired += result.get("alerts_fired", 0)
            except Exception as e:
                logger.error(f"Error checking cluster {cluster.name}: {e}")
        
        print(f"✅ Resource check completed: {len(clusters)} clusters, {alerts_fired} alerts")
        
        return {
            "clusters_checked": len(clusters),
            "alerts_fired": alerts_fired,
        }
        
    finally:
        db.close()


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _cloud_metric_samples(cluster: Cluster, db: Session) -> Optional[Dict[str, Dict[str, Optional[float]]]]:
    """CloudWatch samples keyed by RDS instance. None means this cluster is not cloud-managed."""
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") != "cloud_managed":
        return None
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    host = ""
    role = "primary"
    for node in nodes:
        node_role = str(node.role or "").lower()
        if node_role in ("primary", "leader", "master", "writer"):
            host = node.hostname or node.ip or ""
            role = node.role or "primary"
            break
    if not host and nodes:
        host = nodes[0].hostname or nodes[0].ip or ""
        role = nodes[0].role or "primary"
    from ..services.cloud_host_metrics import snapshot_for_cluster

    snapshot = snapshot_for_cluster(cluster, host, role)
    if snapshot.get("status") != "ok":
        logger.warning("CloudWatch snapshot unavailable for %s: %s", cluster.name, snapshot.get("message"))
        return {}
    identity = snapshot.get("identity") or {}
    disk = identity.get("disk_used_percent")
    samples: Dict[str, Dict[str, Optional[float]]] = {}
    for instance in identity.get("instances") or []:
        name = str(instance.get("id") or "instance")
        lag = instance.get("replica_lag_ms")
        free_memory = instance.get("free_memory")
        local_storage = instance.get("free_local_storage")
        swap = instance.get("swap_bytes")
        samples[name] = {
            "cpu_usage": instance.get("cpu_used"),
            "memory_usage": instance.get("memory_used"),
            "disk_usage": instance.get("disk_used") if instance.get("disk_used") is not None else disk,
            "freeable_memory_mb": None if free_memory is None else float(free_memory) / (1024 * 1024),
            "connections": instance.get("connections"),
            "replication_lag": None if lag is None else float(lag) / 1000.0,
            "transaction_rate": instance.get("commit_throughput"),
            "cache_hit_ratio": instance.get("cache_hit"),
            "deadlocks": instance.get("deadlocks"),
            "read_latency_ms": instance.get("read_latency_ms"),
            "write_latency_ms": instance.get("write_latency_ms"),
            "commit_latency_ms": instance.get("commit_latency_ms"),
            "disk_queue_depth": instance.get("disk_queue_depth"),
            "free_local_storage_gb": None if local_storage is None else float(local_storage) / (1024 ** 3),
            "swap_mb": None if swap is None else float(swap) / (1024 * 1024),
            "transaction_id_age": instance.get("transaction_id_age"),
        }
    return samples


def evaluate_cluster_alert_rules(cluster_id: str, db: Session) -> None:
    """Evaluate one cluster's rules. Cloud clusters read CloudWatch, not node_exporter."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if cluster is None:
        return
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") != "cloud_managed":
        return
    silenced = clusters_in_maintenance(db)
    rules = db.query(AlertRule).filter(
        AlertRule.enabled == True,
        AlertRule.cluster_id == cluster.id,
    ).all()
    for rule in rules:
        try:
            _check_rule(rule, db, silenced)
        except Exception as exc:
            logger.error("Error checking rule %s: %s", rule.name, exc)


def _record_rule_observation(
    rule: AlertRule,
    instance: str,
    value: float,
    db: Session,
    silenced_clusters: set,
    result: Dict[str, Any],
    sample_seconds: int,
) -> None:
    """Fire after the condition has held for duration_seconds. A sample already covers sample_seconds."""
    condition_met = _evaluate_condition(value, rule.condition, rule.threshold)
    token = f" on {instance}"
    existing = db.query(AlertInstance).filter(
        AlertInstance.rule_id == rule.id,
        AlertInstance.status.in_(["firing", "pending"]),
        AlertInstance.message.like(f"%{token}"),
    ).first()
    if not condition_met:
        if existing is not None:
            existing.status = "resolved"
            existing.resolved_at = datetime.now(timezone.utc)
            existing.current_value = value
            result["resolved"] = True
            db.commit()
        return

    cluster_id = rule.cluster_id
    if cluster_id and str(cluster_id) in silenced_clusters:
        if existing is not None and existing.status == "firing":
            existing.status = "resolved"
            existing.resolved_at = datetime.now(timezone.utc)
            result["resolved"] = True
            db.commit()
        return

    now = datetime.now(timezone.utc)
    duration = max(0, int(rule.duration_seconds or 0))
    started = _aware(existing.fired_at) if existing is not None and existing.fired_at else now
    ready = duration <= max(0, sample_seconds) or (now - started).total_seconds() >= duration
    message = f"{rule.metric} is {value:.2f} ({rule.condition} {rule.threshold}){token}"
    if existing is not None and existing.status == "firing":
        existing.current_value = value
        existing.message = message
        db.commit()
        return
    if existing is not None and ready:
        existing.status = "firing"
        existing.current_value = value
        existing.message = message
        db.commit()
        _send_alert_notification(existing, rule, db)
        result["fired"] = True
        logger.info("Alert fired: %s on %s - %s", rule.name, instance, message)
        return
    if existing is not None:
        existing.current_value = value
        existing.message = message
        db.commit()
        return

    alert = AlertInstance(
        id=str(uuid4()),
        rule_id=str(rule.id),
        cluster_id=rule.cluster_id,
        node_id=None,
        status="firing" if ready else "pending",
        current_value=value,
        message=message,
        fired_at=now,
    )
    db.add(alert)
    db.commit()
    if ready:
        _send_alert_notification(alert, rule, db)
        result["fired"] = True
        logger.info("Alert fired: %s on %s - %s", rule.name, instance, message)


def _check_rule(rule: AlertRule, db: Session, silenced_clusters: Optional[set] = None) -> Dict[str, Any]:
    """Check a single alert rule."""
    result = {"fired": False, "resolved": False}
    silenced_clusters = silenced_clusters or set()
    if rule.cluster_id and str(rule.cluster_id) in silenced_clusters:
        return result

    if rule.cluster_id:
        cluster = db.query(Cluster).filter(Cluster.id == rule.cluster_id).first()
        if cluster is not None:
            samples = _cloud_metric_samples(cluster, db)
            if samples is not None:
                seen = False
                for instance_name, metrics in samples.items():
                    raw = metrics.get(rule.metric)
                    if raw is None:
                        continue
                    seen = True
                    _record_rule_observation(
                        rule, instance_name, float(raw), db, silenced_clusters, result, sample_seconds=60,
                    )
                if not seen:
                    logger.warning("CloudWatch has no %s sample for rule %s", rule.metric, rule.name)
                return result
    
    # Get Prometheus query for this metric
    query = METRIC_QUERIES.get(rule.metric)
    if not query:
        logger.warning(f"No query defined for metric: {rule.metric}")
        return result
    
    # If rule is cluster-specific, filter by cluster
    if rule.cluster_id:
        cluster = db.query(Cluster).filter(Cluster.id == rule.cluster_id).first()
        if not cluster:
            return result
        
        # Get node IPs for this cluster
        nodes = db.query(Node).filter(Node.cluster_id == rule.cluster_id).all()
        node_ips = [n.ip for n in nodes if n.ip]
        
        if node_ips:
            # Match node_exporter and the database exporters used by each engine.
            ports = "9100|9104|9121|9187|9188|9216|9363"
            instances = "|".join(
                f"{ip.replace('.', '[.]')}:({ports})" for ip in node_ips
            )
            
            # For queries that already have label selectors, add instance to existing selectors
            # For queries without selectors, add instance filter to each metric
            if "{" in query:
                # Query has label selectors, add instance to each selector block
                import re
                # Find all {selector} blocks and add instance filter
                def add_instance_to_selector(match):
                    selector = match.group(1)
                    # Check if instance filter already exists
                    if 'instance=' not in selector:
                        # Add instance filter before closing brace
                        if selector and not selector.endswith(','):
                            selector += ','
                        return '{' + selector + f'instance=~"{instances}"}}'
                    return match.group(0)
                
                query = re.sub(r'\{([^}]*)\}', add_instance_to_selector, query)
            else:
                # Query has no label selectors, add instance filter to each metric
                # For queries like "(1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)) * 100"
                # we need to add {instance=~"...} to each node_* metric
                import re
                # Add instance filter to node_* metrics that don't already have selectors
                query = re.sub(
                    r'(node_\w+)(?=\s|/|\*|\)|\[)',
                    rf'\1{{instance=~"{instances}"}}',
                    query
                )
            logger.debug(f"Filtering query by instances: {instances}, final query: {query}")
        else:
            logger.warning(f"No node IPs found for cluster {rule.cluster_id}")
    
    try:
        # Query Prometheus using synchronous wrapper
        prom_client = PrometheusClient()
        query_result = prom_client.query_sync(query)
        
        # Extract values from query result
        values = {}
        if query_result and query_result.get("status") == "success":
            data = query_result.get("data", {})
            results = data.get("result", [])
            logger.debug(f"Prometheus query returned {len(results)} results for rule {rule.name}")
            for item in results:
                metric = item.get("metric", {})
                value = item.get("value", [None, None])
                # Extract instance from metric labels
                # Try different possible label names for instance
                instance = (
                    metric.get("instance") or 
                    metric.get("host") or 
                    metric.get("node") or
                    str(metric.get("__name__", ""))
                )
                if instance and len(value) >= 2:
                    try:
                        values[instance] = float(value[1])
                        logger.debug(f"  Instance {instance}: {values[instance]:.2f}")
                    except (ValueError, TypeError):
                        values[instance] = None
                else:
                    logger.warning(f"  Could not extract instance from metric: {metric}, value: {value}")
        else:
            logger.warning(f"Prometheus query failed for rule {rule.name}: {query_result}")
        
        if not values:
            logger.warning(f"No values returned from Prometheus for rule {rule.name} (query: {query})")
            return result
        
        # Check each value against threshold
        for instance, value in values.items():
            if value is None:
                continue
            
            # Evaluate condition
            condition_met = _evaluate_condition(value, rule.condition, rule.threshold)
            logger.debug(f"Rule {rule.name}: value={value:.2f}, condition={rule.condition}, threshold={rule.threshold}, met={condition_met}")
            
            _record_rule_observation(
                rule, instance, value, db, silenced_clusters, result, sample_seconds=30,
            )
        
    except Exception as e:
        logger.error(f"Error querying Prometheus for rule {rule.name}: {e}")
    
    return result


def _check_cluster_resources(cluster: Cluster, db: Session) -> Dict[str, Any]:
    """Check resource usage for a cluster against thresholds."""
    result = {"alerts_fired": 0}
    
    # Get thresholds for this cluster (or defaults)
    thresholds = db.query(ResourceThreshold).filter(
        (ResourceThreshold.cluster_id == cluster.id) | 
        (ResourceThreshold.cluster_id.is_(None)),
        ResourceThreshold.enabled == True
    ).all()
    
    # Build threshold map (cluster-specific takes precedence)
    threshold_map = {}
    for t in thresholds:
        if t.cluster_id or t.resource_type not in threshold_map:
            threshold_map[t.resource_type] = t
    
    # Get nodes for this cluster
    nodes = db.query(Node).filter(
        Node.cluster_id == cluster.id,
        Node.role.in_(['primary', 'replica', 'leader', 'standby'])
    ).all()
    
    if not nodes:
        return result
    
    try:
        prom_client = PrometheusClient()
        
        for resource_type, threshold in threshold_map.items():
            query = METRIC_QUERIES.get(resource_type)
            if not query:
                continue
            
            # Filter by cluster nodes
            node_ips = [n.ip for n in nodes if n.ip]
            if node_ips:
                instances = "|".join(node_ips)
                query = f'{query}{{instance=~"{instances}.*"}}'
            
            query_result = prom_client.query_sync(query)
            
            # Extract values from query result
            values = {}
            if query_result and query_result.get("status") == "success":
                data = query_result.get("data", {})
                results = data.get("result", [])
                for item in results:
                    metric = item.get("metric", {})
                    value = item.get("value", [None, None])
                    # Extract instance from metric labels
                    instance = metric.get("instance", "")
                    if instance and len(value) >= 2:
                        try:
                            values[instance] = float(value[1])
                        except (ValueError, TypeError):
                            values[instance] = None
            
            for instance, value in values.items():
                if value is None:
                    continue
                
                severity = None
                if value >= threshold.critical_threshold:
                    severity = "critical"
                elif value >= threshold.warning_threshold:
                    severity = "warning"
                
                if severity:
                    # Create or update alert
                    _create_resource_alert(
                        cluster, resource_type, value, severity, threshold, instance, db
                    )
                    result["alerts_fired"] += 1
                else:
                    # Resolve any existing alerts for this resource
                    _resolve_resource_alerts(cluster, resource_type, instance, db)
        
    except Exception as e:
        logger.error(f"Error checking resources for cluster {cluster.name}: {e}")
    
    return result


def _evaluate_condition(value: float, condition: str, threshold: float) -> bool:
    """Support gt/gte/lt/lte/eq/ne conditions used by seeded rules."""
    cond = (condition or "").strip().lower()
    if cond in ("gt", ">"):
        return value > threshold
    if cond in ("gte", ">="):
        return value >= threshold
    if cond in ("lt", "<"):
        return value < threshold
    if cond in ("lte", "<="):
        return value <= threshold
    if cond in ("eq", "==", "="):
        return value == threshold
    if cond in ("ne", "!=", "<>"):
        return value != threshold
    logger.warning("Unknown alert condition %r; treating as gt", condition)
    return value > threshold


def _create_resource_alert(
    cluster: Cluster,
    resource_type: str,
    value: float,
    severity: str,
    threshold: ResourceThreshold,
    instance: str,
    db: Session
):
    """Create a resource usage alert."""
    # Check if alert already exists
    existing = db.query(AlertInstance).filter(
        AlertInstance.cluster_id == cluster.id,
        AlertInstance.status == "firing",
        AlertInstance.message.contains(resource_type)
    ).first()
    
    if existing:
        existing.current_value = value
        db.commit()
        return
    
    # Find or create alert rule for this resource type
    rule = db.query(AlertRule).filter(
        AlertRule.metric == resource_type,
        AlertRule.cluster_id == cluster.id
    ).first()
    
    if not rule:
        # Use default rule or create one
        rule = AlertRule(
            id=str(uuid4()),
            cluster_id=str(cluster.id),
            name=f"{resource_type.replace('_', ' ').title()} Alert",
            metric=resource_type,
            condition="gte",
            threshold=threshold.warning_threshold,
            severity=severity,
            enabled=True,
        )
        db.add(rule)
        db.commit()
    
    alert = AlertInstance(
        id=str(uuid4()),
        rule_id=str(rule.id),
        cluster_id=str(cluster.id),
        status="firing",
        current_value=value,
        message=f"{resource_type} is {value:.1f}% on {instance} (threshold: {threshold.warning_threshold}%/{threshold.critical_threshold}%)",
        fired_at=datetime.now(timezone.utc),
    )
    db.add(alert)
    db.commit()
    
    # Send notification
    _send_alert_notification(alert, rule, db)


def _resolve_resource_alerts(
    cluster: Cluster,
    resource_type: str,
    instance: str,
    db: Session
):
    """Resolve resource usage alerts."""
    alerts = db.query(AlertInstance).filter(
        AlertInstance.cluster_id == cluster.id,
        AlertInstance.status == "firing",
        AlertInstance.message.contains(resource_type)
    ).all()
    
    for alert in alerts:
        alert.status = "resolved"
        alert.resolved_at = datetime.now(timezone.utc)
    
    db.commit()


def _send_alert_notification(alert: AlertInstance, rule: AlertRule, db: Session):
    """Send notification for an alert."""
    try:
        from ..services.notifications import notify_alert
        
        # Get cluster name
        cluster_name = None
        if alert.cluster_id:
            cluster = db.query(Cluster).filter(Cluster.id == alert.cluster_id).first()
            if cluster:
                cluster_name = cluster.name
        
        # Run async notification
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(notify_alert(alert, rule, db, cluster_name))
        finally:
            loop.close()
        
        alert.notification_sent = True
        db.commit()
        
    except Exception as e:
        logger.error(f"Failed to send alert notification: {e}")


# ============================================================================
# Celery Beat Schedule Tasks
# ============================================================================
@celery_app.task(name="tasks.alert_monitor.cleanup_old_alerts")
def cleanup_old_alerts(days: int = 30) -> Dict[str, Any]:
    """Clean up old resolved alerts."""
    db: Session = SessionLocal()
    
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        
        deleted = db.query(AlertInstance).filter(
            AlertInstance.status == "resolved",
            AlertInstance.resolved_at < cutoff
        ).delete()
        
        db.commit()
        
        logger.info(f"Cleaned up {deleted} old alerts")
        return {"deleted": deleted}
        
    finally:
        db.close()



























