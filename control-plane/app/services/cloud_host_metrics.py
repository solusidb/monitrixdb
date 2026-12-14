"""Host metrics for managed cloud databases.

Datadog and New Relic read CPU, memory, disk, and network from the provider
API. For Amazon RDS and Aurora that API is CloudWatch namespace AWS/RDS.
The dimension is DBInstanceIdentifier, discovered with DescribeDBClusters,
not the writer endpoint hostname. Database passwords and cloud keys stay in
Vault. This module never logs either of them.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_REGION_IN_HOST = re.compile(r"\.([a-z]{2}-[a-z]+-\d+)\.rds\.amazonaws\.com$")
_REGION_CODE = re.compile(r"^[a-z]{2}-[a-z]+-\d+$")
_GIB = 1024 ** 3
_AURORA_VOLUME_BYTES = 128 * (1024 ** 4)
_SIZE_GIB = {
    "micro": 1,
    "small": 2,
    "medium": 4,
    "large": 8,
    "xlarge": 16,
    "2xlarge": 32,
    "4xlarge": 64,
    "8xlarge": 128,
    "12xlarge": 192,
    "16xlarge": 256,
    "24xlarge": 384,
    "32xlarge": 512,
    "48xlarge": 768,
}
_IDENTITY_TTL = 30.0
_SNAPSHOT_OK_TTL = 50.0
_SNAPSHOT_ERR_TTL = 15.0
_identity_cache: Dict[str, Any] = {}
_metrics_cache: Dict[str, Any] = {}
_negative_cache: Dict[str, Any] = {}


def clear_cache(cluster_id: str) -> None:
    key = str(cluster_id)
    _identity_cache.pop(key, None)
    _metrics_cache.pop(key, None)
    _negative_cache.pop(key, None)


def valid_region(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip().lower()
    return text if _REGION_CODE.match(text) else None


def region_from_endpoint(host: Optional[str]) -> Optional[str]:
    match = _REGION_IN_HOST.search((host or "").strip().lower().rstrip("."))
    return match.group(1) if match else None


def instance_memory_bytes(instance_class: Optional[str]) -> Optional[int]:
    """RAM for a DB instance class, used to turn FreeableMemory into a percent."""
    parts = (instance_class or "").lower().split(".")
    if len(parts) < 3 or parts[0] != "db":
        return None
    base = _SIZE_GIB.get(parts[2])
    if base is None:
        return None
    family = parts[1]
    multiplier = 1
    if family[:1] in ("r", "z"):
        multiplier = 2
    elif family[:1] == "x":
        multiplier = 4
    return base * multiplier * _GIB


def format_bytes(value: Optional[float]) -> str:
    if value is None:
        return "unknown"
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TiB"


def cloudwatch_period(start: datetime, end: datetime, step_seconds: int) -> int:
    span = max(60, int((end - start).total_seconds()))
    period = max(60, int(step_seconds or 60))
    if period % 60:
        period = ((period + 59) // 60) * 60
    while span / period > 1400:
        period += 60
    return period


def _labels(cluster: Any) -> Dict[str, Any]:
    labels = getattr(cluster, "labels", None)
    return labels if isinstance(labels, dict) else {}


def _cache_get(cache: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
    item = cache.get(key)
    if not item:
        return None
    stored_at, ttl, payload = item
    if time.monotonic() - stored_at > ttl:
        cache.pop(key, None)
        return None
    return payload


def _cache_put(cache: Dict[str, Any], key: str, payload: Dict[str, Any], ttl: float) -> Dict[str, Any]:
    cache[key] = (time.monotonic(), ttl, payload)
    return payload


def _aws_message(exc: Exception, secret: str) -> str:
    response = getattr(exc, "response", None)
    code = ""
    detail = ""
    if isinstance(response, dict):
        error = response.get("Error") or {}
        code = str(error.get("Code") or "")
        detail = str(error.get("Message") or "")
    detail = _safe_aws_detail(detail, secret)
    if code in ("InvalidClientTokenId", "SignatureDoesNotMatch", "AuthFailure", "UnrecognizedClientException"):
        return "AWS rejected the access key."
    if code in ("AccessDenied", "AccessDeniedException", "UnauthorizedOperation"):
        return (
            "The access key cannot read RDS or CloudWatch. "
            "It needs rds:DescribeDBInstances, rds:DescribeDBClusters, and cloudwatch:GetMetricStatistics."
        )
    if code in ("DBClusterNotFoundFault", "DBInstanceNotFound"):
        return "AWS could not find this database in the region taken from the endpoint."
    if code in ("InvalidDBInstanceState", "InvalidDBInstanceStateFault", "InvalidDBClusterStateFault"):
        return "The instance is not available for this read. Wait until its status is available."
    if code in ("Throttling", "ThrottlingException", "TooManyRequestsException", "RequestLimitExceeded"):
        return "AWS is throttling CloudWatch requests. The next refresh will try again."
    if "No module named 'boto3'" in str(exc) or "No module named boto3" in str(exc):
        return "boto3 is not installed on the control plane."
    if code:
        return f"{code}: {detail}" if detail else f"AWS returned {code}."
    name = type(exc).__name__
    if "Timeout" in name or name in ("EndpointConnectionError", "ConnectionClosedError"):
        return "AWS did not respond in time. The next refresh will try again."
    return "AWS request failed."


def _safe_aws_detail(detail: str, secret: str) -> str:
    text = detail or ""
    if secret:
        text = text.replace(secret, "")
    text = re.sub(r"AKIA[0-9A-Z]{16}", "", text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    return text[:180]


def _clients(secret: Dict[str, Any], region: str):
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    session = boto3.session.Session(
        aws_access_key_id=secret["aws_access_key_id"],
        aws_secret_access_key=secret["aws_secret_access_key"],
        region_name=region,
    )
    return session.client("cloudwatch"), session.client("rds"), ClientError, BotoCoreError


def _api_secret(cluster: Any) -> Optional[Dict[str, Any]]:
    from app.services.cloud_import import cluster_api_secret_path, load_secret

    labels = _labels(cluster)
    if not labels.get("cloud_api_stored"):
        return None
    secret = load_secret(cluster_api_secret_path(str(cluster.id)))
    if not isinstance(secret, dict):
        return None
    if not secret.get("aws_access_key_id") or not secret.get("aws_secret_access_key"):
        return None
    return secret


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _inventory(source: Dict[str, Any]) -> Dict[str, Any]:
    """Read-only RDS configuration. Datadog and New Relic show the same fields."""
    return {
        "status": source.get("Status"),
        "engine_version": source.get("EngineVersion"),
        "backup_retention_days": source.get("BackupRetentionPeriod"),
        "backup_window": source.get("PreferredBackupWindow"),
        "maintenance_window": source.get("PreferredMaintenanceWindow"),
        "latest_restorable_time": _iso(source.get("LatestRestorableTime")),
        "earliest_restorable_time": _iso(source.get("EarliestRestorableTime")),
        "storage_encrypted": bool(source.get("StorageEncrypted")),
        "multi_az": bool(source.get("MultiAZ")),
        "engine_mode": source.get("EngineMode") or "provisioned",
        "global_cluster_identifier": source.get("GlobalClusterIdentifier"),
        "read_replica_identifiers": list(source.get("ReadReplicaIdentifiers") or []),
        "cluster_arn": source.get("DBClusterArn"),
        "automatic_restart_time": _iso(source.get("AutomaticRestartTime")),
        "serverless_v2": bool(source.get("ServerlessV2ScalingConfiguration")),
    }


def _record(instance: Dict[str, Any], writer: bool) -> Dict[str, Any]:
    endpoint = instance.get("Endpoint") or {}
    class_name = instance.get("DBInstanceClass") or ""
    allocated = int(instance.get("AllocatedStorage") or 0) * _GIB
    return {
        "id": instance.get("DBInstanceIdentifier"),
        "writer": writer,
        "endpoint": endpoint.get("Address"),
        "class_name": class_name,
        "status": instance.get("DBInstanceStatus"),
        "engine_version": instance.get("EngineVersion"),
        "availability_zone": instance.get("AvailabilityZone"),
        "memory_bytes": instance_memory_bytes(class_name),
        "allocated_bytes": allocated,
    }


def _find_cluster(rds, host: str) -> Optional[Dict[str, Any]]:
    host = host.lower().rstrip(".")
    paginator = rds.get_paginator("describe_db_clusters")
    for page in paginator.paginate():
        for cluster in page.get("DBClusters") or []:
            for key in ("Endpoint", "ReaderEndpoint"):
                if str(cluster.get(key) or "").lower() == host:
                    return cluster
    return None


def _find_instance(rds, host: str) -> Optional[Dict[str, Any]]:
    host = host.lower().rstrip(".")
    paginator = rds.get_paginator("describe_db_instances")
    for page in paginator.paginate():
        for instance in page.get("DBInstances") or []:
            address = ((instance.get("Endpoint") or {}).get("Address") or "").lower()
            if address == host:
                return instance
    return None


def resolve_identity(secret: Dict[str, Any], host: str) -> Dict[str, Any]:
    """Map an RDS or Aurora endpoint to CloudWatch dimensions."""
    region = region_from_endpoint(host) or valid_region(secret.get("aws_region"))
    if not region:
        raise ValueError("AWS region is missing. Use the region in the endpoint, such as ap-southeast-3.")
    _cloudwatch, rds, client_error, boto_error = _clients(secret, region)
    label = (host or "").split(".")[0]
    cluster = None
    instance = None
    try:
        if ".cluster-" in (host or ""):
            try:
                found = rds.describe_db_clusters(DBClusterIdentifier=label).get("DBClusters") or []
                cluster = found[0] if found else None
            except client_error as exc:
                code = str((exc.response.get("Error") or {}).get("Code") or "")
                if code != "DBClusterNotFoundFault":
                    raise
            if cluster is None:
                cluster = _find_cluster(rds, host)
        else:
            try:
                found = rds.describe_db_instances(DBInstanceIdentifier=label).get("DBInstances") or []
                instance = found[0] if found else None
            except client_error as exc:
                code = str((exc.response.get("Error") or {}).get("Code") or "")
                if code not in ("DBInstanceNotFound", "DBInstanceNotFoundFault"):
                    raise
            if instance is None:
                instance = _find_instance(rds, host)
            if instance and instance.get("DBClusterIdentifier"):
                found = rds.describe_db_clusters(
                    DBClusterIdentifier=instance["DBClusterIdentifier"]
                ).get("DBClusters") or []
                cluster = found[0] if found else None
    except (client_error, boto_error) as exc:
        raise ValueError(_aws_message(exc, str(secret.get("aws_secret_access_key") or ""))) from exc

    if cluster is None and instance is None:
        raise ValueError(f"No RDS database in {region} matches this endpoint.")

    instances: List[Dict[str, Any]] = []
    if cluster is not None:
        members = cluster.get("DBClusterMembers") or []
        writer_ids = {
            member.get("DBInstanceIdentifier")
            for member in members
            if member.get("IsClusterWriter")
        }
        for member in members:
            identifier = member.get("DBInstanceIdentifier")
            if not identifier:
                continue
            described = rds.describe_db_instances(DBInstanceIdentifier=identifier).get("DBInstances") or []
            if described:
                instances.append(_record(described[0], identifier in writer_ids))
        engine = str(cluster.get("Engine") or "")
        aurora = "aurora" in engine.lower()
        identity = {
            "region": region,
            "aurora": aurora,
            "engine": engine,
            "cluster_identifier": cluster.get("DBClusterIdentifier"),
            "writer_endpoint": cluster.get("Endpoint"),
            "reader_endpoint": cluster.get("ReaderEndpoint"),
            "instances": instances,
            **_inventory(cluster),
        }
    else:
        identity = {
            "region": region,
            "aurora": "aurora" in str(instance.get("Engine") or "").lower(),
            "engine": instance.get("Engine"),
            "cluster_identifier": instance.get("DBClusterIdentifier"),
            "writer_endpoint": (instance.get("Endpoint") or {}).get("Address"),
            "reader_endpoint": None,
            "instances": [_record(instance, True)],
            **_inventory(instance),
        }
    if not identity["instances"]:
        raise ValueError(f"No RDS instance in {region} matches this endpoint.")
    return identity


def identity_for_cluster(cluster: Any, host: str, secret: Dict[str, Any]) -> Dict[str, Any]:
    key = str(getattr(cluster, "id", host))
    cached = _cache_get(_identity_cache, key)
    if cached and cached.get("region") == (region_from_endpoint(host) or valid_region(secret.get("aws_region"))):
        return cached
    identity = resolve_identity(secret, host)
    return _cache_put(_identity_cache, key, identity, _IDENTITY_TTL)


def _statistics(cloudwatch, metric_name: str, dimension: str, value: str, start: datetime, end: datetime, step: int):
    response = cloudwatch.get_metric_statistics(
        Namespace="AWS/RDS",
        MetricName=metric_name,
        Dimensions=[{"Name": dimension, "Value": value}],
        StartTime=start,
        EndTime=end,
        Period=cloudwatch_period(start, end, step),
        Statistics=["Average"],
    )
    points = []
    for point in response.get("Datapoints") or []:
        stamp = point["Timestamp"]
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        points.append({"timestamp": stamp.timestamp(), "value": float(point["Average"])})
    points.sort(key=lambda item: item["timestamp"])
    return points


def _latest(points: List[Dict[str, float]]) -> Optional[float]:
    return float(points[-1]["value"]) if points else None


def _used_percent(free_bytes: Optional[float], total_bytes: Optional[int]) -> Optional[float]:
    if free_bytes is None or not total_bytes:
        return None
    used = (1.0 - (float(free_bytes) / float(total_bytes))) * 100.0
    return max(0.0, min(100.0, used))


def _headroom(used: Optional[float]) -> Optional[float]:
    if used is None:
        return None
    return max(0.0, min(100.0, 100.0 - used))


def _average(series_list: List[List[Dict[str, float]]]) -> List[Dict[str, float]]:
    buckets: Dict[int, List[float]] = {}
    for series in series_list:
        for point in series:
            buckets.setdefault(int(point["timestamp"]), []).append(point["value"])
    return [
        {"timestamp": stamp, "value": sum(values) / len(values)}
        for stamp, values in sorted(buckets.items())
        if values
    ]


def instances_for_node(identity: Dict[str, Any], host: str, role: str) -> List[Dict[str, Any]]:
    instances = identity.get("instances") or []
    host = (host or "").lower().rstrip(".")
    for instance in instances:
        endpoint = str(instance.get("endpoint") or "").lower()
        if endpoint and endpoint == host:
            return [instance]
    role = (role or "").lower()
    if role in ("replica", "reader", "secondary") or ".cluster-ro-" in host:
        readers = [item for item in instances if not item.get("writer")]
        return readers or instances
    writers = [item for item in instances if item.get("writer")]
    return writers or instances[:1]


def _fill_latest(cloudwatch, identity: Dict[str, Any]) -> None:
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=15)
    for instance in identity.get("instances") or []:
        cpu = _latest(_statistics(
            cloudwatch, "CPUUtilization", "DBInstanceIdentifier", instance["id"], start, end, 60
        ))
        free_memory = _latest(_statistics(
            cloudwatch, "FreeableMemory", "DBInstanceIdentifier", instance["id"], start, end, 60
        ))
        instance["cpu_used"] = cpu
        instance["free_memory"] = free_memory
        instance["memory_used"] = _used_percent(free_memory, instance.get("memory_bytes"))
        instance["connections"] = _latest(_statistics(
            cloudwatch, "DatabaseConnections", "DBInstanceIdentifier", instance["id"], start, end, 60
        ))
        if not identity.get("aurora"):
            free_disk = _latest(_statistics(
                cloudwatch, "FreeStorageSpace", "DBInstanceIdentifier", instance["id"], start, end, 60
            ))
            instance["disk_used"] = _used_percent(free_disk, instance.get("allocated_bytes") or None)
    if identity.get("aurora") and identity.get("cluster_identifier"):
        volume = _latest(_statistics(
            cloudwatch, "VolumeBytesUsed", "DBClusterIdentifier", identity["cluster_identifier"], start, end, 60
        ))
        identity["disk_bytes_used"] = volume
        if volume is None:
            identity["disk_used_percent"] = None
        else:
            identity["disk_used_percent"] = max(0.0, min(100.0, (volume / _AURORA_VOLUME_BYTES) * 100.0))
    else:
        used = [item.get("disk_used") for item in identity.get("instances") or [] if item.get("disk_used") is not None]
        identity["disk_used_percent"] = sum(used) / len(used) if used else None
        identity["disk_bytes_used"] = None
    _fill_service_metrics(cloudwatch, identity)


DATABASE_METRICS = {
    "pg_cache_hit_ratio": ("BufferCacheHitRatio", "ratio"),
    "commit_throughput": ("CommitThroughput", "identity"),
    "commit_latency": ("CommitLatency", "identity"),
    "deadlocks": ("Deadlocks", "identity"),
    "disk_read_latency": ("ReadLatency", "seconds_to_ms"),
    "disk_write_latency": ("WriteLatency", "seconds_to_ms"),
    "freeable_memory": ("FreeableMemory", "identity"),
}


def apply_series_scale(kind: str, value: float) -> float:
    """CloudWatch cache ratio is 0–100 and disk latency is seconds."""
    if kind == "ratio":
        return value / 100.0
    if kind == "seconds_to_ms":
        return value * 1000.0
    return value


_SERVICE_METRICS = (
    ("connections", "DatabaseConnections", 1.0),
    ("network_rx", "NetworkReceiveThroughput", 1.0),
    ("network_tx", "NetworkTransmitThroughput", 1.0),
    ("read_iops", "ReadIOPS", 1.0),
    ("write_iops", "WriteIOPS", 1.0),
    ("read_latency_ms", "ReadLatency", 1000.0),
    ("write_latency_ms", "WriteLatency", 1000.0),
    ("commit_latency_ms", "CommitLatency", 1.0),
    ("commit_throughput", "CommitThroughput", 1.0),
    ("cache_hit", "BufferCacheHitRatio", 1.0),
    ("deadlocks", "Deadlocks", 1.0),
    ("disk_queue_depth", "DiskQueueDepth", 1.0),
    ("free_local_storage", "FreeLocalStorage", 1.0),
    ("swap_bytes", "SwapUsage", 1.0),
    ("transaction_id_age", "MaximumUsedTransactionIDs", 1.0),
    ("select_throughput", "SelectThroughput", 1.0),
    ("insert_throughput", "InsertThroughput", 1.0),
    ("update_throughput", "UpdateThroughput", 1.0),
    ("delete_throughput", "DeleteThroughput", 1.0),
)


def _fill_service_metrics(cloudwatch, identity: Dict[str, Any]) -> None:
    """One GetMetricData call for the Datadog/New Relic RDS dashboard metrics."""
    instances = identity.get("instances") or []
    if not instances:
        return
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=15)
    queries = []
    index: Dict[str, Any] = {}
    number = 0
    lag_name = "AuroraReplicaLag" if identity.get("aurora") else "ReplicaLag"
    lag_scale = 1.0 if identity.get("aurora") else 1000.0
    for instance in instances:
        metrics = list(_SERVICE_METRICS) + [("replica_lag_ms", lag_name, lag_scale)]
        for key, metric_name, scale in metrics:
            query_id = f"m{number}"
            number += 1
            index[query_id] = (instance, key, scale)
            queries.append({
                "Id": query_id,
                "MetricStat": {
                    "Metric": {
                        "Namespace": "AWS/RDS",
                        "MetricName": metric_name,
                        "Dimensions": [{"Name": "DBInstanceIdentifier", "Value": instance["id"]}],
                    },
                    "Period": 60,
                    "Stat": "Average",
                },
                "ReturnData": True,
            })
    response = cloudwatch.get_metric_data(MetricDataQueries=queries, StartTime=start, EndTime=end)
    for result in response.get("MetricDataResults") or []:
        instance, key, scale = index[result["Id"]]
        paired = sorted(zip(result.get("Timestamps") or [], result.get("Values") or []))
        instance[key] = float(paired[-1][1]) * scale if paired else None


def _numbers(instances: List[Dict[str, Any]], key: str) -> List[float]:
    return [float(item[key]) for item in instances if item.get(key) is not None]


def cluster_load_metrics(identity: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Aggregate CloudWatch samples into the cluster load cards."""
    instances = identity.get("instances") or []

    def average(key: str) -> Optional[float]:
        values = _numbers(instances, key)
        return sum(values) / len(values) if values else None

    def total(key: str) -> Optional[float]:
        values = _numbers(instances, key)
        return sum(values) if values else None

    free = _numbers(instances, "free_memory")
    read_iops = total("read_iops")
    write_iops = total("write_iops")
    lags = [
        float(item["replica_lag_ms"])
        for item in instances
        if item.get("replica_lag_ms") is not None and not item.get("writer")
    ]
    rx = total("network_rx")
    tx = total("network_tx")
    return {
        "cpuUsed": average("cpu_used"),
        "connections": total("connections"),
        "replicaLagMs": max(lags) if lags else None,
        "memoryAvailableGb": (sum(free) / len(free) / _GIB) if free else None,
        "memoryUsed": average("memory_used"),
        "networkRX": None if rx is None else rx * 8 / 1_000_000,
        "networkTX": None if tx is None else tx * 8 / 1_000_000,
        "diskReadIOPS": read_iops,
        "diskWriteIOPS": write_iops,
        "diskTotalIOPS": None if read_iops is None and write_iops is None else (read_iops or 0) + (write_iops or 0),
        "cacheHit": average("cache_hit"),
        "commitThroughput": total("commit_throughput"),
        "volumeBytes": identity.get("disk_bytes_used"),
    }


