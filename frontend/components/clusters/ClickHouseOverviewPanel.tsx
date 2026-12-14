"use client";

import React, { useState, useEffect, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Database,
  Copy,
  Check,
  ExternalLink,
  Server,
  Link2,
  RefreshCw,
  Loader2,
  Activity,
  HardDrive,
  BarChart3,
} from 'lucide-react';
import { toast } from 'react-toastify';
import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip } from 'recharts';

interface ClickHouseOverviewPanelProps {
  clusterId: string;
  endpoints?: Record<string, unknown> | null;
  nodes?: Array<{ ip?: string; hostname?: string; role?: string; labels?: Record<string, unknown> }>;
  engine?: string;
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

const METRICS_SQL = `SELECT metric, value FROM system.metrics WHERE metric IN ('Query', 'MemoryTracking', 'Merge', 'PartMutation', 'ReplicationQueue', 'TCPConnection', 'HTTPConnection', 'OpenFileDescriptors')`;
const EVENTS_SQL = `SELECT event, value FROM system.events WHERE event IN ('SelectedRows', 'SelectedBytes', 'InsertedRows', 'InsertedBytes', 'Query', 'SelectQuery', 'InsertQuery')`;

function formatBytes(n: number): string {
  if (n === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(n) / Math.log(k));
  return `${Number((n / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
}

function formatNumber(n: number): string {
  if (n >= 1e12) return `${(n / 1e12).toFixed(2)}T`;
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(2)}K`;
  return String(n);
}

export function ClickHouseOverviewPanel({
  clusterId,
  endpoints,
  nodes = [],
  engine,
}: ClickHouseOverviewPanelProps) {
  const [copied, setCopied] = useState<string | null>(null);
  const [metricsHistory, setMetricsHistory] = useState<Array<{ time: string; Query: number; MemoryTracking: number }>>([]);

  const readWrite =
    endpoints && typeof endpoints === 'object' && 'read_write' in endpoints
      ? String((endpoints as Record<string, string>).read_write)
      : '';

  const handleCopy = (text: string, label: string) => {
    if (!text) return;
    navigator.clipboard.writeText(text).then(() => {
      setCopied(label);
      toast.success(`${label} copied to clipboard`);
      setTimeout(() => setCopied(null), 2000);
    });
  };

  const primaryNodes = nodes.filter((n) => (n.role || '').toLowerCase() === 'primary');
  const replicaNodes = nodes.filter((n) => (n.role || '').toLowerCase() === 'replica');

  const getHttpUrl = (ip: string, labels?: Record<string, unknown>) => {
    const port = labels?.server_port || labels?.port || labels?.clickhouse_http_port || 8123;
    return `http://${ip}:${port}`;
  };

  const getNativePort = (labels?: Record<string, unknown>) => {
    return labels?.clickhouse_tcp_port || labels?.port || 9000;
  };

  const { data: metricsData, isLoading: metricsLoading, refetch: refetchMetrics } = useQuery({
    queryKey: ['clickhouse-overview-metrics', clusterId],
    queryFn: () => runQuery(clusterId, 'system', METRICS_SQL),
    refetchInterval: 15000,
    retry: 1,
  });

  const { data: eventsData, isLoading: eventsLoading, refetch: refetchEvents } = useQuery({
    queryKey: ['clickhouse-overview-events', clusterId],
    queryFn: () => runQuery(clusterId, 'system', EVENTS_SQL),
    refetchInterval: 60000,
    retry: 1,
  });

  const metricsMap = useMemo(() => {
    const rows = metricsData?.rows ?? [];
    return Object.fromEntries(
      rows.map((r: Record<string, unknown>) => [String(r.metric), Number(r.value) ?? 0])
    );
  }, [metricsData]);

  const eventsMap = useMemo(() => {
    const rows = eventsData?.rows ?? [];
    return Object.fromEntries(
      rows.map((r: Record<string, unknown>) => [String(r.event), Number(r.value) ?? 0])
    );
  }, [eventsData]);

  useEffect(() => {
    if (!metricsData?.rows?.length) return;
    const rowMap = Object.fromEntries(
      (metricsData.rows as Record<string, unknown>[]).map((r) => [String(r.metric), Number(r.value) ?? 0])
    );
    setMetricsHistory((prev) =>
      [...prev.slice(-29), { time: new Date().toLocaleTimeString(), Query: rowMap['Query'] ?? 0, MemoryTracking: rowMap['MemoryTracking'] ?? 0 }]
    );
  }, [metricsData]);

  const chartData = useMemo(
    () => metricsHistory.map((h, i) => ({ ...h, index: i })),
    [metricsHistory]
  );

  return (
    <div className="space-y-6">
      {/* Metrics & charts */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="flex items-center justify-between border-b border-gray-200 dark:border-neutral-700 px-4 py-3">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <BarChart3 className="h-4 w-4 text-amber-500" />
            Metrics
          </h3>
          <button
            type="button"
            onClick={() => { refetchMetrics(); refetchEvents(); }}
            disabled={metricsLoading}
            className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 disabled:opacity-50"
          >
            {metricsLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            Refresh
          </button>
        </div>
        <div className="p-4 space-y-4">
          {metricsLoading && !metricsData ? (
            <div className="flex justify-center py-8">
              <Loader2 className="h-8 w-8 animate-spin text-amber-500" />
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <MetricCard title="Active queries" value={metricsMap['Query']} icon={Activity} />
                <MetricCard title="Memory" value={metricsMap['MemoryTracking']} formatter={formatBytes} icon={HardDrive} />
                <MetricCard title="Merges" value={metricsMap['Merge']} icon={BarChart3} />
                <MetricCard title="TCP connections" value={metricsMap['TCPConnection']} icon={Server} />
                <MetricCard title="HTTP connections" value={metricsMap['HTTPConnection']} icon={Link2} />
                <MetricCard title="Replication queue" value={metricsMap['ReplicationQueue']} icon={Database} />
                <MetricCard title="Part mutations" value={metricsMap['PartMutation']} icon={Database} />
                <MetricCard title="Open FDs" value={metricsMap['OpenFileDescriptors']} icon={Server} />
              </div>
              {chartData.length >= 2 && (
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-3">
                    <h4 className="text-xs font-medium text-gray-600 dark:text-neutral-400 mb-2">Active queries (last samples)</h4>
                    <ResponsiveContainer width="100%" height={120}>
                      <AreaChart data={chartData} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                        <defs>
                          <linearGradient id="ch-query" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#f59e0b" stopOpacity={0.3} />
                            <stop offset="100%" stopColor="#f59e0b" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" className="stroke-gray-200 dark:stroke-neutral-700" />
                        <XAxis dataKey="time" tick={{ fontSize: 9 }} />
                        <YAxis tick={{ fontSize: 9 }} width={28} />
                        <Tooltip formatter={(v: number) => [v, 'Queries']} labelFormatter={(t) => t} />
                        <Area type="monotone" dataKey="Query" stroke="#f59e0b" fill="url(#ch-query)" strokeWidth={1.5} />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                  <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-3">
                    <h4 className="text-xs font-medium text-gray-600 dark:text-neutral-400 mb-2">Memory (last samples)</h4>
                    <ResponsiveContainer width="100%" height={120}>
                      <AreaChart data={chartData} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                        <defs>
                          <linearGradient id="ch-mem" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#06b6d4" stopOpacity={0.3} />
                            <stop offset="100%" stopColor="#06b6d4" stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" className="stroke-gray-200 dark:stroke-neutral-700" />
                        <XAxis dataKey="time" tick={{ fontSize: 9 }} />
                        <YAxis tick={{ fontSize: 9 }} width={40} tickFormatter={(v) => formatBytes(v)} />
                        <Tooltip formatter={(v: number) => [formatBytes(v), 'Memory']} labelFormatter={(t) => t} />
                        <Area type="monotone" dataKey="MemoryTracking" stroke="#06b6d4" fill="url(#ch-mem)" strokeWidth={1.5} />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Events (cumulative) */}
      {eventsData && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="border-b border-gray-200 dark:border-neutral-700 px-4 py-3">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Events (since start)</h3>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">Cumulative counters from system.events</p>
          </div>
          <div className="p-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <MetricCard title="Selected rows" value={eventsMap['SelectedRows']} formatter={formatNumber} icon={Database} />
              <MetricCard title="Selected bytes" value={eventsMap['SelectedBytes']} formatter={formatBytes} icon={HardDrive} />
              <MetricCard title="Inserted rows" value={eventsMap['InsertedRows']} formatter={formatNumber} icon={Database} />
              <MetricCard title="Inserted bytes" value={eventsMap['InsertedBytes']} formatter={formatBytes} icon={HardDrive} />
              <MetricCard title="Queries" value={eventsMap['Query']} formatter={formatNumber} icon={Activity} />
              <MetricCard title="Select queries" value={eventsMap['SelectQuery']} formatter={formatNumber} icon={Activity} />
              <MetricCard title="Insert queries" value={eventsMap['InsertQuery']} formatter={formatNumber} icon={Activity} />
            </div>
          </div>
        </div>
      )}

      {/* Connection & nodes (existing) */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="border-b border-gray-200 dark:border-neutral-800 px-6 py-4">
          <div className="flex items-center gap-2">
            <Database className="h-5 w-5 text-amber-600 dark:text-amber-400" />
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">ClickHouse</h3>
          </div>
          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
            {engine || 'ClickHouse'} • HTTP interface (port 8123) and native protocol (port 9000).
          </p>
        </div>
        <div className="p-6 space-y-6">
          {readWrite && (
            <div>
              <div className="flex items-center justify-between gap-2 mb-2">
                <label className="text-sm font-medium text-gray-700 dark:text-neutral-300 flex items-center gap-2">
                  <Server className="h-4 w-4" />
                  Endpoint (primary)
                </label>
                <button
                  type="button"
                  onClick={() => handleCopy(readWrite, 'Endpoint')}
                  className="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200 hover:bg-gray-100 dark:hover:bg-neutral-800"
                >
                  {copied === 'Endpoint' ? <Check className="h-4 w-4 text-green-500" /> : <Copy className="h-4 w-4" />}
                  Copy
                </button>
              </div>
              <p className="rounded-lg bg-gray-50 dark:bg-neutral-800/80 px-3 py-2 text-sm font-mono text-gray-800 dark:text-neutral-200">
                {readWrite}
              </p>
              <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                Use for native client: clickhouse-client --host &lt;host&gt; --port 9000 (or HTTP port 8123 for HTTP interface).
              </p>
            </div>
          )}

          {primaryNodes.length > 0 && (
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300 flex items-center gap-2 mb-2">
                <Link2 className="h-4 w-4" />
                HTTP interface (port 8123)
              </label>
              <ul className="space-y-2">
                {primaryNodes.map((n, i) => {
                  const ip = n.ip || n.hostname || '';
                  const labels = (n.labels || {}) as Record<string, unknown>;
                  const url = getHttpUrl(ip, labels);
                  return (
                    <li key={ip || i} className="flex items-center gap-2 flex-wrap">
                      <code className="rounded bg-gray-100 dark:bg-neutral-800 px-2 py-1 text-xs font-mono">{url}</code>
                      <a
                        href={url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-blue-600 hover:text-blue-800 dark:text-blue-400 dark:hover:text-blue-300"
                      >
                        <ExternalLink className="h-3 w-3" />
                        Open
                      </a>
                      <button
                        type="button"
                        onClick={() => handleCopy(url, 'HTTP URL')}
                        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-gray-500 hover:text-gray-700 dark:hover:text-neutral-300"
                      >
                        {copied === 'HTTP URL' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                      </button>
                    </li>
                  );
                })}
              </ul>
              <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                Run SQL in browser or use: curl &apos;http://&lt;host&gt;:8123/?query=SELECT%201&apos;
              </p>
            </div>
          )}

          <div className="pt-4 border-t border-gray-200 dark:border-neutral-800">
            <h4 className="text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Nodes</h4>
            <ul className="space-y-1.5 text-sm">
              {primaryNodes.map((n, i) => (
                <li key={n.ip || i} className="flex items-center gap-2 text-gray-700 dark:text-neutral-300">
                  <span className="inline-flex items-center rounded bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-300 px-1.5 py-0.5 text-xs font-medium">Primary</span>
                  {n.ip || n.hostname || '—'}
                  <span className="text-gray-500 dark:text-neutral-500 text-xs">
                    HTTP {String((n.labels as Record<string, unknown>)?.server_port || (n.labels as Record<string, unknown>)?.port || 8123)} · Native {String(getNativePort((n.labels as Record<string, unknown>)))}
                  </span>
                </li>
              ))}
              {replicaNodes.map((n, i) => (
                <li key={n.ip || i} className="flex items-center gap-2 text-gray-600 dark:text-neutral-400">
                  <span className="inline-flex items-center rounded bg-gray-100 dark:bg-neutral-700 text-gray-700 dark:text-neutral-300 px-1.5 py-0.5 text-xs font-medium">Replica</span>
                  {n.ip || n.hostname || '—'}
                </li>
              ))}
            </ul>
            {nodes.length === 0 && (
              <p className="text-sm text-gray-500 dark:text-neutral-400">No node details available.</p>
            )}
          </div>

          {!readWrite && primaryNodes.length === 0 && (
            <p className="text-sm text-amber-600 dark:text-amber-400">
              No endpoints available. Ensure the cluster has finished provisioning.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function MetricCard({
  title,
  value,
  formatter,
  icon: Icon,
}: {
  title: string;
  value: number | undefined;
  formatter?: (n: number) => string;
  icon: React.ComponentType<{ className?: string }>;
}) {
  const display = value !== undefined && value !== null ? (formatter ? formatter(value) : String(value)) : '—';
  return (
    <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-3">
      <div className="flex items-center gap-2 text-gray-500 dark:text-neutral-400 mb-0.5">
        <Icon className="h-3.5 w-3.5" />
        <span className="text-xs font-medium">{title}</span>
      </div>
      <p className="text-lg font-semibold text-gray-900 dark:text-white tabular-nums">{display}</p>
    </div>
  );
}
