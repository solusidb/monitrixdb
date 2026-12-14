"use client";
import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Database,
  Copy,
  Check,
  Server,
  Link2,
  RefreshCw,
  Loader2,
  AlertCircle,
  Activity,
  HardDrive,
  Cpu,
  ShieldCheck,
  Users,
} from 'lucide-react';
import { toast } from 'react-toastify';
import { AdvancedTimeseriesChart } from '@/components/charts/AdvancedTimeseriesChart';

interface MongoDBOverviewPanelProps {
  clusterId: string;
  endpoints?: Record<string, unknown> | null;
  nodes?: Array<{ ip?: string; hostname?: string; role?: string; labels?: Record<string, unknown> }>;
  engine?: string;
}

interface RsStatusMember {
  name?: string;
  stateStr?: string;
  health?: number;
  optimeDate?: string;
  uptime?: number;
}

interface RsStatusResponse {
  cluster_id: string;
  set?: string;
  myState?: number;
  members?: RsStatusMember[];
  raw?: { members?: RsStatusMember[] };
}

interface NodeTimeseriesResponse {
  data?: {
    result?: Array<{
      metric?: Record<string, string>;
      values?: Array<[number, string]>;
    }>;
  };
  error?: string;
}

type ChartSeries = Array<{ name: string; data: { x: number; y: number }[] }>;
type MongoServiceMetric = 'ops_per_sec' | 'connections' | 'cache_hit_ratio' | 'replication_lag';
const TIME_RANGES = [
  { label: '1 hour', value: 1 },
  { label: '6 hours', value: 6 },
  { label: '24 hours', value: 24 },
  { label: '7 days', value: 168 },
] as const;

