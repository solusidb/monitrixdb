"use client";

import React, { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  Cpu, MemoryStick, HardDrive, Network, Clock, Server, 
  RefreshCw, ChevronLeft, ChevronRight, ZoomIn, ZoomOut,
  Maximize2, Loader2, AlertTriangle
} from 'lucide-react';
import clsx from 'clsx';
import { 
  ResponsiveContainer, AreaChart, Area, LineChart, Line,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend 
} from 'recharts';
import { ChartContextMenu, useChartContextMenu } from '@/components/charts/ChartContextMenu';
import { MetricAIAnalysisModal } from '@/components/charts/MetricAIAnalysisModal';

interface NodeSystemOverviewPanelProps {
  clusterId: string;
  nodes: Array<{
    id?: string;
    ip: string;
    hostname?: string;
    role?: string;
    port?: number;
  }>;
}

interface NodeMetrics {
  cpuUsage?: number;
  memoryUsage?: number;
  memoryTotal?: number;
  memoryUsed?: number;
  diskUsage?: number;
  diskTotal?: number;
  diskUsed?: number;
  cpuCores?: number;
  cpuModel?: string;
  /** From Prometheus node_os_info (pretty_name) or node_uname_info fallback */
  osPrettyName?: string | null;
  kernelRelease?: string | null;
  loadAverage?: [number | null, number | null, number | null];
  uptime?: number;
  networkRxBytes?: number;
  networkTxBytes?: number;
  diskReadIOPS?: number;
  diskWriteIOPS?: number;
  diskReadBytes?: number;
  diskWriteBytes?: number;
  hasData?: boolean;
  status?: string;
}

const TIME_RANGES = [
  { label: 'Last 15 minutes', value: 15, step: '30s' },
  { label: 'Last 1 hour', value: 60, step: '1m' },
  { label: 'Last 6 hours', value: 360, step: '5m' },
  { label: 'Last 24 hours', value: 1440, step: '15m' },
];

