from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster, Job


router = APIRouter(prefix="/clusters/{cluster_id}/change-plans", tags=["change_plans"])


def get_db():
  db = SessionLocal()
  try:
    yield db
  finally:
    db.close()


class ChangePlanScope(BaseModel):
  """Scope of the planned change (database/object level)."""

  engine: Optional[str] = Field(default=None, description="Engine type, e.g. postgresql|redis")
  topic: Optional[str] = Field(default=None, description="AI topic, e.g. performance|connections|backup|monitoring")
  database: Optional[str] = Field(default=None, description="Database name, if applicable")
  schema_name: Optional[str] = Field(
    default=None,
    alias="schema",
    serialization_alias="schema",
    description="Schema name, if applicable",
  )
  table: Optional[str] = Field(default=None, description="Table name, if applicable")
  index_name: Optional[str] = Field(default=None, description="Index name, if applicable")
  parameter: Optional[str] = Field(default=None, description="Configuration parameter name, if applicable")


class ChangePlanSource(BaseModel):
  """Metadata about where this plan was initiated from in the UI."""

  origin_panel: Optional[str] = Field(
    default=None,
    description="UI panel that initiated the plan, e.g. postgres_ai|redis_ai|slo_incident|index_advisor",
  )
  ai_summary: Optional[str] = Field(
    default=None,
    description="Short free-text summary copied from AI recommendation for context.",
  )


class ChangePlanCreateRequest(BaseModel):
  """Request payload for creating a change management plan."""

  title: str = Field(..., description="Short human-readable title for the change plan.")
  description: Optional[str] = Field(
    default=None,
    description="Longer description of the intent and expected impact.",
  )
  scope: ChangePlanScope = Field(
    default_factory=ChangePlanScope,
    description="Logical scope of the change (engine/topic/object).",
  )
  source: ChangePlanSource = Field(
    default_factory=ChangePlanSource,
    description="Origin metadata (which AI panel, snippet).",
  )
  window_start: Optional[datetime] = Field(
    default=None,
    description="Planned maintenance window start (UTC).",
  )
  window_end: Optional[datetime] = Field(
    default=None,
    description="Planned maintenance window end (UTC).",
  )
  pre_checks: List[str] = Field(
    default_factory=list,
    description="List of pre-change checks to perform.",
  )
  steps: List[str] = Field(
    default_factory=list,
    description="Ordered list of execution steps for the change.",
  )
  rollback_steps: List[str] = Field(
    default_factory=list,
    description="Steps to rollback / undo this change if needed.",
  )


@router.post("")
def create_change_plan(
  cluster_id: str,
  request: ChangePlanCreateRequest = Body(...),
  db: Session = Depends(get_db),
) -> Dict[str, Any]:
  """
  Create a change management plan as a Job entry.

  This does not execute anything automatically; it stores a structured plan
  that appears in the Tasks tab with type 'change_plan'.
  """
  cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
  if not cluster:
    raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

  # Basic validation of maintenance window
  if request.window_start and request.window_end:
    if request.window_end <= request.window_start:
      raise HTTPException(
        status_code=400,
        detail="window_end must be greater than window_start",
      )

  now = datetime.now(timezone.utc)

  payload: Dict[str, Any] = {
    "change_type": "ai_suggested_change",
    "title": request.title,
    "description": request.description,
    "scope": request.scope.dict(),
    "source": request.source.dict(),
    "plan": {
      "pre_checks": request.pre_checks,
      "steps": request.steps,
      "rollback_steps": request.rollback_steps,
    },
    "schedule": {
      "window_start": request.window_start.isoformat() if request.window_start else None,
      "window_end": request.window_end.isoformat() if request.window_end else None,
    },
    "metadata": {
      "created_at": now.isoformat(),
      "origin": "change_management_assistant",
    },
  }

  job = Job(
    type="change_plan",
    cluster_id=cluster_id,
    payload=payload,
    status="planned",
  )
  db.add(job)
  db.commit()
  db.refresh(job)

  return {
    "job_id": str(job.id),
    "status": job.status,
    "cluster_id": str(job.cluster_id) if job.cluster_id else None,
    "created_at": now.isoformat(),
    "payload": payload,
  }















