"use client";

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  Database, Clock, RefreshCw, ChevronLeft, ChevronRight, 
  ZoomIn, ZoomOut, Maximize2, Loader2, AlertTriangle, HardDrive,
  Activity, TrendingUp, Users, Zap
} from 'lucide-react';
import clsx from 'clsx';
import { 
  ResponsiveContainer, AreaChart, Area, LineChart, Line,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend 
} from 'recharts';
import { ChartContextMenu, useChartContextMenu } from '@/components/charts/ChartContextMenu';
import { MetricAIAnalysisModal } from '@/components/charts/MetricAIAnalysisModal';

interface MySQLDatabaseOverviewPanelProps {
  clusterId: string;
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
              Prometheus may not be scraping metrics from this node.<br />
              Check Prometheus targets page to verify MySQL exporter is UP.
            </span>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={data} margin={{ top: 5, right: 5, bottom: 5, left: 5 }}>
              <defs>
                {dataKeys.map((dk, idx) => (
                  <linearGradient key={dk.key} id={`mysql-gradient-${dk.key}`} x1="0" y1="0" x2="0" y2="1">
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
                  fill={`url(#mysql-gradient-${dk.key})`}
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
          metricType={metricType || 'mysql'}
          metricData={data.map(d => ({ 
            x: new Date(d.time).getTime(), 
            y: d[dataKeys[0]?.key] || 0 
          }))}
          nodeIp={nodeIp}
          engine="mysql"
          unit={unit}
        />
      )}
    </div>
  );
}

