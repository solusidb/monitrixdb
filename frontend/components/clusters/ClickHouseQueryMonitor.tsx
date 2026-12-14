'use client';

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  History,
  RefreshCw,
  Loader2,
  Trash2,
  AlertCircle,
  FileCode,
  FileText,
} from 'lucide-react';
import { toast } from 'react-toastify';
import { QueryExplainPanel } from './QueryExplainPanel';
import { QueryAnalyticsHistoryView } from './QueryMonitor/QueryAnalyticsHistoryView';
import { AdvisorsPanel } from './AdvisorsPanel';

interface ClickHouseQueryMonitorProps {
  clusterId: string;
  engine?: string;
}

type SubView = 'running' | 'log' | 'qan' | 'explain' | 'advisors';

const RUNNING_SQL = `SELECT query_id, user, query, elapsed, memory_usage, read_rows, written_rows FROM system.processes`;

function buildQueryLogSql(hours: number, limit: number) {
  return `SELECT event_time, query_duration_ms, read_rows, written_rows, memory_usage, query, exception, type FROM system.query_log WHERE event_time >= now() - toIntervalHour(${hours}) ORDER BY event_time DESC LIMIT ${limit}`;
}

function runClickHouseQuery(clusterId: string, database: string, sql: string): Promise<{ columns: string[]; rows: Record<string, unknown>[] }> {
  return fetch(`/api/clusters/${clusterId}/query/execute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      database,
      sql,
      timeout_seconds: 60,
      max_rows: 5000,
    }),
  }).then(async (res) => {
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || data?.error?.message || 'Query failed');
    return { columns: data.columns || [], rows: data.rows || [] };
  });
}

export function ClickHouseQueryMonitor({
  clusterId,
  engine = 'clickhouse',
}: ClickHouseQueryMonitorProps) {
  const [activeView, setActiveView] = useState<SubView>('running');
  const [logHours, setLogHours] = useState(1);
  const [logLimit] = useState(200);
  const queryClient = useQueryClient();

  const {
    data: runningData,
    isLoading: runningLoading,
    isFetching: runningFetching,
    refetch: refetchRunning,
  } = useQuery({
    queryKey: ['clickhouse-processes', clusterId],
    queryFn: () => runClickHouseQuery(clusterId, 'system', RUNNING_SQL),
    refetchInterval: activeView === 'running' ? 5000 : false,
    retry: 1,
  });

  const {
    data: logData,
    isLoading: logLoading,
    isFetching: logFetching,
    refetch: refetchLog,
  } = useQuery({
    queryKey: ['clickhouse-query-log', clusterId, logHours, logLimit],
    queryFn: () => runClickHouseQuery(clusterId, 'system', buildQueryLogSql(logHours, logLimit)),
    enabled: activeView === 'log',
    refetchInterval: activeView === 'log' ? 30000 : false,
    retry: 1,
  });

  const killMutation = useMutation({
    mutationFn: async (queryId: string) => {
      return runClickHouseQuery(clusterId, 'system', `KILL QUERY WHERE query_id = '${queryId.replace(/'/g, "''")}'`);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['clickhouse-processes', clusterId] });
      toast.success('Query kill requested');
    },
    onError: (e: Error) => {
      toast.error(e.message);
    },
  });

  const runningRows = runningData?.rows ?? [];
  const runningColumns = runningData?.columns ?? [];
  const logRows = logData?.rows ?? [];
  const logColumns = logData?.columns ?? [];

  const subTabs: Array<{ key: SubView; label: string; icon: React.ComponentType<{ className?: string }> }> = [
    { key: 'running', label: 'Running queries', icon: Activity },
    { key: 'log', label: 'Query log', icon: History },
    { key: 'qan', label: 'QAN history', icon: Activity },
    { key: 'explain', label: 'Explain', icon: FileCode },
    { key: 'advisors', label: 'Advisors', icon: FileText },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4 border-b border-gray-200 dark:border-neutral-700 pb-4">
        <nav className="flex gap-2">
          {subTabs.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeView === tab.key;
            return (
              <button
                key={tab.key}
                onClick={() => setActiveView(tab.key)}
                className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
                    : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>
        {activeView === 'running' && (
          <button
            type="button"
            onClick={() => refetchRunning()}
            disabled={runningFetching}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
          >
            {runningFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
            Refresh
          </button>
        )}
        {activeView === 'log' && (
          <>
            <select
              value={logHours}
              onChange={(e) => setLogHours(Number(e.target.value))}
              className="rounded border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            >
              <option value={1}>Last 1 hour</option>
              <option value={6}>Last 6 hours</option>
              <option value={24}>Last 24 hours</option>
              <option value={72}>Last 3 days</option>
            </select>
            <button
              type="button"
              onClick={() => refetchLog()}
              disabled={logFetching}
              className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
            >
              {logFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
              Refresh
            </button>
          </>
        )}
      </div>

      {activeView === 'running' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Current queries (system.processes)</h3>
            <span className="text-xs text-gray-500 dark:text-neutral-400">Auto-refresh every 5s</span>
          </div>
          {runningLoading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-8 w-8 animate-spin text-amber-500" />
            </div>
          ) : runningColumns.length === 0 && runningRows.length === 0 ? (
            <div className="py-8 text-center text-sm text-gray-500 dark:text-neutral-400">
              No running queries or unable to load (check SSH and clickhouse-client on the node).
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    {runningColumns.map((col) => (
                      <th
                        key={col}
                        className="px-3 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300 whitespace-nowrap"
                      >
                        {col}
                      </th>
                    ))}
                    <th className="px-3 py-2 text-right text-xs font-medium text-gray-700 dark:text-neutral-300 w-20">
                      Action
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {runningRows.map((row: Record<string, unknown>, i) => {
                    const queryId = row.query_id != null ? String(row.query_id) : '';
                    return (
                      <tr key={queryId || i}>
                        {runningColumns.map((col) => (
                          <td
                            key={col}
                            className="px-3 py-2 text-sm text-gray-900 dark:text-neutral-200 max-w-md truncate"
                            title={row[col] != null ? String(row[col]) : ''}
                          >
                            {col === 'query' && row[col]
                              ? String(row[col]).slice(0, 120) + (String(row[col]).length > 120 ? '…' : '')
                              : row[col] != null
                                ? String(row[col])
                                : '—'}
                          </td>
                        ))}
                        <td className="px-3 py-2 text-right">
                          {queryId && (
                            <button
                              type="button"
                              onClick={() => killMutation.mutate(queryId)}
                              disabled={killMutation.isPending}
                              className="inline-flex items-center gap-1 rounded text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20 px-2 py-1 text-xs font-medium"
                              title="Kill query"
                            >
                              <Trash2 className="h-3.5 w-3.5" /> Kill
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {activeView === 'qan' && (
        <QueryAnalyticsHistoryView clusterId={clusterId} enginePath="clickhouse" />
      )}

      {activeView === 'explain' && (
        <QueryExplainPanel clusterId={clusterId} engine="clickhouse" />
      )}

      {activeView === 'advisors' && (
        <AdvisorsPanel clusterId={clusterId} engine={engine} />
      )}

      {activeView === 'log' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Query log (system.query_log)</h3>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
              Finished and failed queries. Long-running queries also appear in Running queries.
            </p>
          </div>
          {logLoading ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-8 w-8 animate-spin text-amber-500" />
            </div>
          ) : logColumns.length === 0 && logRows.length === 0 ? (
            <div className="py-8 text-center text-sm text-gray-500 dark:text-neutral-400">
              No query log entries or unable to load.
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[70vh] overflow-y-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800 sticky top-0 z-10">
                  <tr>
                    {logColumns.map((col) => (
                      <th
                        key={col}
                        className="px-3 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300 whitespace-nowrap"
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {logRows.map((row: Record<string, unknown>, i) => (
                    <tr key={i}>
                      {logColumns.map((col) => (
                        <td
                          key={col}
                          className={`px-3 py-2 text-sm max-w-md truncate ${
                            col === 'exception' && row[col]
                              ? 'text-red-600 dark:text-red-400'
                              : 'text-gray-900 dark:text-neutral-200'
                          }`}
                          title={row[col] != null ? String(row[col]) : ''}
                        >
                          {col === 'query' && row[col]
                            ? String(row[col]).slice(0, 100) + (String(row[col]).length > 100 ? '…' : '')
                            : row[col] != null
                              ? String(row[col])
                              : '—'}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {activeView !== 'advisors' && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-900/20">
          <div className="flex items-start gap-2">
            <AlertCircle className="h-4 w-4 text-amber-600 dark:text-amber-400 mt-0.5 shrink-0" />
            <p className="text-xs text-amber-800 dark:text-amber-200">
              Data is read from <strong>system.processes</strong> and <strong>system.query_log</strong> via the cluster primary node (SSH + clickhouse-client). For more metrics and charts use <strong>Dashboards → Database → ClickHouse Overview</strong>.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
