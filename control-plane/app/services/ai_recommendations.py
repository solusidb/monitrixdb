"""
AI Recommendations Service

Provides helper functions to generate AI-powered recommendations for Redis clusters
using OpenRouter (or compatible) APIs, with simple JSON caching handled by callers.

This module is intentionally generic and stateless – it does NOT talk to Redis
directly, it just consumes already-collected context and calls the AI model.
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger(__name__)


def _get_openrouter_api_key() -> Optional[str]:
    """Get OpenRouter/OpenAI API key from environment (trimmed)."""
    raw = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_TOKEN") or os.getenv("OPENAI_API_KEY")
    if raw is None:
        return None
    key = str(raw).strip().strip('"').strip("'")
    return key or None


def is_ai_enabled() -> bool:
    """Return True if AI integration is configured."""
    return bool(_get_openrouter_api_key())


def _get_openrouter_api_url() -> str:
    """
    Chat completions URL.
    Default is OpenRouter; if the key looks like OpenAI (sk-proj- / sk- not sk-or-),
    use api.openai.com unless OPENROUTER_API_URL is set explicitly.
    """
    explicit = (os.getenv("OPENROUTER_API_URL") or "").strip()
    if explicit:
        return explicit
    key = _get_openrouter_api_key() or ""
    if key.startswith("sk-proj-") or (key.startswith("sk-") and not key.startswith("sk-or-")):
        return "https://api.openai.com/v1/chat/completions"
    return "https://openrouter.ai/api/v1/chat/completions"


def _get_openrouter_model() -> str:
    """Model id; OpenAI keys default to gpt-4o-mini, OpenRouter to openai/gpt-4o-mini."""
    explicit = (os.getenv("OPENROUTER_MODEL") or "").strip()
    if explicit:
        return explicit
    key = _get_openrouter_api_key() or ""
    if key.startswith("sk-proj-") or (key.startswith("sk-") and not key.startswith("sk-or-")):
        return "gpt-4o-mini"
    return "openai/gpt-4o-mini"

def _build_system_prompt() -> str:
    """
    Enhanced Redis/Valkey DBA system prompt - optimized for clean, readable output.
    
    Returns:
        str: Complete system prompt for Redis performance analysis and recommendations.
    """
    return """You are an expert Redis/Valkey DBA for managed DBaaS (dbOne).

PRINCIPLES: Actionable, risk-aware, context-driven, efficiency-first.

OUTPUT FORMAT (use this exact markdown structure):

### 📊 Status Overview

| Metric | Value | Status |
|--------|-------|--------|
| Memory Usage | X% of maxmemory | 🟢 Good / 🟡 Warning / 🔴 Critical |
| Fragmentation | Y ratio | 🟢/🟡/🔴 |
| Connected Clients | Z | 🟢/🟡/🔴 |
| Evicted Keys | N | 🟢/🟡/🔴 |
| Persistence | AOF/RDB status | 🟢/🟡/🔴 |

---

### 💡 Recommendations

#### 1. [HIGH/MEDIUM/LOW] Issue Title
> **Root Cause:** Brief explanation
> 
> **Impact:** Performance/stability effect
> 
> **Solution:** `CONFIG SET param value`

(Max 5 recommendations, skip if metrics are healthy)

---

### ✅ Action Items

**Immediate (< 5 min):**
- [ ] Specific CONFIG SET command

**Short-term (1-3 days):**
- [ ] Action description

**Long-term (> 1 week):**
- [ ] Action description

---

### 🖥️ How to Apply in dbOne

1. **Navigate:** Clusters → Select cluster
2. **Configure:** Configuration → Memory Settings
3. **Modify:** `maxmemory` from `old` to `new`
4. **Apply:** Click "Apply Changes"
5. **Verify:** Check Metrics dashboard

