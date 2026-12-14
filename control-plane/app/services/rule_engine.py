"""
Rule-Based Expert System Engine

Features:
- Evaluates rules against Prometheus metrics
- Supports real-time and historical analysis
- Calculates p95/p99 percentiles
- Generates deterministic recommendations
- Supports cluster-specific overrides
"""

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum

from sqlalchemy.orm import Session

from ..models import (
    Cluster, AnalysisRule, RuleOverride, AnalysisHistory,
    RuleSeverity, RuleCategory, ConditionOperator
)
from .prometheus_client import PrometheusClient

logger = logging.getLogger(__name__)


@dataclass
class MetricValue:
    """Represents a metric value with metadata"""
    name: str
    value: float
    timestamp: datetime
    labels: Dict[str, str] = field(default_factory=dict)


@dataclass
class TrendAnalysis:
    """Historical trend analysis result"""
    current: float
    avg_1h: Optional[float] = None
    avg_6h: Optional[float] = None
    avg_24h: Optional[float] = None
    avg_7d: Optional[float] = None
    p95_24h: Optional[float] = None
    p99_24h: Optional[float] = None
    min_24h: Optional[float] = None
    max_24h: Optional[float] = None
    trend_direction: str = "stable"  # "up", "down", "stable", "volatile"
    trend_percent: float = 0.0


@dataclass
class RuleEvaluation:
    """Result of evaluating a single rule"""
    rule_id: str
    rule_name: str
    triggered: bool
    severity: RuleSeverity
    category: RuleCategory
    metric_name: str
    current_value: float
    threshold: float
    deviation_percent: float
    trend: Optional[TrendAnalysis] = None
    recommendation: str = ""
    action_items: List[str] = field(default_factory=list)
    dbone_steps: List[str] = field(default_factory=list)
    recommended_value: Optional[float] = None
    evidence: List[str] = field(default_factory=list)


@dataclass
class AnalysisResult:
    """Complete analysis result"""
    cluster_id: str
    cluster_name: str
    engine: str
    analyzed_at: datetime
    health_score: float
    total_rules_evaluated: int
    triggered_rules: List[RuleEvaluation]
    critical_count: int
    warning_count: int
    info_count: int
    metrics_snapshot: Dict[str, Any]
    analysis_duration_ms: int
    summary: str = ""


