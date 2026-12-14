"""
Query Performance AI Router

Provides comprehensive AI-powered query performance analysis including:
- Automatic slow query detection and analysis
- Query rewrite suggestions
- Index recommendations based on query patterns
- Workload classification (OLTP/OLAP/Mixed)
- Batch query analysis
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from datetime import datetime, timezone
import logging
import os
import re
import json
import requests

from ..database import SessionLocal
from ..models import Cluster, Node, Job
from ..services.ai_recommendations import is_ai_enabled, _get_openrouter_api_key, _get_openrouter_api_url
from ..services.ai_sanitizer import sanitize_text, sanitize_dict_for_ai

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/queries/ai", tags=["query-performance-ai"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================================
# Helper functions for database connection
# ============================================================================

def _parse_endpoint_value(val: Any) -> tuple:
    """Parse endpoint value to extract host and port."""
    if not val:
        return None, None
    if isinstance(val, str):
        if ":" in val:
            host, port_str = val.rsplit(":", 1)
            try:
                return host, int(port_str)
            except ValueError:
                return host, None
        return val, None
    return None, None


def _extract_primary_endpoint(cluster: Cluster) -> tuple:
    """Extract primary endpoint from cluster."""
    import json as json_lib
    endpoints = cluster.endpoints
    if endpoints:
        if isinstance(endpoints, str):
            try:
                endpoints = json_lib.loads(endpoints)
            except json_lib.JSONDecodeError:
                host, port = _parse_endpoint_value(endpoints)
                if host:
                    return host, port
        if isinstance(endpoints, dict):
            for key in ("read_write", "primary", "write", "rw"):
                host, port = _parse_endpoint_value(endpoints.get(key))
                if host:
                    return host, port

    # Fallback to cluster nodes if endpoints are missing
    if hasattr(cluster, "nodes") and cluster.nodes:
        primary_node = next(
            (node for node in cluster.nodes if getattr(node, "role", "") in ("primary", "leader")),
            None,
        )
        candidate_nodes = [primary_node] if primary_node else list(cluster.nodes)
        for node in candidate_nodes:
            if not node:
                continue
            host = getattr(node, "ip", None) or getattr(node, "hostname", None)
            if not host:
                continue
            port = None
            if isinstance(getattr(node, "labels", None), dict):
                labels = node.labels
                port = labels.get("port") or labels.get("server_port")
            try:
                return host, int(port) if port else None
            except (TypeError, ValueError):
                return host, None
    return None, None


def _resolve_postgres_credentials(cluster: Cluster, db: Session) -> tuple:
    """Resolve PostgreSQL credentials from cluster labels or job payload."""
    username = "postgres"
    password: Optional[str] = None
    database_name = "postgres"

    if isinstance(cluster.labels, dict):
        username = cluster.labels.get("postgres_user", username) or username
        password = cluster.labels.get("postgres_password") or password
        database_name = cluster.labels.get("postgres_database") or database_name

    if not password:
        job = (
            db.query(Job)
            .filter(Job.cluster_id == cluster.id, Job.type == "provision_cluster")
            .order_by(Job.started_at.desc().nullslast())
            .first()
        )
        if job and isinstance(job.payload, dict):
            node_config = job.payload.get("node_config") or {}
            username = node_config.get("db_user") or username
            password = node_config.get("db_password") or password
            database_name = node_config.get("db_name") or node_config.get("database") or database_name

    if not password:
        password = "postgres"

    return username, password, database_name or "postgres"


# ============================================================================
# Pydantic Models
# ============================================================================

class QueryInfo(BaseModel):
    """Information about a single query for analysis"""
    query: str = Field(..., description="SQL query text")
    calls: Optional[int] = Field(None, description="Number of executions")
    total_time_ms: Optional[float] = Field(None, description="Total execution time in ms")
    mean_time_ms: Optional[float] = Field(None, description="Average execution time in ms")
    max_time_ms: Optional[float] = Field(None, description="Maximum execution time in ms")
    rows: Optional[int] = Field(None, description="Rows returned/affected")
    database: Optional[str] = Field(None, description="Database name")
    queryid: Optional[str] = Field(None, description="Query ID from pg_stat_statements")


class QueryAnalysisResult(BaseModel):
    """Result of AI analysis for a single query"""
    query: str
    queryid: Optional[str] = None
    classification: str  # OLTP, OLAP, DDL, DML, etc.
    complexity: str  # simple, moderate, complex
    issues: List[str]
    recommendations: List[str]
    rewrite_suggestion: Optional[str] = None
    index_suggestions: List[str]
    estimated_improvement: Optional[str] = None
    priority: str  # critical, high, medium, low


class BatchAnalysisRequest(BaseModel):
    """Request for batch query analysis"""
    queries: List[QueryInfo] = Field(..., description="List of queries to analyze")
    include_rewrites: bool = Field(True, description="Include query rewrite suggestions")
    include_indexes: bool = Field(True, description="Include index recommendations")


class BatchAnalysisResponse(BaseModel):
    """Response from batch query analysis"""
    cluster_id: str
    engine: str
    analyzed_at: str
    total_queries: int
    results: List[QueryAnalysisResult]
    summary: Dict[str, Any]
    workload_classification: str  # OLTP, OLAP, Mixed
    top_recommendations: List[str]


class AutoAnalysisResponse(BaseModel):
    """Response from automatic slow query analysis"""
    cluster_id: str
    engine: str
    analyzed_at: str
    slow_queries_found: int
    threshold_ms: float
    results: List[QueryAnalysisResult]
    summary: Dict[str, Any]
    immediate_actions: List[str]
    long_term_recommendations: List[str]


class SingleQueryAnalysisRequest(BaseModel):
    """Request for single query deep analysis"""
    query: str = Field(..., description="SQL query to analyze")
    explain_plan: Optional[str] = Field(None, description="EXPLAIN ANALYZE output if available")
    table_schemas: Optional[Dict[str, Any]] = Field(None, description="Relevant table schemas")
    current_indexes: Optional[List[str]] = Field(None, description="Current indexes on involved tables")


class SingleQueryAnalysisResponse(BaseModel):
    """Detailed analysis of a single query"""
    query: str
    analysis: Dict[str, Any]
    explain_interpretation: Optional[str] = None
    bottlenecks: List[str]
    optimization_steps: List[Dict[str, str]]
    rewrite_options: List[Dict[str, str]]
    index_recommendations: List[Dict[str, str]]
    estimated_improvements: Dict[str, str]
    warnings: List[str]


# ============================================================================
# Helper Functions
# ============================================================================

def _normalize_query(query: str) -> str:
    """Normalize SQL query for analysis (remove literals, normalize whitespace)"""
    if not query:
        return ""
    
    # Remove comments
    query = re.sub(r'--.*$', '', query, flags=re.MULTILINE)
    query = re.sub(r'/\*.*?\*/', '', query, flags=re.DOTALL)
    
    # Replace string literals with placeholder
    query = re.sub(r"'([^']|'')*'", "'?'", query)
    
    # Replace numeric literals with placeholder
    query = re.sub(r'\b\d+\.?\d*\b', '?', query)
    
    # Normalize whitespace
    query = ' '.join(query.split())
    
    return query.strip()


def _classify_query_type(query: str) -> str:
    """Classify query type based on SQL keywords"""
    query_upper = query.upper().strip()
    
    if query_upper.startswith('SELECT'):
        # Check for aggregations, joins, subqueries
        if any(kw in query_upper for kw in ['GROUP BY', 'HAVING', 'UNION', 'INTERSECT', 'EXCEPT']):
            return 'OLAP'
        if query_upper.count('JOIN') >= 3:
            return 'OLAP'
        if 'WITH' in query_upper and 'AS' in query_upper:
            return 'OLAP'  # CTE usually indicates complex query
        return 'OLTP'
    elif query_upper.startswith('INSERT'):
        return 'DML_INSERT'
    elif query_upper.startswith('UPDATE'):
        return 'DML_UPDATE'
    elif query_upper.startswith('DELETE'):
        return 'DML_DELETE'
    elif any(query_upper.startswith(kw) for kw in ['CREATE', 'ALTER', 'DROP', 'TRUNCATE']):
        return 'DDL'
    elif any(query_upper.startswith(kw) for kw in ['GRANT', 'REVOKE']):
        return 'DCL'
    elif any(query_upper.startswith(kw) for kw in ['BEGIN', 'COMMIT', 'ROLLBACK', 'SAVEPOINT']):
        return 'TCL'
    elif query_upper.startswith('EXPLAIN'):
        return 'EXPLAIN'
    elif query_upper.startswith('VACUUM') or query_upper.startswith('ANALYZE'):
        return 'MAINTENANCE'
    
    return 'OTHER'


def _estimate_complexity(query: str) -> str:
    """Estimate query complexity based on structure"""
    query_upper = query.upper()
    
    score = 0
    
    # Count joins
    join_count = query_upper.count('JOIN')
    score += join_count * 2
    
    # Count subqueries
    subquery_count = query_upper.count('SELECT') - 1
    score += subquery_count * 3
    
    # Check for complex operations
    if 'GROUP BY' in query_upper:
        score += 2
    if 'HAVING' in query_upper:
        score += 2
    if 'ORDER BY' in query_upper:
        score += 1
    if 'DISTINCT' in query_upper:
        score += 1
    if 'UNION' in query_upper or 'INTERSECT' in query_upper:
        score += 3
    if 'WITH' in query_upper:  # CTE
        score += 2
    if 'CASE' in query_upper:
        score += 1
    if 'COALESCE' in query_upper or 'NULLIF' in query_upper:
        score += 1
    
    # Window functions
    if any(fn in query_upper for fn in ['OVER(', 'OVER (', 'ROW_NUMBER', 'RANK(', 'DENSE_RANK', 'LAG(', 'LEAD(']):
        score += 3
    
    if score <= 2:
        return 'simple'
    elif score <= 6:
        return 'moderate'
    else:
        return 'complex'


def _build_query_analysis_system_prompt(engine: str) -> str:
    """Build system prompt for query analysis AI"""
    db_specific = ""
    if engine.lower().startswith('postgres'):
        db_specific = """