export function MySQLDatabaseOverviewPanel({ clusterId, nodes }: MySQLDatabaseOverviewPanelProps) {
  const [selectedNodeIp, setSelectedNodeIp] = useState<string>(nodes[0]?.ip || '');
  const [timeRangeIdx, setTimeRangeIdx] = useState(0);
  const [refreshInterval, setRefreshInterval] = useState(8000);

  const timeRange = TIME_RANGES[timeRangeIdx];
  const selectedNode = nodes.find(n => n.ip === selectedNodeIp) || nodes[0];
  const instancePort = selectedNode?.port || 3306;
  
  // Detect node type
  const nodeRole = selectedNode?.role?.toLowerCase() || '';
  const isMySQLNode = !nodeRole.includes('proxy') && !nodeRole.includes('load_balancer');

  // Helper function to fetch MySQL timeseries
  const fetchMySQLTimeseries = async (metricType: string) => {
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

  // Fetch MySQL metrics summary
  const { data: mysqlMetricsData, isLoading: isLoadingMySQLMetrics } = useQuery({
    queryKey: ['mysql-metrics', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/metrics/mysql`);
      if (!response.ok) throw new Error('Failed to fetch MySQL metrics');
      return response.json();
    },
    refetchInterval: refreshInterval,
    enabled: !!clusterId,
  });

  // Get selected instance metrics
  const selectedInstance = mysqlMetricsData?.instances?.find((inst: any) => {
    const instIp = inst.instance?.split(':')[0] || inst.ip;
    return instIp === selectedNodeIp;
  });

  // TPS (Transactions Per Second)
  const { data: tpsData, isLoading: isLoadingTps } = useQuery({
    queryKey: ['mysql-tps', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_tps'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // SELECT queries per second
  const { data: selectPerSecData, isLoading: isLoadingSelect } = useQuery({
    queryKey: ['mysql-select', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_select_per_sec'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // INSERT queries per second
  const { data: insertPerSecData, isLoading: isLoadingInsert } = useQuery({
    queryKey: ['mysql-insert', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_insert_per_sec'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // UPDATE queries per second
  const { data: updatePerSecData, isLoading: isLoadingUpdate } = useQuery({
    queryKey: ['mysql-update', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_update_per_sec'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // DELETE queries per second
  const { data: deletePerSecData, isLoading: isLoadingDelete } = useQuery({
    queryKey: ['mysql-delete', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_delete_per_sec'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Connections
  const { data: connectionsData, isLoading: isLoadingConnections } = useQuery({
    queryKey: ['mysql-connections', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_connections'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Cache Hit Ratio
  const { data: cacheHitRatioData, isLoading: isLoadingCacheHit } = useQuery({
    queryKey: ['mysql-cache-hit', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_cache_hit_ratio'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Slow Queries
  const { data: slowQueriesData, isLoading: isLoadingSlowQueries } = useQuery({
    queryKey: ['mysql-slow-queries', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_slow_queries'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp,
  });

  // Replication Lag (for replica nodes)
  const { data: replicationLagData, isLoading: isLoadingReplicationLag } = useQuery({
    queryKey: ['mysql-replication-lag', clusterId, selectedNodeIp, timeRange.value],
    queryFn: () => fetchMySQLTimeseries('mysql_replication_lag'),
    refetchInterval: refreshInterval,
    enabled: !!clusterId && !!selectedNodeIp && nodeRole === 'replica',
  });

  // Prepare combined query operations data
  const queryOpsData = React.useMemo(() => {
    if (!selectPerSecData || !insertPerSecData || !updatePerSecData || !deletePerSecData) return [];
    const maxLength = Math.max(
      selectPerSecData.length,
      insertPerSecData.length,
      updatePerSecData.length,
      deletePerSecData.length
    );
    return Array.from({ length: maxLength }, (_, i) => ({
      time: selectPerSecData[i]?.time || insertPerSecData[i]?.time || updatePerSecData[i]?.time || deletePerSecData[i]?.time || Date.now(),
      select: selectPerSecData[i]?.value || 0,
      insert: insertPerSecData[i]?.value || 0,
      update: updatePerSecData[i]?.value || 0,
      delete: deletePerSecData[i]?.value || 0,
    }));
  }, [selectPerSecData, insertPerSecData, updatePerSecData, deletePerSecData]);

  const canStepBackward = timeRangeIdx > 0;
  const canStepForward = timeRangeIdx < TIME_RANGES.length - 1;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <div className="flex items-center gap-3">
            <Database className="h-5 w-5 text-blue-500" />
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MySQL Database Overview</h3>
            {isLoadingMySQLMetrics && (
              <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
            )}
          </div>
          <div className="flex items-center gap-2">
            {/* Node Selector */}
            <select
              value={selectedNodeIp}
              onChange={(e) => setSelectedNodeIp(e.target.value)}
              className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-700 dark:bg-neutral-800"
            >
              {nodes.filter(n => {
                const role = (n.role || '').toLowerCase();
                return role === 'primary' || role === 'replica' || role === 'master' || role === 'slave';
              }).map((node) => (
                <option key={node.ip} value={node.ip}>
                  {node.hostname ? `${node.hostname} (${node.ip})` : node.ip}
                  {node.role ? ` - ${node.role}` : ''}
                </option>
              ))}
            </select>
            
            {/* Time Range Controls */}
            <div className="flex items-center gap-1 rounded-lg border border-gray-300 bg-white dark:border-neutral-700 dark:bg-neutral-800">
              <button
                onClick={() => setTimeRangeIdx(Math.max(0, timeRangeIdx - 1))}
                disabled={!canStepBackward}
                className={clsx(
                  'p-1.5',
                  canStepBackward
                    ? 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-700'
                    : 'cursor-not-allowed text-gray-300 dark:text-neutral-600'
                )}
              >
                <ZoomIn className="h-4 w-4" />
              </button>
              <span className="px-2 text-xs text-gray-600 dark:text-neutral-400">
                {timeRange.label}
              </span>
              <button
                onClick={() => setTimeRangeIdx(Math.min(TIME_RANGES.length - 1, timeRangeIdx + 1))}
                disabled={!canStepForward}
                className={clsx(
                  'p-1.5',
                  canStepForward
                    ? 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-700'
                    : 'cursor-not-allowed text-gray-300 dark:text-neutral-600'
                )}
              >
                <ZoomOut className="h-4 w-4" />
              </button>
            </div>

            {/* Refresh Interval */}
            <select
              value={refreshInterval}
              onChange={(e) => setRefreshInterval(Number(e.target.value))}
              className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-700 dark:bg-neutral-800"
            >
              <option value={5000}>5s</option>
              <option value={8000}>8s</option>
              <option value={15000}>15s</option>
              <option value={30000}>30s</option>
            </select>
          </div>
        </div>

        {/* Quick Stats */}
        {selectedInstance && (
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-4 p-6">
            <div className="text-center">
              <div className="text-2xl font-bold text-gray-900 dark:text-white">
                {selectedInstance.tps?.toFixed(1) || '0.0'}
              </div>
              <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">TPS</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-green-600 dark:text-green-400">
                {selectedInstance.selectPerSec?.toFixed(1) || '0.0'}
              </div>
              <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">SELECT/s</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-blue-600 dark:text-blue-400">
                {selectedInstance.insertPerSec?.toFixed(1) || '0.0'}
              </div>
              <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">INSERT/s</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-purple-600 dark:text-purple-400">
                {selectedInstance.updatePerSec?.toFixed(1) || '0.0'}
              </div>
              <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">UPDATE/s</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-orange-600 dark:text-orange-400">
                {selectedInstance.deletePerSec?.toFixed(1) || '0.0'}
              </div>
              <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">DELETE/s</div>
            </div>
            <div className="text-center">
              <div className="text-2xl font-bold text-cyan-600 dark:text-cyan-400">
                {selectedInstance.connections?.toFixed(0) || '0'}
              </div>
              <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">Connections</div>
            </div>
          </div>
        )}
      </div>

      {/* Metrics Charts */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* TPS Chart */}
        <MetricChart
          title="Transactions Per Second (TPS)"
          data={tpsData?.map((d: any) => ({ time: d.time, tps: d.value })) || []}
          dataKeys={[{ key: 'tps', label: 'TPS' }]}
          colors={[CHART_COLORS.blue]}
          yAxisFormatter={(v) => v.toFixed(1)}
          isLoading={isLoadingTps}
          unit=" tps"
        />

        {/* Query Operations Chart */}
        <MetricChart
          title="Query Operations Per Second"
          data={queryOpsData}
          dataKeys={[
            { key: 'select', label: 'SELECT' },
            { key: 'insert', label: 'INSERT' },
            { key: 'update', label: 'UPDATE' },
            { key: 'delete', label: 'DELETE' },
          ]}
          colors={[CHART_COLORS.green, CHART_COLORS.blue, CHART_COLORS.purple, CHART_COLORS.orange]}
          yAxisFormatter={(v) => v.toFixed(1)}
          isLoading={isLoadingSelect || isLoadingInsert || isLoadingUpdate || isLoadingDelete}
          unit=" ops/s"
        />

        {/* Connections Chart */}
        <MetricChart
          title="Connections"
          data={connectionsData?.map((d: any) => ({ time: d.time, connections: d.value })) || []}
          dataKeys={[{ key: 'connections', label: 'Connections' }]}
          colors={[CHART_COLORS.cyan]}
          yAxisFormatter={(v) => v.toFixed(0)}
          isLoading={isLoadingConnections}
          unit=" conn"
        />

        {/* Cache Hit Ratio Chart */}
        <MetricChart
          title="Cache Hit Ratio"
          data={cacheHitRatioData?.map((d: any) => ({ time: d.time, ratio: d.value * 100 })) || []}
          dataKeys={[{ key: 'ratio', label: 'Cache Hit %' }]}
          colors={[CHART_COLORS.green]}
          yAxisFormatter={(v) => `${v.toFixed(1)}%`}
          isLoading={isLoadingCacheHit}
          unit=" %"
        />

        {/* Slow Queries Chart */}
        <MetricChart
          title="Slow Queries"
          data={slowQueriesData?.map((d: any) => ({ time: d.time, slow: d.value })) || []}
          dataKeys={[{ key: 'slow', label: 'Slow Queries' }]}
          colors={[CHART_COLORS.orange]}
          yAxisFormatter={(v) => v.toFixed(0)}
          isLoading={isLoadingSlowQueries}
          unit=" queries"
        />

        {/* Replication Lag Chart (only for replica nodes) */}
        {nodeRole === 'replica' && (
          <MetricChart
            title="Replication Lag"
            data={replicationLagData?.map((d: any) => ({ time: d.time, lag: d.value })) || []}
            dataKeys={[{ key: 'lag', label: 'Lag (seconds)' }]}
            colors={[CHART_COLORS.pink]}
            yAxisFormatter={(v) => `${v.toFixed(2)}s`}
            isLoading={isLoadingReplicationLag}
            unit=" s"
          />
        )}
      </div>

      {/* Instance Summary Table */}
      {mysqlMetricsData?.instances && mysqlMetricsData.instances.length > 0 && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
          <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">All MySQL Instances</h3>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full divide-y divide-gray-200 text-sm dark:divide-neutral-800">
              <thead className="bg-gray-50 dark:bg-neutral-800/50">
                <tr>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Instance</th>
                  <th className="px-4 py-3 text-center text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Role</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">TPS</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">SELECT/s</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">INSERT/s</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">UPDATE/s</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">DELETE/s</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Connections</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Cache Hit</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-neutral-800">
                {mysqlMetricsData.instances.map((inst: any, idx: number) => {
                  const instIp = inst.instance?.split(':')[0] || inst.ip || '';
                  const isSelected = instIp === selectedNodeIp;
                  return (
                    <tr
                      key={inst.instance || idx}
                      className={clsx(
                        'hover:bg-gray-50 dark:hover:bg-neutral-800/50 cursor-pointer',
                        isSelected && 'bg-blue-50 dark:bg-blue-900/20'
                      )}
                      onClick={() => setSelectedNodeIp(instIp)}
                    >
                      <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                        {inst.instance || instIp}
                      </td>
                      <td className="px-4 py-3 text-center">
                        <span className={clsx(
                          'inline-flex rounded-full px-2 py-1 text-xs font-medium',
                          inst.role === 'primary' || inst.role === 'master'
                            ? 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300'
                            : 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300'
                        )}>
                          {inst.role || 'unknown'}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm text-gray-900 dark:text-white">
                        {inst.tps?.toFixed(1) || '0.0'}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm text-green-600 dark:text-green-400">
                        {inst.selectPerSec?.toFixed(1) || '0.0'}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm text-blue-600 dark:text-blue-400">
                        {inst.insertPerSec?.toFixed(1) || '0.0'}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm text-purple-600 dark:text-purple-400">
                        {inst.updatePerSec?.toFixed(1) || '0.0'}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm text-orange-600 dark:text-orange-400">
                        {inst.deletePerSec?.toFixed(1) || '0.0'}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm text-gray-900 dark:text-white">
                        {inst.connections?.toFixed(0) || '0'}
                      </td>
                      <td className="px-4 py-3 text-right font-mono text-sm text-gray-900 dark:text-white">
                        {inst.cacheHitRatio ? `${(inst.cacheHitRatio * 100).toFixed(1)}%` : 'N/A'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {mysqlMetricsData.timestamp && (
            <div className="border-t border-gray-200 px-4 py-2 text-xs text-gray-500 dark:border-neutral-800 dark:text-neutral-500">
              Last updated: {new Date(mysqlMetricsData.timestamp).toLocaleString()}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

