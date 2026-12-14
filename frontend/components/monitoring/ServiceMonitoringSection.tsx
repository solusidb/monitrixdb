"use client";

import { useState, useCallback, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Database, CheckCircle2, XCircle, AlertTriangle, ChevronDown, ChevronUp, Loader2, ChevronRight } from 'lucide-react';
import { api } from '@/lib/api';
import { AdvancedTimeseriesChart } from '@/components/charts/AdvancedTimeseriesChart';
import { SparklineCard } from '@/components/charts/SparklineCard';
import { MetricDetailModal } from './MetricDetailModal';
import { getMessages } from '@/lib/i18n/messages';
import clsx from 'clsx';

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

interface ServiceMonitoringSectionProps {
  service: ServiceInfo;
  timeRange: number;
  initiallyExpanded?: boolean;
  expandAll?: boolean;
}

const POSTGRESQL_METRICS = [
  { id: 'connections', label: 'Connections', color: '#3b82f6' },
  { id: 'tps', label: 'Transactions/sec', color: '#10b981' },
  { id: 'cache_hit_ratio', label: 'Cache Hit Ratio', color: '#8b5cf6' },
  { id: 'replication_lag', label: 'Replication Lag', color: '#ef4444' },
];

const REDIS_METRICS = [
  { id: 'commands', label: 'Commands/sec', color: '#3b82f6' },
  { id: 'keys', label: 'Total Keys', color: '#8b5cf6' },
  { id: 'memory', label: 'Memory Usage', color: '#f59e0b' },
  { id: 'clients', label: 'Connected Clients', color: '#6366f1' },
];

const PATRONI_METRICS = [
  { id: 'patroni_leader', label: 'Is Leader', color: '#3b82f6' },
  { id: 'patroni_lag', label: 'Replication Lag', color: '#ef4444' },
  { id: 'patroni_timeline', label: 'Timeline', color: '#8b5cf6' },
  { id: 'patroni_xlog_location', label: 'XLog Location', color: '#10b981' },
];

const PGBOUNCER_METRICS = [
  { id: 'pgbouncer_pools_cl_active', label: 'Active Connections', color: '#3b82f6' },
  { id: 'pgbouncer_pools_cl_waiting', label: 'Waiting Connections', color: '#f59e0b' },
  { id: 'pgbouncer_pools_sv_active', label: 'Server Active', color: '#10b981' },
  { id: 'pgbouncer_pools_sv_idle', label: 'Server Idle', color: '#8b5cf6' },
  { id: 'pgbouncer_stats_total_requests', label: 'Total Requests', color: '#6366f1' },
  { id: 'pgbouncer_stats_total_query_time', label: 'Total Query Time', color: '#ef4444' },
];

const CLICKHOUSE_METRICS = [
  { id: 'connections', label: 'TCP connections', color: '#3b82f6' },
  { id: 'queries', label: 'Queries/sec', color: '#10b981' },
  { id: 'memory_tracking', label: 'Memory', color: '#f59e0b' },
  { id: 'replication_lag', label: 'Replica delay', color: '#ef4444' },
];

const HAPROXY_METRICS = [
  { id: 'haproxy_backend_servers_up', label: 'Backend Servers Up', color: '#10b981' },
  { id: 'haproxy_backend_servers_down', label: 'Backend Servers Down', color: '#ef4444' },
  { id: 'haproxy_backend_current_sessions', label: 'Current Sessions', color: '#3b82f6' },
  { id: 'haproxy_backend_bytes_in', label: 'Bytes In', color: '#8b5cf6' },
  { id: 'haproxy_backend_bytes_out', label: 'Bytes Out', color: '#f59e0b' },
  { id: 'haproxy_backend_requests_total', label: 'Total Requests', color: '#6366f1' },
];

const ETCD_METRICS = [
  { id: 'etcd_has_leader', label: 'Has Leader', color: '#10b981' },
  { id: 'etcd_leader_changes', label: 'Leader Changes/s', color: '#f59e0b' },
  { id: 'etcd_proposals_failed', label: 'Failed Proposals/s', color: '#ef4444' },
  { id: 'etcd_db_size', label: 'DB Size', color: '#8b5cf6' },
];

