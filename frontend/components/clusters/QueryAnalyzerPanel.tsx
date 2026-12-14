"use client";

import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Search, AlertTriangle, Clock, Database, Loader2, X } from 'lucide-react';
import ReactMarkdown from 'react-markdown';

interface SlowQuery {
  pid: number;
  username: string;
  database: string;
  query: string | null;
  query_duration_seconds: number | null;
  state: string;
  application_name: string | null;
  category?: string | null;
}

interface QueryCategorySummary {
  category: string;
  count: number;
  max_duration_seconds?: number | null;
  avg_duration_seconds?: number | null;
}

interface QueryStats {
  query_text: string;
  normalized_query: string;
  calls: number;
  total_time: number;
  mean_time: number;
  min_time: number;
  max_time: number;
  stddev_time?: number | null;
  rows: number;
  database: string;
  last_executed?: string | null;
}

interface QueryAnalysis {
  slow_queries: SlowQuery[];
  total_active: number;
  total_idle: number;
  total_idle_in_transaction: number;
  longest_running_query: SlowQuery | null;
  categories?: QueryCategorySummary[];
}

interface QueryAnalyzerPanelProps {
  clusterId: string;
}

export function QueryAnalyzerPanel({ clusterId }: QueryAnalyzerPanelProps) {
  const [minDuration, setMinDuration] = useState(1.0);
  const [selectedQuery, setSelectedQuery] = useState<SlowQuery | null>(null);
  const [aiLoading, setAiLoading] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);
  const [aiResult, setAiResult] = useState<string | null>(null);
  const [aiExplainLoading, setAiExplainLoading] = useState(false);
  const [aiExplainError, setAiExplainError] = useState<string | null>(null);
  const [aiExplainResult, setAiExplainResult] = useState<string | null>(null);
  const [minMeanTimeMs, setMinMeanTimeMs] = useState(50); // for historical queries

  const { data: analysis, isLoading, error, refetch } = useQuery({
    queryKey: ['slow-queries', clusterId, minDuration],
    queryFn: async () => {
      const response = await fetch(
        `/api/clusters/${clusterId}/queries/slow?min_duration=${minDuration}`,
      );
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(
          errorData.error || errorData.detail || 'Failed to fetch slow queries',
        );
      }
      return response.json() as Promise<QueryAnalysis>;
    },
    refetchInterval: 10000, // Refresh every 10 seconds
  });

  const {
    data: statsData,
    isLoading: statsLoading,
    error: statsError,
  } = useQuery<QueryStats[]>({
    queryKey: ['query-stats', clusterId],
    queryFn: async () => {
      const response = await fetch(
        `/api/clusters/${clusterId}/queries/stats?limit=50&min_calls=5`,
      );
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(
          errorData.error || errorData.detail || 'Failed to fetch query statistics',
        );
      }
      return response.json() as Promise<QueryStats[]>;
    },
    // tidak perlu refetch terlalu sering; ini data historis
    refetchInterval: 60000,
  });

  const handleKillQuery = async (pid: number) => {
    if (!confirm(`Are you sure you want to kill query ${pid}?`)) return;
    
    try {
      const response = await fetch(
        `/api/clusters/${clusterId}/queries/kill/${pid}`,
        {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        },
      );
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(
          errorData.error || errorData.detail || 'Failed to kill query',
        );
      }
      refetch();
    } catch (err: any) {
      alert(err.message || 'Failed to kill query');
    }
  };

  // Fallback klasifikasi kategori di FE kalau backend belum kirim category
  const inferCategory = (q: SlowQuery): string => {
    const sql = (q.query || '').toLowerCase();
    if (!sql) return 'other';
    const trimmed = sql.trim();

    const isWrite =
      trimmed.startsWith('insert') ||
      trimmed.startsWith('update') ||
      trimmed.startsWith('delete') ||
      trimmed.startsWith('merge') ||
      (trimmed.startsWith('with ') && sql.includes('insert'));

    const isCopy = trimmed.startsWith('copy ') || sql.includes(' copy ');

    const hasAgg =
      sql.includes(' group by ') ||
      sql.includes(' having ') ||
      sql.includes(' window ') ||
      sql.includes(' over (') ||
      sql.includes(' rollup') ||
      sql.includes(' cube');

    const hasJoin = sql.includes(' join ');

    if (isWrite) return 'oltp';
    if (isCopy || hasAgg || hasJoin) return 'olap';
    return 'reporting';
  };

  const categorySummaries: QueryCategorySummary[] = useMemo(() => {
    if (!analysis || !analysis.slow_queries.length) return [];

    // Jika backend sudah kirim categories, gunakan itu
    if (analysis.categories && analysis.categories.length > 0) {
      return analysis.categories;
    }

    // Kalau belum ada, hitung di FE
    const buckets: Record<
      string,
      { count: number; total: number; max: number }
    > = {};

    for (const q of analysis.slow_queries) {
      const cat = (q.category || inferCategory(q)).toLowerCase();
      if (!buckets[cat]) {
        buckets[cat] = { count: 0, total: 0, max: 0 };
      }
      const d = q.query_duration_seconds || 0;
      buckets[cat].count += 1;
      buckets[cat].total += d;
      if (d > buckets[cat].max) buckets[cat].max = d;
    }

    return Object.entries(buckets).map(([category, v]) => ({
      category,
      count: v.count,
      max_duration_seconds: v.max || undefined,
      avg_duration_seconds:
        v.count > 0 ? Number((v.total / v.count).toFixed(2)) : undefined,
    }));
  }, [analysis]);

  const historicalQueries: QueryStats[] = useMemo(() => {
    if (!statsData || !statsData.length) return [];
    return statsData.filter((q) => q.mean_time >= minMeanTimeMs);
  }, [statsData, minMeanTimeMs]);

  const handleAskAi = async () => {
    if (!selectedQuery || !selectedQuery.query) return;
    setAiError(null);
    setAiResult(null);
    setAiLoading(true);
    try {
      const res = await fetch(`/api/clusters/${clusterId}/queries/tune`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: selectedQuery.query,
          database: selectedQuery.database,
          username: selectedQuery.username,
          application_name: selectedQuery.application_name,
          duration_seconds: selectedQuery.query_duration_seconds,
          category: selectedQuery.category || inferCategory(selectedQuery),
        }),
      });
      const data = await res.json();
      if (!res.ok || data.error) {
        throw new Error(data.error || 'Failed to get AI recommendations');
      }
      setAiResult(data.recommendations || '');
    } catch (err: any) {
      setAiError(err.message || 'Failed to get AI recommendations');
    } finally {
      setAiLoading(false);
    }
  };

  const handleAskAiExplain = async () => {
    if (!selectedQuery || !selectedQuery.query) return;
    setAiExplainError(null);
    setAiExplainResult(null);
    setAiExplainLoading(true);
    try {
      const res = await fetch(
        `/api/clusters/${clusterId}/queries/explain/ai`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            query: selectedQuery.query,
            database: selectedQuery.database,
            analyze: true,
            verbose: false,
            buffers: true,
            format: 'json',
          }),
        },
      );
      const data = await res.json();
      if (!res.ok || data.error) {
        throw new Error(
          data.error || data.detail || 'Failed to get AI explain plan',
        );
      }
      setAiExplainResult(data.explanation || '');
    } catch (err: any) {
      setAiExplainError(
        err?.message || 'Failed to get AI explain plan',
      );
    } finally {
      setAiExplainLoading(false);
    }
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    const errorMessage =
      error instanceof Error ? error.message : 'Failed to load slow queries';
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <div className="flex-1">
            <p className="text-sm font-medium text-red-800 dark:text-red-300">
              Failed to load slow queries
            </p>
            <p className="mt-1 text-xs text-red-600 dark:text-red-400">
              {errorMessage}
            </p>
          </div>
          <button
            onClick={() => refetch()}
            className="rounded px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100 dark:text-red-300 dark:hover:bg-red-900/30"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
            Query Analyzer
          </h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Monitor and analyze slow running queries
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-sm text-gray-600 dark:text-neutral-400">
            Min Duration (s):
          </label>
          <input
            type="number"
            value={minDuration}
            onChange={(e) =>
              setMinDuration(parseFloat(e.target.value) || 0)
            }
            min="0"
            step="0.1"
            className="w-20 rounded-md border border-gray-300 px-2 py-1 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
          />
        </div>
      </div>

      {analysis && (
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
            <div className="flex items-center gap-2">
              <Clock className="h-5 w-5 text-blue-500" />
              <div>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Active Queries
                </p>
                <p className="text-2xl font-bold text-gray-900 dark:text-white">
                  {analysis.total_active}
                </p>
              </div>
            </div>
          </div>
          <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
            <div className="flex items-center gap-2">
              <Database className="h-5 w-5 text-green-500" />
              <div>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Idle Connections
                </p>
                <p className="text-2xl font-bold text-gray-900 dark:text-white">
                  {analysis.total_idle}
                </p>
              </div>
            </div>
          </div>
          <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-5 w-5 text-yellow-500" />
              <div>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Idle in Transaction
                </p>
                <p className="text-2xl font-bold text-gray-900 dark:text-white">
                  {analysis.total_idle_in_transaction}
                </p>
              </div>
            </div>
          </div>
        </div>
      )}

      {categorySummaries.length > 0 && (
        <div className="rounded-lg border border-dashed border-gray-300 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-900">
          <h4 className="mb-2 text-sm font-medium text-gray-700 dark:text-neutral-200">
            Slow queries by workload type
          </h4>
          <div className="grid gap-2 sm:grid-cols-2 md:grid-cols-4">
            {categorySummaries.map((cat) => (
              <div
                key={cat.category}
                className="rounded-md border border-gray-200 bg-white p-3 text-sm dark:border-neutral-700 dark:bg-neutral-800"
              >
                <p className="font-semibold capitalize text-gray-800 dark:text-white">
                  {cat.category}
                </p>
                <p className="text-xs text-gray-600 dark:text-neutral-400">
                  {cat.count} queries
                  {typeof cat.max_duration_seconds === 'number' && (
                    <> · max {cat.max_duration_seconds.toFixed(2)}s</>
                  )}
                  {typeof cat.avg_duration_seconds === 'number' && (
                    <> · avg {cat.avg_duration_seconds.toFixed(2)}s</>
                  )}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {analysis && analysis.slow_queries.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-neutral-700">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  PID
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  User
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Database
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Duration (s)
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  State
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Category
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Query
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
              {analysis.slow_queries.map((query) => {
                const cat = query.category || inferCategory(query);
                return (
                <tr
                  key={query.pid}
                  className="hover:bg-gray-50 dark:hover:bg-neutral-800"
                >
                  <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                    {query.pid}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    {query.username}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    {query.database}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    <span className="font-medium text-red-600 dark:text-red-400">
                      {query.query_duration_seconds?.toFixed(2) || 'N/A'}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    <span className="rounded-full bg-yellow-100 px-2 py-0.5 text-xs text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400">
                      {query.state}
                    </span>
                  </td>
                    <td className="whitespace-nowrap px-4 py-3 text-xs font-medium capitalize text-gray-700 dark:text-neutral-200">
                      {cat}
                    </td>
                  <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    <button
                        onClick={() => {
                          setSelectedQuery(query);
                          setAiResult(null);
                          setAiError(null);
                        }}
                      className="text-left text-blue-600 hover:underline dark:text-blue-400"
                    >
                      {query.query ? (
                        query.query.length > 50 ? (
                          `${query.query.substring(0, 50)}...`
                        ) : (
                          query.query
                        )
                      ) : (
                        'N/A'
                      )}
                    </button>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm">
                    <button
                      onClick={() => handleKillQuery(query.pid)}
                      className="inline-flex items-center gap-1 rounded px-2 py-1 text-red-600 transition hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/20"
                    >
                      <X className="h-4 w-4" />
                      Kill
                    </button>
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="rounded-lg border border-dashed border-gray-300 p-8 text-center dark:border-neutral-700">
          <Search className="mx-auto h-12 w-12 text-gray-400" />
          <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
            No slow queries found (min duration: {minDuration}s)
          </p>
        </div>
      )}

      {/* Historical slow queries from pg_stat_statements */}
      <div className="space-y-3 rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white">
              Historical slow queries
            </h4>
            <p className="text-xs text-gray-600 dark:text-neutral-400">
              Aggregated from pg_stat_statements (top queries by mean execution time)
            </p>
          </div>
          <div className="flex items-center gap-2">
            <label className="text-xs text-gray-600 dark:text-neutral-400">
              Min mean time (ms):
            </label>
            <input
              type="number"
              min={0}
              step={10}
              value={minMeanTimeMs}
              onChange={(e) =>
                setMinMeanTimeMs(Math.max(0, Number(e.target.value) || 0))
              }
              className="w-24 rounded-md border border-gray-300 px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
            />
          </div>
        </div>

        {statsLoading ? (
          <div className="flex items-center justify-center py-6">
            <Loader2 className="h-5 w-5 animate-spin text-gray-400" />
          </div>
        ) : statsError ? (
          <div className="rounded-md border border-red-200 bg-red-50 p-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/20 dark:text-red-300">
            {(statsError as Error).message || 'Failed to load historical query stats'}
          </div>
        ) : historicalQueries.length === 0 ? (
          <p className="py-4 text-xs text-gray-600 dark:text-neutral-400">
            No historical slow queries found above the selected mean time threshold.
          </p>
        ) : (
          <div className="overflow-hidden rounded-md border border-gray-200 dark:border-neutral-700">
            <table className="min-w-full divide-y divide-gray-200 text-xs dark:divide-neutral-700">
              <thead className="bg-gray-50 dark:bg-neutral-800">
                <tr>
                  <th className="px-3 py-2 text-left font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Database
                  </th>
                  <th className="px-3 py-2 text-left font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Mean time (ms)
                  </th>
                  <th className="px-3 py-2 text-left font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Total time (ms)
                  </th>
                  <th className="px-3 py-2 text-left font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Calls
                  </th>
                  <th className="px-3 py-2 text-left font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Rows
                  </th>
                  <th className="px-3 py-2 text-left font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                    Query
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                {historicalQueries.map((q, idx) => (
                  <tr
                    key={`${q.database}-${idx}`}
                    className="cursor-pointer hover:bg-gray-50 dark:hover:bg-neutral-800"
                    onClick={() => {
                      const synthetic: SlowQuery = {
                        pid: 0,
                        username: '',
                        database: q.database,
                        query: q.query_text,
                        query_duration_seconds: q.mean_time / 1000,
                        state: 'historical',
                        application_name: null,
                        category: inferCategory({
                          pid: 0,
                          username: '',
                          database: q.database,
                          query: q.query_text,
                          query_duration_seconds: q.mean_time / 1000,
                          state: 'historical',
                          application_name: null,
                        }),
                      };
                      setSelectedQuery(synthetic);
                      setAiResult(null);
                      setAiError(null);
                      setAiExplainResult(null);
                      setAiExplainError(null);
                    }}
                  >
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700 dark:text-neutral-200">
                      {q.database}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700 dark:text-neutral-200">
                      {q.mean_time.toFixed(2)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700 dark:text-neutral-200">
                      {q.total_time.toFixed(2)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700 dark:text-neutral-200">
                      {q.calls}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2 text-gray-700 dark:text-neutral-200">
                      {q.rows}
                    </td>
                    <td className="px-3 py-2 text-gray-700 dark:text-neutral-200">
                      {q.query_text.length > 80
                        ? `${q.query_text.substring(0, 80)}…`
                        : q.query_text}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {selectedQuery && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-4xl rounded-lg border border-gray-200 bg-white p-6 shadow-lg dark:border-neutral-700 dark:bg-neutral-800">
            <div className="mb-4 flex items-center justify-between">
              <h4 className="text-lg font-semibold text-gray-900 dark:text-white">
                Query Details
              </h4>
              <button
                onClick={() => {
                  setSelectedQuery(null);
                  setAiResult(null);
                  setAiError(null);
                }}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <span className="font-medium text-gray-600 dark:text-neutral-400">
                    PID:
                  </span>{' '}
                  {selectedQuery.pid}
                </div>
                <div>
                  <span className="font-medium text-gray-600 dark:text-neutral-400">
                    User:
                  </span>{' '}
                  {selectedQuery.username}
                </div>
                <div>
                  <span className="font-medium text-gray-600 dark:text-neutral-400">
                    Database:
                  </span>{' '}
                  {selectedQuery.database}
                </div>
                <div>
                  <span className="font-medium text-gray-600 dark:text-neutral-400">
                    Duration:
                  </span>{' '}
                  {selectedQuery.query_duration_seconds?.toFixed(2)}s
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-600 dark:text-neutral-400">
                  Query:
                </label>
                <pre className="mt-2 max-h-80 overflow-auto rounded-md bg-gray-100 p-4 text-sm dark:bg-neutral-900">
                  {selectedQuery.query || 'N/A'}
                </pre>
              </div>
              <div className="mt-4 border-t border-gray-200 pt-4 dark:border-neutral-700">
                <div className="mb-2 flex items-center justify-between">
                  <h5 className="text-sm font-medium text-gray-700 dark:text-neutral-200">
                    AI Tuning (beta)
                  </h5>
                  <button
                    disabled={aiLoading || !selectedQuery.query}
                    onClick={handleAskAi}
                    className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                  >
                    {aiLoading ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        <span>Analyzing…</span>
                      </>
                    ) : (
                      <>
                        <Search className="h-4 w-4" />
                        <span>Ask AI for tuning tips</span>
                      </>
                    )}
                  </button>
                </div>
                {aiError && (
                  <p className="mt-2 text-sm text-red-600 dark:text-red-400">
                    {aiError}
                  </p>
                )}
                {aiResult && (
                  <div className="mt-3 max-h-80 overflow-auto rounded-md border border-gray-200 bg-white p-4 text-sm dark:border-neutral-700 dark:bg-neutral-900">
                    <ReactMarkdown>{aiResult}</ReactMarkdown>
                  </div>
                )}
              </div>
              <div className="mt-4 border-t border-gray-200 pt-4 dark:border-neutral-700">
                <div className="mb-2 flex items-center justify-between">
                  <h5 className="text-sm font-medium text-gray-700 dark:text-neutral-200">
                    AI Explain Plan (beta)
                  </h5>
                  <button
                    disabled={aiExplainLoading || !selectedQuery.query}
                    onClick={handleAskAiExplain}
                    className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
                  >
                    {aiExplainLoading ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        <span>Explaining plan…</span>
                      </>
                    ) : (
                      <>
                        <Search className="h-4 w-4" />
                        <span>Explain plan with AI</span>
                      </>
                    )}
                  </button>
                </div>
                {aiExplainError && (
                  <p className="mt-2 text-sm text-red-600 dark:text-red-400">
                    {aiExplainError}
                  </p>
                )}
                {aiExplainResult && (
                  <div className="mt-3 max-h-80 overflow-auto rounded-md border border-gray-200 bg-white p-4 text-sm dark:border-neutral-700 dark:bg-neutral-900">
                    <ReactMarkdown>{aiExplainResult}</ReactMarkdown>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