PostgreSQL-Specific Guidelines:
- Recommend using EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) for detailed analysis
- Consider PostgreSQL-specific features: CTEs, window functions, LATERAL joins
- Suggest appropriate index types: B-tree, Hash, GIN, GiST, BRIN based on data patterns
- Consider partial indexes for filtered queries
- Recommend covering indexes (INCLUDE clause) when beneficial
- Check for implicit type conversions that prevent index usage
- Consider parallel query execution for large scans
- Suggest VACUUM/ANALYZE if statistics might be stale
"""
    elif 'mysql' in engine.lower():
        db_specific = """
MySQL-Specific Guidelines:
- Recommend using EXPLAIN ANALYZE for detailed analysis
- Consider MySQL-specific features: derived tables, optimizer hints
- Suggest appropriate index types: B-tree, Hash (MEMORY tables), FULLTEXT, SPATIAL
- Consider covering indexes and index condition pushdown
- Check for implicit type conversions that prevent index usage
- Recommend ANALYZE TABLE if statistics might be stale
- Consider query cache implications (if enabled)
"""
    
    return f"""You are a senior database performance engineer specializing in SQL query optimization.
Your task is to analyze SQL queries and provide actionable recommendations.

{db_specific}

Analysis Guidelines:
1. IDENTIFY issues: sequential scans, missing indexes, inefficient joins, N+1 patterns
2. CLASSIFY the query workload: OLTP (simple, fast), OLAP (complex, analytical), or Mixed
3. PRIORITIZE recommendations by impact: critical > high > medium > low
4. PROVIDE specific, actionable recommendations with SQL examples
5. SUGGEST query rewrites when the original is inefficient
6. RECOMMEND indexes with exact CREATE INDEX statements

