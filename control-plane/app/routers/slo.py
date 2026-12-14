from typing import Any, Dict, Optional, List

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from psycopg import connect
from psycopg.rows import dict_row

from ..database import SessionLocal
from ..models import Cluster, ClusterSLOConfig, Node
from ..services.query_based_monitoring import QueryBasedMonitoringService
from ..services.connection_manager import get_cluster_connection_string
from ..services.ai_recommendations import (
    is_ai_enabled,
    generate_postgres_slo_incident_report,
)


router = APIRouter(prefix="/clusters/{cluster_id}/slo", tags=["slo"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class ClusterSLOUpdate(BaseModel):
    latency_p99_ms: Optional[float] = Field(
        default=None, description="Target p99 latency in milliseconds (optional)"
    )
    error_rate_pct: Optional[float] = Field(
        default=None, description="Maximum acceptable rollback/error rate in percent"
    )
    replication_lag_s: Optional[float] = Field(
        default=None, description="Maximum acceptable replication lag in seconds"
    )


class IncidentMitigationRequest(BaseModel):
    """
    Request payload for one-click SLO incident mitigations.

    We intentionally support a small, conservative set of actions that are
    reasonably safe to trigger from the incident assistant:
    - kill_long_running_queries: terminate the longest running client queries
    - vacuum_bloat_tables: run VACUUM (ANALYZE) on the most bloated tables
    """

    action: str = Field(
        ...,
        description=(
            "Mitigation action to run. Supported values: "
            "'kill_long_running_queries', 'vacuum_bloat_tables'."
        ),
    )
    max_items: int = Field(
        3,
        ge=1,
        le=20,
        description="Maximum number of queries or tables to affect in a single run.",
    )


def _load_or_default_slo_config(cluster: Cluster, db: Session) -> ClusterSLOConfig:
    cfg: Optional[ClusterSLOConfig] = (
        db.query(ClusterSLOConfig).filter(ClusterSLOConfig.cluster_id == cluster.id).one_or_none()
    )
    if cfg:
        return cfg
    cfg = ClusterSLOConfig(cluster_id=str(cluster.id), objectives={})
    db.add(cfg)
    db.commit()
    db.refresh(cfg)
    return cfg


def _compute_postgres_slo_metrics(cluster: Cluster, db: Session) -> Dict[str, Optional[float]]:
    """
    Best-effort computation of SLO-related metrics for PostgreSQL clusters.

    Currently provides:
    - latency_p99_ms: via pg_stat_statements mean_exec_time percentile
    - error_rate_pct: via rollback_error_pct from QueryBasedMonitoringService
    - replication_lag_s: via replication_lag metric (on replicas)
    """
    engine = (cluster.engine or "").lower()
    if not engine.startswith("postgres"):
        return {"latency_p99_ms": None, "error_rate_pct": None, "replication_lag_s": None}

    # Find a primary node to build connection string
    primary_node: Optional[Node] = (
        db.query(Node)
        .filter(Node.cluster_id == cluster.id, Node.role.in_(["primary", "master", "leader"]))
        .first()
    )
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster.id).first()

    if not primary_node:
        return {"latency_p99_ms": None, "error_rate_pct": None, "replication_lag_s": None}

    try:
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
    except Exception:
        conn_string = None

    if not conn_string:
        return {"latency_p99_ms": None, "error_rate_pct": None, "replication_lag_s": None}

    try:
        monitoring_service = QueryBasedMonitoringService(conn_string)
    except Exception:
        return {"latency_p99_ms": None, "error_rate_pct": None, "replication_lag_s": None}

    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=5)
    step_seconds = 60

    def _latest(points: Any) -> Optional[float]:
        try:
            if not points:
                return None
            return float(points[-1].get("value", 0))
        except Exception:
            return None

    # Get latency p99 from pg_stat_statements
    latency_points = monitoring_service.get_latency_p99_metric(start, end, step_seconds)
    error_points = monitoring_service.get_rollback_error_pct_metric(start, end, step_seconds)
    lag_points = monitoring_service.get_replication_lag_metric(start, end, step_seconds)

    return {
        "latency_p99_ms": _latest(latency_points),
        "error_rate_pct": _latest(error_points),
        "replication_lag_s": _latest(lag_points),
    }


