"""
Indexes & Schema AI Advisor Router
Provides AI-powered index and schema recommendations for PostgreSQL clusters.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.connection_manager import get_cluster_connection_string
from ..services.query_based_monitoring import QueryBasedMonitoringService
from ..services.ai_recommendations import (
    is_ai_enabled,
    generate_postgres_index_advisor,
)
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/indexes/ai", tags=["indexes-ai"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/advisor")
def get_index_ai_advisor(
    cluster_id: str,
    database: str = Query(
        "postgres",
        description="Database name to analyze indexes for (default: postgres)",
    ),
    max_indexes: int = Query(
        200,
        ge=1,
        le=1000,
        description="Maximum number of indexes to sample for AI context",
    ),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Generate an AI-powered index & schema advisor report for a PostgreSQL cluster.

    This endpoint:
    - Samples index statistics (usage, size) from the specified database
    - Collects top slow queries and bloat information via QueryBasedMonitoringService
    - Optionally derives an approximate error rate (rollback percentage)
    - Calls the AI engine to produce an index & schema tuning report
    """
    cluster: Optional[Cluster] = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine = (cluster.engine or "").lower()
    if not engine.startswith("postgres"):
        raise HTTPException(
            status_code=400,
            detail="Index advisor is only supported for PostgreSQL clusters",
        )

    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration is not configured. Set OPENROUTER_API_KEY in control-plane .env to enable AI recommendations.",
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)

    # Find primary node
    primary_node: Optional[Node] = (
        db.query(Node)
        .filter(Node.cluster_id == cluster.id, Node.role.in_(["primary", "master", "leader"]))
        .first()
    )
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster.id).first()

    if not primary_node:
        raise HTTPException(
            status_code=400,
            detail="No primary node found for this cluster. Cannot build index advisor context.",
        )

    # Build connection string to the target database
    try:
        conn_string = get_cluster_connection_string(cluster, primary_node, database, db)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to build connection string for index advisor: {e}", exc_info=True)
        conn_string = None

    if not conn_string:
        raise HTTPException(
            status_code=500,
            detail="Cannot establish connection to target database for index advisor.",
        )

    # Collect index statistics directly from the database
    from psycopg import connect
    from psycopg.rows import dict_row

    from ..services.connection_manager import as_libpq_postgres_uri

    index_stats: List[Dict[str, Any]] = []
    try:
        conn = connect(as_libpq_postgres_uri(conn_string), row_factory=dict_row)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to connect to database {database} for index advisor: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to connect to database {database}: {e}",
        )

    try:
        with conn.cursor() as cur:
            # This is a simplified version of the index listing query used by the index management API.
            cur.execute(
                """
                SELECT 
                    i.indexrelid::regclass::text AS name,
                    t.relname AS table_name,
                    n.nspname AS schema_name,
                    am.amname AS index_type,
                    ix.indisunique AS unique,
                    pg_relation_size(i.indexrelid) AS size_bytes,
                    COALESCE(ps.idx_scan, 0) AS scans,
                    COALESCE(ps.idx_tup_read, 0) AS tuples_read,
                    COALESCE(ps.idx_tup_fetch, 0) AS tuples_fetched,
                    ix.indkey,
                    t.oid AS table_oid
                FROM pg_index ix
                JOIN pg_class i ON i.oid = ix.indexrelid
                JOIN pg_class t ON t.oid = ix.indrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                JOIN pg_am am ON am.oid = i.relam
                LEFT JOIN pg_stat_user_indexes ps
                    ON ps.indexrelid = i.oid AND ps.schemaname = n.nspname
                WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
                ORDER BY n.nspname, t.relname, i.indexrelid::regclass::text
                LIMIT %s
                """,
                (max_indexes,),
            )
            rows = cur.fetchall() or []

            for row in rows:
                indkey = row.get("indkey")
                table_oid = row.get("table_oid")
                columns: List[str] = []
                if indkey and table_oid:
                    try:
                        key_nums = [int(part) for part in str(indkey).split() if part.strip()]
                    except Exception:
                        key_nums = []
                    if key_nums:
                        try:
                            cur.execute(
                                """
                                SELECT array_agg(attname ORDER BY array_position(%s::int[], attnum))
                                FROM pg_attribute
                                WHERE attrelid = %s AND attnum = ANY(%s::int[]) AND attnum > 0
                                """,
                                (key_nums, table_oid, key_nums),
                            )
                            col_result = cur.fetchone()
                            if col_result and col_result[0]:
                                columns = (
                                    col_result[0]
                                    if isinstance(col_result[0], list)
                                    else list(col_result[0])
                                )
                        except Exception:
                            columns = []

                index_name = row.get("name", "")
                if "." in index_name:
                    # strip schema prefix
                    index_name = index_name.split(".")[-1]

                size_bytes = int(row.get("size_bytes", 0) or 0)
                scans = int(row.get("scans", 0) or 0)
                tuples_read = int(row.get("tuples_read", 0) or 0)
                tuples_fetched = int(row.get("tuples_fetched", 0) or 0)
                is_used = scans > 0 or tuples_read > 0 or tuples_fetched > 0

                index_stats.append(
                    {
                        "name": index_name,
                        "table_name": row.get("table_name", ""),
                        "schema_name": row.get("schema_name", ""),
                        "columns": columns,
                        "index_type": row.get("index_type", ""),
                        "unique": bool(row.get("unique", False)),
                        "size_bytes": size_bytes,
                        "scans": scans,
                        "tuples_read": tuples_read,
                        "tuples_fetched": tuples_fetched,
                        "is_used": is_used,
                    }
                )
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error collecting index statistics for advisor: {e}", exc_info=True)
        index_stats = []
    finally:
        try:
            conn.close()
        except Exception:
            pass

    # Build monitoring-based context via QueryBasedMonitoringService
    live_error_rate_pct: Optional[float] = None
    top_slow_queries: List[Dict[str, Any]] = []
    top_bloat_tables: List[Dict[str, Any]] = []

    try:
        monitoring_service = QueryBasedMonitoringService(conn_string)
        end = datetime.now(timezone.utc)
        start = end - timedelta(minutes=10)
        step_seconds = 60

        try:
            error_points = monitoring_service.get_rollback_error_pct_metric(
                start, end, step_seconds
            )
            if error_points:
                live_error_rate_pct = float(error_points[-1].get("value", 0.0))
        except Exception:
            live_error_rate_pct = None

        try:
            top_slow_queries = monitoring_service.get_top_slow_queries(limit=10)
        except Exception:
            top_slow_queries = []

        try:
            top_bloat_tables = monitoring_service.get_top_bloat_tables(limit=10)
        except Exception:
            top_bloat_tables = []
    except Exception as e:  # noqa: BLE001
        logger.debug("Failed to initialize QueryBasedMonitoringService for index advisor: %s", e)

    advisor_context: Dict[str, Any] = {
        "database": database,
        "indexes": index_stats,
        "top_slow_queries": top_slow_queries,
        "top_bloat_tables": top_bloat_tables,
        "live_error_rate_pct": live_error_rate_pct,
    }

    ai_result = generate_postgres_index_advisor(
        cluster=cluster,
        database=database,
        context=advisor_context,
    )

    if not ai_result.get("success"):
        raise HTTPException(
            status_code=502,
            detail=ai_result.get("error", "Failed to generate index advisor report"),
        )

    record_ai_usage(db, org, ai_result)
    return {
        "cluster_id": str(cluster.id),
        "engine": cluster.engine,
        "database": database,
        "generated_at": ai_result.get("generated_at"),
        "context_sample_sizes": {
            "indexes": len(index_stats),
            "top_slow_queries": len(top_slow_queries),
            "top_bloat_tables": len(top_bloat_tables),
        },
        "live_error_rate_pct": live_error_rate_pct,
        "advisor_report": ai_result.get("report"),
        "model": ai_result.get("model"),
        "usage": ai_result.get("usage"),
    }
