function formatBytes(bytes: number | undefined | null): string {
  if (bytes === null || bytes === undefined) return '-';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatUptime(seconds: number | undefined | null): string {
  if (!seconds) return '-';
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  
  const parts = [];
  if (days > 0) {
    const months = Math.floor(days / 30);
    const remainingDays = days % 30;
    const weeks = Math.floor(remainingDays / 7);
    const finalDays = remainingDays % 7;
    
    if (months > 0) parts.push(`${months}mo`);
    if (weeks > 0) parts.push(`${weeks}w`);
    if (finalDays > 0) parts.push(`${finalDays}d`);
  } else if (hours > 0) {
    parts.push(`${hours}h`);
    if (minutes > 0) parts.push(`${minutes}m`);
  } else {
    parts.push(`${minutes}m`);
  }
  
  return parts.join(' ') || '< 1m';
}

// Chart component for metrics
function MetricChart({
  title,
  data,
  dataKeys,
  colors,
  yAxisFormatter,
  isLoading,
  clusterId,
  metricType,
  nodeIp,
  engine,
  unit,
}: {
  title: string;
  data: any[];
  dataKeys: { key: string; label: string }[];
  colors: string[];
  yAxisFormatter?: (value: number) => string;
  isLoading?: boolean;
  clusterId?: string;
  metricType?: string;
  nodeIp?: string;
  engine?: string;
  unit?: string;
}) {
  const { contextMenu, handleContextMenu, closeContextMenu } = useChartContextMenu();
  const [showAIModal, setShowAIModal] = useState(false);

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="mb-3 flex items-center justify-between">
        <h4 className="text-sm font-semibold text-gray-900 dark:text-white">{title}</h4>
        <button className="rounded p-1 hover:bg-gray-100 dark:hover:bg-neutral-800">
          <Maximize2 className="h-4 w-4 text-gray-400" />
        </button>
      </div>
      
      <div className="h-40 cursor-pointer" onContextMenu={handleContextMenu}>
        {isLoading ? (
          <div className="flex h-full items-center justify-center">
            <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
          </div>
        ) : data.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-gray-400">
            <HardDrive className="mb-2 h-8 w-8 opacity-30" />
            <span className="text-sm">There is no data to display</span>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 5, right: 5, bottom: 5, left: 5 }}>
              <defs>
                {dataKeys.map((dk, idx) => (
                  <linearGradient key={dk.key} id={`gradient-${dk.key}`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor={colors[idx % colors.length]} stopOpacity={0.3} />
                    <stop offset="95%" stopColor={colors[idx % colors.length]} stopOpacity={0} />
                  </linearGradient>
                ))}
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" className="dark:stroke-neutral-700" />
              <XAxis 
                dataKey="time" 
                tick={{ fontSize: 10 }}
                tickFormatter={(value) => {
                  const date = new Date(value);
                  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
                }}
              />
              <YAxis 
                tick={{ fontSize: 10 }}
                tickFormatter={yAxisFormatter}
                width={45}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: 'rgba(255, 255, 255, 0.95)',
                  border: '1px solid #e5e7eb',
                  borderRadius: '8px',
                  fontSize: '12px',
                }}
                labelFormatter={(value) => new Date(value).toLocaleTimeString()}
                formatter={(value: number, name: string) => [
                  yAxisFormatter ? yAxisFormatter(value) : value.toFixed(2),
                  dataKeys.find(dk => dk.key === name)?.label || name
                ]}
              />
              <Legend 
                iconSize={8}
                wrapperStyle={{ fontSize: '11px' }}
              />
              {dataKeys.map((dk, idx) => (
                <Area
                  key={dk.key}
                  type="monotone"
                  dataKey={dk.key}
                  name={dk.label}
                  stroke={colors[idx % colors.length]}
                  fill={`url(#gradient-${dk.key})`}
                  strokeWidth={1.5}
                />
              ))}
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>

      {/* Context Menu */}
      <ChartContextMenu
        x={contextMenu.x}
        y={contextMenu.y}
        isOpen={contextMenu.isOpen}
        onClose={closeContextMenu}
        onAnalyze={() => {
          setShowAIModal(true);
          closeContextMenu();
        }}
        metricTitle={title}
      />

      {/* AI Analysis Modal */}
      {clusterId && (
        <MetricAIAnalysisModal
          isOpen={showAIModal}
          onClose={() => setShowAIModal(false)}
          clusterId={clusterId}
          metricTitle={title}
          metricType={metricType || 'system'}
          metricData={data.map((d) => {
            // Multi-series charts (e.g. Disk IOPS read+write): analyze combined total
            const y =
              dataKeys.length > 1
                ? dataKeys.reduce((sum, k) => sum + (Number(d[k.key]) || 0), 0)
                : Number(d[dataKeys[0]?.key]) || 0;
            return {
              x: new Date(d.time).getTime(),
              y,
            };
          })}
          nodeIp={nodeIp}
          engine={engine}
          unit={unit}
        />
      )}
    </div>
  );
}