Output Format:
Return a JSON object with this structure:
{{
  "classification": "OLTP|OLAP|DDL|DML|OTHER",
  "complexity": "simple|moderate|complex",
  "issues": ["issue1", "issue2"],
  "recommendations": ["rec1", "rec2"],
  "rewrite_suggestion": "SELECT ... (rewritten query)" or null,
  "index_suggestions": ["CREATE INDEX idx_name ON table(col1, col2)"],
  "estimated_improvement": "50-70% faster" or null,
  "priority": "critical|high|medium|low"
}}

IMPORTANT:
- Do NOT include any sensitive data (IPs, passwords, real table names with PII)
- Focus on query structure and patterns, not specific data values
- Be concise but specific in recommendations
- Always provide CREATE INDEX statements, not just "add an index"
"""


def _build_batch_analysis_prompt(queries: List[QueryInfo], engine: str) -> str:
    """Build prompt for batch query analysis"""
    
    queries_text = []
    for i, q in enumerate(queries[:20], 1):  # Limit to 20 queries
        normalized = _normalize_query(q.query)
        stats = []
        if q.calls:
            stats.append(f"calls={q.calls}")
        if q.mean_time_ms:
            stats.append(f"avg={q.mean_time_ms:.2f}ms")
        if q.max_time_ms:
            stats.append(f"max={q.max_time_ms:.2f}ms")
        if q.rows:
            stats.append(f"rows={q.rows}")
        
        stats_str = f" [{', '.join(stats)}]" if stats else ""
        queries_text.append(f"Q{i}{stats_str}:\n{normalized[:500]}")
    
    return f"""Analyze these {len(queries)} SQL queries from a {engine} database.

Queries:
{chr(10).join(queries_text)}

For each query, provide analysis in JSON format. Then provide:
1. Overall workload classification (OLTP/OLAP/Mixed)
2. Top 5 most impactful recommendations across all queries
3. Common patterns and anti-patterns detected

Return as JSON:
{{
  "results": [
    {{
      "query_number": 1,
      "classification": "...",
      "complexity": "...",
      "issues": [...],
      "recommendations": [...],
      "rewrite_suggestion": "..." or null,
      "index_suggestions": [...],
      "estimated_improvement": "..." or null,
      "priority": "..."
    }}
  ],
  "workload_classification": "OLTP|OLAP|Mixed",
  "top_recommendations": ["rec1", "rec2", ...],
  "common_patterns": ["pattern1", "pattern2"],
  "anti_patterns": ["anti1", "anti2"]
}}
"""


def _build_single_query_deep_analysis_prompt(
    query: str,
    explain_plan: Optional[str],
    table_schemas: Optional[Dict[str, Any]],
    current_indexes: Optional[List[str]],
    engine: str
) -> str:
    """Build prompt for deep single query analysis"""
    
    context_parts = [f"Query:\n{_normalize_query(query)}"]
    
    if explain_plan:
        # Sanitize explain plan (remove any IPs or sensitive info)
        safe_plan = sanitize_text(explain_plan)
        context_parts.append(f"\nEXPLAIN Output:\n{safe_plan[:3000]}")
    
    if table_schemas:
        safe_schemas = sanitize_dict_for_ai(table_schemas)
        context_parts.append(f"\nTable Schemas:\n{json.dumps(safe_schemas, indent=2)[:2000]}")
    
    if current_indexes:
        context_parts.append(f"\nExisting Indexes:\n" + "\n".join(current_indexes[:20]))
    
    return f"""Perform a deep analysis of this {engine} query.

