"""Seed default analysis rules (PromQL expert system) from default_rules.py."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import AnalysisRule, ConditionOperator, RuleCategory, RuleSeverity
from .default_rules import get_all_default_rules


def _enum_category(value: str) -> RuleCategory:
    try:
        return RuleCategory(value)
    except ValueError:
        return RuleCategory.PERFORMANCE


def _enum_severity(value: str) -> RuleSeverity:
    try:
        return RuleSeverity(value)
    except ValueError:
        return RuleSeverity.WARNING


def _enum_operator(value: str) -> ConditionOperator:
    try:
        return ConditionOperator(value)
    except ValueError:
        return ConditionOperator.GT


def ensure_default_analysis_rules(db: Session) -> int:
    """Insert missing default analysis rules. Existing names are left unchanged."""
    created = 0
    existing = {row.name for row in db.query(AnalysisRule.name).all()}
    for spec in get_all_default_rules():
        name = spec.get("name")
        if not name or name in existing:
            continue
        db.add(
            AnalysisRule(
                name=name,
                description=spec.get("description"),
                category=_enum_category(str(spec.get("category") or "performance")),
                severity=_enum_severity(str(spec.get("severity") or "warning")),
                engine=str(spec.get("engine") or "postgresql"),
                metric_name=str(spec.get("metric_name") or ""),
                metric_query=spec.get("metric_query"),
                condition_operator=_enum_operator(str(spec.get("condition_operator") or ">")),
                threshold_value=float(spec.get("threshold_value") or 0),
                threshold_value_max=spec.get("threshold_value_max"),
                time_window=str(spec.get("time_window") or "5m"),
                aggregation=str(spec.get("aggregation") or "avg"),
                recommendation_template=str(spec.get("recommendation_template") or name),
                recommended_formula=spec.get("recommended_formula"),
                action_items=spec.get("action_items"),
                dbone_steps=spec.get("dbone_steps"),
                enabled=True,
                priority=int(spec.get("priority") or 100),
            )
        )
        existing.add(name)
        created += 1
    if created:
        db.commit()
    return created
