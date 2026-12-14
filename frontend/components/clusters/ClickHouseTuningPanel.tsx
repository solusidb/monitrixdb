'use client';

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Settings,
  RefreshCw,
  Loader2,
  Database,
  Zap,
  ExternalLink,
  AlertCircle,
  FileText,
  HardDrive,
  Copy,
  Check,
} from 'lucide-react';
import { toast } from 'react-toastify';

interface ClickHouseTuningPanelProps {
  clusterId: string;
  onOpenQueryTab?: () => void;
}

const KEY_SETTINGS = [
  'max_memory_usage',
  'max_threads',
  'max_execution_time',
  'max_rows_to_read',
  'max_bytes_to_read',
  'max_memory_usage_for_user',
  'max_concurrent_queries_for_user',
  'merge_tree_min_rows_for_concurrent_read',
  'merge_tree_min_bytes_for_concurrent_read',
];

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

function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${Number((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
}

export function ClickHouseTuningPanel({ clusterId, onOpenQueryTab }: ClickHouseTuningPanelProps) {
  const [activeSection, setActiveSection] = useState<'settings' | 'storage' | 'suggestions' | 'recommendations'>('settings');
  const [copiedOptimize, setCopiedOptimize] = useState<string | null>(null);

  const { data: tuningRecommendations, isLoading: tuningLoading } = useQuery({
    queryKey: ['clickhouse-tuning', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/clickhouse/tuning`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || 'Failed to load tuning recommendations');
      }
      return res.json() as Promise<{
        guidelines?: string[];
        order_by_recommendations?: Array<{ table: string; recommended_order_by: string; reason: string }>;
        primary_key_recommendations?: Array<{ table: string; recommended_pk: string; reason: string }>;
        projection_recommendations?: Array<{ projection_name: string; definition: string; reason: string }>;
        parameter_recommendations?: Array<{ parameter: string; recommended_value: string; reason: string }>;
      }>;
    },
    enabled: activeSection === 'recommendations',
    retry: false,
  });

  const {
    data: settingsData,
    isLoading: settingsLoading,
    isError: settingsError,
    error: settingsErr,
    refetch: refetchSettings,
  } = useQuery({
    queryKey: ['clickhouse-settings', clusterId],
    queryFn: () =>
      runQuery(
        clusterId,
        'system',
        `SELECT name, value, changed FROM system.settings WHERE name IN (${KEY_SETTINGS.map((s) => `'${s}'`).join(',')}) ORDER BY name`
      ),
    retry: 1,
  });

  const { data: partsData, isLoading: partsLoading, refetch: refetchParts } = useQuery({
    queryKey: ['clickhouse-parts', clusterId],
    queryFn: () =>
      runQuery(
        clusterId,
        'system',
        `SELECT database, table, sum(rows) AS rows, sum(bytes_on_disk) AS bytes_on_disk FROM system.parts WHERE active = 1 GROUP BY database, table ORDER BY bytes_on_disk DESC LIMIT 100`
      ),
    enabled: activeSection === 'storage',
    retry: 1,
  });

  const settingsRows = settingsData?.rows ?? [];
  const settingsColumns = settingsData?.columns ?? [];
  const partsRows = partsData?.rows ?? [];
  const partsColumns = partsData?.columns ?? [];

  const copyOptimize = (db: string, table: string) => {
    const cmd = `OPTIMIZE TABLE ${db}.${table} FINAL`;
    navigator.clipboard.writeText(cmd);
    setCopiedOptimize(`${db}.${table}`);
    toast.success('Command copied');
    setTimeout(() => setCopiedOptimize(null), 2000);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap gap-2 border-b border-gray-200 dark:border-neutral-700 pb-4">
        <button
          type="button"
          onClick={() => setActiveSection('settings')}
          className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            activeSection === 'settings'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
              : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
          }`}
        >
          <Settings className="h-4 w-4" />
          Server settings
        </button>
        <button
          type="button"
          onClick={() => setActiveSection('storage')}
          className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            activeSection === 'storage'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
              : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
          }`}
        >
          <HardDrive className="h-4 w-4" />
          Table storage
        </button>
        <button
          type="button"
          onClick={() => setActiveSection('suggestions')}
          className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            activeSection === 'suggestions'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
              : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
          }`}
        >
          <Zap className="h-4 w-4" />
          Suggestions
        </button>
        <button
          type="button"
          onClick={() => setActiveSection('recommendations')}
          className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            activeSection === 'recommendations'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
              : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
          }`}
        >
          <FileText className="h-4 w-4" />
          ORDER BY / PK / Tuning
        </button>
      </div>

      {activeSection === 'settings' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Key server settings (system.settings)</h3>
            <button
              type="button"
              onClick={() => refetchSettings()}
              disabled={settingsLoading}
              className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
            >
              {settingsLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              Refresh
            </button>
          </div>
          {settingsLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-amber-500" />
            </div>
          ) : settingsError ? (
            <div className="px-4 py-6 text-center">
              <p className="text-sm text-red-600 dark:text-red-400">
                {(settingsErr as Error)?.message || 'Failed to load settings'}
              </p>
              <button
                type="button"
                onClick={() => refetchSettings()}
                className="mt-2 rounded border border-gray-300 bg-white px-3 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50"
              >
                Retry
              </button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    {settingsColumns.map((col) => (
                      <th
                        key={col}
                        className="px-4 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300"
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {settingsRows.map((row: Record<string, unknown>, i) => (
                    <tr key={i}>
                      {settingsColumns.map((col) => (
                        <td
                          key={col}
                          className="px-4 py-2 text-sm text-gray-900 dark:text-neutral-200 max-w-md"
                        >
                          {row[col] != null ? String(row[col]) : '—'}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {settingsRows.length === 0 && (
                    <tr>
                      <td colSpan={settingsColumns.length || 1} className="px-4 py-4 text-sm text-gray-500 dark:text-neutral-400">
                        No settings loaded. Check cluster connection (Query tab / SSH).
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {activeSection === 'storage' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Table storage (system.parts)</h3>
            <button
              type="button"
              onClick={() => refetchParts()}
              disabled={partsLoading}
              className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
            >
              {partsLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              Refresh
            </button>
          </div>
          {partsLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-amber-500" />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    {partsColumns.map((col) => (
                      <th key={col} className="px-4 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300">
                        {col}
                      </th>
                    ))}
                    <th className="px-4 py-2 text-right text-xs font-medium text-gray-700 dark:text-neutral-300 w-28">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {partsRows.map((row: Record<string, unknown>, i) => {
                    const db = row.database != null ? String(row.database) : '';
                    const tbl = row.table != null ? String(row.table) : '';
                    const bytes = row.bytes_on_disk != null ? Number(row.bytes_on_disk) : 0;
                    const key = `${db}.${tbl}`;
                    return (
                      <tr key={key || i}>
                        {partsColumns.map((col) => (
                          <td key={col} className="px-4 py-2 text-sm text-gray-900 dark:text-neutral-200">
                            {col === 'bytes_on_disk' ? formatBytes(bytes) : row[col] != null ? String(row[col]) : '—'}
                          </td>
                        ))}
                        <td className="px-4 py-2 text-right">
                          <button
                            type="button"
                            onClick={() => copyOptimize(db, tbl)}
                            className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                          >
                            {copiedOptimize === key ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                            Copy OPTIMIZE
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                  {partsRows.length === 0 && (
                    <tr>
                      <td colSpan={(partsColumns.length || 1) + 1} className="px-4 py-4 text-sm text-gray-500 dark:text-neutral-400">
                        No parts data. Check cluster connection.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
          <div className="px-4 py-2 border-t border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800/50 text-xs text-gray-600 dark:text-neutral-400">
            Copy <code>OPTIMIZE TABLE db.table FINAL</code> and run it in the <strong>SQL Editor</strong> to merge parts and reclaim space.
          </div>
        </div>
      )}

      {activeSection === 'recommendations' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">ORDER BY, Primary Key &amp; Parameter Recommendations</h3>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
              Guidelines and example recommendations for ClickHouse schema and server parameters.
            </p>
          </div>
          <div className="p-4 space-y-4">
            {tuningLoading ? (
              <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-neutral-400 py-4">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading…
              </div>
            ) : tuningRecommendations ? (
              <>
                {tuningRecommendations.guidelines && tuningRecommendations.guidelines.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase text-gray-500 dark:text-neutral-400 mb-2">Guidelines</h4>
                    <ul className="list-disc list-inside space-y-1 text-sm text-gray-700 dark:text-neutral-300">
                      {tuningRecommendations.guidelines.map((g, i) => (
                        <li key={i}>{g}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {tuningRecommendations.parameter_recommendations && tuningRecommendations.parameter_recommendations.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase text-gray-500 dark:text-neutral-400 mb-2">Parameters</h4>
                    <div className="space-y-2">
                      {tuningRecommendations.parameter_recommendations.map((p, i) => (
                        <div key={i} className="rounded-lg border border-gray-200 dark:border-neutral-700 p-3 text-sm">
                          <span className="font-mono font-medium text-gray-900 dark:text-white">{p.parameter}</span>
                          <span className="text-gray-500 dark:text-neutral-400"> → {p.recommended_value}</span>
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">{p.reason}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {tuningRecommendations.order_by_recommendations && tuningRecommendations.order_by_recommendations.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase text-gray-500 dark:text-neutral-400 mb-2">ORDER BY</h4>
                    <div className="space-y-2">
                      {tuningRecommendations.order_by_recommendations.map((r, i) => (
                        <div key={i} className="rounded-lg border border-gray-200 dark:border-neutral-700 p-3 text-sm">
                          <code className="text-gray-900 dark:text-white">{r.recommended_order_by}</code>
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">{r.reason}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {tuningRecommendations.primary_key_recommendations && tuningRecommendations.primary_key_recommendations.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase text-gray-500 dark:text-neutral-400 mb-2">Primary key</h4>
                    <div className="space-y-2">
                      {tuningRecommendations.primary_key_recommendations.map((r, i) => (
                        <div key={i} className="rounded-lg border border-gray-200 dark:border-neutral-700 p-3 text-sm">
                          <code className="text-gray-900 dark:text-white">{r.recommended_pk}</code>
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">{r.reason}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {tuningRecommendations.projection_recommendations && tuningRecommendations.projection_recommendations.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase text-gray-500 dark:text-neutral-400 mb-2">Projections</h4>
                    <div className="space-y-2">
                      {tuningRecommendations.projection_recommendations.map((r: { projection_name: string; definition: string; reason: string }, i: number) => (
                        <div key={i} className="rounded-lg border border-gray-200 dark:border-neutral-700 p-3 text-sm">
                          <code className="text-gray-900 dark:text-white">{r.projection_name}</code>
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400 break-all">{r.definition}</p>
                          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-500">{r.reason}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            ) : (
              <p className="text-sm text-gray-500 dark:text-neutral-400">No recommendations loaded. Check cluster connection.</p>
            )}
          </div>
        </div>
      )}

      {activeSection === 'suggestions' && (
        <div className="space-y-4">
          <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 p-4">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <Database className="h-4 w-4" />
              OPTIMIZE tables
            </h3>
            <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
              Run <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">OPTIMIZE TABLE db.table FINAL</code> to merge parts and free space. Use the <strong>SQL Editor</strong> tab to run it.
            </p>
            {onOpenQueryTab && (
              <button
                type="button"
                onClick={onOpenQueryTab}
                className="mt-3 inline-flex items-center gap-2 rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
              >
                <ExternalLink className="h-3.5 w-3.5" /> Open SQL Editor
              </button>
            )}
          </div>
          <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 p-4">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <FileText className="h-4 w-4" />
              Useful queries
            </h3>
            <ul className="mt-2 space-y-1 text-xs text-gray-600 dark:text-neutral-400">
              <li>• <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">SELECT * FROM system.merge_tree_settings</code> — merge tree config</li>
              <li>• <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">SELECT * FROM system.metrics</code> — current metrics</li>
              <li>• <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">SELECT * FROM system.asynchronous_metrics</code> — async metrics</li>
            </ul>
            <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
              Run these in the <strong>SQL Editor</strong> or <strong>Query Monitor</strong> tab.
            </p>
          </div>
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-900/20 flex items-start gap-3">
            <AlertCircle className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            <p className="text-xs text-amber-800 dark:text-amber-200">
              To change settings at runtime use <code>SET setting_name = value</code> in a session, or edit <code>config.xml</code> / <code>users.xml</code> on the server and restart ClickHouse.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
