"use client";

import React, { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Activity, ArrowDown, ArrowUp, ArrowUpDown, Lightbulb, Loader2, RefreshCw, Sparkles, X } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { QueryExplainPanel } from '../QueryExplainPanel';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

type QanOrderBy = 'load' | 'total_time' | 'calls' | 'latency' | 'rows' | 'query' | 'database' | 'cache';
type QanOrderDir = 'asc' | 'desc';

const qanAiMarkdownComponents = {
  h2: ({ children }: { children?: React.ReactNode }) => (
    <h2 className="mt-4 mb-2 border-b border-violet-200/80 pb-1 text-sm font-semibold text-violet-950 first:mt-0 dark:border-violet-800 dark:text-violet-100">
      {children}
    </h2>
  ),
  h3: ({ children }: { children?: React.ReactNode }) => (
    <h3 className="mt-3 mb-1.5 text-sm font-semibold text-violet-950 dark:text-violet-100">{children}</h3>
  ),
  h4: ({ children }: { children?: React.ReactNode }) => (
    <h4 className="mt-2 mb-1 text-xs font-semibold uppercase tracking-wide text-violet-800 dark:text-violet-200">
      {children}
    </h4>
  ),
  p: ({ children }: { children?: React.ReactNode }) => (
    <p className="my-1.5 text-xs leading-relaxed text-violet-950/90 dark:text-violet-100/90">{children}</p>
  ),
  ul: ({ children }: { children?: React.ReactNode }) => (
    <ul className="my-2 list-disc space-y-1.5 pl-4 marker:text-violet-500">{children}</ul>
  ),
  ol: ({ children }: { children?: React.ReactNode }) => (
    <ol className="my-2 list-decimal space-y-1.5 pl-4 marker:font-semibold marker:text-violet-600 dark:marker:text-violet-300">
      {children}
    </ol>
  ),
  li: ({ children }: { children?: React.ReactNode }) => (
    <li className="text-xs leading-relaxed text-violet-950/90 dark:text-violet-100/90 pl-0.5">
      {children}
    </li>
  ),
  strong: ({ children }: { children?: React.ReactNode }) => (
    <strong className="font-semibold text-violet-950 dark:text-violet-50">{children}</strong>
  ),
  code: ({ className, children }: { className?: string; children?: React.ReactNode }) => {
    const isBlock = typeof className === 'string' && className.includes('language-');
    if (isBlock) {
      return (
        <code className="block whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-violet-100">
          {children}
        </code>
      );
    }
    return (
      <code className="rounded bg-violet-100/80 px-1 py-0.5 font-mono text-[11px] text-violet-800 dark:bg-violet-900/60 dark:text-violet-200">
        {children}
      </code>
    );
  },
  pre: ({ children }: { children?: React.ReactNode }) => (
    <pre className="my-2 overflow-x-auto rounded-md border border-violet-200 bg-violet-950 px-3 py-2 dark:border-violet-800">
      {children}
    </pre>
  ),
  hr: () => null,
};

interface QueryAnalyticsHistoryViewProps {
  clusterId: string;
  /** API path segment under /metrics/{enginePath}/qan* */
  enginePath?: 'postgresql' | 'mysql' | 'redis' | 'clickhouse' | 'mongodb';
}

type RangeKey = '1h' | '6h' | '24h' | '7d';

interface QanDigest {
  queryid: string;
  query?: string;
  database?: string;
  username?: string;
  calls: number;
  total_exec_time_ms: number;
  mean_exec_time_ms: number;
  load_pct: number;
  rows: number;
  wal_bytes: number;
  cache_hit_ratio?: number | null;
  sample_count: number;
}

interface QanResponse {
  cluster_id: string;
  from: string;
  to: string;
  total_digests: number;
  queries: QanDigest[];
}

interface QanStatus {
  sample_rows: number;
  distinct_queryids: number;
  last_captured_at: string | null;
  retention_days: number;
}

interface QanSuggestion {
  priority: string;
  title: string;
  detail: string;
  action: string;
}