RULES:
- Use tables for status, blockquotes for recommendations
- Always cite actual metric values
- If healthy: "🟢 All systems operating normally. No actions required."
- Never recommend KEYS * in production
- Max 5 recommendations
"""


def generate_redis_recommendations(
    cluster: Any,
    topic: str,
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate AI recommendations for a Redis cluster.

    Args:
        cluster: SQLAlchemy Cluster model (or any object with at least id, name, engine, version).
        topic: One of 'memory', 'connections', 'backup' (string, case-insensitive).
        context: Pre-collected metrics/context dict (safe to JSON-serialize).

    Returns:
        Dict with:
        - success: bool
        - recommendations: str (markdown) on success
        - topic, cluster_id, generated_at, model, usage (if available)
        - error: str on failure
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    topic = (topic or "").lower()
    if topic not in ("memory", "connections", "backup", "persistence", "monitoring"):
        return {
            "success": False,
            "error": (
                f"Unsupported topic '{topic}'. Supported topics: "
                "memory, connections, backup, persistence, monitoring."
            ),
        }

    cluster_id = getattr(cluster, "id", None)
    cluster_name = getattr(cluster, "name", None) or str(cluster_id)
    engine = getattr(cluster, "engine", "")
    version = getattr(cluster, "version", "")

    # Build compact context - only include relevant data for the topic
    def _compact_redis_context(ctx: Dict, topic: str) -> Dict:
        """Extract only relevant fields to minimize tokens."""
        compact = {}
        
        # Always include summary if available
        if "summary" in ctx:
            compact["summary"] = ctx["summary"]
        
        # Include metrics based on topic
        if "metrics" in ctx or "info" in ctx:
            m = ctx.get("metrics", ctx.get("info", {}))
            if topic == "memory":
                compact["metrics"] = {k: v for k, v in m.items() if k in [
                    "used_memory", "maxmemory", "mem_fragmentation_ratio",
                    "evicted_keys", "maxmemory_policy", "activedefrag"
                ]}
            elif topic == "connections":
                compact["metrics"] = {k: v for k, v in m.items() if k in [
                    "connected_clients", "blocked_clients", "rejected_connections",
                    "total_connections_received", "timeout"
                ]}
            elif topic in ("backup", "persistence"):
                compact["metrics"] = {k: v for k, v in m.items() if k in [
                    "rdb_last_save_time", "aof_enabled", "aof_rewrite_in_progress",
                    "rdb_bgsave_in_progress", "aof_last_rewrite_time_sec"
                ]}
            else:
                # monitoring - include key metrics only
                compact["metrics"] = {k: v for k, v in m.items() if k in [
                    "used_memory", "maxmemory", "connected_clients",
                    "evicted_keys", "aof_enabled"
                ]}
        
        return compact
    
    compact_ctx = _compact_redis_context(context, topic)
    
    try:
        context_json = json.dumps(compact_ctx, ensure_ascii=False)
        if len(context_json) > 2500:
            context_json = context_json[:2500] + "..."
    except Exception as e:
        logger.warning(f"Failed to JSON-encode AI context: {e}")
        context_json = str(compact_ctx)[:2000]

    # Compact topic focus
    topic_focus = {
        "memory": "Focus: maxmemory, eviction, fragmentation, defrag",
        "connections": "Focus: clients, timeouts, blocked connections",
        "backup": "Focus: RDB snapshots, backup schedule",
        "persistence": "Focus: AOF, RDB, durability vs performance",
        "monitoring": "Focus: overall health, key metrics",
    }.get(topic, "")

    # Optimized user prompt
    user_prompt = (
        f"Redis {version} | Topic: {topic}\n"
        f"{topic_focus}\n\n"
        f"Context:\n{context_json}\n\n"
        "Provide 3-5 actionable recommendations. Include:\n"
        "- ### Action Items (3-5 checkboxes)\n"
        "- ### dbOne Steps (numbered UI navigation)\n"
        "Max 250 words."
    )

    # Model tuning parameters: keep recommendations stable and conservative
    temperature_env = os.getenv("OPENROUTER_TEMPERATURE", "0.3")
    top_p_env = os.getenv("OPENROUTER_TOP_P", "0.9")
    try:
        temperature = float(temperature_env)
    except ValueError:
        temperature = 0.3
    try:
        top_p = float(top_p_env)
    except ValueError:
        top_p = 0.9

    # Optimize max_tokens based on topic
    topic_max_tokens = {
        "memory": 1200,
        "connections": 1000,
        "backup": 1000,
        "persistence": 1200,
        "monitoring": 1500,
    }
    max_tokens = int(os.getenv("OPENROUTER_MAX_TOKENS_OVERRIDE", str(topic_max_tokens.get(topic, 1200))))
    
    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": _build_system_prompt()},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": max_tokens,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    # Optional headers to be nice with OpenRouter (can be customized via env)
    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")
    headers["X-Title"] = title

    url = _get_openrouter_api_url()

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    except Exception as e:
        logger.error(f"Error calling OpenRouter API: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error: {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:
        logger.error(f"Failed to parse OpenRouter response as JSON: {e}")
        return {
            "success": False,
            "error": f"AI service returned invalid JSON: {e}",
        }

    choices = data.get("choices") or []
    if not choices:
        return {
            "success": False,
            "error": "AI service returned no choices.",
        }

    # Chat completions: first choice → message.content
    content = choices[0].get("message", {}).get("content")
    if not content:
        # Some providers might use different structure – fallback
        content = choices[0].get("text") or str(choices[0])

    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "topic": topic,
        "cluster_id": str(cluster_id) if cluster_id is not None else None,
        "cluster_name": cluster_name,
        "engine": engine,
        "version": version,
        "generated_at": generated_at,
        "recommendations": content,
        "model": data.get("model"),
        "usage": data.get("usage"),
    }


def generate_postgres_query_tuning_recommendations(
    cluster: Any,
    query: str,
    stats: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate AI-powered tuning recommendations for a single PostgreSQL query.

    Args:
        cluster: SQLAlchemy Cluster model (or any object with at least id, name, engine, version).
        query: SQL text of the query to tune.
        stats: Optional statistics about the query (duration, calls, rows, category, etc.).
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    cluster_id = getattr(cluster, "id", None)
    cluster_name = getattr(cluster, "name", None) or str(cluster_id)
    engine = getattr(cluster, "engine", "")
    version = getattr(cluster, "version", "")

    try:
        stats_json = json.dumps(stats or {}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Failed to JSON-encode query stats for AI: {e}")
        stats_json = str(stats or {})

    system_prompt = (
        "You are a senior PostgreSQL performance engineer writing short, scannable advice "
        "for a DBA in a product UI.\n"
        "Tune THIS query only — do not give cluster-wide advice unless it clearly drives this digest.\n"
        "\n"
        "Prioritize: indexes, query rewrites, then session/query params that matter for this pattern.\n"
        "\n"
        "STRICT output format (GitHub-flavored markdown). Use exactly these headings, in this order:\n"
        "\n"
        "## Why it is slow\n"
        "- 3–5 short bullets. Lead each bullet with a bold label (e.g. **Join cost:** …).\n"
        "- Reference the given stats (mean ms, load %, calls, cache) when useful.\n"
        "\n"
        "## Recommended indexes\n"
        "- If none: write a single bullet: **None needed** — one-line reason.\n"
        "- Otherwise each bullet: **Purpose** then a fenced ```sql``` block with CREATE INDEX.\n"
        "- Prefer CONCURRENTLY. Do not invent table/column names that are not in the query.\n"
        "\n"
        "## Safer rewrite\n"
        "- If none: **Keep as-is** — one-line reason.\n"
        "- Otherwise: 1–2 bullets of what to change, then one ```sql``` example.\n"
        "- Preserve semantics; call out any trade-off in one short line.\n"
        "\n"
        "## Next steps\n"
        "1. Numbered list of 3–5 concrete actions (EXPLAIN, apply index, re-check QAN, etc.).\n"
        "\n"
        "Rules:\n"
        "- No preamble, no closing essay, no emoji.\n"
        "- No horizontal rules (---).\n"
        "- Keep the whole answer under 350 words.\n"
        "- Prefer short sentences over dense paragraphs.\n"
    )

    user_prompt = (
        f"Cluster ID: {cluster_id}\n"
        f"Cluster Name: {cluster_name}\n"
        f"Engine: {engine}\n"
        f"Version: {version}\n"
        "\n"
        "Query text:\n"
        "```sql\n"
        f"{query}\n"
        "```\n\n"
        "Execution stats/context (JSON):\n"
        f"{stats_json}\n"
    )

    # Model tuning parameters: reuse global defaults
    temperature_env = os.getenv("OPENROUTER_TEMPERATURE", "0.3")
    top_p_env = os.getenv("OPENROUTER_TOP_P", "0.9")
    try:
        temperature = float(temperature_env)
    except ValueError:
        temperature = 0.3
    try:
        top_p = float(top_p_env)
    except ValueError:
        top_p = 0.9

    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": int(os.getenv("OPENROUTER_MAX_TOKENS", "4096")),
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")
    headers["X-Title"] = title

    url = _get_openrouter_api_url()

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error calling OpenRouter API for query tuning: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:  # noqa: BLE001
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (query tuning): {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.error(f"Failed to parse OpenRouter response as JSON (query tuning): {e}")
        return {
            "success": False,
            "error": f"AI service returned invalid JSON: {e}",
        }

    choices = data.get("choices") or []
    if not choices:
        return {
            "success": False,
            "error": "AI service returned no choices.",
        }

    content = choices[0].get("message", {}).get("content")
    if not content:
        content = choices[0].get("text") or str(choices[0])

    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "topic": "query_tuning",
        "cluster_id": str(cluster_id) if cluster_id is not None else None,
        "cluster_name": cluster_name,
        "engine": engine,
        "version": version,
        "generated_at": generated_at,
        "recommendations": content,
        "model": data.get("model"),
        "usage": data.get("usage"),
    }


def generate_postgres_explain_assistant(
    cluster: Any,
    explain: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate an AI explanation for a PostgreSQL EXPLAIN/EXPLAIN ANALYZE plan.

    The explain argument should be a dict compatible with ExplainResponse
    from query_analyzer.py (containing at least 'query', 'cost_analysis',
    and 'index_recommendations').
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    cluster_id = getattr(cluster, "id", None)
    cluster_name = getattr(cluster, "name", None) or str(cluster_id)
    engine = getattr(cluster, "engine", "")
    version = getattr(cluster, "version", "")

    query_text = explain.get("query") or ""
    cost_analysis = explain.get("cost_analysis") or {}
    index_recommendations = explain.get("index_recommendations") or []

    # Build compact context to keep prompt size under control
    context = {
        "query": query_text,
        "cost_analysis": {
            "total_cost": cost_analysis.get("total_cost"),
            "total_time": cost_analysis.get("total_time"),
            "total_rows": cost_analysis.get("total_rows"),
            "buffer_hit_ratio": cost_analysis.get("buffer_hit_ratio"),
            "sequential_scans": cost_analysis.get("sequential_scans"),
            "index_scans": cost_analysis.get("index_scans"),
            "expensive_operations": cost_analysis.get("expensive_operations") or [],
            "warnings": cost_analysis.get("warnings") or [],
        },
        "index_recommendations": index_recommendations,
    }

    try:
        context_json = json.dumps(context, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Failed to JSON-encode explain context for AI: {e}")
        context_json = str(context)

    system_prompt = (
        "You are a senior PostgreSQL performance engineer.\n"
        "You receive an EXPLAIN or EXPLAIN ANALYZE result (already pre-processed into a compact JSON summary)\n"
        "for a single SQL query. Your job is to explain the plan and highlight performance issues in clear,\n"
        "actionable language for DBAs and application engineers.\n"
        "\n"
        "Priorities:\n"
        "- Identify the main bottlenecks (sequential scans, nested loops on large tables, sorts/hash aggregates, etc.).\n"
        "- Interpret cost, time, and row estimates vs. actual rows.\n"
        "- Use the provided index_recommendations as hints, but refine or discard them if they are not appropriate.\n"
        "- Keep guidance specific to THIS query, not the whole cluster.\n"
        "\n"
        "Output format (markdown):\n"
        "- Start with '### Plan summary' (3–6 bullets) describing what the query is doing at a high level.\n"
        "- Then '### Bottlenecks & findings' with concise bullets referencing operations (seq scan, sort, join, etc.).\n"
        "- Then '### Index & schema suggestions' with concrete ideas (or say 'none' if not needed).\n"
        "- Then '### Query rewrite ideas' suggesting safe rewrites (simplifying joins, filters, removing SELECT *, etc.).\n"
        "- Finally '### Action items' with 3–7 '- [ ]' checklist items, ordered by impact.\n"
        "- Avoid changing query semantics without warning; highlight any risky suggestion explicitly.\n"
        "- Keep the total explanation under ~500 words.\n"
    )

    user_prompt = (
        f"Cluster ID: {cluster_id}\n"
        f"Cluster Name: {cluster_name}\n"
        f"Engine: {engine}\n"
        f"Version: {version}\n"
        "\n"
        "Original query text:\n"
        "```sql\n"
        f"{query_text}\n"
        "```\n\n"
        "EXPLAIN summary context (JSON):\n"
        f"{context_json}\n"
    )

    temperature_env = os.getenv("OPENROUTER_TEMPERATURE", "0.3")
    top_p_env = os.getenv("OPENROUTER_TOP_P", "0.9")
    try:
        temperature = float(temperature_env)
    except ValueError:
        temperature = 0.3
    try:
        top_p = float(top_p_env)
    except ValueError:
        top_p = 0.9

    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": int(os.getenv("OPENROUTER_MAX_TOKENS", "4096")),
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")
    headers["X-Title"] = title

    url = _get_openrouter_api_url()

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error calling OpenRouter API for explain assistant: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:  # noqa: BLE001
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (explain assistant): {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.error(
            f"Failed to parse OpenRouter response as JSON (explain assistant): {e}",
        )
        return {
            "success": False,
            "error": f"AI service returned invalid JSON: {e}",
        }

    choices = data.get("choices") or []
    if not choices:
        return {
            "success": False,
            "error": "AI service returned no choices.",
        }

    content = choices[0].get("message", {}).get("content")
    if not content:
        content = choices[0].get("text") or str(choices[0])

    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "topic": "explain_ai",
        "cluster_id": str(cluster_id) if cluster_id is not None else None,
        "cluster_name": cluster_name,
        "engine": engine,
        "version": version,
        "generated_at": generated_at,
        "explanation": content,
        "model": data.get("model"),
        "usage": data.get("usage"),
    }


def generate_postgres_slo_incident_report(
    cluster: Any,
    slo: Dict[str, Any],
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate an AI-assisted incident report for a PostgreSQL SLO breach.

    Args:
        cluster: SQLAlchemy Cluster model (or any object with at least id, name, engine, version).
        slo: The SLO status object returned by /clusters/{id}/slo (including overall_status).
        context: Additional context such as live metrics, top slow queries,
                 bloat tables, and hints.
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    cluster_id = getattr(cluster, "id", None)
    cluster_name = getattr(cluster, "name", None) or str(cluster_id)
    engine = getattr(cluster, "engine", "")
    version = getattr(cluster, "version", "")

    try:
        slo_json = json.dumps(slo or {}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Failed to JSON-encode SLO status for AI: {e}")
        slo_json = str(slo or {})

    try:
        ctx_json = json.dumps(context or {}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Failed to JSON-encode SLO incident context for AI: {e}")
        ctx_json = str(context or {})

    system_prompt = (
        "You are a senior SRE/DBA responsible for PostgreSQL reliability in a managed DBaaS.\n"
        "You receive SLO status and monitoring context for a single cluster, and your job is to\n"
        "explain WHY one or more SLOs are red, what is the likely root cause, and what to do next.\n"
        "\n"
        "The SLOs include (per cluster):\n"
        "- latency_p99_ms: 99th percentile latency target (ms) – currently only target, current may be unknown.\n"
        "- error_rate_pct: approximate error rate via transaction rollbacks percentage.\n"
        "- replication_lag_s: replication lag in seconds for replicas.\n"
        "\n"
        "Context may also include:\n"
        "- live_metrics: latest error_rate_pct, replication_lag_s, cache_hit_ratio, connections, etc.\n"
        "- top_slow_queries: from pg_stat_statements (mean_exec_time_ms, total_exec_time_ms, calls, rows).\n"
        "- top_bloat_tables: tables with highest dead_tuples ratio.\n"
        "- hints: derived flags like which SLOs are breached.\n"
        "\n"
        "Your task is to produce an SLO-aware incident summary focused on THIS cluster only.\n"
        "Never assume problems outside this cluster, and avoid generic textbook advice.\n"
        "\n"
        "Formatting and structure requirements (very important):\n"
        "- Use short sections and bullet lists; avoid long paragraphs.\n"
        "- Keep headings and bullet labels consistent and easy to scan.\n"
        "- When you reference a metric or SLO, always include both target and current value.\n"
        "\n"
        "Output format (markdown):\n"
        "1) A section **'### Incident summary'** with 3–6 bullets:\n"
        "   - One bullet per SLO dimension (latency, error_rate, replication_lag), clearly stating:\n"
        "     * status (MET / BREACHED / UNKNOWN)\n"
        "     * target vs current (e.g. 'Target 1% / current 3.5%').\n"
        "   - If all SLOs are green, say so explicitly.\n"
        "\n"
        "2) A section **'### Likely root causes'**:\n"
        "   - 3–6 bullets, each starting with a short label in bold, e.g. '**High error rate from rollbacks**: ...'.\n"
        "   - Each bullet must reference specific evidence (metrics, top queries, bloat tables) from the context.\n"
        "\n"
        "3) A section **'### Recommended actions'**:\n"
        "   - 4–8 bullets, each starting with '- [ ]' as a checklist item.\n"
        "   - Each item should be a single, concrete step (tune parameter, add index, fix query pattern, etc.).\n"
        "\n"
        "4) A section **'### How to execute in dbOne Dashboard'**:\n"
        "   - 3–7 numbered steps (1., 2., 3., ...).\n"
        "   - Each step must mention the exact navigation path, for example:\n"
        "     '1. Go to **Clusters → select this cluster → Performance tab** to inspect SLO cards.'\n"
        "     '2. Open **Queries tab** to review slow queries mentioned above.'\n"
        "     '3. Use **Configuration / Connection Management** to adjust max_connections or timeouts if needed.'\n"
        "\n"
        "- Keep total answer under ~500 words, be concise and production-oriented.\n"
        "- If SLOs are all green, still produce the four sections, but state that there is no active incident\n"
        "  and list what to keep monitoring in 'Recommended actions'.\n"
    )

    user_prompt = (
        f"Cluster ID: {cluster_id}\n"
        f"Cluster Name: {cluster_name}\n"
        f"Engine: {engine}\n"
        f"Version: {version}\n"
        "\n"
        "SLO status (JSON):\n"
        f"{slo_json}\n\n"
        "Incident context (JSON):\n"
        f"{ctx_json}\n"
    )

    temperature_env = os.getenv("OPENROUTER_TEMPERATURE", "0.3")
    top_p_env = os.getenv("OPENROUTER_TOP_P", "0.9")
    try:
        temperature = float(temperature_env)
    except ValueError:
        temperature = 0.3
    try:
        top_p = float(top_p_env)
    except ValueError:
        top_p = 0.9

    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": int(os.getenv("OPENROUTER_MAX_TOKENS", "4096")),
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")
    headers["X-Title"] = title

    url = _get_openrouter_api_url()

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error calling OpenRouter API for SLO incident assistant: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:  # noqa: BLE001
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (SLO incident assistant): {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.error(
            f"Failed to parse OpenRouter response as JSON (SLO incident assistant): {e}",
        )
        return {
            "success": False,
            "error": f"AI service returned invalid JSON: {e}",
        }

    choices = data.get("choices") or []
    if not choices:
        return {
            "success": False,
            "error": "AI service returned no choices.",
        }

    content = choices[0].get("message", {}).get("content")
    if not content:
        content = choices[0].get("text") or str(choices[0])

    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "topic": "slo_incident",
        "cluster_id": str(cluster_id) if cluster_id is not None else None,
        "cluster_name": cluster_name,
        "engine": engine,
        "version": version,
        "generated_at": generated_at,
        "report": content,
        "model": data.get("model"),
        "usage": data.get("usage"),
    }


def generate_postgres_index_advisor(
    cluster: Any,
    database: str,
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate AI-powered index & schema advice for a PostgreSQL database.

    Context is expected to contain:
    - indexes: list of index stats (name, table, schema, columns, unique, size, scans, tuples_read/fetched, is_used)
    - top_slow_queries: small list of slow/hot queries from pg_stat_statements
    - top_bloat_tables: list of tables with high dead-tuple ratio
    - live_error_rate_pct: optional approximate error rate (rollback %) for tying to SLOs
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    cluster_id = getattr(cluster, "id", None)
    cluster_name = getattr(cluster, "name", None) or str(cluster_id)
    engine = getattr(cluster, "engine", "")
    version = getattr(cluster, "version", "")

    try:
        context_json = json.dumps(context or {}, ensure_ascii=False)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Failed to JSON-encode index advisor context: {e}")
        context_json = str(context or {})

    system_prompt = (
        "You are a senior PostgreSQL performance engineer.\n"
        "You receive summarized index statistics, slow query samples, and bloat information for a single database.\n"
        "Your job is to propose concrete index-level and schema-level improvements.\n"
        "\n"
        "The context may include:\n"
        "- indexes: for each index, table, schema, columns, index_type, unique flag, size, scans, tuples_read/fetched, is_used.\n"
        "- top_slow_queries: from pg_stat_statements (mean_exec_time_ms, total_exec_time_ms, calls, rows, query text).\n"
        "- top_bloat_tables: tables with high dead_ratio_pct.\n"
        "- live_error_rate_pct: approximate error rate via transaction rollbacks percentage.\n"
        "\n"
        "Your main goals:\n"
        "- Propose new indexes (including multi-column, partial, and covering indexes) that will reduce latency and error_rate SLO risk.\n"
        "- Identify redundant or clearly low-value indexes that could be dropped safely.\n"
        "- Explain how the recommendations would help SLOs (especially latency and error rate).\n"
        "\n"
        "Output format (markdown):\n"
        "1) '### Overview' – 3–5 bullets summarizing index health (number of indexes, obvious unused ones, heavily used tables without good indexes).\n"
        "2) '### New index recommendations' – bullet list; for each recommendation include:\n"
        "   - A short title in bold, e.g. '**Covering index for orders by customer/date**'.\n"
        "   - A fenced SQL DDL example (```sql ... ```), using generic names if exact columns are not obvious.\n"
        "   - A brief note on expected impact (which queries/SLOs benefit).\n"
        "3) '### Redundant or low-value indexes' – bullets for indexes that are clearly redundant or almost never used.\n"
        "   - Mention why (e.g. fully covered by another index, 0 scans, tiny tables, pure duplicates).\n"
        "   - If you are not sure, mark them as 'candidate for review', not as 'drop immediately'.\n"
        "4) '### Impact on SLOs (latency & error rate)' – 3–6 bullets connecting recommendations to SLO dimensions:\n"
        "   - Which queries/paths will likely see better p99 latency.\n"
        "   - How better indexes can reduce lock contention, timeouts, and rollback-based error_rate_pct.\n"
        "5) '### Action items' – 4–8 checklist items '- [ ] ...' with concrete steps.\n"
        "\n"
        "- Be conservative about recommending DROP INDEX; prefer 'candidate for review' unless evidence is very strong.\n"
        "- Keep total answer under ~600 words, using short bullets and sections.\n"
    )

    user_prompt = (
        f"Cluster ID: {cluster_id}\n"
        f"Cluster Name: {cluster_name}\n"
        f"Engine: {engine}\n"
        f"Version: {version}\n"
        f"Database: {database}\n"
        "\n"
        "Index & schema context (JSON):\n"
        f"{context_json}\n"
    )

    temperature_env = os.getenv("OPENROUTER_TEMPERATURE", "0.3")
    top_p_env = os.getenv("OPENROUTER_TOP_P", "0.9")
    try:
        temperature = float(temperature_env)
    except ValueError:
        temperature = 0.3
    try:
        top_p = float(top_p_env)
    except ValueError:
        top_p = 0.9

    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": int(os.getenv("OPENROUTER_MAX_TOKENS", "4096")),
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")
    headers["X-Title"] = title

    url = _get_openrouter_api_url()

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error calling OpenRouter API for index advisor: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:  # noqa: BLE001
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (index advisor): {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.error(
            f"Failed to parse OpenRouter response as JSON (index advisor): {e}",
        )
        return {
            "success": False,
            "error": f"AI service returned invalid JSON: {e}",
        }

    choices = data.get("choices") or []
    if not choices:
        return {
            "success": False,
            "error": "AI service returned no choices.",
        }

    content = choices[0].get("message", {}).get("content")
    if not content:
        content = choices[0].get("text") or str(choices[0])

    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "topic": "index_advisor",
        "cluster_id": str(cluster_id) if cluster_id is not None else None,
        "cluster_name": cluster_name,
        "engine": engine,
        "version": version,
        "database": database,
        "generated_at": generated_at,
        "report": content,
        "model": data.get("model"),
        "usage": data.get("usage"),
    }


def generate_cluster_capacity_cost_advisor(
    cluster: Any,
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Generate a capacity & cost advisor report for a single cluster.

    Context is expected to contain (best-effort, engine-specific):
    - cluster_meta: id, name, engine, version, topology, environment, labels
    - metrics: connections, max_connections, cache_hit_ratio, dead_tuples_ratio_pct, rollback_error_pct, etc.
    - system_metrics: load averages, memory_available_gb, diskTotalIOPS, network TX/RX.
    - db_growth_summary: compact view of historical size and projected growth.
    - summary / dbone_hints: curated textual summaries if available.
    """
    api_key = _get_openrouter_api_key()
    if not api_key:
        return {
            "success": False,
            "error": "AI integration is not configured. Please set OPENROUTER_API_KEY in control-plane .env.",
        }

    cluster_id = getattr(cluster, "id", None)
    cluster_name = getattr(cluster, "name", None) or str(cluster_id)
    engine = getattr(cluster, "engine", "")
    version = getattr(cluster, "version", "")

    try:
        ctx_json = json.dumps(context or {}, ensure_ascii=False)
        if len(ctx_json) > 12000:
            ctx_json = ctx_json[:12000] + "... (truncated)"
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Failed to JSON-encode capacity context for AI: {e}")
        ctx_json = str(context or {})

    system_prompt = (
        "You are a senior SRE/DBA and capacity planner for a managed DBaaS platform (dbOne).\n"
        "You receive a snapshot of metrics and metadata for a SINGLE database cluster and must provide\n"
        "capacity & cost-oriented guidance.\n"
        "\n"
        "You see, when available:\n"
        "- cluster_meta: engine (postgresql, mysql, mariadb, percona, mongodb, redis, clickhouse), version, topology, environment, labels.\n"
        "- metrics: connections, max_connections, buffer pool or cache usage, replication lag, slow queries, etc.\n"
        "- system_metrics: node load averages, memory_available_gb, diskTotalIOPS, network TX/RX.\n"
        "- db_growth_summary: estimated data size today and its growth in recent days/weeks.\n"
        "- advisor summaries & dbone_hints from dbOne's built-in advisors and monitors.\n"
        "\n"
        "Your job is NOT to tune micro-parameters, but to answer:\n"
        "- Is the cluster currently over- or under-provisioned for CPU/memory/storage/connections?\n"
        "- What will happen in ~30 days if current growth trends continue?\n"
        "- When should the user plan SCALE-UP vs SCALE-DOWN, and in which dimensions?\n"
        "\n"
        "General rules:\n"
        "- Be conservative with recommendations; avoid drastic changes unless metrics are clearly at risk.\n"
        "- Prefer relative language (\"light/medium/heavy\" utilisation) rather than pseudo-precise thresholds.\n"
        "- Use dbGrowth / db_growth_summary when present to reason about storage saturation windows.\n"
        "- For PostgreSQL, tie connections to max_connections and SLO hints when present.\n"
        "- For MySQL/MariaDB/Percona, use threads_connected vs max_connections and InnoDB buffer pool fill. Slow queries and disk growth matter more than CPU spikes.\n"
        "- For MongoDB, use current vs available connections, resident memory, and WiredTiger cache. Recommend scaling when cache pressure and disk stay high together.\n"
        "- For Redis, focus on maxmemory, eviction, and memory fragmentation; treat CPU less critical unless extreme.\n"
        "\n"
        "Output format (markdown):\n"
        "1) Section **'### Current capacity snapshot'**\n"
        "   - 4–8 bullets summarising CPU/load, memory, storage, and connections for THIS cluster only.\n"
        "   - For each dimension, mention both utilisation *and* headroom (e.g. 'connections at ~65% of max').\n"
        "\n"
        "2) Section **'### 30-day projection'**\n"
        "   - 3–6 bullets projecting likely storage and connection usage ~30 days from now.\n"
        "   - If db_growth_summary is missing or very short, explicitly say projections are approximate/unknown.\n"
        "\n"
        "3) Section **'### Scale-up / scale-down recommendations'**\n"
        "   - 4–8 checklist bullets ('- [ ] ...') grouped roughly by dimension (CPU, memory, storage, connections).\n"
        "   - For each item, specify direction (scale-up vs consolidate/scale-down) and brief justification.\n"
        "   - Mention which workloads (OLTP/OLAP/cache, if hinted) drive the decision when possible.\n"
        "\n"
        "4) Section **'### How to execute in dbOne Dashboard'**\n"
        "   - 3–7 numbered steps (1., 2., 3., ...).\n"
        "   - Reference concrete navigation paths like:\n"
        "     '1. Go to **Clusters → select this cluster → Nodes tab** to change machine type/size.'\n"
        "     '2. Use **Clusters → select cluster → Scale tab** to adjust node count or instance class.'\n"
        "     '3. Open **Performance → DB Growth** to validate storage usage before and after changes.'\n"
        "\n"
        "- Keep total answer under ~500 words.\n"
        "- Do NOT invent exact cloud prices; reason qualitatively about cost (e.g. 'larger instances', 'fewer replicas').\n"
    )

    user_prompt = (
        f"Cluster ID: {cluster_id}\n"
        f"Cluster Name: {cluster_name}\n"
        f"Engine: {engine}\n"
        f"Version: {version}\n"
        "\n"
        "Capacity context (JSON):\n"
        f"{ctx_json}\n"
    )

    temperature_env = os.getenv("OPENROUTER_TEMPERATURE", "0.25")
    top_p_env = os.getenv("OPENROUTER_TOP_P", "0.9")
    try:
        temperature = float(temperature_env)
    except ValueError:
        temperature = 0.25
    try:
        top_p = float(top_p_env)
    except ValueError:
        top_p = 0.9

    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "top_p": top_p,
        "max_tokens": int(os.getenv("OPENROUTER_MAX_TOKENS", "4096")),
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    referer = os.getenv("OPENROUTER_REFERRER") or os.getenv("OPENROUTER_REFERER")
    if referer:
        headers["HTTP-Referer"] = referer
    title = os.getenv("OPENROUTER_TITLE", "dbOne Control Plane")
    headers["X-Title"] = title

    url = _get_openrouter_api_url()

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
    except Exception as e:  # noqa: BLE001
        logger.error(f"Error calling OpenRouter API for capacity advisor: {e}")
        return {
            "success": False,
            "error": f"Failed to contact AI service: {e}",
        }

    if not resp.ok:
        try:
            err_json = resp.json()
            err_msg = err_json.get("error") or err_json.get("message") or str(err_json)
        except Exception:  # noqa: BLE001
            err_msg = resp.text or f"HTTP {resp.status_code}"
        logger.error(f"OpenRouter API error (capacity advisor): {err_msg}")
        return {
            "success": False,
            "error": f"AI service returned error: {err_msg}",
        }

    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.error(
            f"Failed to parse OpenRouter response as JSON (capacity advisor): {e}",
        )
        return {
            "success": False,
            "error": f"AI service returned invalid JSON: {e}",
        }

    choices = data.get("choices") or []
    if not choices:
        return {
            "success": False,
            "error": "AI service returned no choices.",
        }

    content = choices[0].get("message", {}).get("content")
    if not content:
        content = choices[0].get("text") or str(choices[0])

    generated_at = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "topic": "capacity",
        "cluster_id": str(cluster_id) if cluster_id is not None else None,
        "cluster_name": cluster_name,
        "engine": engine,
        "version": version,
        "generated_at": generated_at,
        "advisor_report": content,
        "model": data.get("model"),
        "usage": data.get("usage"),
    }