def overview_rows(identity: Dict[str, Any], active_connections: Optional[float], cache_hit: Optional[float]) -> List[Dict[str, Any]]:
    """Rows for the database overview table. Throughput comes from CloudWatch."""
    rows = []
    for instance in identity.get("instances") or []:
        status = str(instance.get("status") or "").lower()
        running = status in ("available", "backing-up", "modifying", "storage-optimization", "configuring-enhanced-monitoring")
        hit = instance.get("cache_hit")
        if hit is None and instance.get("writer"):
            hit = cache_hit
        rows.append({
            "instance": instance.get("id"),
            "status": "running" if running or not status else "warning",
            "role": "writer" if instance.get("writer") else "reader",
            "class_name": instance.get("class_name"),
            "tps": instance.get("commit_throughput"),
            "selectPerSec": instance.get("select_throughput"),
            "insertPerSec": instance.get("insert_throughput"),
            "updatePerSec": instance.get("update_throughput"),
            "deletePerSec": instance.get("delete_throughput"),
            "slowQueriesPerSec": None,
            "connections": instance.get("connections"),
            "activeConnections": active_connections if instance.get("writer") else None,
            "cacheHitRatio": hit,
            "cpu": instance.get("cpu_used"),
            "replicaLagMs": None if instance.get("writer") else instance.get("replica_lag_ms"),
        })
    return rows