class RuleEngine:
    """
    Rule-Based Expert System Engine for database analysis.
    
    Evaluates configurable rules against Prometheus metrics,
    supports historical trending, and generates deterministic recommendations.
    """
    
    def __init__(self, prometheus_url: str | None = None):
        self.prometheus = PrometheusClient(base_url=prometheus_url)
    
    def get_effective_rule(
        self, 
        rule: AnalysisRule, 
        cluster_id: str, 
        db: Session
    ) -> Tuple[AnalysisRule, Optional[RuleOverride]]:
        """
        Get effective rule with any cluster-specific overrides applied.
        
        Returns:
            Tuple of (effective rule values, override if exists)
        """
        override = db.query(RuleOverride).filter(
            RuleOverride.rule_id == rule.id,
            RuleOverride.cluster_id == cluster_id
        ).first()
        
        return rule, override
    
    def get_threshold(
        self, 
        rule: AnalysisRule, 
        override: Optional[RuleOverride]
    ) -> Tuple[float, Optional[float]]:
        """Get threshold values with override applied"""
        threshold = override.threshold_value if override and override.threshold_value else rule.threshold_value
        threshold_max = override.threshold_value_max if override and override.threshold_value_max else rule.threshold_value_max
        return threshold, threshold_max
    
    def get_severity(
        self, 
        rule: AnalysisRule, 
        override: Optional[RuleOverride]
    ) -> RuleSeverity:
        """Get severity with override applied"""
        return override.severity if override and override.severity else rule.severity
    
    def is_enabled(
        self, 
        rule: AnalysisRule, 
        override: Optional[RuleOverride]
    ) -> bool:
        """Check if rule is enabled with override applied"""
        if override and override.enabled is not None:
            return override.enabled
        return rule.enabled
    
    def query_metric(
        self, 
        metric_name: str, 
        query: Optional[str],
        instance_label: str,
        time_window: str = "5m",
        aggregation: str = "avg"
    ) -> Optional[float]:
        """
        Query a metric from Prometheus.
        
        Args:
            metric_name: Base metric name
            query: Custom PromQL query (optional)
            instance_label: Instance label for filtering
            time_window: Time window for aggregation
            aggregation: Aggregation function (avg, max, min, rate, etc.)
        
        Returns:
            Metric value or None if not found
        """
        try:
            if query:
                # Use custom query
                promql = query.replace("{instance}", instance_label)
            else:
                # Build query from metric name
                if aggregation == "rate":
                    promql = f"rate({metric_name}{{instance=\"{instance_label}\"}}[{time_window}])"
                elif aggregation in ["avg", "max", "min", "sum"]:
                    promql = f"{aggregation}_over_time({metric_name}{{instance=\"{instance_label}\"}}[{time_window}])"
                else:
                    promql = f"{metric_name}{{instance=\"{instance_label}\"}}"
            
            result = self.prometheus.query(promql)
            
            if result and len(result) > 0:
                value = result[0].get("value", [None, None])
                if len(value) > 1 and value[1] is not None:
                    return float(value[1])
            
            return None
            
        except Exception as e:
            logger.warning(f"Failed to query metric {metric_name}: {e}")
            return None
    
    def get_trend_analysis(
        self, 
        metric_name: str,
        query: Optional[str],
        instance_label: str
    ) -> TrendAnalysis:
        """
        Perform historical trend analysis on a metric.
        
        Returns:
            TrendAnalysis with current, historical averages, and percentiles
        """
        current = self.query_metric(metric_name, query, instance_label, "5m", "avg")
        
        if current is None:
            return TrendAnalysis(current=0.0)
        
        # Historical averages
        avg_1h = self.query_metric(metric_name, query, instance_label, "1h", "avg")
        avg_6h = self.query_metric(metric_name, query, instance_label, "6h", "avg")
        avg_24h = self.query_metric(metric_name, query, instance_label, "24h", "avg")
        avg_7d = self.query_metric(metric_name, query, instance_label, "7d", "avg")
        
        # Min/Max 24h
        min_24h = self.query_metric(metric_name, query, instance_label, "24h", "min")
        max_24h = self.query_metric(metric_name, query, instance_label, "24h", "max")
        
        # Calculate p95/p99 using quantile_over_time if available
        p95_24h = self._query_percentile(metric_name, instance_label, "24h", 0.95)
        p99_24h = self._query_percentile(metric_name, instance_label, "24h", 0.99)
        
        # Determine trend direction
        trend_direction = "stable"
        trend_percent = 0.0
        
        if avg_24h and avg_24h > 0:
            trend_percent = ((current - avg_24h) / avg_24h) * 100
            
            if trend_percent > 20:
                trend_direction = "up"
            elif trend_percent < -20:
                trend_direction = "down"
            elif max_24h and min_24h and (max_24h - min_24h) > (avg_24h * 0.5):
                trend_direction = "volatile"
        
        return TrendAnalysis(
            current=current,
            avg_1h=avg_1h,
            avg_6h=avg_6h,
            avg_24h=avg_24h,
            avg_7d=avg_7d,
            p95_24h=p95_24h,
            p99_24h=p99_24h,
            min_24h=min_24h,
            max_24h=max_24h,
            trend_direction=trend_direction,
            trend_percent=trend_percent
        )
    
    def _query_percentile(
        self, 
        metric_name: str, 
        instance_label: str, 
        time_window: str, 
        percentile: float
    ) -> Optional[float]:
        """Query a percentile value using quantile_over_time"""
        try:
            promql = f"quantile_over_time({percentile}, {metric_name}{{instance=\"{instance_label}\"}}[{time_window}])"
            result = self.prometheus.query(promql)
            
            if result and len(result) > 0:
                value = result[0].get("value", [None, None])
                if len(value) > 1 and value[1] is not None:
                    return float(value[1])
            
            return None
            
        except Exception as e:
            logger.debug(f"Failed to query percentile for {metric_name}: {e}")
            return None
    
    def evaluate_condition(
        self, 
        value: float,
        operator: ConditionOperator,
        threshold: float,
        threshold_max: Optional[float] = None,
        trend: Optional[TrendAnalysis] = None
    ) -> bool:
        """
        Evaluate if a condition is met.
        
        Args:
            value: Current metric value
            operator: Condition operator
            threshold: Threshold value
            threshold_max: Max threshold for BETWEEN operator
            trend: Trend analysis for trend-based conditions
        
        Returns:
            True if condition is triggered
        """
        if operator == ConditionOperator.GT:
            return value > threshold
        elif operator == ConditionOperator.GTE:
            return value >= threshold
        elif operator == ConditionOperator.LT:
            return value < threshold
        elif operator == ConditionOperator.LTE:
            return value <= threshold
        elif operator == ConditionOperator.EQ:
            return abs(value - threshold) < 0.001
        elif operator == ConditionOperator.NEQ:
            return abs(value - threshold) >= 0.001
        elif operator == ConditionOperator.BETWEEN:
            if threshold_max is None:
                return False
            return threshold <= value <= threshold_max
        elif operator == ConditionOperator.TREND_UP:
            if trend:
                return trend.trend_direction == "up" and trend.trend_percent > threshold
            return False
        elif operator == ConditionOperator.TREND_DOWN:
            if trend:
                return trend.trend_direction == "down" and abs(trend.trend_percent) > threshold
            return False
        
        return False
    
    def calculate_recommended_value(
        self, 
        formula: Optional[str],
        current_value: float,
        threshold: float,
        trend: Optional[TrendAnalysis] = None
    ) -> Optional[float]:
        """
        Calculate recommended value from formula.
        
        Supported variables:
        - {current_value}: Current metric value
        - {threshold}: Threshold value
        - {avg_24h}: 24h average
        - {p95_24h}: 24h p95
        - {p99_24h}: 24h p99
        
        Supported functions:
        - min(a, b), max(a, b), round(a)
        """
        if not formula:
            return None
        
        try:
            # Replace variables
            expr = formula.replace("{current_value}", str(current_value))
            expr = expr.replace("{threshold}", str(threshold))
            
            if trend:
                expr = expr.replace("{avg_24h}", str(trend.avg_24h or current_value))
                expr = expr.replace("{p95_24h}", str(trend.p95_24h or current_value))
                expr = expr.replace("{p99_24h}", str(trend.p99_24h or current_value))
            
            # Safe evaluation (only allow math operations)
            allowed_names = {"min": min, "max": max, "round": round, "abs": abs}
            result = eval(expr, {"__builtins__": {}}, allowed_names)
            
            return float(result)
            
        except Exception as e:
            logger.warning(f"Failed to calculate recommended value from formula '{formula}': {e}")
            return None
    
    def format_recommendation(
        self, 
        template: str,
        current_value: float,
        threshold: float,
        recommended_value: Optional[float],
        trend: Optional[TrendAnalysis],
        metric_name: str
    ) -> str:
        """Format recommendation template with actual values"""
        result = template
        
        # Replace variables
        result = result.replace("{current_value}", f"{current_value:.2f}")
        result = result.replace("{threshold}", f"{threshold:.2f}")
        result = result.replace("{metric_name}", metric_name)
        
        if recommended_value is not None:
            result = result.replace("{recommended}", f"{recommended_value:.2f}")
        
        if trend:
            result = result.replace("{avg_24h}", f"{trend.avg_24h:.2f}" if trend.avg_24h else "N/A")
            result = result.replace("{p95_24h}", f"{trend.p95_24h:.2f}" if trend.p95_24h else "N/A")
            result = result.replace("{trend_direction}", trend.trend_direction)
            result = result.replace("{trend_percent}", f"{trend.trend_percent:.1f}%")
        
        return result
    
    def evaluate_rule(
        self, 
        rule: AnalysisRule,
        override: Optional[RuleOverride],
        instance_label: str,
        include_trend: bool = True
    ) -> Optional[RuleEvaluation]:
        """
        Evaluate a single rule against current metrics.
        
        Returns:
            RuleEvaluation if rule can be evaluated, None otherwise
        """
        # Get effective thresholds
        threshold, threshold_max = self.get_threshold(rule, override)
        severity = self.get_severity(rule, override)
        
        # Query current value
        current_value = self.query_metric(
            rule.metric_name,
            rule.metric_query,
            instance_label,
            rule.time_window,
            rule.aggregation
        )
        
        if current_value is None:
            logger.debug(f"Could not get value for metric {rule.metric_name}")
            return None
        
        # Get trend analysis if needed
        trend = None
        if include_trend:
            trend = self.get_trend_analysis(rule.metric_name, rule.metric_query, instance_label)
        
        # Evaluate condition
        triggered = self.evaluate_condition(
            current_value,
            rule.condition_operator,
            threshold,
            threshold_max,
            trend
        )
        
        # Calculate deviation
        deviation_percent = 0.0
        if threshold != 0:
            deviation_percent = ((current_value - threshold) / threshold) * 100
        
        # Calculate recommended value
        recommended_value = None
        if triggered and rule.recommended_formula:
            recommended_value = self.calculate_recommended_value(
                rule.recommended_formula,
                current_value,
                threshold,
                trend
            )
        
        # Format recommendation
        recommendation = ""
        if triggered:
            template = override.custom_recommendation if override and override.custom_recommendation else rule.recommendation_template
            recommendation = self.format_recommendation(
                template,
                current_value,
                threshold,
                recommended_value,
                trend,
                rule.metric_name
            )
        
        # Build evidence
        evidence = []
        evidence.append(f"Current {rule.metric_name}: {current_value:.2f}")
        evidence.append(f"Threshold: {rule.condition_operator.value} {threshold:.2f}")
        if trend:
            evidence.append(f"24h avg: {trend.avg_24h:.2f}" if trend.avg_24h else "24h avg: N/A")
            evidence.append(f"Trend: {trend.trend_direction} ({trend.trend_percent:+.1f}%)")
        
        return RuleEvaluation(
            rule_id=rule.id,
            rule_name=rule.name,
            triggered=triggered,
            severity=severity,
            category=rule.category,
            metric_name=rule.metric_name,
            current_value=current_value,
            threshold=threshold,
            deviation_percent=deviation_percent,
            trend=trend,
            recommendation=recommendation,
            action_items=rule.action_items or [],
            dbone_steps=rule.dbone_steps or [],
            recommended_value=recommended_value,
            evidence=evidence
        )
    
    def analyze_cluster(
        self,
        cluster: Cluster,
        db: Session,
        topic: Optional[str] = None,
        include_trend: bool = True
    ) -> AnalysisResult:
        """
        Perform full rule-based analysis on a cluster.
        
        Args:
            cluster: Cluster to analyze
            db: Database session
            topic: Filter rules by category (optional)
            include_trend: Include historical trend analysis
        
        Returns:
            AnalysisResult with all triggered rules and recommendations
        """
        start_time = time.time()
        
        # Get all enabled rules for this engine
        query = db.query(AnalysisRule).filter(
            AnalysisRule.enabled == True,
            AnalysisRule.engine.in_([cluster.engine, "all"])
        )
        
        # Filter by topic/category if specified
        if topic:
            category_map = {
                "performance": RuleCategory.PERFORMANCE,
                "connections": RuleCategory.CONNECTIONS,
                "memory": RuleCategory.MEMORY,
                "storage": RuleCategory.STORAGE,
                "replication": RuleCategory.REPLICATION,
                "maintenance": RuleCategory.MAINTENANCE,
            }
            if topic.lower() in category_map:
                query = query.filter(AnalysisRule.category == category_map[topic.lower()])
        
        # Order by priority
        rules = query.order_by(AnalysisRule.priority).all()
        
        # Get instance label from cluster nodes
        instance_label = self._get_instance_label(cluster, db)
        
        # Evaluate all rules
        triggered_rules: List[RuleEvaluation] = []
        metrics_snapshot: Dict[str, Any] = {}
        
        for rule in rules:
            rule_obj, override = self.get_effective_rule(rule, str(cluster.id), db)
            
            # Skip if disabled by override
            if not self.is_enabled(rule_obj, override):
                continue
            
            evaluation = self.evaluate_rule(rule_obj, override, instance_label, include_trend)
            
            if evaluation:
                # Store metric in snapshot
                metrics_snapshot[rule_obj.metric_name] = {
                    "value": evaluation.current_value,
                    "threshold": evaluation.threshold,
                    "triggered": evaluation.triggered
                }
                
                if evaluation.triggered:
                    triggered_rules.append(evaluation)
        
        # Count by severity
        critical_count = sum(1 for r in triggered_rules if r.severity == RuleSeverity.CRITICAL)
        warning_count = sum(1 for r in triggered_rules if r.severity == RuleSeverity.WARNING)
        info_count = sum(1 for r in triggered_rules if r.severity == RuleSeverity.INFO)
        
        # Calculate health score
        health_score = self._calculate_health_score(triggered_rules, len(rules))
        
        # Calculate duration
        duration_ms = int((time.time() - start_time) * 1000)
        
        # Generate summary
        summary = self._generate_summary(triggered_rules, health_score)
        
        return AnalysisResult(
            cluster_id=str(cluster.id),
            cluster_name=cluster.name,
            engine=cluster.engine,
            analyzed_at=datetime.now(timezone.utc),
            health_score=health_score,
            total_rules_evaluated=len(rules),
            triggered_rules=triggered_rules,
            critical_count=critical_count,
            warning_count=warning_count,
            info_count=info_count,
            metrics_snapshot=metrics_snapshot,
            analysis_duration_ms=duration_ms,
            summary=summary
        )
    
    def _get_instance_label(self, cluster: Cluster, db: Session) -> str:
        """Get Prometheus instance label for cluster"""
        from ..models import Node
        
        # Get primary node
        node = db.query(Node).filter(
            Node.cluster_id == cluster.id,
            Node.role.in_(["primary", "master", "leader"])
        ).first()
        
        if not node:
            node = db.query(Node).filter(Node.cluster_id == cluster.id).first()
        
        if node:
            node_ip = getattr(node, "ip", None) or getattr(node, "ip_address", None) or node.hostname or "localhost"
            # Construct instance label based on engine (Prometheus instance = host:port of exporter)
            if cluster.engine == "postgresql":
                return f"{node_ip}:9187"  # postgres_exporter port
            elif cluster.engine in ["mysql", "mariadb"]:
                return f"{node_ip}:9104"  # mysqld_exporter port
            elif cluster.engine == "redis":
                return f"{node_ip}:9121"  # redis_exporter port
            elif (cluster.engine or "").lower() == "clickhouse":
                return f"{node_ip}:9100"  # node_exporter port (node_* rules); exporter-down rule uses its own metric_query
            else:
                return f"{node_ip}:9100"  # node_exporter port
        
        from app.config import get_prometheus_url
        url = get_prometheus_url()
        return url.replace("http://", "").replace("https://", "") or "localhost:9090"
    
    def _calculate_health_score(
        self, 
        triggered_rules: List[RuleEvaluation], 
        total_rules: int
    ) -> float:
        """Calculate health score based on triggered rules"""
        if total_rules == 0:
            return 100.0
        
        score = 100.0
        
        for rule in triggered_rules:
            if rule.severity == RuleSeverity.CRITICAL:
                score -= 25
            elif rule.severity == RuleSeverity.WARNING:
                score -= 10
            elif rule.severity == RuleSeverity.INFO:
                score -= 2
        
        return max(0.0, min(100.0, score))
    
    def _generate_summary(
        self, 
        triggered_rules: List[RuleEvaluation], 
        health_score: float
    ) -> str:
        """Generate human-readable summary"""
        if not triggered_rules:
            return "✅ All systems operating normally. No issues detected."
        
        critical = [r for r in triggered_rules if r.severity == RuleSeverity.CRITICAL]
        warnings = [r for r in triggered_rules if r.severity == RuleSeverity.WARNING]
        
        parts = []
        
        if health_score >= 80:
            parts.append("🟢 System is healthy with minor recommendations.")
        elif health_score >= 60:
            parts.append("🟡 System requires attention.")
        else:
            parts.append("🔴 System has critical issues that need immediate attention.")
        
        if critical:
            parts.append(f"⚠️ {len(critical)} critical issue(s): {', '.join(r.rule_name for r in critical)}")
        
        if warnings:
            parts.append(f"⚡ {len(warnings)} warning(s): {', '.join(r.rule_name for r in warnings)}")
        
        return " ".join(parts)
    
    def save_analysis(
        self,
        result: AnalysisResult,
        db: Session,
        analysis_type: str = "rule_based",
        llm_tokens: int = 0,
        llm_cost: float = 0.0
    ) -> AnalysisHistory:
        """Save analysis result to history for audit trail"""
        history = AnalysisHistory(
            cluster_id=result.cluster_id,
            analysis_type=analysis_type,
            triggered_rules=[
                {
                    "rule_id": r.rule_id,
                    "rule_name": r.rule_name,
                    "severity": r.severity.value,
                    "category": r.category.value,
                    "current_value": r.current_value,
                    "threshold": r.threshold,
                    "deviation_percent": r.deviation_percent,
                    "recommendation": r.recommendation
                }
                for r in result.triggered_rules
            ],
            metrics_snapshot=result.metrics_snapshot,
            recommendations=[r.recommendation for r in result.triggered_rules if r.recommendation],
            health_score=result.health_score,
            llm_used=llm_tokens > 0,
            llm_tokens_used=llm_tokens if llm_tokens > 0 else None,
            llm_cost=llm_cost if llm_cost > 0 else None,
            summary=result.summary,
            analysis_duration_ms=result.analysis_duration_ms
        )
        
        db.add(history)
        db.commit()
        db.refresh(history)
        
        return history
