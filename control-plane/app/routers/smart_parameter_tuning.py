"""
Smart Parameter Tuning Router
AI-powered PostgreSQL parameter recommendations with hardware detection and workload classification
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from pydantic import BaseModel
from typing import Dict, List, Optional, Any, Tuple
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import asyncio
import logging
import re
import math

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string, open_postgres

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/smart-tuning", tags=["smart-parameter-tuning"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================================
# Pydantic Models
# ============================================================================

class HardwareProfile(BaseModel):
    """Detected hardware profile"""
    total_ram_bytes: int
    total_ram_gb: float
    cpu_cores: int
    disk_type: str  # "ssd", "hdd", "nvme", "unknown"
    os_type: str
    pg_version: str
    detected_at: str


class WorkloadProfile(BaseModel):
    """Workload classification"""
    workload_type: str  # "oltp", "olap", "mixed", "web"
    read_write_ratio: float  # 0-1, where 1 = all reads
    connection_pattern: str  # "steady", "bursty", "growing"
    avg_query_complexity: str  # "simple", "moderate", "complex"
    concurrent_users_estimate: int
    peak_connections: int
    avg_query_time_ms: float
    transaction_rate_per_sec: float
    confidence: float  # 0-1


class ParameterCategory(BaseModel):
    """Category of PostgreSQL parameters"""
    name: str  # "memory", "query", "connection", "wal", "checkpoint", "parallel", "autovacuum"
    description: str
    parameters: List["SmartParameterRecommendation"]


class SmartParameterRecommendation(BaseModel):
    """Enhanced parameter recommendation"""
    parameter: str
    current_value: str
    recommended_value: str
    optimal_range: Dict[str, str]  # {"min": "", "max": ""}
    reason: str
    impact: str  # "critical", "high", "medium", "low"
    category: str
    requires_restart: bool
    risk_level: str  # "safe", "moderate", "careful"
    workload_sensitivity: str  # "oltp", "olap", "both"
    estimated_improvement: str
    apply_order: int  # Order to apply changes
    pending_value: Optional[str] = None
    pending_reboot: bool = False
    already_applied: bool = False
    cloud_note: Optional[str] = None
    aurora_limited: bool = False


class TuningPlan(BaseModel):
    """Complete tuning plan"""
    cluster_id: str
    database: str
    created_at: str
    hardware_profile: HardwareProfile
    workload_profile: WorkloadProfile
    current_score: float  # 0-100
    projected_score: float
    categories: List[ParameterCategory]
    all_recommendations: List[SmartParameterRecommendation]
    apply_script: str
    rollback_script: str


class ApplyParameterRequest(BaseModel):
    """Request model for applying a parameter change"""
    parameter: str
    value: str


# ============================================================================
# Helper Functions
# ============================================================================

def _parse_memory_setting(value: str) -> int:
    """Parse PostgreSQL memory setting to bytes"""
    value = str(value).strip().upper()
    
    # Handle numeric values (assumed to be in 8kB blocks for some settings)
    if value.isdigit():
        return int(value) * 8192  # Default block size
    
    multipliers = {
        'B': 1,
        'KB': 1024,
        'MB': 1024 * 1024,
        'GB': 1024 * 1024 * 1024,
        'TB': 1024 * 1024 * 1024 * 1024,
    }
    
    for suffix, mult in multipliers.items():
        if value.endswith(suffix):
            try:
                num = float(value[:-len(suffix)])
                return int(num * mult)
            except ValueError:
                pass
    
    # Try without suffix
    try:
        return int(float(value))
    except ValueError:
        return 0


def _format_memory(bytes_val: int) -> str:
    """Format bytes to human readable"""
    if bytes_val >= 1024 * 1024 * 1024:
        return f"{bytes_val // (1024 * 1024 * 1024)}GB"
    elif bytes_val >= 1024 * 1024:
        return f"{bytes_val // (1024 * 1024)}MB"
    elif bytes_val >= 1024:
        return f"{bytes_val // 1024}KB"
    return f"{bytes_val}B"


def _format_pg_setting(name: str, setting: str, unit: Optional[str] = None) -> str:
    """Format a pg_settings row using its unit column. Bare digits are not 8kB blocks for every GUC."""
    from app.services.cloud_operations import format_parameter_display

    return format_parameter_display(name, setting, unit)


def _settings_match(name: str, left: Optional[str], right: Optional[str]) -> bool:
    """True when two displayed settings are the same value for this parameter."""
    if left is None or right is None:
        return False
    a = str(left).strip().upper().replace(" ", "")
    b = str(right).strip().upper().replace(" ", "")
    if not a or not b or a in ("UNKNOWN", "DEFAULT") or b in ("UNKNOWN", "DEFAULT"):
        return False
    if a == b:
        return True
    try:
        left_bytes = _parse_memory_setting(str(left))
        right_bytes = _parse_memory_setting(str(right))
        if left_bytes > 0 and right_bytes > 0:
            return abs(left_bytes - right_bytes) <= max(right_bytes * 0.05, 1024)
    except Exception:
        pass
    try:
        return abs(float(a) - float(b)) < 1e-6
    except ValueError:
        return False


def _detect_disk_type(cur) -> str:
    """Detect disk type based on I/O characteristics"""
    try:
        # Check random_page_cost setting as a hint
        cur.execute("SHOW random_page_cost")
        rpc = float(cur.fetchone()['random_page_cost'])
        
        if rpc <= 1.5:
            return "nvme"
        elif rpc <= 2.0:
            return "ssd"
        else:
            return "hdd"
    except:
        return "unknown"


def _classify_workload(stats: Dict[str, Any]) -> WorkloadProfile:
    """Classify workload based on database statistics"""
    
    # Calculate read/write ratio
    commits = stats.get('xact_commit', 0)
    rollbacks = stats.get('xact_rollback', 0)
    total_xact = commits + rollbacks
    
    tup_returned = stats.get('tup_returned', 0)
    tup_fetched = stats.get('tup_fetched', 0)
    tup_inserted = stats.get('tup_inserted', 0)
    tup_updated = stats.get('tup_updated', 0)
    tup_deleted = stats.get('tup_deleted', 0)
    
    total_reads = tup_returned + tup_fetched
    total_writes = tup_inserted + tup_updated + tup_deleted
    
    if total_reads + total_writes > 0:
        read_ratio = total_reads / (total_reads + total_writes)
    else:
        read_ratio = 0.5
    
    # Determine workload type
    avg_query_time = stats.get('avg_query_time_ms', 0)
    active_conns = stats.get('active_connections', 0)
    total_conns = stats.get('total_connections', 0)
    
    if read_ratio > 0.95:
        workload_type = "olap"
        complexity = "complex"
    elif read_ratio < 0.5:
        workload_type = "oltp"
        complexity = "simple"
    elif avg_query_time > 100:
        workload_type = "olap"
        complexity = "complex"
    else:
        workload_type = "mixed"
        complexity = "moderate"
    
    # Connection pattern
    if total_conns > 0:
        active_ratio = active_conns / total_conns
        if active_ratio > 0.8:
            conn_pattern = "bursty"
        elif active_ratio < 0.2:
            conn_pattern = "steady"
        else:
            conn_pattern = "growing"
    else:
        conn_pattern = "steady"
    
    # Transaction rate
    tps = stats.get('tps', 0)
    
    return WorkloadProfile(
        workload_type=workload_type,
        read_write_ratio=round(read_ratio, 3),
        connection_pattern=conn_pattern,
        avg_query_complexity=complexity,
        concurrent_users_estimate=active_conns,
        peak_connections=total_conns,
        avg_query_time_ms=avg_query_time,
        transaction_rate_per_sec=tps,
        confidence=0.8 if total_xact > 1000 else 0.5
    )


def _calculate_recommendations(
    hardware: HardwareProfile,
    workload: WorkloadProfile,
    current_settings: Dict[str, str]
) -> List[SmartParameterRecommendation]:
    """Calculate optimal parameter recommendations"""
    
    recommendations = []
    ram_bytes = hardware.total_ram_bytes
    ram_gb = hardware.total_ram_gb
    cpu_cores = hardware.cpu_cores
    is_ssd = hardware.disk_type in ("ssd", "nvme")
    
    # ========== MEMORY PARAMETERS ==========
    
    # 1. shared_buffers: 25% of RAM, max 8GB for most workloads
    current_sb = _parse_memory_setting(current_settings.get('shared_buffers', '128MB'))
    optimal_sb = min(int(ram_bytes * 0.25), 8 * 1024 * 1024 * 1024)
    
    if workload.workload_type == "olap":
        optimal_sb = min(int(ram_bytes * 0.4), 16 * 1024 * 1024 * 1024)
    
    if abs(current_sb - optimal_sb) > optimal_sb * 0.2:  # >20% difference
        recommendations.append(SmartParameterRecommendation(
            parameter="shared_buffers",
            current_value=current_settings.get('shared_buffers', 'unknown'),
            recommended_value=_format_memory(optimal_sb),
            optimal_range={"min": _format_memory(int(ram_bytes * 0.15)), "max": _format_memory(int(ram_bytes * 0.4))},
            reason=f"Optimal for {ram_gb:.1f}GB RAM. Current setting is {'too low' if current_sb < optimal_sb else 'too high'}.",
            impact="critical",
            category="memory",
            requires_restart=True,
            risk_level="safe",
            workload_sensitivity="both",
            estimated_improvement="15-30% improvement in cache hit ratio",
            apply_order=1
        ))
    
    # 2. effective_cache_size: 50-75% of RAM
    current_ecs = _parse_memory_setting(current_settings.get('effective_cache_size', '4GB'))
    optimal_ecs = int(ram_bytes * 0.75)
    
    if abs(current_ecs - optimal_ecs) > optimal_ecs * 0.3:
        recommendations.append(SmartParameterRecommendation(
            parameter="effective_cache_size",
            current_value=current_settings.get('effective_cache_size', 'unknown'),
            recommended_value=_format_memory(optimal_ecs),
            optimal_range={"min": _format_memory(int(ram_bytes * 0.5)), "max": _format_memory(int(ram_bytes * 0.8))},
            reason="Helps query planner estimate available cache. Should reflect total system cache.",
            impact="medium",
            category="query",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="both",
            estimated_improvement="Better query plans, especially for large table scans",
            apply_order=2
        ))
    
    # 3. work_mem: Based on RAM and max_connections
    max_conns = int(current_settings.get('max_connections', '100'))
    current_wm_str = current_settings.get('work_mem', '4MB')
    current_wm = _parse_memory_setting(current_wm_str)
    
    # work_mem * max_connections * 2-4 operations should be < 25% of RAM
    available_for_work = int(ram_bytes * 0.25)
    optimal_wm = max(4 * 1024 * 1024, available_for_work // (max_conns * 3))
    
    if workload.workload_type == "olap":
        optimal_wm = min(optimal_wm * 4, 256 * 1024 * 1024)  # Up to 256MB for OLAP
    else:
        optimal_wm = min(optimal_wm, 64 * 1024 * 1024)  # Max 64MB for OLTP
    
    # Compare: use same logic as other parameters (20% difference threshold)
    # But also check if formatted strings match exactly (handles cases like "16MB" vs "16 MB")
    optimal_wm_formatted = _format_memory(optimal_wm)
    current_wm_formatted = _format_memory(current_wm)
    
    # Check if values are close enough (within 20% like shared_buffers)
    diff_pct = abs(current_wm - optimal_wm) / max(optimal_wm, 1) * 100
    values_close = diff_pct < 20
    
    # Also check if formatted strings match (handles rounding differences)
    values_match_exact = current_wm_formatted.upper().replace(' ', '') == optimal_wm_formatted.upper().replace(' ', '')
    
    # Only skip recommendation if values are close AND formatted strings match
    # This ensures we don't miss recommendations for parameters that need tuning
    should_recommend = not (values_close and values_match_exact)
    
    logger.debug(f"work_mem comparison: current={current_wm_str} ({current_wm_formatted}, {current_wm} bytes) vs optimal={optimal_wm_formatted} ({optimal_wm} bytes), diff={diff_pct:.1f}%, close={values_close}, exact={values_match_exact}, recommend={should_recommend}")
    
    if should_recommend:
        recommendations.append(SmartParameterRecommendation(
            parameter="work_mem",
            current_value=current_settings.get('work_mem', 'unknown'),
            recommended_value=_format_memory(optimal_wm),
            optimal_range={"min": "4MB", "max": _format_memory(int(ram_bytes * 0.1))},
            reason=f"Optimized for {max_conns} connections and {workload.workload_type.upper()} workload.",
            impact="high",
            category="memory",
            requires_restart=False,
            risk_level="moderate",
            workload_sensitivity=workload.workload_type,
            estimated_improvement="20-50% improvement in sort and hash operations",
            apply_order=3
        ))
    
    # 4. maintenance_work_mem
    current_mwm = _parse_memory_setting(current_settings.get('maintenance_work_mem', '64MB'))
    optimal_mwm = min(int(ram_bytes * 0.05), 2 * 1024 * 1024 * 1024)  # Max 2GB
    
    if current_mwm < optimal_mwm * 0.5:
        recommendations.append(SmartParameterRecommendation(
            parameter="maintenance_work_mem",
            current_value=current_settings.get('maintenance_work_mem', 'unknown'),
            recommended_value=_format_memory(optimal_mwm),
            optimal_range={"min": "64MB", "max": "2GB"},
            reason="Speeds up VACUUM, CREATE INDEX, and other maintenance operations.",
            impact="medium",
            category="memory",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="both",
            estimated_improvement="30-50% faster maintenance operations",
            apply_order=4
        ))
    
    # ========== CONNECTION PARAMETERS ==========
    
    # 5. max_connections
    current_mc = int(current_settings.get('max_connections', '100'))
    
    # Estimate based on workload and RAM
    if workload.workload_type == "web":
        optimal_mc = min(max(200, workload.peak_connections * 2), 500)
    elif workload.workload_type == "olap":
        optimal_mc = min(50, max(20, cpu_cores * 2))
    else:
        optimal_mc = min(max(100, workload.peak_connections * 1.5), 300)
    
    optimal_mc = int(optimal_mc)
    
    if current_mc < optimal_mc * 0.7 or current_mc > optimal_mc * 2:
        recommendations.append(SmartParameterRecommendation(
            parameter="max_connections",
            current_value=str(current_mc),
            recommended_value=str(optimal_mc),
            optimal_range={"min": str(max(20, optimal_mc // 2)), "max": str(min(500, optimal_mc * 2))},
            reason=f"Based on {workload.workload_type.upper()} workload with {workload.peak_connections} peak connections.",
            impact="high",
            category="connection",
            requires_restart=True,
            risk_level="safe" if optimal_mc < 300 else "moderate",
            workload_sensitivity=workload.workload_type,
            estimated_improvement="Prevents connection exhaustion or over-provisioning",
            apply_order=5
        ))
    
    # ========== DISK/WAL PARAMETERS ==========
    
    # 6. random_page_cost
    current_rpc = float(current_settings.get('random_page_cost', '4.0'))
    optimal_rpc = 1.1 if is_ssd else 4.0
    
    if abs(current_rpc - optimal_rpc) > 0.5:
        recommendations.append(SmartParameterRecommendation(
            parameter="random_page_cost",
            current_value=str(current_rpc),
            recommended_value=str(optimal_rpc),
            optimal_range={"min": "1.0", "max": "4.0"},
            reason=f"Optimized for {hardware.disk_type.upper()}. Helps planner prefer index scans appropriately.",
            impact="high",
            category="query",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="both",
            estimated_improvement="Better query plans for indexed lookups",
            apply_order=6
        ))
    
    # 7. effective_io_concurrency
    current_eic = int(current_settings.get('effective_io_concurrency', '1'))
    optimal_eic = 200 if hardware.disk_type == "nvme" else (100 if is_ssd else 2)
    
    if current_eic != optimal_eic:
        recommendations.append(SmartParameterRecommendation(
            parameter="effective_io_concurrency",
            current_value=str(current_eic),
            recommended_value=str(optimal_eic),
            optimal_range={"min": "1", "max": "1000"},
            reason=f"Optimized for {hardware.disk_type.upper()}. Enables parallel I/O operations.",
            impact="medium",
            category="query",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="both",
            estimated_improvement="10-30% improvement in parallel scans",
            apply_order=7
        ))
    
    # ========== CHECKPOINT PARAMETERS ==========
    
    # 8. checkpoint_completion_target
    current_cct = float(current_settings.get('checkpoint_completion_target', '0.5'))
    optimal_cct = 0.9
    
    if current_cct < 0.8:
        recommendations.append(SmartParameterRecommendation(
            parameter="checkpoint_completion_target",
            current_value=str(current_cct),
            recommended_value=str(optimal_cct),
            optimal_range={"min": "0.5", "max": "0.95"},
            reason="Spreads checkpoint I/O over longer period, reducing I/O spikes.",
            impact="medium",
            category="checkpoint",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="both",
            estimated_improvement="Smoother I/O performance, less latency spikes",
            apply_order=8
        ))
    
    # 9. wal_buffers
    current_wb = _parse_memory_setting(current_settings.get('wal_buffers', '4MB'))
    optimal_wb = min(64 * 1024 * 1024, int(optimal_sb * 0.03))  # 3% of shared_buffers, max 64MB
    optimal_wb = max(optimal_wb, 16 * 1024 * 1024)  # Min 16MB
    
    if current_wb < optimal_wb * 0.5:
        recommendations.append(SmartParameterRecommendation(
            parameter="wal_buffers",
            current_value=current_settings.get('wal_buffers', 'unknown'),
            recommended_value=_format_memory(optimal_wb),
            optimal_range={"min": "16MB", "max": "64MB"},
            reason="Larger WAL buffers improve write performance for busy systems.",
            impact="medium",
            category="wal",
            requires_restart=True,
            risk_level="safe",
            workload_sensitivity="oltp",
            estimated_improvement="5-15% improvement in write-heavy workloads",
            apply_order=9
        ))
    
    # 10. min_wal_size / max_wal_size
    current_min_wal = _parse_memory_setting(current_settings.get('min_wal_size', '80MB'))
    current_max_wal = _parse_memory_setting(current_settings.get('max_wal_size', '1GB'))
    
    if workload.workload_type == "oltp" and workload.transaction_rate_per_sec > 100:
        optimal_min_wal = 1024 * 1024 * 1024  # 1GB
        optimal_max_wal = 4 * 1024 * 1024 * 1024  # 4GB
        
        if current_max_wal < optimal_max_wal * 0.5:
            recommendations.append(SmartParameterRecommendation(
                parameter="max_wal_size",
                current_value=current_settings.get('max_wal_size', 'unknown'),
                recommended_value=_format_memory(optimal_max_wal),
                optimal_range={"min": "1GB", "max": "8GB"},
                reason=f"High transaction rate ({workload.transaction_rate_per_sec:.0f} TPS) requires more WAL space.",
                impact="medium",
                category="wal",
                requires_restart=False,
                risk_level="safe",
                workload_sensitivity="oltp",
                estimated_improvement="Fewer checkpoint spikes under high load",
                apply_order=10
            ))
    
    # ========== PARALLEL QUERY PARAMETERS ==========
    
    # 11. max_parallel_workers_per_gather
    current_mpw = int(current_settings.get('max_parallel_workers_per_gather', '2'))
    optimal_mpw = max(2, min(4, cpu_cores // 2))
    
    if workload.workload_type == "olap":
        optimal_mpw = min(8, cpu_cores - 1)
    
    if current_mpw < optimal_mpw - 1:
        recommendations.append(SmartParameterRecommendation(
            parameter="max_parallel_workers_per_gather",
            current_value=str(current_mpw),
            recommended_value=str(optimal_mpw),
            optimal_range={"min": "0", "max": str(cpu_cores)},
            reason=f"With {cpu_cores} CPU cores and {workload.workload_type.upper()} workload.",
            impact="high" if workload.workload_type == "olap" else "medium",
            category="parallel",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="olap",
            estimated_improvement="2-4x speedup for large table scans",
            apply_order=11
        ))
    
    # 12. max_worker_processes
    current_mwp = int(current_settings.get('max_worker_processes', '8'))
    optimal_mwp = min(cpu_cores + 4, 16)
    
    if current_mwp < optimal_mwp - 2:
        recommendations.append(SmartParameterRecommendation(
            parameter="max_worker_processes",
            current_value=str(current_mwp),
            recommended_value=str(optimal_mwp),
            optimal_range={"min": "4", "max": str(cpu_cores * 2)},
            reason=f"Enables sufficient background and parallel workers for {cpu_cores}-core system.",
            impact="medium",
            category="parallel",
            requires_restart=True,
            risk_level="safe",
            workload_sensitivity="both",
            estimated_improvement="Better parallel query and background processing",
            apply_order=12
        ))
    
    # ========== AUTOVACUUM PARAMETERS ==========
    
    # 13. autovacuum_max_workers
    current_avw = int(current_settings.get('autovacuum_max_workers', '3'))
    optimal_avw = min(max(3, cpu_cores // 4), 6)
    
    if workload.workload_type == "oltp" and current_avw < optimal_avw:
        recommendations.append(SmartParameterRecommendation(
            parameter="autovacuum_max_workers",
            current_value=str(current_avw),
            recommended_value=str(optimal_avw),
            optimal_range={"min": "1", "max": "10"},
            reason="High-write OLTP workloads benefit from more autovacuum workers.",
            impact="medium",
            category="autovacuum",
            requires_restart=True,
            risk_level="moderate",
            workload_sensitivity="oltp",
            estimated_improvement="Prevents bloat accumulation in busy tables",
            apply_order=13
        ))
    
    # 14. autovacuum_vacuum_scale_factor
    current_avsf = float(current_settings.get('autovacuum_vacuum_scale_factor', '0.2'))
    optimal_avsf = 0.05 if workload.workload_type == "oltp" else 0.1
    
    if current_avsf > optimal_avsf * 2:
        recommendations.append(SmartParameterRecommendation(
            parameter="autovacuum_vacuum_scale_factor",
            current_value=str(current_avsf),
            recommended_value=str(optimal_avsf),
            optimal_range={"min": "0.01", "max": "0.2"},
            reason="Lower threshold triggers vacuum earlier, preventing excessive bloat.",
            impact="medium",
            category="autovacuum",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="oltp",
            estimated_improvement="Better table health and query performance",
            apply_order=14
        ))
    
    # 15. default_statistics_target
    current_dst = int(current_settings.get('default_statistics_target', '100'))
    optimal_dst = 200 if workload.workload_type == "olap" else 100
    
    if workload.workload_type == "olap" and current_dst < optimal_dst:
        recommendations.append(SmartParameterRecommendation(
            parameter="default_statistics_target",
            current_value=str(current_dst),
            recommended_value=str(optimal_dst),
            optimal_range={"min": "50", "max": "1000"},
            reason="Complex OLAP queries benefit from more detailed statistics.",
            impact="medium",
            category="query",
            requires_restart=False,
            risk_level="safe",
            workload_sensitivity="olap",
            estimated_improvement="Better query plans for complex queries",
            apply_order=15
        ))
    
    # Sort by apply_order
    recommendations.sort(key=lambda x: x.apply_order)
    
    return recommendations


def _generate_apply_script(recommendations: List[SmartParameterRecommendation]) -> str:
    """Generate SQL script to apply recommendations"""
    lines = ["-- Smart Parameter Tuning - Apply Script",
             f"-- Generated at: {datetime.now(timezone.utc).isoformat()}",
             "-- Review each change before applying",
             ""]
    
    restart_required = []
    no_restart = []
    
    for rec in recommendations:
        if rec.requires_restart:
            restart_required.append(rec)
        else:
            no_restart.append(rec)
    
    if no_restart:
        lines.append("-- Parameters that take effect immediately:")
        for rec in no_restart:
            lines.append(f"ALTER SYSTEM SET {rec.parameter} = '{rec.recommended_value}';")
        lines.append("SELECT pg_reload_conf();")
        lines.append("")
    
    if restart_required:
        lines.append("-- Parameters that require PostgreSQL restart:")
        for rec in restart_required:
            lines.append(f"ALTER SYSTEM SET {rec.parameter} = '{rec.recommended_value}';")
        lines.append("-- After running above commands, restart PostgreSQL:")
        lines.append("-- sudo systemctl restart postgresql")
        lines.append("")
    
    return "\n".join(lines)


def _generate_rollback_script(current_settings: Dict[str, str], recommendations: List[SmartParameterRecommendation]) -> str:
    """Generate SQL script to rollback to original settings"""
    lines = ["-- Smart Parameter Tuning - Rollback Script",
             f"-- Generated at: {datetime.now(timezone.utc).isoformat()}",
             "-- Use this to revert changes if issues occur",
             ""]
    
    for rec in recommendations:
        original = current_settings.get(rec.parameter, rec.current_value)
        lines.append(f"ALTER SYSTEM SET {rec.parameter} = '{original}';")
    
    lines.append("")
    lines.append("SELECT pg_reload_conf();")
    lines.append("-- If parameters required restart, also restart PostgreSQL")
    
    return "\n".join(lines)


# ============================================================================
# API Endpoints
# ============================================================================

@router.get("/analyze", response_model=TuningPlan)
async def analyze_and_recommend(
    cluster_id: str,
    database: str = Query("postgres", description="Database to analyze"),
    db: Session = Depends(get_db)
) -> TuningPlan:
    """
    Analyze current PostgreSQL configuration and generate a comprehensive tuning plan.
    
    This endpoint:
    1. Detects hardware profile (RAM, CPU, disk type)
    2. Classifies workload (OLTP, OLAP, mixed)
    3. Analyzes current parameter settings
    4. Generates prioritized recommendations
    5. Provides apply and rollback scripts
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    
    if cluster.engine != "postgresql":
        raise HTTPException(status_code=400, detail="Smart Parameter Tuning only available for PostgreSQL clusters")
    
    try:
        primary_node = db.query(Node).filter(
            Node.cluster_id == cluster_id,
            Node.role.in_(["primary", "leader", "master"])
        ).first()
        
        if not primary_node:
            raise HTTPException(status_code=400, detail="No primary node found")
        
        conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
        if not conn_string:
            raise HTTPException(status_code=500, detail="Cannot establish connection")
        
        from psycopg import connect
        from psycopg.rows import dict_row
        from urllib.parse import urlparse
        
        parsed = urlparse(conn_string)
        conn = open_postgres(conn_string, dbname=database, connect_timeout=10)
        
        try:
            with conn.cursor() as cur:
                # ===== Detect Hardware Profile =====
                
                # Get PostgreSQL version
                cur.execute("SHOW server_version")
                pg_version = cur.fetchone()['server_version']
                
                # Estimate RAM from shared_buffers default behavior or system hints
                cur.execute("SHOW shared_buffers")
                sb_raw = cur.fetchone()['shared_buffers']
                
                # Try to get system info if available
                total_ram_bytes = 0
                cpu_cores = 4  # Default assumption
                
                try:
                    cur.execute("""
                        SELECT 
                            current_setting('shared_buffers') as shared_buffers,
                            current_setting('max_connections') as max_connections
                    """)
                    settings = cur.fetchone()
                    
                    # Estimate RAM based on shared_buffers (typically set to 25% of RAM)
                    sb_bytes = _parse_memory_setting(sb_raw)
                    if sb_bytes > 0:
                        total_ram_bytes = sb_bytes * 4  # Assume shared_buffers is ~25% of RAM
                    else:
                        total_ram_bytes = 8 * 1024 * 1024 * 1024  # Default 8GB
                except:
                    total_ram_bytes = 8 * 1024 * 1024 * 1024  # Default 8GB
                
                # Try to detect CPU cores from parallel workers setting
                try:
                    cur.execute("SHOW max_worker_processes")
                    mwp = int(cur.fetchone()['max_worker_processes'])
                    cpu_cores = max(4, mwp)  # Assume at least as many cores as workers
                except:
                    pass
                
                disk_type = _detect_disk_type(cur)
                
                hardware = HardwareProfile(
                    total_ram_bytes=total_ram_bytes,
                    total_ram_gb=round(total_ram_bytes / (1024 * 1024 * 1024), 1),
                    cpu_cores=cpu_cores,
                    disk_type=disk_type,
                    os_type="linux",  # Assume Linux for server deployments
                    pg_version=pg_version,
                    detected_at=datetime.now(timezone.utc).isoformat()
                )
                
                # ===== Get Workload Statistics =====
                
                cur.execute("""
                    SELECT 
                        numbackends,
                        xact_commit,
                        xact_rollback,
                        blks_read,
                        blks_hit,
                        tup_returned,
                        tup_fetched,
                        tup_inserted,
                        tup_updated,
                        tup_deleted
                    FROM pg_stat_database
                    WHERE datname = current_database()
                """)
                db_stats = cur.fetchone() or {}
                
                cur.execute("""
                    SELECT 
                        COUNT(*) as total_connections,
                        COUNT(*) FILTER (WHERE state = 'active') as active_connections,
                        COUNT(*) FILTER (WHERE state = 'idle') as idle_connections
                    FROM pg_stat_activity
                    WHERE datname IS NOT NULL
                """)
                conn_stats = cur.fetchone() or {}
                
                # Get average query time if pg_stat_statements is available
                avg_query_time = 0
                try:
                    cur.execute("""
                        SELECT COALESCE(AVG(mean_exec_time), 0) as avg_time
                        FROM pg_stat_statements
                        WHERE dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
                          AND calls > 10
                    """)
                    avg_query_time = float(cur.fetchone().get('avg_time', 0))
                except Exception:
                    conn.rollback()
                
                # Calculate TPS
                tps = 0
                try:
                    cur.execute("""
                        SELECT 
                            (xact_commit + xact_rollback) as total_xact,
                            EXTRACT(EPOCH FROM (now() - stats_reset)) as seconds_since_reset
                        FROM pg_stat_database
                        WHERE datname = current_database()
                    """)
                    xact_info = cur.fetchone()
                    if xact_info and xact_info.get('seconds_since_reset', 0) > 0:
                        tps = xact_info.get('total_xact', 0) / xact_info['seconds_since_reset']
                except Exception:
                    conn.rollback()
                
                workload_stats = {
                    **db_stats,
                    **conn_stats,
                    'avg_query_time_ms': avg_query_time,
                    'tps': tps
                }
                
                workload = _classify_workload(workload_stats)
                
                # ===== Get Current Settings =====
                
                # postgresql.auto.conf is not readable on Aurora. Active settings come from pg_settings.
                auto_conf_settings = {}
                try:
                    cur.execute("""
                        SELECT name, setting
                        FROM pg_file_settings
                        WHERE sourcefile LIKE '%postgresql.auto.conf'
                          AND name IN (
                            'shared_buffers', 'effective_cache_size', 'work_mem', 'maintenance_work_mem',
                            'max_connections', 'random_page_cost', 'effective_io_concurrency',
                            'checkpoint_completion_target', 'wal_buffers', 'min_wal_size', 'max_wal_size',
                            'max_parallel_workers_per_gather', 'max_worker_processes', 'max_parallel_workers',
                            'autovacuum_max_workers', 'autovacuum_vacuum_scale_factor',
                            'autovacuum_analyze_scale_factor', 'default_statistics_target',
                            'log_min_duration_statement', 'shared_preload_libraries'
                          )
                    """)
                    auto_conf_settings = {row['name']: row['setting'] for row in cur.fetchall()}
                except Exception:
                    conn.rollback()
                
                # Then get current active values from pg_settings
                cur.execute("""
                    SELECT name, setting, unit, source, pending_restart
                    FROM pg_settings
                    WHERE name IN (
                        'shared_buffers', 'effective_cache_size', 'work_mem', 'maintenance_work_mem',
                        'max_connections', 'random_page_cost', 'effective_io_concurrency',
                        'checkpoint_completion_target', 'wal_buffers', 'min_wal_size', 'max_wal_size',
                        'max_parallel_workers_per_gather', 'max_worker_processes', 'max_parallel_workers',
                        'autovacuum_max_workers', 'autovacuum_vacuum_scale_factor',
                        'autovacuum_analyze_scale_factor', 'default_statistics_target',
                        'log_min_duration_statement', 'shared_preload_libraries'
                    )
                """)
                
                # Use value from auto.conf if available, otherwise use current setting
                current_settings = {}
                pending_restart_names = set()
                for row in cur.fetchall():
                    param_name = row['name']
                    if row.get('pending_restart'):
                        pending_restart_names.add(param_name)
                    # If parameter is set in postgresql.auto.conf, use that value (it will be active for new sessions)
                    if param_name in auto_conf_settings:
                        current_settings[param_name] = _format_pg_setting(
                            param_name, auto_conf_settings[param_name], row.get('unit'),
                        )
                        logger.debug(f"Using auto.conf value for {param_name}: {current_settings[param_name]}")
                    else:
                        current_settings[param_name] = _format_pg_setting(
                            param_name, row['setting'], row.get('unit'),
                        )
                        logger.debug(f"Using current setting for {param_name}: {current_settings[param_name]} (source: {row['source']})")
                
                logger.info(f"Current settings loaded: {len(current_settings)} parameters. Auto.conf settings: {len(auto_conf_settings)} parameters.")
                logger.debug(f"Current settings: {current_settings}")

                pending_by_name: Dict[str, Dict[str, Any]] = {}
                labels = cluster.labels if isinstance(cluster.labels, dict) else {}
                if labels.get("cluster_type") == "cloud_managed":
                    from app.services.cloud_operations import list_parameters, pending_parameter_values
                    try:
                        pending_by_name = pending_parameter_values(
                            (list_parameters(cluster).get("parameters") or [])
                        )
                    except Exception as pending_exc:
                        logger.warning("Could not load pending Aurora parameters: %s", pending_exc)
                
                # ===== Generate Recommendations =====
                
                recommendations = _calculate_recommendations(hardware, workload, current_settings)
                # Aurora/RDS: some knobs exist but have limited real-world effect vs instance class.
                aurora_limited = {
                    "shared_buffers": (
                        "On Aurora, buffer cache is largely driven by instance class memory. "
                        "Changing shared_buffers requires reboot and often has limited impact "
                        "compared to sizing the instance correctly."
                    ),
                    "effective_io_concurrency": (
                        "Aurora storage is networked SSD; effective_io_concurrency has limited meaning vs self-managed disks."
                    ),
                    "wal_buffers": (
                        "Aurora manages WAL differently than self-managed PostgreSQL; prefer instance sizing over WAL buffer tweaks."
                    ),
                    "max_wal_size": (
                        "Aurora checkpoint/WAL behavior differs from self-managed PostgreSQL; treat this as a soft hint."
                    ),
                    "min_wal_size": (
                        "Aurora checkpoint/WAL behavior differs from self-managed PostgreSQL; treat this as a soft hint."
                    ),
                }
                if labels.get("cluster_type") == "cloud_managed":
                    for rec in recommendations:
                        note = aurora_limited.get(rec.parameter)
                        if note:
                            rec.aurora_limited = True
                            rec.cloud_note = note
                            rec.reason = f"{rec.reason} {note}"
                            if rec.parameter == "shared_buffers" and rec.impact == "critical":
                                rec.impact = "medium"
                actionable: List[SmartParameterRecommendation] = []
                for rec in recommendations:
                    pending = pending_by_name.get(rec.parameter)
                    if pending:
                        rec.pending_value = str(pending.get("value") or "")
                        rec.pending_reboot = (
                            pending.get("apply_method") == "pending-reboot"
                            or rec.parameter in pending_restart_names
                        )
                    elif rec.parameter in pending_restart_names:
                        rec.pending_reboot = True
                    compare_value = rec.pending_value or rec.current_value
                    if _settings_match(rec.parameter, compare_value, rec.recommended_value):
                        if rec.pending_reboot and rec.pending_value:
                            rec.already_applied = True
                            rec.reason = (
                                f"Already saved as {rec.pending_value}. "
                                "Reboot from Manage → Operations to make it live. Apply is not needed again."
                            )
                            actionable.append(rec)
                        continue
                    if rec.pending_value and rec.pending_value != rec.current_value:
                        rec.reason = (
                            f"{rec.reason} Saved as {rec.pending_value} in the parameter group"
                            + ("; reboot to make it live." if rec.pending_reboot else ".")
                        )
                    actionable.append(rec)
                recommendations = actionable
                logger.info(f"Generated {len(recommendations)} recommendations")
                
                # Group by category
                categories_map: Dict[str, List[SmartParameterRecommendation]] = {}
                for rec in recommendations:
                    if rec.category not in categories_map:
                        categories_map[rec.category] = []
                    categories_map[rec.category].append(rec)
                
                category_descriptions = {
                    "memory": "Memory allocation for buffers and caching",
                    "query": "Query planning and execution settings",
                    "connection": "Connection limits and pooling",
                    "wal": "Write-ahead log settings",
                    "checkpoint": "Checkpoint timing and frequency",
                    "parallel": "Parallel query execution",
                    "autovacuum": "Automatic vacuum settings"
                }
                
                categories = [
                    ParameterCategory(
                        name=cat,
                        description=category_descriptions.get(cat, cat),
                        parameters=recs
                    )
                    for cat, recs in categories_map.items()
                ]
                
                # Calculate scores
                total_params = 15  # Total tunable parameters we check
                optimal_params = total_params - len(recommendations)
                current_score = (optimal_params / total_params) * 100
                projected_score = 100.0  # After applying all recommendations
                
                apply_script = _generate_apply_script(recommendations)
                rollback_script = _generate_rollback_script(current_settings, recommendations)
                
                return TuningPlan(
                    cluster_id=cluster_id,
                    database=database,
                    created_at=datetime.now(timezone.utc).isoformat(),
                    hardware_profile=hardware,
                    workload_profile=workload,
                    current_score=round(current_score, 1),
                    projected_score=projected_score,
                    categories=categories,
                    all_recommendations=recommendations,
                    apply_script=apply_script,
                    rollback_script=rollback_script
                )
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in smart parameter tuning for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Smart parameter analysis failed: {str(e)}")