const MYSQL_METRICS = [
  { id: 'connections', label: 'Connections %', color: '#3b82f6' },
  { id: 'qps', label: 'Questions/sec', color: '#10b981' },
  { id: 'cache_hit_ratio', label: 'InnoDB Buffer Hit %', color: '#8b5cf6' },
  { id: 'replication_lag', label: 'Replication Lag', color: '#ef4444' },
  { id: 'threads_running', label: 'Threads Running', color: '#f59e0b' },
  { id: 'mysql_up', label: 'MySQL Up', color: '#6366f1' },
];

const PROXYSQL_METRICS = [
  { id: 'proxysql_client_connections', label: 'Client Connections', color: '#3b82f6' },
  { id: 'proxysql_questions', label: 'Queries/sec', color: '#10b981' },
  { id: 'proxysql_pool_used', label: 'Pool Used', color: '#f59e0b' },
  { id: 'proxysql_pool_free', label: 'Pool Free', color: '#8b5cf6' },
  { id: 'proxysql_backend_latency', label: 'Backend Latency (µs)', color: '#ef4444' },
  { id: 'proxysql_up', label: 'ProxySQL Up', color: '#6366f1' },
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

export function ServiceMonitoringSection({
  service,
  timeRange,
  initiallyExpanded = false,
  expandAll = false,
}: ServiceMonitoringSectionProps) {
  const messages = getMessages();
  const sm = messages.serviceMonitoring;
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
  const engineLower = (service.engine || '').toLowerCase();
  const serviceNameLower = (service.service_name || '').toLowerCase();
  const serviceTypeLower = (service.service_type || '').toLowerCase();
  
  const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
  const isPostgres = serviceNameLower.includes('postgres');
  const isPatroni = serviceNameLower.includes('patroni') || serviceTypeLower === 'patroni';
  const isPgBouncer = serviceNameLower.includes('pgbouncer') || serviceTypeLower === 'pgbouncer';
  const isHAProxy = serviceNameLower.includes('haproxy') || serviceNameLower.includes('load_balancer') || serviceTypeLower === 'haproxy' || serviceTypeLower === 'load_balancer';
  const isEtcd = serviceNameLower.includes('etcd') || serviceTypeLower === 'etcd';
  const isClickhouse = engineLower.includes('clickhouse') || serviceNameLower.includes('clickhouse');
  const isProxySQL =
    serviceNameLower.includes('proxysql') ||
    serviceTypeLower === 'proxysql' ||
    (serviceTypeLower === 'pooler' && serviceNameLower.includes('proxy'));
  const isMySQL =
    !isProxySQL &&
    (serviceNameLower.includes('mysql') ||
      serviceNameLower.includes('mariadb') ||
      serviceNameLower.includes('mysqld') ||
      (['mysql', 'mariadb', 'percona'].includes(engineLower) &&
        (serviceTypeLower === 'database' ||
          serviceNameLower === 'mysql' ||
          serviceNameLower === 'mysqld')));
  
  const metrics = isClickhouse
    ? CLICKHOUSE_METRICS
    : isRedis 
    ? REDIS_METRICS 
    : isPostgres 
      ? POSTGRESQL_METRICS 
      : isPatroni 
        ? PATRONI_METRICS 
        : isPgBouncer 
          ? PGBOUNCER_METRICS 
          : isHAProxy 
            ? HAPROXY_METRICS 
            : isEtcd
              ? ETCD_METRICS
              : isProxySQL
                ? PROXYSQL_METRICS
                : isMySQL
                  ? MYSQL_METRICS
                  : [];

  // Fetch time series for each metric
  const metricQueries = metrics.map((metric) => ({
    queryKey: ['service-metric', service.service_id, metric.id, timeRange],
    queryFn: async () => {
      try {
        const response = await api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: {
            metric_type: metric.id,
            hours: timeRange,
            step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h',
          },
        });
        return { metric: metric.id, data: response.data as any };
      } catch (error: any) {
        // Return error in data so it can be displayed in UI
        return { 
          metric: metric.id, 
          data: { 
            error: error?.response?.data?.error || error?.message || 'Failed to fetch metrics',
            data: null
          } as any
        };
      }
    },
    enabled: Boolean(isExpanded),
  }));

  const metricResults = metricQueries.map((query) => useQuery(query));

  const getValueFormatter = (metricId: string) => {
    switch (metricId) {
      case 'cache_hit_ratio':
      case 'memory':
        return (value: number) => `${value.toFixed(2)}%`;
      case 'tps':
      case 'commands':
      case 'pgbouncer_stats_total_requests':
      case 'haproxy_backend_requests_total':
        return (value: number) => `${value.toFixed(2)}/s`;
      case 'replication_lag':
      case 'patroni_lag':
        return (value: number) => `${value.toFixed(2)}s`;
      case 'memory_tracking':
        return (value: number) => value >= 1024 * 1024 * 1024
          ? `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`
          : `${(value / (1024 * 1024)).toFixed(1)} MB`;
      case 'patroni_leader':
        return (value: number) => value > 0 ? 'Yes' : 'No';
      case 'patroni_timeline':
      case 'patroni_xlog_location':
        return (value: number) => value.toFixed(0);
      case 'pgbouncer_stats_total_query_time':
        return (value: number) => `${value.toFixed(2)}ms`;
      case 'haproxy_backend_bytes_in':
      case 'haproxy_backend_bytes_out':
        return (value: number) => {
          if (value < 1024) return `${value.toFixed(2)} B/s`;
          if (value < 1024 * 1024) return `${(value / 1024).toFixed(2)} KB/s`;
          if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(2)} MB/s`;
          return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB/s`;
        };
      case 'etcd_has_leader':
        return (value: number) => (value > 0 ? 'Yes' : 'No');
      case 'etcd_leader_changes':
      case 'etcd_proposals_failed':
        return (value: number) => `${value.toFixed(3)}/s`;
      case 'etcd_db_size':
        return (value: number) => {
          if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
          if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
          return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`;
        };
      default:
        return (value: number) => value.toFixed(0);
    }
  };

  // Get latest values for sparklines
  const sparklineData = metricResults.map((result, index) => {
    const series = parsePrometheusData(result.data?.data);
    const latestData = series[0]?.data || [];
    return {
      metric: metrics[index],
      data: latestData.slice(-20), // Last 20 points for sparkline
      latestValue: latestData.length > 0 ? latestData[latestData.length - 1].y : 0,
    };
  });

  return (
    <div className="group relative overflow-hidden rounded-xl border border-gray-200/80 bg-white/98 shadow-sm backdrop-blur-sm transition-all duration-300 hover:shadow-md dark:border-neutral-700/80 dark:bg-neutral-900/98">
      {/* Subtle gradient overlay */}
      <div className="absolute inset-0 bg-gradient-to-br from-blue-50/30 via-transparent to-purple-50/20 opacity-0 transition-opacity duration-300 group-hover:opacity-100 dark:from-blue-950/20 dark:to-purple-950/10" />
      
      {/* Header */}
      <div
        className="relative flex cursor-pointer items-center justify-between border-b border-gray-200/60 bg-gradient-to-r from-gray-50/50 to-transparent p-5 transition-all duration-200 hover:from-gray-100/60 dark:border-neutral-700/60 dark:from-neutral-800/30 dark:hover:from-neutral-800/50"
        onClick={() => setIsExpanded(!isExpanded)}
      >
        <div className="flex items-center gap-4">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500/10 to-purple-500/10 shadow-sm transition-transform duration-200 group-hover:scale-105">
            <Database className="h-5 w-5 text-blue-600 dark:text-blue-400" />
          </div>
          <div>
            <div className="mb-1.5 flex items-center gap-3">
              <h3 className="font-semibold text-gray-900 dark:text-white">
                {service.service_name}
              </h3>
              <span className="text-sm font-medium text-gray-500 dark:text-neutral-400">
                {service.node_ip}:{service.port}
              </span>
              <span
                className={clsx(
                  'rounded-full px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider shadow-sm',
                  service.status === 'running'
                    ? 'bg-emerald-100/80 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-400'
                    : 'bg-rose-100/80 text-rose-700 dark:bg-rose-900/40 dark:text-rose-400'
                )}
              >
                {service.status}
              </span>
            </div>
            <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">
              {service.cluster_name} • {service.engine}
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

      <div className="border-b border-gray-100 bg-blue-50/60 px-5 py-3 dark:border-neutral-800 dark:bg-blue-950/25">
        <p className="text-xs leading-relaxed text-slate-600 dark:text-neutral-400">{sm.banner}</p>
        {!isExpanded && (
          <p className="mt-2 text-center text-xs font-medium text-blue-700 dark:text-blue-400">{sm.expandHint}</p>
        )}
      </div>

      {/* Summary Cards with Sparklines */}
      {isExpanded && (
        <div className="p-6">
          {isPostgres ? (
            <PostgreSQLDetailSections
              service={service}
              timeRange={timeRange}
              metricResults={metricResults}
              parsePrometheusData={parsePrometheusData}
              getValueFormatter={getValueFormatter}
              onMetricClick={setSelectedMetric}
              postgresIntro={sm.postgresIntro}
            />
          ) : (
            <>
              <div className="mb-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
                {sparklineData.map(({ metric, data, latestValue }) => (
                  <SparklineCard
                    key={metric.id}
                    title={metric.label}
                    value={latestValue}
                    unit={
                      metric.id === 'cache_hit_ratio' || metric.id === 'memory' 
                        ? '%' 
                        : metric.id === 'tps' || metric.id === 'commands' || metric.id === 'pgbouncer_stats_total_requests' || metric.id === 'haproxy_backend_requests_total'
                          ? '/s'
                          : metric.id === 'replication_lag' || metric.id === 'patroni_lag'
                            ? 's'
                            : metric.id === 'patroni_leader'
                              ? ''
                              : metric.id === 'pgbouncer_stats_total_query_time'
                                ? 'ms'
                                : metric.id === 'haproxy_backend_bytes_in' || metric.id === 'haproxy_backend_bytes_out'
                                  ? 'B/s'
                                  : metric.id === 'memory_tracking'
                                    ? 'B'
                                  : ''
                    }
                    data={data}
                    color={metric.color}
                    status={service.status === 'running' ? 'up' : 'down'}
                    onClick={() => setSelectedMetric({
                      title: metric.label,
                      metricType: metric.id,
                      data: data,
                      color: metric.color,
                      unit: 
                        metric.id === 'cache_hit_ratio' || metric.id === 'memory' 
                          ? '%' 
                          : metric.id === 'tps' || metric.id === 'commands' || metric.id === 'pgbouncer_stats_total_requests' || metric.id === 'haproxy_backend_requests_total'
                            ? '/s'
                            : metric.id === 'replication_lag' || metric.id === 'patroni_lag'
                              ? 's'
                              : metric.id === 'patroni_leader'
                                ? ''
                                : metric.id === 'pgbouncer_stats_total_query_time'
                                  ? 'ms'
                                  : metric.id === 'haproxy_backend_bytes_in' || metric.id === 'haproxy_backend_bytes_out'
                                    ? 'B/s'
                                    : '',
                    })}
                    nodeIp={service.node_ip}
                    metricType={metric.id}
                  />
                ))}
              </div>

              {/* Detailed Charts */}
              <div className="space-y-6">
                {metricResults.map((result, index) => {
                  const metric = metrics[index];
                  const series = parsePrometheusData(result.data?.data);
                  const error = (result.data as any)?.error;

                  return (
                    <div key={metric.id}>
                      {result.isLoading ? (
                        <div className="flex h-64 items-center justify-center rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
                          <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
                        </div>
                      ) : error ? (
                        <div className="flex h-64 flex-col items-center justify-center rounded-xl border-2 border-dashed border-amber-200 bg-amber-50/50 dark:border-amber-800 dark:bg-amber-900/20">
                          <AlertTriangle className="h-8 w-8 text-amber-500 dark:text-amber-400 mb-2" />
                          <p className="text-sm font-medium text-amber-700 dark:text-amber-300 mb-1">Metrics not available</p>
                          <p className="text-xs text-amber-600 dark:text-amber-400 text-center max-w-md px-4">{error}</p>
                        </div>
                      ) : series.length > 0 ? (
                        <div>
                          {sm.metricHelp[metric.id] && (
                            <p className="mb-2 text-xs leading-relaxed text-slate-500 dark:text-neutral-500">
                              {sm.metricHelp[metric.id]}
                            </p>
                          )}
                          <AdvancedTimeseriesChart
                            title={metric.label}
                            series={series.map((s) => ({
                              ...s,
                              color: metric.color,
                            }))}
                            type="area"
                            valueFormatter={getValueFormatter(metric.id)}
                            labelFormatter={(timestamp) => new Date(timestamp).toLocaleTimeString()}
                            height={220}
                            showLegend={series.length > 1}
                            clusterId={service.cluster_id}
                            metricType={metric.id}
                            nodeIp={service.node_ip}
                            engine={service.engine}
                          />
                        </div>
                      ) : (
                        <div className="flex h-64 items-center justify-center rounded-xl border-2 border-dashed border-gray-200 dark:border-neutral-700">
                          <p className="text-sm text-gray-500 dark:text-neutral-400">No data available</p>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </>
          )}

          {/* Metric Detail Modal */}
          {selectedMetric && (
            <MetricDetailModal
              isOpen={!!selectedMetric}
              onClose={() => setSelectedMetric(null)}
              title={selectedMetric.title}
              serviceId={service.service_id}
              nodeIp={service.node_ip}
              metricType={selectedMetric.metricType}
              initialData={selectedMetric.data}
              color={selectedMetric.color}
              unit={selectedMetric.unit}
            />
          )}
        </div>
      )}
    </div>
  );
}

// PostgreSQL Detail Sections Component
interface PostgreSQLDetailSectionsProps {
  service: ServiceInfo;
  timeRange: number;
  metricResults: any[];
  parsePrometheusData: (data: any) => Array<{ name: string; data: { x: number; y: number }[] }>;
  getValueFormatter: (metricId: string) => (value: number) => string;
  onMetricClick: (metric: { title: string; metricType?: string; data: { x: number; y: number }[]; color: string; unit: string }) => void;
  postgresIntro: string;
}

function PostgreSQLDetailSections({
  service,
  timeRange,
  metricResults,
  parsePrometheusData,
  getValueFormatter,
  onMetricClick,
  postgresIntro,
}: PostgreSQLDetailSectionsProps) {
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({
    overview: true,
    connections: true,
    autovacuum: true,
    tuples: true,
    transactions: true,
  });

  const toggleSection = useCallback((section: string) => {
    setExpandedSections((prev) => {
      const currentState = prev[section] ?? true;
      const newState = { ...prev };
      newState[section] = !currentState;
      return newState;
    });
  }, []);

  // Fetch additional PostgreSQL metrics
  const additionalMetricsQuery = useQuery({
    queryKey: ['postgresql-additional-metrics', service.service_id, timeRange],
    queryFn: async () => {
      const [activeConnectionsRes, idleConnectionsRes, maxConnectionsRes, sharedBuffersRes, autovacuumRes, autovacuumWorkersRes, tuplesFetchedRes, tuplesReturnedRes, tuplesInsertedRes, tuplesUpdatedRes, tuplesDeletedRes, commitsRes, rollbacksRes, transactionDurationRes] = await Promise.all([
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'active_connections', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'idle_connections', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'max_connections', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'shared_buffers', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'autovacuum', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'autovacuum_workers', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'tuples_fetched', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'tuples_returned', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'tuples_inserted', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'tuples_updated', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'tuples_deleted', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'commits', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'rollbacks', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
        api.get(`/clusters/monitoring/services/${service.service_id}/timeseries`, {
          params: { metric_type: 'transaction_duration', hours: timeRange, step: timeRange <= 6 ? '1m' : timeRange <= 24 ? '5m' : timeRange <= 168 ? '15m' : '1h' },
        }).catch(() => ({ data: null })),
      ]);
      return {
        activeConnections: activeConnectionsRes.data,
        idleConnections: idleConnectionsRes.data,
        maxConnections: maxConnectionsRes.data,
        sharedBuffers: sharedBuffersRes.data,
        autovacuum: autovacuumRes.data,
        autovacuumWorkers: autovacuumWorkersRes.data,
        tuplesFetched: tuplesFetchedRes.data,
        tuplesReturned: tuplesReturnedRes.data,
        tuplesInserted: tuplesInsertedRes.data,
        tuplesUpdated: tuplesUpdatedRes.data,
        tuplesDeleted: tuplesDeletedRes.data,
        commits: commitsRes.data,
        rollbacks: rollbacksRes.data,
        transactionDuration: transactionDurationRes.data,
      };
    },
    enabled: true,
  });

  const formatBytes = (bytes: number): string => {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${(bytes / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
  };

  // Get data
  const connectionsData = parsePrometheusData(metricResults[0]?.data?.data);
  const tpsData = parsePrometheusData(metricResults[1]?.data?.data);
  const activeConnectionsData = parsePrometheusData(additionalMetricsQuery.data?.activeConnections);
  const idleConnectionsData = parsePrometheusData(additionalMetricsQuery.data?.idleConnections);
  const maxConnectionsData = parsePrometheusData(additionalMetricsQuery.data?.maxConnections);
  const sharedBuffersData = parsePrometheusData(additionalMetricsQuery.data?.sharedBuffers);
  const autovacuumData = parsePrometheusData(additionalMetricsQuery.data?.autovacuum);
  const autovacuumWorkersData = parsePrometheusData(additionalMetricsQuery.data?.autovacuumWorkers);
  const tuplesFetchedData = parsePrometheusData(additionalMetricsQuery.data?.tuplesFetched);
  const tuplesReturnedData = parsePrometheusData(additionalMetricsQuery.data?.tuplesReturned);
  const tuplesInsertedData = parsePrometheusData(additionalMetricsQuery.data?.tuplesInserted);
  const tuplesUpdatedData = parsePrometheusData(additionalMetricsQuery.data?.tuplesUpdated);
  const tuplesDeletedData = parsePrometheusData(additionalMetricsQuery.data?.tuplesDeleted);
  const commitsData = parsePrometheusData(additionalMetricsQuery.data?.commits);
  const rollbacksData = parsePrometheusData(additionalMetricsQuery.data?.rollbacks);
  const transactionDurationData = parsePrometheusData(additionalMetricsQuery.data?.transactionDuration);

  // Calculate current values
  const currentConnections = connectionsData[0]?.data[connectionsData[0]?.data.length - 1]?.y || 0;
  const currentTPS = tpsData[0]?.data[tpsData[0]?.data.length - 1]?.y || 0;
  const currentActiveConnections = activeConnectionsData[0]?.data[activeConnectionsData[0]?.data.length - 1]?.y || 0;
  const currentIdleConnections = idleConnectionsData[0]?.data[idleConnectionsData[0]?.data.length - 1]?.y || Math.max(0, currentConnections - currentActiveConnections);
  const currentMaxConnections = maxConnectionsData[0]?.data[maxConnectionsData[0]?.data.length - 1]?.y || 100;
  const currentSharedBuffers = sharedBuffersData[0]?.data[sharedBuffersData[0]?.data.length - 1]?.y || 0;
  const currentAutovacuum = autovacuumData[0]?.data[autovacuumData[0]?.data.length - 1]?.y || 100;
  const currentAutovacuumWorkers = autovacuumWorkersData[0]?.data[autovacuumWorkersData[0]?.data.length - 1]?.y || 3;
  const currentTuplesFetched = tuplesFetchedData[0]?.data[tuplesFetchedData[0]?.data.length - 1]?.y || 0;
  const currentTuplesReturned = tuplesReturnedData[0]?.data[tuplesReturnedData[0]?.data.length - 1]?.y || 0;
  const currentTuplesInserted = tuplesInsertedData[0]?.data[tuplesInsertedData[0]?.data.length - 1]?.y || 0;
  const currentTuplesUpdated = tuplesUpdatedData[0]?.data[tuplesUpdatedData[0]?.data.length - 1]?.y || 0;
  const currentTuplesDeleted = tuplesDeletedData[0]?.data[tuplesDeletedData[0]?.data.length - 1]?.y || 0;
  const currentCommits = commitsData[0]?.data[commitsData[0]?.data.length - 1]?.y || 0;
  const currentRollbacks = rollbacksData[0]?.data[rollbacksData[0]?.data.length - 1]?.y || 0;
  const currentTransactionDuration = transactionDurationData[0]?.data[transactionDurationData[0]?.data.length - 1]?.y || 0;

  // Overview metrics
  const overviewMetrics = [
    { title: 'Services', value: '1', unit: '', data: [], color: '#6366f1' },
    { title: 'Max Active Connections', value: Math.max(currentConnections, currentActiveConnections).toFixed(0), unit: '', data: connectionsData[0]?.data.slice(-20) || [], color: '#3b82f6' },
    { title: 'Total Disk-Page Buffers', value: formatBytes(currentSharedBuffers * 8192 || 16 * 1024 * 1024), unit: '', data: [], color: '#8b5cf6' },
    { title: 'Total Memory Size for each connection', value: formatBytes(4 * 1024 * 1024), unit: '', data: [], color: '#10b981' },
    { title: 'Total Shared Buffers', value: formatBytes(currentSharedBuffers * 8192 || 1.28 * 1024 * 1024 * 1024), unit: '', data: [], color: '#f59e0b' },
    { title: 'Services Autovacuum', value: '100', unit: '%', data: [], color: '#10b981' },
  ];

  // Connections Details metrics - Always show even if data is not available
  const connectionsMetrics = [
    { 
      title: 'Max Active Connections', 
      value: Math.max(currentConnections, currentActiveConnections).toFixed(0), 
      unit: '', 
      data: activeConnectionsData[0]?.data?.slice(-20) || connectionsData[0]?.data?.slice(-20) || [], 
      color: '#3b82f6' 
    },
    { 
      title: 'Total Connections', 
      value: currentConnections > 0 ? currentConnections.toFixed(0) : '0', 
      unit: '', 
      data: connectionsData[0]?.data?.slice(-20) || [], 
      color: '#10b981' 
    },
    { 
      title: 'Idle Connections', 
      value: currentIdleConnections > 0 ? currentIdleConnections.toFixed(0) : '0', 
      unit: '', 
      data: idleConnectionsData[0]?.data?.slice(-20) || [], 
      color: '#8b5cf6' 
    },
    { 
      title: 'Max Connections Limit', 
      value: currentMaxConnections > 0 ? currentMaxConnections.toFixed(0) : '100', 
      unit: '', 
      data: maxConnectionsData[0]?.data?.slice(-20) || [], 
      color: '#6366f1' 
    },
  ];

  // Autovacuum Details metrics - Always show even if data is not available
  const autovacuumMetrics = [
    { 
      title: 'Autovacuum Enabled', 
      value: currentAutovacuum > 0 ? '100' : '0', 
      unit: '%', 
      data: autovacuumData[0]?.data?.slice(-20) || [], 
      color: '#10b981' 
    },
    { 
      title: 'Autovacuum Workers', 
      value: currentAutovacuumWorkers > 0 ? currentAutovacuumWorkers.toFixed(0) : '3', 
      unit: '', 
      data: autovacuumWorkersData[0]?.data?.slice(-20) || [], 
      color: '#3b82f6' 
    },
  ];

  // Tuples Details metrics
  const totalTuples = currentTuplesFetched + currentTuplesReturned + currentTuplesInserted + currentTuplesUpdated + currentTuplesDeleted;
  const tuplesMetrics = [
    { title: 'Total Tuples', value: totalTuples > 0 ? `${(totalTuples / 1000).toFixed(2)}K` : '0.00', unit: ' ops/s', data: tuplesFetchedData[0]?.data.slice(-20).map((d, i) => ({
      x: d.x,
      y: (tuplesFetchedData[0]?.data[i]?.y || 0) + (tuplesReturnedData[0]?.data[i]?.y || 0) + (tuplesInsertedData[0]?.data[i]?.y || 0) + (tuplesUpdatedData[0]?.data[i]?.y || 0) + (tuplesDeletedData[0]?.data[i]?.y || 0)
    })) || [], color: '#3b82f6' },
    { title: 'Max Fetched Tuples', value: currentTuplesFetched > 0 ? `${(currentTuplesFetched / 1000).toFixed(2)}K` : '0.00', unit: ' ops/s', data: tuplesFetchedData[0]?.data.slice(-20) || [], color: '#10b981' },
    { title: 'Max Returned Tuples', value: currentTuplesReturned > 0 ? `${(currentTuplesReturned / 1000).toFixed(2)}K` : '0.00', unit: ' ops/s', data: tuplesReturnedData[0]?.data.slice(-20) || [], color: '#8b5cf6' },
    { title: 'Max Inserted Tuples', value: currentTuplesInserted.toFixed(2), unit: ' ops/s', data: tuplesInsertedData[0]?.data.slice(-20) || [], color: '#f59e0b' },
    { title: 'Max Updated Tuples', value: currentTuplesUpdated.toFixed(2), unit: ' ops/s', data: tuplesUpdatedData[0]?.data.slice(-20) || [], color: '#ec4899' },
    { title: 'Max Deleted Tuples', value: currentTuplesDeleted.toFixed(2), unit: ' ops/s', data: tuplesDeletedData[0]?.data.slice(-20) || [], color: '#ef4444' },
  ];

  // Transactions Details metrics
  const totalTransactions = currentTPS;
  const transactionsMetrics = [
    { title: 'Total Transactions', value: totalTransactions.toFixed(2), unit: ' ops/s', data: tpsData[0]?.data.slice(-20) || [], color: '#3b82f6' },
    { title: 'Max Commits Transactions', value: currentCommits.toFixed(2), unit: ' ops/s', data: commitsData[0]?.data.slice(-20) || [], color: '#10b981' },
    { title: 'Max Rollback Transactions', value: currentRollbacks.toFixed(2), unit: ' ops/s', data: rollbacksData[0]?.data.slice(-20) || [], color: '#ef4444' },
    { title: 'Max Transaction Duration', value: currentTransactionDuration > 0 ? `${currentTransactionDuration.toFixed(2)} ms` : '0.00 ms', unit: '', data: transactionDurationData[0]?.data.slice(-20) || [], color: '#f59e0b' },
    { title: 'Max Number of Temp Files', value: '0.00', unit: '', data: [], color: '#8b5cf6' },
    { title: 'Max Size of Temp Files', value: '0.00 B', unit: '', data: [], color: '#6366f1' },
  ];

  const getMetricType = (title: string): string | undefined => {
    const metricTypeMap: Record<string, string> = {
      'Max Active Connections': 'connections',
      'Total Connections': 'connections',
      'Total Tuples': 'tps',
      'Max Fetched Tuples': 'tuples_fetched',
      'Max Returned Tuples': 'tuples_returned',
      'Max Inserted Tuples': 'tuples_inserted',
      'Max Updated Tuples': 'tuples_updated',
      'Max Deleted Tuples': 'tuples_deleted',
      'Total Transactions': 'tps',
      'Max Commits Transactions': 'commits',
      'Max Rollback Transactions': 'rollbacks',
      'Max Transaction Duration': 'transaction_duration',
    };
    return metricTypeMap[title];
  };

  const MetricSection = ({ title, metrics, sectionKey }: { title: string; metrics: any[]; sectionKey: string }) => {
    const isExpanded = expandedSections[sectionKey] !== undefined ? expandedSections[sectionKey] : true;
    
    const handleHeaderClick = (e: React.MouseEvent<HTMLDivElement>) => {
      e.stopPropagation();
      toggleSection(sectionKey);
    };
    
    return (
      <div className="mb-6 rounded-lg border border-gray-200/60 bg-white/50 dark:border-neutral-700/60 dark:bg-neutral-900/50 transition-all duration-200">
        <div
          className="flex cursor-pointer items-center justify-between border-b border-gray-200/60 p-4 transition-colors hover:bg-gray-50/50 dark:border-neutral-700/60 dark:hover:bg-neutral-800/50"
          onClick={handleHeaderClick}
          role="button"
          tabIndex={0}
          aria-expanded={isExpanded}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              e.stopPropagation();
              toggleSection(sectionKey);
            }
          }}
        >
          <div className="flex items-center gap-2">
            {isExpanded ? (
              <ChevronDown className="h-5 w-5 text-gray-500 transition-transform dark:text-neutral-400" />
            ) : (
              <ChevronRight className="h-5 w-5 text-gray-500 transition-transform dark:text-neutral-400" />
            )}
            <h3 className="font-semibold text-gray-900 dark:text-white">{title}</h3>
          </div>
          <span className="text-xs text-gray-500 dark:text-neutral-400">({metrics.length} panels)</span>
        </div>
        {isExpanded && (
          <div className="p-4 animate-in fade-in slide-in-from-top-2 duration-200">
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
              {metrics.map((metric) => (
                <div key={metric.title} onClick={(e) => e.stopPropagation()}>
                  <SparklineCard
                    title={metric.title}
                    value={metric.value}
                    unit={metric.unit}
                    data={metric.data}
                    color={metric.color}
                    onClick={() => {
                      onMetricClick({
                        title: metric.title,
                        metricType: getMetricType(metric.title),
                        data: metric.data,
                        color: metric.color,
                        unit: metric.unit,
                      });
                    }}
                    nodeIp={service.node_ip}
                    metricType={getMetricType(metric.title)}
                  />
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-emerald-100 bg-emerald-50/60 px-4 py-3 text-sm leading-relaxed text-emerald-950 dark:border-emerald-900/40 dark:bg-emerald-950/25 dark:text-emerald-100/90">
        {postgresIntro}
      </div>
      <MetricSection title="Overview" metrics={overviewMetrics} sectionKey="overview" />
      <MetricSection title="Connections Details" metrics={connectionsMetrics} sectionKey="connections" />
      <MetricSection title="Autovacuum Details" metrics={autovacuumMetrics} sectionKey="autovacuum" />
      <MetricSection title="Tuples Details" metrics={tuplesMetrics} sectionKey="tuples" />
      <MetricSection title="Transactions Details" metrics={transactionsMetrics} sectionKey="transactions" />
    </div>
  );
}

