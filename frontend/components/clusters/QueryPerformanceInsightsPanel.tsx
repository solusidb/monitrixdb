"use client";

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  Search, RefreshCw, Loader2, AlertCircle, TrendingUp, 
  TrendingDown, Database, Clock, AlertTriangle, CheckCircle2,
  Zap, BarChart3, Lightbulb, X
} from 'lucide-react';
import { toast } from 'react-toastify';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, BarChart, Bar } from 'recharts';
import { QueryExplainPanel } from './QueryExplainPanel';

interface QueryPerformanceInsightsPanelProps {
  clusterId: string;
}

interface QueryFingerprint {
  fingerprint: string;
  normalized_query: string;
  original_query: string;
  parameters_count: number;
}

interface QueryTrend {
  fingerprint: string;
  timestamp: string;
  calls: number;
  total_time: number;
  mean_time: number;
  max_time: number;
  min_time: number;
}

interface QueryOptimizationSuggestion {
  fingerprint: string;
  normalized_query: string;
  issue: string;
  recommendation: string;
  priority: string;
  estimated_impact: string;
}

interface QueryPerformanceSummary {
  total_fingerprints?: number;
  slow_queries?: number;
  optimization_suggestions?: number;
  high_priority_suggestions?: number;
  avg_query_time_ms?: number;
}

interface QueryPerformanceInsightsResponse {
  cluster_id: string;
  fingerprints?: QueryFingerprint[];
  trends?: QueryTrend[];
  suggestions?: QueryOptimizationSuggestion[];
  summary?: QueryPerformanceSummary;
  timestamp: string;
}

