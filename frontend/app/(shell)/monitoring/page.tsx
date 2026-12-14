"use client";

import { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Database,
  Server,
  RefreshCw,
  AlertTriangle,
  Loader2,
  BarChart3,
  Search,
  CheckCircle2,
  Info,
  Layers,
  Activity,
} from 'lucide-react';
import { api } from '@/lib/api';
import { AdvancedTimeseriesChart } from '@/components/charts/AdvancedTimeseriesChart';
import { SparklineCard } from '@/components/charts/SparklineCard';
import { NodeMonitoringSection } from '@/components/monitoring/NodeMonitoringSection';
import { ServiceMonitoringSection } from '@/components/monitoring/ServiceMonitoringSection';
import { MonitoringQanSection } from '@/components/monitoring/MonitoringQanSection';
import { getMessages } from '@/lib/i18n/messages';
import { getActiveOrganizationId } from '@/lib/tenancy';
import clsx from 'clsx';

interface MonitoringOverview {
  summary: {
    total_clusters: number;
    total_nodes: number;
    active_clusters: number;
    total_cpu_usage: number;
    total_memory_usage: number;
    total_disk_usage: number;
    total_connections: number;
  };
  timestamp: string;
  error?: string;
}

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
}

interface ServiceInfo {
  service_id: string;
  service_name: string;
  service_type: string;
  node_ip: string;
  port: number;
  status: string;
  role?: string;
  cluster_id: string;
  cluster_name: string;
  engine: string;
}

interface TimeSeriesData {
  metric_type: string;
  data: {
    status: string;
    data: {
      resultType: string;
      result: Array<{
        metric: Record<string, string>;
        values: Array<[number, string]>;
      }>;
    };
  } | null;
  error?: string;
  start?: string;
  end?: string;
}

type ViewMode = 'overview' | 'nodes' | 'services' | 'qan';

function parsePrometheusData(data: TimeSeriesData | null | undefined): Array<{ name: string; data: { x: number; y: number }[] }> {
  if (!data?.data?.data?.result) {
    return [];
  }

  const result = data.data.data.result;
  if (result.length === 0) {
    return [];
  }

  // Extract series from Prometheus result
  return result.map((series) => {
    const seriesName = series.metric.instance || series.metric.job || 'default';
    const datapoints = series.values.map(([timestamp, value]) => ({
      x: Number(timestamp) * 1000, // Convert to milliseconds
      y: parseFloat(value) || 0,
    }));

    return {
      name: seriesName,
      data: datapoints.sort((a, b) => a.x - b.x),
    };
  });
}

