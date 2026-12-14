"""Change an imported RDS or Aurora database through the AWS API.

The control plane does not SSH to the instance and does not delete it.
Failover, reboot, and snapshot use the CloudWatch key stored in Vault.
A read-only key is rejected with the IAM action that is missing.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, Optional

_SNAPSHOT_ID = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,254}$")
_DB_ID = re.compile(r"^[A-Za-z][A-Za-z0-9-]{0,62}$")
_WINDOW = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")
_PARAMETER_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PARAMETER_VALUE = re.compile(r"^[A-Za-z0-9_.,:/{}\- ()]+$")
_ACTIONS = {
    "failover": "rds:FailoverDBCluster",
    "reboot": "rds:RebootDBInstance",
    "snapshot": "rds:CreateDBClusterSnapshot and rds:CreateDBSnapshot",
    "snapshots": "rds:DescribeDBClusterSnapshots and rds:DescribeDBSnapshots",
    "delete_snapshot": "rds:DeleteDBClusterSnapshot and rds:DeleteDBSnapshot",
    "copy_snapshot": "rds:CopyDBClusterSnapshot and rds:CopyDBSnapshot",
    "backup_settings": "rds:ModifyDBCluster and rds:ModifyDBInstance",
    "restore": "rds:RestoreDBClusterToPointInTime, rds:RestoreDBClusterFromSnapshot, and rds:CreateDBInstance",
    "stop": "rds:StopDBCluster",
    "start": "rds:StartDBCluster",
    "describe": "rds:DescribeDBClusters and rds:DescribeDBInstances",
    "parameters": "rds:DescribeDBClusterParameters and rds:DescribeDBParameters",
    "parameter_update": (
        "rds:CreateDBParameterGroup, rds:CreateDBClusterParameterGroup, "
        "rds:ModifyDBParameterGroup, rds:ModifyDBClusterParameterGroup, "
        "rds:ModifyDBInstance, and rds:ModifyDBCluster"
    ),
}


def valid_snapshot_id(value: str) -> str:
    text = (value or "").strip()
    if not _SNAPSHOT_ID.match(text) or text.endswith("-") or "--" in text:
        raise ValueError(
            "Snapshot name must start with a letter and use only letters, numbers, and single hyphens."
        )
    return text


def _action_message(exc: Exception, secret: str, action: str) -> str:
    from app.services.cloud_host_metrics import _aws_message

    response = getattr(exc, "response", None)
    code = ""
    if isinstance(response, dict):
        code = str((response.get("Error") or {}).get("Code") or "")
    if code in ("AccessDenied", "AccessDeniedException", "UnauthorizedOperation"):
        permission = _ACTIONS.get(action, "the RDS action")
        return (
            f"The access key cannot run this action. Add {permission}. "
            "The RDS instance is left in place."
        )
    if code == "InvalidDBClusterStateFault":
        if action == "stop":
            return (
                "AWS refused to stop this cluster. It must be available, and it cannot be a "
                "multi-cluster global database, a cross-Region replica, or part of a blue/green deployment."
            )
        if action == "start":
            return "AWS refused to start this cluster. Start is only accepted while the cluster is stopped."
        return "Aurora is not ready for failover. Wait until the cluster status is available."
    if code == "InvalidDBInstanceState":
        return "The instance is not ready to reboot. Wait until its status is available."
    if code in ("DBClusterSnapshotAlreadyExistsFault", "DBSnapshotAlreadyExists"):
        return "A snapshot with that name already exists. Choose another name."
    return _aws_message(exc, secret)


def _context(cluster: Any):
    from app.services.cloud_host_metrics import (
        _api_secret,
        _clients,
        _labels,
        identity_for_cluster,
    )

    labels = _labels(cluster)
    if labels.get("cluster_type") != "cloud_managed":
        raise ValueError("This cluster is not a managed cloud database.")
    if str(labels.get("cloud_provider") or "").lower() != "aws":
        raise ValueError("Instance actions for this provider are not available yet.")
    secret = _api_secret(cluster)
    if secret is None:
        raise ValueError("CloudWatch key was not included when this cluster was imported.")
    nodes = list(getattr(cluster, "nodes", None) or [])
    primary = next(
        (
            node for node in nodes
            if (getattr(node, "role", "") or "").lower() in ("primary", "master", "writer", "leader")
        ),
        nodes[0] if nodes else None,
    )
    host = ""
    if primary is not None:
        host = getattr(primary, "hostname", None) or getattr(primary, "ip", None) or ""
    if not host:
        raise ValueError("This cluster has no database endpoint.")
    identity = identity_for_cluster(cluster, host, secret)
    _cloudwatch, rds, client_error, boto_error = _clients(secret, identity["region"])
    return identity, rds, secret, client_error, boto_error


def _run(action: str, secret: Dict[str, Any], client_error, boto_error, call):
    try:
        return call()
    except (client_error, boto_error) as exc:
        raise ValueError(_action_message(exc, str(secret.get("aws_secret_access_key") or ""), action)) from exc


def _known_instance(identity: Dict[str, Any], instance_id: str) -> Dict[str, Any]:
    for instance in identity.get("instances") or []:
        if instance.get("id") == instance_id:
            return instance
    raise ValueError("That instance is not part of this imported database.")


def failover(cluster: Any, target_instance_id: Optional[str] = None) -> Dict[str, Any]:
    """Move the Aurora writer. AWS chooses the target when none is given."""
    from app.services.cloud_host_metrics import clear_cache

    identity, rds, secret, client_error, boto_error = _context(cluster)
    if not identity.get("aurora") or not identity.get("cluster_identifier"):
        raise ValueError("Failover from the dashboard is available for an Aurora cluster.")
    target = (target_instance_id or "").strip() or None
    if target:
        instance = _known_instance(identity, target)
        if instance.get("writer"):
            raise ValueError("Choose a reader instance. The current writer is already primary.")
    kwargs = {"DBClusterIdentifier": identity["cluster_identifier"]}
    if target:
        kwargs["TargetDBInstanceIdentifier"] = target

    def call():
        return rds.failover_db_cluster(**kwargs)

    _run("failover", secret, client_error, boto_error, call)
    clear_cache(str(cluster.id))
    return {
        "action": "failover",
        "cluster_identifier": identity["cluster_identifier"],
        "target_instance_id": target,
        "message": "Aurora failover started. The writer endpoint stays the same after the new writer is promoted.",
    }


def reboot(cluster: Any, instance_id: str) -> Dict[str, Any]:
    """Reboot one RDS instance. The instance is not deleted."""
    from app.services.cloud_host_metrics import clear_cache

    identity, rds, secret, client_error, boto_error = _context(cluster)
    instance = _known_instance(identity, (instance_id or "").strip())

    def call():
        return rds.reboot_db_instance(DBInstanceIdentifier=instance["id"])

    _run("reboot", secret, client_error, boto_error, call)
    clear_cache(str(cluster.id))
    return {
        "action": "reboot",
        "instance_id": instance["id"],
        "message": f"Reboot started for {instance['id']}. The instance stays in AWS.",
    }


def aurora_power_decision(identity: Dict[str, Any]) -> Dict[str, Any]:
    """Whether AWS allows StopDBCluster or StartDBCluster for this database.

    Aurora does not stop one instance. StopDBCluster stops readers first, then
    the writer. A stopped cluster is started by AWS after seven days.
    """
    rules = [
        "Aurora stops the whole cluster. Readers stop before the writer. One instance cannot be stopped alone.",
        "A stopped cluster stays stopped for at most 7 days. AWS starts it automatically after that so maintenance can run.",
        "While it is stopped, instance hours are not billed. Storage, snapshots, and backup retention are still billed.",
    ]
    base = {
        "rules": rules,
        "status": str(identity.get("status") or "").lower() or None,
        "operation": None,
        "allowed": False,
        "automatic_restart_time": identity.get("automatic_restart_time"),
    }
    if not identity.get("aurora") or not identity.get("cluster_identifier"):
        base["reason"] = "Start and stop from the dashboard apply to an Aurora cluster."
        return base
    mode = str(identity.get("engine_mode") or "provisioned").lower()
    if mode == "serverless":
        base["reason"] = "Aurora Serverless v1 pauses by itself. StopDBCluster is not supported for that engine mode."
        return base
    if int(identity.get("global_member_count") or 0) > 1:
        base["reason"] = "A global database can be stopped only when it contains this single cluster."
        return base
    if identity.get("read_replica_identifiers"):
        base["reason"] = "A cluster with a cross-Region read replica cannot be stopped."
        return base
    if identity.get("blue_green"):
        base["reason"] = "A cluster that is part of a blue/green deployment cannot be stopped."
        return base
    status = base["status"] or ""
    if status == "available":
        base["operation"] = "stop"
        base["allowed"] = True
        base["reason"] = (
            "Stopping shuts down every instance in the cluster. "
            "AWS starts the cluster again after 7 days if you do not."
        )
        return base
    if status == "stopped":
        base["operation"] = "start"
        base["allowed"] = True
        restart = identity.get("automatic_restart_time")
        base["reason"] = "Starting brings every instance back. Startup usually takes several minutes."
        if restart:
            base["reason"] = f"{base['reason']} AWS would have started it automatically at {restart}."
        return base
    if status in ("stopping", "starting"):
        base["reason"] = f"The cluster is {status}. Wait until it is available or stopped."
        return base
    base["reason"] = (
        "AWS stops a cluster only from the available state and starts it only from the stopped state. "
        f"Current status is {status or 'unknown'}."
    )
    return base


def _power_facts(identity: Dict[str, Any], rds, client_error, boto_error) -> Dict[str, Any]:
    """Read the live cluster status, then global-database and blue/green facts.

    Status is not taken from the ten-minute identity cache. A missing permission
    does not invent a blocker except for a global database we cannot count.
    """
    facts = dict(identity)
    identifier = identity.get("cluster_identifier")
    if identifier:
        try:
            found = rds.describe_db_clusters(DBClusterIdentifier=identifier).get("DBClusters") or []
        except (client_error, boto_error):
            found = []
        if found:
            current = found[0]
            facts["status"] = current.get("Status")
            restart = current.get("AutomaticRestartTime")
            facts["automatic_restart_time"] = restart.isoformat() if hasattr(restart, "isoformat") else restart
            facts["engine_mode"] = current.get("EngineMode") or facts.get("engine_mode") or "provisioned"
            facts["global_cluster_identifier"] = current.get("GlobalClusterIdentifier")
            facts["read_replica_identifiers"] = list(current.get("ReadReplicaIdentifiers") or [])
            facts["cluster_arn"] = current.get("DBClusterArn") or facts.get("cluster_arn")
            facts["serverless_v2"] = bool(current.get("ServerlessV2ScalingConfiguration")) or facts.get("serverless_v2")
    facts["global_member_count"] = 0
    facts["blue_green"] = False
    global_id = facts.get("global_cluster_identifier")
    if global_id:
        try:
            found = rds.describe_global_clusters(GlobalClusterIdentifier=global_id).get("GlobalClusters") or []
            members = (found[0].get("GlobalClusterMembers") or []) if found else []
            facts["global_member_count"] = len(members) or 1
        except (client_error, boto_error):
            facts["global_member_count"] = 2
    try:
        response = rds.describe_blue_green_deployments()
    except (client_error, boto_error):
        response = {}
    cluster_id = str(facts.get("cluster_identifier") or "")
    cluster_arn = str(facts.get("cluster_arn") or "")
    for item in response.get("BlueGreenDeployments") or []:
        source = str(item.get("Source") or "")
        if item.get("Status") in ("DELETING", "COMPLETED"):
            continue
        if (cluster_arn and cluster_arn == source) or (cluster_id and cluster_id in source):
            facts["blue_green"] = True
            break
    return facts


def describe_aurora_power(cluster: Any) -> Dict[str, Any]:
    """Read whether this Aurora cluster can be stopped or started. Does not change AWS."""
    try:
        identity, rds, _secret, client_error, boto_error = _context(cluster)
    except ValueError as exc:
        return aurora_power_decision({"aurora": False, "status": None, "reason_override": str(exc)}) | {
            "reason": str(exc),
            "allowed": False,
            "operation": None,
        }
    return aurora_power_decision(_power_facts(identity, rds, client_error, boto_error))


_POWER_FAILED = {
    "failed",
    "incompatible-parameters",
    "incompatible-restore",
    "inaccessible-encryption-credentials",
    "inaccessible-encryption-credentials-recoverable",
}


def _power_snapshot(rds, identifier: str, client_error, boto_error, secret: Dict[str, Any]) -> Dict[str, Any]:
    """Live cluster and instance statuses. Does not change AWS."""
    def read_cluster():
        return rds.describe_db_clusters(DBClusterIdentifier=identifier)

    described = _run("describe", secret, client_error, boto_error, read_cluster)
    clusters = described.get("DBClusters") or []
    if not clusters:
        raise ValueError(f"Cluster {identifier} was not found.")
    cluster_status = str(clusters[0].get("Status") or "").lower()

    def read_instances():
        return rds.describe_db_instances(Filters=[{"Name": "db-cluster-id", "Values": [identifier]}])

    instances_page = _run("describe", secret, client_error, boto_error, read_instances)
    instances = [
        {
            "id": item.get("DBInstanceIdentifier") or "instance",
            "status": str(item.get("DBInstanceStatus") or "").lower(),
        }
        for item in instances_page.get("DBInstances") or []
    ]
    return {"cluster_status": cluster_status, "instances": instances}


def _power_status_line(identifier: str, snapshot: Dict[str, Any]) -> str:
    cluster_status = snapshot.get("cluster_status") or "unknown"
    instances = snapshot.get("instances") or []
    if not instances:
        return f"Cluster {identifier} is {cluster_status}."
    details = ", ".join(f"{item['id']} is {item['status'] or 'unknown'}" for item in instances)
    return f"Cluster {identifier} is {cluster_status}. {details}."


def _power_failed(snapshot: Dict[str, Any]) -> Optional[str]:
    cluster_status = snapshot.get("cluster_status") or ""
    if cluster_status in _POWER_FAILED:
        return cluster_status
    for item in snapshot.get("instances") or []:
        if item.get("status") in _POWER_FAILED:
            return f"{item.get('id')} is {item.get('status')}"
    return None


def _power_reached(operation: str, snapshot: Dict[str, Any]) -> bool:
    target = "stopped" if operation == "stop" else "available"
    if snapshot.get("cluster_status") != target:
        return False
    instances = snapshot.get("instances") or []
    return all(item.get("status") == target for item in instances)


def poll_power_status(
    operation: str,
    identifier: str,
    read: Callable[[], Dict[str, Any]],
    log: Optional[Callable[[str], None]] = None,
    interval_seconds: int = 15,
    timeout_seconds: int = 30 * 60,
    sleeper: Optional[Callable[[float], None]] = None,
    now: Optional[Callable[[], float]] = None,
) -> Dict[str, Any]:
    """Poll until every instance is stopped or available. Raises ValueError on failure."""
    pause = sleeper or time.sleep
    clock = now or time.monotonic
    deadline = clock() + timeout_seconds
    last_line = None
    saw_transition = False
    read_errors = 0
    while True:
        try:
            snapshot = read()
            read_errors = 0
        except ValueError as exc:
            read_errors += 1
            if read_errors >= 5:
                raise
            if log:
                log(f"Status check failed: {exc}. Retrying.")
            if clock() >= deadline:
                raise ValueError(f"Timed out waiting for the cluster to {operation}. Last error: {exc}") from exc
            pause(interval_seconds)
            continue
        line = _power_status_line(identifier, snapshot)
        if log and line != last_line:
            log(line)
            last_line = line
        failed = _power_failed(snapshot)
        if failed:
            raise ValueError(f"AWS reported a failed state: {failed}. {line}")
        status = snapshot.get("cluster_status") or ""
        if operation == "stop" and status == "stopping":
            saw_transition = True
        if operation == "start" and status == "starting":
            saw_transition = True
        if _power_reached(operation, snapshot):
            return snapshot
        if operation == "stop" and saw_transition and status == "available":
            raise ValueError(f"The cluster returned to available before the instances stopped. {line}")
        if operation == "start" and saw_transition and status == "stopped":
            raise ValueError(f"The cluster returned to stopped before the instances started. {line}")
        if clock() >= deadline:
            raise ValueError(
                f"Timed out after {timeout_seconds // 60} minutes waiting for the instances to "
                f"{'stop' if operation == 'stop' else 'become available'}. {line}"
            )
        pause(interval_seconds)


def wait_for_cluster_power(
    cluster: Any,
    operation: str,
    log: Optional[Callable[[str], None]] = None,
    interval_seconds: int = 15,
    timeout_seconds: int = 30 * 60,
    sleeper: Optional[Callable[[float], None]] = None,
) -> Dict[str, Any]:
    """Poll AWS until every instance is stopped or available."""
    identity, rds, secret, client_error, boto_error = _context(cluster)
    identifier = identity.get("cluster_identifier")
    if not identifier:
        raise ValueError("This database has no cluster identifier.")

    def read() -> Dict[str, Any]:
        return _power_snapshot(rds, identifier, client_error, boto_error, secret)

    return poll_power_status(
        operation,
        identifier,
        read,
        log=log,
        interval_seconds=interval_seconds,
        timeout_seconds=timeout_seconds,
        sleeper=sleeper,
    )


def _change_cluster_power(cluster: Any, operation: str, log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    from app.services.cloud_host_metrics import clear_cache

    identity, rds, secret, client_error, boto_error = _context(cluster)
    decision = aurora_power_decision(_power_facts(identity, rds, client_error, boto_error))
    if decision.get("operation") != operation or not decision.get("allowed"):
        raise ValueError(decision.get("reason") or "AWS does not allow that power change for this cluster.")
    identifier = identity["cluster_identifier"]

    def call():
        if operation == "stop":
            return rds.stop_db_cluster(DBClusterIdentifier=identifier)
        return rds.start_db_cluster(DBClusterIdentifier=identifier)

    _run(operation, secret, client_error, boto_error, call)
    clear_cache(str(cluster.id))
    if log:
        log(
            "AWS accepted the request. The job stays running until every instance is "
            + ("stopped." if operation == "stop" else "available.")
        )
    snapshot = wait_for_cluster_power(cluster, operation, log=log)
    clear_cache(str(cluster.id))
    names = ", ".join(item["id"] for item in snapshot.get("instances") or []) or identifier
    if operation == "stop":
        message = f"Cluster {identifier} is stopped. {names} stopped. The cluster remains in AWS."
    else:
        message = f"Cluster {identifier} is available. {names} available. The cluster was not recreated."
    return {
        "action": operation,
        "cluster_identifier": identifier,
        "cluster_status": snapshot.get("cluster_status"),
        "instances": snapshot.get("instances") or [],
        "message": message,
    }


def stop_aurora_cluster(cluster: Any, log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Stop every instance in the Aurora cluster. Returns after the instances are stopped."""
    return _change_cluster_power(cluster, "stop", log=log)