export function MongoDBOverviewPanel({ clusterId, endpoints, nodes = [], engine }: MongoDBOverviewPanelProps) {
  const [copied, setCopied] = useState<string | null>(null);
  const [timeRange, setTimeRange] = useState<number>(6);

  const { data: rsStatus, isLoading: rsLoading, error: rsError, refetch: refetchRs } = useQuery<RsStatusResponse>({
    queryKey: ['mongodb-rs-status', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/mongodb/rs-status`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || 'Failed to load replica set status');
      }
      return res.json();
    },
    refetchInterval: 30000,
    staleTime: 10000,
  });
  const members = rsStatus?.members ?? rsStatus?.raw?.members ?? [];

  const connectionString = endpoints && typeof endpoints === 'object' && 'connection_string' in endpoints
    ? String((endpoints as Record<string, string>).connection_string)
    : '';
  const readWrite = endpoints && typeof endpoints === 'object' && 'read_write' in endpoints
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
  const allNodeIps = useMemo(
    () => Array.from(new Set(nodes.map((n) => n.ip).filter((ip): ip is string => Boolean(ip)))),
    [nodes]
  );
  const [selectedNodeIp, setSelectedNodeIp] = useState<string>('');
  const effectiveSelectedNodeIp = selectedNodeIp || allNodeIps[0] || '';

  const tsStep = timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : '15m';
  const mongodbServiceId = effectiveSelectedNodeIp
    ? `${clusterId}-mongodb_exporter-${effectiveSelectedNodeIp}`
    : '';
  const nodeMetricQuery = (metricType: 'cpu' | 'memory' | 'disk') =>
    useQuery<NodeTimeseriesResponse>({
      queryKey: ['mongodb-overview-node-metric', clusterId, effectiveSelectedNodeIp, metricType, timeRange],
      queryFn: async () => {
        if (!effectiveSelectedNodeIp) return { data: { result: [] } };
        const res = await fetch(
          `/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(
            effectiveSelectedNodeIp
          )}/timeseries?metric_type=${metricType}&hours=${timeRange}&step=${tsStep}`,
          { cache: 'no-store' }
        );
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err?.error?.message || err?.detail || `Failed to load ${metricType} metrics`);
        }
        return res.json();
      },
      enabled: Boolean(effectiveSelectedNodeIp),
      refetchInterval: 30000,
      staleTime: 10000,
    });

  const serviceMetricQuery = (metricType: MongoServiceMetric) =>
    useQuery<NodeTimeseriesResponse>({
      queryKey: ['mongodb-overview-service-metric', clusterId, mongodbServiceId, metricType, timeRange],
      queryFn: async () => {
        if (!mongodbServiceId) return { data: { result: [] } };
        const res = await fetch(
          `/api/clusters/${clusterId}/monitoring/services/${encodeURIComponent(
            mongodbServiceId
          )}/timeseries?metric_type=${metricType}&hours=${timeRange}&step=${tsStep}`,
          { cache: 'no-store' }
        );
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err?.error?.message || err?.detail || `Failed to load ${metricType} metrics`);
        }
        return res.json();
      },
      enabled: Boolean(mongodbServiceId),
      refetchInterval: 30000,
      staleTime: 10000,
      retry: false,
    });

  const cpuQuery = nodeMetricQuery('cpu');
  const memoryQuery = nodeMetricQuery('memory');
  const diskQuery = nodeMetricQuery('disk');
  const opsQuery = serviceMetricQuery('ops_per_sec');
  const connQuery = serviceMetricQuery('connections');
  const cacheHitQuery = serviceMetricQuery('cache_hit_ratio');
  const replLagQuery = serviceMetricQuery('replication_lag');

  const toSeries = (raw: NodeTimeseriesResponse | undefined): ChartSeries => {
    const result = raw?.data?.result || [];
    if (!result.length) return [];
    return result.map((series) => ({
      name: series.metric?.instance || series.metric?.job || 'node',
      data: (series.values || []).map(([ts, val]) => ({
        x: Number(ts) * 1000,
        y: parseFloat(val) || 0,
      })),
    }));
  };

  const cpuSeries = toSeries(cpuQuery.data);
  const memorySeries = toSeries(memoryQuery.data);
  const diskSeries = toSeries(diskQuery.data);
  const opsSeries = toSeries(opsQuery.data);
  const connSeries = toSeries(connQuery.data);
  const cacheHitSeries = toSeries(cacheHitQuery.data);
  const replLagSeries = toSeries(replLagQuery.data);

  const latestValue = (series: ChartSeries): number | null => {
    const points = series[0]?.data || [];
    if (!points.length) return null;
    return points[points.length - 1]?.y ?? null;
  };

  const healthyMembers = members.filter((m) => m.health === 1).length;
  const primaryMemberCount = members.filter((m) => (m.stateStr || '').toUpperCase() === 'PRIMARY').length;
  const secondaryMemberCount = members.filter((m) => (m.stateStr || '').toUpperCase() === 'SECONDARY').length;
  const rsHealthLabel =
    members.length > 0 && healthyMembers === members.length && primaryMemberCount === 1 ? 'Healthy' : 'Needs attention';

  return (
    <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
      <div className="border-b border-gray-200 dark:border-neutral-800 px-6 py-4">
        <div className="flex items-center gap-2">
          <Database className="h-5 w-5 text-green-600 dark:text-green-400" />
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MongoDB Replica Set</h3>
        </div>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          {engine || 'MongoDB'} • Connect using the connection string or primary endpoint below.
        </p>
      </div>
      <div className="p-6 space-y-6">
        {/* Executive summary / KPI cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 dark:border-emerald-900/40 dark:bg-emerald-950/25">
            <div className="flex items-center gap-2 text-xs font-medium text-emerald-700 dark:text-emerald-300">
              <ShieldCheck className="h-4 w-4" />
              Replica set health
            </div>
            <p className="mt-1 text-sm font-semibold text-emerald-900 dark:text-emerald-100">{rsHealthLabel}</p>
            <p className="text-xs text-emerald-700/80 dark:text-emerald-300/80">
              {healthyMembers}/{members.length || 0} members healthy
            </p>
          </div>
          <div className="rounded-lg border border-gray-200 bg-gray-50/70 p-3 dark:border-neutral-700 dark:bg-neutral-800/40">
            <div className="flex items-center gap-2 text-xs font-medium text-gray-700 dark:text-neutral-300">
              <Users className="h-4 w-4" />
              Members
            </div>
            <p className="mt-1 text-sm font-semibold text-gray-900 dark:text-white">{members.length || nodes.length}</p>
            <p className="text-xs text-gray-600 dark:text-neutral-400">
              {primaryMemberCount} primary • {secondaryMemberCount} secondary
            </p>
          </div>
          <div className="rounded-lg border border-gray-200 bg-gray-50/70 p-3 dark:border-neutral-700 dark:bg-neutral-800/40">
            <div className="flex items-center gap-2 text-xs font-medium text-gray-700 dark:text-neutral-300">
              <Cpu className="h-4 w-4" />
              CPU (selected node)
            </div>
            <p className="mt-1 text-sm font-semibold text-gray-900 dark:text-white">
              {latestValue(cpuSeries) != null ? `${latestValue(cpuSeries)!.toFixed(1)}%` : '—'}
            </p>
          </div>
          <div className="rounded-lg border border-gray-200 bg-gray-50/70 p-3 dark:border-neutral-700 dark:bg-neutral-800/40">
            <div className="flex items-center gap-2 text-xs font-medium text-gray-700 dark:text-neutral-300">
              <Activity className="h-4 w-4" />
              Memory (selected node)
            </div>
            <p className="mt-1 text-sm font-semibold text-gray-900 dark:text-white">
              {latestValue(memorySeries) != null ? `${latestValue(memorySeries)!.toFixed(1)}%` : '—'}
            </p>
          </div>
          <div className="rounded-lg border border-gray-200 bg-gray-50/70 p-3 dark:border-neutral-700 dark:bg-neutral-800/40">
            <div className="flex items-center gap-2 text-xs font-medium text-gray-700 dark:text-neutral-300">
              <HardDrive className="h-4 w-4" />
              Disk (selected node)
            </div>
            <p className="mt-1 text-sm font-semibold text-gray-900 dark:text-white">
              {latestValue(diskSeries) != null ? `${latestValue(diskSeries)!.toFixed(1)}%` : '—'}
            </p>
          </div>
        </div>

        {/* Connection string (replica set) */}
        {connectionString && (
          <div>
            <div className="flex items-center justify-between gap-2 mb-2">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300 flex items-center gap-2">
                <Link2 className="h-4 w-4" />
                Connection string (replica set)
              </label>
              <button
                type="button"
                onClick={() => handleCopy(connectionString, 'Connection string')}
                className="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200 hover:bg-gray-100 dark:hover:bg-neutral-800"
              >
                {copied === 'Connection string' ? <Check className="h-4 w-4 text-green-500" /> : <Copy className="h-4 w-4" />}
                Copy
              </button>
            </div>
            <pre className="rounded-lg bg-gray-50 dark:bg-neutral-800/80 p-3 text-xs text-gray-800 dark:text-neutral-200 overflow-x-auto break-all font-mono">
              {connectionString}
            </pre>
            <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
              Use this in your application driver (e.g. mongodb://...?replicaSet=rs0). Reads can use secondaries via read preference.
            </p>
          </div>
        )}

        {/* Primary (read/write) endpoint */}
        {readWrite && (
          <div>
            <div className="flex items-center justify-between gap-2 mb-2">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300 flex items-center gap-2">
                <Server className="h-4 w-4" />
                Primary endpoint (read/write)
              </label>
              <button
                type="button"
                onClick={() => handleCopy(readWrite, 'Primary endpoint')}
                className="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs font-medium text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200 hover:bg-gray-100 dark:hover:bg-neutral-800"
              >
                {copied === 'Primary endpoint' ? <Check className="h-4 w-4 text-green-500" /> : <Copy className="h-4 w-4" />}
                Copy
              </button>
            </div>
            <p className="rounded-lg bg-gray-50 dark:bg-neutral-800/80 px-3 py-2 text-sm font-mono text-gray-800 dark:text-neutral-200">
              {readWrite}
            </p>
          </div>
        )}

        {/* Replica set status (live from primary) */}
        <div className="pt-4 border-t border-gray-200 dark:border-neutral-800">
          <div className="flex items-center justify-between gap-2 mb-2">
            <h4 className="text-sm font-medium text-gray-700 dark:text-neutral-300">Replica set status (live)</h4>
            <button
              type="button"
              onClick={() => refetchRs()}
              disabled={rsLoading}
              className="flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200 hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50"
            >
              {rsLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
              Refresh
            </button>
          </div>
          {rsLoading && !rsStatus && (
            <p className="text-sm text-gray-500 dark:text-neutral-400 flex items-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading rs.status()…
            </p>
          )}
          {rsError && (
            <p className="text-sm text-amber-600 dark:text-amber-400 flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" />
              {rsError instanceof Error ? rsError.message : 'Failed to load status'}
            </p>
          )}
          {!rsLoading && !rsError && members.length > 0 && (
            <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
              <table className="min-w-full text-sm">
                <thead className="bg-gray-50 dark:bg-neutral-800/80">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium text-gray-700 dark:text-neutral-300">Member</th>
                    <th className="px-3 py-2 text-left font-medium text-gray-700 dark:text-neutral-300">State</th>
                    <th className="px-3 py-2 text-left font-medium text-gray-700 dark:text-neutral-300">Health</th>
                    <th className="px-3 py-2 text-left font-medium text-gray-700 dark:text-neutral-300">Uptime (s)</th>
                    <th className="px-3 py-2 text-left font-medium text-gray-700 dark:text-neutral-300">Optime</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 dark:divide-neutral-700">
                  {members.map((m, i) => (
                    <tr key={m.name ?? i} className="bg-white dark:bg-neutral-900">
                      <td className="px-3 py-2 font-mono text-gray-800 dark:text-neutral-200">{m.name ?? '—'}</td>
                      <td className="px-3 py-2">
                        <span className={
                          (m.stateStr || '').toUpperCase() === 'PRIMARY'
                            ? 'rounded bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-300 px-1.5 py-0.5 text-xs font-medium'
                            : (m.stateStr || '').toUpperCase() === 'SECONDARY'
                              ? 'rounded bg-blue-100 dark:bg-blue-900/30 text-blue-800 dark:text-blue-300 px-1.5 py-0.5 text-xs font-medium'
                              : 'rounded bg-gray-100 dark:bg-neutral-700 text-gray-700 dark:text-neutral-300 px-1.5 py-0.5 text-xs font-medium'
                        }>
                          {m.stateStr ?? '—'}
                        </span>
                      </td>
                      <td className="px-3 py-2">{m.health === 1 ? '✓' : m.health ?? '—'}</td>
                      <td className="px-3 py-2 text-gray-600 dark:text-neutral-400">{m.uptime != null ? Number(m.uptime) : '—'}</td>
                      <td className="px-3 py-2 text-gray-600 dark:text-neutral-400 text-xs">{m.optimeDate ? new Date(m.optimeDate).toISOString() : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {!rsLoading && !rsError && members.length === 0 && rsStatus && (
            <p className="text-sm text-gray-500 dark:text-neutral-400">No members in replica set.</p>
          )}
        </div>

        {/* MongoDB-specific charts */}
        <div className="pt-4 border-t border-gray-200 dark:border-neutral-800">
          <h4 className="mb-3 text-sm font-medium text-gray-700 dark:text-neutral-300">MongoDB workload & replication</h4>
          <p className="mb-4 text-xs text-gray-500 dark:text-neutral-400">
            These metrics come from `mongodb_exporter` and help evaluate workload growth, client pressure, cache efficiency, and replication health.
          </p>
          <div className="space-y-4">
            {opsQuery.isLoading || connQuery.isLoading || cacheHitQuery.isLoading || replLagQuery.isLoading ? (
              <div className="flex h-24 items-center justify-center text-sm text-gray-500 dark:text-neutral-400">
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                Loading MongoDB metrics...
              </div>
            ) : (
              <>
                {opsSeries.length > 0 ? (
                  <AdvancedTimeseriesChart
                    title="Operations per second (ops/sec)"
                    series={opsSeries.map((s) => ({ ...s, color: '#3b82f6' }))}
                    type="area"
                    height={220}
                    valueFormatter={(v) => v.toFixed(2)}
                    labelFormatter={(ts) => new Date(ts).toLocaleTimeString()}
                    showLegend={opsSeries.length > 1}
                    showGrid
                  />
                ) : (
                  <p className="text-sm text-gray-500 dark:text-neutral-400">Ops/sec trend is not available yet.</p>
                )}
                {connSeries.length > 0 ? (
                  <AdvancedTimeseriesChart
                    title="Active connections"
                    series={connSeries.map((s) => ({ ...s, color: '#10b981' }))}
                    type="line"
                    height={220}
                    valueFormatter={(v) => Math.round(v).toString()}
                    labelFormatter={(ts) => new Date(ts).toLocaleTimeString()}
                    showLegend={connSeries.length > 1}
                    showGrid
                  />
                ) : (
                  <p className="text-sm text-gray-500 dark:text-neutral-400">Connections trend is not available yet.</p>
                )}
                {cacheHitSeries.length > 0 ? (
                  <AdvancedTimeseriesChart
                    title="Cache hit ratio"
                    series={cacheHitSeries.map((s) => ({ ...s, color: '#8b5cf6' }))}
                    type="area"
                    height={220}
                    valueFormatter={(v) => `${v.toFixed(2)}%`}
                    labelFormatter={(ts) => new Date(ts).toLocaleTimeString()}
                    showLegend={cacheHitSeries.length > 1}
                    showGrid
                  />
                ) : (
                  <p className="text-sm text-gray-500 dark:text-neutral-400">Cache hit ratio trend is not available yet.</p>
                )}
                {replLagSeries.length > 0 ? (
                  <AdvancedTimeseriesChart
                    title="Replication lag"
                    series={replLagSeries.map((s) => ({ ...s, color: '#f59e0b' }))}
                    type="line"
                    height={220}
                    valueFormatter={(v) => `${v.toFixed(2)}s`}
                    labelFormatter={(ts) => new Date(ts).toLocaleTimeString()}
                    showLegend={replLagSeries.length > 1}
                    showGrid
                  />
                ) : (
                  <p className="text-sm text-gray-500 dark:text-neutral-400">Replication lag trend is not available yet.</p>
                )}
                {(opsQuery.data?.error ||
                  connQuery.data?.error ||
                  cacheHitQuery.data?.error ||
                  replLagQuery.data?.error) && (
                  <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300">
                    {opsQuery.data?.error ||
                      connQuery.data?.error ||
                      cacheHitQuery.data?.error ||
                      replLagQuery.data?.error}
                  </p>
                )}
              </>
            )}
          </div>
        </div>

        {/* Node performance charts */}
        <div className="pt-4 border-t border-gray-200 dark:border-neutral-800">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h4 className="text-sm font-medium text-gray-700 dark:text-neutral-300">Node performance trends</h4>
            <div className="flex items-center gap-2">
              <select
                className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                value={effectiveSelectedNodeIp}
                onChange={(e) => setSelectedNodeIp(e.target.value)}
                aria-label="Selected MongoDB node"
              >
                {allNodeIps.length ? allNodeIps.map((ip) => <option key={ip}>{ip}</option>) : <option>No node</option>}
              </select>
              <select
                className="rounded-md border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                value={timeRange}
                onChange={(e) => setTimeRange(Number(e.target.value))}
                aria-label="MongoDB chart time range"
              >
                {TIME_RANGES.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <p className="mb-4 text-xs text-gray-500 dark:text-neutral-400">
            Charts below use node-level telemetry for the selected MongoDB node. Use this to track capacity trend and detect saturation early.
          </p>
          <div className="space-y-4">
            {cpuQuery.isLoading || memoryQuery.isLoading || diskQuery.isLoading ? (
              <div className="flex h-24 items-center justify-center text-sm text-gray-500 dark:text-neutral-400">
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                Loading metrics...
              </div>
            ) : (
              <>
                {cpuSeries.length > 0 ? (
                  <AdvancedTimeseriesChart
                    title="CPU usage"
                    series={cpuSeries.map((s) => ({ ...s, color: '#6366f1' }))}
                    type="area"
                    height={220}
                    valueFormatter={(v) => `${v.toFixed(1)}%`}
                    labelFormatter={(ts) => new Date(ts).toLocaleTimeString()}
                    showLegend={cpuSeries.length > 1}
                    showGrid
                  />
                ) : (
                  <p className="text-sm text-gray-500 dark:text-neutral-400">CPU trend is not available yet.</p>
                )}
                {memorySeries.length > 0 ? (
                  <AdvancedTimeseriesChart
                    title="Memory usage"
                    series={memorySeries.map((s) => ({ ...s, color: '#8b5cf6' }))}
                    type="area"
                    height={220}
                    valueFormatter={(v) => `${v.toFixed(1)}%`}
                    labelFormatter={(ts) => new Date(ts).toLocaleTimeString()}
                    showLegend={memorySeries.length > 1}
                    showGrid
                  />
                ) : (
                  <p className="text-sm text-gray-500 dark:text-neutral-400">Memory trend is not available yet.</p>
                )}
                {diskSeries.length > 0 ? (
                  <AdvancedTimeseriesChart
                    title="Disk usage (root)"
                    series={diskSeries.map((s) => ({ ...s, color: '#f59e0b' }))}
                    type="area"
                    height={220}
                    valueFormatter={(v) => `${v.toFixed(1)}%`}
                    labelFormatter={(ts) => new Date(ts).toLocaleTimeString()}
                    showLegend={diskSeries.length > 1}
                    showGrid
                  />
                ) : (
                  <p className="text-sm text-gray-500 dark:text-neutral-400">Disk trend is not available yet.</p>
                )}
                {(cpuQuery.data?.error || memoryQuery.data?.error || diskQuery.data?.error) && (
                  <p className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300">
                    {cpuQuery.data?.error || memoryQuery.data?.error || diskQuery.data?.error}
                  </p>
                )}
              </>
            )}
          </div>
        </div>

        {/* Nodes summary (from cluster metadata) */}
        <div className="pt-4 border-t border-gray-200 dark:border-neutral-800">
          <h4 className="text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Replica set members (configured)</h4>
          <ul className="space-y-1.5 text-sm">
            {primaryNodes.map((n, i) => (
              <li key={n.ip || i} className="flex items-center gap-2 text-gray-700 dark:text-neutral-300">
                <span className="inline-flex items-center rounded bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-300 px-1.5 py-0.5 text-xs font-medium">Primary</span>
                {n.ip || n.hostname || '—'}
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

        {(!connectionString && !readWrite) && (
          <p className="text-sm text-amber-600 dark:text-amber-400">
            No endpoints available. Ensure the cluster has finished provisioning.
          </p>
        )}
      </div>
    </div>
  );
}