export function NodeSystemOverviewPanel({ clusterId, nodes }: NodeSystemOverviewPanelProps) {
  const [selectedNodeIp, setSelectedNodeIp] = useState<string>(nodes[0]?.ip || '');
  const [timeRangeIdx, setTimeRangeIdx] = useState(0);
  const [refreshInterval, setRefreshInterval] = useState(3000);

  const timeRange = TIME_RANGES[timeRangeIdx];
  const selectedNode = nodes.find(n => n.ip === selectedNodeIp) || nodes[0];

  // Fetch current node metrics
  const { data: nodeMetricsData, isLoading: isLoadingMetrics, refetch: refetchMetrics } = useQuery({
    queryKey: ['node-metrics', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/metrics/nodes`);
      if (!response.ok) throw new Error('Failed to fetch node metrics');
      return response.json();
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Fetch timeseries data for charts
  const { data: loadData, isLoading: isLoadingLoad } = useQuery({
    queryKey: ['node-timeseries', clusterId, selectedNodeIp, 'load', timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const response = await fetch(
        `/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=load&hours=${hours}&step=${timeRange.step}`
      );
      if (!response.ok) return [];
      const data = await response.json();
      // Parse prometheus response
      const values = data?.data?.data?.result?.[0]?.values || data?.data?.result?.[0]?.values || [];
      return values.map((v: [number, string]) => ({
        time: v[0] * 1000,
        load1m: parseFloat(v[1]) || 0,
      }));
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: cpuData, isLoading: isLoadingCpu } = useQuery({
    queryKey: ['node-timeseries', clusterId, selectedNodeIp, 'cpu', timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const response = await fetch(
        `/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=cpu&hours=${hours}&step=${timeRange.step}`
      );
      if (!response.ok) return [];
      const data = await response.json();
      const values = data?.data?.data?.result?.[0]?.values || data?.data?.result?.[0]?.values || [];
      return values.map((v: [number, string]) => ({
        time: v[0] * 1000,
        cpu: parseFloat(v[1]) || 0,
      }));
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: memoryData, isLoading: isLoadingMemory } = useQuery({
    queryKey: ['node-timeseries', clusterId, selectedNodeIp, 'memory', timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const response = await fetch(
        `/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=memory&hours=${hours}&step=${timeRange.step}`
      );
      if (!response.ok) return [];
      const data = await response.json();
      const values = data?.data?.data?.result?.[0]?.values || data?.data?.result?.[0]?.values || [];
      return values.map((v: [number, string]) => ({
        time: v[0] * 1000,
        memory: parseFloat(v[1]) || 0,
      }));
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: networkData, isLoading: isLoadingNetwork } = useQuery({
    queryKey: ['node-timeseries', clusterId, selectedNodeIp, 'network', timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const [rxRes, txRes] = await Promise.all([
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=network_rx&hours=${hours}&step=${timeRange.step}`),
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=network_tx&hours=${hours}&step=${timeRange.step}`),
      ]);
      
      const rxData = rxRes.ok ? await rxRes.json() : {};
      const txData = txRes.ok ? await txRes.json() : {};
      
      const rxValues = rxData?.data?.data?.result?.[0]?.values || rxData?.data?.result?.[0]?.values || [];
      const txValues = txData?.data?.data?.result?.[0]?.values || txData?.data?.result?.[0]?.values || [];
      
      // Merge by timestamp
      const merged: Record<number, { time: number; rx: number; tx: number }> = {};
      rxValues.forEach((v: [number, string]) => {
        merged[v[0]] = { time: v[0] * 1000, rx: parseFloat(v[1]) || 0, tx: 0 };
      });
      txValues.forEach((v: [number, string]) => {
        if (merged[v[0]]) {
          merged[v[0]].tx = parseFloat(v[1]) || 0;
        } else {
          merged[v[0]] = { time: v[0] * 1000, rx: 0, tx: parseFloat(v[1]) || 0 };
        }
      });
      
      return Object.values(merged).sort((a, b) => a.time - b.time);
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: diskIopsData, isLoading: isLoadingDiskIops } = useQuery({
    queryKey: ['node-timeseries', clusterId, selectedNodeIp, 'disk_iops', timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const [readRes, writeRes] = await Promise.all([
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=disk_read&hours=${hours}&step=${timeRange.step}`),
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=disk_write&hours=${hours}&step=${timeRange.step}`),
      ]);
      
      const readData = readRes.ok ? await readRes.json() : {};
      const writeData = writeRes.ok ? await writeRes.json() : {};
      
      const readValues = readData?.data?.data?.result?.[0]?.values || readData?.data?.result?.[0]?.values || [];
      const writeValues = writeData?.data?.data?.result?.[0]?.values || writeData?.data?.result?.[0]?.values || [];
      
      const merged: Record<number, { time: number; read: number; write: number }> = {};
      readValues.forEach((v: [number, string]) => {
        merged[v[0]] = { time: v[0] * 1000, read: parseFloat(v[1]) || 0, write: 0 };
      });
      writeValues.forEach((v: [number, string]) => {
        if (merged[v[0]]) {
          merged[v[0]].write = parseFloat(v[1]) || 0;
        } else {
          merged[v[0]] = { time: v[0] * 1000, read: 0, write: parseFloat(v[1]) || 0 };
        }
      });
      
      return Object.values(merged).sort((a, b) => a.time - b.time);
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Get current metrics for selected node
  const currentMetrics: NodeMetrics = useMemo(() => {
    if (!nodeMetricsData?.nodes || !selectedNodeIp) return {};
    return nodeMetricsData.nodes[selectedNodeIp] || {};
  }, [nodeMetricsData, selectedNodeIp]);

  if (!nodes || nodes.length === 0) {
    return (
      <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 dark:border-amber-900 dark:bg-amber-950/20">
        <div className="flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 text-amber-600" />
          <span className="text-sm text-amber-800 dark:text-amber-200">
            No nodes available for this cluster.
          </span>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Host Selector & Time Controls */}
      <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-wrap items-center justify-between gap-4">
          {/* Host Selector */}
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-500 dark:text-neutral-400">Host</label>
            <select
              value={selectedNodeIp}
              onChange={(e) => setSelectedNodeIp(e.target.value)}
              className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            >
              {nodes.map((node) => (
                <option key={node.ip} value={node.ip}>
                  {node.ip} {node.role ? `(${node.role})` : ''}
                </option>
              ))}
            </select>
          </div>

          {/* Time Controls */}
          <div className="flex items-center gap-2">
            <button
              onClick={() => setTimeRangeIdx(Math.max(0, timeRangeIdx - 1))}
              className="rounded-lg border border-gray-300 p-2 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
            >
              <ChevronLeft className="h-4 w-4 text-gray-500" />
            </button>
            
            <div className="flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 dark:border-neutral-700">
              <Clock className="h-4 w-4 text-gray-400" />
              <span className="text-sm text-gray-700 dark:text-neutral-300">{timeRange.label}</span>
            </div>
            
            <button
              onClick={() => setTimeRangeIdx(Math.min(TIME_RANGES.length - 1, timeRangeIdx + 1))}
              className="rounded-lg border border-gray-300 p-2 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
            >
              <ChevronRight className="h-4 w-4 text-gray-500" />
            </button>

            <div className="mx-2 h-6 w-px bg-gray-200 dark:bg-neutral-700" />

            <button className="rounded-lg border border-gray-300 p-2 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800">
              <ZoomIn className="h-4 w-4 text-gray-500" />
            </button>
            <button className="rounded-lg border border-gray-300 p-2 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800">
              <ZoomOut className="h-4 w-4 text-gray-500" />
            </button>

            <div className="mx-2 h-6 w-px bg-gray-200 dark:bg-neutral-700" />

            <div className="flex items-center gap-2 rounded-lg border border-gray-300 px-3 py-2 dark:border-neutral-700">
              <RefreshCw className={clsx('h-4 w-4 text-gray-400', isLoadingMetrics && 'animate-spin')} />
              <select
                value={refreshInterval}
                onChange={(e) => setRefreshInterval(Number(e.target.value))}
                className="bg-transparent text-sm text-gray-700 dark:text-neutral-300"
              >
                <option value={3000}>3 sec</option>
                <option value={5000}>5 sec</option>
                <option value={10000}>10 sec</option>
                <option value={30000}>30 sec</option>
              </select>
            </div>
          </div>
        </div>
      </div>

      {/* System Info Cards */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-xs font-medium text-gray-500 dark:text-neutral-400">Operating System</div>
          <div
            className="mt-1 text-lg font-semibold text-gray-900 dark:text-white break-words"
            title={currentMetrics.osPrettyName || currentMetrics.kernelRelease || undefined}
          >
            {currentMetrics.osPrettyName?.trim()
              || (currentMetrics.kernelRelease ? `Linux (kernel ${currentMetrics.kernelRelease})` : null)
              || '—'}
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-xs font-medium text-gray-500 dark:text-neutral-400">CPU cores</div>
          <div className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">
            {currentMetrics.cpuCores ?? '-'}
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-xs font-medium text-gray-500 dark:text-neutral-400">Total RAM</div>
          <div className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">
            {formatBytes(currentMetrics.memoryTotal)}
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-xs font-medium text-gray-500 dark:text-neutral-400">Server uptime</div>
          <div className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">
            {formatUptime(currentMetrics.uptime)}
          </div>
        </div>
      </div>

      {/* Row 1: Load, CPU, RAM */}
      <div className="grid gap-4 md:grid-cols-3">
        <MetricChart
          title="Load average"
          data={loadData || []}
          dataKeys={[
            { key: 'load1m', label: 'LoadAvg 1m' },
          ]}
          colors={['#3b82f6']}
          isLoading={isLoadingLoad}
          clusterId={clusterId}
          metricType="load"
          nodeIp={selectedNodeIp}
          engine="system"
          unit=""
        />
        <MetricChart
          title="CPU usage"
          data={cpuData || []}
          dataKeys={[
            { key: 'cpu', label: 'CPU %' },
          ]}
          colors={['#8b5cf6']}
          yAxisFormatter={(v) => `${v.toFixed(0)}%`}
          isLoading={isLoadingCpu}
          clusterId={clusterId}
          metricType="cpu"
          nodeIp={selectedNodeIp}
          engine="system"
          unit="%"
        />
        <MetricChart
          title="RAM usage"
          data={memoryData || []}
          dataKeys={[
            { key: 'memory', label: 'Memory %' },
          ]}
          colors={['#10b981']}
          yAxisFormatter={(v) => `${v.toFixed(0)}%`}
          isLoading={isLoadingMemory}
          clusterId={clusterId}
          metricType="memory"
          nodeIp={selectedNodeIp}
          engine="system"
          unit="%"
        />
      </div>

      {/* Row 2: Disk, Network, Disk IOPS */}
      <div className="grid gap-4 md:grid-cols-3">
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="mb-3 flex items-center justify-between">
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Disk space usage</h4>
            <button className="rounded p-1 hover:bg-gray-100 dark:hover:bg-neutral-800">
              <Maximize2 className="h-4 w-4 text-gray-400" />
            </button>
          </div>
          <div className="flex h-40 flex-col items-center justify-center">
            {currentMetrics.diskUsage !== undefined ? (
              <>
                <div className="relative h-24 w-24">
                  <svg className="h-full w-full -rotate-90">
                    <circle
                      cx="48"
                      cy="48"
                      r="40"
                      stroke="#e5e7eb"
                      strokeWidth="8"
                      fill="none"
                      className="dark:stroke-neutral-700"
                    />
                    <circle
                      cx="48"
                      cy="48"
                      r="40"
                      stroke="#3b82f6"
                      strokeWidth="8"
                      fill="none"
                      strokeDasharray={`${(currentMetrics.diskUsage / 100) * 251.2} 251.2`}
                    />
                  </svg>
                  <div className="absolute inset-0 flex items-center justify-center">
                    <span className="text-lg font-bold text-gray-900 dark:text-white">
                      {currentMetrics.diskUsage?.toFixed(0)}%
                    </span>
                  </div>
                </div>
                <div className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
                  {formatBytes(currentMetrics.diskUsed)} / {formatBytes(currentMetrics.diskTotal)}
                </div>
              </>
            ) : (
              <div className="text-sm text-gray-400">There is no data to display</div>
            )}
          </div>
        </div>

        <MetricChart
          title="Network usage"
          data={networkData || []}
          dataKeys={[
            { key: 'rx', label: 'Received' },
            { key: 'tx', label: 'Sent' },
          ]}
          colors={['#06b6d4', '#10b981']}
          yAxisFormatter={(v) => {
            if (v < 1024) return `${v.toFixed(0)} B/s`;
            if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB/s`;
            return `${(v / (1024 * 1024)).toFixed(1)} MB/s`;
          }}
          isLoading={isLoadingNetwork}
          clusterId={clusterId}
          metricType="network"
          nodeIp={selectedNodeIp}
          engine="system"
          unit="bytes/s"
        />

        <MetricChart
          title="Disk IOPS"
          data={diskIopsData || []}
          dataKeys={[
            { key: 'read', label: 'Read' },
            { key: 'write', label: 'Write' },
          ]}
          colors={['#3b82f6', '#f59e0b']}
          yAxisFormatter={(v) => {
            if (v >= 1000) return `${(v / 1000).toFixed(1)}k/s`;
            return `${v.toFixed(0)}/s`;
          }}
          isLoading={isLoadingDiskIops}
          clusterId={clusterId}
          metricType="disk_io"
          nodeIp={selectedNodeIp}
          engine="system"
          unit="ops/s"
        />
      </div>
    </div>
  );
}












