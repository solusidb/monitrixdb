"""
Analysis Rules API Router

Provides CRUD operations for analysis rules and hybrid analysis endpoint.
Supports:
- Rule management (create, read, update, delete)
- Cluster-specific rule overrides
- Hybrid analysis (Rule-Based + LLM)
- Analysis history
"""

from typing import Any, Dict, List, Optional
from datetime import datetime, timezone
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from ..database import SessionLocal
from ..models import (
    Cluster, AnalysisRule, RuleOverride, AnalysisHistory,
    RuleSeverity, RuleCategory, ConditionOperator
)
from ..services.rule_engine import RuleEngine, AnalysisResult, RuleEvaluation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/analysis", tags=["analysis-rules"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================================
# Pydantic Models
# ============================================================================

class RuleCreate(BaseModel):
    """Schema for creating a new rule"""
    name: str = Field(..., min_length=3, max_length=255)
    description: Optional[str] = None
    category: RuleCategory = RuleCategory.PERFORMANCE
    severity: RuleSeverity = RuleSeverity.WARNING
    engine: str = "postgresql"
    
    metric_name: str
    metric_query: Optional[str] = None
    
    condition_operator: ConditionOperator = ConditionOperator.GT
    threshold_value: float
    threshold_value_max: Optional[float] = None
    
    time_window: str = "5m"
    aggregation: str = "avg"
    
    recommendation_template: str
    recommended_formula: Optional[str] = None
    action_items: Optional[List[str]] = None
    dbone_steps: Optional[List[str]] = None
    
    enabled: bool = True
    priority: int = 100


class RuleUpdate(BaseModel):
    """Schema for updating a rule"""
    name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[RuleCategory] = None
    severity: Optional[RuleSeverity] = None
    
    metric_name: Optional[str] = None
    metric_query: Optional[str] = None
    
    condition_operator: Optional[ConditionOperator] = None
    threshold_value: Optional[float] = None
    threshold_value_max: Optional[float] = None
    
    time_window: Optional[str] = None
    aggregation: Optional[str] = None
    
    recommendation_template: Optional[str] = None
    recommended_formula: Optional[str] = None
    action_items: Optional[List[str]] = None
    dbone_steps: Optional[List[str]] = None
    
    enabled: Optional[bool] = None
    priority: Optional[int] = None


class RuleOverrideCreate(BaseModel):
    """Schema for creating a rule override"""
    threshold_value: Optional[float] = None
    threshold_value_max: Optional[float] = None
    severity: Optional[RuleSeverity] = None
    enabled: Optional[bool] = None
    custom_recommendation: Optional[str] = None


class RuleResponse(BaseModel):
    """Schema for rule response"""
    id: str
    name: str
    description: Optional[str]
    category: str
    severity: str
    engine: str
    metric_name: str
    metric_query: Optional[str]
    condition_operator: str
    threshold_value: float
    threshold_value_max: Optional[float]
    time_window: str
    aggregation: str
    recommendation_template: str
    recommended_formula: Optional[str]
    action_items: Optional[List[str]]
    dbone_steps: Optional[List[str]]
    enabled: bool
    priority: int
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


class TriggeredRuleResponse(BaseModel):
    """Schema for a triggered rule in analysis"""
    rule_id: str
    rule_name: str
    severity: str
    category: str
    metric_name: str
    current_value: float
    threshold: float
    deviation_percent: float
    trend_direction: Optional[str] = None
    trend_percent: Optional[float] = None
    recommendation: str
    action_items: List[str]
    dbone_steps: List[str]
    recommended_value: Optional[float]
    evidence: List[str]


class AnalysisResponse(BaseModel):
    """Schema for analysis response"""
    cluster_id: str
    cluster_name: str
    engine: str
    analyzed_at: datetime
    analysis_type: str
    health_score: float
    total_rules_evaluated: int
    critical_count: int
    warning_count: int
    info_count: int
    triggered_rules: List[TriggeredRuleResponse]
    metrics_snapshot: Dict[str, Any]
    analysis_duration_ms: int
    summary: str
    llm_enhanced: bool = False
    llm_summary: Optional[str] = None


