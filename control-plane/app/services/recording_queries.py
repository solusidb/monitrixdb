"""PromQL helpers that prefer PMM-style recording rules (dbone:*) with raw fallbacks."""

from __future__ import annotations

from typing import Optional


def _promql_escape_ip(node_ip: str) -> str:
    """Escape IPs for PromQL regex matchers (Go strings reject \\.)."""
    return (node_ip or "").replace(".", "[.]")


def _instance_re(node_ip: str, ports: str = "9187|9188") -> str:
    escaped = _promql_escape_ip(node_ip)
    return f'instance=~"{escaped}:({ports})"'


def pg_qps(cluster_id: Optional[str] = None, node_ip: Optional[str] = None) -> str:
    """Transactions/sec (commits + rollbacks). Recording rule is 0–1 scale per instance."""
    if node_ip:
        filt = _instance_re(node_ip)
        return (
            f'(sum(dbone:pg:qps{{{filt}}}) or '
            f'sum(rate(pg_stat_database_xact_commit{{{filt}}}[5m]) + '
            f'rate(pg_stat_database_xact_rollback{{{filt}}}[5m])))'
        )
    if cluster_id:
        return (
            f'(sum(dbone:pg:qps{{cluster_id="{cluster_id}"}}) or '
            f'sum(rate(pg_stat_database_xact_commit{{cluster_id="{cluster_id}"}}[5m]) + '
            f'rate(pg_stat_database_xact_rollback{{cluster_id="{cluster_id}"}}[5m])))'
        )
    return (
        '(sum(dbone:pg:qps) or '
        'sum(rate(pg_stat_database_xact_commit[5m]) + rate(pg_stat_database_xact_rollback[5m])))'
    )


def pg_connections(cluster_id: Optional[str] = None, node_ip: Optional[str] = None) -> str:
    if node_ip:
        filt = _instance_re(node_ip)
        return f'(sum(dbone:pg:connections{{{filt}}}) or sum(pg_stat_activity_count{{{filt}}}))'
    if cluster_id:
        return (
            f'(sum(dbone:pg:connections{{cluster_id="{cluster_id}"}}) or '
            f'sum(pg_stat_activity_count{{cluster_id="{cluster_id}"}}))'
        )
    return '(sum(dbone:pg:connections) or sum(pg_stat_activity_count))'


def pg_cache_hit_ratio(
    cluster_id: Optional[str] = None,
    node_ip: Optional[str] = None,
    as_percent: bool = True,
) -> str:
    """Cache hit ratio. Recording rule is 0–1; multiply by 100 when as_percent."""
    scale = " * 100" if as_percent else ""
    if node_ip:
        filt = _instance_re(node_ip)
        raw = (
            f'(sum(rate(pg_stat_database_blks_hit{{{filt}}}[5m])) / '
            f'(sum(rate(pg_stat_database_blks_hit{{{filt}}}[5m])) + '
            f'sum(rate(pg_stat_database_blks_read{{{filt}}}[5m])) + 1e-9))'
        )
        return f'(avg(dbone:pg:cache_hit_ratio{{{filt}}}) or {raw}){scale}'
    if cluster_id:
        raw = (
            f'(sum(rate(pg_stat_database_blks_hit{{cluster_id="{cluster_id}"}}[5m])) / '
            f'(sum(rate(pg_stat_database_blks_hit{{cluster_id="{cluster_id}"}}[5m])) + '
            f'sum(rate(pg_stat_database_blks_read{{cluster_id="{cluster_id}"}}[5m])) + 1e-9))'
        )
        return f'(avg(dbone:pg:cache_hit_ratio{{cluster_id="{cluster_id}"}}) or {raw}){scale}'
    raw = (
        '(sum(rate(pg_stat_database_blks_hit[5m])) / '
        '(sum(rate(pg_stat_database_blks_hit[5m])) + '
        'sum(rate(pg_stat_database_blks_read[5m])) + 1e-9))'
    )
    return f'(avg(dbone:pg:cache_hit_ratio) or {raw}){scale}'


def pg_replication_lag(cluster_id: Optional[str] = None, node_ip: Optional[str] = None) -> str:
    if node_ip:
        filt = _instance_re(node_ip)
        return (
            f'(max(dbone:pg:replication_lag_seconds{{{filt}}}) or '
            f'max(pg_replication_lag_seconds{{{filt}}}) or '
            f'max(pg_replication_lag{{{filt}}}))'
        )
    if cluster_id:
        return (
            f'(max(dbone:pg:replication_lag_seconds{{cluster_id="{cluster_id}"}}) or '
            f'max(pg_replication_lag_seconds{{cluster_id="{cluster_id}"}}) or '
            f'max(pg_replication_lag{{cluster_id="{cluster_id}"}}))'
        )
    return (
        '(max(dbone:pg:replication_lag_seconds) or '
        'max(pg_replication_lag_seconds) or max(pg_replication_lag))'
    )


def pg_instance_label_queries(instance_label: str) -> dict:
    """Instant queries for a single postgres_exporter instance label (already includes key=value)."""
    # instance_label looks like: instance="1.2.3.4:9187"
    return {
        "tps": (
            f'(sum(dbone:pg:qps{{{instance_label}}}) or '
            f'sum(rate(pg_stat_database_xact_commit{{{instance_label}}}[5m]) + '
            f'rate(pg_stat_database_xact_rollback{{{instance_label}}}[5m])))'
        ),
        "connections": (
            f'(sum(dbone:pg:connections{{{instance_label}}}) or '
            f'sum(pg_stat_database_numbackends{{{instance_label}}}))'
        ),
        "active_connections": f'sum(pg_stat_activity_count{{{instance_label},state="active"}})',
        "cache_hit_ratio": (
            f'(avg(dbone:pg:cache_hit_ratio{{{instance_label}}}) or '
            f'(sum(rate(pg_stat_database_blks_hit{{{instance_label}}}[5m])) / '
            f'(sum(rate(pg_stat_database_blks_hit{{{instance_label}}}[5m])) + '
            f'sum(rate(pg_stat_database_blks_read{{{instance_label}}}[5m])) + 1e-9)))'
        ),
        "replication_lag": (
            f'(max(dbone:pg:replication_lag_seconds{{{instance_label}}}) or '
            f'max(pg_replication_lag_seconds{{{instance_label}}}) or '
            f'max(pg_replication_lag{{{instance_label}}}))'
        ),
    }