def _build_incident_context(
    monitoring_service: QueryBasedMonitoringService,
    start: datetime,
    end: datetime,
) -> Dict[str, Any]:
    """
    Collect additional context for SLO incident analysis:
    - live metrics snapshot
    - top slow queries
    - top bloat tables
    """
    step_seconds = 60

    def _latest(points: List[Dict[str, Any]]) -> Optional[float]:
        try:
            if not points:
                return None
            return float(points[-1].get("value", 0))
        except Exception:
            return None

    try:
        connections = monitoring_service.get_connections_metric(start, end, step_seconds)
    except Exception:
        connections = []
    try:
        cache_hit = monitoring_service.get_cache_hit_ratio_metric(start, end, step_seconds)
    except Exception:
        cache_hit = []
    try:
        error_pct = monitoring_service.get_rollback_error_pct_metric(start, end, step_seconds)
    except Exception:
        error_pct = []
    try:
        lag = monitoring_service.get_replication_lag_metric(start, end, step_seconds)
    except Exception:
        lag = []

    top_slow = []
    top_bloat = []
    try:
        top_slow = monitoring_service.get_top_slow_queries(limit=5)
    except Exception:
        top_slow = []
    try:
        top_bloat = monitoring_service.get_top_bloat_tables(limit=5)
    except Exception:
        top_bloat = []

    return {
        "live_metrics": {
            "connections": _latest(connections),
            "cache_hit_ratio_pct": _latest(cache_hit),
            "error_rate_pct": _latest(error_pct),
            "replication_lag_s": _latest(lag),
        },
        "top_slow_queries": top_slow,
        "top_bloat_tables": top_bloat,
    }