@router.post("/apply")
async def apply_parameter_change(
    cluster_id: str,
    request: ApplyParameterRequest = Body(...),
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Apply a single parameter change.
    """
    try:
        cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
        if not cluster:
            raise HTTPException(status_code=404, detail="Cluster not found")
        
        # Extract and validate request data
        if not request:
            raise HTTPException(status_code=400, detail="Request body is required")
        
        parameter = request.parameter.strip() if request.parameter else ""
        value = request.value.strip() if request.value else ""
        
        labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        if labels.get("cluster_type") == "cloud_managed":
            from ..services.cloud_operations import apply_recommended_parameter
            try:
                result = await asyncio.to_thread(apply_recommended_parameter, cluster, parameter, value)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {
                "parameter": result["name"],
                "value": result["value"],
                "requires_restart": result.get("apply_method") == "pending-reboot",
                "message": result.get("message"),
                "group_name": result.get("group_name"),
            }
        logger.info(f"Applying parameter change: {parameter} = {value} for cluster {cluster_id}")
        
        # Validate parameter name (prevent SQL injection)
        if not parameter:
            raise HTTPException(status_code=400, detail="Parameter name cannot be empty")
        
        if not re.match(r'^[a-z_]+$', parameter):
            raise HTTPException(status_code=400, detail=f"Invalid parameter name: '{parameter}'. Only lowercase letters and underscores are allowed.")
        
        # Validate value is not empty
        if not value:
            raise HTTPException(status_code=400, detail="Parameter value cannot be empty")
        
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
        
        # First connection: Get parameter info (can use transaction)
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=10)
        
        try:
            with conn.cursor() as cur:
                # Verify parameter exists
                cur.execute("""
                    SELECT name, setting, unit, context, vartype
                    FROM pg_settings 
                    WHERE name = %s
                """, (parameter,))
                param_info = cur.fetchone()
                
                if not param_info:
                    raise HTTPException(status_code=400, detail=f"Parameter '{parameter}' does not exist in PostgreSQL")
                
                old_value = param_info['setting']
                requires_restart = param_info['context'] == 'postmaster'
                param_type = param_info.get('vartype', 'string')
        finally:
            conn.close()
        
        # Second connection: ALTER SYSTEM (must use autocommit)
        # ALTER SYSTEM cannot run inside a transaction block
        conn_alter = connect(
            host=parsed.hostname,
            port=parsed.port or 5432,
            user=parsed.username or "postgres",
            password=parsed.password or "",
            dbname="postgres",
            connect_timeout=10,
            autocommit=True  # Set autocommit at connection level
        )
        
        try:
            # Apply change
            # ALTER SYSTEM SET requires value to be a string literal
            # For memory settings like "1GB", PostgreSQL expects it quoted
            value_clean = value.strip()
            
            logger.debug(f"Attempting to set {parameter} = '{value_clean}'")
            
            # Escape single quotes in the value
            escaped_value = value_clean.replace("'", "''")
            
            # Build SQL with proper quoting
            # PostgreSQL ALTER SYSTEM SET accepts: ALTER SYSTEM SET param = 'value'
            sql = f"ALTER SYSTEM SET {parameter} = '{escaped_value}'"
            
            logger.debug(f"Executing SQL: {sql}")
            
            try:
                with conn_alter.cursor() as cur_alter:
                    cur_alter.execute(sql)
                logger.info(f"Successfully set {parameter} = '{value_clean}'")
            except Exception as e:
                error_msg = str(e)
                logger.error(f"Error setting parameter {parameter} to {value}: {error_msg}", exc_info=True)
                
                # Provide more helpful error message
                if "syntax error" in error_msg.lower() or "unexpected" in error_msg.lower():
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid value format for parameter '{parameter}': '{value}'. "
                               f"Please check the value format. For memory settings, use format like '1GB', '512MB', etc. "
                               f"Error: {error_msg}"
                    )
                elif "invalid" in error_msg.lower():
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid value '{value}' for parameter '{parameter}': {error_msg}"
                    )
                elif "permission" in error_msg.lower() or "denied" in error_msg.lower():
                    raise HTTPException(
                        status_code=403,
                        detail=f"Permission denied: Cannot modify parameter '{parameter}'. "
                               f"Ensure the database user has superuser privileges or ALTER SYSTEM permission."
                    )
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Failed to set parameter '{parameter}' to '{value}': {error_msg}"
                    )
            
            # Verify the value was set in postgresql.auto.conf
            conn_verify = connect(
                host=parsed.hostname,
                port=parsed.port or 5432,
                user=parsed.username or "postgres",
                password=parsed.password or "",
                dbname="postgres",
                connect_timeout=10,
                row_factory=dict_row
            )
            
            verified_value = None
            source = None
            try:
                with conn_verify.cursor() as cur_verify:
                    # Check if parameter is set in postgresql.auto.conf
                    cur_verify.execute("""
                        SELECT name, setting, source, pending_restart
                        FROM pg_settings 
                        WHERE name = %s
                    """, (parameter,))
                    param_verify = cur_verify.fetchone()
                    
                    if param_verify:
                        verified_value = param_verify.get('setting')
                        source = param_verify.get('source', '')
                        pending_restart = param_verify.get('pending_restart', False)
                        
                        logger.info(f"Parameter {parameter} verification: setting={verified_value}, source={source}, pending_restart={pending_restart}")
            except Exception as e:
                logger.warning(f"Failed to verify parameter {parameter}: {e}")
            finally:
                conn_verify.close()
            
            # Third connection: Reload config if possible (can use transaction)
            if not requires_restart:
                conn_reload = connect(
                    host=parsed.hostname,
                    port=parsed.port or 5432,
                    user=parsed.username or "postgres",
                    password=parsed.password or "",
                    dbname="postgres",
                    connect_timeout=10,
                    row_factory=dict_row
                )
                try:
                    with conn_reload.cursor() as cur_reload:
                        cur_reload.execute("SELECT pg_reload_conf()")
                        logger.info(f"Config reloaded for parameter {parameter}")
                except Exception as e:
                    logger.warning(f"Failed to reload config: {e}")
                finally:
                    conn_reload.close()
                
                # After reload, verify the value is active in a new session
                # For parameters like work_mem, the value will be active in new sessions
                conn_check = connect(
                    host=parsed.hostname,
                    port=parsed.port or 5432,
                    user=parsed.username or "postgres",
                    password=parsed.password or "",
                    dbname="postgres",
                    connect_timeout=10,
                    row_factory=dict_row
                )
                try:
                    with conn_check.cursor() as cur_check:
                        cur_check.execute(f"SHOW {parameter}")
                        active_value_result = cur_check.fetchone()
                        if active_value_result:
                            active_value = list(active_value_result.values())[0]
                            logger.info(f"Parameter {parameter} active value in new session: {active_value}")
                except Exception as e:
                    logger.warning(f"Failed to check active value for {parameter}: {e}")
                finally:
                    conn_check.close()
        finally:
            conn_alter.close()
        
        # Build message based on parameter context
        if requires_restart:
            message = f"Parameter {parameter} set to '{value}' in postgresql.auto.conf. PostgreSQL restart required for changes to take effect."
        elif source == 'configuration file':
            # Parameter is set in config file and will be active after reload
            message = f"Parameter {parameter} set to '{value}' in postgresql.auto.conf. Changes will be active for new connections/sessions."
        else:
            message = f"Parameter {parameter} changed from '{old_value}' to '{value}'. Changes applied and will be active for new connections/sessions."
        
        return {
            "success": True,
            "parameter": parameter,
            "old_value": old_value,
            "new_value": value,
            "verified_value": verified_value,  # Value from pg_settings after apply
            "source": source,  # Where the value comes from (configuration file, default, etc.)
            "requires_restart": requires_restart,
            "message": message,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error applying parameter for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to apply parameter: {str(e)}")


@router.get("/current-settings")
async def get_current_settings(
    cluster_id: str,
    db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """
    Get current PostgreSQL settings with their contexts.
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
        conn = open_postgres(conn_string, dbname="postgres", connect_timeout=10)
        
        try:
            with conn.cursor() as cur:
                # First, get values from postgresql.auto.conf (if any)
                cur.execute("""
                    SELECT name, setting
                    FROM pg_file_settings
                    WHERE sourcefile LIKE '%postgresql.auto.conf'
                """)
                auto_conf_settings = {row['name']: row['setting'] for row in cur.fetchall()}
                
                # Then get settings from pg_settings
                cur.execute("""
                    SELECT 
                        name,
                        setting,
                        unit,
                        category,
                        short_desc,
                        context,
                        vartype,
                        source,
                        boot_val,
                        reset_val,
                        pending_restart
                    FROM pg_settings
                    WHERE category LIKE '%Resource%' 
                       OR category LIKE '%Connection%'
                       OR category LIKE '%Write%'
                       OR category LIKE '%Autovacuum%'
                       OR category LIKE '%Query%'
                       OR category LIKE '%Replication%'
                    ORDER BY category, name
                """)
                
                settings = []
                for row in cur.fetchall():
                    param_name = row['name']
                    current_value = row['setting']
                    source = row['source']
                    
                    # If parameter is set in postgresql.auto.conf, show that value
                    # For parameters with context='user', the auto.conf value will be default for new sessions
                    auto_conf_value = auto_conf_settings.get(param_name)
                    
                    # Determine the effective value
                    # If source is 'configuration file' and auto_conf has a value, use auto_conf value
                    # Otherwise use current setting
                    if source == 'configuration file' and auto_conf_value:
                        effective_value = auto_conf_value
                        value_source_note = "Set in postgresql.auto.conf (active for new sessions)"
                    elif auto_conf_value and auto_conf_value != current_value:
                        # Value is set in auto.conf but not yet active in current session
                        effective_value = auto_conf_value
                        value_source_note = f"Set in postgresql.auto.conf (current session: {current_value})"
                    else:
                        effective_value = current_value
                        value_source_note = None
                    
                    settings.append({
                        "name": param_name,
                        "current_value": effective_value,  # Show the value that will be active
                        "session_value": current_value,  # Value in current session (for context='user' params)
                        "unit": row['unit'],
                        "category": row['category'],
                        "description": row['short_desc'],
                        "requires_restart": row['context'] == 'postmaster' or row.get('pending_restart', False),
                        "type": row['vartype'],
                        "source": source,
                        "default_value": row['boot_val'],
                        "value_source_note": value_source_note  # Additional info about where value comes from
                    })
                
                return {
                    "cluster_id": cluster_id,
                    "settings": settings,
                    "total": len(settings),
                    "fetched_at": datetime.now(timezone.utc).isoformat()
                }
                
        finally:
            conn.close()
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting settings for cluster {cluster_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to get settings: {str(e)}")

