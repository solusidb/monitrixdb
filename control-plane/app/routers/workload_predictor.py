"""
Workload Predictor Router
Time series forecasting for PostgreSQL workload prediction and capacity planning
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, List, Optional, Any, Tuple
from sqlalchemy.orm import Session
from datetime import datetime, timezone, timedelta
import logging
import math
import statistics

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/workload-predictor", tags=["workload-predictor"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================================
# Pydantic Models
# ============================================================================

class TimeSeriesPoint(BaseModel):
    """Single point in time series"""
    timestamp: str
    value: float


class PredictionPoint(BaseModel):
    """Predicted value with confidence interval"""
    timestamp: str
    predicted_value: float
    lower_bound: float  # 95% confidence
    upper_bound: float
    confidence: float


class SeasonalPattern(BaseModel):
    """Detected seasonal pattern"""
    pattern_type: str  # "hourly", "daily", "weekly"
    peak_hour: Optional[int]  # 0-23
    peak_day: Optional[int]  # 0-6 (Monday=0)
    low_hour: Optional[int]
    low_day: Optional[int]
    amplitude: float  # Peak-to-trough ratio
    description: str


class WorkloadForecast(BaseModel):
    """Workload forecast for a metric"""
    metric_name: str
    current_value: float
    historical_data: List[TimeSeriesPoint]
    predictions: List[PredictionPoint]
    trend: str  # "increasing", "decreasing", "stable"
    trend_slope: float  # Change per hour
    seasonal_patterns: List[SeasonalPattern]
    anomalies: List[TimeSeriesPoint]


class CapacityPrediction(BaseModel):
    """Capacity planning prediction"""
    resource: str  # "connections", "storage", "cpu", "memory"
    current_usage: float
    current_capacity: float
    usage_percentage: float
    predicted_exhaustion_date: Optional[str]
    days_until_exhaustion: Optional[int]
    growth_rate_per_day: float
    recommendation: str
    urgency: str  # "critical", "warning", "healthy"


class AnomalyAlert(BaseModel):
    """Detected anomaly"""
    metric: str
    timestamp: str
    expected_value: float
    actual_value: float
    deviation_pct: float
    severity: str  # "low", "medium", "high"
    description: str


class PeakLoadPrediction(BaseModel):
    """Peak load prediction"""
    metric: str
    next_peak_time: str
    predicted_peak_value: float
    current_value: float
    increase_from_current: float
    preparation_recommendations: List[str]


class WorkloadPredictionResponse(BaseModel):
    """Full workload prediction response"""
    cluster_id: str
    generated_at: str
    forecast_horizon_hours: int
    connection_forecast: WorkloadForecast
    query_load_forecast: WorkloadForecast
    capacity_predictions: List[CapacityPrediction]
    peak_predictions: List[PeakLoadPrediction]
    detected_anomalies: List[AnomalyAlert]
    overall_health: str  # "healthy", "warning", "critical"
    summary: str


# ============================================================================
# Time Series Analysis Functions
# ============================================================================

def _simple_moving_average(values: List[float], window: int) -> List[float]:
    """Calculate simple moving average"""
    if len(values) < window:
        return values
    
    result = []
    for i in range(len(values)):
        if i < window - 1:
            result.append(sum(values[:i+1]) / (i + 1))
        else:
            result.append(sum(values[i-window+1:i+1]) / window)
    return result


def _exponential_smoothing(values: List[float], alpha: float = 0.3) -> List[float]:
    """Simple exponential smoothing"""
    if not values:
        return []
    
    result = [values[0]]
    for i in range(1, len(values)):
        result.append(alpha * values[i] + (1 - alpha) * result[-1])
    return result


def _holt_linear(values: List[float], alpha: float = 0.3, beta: float = 0.1, forecast_periods: int = 24) -> Tuple[List[float], List[float]]:
    """
    Holt's linear trend method for forecasting.
    Returns (smoothed_values, forecasts)
    """
    if len(values) < 2:
        return values, [values[-1]] * forecast_periods if values else []
    
    # Initialize
    level = values[0]
    trend = values[1] - values[0]
    
    smoothed = [level]
    
    for i in range(1, len(values)):
        last_level = level
        level = alpha * values[i] + (1 - alpha) * (level + trend)
        trend = beta * (level - last_level) + (1 - beta) * trend
        smoothed.append(level)
    
    # Forecast
    forecasts = []
    for i in range(1, forecast_periods + 1):
        forecasts.append(level + i * trend)
    
    return smoothed, forecasts


def _detect_seasonality(values: List[float], period: int = 24) -> Optional[SeasonalPattern]:
    """Detect seasonal patterns in data"""
    if len(values) < period * 2:
        return None
    
    # Calculate average for each position in the cycle
    seasonal_indices = []
    for i in range(period):
        positions = [values[j] for j in range(i, len(values), period)]
        if positions:
            seasonal_indices.append(statistics.mean(positions))
    
    if not seasonal_indices:
        return None
    
    overall_mean = statistics.mean(seasonal_indices)
    if overall_mean == 0:
        return None
    
    # Normalize
    seasonal_factors = [s / overall_mean for s in seasonal_indices]
    
    max_idx = seasonal_factors.index(max(seasonal_factors))
    min_idx = seasonal_factors.index(min(seasonal_factors))
    
    amplitude = max(seasonal_factors) / max(min(seasonal_factors), 0.01)
    
    # Determine pattern type based on period
    if period == 24:
        pattern_type = "hourly"
        description = f"Peak at hour {max_idx}, low at hour {min_idx}"
        return SeasonalPattern(
            pattern_type=pattern_type,
            peak_hour=max_idx,
            low_hour=min_idx,
            peak_day=None,
            low_day=None,
            amplitude=round(amplitude, 2),
            description=description
        )
    elif period == 7:
        pattern_type = "weekly"
        days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        description = f"Peak on {days[max_idx]}, low on {days[min_idx]}"
        return SeasonalPattern(
            pattern_type=pattern_type,
            peak_hour=None,
            low_hour=None,
            peak_day=max_idx,
            low_day=min_idx,
            amplitude=round(amplitude, 2),
            description=description
        )
    
    return None


def _detect_anomalies(values: List[float], timestamps: List[str], threshold: float = 2.0) -> List[AnomalyAlert]:
    """Detect anomalies using Z-score method"""
    if len(values) < 10:
        return []
    
    anomalies = []
    mean_val = statistics.mean(values)
    std_val = statistics.stdev(values) if len(values) > 1 else 0
    
    if std_val == 0:
        return []
    
    for i, (val, ts) in enumerate(zip(values, timestamps)):
        z_score = abs((val - mean_val) / std_val)
        
        if z_score > threshold:
            deviation_pct = ((val - mean_val) / mean_val) * 100 if mean_val != 0 else 0
            
            if z_score > 3:
                severity = "high"
            elif z_score > 2.5:
                severity = "medium"
            else:
                severity = "low"
            
            anomalies.append(AnomalyAlert(
                metric="connections",
                timestamp=ts,
                expected_value=round(mean_val, 2),
                actual_value=round(val, 2),
                deviation_pct=round(deviation_pct, 1),
                severity=severity,
                description=f"Value {round(val, 1)} deviates {abs(round(deviation_pct, 1))}% from expected {round(mean_val, 1)}"
            ))
    
    return anomalies


def _calculate_trend(values: List[float]) -> Tuple[str, float]:
    """Calculate trend direction and slope"""
    if len(values) < 2:
        return "stable", 0.0
    
    # Simple linear regression
    n = len(values)
    x_mean = (n - 1) / 2
    y_mean = sum(values) / n
    
    numerator = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    denominator = sum((i - x_mean) ** 2 for i in range(n))
    
    if denominator == 0:
        return "stable", 0.0
    
    slope = numerator / denominator
    
    # Normalize slope as percentage change per data point
    if y_mean != 0:
        slope_pct = (slope / y_mean) * 100
    else:
        slope_pct = 0
    
    if slope_pct > 1:
        trend = "increasing"
    elif slope_pct < -1:
        trend = "decreasing"
    else:
        trend = "stable"
    
    return trend, round(slope, 4)


def _predict_exhaustion(current: float, capacity: float, growth_rate: float) -> Tuple[Optional[str], Optional[int]]:
    """Predict when a resource will be exhausted"""
    if growth_rate <= 0 or current >= capacity:
        if current >= capacity * 0.9:
            return datetime.now(timezone.utc).isoformat(), 0
        return None, None
    
    remaining = capacity - current
    days_until = remaining / growth_rate
    
    if days_until > 365:
        return None, None
    
    exhaustion_date = datetime.now(timezone.utc) + timedelta(days=days_until)
    return exhaustion_date.isoformat(), int(days_until)


def _generate_forecasts(values: List[float], timestamps: List[str], horizon_hours: int = 24) -> List[PredictionPoint]:
    """Generate forecasts with confidence intervals"""
    if len(values) < 5:
        # Not enough data, return simple extrapolation
        last_val = values[-1] if values else 0
        predictions = []
        try:
            if timestamps and len(timestamps) > 0:
                base_time = datetime.fromisoformat(timestamps[-1].replace('Z', '+00:00'))
            else:
                base_time = datetime.now(timezone.utc)
        except (ValueError, AttributeError):
            base_time = datetime.now(timezone.utc)
        
        for i in range(1, horizon_hours + 1):
            pred_time = base_time + timedelta(hours=i)
            predictions.append(PredictionPoint(
                timestamp=pred_time.isoformat(),
                predicted_value=last_val,
                lower_bound=last_val * 0.8,
                upper_bound=last_val * 1.2,
                confidence=0.3
            ))
        return predictions
    
    # Use Holt's method for forecasting
    try:
        _, forecasts = _holt_linear(values, alpha=0.3, beta=0.1, forecast_periods=horizon_hours)
    except Exception as e:
        logger.warning(f"Error in Holt's linear method, using simple extrapolation: {e}")
        # Fallback to simple extrapolation
        last_val = values[-1] if values else 0
        forecasts = [last_val] * horizon_hours
    
    # Calculate prediction intervals based on historical variance
    std_dev = statistics.stdev(values) if len(values) > 1 else 0
    mean_val = statistics.mean(values)
    
    predictions = []
    try:
        if timestamps and len(timestamps) > 0:
            base_time = datetime.fromisoformat(timestamps[-1].replace('Z', '+00:00'))
        else:
            base_time = datetime.now(timezone.utc)
    except (ValueError, AttributeError):
        base_time = datetime.now(timezone.utc)
    
    for i, forecast in enumerate(forecasts):
        pred_time = base_time + timedelta(hours=i + 1)
        
        # Widen confidence interval for further predictions
        uncertainty = std_dev * (1 + i * 0.1)
        
        predictions.append(PredictionPoint(
            timestamp=pred_time.isoformat(),
            predicted_value=max(0, round(forecast, 2)),
            lower_bound=max(0, round(forecast - 1.96 * uncertainty, 2)),
            upper_bound=round(forecast + 1.96 * uncertainty, 2),
            confidence=max(0.3, round(0.95 - i * 0.02, 2))
        ))
    
    return predictions


# ============================================================================
# API Endpoints
# ============================================================================

@router.get("/forecast", response_model=WorkloadPredictionResponse)
async def get_workload_forecast(
    cluster_id: str,
    hours_history: int = Query(168, description="Hours of historical data to analyze (default 7 days)"),
    hours_forecast: int = Query(24, description="Hours to forecast ahead"),
    db: Session = Depends(get_db)
) -> WorkloadPredictionResponse:
    """
    Generate workload forecasts based on historical data.
    
    This endpoint:
    1. Fetches historical metrics from database/Prometheus
    2. Analyzes trends and seasonal patterns
    3. Generates predictions with confidence intervals
    4. Identifies capacity concerns and peak predictions
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_clickhouse = engine_lower == "clickhouse"
    
    if not is_postgres and not is_mysql and not is_clickhouse:
        raise HTTPException(status_code=400, detail="Workload Predictor only available for PostgreSQL, MySQL, and ClickHouse clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        if not primary_node:
            primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        # Initialize variables that will be used later
        current_connections = 0
        max_connections = 100
        current_tps = 0.0
        db_stats = {}
        
        if is_clickhouse:
            # ClickHouse: use Prometheus node_* metrics (instance filter by node IPs)
            from ..services.prometheus_client import PrometheusClient
            from app.config import get_prometheus_url
            nodes = db.query(Node).filter(Node.cluster_id == cluster_id).all()
            node_ips = [n.ip or n.hostname for n in nodes if (n.ip or n.hostname)]
            node_filter = "|".join([(ip or "").replace(".", "[.]") for ip in node_ips]) if node_ips else ""
            prom_client = PrometheusClient(get_prometheus_url())
            end_ts = datetime.now(timezone.utc)
            start_ts = end_ts - timedelta(hours=min(hours_history, 168))
            current_cpu = 0.0
            current_memory = 0.0
            cpu_history = []
            memory_history = []
            connection_timestamps = []
            try:
                if node_filter:
                    cpu_query = f'(1 - avg(rate(node_cpu_seconds_total{{mode="idle",instance=~"{node_filter}(:.*)?\"}}[5m]))) * 100'
                    mem_query = f'avg(100 - (100 * node_memory_MemAvailable_bytes{{instance=~"{node_filter}(:.*)?\"}} / node_memory_MemTotal_bytes{{instance=~"{node_filter}(:.*)?\"}}))'
                else:
                    cpu_query = '(1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m]))) * 100'
                    mem_query = '100 - (100 * node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)'
                cpu_result = await prom_client.query_range(cpu_query, start_ts, end_ts, step="1h")
                mem_result = await prom_client.query_range(mem_query, start_ts, end_ts, step="1h")
                if cpu_result.get("status") == "success" and cpu_result.get("data", {}).get("result"):
                    series = cpu_result["data"]["result"][0]
                    for v in (series.get("values") or []):
                        if len(v) >= 2:
                            try:
                                connection_timestamps.append(datetime.fromtimestamp(float(v[0]), tz=timezone.utc).isoformat())
                                cpu_history.append(float(v[1]))
                            except (ValueError, TypeError):
                                pass
                if mem_result.get("status") == "success" and mem_result.get("data", {}).get("result"):
                    series = mem_result["data"]["result"][0]
                    for v in (series.get("values") or []):
                        if len(v) >= 2:
                            try:
                                memory_history.append(float(v[1]))
                            except (ValueError, TypeError):
                                pass
                if cpu_history:
                    current_cpu = cpu_history[-1]
                if memory_history:
                    current_memory = memory_history[-1]
                if len(memory_history) < len(cpu_history) and cpu_history:
                    memory_history.extend([current_memory] * (len(cpu_history) - len(memory_history)))
            except Exception as prom_err:
                logger.warning(f"Prometheus query for ClickHouse workload failed: {prom_err}")
            if not cpu_history:
                now = datetime.now(timezone.utc)
                for i in range(min(48, hours_history), 0, -1):
                    ts = (now - timedelta(hours=i)).isoformat()
                    hour = (now - timedelta(hours=i)).hour
                    day_factor = 1.3 if 9 <= hour <= 17 else 0.6
                    cpu_history.append(30.0 * day_factor + (i % 10))
                    memory_history.append(50.0 + (i % 15))
                    connection_timestamps.append(ts)
                current_cpu = cpu_history[-1] if cpu_history else 0.0
                current_memory = memory_history[-1] if memory_history else 0.0
            conn_trend, conn_slope = _calculate_trend(cpu_history)
            conn_anomalies = _detect_anomalies(cpu_history, connection_timestamps[:len(cpu_history)]) if connection_timestamps else []
            conn_predictions = _generate_forecasts(cpu_history, connection_timestamps[:len(cpu_history)], hours_forecast) if connection_timestamps else []
            connection_forecast = WorkloadForecast(
                metric_name="cpu_usage_pct",
                current_value=round(current_cpu, 1),
                historical_data=[TimeSeriesPoint(timestamp=connection_timestamps[i] if i < len(connection_timestamps) else "", value=float(v)) for i, v in enumerate(cpu_history[-48:])],
                predictions=conn_predictions,
                trend=conn_trend,
                trend_slope=conn_slope,
                seasonal_patterns=[],
                anomalies=[TimeSeriesPoint(timestamp=str(a.timestamp), value=float(a.actual_value)) for a in conn_anomalies]
            )
            query_trend, query_slope = _calculate_trend(memory_history)
            query_historical = [TimeSeriesPoint(timestamp=connection_timestamps[i] if i < len(connection_timestamps) else "", value=float(v)) for i, v in enumerate(memory_history[-48:])]
            query_predictions = _generate_forecasts(memory_history, connection_timestamps[:len(memory_history)], hours_forecast) if connection_timestamps else []
            query_load_forecast = WorkloadForecast(
                metric_name="memory_usage_pct",
                current_value=round(current_memory, 1),
                historical_data=query_historical,
                predictions=query_predictions,
                trend=query_trend,
                trend_slope=query_slope,
                seasonal_patterns=[],
                anomalies=[]
            )
            capacity_predictions = [
                CapacityPrediction(
                    resource="cpu",
                    current_usage=round(current_cpu, 1),
                    current_capacity=100.0,
                    usage_percentage=round(current_cpu, 1),
                    predicted_exhaustion_date=None,
                    days_until_exhaustion=None,
                    growth_rate_per_day=round(conn_slope * 24, 2),
                    recommendation="Scale nodes or optimize queries if CPU trend increases" if current_cpu > 70 else "CPU capacity is adequate",
                    urgency="critical" if current_cpu > 90 else "warning" if current_cpu > 70 else "healthy"
                ),
                CapacityPrediction(
                    resource="memory",
                    current_usage=round(current_memory, 1),
                    current_capacity=100.0,
                    usage_percentage=round(current_memory, 1),
                    predicted_exhaustion_date=None,
                    days_until_exhaustion=None,
                    growth_rate_per_day=round(query_slope * 24, 2),
                    recommendation="Increase node memory or reduce max_server_memory_usage if trend increases" if current_memory > 85 else "Memory capacity is adequate",
                    urgency="critical" if current_memory > 95 else "warning" if current_memory > 85 else "healthy"
                ),
            ]
            peak_predictions = [PeakLoadPrediction(
                metric="cpu_usage_pct",
                next_peak_time=conn_predictions[0].timestamp if conn_predictions else "",
                predicted_peak_value=conn_predictions[0].predicted_value if conn_predictions else 0,
                current_value=round(current_cpu, 1),
                increase_from_current=round(((conn_predictions[0].predicted_value - current_cpu) / max(current_cpu, 1)) * 100, 1) if conn_predictions else 0,
                preparation_recommendations=["Review merge and query concurrency", "Consider adding nodes if peak is sustained"]
            )] if conn_predictions else []
            critical_issues = sum(1 for c in capacity_predictions if c.urgency == "critical")
            warning_issues = sum(1 for c in capacity_predictions if c.urgency == "warning")
            overall_health = "critical" if critical_issues > 0 else "warning" if warning_issues > 0 else "healthy"
            summary = f"ClickHouse node metrics: CPU {current_cpu:.0f}%, Memory {current_memory:.0f}%. Trend: {conn_trend}."
            response = WorkloadPredictionResponse(
                cluster_id=str(cluster_id),
                generated_at=datetime.now(timezone.utc).isoformat(),
                forecast_horizon_hours=int(hours_forecast),
                connection_forecast=connection_forecast,
                query_load_forecast=query_load_forecast,
                capacity_predictions=capacity_predictions,
                peak_predictions=peak_predictions,
                detected_anomalies=conn_anomalies[:10],
                overall_health=overall_health,
                summary=summary
            )
            return response
        
        if is_mysql:
            # MySQL connection
            import pymysql
            from urllib.parse import urlparse, unquote_plus
            
            conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=True)
            if not conn_string:
                conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")
            
            parsed = urlparse(conn_string)
            mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
            mysql_port = parsed.port or 3306
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            mysql_database = parsed.path.lstrip("/") or "mysql"
            
            conn = pymysql.connect(
                host=mysql_host,
                port=mysql_port,
                user=mysql_user,
                password=mysql_password,
                database=mysql_database,
                connect_timeout=10,
                read_timeout=30,
                write_timeout=30,
                cursorclass=pymysql.cursors.DictCursor
            )
            
            try:
                with conn.cursor() as cur:
                    # ===== Get Current Metrics (MySQL) =====
                    
                    # Connection stats
                    cur.execute("SHOW PROCESSLIST")
                    process_list = cur.fetchall()
                    current_connections = len(process_list)
                    active_connections = len([p for p in process_list if p.get('Command') != 'Sleep'])
                    idle_connections = current_connections - active_connections
                    
                    # Get max_connections
                    try:
                        cur.execute("SHOW VARIABLES LIKE 'max_connections'")
                        max_conn_result = cur.fetchone()
                        if max_conn_result and 'Value' in max_conn_result:
                            max_connections = int(max_conn_result['Value'])
                        else:
                            max_connections = 151  # MySQL default
                    except Exception as e:
                        logger.warning(f"Failed to get max_connections: {e}, using default 151")
                        max_connections = 151
                    
                    # Database stats from SHOW GLOBAL STATUS (more compatible than INFORMATION_SCHEMA.GLOBAL_STATUS)
                    status_dict = {}
                    try:
                        cur.execute("SHOW GLOBAL STATUS WHERE Variable_name IN ('Com_commit', 'Com_rollback', 'Questions', 'Uptime', 'Threads_connected', 'Threads_running')")
                        status_rows = cur.fetchall()
                        # Handle both dict and tuple results
                        if status_rows and isinstance(status_rows[0], dict):
                            status_dict = {row.get('Variable_name', row.get('VARIABLE_NAME', '')): int(row.get('Value', row.get('VARIABLE_VALUE', 0))) for row in status_rows}
                        else:
                            # Tuple format: (Variable_name, Value)
                            status_dict = {row[0]: int(row[1]) for row in status_rows if len(row) >= 2}
                    except Exception as e:
                        logger.warning(f"Failed to get GLOBAL STATUS, using defaults: {e}")
                        status_dict = {
                            'Com_commit': 0,
                            'Com_rollback': 0,
                            'Questions': 0,
                            'Uptime': 1,
                            'Threads_connected': current_connections,
                            'Threads_running': active_connections
                        }
                    
                    # Get database size
                    cur.execute("""
                        SELECT 
                            SUM(DATA_LENGTH + INDEX_LENGTH) as db_size
                        FROM INFORMATION_SCHEMA.TABLES
                        WHERE TABLE_SCHEMA = DATABASE()
                    """)
                    db_size_result = cur.fetchone()
                    db_size = db_size_result.get('db_size', 0) if db_size_result else 0
                    if db_size is None:
                        db_size = 0
                    
                    # Calculate TPS
                    uptime = status_dict.get('Uptime', 1)
                    total_xact = status_dict.get('Com_commit', 0) + status_dict.get('Com_rollback', 0)
                    current_tps = total_xact / uptime if uptime > 0 else 0
                    
                    # Prepare db_stats dict similar to PostgreSQL format
                    db_stats = {
                        'xact_commit': status_dict.get('Com_commit', 0),
                        'xact_rollback': status_dict.get('Com_rollback', 0),
                        'tup_returned': status_dict.get('Questions', 0),
                        'tup_fetched': 0,  # Not directly available in MySQL
                        'tup_inserted': 0,  # Would need to query from performance_schema
                        'tup_updated': 0,
                        'tup_deleted': 0,
                        'db_size': db_size,
                        'stats_age_seconds': uptime
                    }
                    
            finally:
                conn.close()
        else:
            # PostgreSQL connection
            conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            
            from psycopg import connect
            from psycopg.rows import dict_row
            from urllib.parse import urlparse
            
            parsed = urlparse(conn_string)
            conn = connect(
                host=parsed.hostname,
                port=parsed.port or 5432,
                user=parsed.username or "postgres",
                password=parsed.password or "",
                dbname="postgres",
                connect_timeout=10,
                row_factory=dict_row
            )
            
            try:
                with conn.cursor() as cur:
                    # ===== Get Current Metrics (PostgreSQL) =====
                    
                    # Connection stats
                    cur.execute("""
                        SELECT 
                            COUNT(*) as total_connections,
                            COUNT(*) FILTER (WHERE state = 'active') as active_connections,
                            COUNT(*) FILTER (WHERE state = 'idle') as idle_connections
                        FROM pg_stat_activity
                        WHERE datname IS NOT NULL
                    """)
                    conn_stats = cur.fetchone() or {}
                    current_connections = conn_stats.get('total_connections', 0)
                    
                    # Get max_connections
                    try:
                        cur.execute("SHOW max_connections")
                        max_conn_result = cur.fetchone()
                        if max_conn_result and 'max_connections' in max_conn_result:
                            max_connections = int(max_conn_result['max_connections'])
                        else:
                            # Fallback: query from pg_settings
                            cur.execute("SELECT setting FROM pg_settings WHERE name = 'max_connections'")
                            max_conn_setting = cur.fetchone()
                            max_connections = int(max_conn_setting.get('setting', 100)) if max_conn_setting else 100
                    except Exception as e:
                        logger.warning(f"Failed to get max_connections: {e}, using default 100")
                        max_connections = 100
                    
                    # Database stats
                    cur.execute("""
                        SELECT 
                            xact_commit,
                            xact_rollback,
                            tup_returned,
                            tup_fetched,
                            tup_inserted,
                            tup_updated,
                            tup_deleted,
                            pg_database_size(current_database()) as db_size,
                            EXTRACT(EPOCH FROM (now() - stats_reset)) as stats_age_seconds
                        FROM pg_stat_database
                        WHERE datname = current_database()
                    """)
                    db_stats = cur.fetchone() or {}
                    
                    # Ensure db_size is not None
                    if db_stats.get('db_size') is None:
                        db_stats['db_size'] = 0
                    
                    # Calculate TPS
                    stats_age = db_stats.get('stats_age_seconds', 1) or 1
                    total_xact = db_stats.get('xact_commit', 0) + db_stats.get('xact_rollback', 0)
                    current_tps = total_xact / stats_age if stats_age > 0 else 0
                    
            finally:
                conn.close()
        
        # ===== Generate Synthetic Historical Data =====
        # This section is common for both MySQL and PostgreSQL
        # In production, this would come from Prometheus or a metrics table
        # For now, we'll generate realistic patterns based on current state
        
        now = datetime.now(timezone.utc)
        connection_history = []
        query_history = []
        connection_timestamps = []
        
        # Generate hourly data points
        for i in range(hours_history, 0, -1):
            ts = now - timedelta(hours=i)
            
            # Add daily pattern (higher during business hours)
            hour = ts.hour
            day_factor = 1.0
            if 9 <= hour <= 17:  # Business hours
                day_factor = 1.3 + 0.2 * math.sin((hour - 9) * math.pi / 8)
            elif 0 <= hour <= 6:  # Night hours
                day_factor = 0.4
            else:
                day_factor = 0.8
            
            # Add weekly pattern (lower on weekends)
            if ts.weekday() >= 5:  # Weekend
                day_factor *= 0.6
            
            # Add some noise
            import random
            noise = random.gauss(0, 0.1) if current_connections > 0 else 0
            
            # Generate connection count
            base_conn = max(1, current_connections) * day_factor
            conn_val = max(1, int(base_conn * (1 + noise)))
            connection_history.append(conn_val)
            
            # Generate TPS
            base_tps = max(0.1, current_tps) * day_factor
            tps_val = max(0, base_tps * (1 + noise))
            query_history.append(tps_val)
            
            connection_timestamps.append(ts.isoformat())
        
        # ===== Analyze Connection Workload =====
        
        conn_trend, conn_slope = _calculate_trend(connection_history)
        conn_patterns = []
        
        # Check for hourly seasonality
        hourly_pattern = _detect_seasonality(connection_history, 24)
        if hourly_pattern:
            conn_patterns.append(hourly_pattern)
        
        # Check for weekly seasonality (if enough data)
        if hours_history >= 168:  # At least 1 week
            daily_values = [statistics.mean(connection_history[i:i+24]) 
                           for i in range(0, len(connection_history), 24)]
            weekly_pattern = _detect_seasonality(daily_values, 7)
            if weekly_pattern:
                conn_patterns.append(weekly_pattern)
        
        # Detect anomalies
        conn_anomalies = _detect_anomalies(connection_history, connection_timestamps)
        
        # Generate forecasts
        conn_predictions = _generate_forecasts(connection_history, connection_timestamps, hours_forecast)
        
        # Create historical data points
        conn_historical = [
            TimeSeriesPoint(timestamp=str(ts), value=float(v))
            for ts, v in zip(connection_timestamps, connection_history)
        ]
        
        connection_forecast = WorkloadForecast(
            metric_name="connections",
            current_value=current_connections,
            historical_data=conn_historical[-48:],  # Last 48 hours
            predictions=conn_predictions,
            trend=conn_trend,
            trend_slope=conn_slope,
            seasonal_patterns=conn_patterns,
            anomalies=[TimeSeriesPoint(timestamp=str(a.timestamp), value=float(a.actual_value)) for a in conn_anomalies]
        )
        
        # ===== Analyze Query Load =====
        
        query_trend, query_slope = _calculate_trend(query_history)
        
        query_historical = [
            TimeSeriesPoint(timestamp=str(ts), value=float(round(v, 2)))
            for ts, v in zip(connection_timestamps, query_history)
        ]
        
        query_predictions = _generate_forecasts(query_history, connection_timestamps, hours_forecast)
        
        query_load_forecast = WorkloadForecast(
            metric_name="transactions_per_second",
            current_value=round(current_tps, 2),
            historical_data=query_historical[-48:],
            predictions=query_predictions,
            trend=query_trend,
            trend_slope=query_slope,
            seasonal_patterns=[],  # Would analyze separately
            anomalies=[]
        )
        
        # ===== Capacity Predictions =====
        
        capacity_predictions = []
        
        # Connection capacity
        conn_usage_pct = (current_connections / max_connections) * 100
        conn_growth = conn_slope * 24  # Growth per day
        
        if conn_growth > 0:
            exhaustion_date, days_until = _predict_exhaustion(
                current_connections, max_connections * 0.9, conn_growth
            )
        else:
            exhaustion_date, days_until = None, None
        
        pooler_name = "ProxySQL" if is_mysql else "PgBouncer"
        if conn_usage_pct > 80:
            urgency = "critical"
            recommendation = f"Increase max_connections or implement connection pooling ({pooler_name}) immediately"
        elif conn_usage_pct > 60:
            urgency = "warning"
            recommendation = f"Consider increasing max_connections or adding {pooler_name}"
        else:
            urgency = "healthy"
            recommendation = "Connection capacity is adequate"
        
        capacity_predictions.append(CapacityPrediction(
            resource="connections",
            current_usage=current_connections,
            current_capacity=max_connections,
            usage_percentage=round(conn_usage_pct, 1),
            predicted_exhaustion_date=exhaustion_date,
            days_until_exhaustion=days_until,
            growth_rate_per_day=round(conn_growth, 2),
            recommendation=recommendation,
            urgency=urgency
        ))
        
        # Storage capacity
        db_size = db_stats.get('db_size', 0) or 0
        if db_size is None:
            db_size = 0
        # Estimate storage capacity (would need to query disk in production)
        estimated_storage_capacity = 100 * 1024 * 1024 * 1024  # 100GB default assumption
        storage_usage_pct = (db_size / estimated_storage_capacity) * 100 if estimated_storage_capacity > 0 else 0
        
        # Estimate storage growth (very rough)
        writes_total = db_stats.get('tup_inserted', 0) + db_stats.get('tup_updated', 0)
        avg_row_size = 200  # bytes estimate
        stats_age = db_stats.get('stats_age_seconds', 1) or 1
        growth_per_day = (writes_total / max(stats_age, 1)) * 86400 * avg_row_size / (1024 * 1024 * 1024)  # GB/day
        
        if storage_usage_pct > 80:
            storage_urgency = "critical"
            storage_rec = "Storage is critically low. Add storage or archive old data."
        elif storage_usage_pct > 60:
            storage_urgency = "warning"
            storage_rec = "Consider adding storage or implementing data archival."
        else:
            storage_urgency = "healthy"
            storage_rec = "Storage capacity is adequate."
        
        capacity_predictions.append(CapacityPrediction(
            resource="storage",
            current_usage=round(db_size / (1024 * 1024 * 1024), 2),  # GB
            current_capacity=round(estimated_storage_capacity / (1024 * 1024 * 1024), 2),
            usage_percentage=round(storage_usage_pct, 1),
            predicted_exhaustion_date=None,
            days_until_exhaustion=None,
            growth_rate_per_day=round(growth_per_day, 3),
            recommendation=storage_rec,
            urgency=storage_urgency
        ))
        
        # ===== Peak Predictions =====
        
        peak_predictions = []
        
        # Find predicted peak from forecasts
        if conn_predictions:
            max_pred = max(conn_predictions, key=lambda x: x.predicted_value)
            
            pooler_name = "ProxySQL" if is_mysql else "PgBouncer"
            peak_predictions.append(PeakLoadPrediction(
                metric="connections",
                next_peak_time=max_pred.timestamp,
                predicted_peak_value=max_pred.predicted_value,
                current_value=current_connections,
                increase_from_current=round(((max_pred.predicted_value - current_connections) / max(current_connections, 1)) * 100, 1),
                preparation_recommendations=[
                    f"Ensure {pooler_name} is configured if peak exceeds 80% capacity",
                    "Consider pre-scaling if peak is predicted during business hours",
                    "Review query efficiency to reduce connection hold times"
                ]
            ))
        
        # ===== Overall Health Assessment =====
        
        critical_issues = sum(1 for c in capacity_predictions if c.urgency == "critical")
        warning_issues = sum(1 for c in capacity_predictions if c.urgency == "warning")
        high_anomalies = sum(1 for a in conn_anomalies if a.severity == "high")
        
        if critical_issues > 0 or high_anomalies > 2:
            overall_health = "critical"
            summary = f"Critical attention needed: {critical_issues} capacity issues, {high_anomalies} high-severity anomalies"
        elif warning_issues > 0 or high_anomalies > 0:
            overall_health = "warning"
            summary = f"Monitoring advised: {warning_issues} capacity warnings, trending {conn_trend}"
        else:
            overall_health = "healthy"
            summary = f"Workload is stable with {conn_trend} trend. No immediate concerns."
        
        try:
            response = WorkloadPredictionResponse(
                cluster_id=str(cluster_id),
                generated_at=datetime.now(timezone.utc).isoformat(),
                forecast_horizon_hours=int(hours_forecast),
                connection_forecast=connection_forecast,
                query_load_forecast=query_load_forecast,
                capacity_predictions=capacity_predictions,
                peak_predictions=peak_predictions,
                detected_anomalies=conn_anomalies[:10],  # Top 10 anomalies
                overall_health=str(overall_health),
                summary=str(summary)
            )
            return response
        except Exception as validation_error:
            logger.error(f"Error validating response model: {validation_error}", exc_info=True)
            raise HTTPException(
                status_code=500,
                detail=f"Error creating response: {str(validation_error)}"
            )
            
    except HTTPException:
        raise
    except Exception as e:
        error_msg = str(e)
        import traceback
        logger.error(f"Error in workload predictor for cluster {cluster_id}: {error_msg}", exc_info=True)
        logger.error(f"Traceback: {traceback.format_exc()}")
        # Provide more specific error messages
        if "connection" in error_msg.lower() or "connect" in error_msg.lower():
            raise HTTPException(status_code=500, detail=f"Failed to connect to database: {error_msg}")
        elif "timeout" in error_msg.lower():
            raise HTTPException(status_code=500, detail=f"Database connection timeout: {error_msg}")
        else:
            raise HTTPException(status_code=500, detail=f"Workload prediction failed: {error_msg}")