@router.get("")
def get_cluster_slo(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get SLO configuration and current status for a cluster.

    Currently supports PostgreSQL clusters with:
    - latency_p99_ms (target only, current value = null for now)
    - error_rate_pct
    - replication_lag_s
    """
    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    if engine_lower == "clickhouse":
        # ClickHouse SLO template: query latency, errors, replication (Keeper)
        cfg = _load_or_default_slo_config(cluster, db)
        objectives = cfg.objectives or {}
        default_objectives = {
            "query_latency_p99_ms": 500.0,
            "error_rate_pct": 1.0,
            "replication_lag_s": 60.0,
        }
        for k, v in default_objectives.items():
            if k not in objectives:
                objectives[k] = v
        slo_clickhouse: Dict[str, Dict[str, Any]] = {
            "query_latency_p99_ms": {"target": objectives.get("query_latency_p99_ms"), "current": None, "status": "not_configured"},
            "error_rate_pct": {"target": objectives.get("error_rate_pct"), "current": None, "status": "not_configured"},
            "replication_lag_s": {"target": objectives.get("replication_lag_s"), "current": None, "status": "not_configured"},
        }
        return {
            "cluster_id": str(cluster.id),
            "engine": cluster.engine,
            "slo": slo_clickhouse,
            "overall_status": "not_configured",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "message": "ClickHouse SLO: use Prometheus/ClickHouse exporter for query latency and replication metrics. Alert rules are in Analysis Rules.",
        }

    cfg = _load_or_default_slo_config(cluster, db)
    objectives: Dict[str, Any] = cfg.objectives or {}

    # Compute live metrics for PostgreSQL clusters
    live_metrics = _compute_postgres_slo_metrics(cluster, db)

    slo: Dict[str, Dict[str, Any]] = {}

    # Latency p99: computed from pg_stat_statements
    latency_target = objectives.get("latency_p99_ms")
    latency_current = live_metrics.get("latency_p99_ms")
    if latency_target is None:
        latency_status = "not_configured"
    elif latency_current is None:
        latency_status = "unknown"
    else:
        latency_status = "met" if latency_current <= latency_target else "breached"
    slo["latency_p99_ms"] = {
        "target": latency_target,
        "current": latency_current,
        "status": latency_status,
    }

    # Error rate
    error_target = objectives.get("error_rate_pct")
    error_current = live_metrics.get("error_rate_pct")
    if error_target is None:
        error_status = "not_configured"
    elif error_current is None:
        error_status = "unknown"
    else:
        error_status = "met" if error_current <= error_target else "breached"
    slo["error_rate_pct"] = {
        "target": error_target,
        "current": error_current,
        "status": error_status,
    }

    # Replication lag
    lag_target = objectives.get("replication_lag_s")
    lag_current = live_metrics.get("replication_lag_s")
    if lag_target is None:
        lag_status = "not_configured"
    elif lag_current is None:
        lag_status = "unknown"
    else:
        lag_status = "met" if lag_current <= lag_target else "breached"
    slo["replication_lag_s"] = {
        "target": lag_target,
        "current": lag_current,
        "status": lag_status,
    }

    # Overall status
    statuses = [v["status"] for v in slo.values()]
    if all(s in ("not_configured",) for s in statuses):
        overall = "not_configured"
    elif any(s == "breached" for s in statuses):
        overall = "breached"
    elif any(s == "unknown" for s in statuses):
        overall = "partial"
    elif any(s == "met" for s in statuses):
        overall = "met"
    else:
        overall = "unknown"

    return {
        "cluster_id": str(cluster.id),
        "engine": cluster.engine,
        "slo": slo,
        "overall_status": overall,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.put("")
def upsert_cluster_slo(
    cluster_id: str,
    payload: ClusterSLOUpdate,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Update SLO targets for a cluster.

    Any field set to null will be removed from the objectives dictionary.
    """
    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    cfg = _load_or_default_slo_config(cluster, db)
    objectives = dict(cfg.objectives or {})

    for key in ("latency_p99_ms", "error_rate_pct", "replication_lag_s"):
        value = getattr(payload, key)
        if value is None:
            objectives.pop(key, None)
        else:
            objectives[key] = float(value)

    cfg.objectives = objectives
    db.add(cfg)
    db.commit()
    db.refresh(cfg)

    # Return updated config + status
    return get_cluster_slo(cluster_id=cluster_id, db=db)


@router.get("/incident")
def get_slo_incident_report(
    cluster_id: str,
    window_minutes: int = Query(
        10,
        ge=1,
        le=60,
        description="Approximate time window (minutes) for live metrics context",
    ),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Generate an AI-assisted incident report for SLO breaches on a PostgreSQL cluster.

    Returns:
        - current SLO status
        - which dimensions are breached
        - AI-generated incident summary and recommendations
    """
    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine = (cluster.engine or "").lower()
    if not engine.startswith("postgres"):
        raise HTTPException(
            status_code=400,
            detail="SLO incident assistant is currently only supported for PostgreSQL clusters",
        )

    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration is not configured. Set OPENROUTER_API_KEY in control-plane .env to enable AI recommendations.",
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)

    # Reuse existing SLO computation
    cfg = _load_or_default_slo_config(cluster, db)
    objectives: Dict[str, Any] = cfg.objectives or {}

    live_metrics = _compute_postgres_slo_metrics(cluster, db)

    slo: Dict[str, Dict[str, Any]] = {}

    # Latency p99: computed from pg_stat_statements
    latency_target = objectives.get("latency_p99_ms")
    latency_current = live_metrics.get("latency_p99_ms")
    if latency_target is None:
        latency_status = "not_configured"
    elif latency_current is None:
        latency_status = "unknown"
    else:
        latency_status = "met" if latency_current <= latency_target else "breached"
    slo["latency_p99_ms"] = {
        "target": latency_target,
        "current": latency_current,
        "status": latency_status,
    }

    # Error rate
    error_target = objectives.get("error_rate_pct")
    error_current = live_metrics.get("error_rate_pct")
    if error_target is None:
        error_status = "not_configured"
    elif error_current is None:
        error_status = "unknown"
    else:
        error_status = "met" if error_current <= error_target else "breached"
    slo["error_rate_pct"] = {
        "target": error_target,
        "current": error_current,
        "status": error_status,
    }

    # Replication lag
    lag_target = objectives.get("replication_lag_s")
    lag_current = live_metrics.get("replication_lag_s")
    if lag_target is None:
        lag_status = "not_configured"
    elif lag_current is None:
        lag_status = "unknown"
    else:
        lag_status = "met" if lag_current <= lag_target else "breached"
    slo["replication_lag_s"] = {
        "target": lag_target,
        "current": lag_current,
        "status": lag_status,
    }

    statuses = [v["status"] for v in slo.values()]
    if all(s in ("not_configured",) for s in statuses):
        overall = "not_configured"
    elif any(s == "breached" for s in statuses):
        overall = "breached"
    elif any(s == "unknown" for s in statuses):
        overall = "partial"
    elif any(s == "met" for s in statuses):
        overall = "met"
    else:
        overall = "unknown"

    breached_dims = [name for name, v in slo.items() if v["status"] == "breached"]

    # Build incident monitoring context if possible
    incident_context: Dict[str, Any] = {"slo": slo, "overall_status": overall, "breached": breached_dims}

    # Attempt to get richer monitoring context via QueryBasedMonitoringService
    primary_node: Optional[Node] = (
        db.query(Node)
        .filter(Node.cluster_id == cluster.id, Node.role.in_(["primary", "master", "leader"]))
        .first()
    )
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster.id).first()

    if primary_node:
        try:
            conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        except Exception:
            conn_string = None

        if conn_string:
            try:
                monitoring_service = QueryBasedMonitoringService(conn_string)
                end = datetime.now(timezone.utc)
                start = end - timedelta(minutes=window_minutes or 10)
                extra_ctx = _build_incident_context(monitoring_service, start, end)
                incident_context.update(extra_ctx)
            except Exception:
                # Best-effort; ignore if query-based monitoring cannot be initialized
                pass

    # Let AI generate the incident report
    ai_result = generate_postgres_slo_incident_report(
        cluster=cluster,
        slo={"slo": slo, "overall_status": overall, "breached": breached_dims},
        context=incident_context,
    )

    if not ai_result.get("success"):
        raise HTTPException(
            status_code=502,
            detail=ai_result.get("error", "Failed to generate SLO incident report"),
        )

    record_ai_usage(db, org, ai_result)
    return {
        "cluster_id": str(cluster.id),
        "engine": cluster.engine,
        "slo": slo,
        "overall_status": overall,
        "breached_dimensions": breached_dims,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ai_report": ai_result.get("report"),
        "ai_model": ai_result.get("model"),
        "ai_usage": ai_result.get("usage"),
    }


@router.post("/incident/mitigate")
def run_slo_incident_mitigation(
    cluster_id: str,
    payload: IncidentMitigationRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Execute a conservative, one-click mitigation for an ongoing SLO incident.

    This endpoint is intentionally limited to a small set of safe operations:

    - kill_long_running_queries:
        Uses pg_stat_activity to find the longest running client queries and
        terminates up to `max_items` of them via pg_terminate_backend().

    - vacuum_bloat_tables:
        Uses QueryBasedMonitoringService.get_top_bloat_tables() to identify the
        tables with the highest dead-tuple ratio and runs VACUUM (ANALYZE) on up
        to `max_items` of them.
    """
    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine = (cluster.engine or "").lower()
    if not engine.startswith("postgres"):
        raise HTTPException(
            status_code=400,
            detail="SLO incident mitigations are currently only supported for PostgreSQL clusters",
        )

    # Reuse the same primary-node selection logic as SLO computation
    primary_node: Optional[Node] = (
        db.query(Node)
        .filter(Node.cluster_id == cluster.id, Node.role.in_(["primary", "master", "leader"]))
        .first()
    )
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster.id).first()

    if not primary_node:
        raise HTTPException(status_code=400, detail="No primary node found for this cluster")

    try:
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=500,
            detail=f"Failed to resolve primary connection string: {e}",
        ) from e

    if not conn_string:
        raise HTTPException(status_code=500, detail="Cannot establish connection (empty connection string)")

    # Normalise max_items to a safe range
    max_items = payload.max_items or 3
    if max_items < 1:
        max_items = 1
    if max_items > 20:
        max_items = 20

    action = payload.action.strip().lower()

    # Open a direct psycopg connection for low-level operations
    conn = None
    try:
        conn = connect(conninfo=conn_string, row_factory=dict_row)
        # VACUUM and pg_terminate_backend both prefer autocommit behaviour
        conn.autocommit = True

        if action == "kill_long_running_queries":
            killed: List[Dict[str, Any]] = []
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        pid,
                        EXTRACT(EPOCH FROM (now() - query_start)) AS duration_seconds,
                        state,
                        backend_type,
                        query
                    FROM pg_stat_activity
                    WHERE pid <> pg_backend_pid()
                      AND state = 'active'
                      AND backend_type = 'client backend'
                    ORDER BY duration_seconds DESC
                    LIMIT %s
                    """,
                    (max_items,),
                )
                rows = cur.fetchall() or []

                for row in rows:
                    pid = int(row.get("pid"))
                    duration_seconds = float(row.get("duration_seconds") or 0.0)
                    state = row.get("state")
                    backend_type = row.get("backend_type")
                    query_text = row.get("query") or ""

                    cur.execute("SELECT pg_terminate_backend(%s)", (pid,))
                    res = cur.fetchone()
                    terminated = bool(res[0]) if res is not None else False

                    killed.append(
                        {
                            "pid": pid,
                            "duration_seconds": round(duration_seconds, 2),
                            "state": state,
                            "backend_type": backend_type,
                            "query": query_text[:200],
                            "terminated": terminated,
                        },
                    )

            return {
                "cluster_id": str(cluster.id),
                "action": action,
                "max_items": max_items,
                "killed": killed,
            }

        if action == "vacuum_bloat_tables":
            # Reuse the query-based monitoring service to detect bloated tables
            monitoring_service = QueryBasedMonitoringService(conn_string)
            top_bloat = monitoring_service.get_top_bloat_tables(limit=max_items)

            vacuumed: List[Dict[str, Any]] = []
            skipped: List[Dict[str, Any]] = []

            with conn.cursor() as cur:
                for table_info in top_bloat:
                    schema = table_info.get("schema") or "public"
                    relname = table_info.get("table")
                    dead_ratio = float(table_info.get("dead_ratio_pct", 0.0) or 0.0)

                    if not relname:
                        skipped.append(
                            {
                                "schema": schema,
                                "table": relname,
                                "reason": "missing table name",
                            },
                        )
                        continue

                    ident = f'"{schema}"."{relname}"'
                    try:
                        # VACUUM cannot run inside a transaction block, hence autocommit=True on conn
                        cur.execute(f"VACUUM (ANALYZE) {ident}")
                        vacuumed.append(
                            {
                                "schema": schema,
                                "table": relname,
                                "dead_ratio_pct_before": dead_ratio,
                            },
                        )
                    except Exception as exc:  # noqa: BLE001
                        skipped.append(
                            {
                                "schema": schema,
                                "table": relname,
                                "dead_ratio_pct_before": dead_ratio,
                                "reason": str(exc),
                            },
                        )

            return {
                "cluster_id": str(cluster.id),
                "action": action,
                "max_items": max_items,
                "vacuumed": vacuumed,
                "skipped": skipped,
            }

        # Unsupported/unknown action
        raise HTTPException(
            status_code=400,
            detail=(
                "Unsupported mitigation action. Supported values are: "
                "'kill_long_running_queries', 'vacuum_bloat_tables'."
            ),
        )
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(
            status_code=500,
            detail=f"Failed to execute SLO incident mitigation: {e}",
        ) from e
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

