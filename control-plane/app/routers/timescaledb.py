"""
TimescaleDB Extension Router

Handles enabling/disabling TimescaleDB extension on PostgreSQL clusters.
"""

from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from datetime import datetime
import logging
import uuid

from ..database import SessionLocal
from ..models import Cluster, Node, Job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters", tags=["timescaledb"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class TimescaleDBRequest(BaseModel):
    enabled: bool = True


class TimescaleDBResponse(BaseModel):
    cluster_id: str
    cluster_name: str
    status: str
    job_id: Optional[str] = None
    message: str


@router.post("/{cluster_id}/timescaledb", response_model=TimescaleDBResponse)
async def toggle_timescaledb(
    cluster_id: str,
    request: TimescaleDBRequest,
    db: Session = Depends(get_db)
):
    """
    Enable or disable TimescaleDB extension on a PostgreSQL cluster.
    
    TimescaleDB is installed via:
    1. Add TimescaleDB repository
    2. Install timescaledb-2-postgresql-{version} package
    3. Add to shared_preload_libraries
    4. Restart PostgreSQL/Patroni
    5. CREATE EXTENSION timescaledb
    """
    # Get cluster
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Verify it's PostgreSQL
    engine_lower = (cluster.engine or "").lower()
    if not (engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")):
        raise HTTPException(
            status_code=400,
            detail="TimescaleDB can only be enabled on PostgreSQL clusters"
        )
    
    # Check cluster status
    if cluster.status not in ("running", "healthy", "warning"):
        raise HTTPException(
            status_code=400,
            detail=f"Cluster must be running to enable TimescaleDB. Current status: {cluster.status}"
        )
    
    # Get nodes
    nodes = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "replica", "master", "slave"])
    ).all()
    
    if not nodes:
        raise HTTPException(status_code=400, detail="No database nodes found in cluster")
    
    # Get PostgreSQL major version
    version = cluster.version or "17"
    major_version = version.split(".")[0]
    
    # Create job
    action = "enable" if request.enabled else "disable"
    job = Job(
        id=str(uuid.uuid4()),
        type=f"timescaledb_{action}",
        cluster_id=cluster.id,
        payload={
            "enabled": request.enabled,
            "pg_version": major_version,
            "nodes": [{"ip": n.ip, "role": n.role} for n in nodes],
            "description": f"{'Enable' if request.enabled else 'Disable'} TimescaleDB extension"
        },
        status="queued",
        started_at=None,
        completed_at=None,
        logs_uri=None,
        error_message=None,
    )
    db.add(job)
    
    # Update cluster status
    original_status = cluster.status
    cluster.status = "configuring"
    db.commit()
    
    # Dispatch Celery task
    from ..tasks.timescaledb import configure_timescaledb
    configure_timescaledb.delay(
        cluster_id=str(cluster.id),
        job_id=str(job.id),
        enabled=request.enabled,
        pg_version=major_version
    )
    
    return TimescaleDBResponse(
        cluster_id=str(cluster.id),
        cluster_name=cluster.name,
        status="queued",
        job_id=str(job.id),
        message=f"TimescaleDB {'enable' if request.enabled else 'disable'} job created"
    )


@router.get("/{cluster_id}/timescaledb/status")
async def get_timescaledb_status(
    cluster_id: str,
    db: Session = Depends(get_db)
):
    """
    Get TimescaleDB extension status for a cluster.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check if TimescaleDB is in cluster labels
    labels = cluster.labels or {}
    timescale_enabled = labels.get("timescaledb_enabled", False)
    
    # Get latest timescaledb job
    latest_job = db.query(Job).filter(
        Job.cluster_id == cluster_id,
        Job.type.in_(["timescaledb_enable", "timescaledb_disable"])
    ).order_by(Job.created_at.desc()).first()
    
    return {
        "cluster_id": str(cluster.id),
        "enabled": timescale_enabled,
        "last_job": {
            "id": str(latest_job.id),
            "type": latest_job.type,
            "status": latest_job.status,
            "created_at": latest_job.created_at.isoformat() if latest_job.created_at else None
        } if latest_job else None
    }
