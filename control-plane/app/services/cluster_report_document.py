"""Structured cluster reports and the printable HTML document."""

from __future__ import annotations

import html
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..models import AlertInstance, AlertRule, BackupPlan, BackupRun
from .cloud_host_metrics import format_bytes

logger = logging.getLogger(__name__)

_REPORT_TITLES = {
    "operational": "Operational Report",
    "performance": "Performance Report",
    "backup": "Backup Report",
    "clickhouse": "ClickHouse Cluster Report",
}

_WRITER_ROLES = {"primary", "master", "leader", "writer"}
_READER_ROLES = {"replica", "slave", "reader", "secondary"}


def build_cluster_report(
    cluster: Any,
    report_type: str,
    start_dt: datetime,
    end_dt: datetime,
    db: Session,
) -> Dict[str, Any]:
    """Collect a document for one report type. Live cloud reads are best-effort."""
    engine = (cluster.engine or "").lower()
    if report_type == "clickhouse" and engine != "clickhouse":
        raise ValueError("The ClickHouse report is only available for ClickHouse clusters.")
    if report_type not in _REPORT_TITLES:
        raise ValueError(
            "Invalid report_type. Supported types: operational, performance, backup, "
            "clickhouse (ClickHouse clusters only)"
        )

    snapshot = _cloud_snapshot(cluster)
    identity = (snapshot or {}).get("identity") if snapshot and snapshot.get("status") == "ok" else None
    alerts = _open_alerts(db, cluster.id)
    nodes = list(cluster.nodes or [])

    if report_type == "operational":
        sections = [_node_section(nodes, identity), _alert_section(alerts)]
        summary = _operational_summary(cluster, nodes, alerts, identity)
    elif report_type == "performance":
        sections = [_performance_section(identity), _instance_metric_section(identity)]
        summary = _performance_summary(cluster, identity, snapshot)
    elif report_type == "backup":
        runs = _backup_runs(db, cluster.id, start_dt, end_dt)
        plans = _backup_plans(db, cluster.id)
        sections = [
            _backup_policy_section(identity),
            _plan_section(plans),
            _run_section(runs),
        ]
        summary = _backup_summary(cluster, runs, plans, identity)
    else:
        sections = [_node_section(nodes, identity)]
        summary = (
            f"{cluster.name} is a ClickHouse {cluster.version} cluster with {len(nodes)} node"
            f"{'' if len(nodes) == 1 else 's'}. Native clients use port 9000 and HTTP clients use port 8123."
        )

    highlights = _highlights(cluster, nodes, alerts, identity, report_type)
    return {
        "title": _REPORT_TITLES[report_type],
        "summary": summary,
        "highlights": highlights,
        "sections": [section for section in sections if section],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def render_report_html(
    *,
    cluster_name: str,
    engine: str,
    version: str,
    report_type: str,
    report_name: str,
    status: str,
    created_at: Optional[str],
    start_date: Optional[str],
    end_date: Optional[str],
    content: Dict[str, Any],
    brand_name: Optional[str] = None,
    db: Optional[Session] = None,
) -> str:
    """Render a stored report as a single printable HTML page."""
    from .company_branding import get_company_brand

    brand = (brand_name or get_company_brand(db).get("name") or "MonitrixDB").strip() or "MonitrixDB"
    document = document_from_content(content if isinstance(content, dict) else {}, report_name)

    title = _text(document.get("title") or report_name or report_type)
    summary = _text(document.get("summary") or "")
    highlights = document.get("highlights") if isinstance(document.get("highlights"), list) else []
    sections = document.get("sections") if isinstance(document.get("sections"), list) else []
    period = _period_label(start_date, end_date)
    generated = _display_time(created_at or document.get("generated_at"))
    engine_label = " ".join(part for part in (_engine_label(engine), version or "") if part).strip()

    highlight_html = "".join(
        "<div class='kpi'><span>{label}</span><strong>{value}</strong></div>".format(
            label=html.escape(_text(item.get("label"))),
            value=html.escape(_text(item.get("value"))),
        )
        for item in highlights
        if isinstance(item, dict)
    )
    section_html = "".join(_section_html(section) for section in sections if isinstance(section, dict))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{html.escape(title)} — {html.escape(cluster_name)}</title>
  <style>
    body {{ margin: 0; background: #f3f4f6; color: #1f2430; font: 14px/1.5 "Segoe UI", Helvetica, Arial, sans-serif; }}
    .page {{ max-width: 920px; margin: 28px auto; background: #fff; border: 1px solid #e6e8ee; }}
    header {{ padding: 28px 40px 8px; display: flex; justify-content: space-between; gap: 24px; }}
    .brand {{ margin: 0; font-size: 12px; letter-spacing: .14em; text-transform: uppercase; color: #5b43c6; font-weight: 700; }}
    h1 {{ margin: 6px 0 0; font-size: 30px; line-height: 1.2; font-weight: 650; }}
    .stamp {{ text-align: right; color: #6b7280; font-size: 12px; }}
    .stamp strong {{ display: block; color: #1f2430; font-size: 13px; }}
    .facts {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; padding: 18px 40px 8px; }}
    .facts div {{ border-top: 1px solid #eceef3; padding-top: 8px; }}
    .k {{ display: block; font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: #6b7280; }}
    .summary {{ margin: 0; padding: 12px 40px 4px; color: #374151; }}
    .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; padding: 16px 40px 8px; }}
    .kpi {{ background: #f7f6fb; border-radius: 8px; padding: 12px 14px; }}
    .kpi span {{ display: block; font-size: 11px; letter-spacing: .05em; text-transform: uppercase; color: #6b7280; }}
    .kpi strong {{ display: block; margin-top: 4px; font-size: 18px; font-weight: 650; }}
    section {{ padding: 18px 40px 8px; }}
    h2 {{ margin: 0 0 6px; font-size: 16px; }}
    .intro {{ margin: 0 0 10px; color: #4b5563; }}
    table {{ width: 100%; border-collapse: collapse; margin-bottom: 8px; }}
    th {{ text-align: left; font-size: 11px; letter-spacing: .04em; text-transform: uppercase; color: #6b7280; border-bottom: 1px solid #e5e7eb; padding: 8px 8px 8px 0; }}
    td {{ border-bottom: 1px solid #f1f2f5; padding: 9px 8px 9px 0; vertical-align: top; }}
    .empty {{ color: #6b7280; margin: 0 0 8px; }}
    footer {{ margin-top: 12px; padding: 16px 40px 28px; border-top: 1px solid #f1f2f5; color: #6b7280; font-size: 12px; }}
    @media print {{
      body {{ background: #fff; }}
      .page {{ margin: 0; border: 0; max-width: none; }}
    }}
  </style>
</head>
<body>
  <article class="page">
    <header>
      <div>
        <p class="brand">{html.escape(brand)}</p>
        <h1>{html.escape(title)}</h1>
      </div>
      <div class="stamp">
        <strong>{html.escape(cluster_name)}</strong>
        Generated {html.escape(generated)}<br />
        Status {html.escape(_text(status or "completed").title())}
      </div>
    </header>
    <div class="facts">
      <div><span class="k">Cluster</span>{html.escape(cluster_name)}</div>
      <div><span class="k">Engine</span>{html.escape(engine_label or "—")}</div>
      <div><span class="k">Period</span>{html.escape(period)}</div>
      <div><span class="k">Report</span>{html.escape(_text(report_type).replace("_", " ").title())}</div>
    </div>
    <p class="summary">{html.escape(summary)}</p>
    <div class="kpis">{highlight_html}</div>
    {section_html}
    <footer>
      Prepared by {html.escape(brand)} for {html.escape(cluster_name)}.
      Cloud figures are the latest sample at generation time. Host addresses are shown without credentials.
    </footer>
  </article>
</body>
</html>
"""


def _section_html(section: Dict[str, Any]) -> str:
    title = html.escape(_text(section.get("title") or "Details"))
    intro = section.get("intro")
    intro_html = f"<p class='intro'>{html.escape(_text(intro))}</p>" if intro else ""
    columns = section.get("columns") if isinstance(section.get("columns"), list) else []
    rows = section.get("rows") if isinstance(section.get("rows"), list) else []
    if not columns:
        return f"<section><h2>{title}</h2>{intro_html}</section>"
    head = "".join(f"<th>{html.escape(_text(column))}</th>" for column in columns)
    if not rows:
        body = f"<p class='empty'>No rows in this period.</p>"
    else:
        body_rows = []
        for row in rows:
            cells = row if isinstance(row, list) else [row]
            body_rows.append(
                "<tr>" + "".join(f"<td>{html.escape(_text(cell))}</td>" for cell in cells) + "</tr>"
            )
        body = f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"
    return f"<section><h2>{title}</h2>{intro_html}{body}</section>"


def document_from_content(content: Dict[str, Any], report_name: str) -> Dict[str, Any]:
    """Return the stored document, or a document built from an older JSON report."""
    if isinstance(content, dict) and isinstance(content.get("document"), dict):
        return content["document"]
    return _legacy_document(content if isinstance(content, dict) else {}, report_name)


def _legacy_document(content: Dict[str, Any], report_name: str) -> Dict[str, Any]:
    """Turn an older JSON report into the same document shape."""
    sections = []
    for key, value in content.items():
        if key in {"note", "performance_metrics_note", "export_note", "backup_note", "cluster_name", "engine", "version"}:
            continue
        if isinstance(value, list) and value and isinstance(value[0], dict):
            columns = [column for column in value[0].keys() if column not in {"id", "plan_id"}]
            rows = [[_legacy_cell(column, item.get(column)) for column in columns] for item in value]
            sections.append({
                "title": key.replace("_", " ").title(),
                "columns": [_legacy_column(column) for column in columns],
                "rows": rows,
            })
        elif isinstance(value, dict) and key != "summary":
            sections.append({
                "title": key.replace("_", " ").title(),
                "columns": ["Field", "Value"],
                "rows": [[_legacy_column(item_key), _legacy_cell(item_key, item_value)] for item_key, item_value in value.items()],
            })
    return {
        "title": report_name,
        "summary": _legacy_summary(content),
        "highlights": _legacy_highlights(content),
        "sections": sections,
    }


def _legacy_summary(content: Dict[str, Any]) -> str:
    summary = content.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary
    if isinstance(summary, dict) and "total_backups" in summary:
        size = format_bytes(summary.get("total_size_bytes")) if summary.get("total_size_bytes") else "0 B"
        return (
            f"{summary.get('total_backups', 0)} backup runs in this period: "
            f"{summary.get('successful', 0)} succeeded and {summary.get('failed', 0)} failed. "
            f"Combined size {size}."
        )
    if isinstance(summary, dict) and "total_nodes" in summary:
        return (
            f"{summary.get('total_nodes', 0)} nodes registered: "
            f"{summary.get('primary_nodes', 0)} writers and {summary.get('replica_nodes', 0)} readers."
        )
    note = content.get("note") or content.get("performance_metrics_note")
    if isinstance(note, str):
        return note
    return "Cluster report."


def _legacy_highlights(content: Dict[str, Any]) -> List[Dict[str, str]]:
    summary = content.get("summary")
    if not isinstance(summary, dict):
        return []
    if "total_backups" in summary:
        size = format_bytes(summary.get("total_size_bytes")) if summary.get("total_size_bytes") else "0 B"
        return [
            {"label": "Runs", "value": str(summary.get("total_backups", 0))},
            {"label": "Succeeded", "value": str(summary.get("successful", 0))},
            {"label": "Failed", "value": str(summary.get("failed", 0))},
            {"label": "Size", "value": size},
        ]
    if "total_nodes" in summary:
        return [
            {"label": "Nodes", "value": str(summary.get("total_nodes", 0))},
            {"label": "Writers", "value": str(summary.get("primary_nodes", 0))},
            {"label": "Readers", "value": str(summary.get("replica_nodes", 0))},
        ]
    return []


def _legacy_column(column: str) -> str:
    labels = {
        "size_bytes": "Size",
        "started_at": "Started",
        "completed_at": "Completed",
        "backup_type": "Type",
        "hostname": "Host",
    }
    return labels.get(column, column.replace("_", " ").title())


def _legacy_cell(column: str, value: Any) -> str:
    if column == "size_bytes":
        return format_bytes(value) if value else "—"
    if column.endswith("_at") or column in {"start", "end"}:
        return _display_time(str(value) if value else None)
    if column == "status":
        return _status_label(str(value) if value else None)
    return _display_value(value)


def _cloud_snapshot(cluster: Any) -> Optional[Dict[str, Any]]:
    labels = cluster.labels if isinstance(cluster.labels, dict) else {}
    if labels.get("cluster_type") != "cloud_managed":
        return None
    nodes = list(cluster.nodes or [])
    primary = next((node for node in nodes if (node.role or "").lower() in _WRITER_ROLES), None)
    node = primary or (nodes[0] if nodes else None)
    host = ""
    role = "primary"
    if node is not None:
        host = node.hostname or node.ip or ""
        role = node.role or "primary"
    if not host:
        return None
    try:
        from .cloud_host_metrics import snapshot_for_cluster
        return snapshot_for_cluster(cluster, host, role)
    except Exception as exc:
        logger.warning("Report skipped live cloud metrics: %s", type(exc).__name__)
        return None


def _open_alerts(db: Session, cluster_id: Any) -> List[Dict[str, str]]:
    rows = (
        db.query(AlertInstance, AlertRule)
        .join(AlertRule, AlertRule.id == AlertInstance.rule_id)
        .filter(AlertInstance.cluster_id == cluster_id)
        .filter(AlertInstance.status.in_(("firing", "pending")))
        .order_by(AlertInstance.fired_at.desc())
        .limit(15)
        .all()
    )
    alerts = []
    for instance, rule in rows:
        alerts.append({
            "name": rule.name or rule.metric or "Alert",
            "severity": rule.severity or "warning",
            "status": instance.status or "",
            "message": (instance.message or "")[:180],
            "since": _display_time(instance.fired_at.isoformat() if instance.fired_at else None),
        })
    return alerts


def _backup_runs(db: Session, cluster_id: Any, start_dt: datetime, end_dt: datetime) -> List[BackupRun]:
    return (
        db.query(BackupRun)
        .filter(
            BackupRun.cluster_id == cluster_id,
            BackupRun.started_at >= start_dt,
            BackupRun.started_at <= end_dt,
        )
        .order_by(BackupRun.started_at.desc())
        .limit(50)
        .all()
    )


def _backup_plans(db: Session, cluster_id: Any) -> List[BackupPlan]:
    return (
        db.query(BackupPlan)
        .filter(BackupPlan.cluster_id == cluster_id)
        .order_by(BackupPlan.created_at.desc())
        .all()
    )


def _operational_summary(cluster: Any, nodes: list, alerts: list, identity: Optional[Dict[str, Any]]) -> str:
    writers, readers = _role_counts(nodes)
    health = _status_label(cluster.status)
    sentence = (
        f"{cluster.name} is {health.lower()} with {writers} writer"
        f"{'' if writers == 1 else 's'} and {readers} reader endpoint"
        f"{'' if readers == 1 else 's'}."
    )
    if identity:
        region = identity.get("region") or cluster.region
        kind = "Aurora" if identity.get("aurora") else "RDS"
        sentence += f" The {kind} cluster is in {region}."
    if alerts:
        sentence += f" {len(alerts)} alert{'s are' if len(alerts) != 1 else ' is'} open."
    else:
        sentence += " No alerts are open."
    return sentence


def _performance_summary(cluster: Any, identity: Optional[Dict[str, Any]], snapshot: Optional[Dict[str, Any]]) -> str:
    if identity:
        load = _load(identity)
        cpu = _pct(load.get("cpuUsed"))
        connections = _count(load.get("connections"))
        cache = _pct(load.get("cacheHit"))
        return (
            f"Latest CloudWatch sample for {cluster.name}: CPU {cpu}, "
            f"{connections} connections, cache hit {cache}. "
            "These figures are the current sample, not an average across the selected period."
        )
    if snapshot and snapshot.get("status") not in (None, "ok"):
        return (
            f"Live performance samples for {cluster.name} were not available when this report was generated. "
            "The node inventory below is the registered cluster state."
        )
    return (
        f"Performance inventory for {cluster.name}. "
        "Host metrics are collected from the cluster exporters when those targets are up."
    )


def _backup_summary(cluster: Any, runs: list, plans: list, identity: Optional[Dict[str, Any]]) -> str:
    succeeded = len([run for run in runs if (run.status or "") in ("completed", "succeeded")])
    failed = len([run for run in runs if run.status == "failed"])
    sentence = (
        f"{cluster.name} recorded {len(runs)} backup run{'s' if len(runs) != 1 else ''} in this period: "
        f"{succeeded} succeeded and {failed} failed. {len(plans)} schedule{'s are' if len(plans) != 1 else ' is'} saved."
    )
    if identity and identity.get("backup_retention_days") is not None:
        sentence += (
            f" Continuous backup retention is {identity.get('backup_retention_days')} days, "
            f"window {identity.get('backup_window') or '—'} UTC."
        )
    return sentence


def _highlights(cluster: Any, nodes: list, alerts: list, identity: Optional[Dict[str, Any]], report_type: str) -> List[Dict[str, str]]:
    writers, readers = _role_counts(nodes)
    items = [
        {"label": "Status", "value": _status_label(cluster.status)},
        {"label": "Topology", "value": _text(cluster.topology).replace("-", " ").replace("_", " ").title() or "—"},
        {"label": "Nodes", "value": str(len(nodes))},
        {"label": "Open alerts", "value": str(len(alerts))},
    ]
    if report_type == "performance" and identity:
        load = _load(identity)
        items = [
            {"label": "CPU", "value": _pct(load.get("cpuUsed"))},
            {"label": "Connections", "value": _count(load.get("connections"))},
            {"label": "Cache hit", "value": _pct(load.get("cacheHit"))},
            {"label": "Replica lag", "value": _lag(load.get("replicaLagMs"))},
        ]
    elif report_type == "backup" and identity:
        items = [
            {"label": "Retention", "value": _days(identity.get("backup_retention_days"))},
            {"label": "Window", "value": _text(identity.get("backup_window") or "—")},
            {"label": "Encryption", "value": "On" if identity.get("storage_encrypted") else "Off"},
            {"label": "Volume", "value": format_bytes(identity.get("disk_bytes_used")) if identity.get("disk_bytes_used") is not None else "—"},
        ]
    elif report_type == "operational":
        items[2] = {"label": "Writers / readers", "value": f"{writers} / {readers}"}
    return items


def _node_section(nodes: list, identity: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if identity and identity.get("instances"):
        rows = []
        for item in identity.get("instances") or []:
            rows.append([
                "Writer" if item.get("writer") else "Reader",
                item.get("id") or "—",
                item.get("class_name") or "—",
                _status_label(item.get("status")),
                item.get("availability_zone") or "—",
                item.get("endpoint") or "—",
            ])
        return {
            "title": "Instances",
            "intro": "Database instances reported by the cloud provider.",
            "columns": ["Role", "Instance", "Class", "Status", "Zone", "Endpoint"],
            "rows": rows,
        }
    rows = []
    for node in nodes:
        rows.append([
            _role_label(node.role),
            node.hostname or node.ip or "—",
            _status_label(node.state),
            node.zone or "—",
        ])
    return {
        "title": "Nodes",
        "intro": "Nodes registered for this cluster.",
        "columns": ["Role", "Address", "Status", "Zone"],
        "rows": rows,
    }


def _alert_section(alerts: List[Dict[str, str]]) -> Dict[str, Any]:
    return {
        "title": "Open alerts",
        "intro": "Alerts that were firing or pending when this report was generated.",
        "columns": ["Alert", "Severity", "Status", "Since", "Detail"],
        "rows": [
            [item["name"], _text(item["severity"]).title(), _text(item["status"]).title(), item["since"], item["message"] or "—"]
            for item in alerts
        ],
    }


def _performance_section(identity: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not identity:
        return {
            "title": "Current sample",
            "intro": "A live sample was not attached to this report.",
            "columns": ["Metric", "Value"],
            "rows": [["Sample", "Unavailable"]],
        }
    load = _load(identity)
    rows = [
        ["CPU", _pct(load.get("cpuUsed"))],
        ["Connections", _count(load.get("connections"))],
        ["Cache hit", _pct(load.get("cacheHit"))],
        ["Replica lag", _lag(load.get("replicaLagMs"))],
        ["Freeable memory", _memory_gb(load.get("memoryAvailableGb"))],
        ["Commit throughput", _rate(load.get("commitThroughput"))],
        ["Read IOPS", _count(load.get("diskReadIOPS"))],
        ["Write IOPS", _count(load.get("diskWriteIOPS"))],
        ["Volume", format_bytes(load.get("volumeBytes")) if load.get("volumeBytes") is not None else "—"],
    ]
    region = identity.get("region") or "—"
    return {
        "title": "Current sample",
        "intro": f"CloudWatch averages over the latest minute in {region}.",
        "columns": ["Metric", "Value"],
        "rows": rows,
    }


def _instance_metric_section(identity: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not identity:
        return None
    rows = []
    for item in identity.get("instances") or []:
        rows.append([
            item.get("id") or "—",
            "Writer" if item.get("writer") else "Reader",
            _pct(item.get("cpu_used")),
            _count(item.get("connections")),
            _pct(item.get("cache_hit")),
            _ms(item.get("read_latency_ms")),
            _ms(item.get("write_latency_ms")),
            _ms(item.get("commit_latency_ms")),
            "—" if item.get("writer") else _lag(item.get("replica_lag_ms")),
        ])
    return {
        "title": "Instance metrics",
        "columns": ["Instance", "Role", "CPU", "Connections", "Cache hit", "Read", "Write", "Commit", "Replica lag"],
        "rows": rows,
    }


def _backup_policy_section(identity: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not identity:
        return None
    latest = identity.get("latest_restorable_time")
    earliest = identity.get("earliest_restorable_time")
    return {
        "title": "Continuous backup",
        "intro": "Provider backup policy. Point-in-time restore is available between the earliest and latest restorable times.",
        "columns": ["Setting", "Value"],
        "rows": [
            ["Retention", _days(identity.get("backup_retention_days"))],
            ["Backup window (UTC)", identity.get("backup_window") or "—"],
            ["Maintenance window", identity.get("maintenance_window") or "—"],
            ["Earliest restorable", _display_time(str(earliest) if earliest else None)],
            ["Latest restorable", _display_time(str(latest) if latest else None)],
            ["Storage encryption", "On" if identity.get("storage_encrypted") else "Off"],
        ],
    }


def _plan_section(plans: List[BackupPlan]) -> Dict[str, Any]:
    rows = []
    for plan in plans:
        policy = _policy(plan.encryption_policy)
        name = policy.get("name") or "SQL backup"
        databases = policy.get("databases")
        scope = ", ".join(databases) if isinstance(databases, list) and databases else "—"
        rows.append([
            str(name),
            plan.schedule or "—",
            "Enabled" if plan.enabled else "Disabled",
            _status_label(plan.last_status) if plan.last_status else "—",
            scope,
            _display_time(plan.next_run_at.isoformat() if plan.next_run_at else None),
        ])
    return {
        "title": "Schedules",
        "intro": "Backup schedules stored for this cluster.",
        "columns": ["Name", "Cron", "State", "Last status", "Databases", "Next run"],
        "rows": rows,
    }


def _run_section(runs: List[BackupRun]) -> Dict[str, Any]:
    rows = []
    for run in runs:
        meta = run.meta_data if isinstance(run.meta_data, dict) else {}
        kind = meta.get("kind") or meta.get("backup_type") or meta.get("method") or meta.get("type") or "Backup"
        database = meta.get("database") or "—"
        rows.append([
            _display_time(run.started_at.isoformat() if run.started_at else None),
            _text(kind).replace("_", " ").title(),
            str(database),
            _status_label(run.status),
            format_bytes(run.size_bytes) if run.size_bytes else "—",
            _duration(run.started_at, run.completed_at),
            run.artifact_uri or "—",
        ])
    return {
        "title": "Backup runs",
        "intro": "Runs that started inside the selected period.",
        "columns": ["Started", "Kind", "Database", "Status", "Size", "Duration", "Artifact"],
        "rows": rows,
    }


def _load(identity: Dict[str, Any]) -> Dict[str, Any]:
    from .cloud_host_metrics import cluster_load_metrics
    return cluster_load_metrics(identity)


def _policy(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _role_counts(nodes: list) -> tuple:
    writers = len([node for node in nodes if (node.role or "").lower() in _WRITER_ROLES])
    readers = len([node for node in nodes if (node.role or "").lower() in _READER_ROLES])
    return writers, readers


def _role_label(role: Optional[str]) -> str:
    value = (role or "").lower()
    if value in _WRITER_ROLES:
        return "Writer"
    if value in _READER_ROLES:
        return "Reader"
    return _text(role).replace("_", " ").title() or "—"


def _status_label(value: Optional[str]) -> str:
    text = _text(value).replace("_", " ").replace("-", " ").strip()
    return text.title() if text else "—"


def _engine_label(engine: Optional[str]) -> str:
    labels = {
        "postgresql": "PostgreSQL",
        "mysql": "MySQL",
        "mariadb": "MariaDB",
        "mongodb": "MongoDB",
        "redis": "Redis",
        "valkey": "Valkey",
        "clickhouse": "ClickHouse",
    }
    key = (engine or "").lower()
    if key.startswith("postgres"):
        return "PostgreSQL"
    return labels.get(key, _text(engine))


def _period_label(start: Optional[str], end: Optional[str]) -> str:
    if start and end:
        return f"{start[:10]} – {end[:10]}"
    return "—"


def _display_time(value: Optional[str]) -> str:
    if not value:
        return "—"
    text = str(value).replace("T", " ").replace("+00:00", " UTC").replace("Z", " UTC")
    return text[:22].strip()


def _display_value(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)[:180]
    return str(value)


def _pct(value: Any) -> str:
    if value is None:
        return "—"
    return f"{float(value):.1f}%"


def _count(value: Any) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.0f}"


def _ms(value: Any) -> str:
    if value is None:
        return "—"
    return f"{float(value):.2f} ms"


def _lag(value: Any) -> str:
    if value is None:
        return "—"
    milliseconds = float(value)
    if milliseconds >= 1000:
        return f"{milliseconds / 1000:.1f} s"
    return f"{milliseconds:.0f} ms"


def _rate(value: Any) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.1f}/s"


def _memory_gb(value: Any) -> str:
    if value is None:
        return "—"
    return f"{float(value):.1f} GiB"


def _days(value: Any) -> str:
    if value is None:
        return "—"
    return f"{value} days"


def _duration(started: Optional[datetime], completed: Optional[datetime]) -> str:
    if not started or not completed:
        return "—"
    seconds = int((completed - started).total_seconds())
    if seconds < 0:
        return "—"
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m {seconds}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def render_report_pdf(
    *,
    cluster_name: str,
    engine: str,
    version: str,
    report_type: str,
    report_name: str,
    status: str,
    created_at: Optional[str],
    start_date: Optional[str],
    end_date: Optional[str],
    content: Dict[str, Any],
    brand_name: Optional[str] = None,
    db: Optional[Session] = None,
) -> bytes:
    """Render the same report document as a PDF file."""
    import io

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from .company_branding import get_company_brand

    company_name = (brand_name or get_company_brand(db).get("name") or "MonitrixDB").strip() or "MonitrixDB"
    document = document_from_content(content if isinstance(content, dict) else {}, report_name)
    title = _text(document.get("title") or report_name or report_type) or "Report"
    summary = _text(document.get("summary") or "")
    highlights = document.get("highlights") if isinstance(document.get("highlights"), list) else []
    sections = document.get("sections") if isinstance(document.get("sections"), list) else []
    engine_label = " ".join(part for part in (_engine_label(engine), version or "") if part).strip() or "—"
    period = _period_label(start_date, end_date)
    generated = _display_time(created_at or document.get("generated_at"))
    page = landscape(A4)
    ink = colors.HexColor("#1F2430")
    muted = colors.HexColor("#6B7280")
    line = colors.HexColor("#E5E7EB")
    wash = colors.HexColor("#F7F6FB")
    brand = colors.HexColor("#5B43C6")

    brand_style = ParagraphStyle("brand", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=brand, tracking=1.2)
    title_style = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=ink)
    body_style = ParagraphStyle("body", fontName="Helvetica", fontSize=9, leading=13, textColor=colors.HexColor("#374151"))
    label_style = ParagraphStyle("label", fontName="Helvetica", fontSize=7, leading=9, textColor=muted)
    value_style = ParagraphStyle("value", fontName="Helvetica", fontSize=9, leading=12, textColor=ink)
    section_style = ParagraphStyle("section", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=ink, spaceBefore=4)
    intro_style = ParagraphStyle("intro", fontName="Helvetica", fontSize=8, leading=11, textColor=muted)
    head_style = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=7, leading=9, textColor=muted)
    cell_style = ParagraphStyle("cell", fontName="Helvetica", fontSize=8, leading=10, textColor=ink)

    story = [
        Paragraph(_pdf_escape(company_name.upper()), brand_style),
        Spacer(1, 4),
        Paragraph(_pdf_escape(title), title_style),
        Spacer(1, 10),
    ]
    facts = [
        [Paragraph("CLUSTER", label_style), Paragraph("ENGINE", label_style), Paragraph("PERIOD", label_style), Paragraph("GENERATED", label_style)],
        [
            Paragraph(_pdf_escape(cluster_name), value_style),
            Paragraph(_pdf_escape(engine_label), value_style),
            Paragraph(_pdf_escape(period), value_style),
            Paragraph(_pdf_escape(generated), value_style),
        ],
    ]
    fact_table = Table(facts, colWidths=[190, 190, 170, 170])
    fact_table.setStyle(TableStyle([
        ("LINEABOVE", (0, 0), (-1, 0), 0.4, line),
        ("TOPPADDING", (0, 0), (-1, 0), 6),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))
    story.append(fact_table)
    if summary:
        story.append(Spacer(1, 6))
        story.append(Paragraph(_pdf_escape(summary), body_style))
    if highlights:
        story.append(Spacer(1, 10))
        cells = []
        for item in highlights:
            if not isinstance(item, dict):
                continue
            label = _pdf_escape(_text(item.get("label")).upper())
            value = _pdf_escape(_text(item.get("value")) or "—")
            cells.append(Paragraph(f"{label}<br/><font size='12'><b>{value}</b></font>", value_style))
        if cells:
            width = min(180, (page[0] - 72) / len(cells))
            kpi = Table([cells], colWidths=[width] * len(cells))
            kpi.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), wash),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story.append(kpi)
    for section in sections:
        if not isinstance(section, dict):
            continue
        story.append(Spacer(1, 14))
        story.append(Paragraph(_pdf_escape(_text(section.get("title") or "Details")), section_style))
        if section.get("intro"):
            story.append(Spacer(1, 2))
            story.append(Paragraph(_pdf_escape(_text(section.get("intro"))), intro_style))
        columns = section.get("columns") if isinstance(section.get("columns"), list) else []
        rows = section.get("rows") if isinstance(section.get("rows"), list) else []
        if not columns:
            continue
        if not rows:
            story.append(Spacer(1, 4))
            story.append(Paragraph("No rows in this period.", intro_style))
            continue
        header = [Paragraph(_pdf_escape(_text(column)), head_style) for column in columns]
        body = []
        for row in rows:
            cells = row if isinstance(row, list) else [row]
            body.append([Paragraph(_pdf_escape(_text(cell) or "—"), cell_style) for cell in cells])
        usable = page[0] - 72
        width = usable / max(len(columns), 1)
        table = Table([header, *body], colWidths=[width] * len(columns), repeatRows=1)
        table.setStyle(TableStyle([
            ("LINEBELOW", (0, 0), (-1, 0), 0.6, line),
            ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#F1F2F5")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, 0), colors.white),
        ]))
        story.append(Spacer(1, 6))
        story.append(table)
    story.append(Spacer(1, 16))
    story.append(Paragraph(
        _pdf_escape(f"Status {_text(status or 'completed').title()}."),
        intro_style,
    ))

    buffer = io.BytesIO()

    def _decorate(pdf_canvas, doc):
        pdf_canvas.saveState()
        pdf_canvas.setStrokeColor(brand)
        pdf_canvas.setLineWidth(2)
        pdf_canvas.line(36, page[1] - 26, page[0] - 36, page[1] - 26)
        pdf_canvas.setFont("Helvetica", 8)
        pdf_canvas.setFillColor(muted)
        pdf_canvas.drawString(
            36,
            20,
            f"Prepared by {company_name}. Cloud figures are the latest sample at generation time.",
        )
        pdf_canvas.drawRightString(page[0] - 36, 20, str(pdf_canvas.getPageNumber()))
        pdf_canvas.restoreState()

    pdf = SimpleDocTemplate(
        buffer,
        pagesize=page,
        leftMargin=36,
        rightMargin=36,
        topMargin=40,
        bottomMargin=36,
        title=f"{title} — {cluster_name}",
        author=company_name,
    )
    pdf.build(story, onFirstPage=_decorate, onLaterPages=_decorate)
    return buffer.getvalue()


def _pdf_escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
