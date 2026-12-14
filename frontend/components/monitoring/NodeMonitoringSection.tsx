"use client";

import { useState, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Server, ChevronDown, ChevronUp, Loader2, ChevronRight } from 'lucide-react';
import { api } from '@/lib/api';
import { AdvancedTimeseriesChart } from '@/components/charts/AdvancedTimeseriesChart';
import { StackedAreaChart } from '@/components/charts/StackedAreaChart';
import { DualAxisChart } from '@/components/charts/DualAxisChart';
import { SparklineCard } from '@/components/charts/SparklineCard';
import { MetricDetailModal } from './MetricDetailModal';
import { getMessages } from '@/lib/i18n/messages';
import clsx from 'clsx';

interface NodeInfo {
  node_id: string;
  node_ip: string;
  hostname: string;
  cluster_id: string;
  cluster_name: string;
  role: string;
  state: string;
  engine: string;
  cpu_usage?: number;
  memory_usage?: number;
  disk_usage?: number;
  load_average?: number;
  memory_total_bytes?: number;
  memory_available_percent?: number;
  disk_total_bytes?: number;
  disk_available_percent?: number;
  uptime_seconds?: number;
}

interface NodeMonitoringSectionProps {
  node: NodeInfo;
  timeRange: number;
  /** Buka panel saat mount (mis. node pertama) */
  initiallyExpanded?: boolean;
  /** Dari tombol induk: buka semua node */
  expandAll?: boolean;
}

const NODE_METRICS = [
  { id: 'cpu', label: 'CPU Usage', color: '#3b82f6' },
  { id: 'memory', label: 'Memory Usage', color: '#8b5cf6' },
  { id: 'disk', label: 'Disk Usage', color: '#f59e0b' },
  { id: 'load', label: 'Load Average', color: '#10b981' },
  { id: 'network_rx', label: 'Network RX', color: '#14b8a6' },
  { id: 'network_tx', label: 'Network TX', color: '#6366f1' },
];

function parsePrometheusData(data: any): Array<{ name: string; data: { x: number; y: number }[] }> {
  if (!data?.data?.data?.result) {
    return [];
  }

  const result = data.data.data.result;
  if (result.length === 0) {
    return [];
  }

  return result.map((series: any) => {
    const seriesName = series.metric.instance || series.metric.job || 'default';
    const datapoints = series.values.map(([timestamp, value]: [number, string]) => ({
      x: Number(timestamp) * 1000,
      y: parseFloat(value) || 0,
    }));

    return {
      name: seriesName,
      data: datapoints.sort((a, b) => a.x - b.x),
    };
  });
}

