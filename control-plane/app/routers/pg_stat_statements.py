"""pg_stat_statements readiness for QAN + Smart Index (including Aurora)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster
from ..services import pg_stat_statements_setup as setup

router = APIRouter(prefix="/clusters/{cluster_id}/pg-stat-statements", tags=["pg-stat-statements"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class EnsureRequest(BaseModel):
    database: str = Field("postgres", description="Database to CREATE EXTENSION in")
    ensure_preload: bool = True
    enable_track: bool = True
    create_extension: bool = True


def _require_postgres(cluster: Cluster) -> None:
    engine = (cluster.engine or "").lower()
    if "postgres" not in engine and engine not in ("timescaledb", "pgedge"):
        raise HTTPException(status_code=400, detail="Only available for PostgreSQL clusters")


@router.get("")
def pg_stat_statements_status(
    cluster_id: str,
    database: str = Query("postgres"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    _require_postgres(cluster)
    return setup.status(cluster, db, database=database)


@router.post("/ensure")
def pg_stat_statements_ensure(
    cluster_id: str,
    body: Optional[EnsureRequest] = None,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    _require_postgres(cluster)
    req = body or EnsureRequest()
    return setup.ensure(
        cluster,
        db,
        database=req.database,
        ensure_preload=req.ensure_preload,
        enable_track=req.enable_track,
        create_extension=req.create_extension,
    )