# ============================================================================
# Rule CRUD Endpoints
# ============================================================================

@router.get("/rules", response_model=List[RuleResponse])
async def list_rules(
    engine: Optional[str] = None,
    category: Optional[RuleCategory] = None,
    enabled_only: bool = False,
    db: Session = Depends(get_db)
):
    """List all analysis rules with optional filters"""
    query = db.query(AnalysisRule)
    
    if engine:
        query = query.filter(AnalysisRule.engine.in_([engine, "all"]))
    
    if category:
        query = query.filter(AnalysisRule.category == category)
    
    if enabled_only:
        query = query.filter(AnalysisRule.enabled == True)
    
    rules = query.order_by(AnalysisRule.priority, AnalysisRule.name).all()
    
    return [
        RuleResponse(
            id=r.id,
            name=r.name,
            description=r.description,
            category=r.category.value,
            severity=r.severity.value,
            engine=r.engine,
            metric_name=r.metric_name,
            metric_query=r.metric_query,
            condition_operator=r.condition_operator.value,
            threshold_value=r.threshold_value,
            threshold_value_max=r.threshold_value_max,
            time_window=r.time_window,
            aggregation=r.aggregation,
            recommendation_template=r.recommendation_template,
            recommended_formula=r.recommended_formula,
            action_items=r.action_items,
            dbone_steps=r.dbone_steps,
            enabled=r.enabled,
            priority=r.priority,
            created_at=r.created_at,
            updated_at=r.updated_at
        )
        for r in rules
    ]


@router.post("/rules", response_model=RuleResponse)
async def create_rule(rule: RuleCreate, db: Session = Depends(get_db)):
    """Create a new analysis rule"""
    # Check for duplicate name
    existing = db.query(AnalysisRule).filter(AnalysisRule.name == rule.name).first()
    if existing:
        raise HTTPException(status_code=400, detail=f"Rule with name '{rule.name}' already exists")
    
    db_rule = AnalysisRule(
        name=rule.name,
        description=rule.description,
        category=rule.category,
        severity=rule.severity,
        engine=rule.engine,
        metric_name=rule.metric_name,
        metric_query=rule.metric_query,
        condition_operator=rule.condition_operator,
        threshold_value=rule.threshold_value,
        threshold_value_max=rule.threshold_value_max,
        time_window=rule.time_window,
        aggregation=rule.aggregation,
        recommendation_template=rule.recommendation_template,
        recommended_formula=rule.recommended_formula,
        action_items=rule.action_items,
        dbone_steps=rule.dbone_steps,
        enabled=rule.enabled,
        priority=rule.priority
    )
    
    db.add(db_rule)
    db.commit()
    db.refresh(db_rule)
    
    return RuleResponse(
        id=db_rule.id,
        name=db_rule.name,
        description=db_rule.description,
        category=db_rule.category.value,
        severity=db_rule.severity.value,
        engine=db_rule.engine,
        metric_name=db_rule.metric_name,
        metric_query=db_rule.metric_query,
        condition_operator=db_rule.condition_operator.value,
        threshold_value=db_rule.threshold_value,
        threshold_value_max=db_rule.threshold_value_max,
        time_window=db_rule.time_window,
        aggregation=db_rule.aggregation,
        recommendation_template=db_rule.recommendation_template,
        recommended_formula=db_rule.recommended_formula,
        action_items=db_rule.action_items,
        dbone_steps=db_rule.dbone_steps,
        enabled=db_rule.enabled,
        priority=db_rule.priority,
        created_at=db_rule.created_at,
        updated_at=db_rule.updated_at
    )