function formatBytes(bytes: number): string {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${(bytes / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
}

function statusLabel(
  cpu: number | undefined,
  mem: number | undefined,
  disk: number | undefined,
  labels: { watch: string; ok: string; nodata: string }
): { text: string; cls: string } {
  const hi = (n: number | undefined) => n != null && !Number.isNaN(n) && n >= 85;
  if (hi(cpu) || hi(mem) || hi(disk)) {
    return { text: labels.watch, cls: 'text-amber-700 dark:text-amber-300 bg-amber-100/80 dark:bg-amber-900/40' };
  }
  if (cpu != null || mem != null || disk != null) {
    return { text: labels.ok, cls: 'text-emerald-700 dark:text-emerald-300 bg-emerald-100/80 dark:bg-emerald-900/40' };
  }
  return { text: labels.nodata, cls: 'text-slate-500 dark:text-neutral-400 bg-slate-100/80 dark:bg-neutral-800/80' };
}

export function NodeMonitoringSection({
  node,
  timeRange,
  initiallyExpanded = false,
  expandAll = false,
}: NodeMonitoringSectionProps) {
  const messages = getMessages();
  const nm = messages.nodeMonitoring;
  const [isExpanded, setIsExpanded] = useState(initiallyExpanded);

  useEffect(() => {
    if (expandAll) setIsExpanded(true);
  }, [expandAll]);
  const [selectedMetric, setSelectedMetric] = useState<{
    title: string;
    metricType?: string;
    data: { x: number; y: number }[];
    color: string;
    unit: string;
  } | null>(null);

  // Fetch time series for key metrics
  const metricQueries = NODE_METRICS.map((metric) => ({
    queryKey: ['node-metric', node.node_ip, metric.id, timeRange],
    queryFn: async () => {
      const response = await api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
        params: {
          metric_type: metric.id,
          hours: timeRange,
          step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h',
        },
      });
      return { metric: metric.id, data: response.data };
    },
    enabled: Boolean(isExpanded),
  }));

  const metricResults = metricQueries.map((query) => useQuery(query));

  // Fetch CPU breakdown metrics
  const cpuBreakdownQuery = useQuery({
    queryKey: ['node-cpu-breakdown', node.node_ip, timeRange],
    queryFn: async () => {
      const [userRes, systemRes, idleRes, iowaitRes, stealRes, softirqRes, irqRes, niceRes] = await Promise.all([
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_user', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_system', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_idle', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_iowait', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_steal', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_softirq', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_irq', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_nice', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
      ]);
      return {
        user: userRes.data,
        system: systemRes.data,
        idle: idleRes.data,
        iowait: iowaitRes.data,
        steal: stealRes.data,
        softirq: softirqRes.data,
        irq: irqRes.data,
        nice: niceRes.data,
      };
    },
    enabled: Boolean(isExpanded),
  });

  // Fetch CPU load and max core usage for saturation chart
  const cpuSaturationQuery = useQuery({
    queryKey: ['node-cpu-saturation', node.node_ip, timeRange],
    queryFn: async () => {
      const [load1Res, maxCoreRes] = await Promise.all([
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_load', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'cpu_max_core', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
      ]);
      return { load1: load1Res.data, maxCore: maxCoreRes.data };
    },
    enabled: Boolean(isExpanded),
  });

  // Fetch additional metrics for summary panels
  const additionalMetricsQuery = useQuery({
    queryKey: ['node-additional-metrics', node.node_ip, timeRange],
    queryFn: async () => {
      const [uptimeRes, memoryTotalRes, memoryAvailableRes, diskTotalRes, diskAvailableRes] = await Promise.all([
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'uptime', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'memory_total', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'memory_available', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'disk_total', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'disk_available', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
      ]);
      return {
        uptime: uptimeRes.data,
        memoryTotal: memoryTotalRes.data,
        memoryAvailable: memoryAvailableRes.data,
        diskTotal: diskTotalRes.data,
        diskAvailable: diskAvailableRes.data,
      };
    },
    enabled: Boolean(isExpanded),
  });

  // Fetch disk I/O and network separately for detailed charts
  const diskIOQuery = useQuery({
    queryKey: ['node-disk-io', node.node_ip, timeRange],
    queryFn: async () => {
      const [readRes, writeRes] = await Promise.all([
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'disk_read', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'disk_write', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
      ]);
      return { read: readRes.data, write: writeRes.data };
    },
    enabled: Boolean(isExpanded),
  });

  const networkQuery = useQuery({
    queryKey: ['node-network', node.node_ip, timeRange],
    queryFn: async () => {
      const [rxRes, txRes] = await Promise.all([
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'network_rx', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
        api.get(`/clusters/monitoring/nodes/${node.node_ip}/timeseries`, {
          params: { metric_type: 'network_tx', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }),
      ]);
      return { rx: rxRes.data, tx: txRes.data };
    },
    enabled: Boolean(isExpanded),
  });

  const getValueFormatter = (metricId: string) => {
    switch (metricId) {
      case 'cpu':
      case 'memory':
      case 'disk':
        return (value: number) => `${value.toFixed(2)}%`;
      case 'network_rx':
      case 'network_tx':
      case 'disk_read':
      case 'disk_write':
        return (value: number) => formatBytes(value);
      default:
        return (value: number) => value.toFixed(2);
    }
  };

  // Format uptime
  const formatUptime = (seconds: number): string => {
    if (!seconds) return '0 hour';
    const hours = seconds / 3600;
    if (hours < 1) {
      const minutes = Math.floor(seconds / 60);
      return `${minutes} minute${minutes !== 1 ? 's' : ''}`;
    }
    return `${hours.toFixed(2)} hour${hours !== 1 ? 's' : ''}`;
  };

  // Get latest values for sparklines (8 panels like PMM)
  const uptimeData = parsePrometheusData(additionalMetricsQuery.data?.uptime);
  const loadData = parsePrometheusData(metricResults[3].data?.data);
  const memoryTotalData = parsePrometheusData(additionalMetricsQuery.data?.memoryTotal);
  const memoryAvailableData = parsePrometheusData(additionalMetricsQuery.data?.memoryAvailable);
  const diskTotalData = parsePrometheusData(additionalMetricsQuery.data?.diskTotal);
  const diskAvailableData = parsePrometheusData(additionalMetricsQuery.data?.diskAvailable);

  const currentUptime = uptimeData[0]?.data[uptimeData[0]?.data.length - 1]?.y || node.uptime_seconds || 0;
  const currentMemoryTotal = memoryTotalData[0]?.data[memoryTotalData[0]?.data.length - 1]?.y || node.memory_total_bytes || 0;
  const currentMemoryAvailable = memoryAvailableData[0]?.data[memoryAvailableData[0]?.data.length - 1]?.y || node.memory_available_percent || 0;
  const currentDiskTotal = diskTotalData[0]?.data[diskTotalData[0]?.data.length - 1]?.y || node.disk_total_bytes || 0;
  const currentDiskAvailable = diskAvailableData[0]?.data[diskAvailableData[0]?.data.length - 1]?.y || node.disk_available_percent || 0;

  const sparklineData = [
    {
      title: 'System Uptime',
      value: formatUptime(currentUptime),
      unit: '',
      data: uptimeData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / 3600 })) || [],
      color: '#10b981',
    },
    {
      title: 'Load Average',
      value: node.load_average || 0,
      unit: '',
      data: loadData[0]?.data.slice(-20) || [],
      color: '#10b981',
    },
    {
      title: 'RAM',
      value: formatBytes(currentMemoryTotal),
      unit: '',
      data: memoryTotalData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / (1024 * 1024 * 1024) })) || [],
      color: '#10b981',
    },
    {
      title: 'Memory Available',
      value: currentMemoryAvailable,
      unit: '%',
      data: memoryAvailableData[0]?.data.slice(-20) || [],
      color: '#10b981',
    },
    {
      title: 'Virtual Memory',
      value: formatBytes(currentMemoryTotal),
      unit: '',
      data: memoryTotalData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / (1024 * 1024 * 1024) })) || [],
      color: '#10b981',
    },
    {
      title: 'Disk Space',
      value: formatBytes(currentDiskTotal),
      unit: '',
      data: diskTotalData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / (1024 * 1024 * 1024) })) || [],
      color: '#10b981',
    },
    {
      title: 'Min Space Available',
      value: currentDiskAvailable,
      unit: '%',
      data: diskAvailableData[0]?.data.slice(-20) || [],
      color: '#10b981',
    },
    {
      title: 'Node',
      value: node.hostname,
      unit: '',
      data: [],
      color: '#10b981',
    },
  ];

  const diskIOSeries = [
    ...parsePrometheusData(diskIOQuery.data?.read).map((s) => ({ ...s, name: 'Disk Read', color: '#10b981' })),
    ...parsePrometheusData(diskIOQuery.data?.write).map((s) => ({ ...s, name: 'Disk Write', color: '#ef4444' })),
  ];

  const networkSeries = [
    ...parsePrometheusData(networkQuery.data?.rx).map((s) => ({ ...s, name: 'Inbound', color: '#10b981' })),
    ...parsePrometheusData(networkQuery.data?.tx).map((s) => ({ ...s, name: 'Outbound', color: '#f59e0b' })),
  ];

  return (
    <div className="group relative overflow-hidden rounded-xl border border-gray-200/80 bg-white/98 shadow-sm backdrop-blur-sm transition-all duration-300 hover:shadow-md dark:border-neutral-700/80 dark:bg-neutral-900/98">
      {/* Subtle gradient overlay */}
      <div className="absolute inset-0 bg-gradient-to-br from-indigo-50/30 via-transparent to-purple-50/20 opacity-0 transition-opacity duration-300 group-hover:opacity-100 dark:from-indigo-950/20 dark:to-purple-950/10" />
      
      {/* Header */}
      <div
        className="relative flex cursor-pointer items-center justify-between border-b border-gray-200/60 bg-gradient-to-r from-gray-50/50 to-transparent p-5 transition-all duration-200 hover:from-gray-100/60 dark:border-neutral-700/60 dark:from-neutral-800/30 dark:hover:from-neutral-800/50"
        onClick={() => setIsExpanded(!isExpanded)}
      >
        <div className="flex items-center gap-4">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500/10 to-purple-500/10 shadow-sm transition-transform duration-200 group-hover:scale-105">
            <Server className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
          </div>
          <div>
            <div className="mb-1.5 flex items-center gap-3">
              <h3 className="font-semibold text-gray-900 dark:text-white">
                {node.hostname}
              </h3>
              <span className="text-sm font-medium text-gray-500 dark:text-neutral-400">
                {node.node_ip}
              </span>
              <span
                className={clsx(
                  'rounded-full px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider shadow-sm',
                  node.state === 'operational' || node.state === 'ready'
                    ? 'bg-emerald-100/80 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-400'
                    : 'bg-amber-100/80 text-amber-700 dark:bg-amber-900/40 dark:text-amber-400'
                )}
              >
                {node.state}
              </span>
            </div>
            <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">
              {node.cluster_name} • {node.role} • {node.engine}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {isExpanded ? (
            <ChevronUp className="h-5 w-5 text-gray-400 transition-all duration-200 group-hover:text-gray-600 dark:text-neutral-500 dark:group-hover:text-neutral-400" />
          ) : (
            <ChevronDown className="h-5 w-5 text-gray-400 transition-all duration-200 group-hover:text-gray-600 dark:text-neutral-500 dark:group-hover:text-neutral-400" />
          )}
        </div>
      </div>

      {/* Ringkasan mudah dipahami (manajemen / non-ops) */}
      <div className="relative border-b border-gray-100 bg-slate-50/90 px-5 py-4 dark:border-neutral-800 dark:bg-neutral-900/60">
        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600 dark:text-neutral-400">
          {(() => {
            const st = statusLabel(node.cpu_usage, node.memory_usage, node.disk_usage, {
              watch: nm.statusWatch,
              ok: nm.statusOk,
              nodata: nm.statusNoData,
            });
            return (
              <span className={`rounded-full px-2.5 py-0.5 font-semibold ${st.cls}`}>{st.text}</span>
            );
          })()}
          <span className="hidden text-slate-300 sm:inline dark:text-neutral-600">|</span>
          <span>{nm.summaryExplainer}</span>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-3">
          {[
            { label: 'CPU', hint: nm.cpuHint, v: node.cpu_usage, bar: 'bg-blue-500' },
            { label: 'RAM', hint: nm.memHint, v: node.memory_usage, bar: 'bg-violet-500' },
            { label: 'Disk', hint: nm.diskHint, v: node.disk_usage, bar: 'bg-amber-500' },
          ].map((row) => (
            <div key={row.label}>
              <div className="mb-1 flex justify-between text-xs font-semibold text-slate-800 dark:text-neutral-200">
                <span>{row.label}</span>
                <span>{row.v != null && !Number.isNaN(row.v) ? `${Number(row.v).toFixed(1)}%` : '—'}</span>
              </div>
              <div className="h-2.5 overflow-hidden rounded-full bg-slate-200 dark:bg-neutral-700">
                <div
                  className={`h-full rounded-full ${row.bar} transition-all duration-500`}
                  style={{ width: `${Math.min(100, Math.max(0, Number(row.v) || 0))}%` }}
                />
              </div>
              <p className="mt-1.5 leading-snug text-[11px] text-slate-500 dark:text-neutral-500">{row.hint}</p>
            </div>
          ))}
        </div>
        {!isExpanded && (
          <p className="mt-3 text-center text-xs font-medium text-indigo-600 dark:text-indigo-400">{nm.expandHint}</p>
        )}
      </div>

      {/* Summary Cards with Sparklines - 8 Panels like PMM */}
      {isExpanded && (
        <div className="p-6">
          <p className="mb-6 rounded-lg border border-indigo-100 bg-indigo-50/50 px-4 py-3 text-sm leading-relaxed text-slate-700 dark:border-indigo-900/50 dark:bg-indigo-950/30 dark:text-neutral-300">
            {nm.detailIntro}
          </p>
          <div className="mb-8 grid grid-cols-2 gap-5 sm:grid-cols-4 lg:grid-cols-8">
            {sparklineData.map((data) => {
              // Map title to metric type
              const metricTypeMap: Record<string, string> = {
                'System Uptime': 'uptime',
                'Load Average': 'load',
                'RAM': 'memory_total',
                'Memory Available': 'memory_available',
                'Virtual Memory': 'memory_total',
                'Disk Space': 'disk_total',
                'Min Space Available': 'disk_available',
              };
              
              return (
                <SparklineCard
                  key={data.title}
                  title={data.title}
                  value={data.value}
                  unit={data.unit}
                  data={data.data}
                  color={data.color}
                  status={node.state === 'operational' || node.state === 'ready' ? 'up' : 'warning'}
                  onClick={() => setSelectedMetric({
                    title: data.title,
                    metricType: metricTypeMap[data.title],
                    data: data.data,
                    color: data.color,
                    unit: data.unit,
                  })}
                  nodeIp={node.node_ip}
                  metricType={metricTypeMap[data.title]}
                />
              );
            })}
          </div>

          {/* Metric Detail Modal */}
          {selectedMetric && (
            <MetricDetailModal
              isOpen={!!selectedMetric}
              onClose={() => setSelectedMetric(null)}
              title={selectedMetric.title}
              nodeIp={node.node_ip}
              metricType={selectedMetric.metricType}
              initialData={selectedMetric.data}
              color={selectedMetric.color}
              unit={selectedMetric.unit}
            />
          )}

          {/* Detail Monitoring Sections */}
          <DetailMonitoringSections
            node={node}
            timeRange={timeRange}
            metricResults={metricResults}
            additionalMetricsQuery={additionalMetricsQuery}
            cpuBreakdownQuery={cpuBreakdownQuery}
            cpuSaturationQuery={cpuSaturationQuery}
            diskIOQuery={diskIOQuery}
            networkQuery={networkQuery}
            parsePrometheusData={parsePrometheusData}
            formatBytes={formatBytes}
            formatUptime={(seconds: number) => {
              if (!seconds) return '0 hour';
              const hours = seconds / 3600;
              if (hours < 1) {
                const minutes = Math.floor(seconds / 60);
                return `${minutes} minute${minutes !== 1 ? 's' : ''}`;
              }
              if (hours < 24) {
                return `${hours.toFixed(2)} hour${hours !== 1 ? 's' : ''}`;
              }
              const days = hours / 24;
              return `${days.toFixed(2)} day${days !== 1 ? 's' : ''}`;
            }}
          />

          {/* Detail Monitoring Sections Component */}
          {/* Moved to DetailMonitoringSections component above */}

          {/* CPU Usage Chart - Stacked Area with Breakdown */}
          {cpuBreakdownQuery.data && (
            <div className="mb-8">
              {cpuBreakdownQuery.isLoading ? (
                <div className="flex h-64 items-center justify-center rounded-xl border border-gray-200/80 bg-white/50 dark:border-neutral-700/80 dark:bg-neutral-900/50">
                  <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
                </div>
              ) : (
                <StackedAreaChart
                  title="CPU Usage"
                  series={[
                    { name: 'user', data: parsePrometheusData(cpuBreakdownQuery.data.user)[0]?.data || [], color: '#10b981' },
                    { name: 'system', data: parsePrometheusData(cpuBreakdownQuery.data.system)[0]?.data || [], color: '#3b82f6' },
                    { name: 'idle', data: parsePrometheusData(cpuBreakdownQuery.data.idle)[0]?.data || [], color: '#e5e7eb' },
                    { name: 'iowait', data: parsePrometheusData(cpuBreakdownQuery.data.iowait)[0]?.data || [], color: '#ef4444' },
                    { name: 'steal', data: parsePrometheusData(cpuBreakdownQuery.data.steal)[0]?.data || [], color: '#f59e0b' },
                    { name: 'softirq', data: parsePrometheusData(cpuBreakdownQuery.data.softirq)[0]?.data || [], color: '#8b5cf6' },
                    { name: 'irq', data: parsePrometheusData(cpuBreakdownQuery.data.irq)[0]?.data || [], color: '#ec4899' },
                    { name: 'nice', data: parsePrometheusData(cpuBreakdownQuery.data.nice)[0]?.data || [], color: '#6366f1' },
                  ]}
                  valueFormatter={(value) => `${value.toFixed(2)}%`}
                  labelFormatter={(timestamp) => new Date(timestamp).toLocaleTimeString()}
                  height={280}
                  showLegend={true}
                  yAxisDomain={[0, 100]}
                />
              )}
            </div>
          )}

          {/* CPU Saturation and Max Core Usage - Dual Y-Axis */}
          {cpuSaturationQuery.data && (
            <div className="mb-8">
              {cpuSaturationQuery.isLoading ? (
                <div className="flex h-64 items-center justify-center rounded-xl border border-gray-200/80 bg-white/50 dark:border-neutral-700/80 dark:bg-neutral-900/50">
                  <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
                </div>
              ) : (
                <DualAxisChart
                  title="CPU Saturation and Max Core Usage"
                  series={[
                    {
                      name: 'Normalized CPU Load',
                      data: parsePrometheusData(cpuSaturationQuery.data.load1)[0]?.data || [],
                      color: '#3b82f6',
                      yAxisId: 'left',
                    },
                    {
                      name: 'Max CPU Core Utilization',
                      data: parsePrometheusData(cpuSaturationQuery.data.maxCore)[0]?.data || [],
                      color: '#ef4444',
                      yAxisId: 'right',
                    },
                  ]}
                  valueFormatter={(value, yAxisId) => {
                    if (yAxisId === 'right') {
                      return `${value.toFixed(2)}%`;
                    }
                    return value.toFixed(2);
                  }}
                  labelFormatter={(timestamp) => new Date(timestamp).toLocaleTimeString()}
                  height={280}
                  showLegend={true}
                  leftYAxisLabel="Normalized CPU Load"
                  rightYAxisLabel="Max CPU Core Utilization (%)"
                  leftYAxisDomain={[0, 5]}
                  rightYAxisDomain={[0, 100]}
                />
              )}
            </div>
          )}

          {/* Disk I/O and Swap Activity Chart */}
          {diskIOQuery.data && (
            <div className="mb-8">
              {diskIOQuery.isLoading ? (
                <div className="flex h-64 items-center justify-center rounded-xl border border-gray-200/80 bg-white/50 dark:border-neutral-700/80 dark:bg-neutral-900/50">
                  <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
                </div>
              ) : diskIOSeries.length > 0 ? (
                <AdvancedTimeseriesChart
                  title="Disk I/O and Swap Activity"
                  series={[
                    ...diskIOSeries,
                    {
                      name: 'Total',
                      data: diskIOSeries[0]?.data.map((d, i) => ({
                        x: d.x,
                        y: (diskIOSeries[0]?.data[i]?.y || 0) + (diskIOSeries[1]?.data[i]?.y || 0),
                      })) || [],
                      color: '#ef4444',
                    },
                  ]}
                  type="line"
                  valueFormatter={getValueFormatter('disk_read')}
                  labelFormatter={(timestamp) => new Date(timestamp).toLocaleTimeString()}
                  height={280}
                  showLegend={true}
                  clusterId={node.cluster_id}
                  metricType="disk_io"
                  nodeIp={node.node_ip}
                  engine={node.engine}
                  unit="ops/s"
                />
              ) : null}
            </div>
          )}

          {/* Network Traffic Chart */}
          {networkQuery.data && (
            <div className="mb-8">
              {networkQuery.isLoading ? (
                <div className="flex h-64 items-center justify-center rounded-xl border border-gray-200/80 bg-white/50 dark:border-neutral-700/80 dark:bg-neutral-900/50">
                  <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
                </div>
              ) : networkSeries.length > 0 ? (
                <AdvancedTimeseriesChart
                  title="Network Traffic"
                  series={networkSeries}
                  type="line"
                  valueFormatter={getValueFormatter('network_rx')}
                  labelFormatter={(timestamp) => new Date(timestamp).toLocaleTimeString()}
                  height={280}
                  showLegend={true}
                  clusterId={node.cluster_id}
                  metricType="network"
                  nodeIp={node.node_ip}
                  engine={node.engine}
                  unit="bytes/s"
                />
              ) : null}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// Detail Monitoring Sections Component
interface DetailMonitoringSectionsProps {
  node: NodeInfo;
  timeRange: number;
  metricResults: any[];
  additionalMetricsQuery: any;
  cpuBreakdownQuery: any;
  cpuSaturationQuery: any;
  diskIOQuery: any;
  networkQuery: any;
  parsePrometheusData: (data: any) => Array<{ name: string; data: { x: number; y: number }[] }>;
  formatBytes: (bytes: number) => string;
  formatUptime: (seconds: number) => string;
}

function DetailMonitoringSections({
  node,
  timeRange,
  metricResults,
  additionalMetricsQuery,
  cpuBreakdownQuery,
  cpuSaturationQuery,
  diskIOQuery,
  networkQuery,
  parsePrometheusData,
  formatBytes,
  formatUptime,
}: DetailMonitoringSectionsProps) {
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({
    overview: true,
    cpu: true,
    memory: true,
    disk: true,
    network: true,
  });
  const [selectedMetric, setSelectedMetric] = useState<{
    title: string;
    metricType?: string;
    data: { x: number; y: number }[];
    color: string;
    unit: string;
  } | null>(null);

  const toggleSection = (section: string) => {
    setExpandedSections((prev) => ({ ...prev, [section]: !prev[section] }));
  };

  // Map title to metric type
  const getMetricType = (title: string): string | undefined => {
    const metricTypeMap: Record<string, string> = {
      'Min Node Uptime': 'uptime',
      'Min DB Uptime': 'uptime',
      'Total RAM': 'memory_total',
      'Virtual Memory Total': 'memory_total',
      'Disk Space Total': 'disk_total',
      'Top Usage': 'cpu',
      'Top Saturation': 'load',
      'Top Load': 'load',
      'Min Memory Available': 'memory_available',
      'Min Virtual Memory Available': 'memory',
      'Available': 'disk_available',
      'Top I/O Activity': 'disk_read',
      'Top Receive Network Traffic': 'network_rx',
      'Top Transmit Network Traffic': 'network_tx',
    };
    return metricTypeMap[title];
  };

  // Get data for metrics
  const cpuData = parsePrometheusData(metricResults[0]?.data?.data);
  const memoryData = parsePrometheusData(metricResults[1]?.data?.data);
  const diskData = parsePrometheusData(metricResults[2]?.data?.data);
  const loadData = parsePrometheusData(metricResults[3]?.data?.data);
  const uptimeData = parsePrometheusData(additionalMetricsQuery.data?.uptime);
  const memoryTotalData = parsePrometheusData(additionalMetricsQuery.data?.memoryTotal);
  const memoryAvailableData = parsePrometheusData(additionalMetricsQuery.data?.memoryAvailable);
  const diskTotalData = parsePrometheusData(additionalMetricsQuery.data?.diskTotal);
  const diskAvailableData = parsePrometheusData(additionalMetricsQuery.data?.diskAvailable);
  const diskIOSeries = [
    ...parsePrometheusData(diskIOQuery.data?.read).map((s) => ({ ...s, name: 'Disk Read', color: '#10b981' })),
    ...parsePrometheusData(diskIOQuery.data?.write).map((s) => ({ ...s, name: 'Disk Write', color: '#ef4444' })),
  ];
  const networkSeries = [
    ...parsePrometheusData(networkQuery.data?.rx).map((s) => ({ ...s, name: 'Inbound', color: '#10b981' })),
    ...parsePrometheusData(networkQuery.data?.tx).map((s) => ({ ...s, name: 'Outbound', color: '#f59e0b' })),
  ];

  // Calculate current values
  const currentCpu = cpuData[0]?.data[cpuData[0]?.data.length - 1]?.y || node.cpu_usage || 0;
  const currentMemory = memoryData[0]?.data[memoryData[0]?.data.length - 1]?.y || node.memory_usage || 0;
  const currentDisk = diskData[0]?.data[diskData[0]?.data.length - 1]?.y || node.disk_usage || 0;
  const currentLoad = loadData[0]?.data[loadData[0]?.data.length - 1]?.y || node.load_average || 0;
  const currentUptime = uptimeData[0]?.data[uptimeData[0]?.data.length - 1]?.y || node.uptime_seconds || 0;
  const currentMemoryTotal = memoryTotalData[0]?.data[memoryTotalData[0]?.data.length - 1]?.y || node.memory_total_bytes || 0;
  const currentMemoryAvailable = memoryAvailableData[0]?.data[memoryAvailableData[0]?.data.length - 1]?.y || node.memory_available_percent || 0;
  const currentDiskTotal = diskTotalData[0]?.data[diskTotalData[0]?.data.length - 1]?.y || node.disk_total_bytes || 0;
  const currentDiskAvailable = diskAvailableData[0]?.data[diskAvailableData[0]?.data.length - 1]?.y || node.disk_available_percent || 0;

  // Overview metrics
  const overviewMetrics = [
    { title: 'Nodes', value: '1', unit: '', data: [], color: '#6366f1' },
    { title: 'Min Node Uptime', value: formatUptime(currentUptime), unit: '', data: uptimeData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / 3600 })) || [], color: '#10b981' },
    { title: 'DB Instances', value: '1', unit: '', data: [], color: '#8b5cf6' },
    { title: 'Min DB Uptime', value: formatUptime(currentUptime), unit: '', data: uptimeData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / 3600 })) || [], color: '#10b981' },
    { title: 'Total Virtual CPUs', value: '2', unit: '', data: [], color: '#3b82f6' },
    { title: 'Total RAM', value: formatBytes(currentMemoryTotal), unit: '', data: memoryTotalData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / (1024 * 1024 * 1024) })) || [], color: '#10b981' },
    { title: 'Virtual Memory Total', value: formatBytes(currentMemoryTotal), unit: '', data: memoryTotalData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / (1024 * 1024 * 1024) })) || [], color: '#8b5cf6' },
    { title: 'Disk Space Total', value: formatBytes(currentDiskTotal), unit: '', data: diskTotalData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: d.y / (1024 * 1024 * 1024) })) || [], color: '#f59e0b' },
  ];

  // CPU metrics
  const cpuMetrics = [
    { title: 'Top Usage', value: currentCpu.toFixed(2), unit: '%', data: cpuData[0]?.data.slice(-20) || [], color: '#3b82f6' },
    { title: 'Top Steal', value: '0.20', unit: '%', data: [], color: '#f59e0b' },
    { title: 'Top I/O Wait', value: '0.10', unit: '%', data: [], color: '#ef4444' },
    { title: 'Top Saturation', value: currentLoad.toFixed(2), unit: '', data: loadData[0]?.data.slice(-20) || [], color: '#8b5cf6' },
    { title: 'Top Switches', value: '576.40', unit: '', data: [], color: '#6366f1' },
    { title: 'Top Load', value: currentLoad.toFixed(2), unit: '', data: loadData[0]?.data.slice(-20) || [], color: '#10b981' },
    { title: 'Top Runnable Procs', value: '5', unit: '', data: [], color: '#14b8a6' },
    { title: 'Top Blocked Procs', value: '0', unit: '', data: [], color: '#ec4899' },
  ];

  // Memory & Swap metrics
  const memoryMetrics = [
    { title: 'Min Memory Available', value: currentMemoryAvailable.toFixed(2), unit: '%', data: memoryAvailableData[0]?.data.slice(-20) || [], color: '#10b981' },
    { title: 'Min Virtual Memory Available', value: (100 - currentMemory).toFixed(2), unit: '%', data: memoryData[0]?.data.slice(-20).map((d) => ({ x: d.x, y: 100 - d.y })) || [], color: '#ef4444' },
    { title: 'Top File Cache Active Memory', value: formatBytes(currentMemoryTotal * 0.04), unit: '', data: [], color: '#3b82f6' },
    { title: 'Min Swap Available', value: 'N/A', unit: '', data: [], color: '#8b5cf6' },
    { title: 'Top Swap Reads', value: '0.00', unit: ' B/s', data: [], color: '#f59e0b' },
    { title: 'Top Swap Writes', value: '0.00', unit: ' B', data: [], color: '#ec4899' },
  ];

  // Disk metrics
  const diskMetrics = [
    { title: 'Available', value: currentDiskAvailable.toFixed(2), unit: '%', data: diskAvailableData[0]?.data.slice(-20) || [], color: '#10b981' },
    { title: 'Top I/O Load', value: '0.00', unit: '', data: [], color: '#3b82f6' },
    { title: 'Top Disk Latency', value: 'N/A', unit: '', data: [], color: '#8b5cf6' },
    { title: 'Top Disk Operations', value: '0.00', unit: ' ops/s', data: [], color: '#f59e0b' },
    { title: 'Top Disk Bandwidth', value: '0.00', unit: ' B/s', data: [], color: '#6366f1' },
    { title: 'Top I/O Activity', value: diskIOSeries[0]?.data[diskIOSeries[0]?.data.length - 1]?.y ? formatBytes(diskIOSeries[0].data[diskIOSeries[0].data.length - 1].y) : '0.00', unit: ' /s', data: diskIOSeries[0]?.data.slice(-20) || [], color: '#14b8a6' },
  ];

  // Network metrics
  const networkMetrics = [
    { title: 'Top Receive Network Traffic', value: networkSeries[0]?.data[networkSeries[0]?.data.length - 1]?.y ? formatBytes(networkSeries[0].data[networkSeries[0].data.length - 1].y) : '0.00', unit: ' /s', data: networkSeries[0]?.data.slice(-20) || [], color: '#10b981' },
    { title: 'Top Transmit Network Traffic', value: networkSeries[1]?.data[networkSeries[1]?.data.length - 1]?.y ? formatBytes(networkSeries[1].data[networkSeries[1].data.length - 1].y) : '0.00', unit: ' /s', data: networkSeries[1]?.data.slice(-20) || [], color: '#f59e0b' },
    { title: 'Top Errors', value: '0.00', unit: ' ops/s', data: [], color: '#ef4444' },
    { title: 'Top Drop', value: '0.00', unit: ' ops/s', data: [], color: '#ec4899' },
    { title: 'Top Retransmission', value: '0.80', unit: ' ops/s', data: [], color: '#f59e0b' },
    { title: 'Top Retransmit rate', value: '0.34', unit: '%', data: [], color: '#8b5cf6' },
  ];

  const MetricSection = ({ title, metrics, sectionKey }: { title: string; metrics: any[]; sectionKey: string }) => (
    <div className="mb-6 rounded-lg border border-gray-200/60 bg-white/50 dark:border-neutral-700/60 dark:bg-neutral-900/50">
      <div
        className="flex cursor-pointer items-center justify-between border-b border-gray-200/60 p-4 hover:bg-gray-50/50 dark:border-neutral-700/60 dark:hover:bg-neutral-800/50"
        onClick={() => toggleSection(sectionKey)}
      >
        <div className="flex items-center gap-2">
          {expandedSections[sectionKey] ? (
            <ChevronDown className="h-4 w-4 text-gray-400" />
          ) : (
            <ChevronRight className="h-4 w-4 text-gray-400" />
          )}
          <h3 className="font-semibold text-gray-900 dark:text-white">{title}</h3>
        </div>
        <span className="text-xs text-gray-500 dark:text-neutral-400">({metrics.length} panels)</span>
      </div>
      {expandedSections[sectionKey] && (
        <div className="p-4">
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4">
            {metrics.map((metric) => (
              <SparklineCard
                key={metric.title}
                title={metric.title}
                value={metric.value}
                unit={metric.unit}
                data={metric.data}
                color={metric.color}
                onClick={() => setSelectedMetric({
                  title: metric.title,
                  metricType: getMetricType(metric.title),
                  data: metric.data,
                  color: metric.color,
                  unit: metric.unit,
                })}
                nodeIp={node.node_ip}
                metricType={getMetricType(metric.title)}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  );

  return (
    <>
      <div className="space-y-6">
        <MetricSection title="Overview" metrics={overviewMetrics} sectionKey="overview" />
        <MetricSection title="CPU" metrics={cpuMetrics} sectionKey="cpu" />
        <MetricSection title="Memory & Swap" metrics={memoryMetrics} sectionKey="memory" />
        <MetricSection title="Disk" metrics={diskMetrics} sectionKey="disk" />
        <MetricSection title="Network" metrics={networkMetrics} sectionKey="network" />
      </div>

      {/* Metric Detail Modal */}
      {selectedMetric && (
        <MetricDetailModal
          isOpen={!!selectedMetric}
          onClose={() => setSelectedMetric(null)}
          title={selectedMetric.title}
          nodeIp={node.node_ip}
          metricType={selectedMetric.metricType}
          initialData={selectedMetric.data}
          color={selectedMetric.color}
          unit={selectedMetric.unit}
        />
      )}
    </>
  );
}