def backup_view(identity: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "provider": "aws",
        "engine": identity.get("engine"),
        "engine_version": identity.get("engine_version"),
        "status": identity.get("status"),
        "cluster_identifier": identity.get("cluster_identifier"),
        "region": identity.get("region"),
        "aurora": identity.get("aurora"),
        "backup_retention_days": identity.get("backup_retention_days"),
        "backup_window": identity.get("backup_window"),
        "maintenance_window": identity.get("maintenance_window"),
        "latest_restorable_time": identity.get("latest_restorable_time"),
        "earliest_restorable_time": identity.get("earliest_restorable_time"),
        "storage_encrypted": identity.get("storage_encrypted"),
        "multi_az": identity.get("multi_az"),
        "volume_bytes": identity.get("disk_bytes_used"),
        "instances": [
            {
                "id": item.get("id"),
                "role": "writer" if item.get("writer") else "reader",
                "class_name": item.get("class_name"),
                "status": item.get("status"),
                "availability_zone": item.get("availability_zone"),
                "endpoint": item.get("endpoint"),
                "cpu_used": item.get("cpu_used"),
                "connections": item.get("connections"),
                "replica_lag_ms": None if item.get("writer") else item.get("replica_lag_ms"),
            }
            for item in identity.get("instances") or []
        ],
    }


