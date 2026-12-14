"""
Metric AI Analysis Router

Deep AI analysis of monitoring metrics (CPU, memory, disk, network, DB metrics).
Gathers correlated Prometheus evidence (not just the clicked chart) so recommendations
are specific: e.g. CPU spike → user vs iowait vs steal, load vs cores, QPS, connections.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging
import math
import os
import re
import requests
import statistics

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.ai_recommendations import is_ai_enabled, _get_openrouter_api_key, _get_openrouter_api_url

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/metrics/ai", tags=["metric-ai"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class MetricDataPoint(BaseModel):
    x: float = Field(..., description="Timestamp in milliseconds")
    y: float = Field(..., description="Metric value")


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    if n != n or n in (float("inf"), float("-inf")):
        return default
    return n


class MetricStats(BaseModel):
    current: float
    min: float
    max: float
    avg: float
    trend: str = Field(..., description="'increasing', 'decreasing', or 'stable'")
    change_percent: float
    data_points: int
    time_range_start: Optional[str] = None
    time_range_end: Optional[str] = None

    def sanitized(self) -> "MetricStats":
        return MetricStats(
            current=_finite(self.current),
            min=_finite(self.min),
            max=_finite(self.max),
            avg=_finite(self.avg),
            trend=self.trend if self.trend in ("increasing", "decreasing", "stable") else "stable",
            change_percent=_finite(self.change_percent),
            data_points=int(self.data_points or 0),
            time_range_start=self.time_range_start,
            time_range_end=self.time_range_end,
        )


class MetricAnalysisRequest(BaseModel):
    cluster_id: str
    metric_title: str
    metric_type: str
    node_ip: Optional[str] = None
    engine: Optional[str] = None
    unit: Optional[str] = None
    stats: MetricStats
    sample_data: List[MetricDataPoint] = Field(default_factory=list)


def _normalize_metric_family(metric_type: str, metric_title: str) -> str:
    key = f"{metric_type} {metric_title}".lower()
    if any(t in key for t in ("cpu", "load")):
        return "cpu"
    if any(t in key for t in ("memory", "mem ", "swap", "rss")):
        return "memory"
    if any(t in key for t in ("disk", "iops", "filesystem", "io ")):
        return "disk"
    if any(t in key for t in ("network", "net ", "bandwidth")):
        return "network"
    if any(t in key for t in ("connection", "session")):
        return "connections"
    if any(t in key for t in ("lag", "replication", "replica")):
        return "replication"
    if any(t in key for t in ("qps", "tps", "throughput", "transaction")):
        return "throughput"
    return (metric_type or "generic").lower()


def _characterize_series(sample_data: List[MetricDataPoint]) -> Dict[str, Any]:
    """Derive spike / pattern features from the chart series the user clicked."""
    if not sample_data:
        return {"available": False}
    values = [_finite(p.y) for p in sample_data]
    times = [p.x for p in sample_data]
    n = len(values)
    avg = sum(values) / n
    try:
        stdev = statistics.pstdev(values) if n > 1 else 0.0
    except statistics.StatisticsError:
        stdev = 0.0
    sorted_vals = sorted(values)
    p50 = sorted_vals[n // 2]
    p95 = sorted_vals[max(0, int(n * 0.95) - 1)]
    peak_idx = max(range(n), key=lambda i: values[i])
    peak = values[peak_idx]
    peak_ts = datetime.fromtimestamp(times[peak_idx] / 1000, tz=timezone.utc).isoformat()
    threshold = avg + max(2.0 * stdev, abs(avg) * 0.25 if avg else 5.0)
    above = [i for i, v in enumerate(values) if v >= threshold]
    spike_windows = 0
    if above:
        spike_windows = 1
        for a, b in zip(above, above[1:]):
            if b > a + 1:
                spike_windows += 1
    # Approximate contiguous duration of last spike (points * median step)
    duration_seconds = None
    if len(times) >= 2 and above:
        steps = [times[i + 1] - times[i] for i in range(len(times) - 1) if times[i + 1] > times[i]]
        step_ms = statistics.median(steps) if steps else 60000
        # length of last contiguous run
        run = 1
        i = above[-1]
        while i - 1 in above or (i > 0 and (i - 1) in above):
            if i - 1 not in above:
                break
            run += 1
            i -= 1
        # recount properly
        last = above[-1]
        start = last
        while start - 1 in set(above):
            start -= 1
        run = last - start + 1
        duration_seconds = round((run * step_ms) / 1000.0, 1)

    return {
        "available": True,
        "points": n,
        "avg": round(avg, 3),
        "stdev": round(stdev, 3),
        "p50": round(p50, 3),
        "p95": round(p95, 3),
        "peak": round(peak, 3),
        "peak_at_utc": peak_ts,
        "spike_threshold": round(threshold, 3),
        "points_above_threshold": len(above),
        "estimated_spike_windows": spike_windows,
        "last_spike_duration_seconds_approx": duration_seconds,
        "peak_vs_avg_ratio": round(peak / avg, 3) if avg else None,
        "severity_hint": (
            "critical_spike" if peak >= max(avg * 2, avg + 3 * stdev) and peak >= 70
            else "elevated" if peak >= 60 or (avg and peak > avg * 1.5)
            else "normal_range"
        ),
    }


def _prom_scalar(prom_client, query: str) -> Optional[float]:
    try:
        result = prom_client.query_sync(query)
        if result.get("status") != "success":
            return None
        data = result.get("data") or {}
        results = data.get("result") or []
        if data.get("resultType") == "scalar":
            val = data.get("result") or [None, None]
            if isinstance(val, list) and len(val) >= 2:
                return _finite(val[1], default=float("nan")) if val[1] is not None else None
        if not results:
            return None
        value = results[0].get("value") or [None, None]
        if len(value) < 2 or value[1] is None:
            return None
        v = _finite(value[1], default=float("nan"))
        return None if math.isnan(v) else v
    except Exception as exc:
        logger.debug("Prometheus scalar query failed (%s): %s", query[:80], exc)
        return None


def _fmt_metric(value: Optional[float], unit: str = "") -> str:
    if value is None:
        return "n/a"
    if unit == "%":
        return f"{value:.2f}%"
    if unit == "bytes":
        for label, div in (("TB", 1024**4), ("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
            if abs(value) >= div:
                return f"{value / div:.2f} {label}"
        return f"{value:.0f} B"
    if unit == "ops":
        return f"{value:.2f}/s"
    if unit == "ms":
        return f"{value:.2f} ms"
    return f"{value:.3f}"


def _gather_correlated_evidence(
    cluster: Cluster,
    node_ip: Optional[str],
    metric_family: str,
    engine: Optional[str],
) -> Dict[str, Any]:
    """
    Pull live correlated signals from Prometheus so the LLM is not limited to one chart.
    IPs are not returned to the client prompt as raw values — only labelled signals.
    """
    from ..services.prometheus_client import PrometheusClient

    evidence: Dict[str, Any] = {
        "scope": "cluster" if not node_ip else "node",
        "engine": engine or cluster.engine,
        "topology": getattr(cluster, "topology", None),
        "checked": [],
        "signals": {},
        "errors": [],
    }
    try:
        prom_url = None
        if isinstance(cluster.labels, dict):
            prom_url = cluster.labels.get("prometheus_url")
        prom = PrometheusClient(base_url=prom_url)
    except Exception as exc:
        evidence["errors"].append(f"prometheus_client: {exc}")
        return evidence

    node_sel = f'instance="{node_ip}:9100"' if node_ip else ""
    # Broader match if exact :9100 miss
    node_re = f'instance=~"{re.escape(node_ip)}:.*"' if node_ip else ""

    def q(name: str, expr: str, unit: str = "") -> Optional[float]:
        evidence["checked"].append(name)
        val = _prom_scalar(prom, expr)
        if val is not None:
            evidence["signals"][name] = {"value": round(val, 4), "unit": unit, "display": _fmt_metric(val, unit)}
        return val

    def with_instance(metric_expr_tpl: str) -> List[str]:
        """Return candidate PromQL strings (exact then regex)."""
        out = []
        if node_sel:
            out.append(metric_expr_tpl.format(sel=node_sel))
        if node_re and node_re != node_sel:
            out.append(metric_expr_tpl.format(sel=node_re))
        if not out:
            # cluster-wide avg
            out.append(metric_expr_tpl.format(sel="").replace("{}", "").replace("{,}", "{"))
            # Fix empty selector edge cases
            out = [e.replace("{,", "{").replace(",}", "}") for e in out]
        return out

    def q_first(name: str, templates: List[str], unit: str = "") -> Optional[float]:
        evidence["checked"].append(name)
        for expr in templates:
            # Clean empty braces
            cleaned = expr.replace("{,", "{").replace(",}", "}")
            cleaned = re.sub(r'\{\s*\}', '', cleaned)
            val = _prom_scalar(prom, cleaned)
            if val is not None:
                evidence["signals"][name] = {
                    "value": round(val, 4),
                    "unit": unit,
                    "display": _fmt_metric(val, unit),
                }
                return val
        return None

    eng = (engine or cluster.engine or "").lower()

    # Always useful host context when node known
    if metric_family in ("cpu", "memory", "disk", "network", "generic", "load"):
        q_first(
            "cpu_busy_pct",
            with_instance('100 - (avg by (instance) (irate(node_cpu_seconds_total{{mode="idle",{sel}}}[5m])) * 100)'),
            "%",
        )
        q_first(
            "cpu_user_pct",
            with_instance('avg by (instance) (irate(node_cpu_seconds_total{{mode="user",{sel}}}[5m])) * 100'),
            "%",
        )
        q_first(
            "cpu_system_pct",
            with_instance('avg by (instance) (irate(node_cpu_seconds_total{{mode="system",{sel}}}[5m])) * 100'),
            "%",
        )
        q_first(
            "cpu_iowait_pct",
            with_instance('avg by (instance) (irate(node_cpu_seconds_total{{mode="iowait",{sel}}}[5m])) * 100'),
            "%",
        )
        q_first(
            "cpu_steal_pct",
            with_instance('avg by (instance) (irate(node_cpu_seconds_total{{mode="steal",{sel}}}[5m])) * 100'),
            "%",
        )
        q_first("load1", with_instance("node_load1{{{sel}}}"), "")
        q_first("load5", with_instance("node_load5{{{sel}}}"), "")
        q_first("load15", with_instance("node_load15{{{sel}}}"), "")
        q_first(
            "cpu_cores",
            with_instance('count(node_cpu_seconds_total{{mode="idle",{sel}}})'),
            "",
        )
        q_first(
            "memory_used_pct",
            with_instance(
                '(1 - (node_memory_MemAvailable_bytes{{{sel}}} / node_memory_MemTotal_bytes{{{sel}}})) * 100'
            ),
            "%",
        )
        q_first(
            "swap_used_bytes",
            with_instance("(node_memory_SwapTotal_bytes{{{sel}}} - node_memory_SwapFree_bytes{{{sel}}})"),
            "bytes",
        )
        q_first(
            "disk_root_used_pct",
            with_instance(
                '(1 - (node_filesystem_avail_bytes{{{sel},mountpoint="/"}} / '
                'node_filesystem_size_bytes{{{sel},mountpoint="/"}})) * 100'
            ),
            "%",
        )
        q_first(
            "disk_read_bytes_per_s",
            with_instance("sum(rate(node_disk_read_bytes_total{{{sel}}}[5m]))"),
            "bytes",
        )
        q_first(
            "disk_write_bytes_per_s",
            with_instance("sum(rate(node_disk_write_bytes_total{{{sel}}}[5m]))"),
            "bytes",
        )
        q_first(
            "disk_read_iops",
            with_instance("sum(rate(node_disk_reads_completed_total{{{sel}}}[5m]))"),
            "ops",
        )
        q_first(
            "disk_write_iops",
            with_instance("sum(rate(node_disk_writes_completed_total{{{sel}}}[5m]))"),
            "ops",
        )
        q_first(
            "network_rx_bytes_per_s",
            with_instance(
                'sum(rate(node_network_receive_bytes_total{{{sel},device!~"lo|veth.*|docker.*|br.*"}}[5m]))'
            ),
            "bytes",
        )
        q_first(
            "network_tx_bytes_per_s",
            with_instance(
                'sum(rate(node_network_transmit_bytes_total{{{sel},device!~"lo|veth.*|docker.*|br.*"}}[5m]))'
            ),
            "bytes",
        )

    # Engine-specific DB signals (instance may be :9187 / :9104)
    if node_ip:
        pg_re = f'instance=~"{re.escape(node_ip)}:(9187|9188)"'
        my_re = f'instance=~"{re.escape(node_ip)}:(9104)"'
    else:
        pg_re = ""
        my_re = ""

    if eng.startswith("postgres") or eng in ("timescaledb", "pgedge"):
        if pg_re:
            q("pg_up", f"pg_up{{{pg_re}}}", "")
            q(
                "pg_connections",
                f"sum(pg_stat_activity_count{{{pg_re}}}) or sum(pg_stat_database_numbackends{{{pg_re}}})",
                "",
            )
            q(
                "pg_active_connections",
                f'sum(pg_stat_activity_count{{{pg_re},state="active"}})',
                "",
            )
            q(
                "pg_qps",
                f"sum(rate(pg_stat_database_xact_commit{{{pg_re}}}[5m]) + "
                f"rate(pg_stat_database_xact_rollback{{{pg_re}}}[5m]))",
                "ops",
            )
            q(
                "pg_cache_hit_ratio_pct",
                f"(sum(rate(pg_stat_database_blks_hit{{{pg_re}}}[5m])) / "
                f"(sum(rate(pg_stat_database_blks_hit{{{pg_re}}}[5m])) + "
                f"sum(rate(pg_stat_database_blks_read{{{pg_re}}}[5m])) + 1e-9)) * 100",
                "%",
            )
            q(
                "pg_replication_lag_seconds",
                f"max(pg_replication_lag_seconds{{{pg_re}}}) or max(pg_replication_lag{{{pg_re}}})",
                "",
            )
            q(
                "pg_deadlocks_per_s",
                f"sum(rate(pg_stat_database_deadlocks{{{pg_re}}}[5m]))",
                "ops",
            )

    if eng in ("mysql", "mariadb", "percona") or eng.startswith("mysql"):
        if my_re:
            q("mysql_up", f"mysql_up{{{my_re}}}", "")
            q(
                "mysql_threads_running",
                f"mysql_global_status_threads_running{{{my_re}}}",
                "",
            )
            q(
                "mysql_threads_connected",
                f"mysql_global_status_threads_connected{{{my_re}}}",
                "",
            )
            q(
                "mysql_questions_per_s",
                f"rate(mysql_global_status_questions{{{my_re}}}[5m])",
                "ops",
            )
            q(
                "mysql_slow_queries_per_s",
                f"rate(mysql_global_status_slow_queries{{{my_re}}}[5m])",
                "ops",
            )
            q(
                "mysql_innodb_row_lock_waits_per_s",
                f"rate(mysql_global_status_innodb_row_lock_waits{{{my_re}}}[5m])",
                "ops",
            )
            q(
                "galera_wsrep_ready",
                f"mysql_global_status_wsrep_ready{{{my_re}}}",
                "",
            )
            q(
                "galera_local_state",
                f"mysql_global_status_wsrep_local_state{{{my_re}}}",
                "",
            )
            q(
                "galera_cluster_size",
                f"mysql_global_status_wsrep_cluster_size{{{my_re}}}",
                "",
            )

    # Interpretation hints for CPU (deterministic, helps the model stay grounded)
    hints: List[str] = []
    sig = evidence["signals"]
    if metric_family == "cpu":
        iowait = (sig.get("cpu_iowait_pct") or {}).get("value")
        steal = (sig.get("cpu_steal_pct") or {}).get("value")
        user = (sig.get("cpu_user_pct") or {}).get("value")
        system = (sig.get("cpu_system_pct") or {}).get("value")
        load1 = (sig.get("load1") or {}).get("value")
        cores = (sig.get("cpu_cores") or {}).get("value")
        if iowait is not None and iowait >= 15:
            hints.append(
                "High iowait suggests storage latency / saturation — investigate disk IOPS, "
                "fdatasync, vacuum/backup, or slow disks before blaming SQL CPU alone."
            )
        if steal is not None and steal >= 5:
            hints.append(
                "Elevated steal time indicates hypervisor CPU contention (noisy neighbor / undersized VM)."
            )
        if user is not None and user >= 50 and (iowait or 0) < 10:
            hints.append(
                "Dominant user-mode CPU points to query/application compute — check top SQL, "
                "missing indexes, nested loops, or analytical workloads."
            )
        if system is not None and system >= 20:
            hints.append(
                "High system CPU can indicate heavy context switching, networking softirqs, "
                "or kernel-side I/O — correlate with network pps and connection churn."
            )
        if load1 is not None and cores and load1 > cores * 1.2:
            hints.append(
                f"Load1 ({load1:.2f}) exceeds ~1.2× cores ({cores:.0f}) — runnable queue backlog / saturation."
            )
        qps = (sig.get("pg_qps") or sig.get("mysql_questions_per_s") or {}).get("value")
        if qps is not None and qps > 0 and user and user >= 40:
            hints.append(
                f"DB throughput ~{qps:.1f} ops/s concurrent with high user CPU — "
                "prioritize Query Analyzer / EXPLAIN of top time consumers."
            )
    evidence["interpretation_hints"] = hints
    return evidence


def _build_metric_analysis_system_prompt(engine: Optional[str] = None, metric_family: str = "generic") -> str:
    base = (
        "You are a principal SRE + database performance engineer writing for on-call UI.\n"
        "Inputs: (1) clicked metric series, (2) spike features, (3) LIVE correlated Prometheus signals.\n"
        "Ground every claim in provided numbers. If a signal is missing, write `n/a` — never invent metrics.\n"
        "\n"
        "Writing style (strict):\n"
        "- Clean, scannable Markdown. Short sentences. No filler.\n"
        "- Prefer bullets over paragraphs. Max 2 short sentences per bullet.\n"
        "- Bold key numbers and metric names (`**95%**`, `**iowait**`).\n"
        "- Do NOT repeat the same fact across sections.\n"
        "- Do NOT wrap the whole answer in a single wall of text.\n"
        "- Use the EXACT headings below (### only). No extra # headings.\n"
        "- Leave one blank line before each ### heading.\n"
        "\n"
        "### Current State\n"
        "Exactly 4–5 bullets:\n"
        "- Pattern: spike | sustained | drift\n"
        "- Peak / baseline (p50) / avg with units and peak time if known\n"
        "- Severity: normal | elevated | critical (one word + why in ≤8 words)\n"
        "- Duration / windows if available\n"
        "- One-line operational impact\n"
        "\n"
        "### Correlated Signals\n"
        "3–6 bullets. Each: `**signal** — value — confirms|contradicts|neutral — why (≤12 words)`.\n"
        "Cover CPU modes / load vs cores / memory / disk / DB workload when present.\n"
        "\n"
        "### Root Cause Hypotheses\n"
        "Exactly 3 ranked items as numbered list:\n"
        "1. **Most likely — <title>**\n"
        "   - Evidence: ...\n"
        "   - Against: ... (or `none`)\n"
        "   - Confirm: concrete check in dbOne / SQL / PromQL\n"
        "2. **Possible — <title>** (same 3 sub-bullets)\n"
        "3. **Less likely — <title>** (same 3 sub-bullets)\n"
        "\n"
        "### Analysis\n"
        "3–5 bullets only (NOT a long essay):\n"
        "- Timeline of the window\n"
        "- Saturation math (e.g. load vs cores, user vs iowait)\n"
        "- Workload vs infra vs config attribution\n"
        "- What is NOT the cause (if clear)\n"
        "- Risk if ignored (≤15 words)\n"
        "\n"
        "### Recommended Actions\n"
        "5–7 checkbox lines, most urgent first. One line each:\n"
        "- [ ] **[triage|mitigate|prevent]** <action> — verify: <how>\n"
        "Be specific (screen name, query class, knob). No vague 'optimize queries'.\n"
        "\n"
        "### Next Steps\n"
        "Numbered 1–5. Each: where in dbOne + what to look for + escalate if …\n"
    )
    if metric_family == "cpu":
        base += (
            "\nCPU playbook cues:\n"
            "- High iowait → storage / fsync / backup / SST\n"
            "- High steal → noisy neighbor / undersized VM\n"
            "- High user + rising QPS/threads → top SQL / indexes / connection storm\n"
            "- High user + flat QPS → single heavy query / maintenance job\n"
            "- Load ≫ cores with modest %CPU → D-state / blocked I/O\n"
        )
    if engine and "clickhouse" in (engine or "").lower():
        base += "\nClickHouse cues: merges/mutations, parts, query_log, Keeper lag.\n"
    if engine and any(x in (engine or "").lower() for x in ("mysql", "maria", "percona")):
        base += (
            "\nMySQL/Galera cues: threads_running vs connected, InnoDB lock waits, "
            "wsrep queue, SST/IST, slow queries.\n"
        )
    if engine and any(x in (engine or "").lower() for x in ("postgres", "timescale", "pgedge")):
        base += (
            "\nPostgreSQL cues: active backends, wait_event, pg_stat_statements, "
            "autovacuum, checkpoints, cache hit, replication lag.\n"
        )
    return base


def _evidence_block_for_prompt(evidence: Dict[str, Any], series: Dict[str, Any]) -> str:
    lines = ["Live correlated signals (from Prometheus at analysis time):"]
    signals = evidence.get("signals") or {}
    if not signals:
        lines.append("  (no correlated signals available — analyze the primary series only)")
    else:
        for name, meta in signals.items():
            lines.append(f"  - {name}: {meta.get('display', meta.get('value'))}")
    hints = evidence.get("interpretation_hints") or []
    if hints:
        lines.append("Deterministic interpretation hints:")
        for h in hints:
            lines.append(f"  - {h}")
    lines.append("Primary series features:")
    if series.get("available"):
        for k in (
            "avg", "p50", "p95", "peak", "peak_at_utc", "stdev",
            "spike_threshold", "points_above_threshold", "estimated_spike_windows",
            "last_spike_duration_seconds_approx", "peak_vs_avg_ratio", "severity_hint",
        ):
            if series.get(k) is not None:
                lines.append(f"  - {k}: {series[k]}")
    else:
        lines.append("  (series features unavailable)")
    checked = evidence.get("checked") or []
    if checked:
        lines.append("Signals checked: " + ", ".join(checked))
    return "\n".join(lines)


def _build_metric_analysis_prompt(
    request: MetricAnalysisRequest,
    evidence: Dict[str, Any],
    series: Dict[str, Any],
    metric_family: str,
) -> str:
    sample_summary = ""
    if request.sample_data:
        data = request.sample_data
        if len(data) > 12:
            # denser sampling around peak
            peak_i = max(range(len(data)), key=lambda i: _finite(data[i].y))
            idxs = sorted(set(
                list(range(0, min(3, len(data))))
                + list(range(max(0, peak_i - 2), min(len(data), peak_i + 3)))
                + list(range(max(0, len(data) // 2 - 1), min(len(data), len(data) // 2 + 2)))
                + list(range(max(0, len(data) - 3), len(data)))
            ))
            sample_points = [data[i] for i in idxs]
        else:
            sample_points = data
        sample_summary = "Primary metric samples (UTC -> value):\n"
        for point in sample_points:
            ts = datetime.fromtimestamp(point.x / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            sample_summary += f"  {ts}: {_finite(point.y):.2f}\n"

    node_identifier = "Specific node in cluster" if request.node_ip else "Cluster-wide / unspecified node"

    context = f"""