{chr(10).join(context_parts)}

Provide comprehensive analysis including:
1. Query structure breakdown
2. Execution plan interpretation (if provided)
3. Identified bottlenecks
4. Step-by-step optimization recommendations
5. Multiple rewrite options with trade-offs
6. Specific index recommendations with CREATE statements
7. Estimated improvements for each optimization
8. Warnings about potential issues

Return as JSON:
{{
  "analysis": {{
    "query_type": "...",
    "tables_involved": [...],
    "join_strategy": "...",
    "filter_conditions": [...],
    "aggregations": [...],
    "ordering": "..."
  }},
  "explain_interpretation": "..." or null,
  "bottlenecks": ["bottleneck1", "bottleneck2"],
  "optimization_steps": [
    {{"step": 1, "action": "...", "reason": "...", "impact": "high|medium|low"}}
  ],
  "rewrite_options": [
    {{"option": "...", "query": "...", "trade_off": "..."}}
  ],
  "index_recommendations": [
    {{"index": "CREATE INDEX ...", "reason": "...", "impact": "..."}}
  ],
  "estimated_improvements": {{
    "with_indexes": "...",
    "with_rewrite": "...",
    "combined": "..."
  }},
  "warnings": ["warning1", "warning2"]
}}
"""


def _call_ai_for_query_analysis(prompt: str, system_prompt: str) -> Dict[str, Any]:
    """Call OpenRouter API for query analysis"""
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {"error": "AI integration not configured"}
    
    temperature = float(os.getenv("OPENROUTER_TEMPERATURE", "0.2"))
    
    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "max_tokens": int(os.getenv("OPENROUTER_MAX_TOKENS", "4096")),
    }
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    
    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    headers["X-Title"] = os.getenv("OPENROUTER_TITLE", "dbOne Query Performance AI")
    
    url = _get_openrouter_api_url()
    
    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=60)
    except Exception as e:
        logger.error(f"Error calling OpenRouter API: {e}")
        return {"error": f"Failed to contact AI service: {e}"}
    
    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or str(err_json)
        except Exception:
            err_msg = resp.text or f"HTTP {resp.status_code}"
        return {"error": f"AI service error: {err_msg}"}
    
    try:
        data = resp.json()
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "{}")
        return json.loads(content)
    except Exception as e:
        logger.error(f"Failed to parse AI response: {e}")
        return {"error": f"Failed to parse AI response: {e}"}


def _get_slow_queries_mysql(
    cluster: Cluster,
    primary_node: Node,
    threshold_ms: float,
    limit: int,
    db: Session
) -> List[QueryInfo]:
    """Fetch slow queries from MySQL/MariaDB/Percona performance_schema.events_statements_summary_by_digest."""
    from urllib.parse import urlparse, unquote_plus
    from ..services.connection_manager import get_cluster_connection_string

    cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=True)
    if not conn_string:
        conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
    if not conn_string:
        logger.warning(f"No MySQL connection string for cluster {cluster.id}")
        return []

    parsed = urlparse(conn_string)
    if not parsed.hostname:
        return []
    mysql_host = primary_node.ip if primary_node and getattr(primary_node, "ip", None) else parsed.hostname
    mysql_port = parsed.port or 3306
    mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
    mysql_password = unquote_plus(parsed.password) if parsed.password else ""
    mysql_database = (parsed.path or "").strip("/") or "mysql"

    queries = []
    try:
        import pymysql
        conn = pymysql.connect(
            host=mysql_host,
            port=mysql_port,
            user=mysql_user,
            password=mysql_password,
            database=mysql_database,
            connect_timeout=10,
            read_timeout=30,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
                row = cur.fetchone()
                if not row or (row.get("Value") or "").upper() != "ON":
                    logger.warning("MySQL performance_schema is not enabled")
                    return []
                # Timer columns are in picoseconds (1e12 per second). Divide by 1e9 for ms.
                cur.execute("""
                    SELECT
                        DIGEST as digest_id,
                        DIGEST_TEXT as query_text,
                        COUNT_STAR as calls,
                        SUM_TIMER_WAIT / 1e9 as total_time_ms,
                        AVG_TIMER_WAIT / 1e9 as mean_time_ms,
                        MAX_TIMER_WAIT / 1e9 as max_time_ms,
                        SUM_ROWS_SENT as rows_executed
                    FROM performance_schema.events_statements_summary_by_digest
                    WHERE DIGEST_TEXT IS NOT NULL AND DIGEST_TEXT != ''
                      AND AVG_TIMER_WAIT / 1e9 >= %s
                      AND DIGEST_TEXT NOT LIKE '%%performance_schema%%'
                      AND DIGEST_TEXT NOT LIKE 'SHOW %%'
                    ORDER BY AVG_TIMER_WAIT DESC
                    LIMIT %s
                """, (threshold_ms, limit))
                for row in cur.fetchall():
                    query_text = (row.get("query_text") or "").strip()
                    if not query_text:
                        continue
                    queries.append(QueryInfo(
                        queryid=row.get("digest_id"),
                        query=query_text[:5000],
                        calls=row.get("calls"),
                        total_time_ms=float(row.get("total_time_ms") or 0),
                        mean_time_ms=float(row.get("mean_time_ms") or 0),
                        max_time_ms=float(row.get("max_time_ms") or 0),
                        rows=row.get("rows_executed"),
                    ))
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"Error fetching MySQL slow queries: {e}")
    return queries


def _get_slow_queries_from_cluster(
    cluster: Cluster,
    primary_node: Node,
    threshold_ms: float,
    limit: int,
    db: Session
) -> List[QueryInfo]:
    """Fetch slow queries from pg_stat_statements (PostgreSQL)"""
    # Load nodes for endpoint extraction
    cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    
    host, port = _extract_primary_endpoint(cluster)
    if not host:
        logger.warning(f"No endpoint found for cluster {cluster.id}")
        return []
    
    username, password, database_name = _resolve_postgres_credentials(cluster, db)
    effective_port = port or 5432
    
    conn_str = f"postgresql://{username}:{password}@{host}:{effective_port}/{database_name}"
    
    queries = []
    
    try:
        from sqlalchemy import create_engine, text
        engine = create_engine(conn_str, connect_args={"connect_timeout": 10})
        
        with engine.connect() as conn:
            # Check if pg_stat_statements exists
            check_result = conn.execute(text(
                "SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements')"
            ))
            if not check_result.scalar():
                logger.warning("pg_stat_statements not installed")
                return []
            
            # Fetch slow queries
            result = conn.execute(text(f"""
                SELECT 
                    queryid::text,
                    query,
                    calls,
                    total_exec_time as total_time_ms,
                    mean_exec_time as mean_time_ms,
                    max_exec_time as max_time_ms,
                    rows
                FROM pg_stat_statements
                WHERE mean_exec_time >= :threshold
                  AND query NOT LIKE '%pg_stat_statements%'
                  AND query NOT LIKE 'COMMIT%'
                  AND query NOT LIKE 'BEGIN%'
                ORDER BY mean_exec_time DESC
                LIMIT :limit
            """), {"threshold": threshold_ms, "limit": limit})
            
            for row in result:
                queries.append(QueryInfo(
                    queryid=row[0],
                    query=row[1] or "",
                    calls=row[2],
                    total_time_ms=row[3],
                    mean_time_ms=row[4],
                    max_time_ms=row[5],
                    rows=row[6],
                ))
    except Exception as e:
        logger.error(f"Error fetching slow queries: {e}")
    
    return queries


# ============================================================================
# API Endpoints
# ============================================================================

@router.post("/analyze/batch", response_model=BatchAnalysisResponse)
async def analyze_queries_batch(
    cluster_id: str,
    request: BatchAnalysisRequest,
    db: Session = Depends(get_db),
) -> BatchAnalysisResponse:
    """
    Analyze multiple queries in batch using AI.
    
    Provides:
    - Classification for each query (OLTP/OLAP/etc)
    - Issues and recommendations
    - Query rewrite suggestions
    - Index recommendations
    - Overall workload classification
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration not configured. Set OPENROUTER_API_KEY to enable."
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine = cluster.engine or "postgresql"
    
    # Build and send AI request
    system_prompt = _build_query_analysis_system_prompt(engine)
    user_prompt = _build_batch_analysis_prompt(request.queries, engine)
    
    ai_result = _call_ai_for_query_analysis(user_prompt, system_prompt)
    record_ai_usage(db, org, ai_result if isinstance(ai_result, dict) else {"success": True, "usage": None})
    
    if "error" in ai_result:
        raise HTTPException(status_code=502, detail=ai_result["error"])
    
    # Parse results
    results = []
    for i, q in enumerate(request.queries):
        ai_query_result = {}
        if "results" in ai_result and i < len(ai_result["results"]):
            ai_query_result = ai_result["results"][i]
        
        results.append(QueryAnalysisResult(
            query=_normalize_query(q.query)[:500],
            queryid=q.queryid,
            classification=ai_query_result.get("classification", _classify_query_type(q.query)),
            complexity=ai_query_result.get("complexity", _estimate_complexity(q.query)),
            issues=ai_query_result.get("issues", []),
            recommendations=ai_query_result.get("recommendations", []),
            rewrite_suggestion=ai_query_result.get("rewrite_suggestion") if request.include_rewrites else None,
            index_suggestions=ai_query_result.get("index_suggestions", []) if request.include_indexes else [],
            estimated_improvement=ai_query_result.get("estimated_improvement"),
            priority=ai_query_result.get("priority", "medium"),
        ))
    
    # Build summary
    priority_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    classification_counts = {}
    for r in results:
        priority_counts[r.priority] = priority_counts.get(r.priority, 0) + 1
        classification_counts[r.classification] = classification_counts.get(r.classification, 0) + 1
    
    return BatchAnalysisResponse(
        cluster_id=str(cluster_id),
        engine=engine,
        analyzed_at=datetime.now(timezone.utc).isoformat(),
        total_queries=len(request.queries),
        results=results,
        summary={
            "by_priority": priority_counts,
            "by_classification": classification_counts,
            "common_patterns": ai_result.get("common_patterns", []),
            "anti_patterns": ai_result.get("anti_patterns", []),
        },
        workload_classification=ai_result.get("workload_classification", "Mixed"),
        top_recommendations=ai_result.get("top_recommendations", [])[:5],
    )