def list_events(secret: Dict[str, Any], identity: Dict[str, Any]) -> Dict[str, Any]:
    """RDS events for the last 24 hours. Missing permission returns an empty list."""
    source = identity.get("cluster_identifier")
    source_type = "db-cluster" if source else "db-instance"
    if not source:
        instances = identity.get("instances") or []
        source = instances[0]["id"] if instances else None
    if not source:
        return {"events": [], "message": "No RDS identifier is available for events."}
    _cloudwatch, rds, client_error, boto_error = _clients(secret, identity["region"])
    try:
        response = rds.describe_events(SourceIdentifier=source, SourceType=source_type, Duration=1440)
    except (client_error, boto_error) as exc:
        return {"events": [], "message": _aws_message(exc, str(secret.get("aws_secret_access_key") or ""))}
    events = []
    for event in response.get("Events") or []:
        events.append({
            "time": _iso(event.get("Date")),
            "message": event.get("Message"),
            "source": event.get("SourceIdentifier"),
        })
    events.sort(key=lambda item: item.get("time") or "", reverse=True)
    return {"events": events, "message": None}


def _writer_instance_id(identity: Dict[str, Any]) -> Optional[str]:
    instances = identity.get("instances") or []
    writers = [item for item in instances if item.get("writer") and item.get("id")]
    chosen = writers or [item for item in instances if item.get("id")]
    return str(chosen[0]["id"]) if chosen else None