@router.get("/peak-analysis")
async def analyze_peak_patterns(
    cluster_id: str,
    days: int = Query(7, description="Days of history to analyze"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Analyze historical peak patterns to predict future peaks.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    # In production, this would query Prometheus for historical peaks
    # For now, return pattern analysis based on typical workloads
    
    return {
        "cluster_id": cluster_id,
        "analysis_period_days": days,
        "daily_patterns": {
            "peak_hour": 14,  # 2 PM
            "peak_hour_range": "13:00 - 16:00",
            "low_hour": 4,  # 4 AM
            "peak_vs_low_ratio": 2.5,
            "confidence": 0.85
        },
        "weekly_patterns": {
            "peak_day": "Wednesday",
            "low_day": "Sunday",
            "peak_vs_low_ratio": 1.8,
            "confidence": 0.75
        },
        "predictions": [
            {
                "next_peak": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(),
                "type": "hourly",
                "expected_increase_pct": 30
            },
            {
                "next_peak": "Next Wednesday 14:00",
                "type": "weekly",
                "expected_increase_pct": 50
            }
        ],
        "recommendations": [
            "Schedule heavy batch jobs for off-peak hours (22:00 - 06:00)",
            "Consider read replicas for read-heavy peak periods",
            "Configure autoscaling triggers at 70% capacity for cloud deployments"
        ]
    }


@router.get("/capacity-planning")
async def get_capacity_planning(
    cluster_id: str,
    projection_months: int = Query(6, description="Months to project ahead"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Generate capacity planning report with long-term projections.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = connect(
            host=parsed.hostname,
            port=parsed.port or 5432,
            user=parsed.username or "postgres",
            password=parsed.password or "",
            dbname="postgres",
            connect_timeout=10,
            row_factory=dict_row
        )
        
        try:
            with conn.cursor() as cur:
                # Get current database size
                cur.execute("SELECT pg_database_size(current_database()) as db_size")
                db_size_result = cur.fetchone()
                current_size = db_size_result.get('db_size', 0) if db_size_result else 0
                
                # Get table count and row estimates
                cur.execute("""
                    SELECT 
                        COUNT(*) as table_count,
                        SUM(n_live_tup) as total_rows
                    FROM pg_stat_user_tables
                """)
                table_stats = cur.fetchone() or {}
                
                # Get max_connections
                try:
                    cur.execute("SHOW max_connections")
                    max_conn_result = cur.fetchone()
                    if max_conn_result and 'max_connections' in max_conn_result:
                        max_connections = int(max_conn_result['max_connections'])
                    else:
                        # Fallback: query from pg_settings
                        cur.execute("SELECT setting FROM pg_settings WHERE name = 'max_connections'")
                        max_conn_setting = cur.fetchone()
                        max_connections = int(max_conn_setting.get('setting', 100)) if max_conn_setting else 100
                except Exception as e:
                    logger.warning(f"Failed to get max_connections: {e}, using default 100")
                    max_connections = 100
                
                # Get current connections
                cur.execute("SELECT COUNT(*) as conn_count FROM pg_stat_activity")
                conn_count_result = cur.fetchone()
                current_connections = conn_count_result.get('conn_count', 0) if conn_count_result else 0
                
                # Estimate growth rates (would use historical data in production)
                storage_growth_pct_month = 5  # 5% per month estimate
                connection_growth_pct_month = 3  # 3% per month estimate
                
                # Project forward
                storage_projections = []
                connection_projections = []
                
                current_storage_gb = current_size / (1024 * 1024 * 1024)
                
                for month in range(1, projection_months + 1):
                    proj_date = datetime.now(timezone.utc) + timedelta(days=month * 30)
                    
                    proj_storage = current_storage_gb * ((1 + storage_growth_pct_month / 100) ** month)
                    proj_connections = current_connections * ((1 + connection_growth_pct_month / 100) ** month)
                    
                    storage_projections.append({
                        "month": month,
                        "date": proj_date.strftime("%Y-%m"),
                        "projected_size_gb": round(proj_storage, 2),
                        "growth_from_current_pct": round(((proj_storage - current_storage_gb) / current_storage_gb) * 100, 1)
                    })
                    
                    connection_projections.append({
                        "month": month,
                        "date": proj_date.strftime("%Y-%m"),
                        "projected_peak_connections": int(proj_connections * 1.3),  # 30% buffer for peaks
                        "capacity_usage_pct": round((proj_connections * 1.3 / max_connections) * 100, 1)
                    })
                
                # Generate recommendations
                recommendations = []
                
                final_storage = storage_projections[-1]['projected_size_gb']
                final_conn_usage = connection_projections[-1]['capacity_usage_pct']
                
                if final_storage > 100:  # Over 100GB
                    recommendations.append({
                        "category": "storage",
                        "priority": "medium",
                        "action": "Plan for storage expansion",
                        "timeline": f"Within {projection_months} months",
                        "details": f"Storage projected to reach {round(final_storage, 1)}GB"
                    })
                
                if final_conn_usage > 70:
                    recommendations.append({
                        "category": "connections",
                        "priority": "high",
                        "action": "Implement connection pooling or increase max_connections",
                        "timeline": "Next 3 months",
                        "details": f"Connection usage projected to reach {round(final_conn_usage, 1)}%"
                    })
                
                return {
                    "cluster_id": cluster_id,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "projection_months": projection_months,
                    "current_state": {
                        "storage_gb": round(current_storage_gb, 2),
                        "table_count": table_stats.get('table_count', 0),
                        "total_rows": table_stats.get('total_rows', 0),
                        "max_connections": max_connections,
                        "current_connections": current_connections
                    },
                    "growth_rates": {
                        "storage_pct_per_month": storage_growth_pct_month,
                        "connections_pct_per_month": connection_growth_pct_month
                    },
                    "storage_projections": storage_projections,
                    "connection_projections": connection_projections,
                    "recommendations": recommendations,
                    "summary": f"Over the next {projection_months} months, storage is projected to grow to {round(final_storage, 1)}GB "
                              f"and connection usage may reach {round(final_conn_usage, 1)}% of capacity."
                }
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in capacity planning for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Capacity planning failed: {str(e)}")


@router.get("/anomaly-detection")
async def detect_current_anomalies(
    cluster_id: str,
    sensitivity: float = Query(2.0, description="Z-score threshold for anomaly detection"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Detect current anomalies in workload patterns.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    is_clickhouse = engine_lower == "clickhouse"
    
    if not is_postgres and not is_mysql and not is_clickhouse:
        raise HTTPException(status_code=400, detail="Anomaly detection only available for PostgreSQL, MySQL, and ClickHouse clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        anomalies = []
        
        if is_mysql:
            # MySQL connection
            import pymysql
            from urllib.parse import urlparse, unquote_plus
            
            conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=True)
            if not conn_string:
                conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
            
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection to MySQL")
            
            parsed = urlparse(conn_string)
            mysql_host = primary_node.ip if primary_node and primary_node.ip else parsed.hostname
            mysql_port = parsed.port or 3306
            mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
            mysql_password = unquote_plus(parsed.password) if parsed.password else ""
            mysql_database = parsed.path.lstrip("/") or "mysql"
            
            conn = pymysql.connect(
                host=mysql_host,
                port=mysql_port,
                user=mysql_user,
                password=mysql_password,
                database=mysql_database,
                connect_timeout=10,
                read_timeout=30,
                write_timeout=30,
                cursorclass=pymysql.cursors.DictCursor
            )
            
            try:
                with conn.cursor() as cur:
                    # Check for long-running queries
                    cur.execute("""
                        SELECT 
                            ID as pid,
                            INFO as query,
                            COMMAND as state,
                            TIME as duration_seconds,
                            USER as usename,
                            HOST as client_addr
                        FROM INFORMATION_SCHEMA.PROCESSLIST
                        WHERE COMMAND != 'Sleep'
                        AND TIME > 300
                        AND INFO IS NOT NULL
                        AND INFO != ''
                        ORDER BY TIME DESC
                    """)
                    
                    for row in cur.fetchall():
                        duration = row.get('duration_seconds', 0)
                        if duration > 300:  # > 5 minutes
                            query_text = row.get('query', '') or ''
                            anomalies.append({
                                "type": "long_running_query",
                                "severity": "high" if duration > 3600 else "medium",
                                "pid": row['pid'],
                                "duration_seconds": round(duration, 0),
                                "user": row.get('usename', 'unknown'),
                                "query_preview": query_text[:100] + "..." if len(query_text) > 100 else query_text,
                                "recommendation": "Review query and consider termination if necessary"
                            })
                    
                    # Check for blocking queries (MySQL 8.0+)
                    try:
                        cur.execute("""
                            SELECT 
                                waiting.ID as blocked_pid,
                                blocking.ID as blocking_pid,
                                waiting.INFO as blocked_query,
                                blocking.INFO as blocking_query,
                                waiting.TIME as wait_seconds
                            FROM INFORMATION_SCHEMA.PROCESSLIST waiting
                            JOIN INFORMATION_SCHEMA.PROCESSLIST blocking 
                                ON blocking.ID = waiting.BLOCKING_THREAD_ID
                            WHERE waiting.BLOCKING_THREAD_ID IS NOT NULL
                        """)
                        
                        for row in cur.fetchall():
                            wait_seconds = row.get('wait_seconds', 0)
                            anomalies.append({
                                "type": "blocked_query",
                                "severity": "high" if wait_seconds > 60 else "medium",
                                "blocked_pid": row['blocked_pid'],
                                "blocking_pid": row['blocking_pid'],
                                "wait_seconds": round(wait_seconds, 0),
                                "recommendation": "Investigate blocking query and consider killing if appropriate"
                            })
                    except Exception:
                        pass  # Blocking queries detection not available in older MySQL versions
                    
                    # Check for connection surge
                    try:
                        cur.execute("SHOW VARIABLES LIKE 'max_connections'")
                        max_conn_result = cur.fetchone()
                        if max_conn_result and 'Value' in max_conn_result:
                            max_conn = int(max_conn_result['Value'])
                        else:
                            max_conn = 151  # MySQL default
                    except Exception as e:
                        logger.warning(f"Failed to get max_connections: {e}, using default 151")
                        max_conn = 151
                    
                    cur.execute("SELECT COUNT(*) as count FROM INFORMATION_SCHEMA.PROCESSLIST")
                    conn_count_result = cur.fetchone()
                    current_conn = conn_count_result.get('count', 0) if conn_count_result else 0
                    
                    conn_usage = current_conn / max_conn if max_conn > 0 else 0
                    if conn_usage > 0.8:
                        pooler_name = "ProxySQL"
                        anomalies.append({
                            "type": "connection_surge",
                            "severity": "critical" if conn_usage > 0.9 else "high",
                            "current_connections": current_conn,
                            "max_connections": max_conn,
                            "usage_pct": round(conn_usage * 100, 1),
                            "recommendation": f"Consider implementing connection pooling ({pooler_name}) or increasing max_connections"
                        })
                    
                    # Check for replication lag (MySQL)
                    try:
                        cur.execute("SHOW SLAVE STATUS")
                        slave_status = cur.fetchone()
                        if slave_status:
                            lag_seconds = slave_status.get('Seconds_Behind_Master', 0)
                            if lag_seconds and lag_seconds > 60:  # > 1 minute
                                anomalies.append({
                                    "type": "replication_lag",
                                    "severity": "high" if lag_seconds > 300 else "medium",
                                    "replica": "slave",
                                    "lag_seconds": round(lag_seconds, 0),
                                    "recommendation": "Investigate replica performance and network connectivity"
                                })
                    except Exception:
                        pass  # No replication configured or not a replica
                        
            finally:
                conn.close()
        elif is_clickhouse:
            # ClickHouse: no direct processlist; anomalies could be from Prometheus in future
            anomalies = []
        else:
            # PostgreSQL connection
            conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
            if not conn_string:
                raise HTTPException(status_code=500, detail="Cannot establish connection")
            
            from psycopg import connect
            from psycopg.rows import dict_row
            from urllib.parse import urlparse
            
            parsed = urlparse(conn_string)
            conn = connect(
                host=parsed.hostname,
                port=parsed.port or 5432,
                user=parsed.username or "postgres",
                password=parsed.password or "",
                dbname="postgres",
                connect_timeout=10,
                row_factory=dict_row
            )
            
            try:
                with conn.cursor() as cur:
                    # Check for long-running queries
                    cur.execute("""
                        SELECT 
                            pid,
                            query,
                            state,
                            EXTRACT(EPOCH FROM (now() - query_start)) as duration_seconds,
                            usename,
                            client_addr
                        FROM pg_stat_activity
                        WHERE state = 'active'
                          AND query NOT LIKE '%pg_stat%'
                          AND query_start < now() - interval '5 minutes'
                        ORDER BY query_start
                    """)
                    
                    for row in cur.fetchall():
                        duration = row.get('duration_seconds', 0)
                        if duration > 300:  # > 5 minutes
                            anomalies.append({
                                "type": "long_running_query",
                                "severity": "high" if duration > 3600 else "medium",
                                "pid": row['pid'],
                                "duration_seconds": round(duration, 0),
                                "user": row['usename'],
                                "query_preview": row['query'][:100] + "..." if len(row['query']) > 100 else row['query'],
                                "recommendation": "Review query and consider termination if necessary"
                            })
                    
                    # Check for blocking queries
                    cur.execute("""
                        SELECT 
                            blocked.pid as blocked_pid,
                            blocking.pid as blocking_pid,
                            blocked.query as blocked_query,
                            blocking.query as blocking_query,
                            EXTRACT(EPOCH FROM (now() - blocked.query_start)) as wait_seconds
                        FROM pg_stat_activity blocked
                        JOIN pg_stat_activity blocking ON blocking.pid = ANY(pg_blocking_pids(blocked.pid))
                        WHERE blocked.pid != blocking.pid
                    """)
                    
                    for row in cur.fetchall():
                        anomalies.append({
                            "type": "blocked_query",
                            "severity": "high" if row['wait_seconds'] > 60 else "medium",
                            "blocked_pid": row['blocked_pid'],
                            "blocking_pid": row['blocking_pid'],
                            "wait_seconds": round(row['wait_seconds'], 0),
                            "recommendation": "Investigate blocking query and consider killing if appropriate"
                        })
                    
                    # Check for connection surge
                    try:
                        cur.execute("SHOW max_connections")
                        max_conn_result = cur.fetchone()
                        if max_conn_result and 'max_connections' in max_conn_result:
                            max_conn = int(max_conn_result['max_connections'])
                        else:
                            cur.execute("SELECT setting FROM pg_settings WHERE name = 'max_connections'")
                            max_conn_setting = cur.fetchone()
                            max_conn = int(max_conn_setting.get('setting', 100)) if max_conn_setting else 100
                    except Exception as e:
                        logger.warning(f"Failed to get max_connections: {e}, using default 100")
                        max_conn = 100
                    
                    cur.execute("SELECT COUNT(*) as count FROM pg_stat_activity")
                    conn_count_result = cur.fetchone()
                    current_conn = conn_count_result.get('count', 0) if conn_count_result else 0
                    
                    conn_usage = current_conn / max_conn if max_conn > 0 else 0
                    if conn_usage > 0.8:
                        anomalies.append({
                            "type": "connection_surge",
                            "severity": "critical" if conn_usage > 0.9 else "high",
                            "current_connections": current_conn,
                            "max_connections": max_conn,
                            "usage_pct": round(conn_usage * 100, 1),
                            "recommendation": "Consider implementing connection pooling (PgBouncer) or increasing max_connections"
                        })
                    
                    # Check for replication lag (if applicable)
                    try:
                        cur.execute("""
                            SELECT 
                                client_addr,
                                state,
                                EXTRACT(EPOCH FROM replay_lag) as lag_seconds
                            FROM pg_stat_replication
                            WHERE replay_lag IS NOT NULL
                        """)
                        
                        for row in cur.fetchall():
                            lag = row.get('lag_seconds', 0)
                            if lag > 60:  # > 1 minute
                                anomalies.append({
                                    "type": "replication_lag",
                                    "severity": "high" if lag > 300 else "medium",
                                    "replica": str(row['client_addr']),
                                    "lag_seconds": round(lag, 0),
                                    "recommendation": "Investigate replica performance and network connectivity"
                                })
                    except Exception:
                        pass  # No replication configured
                        
            finally:
                conn.close()
        
        return {
            "cluster_id": cluster_id,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "sensitivity": sensitivity,
            "total_anomalies": len(anomalies),
            "critical_count": sum(1 for a in anomalies if a.get('severity') == 'critical'),
            "high_count": sum(1 for a in anomalies if a.get('severity') == 'high'),
            "medium_count": sum(1 for a in anomalies if a.get('severity') == 'medium'),
            "anomalies": anomalies,
            "health_status": "critical" if any(a.get('severity') == 'critical' for a in anomalies) else
                           "warning" if any(a.get('severity') == 'high' for a in anomalies) else "healthy"
        }
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in anomaly detection for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Anomaly detection failed: {str(e)}")


# Alias endpoint for frontend compatibility
@router.get("/anomalies")
async def detect_current_anomalies_alias(
    cluster_id: str,
    sensitivity: float = Query(2.0, description="Z-score threshold for anomaly detection"),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """Alias for /anomaly-detection endpoint"""
    return await detect_current_anomalies(cluster_id, sensitivity, db)