interface QanSuggestionsResponse {
  cluster_id: string;
  engine: string;
  queryid?: string | null;
  slow: boolean;
  suggestions: QanSuggestion[];
  ai?: string | null;
  ai_error?: string | null;
}

function rangeToFromIso(range: RangeKey): string {
  const now = Date.now();
  const ms =
    range === '1h' ? 3600e3 :
    range === '6h' ? 6 * 3600e3 :
    range === '24h' ? 24 * 3600e3 :
    7 * 24 * 3600e3;
  return new Date(now - ms).toISOString();
}

function fmtMs(ms: number): string {
  if (!Number.isFinite(ms)) return '—';
  if (ms < 1) return `${(ms * 1000).toFixed(1)}µs`;
  if (ms < 1000) return `${ms.toFixed(2)}ms`;
  return `${(ms / 1000).toFixed(2)}s`;
}

function fmtNum(n: number): string {
  if (!Number.isFinite(n)) return '—';
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  return n.toFixed(0);
}

function isSlowDigest(q: QanDigest): boolean {
  return (q.mean_exec_time_ms || 0) >= 20 || (q.load_pct || 0) >= 15;
}

function priorityClass(priority: string): string {
  switch ((priority || '').toLowerCase()) {
    case 'high':
      return 'border-red-200 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200';
    case 'medium':
      return 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200';
    case 'low':
      return 'border-sky-200 bg-sky-50 text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200';
    default:
      return 'border-gray-200 bg-gray-50 text-gray-800 dark:border-neutral-700 dark:bg-neutral-900/50 dark:text-neutral-200';
  }
}

function explainEngineFor(path: string): string | undefined {
  if (path === 'clickhouse') return 'clickhouse';
  if (path === 'mysql') return 'mysql';
  if (path === 'postgresql') return 'postgresql';
  return undefined;
}

function SortableTh({
  label,
  column,
  orderBy,
  orderDir,
  align = 'left',
  onSort,
}: {
  label: string;
  column: QanOrderBy;
  orderBy: QanOrderBy;
  orderDir: QanOrderDir;
  align?: 'left' | 'right';
  onSort: (column: QanOrderBy) => void;
}) {
  const active = orderBy === column;
  const Icon = !active ? ArrowUpDown : orderDir === 'asc' ? ArrowUp : ArrowDown;
  return (
    <th
      className={`px-3 py-2 ${align === 'right' ? 'text-right' : 'text-left'}`}
      aria-sort={active ? (orderDir === 'asc' ? 'ascending' : 'descending') : 'none'}
    >
      <button
        type="button"
        onClick={() => onSort(column)}
        className={`inline-flex items-center gap-1 rounded px-0.5 py-0.5 font-medium uppercase tracking-wide transition-colors hover:text-gray-900 dark:hover:text-neutral-100 ${
          active ? 'text-purple-700 dark:text-purple-300' : 'text-gray-500 dark:text-neutral-400'
        } ${align === 'right' ? 'ml-auto flex-row-reverse' : ''}`}
        title={`Sort by ${label}`}
      >
        <span>{label}</span>
        <Icon className={`h-3 w-3 ${active ? 'opacity-100' : 'opacity-40'}`} />
      </button>
    </th>
  );
}