def _tail_db_log(rds, instance_id: str, log_name: str, keep: int) -> List[str]:
    from collections import deque

    kept: deque = deque(maxlen=max(1, keep))
    marker = "0"
    for _ in range(40):
        portion = rds.download_db_log_file_portion(
            DBInstanceIdentifier=instance_id,
            LogFileName=log_name,
            Marker=marker,
            NumberOfLines=1000,
        )
        for line in str(portion.get("LogFileData") or "").splitlines():
            if line.strip():
                kept.append(line)
        if not portion.get("AdditionalDataPending"):
            break
        next_marker = str(portion.get("Marker") or "")
        if not next_marker or next_marker == marker:
            break
        marker = next_marker
    return list(kept)


def database_log_lines(cluster: Any, log_type: str, tail: int = 500) -> Dict[str, Any]:
    """Read Aurora or RDS log files. The database is not changed."""
    tail = max(1, min(int(tail or 500), 2000))
    kind = (log_type or "postgresql").strip().lower()
    if kind == "rds_events":
        activity = activity_for_cluster(cluster)
        lines = [
            f"{event.get('time') or ''} {event.get('source') or ''} {event.get('message') or ''}".strip()
            for event in (activity.get("events") or [])
        ]
        if not lines and activity.get("events_message"):
            lines = [str(activity["events_message"])]
        return {"log_type": "rds_events", "instance_id": None, "lines": lines[:tail], "error": None}
    if kind in ("syslog", "journal"):
        return {
            "log_type": kind,
            "instance_id": None,
            "lines": [],
            "error": "Aurora has no host syslog or journal. Use the PostgreSQL log or RDS events.",
        }

    nodes = list(getattr(cluster, "nodes", None) or [])
    primary = next(
        (node for node in nodes if (getattr(node, "role", "") or "").lower() in ("primary", "master", "writer", "leader")),
        nodes[0] if nodes else None,
    )
    host = ""
    if primary is not None:
        host = getattr(primary, "hostname", None) or getattr(primary, "ip", None) or ""
    secret = _api_secret(cluster)
    if not secret:
        return {"log_type": kind, "instance_id": None, "lines": [], "error": "CloudWatch key was not included when this cluster was imported."}
    identity = identity_for_cluster(cluster, host, secret)
    instance_id = _writer_instance_id(identity)
    if not instance_id:
        return {"log_type": kind, "instance_id": None, "lines": [], "error": "RDS did not return an instance for this cluster."}
    _cloudwatch, rds, client_error, boto_error = _clients(secret, identity["region"])
    try:
        listed = rds.describe_db_log_files(DBInstanceIdentifier=instance_id, MaxRecords=50)
    except (client_error, boto_error) as exc:
        return {"log_type": kind, "instance_id": instance_id, "lines": [], "error": _aws_message(exc, str(secret.get("aws_secret_access_key") or ""))}
    files = listed.get("DescribeDBLogFiles") or []
    names = [str(item.get("LogFileName") or "") for item in files if item.get("LogFileName")]
    current = "error/postgres.log" if "error/postgres.log" in names else ""
    if not current:
        postgres_files = [name for name in names if "postgres" in name.lower()]
        current = postgres_files[-1] if postgres_files else (names[-1] if names else "")
    if not current:
        return {"log_type": kind, "instance_id": instance_id, "lines": [], "error": "RDS has no PostgreSQL log files for this instance."}
    try:
        lines = _tail_db_log(rds, instance_id, current, 4000 if kind == "slow_query" else tail)
    except (client_error, boto_error) as exc:
        return {"log_type": kind, "instance_id": instance_id, "lines": [], "error": _aws_message(exc, str(secret.get("aws_secret_access_key") or ""))}
    if kind == "slow_query":
        slow = [line for line in lines if "duration:" in line.lower()]
        if not slow:
            slow = ["No slow statements in the latest PostgreSQL log. They appear when log_min_duration_statement is set."]
        lines = slow[-tail:]
    else:
        lines = lines[-tail:]
    return {"log_type": kind, "instance_id": instance_id, "log_file": current, "lines": lines, "error": None}


def activity_for_cluster(cluster: Any) -> Dict[str, Any]:
    """Backup inventory, instance roles, and RDS events. Does not change AWS."""
    labels = _labels(cluster)
    if labels.get("cluster_type") != "cloud_managed":
        return {"applies": False}
    nodes = list(getattr(cluster, "nodes", None) or [])
    primary = next(
        (node for node in nodes if (getattr(node, "role", "") or "").lower() in ("primary", "master", "writer", "leader")),
        nodes[0] if nodes else None,
    )
    host = ""
    role = "primary"
    if primary is not None:
        host = getattr(primary, "hostname", None) or getattr(primary, "ip", None) or ""
        role = getattr(primary, "role", None) or "primary"
    snap = snapshot_for_cluster(cluster, host, role)
    if snap.get("status") != "ok" or not snap.get("identity"):
        return {
            "applies": True,
            "status": snap.get("status") or "error",
            "message": snap.get("message"),
            "backup": None,
            "events": [],
        }
    identity = snap["identity"]
    secret = _api_secret(cluster) or {}
    events = list_events(secret, identity) if secret else {"events": [], "message": snap.get("message")}
    try:
        from app.services.cloud_operations import describe_aurora_power
        power = describe_aurora_power(cluster)
    except Exception:
        power = None
    return {
        "applies": True,
        "status": "ok",
        "message": snap.get("message"),
        "backup": backup_view(identity),
        "events": events.get("events") or [],
        "events_message": events.get("message"),
        "load": cluster_load_metrics(identity),
        "power": power,
    }


def node_usage(identity: Dict[str, Any], host: str, role: str) -> Dict[str, Any]:
    chosen = instances_for_node(identity, host, role)

    def avg(key: str) -> Optional[float]:
        values = [item[key] for item in chosen if item.get(key) is not None]
        return sum(values) / len(values) if values else None

    cpu = avg("cpu_used")
    memory = avg("memory_used")
    disk = identity.get("disk_used_percent")
    return {
        "cpu_used": cpu,
        "memory_used": memory,
        "disk_used": disk,
        "cpu_headroom": _headroom(cpu),
        "memory_headroom": _headroom(memory),
        "disk_headroom": _headroom(disk),
        "instance_ids": [item["id"] for item in chosen if item.get("id")],
    }


def _summary_message(identity: Dict[str, Any], usage: Dict[str, Any]) -> str:
    note = identity.get("metrics_note")
    if note:
        return str(note)
    names = ", ".join(usage.get("instance_ids") or []) or "unknown instance"
    parts = [f"CloudWatch {identity.get('region')}, instance {names}."]
    if usage.get("cpu_used") is not None:
        parts.append(f"CPU {usage['cpu_used']:.0f}% used.")
    if usage.get("memory_used") is not None:
        parts.append(f"Memory {usage['memory_used']:.0f}% used.")
    if identity.get("aurora") and identity.get("disk_bytes_used") is not None:
        parts.append(f"Aurora volume {format_bytes(identity['disk_bytes_used'])}.")
    elif usage.get("disk_used") is not None:
        parts.append(f"Disk {usage['disk_used']:.0f}% used.")
    return " ".join(parts)


