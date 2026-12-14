"use client";

import React, { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  Database, Clock, RefreshCw, ChevronLeft, ChevronRight, 
  ZoomIn, ZoomOut, Maximize2, Loader2, AlertTriangle, HardDrive
} from 'lucide-react';
import clsx from 'clsx';
import { 
  ResponsiveContainer, AreaChart, Area, LineChart, Line,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend 
} from 'recharts';
import { ChartContextMenu, useChartContextMenu } from '@/components/charts/ChartContextMenu';
import { MetricAIAnalysisModal } from '@/components/charts/MetricAIAnalysisModal';

interface PostgreSQLDatabaseOverviewPanelProps {
  clusterId: string;
  cloudManaged?: boolean;
  aurora?: boolean;
  nodes: Array<{
    id?: string;
    ip: string;
    hostname?: string;
    role?: string;
    port?: number;
  }>;
}

const TIME_RANGES = [
  { label: 'Last 15 minutes', value: 15, step: '30s' },
  { label: 'Last 1 hour', value: 60, step: '1m' },
  { label: 'Last 6 hours', value: 360, step: '5m' },
  { label: 'Last 24 hours', value: 1440, step: '15m' },
];

const CHART_COLORS = {
  blue: '#3b82f6',
  green: '#10b981',
  purple: '#8b5cf6',
  orange: '#f59e0b',
  cyan: '#06b6d4',
  pink: '#ec4899',
  indigo: '#6366f1',
  teal: '#14b8a6',
};

// Reusable chart component
function MetricChart({
  title,
  data,
  dataKeys,
  colors,
  yAxisFormatter,
  isLoading,
  unit,
  clusterId,
  metricType,
  nodeIp,
  emptyHint,
}: {
  title: string;
  data: any[];
  dataKeys: { key: string; label: string }[];
  colors: string[];
  yAxisFormatter?: (value: number) => string;
  isLoading?: boolean;
  unit?: string;
  clusterId?: string;
  metricType?: string;
  nodeIp?: string;
  emptyHint?: string;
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
          <div className="flex h-full flex-col items-center justify-center text-gray-400 p-4">
            <HardDrive className="mb-2 h-8 w-8 opacity-30" />
            <span className="text-sm mb-2">There is no data to display</span>
            <span className="text-xs text-center text-gray-500 dark:text-neutral-500">
              {emptyHint || 'Prometheus may not be scraping metrics from this node. Check Prometheus targets to verify the exporter is up.'}
            </span>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 5, right: 5, bottom: 5, left: 5 }}>
              <defs>
                {dataKeys.map((dk, idx) => (
                  <linearGradient key={dk.key} id={`pg-gradient-${dk.key}`} x1="0" y1="0" x2="0" y2="1">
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
                width={50}
                unit={unit}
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
                  fill={`url(#pg-gradient-${dk.key})`}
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
          metricType={metricType || 'postgresql'}
          metricData={data.map(d => ({ 
            x: new Date(d.time).getTime(), 
            y: d[dataKeys[0]?.key] || 0 
          }))}
          nodeIp={nodeIp}
          engine="postgresql"
          unit={unit}
        />
      )}
    </div>
  );
}

function formatBytes(value: number) {
  if (!Number.isFinite(value)) return '-';
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB'];
  let current = value;
  let index = 0;
  while (current >= 1024 && index < units.length - 1) {
    current /= 1024;
    index += 1;
  }
  return `${current >= 10 ? current.toFixed(0) : current.toFixed(1)} ${units[index]}`;
}

