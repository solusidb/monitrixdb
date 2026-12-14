"""
Automated Performance Tuning Router
Provides parameter recommendations and A/B testing capabilities
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging
import re

from ..database import SessionLocal
from ..models import Cluster, Node, Job
from ..services.connection_manager import get_cluster_connection_string, open_postgres
import uuid

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/tuning", tags=["performance-tuning"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class ParameterRecommendation(BaseModel):
    parameter: str
    current_value: str
    recommended_value: str
    reason: str
    impact: str  # "high", "medium", "low"
    requires_restart: bool
    category: str  # "memory", "connection", "query", "replication", etc.


class TuningRecommendationsResponse(BaseModel):
    cluster_id: str
    recommendations: List[ParameterRecommendation]
    workload_analysis: Dict[str, Any]
    timestamp: str


class TuningTestRequest(BaseModel):
    parameter: str
    test_value: str
    duration_minutes: int = 60
    rollback_on_degradation: bool = True


class TuningTestResponse(BaseModel):
    test_id: str
    status: str
    parameter: str
    test_value: str
    baseline_metrics: Dict[str, Any]
    message: str


async def _mysql_tuning_recommendations(
    cluster: Cluster,
    primary_node: Node,
    db: Session,
) -> TuningRecommendationsResponse:
    """Recommend MySQL/MariaDB/Percona knobs from SHOW VARIABLES + status."""
    import asyncio
    import pymysql
    from urllib.parse import urlparse, unquote_plus

    def _collect() -> TuningRecommendationsResponse:
        conn_string = get_cluster_connection_string(
            cluster, primary_node, "mysql", None, use_monitoring_user=True
        ) or get_cluster_connection_string(
            cluster, primary_node, "mysql", None, use_management_user=True
        )
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish MySQL connection (missing credentials)")

        parsed = urlparse(conn_string.replace("mysql+pymysql://", "mysql://"))
        host = primary_node.ip or parsed.hostname
        port = parsed.port or 3306
        user = unquote_plus(parsed.username) if parsed.username else "monitoring"
        password = unquote_plus(parsed.password) if parsed.password else ""
        conn = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database="mysql",
            connect_timeout=8,
            read_timeout=20,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SHOW VARIABLES WHERE Variable_name IN ("
                    "'innodb_buffer_pool_size','max_connections','slow_query_log',"
                    "'long_query_time','innodb_log_file_size','innodb_flush_log_at_trx_commit',"
                    "'tmp_table_size','max_heap_table_size','table_open_cache',"
                    "'thread_cache_size','innodb_io_capacity','innodb_io_capacity_max',"
                    "'sync_binlog','version')"
                )
                variables = {r["Variable_name"]: r["Value"] for r in cur.fetchall()}
                cur.execute(
                    "SHOW GLOBAL STATUS WHERE Variable_name IN ("
                    "'Threads_connected','Threads_running','Max_used_connections',"
                    "'Slow_queries','Created_tmp_disk_tables','Created_tmp_tables',"
                    "'Innodb_buffer_pool_reads','Innodb_buffer_pool_read_requests',"
                    "'Uptime')"
                )
                status = {r["Variable_name"]: r["Value"] for r in cur.fetchall()}
        finally:
            conn.close()

        def _as_int(v: Any, default: int = 0) -> int:
            try:
                return int(float(str(v).replace("G", "").replace("M", "").replace("K", "") or default))
            except (TypeError, ValueError):
                return default

        def _parse_size_bytes(v: str) -> int:
            s = str(v or "0").strip().upper()
            try:
                if s.endswith("G"):
                    return int(float(s[:-1]) * 1024**3)
                if s.endswith("M"):
                    return int(float(s[:-1]) * 1024**2)
                if s.endswith("K"):
                    return int(float(s[:-1]) * 1024)
                return int(float(s))
            except (TypeError, ValueError):
                return 0

        recommendations: List[ParameterRecommendation] = []
        buf_bytes = _parse_size_bytes(variables.get("innodb_buffer_pool_size", "0"))
        read_req = _as_int(status.get("Innodb_buffer_pool_read_requests"))
        reads = _as_int(status.get("Innodb_buffer_pool_reads"))
        hit_ratio = ((1 - (reads / read_req)) * 100) if read_req > 0 else None
        max_conn = _as_int(variables.get("max_connections"), 151)
        max_used = _as_int(status.get("Max_used_connections"))
        threads_conn = _as_int(status.get("Threads_connected"))
        slow_on = str(variables.get("slow_query_log", "OFF")).upper() in ("ON", "1")
        long_qt = float(variables.get("long_query_time") or 10)
        tmp_disk = _as_int(status.get("Created_tmp_disk_tables"))
        tmp_all = _as_int(status.get("Created_tmp_tables"))

        if hit_ratio is not None and hit_ratio < 99.0 and buf_bytes > 0:
            rec_bytes = int(buf_bytes * 1.5)
            recommendations.append(
                ParameterRecommendation(
                    parameter="innodb_buffer_pool_size",
                    current_value=str(variables.get("innodb_buffer_pool_size")),
                    recommended_value=str(rec_bytes),
                    reason=f"InnoDB buffer pool hit ratio is {hit_ratio:.2f}% (target ≥99%). Increasing pool size reduces disk reads.",
                    impact="high",
                    requires_restart=False,
                    category="memory",
                )
            )
        elif buf_bytes > 0 and buf_bytes < 256 * 1024 * 1024:
            recommendations.append(
                ParameterRecommendation(
                    parameter="innodb_buffer_pool_size",
                    current_value=str(variables.get("innodb_buffer_pool_size")),
                    recommended_value=str(512 * 1024 * 1024),
                    reason="Buffer pool is under 256MB — usually too small for production workloads.",
                    impact="high",
                    requires_restart=False,
                    category="memory",
                )
            )

        if max_used >= max_conn * 0.8 or threads_conn >= max_conn * 0.8:
            recommendations.append(
                ParameterRecommendation(
                    parameter="max_connections",
                    current_value=str(max_conn),
                    recommended_value=str(int(max_conn * 1.25)),
                    reason=f"Peak connections ({max_used}) are near max_connections ({max_conn}). Raise limit or add pooling.",
                    impact="high",
                    requires_restart=False,
                    category="connection",
                )
            )

        if not slow_on:
            recommendations.append(
                ParameterRecommendation(
                    parameter="slow_query_log",
                    current_value=str(variables.get("slow_query_log")),
                    recommended_value="ON",
                    reason="Slow query log is disabled — enable it to feed Query Monitor / advisors.",
                    impact="medium",
                    requires_restart=False,
                    category="query",
                )
            )
        if long_qt > 2.0:
            recommendations.append(
                ParameterRecommendation(
                    parameter="long_query_time",
                    current_value=str(long_qt),
                    recommended_value="1",
                    reason=f"long_query_time={long_qt}s is high; 1s captures more actionable slow queries.",
                    impact="medium",
                    requires_restart=False,
                    category="query",
                )
            )

        if tmp_all > 0 and (tmp_disk / tmp_all) > 0.25:
            recommendations.append(
                ParameterRecommendation(
                    parameter="tmp_table_size",
                    current_value=str(variables.get("tmp_table_size")),
                    recommended_value=str(max(_parse_size_bytes(variables.get("tmp_table_size", "0")), 64 * 1024 * 1024)),
                    reason=f"{(tmp_disk / tmp_all) * 100:.0f}% of temp tables spilled to disk. Raise tmp_table_size and max_heap_table_size together.",
                    impact="medium",
                    requires_restart=False,
                    category="memory",
                )
            )
            recommendations.append(
                ParameterRecommendation(
                    parameter="max_heap_table_size",
                    current_value=str(variables.get("max_heap_table_size")),
                    recommended_value=str(max(_parse_size_bytes(variables.get("max_heap_table_size", "0")), 64 * 1024 * 1024)),
                    reason="Keep max_heap_table_size aligned with tmp_table_size so MEMORY temp tables are not capped early.",
                    impact="medium",
                    requires_restart=False,
                    category="memory",
                )
            )

        flush = str(variables.get("innodb_flush_log_at_trx_commit", "1"))
        if flush == "0":
            recommendations.append(
                ParameterRecommendation(
                    parameter="innodb_flush_log_at_trx_commit",
                    current_value=flush,
                    recommended_value="1",
                    reason="Value 0 risks losing up to 1s of transactions on crash. Prefer 1 for durability (or 2 for a controlled trade-off).",
                    impact="high",
                    requires_restart=False,
                    category="durability",
                )
            )

        if not recommendations:
            recommendations.append(
                ParameterRecommendation(
                    parameter="innodb_buffer_pool_size",
                    current_value=str(variables.get("innodb_buffer_pool_size", "n/a")),
                    recommended_value=str(variables.get("innodb_buffer_pool_size", "n/a")),
                    reason="No urgent changes detected from current variables/status. Monitor slow queries and connection peaks.",
                    impact="low",
                    requires_restart=False,
                    category="info",
                )
            )

        workload = {
            "threads_connected": threads_conn,
            "threads_running": _as_int(status.get("Threads_running")),
            "max_used_connections": max_used,
            "max_connections": max_conn,
            "buffer_pool_hit_ratio": round(hit_ratio, 2) if hit_ratio is not None else None,
            "slow_queries": _as_int(status.get("Slow_queries")),
            "tmp_disk_ratio": round((tmp_disk / tmp_all), 3) if tmp_all else 0,
            "version": variables.get("version"),
            "engine": cluster.engine,
        }
        return TuningRecommendationsResponse(
            cluster_id=str(cluster.id),
            recommendations=recommendations,
            workload_analysis=workload,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    return await asyncio.to_thread(_collect)


@router.get("/live-recommendations", response_model=TuningRecommendationsResponse)
async def get_tuning_recommendations(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> TuningRecommendationsResponse:
    """Live workload-based recommendations (Postgres pg_settings / MySQL SHOW VARIABLES).

    Note: `/clusters/{id}/tuning/recommendations` is reserved for the AutoTune static
    catalog on the clusters router — use this path for the Smart Tuning panel.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    from ..services.engine_support import is_mysql_family, is_postgres_family

    is_postgres = is_postgres_family(cluster.engine)
    is_mysql = is_mysql_family(cluster.engine)

    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Performance tuning only available for PostgreSQL and MySQL clusters")

    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        if not primary_node and is_mysql:
            # Galera: any data node works for SHOW VARIABLES
            _skip = {"haproxy", "load_balancer", "proxysql", "pgbouncer", "pooler", "sentinel"}
            primary_node = next(
                (
                    n
                    for n in (cluster.nodes or [])
                    if (n.role or "").lower() not in _skip
                ),
                None,
            )

        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")

        if is_mysql:
            return await _mysql_tuning_recommendations(cluster, primary_node, db)

        conn_string = get_cluster_connection_string(cluster, primary_node, "postgres", db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")

        from urllib.parse import urlparse

        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            recommendations: List[ParameterRecommendation] = []
            workload_analysis: Dict[str, Any] = {
                'total_connections': 0,
                'active_connections': 0,
                'idle_connections': 0,
                'database_size_bytes': 0
            }
            
            with conn.cursor() as cur:
                # Get current configuration
                cur.execute("""
                    SELECT name, setting, unit, context
                    FROM pg_settings
                    WHERE name IN (
                        'shared_buffers', 'work_mem', 'maintenance_work_mem',
                        'effective_cache_size', 'max_connections', 'checkpoint_completion_target',
                        'wal_buffers', 'default_statistics_target', 'random_page_cost',
                        'effective_io_concurrency', 'max_worker_processes', 'max_parallel_workers'
                    )
                    ORDER BY name
                """)
                settings = {row['name']: row for row in cur.fetchall()}
                
                # Get system memory (if available)
                cur.execute("SHOW shared_buffers")
                shared_buffers_raw = cur.fetchone()['shared_buffers']
                
                # Get workload metrics
                cur.execute("""
                    SELECT 
                        COUNT(*) as total_connections,
                        COUNT(*) FILTER (WHERE state = 'active') as active_connections,
                        COUNT(*) FILTER (WHERE state = 'idle') as idle_connections
                    FROM pg_stat_activity
                    WHERE datname IS NOT NULL
                """)
                conn_stats = cur.fetchone()
                workload_analysis['total_connections'] = conn_stats.get('total_connections', 0)
                workload_analysis['active_connections'] = conn_stats.get('active_connections', 0)
                workload_analysis['idle_connections'] = conn_stats.get('idle_connections', 0)
                
                # Get database size
                cur.execute("""
                    SELECT pg_database_size('postgres') as db_size
                """)
                db_size = cur.fetchone().get('db_size', 0)
                workload_analysis['database_size_bytes'] = db_size
                
                # Analyze and recommend
                # 1. shared_buffers recommendation
                if 'shared_buffers' in settings:
                    current = settings['shared_buffers']
                    current_value = current['setting']
                    # Recommend 25% of RAM (simplified)
                    # In production, would query actual RAM
                    if 'MB' in current_value or 'GB' in current_value:
                        # Parse current value
                        num_val = float(re.sub(r'[^0-9.]', '', current_value))
                        if 'GB' in current_value:
                            num_val = num_val * 1024
                        # Recommend increase if < 1GB
                        if num_val < 1024:
                            recommendations.append(ParameterRecommendation(
                                parameter='shared_buffers',
                                current_value=current_value,
                                recommended_value='1GB',
                                reason='Current shared_buffers is low. Increasing can improve cache hit ratio.',
                                impact='high',
                                requires_restart=True,
                                category='memory'
                            ))
                
                # 2. work_mem recommendation
                if 'work_mem' in settings:
                    current = settings['work_mem']
                    current_value = current['setting']
                    # Recommend based on active connections
                    active_conns = workload_analysis.get('active_connections', 10)
                    if active_conns > 0:
                        # work_mem * max_connections should be reasonable
                        max_conns = int(settings.get('max_connections', {}).get('setting', '100'))
                        current_work_mem = float(re.sub(r'[^0-9.]', '', current_value))
                        if 'MB' in current_value:
                            current_work_mem = current_work_mem
                        elif 'kB' in current_value:
                            current_work_mem = current_work_mem / 1024
                        
                        total_work_mem = current_work_mem * max_conns
                        if total_work_mem < 2048:  # Less than 2GB total
                            recommended = max(4, int(2048 / max_conns))
                            recommendations.append(ParameterRecommendation(
                                parameter='work_mem',
                                current_value=current_value,
                                recommended_value=f'{recommended}MB',
                                reason=f'Total work_mem ({total_work_mem:.0f}MB) is low. Increasing can improve sort/hash operations.',
                                impact='medium',
                                requires_restart=False,
                                category='memory'
                            ))
                
                # 3. max_connections recommendation
                if 'max_connections' in settings:
                    current = settings['max_connections']
                    current_value = current['setting']
                    max_conns = int(current_value)
                    total_conns = workload_analysis.get('total_connections', 0)
                    
                    if total_conns > max_conns * 0.8:
                        recommendations.append(ParameterRecommendation(
                            parameter='max_connections',
                            current_value=current_value,
                            recommended_value=str(int(max_conns * 1.5)),
                            reason=f'Connection usage ({total_conns}/{max_conns}) is high. Consider increasing to avoid connection exhaustion.',
                            impact='high',
                            requires_restart=True,
                            category='connection'
                        ))
                
                # 4. effective_cache_size recommendation
                if 'effective_cache_size' in settings:
                    current = settings['effective_cache_size']
                    current_value = current['setting']
                    # Should be ~50-75% of total RAM
                    # Simplified recommendation
                    if 'GB' in current_value:
                        num_val = float(re.sub(r'[^0-9.]', '', current_value))
                        if num_val < 4:
                            recommendations.append(ParameterRecommendation(
                                parameter='effective_cache_size',
                                current_value=current_value,
                                recommended_value='8GB',
                                reason='effective_cache_size helps query planner make better decisions. Increase based on available RAM.',
                                impact='medium',
                                requires_restart=False,
                                category='query'
                            ))
            
            # Ensure recommendations is always a list
            if not isinstance(recommendations, list):
                recommendations = []
            
            # Ensure workload_analysis has all required fields
            if not isinstance(workload_analysis, dict):
                workload_analysis = {}
            
            workload_analysis.setdefault('total_connections', 0)
            workload_analysis.setdefault('active_connections', 0)
            workload_analysis.setdefault('idle_connections', 0)
            workload_analysis.setdefault('database_size_bytes', 0)
            
            return TuningRecommendationsResponse(
                cluster_id=cluster_id,
                recommendations=recommendations,
                workload_analysis=workload_analysis,
                timestamp=datetime.now(timezone.utc).isoformat()
            )
            
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting tuning recommendations for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get tuning recommendations: {str(e)}")


@router.post("/test", response_model=TuningTestResponse)
async def create_tuning_test(
    cluster_id: str,
    request: TuningTestRequest,
    db: Session = Depends(get_db)
) -> TuningTestResponse:
    """
    Create an A/B test for a parameter change.
    This will apply the test value, monitor performance, and optionally rollback if degradation is detected.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres") or engine_lower in ("timescaledb", "pgedge")
    is_mysql = engine_lower in ("mysql", "mariadb", "percona")
    
    if not is_postgres and not is_mysql:
        raise HTTPException(status_code=400, detail="Performance tuning tests only available for PostgreSQL and MySQL clusters")
    
    try:
        # Create a test job
        test_id = str(uuid.uuid4())
        
        # Get baseline metrics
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
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=5)
        
        try:
            baseline_metrics = {}
            with conn.cursor() as cur:
                # Get current parameter value
                cur.execute(f"SHOW {request.parameter}")
                current_value = cur.fetchone()[request.parameter]
                baseline_metrics['current_value'] = current_value
                
                # Get current performance metrics
                cur.execute("""
                    SELECT 
                        COUNT(*) as active_queries,
                        AVG(EXTRACT(EPOCH FROM (NOW() - query_start))) as avg_query_duration
                    FROM pg_stat_activity
                    WHERE state = 'active' AND query_start IS NOT NULL
                """)
                perf = cur.fetchone()
                baseline_metrics['active_queries'] = perf.get('active_queries', 0)
                baseline_metrics['avg_query_duration'] = perf.get('avg_query_duration', 0)
            
            # Create job for the test
            job = Job(
                id=test_id,
                type="performance_tuning_test",
                cluster_id=cluster.id,
                payload={
                    "parameter": request.parameter,
                    "test_value": request.test_value,
                    "baseline_metrics": baseline_metrics,
                    "duration_minutes": request.duration_minutes,
                    "rollback_on_degradation": request.rollback_on_degradation
                },
                status="queued",
                started_at=None,
                completed_at=None,
                logs_uri=None,
                error_message=None,
            )
            db.add(job)
            db.commit()
            
            # Note: In production, this would enqueue a Celery task to:
            # 1. Apply the parameter change
            # 2. Monitor performance metrics
            # 3. Compare with baseline
            # 4. Rollback if degradation detected
            # 5. Report results
            
            return TuningTestResponse(
                test_id=test_id,
                status="queued",
                parameter=request.parameter,
                test_value=request.test_value,
                baseline_metrics=baseline_metrics,
                message="Tuning test queued. Results will be available after test duration."
            )
            
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating tuning test for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to create tuning test: {str(e)}")


@router.get("/test/{test_id}")
async def get_tuning_test_status(
    cluster_id: str,
    test_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get status and results of a tuning test.
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    job = db.query(Job).filter(Job.id == test_id, Job.cluster_id == cluster_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Test not found")
    
    return {
        "test_id": test_id,
        "status": job.status,
        "payload": job.payload,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "error_message": job.error_message
    }