@router.get("/rules/{rule_id}", response_model=RuleResponse)
async def get_rule(rule_id: str, db: Session = Depends(get_db)):
    """Get a specific rule by ID"""
    rule = db.query(AnalysisRule).filter(AnalysisRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    return RuleResponse(
        id=rule.id,
        name=rule.name,
        description=rule.description,
        category=rule.category.value,
        severity=rule.severity.value,
        engine=rule.engine,
        metric_name=rule.metric_name,
        metric_query=rule.metric_query,
        condition_operator=rule.condition_operator.value,
        threshold_value=rule.threshold_value,
        threshold_value_max=rule.threshold_value_max,
        time_window=rule.time_window,
        aggregation=rule.aggregation,
        recommendation_template=rule.recommendation_template,
        recommended_formula=rule.recommended_formula,
        action_items=rule.action_items,
        dbone_steps=rule.dbone_steps,
        enabled=rule.enabled,
        priority=rule.priority,
        created_at=rule.created_at,
        updated_at=rule.updated_at
    )


@router.put("/rules/{rule_id}", response_model=RuleResponse)
async def update_rule(rule_id: str, rule_update: RuleUpdate, db: Session = Depends(get_db)):
    """Update an existing rule"""
    rule = db.query(AnalysisRule).filter(AnalysisRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    # Update fields
    update_data = rule_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(rule, field, value)
    
    db.commit()
    db.refresh(rule)
    
    return RuleResponse(
        id=rule.id,
        name=rule.name,
        description=rule.description,
        category=rule.category.value,
        severity=rule.severity.value,
        engine=rule.engine,
        metric_name=rule.metric_name,
        metric_query=rule.metric_query,
        condition_operator=rule.condition_operator.value,
        threshold_value=rule.threshold_value,
        threshold_value_max=rule.threshold_value_max,
        time_window=rule.time_window,
        aggregation=rule.aggregation,
        recommendation_template=rule.recommendation_template,
        recommended_formula=rule.recommended_formula,
        action_items=rule.action_items,
        dbone_steps=rule.dbone_steps,
        enabled=rule.enabled,
        priority=rule.priority,
        created_at=rule.created_at,
        updated_at=rule.updated_at
    )


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str, db: Session = Depends(get_db)):
    """Delete a rule"""
    rule = db.query(AnalysisRule).filter(AnalysisRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    db.delete(rule)
    db.commit()
    
    return {"message": f"Rule '{rule.name}' deleted successfully"}


# ============================================================================
# Rule Override Endpoints
# ============================================================================

@router.get("/rules/{rule_id}/overrides")
async def list_rule_overrides(rule_id: str, db: Session = Depends(get_db)):
    """List all overrides for a rule"""
    rule = db.query(AnalysisRule).filter(AnalysisRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    overrides = db.query(RuleOverride).filter(RuleOverride.rule_id == rule_id).all()
    
    return [
        {
            "id": o.id,
            "rule_id": o.rule_id,
            "cluster_id": o.cluster_id,
            "threshold_value": o.threshold_value,
            "threshold_value_max": o.threshold_value_max,
            "severity": o.severity.value if o.severity else None,
            "enabled": o.enabled,
            "custom_recommendation": o.custom_recommendation,
            "created_at": o.created_at,
            "updated_at": o.updated_at
        }
        for o in overrides
    ]


@router.post("/rules/{rule_id}/overrides/{cluster_id}")
async def create_rule_override(
    rule_id: str,
    cluster_id: str,
    override: RuleOverrideCreate,
    db: Session = Depends(get_db)
):
    """Create or update a cluster-specific override for a rule"""
    rule = db.query(AnalysisRule).filter(AnalysisRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Check for existing override
    existing = db.query(RuleOverride).filter(
        RuleOverride.rule_id == rule_id,
        RuleOverride.cluster_id == cluster_id
    ).first()
    
    if existing:
        # Update existing
        for field, value in override.model_dump(exclude_unset=True).items():
            setattr(existing, field, value)
        db.commit()
        db.refresh(existing)
        db_override = existing
    else:
        # Create new
        db_override = RuleOverride(
            rule_id=rule_id,
            cluster_id=cluster_id,
            **override.model_dump(exclude_unset=True)
        )
        db.add(db_override)
        db.commit()
        db.refresh(db_override)
    
    return {
        "id": db_override.id,
        "rule_id": db_override.rule_id,
        "cluster_id": db_override.cluster_id,
        "threshold_value": db_override.threshold_value,
        "threshold_value_max": db_override.threshold_value_max,
        "severity": db_override.severity.value if db_override.severity else None,
        "enabled": db_override.enabled,
        "custom_recommendation": db_override.custom_recommendation
    }


@router.delete("/rules/{rule_id}/overrides/{cluster_id}")
async def delete_rule_override(rule_id: str, cluster_id: str, db: Session = Depends(get_db)):
    """Delete a cluster-specific override"""
    override = db.query(RuleOverride).filter(
        RuleOverride.rule_id == rule_id,
        RuleOverride.cluster_id == cluster_id
    ).first()
    
    if not override:
        raise HTTPException(status_code=404, detail="Override not found")
    
    db.delete(override)
    db.commit()
    
    return {"message": "Override deleted successfully"}


# ============================================================================
# Hybrid Analysis Endpoint
# ============================================================================

@router.get("/clusters/{cluster_id}/analyze", response_model=AnalysisResponse)
async def analyze_cluster(
    cluster_id: str,
    topic: Optional[str] = Query(None, description="Filter by topic: performance, connections, memory, storage, replication, maintenance"),
    include_trend: bool = Query(True, description="Include historical trend analysis"),
    llm_enhance: bool = Query(False, description="Enhance results with LLM summary"),
    save_history: bool = Query(True, description="Save analysis to history"),
    db: Session = Depends(get_db)
):
    """
    Perform hybrid rule-based analysis on a cluster.
    
    This endpoint:
    1. Evaluates all applicable rules against current Prometheus metrics
    2. Includes historical trend analysis (1h, 6h, 24h, 7d averages + p95/p99)
    3. Optionally enhances with LLM for natural language summary
    4. Saves to analysis history for audit trail
    """
    # Get cluster
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # Initialize rule engine
    from app.config import get_prometheus_url
    prometheus_url = get_prometheus_url()
    engine = RuleEngine(prometheus_url=prometheus_url)
    
    # Perform rule-based analysis
    result = engine.analyze_cluster(
        cluster=cluster,
        db=db,
        topic=topic,
        include_trend=include_trend
    )
    
    # Optional LLM enhancement
    llm_summary = None
    llm_tokens = 0
    llm_cost = 0.0
    
    if llm_enhance and result.triggered_rules:
        llm_summary, llm_tokens, llm_cost = _enhance_with_llm(result)
    
    # Save to history
    if save_history:
        engine.save_analysis(
            result=result,
            db=db,
            analysis_type="hybrid" if llm_enhance else "rule_based",
            llm_tokens=llm_tokens,
            llm_cost=llm_cost
        )
    
    # Build response
    return AnalysisResponse(
        cluster_id=result.cluster_id,
        cluster_name=result.cluster_name,
        engine=result.engine,
        analyzed_at=result.analyzed_at,
        analysis_type="hybrid" if llm_enhance else "rule_based",
        health_score=result.health_score,
        total_rules_evaluated=result.total_rules_evaluated,
        critical_count=result.critical_count,
        warning_count=result.warning_count,
        info_count=result.info_count,
        triggered_rules=[
            TriggeredRuleResponse(
                rule_id=r.rule_id,
                rule_name=r.rule_name,
                severity=r.severity.value,
                category=r.category.value,
                metric_name=r.metric_name,
                current_value=r.current_value,
                threshold=r.threshold,
                deviation_percent=r.deviation_percent,
                trend_direction=r.trend.trend_direction if r.trend else None,
                trend_percent=r.trend.trend_percent if r.trend else None,
                recommendation=r.recommendation,
                action_items=r.action_items,
                dbone_steps=r.dbone_steps,
                recommended_value=r.recommended_value,
                evidence=r.evidence
            )
            for r in result.triggered_rules
        ],
        metrics_snapshot=result.metrics_snapshot,
        analysis_duration_ms=result.analysis_duration_ms,
        summary=result.summary,
        llm_enhanced=llm_enhance and llm_summary is not None,
        llm_summary=llm_summary
    )


def _enhance_with_llm(result: AnalysisResult) -> tuple[Optional[str], int, float]:
    """
    Enhance rule-based analysis with LLM summary.
    Uses minimal tokens since rules already provide the analysis.
    """
    try:
        import requests
        
        api_key = os.getenv("OPENROUTER_API_KEY")
        if not api_key:
            return None, 0, 0.0
        
        # Build compact prompt with rule findings
        findings = []
        for r in result.triggered_rules[:5]:  # Limit to top 5
            findings.append(f"- [{r.severity.value.upper()}] {r.rule_name}: {r.metric_name}={r.current_value:.2f} (threshold: {r.threshold:.2f})")
        
        prompt = f"""Summarize these database health findings in 2-3 sentences:

Health Score: {result.health_score}/100
Findings:
{chr(10).join(findings)}

Be concise and actionable. Focus on the most critical issues."""

        payload = {
            "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "max_tokens": 200,  # Very limited since rules do the work
            "temperature": 0.3
        }
        
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        
        resp = requests.post(
            os.getenv("OPENROUTER_API_URL", "https://openrouter.ai/api/v1/chat/completions"),
            headers=headers,
            json=payload,
            timeout=15
        )
        
        if resp.ok:
            data = resp.json()
            summary = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            usage = data.get("usage", {})
            tokens = usage.get("total_tokens", 0)
            cost = usage.get("cost", 0.0)
            return summary, tokens, cost
        
        return None, 0, 0.0
        
    except Exception as e:
        logger.warning(f"LLM enhancement failed: {e}")
        return None, 0, 0.0


# ============================================================================
# Analysis History Endpoint
# ============================================================================

@router.get("/clusters/{cluster_id}/history")
async def get_analysis_history(
    cluster_id: str,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db)
):
    """Get analysis history for a cluster"""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    history = db.query(AnalysisHistory).filter(
        AnalysisHistory.cluster_id == cluster_id
    ).order_by(AnalysisHistory.analyzed_at.desc()).offset(offset).limit(limit).all()
    
    total = db.query(AnalysisHistory).filter(
        AnalysisHistory.cluster_id == cluster_id
    ).count()
    
    return {
        "total": total,
        "items": [
            {
                "id": h.id,
                "cluster_id": h.cluster_id,
                "analysis_type": h.analysis_type,
                "topic": h.topic,
                "health_score": h.health_score,
                "triggered_rules_count": len(h.triggered_rules) if h.triggered_rules else 0,
                "llm_used": h.llm_used,
                "llm_tokens_used": h.llm_tokens_used,
                "llm_cost": h.llm_cost,
                "summary": h.summary,
                "analyzed_at": h.analyzed_at,
                "analysis_duration_ms": h.analysis_duration_ms
            }
            for h in history
        ]
    }


@router.get("/clusters/{cluster_id}/history/{history_id}")
async def get_analysis_detail(
    cluster_id: str,
    history_id: str,
    db: Session = Depends(get_db)
):
    """Get detailed analysis from history"""
    history = db.query(AnalysisHistory).filter(
        AnalysisHistory.id == history_id,
        AnalysisHistory.cluster_id == cluster_id
    ).first()
    
    if not history:
        raise HTTPException(status_code=404, detail="Analysis not found")
    
    return {
        "id": history.id,
        "cluster_id": history.cluster_id,
        "analysis_type": history.analysis_type,
        "topic": history.topic,
        "triggered_rules": history.triggered_rules,
        "metrics_snapshot": history.metrics_snapshot,
        "recommendations": history.recommendations,
        "health_score": history.health_score,
        "llm_used": history.llm_used,
        "llm_tokens_used": history.llm_tokens_used,
        "llm_cost": history.llm_cost,
        "summary": history.summary,
        "analyzed_at": history.analyzed_at,
        "analysis_duration_ms": history.analysis_duration_ms
    }