export default function MonitoringPage() {
  const messages = getMessages();
  const m = messages.monitoring;
  const [viewMode, setViewMode] = useState<ViewMode>('overview');
  const [timeRange, setTimeRange] = useState(1); // hours
  const [nodeSearchTerm, setNodeSearchTerm] = useState('');
  const [serviceSearchTerm, setServiceSearchTerm] = useState('');
  const [expandAllNodes, setExpandAllNodes] = useState(false);
  const [expandAllServices, setExpandAllServices] = useState(false);

  const activeOrgId = typeof window !== 'undefined' ? getActiveOrganizationId() : null;

  // Fetch monitoring overview
  const { data: overview, isLoading: isLoadingOverview, error: overviewError, refetch: refetchOverview } = useQuery<MonitoringOverview>({
    queryKey: ['monitoring-overview', activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/overview');
      return response.data;
    },
    refetchInterval: 30000,
    retry: false, // Don't retry if Prometheus is unavailable
  });

  // Fetch nodes
  const { data: nodesData, isLoading: isLoadingNodes, refetch: refetchNodes } = useQuery<{ nodes: NodeInfo[]; total: number }>({
    queryKey: ['monitoring-nodes', activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/nodes');
      return response.data;
    },
    refetchInterval: 30000,
  });

  // Fetch services
  const { data: servicesData, isLoading: isLoadingServices, refetch: refetchServices } = useQuery<{ services: ServiceInfo[]; total: number }>({
    queryKey: ['monitoring-services', activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/services');
      return response.data;
    },
    refetchInterval: 30000,
  });

  // Fetch time series for overview sparklines
  const tsStep = timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : '15m';

  const cpuTimeseries = useQuery({
    queryKey: ['overview-cpu', timeRange, activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/timeseries', {
        params: { metric_type: 'cpu', hours: timeRange, step: tsStep },
      });
      return response.data;
    },
    refetchInterval: 30000,
    retry: false,
  });

  const memoryTimeseries = useQuery({
    queryKey: ['overview-memory', timeRange, activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/timeseries', {
        params: { metric_type: 'memory', hours: timeRange, step: tsStep },
      });
      return response.data;
    },
    refetchInterval: 30000,
    retry: false,
  });

  const connectionsTimeseries = useQuery({
    queryKey: ['overview-connections', timeRange, activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/timeseries', {
        params: { metric_type: 'connections', hours: timeRange, step: tsStep },
      });
      return response.data;
    },
    refetchInterval: 30000,
    retry: false,
  });

  const diskTimeseries = useQuery({
    queryKey: ['overview-disk', timeRange, activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/timeseries', {
        params: { metric_type: 'disk', hours: timeRange, step: tsStep },
      });
      return response.data;
    },
    refetchInterval: 30000,
    retry: false,
  });

  const tpsTimeseries = useQuery({
    queryKey: ['overview-tps', timeRange, activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/monitoring/timeseries', {
        params: { metric_type: 'tps', hours: timeRange, step: tsStep },
      });
      return response.data;
    },
    refetchInterval: 30000,
    retry: false,
  });

  // Parse time series data for sparklines
  const parseSparklineData = (data: any): { x: number; y: number }[] => {
    if (!data?.data?.data?.result || data.data.data.result.length === 0) {
      return [];
    }
    const series = data.data.data.result[0];
    return series.values.map(([timestamp, value]: [number, string]) => ({
      x: Number(timestamp) * 1000,
      y: parseFloat(value) || 0,
    }));
  };

  // Filter nodes
  const filteredNodes = useMemo(() => {
    if (!nodesData?.nodes) return [];
    if (!nodeSearchTerm) return nodesData.nodes;
    const term = nodeSearchTerm.toLowerCase();
    return nodesData.nodes.filter(
      (node) =>
        node.node_ip.toLowerCase().includes(term) ||
        node.hostname.toLowerCase().includes(term) ||
        node.cluster_name.toLowerCase().includes(term) ||
        node.role.toLowerCase().includes(term)
    );
  }, [nodesData, nodeSearchTerm]);

  // Filter services
  const filteredServices = useMemo(() => {
    if (!servicesData?.services) return [];
    if (!serviceSearchTerm) return servicesData.services;
    const term = serviceSearchTerm.toLowerCase();
    return servicesData.services.filter(
      (service) =>
        service.service_name.toLowerCase().includes(term) ||
        service.node_ip.toLowerCase().includes(term) ||
        service.cluster_name.toLowerCase().includes(term) ||
        service.service_type.toLowerCase().includes(term)
    );
  }, [servicesData, serviceSearchTerm]);

  const isLoading = isLoadingOverview || isLoadingNodes || isLoadingServices;

  const executiveBrief = useMemo(() => {
    const s = overview?.summary;
    if (!s) return null;
    const cpu = s.total_cpu_usage ?? 0;
    const mem = s.total_memory_usage ?? 0;
    const disk = s.total_disk_usage ?? 0;
    let tone: 'good' | 'warn' | 'crit' = 'good';
    let title = m.execGoodTitle;
    let detail = m.execGoodDetail;
    if (disk >= 90 || cpu >= 90 || mem >= 90) {
      tone = 'crit';
      title = m.execCritTitle;
      detail = m.execCritDetail;
    } else if (disk >= 80 || cpu >= 80 || mem >= 80) {
      tone = 'warn';
      title = m.execWarnTitle;
      detail = m.execWarnDetail;
    }
   
    return { tone, title, detail, cpu, mem, disk };
  }, [overview, m]);

  return (
    <div className="space-y-6 pb-10">
      {/* Header */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-gray-900 dark:text-white">{m.pageTitle}</h1>
          <p className="mt-2 max-w-3xl text-sm leading-relaxed text-gray-600 dark:text-neutral-400">
            {m.pageSubtitle}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <select
            value={timeRange}
            onChange={(e) => setTimeRange(Number(e.target.value))}
            className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            aria-label={m.chartTimeAria}
          >
            {messages.timeRanges.map((range) => (
              <option key={range.value} value={range.value}>
                {range.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => {
              refetchOverview();
              refetchNodes();
              refetchServices();
              cpuTimeseries.refetch();
              memoryTimeseries.refetch();
              connectionsTimeseries.refetch();
              diskTimeseries.refetch();
              tpsTimeseries.refetch();
            }}
            className="flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            {m.refresh}
          </button>
        </div>
      </div>

      {/* Panduan tab */}
      <div className="flex gap-3 rounded-xl border border-blue-100 bg-blue-50/70 p-4 dark:border-blue-900/40 dark:bg-blue-950/25">
        <Info className="mt-0.5 h-5 w-5 shrink-0 text-blue-600 dark:text-blue-400" />
        <div className="text-sm text-blue-900 dark:text-blue-100/90">
          <p className="font-semibold">{m.guideTitle}</p>
          <ul className="mt-2 list-inside list-disc space-y-1 text-blue-800/90 dark:text-blue-200/80">
            <li>{m.guideOverview}</li>
            <li>{m.guideNodes}</li>
            <li>{m.guideServices}</li>
            <li>{m.guideQan}</li>
          </ul>
        </div>
      </div>

      {/* View Mode Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-800">
        <nav className="-mb-px flex flex-wrap gap-4 sm:space-x-8 sm:gap-0">
          {[
            { id: 'overview' as const, label: m.tabOverview, icon: BarChart3 },
            { id: 'nodes' as const, label: m.tabNodes, icon: Server },
            { id: 'services' as const, label: m.tabServices, icon: Database },
            { id: 'qan' as const, label: m.tabQan, icon: Activity },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setViewMode(tab.id as ViewMode)}
              className={clsx(
                'flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium transition',
                viewMode === tab.id
                  ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
                  : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:border-neutral-700 dark:hover:text-neutral-300'
              )}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {/* Overview Tab */}
      {viewMode === 'overview' && (
        <>
          {(() => {
            const promErrors = [
              overview?.error,
              overviewError instanceof Error ? overviewError.message : null,
              cpuTimeseries.data?.error,
              memoryTimeseries.data?.error,
              connectionsTimeseries.data?.error,
              diskTimeseries.data?.error,
              tpsTimeseries.data?.error,
            ].filter((value): value is string => typeof value === 'string' && value.trim().length > 0 && value !== 'null');
            if (promErrors.length === 0) return null;
            return (
            <div className="rounded-lg border border-amber-400 bg-amber-50 p-4 dark:border-amber-600 dark:bg-amber-950/30">
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600 dark:text-amber-500" />
                <div className="flex-1">
                  <h3 className="mb-1 text-sm font-semibold text-amber-900 dark:text-amber-200">
                    {m.promErrorTitle}
                  </h3>
                  <p className="text-sm text-amber-800 dark:text-amber-300">
                    {promErrors[0] || m.promErrorFallback}
                  </p>
                  <p className="mt-2 text-xs text-amber-700/90 dark:text-amber-400">{m.promErrorHint}</p>
                </div>
              </div>
            </div>
            );
          })()}

          {executiveBrief && (
            <div
              className={clsx(
                'rounded-xl border p-5 shadow-sm',
                executiveBrief.tone === 'good' &&
                  'border-emerald-200 bg-emerald-50/80 dark:border-emerald-800 dark:bg-emerald-950/30',
                executiveBrief.tone === 'warn' &&
                  'border-amber-200 bg-amber-50/80 dark:border-amber-800 dark:bg-amber-950/25',
                executiveBrief.tone === 'crit' &&
                  'border-red-200 bg-red-50/80 dark:border-red-900 dark:bg-red-950/30'
              )}
            >
              <div className="flex flex-wrap items-start gap-3">
                {executiveBrief.tone === 'good' ? (
                  <CheckCircle2 className="h-8 w-8 shrink-0 text-emerald-600 dark:text-emerald-400" />
                ) : (
                  <AlertTriangle className="h-8 w-8 shrink-0 text-amber-600 dark:text-red-400" />
                )}
                <div>
                  <h2 className="text-lg font-semibold text-gray-900 dark:text-white">{executiveBrief.title}</h2>
                  <p className="mt-1 max-w-4xl text-sm leading-relaxed text-gray-700 dark:text-neutral-300">
                    {executiveBrief.detail}
                  </p>
                  <div className="mt-4 flex flex-wrap gap-4 text-xs text-gray-600 dark:text-neutral-400">
                    <span>
                      {m.execClusters}:{' '}
                      <strong className="text-gray-900 dark:text-white">{overview?.summary.total_clusters ?? 0}</strong>
                    </span>
                    <span>
                      {m.execNodes}: <strong className="text-gray-900 dark:text-white">{overview?.summary.total_nodes ?? 0}</strong>
                    </span>
                    <span>
                      {m.execReady}:{' '}
                      <strong className="text-gray-900 dark:text-white">{overview?.summary.active_clusters ?? 0}</strong>{' '}
                      {m.execReadySuffix}
                    </span>
                  </div>
                </div>
              </div>
            </div>
          )}

          {isLoadingOverview ? (
            <div className="flex h-32 items-center justify-center">
              <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
            </div>
          ) : overview ? (
            <>
              <div>
                <h3 className="mb-2 flex items-center gap-2 text-base font-semibold text-gray-900 dark:text-white">
                  <Layers className="h-5 w-5 text-indigo-500" />
                  {m.kpisTitle}
                </h3>
                <p className="mb-4 max-w-4xl text-sm text-gray-600 dark:text-neutral-400">{m.kpisIntro}</p>
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                  <SparklineCard
                    title={m.cardClusters}
                    value={overview.summary.total_clusters}
                    unit=""
                    data={[]}
                    color="#3b82f6"
                    status="up"
                  />
                  <SparklineCard
                    title={m.cardCpu}
                    value={overview.summary.total_cpu_usage}
                    unit="%"
                    data={parseSparklineData(cpuTimeseries.data)}
                    color="#8b5cf6"
                    status={overview.summary.total_cpu_usage > 80 ? 'warning' : 'up'}
                  />
                  <SparklineCard
                    title={m.cardMemory}
                    value={overview.summary.total_memory_usage}
                    unit="%"
                    data={parseSparklineData(memoryTimeseries.data)}
                    color="#f59e0b"
                    status={overview.summary.total_memory_usage > 80 ? 'warning' : 'up'}
                  />
                  <SparklineCard
                    title={m.cardDisk}
                    value={overview.summary.total_disk_usage}
                    unit="%"
                    data={parseSparklineData(diskTimeseries.data)}
                    color="#ea580c"
                    status={overview.summary.total_disk_usage > 85 ? 'warning' : 'up'}
                  />
                  <SparklineCard
                    title={m.cardConnections}
                    value={overview.summary.total_connections}
                    unit=""
                    data={parseSparklineData(connectionsTimeseries.data)}
                    color="#10b981"
                    status="up"
                  />
                  <SparklineCard
                    title={m.cardTps}
                    value={(() => {
                      const pts = parseSparklineData(tpsTimeseries.data);
                      if (!pts.length) return '—';
                      const y = pts[pts.length - 1].y;
                      return Number.isFinite(y) ? y.toFixed(1) : '—';
                    })()}
                    unit={` ${m.cardTpsUnit}`}
                    data={parseSparklineData(tpsTimeseries.data)}
                    color="#06b6d4"
                    status="up"
                  />
                </div>
              </div>

              <div className="mt-10">
                <h3 className="mb-2 text-base font-semibold text-gray-900 dark:text-white">{m.chartsTitle}</h3>
                <p className="mb-6 max-w-4xl text-sm text-gray-600 dark:text-neutral-400">{m.chartsIntro}</p>
                <div className="space-y-10">
                  {[
                    {
                      ...m.chartBlocks[0],
                      data: cpuTimeseries.data,
                      fmt: (v: number) => `${v.toFixed(1)}%`,
                      color: '#6366f1',
                    },
                    {
                      ...m.chartBlocks[1],
                      data: memoryTimeseries.data,
                      fmt: (v: number) => `${v.toFixed(1)}%`,
                      color: '#8b5cf6',
                    },
                    {
                      ...m.chartBlocks[2],
                      data: diskTimeseries.data,
                      fmt: (v: number) => `${v.toFixed(1)}%`,
                      color: '#f59e0b',
                    },
                    {
                      ...m.chartBlocks[3],
                      data: connectionsTimeseries.data,
                      fmt: (v: number) => `${Math.round(v)}`,
                      color: '#10b981',
                    },
                    {
                      ...m.chartBlocks[4],
                      data: tpsTimeseries.data,
                      fmt: (v: number) => `${v.toFixed(2)}/s`,
                      color: '#06b6d4',
                    },
                  ].map((block) => {
                    const series = parsePrometheusData(block.data);
                    const err = (block.data as TimeSeriesData | undefined)?.error;
                    return (
                      <div key={block.title} className="rounded-xl border border-gray-200 bg-white p-2 shadow-sm dark:border-neutral-800 dark:bg-neutral-900/80">
                        <p className="mb-2 px-4 pt-3 text-xs leading-relaxed text-gray-600 dark:text-neutral-400">{block.help}</p>
                        {err ? (
                          <p className="px-4 pb-4 text-sm text-amber-700 dark:text-amber-400">{err}</p>
                        ) : series.length > 0 ? (
                          <AdvancedTimeseriesChart
                            title={block.title}
                            series={series.map((s) => ({
                              ...s,
                              color: block.color,
                              name: series.length > 1 ? s.name : m.chartAllTargets,
                            }))}
                            type="area"
                            height={280}
                            valueFormatter={block.fmt}
                            labelFormatter={(ts) => new Date(ts).toLocaleString()}
                            showLegend={series.length > 1}
                            showGrid
                          />
                        ) : (
                          <p className="px-4 pb-4 text-sm text-gray-500 dark:text-neutral-500">{m.chartNoData}</p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            </>
          ) : null}
        </>
      )}

      {/* Nodes Tab */}
      {viewMode === 'nodes' && (
        <div className="space-y-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-xl font-semibold text-gray-900 dark:text-white">{m.nodesTitle}</h2>
              <p className="mt-1 max-w-2xl text-sm text-gray-600 dark:text-neutral-400">{m.nodesIntro}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setExpandAllNodes((v) => !v)}
                className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
              >
                {expandAllNodes ? m.expandAllClose : m.expandAllOpen}
              </button>
              <div className="relative">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
                <input
                  type="search"
                  placeholder={m.nodesSearchPlaceholder}
                  value={nodeSearchTerm}
                  onChange={(e) => setNodeSearchTerm(e.target.value)}
                  className="w-64 rounded-lg border border-gray-300 bg-white pl-10 pr-4 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                />
              </div>
            </div>
          </div>

          {isLoadingNodes ? (
            <div className="flex h-64 items-center justify-center">
              <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
            </div>
          ) : filteredNodes.length === 0 ? (
            <div className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-400">
              {m.nodesEmpty}
            </div>
          ) : (
            <div className="space-y-4">
              {filteredNodes.map((node, idx) => (
                <NodeMonitoringSection
                  key={node.node_id}
                  node={node}
                  timeRange={timeRange}
                  initiallyExpanded={idx === 0}
                  expandAll={expandAllNodes}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* Services Tab */}
      {viewMode === 'services' && (
        <div className="space-y-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-xl font-semibold text-gray-900 dark:text-white">{m.servicesTitle}</h2>
              <p className="mt-1 max-w-2xl text-sm text-gray-600 dark:text-neutral-400">{m.servicesIntro}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setExpandAllServices((v) => !v)}
                className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
              >
                {expandAllServices ? m.expandAllClose : m.expandAllOpen}
              </button>
              <div className="relative">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
                <input
                  type="search"
                  placeholder={m.servicesSearchPlaceholder}
                  value={serviceSearchTerm}
                  onChange={(e) => setServiceSearchTerm(e.target.value)}
                  className="w-64 rounded-lg border border-gray-300 bg-white pl-10 pr-4 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                />
              </div>
            </div>
          </div>

          {isLoadingServices ? (
            <div className="flex h-64 items-center justify-center">
              <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
            </div>
          ) : filteredServices.length === 0 ? (
            <div className="rounded-xl border border-gray-200 bg-white p-8 text-center text-sm text-gray-500 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-400">
              {m.servicesEmpty}
            </div>
          ) : (
            <div className="space-y-4">
              {filteredServices.map((service, idx) => (
                <ServiceMonitoringSection
                  key={service.service_id}
                  service={service}
                  timeRange={timeRange}
                  initiallyExpanded={idx === 0}
                  expandAll={expandAllServices}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* QAN Tab */}
      {viewMode === 'qan' && <MonitoringQanSection />}
    </div>
  );
}