export function PostgreSQLDatabaseOverviewPanel({ clusterId, nodes, cloudManaged = false, aurora = false }: PostgreSQLDatabaseOverviewPanelProps) {
  const [selectedNodeIp, setSelectedNodeIp] = useState<string>(nodes[0]?.ip || '');
  const [timeRangeIdx, setTimeRangeIdx] = useState(0);
  const [refreshInterval, setRefreshInterval] = useState(8000);

  const timeRange = TIME_RANGES[timeRangeIdx];
  const selectedNode = nodes.find(n => n.ip === selectedNodeIp) || nodes[0];
  const instancePort = selectedNode?.port || 5432;
  
  // Detect node type
  const nodeRole = selectedNode?.role?.toLowerCase() || '';
  const isPgBouncer = nodeRole.includes('pgbouncer') || nodeRole.includes('bouncer');
  const isHAProxy = nodeRole.includes('haproxy') || nodeRole.includes('proxy');
  const isPostgresNode = !isPgBouncer && !isHAProxy;

  // Helper function to fetch PostgreSQL timeseries
  const fetchPgTimeseries = async (metricType: string) => {
    const hours = timeRange.value / 60;
    const response = await fetch(
      `/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=${metricType}&hours=${hours}&step=${timeRange.step}`
    );
    if (!response.ok) return [];
    const data = await response.json();
    const values = data?.data?.data?.result?.[0]?.values || data?.data?.result?.[0]?.values || [];
    return values.map((v: [number, string]) => ({
      time: v[0] * 1000,
      value: parseFloat(v[1]) || 0,
    }));
  };

  // Cache Hit metrics
  const { data: cacheHitData, isLoading: isLoadingCacheHit } = useQuery({
    queryKey: ['pg-cache-hit', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_cache_hit'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Cache Hit Ratio
  const { data: cacheHitRatioData, isLoading: isLoadingCacheHitRatio } = useQuery({
    queryKey: ['pg-cache-hit-ratio', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_cache_hit_ratio'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // SELECT (fetched) - tuples fetched
  const { data: selectFetchedData, isLoading: isLoadingSelectFetched } = useQuery({
    queryKey: ['pg-select-fetched', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_tup_fetched'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // INSERT
  const { data: insertData, isLoading: isLoadingInsert } = useQuery({
    queryKey: ['pg-insert', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_tup_inserted'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // UPDATE
  const { data: updateData, isLoading: isLoadingUpdate } = useQuery({
    queryKey: ['pg-update', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_tup_updated'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // DELETE
  const { data: deleteData, isLoading: isLoadingDelete } = useQuery({
    queryKey: ['pg-delete', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_tup_deleted'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // SELECT (returned)
  const { data: selectReturnedData, isLoading: isLoadingSelectReturned } = useQuery({
    queryKey: ['pg-select-returned', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_tup_returned'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Active Sessions
  const { data: activeSessionsData, isLoading: isLoadingActiveSessions } = useQuery({
    queryKey: ['pg-active-sessions', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_stat_activity_active'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Idle Sessions
  const { data: idleSessionsData, isLoading: isLoadingIdleSessions } = useQuery({
    queryKey: ['pg-idle-sessions', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_stat_activity_idle'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Idle in Transaction
  const { data: idleInTransactionData, isLoading: isLoadingIdleInTransaction } = useQuery({
    queryKey: ['pg-idle-in-transaction', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_stat_activity_idle_in_transaction'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Checkpoints Requested & Timed
  const { data: checkpointsData, isLoading: isLoadingCheckpoints } = useQuery({
    queryKey: ['pg-checkpoints', clusterId, selectedNodeIp, timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const [reqRes, timedRes] = await Promise.all([
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=pg_checkpoints_req&hours=${hours}&step=${timeRange.step}`),
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=pg_checkpoints_timed&hours=${hours}&step=${timeRange.step}`),
      ]);
      
      const reqData = reqRes.ok ? await reqRes.json() : {};
      const timedData = timedRes.ok ? await timedRes.json() : {};
      
      const reqValues = reqData?.data?.data?.result?.[0]?.values || reqData?.data?.result?.[0]?.values || [];
      const timedValues = timedData?.data?.data?.result?.[0]?.values || timedData?.data?.result?.[0]?.values || [];
      
      const merged: Record<number, { time: number; requested: number; timed: number }> = {};
      reqValues.forEach((v: [number, string]) => {
        merged[v[0]] = { time: v[0] * 1000, requested: parseFloat(v[1]) || 0, timed: 0 };
      });
      timedValues.forEach((v: [number, string]) => {
        if (merged[v[0]]) {
          merged[v[0]].timed = parseFloat(v[1]) || 0;
        } else {
          merged[v[0]] = { time: v[0] * 1000, requested: 0, timed: parseFloat(v[1]) || 0 };
        }
      });
      
      return Object.values(merged).sort((a, b) => a.time - b.time);
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Lock Tables
  const { data: lockTablesData, isLoading: isLoadingLockTables } = useQuery({
    queryKey: ['pg-lock-tables', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_locks'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Checkpoint Sync Time
  const { data: checkpointSyncData, isLoading: isLoadingCheckpointSync } = useQuery({
    queryKey: ['pg-checkpoint-sync', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_checkpoint_sync_time'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Checkpoint Write Time
  const { data: checkpointWriteData, isLoading: isLoadingCheckpointWrite } = useQuery({
    queryKey: ['pg-checkpoint-write', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pg_checkpoint_write_time'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Disk IO Utilization
  const { data: diskIoUtilData, isLoading: isLoadingDiskIoUtil } = useQuery({
    queryKey: ['pg-disk-io-util', clusterId, selectedNodeIp, timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const response = await fetch(
        `/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=disk_util&hours=${hours}&step=${timeRange.step}`
      );
      if (!response.ok) return [];
      const data = await response.json();
      
      // Handle multiple devices
      const results = data?.data?.data?.result || data?.data?.result || [];
      if (results.length === 0) return [];
      
      const merged: Record<number, any> = {};
      results.forEach((result: any) => {
        const device = result.metric?.device || 'sda';
        const values = result.values || [];
        values.forEach((v: [number, string]) => {
          if (!merged[v[0]]) {
            merged[v[0]] = { time: v[0] * 1000 };
          }
          merged[v[0]][device] = parseFloat(v[1]) || 0;
        });
      });
      
      return Object.values(merged).sort((a: any, b: any) => a.time - b.time);
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Disk Usage
  const { data: diskUsageData, isLoading: isLoadingDiskUsage } = useQuery({
    queryKey: ['pg-disk-usage', clusterId, selectedNodeIp, timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const response = await fetch(
        `/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=disk_usage&hours=${hours}&step=${timeRange.step}`
      );
      if (!response.ok) return [];
      const data = await response.json();
      const values = data?.data?.data?.result?.[0]?.values || data?.data?.result?.[0]?.values || [];
      return values.map((v: [number, string]) => ({
        time: v[0] * 1000,
        usage: parseFloat(v[1]) || 0,
      }));
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Disk Latency
  const { data: diskLatencyData, isLoading: isLoadingDiskLatency } = useQuery({
    queryKey: ['pg-disk-latency', clusterId, selectedNodeIp, timeRange.value],
    queryFn: async () => {
      const hours = timeRange.value / 60;
      const [readRes, writeRes] = await Promise.all([
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=disk_read_latency&hours=${hours}&step=${timeRange.step}`),
        fetch(`/api/clusters/${clusterId}/metrics/nodes/${encodeURIComponent(selectedNodeIp)}/timeseries?metric_type=disk_write_latency&hours=${hours}&step=${timeRange.step}`),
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

  // Node-level metrics (works for all nodes - using node_exporter)
  const { data: cpuData, isLoading: isLoadingCpu } = useQuery({
    queryKey: ['node-cpu', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('cpu'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: memoryData, isLoading: isLoadingMemory } = useQuery({
    queryKey: ['node-memory', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('memory'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: loadData, isLoading: isLoadingLoad } = useQuery({
    queryKey: ['node-load', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('load'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: networkRxData, isLoading: isLoadingNetworkRx } = useQuery({
    queryKey: ['node-network-rx', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('network_rx'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const { data: networkTxData, isLoading: isLoadingNetworkTx } = useQuery({
    queryKey: ['node-network-tx', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('network_tx'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  const cloudQuery = (metricType: string) => ({
    queryKey: ['cloud-pg', metricType, clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries(metricType),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp && cloudManaged,
  });
  const { data: freeableMemoryData, isLoading: isLoadingFreeable } = useQuery(cloudQuery('freeable_memory'));
  const { data: commitThroughputData, isLoading: isLoadingCommitThroughput } = useQuery(cloudQuery('commit_throughput'));
  const { data: commitLatencyData, isLoading: isLoadingCommitLatency } = useQuery(cloudQuery('commit_latency'));
  const { data: deadlockData, isLoading: isLoadingDeadlocks } = useQuery(cloudQuery('deadlocks'));
  const { data: connectionSeries, isLoading: isLoadingConnections } = useQuery(cloudQuery('connections'));
  const { data: readIopsData, isLoading: isLoadingReadIops } = useQuery(cloudQuery('read_iops'));
  const { data: writeIopsData, isLoading: isLoadingWriteIops } = useQuery(cloudQuery('write_iops'));
  const { data: volumeSeries, isLoading: isLoadingVolume } = useQuery(cloudQuery('volume_bytes'));

  // PgBouncer specific metrics
  const { data: pgbouncerActiveClientsData, isLoading: isLoadingPgbouncerActiveClients } = useQuery({
    queryKey: ['pgbouncer-active-clients', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pgbouncer_active_clients'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp && isPgBouncer,
  });

  const { data: pgbouncerWaitingClientsData, isLoading: isLoadingPgbouncerWaitingClients } = useQuery({
    queryKey: ['pgbouncer-waiting-clients', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pgbouncer_waiting_clients'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp && isPgBouncer,
  });

  const { data: pgbouncerActiveServersData, isLoading: isLoadingPgbouncerActiveServers } = useQuery({
    queryKey: ['pgbouncer-active-servers', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchPgTimeseries('pgbouncer_active_servers'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp && isPgBouncer,
  });

  // Combine network data
  const networkData = useMemo(() => {
    const rxArr = networkRxData || [];
    const txArr = networkTxData || [];
    const merged: Record<number, { time: number; rx: number; tx: number }> = {};
    
    rxArr.forEach((d: any) => {
      merged[d.time] = { time: d.time, rx: d.value || 0, tx: 0 };
    });
    txArr.forEach((d: any) => {
      if (merged[d.time]) {
        merged[d.time].tx = d.value || 0;
      } else {
        merged[d.time] = { time: d.time, rx: 0, tx: d.value || 0 };
      }
    });
    
    return Object.values(merged).sort((a, b) => a.time - b.time);
  }, [networkRxData, networkTxData]);

  const emptyHint = cloudManaged ? 'CloudWatch returned no samples for this range.' : undefined;
  const series = (rows: Array<{ time: number; value: number }> | undefined, key: string) =>
    (rows || []).map((row) => ({ time: row.time, [key]: row.value }));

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

  // Get disk device keys from data
  const diskDeviceKeys = useMemo(() => {
    if (!diskIoUtilData || diskIoUtilData.length === 0) return [];
    const firstEntry = diskIoUtilData[0];
    return Object.keys(firstEntry).filter(k => k !== 'time');
  }, [diskIoUtilData]);

  return (
    <div className="space-y-6">
      {/* Host & Instance Selector + Time Controls */}
      <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-wrap items-center justify-between gap-4">
          {/* Host & Instance Selectors */}
          <div className="flex items-center gap-4">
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
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-500 dark:text-neutral-400">Instance</label>
              <select
                className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              >
                <option>{selectedNodeIp}:{instancePort}</option>
              </select>
            </div>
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
              <RefreshCw className="h-4 w-4 text-gray-400" />
              <select
                value={refreshInterval}
                onChange={(e) => setRefreshInterval(Number(e.target.value))}
                className="bg-transparent text-sm text-gray-700 dark:text-neutral-300"
              >
                <option value={3000}>3 sec</option>
                <option value={5000}>5 sec</option>
                <option value={8000}>8 sec</option>
                <option value={10000}>10 sec</option>
                <option value={30000}>30 sec</option>
              </select>
            </div>
          </div>
        </div>
      </div>

      {/* Node Info Banner for non-postgres nodes */}
      {(isPgBouncer || isHAProxy) && (
        <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
          <div className="flex items-center gap-3">
            <Database className="h-5 w-5 text-blue-600" />
            <span className="text-sm text-blue-800 dark:text-blue-200">
              {isPgBouncer ? 'PgBouncer Node' : 'HAProxy Node'} - Showing available system metrics
            </span>
          </div>
        </div>
      )}

      {/* System Metrics (available for all nodes) */}
      <div className="grid gap-4 md:grid-cols-3">
        <MetricChart
          title="CPU Usage"
          data={(cpuData || []).map((d: any) => ({ time: d.time, cpu: d.value }))}
          dataKeys={[{ key: 'cpu', label: 'CPU %' }]}
          colors={[CHART_COLORS.purple]}
          yAxisFormatter={(v) => `${v.toFixed(0)}%`}
          isLoading={isLoadingCpu}
          clusterId={clusterId}
          metricType="cpu"
          nodeIp={selectedNodeIp}
          emptyHint={emptyHint}
        />
        {cloudManaged ? (
          <MetricChart
            title="Freeable memory"
            data={series(freeableMemoryData, 'memory')}
            dataKeys={[{ key: 'memory', label: 'Freeable' }]}
            colors={[CHART_COLORS.green]}
            yAxisFormatter={formatBytes}
            isLoading={isLoadingFreeable}
            clusterId={clusterId}
            metricType="freeable_memory"
            nodeIp={selectedNodeIp}
            emptyHint={emptyHint}
          />
        ) : (
          <MetricChart
            title="Memory Usage"
            data={(memoryData || []).map((d: any) => ({ time: d.time, memory: d.value }))}
            dataKeys={[{ key: 'memory', label: 'Memory %' }]}
            colors={[CHART_COLORS.green]}
            yAxisFormatter={(v) => `${v.toFixed(0)}%`}
            isLoading={isLoadingMemory}
            clusterId={clusterId}
            metricType="memory"
            nodeIp={selectedNodeIp}
          />
        )}
        {cloudManaged ? (
          <MetricChart
            title="Connections"
            data={series(connectionSeries, 'connections')}
            dataKeys={[{ key: 'connections', label: 'Connections' }]}
            colors={[CHART_COLORS.blue]}
            yAxisFormatter={(v) => v.toFixed(0)}
            isLoading={isLoadingConnections}
            clusterId={clusterId}
            metricType="connections"
            nodeIp={selectedNodeIp}
            emptyHint={emptyHint}
          />
        ) : (
          <MetricChart
            title="Load Average"
            data={(loadData || []).map((d: any) => ({ time: d.time, load: d.value }))}
            dataKeys={[{ key: 'load', label: 'Load 1m' }]}
            colors={[CHART_COLORS.blue]}
            isLoading={isLoadingLoad}
            clusterId={clusterId}
            metricType="load"
            nodeIp={selectedNodeIp}
          />
        )}
      </div>

      {/* Network Metrics (available for all nodes) */}
      <MetricChart
        title="Network I/O"
        data={networkData}
        dataKeys={[
          { key: 'rx', label: 'Received' },
          { key: 'tx', label: 'Sent' },
        ]}
        colors={[CHART_COLORS.cyan, CHART_COLORS.orange]}
        yAxisFormatter={(v) => {
          if (v < 1024) return `${v.toFixed(0)} B/s`;
          if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB/s`;
          return `${(v / (1024 * 1024)).toFixed(1)} MB/s`;
        }}
        isLoading={isLoadingNetworkRx || isLoadingNetworkTx}
        clusterId={clusterId}
        metricType="network"
        nodeIp={selectedNodeIp}
        emptyHint={emptyHint}
      />

      {/* PgBouncer specific metrics */}
      {isPgBouncer && (
        <>
          <div className="grid gap-4 md:grid-cols-3">
            <MetricChart
              title="Active Clients"
              data={(pgbouncerActiveClientsData || []).map((d: any) => ({ time: d.time, clients: d.value }))}
              dataKeys={[{ key: 'clients', label: 'Active Clients' }]}
              colors={[CHART_COLORS.blue]}
              isLoading={isLoadingPgbouncerActiveClients}
            />
            <MetricChart
              title="Waiting Clients"
              data={(pgbouncerWaitingClientsData || []).map((d: any) => ({ time: d.time, waiting: d.value }))}
              dataKeys={[{ key: 'waiting', label: 'Waiting' }]}
              colors={[CHART_COLORS.orange]}
              isLoading={isLoadingPgbouncerWaitingClients}
            />
            <MetricChart
              title="Active Server Connections"
              data={(pgbouncerActiveServersData || []).map((d: any) => ({ time: d.time, servers: d.value }))}
              dataKeys={[{ key: 'servers', label: 'Active Servers' }]}
              colors={[CHART_COLORS.green]}
              isLoading={isLoadingPgbouncerActiveServers}
            />
          </div>
        </>
      )}

      {/* CloudWatch database series. Aurora PostgreSQL does not publish tuple or checkpoint counters. */}
      {isPostgresNode && cloudManaged && (
        <>
          <div className="grid gap-4 md:grid-cols-3">
            <MetricChart
              title="Cache hit ratio"
              data={(cacheHitRatioData || []).map((d: any) => ({ time: d.time, ratio: d.value * 100 }))}
              dataKeys={[{ key: 'ratio', label: 'Cache hit ratio' }]}
              colors={[CHART_COLORS.green]}
              yAxisFormatter={(v) => `${v.toFixed(1)}%`}
              isLoading={isLoadingCacheHitRatio}
              clusterId={clusterId}
              metricType="cache_hit_ratio"
              nodeIp={selectedNodeIp}
              emptyHint={emptyHint}
            />
            <MetricChart
              title="Commit throughput"
              data={series(commitThroughputData, 'tps')}
              dataKeys={[{ key: 'tps', label: 'Commits/s' }]}
              colors={[CHART_COLORS.blue]}
              yAxisFormatter={(v) => v.toFixed(1)}
              isLoading={isLoadingCommitThroughput}
              clusterId={clusterId}
              metricType="commit_throughput"
              nodeIp={selectedNodeIp}
              emptyHint={emptyHint}
            />
            <MetricChart
              title="Commit latency"
              data={series(commitLatencyData, 'latency')}
              dataKeys={[{ key: 'latency', label: 'Latency' }]}
              colors={[CHART_COLORS.purple]}
              yAxisFormatter={(v) => `${v.toFixed(1)} ms`}
              isLoading={isLoadingCommitLatency}
              clusterId={clusterId}
              metricType="commit_latency"
              nodeIp={selectedNodeIp}
              emptyHint={emptyHint}
            />
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            <MetricChart
              title="Read IOPS"
              data={series(readIopsData, 'read')}
              dataKeys={[{ key: 'read', label: 'Read IOPS' }]}
              colors={[CHART_COLORS.cyan]}
              yAxisFormatter={(v) => v.toFixed(0)}
              isLoading={isLoadingReadIops}
              clusterId={clusterId}
              metricType="read_iops"
              nodeIp={selectedNodeIp}
              emptyHint={emptyHint}
            />
            <MetricChart
              title="Write IOPS"
              data={series(writeIopsData, 'write')}
              dataKeys={[{ key: 'write', label: 'Write IOPS' }]}
              colors={[CHART_COLORS.orange]}
              yAxisFormatter={(v) => v.toFixed(0)}
              isLoading={isLoadingWriteIops}
              clusterId={clusterId}
              metricType="write_iops"
              nodeIp={selectedNodeIp}
              emptyHint={emptyHint}
            />
            <MetricChart
              title="Deadlocks"
              data={series(deadlockData, 'deadlocks')}
              dataKeys={[{ key: 'deadlocks', label: 'Deadlocks/s' }]}
              colors={[CHART_COLORS.pink]}
              yAxisFormatter={(v) => v.toFixed(2)}
              isLoading={isLoadingDeadlocks}
              clusterId={clusterId}
              metricType="deadlocks"
              nodeIp={selectedNodeIp}
              emptyHint={emptyHint}
            />
          </div>
        </>
      )}

      {/* PostgreSQL specific metrics - only show for PostgreSQL nodes */}
      {isPostgresNode && !cloudManaged && (
        <>
          {/* Row 1: Cache Hit, Cache Hit Ratio */}
          <div className="grid gap-4 md:grid-cols-2">
            <MetricChart
              title="Cache hit"
              data={(cacheHitData || []).map((d: any) => ({ time: d.time, cacheHit: d.value }))}
              dataKeys={[{ key: 'cacheHit', label: 'Cache Hit' }]}
              colors={[CHART_COLORS.blue]}
              isLoading={isLoadingCacheHit}
              clusterId={clusterId}
              metricType="cache_hit"
              nodeIp={selectedNodeIp}
            />
            <MetricChart
              title="Cache hit ratio"
              data={(cacheHitRatioData || []).map((d: any) => ({ time: d.time, ratio: d.value * 100 }))}
              dataKeys={[{ key: 'ratio', label: 'Cache Hit Ratio' }]}
              colors={[CHART_COLORS.green]}
              yAxisFormatter={(v) => `${v.toFixed(1)}%`}
              isLoading={isLoadingCacheHitRatio}
              clusterId={clusterId}
              metricType="cache_hit_ratio"
              nodeIp={selectedNodeIp}
            />
          </div>

          {/* Row 2: SELECT, INSERT, UPDATE */}
          <div className="grid gap-4 md:grid-cols-3">
            <MetricChart
              title="SELECT (fetched)"
              data={(selectFetchedData || []).map((d: any) => ({ time: d.time, fetched: d.value }))}
              dataKeys={[{ key: 'fetched', label: 'Tuples Fetched' }]}
              colors={[CHART_COLORS.blue]}
              isLoading={isLoadingSelectFetched}
              clusterId={clusterId}
              metricType="select_fetched"
              nodeIp={selectedNodeIp}
            />
            <MetricChart
              title="INSERT"
              data={(insertData || []).map((d: any) => ({ time: d.time, inserted: d.value }))}
              dataKeys={[{ key: 'inserted', label: 'Tuples Inserted' }]}
              colors={[CHART_COLORS.green]}
              isLoading={isLoadingInsert}
              clusterId={clusterId}
              metricType="insert"
              nodeIp={selectedNodeIp}
            />
            <MetricChart
              title="UPDATE"
              data={(updateData || []).map((d: any) => ({ time: d.time, updated: d.value }))}
              dataKeys={[{ key: 'updated', label: 'Tuples Updated' }]}
              colors={[CHART_COLORS.purple]}
              isLoading={isLoadingUpdate}
              clusterId={clusterId}
              metricType="update"
              nodeIp={selectedNodeIp}
            />
          </div>

          {/* Row 3: DELETE, SELECT (returned), Active Sessions */}
          <div className="grid gap-4 md:grid-cols-3">
            <MetricChart
              title="DELETE"
              data={(deleteData || []).map((d: any) => ({ time: d.time, deleted: d.value }))}
              dataKeys={[{ key: 'deleted', label: 'Tuples Deleted' }]}
              colors={[CHART_COLORS.orange]}
              isLoading={isLoadingDelete}
            />
            <MetricChart
              title="SELECT (returned)"
              data={(selectReturnedData || []).map((d: any) => ({ time: d.time, returned: d.value }))}
              dataKeys={[{ key: 'returned', label: 'Tuples Returned' }]}
              colors={[CHART_COLORS.cyan]}
              isLoading={isLoadingSelectReturned}
            />
            <MetricChart
              title="Active sessions"
              data={(activeSessionsData || []).map((d: any) => ({ time: d.time, active: d.value }))}
              dataKeys={[{ key: 'active', label: 'Active' }]}
              colors={[CHART_COLORS.indigo]}
              isLoading={isLoadingActiveSessions}
            />
          </div>

          {/* Row 4: Idle Sessions */}
          <div className="grid gap-4 md:grid-cols-3">
            <MetricChart
              title="Idle sessions"
              data={(idleSessionsData || []).map((d: any) => ({ time: d.time, idle: d.value }))}
              dataKeys={[{ key: 'idle', label: 'Idle' }]}
              colors={[CHART_COLORS.teal]}
              isLoading={isLoadingIdleSessions}
            />
            <MetricChart
              title="Idle sessions in transaction"
              data={(idleInTransactionData || []).map((d: any) => ({ time: d.time, idleInTx: d.value }))}
              dataKeys={[{ key: 'idleInTx', label: 'Idle in Transaction' }]}
              colors={[CHART_COLORS.pink]}
              isLoading={isLoadingIdleInTransaction}
            />
            <MetricChart
              title="Idle sessions in transaction (aborted)"
              data={[]} // Need separate metric for aborted
              dataKeys={[{ key: 'aborted', label: 'Aborted' }]}
              colors={[CHART_COLORS.orange]}
              isLoading={false}
            />
          </div>

          {/* Row 5: Checkpoints */}
          <MetricChart
            title="Checkpoints requested and timed"
            data={checkpointsData || []}
            dataKeys={[
              { key: 'requested', label: 'Requested' },
              { key: 'timed', label: 'Timed' },
            ]}
            colors={[CHART_COLORS.blue, CHART_COLORS.green]}
            isLoading={isLoadingCheckpoints}
          />

          {/* Row 6: Lock tables, Checkpoint sync/write */}
          <div className="grid gap-4 md:grid-cols-3">
            <MetricChart
              title="Lock tables"
              data={(lockTablesData || []).map((d: any) => ({ time: d.time, locks: d.value }))}
              dataKeys={[{ key: 'locks', label: 'Locks' }]}
              colors={[CHART_COLORS.purple]}
          isLoading={isLoadingLockTables}
        />
            <MetricChart
              title="Checkpoint sync time"
              data={(checkpointSyncData || []).map((d: any) => ({ time: d.time, syncTime: d.value }))}
              dataKeys={[{ key: 'syncTime', label: 'Sync Time (ms)' }]}
              colors={[CHART_COLORS.cyan]}
              yAxisFormatter={(v) => `${v.toFixed(0)}ms`}
              isLoading={isLoadingCheckpointSync}
            />
            <MetricChart
              title="Checkpoint write time"
              data={(checkpointWriteData || []).map((d: any) => ({ time: d.time, writeTime: d.value }))}
              dataKeys={[{ key: 'writeTime', label: 'Write Time (ms)' }]}
              colors={[CHART_COLORS.orange]}
              yAxisFormatter={(v) => `${v.toFixed(0)}ms`}
              isLoading={isLoadingCheckpointWrite}
            />
          </div>
        </>
      )}

      {/* Disk Metrics - available for all nodes */}
      <div className="grid gap-4 md:grid-cols-3">
        {cloudManaged && aurora ? (
          <MetricChart
            title="Aurora volume"
            data={series(volumeSeries, 'volume')}
            dataKeys={[{ key: 'volume', label: 'Volume' }]}
            colors={[CHART_COLORS.cyan]}
            yAxisFormatter={formatBytes}
            isLoading={isLoadingVolume}
            clusterId={clusterId}
            metricType="volume_bytes"
            nodeIp={selectedNodeIp}
            emptyHint={emptyHint}
          />
        ) : (
          <MetricChart
            title="Disk IO utilization"
            data={diskIoUtilData || []}
            dataKeys={diskDeviceKeys.map(k => ({ key: k, label: k }))}
            colors={[CHART_COLORS.cyan, CHART_COLORS.blue, CHART_COLORS.green]}
            yAxisFormatter={(v) => `${v.toFixed(0)}%`}
            isLoading={isLoadingDiskIoUtil}
            emptyHint={emptyHint}
          />
        )}
        {!(cloudManaged && aurora) && (
        <MetricChart
          title="Disk usage"
          data={(diskUsageData || []).map((d: any) => ({ time: d.time, usage: d.usage }))}
          dataKeys={[{ key: 'usage', label: 'Usage %' }]}
          colors={[CHART_COLORS.blue]}
          yAxisFormatter={(v) => `${v.toFixed(0)}%`}
          isLoading={isLoadingDiskUsage}
          emptyHint={emptyHint}
        />
        )}
        <MetricChart
          title="Disk latency"
          data={diskLatencyData || []}
          dataKeys={[
            { key: 'read', label: 'Read' },
            { key: 'write', label: 'Write' },
          ]}
          colors={[CHART_COLORS.blue, CHART_COLORS.orange]}
          yAxisFormatter={(v) => `${v.toFixed(1)}ms`}
          isLoading={isLoadingDiskLatency}
          emptyHint={emptyHint}
        />
      </div>
    </div>
  );
}