export function QueryPerformanceInsightsPanel({ clusterId }: QueryPerformanceInsightsPanelProps) {
  const [selectedFingerprint, setSelectedFingerprint] = useState<string | null>(null);
  const [searchTerm, setSearchTerm] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [explainQuery, setExplainQuery] = useState<string | null>(null);

  const { data: fingerprintsData, isLoading: isLoadingFingerprints, error: fingerprintsError, refetch: refetchFingerprints } = useQuery<{
    items: QueryFingerprint[];
    total: number;
    limit: number;
    offset: number;
  }>({
    queryKey: ['query-fingerprints', clusterId, page, pageSize],
    queryFn: async () => {
      const offset = (page - 1) * pageSize;
      const response = await fetch(`/api/clusters/${clusterId}/queries/fingerprints?limit=${pageSize}&offset=${offset}`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch query fingerprints');
      }
      return response.json();
    },
    refetchInterval: 60000, // Refresh every minute
  });

  const { data: insightsData, isLoading: isLoadingInsights, error: insightsError, refetch: refetchInsights } = useQuery<QueryPerformanceInsightsResponse>({
    queryKey: ['query-performance-insights', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/queries/insights`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch query performance insights');
      }
      return response.json();
    },
    refetchInterval: 60000, // Refresh every minute
  });

  const { data: trendsData, isLoading: isLoadingTrends } = useQuery<QueryTrend[]>({
    queryKey: ['query-trends', clusterId, selectedFingerprint],
    queryFn: async () => {
      const url = selectedFingerprint
        ? `/api/clusters/${clusterId}/queries/trends?fingerprint=${encodeURIComponent(selectedFingerprint)}`
        : `/api/clusters/${clusterId}/queries/trends`;
      const response = await fetch(url);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch query trends');
      }
      return response.json();
    },
    enabled: true, // Always enabled, will fetch when selectedFingerprint changes
  });

  const isLoading = isLoadingFingerprints || isLoadingInsights;
  const error = fingerprintsError || insightsError;

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    const errorMessage = error instanceof Error ? error.message : 'Failed to load query performance insights';
    const needsPgStatStatements = errorMessage.toLowerCase().includes('pg_stat_statements') || errorMessage.toLowerCase().includes('shared_preload_libraries');
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 shrink-0 text-red-600 dark:text-red-400" />
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium text-red-800 dark:text-red-300">
              Failed to load query performance insights
            </p>
            <p className="mt-1 text-xs text-red-600 dark:text-red-400">
              {errorMessage}
            </p>
            {needsPgStatStatements && !errorMessage.includes('Parameter group') && !errorMessage.includes('SQL editor') && (
              <div className="mt-3 rounded-md bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 p-2 text-xs text-amber-800 dark:text-amber-200">
                <p className="font-medium mb-1">To enable Query Performance Insights:</p>
                <ol className="list-decimal list-inside space-y-0.5 ml-0.5">
                  <li>On each PostgreSQL node, edit <code className="bg-amber-100 dark:bg-amber-900/50 px-0.5 rounded">postgresql.conf</code> and add <code className="bg-amber-100 dark:bg-amber-900/50 px-0.5 rounded">pg_stat_statements</code> to <code className="bg-amber-100 dark:bg-amber-900/50 px-0.5 rounded">shared_preload_libraries</code> (e.g. <code className="bg-amber-100 dark:bg-amber-900/50 px-0.5 rounded">shared_preload_libraries = &apos;pg_stat_statements&apos;</code> or append to existing).</li>
                  <li>Restart PostgreSQL (or Patroni) on each node.</li>
                  <li>Ensure the <code className="bg-amber-100 dark:bg-amber-900/50 px-0.5 rounded">pg_stat_statements</code> extension is created: <code className="bg-amber-100 dark:bg-amber-900/50 px-0.5 rounded">CREATE EXTENSION IF NOT EXISTS pg_stat_statements;</code></li>
                </ol>
              </div>
            )}
          </div>
          <button
            onClick={() => {
              refetchFingerprints();
              refetchInsights();
            }}
            className="shrink-0 rounded px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100 dark:text-red-300 dark:hover:bg-red-900/30"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!fingerprintsData || !insightsData) {
    return null;
  }

  const { items: fingerprints = [], total: totalFingerprints = 0 } = fingerprintsData;
  const { suggestions = [], summary = {} as QueryPerformanceSummary } = insightsData;

  // Filter fingerprints by search term (client-side filtering on current page)
  const filteredFingerprints = fingerprints.filter(fp =>
    fp.normalized_query?.toLowerCase().includes(searchTerm.toLowerCase()) ||
    fp.original_query?.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const totalPages = Math.ceil(totalFingerprints / pageSize);

  // Use trendsData from separate query, filter by selected fingerprint if needed
  const selectedTrends = selectedFingerprint
    ? (trendsData || []).filter(t => t.fingerprint === selectedFingerprint)
    : (trendsData || []).slice(0, 10); // Show top 10 by default if no selection

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Query Performance Insights</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Analyze query patterns, trends, and optimization opportunities
          </p>
        </div>
        <button
          onClick={() => {
            refetchFingerprints();
            refetchInsights();
          }}
          className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {/* Summary Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Database className="h-5 w-5 text-blue-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Total Fingerprints</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {totalFingerprints || summary.total_fingerprints || 0}
              </p>
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Clock className="h-5 w-5 text-red-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Slow Queries</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {summary.slow_queries || 0}
              </p>
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Lightbulb className="h-5 w-5 text-amber-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Suggestions</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {summary.optimization_suggestions || 0}
              </p>
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Zap className="h-5 w-5 text-green-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Avg Query Time</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {(summary.avg_query_time_ms || 0).toFixed(1)}ms
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Query Fingerprints */}
      <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
        <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
          <div className="flex items-center justify-between">
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white">
              Query Fingerprints
              <span className="ml-2 text-xs font-normal text-gray-500 dark:text-neutral-400">
                ({totalFingerprints} total)
              </span>
            </h4>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
                <input
                  type="text"
                  placeholder="Search queries..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="w-64 rounded-md border border-gray-300 bg-white pl-10 pr-4 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-900"
                />
              </div>
            </div>
          </div>
        </div>
        <div className="overflow-x-auto">
          {filteredFingerprints.length === 0 ? (
            <div className="p-8 text-center text-sm text-gray-500 dark:text-neutral-400">
              No query fingerprints found
            </div>
          ) : (
            <>
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Normalized Query
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Parameters
                    </th>
                    <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {filteredFingerprints.map((fp) => (
                    <tr key={fp.fingerprint} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                      <td className="px-4 py-3">
                        <code className="text-xs text-gray-900 dark:text-white max-w-md truncate block">
                          {fp.normalized_query}
                        </code>
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                        {fp.parameters_count}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex items-center justify-end gap-2">
                          <button
                            onClick={() => {
                              setSelectedFingerprint(fp.fingerprint);
                              // Scroll to trends section
                              setTimeout(() => {
                                const trendsSection = document.getElementById('query-trends-section');
                                if (trendsSection) {
                                  trendsSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
                                }
                              }, 100);
                            }}
                            className="text-xs text-blue-600 hover:text-blue-700 dark:text-blue-400 font-medium"
                            title="View performance trends for this query"
                          >
                            View Trends
                          </button>
                          <button
                            onClick={() => {
                              setExplainQuery(fp.original_query || fp.normalized_query);
                            }}
                            className="text-xs text-green-600 hover:text-green-700 dark:text-green-400 font-medium"
                            title="Explain and optimize this query"
                          >
                            Explain
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {/* Pagination Controls */}
              <div className="border-t border-gray-200 px-6 py-4 dark:border-neutral-700">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Rows per page:</span>
                    <select
                      value={pageSize}
                      onChange={(e) => {
                        setPageSize(Number(e.target.value));
                        setPage(1);
                      }}
                      className="rounded-md border border-gray-300 bg-white px-2 py-1 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                    >
                      <option value={10}>10</option>
                      <option value={20}>20</option>
                      <option value={50}>50</option>
                      <option value={100}>100</option>
                    </select>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-sm text-gray-700 dark:text-neutral-300">
                      Page {page} of {totalPages} ({(page - 1) * pageSize + 1}-{Math.min(page * pageSize, totalFingerprints)} of {totalFingerprints})
                    </span>
                    <div className="flex items-center gap-1">
                      <button
                        onClick={() => setPage(1)}
                        disabled={page === 1}
                        className="rounded-md border border-gray-300 bg-white px-3 py-1 text-sm font-medium text-gray-700 disabled:opacity-50 disabled:cursor-not-allowed hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
                      >
                        First
                      </button>
                      <button
                        onClick={() => setPage(p => Math.max(1, p - 1))}
                        disabled={page === 1}
                        className="rounded-md border border-gray-300 bg-white px-3 py-1 text-sm font-medium text-gray-700 disabled:opacity-50 disabled:cursor-not-allowed hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
                      >
                        Previous
                      </button>
                      <button
                        onClick={() => setPage(p => Math.min(totalPages, p + 1))}
                        disabled={page === totalPages}
                        className="rounded-md border border-gray-300 bg-white px-3 py-1 text-sm font-medium text-gray-700 disabled:opacity-50 disabled:cursor-not-allowed hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
                      >
                        Next
                      </button>
                      <button
                        onClick={() => setPage(totalPages)}
                        disabled={page === totalPages}
                        className="rounded-md border border-gray-300 bg-white px-3 py-1 text-sm font-medium text-gray-700 disabled:opacity-50 disabled:cursor-not-allowed hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
                      >
                        Last
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Query Trends Chart */}
      {(selectedTrends.length > 0 || selectedFingerprint) && (
        <div id="query-trends-section" className="rounded-lg border border-gray-200 bg-white p-6 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-4">
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white">
              Query Performance Trends
              {selectedFingerprint && <span className="text-xs text-gray-500 ml-2">(Selected Query)</span>}
            </h4>
            {selectedFingerprint && (
              <button
                onClick={() => setSelectedFingerprint(null)}
                className="text-xs text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200"
              >
                Clear Selection
              </button>
            )}
          </div>
          {isLoadingTrends ? (
            <div className="flex items-center justify-center h-[300px]">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : selectedTrends.length > 0 ? (
            <ResponsiveContainer width="100%" height={300}>
              <LineChart data={selectedTrends}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis 
                  dataKey="timestamp" 
                  tickFormatter={(value) => new Date(value).toLocaleTimeString()}
                />
                <YAxis label={{ value: 'Time (ms)', angle: -90, position: 'insideLeft' }} />
                <Tooltip />
                <Line 
                  type="monotone" 
                  dataKey="mean_time" 
                  stroke="#3b82f6" 
                  name="Mean Time (ms)"
                  strokeWidth={2}
                />
                <Line 
                  type="monotone" 
                  dataKey="max_time" 
                  stroke="#ef4444" 
                  name="Max Time (ms)"
                  strokeWidth={2}
                />
              </LineChart>
            </ResponsiveContainer>
          ) : selectedFingerprint ? (
            <div className="flex items-center justify-center h-[300px] text-sm text-gray-500 dark:text-neutral-400">
              No trend data available for selected query fingerprint
            </div>
          ) : (
            <div className="flex items-center justify-center h-[300px] text-sm text-gray-500 dark:text-neutral-400">
              Select a query fingerprint to view trends
            </div>
          )}
        </div>
      )}

      {/* Optimization Suggestions */}
      {suggestions.length > 0 && (
        <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
          <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <Lightbulb className="h-5 w-5 text-amber-500" />
              Optimization Suggestions
            </h4>
          </div>
          <div className="p-6 space-y-4">
            {suggestions.map((suggestion, idx) => (
              <div
                key={idx}
                className={`rounded-lg border p-4 ${
                  suggestion.priority === 'high'
                    ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                    : suggestion.priority === 'medium'
                    ? 'border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/20'
                    : 'border-blue-200 bg-blue-50 dark:border-blue-900 dark:bg-blue-950/20'
                }`}
              >
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-2">
                      <span className={`text-xs font-semibold px-2 py-1 rounded ${
                        suggestion.priority === 'high'
                          ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                          : suggestion.priority === 'medium'
                          ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400'
                          : 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400'
                      }`}>
                        {suggestion.priority.toUpperCase()} PRIORITY
                      </span>
                    </div>
                    <p className="text-sm font-medium text-gray-900 dark:text-white mb-1">
                      {suggestion.issue}
                    </p>
                    <p className="text-sm text-gray-700 dark:text-neutral-300 mb-2">
                      {suggestion.recommendation}
                    </p>
                    <code className="text-xs text-gray-600 dark:text-neutral-400 block bg-gray-100 dark:bg-neutral-900 p-2 rounded mt-2">
                      {suggestion.normalized_query}
                    </code>
                    <p className="text-xs text-gray-500 dark:text-neutral-500 mt-2">
                      Estimated Impact: {suggestion.estimated_impact}
                    </p>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {explainQuery !== null && (
        <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 p-4">
          <div className="relative my-8 w-full max-w-5xl rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="sticky top-0 z-10 flex items-center justify-between border-b border-gray-200 bg-white px-4 py-3 dark:border-neutral-700 dark:bg-neutral-900">
              <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Explain query</h4>
              <button
                type="button"
                onClick={() => setExplainQuery(null)}
                className="rounded-md p-1 text-gray-500 hover:bg-gray-100 hover:text-gray-800 dark:hover:bg-neutral-800 dark:hover:text-white"
                aria-label="Close explain"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="max-h-[80vh] overflow-y-auto p-4">
              <QueryExplainPanel clusterId={clusterId} initialQuery={explainQuery} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