export function QueryAnalyticsHistoryView({
  clusterId,
  enginePath = 'postgresql',
}: QueryAnalyticsHistoryViewProps) {
  const [range, setRange] = useState<RangeKey>('1h');
  const [orderBy, setOrderBy] = useState<QanOrderBy>('latency');
  const [orderDir, setOrderDir] = useState<QanOrderDir>('desc');
  const [selectedQueryId, setSelectedQueryId] = useState<string | null>(null);
  const [truncateQuery, setTruncateQuery] = useState(true);
  const [explainOpen, setExplainOpen] = useState(false);
  const [askAi, setAskAi] = useState(false);
  const { aiAllowed } = useCompanyProfile();
  const base = `/api/clusters/${clusterId}/metrics/${enginePath}`;
  const canExplain = enginePath === 'postgresql' || enginePath === 'mysql' || enginePath === 'clickhouse';
  const canAskAi = enginePath === 'postgresql' && aiAllowed;

  const fromIso = useMemo(() => rangeToFromIso(range), [range]);

  const handleSort = (column: QanOrderBy) => {
    if (orderBy === column) {
      setOrderDir((d) => (d === 'desc' ? 'asc' : 'desc'));
    } else {
      setOrderBy(column);
      // Text columns default A→Z; metrics default high→low
      setOrderDir(column === 'query' || column === 'database' ? 'asc' : 'desc');
    }
  };

  const { data: status } = useQuery<QanStatus>({
    queryKey: ['qan-status', clusterId, enginePath],
    queryFn: async () => {
      const res = await fetch(`${base}/qan-status`);
      if (!res.ok) throw new Error('Failed to load QAN status');
      return res.json();
    },
    refetchInterval: 30_000,
  });

  const {
    data,
    isLoading,
    error,
    refetch,
  } = useQuery<QanResponse>({
    queryKey: ['qan-digests', clusterId, enginePath, range, orderBy, orderDir],
    queryFn: async () => {
      const params = new URLSearchParams({
        from: fromIso,
        order_by: orderBy,
        order_dir: orderDir,
        limit: '50',
      });
      const res = await fetch(`${base}/qan?${params}`);
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body?.error?.message || body?.detail || 'Failed to fetch QAN history');
      }
      return res.json();
    },
    refetchInterval: 60_000,
  });

  const queries = data?.queries ?? [];
  const selected = useMemo(
    () => queries.find((q) => q.queryid === selectedQueryId) || null,
    [queries, selectedQueryId],
  );

  const { data: series, isLoading: seriesLoading } = useQuery({
    queryKey: ['qan-series', clusterId, enginePath, selectedQueryId, range],
    enabled: !!selectedQueryId,
    queryFn: async () => {
      const params = new URLSearchParams({ from: fromIso });
      const res = await fetch(
        `${base}/qan/${encodeURIComponent(selectedQueryId!)}?${params}`
      );
      if (!res.ok) throw new Error('Failed to fetch query timeseries');
      return res.json();
    },
  });

  const selectedQueryText = selected?.query || series?.query || '';

  const {
    data: suggestionsData,
    isLoading: suggestionsLoading,
    error: suggestionsError,
    refetch: refetchSuggestions,
  } = useQuery<QanSuggestionsResponse>({
    queryKey: [
      'qan-suggestions',
      clusterId,
      enginePath,
      selectedQueryId,
      askAi,
      selected?.mean_exec_time_ms,
      selected?.load_pct,
      selectedQueryText.slice(0, 200),
    ],
    enabled: !!selected,
    queryFn: async () => {
      const dig = selected!;
      const body = {
        queryid: dig.queryid,
        query: dig.query || selectedQueryText,
        database: dig.database,
        calls: dig.calls,
        total_exec_time_ms: dig.total_exec_time_ms,
        mean_exec_time_ms: dig.mean_exec_time_ms,
        load_pct: dig.load_pct,
        rows: dig.rows,
        cache_hit_ratio: dig.cache_hit_ratio ?? null,
        use_ai: askAi,
      };
      const res = await fetch(`${base}/qan/suggestions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.error?.message || err?.detail || 'Failed to load suggestions');
      }
      return res.json();
    },
  });

  const maxLoad = Math.max(...queries.map((q) => q.total_exec_time_ms), 1);
  const explainQueryText = selectedQueryText;
  const explainDb = selected?.database || undefined;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 justify-between">
        <div className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-400">
          <Activity className="h-4 w-4" />
          <span>
            History:{' '}
            {status?.last_captured_at
              ? `last sample ${new Date(status.last_captured_at).toLocaleString()}`
              : 'no samples yet'}
            {status ? ` · ${status.sample_rows} rows · ${status.distinct_queryids} digests` : ''}
            {' · '}
            Click a column header to sort; click again to reverse. Click a row for suggestions.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {(['1h', '6h', '24h', '7d'] as RangeKey[]).map((r) => (
            <button
              key={r}
              type="button"
              onClick={() => setRange(r)}
              className={`px-2.5 py-1 rounded text-xs font-medium ${
                range === r
                  ? 'bg-purple-600 text-white'
                  : 'bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-neutral-300'
              }`}
            >
              {r}
            </button>
          ))}
          <label className="flex items-center gap-1 text-xs text-gray-600 dark:text-neutral-400">
            <input
              type="checkbox"
              checked={truncateQuery}
              onChange={(e) => setTruncateQuery(e.target.checked)}
            />
            Truncate
          </label>
          <button
            type="button"
            onClick={() => refetch()}
            className="inline-flex items-center gap-1 rounded border border-gray-300 px-2.5 py-1 text-xs dark:border-neutral-700"
          >
            <RefreshCw className="h-3 w-3" />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {!status?.last_captured_at && !isLoading && (
        <div className="rounded border border-dashed border-gray-300 bg-gray-50 px-4 py-6 text-center text-sm text-gray-600 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400 space-y-3">
          <p>
            No QAN history yet. Waiting for the Celery beat sampler (every 60s) so interval deltas can
            be computed
            {enginePath === 'mysql'
              ? ' from performance_schema digests'
              : enginePath === 'redis'
                ? ' from INFO commandstats'
                : enginePath === 'clickhouse'
                  ? ' from system.query_log'
                  : enginePath === 'mongodb'
                    ? ' from serverStatus opLatencies/opcounters'
                    : ' from pg_stat_statements'}
            .
          </p>
          {enginePath === 'postgresql' && (
            <p className="text-xs">
              On Aurora, if samples fail, open <strong>Advisors → Smart Index</strong> and click{' '}
              <strong>Ensure pg_stat_statements</strong> (preload is usually already set; extension may still need creating).
            </p>
          )}
        </div>
      )}

      <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-800">
        <table className="min-w-full text-sm">
          <thead className="bg-gray-50 text-xs dark:bg-neutral-900">
            <tr>
              <SortableTh label="Load" column="load" orderBy={orderBy} orderDir={orderDir} onSort={handleSort} />
              <SortableTh label="Query" column="query" orderBy={orderBy} orderDir={orderDir} onSort={handleSort} />
              <SortableTh label="Database" column="database" orderBy={orderBy} orderDir={orderDir} onSort={handleSort} />
              <SortableTh label="Calls" column="calls" orderBy={orderBy} orderDir={orderDir} align="right" onSort={handleSort} />
              <SortableTh label="Total time" column="total_time" orderBy={orderBy} orderDir={orderDir} align="right" onSort={handleSort} />
              <SortableTh label="Mean" column="latency" orderBy={orderBy} orderDir={orderDir} align="right" onSort={handleSort} />
              <SortableTh label="Rows" column="rows" orderBy={orderBy} orderDir={orderDir} align="right" onSort={handleSort} />
              <SortableTh label="Cache" column="cache" orderBy={orderBy} orderDir={orderDir} align="right" onSort={handleSort} />
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
            {isLoading && (
              <tr>
                <td colSpan={8} className="px-3 py-8 text-center text-gray-500">
                  <Loader2 className="inline h-4 w-4 animate-spin" /> Loading digests…
                </td>
              </tr>
            )}
            {!isLoading && queries.length === 0 && (
              <tr>
                <td colSpan={8} className="px-3 py-8 text-center text-gray-500">
                  No digests with interval deltas in this range.
                </td>
              </tr>
            )}
            {queries.map((q) => {
              const isSelected = selectedQueryId === q.queryid;
              const slow = isSlowDigest(q);
              const barPct = Math.max(2, (q.total_exec_time_ms / maxLoad) * 100);
              const text = q.query || q.queryid;
              const display = truncateQuery && text.length > 100 ? `${text.slice(0, 100)}…` : text;
              return (
                <tr
                  key={q.queryid}
                  onClick={() => {
                    setSelectedQueryId(q.queryid);
                    setAskAi(false);
                    setExplainOpen(false);
                  }}
                  className={`cursor-pointer hover:bg-purple-50/60 dark:hover:bg-purple-950/20 ${
                    isSelected
                      ? 'bg-purple-50 dark:bg-purple-950/30'
                      : slow
                        ? 'bg-amber-50/70 dark:bg-amber-950/20'
                        : ''
                  }`}
                >
                  <td className="px-3 py-2 w-28">
                    <div className="space-y-1">
                      <div className="flex items-center gap-1.5 text-xs font-medium">
                        <span>{q.load_pct.toFixed(1)}%</span>
                        {slow && (
                          <span className="rounded bg-amber-200 px-1 py-0.5 text-[10px] font-semibold uppercase text-amber-900 dark:bg-amber-800 dark:text-amber-100">
                            Slow
                          </span>
                        )}
                      </div>
                      <div className="h-1.5 rounded bg-gray-100 dark:bg-neutral-800">
                        <div
                          className={`h-1.5 rounded ${slow ? 'bg-amber-500' : 'bg-purple-500'}`}
                          style={{ width: `${barPct}%` }}
                        />
                      </div>
                    </div>
                  </td>
                  <td className="px-3 py-2 max-w-md">
                    <code className="text-xs text-gray-800 dark:text-neutral-200 whitespace-pre-wrap break-all">
                      {display}
                    </code>
                  </td>
                  <td className="px-3 py-2 text-xs">{q.database || '—'}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fmtNum(q.calls)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{fmtMs(q.total_exec_time_ms)}</td>
                  <td className={`px-3 py-2 text-right tabular-nums ${slow ? 'font-semibold text-amber-800 dark:text-amber-300' : ''}`}>
                    {fmtMs(q.mean_exec_time_ms)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{fmtNum(q.rows)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {q.cache_hit_ratio != null ? `${(q.cache_hit_ratio * 100).toFixed(1)}%` : '—'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {selectedQueryId && selected && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold flex items-center gap-1.5">
                <Lightbulb className="h-4 w-4 text-amber-500" />
                Improvement suggestions
                {suggestionsData?.slow ? (
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-800 dark:bg-amber-900 dark:text-amber-100">
                    Slow digest
                  </span>
                ) : null}
              </h3>
              <div className="flex flex-wrap items-center gap-2">
                {canExplain && explainQueryText && (
                  <button
                    type="button"
                    onClick={() => setExplainOpen(true)}
                    className="rounded border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-900"
                  >
                    Explain
                  </button>
                )}
                {canAskAi && (
                  <button
                    type="button"
                    onClick={() => setAskAi(true)}
                    disabled={askAi && suggestionsLoading}
                    className="inline-flex items-center gap-1 rounded bg-violet-600 px-2 py-1 text-xs font-medium text-white hover:bg-violet-700 disabled:opacity-50"
                  >
                    <Sparkles className="h-3 w-3" />
                    Ask AI
                  </button>
                )}
                <button
                  type="button"
                  className="text-xs text-gray-500 hover:text-gray-800"
                  onClick={() => {
                    setSelectedQueryId(null);
                    setAskAi(false);
                    setExplainOpen(false);
                  }}
                >
                  Close
                </button>
              </div>
            </div>

            <p className="mb-3 text-xs text-gray-600 dark:text-neutral-400 font-mono break-all">
              {selected.query || series?.query || selectedQueryId}
            </p>
            <div className="mb-3 flex flex-wrap gap-3 text-xs text-gray-600 dark:text-neutral-400">
              <span>Mean {fmtMs(selected.mean_exec_time_ms)}</span>
              <span>Load {selected.load_pct.toFixed(1)}%</span>
              <span>{fmtNum(selected.calls)} calls</span>
              {selected.cache_hit_ratio != null && (
                <span>Cache {(selected.cache_hit_ratio * 100).toFixed(1)}%</span>
              )}
            </div>

            {suggestionsLoading && (
              <div className="text-sm text-gray-500">
                <Loader2 className="inline h-4 w-4 animate-spin" /> Loading suggestions…
              </div>
            )}
            {suggestionsError && (
              <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40">
                {(suggestionsError as Error).message}
                <button type="button" className="ml-2 underline" onClick={() => refetchSuggestions()}>
                  Retry
                </button>
              </div>
            )}
            {!suggestionsLoading && suggestionsData && (
              <ul className="space-y-2">
                {(suggestionsData.suggestions || []).map((s, idx) => (
                  <li
                    key={`${s.title}-${idx}`}
                    className={`rounded border px-3 py-2 text-xs ${priorityClass(s.priority)}`}
                  >
                    <div className="flex items-center gap-2 font-semibold">
                      <span className="rounded bg-black/5 px-1.5 py-0.5 uppercase tracking-wide text-[10px] opacity-80 dark:bg-white/10">
                        {s.priority}
                      </span>
                      <span>{s.title}</span>
                    </div>
                    <p className="mt-1.5 opacity-90">
                      <span className="font-medium opacity-70">Why: </span>
                      {s.detail}
                    </p>
                    <p className="mt-1 font-medium">
                      <span className="opacity-70">Do: </span>
                      {s.action}
                    </p>
                  </li>
                ))}
              </ul>
            )}

            {askAi && (
              <div className="mt-3 rounded border border-violet-200 bg-violet-50/80 p-3 dark:border-violet-900 dark:bg-violet-950/30">
                <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-violet-900 dark:text-violet-200">
                  <Sparkles className="h-3.5 w-3.5" />
                  AI suggestion
                </div>
                {suggestionsLoading && (
                  <div className="text-xs text-violet-700 dark:text-violet-300">
                    <Loader2 className="inline h-3 w-3 animate-spin" /> Asking AI…
                  </div>
                )}
                {suggestionsData?.ai_error && (
                  <p className="text-xs text-amber-800 dark:text-amber-300">{suggestionsData.ai_error}</p>
                )}
                {suggestionsData?.ai && (
                  <div className="qan-ai-md max-w-none">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={qanAiMarkdownComponents as any}>
                      {suggestionsData.ai}
                    </ReactMarkdown>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold">Query load over time</h3>
            </div>
            {seriesLoading && (
              <div className="text-sm text-gray-500">
                <Loader2 className="inline h-4 w-4 animate-spin" /> Loading series…
              </div>
            )}
            {series && (
              <div className="overflow-x-auto">
                <table className="min-w-full text-xs">
                  <thead className="text-left text-gray-500">
                    <tr>
                      <th className="px-2 py-1">Time</th>
                      <th className="px-2 py-1 text-right">Δ Calls</th>
                      <th className="px-2 py-1 text-right">Δ Time</th>
                      <th className="px-2 py-1 text-right">Mean</th>
                      <th className="px-2 py-1 text-right">Δ Rows</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(series.points || [])
                      .filter((p: any) => p.delta_calls != null)
                      .map((p: any) => (
                        <tr key={p.captured_at} className="border-t border-gray-100 dark:border-neutral-800">
                          <td className="px-2 py-1">{p.captured_at ? new Date(p.captured_at).toLocaleString() : '—'}</td>
                          <td className="px-2 py-1 text-right">{fmtNum(p.delta_calls)}</td>
                          <td className="px-2 py-1 text-right">{fmtMs(p.delta_total_exec_time_ms)}</td>
                          <td className="px-2 py-1 text-right">{fmtMs(p.mean_exec_time_ms)}</td>
                          <td className="px-2 py-1 text-right">{fmtNum(p.delta_rows)}</td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {explainOpen && explainQueryText && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-lg bg-white p-4 shadow-xl dark:bg-neutral-950">
            <div className="mb-3 flex items-center justify-between">
              <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Explain query</h4>
              <button
                type="button"
                onClick={() => setExplainOpen(false)}
                className="rounded p-1 text-gray-500 hover:bg-gray-100 dark:hover:bg-neutral-900"
                aria-label="Close explain"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <QueryExplainPanel
              clusterId={clusterId}
              engine={explainEngineFor(enginePath)}
              initialQuery={explainQueryText}
              initialDatabase={explainDb}
            />
          </div>
        </div>
      )}
    </div>
  );
}