Metric title: {request.metric_title}
Metric type: {request.metric_type}
Metric family (normalized): {metric_family}
Unit: {request.unit or 'N/A'}
Database engine: {request.engine or evidence.get('engine') or 'Unknown'}
Topology: {evidence.get('topology') or 'unknown'}
Scope: {node_identifier}

Primary statistics:
- Current: {request.stats.current:.2f}
- Min: {request.stats.min:.2f}
- Max: {request.stats.max:.2f}
- Average: {request.stats.avg:.2f}
- Trend: {request.stats.trend} ({request.stats.change_percent:+.1f}% half-vs-half)
- Points: {request.stats.data_points}
- Window: {request.stats.time_range_start or 'N/A'} → {request.stats.time_range_end or 'N/A'}

{sample_summary}

{_evidence_block_for_prompt(evidence, series)}
"""

    return f"""Analyze this metric window for on-call triage.

{context}

Follow the system output template exactly (six ### sections, scannable bullets, no essay).
Attribute cause using correlated signals. Rank 3 hypotheses. Give concrete actions with verify steps.
Do not invent missing metrics.
"""


def generate_metric_analysis(
    request: MetricAnalysisRequest,
    engine: Optional[str] = None,
    evidence: Optional[Dict[str, Any]] = None,
    series: Optional[Dict[str, Any]] = None,
    metric_family: str = "generic",
) -> Dict[str, Any]:
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    evidence = evidence or {}
    series = series or {}
    system_prompt = _build_metric_analysis_system_prompt(engine or request.engine, metric_family)
    user_prompt = _build_metric_analysis_prompt(request, evidence, series, metric_family)

    temperature = float(os.getenv("OPENROUTER_TEMPERATURE", "0.25"))
    top_p = float(os.getenv("OPENROUTER_TOP_P", "0.9"))
    max_tokens = int(os.getenv("OPENROUTER_METRIC_AI_MAX_TOKENS", os.getenv("OPENROUTER_MAX_TOKENS", "6000")))

    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    headers["X-Title"] = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")

    url = _get_openrouter_api_url()
    timeout = int(os.getenv("OPENROUTER_METRIC_AI_TIMEOUT", "60"))

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    except Exception as e:
        logger.error(f"Error calling OpenRouter API for metric analysis: {e}")
        return {"success": False, "error": f"Failed to contact AI service: {e}"}

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (metric analysis): {err_msg}")
        return {"success": False, "error": f"AI service returned error: {err_msg}"}

    try:
        data = resp.json()
    except Exception as e:
        return {"success": False, "error": f"AI service returned invalid JSON: {e}"}

    choices = data.get("choices") or []
    if not choices:
        return {"success": False, "error": "AI service returned no choices."}

    content = choices[0].get("message", {}).get("content")
    if not content:
        content = choices[0].get("text") or str(choices[0])

    return {
        "success": True,
        "analysis": content,
        "metric_title": request.metric_title,
        "metric_type": request.metric_type,
        "metric_family": metric_family,
        "evidence": {
            "series_features": series,
            "correlated_signals": evidence.get("signals") or {},
            "signals_checked": evidence.get("checked") or [],
            "interpretation_hints": evidence.get("interpretation_hints") or [],
            "scope": evidence.get("scope"),
            "topology": evidence.get("topology"),
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": data.get("model"),
        "usage": data.get("usage"),
    }


@router.post("/analyze")
def analyze_metric(
    cluster_id: str,
    request: MetricAnalysisRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Deep AI analysis for a metric chart click.

    Gathers correlated Prometheus signals (CPU modes, load, memory, disk, DB QPS/threads)
    plus series spike features, then asks the LLM for ranked hypotheses and actions.
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration is not configured. Set OPENROUTER_API_KEY in control-plane .env to enable AI analysis.",
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)

    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    if not request.engine:
        request.engine = cluster.engine

    request.stats = request.stats.sanitized()
    cleaned_samples: List[MetricDataPoint] = []
    for point in request.sample_data or []:
        cleaned_samples.append(MetricDataPoint(x=_finite(point.x), y=_finite(point.y)))
    request.sample_data = cleaned_samples

    # Prefer a real cluster node IP if provided; ignore localhost noise
    node_ip = request.node_ip
    if node_ip in ("127.0.0.1", "localhost", "::1"):
        node_ip = None
    if node_ip:
        exists = (
            db.query(Node.id)
            .filter(Node.cluster_id == cluster.id, Node.ip == node_ip)
            .first()
        )
        if not exists:
            # still allow — exporter may use IP not stored exactly
            pass

    metric_family = _normalize_metric_family(request.metric_type, request.metric_title)
    series = _characterize_series(request.sample_data)
    evidence = _gather_correlated_evidence(cluster, node_ip, metric_family, request.engine)

    result = generate_metric_analysis(
        request,
        engine=cluster.engine,
        evidence=evidence,
        series=series,
        metric_family=metric_family,
    )

    if not result.get("success"):
        raise HTTPException(
            status_code=502,
            detail=result.get("error", "Failed to generate AI analysis"),
        )

    record_ai_usage(db, org, result)
    return result


def get_metric_analysis_system_prompt_for_engine(engine: Optional[str]) -> str:
    return _build_metric_analysis_system_prompt(engine)
