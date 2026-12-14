'use client';

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Wrench,
  Server,
  RotateCcw,
  RefreshCw,
  Loader2,
  Copy,
  Check,
  Database,
  FileCode,
  ExternalLink,
  Activity,
  ArrowUpDown,
  TrendingUp,
} from 'lucide-react';
import { toast } from 'react-toastify';

interface ClickHouseOperationsPanelProps {
  clusterId: string;
  onOpenQueryTab?: () => void;
  onOpenQueryMonitorTab?: () => void;
  onOpenNodesTab?: () => void;
  onOpenTuningSubTab?: () => void;
  onOpenReplicationSubTab?: () => void;
}

function runQuery(clusterId: string, database: string, sql: string) {
  return fetch(`/api/clusters/${clusterId}/query/execute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      database,
      sql,
      timeout_seconds: 30,
      max_rows: 5000,
    }),
  }).then(async (res) => {
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || data?.error?.message || 'Query failed');
    return data as { columns: string[]; rows: Record<string, unknown>[] };
  });
}

const MERGETREE_TABLES_SQL = `SELECT database, name AS table_name, engine FROM system.tables WHERE engine LIKE '%MergeTree%' ORDER BY database, name`;

export function ClickHouseOperationsPanel({
  clusterId,
  onOpenQueryTab,
  onOpenQueryMonitorTab,
  onOpenNodesTab,
  onOpenTuningSubTab,
  onOpenReplicationSubTab,
}: ClickHouseOperationsPanelProps) {
  const [copied, setCopied] = useState<string | null>(null);

  const {
    data: tablesData,
    isLoading: tablesLoading,
    isError: tablesError,
    error: tablesErr,
    refetch: refetchTables,
  } = useQuery({
    queryKey: ['clickhouse-mergetree-tables', clusterId],
    queryFn: () => runQuery(clusterId, 'system', MERGETREE_TABLES_SQL),
    retry: 1,
  });

  const tablesRows = tablesData?.rows ?? [];
  const tablesColumns = tablesData?.columns ?? [];

  const copyToClipboard = (text: string, key: string) => {
    navigator.clipboard.writeText(text);
    setCopied(key);
    toast.success('Copied to clipboard');
    setTimeout(() => setCopied(null), 2000);
  };

  const copyOptimize = (db: string, table: string) => {
    const cmd = `OPTIMIZE TABLE ${db}.${table} FINAL`;
    copyToClipboard(cmd, `opt-${db}-${table}`);
  };

  const fullOptimizeScript = tablesRows
    .map((r: Record<string, unknown>) => {
      const db = r.database ?? r.database_name ?? '';
      const tbl = r.table_name ?? r.name ?? '';
      return `OPTIMIZE TABLE ${db}.${tbl} FINAL;`;
    })
    .join('\n');

  return (
    <div className="space-y-6">
      {/* Quick Actions */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">Cluster Operations</h3>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {onOpenQueryTab && (
            <button
              type="button"
              onClick={onOpenQueryTab}
              className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
            >
              <FileCode className="h-8 w-8 text-amber-500" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">SQL Editor</span>
              <span className="text-xs text-gray-500 dark:text-neutral-400">Run OPTIMIZE, queries</span>
            </button>
          )}
          {onOpenQueryMonitorTab && (
            <button
              type="button"
              onClick={onOpenQueryMonitorTab}
              className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
            >
              <Activity className="h-8 w-8 text-blue-500" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">Query Monitor</span>
              <span className="text-xs text-gray-500 dark:text-neutral-400">Running queries, log</span>
            </button>
          )}
          {onOpenTuningSubTab && (
            <button
              type="button"
              onClick={onOpenTuningSubTab}
              className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
            >
              <TrendingUp className="h-8 w-8 text-green-500" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">Tuning</span>
              <span className="text-xs text-gray-500 dark:text-neutral-400">Settings, table storage</span>
            </button>
          )}
          {onOpenReplicationSubTab && (
            <button
              type="button"
              onClick={onOpenReplicationSubTab}
              className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
            >
              <ArrowUpDown className="h-8 w-8 text-cyan-500" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">Replication</span>
              <span className="text-xs text-gray-500 dark:text-neutral-400">Replicated tables</span>
            </button>
          )}
          {onOpenNodesTab && (
            <button
              type="button"
              onClick={onOpenNodesTab}
              className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
            >
              <Server className="h-8 w-8 text-gray-500" />
              <span className="text-sm font-medium text-gray-900 dark:text-white">Nodes</span>
              <span className="text-xs text-gray-500 dark:text-neutral-400">Endpoints, status</span>
            </button>
          )}
        </div>
      </div>

      {/* Failover / Cluster */}
      <div id="failover-panel" className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-wrap items-start gap-3">
          <RotateCcw className="h-5 w-5 text-amber-500 mt-0.5 flex-shrink-0" />
          <div className="flex-1 min-w-0">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">ClickHouse Cluster</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
              ClickHouse runs as a distributed cluster. Scale by adding or removing nodes at the infrastructure level. Use the <strong>Nodes</strong> tab for status. For maintenance (e.g. OPTIMIZE TABLE), use the <strong>Query</strong> tab or clickhouse-client.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              {onOpenNodesTab && (
                <button
                  type="button"
                  onClick={onOpenNodesTab}
                  className="inline-flex items-center gap-2 rounded border border-gray-300 bg-white px-3 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                >
                  <Server className="h-3.5 w-3.5" /> Nodes tab
                </button>
              )}
              {onOpenReplicationSubTab && (
                <button
                  type="button"
                  onClick={onOpenReplicationSubTab}
                  className="inline-flex items-center gap-2 rounded border border-gray-300 bg-white px-3 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                >
                  <ArrowUpDown className="h-3.5 w-3.5" /> Replication
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Maintenance */}
      <div id="maintenance-panel" className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Wrench className="h-4 w-4" />
            Maintenance (MergeTree tables)
          </h3>
          <button
            type="button"
            onClick={() => refetchTables()}
            disabled={tablesLoading}
            className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
          >
            {tablesLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            Refresh
          </button>
        </div>
        <div className="p-4">
          <p className="text-xs text-gray-500 dark:text-neutral-400 mb-4">
            Run <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">OPTIMIZE TABLE db.table FINAL</code> to merge parts and reclaim space. Copy a single command below or the full script, then run it in the <strong>SQL Editor</strong>.
          </p>
          {tablesLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-amber-500" />
            </div>
          ) : tablesError ? (
            <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
              <p className="text-sm text-red-800 dark:text-red-200">{(tablesErr as Error)?.message || 'Failed to load tables'}</p>
              <button
                type="button"
                onClick={() => refetchTables()}
                className="mt-2 rounded border border-red-300 bg-white px-3 py-1.5 text-xs text-red-700 dark:bg-neutral-800 dark:text-red-200"
              >
                Retry
              </button>
            </div>
          ) : (
            <>
              <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
                <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                  <thead className="bg-gray-50 dark:bg-neutral-800">
                    <tr>
                      {tablesColumns.map((col) => (
                        <th
                          key={col}
                          className="px-4 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300"
                        >
                          {col}
                        </th>
                      ))}
                      <th className="px-4 py-2 text-right text-xs font-medium text-gray-700 dark:text-neutral-300 w-28">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                    {tablesRows.map((row: Record<string, unknown>, i) => {
                      const db = String(row.database ?? row.database_name ?? '');
                      const tbl = String(row.table_name ?? row.name ?? '');
                      const key = `opt-${db}-${tbl}`;
                      return (
                        <tr key={key || i}>
                          {tablesColumns.map((col) => (
                            <td key={col} className="px-4 py-2 text-sm text-gray-900 dark:text-neutral-200">
                              {row[col] != null ? String(row[col]) : '—'}
                            </td>
                          ))}
                          <td className="px-4 py-2 text-right">
                            <button
                              type="button"
                              onClick={() => copyOptimize(db, tbl)}
                              className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                            >
                              {copied === key ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                              Copy OPTIMIZE
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                    {tablesRows.length === 0 && (
                      <tr>
                        <td colSpan={(tablesColumns.length || 1) + 1} className="px-4 py-6 text-center text-sm text-gray-500 dark:text-neutral-400">
                          No MergeTree tables found. Create tables with MergeTree or ReplicatedMergeTree engine.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              {tablesRows.length > 0 && (
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => copyToClipboard(fullOptimizeScript, 'full-script')}
                    className="inline-flex items-center gap-2 rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
                  >
                    {copied === 'full-script' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                    Copy full OPTIMIZE script ({tablesRows.length} tables)
                  </button>
                  {onOpenQueryTab && (
                    <button
                      type="button"
                      onClick={onOpenQueryTab}
                      className="inline-flex items-center gap-2 rounded border border-gray-300 bg-white px-3 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                    >
                      <ExternalLink className="h-3.5 w-3.5" /> Open SQL Editor
                    </button>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
