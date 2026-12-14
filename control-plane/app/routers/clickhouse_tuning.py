"""
ClickHouse Tuning Router

Recommendations for ORDER BY, primary key, projections, and server parameters.
"""
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster, Node

router = APIRouter(prefix="/clusters/{cluster_id}/clickhouse/tuning", tags=["clickhouse-tuning"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class OrderByRecommendation(BaseModel):
    table: str
    database: str
    current_order_by: Optional[str] = None
    recommended_order_by: str
    reason: str
    impact: str  # "high", "medium", "low"


class PrimaryKeyRecommendation(BaseModel):
    table: str
    database: str
    current_pk: Optional[str] = None
    recommended_pk: str
    reason: str
    note: str


class ProjectionRecommendation(BaseModel):
    table: str
    database: str
    projection_name: str
    definition: str
    reason: str
    use_case: str  # "aggregation", "filter", "sort"


class ParameterRecommendation(BaseModel):
    parameter: str
    current_value: Optional[str] = None
    recommended_value: str
    reason: str
    requires_restart: bool = False


class ClickHouseTuningResponse(BaseModel):
    cluster_id: str
    engine: str = "clickhouse"
    order_by_recommendations: List[OrderByRecommendation]
    primary_key_recommendations: List[PrimaryKeyRecommendation]
    projection_recommendations: List[ProjectionRecommendation]
    parameter_recommendations: List[ParameterRecommendation]
    guidelines: List[str]


# Static guidelines and default recommendations (no SSH/DB required)
CLICKHOUSE_TUNING_GUIDELINES = [
    "ORDER BY defines sort order and primary key; put most selective columns first for filtering.",
    "Primary key is a prefix of ORDER BY; keep it short for merge performance.",
    "Use projections for alternate sort/aggregation without changing the main table ORDER BY.",
    "max_threads: set to number of CPU cores for parallel query execution.",
    "max_memory_usage: limit per-query memory; tune based on node RAM.",
    "merge_tree settings: adjust min_bytes_for_wide_part and min_rows_for_wide_part for large parts.",
]


@router.get("", response_model=ClickHouseTuningResponse)
def get_clickhouse_tuning_recommendations(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get ClickHouse tuning recommendations: ORDER BY, primary key, projections, and key parameters.
    Returns static guidelines and structure for future AI or live recommendations.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    engine_lower = (cluster.engine or "").lower()
    if engine_lower != "clickhouse":
        raise HTTPException(status_code=400, detail="This endpoint is only for ClickHouse clusters")

    # Static recommendations (can be extended with SSH + system.tables/system.settings later)
    order_by_recs = [
        OrderByRecommendation(
            table="(example)",
            database="default",
            current_order_by=None,
            recommended_order_by="(date, user_id, event_type)",
            reason="Put high-cardinality filter columns early for better pruning.",
            impact="high",
        ),
    ]
    pk_recs = [
        PrimaryKeyRecommendation(
            table="(example)",
            database="default",
            current_pk=None,
            recommended_pk="(date, user_id)",
            reason="Primary key is prefix of ORDER BY; keep minimal for merge performance.",
            note="Avoid long primary keys; use ORDER BY for full sort.",
        ),
    ]
    proj_recs = [
        ProjectionRecommendation(
            table="(example)",
            database="default",
            projection_name="proj_by_type",
            definition="SELECT event_type, count() GROUP BY event_type",
            reason="Pre-aggregated projection for GROUP BY event_type queries.",
            use_case="aggregation",
        ),
    ]
    param_recs = [
        ParameterRecommendation(
            parameter="max_threads",
            current_value=None,
            recommended_value="8",
            reason="Match CPU cores for parallel execution.",
            requires_restart=False,
        ),
        ParameterRecommendation(
            parameter="max_memory_usage",
            current_value=None,
            recommended_value="10000000000",
            reason="10GB per-query limit; adjust based on node RAM.",
            requires_restart=False,
        ),
    ]

    return {
        "cluster_id": cluster_id,
        "engine": "clickhouse",
        "order_by_recommendations": [r.model_dump() for r in order_by_recs],
        "primary_key_recommendations": [r.model_dump() for r in pk_recs],
        "projection_recommendations": [r.model_dump() for r in proj_recs],
        "parameter_recommendations": [r.model_dump() for r in param_recs],
        "guidelines": CLICKHOUSE_TUNING_GUIDELINES,
    }
