"""Query Analytics (QAN) history APIs — PMM-style digests (Postgres + MySQL)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..celery_app import celery_app
from ..database import SessionLocal, get_session_local
from ..models import Cluster
from ..services import qan_sampler as qan

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters", tags=["query-analytics"])


class QanSuggestionRequest(BaseModel):
    queryid: Optional[str] = None
    query: Optional[str] = None
    database: Optional[str] = None
    calls: float = 0
    total_exec_time_ms: float = 0
    mean_exec_time_ms: float = 0
    load_pct: float = 0
    rows: float = 0
    cache_hit_ratio: Optional[float] = None
    use_ai: bool = Field(False, description="Ask the AI tuner for extra guidance when configured")


def get_db():
    if SessionLocal is None:
        session_local = get_session_local()
        if session_local is None:
            raise HTTPException(status_code=503, detail="Database connection not available")
        db = session_local()
    else:
        db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _parse_ts(value: Optional[str], default: datetime) -> datetime:
    if not value:
        return default
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid timestamp: {value}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _require_qan_cluster(cluster_id: str, db: Session, expect: Optional[str] = None) -> Cluster:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    family = qan._engine_family(cluster.engine)
    if family is None:
        raise HTTPException(
            status_code=400,
            detail="QAN history is only available for PostgreSQL, MySQL/MariaDB, Redis, ClickHouse, or MongoDB clusters",
        )
    if expect and family != expect:
        raise HTTPException(
            status_code=400,
            detail=f"This endpoint is for {expect} clusters (got {family})",
        )
    return cluster


_QAN_ORDER_BY = (
    "load",
    "total_time",
    "calls",
    "latency",
    "rows",
    "wal",
    "query",
    "database",
    "cache",
)


def _digests(
    cluster_id: str,
    from_ts: Optional[str],
    to_ts: Optional[str],
    limit: int,
    order_by: str,
    database: Optional[str],
    db: Session,
    engine: str,
    order_dir: str = "desc",
) -> Dict[str, Any]:
    if order_by not in _QAN_ORDER_BY:
        raise HTTPException(
            status_code=400,
            detail=f"order_by must be one of: {', '.join(_QAN_ORDER_BY)}",
        )
    direction = (order_dir or "desc").lower()
    if direction not in ("asc", "desc"):
        raise HTTPException(status_code=400, detail="order_dir must be asc or desc")
    now = datetime.now(timezone.utc)
    end = _parse_ts(to_ts, now)
    start = _parse_ts(from_ts, end - timedelta(hours=1))
    if start >= end:
        raise HTTPException(status_code=400, detail="'from' must be before 'to'")
    result = qan.aggregate_qan(
        db,
        cluster_id,
        start,
        end,
        limit=limit,
        order_by=order_by,
        database=database,
        order_dir=direction,
    )
    result["engine"] = engine
    return result


def _timeseries(
    cluster_id: str,
    queryid: str,
    from_ts: Optional[str],
    to_ts: Optional[str],
    db: Session,
    engine: str,
) -> Dict[str, Any]:
    if queryid == "sample":
        raise HTTPException(status_code=405, detail="Use POST /qan/sample to trigger a sample")
    now = datetime.now(timezone.utc)
    end = _parse_ts(to_ts, now)
    start = _parse_ts(from_ts, end - timedelta(hours=6))
    if start >= end:
        raise HTTPException(status_code=400, detail="'from' must be before 'to'")
    result = qan.query_timeseries(db, cluster_id, queryid, start, end)
    result["engine"] = engine
    return result


def _trigger_sample(cluster: Cluster, cluster_id: str, async_run: bool, db: Session, engine: str) -> Dict[str, Any]:
    if async_run:
        try:
            celery_app.send_task("tasks.qan_sampler.sample_cluster", args=[cluster_id])
            return {"cluster_id": cluster_id, "engine": engine, "enqueued": True}
        except Exception as exc:
            logger.warning("Celery enqueue failed, running sync: %s", exc)
    result = qan.sample_cluster(db, cluster)
    return {"cluster_id": cluster_id, "engine": engine, "enqueued": False, "result": result}


def _suggestions(
    cluster: Cluster,
    body: QanSuggestionRequest,
    engine: str,
    db: Session,
) -> Dict[str, Any]:
    digest = {
        "queryid": body.queryid,
        "query": body.query,
        "database": body.database,
        "calls": body.calls,
        "total_exec_time_ms": body.total_exec_time_ms,
        "mean_exec_time_ms": body.mean_exec_time_ms,
        "load_pct": body.load_pct,
        "rows": body.rows,
        "cache_hit_ratio": body.cache_hit_ratio,
    }
    family = qan._engine_family(cluster.engine) or engine
    suggestions = qan.suggest_digest_improvements(digest, family=family)
    ai_text = None
    ai_error = None
    if body.use_ai and family == "postgres" and (body.query or "").strip():
        try:
            from ..services.ai_recommendations import generate_postgres_query_tuning_recommendations, is_ai_enabled

            if not is_ai_enabled():
                ai_error = "AI is not configured on the control plane."
            else:
                from ..services.ai_access import gate_ai, record_ai_usage
                from fastapi import HTTPException as _HTTPException

                try:
                    org = gate_ai(db, str(cluster.id))
                except _HTTPException as license_err:
                    ai_error = str(license_err.detail)
                    org = None
                if not ai_error:
                    result = generate_postgres_query_tuning_recommendations(
                        cluster,
                        body.query or "",
                        {
                            "queryid": body.queryid,
                            "calls": body.calls,
                            "mean_exec_time_ms": body.mean_exec_time_ms,
                            "total_exec_time_ms": body.total_exec_time_ms,
                            "load_pct": body.load_pct,
                            "rows": body.rows,
                            "cache_hit_ratio": body.cache_hit_ratio,
                            "source": "qan",
                        },
                    )
                    if result.get("success"):
                        ai_text = result.get("recommendations") or result.get("content") or result.get("text")
                        record_ai_usage(db, org, result)
                    else:
                        ai_error = result.get("error") or "AI suggestion failed."
        except Exception as exc:
            logger.warning("QAN AI suggestion failed: %s", exc)
            ai_error = str(exc)[:300]
    return {
        "cluster_id": str(cluster.id),
        "engine": engine,
        "queryid": body.queryid,
        "slow": float(body.mean_exec_time_ms or 0) >= 20 or float(body.load_pct or 0) >= 15,
        "suggestions": suggestions,
        "ai": ai_text,
        "ai_error": ai_error,
    }


# ---- PostgreSQL ----

@router.get("/{cluster_id}/metrics/postgresql/qan-status")
def postgres_qan_status(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="postgres")
    status = qan.qan_status(db, cluster_id)
    status["engine"] = "postgres"
    return status


@router.post("/{cluster_id}/metrics/postgresql/qan/sample")
def postgres_qan_sample(
    cluster_id: str,
    async_run: bool = Query(True),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="postgres")
    return _trigger_sample(cluster, cluster_id, async_run, db, "postgres")


@router.get("/{cluster_id}/metrics/postgresql/qan")
def postgres_qan_digests(
    cluster_id: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=200),
    order_by: str = Query("load"),
    order_dir: str = Query("desc"),
    database: Optional[str] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="postgres")
    return _digests(cluster_id, from_ts, to_ts, limit, order_by, database, db, "postgres", order_dir)


@router.post("/{cluster_id}/metrics/postgresql/qan/suggestions")
def postgres_qan_suggestions(
    cluster_id: str,
    body: QanSuggestionRequest = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="postgres")
    return _suggestions(cluster, body, "postgres", db)


@router.get("/{cluster_id}/metrics/postgresql/qan/{queryid}")
def postgres_qan_timeseries(
    cluster_id: str,
    queryid: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="postgres")
    return _timeseries(cluster_id, queryid, from_ts, to_ts, db, "postgres")


# ---- MySQL / MariaDB / Percona ----

@router.get("/{cluster_id}/metrics/mysql/qan-status")
def mysql_qan_status(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="mysql")
    status = qan.qan_status(db, cluster_id)
    status["engine"] = "mysql"
    return status


@router.post("/{cluster_id}/metrics/mysql/qan/sample")
def mysql_qan_sample(
    cluster_id: str,
    async_run: bool = Query(True),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="mysql")
    return _trigger_sample(cluster, cluster_id, async_run, db, "mysql")


@router.get("/{cluster_id}/metrics/mysql/qan")
def mysql_qan_digests(
    cluster_id: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=200),
    order_by: str = Query("load"),
    order_dir: str = Query("desc"),
    database: Optional[str] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="mysql")
    return _digests(cluster_id, from_ts, to_ts, limit, order_by, database, db, "mysql", order_dir)


@router.post("/{cluster_id}/metrics/mysql/qan/suggestions")
def mysql_qan_suggestions(
    cluster_id: str,
    body: QanSuggestionRequest = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="mysql")
    return _suggestions(cluster, body, "mysql", db)


@router.get("/{cluster_id}/metrics/mysql/qan/{queryid}")
def mysql_qan_timeseries(
    cluster_id: str,
    queryid: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="mysql")
    return _timeseries(cluster_id, queryid, from_ts, to_ts, db, "mysql")


# ---- Redis / Valkey ----

@router.get("/{cluster_id}/metrics/redis/qan-status")
def redis_qan_status(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="redis")
    status = qan.qan_status(db, cluster_id)
    status["engine"] = "redis"
    return status


@router.post("/{cluster_id}/metrics/redis/qan/sample")
def redis_qan_sample(
    cluster_id: str,
    async_run: bool = Query(True),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="redis")
    return _trigger_sample(cluster, cluster_id, async_run, db, "redis")


@router.get("/{cluster_id}/metrics/redis/qan")
def redis_qan_digests(
    cluster_id: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=200),
    order_by: str = Query("load"),
    order_dir: str = Query("desc"),
    database: Optional[str] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="redis")
    return _digests(cluster_id, from_ts, to_ts, limit, order_by, database, db, "redis", order_dir)


@router.post("/{cluster_id}/metrics/redis/qan/suggestions")
def redis_qan_suggestions(
    cluster_id: str,
    body: QanSuggestionRequest = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="redis")
    return _suggestions(cluster, body, "redis", db)


@router.get("/{cluster_id}/metrics/redis/qan/{queryid}")
def redis_qan_timeseries(
    cluster_id: str,
    queryid: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="redis")
    return _timeseries(cluster_id, queryid, from_ts, to_ts, db, "redis")


# ---- ClickHouse ----

@router.get("/{cluster_id}/metrics/clickhouse/qan-status")
def clickhouse_qan_status(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="clickhouse")
    status = qan.qan_status(db, cluster_id)
    status["engine"] = "clickhouse"
    return status


@router.post("/{cluster_id}/metrics/clickhouse/qan/sample")
def clickhouse_qan_sample(
    cluster_id: str,
    async_run: bool = Query(True),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="clickhouse")
    return _trigger_sample(cluster, cluster_id, async_run, db, "clickhouse")


@router.get("/{cluster_id}/metrics/clickhouse/qan")
def clickhouse_qan_digests(
    cluster_id: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=200),
    order_by: str = Query("load"),
    order_dir: str = Query("desc"),
    database: Optional[str] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="clickhouse")
    return _digests(cluster_id, from_ts, to_ts, limit, order_by, database, db, "clickhouse", order_dir)


@router.post("/{cluster_id}/metrics/clickhouse/qan/suggestions")
def clickhouse_qan_suggestions(
    cluster_id: str,
    body: QanSuggestionRequest = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="clickhouse")
    return _suggestions(cluster, body, "clickhouse", db)


@router.get("/{cluster_id}/metrics/clickhouse/qan/{queryid}")
def clickhouse_qan_timeseries(
    cluster_id: str,
    queryid: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="clickhouse")
    return _timeseries(cluster_id, queryid, from_ts, to_ts, db, "clickhouse")


# ---- MongoDB ----

@router.get("/{cluster_id}/metrics/mongodb/qan-status")
def mongodb_qan_status(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="mongodb")
    status = qan.qan_status(db, cluster_id)
    status["engine"] = "mongodb"
    return status


@router.post("/{cluster_id}/metrics/mongodb/qan/sample")
def mongodb_qan_sample(
    cluster_id: str,
    async_run: bool = Query(True),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="mongodb")
    return _trigger_sample(cluster, cluster_id, async_run, db, "mongodb")


@router.get("/{cluster_id}/metrics/mongodb/qan")
def mongodb_qan_digests(
    cluster_id: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    limit: int = Query(50, ge=1, le=200),
    order_by: str = Query("load"),
    order_dir: str = Query("desc"),
    database: Optional[str] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="mongodb")
    return _digests(cluster_id, from_ts, to_ts, limit, order_by, database, db, "mongodb", order_dir)


@router.post("/{cluster_id}/metrics/mongodb/qan/suggestions")
def mongodb_qan_suggestions(
    cluster_id: str,
    body: QanSuggestionRequest = Body(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _require_qan_cluster(cluster_id, db, expect="mongodb")
    return _suggestions(cluster, body, "mongodb", db)


@router.get("/{cluster_id}/metrics/mongodb/qan/{queryid}")
def mongodb_qan_timeseries(
    cluster_id: str,
    queryid: str,
    from_ts: Optional[str] = Query(None, alias="from"),
    to_ts: Optional[str] = Query(None, alias="to"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    _require_qan_cluster(cluster_id, db, expect="mongodb")
    return _timeseries(cluster_id, queryid, from_ts, to_ts, db, "mongodb")