def _identity_with_metrics(cluster: Any, host: str, secret: Dict[str, Any]) -> Dict[str, Any]:
    key = str(cluster.id)
    cached = _cache_get(_metrics_cache, key)
    if cached:
        return cached
    identity = identity_for_cluster(cluster, host, secret)
    cloudwatch, _rds, client_error, boto_error = _clients(secret, identity["region"])
    try:
        _fill_latest(cloudwatch, identity)
    except (client_error, boto_error) as exc:
        status = _inactive_status(identity)
        if status:
            identity["metrics_note"] = f"CloudWatch samples are paused while the instance is {status}."
            return _cache_put(_metrics_cache, key, identity, _SNAPSHOT_ERR_TTL)
        raise ValueError(_aws_message(exc, str(secret.get("aws_secret_access_key") or ""))) from exc
    return _cache_put(_metrics_cache, key, identity, _SNAPSHOT_OK_TTL)


def _inactive_status(identity: Dict[str, Any]) -> str:
    for item in identity.get("instances") or []:
        status = str(item.get("status") or "").lower()
        if status and status != "available":
            return status
    status = str(identity.get("status") or "").lower()
    if status and status != "available":
        return status
    return ""


def evaluate_cloudwatch_alarms(identity: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Compare the latest CloudWatch sample with fixed thresholds. No AWS calls."""
    now = datetime.now(timezone.utc)
    alarms: List[Dict[str, Any]] = []
    ok_notes: List[str] = []
    instances = identity.get("instances") or []

    def add(alarm_id: str, title: str, severity: str, state: str, category: str, description: str, hostname: Optional[str] = None) -> None:
        alarms.append({
            "id": alarm_id,
            "title": title,
            "severity": severity,
            "category": category,
            "state": state,
            "hostname": hostname,
            "labels": {"source": "cloudwatch", "alertname": alarm_id},
            "annotations": {"summary": title},
            "description": description,
            "active_at": now if state == "firing" else None,
            "last_updated_at": now,
            "silenced": False,
        })

    def note(text: str) -> None:
        if text not in ok_notes:
            ok_notes.append(text)

    def breach(value: float, warning: float, critical: float) -> Optional[str]:
        if value >= critical:
            return "critical"
        if value >= warning:
            return "warning"
        return None

    if not instances:
        add(
            "cloudwatch-no-instances",
            "CloudWatch has no instances for this database",
            "warning",
            "firing",
            "CloudWatch",
            "RDS did not return an instance for this cluster.",
        )
        return alarms

    for instance in instances:
        name = str(instance.get("id") or "instance")
        status = str(instance.get("status") or "").lower()
        if status and status != "available":
            add(
                f"cloudwatch-status-{name}",
                f"{name} is {status}",
                "critical",
                "firing",
                "Availability",
                f"RDS status is {status}.",
                name,
            )
        elif status == "available":
            note(f"{name} available")

        cpu = instance.get("cpu_used")
        if cpu is not None:
            level = breach(float(cpu), 80, 90)
            if level:
                add(
                    f"cloudwatch-cpu-{name}",
                    f"CPU {float(cpu):.0f}% on {name}",
                    level,
                    "firing",
                    "CPU",
                    "Warning at 80% and critical at 90%.",
                    name,
                )
            else:
                note(f"CPU {float(cpu):.0f}% on {name}")

        free_memory = instance.get("free_memory")
        if free_memory is not None:
            free_value = float(free_memory)
            if free_value < 256 * 1024 ** 2:
                level = "critical"
            elif free_value < 512 * 1024 ** 2:
                level = "warning"
            else:
                level = None
            if level:
                add(
                    f"cloudwatch-memory-{name}",
                    f"Freeable memory {format_bytes(free_value)} on {name}",
                    level,
                    "firing",
                    "Memory",
                    "Warning below 512 MiB and critical below 256 MiB.",
                    name,
                )
            else:
                note(f"freeable memory {format_bytes(free_value)} on {name}")

        connections = instance.get("connections")
        if connections is not None:
            level = breach(float(connections), 400, 800)
            if level:
                add(
                    f"cloudwatch-connections-{name}",
                    f"{float(connections):.0f} connections on {name}",
                    level,
                    "firing",
                    "Connections",
                    "Warning at 400 connections and critical at 800.",
                    name,
                )
            else:
                note(f"{float(connections):.0f} connections on {name}")

        if not instance.get("writer"):
            lag = instance.get("replica_lag_ms")
            if lag is not None:
                level = breach(float(lag), 1000, 5000)
                if level:
                    add(
                        f"cloudwatch-lag-{name}",
                        f"Replica lag {float(lag):.0f} ms on {name}",
                        level,
                        "firing",
                        "Replication",
                        "Warning at 1 second and critical at 5 seconds.",
                        name,
                    )
                else:
                    note(f"replica lag {float(lag):.0f} ms on {name}")

        cache = instance.get("cache_hit")
        if cache is not None:
            ratio = float(cache)
            if ratio < 80:
                level = "critical"
            elif ratio < 90:
                level = "warning"
            else:
                level = None
            if level:
                add(
                    f"cloudwatch-cache-{name}",
                    f"Cache hit {ratio:.0f}% on {name}",
                    level,
                    "firing",
                    "Cache",
                    "Warning below 90% and critical below 80%.",
                    name,
                )
            else:
                note(f"cache hit {ratio:.0f}% on {name}")

        deadlocks = instance.get("deadlocks")
        if deadlocks is not None:
            count = float(deadlocks)
            if count >= 5:
                level = "critical"
            elif count >= 1:
                level = "warning"
            else:
                level = None
            if level:
                add(
                    f"cloudwatch-deadlocks-{name}",
                    f"{count:.0f} deadlocks on {name}",
                    level,
                    "firing",
                    "Database",
                    "Warning at 1 deadlock in the latest sample and critical at 5.",
                    name,
                )
            else:
                note(f"no deadlocks on {name}")

        for key, label, warning, critical in (
            ("read_latency_ms", "read latency", 20, 100),
            ("write_latency_ms", "write latency", 20, 100),
            ("commit_latency_ms", "commit latency", 20, 100),
        ):
            raw = instance.get(key)
            if raw is None:
                continue
            value = float(raw)
            level = breach(value, warning, critical)
            if level:
                add(
                    f"cloudwatch-{key}-{name}",
                    f"{label.capitalize()} {value:.1f} ms on {name}",
                    level,
                    "firing",
                    "Latency",
                    f"Warning at {warning} ms and critical at {critical} ms.",
                    name,
                )
            else:
                note(f"{label} {value:.1f} ms on {name}")

        if not identity.get("aurora"):
            disk = instance.get("disk_used")
            if disk is not None:
                level = breach(float(disk), 85, 95)
                if level:
                    add(
                        f"cloudwatch-disk-{name}",
                        f"Disk {float(disk):.0f}% used on {name}",
                        level,
                        "firing",
                        "Storage",
                        "Warning at 85% and critical at 95%.",
                        name,
                    )
                else:
                    note(f"disk {float(disk):.0f}% used on {name}")

    if ok_notes:
        add(
            "cloudwatch-within-thresholds",
            "CloudWatch checks are within thresholds",
            "info",
            "inactive",
            "CloudWatch",
            ". ".join(ok_notes) + ".",
        )
    elif not alarms:
        add(
            "cloudwatch-no-samples",
            "CloudWatch returned no samples",
            "warning",
            "firing",
            "CloudWatch",
            "The latest window has no CPU, memory, or connection samples.",
        )
    return alarms


def snapshot_for_cluster(cluster: Any, host: str, role: str = "primary") -> Dict[str, Any]:
    """Latest CloudWatch sample for one endpoint. The cloud key is not included."""
    labels = _labels(cluster)
    if labels.get("cluster_type") != "cloud_managed":
        return {"applies": False}
    provider = str(labels.get("cloud_provider") or "").lower()
    if provider != "aws":
        return {
            "applies": True,
            "status": "unsupported",
            "cloud_provider": provider,
            "message": "Host metrics for this provider are not collected yet.",
        }
    key = str(cluster.id)
    negative = _cache_get(_negative_cache, key)
    if negative:
        return negative
    secret = _api_secret(cluster)
    if secret is None:
        payload = {
            "applies": True,
            "status": "needs_credentials",
            "cloud_provider": "aws",
            "message": "CloudWatch key was not included when this cluster was imported.",
        }
        return _cache_put(_negative_cache, key, payload, _SNAPSHOT_ERR_TTL)
    try:
        identity = _identity_with_metrics(cluster, host, secret)
        usage = node_usage(identity, host, role)
        return {
            "applies": True,
            "status": "ok",
            "cloud_provider": "aws",
            "region": identity["region"],
            "aurora": identity["aurora"],
            "storage_kind": "aurora_volume" if identity["aurora"] else "rds_allocated",
            "message": _summary_message(identity, usage),
            "identity": identity,
            **usage,
        }
    except ValueError as exc:
        payload = {
            "applies": True,
            "status": "error",
            "cloud_provider": "aws",
            "message": str(exc)[:300],
        }
        return _cache_put(_negative_cache, key, payload, _SNAPSHOT_ERR_TTL)
    except Exception as exc:
        logger.warning("CloudWatch snapshot failed: %s", _aws_message(exc, ""))
        payload = {
            "applies": True,
            "status": "error",
            "cloud_provider": "aws",
            "message": _aws_message(exc, str((secret or {}).get("aws_secret_access_key") or "")),
        }
        return _cache_put(_negative_cache, key, payload, _SNAPSHOT_ERR_TTL)


def probe_aws(secret: Dict[str, Any], host: str) -> Dict[str, Any]:
    """Confirm the key can describe the database. Raises ValueError on failure."""
    identity = resolve_identity(secret, host)
    return {
        "region": identity["region"],
        "instance_ids": [item["id"] for item in identity["instances"]],
        "aurora": identity["aurora"],
    }


def apply_node_usage(cluster: Any, node: Any, target: Dict[str, Any]) -> None:
    host = getattr(node, "hostname", None) or getattr(node, "ip", None) or ""
    role = getattr(node, "role", None) or ""
    snapshot = snapshot_for_cluster(cluster, host, role)
    if snapshot.get("status") != "ok":
        return
    if snapshot.get("cpu_used") is not None:
        target["cpu_usage"] = round(float(snapshot["cpu_used"]), 2)
    if snapshot.get("memory_used") is not None:
        target["memory_usage"] = round(float(snapshot["memory_used"]), 2)
        target["memory_available_percent"] = round(float(snapshot["memory_headroom"]), 2)
    if snapshot.get("disk_used") is not None:
        target["disk_usage"] = round(float(snapshot["disk_used"]), 2)
        target["disk_available_percent"] = round(float(snapshot["disk_headroom"]), 2)
    identity = snapshot.get("identity") or {}
    chosen = instances_for_node(identity, host, role)
    memory_bytes = [item.get("memory_bytes") for item in chosen if item.get("memory_bytes")]
    if memory_bytes:
        target["memory_total_bytes"] = float(sum(memory_bytes) / len(memory_bytes))
    if identity.get("aurora"):
        target["disk_total_bytes"] = float(_AURORA_VOLUME_BYTES)
    else:
        allocated = [item.get("allocated_bytes") for item in chosen if item.get("allocated_bytes")]
        if allocated:
            target["disk_total_bytes"] = float(sum(allocated) / len(allocated))


def _matrix(points: List[Dict[str, float]], metric_name: str, instance: str) -> Dict[str, Any]:
    return {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [
                {
                    "metric": {"__name__": metric_name, "instance": instance, "provider": "aws"},
                    "values": [[int(point["timestamp"]), str(point["value"])] for point in points],
                }
            ] if points else [],
        },
    }


def timeseries_for_node(
    cluster: Any,
    node: Any,
    metric_type: str,
    start: datetime,
    end: datetime,
    step_seconds: int,
) -> Dict[str, Any]:
    metric = (metric_type or "").lower()
    node_ip = getattr(node, "ip", None) or getattr(node, "hostname", None) or ""
    base = {
        "metric_type": metric_type,
        "node_ip": node_ip,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "monitoring_type": "cloudwatch",
    }
    unsupported = {
        "cpu_user", "cpu_system", "cpu_iowait", "cpu_steal", "cpu_softirq", "cpu_irq",
        "cpu_nice", "cpu_load", "cpu_load5", "cpu_load15", "cpu_cores", "cpu_max_core",
        "load", "uptime", "memory_virtual",
    }
    if metric in unsupported:
        return {
            **base,
            "data": _matrix([], metric, node_ip),
            "error": "CloudWatch standard metrics do not include this series. CPU, memory, disk, and network are available.",
        }
    supported = {
        "cpu", "cpu_idle", "memory", "memory_available", "memory_total",
        "disk", "disk_available", "disk_total", "network_rx", "network_tx",
        "disk_read", "disk_write", "connections", "replica_lag", "volume_bytes",
        "read_iops", "write_iops", "disk_usage", *DATABASE_METRICS.keys(),
    }
    if metric not in supported:
        return {**base, "data": None, "error": f"Unknown metric type: {metric_type}"}

    labels = _labels(cluster)
    if str(labels.get("cloud_provider") or "").lower() != "aws":
        return {**base, "data": _matrix([], metric, node_ip), "error": "Host metrics for this provider are not collected yet."}
    secret = _api_secret(cluster)
    if secret is None:
        return {
            **base,
            "data": _matrix([], metric, node_ip),
            "error": "CloudWatch key was not included when this cluster was imported.",
        }
    host = getattr(node, "hostname", None) or node_ip
    role = getattr(node, "role", None) or ""
    try:
        identity = identity_for_cluster(cluster, host, secret)
        cloudwatch, _rds, client_error, boto_error = _clients(secret, identity["region"])
        chosen = instances_for_node(identity, host, role)
        points = _series(cloudwatch, identity, chosen, metric, start, end, step_seconds, client_error, boto_error, secret)
    except ValueError as exc:
        return {**base, "data": _matrix([], metric, node_ip), "error": str(exc)[:300]}
    except Exception as exc:
        return {
            **base,
            "data": _matrix([], metric, node_ip),
            "error": _aws_message(exc, str(secret.get("aws_secret_access_key") or "")),
        }
    if not points:
        return {**base, "data": _matrix([], metric, node_ip), "error": "CloudWatch returned no samples for this range."}
    return {**base, "data": _matrix(points, metric, node_ip)}


def _series(cloudwatch, identity, chosen, metric, start, end, step, client_error, boto_error, secret):
    try:
        if metric == "disk_usage":
            metric = "disk"
        if metric == "volume_bytes":
            if not identity.get("aurora") or not identity.get("cluster_identifier"):
                return []
            return _statistics(
                cloudwatch, "VolumeBytesUsed", "DBClusterIdentifier",
                identity["cluster_identifier"], start, end, step,
            )
        if metric in ("disk", "disk_available", "disk_total") and identity.get("aurora"):
            raw = _statistics(
                cloudwatch, "VolumeBytesUsed", "DBClusterIdentifier",
                identity["cluster_identifier"], start, end, step,
            )
            if metric == "disk_total":
                return [{"timestamp": point["timestamp"], "value": float(_AURORA_VOLUME_BYTES)} for point in raw] or [
                    {"timestamp": end.timestamp(), "value": float(_AURORA_VOLUME_BYTES)}
                ]
            converted = []
            for point in raw:
                used = (point["value"] / _AURORA_VOLUME_BYTES) * 100.0
                value = used if metric == "disk" else max(0.0, 100.0 - used)
                converted.append({"timestamp": point["timestamp"], "value": value})
            return converted
        if metric == "disk_total" and not identity.get("aurora"):
            allocated = [item.get("allocated_bytes") or 0 for item in chosen]
            total = sum(allocated) / len(allocated) if allocated else 0
            return [{"timestamp": end.timestamp(), "value": float(total)}] if total else []

        metric_name = {
            "cpu": "CPUUtilization",
            "cpu_idle": "CPUUtilization",
            "memory": "FreeableMemory",
            "memory_available": "FreeableMemory",
            "memory_total": "FreeableMemory",
            "disk": "FreeStorageSpace",
            "disk_available": "FreeStorageSpace",
            "network_rx": "NetworkReceiveThroughput",
            "network_tx": "NetworkTransmitThroughput",
            "disk_read": "ReadThroughput",
            "disk_write": "WriteThroughput",
            "connections": "DatabaseConnections",
            "replica_lag": "AuroraReplicaLag" if identity.get("aurora") else "ReplicaLag",
            "read_iops": "ReadIOPS",
            "write_iops": "WriteIOPS",
        }
        database_metric = DATABASE_METRICS.get(metric)
        scale_kind = "identity"
        if database_metric:
            metric_name, scale_kind = database_metric
        else:
            metric_name = metric_name[metric]
        series_list = []
        for instance in chosen:
            raw = _statistics(cloudwatch, metric_name, "DBInstanceIdentifier", instance["id"], start, end, step)
            if scale_kind != "identity":
                raw = [
                    {"timestamp": point["timestamp"], "value": apply_series_scale(scale_kind, point["value"])}
                    for point in raw
                ]
            if metric == "memory_total":
                total = instance.get("memory_bytes") or 0
                series_list.append([
                    {"timestamp": point["timestamp"], "value": float(total)} for point in raw
                ] or ([{"timestamp": end.timestamp(), "value": float(total)}] if total else []))
                continue
            if metric in ("memory", "memory_available"):
                total = instance.get("memory_bytes")
                converted = []
                for point in raw:
                    used = _used_percent(point["value"], total)
                    if used is None:
                        continue
                    value = used if metric == "memory" else _headroom(used)
                    converted.append({"timestamp": point["timestamp"], "value": value})
                series_list.append(converted)
                continue
            if metric in ("disk", "disk_available"):
                total = instance.get("allocated_bytes")
                converted = []
                for point in raw:
                    used = _used_percent(point["value"], total)
                    if used is None:
                        continue
                    value = used if metric == "disk" else _headroom(used)
                    converted.append({"timestamp": point["timestamp"], "value": value})
                series_list.append(converted)
                continue
            if metric == "cpu_idle":
                series_list.append([
                    {"timestamp": point["timestamp"], "value": max(0.0, 100.0 - point["value"])}
                    for point in raw
                ])
                continue
            if metric == "replica_lag" and not identity.get("aurora"):
                series_list.append([
                    {"timestamp": point["timestamp"], "value": point["value"] * 1000.0}
                    for point in raw
                ])
                continue
            series_list.append(raw)
        if metric in ("network_rx", "network_tx", "disk_read", "disk_write"):
            return _sum_series(series_list)
        return _average(series_list)
    except (client_error, boto_error) as exc:
        raise ValueError(_aws_message(exc, str(secret.get("aws_secret_access_key") or ""))) from exc


def _sum_series(series_list: List[List[Dict[str, float]]]) -> List[Dict[str, float]]:
    buckets: Dict[int, float] = {}
    for series in series_list:
        for point in series:
            key = int(point["timestamp"])
            buckets[key] = buckets.get(key, 0.0) + point["value"]
    return [{"timestamp": stamp, "value": value} for stamp, value in sorted(buckets.items())]