@router.get("/analyze/auto", response_model=AutoAnalysisResponse)
async def auto_analyze_slow_queries(
    cluster_id: str,
    threshold_ms: float = Query(100.0, description="Minimum average execution time in ms"),
    limit: int = Query(10, description="Maximum number of queries to analyze"),
    db: Session = Depends(get_db),
) -> AutoAnalysisResponse:
    """
    Automatically detect and analyze slow queries from pg_stat_statements.
    
    This endpoint:
    1. Fetches queries exceeding the threshold from pg_stat_statements
    2. Analyzes each query with AI
    3. Provides prioritized recommendations
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration not configured. Set OPENROUTER_API_KEY to enable."
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres")
    is_mysql_family = any(x in engine_lower for x in ("mysql", "mariadb", "percona"))
    if not is_postgres and not is_mysql_family:
        raise HTTPException(
            status_code=400,
            detail="Auto analysis supported for PostgreSQL and MySQL/MariaDB/Percona clusters only"
        )

    # Find primary node
    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    if not primary_node:
        primary_node = db.query(Node).filter(Node.cluster_id == cluster_id).first()
    if not primary_node:
        raise HTTPException(status_code=404, detail="No nodes found for cluster")

    # Fetch slow queries (PostgreSQL: pg_stat_statements; MySQL/MariaDB/Percona: performance_schema)
    if is_mysql_family:
        slow_queries = _get_slow_queries_mysql(cluster, primary_node, threshold_ms, limit, db)
    else:
        slow_queries = _get_slow_queries_from_cluster(
            cluster, primary_node, threshold_ms, limit, db
        )
    
    if not slow_queries:
        return AutoAnalysisResponse(
            cluster_id=str(cluster_id),
            engine=cluster.engine or "postgresql",
            analyzed_at=datetime.now(timezone.utc).isoformat(),
            slow_queries_found=0,
            threshold_ms=threshold_ms,
            results=[],
            summary={"message": "No slow queries found above threshold"},
            immediate_actions=[],
            long_term_recommendations=["Continue monitoring query performance"],
        )
    
    # Analyze with AI
    system_prompt = _build_query_analysis_system_prompt(cluster.engine or "postgresql")
    user_prompt = _build_batch_analysis_prompt(slow_queries, cluster.engine or "postgresql")
    
    ai_result = _call_ai_for_query_analysis(user_prompt, system_prompt)
    record_ai_usage(db, org, ai_result if isinstance(ai_result, dict) else {"success": True, "usage": None})
    
    if "error" in ai_result:
        raise HTTPException(status_code=502, detail=ai_result["error"])
    
    # Parse results
    results = []
    immediate_actions = []
    
    for i, q in enumerate(slow_queries):
        ai_query_result = {}
        if "results" in ai_result and i < len(ai_result["results"]):
            ai_query_result = ai_result["results"][i]
        
        result = QueryAnalysisResult(
            query=_normalize_query(q.query)[:500],
            queryid=q.queryid,
            classification=ai_query_result.get("classification", _classify_query_type(q.query)),
            complexity=ai_query_result.get("complexity", _estimate_complexity(q.query)),
            issues=ai_query_result.get("issues", []),
            recommendations=ai_query_result.get("recommendations", []),
            rewrite_suggestion=ai_query_result.get("rewrite_suggestion"),
            index_suggestions=ai_query_result.get("index_suggestions", []),
            estimated_improvement=ai_query_result.get("estimated_improvement"),
            priority=ai_query_result.get("priority", "medium"),
        )
        results.append(result)
        
        # Collect immediate actions for critical/high priority
        if result.priority in ("critical", "high"):
            for idx_sug in result.index_suggestions[:2]:
                if idx_sug not in immediate_actions:
                    immediate_actions.append(idx_sug)
    
    # Build summary
    total_time = sum(q.total_time_ms or 0 for q in slow_queries)
    avg_time = sum(q.mean_time_ms or 0 for q in slow_queries) / len(slow_queries) if slow_queries else 0
    
    return AutoAnalysisResponse(
        cluster_id=str(cluster_id),
        engine=cluster.engine or "postgresql",
        analyzed_at=datetime.now(timezone.utc).isoformat(),
        slow_queries_found=len(slow_queries),
        threshold_ms=threshold_ms,
        results=results,
        summary={
            "total_execution_time_ms": total_time,
            "average_execution_time_ms": avg_time,
            "critical_count": sum(1 for r in results if r.priority == "critical"),
            "high_count": sum(1 for r in results if r.priority == "high"),
            "workload_type": ai_result.get("workload_classification", "Mixed"),
        },
        immediate_actions=immediate_actions[:5],
        long_term_recommendations=ai_result.get("top_recommendations", [])[:5],
    )


@router.post("/analyze/deep", response_model=SingleQueryAnalysisResponse)
async def deep_analyze_query(
    cluster_id: str,
    request: SingleQueryAnalysisRequest,
    db: Session = Depends(get_db),
) -> SingleQueryAnalysisResponse:
    """
    Perform deep analysis of a single query with optional EXPLAIN plan.
    
    Provides:
    - Detailed query structure breakdown
    - EXPLAIN plan interpretation
    - Multiple optimization options
    - Specific index recommendations
    - Estimated improvements
    """
    if not is_ai_enabled():
        raise HTTPException(
            status_code=503,
            detail="AI integration not configured. Set OPENROUTER_API_KEY to enable."
        )

    from ..services.ai_access import gate_ai, record_ai_usage
    org = gate_ai(db, cluster_id)
    
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")
    
    engine = cluster.engine or "postgresql"
    
    # Build and send AI request
    system_prompt = _build_query_analysis_system_prompt(engine)
    user_prompt = _build_single_query_deep_analysis_prompt(
        request.query,
        request.explain_plan,
        request.table_schemas,
        request.current_indexes,
        engine
    )
    
    ai_result = _call_ai_for_query_analysis(user_prompt, system_prompt)
    record_ai_usage(db, org, ai_result if isinstance(ai_result, dict) else {"success": True, "usage": None})
    
    if "error" in ai_result:
        raise HTTPException(status_code=502, detail=ai_result["error"])
    
    return SingleQueryAnalysisResponse(
        query=_normalize_query(request.query)[:1000],
        analysis=ai_result.get("analysis", {}),
        explain_interpretation=ai_result.get("explain_interpretation"),
        bottlenecks=ai_result.get("bottlenecks", []),
        optimization_steps=ai_result.get("optimization_steps", []),
        rewrite_options=ai_result.get("rewrite_options", []),
        index_recommendations=ai_result.get("index_recommendations", []),
        estimated_improvements=ai_result.get("estimated_improvements", {}),
        warnings=ai_result.get("warnings", []),
    )


@router.get("/workload/classification")
async def get_workload_classification(
    cluster_id: str,
    sample_size: int = Query(50, description="Number of queries to sample"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Analyze the overall workload pattern of the cluster.
    
    Returns:
    - Workload classification (OLTP/OLAP/Mixed)
    - Query type distribution
    - Complexity distribution
    - Recommendations for workload optimization
    """
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail=f"Cluster {cluster_id} not found")

    engine_lower = (cluster.engine or "").lower()
    is_postgres = engine_lower.startswith("postgres")
    is_mysql_family = any(x in engine_lower for x in ("mysql", "mariadb", "percona"))
    if not is_postgres and not is_mysql_family:
        raise HTTPException(
            status_code=400,
            detail="Workload classification supported for PostgreSQL and MySQL/MariaDB/Percona only"
        )

    cluster.nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    if not cluster.nodes:
        raise HTTPException(status_code=404, detail="No nodes found for cluster")

    primary_node = db.query(Node).filter(
        Node.cluster_id == cluster_id,
        Node.role.in_(["primary", "master", "leader"])
    ).first()
    if not primary_node:
        primary_node = cluster.nodes[0]

    queries = []
    no_queries_message = "No queries found in pg_stat_statements"

    if is_mysql_family:
        from urllib.parse import urlparse, unquote_plus
        from ..services.connection_manager import get_cluster_connection_string

        conn_string = get_cluster_connection_string(
            cluster, primary_node, "mysql", db, use_monitoring_user=True
        )
        if not conn_string:
            conn_string = get_cluster_connection_string(cluster, primary_node, "mysql", db, use_monitoring_user=False)
        if not conn_string:
            return {
                "cluster_id": str(cluster_id),
                "classification": "unknown",
                "message": "Cannot get MySQL connection for cluster",
            }
        parsed = urlparse(conn_string)
        mysql_host = primary_node.ip if primary_node and getattr(primary_node, "ip", None) else (parsed.hostname or "")
        mysql_port = parsed.port or 3306
        mysql_user = unquote_plus(parsed.username) if parsed.username else "root"
        mysql_password = unquote_plus(parsed.password) if parsed.password else ""
        mysql_database = (parsed.path or "").strip("/") or "mysql"
        no_queries_message = "No queries found in performance_schema"
        try:
            import pymysql
            conn = pymysql.connect(
                host=mysql_host,
                port=mysql_port,
                user=mysql_user,
                password=mysql_password,
                database=mysql_database,
                connect_timeout=10,
                read_timeout=30,
                cursorclass=pymysql.cursors.DictCursor,
            )
            try:
                with conn.cursor() as cur:
                    cur.execute("SHOW VARIABLES LIKE 'performance_schema'")
                    row = cur.fetchone()
                    if not row or (row.get("Value") or "").upper() != "ON":
                        return {
                            "cluster_id": str(cluster_id),
                            "classification": "unknown",
                            "message": "MySQL performance_schema is not enabled",
                        }
                    cur.execute("""
                        SELECT DIGEST_TEXT as query_text, COUNT_STAR as calls,
                               AVG_TIMER_WAIT / 1e9 as mean_time_ms, SUM_ROWS_SENT as rows_executed
                        FROM performance_schema.events_statements_summary_by_digest
                        WHERE DIGEST_TEXT IS NOT NULL AND DIGEST_TEXT != ''
                          AND DIGEST_TEXT NOT LIKE %s AND DIGEST_TEXT NOT LIKE %s
                        ORDER BY COUNT_STAR DESC
                        LIMIT %s
                    """, ("%performance_schema%", "SHOW %", sample_size))
                    for row in cur.fetchall():
                        query_text = (row.get("query_text") or "").strip()
                        if not query_text:
                            continue
                        queries.append({
                            "query": query_text[:5000],
                            "calls": row.get("calls") or 0,
                            "mean_time_ms": float(row.get("mean_time_ms") or 0),
                            "rows": row.get("rows_executed"),
                        })
            finally:
                conn.close()
        except Exception as e:
            logger.error(f"Error fetching MySQL workload queries: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to fetch queries: {e}")
    else:
        host, port = _extract_primary_endpoint(cluster)
        if not host:
            raise HTTPException(status_code=500, detail="Cannot extract endpoint for cluster")
        username, password, database_name = _resolve_postgres_credentials(cluster, db)
        effective_port = port or 5432
        conn_str = f"postgresql://{username}:{password}@{host}:{effective_port}/{database_name}"
        try:
            from sqlalchemy import create_engine, text
            engine_db = create_engine(conn_str, connect_args={"connect_timeout": 10})
            with engine_db.connect() as conn:
                result = conn.execute(text("""
                    SELECT query, calls, mean_exec_time, rows
                    FROM pg_stat_statements
                    WHERE query NOT LIKE '%pg_stat_statements%'
                    ORDER BY calls DESC
                    LIMIT :limit
                """), {"limit": sample_size})
                for row in result:
                    queries.append({
                        "query": row[0],
                        "calls": row[1],
                        "mean_time_ms": row[2],
                        "rows": row[3],
                    })
        except Exception as e:
            logger.error(f"Error fetching queries: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to fetch queries: {e}")

    if not queries:
        return {
            "cluster_id": str(cluster_id),
            "classification": "unknown",
            "message": no_queries_message,
        }
    
    # Classify queries locally (fast, no AI needed)
    type_counts = {}
    complexity_counts = {"simple": 0, "moderate": 0, "complex": 0}
    total_calls = 0
    read_calls = 0
    write_calls = 0
    
    for q in queries:
        query_type = _classify_query_type(q["query"])
        complexity = _estimate_complexity(q["query"])
        
        type_counts[query_type] = type_counts.get(query_type, 0) + q["calls"]
        complexity_counts[complexity] += q["calls"]
        total_calls += q["calls"]
        
        if query_type in ("OLTP", "OLAP"):
            read_calls += q["calls"]
        elif query_type.startswith("DML"):
            write_calls += q["calls"]
    
    # Determine workload type
    read_ratio = read_calls / total_calls if total_calls > 0 else 0
    complex_ratio = complexity_counts["complex"] / total_calls if total_calls > 0 else 0
    
    if complex_ratio > 0.3:
        workload = "OLAP"
    elif read_ratio > 0.8 and complex_ratio < 0.1:
        workload = "OLTP"
    else:
        workload = "Mixed"
    
    # Generate recommendations based on workload
    recommendations = []
    if workload == "OLTP":
        recommendations = [
            "Optimize for low latency with connection pooling (PgBouncer)",
            "Use covering indexes for frequently accessed columns",
            "Consider read replicas for read scaling",
            "Keep transactions short to reduce lock contention",
        ]
    elif workload == "OLAP":
        recommendations = [
            "Consider columnar storage extensions (e.g., Citus, TimescaleDB)",
            "Use parallel query execution (max_parallel_workers_per_gather)",
            "Implement materialized views for complex aggregations",
            "Consider partitioning large tables by date/time",
        ]
    else:
        recommendations = [
            "Separate OLTP and OLAP workloads if possible",
            "Use read replicas for analytical queries",
            "Implement query routing based on query type",
            "Monitor and optimize both read and write paths",
        ]
    
    return {
        "cluster_id": str(cluster_id),
        "analyzed_at": datetime.now(timezone.utc).isoformat(),
        "classification": workload,
        "confidence": "high" if abs(read_ratio - 0.5) > 0.3 else "medium",
        "statistics": {
            "total_queries_sampled": len(queries),
            "total_calls": total_calls,
            "read_write_ratio": f"{read_ratio:.1%} read / {1-read_ratio:.1%} write",
            "by_type": type_counts,
            "by_complexity": complexity_counts,
        },
        "recommendations": recommendations,
    }