def start_aurora_cluster(cluster: Any, log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Start an Aurora cluster that is stopped. Returns after the instances are available."""
    return _change_cluster_power(cluster, "start", log=log)


def create_snapshot(cluster: Any, snapshot_id: str) -> Dict[str, Any]:
    """Create one manual snapshot. Automated backups are left unchanged."""
    identity, rds, secret, client_error, boto_error = _context(cluster)
    name = valid_snapshot_id(snapshot_id)
    if identity.get("aurora") and identity.get("cluster_identifier"):
        def call():
            return rds.create_db_cluster_snapshot(
                DBClusterIdentifier=identity["cluster_identifier"],
                DBClusterSnapshotIdentifier=name,
            )
        kind = "cluster"
        source = identity["cluster_identifier"]
    else:
        writers = [item for item in identity.get("instances") or [] if item.get("writer")]
        source_instance = (writers or identity.get("instances") or [None])[0]
        if not source_instance or not source_instance.get("id"):
            raise ValueError("No RDS instance is available for a snapshot.")
        source = source_instance["id"]

        def call():
            return rds.create_db_snapshot(
                DBInstanceIdentifier=source,
                DBSnapshotIdentifier=name,
            )
        kind = "instance"
    _run("snapshot", secret, client_error, boto_error, call)
    return {
        "action": "snapshot",
        "snapshot_id": name,
        "source": source,
        "kind": kind,
        "message": f"Snapshot {name} is being created. The database stays online.",
    }


def valid_db_identifier(value: str) -> str:
    text = (value or "").strip()
    if not _DB_ID.match(text) or text.endswith("-") or "--" in text:
        raise ValueError(
            "The name must start with a letter, be at most 63 characters, and use only letters, numbers, and single hyphens."
        )
    return text


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _cluster_row(identity: Dict[str, Any], rds):
    identifier = identity.get("cluster_identifier")
    if not identifier:
        raise ValueError("This imported database is not an Aurora cluster.")
    response = rds.describe_db_clusters(DBClusterIdentifier=identifier)
    clusters = response.get("DBClusters") or []
    if not clusters:
        raise ValueError("AWS did not return this cluster.")
    return clusters[0]


def _snapshot_row(item: Dict[str, Any], kind: str) -> Dict[str, Any]:
    if kind == "cluster":
        return {
            "id": item.get("DBClusterSnapshotIdentifier"),
            "type": item.get("SnapshotType"),
            "status": item.get("Status"),
            "created_at": _iso(item.get("SnapshotCreateTime")),
            "engine": item.get("Engine"),
            "engine_version": item.get("EngineVersion"),
            "encrypted": bool(item.get("StorageEncrypted")),
            "percent_progress": item.get("PercentProgress"),
            "arn": item.get("DBClusterSnapshotArn"),
            "kind": "cluster",
        }
    return {
        "id": item.get("DBSnapshotIdentifier"),
        "type": item.get("SnapshotType"),
        "status": item.get("Status"),
        "created_at": _iso(item.get("SnapshotCreateTime")),
        "engine": item.get("Engine"),
        "engine_version": item.get("EngineVersion"),
        "encrypted": bool(item.get("Encrypted")),
        "percent_progress": item.get("PercentProgress"),
        "arn": item.get("DBSnapshotArn"),
        "kind": "instance",
    }


def list_snapshots(cluster: Any) -> Dict[str, Any]:
    """Manual and automated snapshots for this database. Does not create or delete any."""
    identity, rds, secret, client_error, boto_error = _context(cluster)

    def call():
        rows = []
        if identity.get("aurora") and identity.get("cluster_identifier"):
            marker = None
            while True:
                kwargs: Dict[str, Any] = {"DBClusterIdentifier": identity["cluster_identifier"]}
                if marker:
                    kwargs["Marker"] = marker
                page = rds.describe_db_cluster_snapshots(**kwargs)
                rows.extend(_snapshot_row(item, "cluster") for item in page.get("DBClusterSnapshots") or [])
                marker = page.get("Marker")
                if not marker:
                    break
        else:
            writers = [item for item in identity.get("instances") or [] if item.get("writer")]
            source = (writers or identity.get("instances") or [None])[0]
            if not source or not source.get("id"):
                raise ValueError("No RDS instance is available for snapshots.")
            marker = None
            while True:
                kwargs = {"DBInstanceIdentifier": source["id"]}
                if marker:
                    kwargs["Marker"] = marker
                page = rds.describe_db_snapshots(**kwargs)
                rows.extend(_snapshot_row(item, "instance") for item in page.get("DBSnapshots") or [])
                marker = page.get("Marker")
                if not marker:
                    break
        rows.sort(key=lambda item: item.get("created_at") or "", reverse=True)
        return rows

    snapshots = _run("snapshots", secret, client_error, boto_error, call)
    return {"snapshots": snapshots, "cluster_identifier": identity.get("cluster_identifier")}


def _owned_snapshot(identity: Dict[str, Any], rds, snapshot_id: str) -> Dict[str, Any]:
    name = valid_snapshot_id(snapshot_id)
    if identity.get("aurora") and identity.get("cluster_identifier"):
        response = rds.describe_db_cluster_snapshots(DBClusterSnapshotIdentifier=name)
        found = response.get("DBClusterSnapshots") or []
        if not found or found[0].get("DBClusterIdentifier") != identity["cluster_identifier"]:
            raise ValueError("That snapshot does not belong to this cluster.")
        return found[0]
    writers = [item for item in identity.get("instances") or [] if item.get("writer")]
    source = (writers or identity.get("instances") or [None])[0]
    source_id = source.get("id") if source else None
    response = rds.describe_db_snapshots(DBSnapshotIdentifier=name)
    found = response.get("DBSnapshots") or []
    if not found or found[0].get("DBInstanceIdentifier") != source_id:
        raise ValueError("That snapshot does not belong to this instance.")
    return found[0]


def delete_snapshot(cluster: Any, snapshot_id: str) -> Dict[str, Any]:
    """Delete one manual snapshot. Automated backups and the database stay in AWS."""
    identity, rds, secret, client_error, boto_error = _context(cluster)
    name = valid_snapshot_id(snapshot_id)

    def call():
        found = _owned_snapshot(identity, rds, name)
        if str(found.get("SnapshotType") or "").lower() != "manual":
            raise ValueError(
                "Automated backups are removed by AWS when they pass the retention window. Only a manual snapshot can be deleted."
            )
        if identity.get("aurora") and identity.get("cluster_identifier"):
            return rds.delete_db_cluster_snapshot(DBClusterSnapshotIdentifier=name)
        return rds.delete_db_snapshot(DBSnapshotIdentifier=name)

    _run("delete_snapshot", secret, client_error, boto_error, call)
    return {
        "action": "delete_snapshot",
        "snapshot_id": name,
        "message": f"Snapshot {name} is being deleted. The database and its automated backups stay in AWS.",
    }


def copy_snapshot(cluster: Any, source_snapshot_id: str, target_snapshot_id: str) -> Dict[str, Any]:
    """Copy one snapshot of this database to a new manual snapshot in the same region."""
    identity, rds, secret, client_error, boto_error = _context(cluster)
    source = valid_snapshot_id(source_snapshot_id)
    target = valid_snapshot_id(target_snapshot_id)
    if source == target:
        raise ValueError("The copy needs a different snapshot name.")

    def call():
        found = _owned_snapshot(identity, rds, source)
        if str(found.get("Status") or "").lower() != "available":
            raise ValueError("AWS can copy a snapshot only after its status is available.")
        if identity.get("aurora") and identity.get("cluster_identifier"):
            return rds.copy_db_cluster_snapshot(
                SourceDBClusterSnapshotIdentifier=source,
                TargetDBClusterSnapshotIdentifier=target,
            )
        return rds.copy_db_snapshot(
            SourceDBSnapshotIdentifier=source,
            TargetDBSnapshotIdentifier=target,
        )

    _run("copy_snapshot", secret, client_error, boto_error, call)
    return {
        "action": "copy_snapshot",
        "snapshot_id": target,
        "source_snapshot_id": source,
        "message": f"Copy of {source} is being created as {target} in {identity.get('region')}. The database stays online.",
    }


def _window_parts(value: str, label: str):
    match = _WINDOW.match((value or "").strip())
    if not match:
        raise ValueError(f"{label} must look like 08:34-09:04 in UTC.")
    hours = [int(match.group(index)) for index in (1, 3)]
    minutes = [int(match.group(index)) for index in (2, 4)]
    if any(hour > 23 for hour in hours) or any(minute > 59 for minute in minutes):
        raise ValueError(f"{label} has an invalid hour or minute.")
    start = hours[0] * 60 + minutes[0]
    end = hours[1] * 60 + minutes[1]
    if start == end:
        raise ValueError(f"{label} must be at least 30 minutes.")
    if end < start:
        ranges = [(start, 24 * 60), (0, end)]
        duration = (24 * 60 - start) + end
    else:
        ranges = [(start, end)]
        duration = end - start
    if duration < 30:
        raise ValueError(f"{label} must be at least 30 minutes.")
    return ranges


def _clock_window(value: str) -> str:
    match = re.match(r"^(?:[a-z]{3}:)?(\d{2}:\d{2})-(?:[a-z]{3}:)?(\d{2}:\d{2})$", (value or "").strip(), re.IGNORECASE)
    if not match:
        return ""
    return f"{match.group(1)}-{match.group(2)}"


def _windows_overlap(left: str, right: str) -> bool:
    clock = _clock_window(right)
    if not clock:
        return False
    backup_ranges = _window_parts(left, "Backup window")
    maintenance_ranges = _window_parts(clock, "Maintenance window")
    for start, end in backup_ranges:
        for other_start, other_end in maintenance_ranges:
            if start < other_end and other_start < end:
                return True
    return False


def update_backup_settings(cluster: Any, retention_days: Optional[int], backup_window: Optional[str]) -> Dict[str, Any]:
    """Change Aurora automated backup retention and window. The cluster is not deleted."""
    from app.services.cloud_host_metrics import clear_cache

    identity, rds, secret, client_error, boto_error = _context(cluster)
    if not identity.get("aurora") or not identity.get("cluster_identifier"):
        raise ValueError("Backup retention for a single RDS instance is changed on the instance, and this panel updates Aurora clusters.")
    if retention_days is None and not backup_window:
        raise ValueError("Choose a retention period or a backup window.")
    if retention_days is not None and (retention_days < 1 or retention_days > 35):
        raise ValueError("Aurora backup retention must be from 1 to 35 days. Retention cannot be turned off.")
    current = _run("backup_settings", secret, client_error, boto_error, lambda: _cluster_row(identity, rds))
    window = (backup_window or current.get("PreferredBackupWindow") or "").strip()
    if backup_window:
        _window_parts(window, "Backup window")
        maintenance = current.get("PreferredMaintenanceWindow") or ""
        if maintenance and _windows_overlap(window, maintenance):
            raise ValueError(f"The backup window overlaps the maintenance window {maintenance}. Choose a different UTC window.")
    retention = int(retention_days if retention_days is not None else current.get("BackupRetentionPeriod") or 1)
    if retention == current.get("BackupRetentionPeriod") and window == (current.get("PreferredBackupWindow") or ""):
        return {
            "action": "backup_settings",
            "message": "Automated backup settings are already those values.",
        }
    identifier = identity["cluster_identifier"]

    def call():
        return rds.modify_db_cluster(
            DBClusterIdentifier=identifier,
            BackupRetentionPeriod=retention,
            PreferredBackupWindow=window,
            ApplyImmediately=True,
        )

    _run("backup_settings", secret, client_error, boto_error, call)
    clear_cache(str(cluster.id))
    return {
        "action": "backup_settings",
        "backup_retention_days": retention,
        "backup_window": window,
        "message": (
            f"Automated backups for {identifier} now keep {retention} days, window {window} UTC. "
            "The cluster stays in place."
        ),
    }


def restore_cluster(
    cluster: Any,
    new_cluster_id: str,
    snapshot_id: Optional[str] = None,
    restore_time: Optional[str] = None,
    use_latest: bool = False,
) -> Dict[str, Any]:
    """Create a new Aurora cluster from a snapshot or a point in time. The source cluster is not changed."""
    from datetime import datetime, timezone

    identity, rds, secret, client_error, boto_error = _context(cluster)
    if not identity.get("aurora") or not identity.get("cluster_identifier"):
        raise ValueError("Point-in-time restore in this panel is for an Aurora cluster.")
    new_id = valid_db_identifier(new_cluster_id)
    if new_id == identity["cluster_identifier"]:
        raise ValueError("The restored cluster needs its own name. The current cluster is not replaced.")
    source = _run("restore", secret, client_error, boto_error, lambda: _cluster_row(identity, rds))
    writer_member = next((item for item in source.get("DBClusterMembers") or [] if item.get("IsClusterWriter")), None)
    if writer_member is None:
        raise ValueError("AWS did not report a writer instance to copy.")
    writer = _run(
        "restore",
        secret,
        client_error,
        boto_error,
        lambda: rds.describe_db_instances(DBInstanceIdentifier=writer_member["DBInstanceIdentifier"]),
    )
    writer_row = (writer.get("DBInstances") or [None])[0]
    if not writer_row:
        raise ValueError("AWS did not return the writer instance.")

    kwargs: Dict[str, Any] = {
        "DBClusterIdentifier": new_id,
        "Engine": source.get("Engine"),
        "DBSubnetGroupName": source.get("DBSubnetGroup"),
        "VpcSecurityGroupIds": [item.get("VpcSecurityGroupId") for item in source.get("VpcSecurityGroups") or [] if item.get("VpcSecurityGroupId")],
        "Port": source.get("Port") or 5432,
        "DeletionProtection": False,
        "CopyTagsToSnapshot": bool(source.get("CopyTagsToSnapshot")),
        "BackupRetentionPeriod": source.get("BackupRetentionPeriod") or 1,
    }
    if source.get("EngineVersion"):
        kwargs["EngineVersion"] = source["EngineVersion"]
    if source.get("DBClusterParameterGroup"):
        kwargs["DBClusterParameterGroupName"] = source["DBClusterParameterGroup"]
    if source.get("StorageEncrypted") and source.get("KmsKeyId"):
        kwargs["KmsKeyId"] = source["KmsKeyId"]
    scaling = source.get("ServerlessV2ScalingConfiguration") or {}
    if scaling.get("MinCapacity") is not None and scaling.get("MaxCapacity") is not None:
        kwargs["ServerlessV2ScalingConfiguration"] = {
            "MinCapacity": scaling["MinCapacity"],
            "MaxCapacity": scaling["MaxCapacity"],
        }
    if source.get("DatabaseName"):
        kwargs["DatabaseName"] = source["DatabaseName"]
    if source.get("EnableIAMDatabaseAuthentication") is not None:
        kwargs["EnableIAMDatabaseAuthentication"] = bool(source.get("EnableIAMDatabaseAuthentication"))

    mode = "snapshot" if snapshot_id else "point_in_time"
    if mode == "snapshot":
        found = _run(
            "restore",
            secret,
            client_error,
            boto_error,
            lambda: _owned_snapshot(identity, rds, snapshot_id or ""),
        )
        if str(found.get("Status") or "").lower() != "available":
            raise ValueError("AWS can restore a snapshot only after its status is available.")
        kwargs["SnapshotIdentifier"] = found.get("DBClusterSnapshotIdentifier")
    else:
        kwargs["SourceDBClusterIdentifier"] = source["DBClusterIdentifier"]
        if use_latest or not restore_time:
            kwargs["UseLatestRestorableTime"] = True
        else:
            text = restore_time.strip().replace("Z", "+00:00")
            when = datetime.fromisoformat(text)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            earliest = source.get("EarliestRestorableTime")
            latest = source.get("LatestRestorableTime")
            if earliest is not None and when < earliest:
                raise ValueError("That time is earlier than the earliest restorable time.")
            if latest is not None and when > latest:
                raise ValueError("That time is later than the latest restorable time.")
            kwargs["RestoreToTime"] = when

    instance_id = new_id[:60].rstrip("-")
    instance_id = valid_db_identifier(f"{instance_id}-1")

    def call():
        if mode == "snapshot":
            rds.restore_db_cluster_from_snapshot(**kwargs)
        else:
            rds.restore_db_cluster_to_point_in_time(**kwargs)
        return rds.create_db_instance(
            DBInstanceIdentifier=instance_id,
            DBInstanceClass=writer_row.get("DBInstanceClass"),
            Engine=source.get("Engine"),
            DBClusterIdentifier=new_id,
            PubliclyAccessible=bool(writer_row.get("PubliclyAccessible")),
        )

    _run("restore", secret, client_error, boto_error, call)
    return {
        "action": "restore",
        "cluster_identifier": new_id,
        "instance_id": instance_id,
        "message": (
            f"AWS is creating cluster {new_id} with instance {instance_id}. "
            "It is a new billed database and is not registered in this dashboard. "
            f"{identity['cluster_identifier']} was not changed or deleted. Deletion protection on the new cluster is off."
        ),
    }


def parameter_apply_method(apply_type: str) -> str:
    """Static parameters wait for a reboot. Dynamic parameters apply immediately."""
    if (apply_type or "").lower() == "dynamic":
        return "immediate"
    return "pending-reboot"


def custom_group_name(source_name: str, scope: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9-]", "-", str(source_name or "database"))
    slug = re.sub(r"-{2,}", "-", slug).strip("-") or "database"
    prefix = "dbone-cluster" if scope == "cluster" else "dbone-instance"
    name = re.sub(r"-{2,}", "-", f"{prefix}-{slug}").strip("-")[:255].rstrip("-")
    if not name or not name[0].isalpha():
        name = f"g{name}".strip("-")[:255].rstrip("-")
    return name


def parameter_group_copyable(name: str) -> bool:
    """Default groups such as default.aurora-postgresql17 contain a dot. Copy rejects them."""
    text = str(name or "")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,254}", text):
        return False
    return not text.endswith("-") and "--" not in text


def _provision_parameter_group(rds, scope: str, source: str, target: str, description: str):
    """Make the editable group. A dotted default name is created from its family."""
    if parameter_group_copyable(source):
        if scope == "cluster":
            return rds.copy_db_cluster_parameter_group(
                SourceDBClusterParameterGroupIdentifier=source,
                TargetDBClusterParameterGroupIdentifier=target,
                TargetDBClusterParameterGroupDescription=description,
            )
        return rds.copy_db_parameter_group(
            SourceDBParameterGroupIdentifier=source,
            TargetDBParameterGroupIdentifier=target,
            TargetDBParameterGroupDescription=description,
        )
    if scope == "cluster":
        described = rds.describe_db_cluster_parameter_groups(DBClusterParameterGroupName=source)
        family = ((described.get("DBClusterParameterGroups") or [{}])[0]).get("DBParameterGroupFamily")
        if not family:
            raise ValueError("AWS did not return a parameter group family.")
        return rds.create_db_cluster_parameter_group(
            DBClusterParameterGroupName=target,
            DBParameterGroupFamily=family,
            Description=description,
        )
    described = rds.describe_db_parameter_groups(DBParameterGroupName=source)
    family = ((described.get("DBParameterGroups") or [{}])[0]).get("DBParameterGroupFamily")
    if not family:
        raise ValueError("AWS did not return a parameter group family.")
    return rds.create_db_parameter_group(
        DBParameterGroupName=target,
        DBParameterGroupFamily=family,
        Description=description,
    )


def valid_parameter_name(value: str) -> str:
    text = (value or "").strip()
    if not _PARAMETER_NAME.match(text):
        raise ValueError("Parameter name must use letters, numbers, and underscores.")
    return text


_MEMORY_8KB = {"shared_buffers", "effective_cache_size", "wal_buffers"}
_MEMORY_MB = {"max_wal_size", "min_wal_size", "wal_keep_size", "max_slot_wal_keep_size"}
_MEMORY_KB = {
    "work_mem",
    "maintenance_work_mem",
    "temp_buffers",
    "logical_decoding_work_mem",
    "autovacuum_work_mem",
}
_RANGE = re.compile(r"(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)-(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")


def valid_parameter_value(value: str, allowed: Optional[str] = None) -> str:
    text = (value or "").strip()
    if not text or len(text) > 512 or not _PARAMETER_VALUE.match(text):
        raise ValueError("Parameter value contains unsupported characters.")
    if not allowed or "{" in text:
        return text
    span = _RANGE.fullmatch(allowed.strip())
    if span:
        try:
            number = float(text)
            low, high = float(span.group(1)), float(span.group(2))
        except ValueError:
            number = None
        if number is not None:
            if number < low or number > high:
                raise ValueError(f"Value must be between {low:g} and {high:g}.")
            return text
    options = [item.strip() for item in allowed.split(",") if item.strip()]
    if options and text not in options and not any(_RANGE.fullmatch(item) for item in options):
        raise ValueError(f"Value must be one of: {allowed}.")
    return text


def parameter_value_for_rds(name: str, value: str) -> str:
    """RDS stores memory parameters as integers. 16MB for work_mem is 16384."""
    text = (value or "").strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(B|KB|MB|GB|TB)", text, re.IGNORECASE)
    if not match:
        return text
    amount = int(float(match.group(1)) * {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}[match.group(2).upper()])
    if name in _MEMORY_8KB:
        return str(amount // 8192)
    if name in _MEMORY_MB:
        return str(amount // (1024 * 1024))
    if name in _MEMORY_KB:
        return str(amount // 1024)
    return text


def group_apply_busy(rds, identity: Dict[str, Any], scope: str, group_name: str) -> bool:
    """True while AWS is still attaching this parameter group."""
    for instance in identity.get("instances") or []:
        instance_id = instance.get("id")
        if not instance_id:
            continue
        described = rds.describe_db_instances(DBInstanceIdentifier=instance_id)
        row = (described.get("DBInstances") or [{}])[0]
        instance_status = str(row.get("DBInstanceStatus") or "").lower()
        attached = row.get("DBParameterGroups") or []
        names = [item.get("DBParameterGroupName") for item in attached]
        if scope == "instance" and group_name in names and instance_status in ("modifying", "configuring-enhanced-monitoring"):
            return True
        for item in attached:
            if item.get("DBParameterGroupName") == group_name and str(item.get("ParameterApplyStatus") or "").lower() == "applying":
                return True
        if scope == "cluster" and instance_status in ("modifying", "configuring-enhanced-monitoring"):
            return True
    return False


def wait_until_parameter_group_ready(
    rds,
    identity: Dict[str, Any],
    scope: str,
    group_name: str,
    sleeper=time.sleep,
    now=time.monotonic,
    timeout: float = 180,
) -> None:
    deadline = now() + timeout
    while group_apply_busy(rds, identity, scope, group_name):
        if now() >= deadline:
            raise ValueError(
                f"{group_name} is still being attached. Apply this parameter again once that finishes. The instance is not deleted."
            )
        sleeper(10)


def parameter_row_for_apply(rows: list, name: str) -> Dict[str, Any]:
    """Aurora applies the cluster parameter group first. Prefer that scope."""
    matches = [row for row in rows if row.get("name") == name]
    if not matches:
        raise ValueError("That parameter is not in the attached parameter group.")
    modifiable = [row for row in matches if row.get("modifiable")]
    if not modifiable:
        raise ValueError(f"{name} cannot be changed on this Aurora parameter group.")
    cluster = next((row for row in modifiable if row.get("scope") == "cluster"), None)
    if cluster is not None:
        return cluster
    return modifiable[0]


def format_parameter_display(name: str, value: Optional[str], unit: Optional[str] = None) -> str:
    """Turn an RDS or pg_settings raw value into the same units Tuning recommends."""
    if value is None or str(value).strip() == "":
        return "default"
    text = str(value).strip()
    if "{" in text or "$" in text:
        return text
    if unit in ("8kB", "8kb"):
        try:
            return parameter_display_from_bytes(name, int(float(text)) * 8192)
        except ValueError:
            return text
    if unit in ("kB", "kb"):
        try:
            return parameter_display_from_bytes(name, int(float(text)) * 1024)
        except ValueError:
            return text
    if unit in ("MB", "mb"):
        try:
            return parameter_display_from_bytes(name, int(float(text)) * 1024 * 1024)
        except ValueError:
            return text
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        try:
            number = int(float(text))
        except ValueError:
            return text
        if name in _MEMORY_8KB:
            return parameter_display_from_bytes(name, number * 8192)
        if name in _MEMORY_KB:
            return parameter_display_from_bytes(name, number * 1024)
        if name in _MEMORY_MB:
            return parameter_display_from_bytes(name, number * 1024 * 1024)
        return text
    return text


def parameter_display_from_bytes(name: str, amount: int) -> str:
    if amount >= 1024 * 1024 * 1024 and amount % (1024 * 1024 * 1024) == 0:
        return f"{amount // (1024 * 1024 * 1024)}GB"
    if amount >= 1024 * 1024 and amount % (1024 * 1024) == 0:
        return f"{amount // (1024 * 1024)}MB"
    if amount >= 1024 and amount % 1024 == 0:
        return f"{amount // 1024}KB"
    return f"{amount}B"


def pending_parameter_values(rows: list) -> Dict[str, Dict[str, Any]]:
    """User-set values waiting in the attached groups, keyed by parameter name."""
    pending: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if row.get("source") != "user" or row.get("value") in (None, ""):
            continue
        name = row.get("name")
        if not name:
            continue
        current = pending.get(name)
        if current is None or row.get("scope") == "cluster":
            pending[name] = {
                "value": format_parameter_display(name, row.get("value")),
                "raw": row.get("value"),
                "scope": row.get("scope"),
                "apply_method": row.get("apply_method"),
                "group_name": row.get("group_name"),
            }
    return pending


def _parameter_rows(rds, group: Dict[str, str]) -> list:
    rows = []
    marker = None
    call = rds.describe_db_cluster_parameters if group["scope"] == "cluster" else rds.describe_db_parameters
    name_key = "DBClusterParameterGroupName" if group["scope"] == "cluster" else "DBParameterGroupName"
    while True:
        kwargs = {name_key: group["name"]}
        if marker:
            kwargs["Marker"] = marker
        response = call(**kwargs)
        for parameter in response.get("Parameters") or []:
            name = parameter.get("ParameterName")
            if not name:
                continue
            apply_type = str(parameter.get("ApplyType") or "").lower()
            rows.append({
                "name": name,
                "value": parameter.get("ParameterValue"),
                "description": parameter.get("Description"),
                "apply_type": apply_type,
                "apply_method": parameter_apply_method(apply_type),
                "modifiable": bool(parameter.get("IsModifiable")),
                "allowed_values": parameter.get("AllowedValues"),
                "source": parameter.get("Source"),
                "data_type": parameter.get("DataType"),
                "scope": group["scope"],
                "group_name": group["name"],
                "group_editable": not str(group["name"]).startswith("default"),
            })
        marker = response.get("Marker")
        if not marker:
            break
    rows.sort(key=lambda item: item["name"])
    return rows


def _attached_groups(rds, identity: Dict[str, Any]) -> list:
    groups = []
    if identity.get("cluster_identifier"):
        described = rds.describe_db_clusters(DBClusterIdentifier=identity["cluster_identifier"])
        cluster = (described.get("DBClusters") or [{}])[0]
        name = cluster.get("DBClusterParameterGroup")
        if name:
            groups.append({"name": name, "scope": "cluster", "source": identity["cluster_identifier"]})
    for instance in identity.get("instances") or []:
        if not instance.get("id"):
            continue
        described = rds.describe_db_instances(DBInstanceIdentifier=instance["id"])
        found = (described.get("DBInstances") or [{}])[0]
        for group in found.get("DBParameterGroups") or []:
            name = group.get("DBParameterGroupName")
            if name:
                groups.append({"name": name, "scope": "instance", "source": instance["id"]})
    return groups


def prepare_parameter_target(group_name: str, scope: str, source: str, create_custom_group: bool) -> str:
    """A default.* group stays unchanged until the user confirms a dbone copy."""
    if str(group_name).startswith("default"):
        if not create_custom_group:
            raise ValueError(
                "This database uses an AWS default parameter group. "
                "Saving copies it to a dbone group and attaches that group. "
                "The instance is not deleted."
            )
        return custom_group_name(source, scope)
    return group_name


def list_parameters(cluster: Any) -> Dict[str, Any]:
    """Read the attached RDS parameter groups. Does not change them."""
    identity, rds, secret, client_error, boto_error = _context(cluster)
    try:
        groups = _attached_groups(rds, identity)
        parameters = []
        seen_groups = set()
        for group in groups:
            key = (group["scope"], group["name"])
            if key in seen_groups:
                continue
            seen_groups.add(key)
            parameters.extend(_parameter_rows(rds, group))
    except (client_error, boto_error) as exc:
        return {
            "groups": [],
            "parameters": [],
            "message": _action_message(exc, str(secret.get("aws_secret_access_key") or ""), "parameters"),
        }
    shaped = []
    seen = set()
    for group in groups:
        key = (group["scope"], group["name"])
        if key in seen:
            continue
        seen.add(key)
        shaped.append({
            "name": group["name"],
            "scope": group["scope"],
            "editable": not str(group["name"]).startswith("default"),
            "custom_name": custom_group_name(identity.get("cluster_identifier") or group["source"], group["scope"]),
        })
    return {"groups": shaped, "parameters": parameters, "message": None}


def _group_exists(rds, scope: str, name: str, client_error) -> bool:
    try:
        if scope == "cluster":
            rds.describe_db_cluster_parameter_groups(DBClusterParameterGroupName=name)
        else:
            rds.describe_db_parameter_groups(DBParameterGroupName=name)
        return True
    except client_error as exc:
        code = str((getattr(exc, "response", None) or {}).get("Error", {}).get("Code") or "")
        if "NotFound" in code:
            return False
        raise


def update_parameter(
    cluster: Any,
    name: str,
    value: str,
    scope: str,
    create_custom_group: bool = False,
) -> Dict[str, Any]:
    """Change one parameter. A default group is copied before the first edit."""
    parameter_name = valid_parameter_name(name)
    scope_name = (scope or "").strip().lower()
    if scope_name not in ("cluster", "instance"):
        raise ValueError("Choose the cluster parameter group or the instance parameter group.")
    identity, rds, secret, client_error, boto_error = _context(cluster)
    groups = _run(
        "parameters", secret, client_error, boto_error,
        lambda: _attached_groups(rds, identity),
    )
    group = next((item for item in groups if item["scope"] == scope_name), None)
    if group is None:
        raise ValueError("This database has no parameter group in that scope.")
    current = next(
        (item for item in _run(
            "parameters", secret, client_error, boto_error,
            lambda: _parameter_rows(rds, group),
        ) if item["name"] == parameter_name),
        None,
    )
    if current is None:
        raise ValueError("That parameter is not in the attached group.")
    if not current.get("modifiable"):
        raise ValueError(f"{parameter_name} cannot be changed on this Aurora parameter group.")
    new_value = valid_parameter_value(value, current.get("allowed_values"))
    apply_method = parameter_apply_method(current.get("apply_type") or "")
    source_name = identity.get("cluster_identifier") or group["source"]
    target = prepare_parameter_target(group["name"], scope_name, source_name, create_custom_group)
    if target != group["name"]:
        if not _run(
            "parameter_update", secret, client_error, boto_error,
            lambda: _group_exists(rds, scope_name, target, client_error),
        ):
            description = f"dbOne parameters for {identity.get('cluster_identifier') or target}"[:255]
            _run(
                "parameter_update", secret, client_error, boto_error,
                lambda: _provision_parameter_group(rds, scope_name, group["name"], target, description),
            )

    parameter = {
        "ParameterName": parameter_name,
        "ParameterValue": new_value,
        "ApplyMethod": apply_method,
    }

    def modify():
        def once():
            if scope_name == "cluster":
                return rds.modify_db_cluster_parameter_group(
                    DBClusterParameterGroupName=target,
                    Parameters=[parameter],
                )
            return rds.modify_db_parameter_group(
                DBParameterGroupName=target,
                Parameters=[parameter],
            )

        wait_until_parameter_group_ready(rds, identity, scope_name, target)
        try:
            return once()
        except client_error as exc:
            code = str(((getattr(exc, "response", None) or {}).get("Error") or {}).get("Code") or "")
            if code != "InvalidDBParameterGroupState":
                raise
            wait_until_parameter_group_ready(rds, identity, scope_name, target)
            return once()

    _run("parameter_update", secret, client_error, boto_error, modify)
    if target != group["name"]:
        def attach():
            if scope_name == "cluster":
                return rds.modify_db_cluster(
                    DBClusterIdentifier=identity["cluster_identifier"],
                    DBClusterParameterGroupName=target,
                    ApplyImmediately=True,
                )
            updated = []
            for item in groups:
                if item["scope"] != "instance" or item["name"] != group["name"]:
                    continue
                rds.modify_db_instance(
                    DBInstanceIdentifier=item["source"],
                    DBParameterGroupName=target,
                    ApplyImmediately=True,
                )
                updated.append(item["source"])
            return updated

        _run("parameter_update", secret, client_error, boto_error, attach)
    display = format_parameter_display(parameter_name, new_value)
    if apply_method == "pending-reboot":
        message = (
            f"{parameter_name} is saved as {display} on {target}. "
            "The live value stays unchanged until Manage → Operations → Reboot. This save did not reboot the instance."
        )
    else:
        message = f"{parameter_name} is now {display} on {target}. The live value updates without a reboot."
    return {
        "action": "parameter_update",
        "name": parameter_name,
        "value": new_value,
        "display_value": display,
        "scope": scope_name,
        "group_name": target,
        "apply_method": apply_method,
        "message": message,
    }


def apply_recommended_parameter(cluster: Any, name: str, value: str) -> Dict[str, Any]:
    """Write one tuning recommendation into the attached parameter group."""
    parameter_name = valid_parameter_name(name)
    listed = list_parameters(cluster)
    if listed.get("message") and not listed.get("parameters"):
        raise ValueError(str(listed["message"]))
    row = parameter_row_for_apply(listed.get("parameters") or [], parameter_name)
    stored = parameter_value_for_rds(parameter_name, value)
    create_custom_group = str(row.get("group_name") or "").startswith("default")
    return update_parameter(
        cluster,
        parameter_name,
        stored,
        str(row.get("scope") or ""),
        create_custom_group=create_custom_group,
    )
