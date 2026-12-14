"use client";
import React, { useState, useEffect, useRef, useCallback } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { isPgStandalone as clusterIsPgStandalone, isPgPatroni as clusterIsPgPatroni } from '@/lib/topology';
import {
  Database, Server, Activity, HardDrive, Settings as SettingsIcon,
  CheckCircle2, XCircle, Clock, AlertTriangle, Loader2, RefreshCw,
  Trash2, ExternalLink, Wrench, TrendingUp, TrendingDown, Zap,
  Cpu, HardDrive as Disk, Network, Users, Globe2, ArrowUpDown,
  FileText, Bell, Plus, Lock, Key, RotateCcw, Layers, ArrowUp,
  ArrowDown, CheckSquare, ChevronRight, MoreVertical, X, ArrowRight, ArrowLeft,
  Info, Search, ZoomIn, ZoomOut, Calendar, Power, Copy,
  Shield, ShieldCheck, ShieldOff, Cloud, HardDrive as HardDriveIcon, CalendarClock, Inbox, List, Play, Pause, Sparkles,
  MemoryStick,
  Download,
  Upload,
  LogOut,
} from 'lucide-react';
import { ResponsiveContainer, AreaChart, Area, Tooltip, XAxis, YAxis, CartesianGrid } from 'recharts';
import { ClusterLoadMetricsPanel } from '@/components/clusters/ClusterLoadMetricsPanel';
import { PostgreSQLMetricsPanel } from '@/components/clusters/PostgreSQLMetricsPanel';
import { SQLQueryEditor } from '@/components/clusters/SQLQueryEditor';
import { ClickHouseSQLEditor } from '@/components/clusters/ClickHouseSQLEditor';
import { ClickHouseQueryMonitor } from '@/components/clusters/ClickHouseQueryMonitor';
import { ClickHouseDatabaseUsersPanel } from '@/components/clusters/ClickHouseDatabaseUsersPanel';
import { ClickHouseConnectionsPanel } from '@/components/clusters/ClickHouseConnectionsPanel';
import { ClickHouseReplicationPanel } from '@/components/clusters/ClickHouseReplicationPanel';
import { ClickHouseOperationsPanel } from '@/components/clusters/ClickHouseOperationsPanel';
import { ClickHouseTuningPanel } from '@/components/clusters/ClickHouseTuningPanel';
import { MongoDBTuningPanel } from '@/components/clusters/MongoDBTuningPanel';
import { ClusterSLOPanel } from '@/components/clusters/ClusterSLOPanel';
import { NodeSystemOverviewPanel } from '@/components/clusters/NodeSystemOverviewPanel';
import { PostgreSQLDatabaseOverviewPanel } from '@/components/clusters/PostgreSQLDatabaseOverviewPanel';
import { MySQLDatabaseOverviewPanel } from '@/components/clusters/MySQLDatabaseOverviewPanel';
import { PostgresAIRecommendationsPanel } from '@/components/clusters/PostgresAIRecommendationsPanel';
import { MySQLAIRecommendationsPanel } from '@/components/clusters/MySQLAIRecommendationsPanel';
import { CapacityCostAdvisorPanel } from '@/components/clusters/CapacityCostAdvisorPanel';
import { LicenseFeatureGate } from '@/components/company/LicenseFeatureGate';
import { RedisMetricsPanel } from '@/components/clusters/RedisMetricsPanel';
import { RedisPerformancePanel } from '@/components/clusters/RedisPerformancePanel';
import { MongoPerformancePanel } from '@/components/clusters/MongoPerformancePanel';
import { ClusterComponentsPanel } from '@/components/clusters/ClusterComponentsPanel';
import { AutoTuneModal } from '@/components/clusters/AutoTuneModal';
import { ConnectionManagementPanel } from '@/components/clusters/ConnectionManagementPanel';
import { ExtensionManagementPanel } from '@/components/clusters/ExtensionManagementPanel';
import { MaintenanceOperationsPanel } from '@/components/clusters/MaintenanceOperationsPanel';
import { DatabaseManagementPanel } from '@/components/clusters/DatabaseManagementPanel';
import { QueryAnalyzerPanel } from '@/components/clusters/QueryAnalyzerPanel';
import { PerformancePanel } from '@/components/clusters/PerformancePanel';
import { MySQLPerformancePanel } from '@/components/clusters/MySQLPerformancePanel';
import { QueryAnalyticsHistoryView } from '@/components/clusters/QueryMonitor/QueryAnalyticsHistoryView';
import { QueryExplainPanel } from '@/components/clusters/QueryExplainPanel';
import { IndexManagementPanel } from '@/components/clusters/IndexManagementPanel';
import { LockManagementPanel } from '@/components/clusters/LockManagementPanel';
import { SpockManagementPanel } from '@/components/clusters/SpockManagementPanel';
import { FailoverManagementPanel } from '@/components/clusters/FailoverManagementPanel';
import { PatroniReplicationDashboard } from '@/components/clusters/PatroniReplicationDashboard';
import { UserSecurityManagementPanel } from '@/components/clusters/UserSecurityManagementPanel';
import { ReplicationSlotManagementPanel } from '@/components/clusters/ReplicationSlotManagementPanel';
import { TableBloatAnalysisPanel } from '@/components/clusters/TableBloatAnalysisPanel';
import { PgHbaManagementPanel } from '@/components/clusters/PgHbaManagementPanel';
import { PgBouncerAnalyticsPanel } from '@/components/clusters/PgBouncerAnalyticsPanel';
import { PgBouncerManagementPanel } from '@/components/clusters/PgBouncerManagementPanel';
import { QueryPerformanceInsightsPanel } from '@/components/clusters/QueryPerformanceInsightsPanel';
import { PerformanceTuningPanel } from '@/components/clusters/PerformanceTuningPanel';
import { SecurityAuditPanel } from '@/components/clusters/SecurityAuditPanel';
import { SmartIndexAdvisorPanel } from '@/components/clusters/SmartIndexAdvisorPanel';
import { SmartTuningPanel } from '@/components/clusters/SmartTuningPanel';
import { WorkloadPredictorPanel } from '@/components/clusters/WorkloadPredictorPanel';
import { AnomalyDetectionPanel } from '@/components/clusters/AnomalyDetectionPanel';
import { TimeseriesCard } from '@/components/charts/TimeseriesCard';
import { ChartContextMenu, useChartContextMenu } from '@/components/charts/ChartContextMenu';
import { MetricAIAnalysisModal } from '@/components/charts/MetricAIAnalysisModal';
import { ClusterProvisioningProgress } from '@/components/clusters/ClusterProvisioningProgress';
import { ClusterDeletionProgress } from '@/components/clusters/ClusterDeletionProgress';
import { TypedConfirmDialog } from '@/components/ui/TypedConfirmDialog';
import { TopologyDiagram } from '@/components/clusters/TopologyDiagram';
import { SSLManagementPanel } from '@/components/clusters/SSLManagementPanel';
import { RedisSecurityPanel } from '@/components/clusters/RedisSecurityPanel';
import { RedisKeyManagementPanel } from '@/components/clusters/RedisKeyManagementPanel';
import { RedisConfigManagementPanel } from '@/components/clusters/RedisConfigManagementPanel';
import { RedisCommandPanel } from '@/components/clusters/RedisCommandPanel';
import { RedisMemoryManagementPanel } from '@/components/clusters/RedisMemoryManagementPanel';
import { RedisBackupRestorePanel } from '@/components/clusters/RedisBackupRestorePanel';
import { RedisConnectionManagementPanel } from '@/components/clusters/RedisConnectionManagementPanel';
import { HAProxyConfigManagementPanel } from '@/components/clusters/HAProxyConfigManagementPanel';
import { MongoDBOverviewPanel } from '@/components/clusters/MongoDBOverviewPanel';
import { ElasticsearchOverviewPanel } from '@/components/clusters/ElasticsearchOverviewPanel';
import { MongoShardStatusBanner } from '@/components/clusters/MongoShardStatusBanner';
import { MongoDBOperationsPanel } from '@/components/clusters/MongoDBOperationsPanel';
import { MongoDBDatabaseUsersPanel } from '@/components/clusters/MongoDBDatabaseUsersPanel';
import { ClickHouseOverviewPanel } from '@/components/clusters/ClickHouseOverviewPanel';
import { PITRManagementPanel } from '@/components/clusters/PITRManagementPanel';
import { AlertsWebhooksPanel } from '@/components/clusters/AlertsWebhooksPanel';
import { BackupVerificationPanel } from '@/components/clusters/BackupVerificationPanel';
import { BackupRetentionPanel } from '@/components/clusters/BackupRetentionPanel';
import { MySQLPluginsPanel } from '@/components/clusters/MySQLPluginsPanel';
import { MaintenanceWindowsList } from '@/components/clusters/MaintenanceWindowsList';
import { JobsPanel } from '@/components/clusters/JobsPanel';
import { LogsPanel } from '@/components/clusters/LogsPanel';
import { CloudBackupPanel } from '@/components/clusters/CloudBackupPanel';
import { CloudManagePanel } from '@/components/clusters/CloudManagePanel';
import { CloudParametersPanel } from '@/components/clusters/CloudParametersPanel';
import { CloudSecurityPanel } from '@/components/clusters/CloudSecurityPanel';
import { ReportsPanel } from '@/components/clusters/ReportsPanel';
import { ResourceThresholdsPanel } from '@/components/clusters/ResourceThresholdsPanel';
import { UpgradeClusterModal } from '@/components/clusters/UpgradeClusterModal';
import EditClusterModal from '@/components/clusters/EditClusterModal';
import { NodeMonitoringSection } from '@/components/monitoring/NodeMonitoringSection';
import { ServiceMonitoringSection } from '@/components/monitoring/ServiceMonitoringSection';
import { SiMysql, SiMariadb, SiMongodb, SiTimescale } from 'react-icons/si';
import clsx from 'clsx';
import { toast } from 'react-toastify';

// System Metrics Mini Chart Component
interface SystemMetricsMiniChartProps {
  clusterId: string;
  nodeIPs: string[];
  metricType:
    | 'load'
    | 'memory'
    | 'cpu'
    | 'disk'
    | 'volume_bytes'
    | 'network_tx'
    | 'network_rx'
    | 'disk_read'
    | 'disk_write'
    | 'connections'
    | 'wsrep_cluster_size'
    | 'wsrep_flow_control_paused'
    | 'wsrep_flow_control_recv'
    | 'wsrep_apply_window'
    | 'wsrep_local_recv_queue'
    | 'wsrep_cert_deps_distance';
  title: string;
  formatValue: (value: number) => string;
  icon: React.ReactNode;
  nodeColors: string[];
  engine?: string;
  unit?: string;
}

const SystemMetricsMiniChart: React.FC<SystemMetricsMiniChartProps> = ({ 
  clusterId, 
  nodeIPs, 
  metricType, 
  title, 
  formatValue, 
  icon,
  nodeColors,
  engine = 'postgresql',
  unit = '%',
}) => {
  // Context menu state for AI analysis
  const { contextMenu, handleContextMenu, closeContextMenu } = useChartContextMenu();
  const [showAIModal, setShowAIModal] = useState(false);
  // Fetch timeseries for all nodes in one backend call (avoids N HTTP round-trips per chart)
  const { data: timeseriesData, isLoading, isFetching, error } = useQuery({
    queryKey: ['node-timeseries-batch', clusterId, metricType, nodeIPs.join(',')],
    queryFn: async () => {
      if (!clusterId || nodeIPs.length === 0) return {};

      const results: Record<string, { x: number; y: number }[]> = {};
      const params = new URLSearchParams({
        metric_type: metricType,
        hours: '1',
        step: '1m',
        ips: nodeIPs.join(','),
      });
      const response = await fetch(
        `/api/clusters/${clusterId}/metrics/nodes-timeseries?${params.toString()}`,
      );
      if (!response.ok) {
        throw new Error(`Failed to fetch timeseries batch: ${response.status}`);
      }
      const payload = await response.json();
      const nodesPayload = (payload?.nodes || {}) as Record<string, any>;

      const parseSeries = (data: any): { x: number; y: number }[] => {
        let promData: [number, string][] = [];
        if (data?.data?.data?.result?.[0]?.values) {
          promData = data.data.data.result[0].values;
        } else if (data?.data?.result?.[0]?.values) {
          promData = data.data.result[0].values;
        } else if (Array.isArray(data?.values)) {
          promData = data.values;
        }
        return promData.map((v: [number, string]) => ({
          x: v[0] * 1000,
          y: parseFloat(v[1]) || 0,
        }));
      };

      nodeIPs.forEach((ip) => {
        results[ip] = nodesPayload[ip] ? parseSeries(nodesPayload[ip]) : [];
      });
      return results;
    },
    refetchInterval: 30000,
    retry: 1,
    staleTime: 20000,
    enabled: Boolean(clusterId && nodeIPs.length > 0),
  });

  // Merge all timeseries data into a single dataset for charting
  const chartData = React.useMemo(() => {
    if (!timeseriesData || Object.keys(timeseriesData).length === 0) return [];
    
    // Get all timestamps from all nodes
    const allTimestamps = new Set<number>();
    Object.values(timeseriesData).forEach((series) => {
      (series as { x: number; y: number }[]).forEach((point) => {
        allTimestamps.add(point.x);
      });
    });
    
    // Sort timestamps
    const sortedTimestamps = Array.from(allTimestamps).sort((a, b) => a - b);
    
    // Create merged data
    return sortedTimestamps.map((timestamp) => {
      const point: Record<string, number | null> = { timestamp };
      nodeIPs.forEach((ip, idx) => {
        const series = (timeseriesData[ip] as { x: number; y: number }[]) || [];
        const match = series.find((p) => p.x === timestamp);
        point[`node${idx}`] = match?.y ?? null;
      });
      return point;
    });
  }, [timeseriesData, nodeIPs]);

  // Get current values (latest values from each node)
  const currentValues = React.useMemo(() => {
    if (!timeseriesData) return [];
    return nodeIPs.map((ip) => {
      const series = (timeseriesData[ip] as { x: number; y: number }[]) || [];
      if (series.length === 0) return null;
      return series[series.length - 1]?.y ?? null;
    });
  }, [timeseriesData, nodeIPs]);

  const gradientColors = [
    { from: '#3b82f6', to: '#06b6d4' }, // Blue to Cyan
    { from: '#10b981', to: '#22c55e' }, // Emerald to Green
    { from: '#8b5cf6', to: '#ec4899' }, // Purple to Pink
    { from: '#f59e0b', to: '#ef4444' }, // Amber to Red
    { from: '#6366f1', to: '#8b5cf6' }, // Indigo to Purple
  ];

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex items-center justify-between mb-2">
        <h4 className="text-sm font-semibold text-gray-900 dark:text-white">{title}</h4>
        <div className="flex items-center gap-1">
          {isFetching && <Loader2 className="h-3 w-3 animate-spin text-blue-500" />}
          <button className="rounded p-1 hover:bg-gray-100 dark:hover:bg-neutral-800">
            <ExternalLink className="h-3 w-3 text-gray-400" />
          </button>
        </div>
      </div>

      {/* Mini Chart */}
      <div 
        className="h-24 mb-3 relative cursor-pointer"
        onContextMenu={handleContextMenu}
      >
        {isLoading ? (
          <div className="h-full flex items-center justify-center text-gray-400 text-sm">
            <Loader2 className="h-5 w-5 animate-spin mr-2" />
            Loading...
          </div>
        ) : chartData.length === 0 ? (
          <div className="h-full flex items-center justify-center text-gray-400 text-sm">
            {icon}
            <span className="ml-2">No data available</span>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={chartData} margin={{ top: 4, right: 4, bottom: 4, left: 4 }}>
              <defs>
                {nodeIPs.map((_, idx) => (
                  <linearGradient key={idx} id={`gradient-${metricType}-${idx}`} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={gradientColors[idx % gradientColors.length].from} stopOpacity={0.4} />
                    <stop offset="100%" stopColor={gradientColors[idx % gradientColors.length].to} stopOpacity={0.1} />
                  </linearGradient>
                ))}
              </defs>
              <Tooltip
                content={({ active, payload, label }) => {
                  if (active && payload && payload.length) {
                    return (
                      <div className="rounded-lg border border-gray-200/60 bg-white/98 px-2 py-1.5 shadow-lg backdrop-blur-sm dark:border-neutral-700/60 dark:bg-neutral-800/98 text-xs">
                        <p className="mb-1 text-[10px] text-gray-500 dark:text-gray-400">
                          {new Date(label).toLocaleTimeString()}
                        </p>
                        {payload.map((entry: any, idx: number) => {
                          const val = typeof entry.value === 'number' ? entry.value : null;
                          return (
                            <div key={idx} className="flex items-center gap-1">
                              <div className={clsx('h-1.5 w-1.5 rounded-full', nodeColors[idx % nodeColors.length])} />
                              <span className="text-gray-700 dark:text-gray-300">
                                {val !== null ? formatValue(val) : '-'}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    );
                  }
                  return null;
                }}
              />
              {nodeIPs.map((ip, idx) => (
                <Area
                  key={ip}
                  type="monotone"
                  dataKey={`node${idx}`}
                  stroke={gradientColors[idx % gradientColors.length].from}
                  strokeWidth={1.5}
                  fill={`url(#gradient-${metricType}-${idx})`}
                  dot={false}
                  connectNulls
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
      <MetricAIAnalysisModal
        isOpen={showAIModal}
        onClose={() => setShowAIModal(false)}
        clusterId={clusterId}
        metricTitle={title}
        metricType={metricType}
        metricData={chartData.map(d => ({ 
          x: d.timestamp as number, 
          y: (d.node0 as number) || 0 
        }))}
        nodeIp={nodeIPs[0]}
        engine={engine}
        unit={unit}
      />

      {/* Current Values */}
      <div className="space-y-1.5">
        {nodeIPs.map((ip, idx) => {
          const val = currentValues[idx];
          const isValidNumber = typeof val === 'number' && !isNaN(val);
          return (
            <div key={ip} className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className={clsx('h-2 w-2 rounded-full', nodeColors[idx % nodeColors.length])} />
                <span className="text-xs text-gray-600 dark:text-neutral-400">{ip}</span>
              </div>
              <span className="text-sm font-semibold text-gray-900 dark:text-white">
                {isValidNumber ? formatValue(val) : '-'}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

type NodeStatusCategory = 'operational' | 'failed' | 'offline' | 'shutdown' | 'recovering' | 'unknown';

type IndicatorState = 'success' | 'error' | 'warning' | 'info';

type QueryMonitorInstance = {
  instance: string;
  status: string;
  tps: number;
  selectPerSec: number;
  insertPerSec: number;
  updatePerSec: number;
  deletePerSec: number;
  slowQueriesPerSec: number;
  connections: number;
  activeConnections: number;
  maxConnections: number;
  cacheHitRatio: number | null;
  replicationLag: number | null;
  totalQueriesPerSec: number;
  connectionsUsagePct: number | null;
};

interface QueryMonitorAggregates {
  tps: number;
  selectPerSec: number;
  insertPerSec: number;
  updatePerSec: number;
  deletePerSec: number;
  totalQueriesPerSec: number;
  slowQueriesPerSec: number;
  connections: number;
  activeConnections: number;
  maxConnections: number;
  avgCacheHitRatio: number | null;
  maxReplicationLag: number | null;
}

interface QueryMonitorStats {
  instances: QueryMonitorInstance[];
  aggregates: QueryMonitorAggregates;
  lastUpdated: Date | null;
}

type QueryMonitorTopQuery = {
  database: string | null;
  username: string | null;
  queryid: string | null;
  calls: number;
  rows: number;
  total_exec_time: number;
  total_exec_time_pct: number;
  mean_exec_time: number;
  min_exec_time: number;
  max_exec_time: number;
  stddev_exec_time: number;
  shared_blks_hit: number;
  shared_blks_read: number;
  shared_blks_dirtied: number;
  shared_blks_written: number;
  temp_blks_read: number;
  temp_blks_written: number;
  local_blks_hit: number;
  local_blks_read: number;
  wal_bytes: number;
  mean_rows: number;
  cache_hit_ratio: number | null;
  query: string | null;
};

type QueryOutlier = {
  queryid: string;
  query: string | null;
  z_score: number;
  mean_exec_time_window_ms: number;
  baseline_mean_exec_time_ms: number;
  baseline_stddev_ms: number;
  delta_calls: number;
  total_exec_time_window_ms: number;
  max_exec_time_ms: number;
  min_exec_time_ms: number;
  rows: number;
  wal_bytes: number;
  sample_count: number;
};

type QueryMonitorSettings = {
  sampling_interval_ms: number;
  top_queries_limit: number;
  outlier_min_samples: number;
  outlier_sigma_threshold: number;
  retention_hours: number;
};

type QueryMonitorSettingsResponse = {
  cluster_id: string;
  settings: QueryMonitorSettings;
  defaults: QueryMonitorSettings;
};

type JobStatusFilter = 'all' | 'active' | 'failed' | 'succeeded' | 'queued' | 'cancelled';

interface JobListItem {
  id: string;
  type: string;
  label: string;
  category: string;
  cluster_id?: string | null;
  cluster_name?: string | null;
  status: string;
  created_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  duration_seconds?: number | null;
  target?: string | null;
  target_details?: Record<string, any>;
  summary?: string | null;
  error_message?: string | null;
  logs_uri?: string | null;
  payload?: any;
}

interface JobTimelineEvent {
  label: string;
  status: string;
  timestamp?: string | null;
  description?: string | null;
}

interface JobCategoryCount {
  category: string;
  count: number;
}

interface JobTypeCount {
  type: string;
  label: string;
  category: string;
  count: number;
}

interface JobSummary {
  total: number;
  status_counts: Record<string, number>;
  category_counts: JobCategoryCount[];
  type_counts: JobTypeCount[];
  running_jobs: JobListItem[];
  recent_failures: JobListItem[];
  last_updated: string;
}

interface JobsApiResponse {
  total: number;
  limit: number;
  offset: number;
  items: JobListItem[];
  summary: JobSummary;
}

type JobDetailResponse = JobListItem & {
  timeline: JobTimelineEvent[];
};

type AdvisorSeverity = 'info' | 'warning' | 'critical';

interface AdvisorEvidence {
  label: string;
  value: string;
  description?: string | null;
}

interface AdvisorRecommendation {
  id: string;
  category: string;
  severity: AdvisorSeverity;
  title: string;
  summary: string;
  recommendation: string;
  impact: string;
  instance?: string | null;
  tags: string[];
  evidence: AdvisorEvidence[];
}

interface AdvisorInsightsResponse {
  cluster_id: string;
  generated_at: string;
  total: number;
  severity_counts: Record<AdvisorSeverity, number>;
  recommendations: AdvisorRecommendation[];
}

interface SchemaAnalyzerTableInsight {
  database: string;
  schema: string;
  table: string;
  row_estimate?: number | null;
  total_bytes?: number | null;
}

interface SchemaAnalyzerRedundantIndexInsight {
  database: string;
  schema: string;
  table: string;
  redundant_index: string;
  redundant_columns: string[];
  covering_index: string;
  covering_columns: string[];
  recommendation: string;
  redundant_index_size_bytes?: number | null;
  covering_index_size_bytes?: number | null;
  redundant_index_scans?: number | null;
  covering_index_scans?: number | null;
}

interface SchemaAnalyzerResponse {
  cluster_id: string;
  generated_at: string;
  tables_without_primary_keys: SchemaAnalyzerTableInsight[];
  redundant_indexes: SchemaAnalyzerRedundantIndexInsight[];
}

type BackupLocation = 'controller' | 'node' | 's3' | 'gcs';

interface BackupRunMetadataAdvanced {
  compression_enabled?: boolean;
  compression_level?: number;
  retention_enabled?: boolean;
  retention_days?: number;
  encryption_enabled?: boolean;
}

interface BackupRunMetadataStorage {
  location?: BackupLocation;
  directory?: string;
  subdirectory?: string;
  node_directory?: string;
}

interface BackupRunMetadata {
  method?: string;
  backup_host?: string;
  databases?: string[];
  include_all_databases?: boolean;
  notes?: string;
  advanced?: BackupRunMetadataAdvanced;
  storage?: BackupRunMetadataStorage;
  [key: string]: any;
}

interface BackupRunItem {
  id: string;
  cluster_id: string;
  plan_id?: string | null;
  status: string;
  started_at?: string | null;
  completed_at?: string | null;
  artifact_uri?: string | null;
  size_bytes?: number | null;
  metadata: BackupRunMetadata;
}

interface BackupPlanItem {
  id: string;
  cluster_id: string;
  schedule: string;
  retention: string;
  name?: string | null;
  settings: Record<string, any>;
  created_at?: string | null;
  updated_at?: string | null;
  enabled: boolean;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_success_at?: string | null;
  last_status?: string | null;
  last_error?: string | null;
  upcoming_runs?: string[];
}

interface BackupRunsResponse {
  cluster_id: string;
  items: BackupRunItem[];
  count: number;
}

interface BackupPlansResponse {
  cluster_id: string;
  items: BackupPlanItem[];
  count: number;
}

interface BackupSummaryResponse {
  cluster_id: string;
  total_runs: number;
  success_runs: number;
  failed_runs: number;
  last_success_at?: string | null;
  last_failure_at?: string | null;
  upcoming_scheduled_runs: string[];
}

interface BackupAdvancedSettingsForm {
  compression_enabled: boolean;
  compression_level: number;
  retention_enabled: boolean;
  retention_days: number;
  encryption_enabled: boolean;
}

interface BackupStorageSettingsForm {
  location: BackupLocation;
  directory: string;
  subdirectory: string;
  node_directory: string;
}

interface BackupCreatePayload {
  method: string;
  backup_host: string | null;
  databases: string[] | null;
  include_all_databases: boolean;
  notes?: string;
  advanced: BackupAdvancedSettingsForm;
  storage: BackupStorageSettingsForm;
}

interface BackupSchedulePayload extends BackupCreatePayload {
  schedule_cron: string;
  name?: string | null;
  starts_at?: string | null;
}

type AlarmSeverity = 'critical' | 'warning' | 'info' | 'unknown';
type AlarmState = 'firing' | 'pending' | 'inactive' | 'unknown';

interface ClusterAlarmItem {
  id: string;
  title: string;
  severity: AlarmSeverity;
  category: string;
  state: AlarmState;
  cluster_id: string;
  cluster_name: string;
  hostname?: string | null;
  labels: Record<string, string>;
  annotations: Record<string, string>;
  description?: string | null;
  active_at?: string | null;
  active_for_seconds?: number | null;
  last_updated_at?: string | null;
  generator_url?: string | null;
  silenced?: boolean;
}

interface ClusterAlarmsResponse {
  cluster_id: string;
  cluster_name: string;
  fetched_at: string;
  total: number;
  severity_counts: Record<string, number>;
  alarms: ClusterAlarmItem[];
}

interface HeaderIndicatorItem {
  key: string;
  state: IndicatorState;
  content: React.ReactNode;
  title?: string;
}

interface HeaderIndicatorGroup {
  key: string;
  title: string;
  items: HeaderIndicatorItem[];
}

const INDICATOR_STYLES: Record<IndicatorState, { wrapper: string; dot: string }> = {
  success: {
    wrapper: 'border-green-200 bg-green-50 text-green-700 dark:border-green-900/40 dark:bg-green-900/20 dark:text-green-300',
    dot: 'bg-green-500 dark:bg-green-400',
  },
  error: {
    wrapper: 'border-red-200 bg-red-50 text-red-700 dark:border-red-900/40 dark:bg-red-900/20 dark:text-red-300',
    dot: 'bg-red-500 dark:bg-red-400',
  },
  warning: {
    wrapper: 'border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900/40 dark:bg-amber-900/20 dark:text-amber-300',
    dot: 'bg-amber-500 dark:bg-amber-400',
  },
  info: {
    wrapper: 'border-gray-200 bg-gray-100 text-gray-700 dark:border-neutral-700 dark:bg-neutral-800/60 dark:text-neutral-300',
    dot: 'bg-gray-400 dark:bg-neutral-500',
  },
};

const ALARM_SEVERITY_STYLES: Record<
  AlarmSeverity,
  { badge: string; dot: string; label: string }
> = {
  critical: {
    badge: 'bg-rose-100 text-rose-700 border border-rose-200 dark:bg-rose-900/30 dark:text-rose-200 dark:border-rose-900/60',
    dot: 'bg-rose-500 dark:bg-rose-400',
    label: 'Critical',
  },
  warning: {
    badge: 'bg-amber-100 text-amber-700 border border-amber-200 dark:bg-amber-900/30 dark:text-amber-200 dark:border-amber-900/60',
    dot: 'bg-amber-500 dark:bg-amber-400',
    label: 'Warning',
  },
  info: {
    badge: 'bg-blue-100 text-blue-700 border border-blue-200 dark:bg-blue-900/30 dark:text-blue-200 dark:border-blue-900/60',
    dot: 'bg-blue-500 dark:bg-blue-300',
    label: 'Info',
  },
  unknown: {
    badge: 'bg-gray-100 text-gray-600 border border-gray-200 dark:bg-neutral-800 dark:text-neutral-300 dark:border-neutral-700',
    dot: 'bg-gray-400 dark:bg-neutral-500',
    label: 'Unknown',
  },
};

const ALARM_STATE_STYLES: Record<
  AlarmState,
  { badge: string; label: string }
> = {
  firing: {
    badge: 'bg-rose-50 text-rose-600 border border-rose-200 dark:bg-rose-900/20 dark:text-rose-200 dark:border-rose-900/40',
    label: 'Firing',
  },
  pending: {
    badge: 'bg-amber-50 text-amber-600 border border-amber-200 dark:bg-amber-900/20 dark:text-amber-200 dark:border-amber-900/40',
    label: 'Pending',
  },
  inactive: {
    badge: 'bg-emerald-50 text-emerald-600 border border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-200 dark:border-emerald-900/40',
    label: 'Inactive',
  },
  unknown: {
    badge: 'bg-gray-100 text-gray-600 border border-gray-200 dark:bg-neutral-800 dark:text-neutral-300 dark:border-neutral-700',
    label: 'Unknown',
  },
};

const POSITIVE_SERVICE_STATUSES = ['running', 'ready', 'online', 'healthy', 'up', 'active'];
const NEGATIVE_SERVICE_STATUSES = ['failed', 'error', 'down', 'critical', 'stopped', 'offline'];
const WARNING_SERVICE_STATUSES = ['starting', 'initializing', 'recovering', 'degraded', 'pending'];

const ADVISOR_SEVERITY_STYLES: Record<
  AdvisorSeverity,
  { badge: string; accent: string; icon: React.ElementType; label: string }
> = {
  critical: {
    badge: 'bg-rose-100 text-rose-700 border border-rose-200 dark:bg-rose-900/30 dark:text-rose-200 dark:border-rose-900/50',
    accent: 'text-rose-600 dark:text-rose-300',
    icon: AlertTriangle,
    label: 'Critical',
  },
  warning: {
    badge: 'bg-amber-100 text-amber-700 border border-amber-200 dark:bg-amber-900/30 dark:text-amber-200 dark:border-amber-900/40',
    accent: 'text-amber-600 dark:text-amber-300',
    icon: AlertTriangle,
    label: 'Warning',
  },
  info: {
    badge: 'bg-blue-100 text-blue-700 border border-blue-200 dark:bg-blue-900/30 dark:text-blue-200 dark:border-blue-900/40',
    accent: 'text-blue-600 dark:text-blue-300',
    icon: Info,
    label: 'Info',
  },
};

const ADVISOR_SEVERITY_ORDER: AdvisorSeverity[] = ['critical', 'warning', 'info'];

function getNodeStatusCategory(status?: string | null, state?: string | null): NodeStatusCategory {
  // Normalize inputs - handle null, undefined, empty strings
  const statusStr = status ? status.toString().trim().toLowerCase() : '';
  const stateStr = state ? state.toString().trim().toLowerCase() : '';
  const value = statusStr || stateStr || 'unknown';
  
  // Patroni-specific states that indicate operational status
  // Leader, running, replica, standby_leader all indicate the node is operational
  const operationalStates = [
    'ready', 'running', 'online', 'healthy', 'operational', 
    'streaming', 'replicating', 'syncing', 'starting', 
    'standby', 'standby_leader', 'leader', 'master',
    // Patroni states
    'running', 'streaming', 'running (leader)', 'running (replica)',
    // Common database states
    'active', 'up', 'alive'
  ];
  
  // Check if value matches any operational state
  if (operationalStates.some(opState => value === opState || value.includes(opState))) {
    return 'operational';
  }
  
  // Failed states
  if (['failed', 'error', 'critical', 'fatal', 'down'].includes(value)) {
    return 'failed';
  }
  
  // Offline/stopped states
  if (['offline', 'stopped', 'inactive', 'stopping', 'unreachable'].includes(value)) {
    return 'offline';
  }
  
  // Shutdown states
  if (['shutdown', 'shutting down', 'shut down'].includes(value)) {
    return 'shutdown';
  }
  
  // Recovering/initializing states
  if (['recovering', 'initializing', 'bootstrapping', 'creating', 'creating replica', 'cloning', 'syncing'].includes(value)) {
    return 'recovering';
  }
  
  // If status is 'unknown' but state exists and contains operational keywords
  if (value === 'unknown' && stateStr && stateStr !== 'unknown') {
    const stateLower = stateStr.toLowerCase();
    // Check if state contains operational keywords
    if (['stream', 'replicat', 'run', 'sync', 'health', 'standby', 'leader', 'master', 'active', 'up'].some(keyword => stateLower.includes(keyword))) {
      return 'operational';
    }
    // Check if state contains failed keywords
    if (['fail', 'error', 'down', 'stop', 'offline'].some(keyword => stateLower.includes(keyword))) {
      return 'failed';
    }
  }
  
  // If we have a non-empty status/state but it's not recognized, 
  // and it doesn't look like a failure, treat as operational (optimistic)
  // This handles edge cases where Patroni returns valid but unrecognized states
  if (value !== 'unknown' && !['failed', 'error', 'critical', 'offline', 'stopped'].some(failState => value.includes(failState))) {
    // If it's a PostgreSQL/Patroni cluster and we have some state, assume operational
    // This is safer than showing unknown for nodes that might actually be running
    return 'operational';
  }
  
  return 'unknown';
}

function mapServiceStatusToIndicator(status?: string | null): IndicatorState {
  const normalized = (status || '').toString().toLowerCase();
  if (POSITIVE_SERVICE_STATUSES.includes(normalized)) return 'success';
  if (NEGATIVE_SERVICE_STATUSES.includes(normalized)) return 'error';
  if (WARNING_SERVICE_STATUSES.includes(normalized)) return 'warning';
  return 'info';
}

function awsInstanceIndicator(status?: string | null): IndicatorState {
  const value = (status || '').toLowerCase();
  if (value === 'available') return 'success';
  if (['rebooting', 'starting', 'configuring', 'backing-up', 'modifying', 'renaming', 'maintenance', 'upgrading', 'storage-optimization'].includes(value)) {
    return 'warning';
  }
  if (['stopped', 'stopping', 'failed', 'inaccessible', 'incompatible-parameters', 'incompatible-restore', 'storage-full'].includes(value)) {
    return 'error';
  }
  return 'info';
}

function mapNodeCategoryToIndicator(category?: NodeStatusCategory): IndicatorState {
  switch (category) {
    case 'operational':
      return 'success';
    case 'failed':
      return 'error';
    case 'offline':
    case 'shutdown':
      return 'error';
    case 'recovering':
      return 'warning';
    case 'unknown':
      // For unknown status, show as warning (yellow/amber) instead of info (gray)
      // This indicates we need to check the status, but doesn't look like the node is down
      // Gray (info) can be misleading as it looks like the node is inactive
      return 'warning';
    default:
      // Default to warning for unrecognized categories to prompt investigation
      return 'warning';
  }
}

function StatusIndicatorChip({ state, title, children }: { state: IndicatorState; title?: string; children: React.ReactNode }) {
  const styles = INDICATOR_STYLES[state] || INDICATOR_STYLES.info;
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors',
        styles.wrapper
      )}
      title={title}
    >
      <span className={clsx('h-2 w-2 rounded-full', styles.dot)} />
      <span className="flex items-center gap-1">{children}</span>
    </span>
  );
}

// Official Redis Logo SVG Component
const RedisLogo = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 128 128" className={className}>
    <path fill="#A41E11" d="M121.8 93.1c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1S13 98.1 6.3 94.9c-3.3-1.6-5.1-2.9-5.1-4.2V75.1s48-10.5 55.8-13.2c7.8-2.8 10.4-2.9 17-.5s46.1 9.5 52.6 11.9v15.6c0 1.3-1.5 2.7-4.8 4.2z"/>
    <path fill="#D82C20" d="M121.8 77.5c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1-5.8-2.8-42.7-17.7-49.4-20.6C-.3 76.4-.3 74.5 6.3 71.6 13 68.7 48.3 54.2 55.7 51.6c7.4-2.6 10.4-2.8 17-.6 6.6 2.2 41.4 16.6 48.2 19.5 6.6 2.9 7.6 3.9.9 7z"/>
    <path fill="#A41E11" d="M121.8 71.9c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1S13 76.8 6.3 73.6c-3.3-1.6-5.1-2.9-5.1-4.2V53.8s48-10.5 55.8-13.2c7.8-2.8 10.4-2.9 17-.5s46.1 9.5 52.6 11.9v15.6c0 1.3-1.5 2.7-4.8 4.3z"/>
    <path fill="#D82C20" d="M121.8 56.2c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1-5.8-2.8-42.7-17.7-49.4-20.6-6.6-2.9-6.6-4.8.1-7.7 6.7-2.9 42-17.4 49.4-20 7.4-2.6 10.4-2.8 17-.6 6.6 2.2 41.4 16.6 48.2 19.5 6.6 2.9 7.5 3.9.8 6.8z"/>
    <path fill="#A41E11" d="M121.8 50.4c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1S13 55.2 6.3 52.1c-3.3-1.6-5.1-2.9-5.1-4.2V32.3s48-10.5 55.8-13.2c7.8-2.8 10.4-2.9 17-.5s46.1 9.5 52.6 11.9v15.6c0 1.3-1.5 2.7-4.8 4.3z"/>
    <path fill="#D82C20" d="M121.8 34.7c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1-5.8-2.8-42.7-17.7-49.4-20.6-6.6-3-6.6-4.9.1-7.8C13 26 48.3 11.5 55.7 8.9c7.4-2.6 10.4-2.8 17-.6 6.6 2.2 41.4 16.6 48.2 19.5 6.6 2.9 7.5 3.9.9 6.9z"/>
    <path fill="#FFF" d="M80.4 26.1 67.9 31l-3.5-5.5-7.7 8.2-11.8-4.1 6.1 8.5-3.6 5.7 11.1-1.3 4.5 7.7 3.4-10.5 14-3.3-9.7-4.7 9.7-5.6zm-31.6 8.4-15.8 6.4 15.8 6.1 16.1-6.1-16.1-6.4z"/>
    <ellipse fill="#FFF" cx="91.4" cy="38.3" rx="10.2" ry="4"/>
  </svg>
);

// Official PostgreSQL Logo SVG Component (Elephant)
const PostgreSQLLogo = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 432.071 445.383" className={className}>
    <g fill="#336791">
      <path d="M323.205 324.227c2.833-23.601 1.984-27.062 19.563-23.239l4.463.392c13.517.615 31.199-2.174 41.587-7 22.362-10.376 35.622-27.7 13.572-23.148-50.297 10.376-53.755-6.655-53.755-6.655 53.111-78.803 75.313-178.836 56.149-203.322-52.27-66.79-142.752-35.2-144.262-34.38l-.486.087c-9.938-2.063-21.06-3.292-33.554-3.496-22.761-.374-40.032 5.967-53.133 15.904 0 0-161.408-66.498-153.899 83.628 1.597 31.936 45.777 241.655 98.47 178.31 19.259-23.163 37.871-42.748 37.871-42.748 9.242 6.14 20.307 9.272 31.912 8.147l.897-.765c-.281 2.876-.157 5.689.359 9.019-13.572 15.167-9.584 17.83-36.723 23.416-27.457 5.659-11.326 15.734-.797 18.367 12.768 3.193 42.305 7.716 62.268-20.224l-.795 3.188c5.325 4.26 4.965 30.619 5.72 49.452.756 18.834 2.017 36.409 5.856 46.771 3.839 10.36 8.369 37.05 44.036 29.406 29.809-6.388 52.6-15.582 54.677-101.107"/>
      <path d="M402.395 271.23c-50.302 10.376-53.76-6.655-53.76-6.655 53.111-78.808 75.313-178.843 56.153-203.326-52.27-66.785-142.752-35.2-144.262-34.38l-.486.087c-9.938-2.063-21.06-3.292-33.554-3.496-22.761-.374-40.032 5.967-53.133 15.904 0 0-161.408-66.498-153.899 83.628 1.597 31.936 45.777 241.655 98.47 178.31 19.259-23.163 37.871-42.748 37.871-42.748 9.242 6.14 20.307 9.272 31.912 8.147l.897-.765c-.281 2.876-.157 5.689.359 9.019-13.572 15.167-9.584 17.83-36.723 23.416-27.457 5.659-11.326 15.734-.797 18.367 12.768 3.193 42.307 7.716 62.266-20.224l-.795 3.188c5.325 4.26 9.054 27.711 8.428 48.969-.626 21.259-1.044 35.854 3.147 47.254 4.191 11.4 8.368 37.05 44.042 29.406 29.809-6.388 45.256-22.942 47.405-50.555 1.525-19.631 4.976-16.729 5.194-34.28l2.768-8.309c3.192-26.611.507-35.196 18.872-31.203l4.463.392c13.517.615 31.208-2.174 41.591-7 22.358-10.376 35.618-27.7 13.573-23.148z" fill="#336791"/>
      <path d="M215.866 286.484c-1.385 49.516.348 99.377 5.193 111.495 4.848 12.118 15.223 35.688 50.9 28.045 29.806-6.39 40.651-18.756 45.357-46.051 3.466-20.082 10.148-75.854 11.005-87.281M173.104 38.256S11.583-27.76 19.092 122.37c1.597 31.938 45.779 241.664 98.473 178.316 19.256-23.166 36.671-41.335 36.671-41.335M260.349 26.207c-5.591 1.753 89.848-34.889 144.087 34.417 19.159 24.484-3.043 124.519-56.153 203.329" fill="none" stroke="#fff" strokeWidth="12.4651" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M348.282 263.953s3.461 17.036 53.764 6.653c22.04-4.552 8.776 12.774-13.577 23.155-18.345 8.514-59.474 10.696-60.146-1.069-1.729-30.355 21.647-21.133 19.96-28.739-1.525-6.85-11.979-13.573-18.894-36.471-5.942-19.663-7.143-55.173-7.143-55.173m-185.426 35.392c-.58 54.608-.15 114.86-2.636 135.838" fill="none" stroke="#fff" strokeWidth="12.4651" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M215.233 283.43s-62.725-26.853-25.621-24.547c37.101 2.307 60.008 1.61 94.312-8.017 34.303-9.627 38.313 12.611 38.313 12.611m-107.47-158.534c-.37 16.612-.166 33.301 1.071 38.887 2.626 11.854 10.324 23.611 25.901 22.313" fill="none" stroke="#fff" strokeWidth="12.4651" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M183.444 117.052a7.666 7.666 0 01-.003-15.332c8.848.187 11.377 7.563 11.377 7.563s-.18 7.58-11.374 7.769" fill="#fff"/>
      <path d="M330.185 115.165c-.063 3.986-3.065 7.233-6.712 7.254-3.647.021-6.582-3.186-6.521-7.172.063-3.983 3.065-7.232 6.712-7.253 3.646-.022 6.583 3.186 6.521 7.171z" fill="#fff"/>
      <path d="M350.925 83.963c1.348-3.122 4.512-4.893 7.066-3.956 2.555.937 3.671 4.322 2.323 7.444-1.349 3.122-4.512 4.893-7.066 3.956-2.555-.938-3.672-4.322-2.323-7.444z" fill="#336791"/>
    </g>
  </svg>
);

function replicaLayoutForEngine(engine?: string, version?: string) {
  const name = (engine || '').toLowerCase();
  const major = (version || '').split('.')[0] || '16';
  if (name.includes('mongo')) return { port: '27017', dataDirectory: '/var/lib/mongodb' };
  if (name.includes('redis') || name.includes('valkey')) return { port: '6379', dataDirectory: '/var/lib/redis' };
  if (name.includes('clickhouse')) return { port: '9000', dataDirectory: '/var/lib/clickhouse' };
  if (name.includes('mysql') || name.includes('mariadb') || name.includes('percona')) {
    return { port: '3306', dataDirectory: '/var/lib/mysql' };
  }
  return { port: '5432', dataDirectory: `/var/lib/postgresql/${major}/main` };
}

function getEngineIcon(engine: string) {
  const engineLower = engine?.toLowerCase() || '';
  if (engineLower.includes('postgres') || engineLower.includes('timescale')) return PostgreSQLLogo;
  if (engineLower.includes('mysql') || engineLower.includes('mariadb') || engineLower.includes('percona')) return SiMysql;
  if (engineLower.includes('mongo')) return SiMongodb;
  if (engineLower.includes('redis') || engineLower.includes('valkey')) return RedisLogo;
  if (engineLower.includes('clickhouse')) return Database;
  return Database;
}

function formatDateTime(value?: string | null) {
  if (!value) return '—';
  try {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
      return value;
    }
    return date.toLocaleString();
  } catch {
    return value ?? '—';
  }
}

function formatDurationShort(seconds?: number | null) {
  if (seconds === undefined || seconds === null || Number.isNaN(seconds)) {
    return '—';
  }

  if (seconds < 60) {
    return `${seconds}s`;
  }

  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) {
    return `${minutes}m`;
  }

  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    return `${hours}h`;
  }

  const days = Math.floor(hours / 24);
  if (days < 30) {
    return `${days}d`;
  }

  const months = Math.floor(days / 30);
  if (months < 12) {
    return `${months}mo`;
  }

  const years = Math.floor(months / 12);
  return `${years}y`;
}

function formatVariableCategoryLabel(value: string) {
  return value
    .split('_')
    .map((segment) => segment.charAt(0).toUpperCase() + segment.slice(1))
    .join(' ');
}

function formatNumber(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return '—';
  }
  return new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 }).format(Number(value));
}

function formatBytes(value?: number | null) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) {
    return '—';
  }
  const size = Number(value);
  if (size === 0) return '0 B';

  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  const index = Math.min(Math.floor(Math.log(size) / Math.log(1024)), units.length - 1);
  const formatted = size / Math.pow(1024, index);
  return `${formatted >= 100 ? formatted.toFixed(0) : formatted.toFixed(1)} ${units[index]}`;
}

function getStableNodeKey(node: any, fallback: string): string {
  if (!node || typeof node !== 'object') {
    return fallback;
  }

  const candidates: string[] = [];

  if (node.ip && node.port) {
    candidates.push(`ip-${node.ip}-${node.port}`);
  }
  if (node.ip) {
    candidates.push(`ip-${node.ip}`);
  }
  if (node.hostname && node.port) {
    candidates.push(`host-${node.hostname}-${node.port}`);
  }
  if (node.hostname) {
    candidates.push(`host-${node.hostname}`);
  }
  if (node.name) {
    candidates.push(`name-${node.name}`);
  }
  if (node.id) {
    candidates.push(`id-${node.id}`);
  }

  const uniqueCandidates = Array.from(new Set(candidates.filter(Boolean)));
  return uniqueCandidates[0] || fallback;
}

function StatusBadge({ status }: { status: string }) {
  const statusLower = (status || '').toLowerCase();
  const statusColors: any = {
    ready: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    running: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    healthy: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    active: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    provisioning: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
    pending: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
    creating: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
    failed: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
    error: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
    stopped: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
    repairing: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
    warning: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
    degraded: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
    paused: 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400',
  };
  return (
    <span className={`rounded-full px-2 py-1 text-xs font-semibold ${statusColors[statusLower] || 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400'}`}>
      {status?.toUpperCase() || 'UNKNOWN'}
    </span>
  );
}

const JOBS_PAGE_SIZE = 50;

const JOB_STATUS_FILTER_MAP: Record<JobStatusFilter, string[]> = {
  all: [],
  active: ['running', 'in_progress', 'processing'],
  failed: ['failed', 'errored', 'error'],
  succeeded: ['succeeded', 'completed', 'success'],
  queued: ['queued', 'pending', 'waiting'],
  cancelled: ['cancelled', 'canceled'],
};

const JOB_STATUS_BADGE_STYLES: Record<string, string> = {
  succeeded: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300',
  failed: 'bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300',
  running: 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300',
  queued: 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300',
  cancelled: 'bg-gray-200 text-gray-600 dark:bg-neutral-800 dark:text-neutral-300',
  unknown: 'bg-gray-100 text-gray-600 dark:bg-neutral-800 dark:text-neutral-300',
};

function renderJobStatusBadge(status?: string | null) {
  const normalized = status?.toLowerCase?.() || 'unknown';
  const classes = JOB_STATUS_BADGE_STYLES[normalized] || JOB_STATUS_BADGE_STYLES.unknown;
  const label = normalized.replace(/_/g, ' ');

  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${classes}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      {label}
    </span>
  );
}

function MetricCard({ title, value, unit, icon: Icon, trend, color = 'blue' }: { title: string; value: string | number; unit?: string; icon: any; trend?: 'up' | 'down'; color?: string }) {
  const colorClasses: any = {
    blue: 'bg-blue-50 dark:bg-blue-950/20 border-blue-200 dark:border-blue-900/30 text-blue-600 dark:text-blue-400',
    green: 'bg-green-50 dark:bg-green-950/20 border-green-200 dark:border-green-900/30 text-green-600 dark:text-green-400',
    orange: 'bg-orange-50 dark:bg-orange-950/20 border-orange-200 dark:border-orange-900/30 text-orange-600 dark:text-orange-400',
    purple: 'bg-purple-50 dark:bg-purple-950/20 border-purple-200 dark:border-purple-900/30 text-purple-600 dark:text-purple-400',
    red: 'bg-red-50 dark:bg-red-950/20 border-red-200 dark:border-red-900/30 text-red-600 dark:text-red-400',
  };
  
  return (
    <div className="rounded-lg border bg-white p-4 dark:bg-neutral-900 dark:border-neutral-800">
      <div className="flex items-center justify-between">
        <div className="flex-1">
          <p className="text-xs font-medium text-gray-600 dark:text-neutral-400 uppercase tracking-wide">{title}</p>
          <div className="mt-2 flex items-baseline gap-2">
            <p className="text-2xl font-bold text-gray-900 dark:text-white">{value}</p>
            {unit && <span className="text-sm text-gray-500 dark:text-neutral-500">{unit}</span>}
          </div>
        </div>
        <div className={`rounded-lg p-3 ${colorClasses[color]}`}>
          <Icon className="h-5 w-5" />
        </div>
      </div>
      {trend && (
        <div className={`mt-2 flex items-center gap-1 text-xs ${trend === 'up' ? 'text-green-600 dark:text-green-400' : 'text-red-600 dark:text-red-400'}`}>
          {trend === 'up' ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
          <span>12.5% from last hour</span>
        </div>
      )}
    </div>
  );
}

type NodeMetricSnapshot = {
  cpuUsage?: number | null;
  memoryUsage?: number | null;
  diskUsage?: number | null;
  status?: 'online' | 'offline' | 'unknown';
  hasData?: boolean;
};

function NodeHealthCard({ node, nodeMetrics }: { node: any; nodeMetrics?: NodeMetricSnapshot }) {
  const metricsStatus = (nodeMetrics?.status || 'unknown') as 'online' | 'offline' | 'unknown';
  const statusStyles: Record<typeof metricsStatus, { dot: string; pulse: boolean; badge: string; badgeClass: string }> = {
    online: {
      dot: 'bg-green-500',
      pulse: true,
      badge: 'Online',
      badgeClass: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300',
    },
    offline: {
      dot: 'bg-red-500',
      pulse: false,
      badge: 'Offline',
      badgeClass: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300',
    },
    unknown: {
      dot: 'bg-gray-400',
      pulse: false,
      badge: 'Unknown',
      badgeClass: 'bg-gray-100 text-gray-600 dark:bg-neutral-800/50 dark:text-neutral-300',
    },
  };
  const statusStyle = statusStyles[metricsStatus] || statusStyles.unknown;
  const hasTelemetry = nodeMetrics?.hasData ?? (typeof nodeMetrics?.cpuUsage === 'number' || typeof nodeMetrics?.memoryUsage === 'number' || typeof nodeMetrics?.diskUsage === 'number');

  const roleColors: any = {
    primary: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
    master: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
    replica: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    standby: 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400',
    cluster_node: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
    cluster: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
  };
  
  const cpuUsage = typeof nodeMetrics?.cpuUsage === 'number' ? nodeMetrics.cpuUsage : null;
  const memoryUsage = typeof nodeMetrics?.memoryUsage === 'number' ? nodeMetrics.memoryUsage : null;
  const diskUsage = typeof nodeMetrics?.diskUsage === 'number' ? nodeMetrics.diskUsage : null;

  const formatPercent = (value: number | null) => (value === null || Number.isNaN(value) ? '—' : `${value.toFixed(1)}%`);
  const progressWidth = (value: number | null) => `${Math.min(Math.max(value ?? 0, 0), 100)}%`;
  
  return (
    <div className="rounded-lg border bg-white p-4 dark:bg-neutral-900 dark:border-neutral-800">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-3">
          <div className={`h-3 w-3 rounded-full ${statusStyle.dot} ${statusStyle.pulse ? 'animate-pulse' : ''}`} />
          <div>
            <p className="font-medium text-gray-900 dark:text-white">{node.hostname || node.ip}</p>
            <p className="text-xs text-gray-500 dark:text-neutral-400">{node.ip}</p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className={`rounded-full px-2 py-1 text-xs font-semibold ${roleColors[node.role] || roleColors.standby}`}>
            {node.role || 'unknown'}
          </span>
          <span className={`rounded-full px-2 py-1 text-xs font-semibold ${statusStyle.badgeClass}`}>
            {statusStyle.badge}
          </span>
        </div>
      </div>
      
      <div className="space-y-2 text-sm">
        <div className="flex items-center justify-between">
          <span className="text-gray-600 dark:text-neutral-400">CPU</span>
          <div className="w-2/3 bg-gray-200 rounded-full h-2 dark:bg-neutral-700">
            <div className="bg-blue-600 h-2 rounded-full transition-all duration-300" style={{ width: progressWidth(cpuUsage) }}></div>
          </div>
          <span className="text-gray-900 dark:text-white">{formatPercent(cpuUsage)}</span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-gray-600 dark:text-neutral-400">Memory</span>
          <div className="w-2/3 bg-gray-200 rounded-full h-2 dark:bg-neutral-700">
            <div className="bg-purple-600 h-2 rounded-full transition-all duration-300" style={{ width: progressWidth(memoryUsage) }}></div>
          </div>
          <span className="text-gray-900 dark:text-white">{formatPercent(memoryUsage)}</span>
        </div>
        <div className="flex items-center justify-between">
          <span className="text-gray-600 dark:text-neutral-400">Disk</span>
          <div className="w-2/3 bg-gray-200 rounded-full h-2 dark:bg-neutral-700">
            <div className="bg-orange-600 h-2 rounded-full transition-all duration-300" style={{ width: progressWidth(diskUsage) }}></div>
          </div>
          <span className="text-gray-900 dark:text-white">{formatPercent(diskUsage)}</span>
        </div>
        {!hasTelemetry && node.role !== 'pgbouncer' && node.role !== 'haproxy' && node.role !== 'load_balancer' && (
          <p className="text-xs text-gray-500 dark:text-neutral-400 italic">
            No telemetry received from exporter
          </p>
        )}
      </div>
    </div>
  );
}

function QueryMonitorPanel({
  stats,
  isLoading,
  isFetching,
  numberFormatter,
  lastUpdatedText,
  onRefresh,
  topQueries,
  topQueriesError,
  topQueriesLastUpdatedText,
  topQueriesLimit,
  onTopQueriesLimitChange,
  onRefreshTopQueries,
  isLoadingTopQueries,
  isFetchingTopQueries,
  queryOutliers,
  queryOutliersError,
  queryOutliersLastUpdatedText,
  isLoadingQueryOutliers,
  isFetchingQueryOutliers,
  onRefreshQueryOutliers,
  outlierMinSamples,
  onOutlierMinSamplesChange,
  outlierSigmaThreshold,
  onOutlierSigmaChange,
  defaultSamplingIntervalMs,
  queryMonitorSettingsForm,
  queryMonitorSettingsDefaults,
  onQueryMonitorSettingsFieldChange,
  onQueryMonitorSettingsReset,
  onQueryMonitorSettingsSave,
  isQueryMonitorSettingsDirty,
  isSavingQueryMonitorSettings,
  isLoadingQueryMonitorSettings,
  isFetchingQueryMonitorSettings,
}: {
  stats: QueryMonitorStats;
  isLoading: boolean;
  isFetching: boolean;
  numberFormatter: Intl.NumberFormat;
  lastUpdatedText: string | null;
  onRefresh: () => void;
  topQueries: QueryMonitorTopQuery[];
  topQueriesError: string;
  topQueriesLastUpdatedText: string | null;
  topQueriesLimit: number;
  onTopQueriesLimitChange: (value: number) => void;
  onRefreshTopQueries: () => void;
  isLoadingTopQueries: boolean;
  isFetchingTopQueries: boolean;
  queryOutliers: QueryOutlier[];
  queryOutliersError: string;
  queryOutliersLastUpdatedText: string | null;
  isLoadingQueryOutliers: boolean;
  isFetchingQueryOutliers: boolean;
  onRefreshQueryOutliers: () => void;
  outlierMinSamples: number;
  onOutlierMinSamplesChange: (value: number) => void;
  outlierSigmaThreshold: number;
  onOutlierSigmaChange: (value: number) => void;
  defaultSamplingIntervalMs?: number;
  queryMonitorSettingsForm: QueryMonitorSettings | null;
  queryMonitorSettingsDefaults?: QueryMonitorSettings;
  onQueryMonitorSettingsFieldChange: <K extends keyof QueryMonitorSettings>(key: K, value: QueryMonitorSettings[K]) => void;
  onQueryMonitorSettingsReset: () => void;
  onQueryMonitorSettingsSave: () => void;
  isQueryMonitorSettingsDirty: boolean;
  isSavingQueryMonitorSettings: boolean;
  isLoadingQueryMonitorSettings: boolean;
  isFetchingQueryMonitorSettings: boolean;
}) {
  const { instances, aggregates } = stats;
  const [activeView, setActiveView] = React.useState<'connections' | 'top_queries' | 'query_outliers' | 'settings'>('connections');
  const [selectedInstance, setSelectedInstance] = React.useState<string>('all');
  const [refreshInterval, setRefreshInterval] = React.useState<string>('30000');
  const [expandedQueries, setExpandedQueries] = React.useState<Record<string, boolean>>({});
  type TopQuerySortKey = 'calls' | 'mean_exec_time' | 'total_exec_time' | 'total_exec_time_pct' | 'rows';
  const [topQueriesSort, setTopQueriesSort] = React.useState<{ key: TopQuerySortKey; direction: 'asc' | 'desc' }>({
    key: 'total_exec_time',
    direction: 'desc',
  });

  const samplingIntervalOptions = React.useMemo(
    () => [
      { value: 5000, label: 'Every 5 seconds' },
      { value: 10000, label: 'Every 10 seconds' },
      { value: 15000, label: 'Every 15 seconds' },
      { value: 30000, label: 'Every 30 seconds' },
      { value: 60000, label: 'Every 1 minute' },
      { value: 300000, label: 'Every 5 minutes' },
    ],
    [],
  );

  const topQueryLimitOptions = React.useMemo(() => [10, 25, 50, 100], []);
  const compactNumberFormatter = React.useMemo(
    () =>
      new Intl.NumberFormat('en', {
        notation: 'compact',
        maximumFractionDigits: 1,
      }),
    []
  );

  React.useEffect(() => {
    if (typeof defaultSamplingIntervalMs === 'number') {
      setRefreshInterval(String(defaultSamplingIntervalMs));
    }
  }, [defaultSamplingIntervalMs]);

  const sortedTopQueries = React.useMemo(() => {
    const copy = [...topQueries];
    const getNumericValue = (item: QueryMonitorTopQuery, key: TopQuerySortKey): number => {
      switch (key) {
        case 'calls':
          return item.calls;
        case 'mean_exec_time':
          return item.mean_exec_time;
        case 'total_exec_time':
          return item.total_exec_time;
        case 'total_exec_time_pct':
          return item.total_exec_time_pct;
        case 'rows':
          return item.rows;
        default:
          return 0;
      }
    };
    const { key, direction } = topQueriesSort;
    copy.sort((a, b) => {
      const aValue = getNumericValue(a, key);
      const bValue = getNumericValue(b, key);
      if (Number.isNaN(aValue) && Number.isNaN(bValue)) return 0;
      if (Number.isNaN(aValue)) return direction === 'asc' ? -1 : 1;
      if (Number.isNaN(bValue)) return direction === 'asc' ? 1 : -1;
      if (aValue === bValue) return 0;
      return direction === 'asc' ? aValue - bValue : bValue - aValue;
    });
    return copy;
  }, [topQueries, topQueriesSort]);

  const handleTopQuerySort = React.useCallback((column: TopQuerySortKey) => {
    setTopQueriesSort((previous) => {
      if (previous.key === column) {
        return {
          key: column,
          direction: previous.direction === 'asc' ? 'desc' : 'asc',
        };
      }
      return {
        key: column,
        direction: column === 'total_exec_time' ? 'desc' : 'desc',
      };
    });
  }, []);

  const renderTopQuerySortIcon = React.useCallback(
    (column: TopQuerySortKey) => {
      if (topQueriesSort.key !== column) {
        return <ArrowUpDown className="h-3 w-3 text-gray-400 dark:text-neutral-500" aria-hidden="true" />;
      }
      return topQueriesSort.direction === 'asc' ? (
        <ArrowUp className="h-3 w-3 text-purple-600 dark:text-purple-300" aria-hidden="true" />
      ) : (
        <ArrowDown className="h-3 w-3 text-purple-600 dark:text-purple-300" aria-hidden="true" />
      );
    },
    [topQueriesSort],
  );

  const filteredInstances = React.useMemo(() => {
    if (selectedInstance === 'all') return instances;
    return instances.filter((instance) => instance.instance === selectedInstance);
  }, [instances, selectedInstance]);

  const aggregatesForView = React.useMemo<QueryMonitorAggregates>(() => {
    if (selectedInstance === 'all') return aggregates;
    if (!filteredInstances.length) {
      return {
        tps: 0,
        selectPerSec: 0,
        insertPerSec: 0,
        updatePerSec: 0,
        deletePerSec: 0,
        totalQueriesPerSec: 0,
        slowQueriesPerSec: 0,
        connections: 0,
        activeConnections: 0,
        maxConnections: 0,
        avgCacheHitRatio: null,
        maxReplicationLag: null,
      };
    }

    const seed = filteredInstances.reduce(
      (acc, instance) => {
        acc.tps += instance.tps;
        acc.selectPerSec += instance.selectPerSec;
        acc.insertPerSec += instance.insertPerSec;
        acc.updatePerSec += instance.updatePerSec;
        acc.deletePerSec += instance.deletePerSec;
        acc.totalQueriesPerSec += instance.totalQueriesPerSec;
        acc.slowQueriesPerSec += instance.slowQueriesPerSec;
        acc.connections += instance.connections;
        acc.activeConnections += instance.activeConnections;
        acc.maxConnections += instance.maxConnections;
        if (instance.cacheHitRatio !== null) {
          acc.cacheHitSum += instance.cacheHitRatio;
          acc.cacheHitCount += 1;
        }
        if (instance.replicationLag !== null) {
          if (acc.maxReplicationLag === null || instance.replicationLag > acc.maxReplicationLag) {
            acc.maxReplicationLag = instance.replicationLag;
          }
        }
        return acc;
      },
      {
        tps: 0,
        selectPerSec: 0,
        insertPerSec: 0,
        updatePerSec: 0,
        deletePerSec: 0,
        totalQueriesPerSec: 0,
        slowQueriesPerSec: 0,
        connections: 0,
        activeConnections: 0,
        maxConnections: 0,
        cacheHitSum: 0,
        cacheHitCount: 0,
        maxReplicationLag: null as number | null,
      }
    );

    return {
      tps: seed.tps,
      selectPerSec: seed.selectPerSec,
      insertPerSec: seed.insertPerSec,
      updatePerSec: seed.updatePerSec,
      deletePerSec: seed.deletePerSec,
      totalQueriesPerSec: seed.totalQueriesPerSec,
      slowQueriesPerSec: seed.slowQueriesPerSec,
      connections: seed.connections,
      activeConnections: seed.activeConnections,
      maxConnections: seed.maxConnections,
      avgCacheHitRatio: seed.cacheHitCount > 0 ? seed.cacheHitSum / seed.cacheHitCount : null,
      maxReplicationLag: seed.maxReplicationLag,
    };
  }, [aggregates, filteredInstances, selectedInstance]);

  const refreshIntervalLabel = React.useMemo(() => {
    const ms = Number(refreshInterval);
    if (!Number.isFinite(ms) || ms <= 0) return 'Manual';
    if (ms < 1000) return `${ms} ms`;
    if (ms < 60000) return `${Math.round(ms / 1000)} sec`;
    return `${(ms / 60000).toFixed(1)} min`;
  }, [refreshInterval]);

  React.useEffect(() => {
    const ms = Number(refreshInterval);
    if (!Number.isFinite(ms) || ms <= 0) {
      return;
    }

    const timer = setInterval(() => {
      onRefresh();
    }, ms);

    return () => clearInterval(timer);
  }, [refreshInterval, onRefresh]);

  if (isLoading) {
    return (
      <div className="flex min-h-[220px] flex-col items-center justify-center rounded-lg border border-dashed border-gray-300 bg-gray-50 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
        <Loader2 className="mb-3 h-6 w-6 animate-spin text-purple-500" />
        <p>Collecting query monitor metrics…</p>
      </div>
    );
  }

  if (!instances.length) {
    return (
      <div className="flex min-h-[220px] flex-col items-center justify-center rounded-lg border border-dashed border-gray-300 bg-gray-50 px-6 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
        <p className="max-w-xl">
          Query monitor metrics are not currently available. Ensure postgres_exporter is deployed with query statistics enabled and that Prometheus is scraping{' '}
          <code className="rounded bg-purple-100 px-1 py-0.5 text-xs text-purple-700 dark:bg-purple-900/30 dark:text-purple-200">pg_stat_database</code> metrics.
        </p>
      </div>
    );
  }

  const cacheHitValue = aggregatesForView.avgCacheHitRatio !== null ? (aggregatesForView.avgCacheHitRatio * 100).toFixed(1) : 'N/A';
  const cacheHitUnit = aggregatesForView.avgCacheHitRatio !== null ? '%' : undefined;
  const slowQueriesValue = aggregatesForView.slowQueriesPerSec.toFixed(2);
  const maxReplicationLagValue = aggregatesForView.maxReplicationLag !== null ? aggregatesForView.maxReplicationLag.toFixed(2) : '0.00';

  const handleCopyQuery = React.useCallback((query: string | null) => {
    if (!query) {
      toast.warning('Query text is empty');
      return;
    }
    if (typeof navigator === 'undefined' || !navigator.clipboard) {
      toast.error('Clipboard API not available');
      return;
    }
    navigator.clipboard
      .writeText(query)
      .then(() => {
        toast.success('Query copied to clipboard');
      })
      .catch(() => {
        toast.error('Failed to copy query');
      });
  }, []);

  const toggleQueryExpansion = React.useCallback((key: string) => {
    setExpandedQueries((previous) => ({
      ...previous,
      [key]: !previous[key],
    }));
  }, []);

  React.useEffect(() => {
    setExpandedQueries({});
  }, [topQueries, queryOutliers]);

  const viewItems = [
    { key: 'connections', label: 'DB connections', description: 'Session activity and workload per instance' },
    { key: 'top_queries', label: 'Top queries', description: 'High-impact statements ranked by total time' },
    { key: 'query_outliers', label: 'Query outliers', description: 'Detect regressions and unusual executions' },
    { key: 'settings', label: 'Settings', description: 'Sampling, retention, and integration controls' },
  ] as const;

  return (
    <div className="flex flex-col gap-6 lg:grid lg:grid-cols-[15rem,1fr]">
      <div className="flex flex-row overflow-x-auto rounded-xl border border-gray-200 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-900/40 lg:flex-col lg:overflow-visible lg:self-start">
        <nav className="flex w-full flex-row gap-2 lg:flex-col">
          {viewItems.map((item) => {
            const isActive = activeView === item.key;
            return (
              <button
                key={item.key}
                onClick={() => setActiveView(item.key)}
                className={clsx(
                  'flex-1 rounded-lg px-3 py-2 text-left text-sm transition lg:flex-none',
                  isActive
                    ? 'bg-white text-purple-600 shadow-sm ring-1 ring-purple-500/40 dark:bg-neutral-900 dark:text-purple-300'
                    : 'text-gray-600 hover:bg-white/80 dark:text-neutral-300 dark:hover:bg-neutral-800'
                )}
              >
                <div className="font-semibold">{item.label}</div>
                <div className="mt-0.5 text-xs text-gray-500 dark:text-neutral-500">{item.description}</div>
              </button>
            );
          })}
        </nav>
      </div>

      <div className="flex-1 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
              {viewItems.find((item) => item.key === activeView)?.label || 'Query monitor'}
            </h3>
            <p className="text-sm text-gray-600 dark:text-neutral-400">
              {viewItems.find((item) => item.key === activeView)?.description}
            </p>
          </div>
          <div className="flex items-center gap-3 text-xs text-gray-500 dark:text-neutral-400">
            <span>{instances.length} instance{instances.length === 1 ? '' : 's'}</span>
            {lastUpdatedText && (
              <>
                <span className="text-gray-300 dark:text-neutral-700">•</span>
                <span>Updated {lastUpdatedText}</span>
              </>
            )}
            {isFetching && (
              <span className="inline-flex items-center gap-1 text-purple-600 dark:text-purple-300">
                <Loader2 className="h-3 w-3 animate-spin" />
                Refreshing…
              </span>
            )}
          </div>
        </div>

        {activeView === 'connections' && (
          <>
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex items-center gap-2 text-sm font-medium text-gray-600 dark:text-neutral-300">
                <span>Instance</span>
                <select
                  value={selectedInstance}
                  onChange={(event) => setSelectedInstance(event.target.value)}
                  className="rounded-full border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:border-purple-300 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                >
                  <option value="all">All</option>
                  {instances.map((instance) => (
                    <option key={instance.instance} value={instance.instance}>
                      {instance.instance}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-center gap-2 text-sm font-medium text-gray-600 dark:text-neutral-300">
                <span>Auto refresh</span>
                <select
                  value={refreshInterval}
                  onChange={(event) => setRefreshInterval(event.target.value)}
                  className="rounded-full border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:border-purple-300 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                >
                  <option value="0">Manual</option>
                  <option value="5000">5 sec</option>
                  <option value="15000">15 sec</option>
                  <option value="30000">30 sec</option>
                  <option value="60000">1 min</option>
                </select>
                <span className="text-xs text-gray-400 dark:text-neutral-500">{refreshIntervalLabel}</span>
              </div>
              <div className="ml-auto flex items-center gap-2">
                <button
                  onClick={onRefresh}
                  disabled={isFetching}
                  className={clsx(
                    'inline-flex items-center gap-2 rounded-full border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 shadow-sm transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300',
                    isFetching && 'cursor-progress opacity-80'
                  )}
                >
                  <RefreshCw className={clsx('h-4 w-4', isFetching && 'animate-spin')} />
                  <span>Refresh</span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
              <MetricCard
                title="Total TPS"
                value={aggregatesForView.tps.toFixed(2)}
                icon={Zap}
                color="purple"
              />
              <MetricCard
                title="Total Queries /s"
                value={aggregatesForView.totalQueriesPerSec.toFixed(2)}
                unit="/s"
                icon={ArrowUpDown}
                color="blue"
              />
              <MetricCard
                title="Active Connections"
                value={aggregatesForView.activeConnections.toFixed(0)}
                unit={`/ ${numberFormatter.format(Math.round(aggregatesForView.connections))}`}
                icon={Users}
                color="green"
              />
              <MetricCard
                title="Avg Cache Hit Ratio"
                value={cacheHitValue}
                unit={cacheHitUnit}
                icon={CheckCircle2}
                color="orange"
              />
              <MetricCard
                title="Slow Queries"
                value={slowQueriesValue}
                unit="/s"
                icon={AlertTriangle}
                color="red"
              />
              <MetricCard
                title="Max Replication Lag"
                value={maxReplicationLagValue}
                unit="s"
                icon={Clock}
                color="orange"
              />
            </div>

            <div className="space-y-4">
                  {filteredInstances.map((instance) => {
                    const status =
                      instance.status?.toLowerCase() === 'running'
                        ? 'running'
                        : instance.status?.toLowerCase() === 'stopped'
                          ? 'stopped'
                          : 'unknown';
                    const statusClasses = clsx(
                      'inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold uppercase',
                      status === 'running'
                        ? 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300'
                        : status === 'stopped'
                          ? 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300'
                          : 'bg-gray-200 text-gray-600 dark:bg-neutral-800 dark:text-neutral-300'
                    );
                    const connectionsUsage = instance.connectionsUsagePct ?? 0;
                    const cacheHitDisplay = instance.cacheHitRatio !== null ? `${(instance.cacheHitRatio * 100).toFixed(1)}%` : 'N/A';
                    const replicationLagDisplay = instance.replicationLag !== null ? instance.replicationLag.toFixed(2) : '—';

                const metricCards = [
                  { label: 'TPS', value: instance.tps.toFixed(2) },
                  { label: 'Select/s', value: instance.selectPerSec.toFixed(2) },
                  { label: 'Insert/s', value: instance.insertPerSec.toFixed(2) },
                  { label: 'Update/s', value: instance.updatePerSec.toFixed(2) },
                  { label: 'Delete/s', value: instance.deletePerSec.toFixed(2) },
                  { label: 'Slow/s', value: instance.slowQueriesPerSec.toFixed(2) },
                  { label: 'Max connections', value: instance.maxConnections > 0 ? numberFormatter.format(Math.round(instance.maxConnections)) : '—' },
                  { label: 'Cache hit', value: cacheHitDisplay },
                  { label: 'Replication lag (s)', value: replicationLagDisplay },
                ];

                    return (
                  <div
                    key={instance.instance}
                    className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900/40"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="font-mono text-sm font-semibold text-gray-900 dark:text-white">{instance.instance}</div>
                          <div className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                            Total queries: {instance.totalQueriesPerSec.toFixed(2)} /s
                          </div>
                      </div>
                          <span className={statusClasses}>{instance.status?.toUpperCase() || 'UNKNOWN'}</span>
                    </div>

                    <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                      <div className="rounded-lg border border-gray-100 bg-gray-50 p-3 text-sm dark:border-neutral-800 dark:bg-neutral-900/50">
                        <div className="text-xs uppercase text-gray-500 dark:text-neutral-400">Active / Total</div>
                        <div className="mt-1 font-mono text-sm text-gray-900 dark:text-white">
                              {numberFormatter.format(Math.round(instance.activeConnections))}/{numberFormatter.format(Math.round(instance.connections))}
                        </div>
                            {instance.maxConnections > 0 && (
                          <div className="mt-2 flex items-center gap-2">
                            <div className="h-1.5 w-full rounded-full bg-gray-200 dark:bg-neutral-700">
                                  <div
                                    className="h-full rounded-full bg-purple-500"
                                    style={{ width: `${Math.min(100, Math.max(0, connectionsUsage))}%` }}
                                  />
                                </div>
                                <span className="text-xs text-gray-500 dark:text-neutral-400">
                                  {Math.min(100, Math.max(0, connectionsUsage)).toFixed(0)}%
                                </span>
                              </div>
                            )}
                          </div>

                      {metricCards.map((metric) => (
                        <div
                          key={metric.label}
                          className="rounded-lg border border-gray-100 bg-gray-50 p-3 text-sm dark:border-neutral-800 dark:bg-neutral-900/50"
                        >
                          <div className="text-xs uppercase text-gray-500 dark:text-neutral-400">{metric.label}</div>
                          <div className="mt-1 font-mono text-sm text-gray-900 dark:text-white">{metric.value}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                    );
                  })}
            </div>
          </>
        )}

        {activeView === 'top_queries' && (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-gray-200 bg-white px-4 py-3 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-300">
                <span>Top</span>
                <select
                  value={topQueriesLimit}
                  onChange={(event) => onTopQueriesLimitChange(Number(event.target.value))}
                  className="rounded-full border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:border-purple-300 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                >
                  {[10, 25, 50, 100].map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
                <span>queries</span>
              </div>
              <div className="flex items-center gap-2 text-xs text-gray-500 dark:text-neutral-400">
                {topQueriesLastUpdatedText && (
                  <>
                    <span className="hidden text-gray-300 dark:text-neutral-700 sm:inline">•</span>
                    <span>Updated {topQueriesLastUpdatedText}</span>
                  </>
                )}
                <span className="hidden text-gray-300 dark:text-neutral-700 sm:inline">•</span>
                <span>{topQueries.length} rows</span>
                {(isFetchingTopQueries || isLoadingTopQueries) && (
                  <span className="inline-flex items-center gap-1 text-purple-600 dark:text-purple-300">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Refreshing…
                  </span>
                )}
              </div>
              <div className="ml-auto flex items-center gap-2">
                <button
                  onClick={onRefreshTopQueries}
                  disabled={isFetchingTopQueries || isLoadingTopQueries}
                  className={clsx(
                    'inline-flex items-center gap-2 rounded-full border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 shadow-sm transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300',
                    (isFetchingTopQueries || isLoadingTopQueries) && 'cursor-progress opacity-80'
                  )}
                >
                  <RefreshCw className={clsx('h-4 w-4', (isFetchingTopQueries || isLoadingTopQueries) && 'animate-spin')} />
                  <span>Refresh</span>
                </button>
              </div>
            </div>

            {topQueriesError && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/40 dark:text-rose-200">
                <strong className="font-semibold">Warning:</strong> {topQueriesError}
              </div>
            )}

            {isLoadingTopQueries ? (
              <div className="flex min-h-[220px] flex-col items-center justify-center rounded-lg border border-dashed border-gray-300 bg-gray-50 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
                <Loader2 className="mb-3 h-6 w-6 animate-spin text-purple-500" />
                <p>Fetching top queries…</p>
              </div>
            ) : sortedTopQueries.length > 0 ? (
              <div className="overflow-x-auto rounded-xl border border-gray-200 dark:border-neutral-800">
                <table className="w-full table-fixed divide-y divide-gray-200 text-sm dark:divide-neutral-800">
                  <thead className="bg-gray-50 dark:bg-neutral-900/60">
                    <tr className="text-xs uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      <th className="px-3 py-3 text-left font-semibold w-10">#</th>
                      <th className="px-3 py-3 text-left font-semibold lg:w-[32%] xl:w-[36%]">Query</th>
                      <th className="px-3 py-3 text-right font-semibold hidden md:table-cell">
                        <button
                          type="button"
                          onClick={() => handleTopQuerySort('calls')}
                          className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-gray-500 transition hover:text-purple-600 dark:text-neutral-400 dark:hover:text-purple-300"
                        >
                          <span>Calls</span>
                          {renderTopQuerySortIcon('calls')}
                        </button>
                      </th>
                      <th className="px-3 py-3 text-right font-semibold hidden lg:table-cell">
                        <button
                          type="button"
                          onClick={() => handleTopQuerySort('mean_exec_time')}
                          className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-gray-500 transition hover:text-purple-600 dark:text-neutral-400 dark:hover:text-purple-300"
                        >
                          <span>Mean (ms)</span>
                          {renderTopQuerySortIcon('mean_exec_time')}
                        </button>
                      </th>
                      <th className="px-3 py-3 text-right font-semibold hidden lg:table-cell">
                        <button
                          type="button"
                          onClick={() => handleTopQuerySort('total_exec_time')}
                          className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-gray-500 transition hover:text-purple-600 dark:text-neutral-400 dark:hover:text-purple-300"
                        >
                          <span>Total (ms)</span>
                          {renderTopQuerySortIcon('total_exec_time')}
                        </button>
                      </th>
                      <th className="px-3 py-3 text-right font-semibold hidden xl:table-cell">
                        <button
                          type="button"
                          onClick={() => handleTopQuerySort('total_exec_time_pct')}
                          className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-gray-500 transition hover:text-purple-600 dark:text-neutral-400 dark:hover:text-purple-300"
                        >
                          <span>% Total</span>
                          {renderTopQuerySortIcon('total_exec_time_pct')}
                        </button>
                      </th>
                      <th className="px-3 py-3 text-right font-semibold hidden xl:table-cell">
                        <button
                          type="button"
                          onClick={() => handleTopQuerySort('rows')}
                          className="inline-flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-gray-500 transition hover:text-purple-600 dark:text-neutral-400 dark:hover:text-purple-300"
                        >
                          <span>Rows</span>
                          {renderTopQuerySortIcon('rows')}
                        </button>
                      </th>
                      <th className="px-3 py-3 text-left font-semibold hidden md:table-cell">DB / User</th>
                      <th className="px-3 py-3 text-right font-semibold hidden 2xl:table-cell">Cache</th>
                      <th className="px-3 py-3 text-right font-semibold hidden 2xl:table-cell">WAL</th>
                      <th className="px-3 py-3 text-right font-semibold hidden md:table-cell">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
                    {sortedTopQueries.map((item, index) => {
                      const rowKey = `${item.queryid || 'query'}-${index}`;
                      const isExpanded = expandedQueries[rowKey] ?? false;
                      const formattedCalls = numberFormatter.format(Math.round(item.calls));
                      const formattedWal = compactNumberFormatter.format(Math.round(item.wal_bytes));
                      return (
                        <tr key={rowKey} className="bg-white transition hover:bg-gray-50 dark:bg-neutral-900 dark:hover:bg-neutral-800/60">
                        <td className="px-3 py-3 align-top text-xs text-gray-500 dark:text-neutral-400">{index + 1}</td>
                        <td className="px-3 py-3 align-top text-left">
                            <div className="flex flex-col gap-2">
                              <div
                                className={clsx(
                                  'relative rounded-lg border border-gray-100 bg-gray-50 px-3 py-2 font-mono text-xs leading-relaxed text-gray-700 shadow-inner dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200',
                                  isExpanded ? 'max-h-64 overflow-auto pr-3' : 'max-h-32 overflow-hidden pr-3'
                                )}
                              >
                                <pre className="whitespace-pre-wrap break-words">{item.query || '—'}</pre>
                                {!isExpanded && (
                                  <div className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-gray-50 to-transparent dark:from-neutral-900" />
                                )}
                              </div>
                              <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-gray-500 dark:text-neutral-400 md:hidden">
                                <span>Calls {formattedCalls}</span>
                                <span>Mean {item.mean_exec_time.toFixed(1)} ms</span>
                                <span>Total {item.total_exec_time.toFixed(1)} ms</span>
                                <span>% {item.total_exec_time_pct.toFixed(1)}</span>
                                <span>Rows {item.rows.toFixed(0)}</span>
                                <span>Cache {item.cache_hit_ratio !== null ? `${(item.cache_hit_ratio * 100).toFixed(0)}%` : '—'}</span>
                                <span>WAL {formattedWal}</span>
                              </div>
                              <div className="flex flex-wrap gap-2 md:hidden">
                                <button
                                  className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs font-medium text-gray-700 transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300"
                                  onClick={() => handleCopyQuery(item.query)}
                                >
                                  <Copy className="h-3.5 w-3.5" />
                                  Copy
                                </button>
                                <button
                                  className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs font-medium text-gray-700 transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300"
                                  onClick={() => toggleQueryExpansion(rowKey)}
                                >
                                  {isExpanded ? 'Collapse' : 'Expand'}
                                </button>
                              </div>
                          </div>
                        </td>
                          <td className="hidden px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white md:table-cell">
                            {formattedCalls}
                          </td>
                          <td className="hidden px-3 py-3 align-top text-right font-mono text-xs text-gray-900 dark:text-white lg:table-cell">
                            {item.mean_exec_time.toFixed(2)}
                          </td>
                          <td className="hidden px-3 py-3 align-top text-right font-mono text-xs text-gray-900 dark:text-white lg:table-cell">
                            {item.total_exec_time.toFixed(2)}
                          </td>
                          <td className="hidden px-3 py-3 align-top text-right font-mono text-xs text-gray-900 dark:text-white xl:table-cell">
                            {item.total_exec_time_pct.toFixed(2)}%
                          </td>
                          <td className="hidden px-3 py-3 align-top text-right font-mono text-xs text-gray-900 dark:text-white xl:table-cell">
                            {item.rows.toFixed(0)}
                          </td>
                          <td className="hidden px-3 py-3 align-top text-left text-xs text-gray-600 dark:text-neutral-300 md:table-cell">
                          <div>{item.database || '—'}</div>
                          <div className="text-xs text-gray-400 dark:text-neutral-500">{item.username || '—'}</div>
                        </td>
                          <td className="hidden px-3 py-3 align-top text-right font-mono text-xs text-gray-900 dark:text-white 2xl:table-cell">
                          {item.cache_hit_ratio !== null ? `${(item.cache_hit_ratio * 100).toFixed(1)}%` : '—'}
                        </td>
                          <td className="hidden px-3 py-3 align-top text-right font-mono text-xs text-gray-900 dark:text-white 2xl:table-cell">
                            {formattedWal}
                        </td>
                          <td className="hidden px-3 py-3 align-top text-right text-sm md:table-cell">
                            <div className="flex flex-col items-end gap-2">
                          <button
                            className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs font-medium text-gray-700 transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300"
                            onClick={() => handleCopyQuery(item.query)}
                          >
                            <Copy className="h-3.5 w-3.5" />
                            Copy
                          </button>
                              <button
                                className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs font-medium text-gray-700 transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300"
                                onClick={() => toggleQueryExpansion(rowKey)}
                              >
                                {isExpanded ? 'Collapse' : 'Expand'}
                              </button>
                            </div>
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-gray-300 bg-gray-50 p-6 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
                <p className="max-w-xl mx-auto">
                  No query statistics have been recorded yet. Execute some SQL statements or reduce the sampling interval to populate this view.
                </p>
              </div>
            )}
          </div>
        )}

        {activeView === 'query_outliers' && (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-gray-200 bg-white px-4 py-3 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-300">
                <span>Min samples</span>
                <select
                  value={outlierMinSamples}
                  onChange={(event) => onOutlierMinSamplesChange(Number(event.target.value))}
                  className="rounded-full border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:border-purple-300 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                >
                  {[50, 100, 200, 500].map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
            </div>
              <div className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-300">
                <span>Sigma threshold</span>
                <select
                  value={outlierSigmaThreshold}
                  onChange={(event) => onOutlierSigmaChange(Number(event.target.value))}
                  className="rounded-full border border-gray-200 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:border-purple-300 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                >
                  {[1.5, 2, 2.5, 3, 3.5].map((value) => (
                    <option key={value} value={value}>
                      {value.toFixed(1)}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-center gap-2 text-xs text-gray-500 dark:text-neutral-400">
                {queryOutliersLastUpdatedText && (
                  <>
                    <span className="hidden text-gray-300 dark:text-neutral-700 sm:inline">•</span>
                    <span>Updated {queryOutliersLastUpdatedText}</span>
                  </>
                )}
                <span className="hidden text-gray-300 dark:text-neutral-700 sm:inline">•</span>
                <span>
                  {queryOutliers.length} outlier{queryOutliers.length === 1 ? '' : 's'}
                </span>
                {(isFetchingQueryOutliers) && (
                  <span className="inline-flex items-center gap-1 text-purple-600 dark:text-purple-300">
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Analysing…
                  </span>
                )}
              </div>
              <div className="ml-auto flex items-center gap-2">
                <button
                  onClick={onRefreshQueryOutliers}
                  disabled={isFetchingQueryOutliers || isLoadingQueryOutliers}
                  className={clsx(
                    'inline-flex items-center gap-2 rounded-full border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 shadow-sm transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300',
                    (isFetchingQueryOutliers || isLoadingQueryOutliers) && 'cursor-progress opacity-80'
                  )}
                >
                  <RefreshCw className={clsx('h-4 w-4', (isFetchingQueryOutliers || isLoadingQueryOutliers) && 'animate-spin')} />
                  <span>Refresh</span>
                </button>
              </div>
            </div>

            {queryOutliersError && (
              <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-900/50 dark:bg-rose-950/40 dark:text-rose-200">
                <strong className="font-semibold">Warning:</strong> {queryOutliersError}
              </div>
            )}

            {isLoadingQueryOutliers ? (
              <div className="flex min-h-[220px] flex-col items-center justify-center rounded-lg border border-dashed border-gray-300 bg-gray-50 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
                <Loader2 className="mb-3 h-6 w-6 animate-spin text-purple-500" />
                <p>Processing query statistics…</p>
              </div>
            ) : queryOutliers.length > 0 ? (
              <div className="overflow-x-auto rounded-xl border border-gray-200 dark:border-neutral-800">
                <table className="min-w-full table-fixed divide-y divide-gray-200 text-sm dark:divide-neutral-800">
                  <thead className="bg-gray-50 dark:bg-neutral-900/60">
                    <tr className="text-xs uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      <th className="px-3 py-3 text-left font-semibold">#</th>
                      <th className="px-3 py-3 text-left font-semibold w-[36%]">Query</th>
                      <th className="px-3 py-3 text-left font-semibold">Query ID</th>
                      <th className="px-3 py-3 text-right font-semibold">Δ Calls</th>
                      <th className="px-3 py-3 text-right font-semibold">Window avg (ms)</th>
                      <th className="px-3 py-3 text-right font-semibold">Baseline avg (ms)</th>
                      <th className="px-3 py-3 text-right font-semibold">Std dev (ms)</th>
                      <th className="px-3 py-3 text-right font-semibold">Z-score</th>
                      <th className="px-3 py-3 text-right font-semibold">Max (ms)</th>
                      <th className="px-3 py-3 text-right font-semibold">Rows</th>
                      <th className="px-3 py-3 text-right font-semibold">WAL bytes</th>
                      <th className="px-3 py-3 text-right font-semibold">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
                    {queryOutliers.map((item, index) => {
                      const rowKey = `outlier-${item.queryid}-${index}`;
                      const isExpanded = expandedQueries[rowKey] ?? false;
                      return (
                        <tr key={rowKey} className="bg-white transition hover:bg-gray-50 dark:bg-neutral-900 dark:hover:bg-neutral-800/60">
                          <td className="px-3 py-3 align-top text-xs text-gray-500 dark:text-neutral-400">{index + 1}</td>
                          <td className="px-3 py-3 align-top text-left w-[36%]">
                            <div
                              className={clsx(
                                'relative rounded-lg border border-gray-100 bg-gray-50 px-3 py-2 font-mono text-xs leading-relaxed text-gray-700 shadow-inner dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200',
                                isExpanded ? 'max-h-64 overflow-auto pr-3' : 'max-h-32 overflow-hidden pr-3'
                              )}
                            >
                              <pre className="whitespace-pre-wrap break-words">{item.query || '—'}</pre>
                              {!isExpanded && (
                                <div className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-gray-50 to-transparent dark:from-neutral-900" />
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-3 align-top font-mono text-xs text-gray-500 dark:text-neutral-400">{item.queryid}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white">{numberFormatter.format(item.delta_calls)}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white">{item.mean_exec_time_window_ms.toFixed(2)}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white">{item.baseline_mean_exec_time_ms.toFixed(2)}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white">{item.baseline_stddev_ms.toFixed(2)}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-rose-600 dark:text-rose-300">{item.z_score.toFixed(2)}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white">{item.max_exec_time_ms.toFixed(2)}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white">{item.rows.toFixed(0)}</td>
                          <td className="px-3 py-3 align-top text-right font-mono text-sm text-gray-900 dark:text-white">{numberFormatter.format(Math.round(item.wal_bytes))}</td>
                          <td className="px-3 py-3 align-top text-right text-sm">
                            <div className="flex flex-col items-end gap-2">
                              <button
                                className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs font-medium text-gray-700 transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300"
                                onClick={() => handleCopyQuery(item.query)}
                              >
                                <Copy className="h-3.5 w-3.5" />
                                Copy
                              </button>
                              <button
                                className="inline-flex items-center gap-1 rounded-full border border-gray-200 bg-white px-3 py-1 text-xs font-medium text-gray-700 transition hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300"
                                onClick={() => toggleQueryExpansion(rowKey)}
                              >
                                {isExpanded ? 'Collapse' : 'Expand'}
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
            <div className="rounded-xl border border-dashed border-gray-300 bg-gray-50 p-6 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
              <p className="max-w-xl mx-auto">
                  No query regressions detected for the selected window. Increase traffic on the database or lower the detection threshold to surface potential anomalies.
              </p>
            </div>
            )}
          </div>
        )}

        {activeView === 'settings' && (
          <div className="space-y-6">
            <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                <div>
              <h4 className="text-base font-semibold text-gray-900 dark:text-white">Collector configuration</h4>
                  <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
                    Tune how often query metrics are sampled, retained, and evaluated for outliers.
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <button
                    onClick={onQueryMonitorSettingsReset}
                    disabled={
                      !queryMonitorSettingsDefaults ||
                      !queryMonitorSettingsForm ||
                      isSavingQueryMonitorSettings ||
                      !isQueryMonitorSettingsDirty
                    }
                    className={clsx(
                      'inline-flex items-center gap-2 rounded-full border px-4 py-2 text-sm font-medium transition',
                      !queryMonitorSettingsDefaults ||
                        !queryMonitorSettingsForm ||
                        isSavingQueryMonitorSettings ||
                        !isQueryMonitorSettingsDirty
                        ? 'cursor-not-allowed border-gray-200 bg-gray-100 text-gray-400 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-600'
                        : 'border-gray-200 bg-white text-gray-700 hover:border-purple-300 hover:text-purple-600 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:border-purple-500 dark:hover:text-purple-300'
                    )}
                  >
                    Reset to defaults
                  </button>
                  <button
                    onClick={onQueryMonitorSettingsSave}
                    disabled={!queryMonitorSettingsForm || isSavingQueryMonitorSettings || !isQueryMonitorSettingsDirty}
                    className={clsx(
                      'inline-flex items-center gap-2 rounded-full border px-4 py-2 text-sm font-medium transition',
                      !queryMonitorSettingsForm || isSavingQueryMonitorSettings || !isQueryMonitorSettingsDirty
                        ? 'cursor-not-allowed border-purple-200 bg-purple-100 text-purple-300 dark:border-purple-900/40 dark:bg-purple-950/30 dark:text-purple-500'
                        : 'border-purple-200 bg-purple-600 text-white hover:bg-purple-500 dark:border-purple-500/40'
                    )}
                  >
                    {isSavingQueryMonitorSettings && (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    )}
                    Save changes
                  </button>
                </div>
              </div>

              <div className="mt-6">
                {isLoadingQueryMonitorSettings && !queryMonitorSettingsForm ? (
                  <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-neutral-400">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Loading query monitor settings…
                  </div>
                ) : queryMonitorSettingsForm ? (
                  <div className="space-y-6">
                    <div className="grid gap-4 sm:grid-cols-2">
                      <label className="flex flex-col gap-2 text-sm text-gray-700 dark:text-neutral-300">
                        <span className="font-medium text-gray-900 dark:text-white">Sampling interval</span>
                        <select
                          value={queryMonitorSettingsForm.sampling_interval_ms}
                          onChange={(event) =>
                            onQueryMonitorSettingsFieldChange(
                              'sampling_interval_ms',
                              Number(event.target.value)
                            )
                          }
                          className="rounded-full border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                        >
                          {samplingIntervalOptions.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                        <span className="text-xs text-gray-500 dark:text-neutral-500">
                          Controls how frequently query metrics are polled in the Query Monitor.
                        </span>
                      </label>
                      <label className="flex flex-col gap-2 text-sm text-gray-700 dark:text-neutral-300">
                        <span className="font-medium text-gray-900 dark:text-white">Default top queries limit</span>
                        <select
                          value={queryMonitorSettingsForm.top_queries_limit}
                          onChange={(event) =>
                            onQueryMonitorSettingsFieldChange(
                              'top_queries_limit',
                              Number(event.target.value)
                            )
                          }
                          className="rounded-full border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                        >
                          {topQueryLimitOptions.map((value) => (
                            <option key={value} value={value}>
                              Top {value}
                            </option>
                          ))}
                        </select>
                        <span className="text-xs text-gray-500 dark:text-neutral-500">
                          Sets the default number of statements shown in the Top queries view.
                        </span>
                      </label>
                    </div>

                    <div className="grid gap-4 sm:grid-cols-2">
                      <label className="flex flex-col gap-2 text-sm text-gray-700 dark:text-neutral-300">
                        <span className="font-medium text-gray-900 dark:text-white">Outlier minimum samples</span>
                        <input
                          type="number"
                          min={10}
                          step={10}
                          value={queryMonitorSettingsForm.outlier_min_samples}
                          onChange={(event) =>
                            onQueryMonitorSettingsFieldChange(
                              'outlier_min_samples',
                              Number(event.target.value)
                            )
                          }
                          className="rounded-full border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                        />
                        <span className="text-xs text-gray-500 dark:text-neutral-500">
                          Requires at least this many executions before a query is evaluated for regressions.
                        </span>
                      </label>
                      <label className="flex flex-col gap-2 text-sm text-gray-700 dark:text-neutral-300">
                        <span className="font-medium text-gray-900 dark:text-white">Outlier sigma threshold</span>
                        <input
                          type="number"
                          min={0.1}
                          step={0.1}
                          value={queryMonitorSettingsForm.outlier_sigma_threshold}
                          onChange={(event) =>
                            onQueryMonitorSettingsFieldChange(
                              'outlier_sigma_threshold',
                              Number(event.target.value)
                            )
                          }
                          className="rounded-full border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                        />
                        <span className="text-xs text-gray-500 dark:text-neutral-500">
                          Higher thresholds reduce sensitivity; lower thresholds surface potential regressions faster.
                        </span>
                      </label>
                    </div>

                    <div className="grid gap-4 sm:grid-cols-2">
                      <label className="flex flex-col gap-2 text-sm text-gray-700 dark:text-neutral-300">
                        <span className="font-medium text-gray-900 dark:text-white">Retention window (hours)</span>
                        <input
                          type="number"
                          min={1}
                          step={1}
                          value={queryMonitorSettingsForm.retention_hours}
                          onChange={(event) =>
                            onQueryMonitorSettingsFieldChange(
                              'retention_hours',
                              Number(event.target.value)
                            )
                          }
                          className="rounded-full border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
                        />
                        <span className="text-xs text-gray-500 dark:text-neutral-500">
                          Defines how long historic samples are retained for outlier learning.
                        </span>
                      </label>
                    </div>

                    {isFetchingQueryMonitorSettings && (
                      <div className="flex items-center gap-2 text-xs text-gray-500 dark:text-neutral-500">
                        <Loader2 className="h-3 w-3 animate-spin" />
                        Refreshing settings…
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-4 text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
                    Unable to load query monitor settings for this cluster.
                  </div>
                )}
              </div>
            </div>
            <div className="rounded-xl border border-dashed border-gray-300 bg-gray-50 p-6 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
              <p className="max-w-xl mx-auto">
                Custom alert thresholds and integration with external tracing tools will appear here once configured in the control plane.
              </p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

const relativeTimeFormatter = typeof Intl !== 'undefined'
  ? new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  : null;

function formatRelativeTime(dateInput?: string | number | Date | null) {
  if (!dateInput) return '-';
  const date = new Date(dateInput);
  if (Number.isNaN(date.getTime())) return '-';

  const diffInSeconds = Math.floor((date.getTime() - Date.now()) / 1000);
  const ranges = [
    { limit: 60, divisor: 1, unit: 'second' },
    { limit: 3600, divisor: 60, unit: 'minute' },
    { limit: 86400, divisor: 3600, unit: 'hour' },
    { limit: 604800, divisor: 86400, unit: 'day' },
    { limit: 2629800, divisor: 604800, unit: 'week' },
    { limit: 31557600, divisor: 2629800, unit: 'month' },
    { limit: Infinity, divisor: 31557600, unit: 'year' },
  ];

  for (const range of ranges) {
    if (Math.abs(diffInSeconds) < range.limit) {
      const value = Math.round(diffInSeconds / range.divisor);
      if (relativeTimeFormatter) {
        return relativeTimeFormatter.format(value, range.unit as Intl.RelativeTimeFormatUnit);
      }
      const unit = range.unit.replace(/s$/, '');
      return `${Math.abs(value)} ${unit}${Math.abs(value) === 1 ? '' : 's'} ${value <= 0 ? 'ago' : 'from now'}`;
    }
  }

  return '-';
}

function resolveNodeStatus(status?: string | null, state?: string | null) {
  const value = (status || state || 'unknown').toString().toLowerCase();
  const pretty = (status || state || 'unknown').toString().replace(/_/g, ' ');
  const titleCase = pretty.charAt(0).toUpperCase() + pretty.slice(1);
  if (['ready', 'running', 'online', 'healthy', 'operational'].includes(value)) {
    return { label: titleCase || 'Operational', color: 'text-green-600 dark:text-green-400' };
  }
  if (['failed', 'error', 'critical'].includes(value)) {
    return { label: titleCase || 'Failed', color: 'text-red-600 dark:text-red-400' };
  }
  if (['offline', 'stopped', 'inactive'].includes(value)) {
    return { label: titleCase || 'Offline', color: 'text-red-500 dark:text-red-300' };
  }
  if (['recovering', 'initializing', 'bootstrapping'].includes(value)) {
    return { label: titleCase || 'Recovering', color: 'text-orange-500 dark:text-orange-300' };
  }
  if (['shutdown', 'shutting down'].includes(value)) {
    return { label: titleCase || 'Shut Down', color: 'text-gray-500 dark:text-gray-300' };
  }
  return { label: titleCase || 'Unknown', color: 'text-gray-500 dark:text-gray-400' };
}

type NodeActionDefinition = {
  key: string;
  label: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
  tone?: 'danger' | 'warning';
  enableForStatuses?: string[];
  enableForRoles?: string[];
};

const NODE_ACTIONS: NodeActionDefinition[] = [
  {
    key: 'schedule_maintenance',
    label: 'Schedule Maintenance',
    description: 'Plan a maintenance window for this node',
    icon: Calendar,
  },
  {
    key: 'start_node',
    label: 'Start Node',
    description: 'Boot the database services on this node',
    icon: Play,
    enableForStatuses: ['stopped', 'offline', 'inactive'],
  },
  {
    key: 'promote_to_primary',
    label: 'Promote to Primary',
    description: 'Promote this replica node to become the primary',
    icon: ArrowUp,
    tone: 'warning',
    enableForRoles: ['replica', 'standby', 'secondary', 'follower'],
  },
  {
    key: 'restart_node',
    label: 'Restart Node',
    description: 'Restart database services gracefully',
    icon: RefreshCw,
  },
  {
    key: 'reboot_host',
    label: 'Reboot Host',
    description: 'Restart the underlying operating system',
    icon: Power,
    tone: 'warning',
  },
  {
    key: 'stop_node',
    label: 'Stop Node',
    description: 'Stop database services on this node',
    icon: RotateCcw,
    tone: 'warning',
  },
  {
    key: 'remove_node',
    label: 'Remove Node',
    description: 'Detach this node from the cluster',
    icon: Trash2,
    tone: 'danger',
    enableForRoles: ['replica', 'standby', 'secondary', 'follower', 'pgbouncer', 'haproxy', 'load_balancer'],
  },
];

const DB_GROWTH_RANGE_OPTIONS: Array<{ key: string; label: string }> = [
  { key: '5m', label: 'last 5 minutes' },
  { key: '30m', label: 'last 30 minutes' },
  { key: '1h', label: 'last 1 hour' },
  { key: '6h', label: 'last 6 hours' },
  { key: '24h', label: 'last 24 hours' },
  { key: '7d', label: 'last 7 days' },
  { key: '31d', label: 'last 31 days' },
];
const DEFAULT_DB_GROWTH_RANGE = '31d';

// Helper function to format replication lag
function formatReplicationLag(seconds: number): string {
  if (seconds === null || seconds === undefined) return 'N/A';
  if (seconds === 0) return '0s';
  
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = seconds % 60;
  
  const parts: string[] = [];
  if (days > 0) parts.push(`${days}d`);
  if (hours > 0) parts.push(`${hours}h`);
  if (minutes > 0) parts.push(`${minutes}m`);
  if (secs > 0 || parts.length === 0) parts.push(`${secs}s`);
  
  return parts.join(' ');
}

// MySQL Replication Status Component
function MySQLReplicationStatusContent({ clusterId }: { clusterId: string }) {
  const { data: replicationStatus, isLoading, error, refetch, isFetching } = useQuery({
    queryKey: ['mysql-replication-status', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/mysql/replication-status`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.detail || errorData.error || 'Failed to fetch replication status');
      }
      return response.json();
    },
    refetchInterval: 30000,
    staleTime: 12000,
    retry: 2,
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-8">
        <Loader2 className="h-6 w-6 animate-spin text-purple-500" />
        <span className="ml-2 text-sm text-gray-600 dark:text-neutral-400">Loading replication status...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-200">
        <strong className="font-semibold">Error:</strong> {error instanceof Error ? error.message : 'Failed to load replication status'}
      </div>
    );
  }

  if (!replicationStatus || !replicationStatus.nodes || replicationStatus.nodes.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-6 text-center text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
        <p>No replication status available</p>
      </div>
    );
  }

  const summary = replicationStatus.summary || {};
  const nodes = replicationStatus.nodes || [];
  const isGaleraCluster = Boolean(replicationStatus.is_galera);
  const galeraHealthyCount = nodes.filter(
    (n: any) => n.replication_status?.type === 'galera' && n.replication_status?.healthy,
  ).length;

  return (
    <div className="space-y-6">
      {/* Header with Refresh Button */}
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
          {isGaleraCluster ? 'Galera Cluster Status' : 'MySQL Replication Status'}
        </h3>
        <button
          onClick={() => {
            refetch();
          }}
          disabled={isFetching}
          className="inline-flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed dark:border-neutral-600 dark:bg-neutral-800 dark:text-gray-300 dark:hover:bg-neutral-700"
        >
          <RefreshCw className={clsx('h-4 w-4', isFetching && 'animate-spin')} />
          Refresh
        </button>
      </div>
      
      {/* Summary Cards */}
      {isGaleraCluster ? (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Galera Nodes</div>
            <div className="text-2xl font-semibold text-gray-900 dark:text-white">
              {summary.galera_nodes ?? nodes.length}
            </div>
          </div>
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Synced / Ready</div>
            <div className="text-2xl font-semibold text-green-600 dark:text-green-400">{galeraHealthyCount}</div>
          </div>
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Unhealthy</div>
            <div className="text-2xl font-semibold text-red-600 dark:text-red-400">
              {summary.replicas_with_errors || Math.max(0, nodes.length - galeraHealthyCount)}
            </div>
          </div>
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Topology</div>
            <div className="text-lg font-semibold text-purple-600 dark:text-purple-400">
              {replicationStatus.topology || 'galera'}
            </div>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-5 gap-4">
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Primary Nodes</div>
            <div className="text-2xl font-semibold text-gray-900 dark:text-white">{summary.primary_nodes || 0}</div>
          </div>
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Replica Nodes</div>
            <div className="text-2xl font-semibold text-gray-900 dark:text-white">{summary.replica_nodes || 0}</div>
          </div>
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Healthy Replicas</div>
            <div className="text-2xl font-semibold text-green-600 dark:text-green-400">{summary.healthy_replicas || 0}</div>
          </div>
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Replicas with Errors</div>
            <div className="text-2xl font-semibold text-red-600 dark:text-red-400">{summary.replicas_with_errors || 0}</div>
          </div>
          <div className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Replicas with Lag</div>
            <div className="text-2xl font-semibold text-yellow-600 dark:text-yellow-400">{summary.replicas_with_lag || 0}</div>
            {summary.replicas_with_lag > 0 && (
              <div className="text-xs text-yellow-600 dark:text-yellow-400 mt-1">
                {summary.replicas_with_lag} replica{summary.replicas_with_lag > 1 ? 's' : ''} behind
              </div>
            )}
          </div>
        </div>
      )}

      {/* Node Details */}
      <div className="space-y-4">
        <h4 className="text-base font-semibold text-gray-900 dark:text-white">Node Details</h4>
        {nodes.map((node: any) => {
          const status = node.replication_status;
          const isReplica = status?.type === 'replica';
          const isPrimary = status?.type === 'primary';
          const isGalera = status?.type === 'galera';
          const isHealthy = isGalera
            ? Boolean(status?.healthy)
            : isReplica && status?.slave_io_running === 'Yes' && status?.slave_sql_running === 'Yes';

          return (
            <div
              key={node.node_id}
              className={`rounded-lg border p-4 ${
                node.error
                  ? 'border-red-200 bg-red-50 dark:border-red-900/50 dark:bg-red-950/40'
                  : isGalera
                  ? isHealthy
                    ? 'border-green-200 bg-green-50 dark:border-green-900/50 dark:bg-green-950/40'
                    : 'border-yellow-200 bg-yellow-50 dark:border-yellow-900/50 dark:bg-yellow-950/40'
                  : isPrimary
                  ? 'border-blue-200 bg-blue-50 dark:border-blue-900/50 dark:bg-blue-950/40'
                  : isHealthy
                  ? 'border-green-200 bg-green-50 dark:border-green-900/50 dark:bg-green-950/40'
                  : 'border-yellow-200 bg-yellow-50 dark:border-yellow-900/50 dark:bg-yellow-950/40'
              }`}
            >
              <div className="flex items-start justify-between">
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="font-semibold text-gray-900 dark:text-white">{node.node_ip}</span>
                    <span
                      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold uppercase ${
                        isGalera
                          ? 'bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300'
                          : node.node_role === 'primary'
                          ? 'bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300'
                          : node.node_role === 'replica'
                          ? 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300'
                          : 'bg-gray-100 text-gray-600 dark:bg-neutral-800 dark:text-neutral-300'
                      }`}
                    >
                      {isGalera ? 'galera' : node.node_role || 'unknown'}
                    </span>
                    {(isReplica || isGalera) && (
                      <>
                        <span
                          className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ${
                            isHealthy
                              ? 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300'
                              : 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300'
                          }`}
                        >
                          {isHealthy ? (isGalera ? 'Synced' : 'Healthy') : 'Unhealthy'}
                        </span>
                        {isReplica && status.seconds_behind_master !== null && status.seconds_behind_master !== undefined && (
                          <span
                            className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ${
                              status.seconds_behind_master === 0
                                ? 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300'
                                : status.seconds_behind_master < 60
                                ? 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/40 dark:text-yellow-300'
                                : 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300'
                            }`}
                          >
                            {status.seconds_behind_master === 0 ? (
                              <span className="flex items-center gap-1">
                                <CheckCircle2 className="h-3 w-3" />
                                No Lag
                              </span>
                            ) : (
                              <span className="flex items-center gap-1">
                                <Clock className="h-3 w-3" />
                                Lag: {formatReplicationLag(status.seconds_behind_master)}
                              </span>
                            )}
                          </span>
                        )}
                      </>
                    )}
                  </div>

                  {node.error ? (
                    <div className="text-sm text-red-700 dark:text-red-300">
                      <strong>Error:</strong> {node.error}
                    </div>
                  ) : status ? (
                    <div className="space-y-2 text-sm">
                      {isGalera && (
                        <div className="grid grid-cols-2 gap-4">
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Local State:</span>
                            <span className="ml-2 font-semibold text-gray-900 dark:text-white">
                              {status.wsrep_local_state_comment || status.wsrep_local_state || 'N/A'}
                            </span>
                          </div>
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Cluster Status:</span>
                            <span className="ml-2 font-semibold text-gray-900 dark:text-white">
                              {status.wsrep_cluster_status || 'N/A'}
                            </span>
                          </div>
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Cluster Size:</span>
                            <span className="ml-2 font-mono text-gray-900 dark:text-white">
                              {status.wsrep_cluster_size || 'N/A'}
                            </span>
                          </div>
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">wsrep_ready:</span>
                            <span
                              className={`ml-2 font-semibold ${
                                String(status.wsrep_ready || '').toUpperCase() === 'ON'
                                  ? 'text-green-600 dark:text-green-400'
                                  : 'text-red-600 dark:text-red-400'
                              }`}
                            >
                              {status.wsrep_ready || 'N/A'}
                            </span>
                          </div>
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Connected:</span>
                            <span className="ml-2 font-mono text-gray-900 dark:text-white">
                              {status.wsrep_connected || 'N/A'}
                            </span>
                          </div>
                          {status.wsrep_incoming_addresses && (
                            <div className="col-span-2">
                              <span className="text-gray-600 dark:text-neutral-400">Incoming Addresses:</span>
                              <span className="ml-2 font-mono text-xs text-gray-900 dark:text-white break-all">
                                {status.wsrep_incoming_addresses}
                              </span>
                            </div>
                          )}
                        </div>
                      )}
                      {isReplica && (
                        <>
                          <div className="grid grid-cols-2 gap-4">
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Master Host:</span>
                              <span className="ml-2 font-mono text-gray-900 dark:text-white">{status.master_host}</span>
                            </div>
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Master Port:</span>
                              <span className="ml-2 font-mono text-gray-900 dark:text-white">{status.master_port}</span>
                            </div>
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">IO Thread:</span>
                              <span
                                className={`ml-2 font-semibold ${
                                  status.slave_io_running === 'Yes'
                                    ? 'text-green-600 dark:text-green-400'
                                    : 'text-red-600 dark:text-red-400'
                                }`}
                              >
                                {status.slave_io_running}
                              </span>
                            </div>
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">SQL Thread:</span>
                              <span
                                className={`ml-2 font-semibold ${
                                  status.slave_sql_running === 'Yes'
                                    ? 'text-green-600 dark:text-green-400'
                                    : 'text-red-600 dark:text-red-400'
                                }`}
                              >
                                {status.slave_sql_running}
                              </span>
                            </div>
                            <div className="col-span-2">
                              <div className="flex items-center justify-between p-3 rounded-lg border bg-gray-50 dark:bg-neutral-800/50 dark:border-neutral-700">
                                <div className="flex items-center gap-2">
                                  <Clock className={`h-4 w-4 ${
                                    status.seconds_behind_master === 0 || status.seconds_behind_master === null || status.seconds_behind_master === undefined
                                      ? 'text-green-600 dark:text-green-400'
                                      : status.seconds_behind_master < 60
                                      ? 'text-yellow-600 dark:text-yellow-400'
                                      : 'text-red-600 dark:text-red-400'
                                  }`} />
                                  <span className="text-sm font-medium text-gray-700 dark:text-neutral-300">Replication Lag:</span>
                                </div>
                                <div className="flex items-center gap-2">
                                  {status.seconds_behind_master !== null && status.seconds_behind_master !== undefined ? (
                                    <>
                                      <span
                                        className={`text-lg font-bold ${
                                          status.seconds_behind_master === 0
                                            ? 'text-green-600 dark:text-green-400'
                                            : status.seconds_behind_master < 60
                                            ? 'text-yellow-600 dark:text-yellow-400'
                                            : 'text-red-600 dark:text-red-400'
                                        }`}
                                      >
                                        {formatReplicationLag(status.seconds_behind_master)}
                                      </span>
                                      <span className="text-xs text-gray-500 dark:text-neutral-400">
                                        ({status.seconds_behind_master} seconds)
                                      </span>
                                    </>
                                  ) : (
                                    <div className="flex flex-col items-end">
                                      <span className="text-sm text-gray-500 dark:text-neutral-400">Not available</span>
                                      <span className="text-xs text-gray-400 dark:text-neutral-500 mt-1">
                                        {status.slave_io_running === 'Yes' && status.slave_sql_running === 'Yes' 
                                          ? 'Replication is active, lag is being calculated' 
                                          : 'Replication may be inactive or in error'}
                                      </span>
                                    </div>
                                  )}
                                </div>
                              </div>
                              {status.seconds_behind_master !== null && status.seconds_behind_master !== undefined && status.seconds_behind_master > 0 && (
                                <div className="mt-2 text-xs text-gray-600 dark:text-neutral-400">
                                  {status.seconds_behind_master < 60 ? (
                                    <span className="text-yellow-600 dark:text-yellow-400">
                                      Replica lag is small. Watch that it does not grow.
                                    </span>
                                  ) : (
                                    <span className="text-red-600 dark:text-red-400">
                                      Replica lag is significant. Check the network connection and primary performance.
                                    </span>
                                  )}
                                </div>
                              )}
                              {(status.seconds_behind_master === null || status.seconds_behind_master === undefined) && (
                                <div className="mt-2 text-xs text-gray-600 dark:text-neutral-400">
                                  <span className="text-gray-500 dark:text-neutral-400">
                                    Replication lag is not available. This is normal when replication just started or is catching up.
                                  </span>
                                </div>
                              )}
                            </div>
                            {status.master_log_file && status.master_log_file !== 'N/A' && (
                              <div>
                                <span className="text-gray-600 dark:text-neutral-400">Master Log File:</span>
                                <span className="ml-2 font-mono text-xs text-gray-900 dark:text-white">{status.master_log_file}</span>
                              </div>
                            )}
                            {status.read_master_log_pos && status.read_master_log_pos !== 'N/A' && (
                              <div>
                                <span className="text-gray-600 dark:text-neutral-400">Read Master Log Pos:</span>
                                <span className="ml-2 font-mono text-xs text-gray-900 dark:text-white">{status.read_master_log_pos}</span>
                              </div>
                            )}
                            {status.relay_master_log_file && status.relay_master_log_file !== 'N/A' && (
                              <div>
                                <span className="text-gray-600 dark:text-neutral-400">Relay Master Log File:</span>
                                <span className="ml-2 font-mono text-xs text-gray-900 dark:text-white">{status.relay_master_log_file}</span>
                              </div>
                            )}
                            {status.exec_master_log_pos && status.exec_master_log_pos !== 'N/A' && (
                              <div>
                                <span className="text-gray-600 dark:text-neutral-400">Exec Master Log Pos:</span>
                                <span className="ml-2 font-mono text-xs text-gray-900 dark:text-white">{status.exec_master_log_pos}</span>
                              </div>
                            )}
                          </div>
                          {status.last_io_error && (
                            <div className="mt-2 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300">
                              <strong>IO Error:</strong> {status.last_io_error}
                            </div>
                          )}
                          {status.last_sql_error && (
                            <div className="mt-2 rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300">
                              <strong>SQL Error:</strong> {status.last_sql_error}
                            </div>
                          )}
                        </>
                      )}
                      {isPrimary && (
                        <div className="grid grid-cols-2 gap-4">
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Binary Log File:</span>
                            <span className="ml-2 font-mono text-gray-900 dark:text-white">{status.file || 'N/A'}</span>
                          </div>
                          <div>
                            <span className="text-gray-600 dark:text-neutral-400">Position:</span>
                            <span className="ml-2 font-mono text-gray-900 dark:text-white">{status.position || 'N/A'}</span>
                          </div>
                          {status.binlog_do_db && (
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Binlog Do DB:</span>
                              <span className="ml-2 font-mono text-xs text-gray-900 dark:text-white">{status.binlog_do_db || 'All'}</span>
                            </div>
                          )}
                          {status.binlog_ignore_db && (
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Binlog Ignore DB:</span>
                              <span className="ml-2 font-mono text-xs text-gray-900 dark:text-white">{status.binlog_ignore_db || 'None'}</span>
                            </div>
                          )}
                        </div>
                      )}
                      {status.type === 'unknown' && (
                        <div className="text-sm text-gray-600 dark:text-neutral-400">{status.message}</div>
                      )}
                    </div>
                  ) : (
                    <div className="text-sm text-gray-600 dark:text-neutral-400">No replication status available</div>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function ClusterDetailPage({ params }: { params: { id: string } }) {
  const { id } = params;
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'dashboards' | 'nodes' | 'query' | 'query-monitor' | 'backups' | 'alarms' | 'jobs' | 'logs' | 'reports' | 'manage' | 'settings'>('dashboards');
  const [activeManageSubTab, setActiveManageSubTab] = useState<'operations' | 'database-users' | 'tuning' | 'connections' | 'replication' | 'security'>('operations');
  const [dashboardView, setDashboardView] = useState<'cluster' | 'database' | 'system'>('cluster');
  const [alarmSeverityFilter, setAlarmSeverityFilter] = useState<AlarmSeverity | 'all'>('all');
  const [showRepairModal, setShowRepairModal] = useState(false);
  const [repairLoading, setRepairLoading] = useState(false);
  const [showActionsMenu, setShowActionsMenu] = useState(false);
  const [showPrometheusDiagnostic, setShowPrometheusDiagnostic] = useState(false);
  const [prometheusDiagnosticData, setPrometheusDiagnosticData] = useState<Record<string, unknown> | null>(null);
  const [prometheusDiagnosticLoading, setPrometheusDiagnosticLoading] = useState(false);
  const [showAddNewSubmenu, setShowAddNewSubmenu] = useState(false);
  const [showLoadBalancerModal, setShowLoadBalancerModal] = useState(false);
  const [loadBalancerLoading, setLoadBalancerLoading] = useState(false);
  const [showPgBouncerModal, setShowPgBouncerModal] = useState(false);
  const [pgBouncerLoading, setPgBouncerLoading] = useState(false);
  const [showEncryptionModal, setShowEncryptionModal] = useState(false);
  const [showAutoTuneModal, setShowAutoTuneModal] = useState(false);
  const [showRpcTokenModal, setShowRpcTokenModal] = useState(false);
  const [rpcTokenLoading, setRpcTokenLoading] = useState(false);
  const [showReplicaClusterModal, setShowReplicaClusterModal] = useState(false);
  const [replicaClusterLoading, setReplicaClusterLoading] = useState(false);
  const [showTimescaleModal, setShowTimescaleModal] = useState(false);
  const [timescaleLoading, setTimescaleLoading] = useState(false);
  const [showAddReplicaModal, setShowAddReplicaModal] = useState(false);
  const [showRemoveNodeModal, setShowRemoveNodeModal] = useState(false);
  const [removeNodeTarget, setRemoveNodeTarget] = useState<{ ip: string; hostname?: string; role?: string } | null>(null);
  const [removeNodeLoading, setRemoveNodeLoading] = useState(false);
  const [showUpgradeModal, setShowUpgradeModal] = useState(false);
  const [showEditDetailsModal, setShowEditDetailsModal] = useState(false);
  const [upgradeLoading, setUpgradeLoading] = useState(false);
  const [showScheduleMaintenanceModal, setShowScheduleMaintenanceModal] = useState(false);
  const [scheduleMaintenanceLoading, setScheduleMaintenanceLoading] = useState(false);
  const [triggerFailoverPreview, setTriggerFailoverPreview] = useState(false);
  const [triggerMaintenance, setTriggerMaintenance] = useState(false);
  const [showCreateReplicaForm, setShowCreateReplicaForm] = useState(false);
  const [replicaMode, setReplicaMode] = useState<'create_new' | 'import_existing' | null>(null);
  const [nodesSubTab, setNodesSubTab] = useState<'list' | 'topology'>('list');
  const [nodeStatusFilter, setNodeStatusFilter] = useState<'all' | NodeStatusCategory>('all');
  const [nodeSearchTerm, setNodeSearchTerm] = useState('');
  const [performanceSubTab, setPerformanceSubTab] = useState<'db_growth' | 'db_variables' | 'query_monitor' | 'advisors' | 'schema_analyzer' | 'workload_predictor'>('db_growth');
  const [schemaAnalyzerView, setSchemaAnalyzerView] = useState<'tables_without_pk' | 'redundant_indexes'>('tables_without_pk');
  const [schemaAnalyzerRefreshInterval, setSchemaAnalyzerRefreshInterval] = useState<number>(60000);
  const [backupTabView, setBackupTabView] = useState<'runs' | 'schedules'>('runs');
  const [showBackupEntryModal, setShowBackupEntryModal] = useState(false);
  const [showBackupWizard, setShowBackupWizard] = useState(false);
  const [backupWizardMode, setBackupWizardMode] = useState<'on_demand' | 'schedule'>('on_demand');
  const [queriesSubTab, setQueriesSubTab] = useState<'analyzer' | 'explain' | 'indexes'>('analyzer');
  const [selectedDatabaseForIndexes, setSelectedDatabaseForIndexes] = useState<string>('postgres');
  const [backupWizardStep, setBackupWizardStep] = useState(1);
  const [backupForm, setBackupForm] = useState<BackupCreatePayload | null>(null);
  const [backupScheduleForm, setBackupScheduleForm] = useState<BackupSchedulePayload | null>(null);
  const [selectedBackupRun, setSelectedBackupRun] = useState<BackupRunItem | null>(null);
  const [showBackupDetailModal, setShowBackupDetailModal] = useState(false);
  const [dbVariableCategory, setDbVariableCategory] = useState<string>('all');
  const [dbVariableSearch, setDbVariableSearch] = useState('');
  const [showVariableDiffOnly, setShowVariableDiffOnly] = useState(false);
  const [topQueriesLimit, setTopQueriesLimit] = useState<number>(25);
  const [outlierMinSamples, setOutlierMinSamples] = useState<number>(100);
  const [outlierSigmaThreshold, setOutlierSigmaThreshold] = useState<number>(2);
  const [advisorSeverityFilter, setAdvisorSeverityFilter] = useState<AdvisorSeverity[]>(['critical', 'warning', 'info']);
  const [advisorCategoryFilter, setAdvisorCategoryFilter] = useState<string>('all');
  const [advisorSearchTerm, setAdvisorSearchTerm] = useState<string>('');
  const [dbGrowthRange, setDbGrowthRange] = useState<string>(DEFAULT_DB_GROWTH_RANGE);
  const [nodeActionMenu, setNodeActionMenu] = useState<string | null>(null);
  const [nodeActionLoadingKey, setNodeActionLoadingKey] = useState<string | null>(null);
  const [showDeletionProgress, setShowDeletionProgress] = useState(false);
  const [deletionJobId, setDeletionJobId] = useState<string | null>(null);
  const [clusterDeletePrompt, setClusterDeletePrompt] = useState<null | 'delete' | 'unregister' | 'force'>(null);
  const [clusterDeleteBusy, setClusterDeleteBusy] = useState(false);
  const [clusterDeleteError, setClusterDeleteError] = useState('');
  const [nodeDeletePrompt, setNodeDeletePrompt] = useState<null | { ip: string; expected: string; label: string; hostname?: string; role?: string }>(null);
  const [backupPlanDelete, setBackupPlanDelete] = useState<null | { id: string; name: string }>(null);
  const [monitoringTimeRange, setMonitoringTimeRange] = useState<number>(1);
  const [mongoOpsLoading, setMongoOpsLoading] = useState<Record<string, boolean>>({
    restart: false,
    restartPrimary: false,
    rsStatus: false,
  });
  const [mongoOpFeedback, setMongoOpFeedback] = useState<{
    status: 'idle' | 'running' | 'success' | 'error';
    action: string;
    detail: string;
    ts: string | null;
    jobId?: string | null;
  }>({
    status: 'idle',
    action: '',
    detail: '',
    ts: null,
    jobId: null,
  });
  
  // Debug: Log state changes for deletion progress
  useEffect(() => {
    if (showDeletionProgress || deletionJobId) {
      console.log('[Delete Cluster] State changed - showDeletionProgress:', showDeletionProgress, 'deletionJobId:', deletionJobId, 'clusterId:', id);
    }
  }, [showDeletionProgress, deletionJobId, id]);
  
  // Sync activeTab with ?tab= query parameter to support deep links from AI panels
  useEffect(() => {
    const tabParam = searchParams.get('tab');
    if (!tabParam) {
      return;
    }
    if (tabParam !== activeTab) {
      setActiveTab(tabParam as any);
    }
  }, [searchParams, activeTab]);
  
  const [createReplicaStep, setCreateReplicaStep] = useState(1);
  const [createReplicaFormData, setCreateReplicaFormData] = useState({
    port: '5432',
    dataDirectory: '/var/lib/postgresql/14/main',
    usePackageDefault: true,
    installSoftware: true,
    includeInLoadBalancer: false,
    synchronousReplication: false,
    instanceName: '',
    version: '',
    primaryNode: '',
    nodes: [] as string[],
    sshUser: '',
    sshKeyPath: '',
    sshPort: '22',
    sshPassword: '',
    sshSudoPassword: '',
  });
  const [nodeSshStatus, setNodeSshStatus] = useState<Record<number, { status: 'idle' | 'checking' | 'success' | 'error', message?: string }>>({});
  const sshTestTimers = React.useRef<Record<number, NodeJS.Timeout>>({});
  const [currentNodeInput, setCurrentNodeInput] = useState('');
  const [createReplicaLoading, setCreateReplicaLoading] = useState(false);
  const [showAddGaleraNodeModal, setShowAddGaleraNodeModal] = useState(false);
  const [addGaleraFormData, setAddGaleraFormData] = useState({
    nodesText: '',
    sshUser: 'root',
    sshPort: '22',
    sshKeyPath: '',
    sshPassword: '',
  });
  const [addGaleraLoading, setAddGaleraLoading] = useState(false);
  const [showJobProgress, setShowJobProgress] = useState(false);
  const [currentJobId, setCurrentJobId] = useState<string | null>(null);
  const [repairFormData, setRepairFormData] = useState({
    sshUser: 'ubuntu', sshKeyPath: '~/.ssh/id_rsa', sshPassword: '', sshPort: 22,
    sudoPassword: '', primaryNodes: '', dbPassword: 'postgres', replicationPassword: 'postgres', extensions: '',
  });
  const [queryMonitorSettingsForm, setQueryMonitorSettingsForm] = useState<QueryMonitorSettings | null>(null);
  const settingsVersionRef = React.useRef<string | null>(null);
  const installPgBackrestJobStatusRef = React.useRef<Record<string, string>>({});
  const [jobStatusFilter, setJobStatusFilter] = useState<JobStatusFilter>('all');
  const [jobTypeFilter, setJobTypeFilter] = useState<string>('all');
  const [jobSearchTerm, setJobSearchTerm] = useState('');
  const [jobSearchDebounced, setJobSearchDebounced] = useState('');
  const [jobPage, setJobPage] = useState(0);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [showFailoverPreview, setShowFailoverPreview] = useState(false);
  const [showFailoverHistory, setShowFailoverHistory] = useState(false);
  const [failoverPreviewData, setFailoverPreviewData] = useState<any>(null);
  const [failoverHistoryData, setFailoverHistoryData] = useState<any>(null);

  React.useEffect(() => {
    const handler = setTimeout(() => {
      setJobSearchDebounced(jobSearchTerm.trim());
      setJobPage(0);
    }, 350);
    return () => clearTimeout(handler);
  }, [jobSearchTerm]);

  const invalidateJobs = useCallback(() => {
    queryClient.invalidateQueries({
      predicate: (query) => Array.isArray(query.queryKey) && query.queryKey[0] === 'jobs',
    });
  }, [queryClient]);

  const { data: cluster, isLoading: isLoadingCluster, error: clusterError, refetch: refetchCluster } = useQuery({
    queryKey: ['cluster', id],
    queryFn: async () => (await api.get(`/clusters/${id}`, { timeout: 25000 })).data,
    refetchInterval: (query) => {
      const data = query.state.data;
      return (data?.status === 'provisioning' || !data?.topology || !data?.environment || !data?.endpoints?.read_write) ? 5000 : false;
    },
  });

  const jobsQueryKey = ['jobs', id, jobStatusFilter, jobTypeFilter, jobSearchDebounced, jobPage] as const;

  const {
    data: jobsData,
    isLoading: isLoadingJobs,
    isFetching: isFetchingJobs,
    refetch: refetchJobs,
  } = useQuery<JobsApiResponse>({
    queryKey: jobsQueryKey,
    queryFn: async () => {
      if (!id) {
        throw new Error('Cluster ID is required');
      }
      const params = new URLSearchParams();
      params.set('cluster_id', id);
      params.set('limit', String(JOBS_PAGE_SIZE));
      params.set('offset', String(jobPage * JOBS_PAGE_SIZE));
      const statusValues = JOB_STATUS_FILTER_MAP[jobStatusFilter];
      if (jobStatusFilter !== 'all' && statusValues.length > 0) {
        params.set('status', statusValues.join(','));
      }
      if (jobTypeFilter && jobTypeFilter !== 'all') {
        params.set('type', jobTypeFilter);
      }
      if (jobSearchDebounced) {
        params.set('search', jobSearchDebounced);
      }
      const queryString = params.toString();
      const response = await api.get(`/tasks${queryString ? `?${queryString}` : ''}`);
      return response.data as JobsApiResponse;
    },
    placeholderData: (previousData) => previousData,
    // Poll fast only on Jobs tab; otherwise a light 30s tick for badge counts.
    refetchInterval: activeTab === 'jobs' ? 10000 : 30000,
    staleTime: 8000,
    retry: 2,
    enabled: Boolean(id),
  });

  const jobItems = React.useMemo(() => jobsData?.items ?? [], [jobsData]);
  const jobSummary = jobsData?.summary;
  const statusCounts = jobSummary?.status_counts ?? {};
  const runningCount = (statusCounts.running ?? 0) + (statusCounts.in_progress ?? 0) + (statusCounts.processing ?? 0);
  const queuedCount = (statusCounts.queued ?? 0) + (statusCounts.pending ?? 0) + (statusCounts.waiting ?? 0);
  const activeCount = runningCount + queuedCount;
  const failedCount = (statusCounts.failed ?? 0) + (statusCounts.error ?? 0) + (statusCounts.errored ?? 0);
  const succeededCount = (statusCounts.succeeded ?? 0) + (statusCounts.completed ?? 0) + (statusCounts.success ?? 0);
  const jobFilterOptions = React.useMemo(
    () => {
      const options: Array<{ value: string; label: string; count?: number }> = [
        { value: 'all', label: 'All job types' },
      ];
      if (jobSummary) {
        jobSummary.category_counts.forEach((item) => {
          options.push({
            value: `category:${item.category}`,
            label: `${item.category} (all)`,
            count: item.count,
          });
        });
        jobSummary.type_counts.forEach((item) => {
          options.push({
            value: item.type,
            label: item.label,
            count: item.count,
          });
        });
      }
      return options;
    },
    [jobSummary],
  );
  const selectedJobOverview = React.useMemo(
    () => jobItems.find((job) => job.id === selectedJobId) || null,
    [jobItems, selectedJobId],
  );

  React.useEffect(() => {
    if (selectedJobId && !selectedJobOverview) {
      setSelectedJobId(null);
    }
  }, [selectedJobId, selectedJobOverview]);

  React.useEffect(() => {
    if (!id || jobItems.length === 0) return;

    jobItems
      .filter((task) => task?.cluster_id === id && task?.type === 'install_pgbackrest')
      .forEach((task) => {
        const previousStatus = installPgBackrestJobStatusRef.current[task.id];
        installPgBackrestJobStatusRef.current[task.id] = task.status;

        if (previousStatus && previousStatus !== task.status && ['succeeded', 'failed'].includes(task.status)) {
          if (task.status === 'succeeded') {
            toast.success('pgBackRest installation completed.');
          } else {
            toast.error(task.error_message || 'pgBackRest installation failed.');
          }
        }
      });
  }, [jobItems, id]);

  const {
    data: queryMonitorSettingsData,
    isLoading: isLoadingQueryMonitorSettings,
    isFetching: isFetchingQueryMonitorSettings,
    refetch: refetchQueryMonitorSettings,
  } = useQuery<QueryMonitorSettingsResponse>({
    queryKey: ['query-monitor-settings', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/query-monitor/settings`);
      if (!response.ok) {
        let errorMessage = 'Failed to fetch query monitor settings';
        try {
          const errorBody = await response.json();
          errorMessage = errorBody?.error?.message || errorBody?.detail || errorMessage;
        } catch {
          // ignore parsing errors
        }
        throw new Error(errorMessage);
      }
      return response.json();
    },
    enabled: Boolean(id && (activeTab === 'query-monitor' || activeTab === 'query')),
    staleTime: 60_000,
  });

  const updateQueryMonitorSettingsMutation = useMutation<
    QueryMonitorSettingsResponse,
    Error,
    QueryMonitorSettings
  >({
    mutationFn: async (payload: QueryMonitorSettings) => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/query-monitor/settings`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(payload),
      });

      const data = await response.json().catch(() => ({}));

      if (!response.ok) {
        const message =
          data?.error?.message ||
          data?.detail ||
          `Failed to update query monitor settings (${response.status})`;
        throw new Error(message);
      }

      return data as QueryMonitorSettingsResponse;
    },
    onSuccess: (data) => {
      toast.success('Query monitor settings updated');
      settingsVersionRef.current = JSON.stringify(data.settings);
      setQueryMonitorSettingsForm(data.settings);
      setTopQueriesLimit(data.settings.top_queries_limit);
      setOutlierMinSamples(data.settings.outlier_min_samples);
      setOutlierSigmaThreshold(data.settings.outlier_sigma_threshold);
      queryClient.invalidateQueries({ queryKey: ['postgresql-query-outliers', id] });
      queryClient.invalidateQueries({ queryKey: ['postgresql-top-queries', id] });
      refetchQueryMonitorSettings();
    },
  });

  // Determine engine type
  const engineLower = cluster?.engine?.toLowerCase() || '';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
  const isMySQL = !engineLower.includes('mongo') && (engineLower.includes('mysql') || engineLower.includes('mariadb') || engineLower.includes('percona'));
  const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
  const isMongoDB = engineLower.includes('mongodb') || engineLower.includes('percona-mongodb');
  const isElasticsearch = engineLower.includes('elasticsearch') || engineLower === 'opensearch';
  const isClickhouse = engineLower.includes('clickhouse');
  const topologyLower = (cluster?.topology || '').toLowerCase();
  const labelHaMode = String((cluster?.labels as any)?.ha_mode || '').toLowerCase();
  const isGalera = isMySQL && (
    ['galera', 'mysql-galera', 'ha', 'multi-master', 'wsrep'].includes(topologyLower)
    || labelHaMode === 'galera'
    || (cluster?.labels as any)?.ansible_role === 'mysql_galera'
  );
  const isMySQLOrchestrator = isMySQL && (
    ['orchestrator-proxysql', 'orchestrator', 'proxysql', 'mysql-orchestrator'].includes(topologyLower)
    || labelHaMode === 'orchestrator-proxysql'
    || (cluster?.labels as any)?.ansible_role === 'mysql_orchestrator_proxysql'
  );
  const isMongoShard = isMongoDB && (
    ['mongodb-shard', 'shard', 'sharded'].includes(topologyLower)
    || labelHaMode === 'mongodb-shard'
    || (cluster?.labels as any)?.ansible_role === 'mongodb_shard'
  );
  const isShardedRedis = isRedis && topologyLower.includes('cluster') && !topologyLower.includes('sentinel') && !topologyLower.includes('replica');
  const isCloudManaged = (cluster?.labels as any)?.cluster_type === 'cloud_managed';
  const isPgStandalone = clusterIsPgStandalone({
    engine: cluster?.engine,
    topology: cluster?.topology,
    labels: (cluster?.labels as Record<string, unknown> | null | undefined) || null,
  });
  const isPgPatroni = clusterIsPgPatroni({
    engine: cluster?.engine,
    topology: cluster?.topology,
    labels: (cluster?.labels as Record<string, unknown> | null | undefined) || null,
  });
  const { data: cloudHeaderActivity } = useQuery({
    queryKey: ['cloud-activity', id],
    enabled: Boolean(id) && isCloudManaged,
    refetchInterval: 15000,
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${id}/cloud/activity`);
      if (!response.ok) {
        throw new Error('Cloud inventory is not available');
      }
      return response.json();
    },
  });
  // Standalone = single systemd PG; no replica/LB/Patroni failover product surface
  const canAddReplica = !isCloudManaged && !isPgStandalone && (isPostgres || isMongoDB || (isRedis && !isShardedRedis) || isClickhouse || (isMySQL && !isGalera));
  const canAddLoadBalancer = !isCloudManaged && !isPgStandalone && (isPostgres || isMySQL);
  const canAddPgBouncer = !isCloudManaged && !isPgStandalone && isPostgres;
  const canCreateReplicaCluster = !isCloudManaged && !isPgStandalone && isPostgres;
  const canChangeRpcToken = !isCloudManaged && isPgPatroni;
  const canAddNew = canAddReplica || canAddLoadBalancer || canAddPgBouncer;

  // Fetch PostgreSQL metrics for quick stats (share query with PostgreSQLMetricsPanel)
  const {
    data: postgresqlMetricsData,
    isLoading: isLoadingPostgresqlMetrics,
    isFetching: isFetchingPostgresqlMetrics,
    refetch: refetchPostgresqlMetrics,
  } = useQuery({
    queryKey: ['postgresql-metrics', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/metrics/postgresql`);
      if (!response.ok) throw new Error('Failed to fetch metrics');
      return response.json();
    },
    refetchInterval: 20000,
    staleTime: 10_000,
    retry: 1,
    enabled: !!id && isPostgres, // Only fetch if id is available and cluster is PostgreSQL
  });

  // Fetch MySQL metrics
  const {
    data: mysqlMetricsData,
    isLoading: isLoadingMysqlMetrics,
    isFetching: isFetchingMysqlMetrics,
    refetch: refetchMysqlMetrics,
  } = useQuery({
    queryKey: ['mysql-metrics', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/metrics/mysql`);
      if (!response.ok) throw new Error('Failed to fetch MySQL metrics');
      return response.json();
    },
    refetchInterval: 20000,
    staleTime: 10_000,
    retry: 1,
    enabled: !!id && isMySQL, // Only fetch if id is available and cluster is MySQL
  });

  const refreshPostgresqlMetrics = React.useCallback(() => {
    refetchPostgresqlMetrics();
  }, [refetchPostgresqlMetrics]);

  const refreshMysqlMetrics = React.useCallback(() => {
    refetchMysqlMetrics();
  }, [refetchMysqlMetrics]);

  // Fetch node metrics (CPU, memory, disk) for each node
  const { 
    data: nodeMetricsData,
    isLoading: isLoadingNodeMetrics,
    isFetching: isFetchingNodeMetrics,
    refetch: refetchNodeMetrics,
  } = useQuery({
    queryKey: ['node-metrics', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/metrics/nodes`);
      if (!response.ok) throw new Error('Failed to fetch node metrics');
      return response.json();
    },
    refetchInterval: 20000,
    staleTime: 10_000,
    retry: 1,
    enabled: Boolean(!!id && !!cluster), // Only fetch if id and cluster are available
  });

  const {
    data: topQueriesData,
    isLoading: isLoadingTopQueries,
    isFetching: isFetchingTopQueries,
    refetch: refetchTopQueries,
    error: topQueriesError,
  } = useQuery({
    queryKey: ['postgresql-top-queries', id, topQueriesLimit],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/metrics/postgresql/top-queries?limit=${topQueriesLimit}`);
      if (!response.ok) {
        let errorMessage = 'Failed to fetch top queries';
        try {
          const errorBody = await response.json();
          errorMessage = errorBody?.error?.message || errorBody?.detail || errorMessage;
        } catch {
          // Ignore JSON parse errors
        }
        throw new Error(errorMessage);
      }
      return response.json();
    },
    refetchInterval: 15000,
    retry: 2,
    enabled: Boolean(!!id && !!cluster && (cluster.engine?.toLowerCase() === 'postgresql' || cluster.engine?.toLowerCase()?.startsWith('postgres'))),
  });

  const {
    data: queryOutliersData,
    isLoading: isLoadingQueryOutliers,
    isFetching: isFetchingQueryOutliers,
    refetch: refetchQueryOutliers,
    error: queryOutliersError,
  } = useQuery({
    queryKey: ['postgresql-query-outliers', id, outlierMinSamples, outlierSigmaThreshold],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(
        `/api/clusters/${id}/metrics/postgresql/query-outliers?min_samples=${outlierMinSamples}&sigma_threshold=${outlierSigmaThreshold}`
      );
      if (!response.ok) {
        let errorMessage = 'Failed to fetch query outliers';
        try {
          const errorBody = await response.json();
          errorMessage = errorBody?.error?.message || errorBody?.detail || errorMessage;
        } catch {
          // ignore parse errors
        }
        throw new Error(errorMessage);
      }
      return response.json();
    },
    refetchInterval: 30000,
    retry: 2,
    enabled: Boolean(!!id && !!cluster && (cluster.engine?.toLowerCase() === 'postgresql' || cluster.engine?.toLowerCase()?.startsWith('postgres'))),
  });

  const refreshTopQueries = React.useCallback(() => {
    refetchTopQueries();
  }, [refetchTopQueries]);

  const refreshQueryOutliers = React.useCallback(() => {
    refetchQueryOutliers();
  }, [refetchQueryOutliers]);

  React.useEffect(() => {
    if (!queryMonitorSettingsData?.settings) return;
    const version = JSON.stringify(queryMonitorSettingsData.settings);
    if (settingsVersionRef.current === version) {
      if (!queryMonitorSettingsForm) {
        setQueryMonitorSettingsForm(queryMonitorSettingsData.settings);
      }
      return;
    }
    settingsVersionRef.current = version;
    setQueryMonitorSettingsForm(queryMonitorSettingsData.settings);
    setTopQueriesLimit(queryMonitorSettingsData.settings.top_queries_limit);
    setOutlierMinSamples(queryMonitorSettingsData.settings.outlier_min_samples);
    setOutlierSigmaThreshold(queryMonitorSettingsData.settings.outlier_sigma_threshold);
  }, [queryMonitorSettingsData?.settings]);

  // Fetch cluster services and nodes from Patroni
  const { data: servicesData, error: servicesError } = useQuery({
    queryKey: ['cluster-services', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/services`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: { message: response.statusText } }));
        throw new Error(errorData.error?.message || 'Failed to fetch services');
      }
      return response.json();
    },
    // SSH probes are relatively expensive — poll less aggressively.
    refetchInterval: 45000,
    staleTime: 20_000,
    retry: 1,
    enabled: Boolean(!!id && !!cluster), // Only fetch if id and cluster are available
  });

  // Fetch actual databases list for index management
  const { data: databasesList } = useQuery({
    queryKey: ['databases-list', id], // Use different query key to avoid cache conflicts
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/databases`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch databases');
      }
      const data = await response.json();
      // Always return array of objects with name property
      if (Array.isArray(data)) {
        return data.map((db: any) => {
          if (typeof db === 'string') {
            return { name: db };
          }
          if (typeof db === 'object' && db !== null) {
            return { name: db.name || db.database_name || String(db) };
          }
          return { name: String(db) };
        });
      }
      return [];
    },
    enabled: Boolean(id && cluster?.engine?.toLowerCase() === 'postgresql'),
  });

  // Get available databases from actual databases list
  const availableDatabases = React.useMemo(() => {
    if (databasesList && databasesList.length > 0) {
      return databasesList.map((db: any) => {
        if (typeof db === 'string') return db;
        if (typeof db === 'object' && db !== null) {
          return db.name || db.database_name || String(db);
        }
        return String(db);
      }).filter(Boolean);
    }
    return ['postgres'];
  }, [databasesList]);
  
  // Set default database when available
  React.useEffect(() => {
    if (availableDatabases.length > 0 && !availableDatabases.includes(selectedDatabaseForIndexes)) {
      setSelectedDatabaseForIndexes(availableDatabases[0]);
    }
  }, [availableDatabases, selectedDatabaseForIndexes]);

  const {
    data: alarmsData,
    isLoading: isLoadingAlarms,
    isFetching: isFetchingAlarms,
    error: alarmsError,
    refetch: refetchAlarms,
  } = useQuery<ClusterAlarmsResponse>({
    queryKey: ['cluster-alarms', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/alarms`);
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        const message =
          data?.error?.message ||
          data?.detail ||
          `Failed to fetch cluster alarms (${response.status})`;
        throw new Error(message);
      }
      return data as ClusterAlarmsResponse;
    },
    refetchInterval: activeTab === 'alarms' ? 15000 : 60000,
    staleTime: 15_000,
    retry: 1,
    enabled: !!id,
  });

  const alarmsErrorMessage = alarmsError instanceof Error ? alarmsError.message : undefined;
  const severitySummary = React.useMemo<Record<AlarmSeverity, number>>(
    () => ({
      critical: alarmsData?.severity_counts?.critical ?? 0,
      warning: alarmsData?.severity_counts?.warning ?? 0,
      info: alarmsData?.severity_counts?.info ?? 0,
      unknown: alarmsData?.severity_counts?.unknown ?? 0,
    }),
    [alarmsData],
  );
  const totalAlarms = alarmsData?.total ?? 0;
  const alarmsLastUpdated = alarmsData?.fetched_at;
  
  // Fetch alert instances (same as AlertsWebhooksPanel uses)
  const { data: alertInstancesData, isLoading: isLoadingAlertInstances } = useQuery({
    queryKey: ['alert-instances', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await api.get(`/alerts/instances?cluster_id=${id}&limit=50`);
      return response.data;
    },
    refetchInterval: activeTab === 'alarms' ? 15000 : 60000,
    staleTime: 15_000,
    retry: 1,
    enabled: !!id,
  });
  
  // Count active alarms (firing status, same as AlertsWebhooksPanel)
  const activeAlarmsCount = React.useMemo(() => {
    if (!alertInstancesData) {
      return 0;
    }
    // Check both possible response structures: { items: [] } or { alerts: [] }
    const alerts = alertInstancesData.alerts || alertInstancesData.items || [];
    if (!Array.isArray(alerts)) {
      return 0;
    }
    const firingAlerts = alerts.filter((alert: any) => alert && alert.status === 'firing');
    return firingAlerts.length;
  }, [alertInstancesData]);
  const filteredAlarms = React.useMemo(() => {
    const items = alarmsData?.alarms ?? [];
    if (alarmSeverityFilter === 'all') {
      return items;
    }
    return items.filter((alarm) => alarm.severity === alarmSeverityFilter);
  }, [alarmsData, alarmSeverityFilter]);

  const isDbGrowthTabActive = Boolean(activeTab === 'query-monitor' && performanceSubTab === 'db_growth');
  const isDbVariablesTabActive = Boolean(activeTab === 'query-monitor' && performanceSubTab === 'db_variables');
  const isAdvisorTabActive = Boolean(activeTab === 'query-monitor' && performanceSubTab === 'advisors');
  const isSchemaAnalyzerTabActive = Boolean(activeTab === 'query-monitor' && performanceSubTab === 'schema_analyzer');
  const {
    data: dbGrowthData,
    isLoading: isLoadingDbGrowth,
    isFetching: isFetchingDbGrowth,
    refetch: refetchDbGrowth,
  } = useQuery({
    queryKey: ['db-growth-metrics', id, dbGrowthRange, isDbGrowthTabActive],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/metrics/db-growth?range=${encodeURIComponent(dbGrowthRange)}`);
      if (!response.ok) throw new Error('Failed to fetch DB growth metrics');
      return response.json();
    },
    enabled: Boolean(!!id && isDbGrowthTabActive),
    refetchInterval: isDbGrowthTabActive ? 60000 : false,
  });

  const dbGrowthRangeIndex = React.useMemo(
    () => DB_GROWTH_RANGE_OPTIONS.findIndex((option) => option.key === dbGrowthRange),
    [dbGrowthRange],
  );

  const changeDbGrowthRangeByOffset = useCallback((offset: number) => {
    setDbGrowthRange((prev) => {
      const currentIndex = DB_GROWTH_RANGE_OPTIONS.findIndex((option) => option.key === prev);
      if (currentIndex === -1) {
        return DEFAULT_DB_GROWTH_RANGE;
      }
      const nextIndex = Math.min(
        DB_GROWTH_RANGE_OPTIONS.length - 1,
        Math.max(0, currentIndex + offset),
      );
      return DB_GROWTH_RANGE_OPTIONS[nextIndex]?.key ?? prev;
    });
  }, []);

  const handleDbGrowthReset = useCallback(() => {
    setDbGrowthRange(DEFAULT_DB_GROWTH_RANGE);
  }, []);

  const canStepBackward = dbGrowthRangeIndex > 0;
  const canStepForward = dbGrowthRangeIndex !== -1 && dbGrowthRangeIndex < DB_GROWTH_RANGE_OPTIONS.length - 1;
  const canZoomIn = canStepBackward;
  const canZoomOut = canStepForward;
  const isDbGrowthAtDefault = dbGrowthRange === DEFAULT_DB_GROWTH_RANGE;

  const queryMonitorSettingsDefaults = queryMonitorSettingsData?.defaults;
  const queryMonitorSettingsRemote = queryMonitorSettingsData?.settings;
  const isSavingQueryMonitorSettings = updateQueryMonitorSettingsMutation.isPending;
  const isQueryMonitorSettingsDirty =
    !!(
      queryMonitorSettingsForm &&
      queryMonitorSettingsRemote &&
      JSON.stringify(queryMonitorSettingsForm) !== JSON.stringify(queryMonitorSettingsRemote)
    );

  const samplingIntervalOptions = [
    { value: 5000, label: 'Every 5 seconds' },
    { value: 10000, label: 'Every 10 seconds' },
    { value: 15000, label: 'Every 15 seconds' },
    { value: 30000, label: 'Every 30 seconds' },
    { value: 60000, label: 'Every 1 minute' },
    { value: 300000, label: 'Every 5 minutes' },
  ];

  const topQueryLimitOptions = [10, 25, 50, 100];

  const schemaAnalyzerRefreshOptions = React.useMemo(
    () => [
      { value: 10000, label: '10 sec' },
      { value: 30000, label: '30 sec' },
      { value: 60000, label: '1 min' },
      { value: 300000, label: '5 min' },
    ],
    [],
  );

  const handleQueryMonitorSettingsFieldChange = React.useCallback(
    <K extends keyof QueryMonitorSettings>(key: K, value: QueryMonitorSettings[K]) => {
      setQueryMonitorSettingsForm((prev) => (prev ? { ...prev, [key]: value } : prev));
    },
    [],
  );

  const handleQueryMonitorSettingsReset = React.useCallback(() => {
    if (queryMonitorSettingsDefaults) {
      setQueryMonitorSettingsForm(queryMonitorSettingsDefaults);
    }
  }, [queryMonitorSettingsDefaults]);

  const handleQueryMonitorSettingsSave = React.useCallback(() => {
    if (!queryMonitorSettingsForm || isSavingQueryMonitorSettings) return;
    updateQueryMonitorSettingsMutation.mutate(queryMonitorSettingsForm);
  }, [isSavingQueryMonitorSettings, queryMonitorSettingsForm, updateQueryMonitorSettingsMutation]);

  const toggleAdvisorSeverityFilter = React.useCallback((severity: AdvisorSeverity) => {
    setAdvisorSeverityFilter((previous) => {
      if (previous.includes(severity)) {
        const next = previous.filter((item) => item !== severity);
        return next.length === 0 ? previous : next;
      }
      return [...previous, severity];
    });
  }, []);

  const handleAdvisorCategoryChange = React.useCallback((value: string) => {
    setAdvisorCategoryFilter(value);
  }, []);

  const handleAdvisorSearchChange = React.useCallback((value: string) => {
    setAdvisorSearchTerm(value);
  }, []);

  const resetAdvisorFilters = React.useCallback(() => {
    setAdvisorSeverityFilter(['critical', 'warning', 'info']);
    setAdvisorCategoryFilter('all');
    setAdvisorSearchTerm('');
  }, []);

  const { data: dbVariablesData, isLoading: isLoadingDbVariables } = useQuery({
    queryKey: ['db-variables', id, isDbVariablesTabActive],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/metrics/db-variables`);
      if (!response.ok) throw new Error('Failed to fetch DB variables');
      return response.json();
    },
    enabled: Boolean(!!id && isDbVariablesTabActive),
    refetchInterval: isDbVariablesTabActive ? 60000 : false,
  });

  const {
    data: schemaAnalyzerData,
    isLoading: isLoadingSchemaAnalyzer,
    isFetching: isFetchingSchemaAnalyzer,
    error: schemaAnalyzerError,
    refetch: refetchSchemaAnalyzer,
  } = useQuery<SchemaAnalyzerResponse>({
    queryKey: ['schema-analyzer', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/schema-analyzer`);
      if (!response.ok) {
        let errorMessage = 'Failed to fetch schema analyzer insights';
        try {
          const errorBody = await response.json();
          errorMessage = errorBody?.detail || errorBody?.error?.message || errorMessage;
        } catch {
          // ignore parse errors
        }
        throw new Error(errorMessage);
      }
      return response.json();
    },
    enabled: Boolean(!!id && isSchemaAnalyzerTabActive),
    refetchInterval: isSchemaAnalyzerTabActive ? schemaAnalyzerRefreshInterval : false,
    refetchOnWindowFocus: false,
    placeholderData: (previousData) => previousData,
  });

  const {
    data: advisorInsightsData,
    isLoading: isLoadingAdvisorInsights,
    isFetching: isFetchingAdvisorInsights,
    error: advisorInsightsError,
    refetch: refetchAdvisorInsights,
  } = useQuery<AdvisorInsightsResponse>({
    queryKey: ['advisor-insights', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/advisors`);
      if (!response.ok) {
        let errorMessage = 'Failed to fetch advisor insights';
        try {
          const errorBody = await response.json();
          errorMessage = errorBody?.detail || errorBody?.error?.message || errorMessage;
        } catch {
          // ignore
        }
        throw new Error(errorMessage);
      }
      return response.json();
    },
    enabled: Boolean(!!id && activeTab === 'query-monitor'),
    refetchOnWindowFocus: false,
    placeholderData: (previousData) => previousData,
  });

  const {
    data: backupRunsData,
    isLoading: isLoadingBackupRuns,
    isFetching: isFetchingBackupRuns,
    refetch: refetchBackupRuns,
  } = useQuery<BackupRunsResponse>({
    queryKey: ['backup-runs', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/backups`);
      if (!response.ok) {
        const errorBody = await response.json().catch(() => ({ error: { message: response.statusText } }));
        throw new Error(errorBody.error?.message || 'Failed to fetch backup runs');
      }
      return response.json();
    },
    enabled: Boolean(!!id && activeTab === 'backups'),
    refetchInterval: activeTab === 'backups' ? 60000 : false,
    refetchOnWindowFocus: false,
    placeholderData: (previousData) => previousData,
  });

  const {
    data: backupPlansData,
    isLoading: isLoadingBackupPlans,
    isFetching: isFetchingBackupPlans,
    refetch: refetchBackupPlans,
  } = useQuery<BackupPlansResponse>({
    queryKey: ['backup-plans', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/backup-plans`);
      if (!response.ok) {
        const errorBody = await response.json().catch(() => ({ error: { message: response.statusText } }));
        throw new Error(errorBody.error?.message || 'Failed to fetch backup schedules');
      }
      return response.json();
    },
    enabled: Boolean(!!id && activeTab === 'backups'),
    refetchInterval: activeTab === 'backups' ? 60000 : false,
    refetchOnWindowFocus: false,
    placeholderData: (previousData) => previousData,
  });

  const {
    data: backupSummaryData,
    isFetching: isFetchingBackupSummary,
    refetch: refetchBackupSummary,
  } = useQuery<BackupSummaryResponse>({
    queryKey: ['backup-summary', id],
    queryFn: async () => {
      if (!id) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${id}/backup-summary`);
      if (!response.ok) {
        const errorBody = await response.json().catch(() => ({ error: { message: response.statusText } }));
        throw new Error(errorBody.error?.message || 'Failed to fetch backup summary');
      }
      return response.json();
    },
    enabled: Boolean(!!id && activeTab === 'backups'),
    refetchInterval: activeTab === 'backups' ? 60000 : false,
    refetchOnWindowFocus: false,
    placeholderData: (previousData) => previousData,
  });

  const dbGrowthSeries = Array.isArray(dbGrowthData?.series)
    ? dbGrowthData.series
        .filter((series: any) => series?.labels?.datname && !series?.labels?.relname)
        .map((series: any) => {
          const label = series.labels?.datname || 'database';
          const datapoints = Array.isArray(series.datapoints)
            ? series.datapoints
                .filter((point: any) => typeof point?.timestamp === 'number' && typeof point?.value === 'number')
                .map((point: any) => ({
                  x: point.timestamp * 1000,
                  y: point.value / (1024 * 1024 * 1024),
                }))
            : [];

          const latest = datapoints.length > 0 ? datapoints[datapoints.length - 1].y : 0;

          return {
            label,
            datapoints,
            latest,
          };
        })
        .filter((series: any) => series.datapoints.length > 0)
        .sort((a: any, b: any) => b.latest - a.latest)
    : [];

  const dbVariablesNodes = Array.isArray(dbVariablesData?.nodes) ? dbVariablesData.nodes : [];

  const dbVariableCategories = React.useMemo(() => {
    const categories = new Set<string>();
    dbVariablesNodes.forEach((node: any) => {
      (node?.variables || []).forEach((variable: any) => {
        if (variable?.category) {
          categories.add(variable.category);
        }
      });
    });
    return Array.from(categories).sort();
  }, [dbVariablesNodes]);

  const advisorRecommendations = React.useMemo(
    () => (advisorInsightsData?.recommendations ?? []).slice(),
    [advisorInsightsData?.recommendations],
  );

  const advisorSeverityCounts: Record<AdvisorSeverity, number> = React.useMemo(() => {
    const baseline: Record<AdvisorSeverity, number> = { critical: 0, warning: 0, info: 0 };
    if (advisorInsightsData?.severity_counts) {
      Object.entries(advisorInsightsData.severity_counts).forEach(([key, value]) => {
        if (key === 'critical' || key === 'warning' || key === 'info') {
          baseline[key] = value ?? 0;
        }
      });
    }
    return baseline;
  }, [advisorInsightsData?.severity_counts]);

  const advisorCategories = React.useMemo(() => {
    const categories = new Set<string>();
    advisorRecommendations.forEach((item) => {
      if (item.category) {
        categories.add(item.category);
      }
    });
    return Array.from(categories).sort((a, b) => a.localeCompare(b));
  }, [advisorRecommendations]);

  const effectiveAdvisorSeverityFilter = advisorSeverityFilter.length > 0 ? advisorSeverityFilter : (['critical', 'warning', 'info'] as AdvisorSeverity[]);

  const filteredAdvisorRecommendations = React.useMemo(() => {
    const query = advisorSearchTerm.trim().toLowerCase();
    return advisorRecommendations.filter((item) => {
      const matchesSeverity = effectiveAdvisorSeverityFilter.includes(item.severity);
      if (!matchesSeverity) return false;

      const matchesCategory = advisorCategoryFilter === 'all' || item.category === advisorCategoryFilter;
      if (!matchesCategory) return false;

      if (!query) return true;

      const haystacks = [
        item.title,
        item.summary,
        item.recommendation,
        item.impact,
        item.instance ?? '',
        item.category,
        ...(item.tags || []),
      ]
        .filter(Boolean)
        .map((value) => value.toLowerCase());

      return haystacks.some((value) => value.includes(query));
    });
  }, [advisorRecommendations, effectiveAdvisorSeverityFilter, advisorCategoryFilter, advisorSearchTerm]);

  const advisorGeneratedAtText = React.useMemo(() => {
    if (!advisorInsightsData?.generated_at) return null;
    try {
      return formatRelativeTime(new Date(advisorInsightsData.generated_at));
    } catch {
      return null;
    }
  }, [advisorInsightsData?.generated_at]);

  const advisorInsightsErrorMessage =
    advisorInsightsError instanceof Error ? advisorInsightsError.message : null;

  const schemaAnalyzerTables = schemaAnalyzerData?.tables_without_primary_keys ?? [];
  const schemaAnalyzerRedundantIndexes = schemaAnalyzerData?.redundant_indexes ?? [];

  const schemaAnalyzerGeneratedAtText = React.useMemo(() => {
    if (!schemaAnalyzerData?.generated_at) return null;
    try {
      return formatRelativeTime(new Date(schemaAnalyzerData.generated_at));
    } catch {
      return null;
    }
  }, [schemaAnalyzerData?.generated_at]);

  const schemaAnalyzerErrorMessage =
    schemaAnalyzerError instanceof Error ? schemaAnalyzerError.message : null;

  const fallbackBackupHost = React.useMemo(() => {
    if (cluster?.endpoints && typeof cluster.endpoints === 'object') {
      const endpoints = cluster.endpoints as Record<string, any>;
      const primaryEndpoint = endpoints.read_write || endpoints.primary || endpoints.write || endpoints.rw;
      if (primaryEndpoint) {
        return primaryEndpoint;
      }
    }
    if (typeof cluster?.endpoints === 'string' && cluster.endpoints) {
      return cluster.endpoints;
    }
    if (Array.isArray(cluster?.nodes) && cluster.nodes.length > 0) {
      const node = cluster.nodes[0];
      const host = node.ip || node.hostname;
      if (host) {
        const port = node.port || cluster?.port || 5432;
        return `${host}:${port}`;
      }
    }
    return '';
  }, [cluster?.endpoints, cluster?.nodes, cluster?.port]);

  const resetBackupWizard = React.useCallback(() => {
    setShowBackupEntryModal(false);
    setShowBackupWizard(false);
    setBackupWizardStep(1);
    setBackupForm(null);
    setBackupScheduleForm(null);
  }, []);

  const backupMethodSupportsEncryption = React.useCallback((method?: string | null) => {
    if (!method) return false;
    const normalized = method.toString().toLowerCase();
    return (
      normalized.startsWith('pgbackrest')
      || normalized === 'mysqldump'
      || normalized === 'xtrabackup'
      || normalized === 'percona-xtrabackup'
      || normalized === 'pg_dumpall'
      || normalized === 'pg_basebackup'
    );
  }, []);

  const applyBackupFormChange = React.useCallback(
    <K extends keyof BackupCreatePayload>(key: K, value: BackupCreatePayload[K]) => {
      setBackupForm((prev) => {
        if (!prev) return prev;
        const next: BackupCreatePayload = { ...prev, [key]: value };
        const methodValue =
          key === 'method' ? (typeof value === 'string' ? value : String(value ?? '')) : null;
        const shouldDisableEncryption =
          key === 'method' && !backupMethodSupportsEncryption(methodValue);
        if (shouldDisableEncryption) {
          next.advanced = { ...next.advanced, encryption_enabled: false };
        }
        return next;
      });
      setBackupScheduleForm((prev) => {
        if (!prev) return prev;
        const next: BackupSchedulePayload = { ...prev, [key]: value };
        const methodValue =
          key === 'method' ? (typeof value === 'string' ? value : String(value ?? '')) : null;
        const shouldDisableEncryption =
          key === 'method' && !backupMethodSupportsEncryption(methodValue);
        if (shouldDisableEncryption) {
          next.advanced = { ...next.advanced, encryption_enabled: false };
        }
        return next;
      });
    },
    [backupMethodSupportsEncryption],
  );

  const handleBackupHostSelect = React.useCallback(
    (value: string) => {
      if (value === 'auto') {
        applyBackupFormChange('backup_host', null);
      } else if (value === 'custom') {
        applyBackupFormChange('backup_host', '');
      } else {
        applyBackupFormChange('backup_host', value);
      }
    },
    [applyBackupFormChange],
  );

  const applyBackupAdvancedChange = React.useCallback(
    <K extends keyof BackupAdvancedSettingsForm>(key: K, value: BackupAdvancedSettingsForm[K]) => {
      setBackupForm((prev) => (prev ? { ...prev, advanced: { ...prev.advanced, [key]: value } } : prev));
      setBackupScheduleForm((prev) =>
        prev ? { ...prev, advanced: { ...prev.advanced, [key]: value } } : prev,
      );
    },
    [],
  );

  const applyBackupStorageChange = React.useCallback(
    <K extends keyof BackupStorageSettingsForm>(key: K, value: BackupStorageSettingsForm[K]) => {
      setBackupForm((prev) => (prev ? { ...prev, storage: { ...prev.storage, [key]: value } } : prev));
      setBackupScheduleForm((prev) =>
        prev ? { ...prev, storage: { ...prev.storage, [key]: value } } : prev,
      );
    },
    [],
  );

  const applyBackupScheduleChange = React.useCallback(
    <K extends keyof BackupSchedulePayload>(key: K, value: BackupSchedulePayload[K]) => {
      setBackupScheduleForm((prev) => (prev ? { ...prev, [key]: value } : prev));
    },
    [],
  );

  const createBackupMutation = useMutation({
    mutationFn: async (payload: BackupCreatePayload) => {
      if (!id) throw new Error('Cluster ID required');
      
      console.log('📦 Creating backup with payload:', payload);
      
      const response = await fetch(`/api/clusters/${id}/backups`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      
      console.log('📡 Backup API response status:', response.status);
      
      const data = await response.json().catch(async (err) => {
        const text = await response.text().catch(() => '');
        console.error('❌ Failed to parse response:', text);
        return { error: { message: response.statusText || 'Unknown error', details: text } };
      });
      
      if (!response.ok) {
        console.error('❌ Backup request failed:', data);
        throw new Error(data?.error?.message || data?.detail || `Failed to trigger backup job (${response.status})`);
      }
      
      console.log('✅ Backup job created:', data);
      return data;
    },
    onSuccess: (data: any) => {
      toast.success('Backup job submitted');
      queryClient.invalidateQueries({ queryKey: ['backup-runs', id] });
      invalidateJobs();
      if (data?.job?.id) {
        toast.info(`Track job ${data.job.id} in Tasks`);
      }
    },
    onError: (error: any) => {
      console.error('❌ Backup creation error:', error);
      const errorMessage = error?.message || error?.response?.data?.detail || 'Failed to create backup';
      toast.error(errorMessage);
    },
  });

  const createBackupPlanMutation = useMutation({
    mutationFn: async (payload: BackupSchedulePayload & { schedule_cron: string }) => {
      if (!id) throw new Error('Cluster ID required');
      const response = await fetch(`/api/clusters/${id}/backup-plans`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const raw = await response.text();
      let data: any = null;
      try {
        data = raw ? JSON.parse(raw) : null;
      } catch {
        data = null;
      }
      if (!response.ok) {
        const fallback =
          (data && (data.detail || data.error?.message)) ||
          (raw && raw.trim()) ||
          `Failed to create backup schedule (status ${response.status})`;
        throw new Error(fallback);
      }
      return (data || {}) as BackupPlanItem;
    },
    onSuccess: () => {
      toast.success('Backup schedule created');
      queryClient.invalidateQueries({ queryKey: ['backup-plans', id] });
      queryClient.invalidateQueries({ queryKey: ['backup-summary', id] });
    }  });

  const deleteBackupPlanMutation = useMutation({
    mutationFn: async (planId: string) => {
      const response = await fetch(`/api/backups/plans/${planId}`, {
        method: 'DELETE',
      });
      const data = await response.json().catch(() => (response.ok ? {} : { error: { message: response.statusText } }));
      if (!response.ok) {
        throw new Error(data?.detail || data?.error?.message || 'Failed to delete schedule');
      }
      return data;
    },
    onSuccess: () => {
      toast.success('Backup schedule removed');
      queryClient.invalidateQueries({ queryKey: ['backup-plans', id] });
      queryClient.invalidateQueries({ queryKey: ['backup-summary', id] });
    }  });

  const [updatingPlanId, setUpdatingPlanId] = React.useState<string | null>(null);
  const [executingPlanId, setExecutingPlanId] = React.useState<string | null>(null);

  const updateBackupPlanMutation = useMutation({
    mutationFn: async ({ planId, payload }: { planId: string; payload: Record<string, unknown> }) => {
      const response = await fetch(`/api/backups/plans/${planId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const raw = await response.text();
      let data: any = null;
      try {
        data = raw ? JSON.parse(raw) : null;
      } catch {
        data = null;
      }
      if (!response.ok) {
        const fallback =
          (data && (data.detail || data.error?.message)) ||
          (raw && raw.trim()) ||
          `Failed to update backup schedule (status ${response.status})`;
        throw new Error(fallback);
      }
      return data || {};
    },
    onMutate: ({ planId }) => {
      setUpdatingPlanId(planId);
    },
    onSuccess: () => {
      toast.success('Backup schedule updated');
      queryClient.invalidateQueries({ queryKey: ['backup-plans', id] });
      queryClient.invalidateQueries({ queryKey: ['backup-summary', id] });
      queryClient.invalidateQueries({ queryKey: ['backup-runs', id] });
    },
    onSettled: () => {
      setUpdatingPlanId(null);
    },
  });

  const runBackupPlanMutation = useMutation({
    mutationFn: async (planId: string) => {
      const response = await fetch(`/api/backups/plans/${planId}/run-now`, {
        method: 'POST',
      });
      const raw = await response.text();
      let data: any = null;
      try {
        data = raw ? JSON.parse(raw) : null;
      } catch {
        data = null;
      }
      if (!response.ok) {
        const fallback =
          (data && (data.detail || data.error?.message)) ||
          (raw && raw.trim()) ||
          `Failed to queue backup run (status ${response.status})`;
        throw new Error(fallback);
      }
      return data || {};
    },
    onMutate: (planId: string) => {
      setExecutingPlanId(planId);
    },
    onSuccess: () => {
      toast.success('Backup job queued');
      queryClient.invalidateQueries({ queryKey: ['backup-runs', id] });
      queryClient.invalidateQueries({ queryKey: ['backup-summary', id] });
      queryClient.invalidateQueries({ queryKey: ['tasks', id] });
    },
    onSettled: () => {
      setExecutingPlanId(null);
    },
  });

  const installPgBackrestMutation = useMutation({
    mutationFn: async (payload: { backup_host: string | null; storage_type: 'local' | 's3' | 'gcs'; install_on_all_nodes: boolean }) => {
      if (!id) throw new Error('Cluster ID required');
      const response = await fetch(`/api/clusters/${id}/backups/install-pgbackrest`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data?.detail || data?.error?.message || 'Failed to start pgBackRest installation');
      }
      return data;
    },
    onSuccess: () => {
      toast.success('pgBackRest installation job submitted. You will be notified when it finishes.');
    },
  });

  // Promote replica mutation - defined early to ensure it's available for handleNodeAction
  const promoteReplicaMutation = useMutation({
    mutationFn: async (replicaNodeId: string) => {
      console.log('[Promote Replica] Starting promotion for node:', replicaNodeId);
      const response = await fetch(`/api/clusters/${id}/promote-replica`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ replica_node_id: replicaNodeId }),
      });
      
      const responseData = await response.json().catch(() => ({}));
      
      if (!response.ok) {
        const errorMsg = responseData.error || responseData.detail || responseData.message || 'Failed to promote replica';
        console.error('[Promote Replica] Error response:', response.status, errorMsg);
        throw new Error(errorMsg);
      }
      
      console.log('[Promote Replica] Success:', responseData);
      return responseData;
    },
    onSuccess: (data) => {
      console.log('[Promote Replica] Promotion initiated successfully:', data);
      toast.success('Replica promotion initiated');
      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
      queryClient.invalidateQueries({ queryKey: ['clusters', id] });
      queryClient.invalidateQueries({ queryKey: ['tasks', id] });
    }  });

  const handleSubmitBackup = React.useCallback(async () => {
    if (!backupForm) {
      toast.error('Backup form is not initialized');
      return;
    }
    
    // Validate required fields
    const storage = backupForm.storage;
    if (!storage?.location) {
      toast.error('Storage location is required');
      return;
    }
    
    if (storage.location === 'controller' && !storage.directory?.trim()) {
      toast.error('Storage directory is required when using controller location');
      return;
    }
    
    if (storage.location === 'node' && !storage.node_directory?.trim()) {
      toast.error('Node directory is required when using node location');
      return;
    }
    
    try {
      console.log('📦 Submitting backup with form:', backupForm);
      await createBackupMutation.mutateAsync(backupForm);
      resetBackupWizard();
    } catch (error: any) {
      // Error already handled in mutation onError, but log for debugging
      console.error('❌ Backup submission error:', error);
    }
  }, [backupForm, createBackupMutation, resetBackupWizard]);

  const handleSubmitBackupPlan = React.useCallback(async () => {
    if (!backupScheduleForm) return;

    const missing: string[] = [];
    const trimmedCron = backupScheduleForm.schedule_cron?.trim() ?? '';
    if (!trimmedCron) {
      missing.push('cron expression');
    }

    const storage = backupScheduleForm.storage ?? backupForm?.storage;
    const location = storage?.location ?? 'controller';
    const controllerDir = storage?.directory?.trim() ?? '';
    const nodeDir = storage?.node_directory?.trim() ?? '';
    const subDir = storage?.subdirectory?.trim() ?? '';

    if (location === 'controller' && !controllerDir) {
      missing.push('storage directory');
    }
    if (location === 'node' && !nodeDir) {
      missing.push('node backup directory');
    }
    if (!subDir) {
      missing.push('backup subdirectory');
    }

    // Only validate databases for PostgreSQL clusters (Redis doesn't use databases)
    const isRedis = cluster?.engine?.toLowerCase()?.startsWith('redis') || cluster?.engine?.toLowerCase() === 'valkey';
    if (
      !isRedis &&
      backupScheduleForm.include_all_databases === false &&
      (!backupScheduleForm.databases || backupScheduleForm.databases.length === 0)
    ) {
      missing.push('database list');
    }

    if (missing.length > 0) {
      const label =
        missing.length === 1
          ? `${missing[0]} is required.`
          : `Please provide: ${missing.join(', ')}.`;
      toast.error(label);
      return;
    }

    const payload = {
      ...backupScheduleForm,
      schedule_cron: trimmedCron,
      storage: {
        ...(storage || {
          location: 'controller',
          directory: controllerDir,
          subdirectory: subDir,
          node_directory: nodeDir,
        }),
        directory: controllerDir || storage?.directory || '',
        node_directory: nodeDir || storage?.node_directory || '',
        subdirectory: subDir || storage?.subdirectory || '',
      },
    };

    try {
    await createBackupPlanMutation.mutateAsync(payload);
    resetBackupWizard();
    } catch {
      // errors already surfaced via mutation onError
    }
  }, [backupScheduleForm, backupForm?.storage, createBackupPlanMutation, resetBackupWizard, cluster]);

  const handleToggleBackupPlan = React.useCallback(
    async (plan: BackupPlanItem) => {
      await updateBackupPlanMutation.mutateAsync({
        planId: plan.id,
        payload: { enabled: !plan.enabled },
      });
    },
    [updateBackupPlanMutation],
  );

  const handleRunBackupPlanNow = React.useCallback(
    async (plan: BackupPlanItem) => {
      await runBackupPlanMutation.mutateAsync(plan.id);
    },
    [runBackupPlanMutation],
  );

  const backupRuns = backupRunsData?.items ?? [];
  const backupPlans = backupPlansData?.items ?? [];
  const backupSummary = backupSummaryData ?? null;
  const isCreatingBackup = createBackupMutation.isPending;
  const isCreatingBackupPlan = createBackupPlanMutation.isPending;
  const isDeletingBackupPlan = deleteBackupPlanMutation.isPending;
  const isInstallingPgBackrest = installPgBackrestMutation.isPending;

  const sortedBackupRuns = React.useMemo(() => backupRuns, [backupRuns]);
  const sortedBackupPlans = React.useMemo(() => {
    const copy = [...backupPlans];
    copy.sort((a, b) => {
      const aTime = a.next_run_at ? new Date(a.next_run_at).getTime() : Number.POSITIVE_INFINITY;
      const bTime = b.next_run_at ? new Date(b.next_run_at).getTime() : Number.POSITIVE_INFINITY;
      return aTime - bTime;
    });
    return copy;
  }, [backupPlans]);

  const backupSummaryCards = React.useMemo(() => {
    return [
      {
        label: 'Total backups',
        value: backupSummary?.total_runs ?? 0,
      },
      {
        label: 'Successful',
        value: backupSummary?.success_runs ?? 0,
      },
      {
        label: 'Failed',
        value: backupSummary?.failed_runs ?? 0,
      },
      {
        label: 'Last successful',
        value: backupSummary?.last_success_at ? formatRelativeTime(backupSummary.last_success_at) : '—',
        detail: backupSummary?.last_success_at ? formatDateTime(backupSummary.last_success_at) : null,
      },
    ];
  }, [backupSummary]);

  const upcomingScheduledRuns = React.useMemo(() => backupSummary?.upcoming_scheduled_runs ?? [], [backupSummary]);

  const schemaAnalyzerNavItems = React.useMemo(
    () => [
      {
        key: 'tables_without_pk' as const,
        label: 'Tables without primary keys',
        description: 'Identify tables that depend on heap scans for row lookups.',
        count: schemaAnalyzerTables.length,
      },
      {
        key: 'redundant_indexes' as const,
        label: 'Redundant indexes',
        description: 'Indexes fully covered by another index on the same table.',
        count: schemaAnalyzerRedundantIndexes.length,
      },
    ],
    [schemaAnalyzerTables.length, schemaAnalyzerRedundantIndexes.length],
  );

  useEffect(() => {
    if (dbVariableCategory !== 'all' && !dbVariableCategories.includes(dbVariableCategory)) {
      setDbVariableCategory('all');
    }
  }, [dbVariableCategories, dbVariableCategory]);

  const diffVariableNames = React.useMemo(() => {
    const differing = new Set<string>();
    if (!showVariableDiffOnly) {
      return differing;
    }

    const valueMap = new Map<string, Set<string>>();
    dbVariablesNodes.forEach((node: any) => {
      (node?.variables || []).forEach((variable: any) => {
        const name = variable?.name;
        if (!name) return;
        const valueKey = (() => {
          const raw = variable?.value;
          if (raw === null || raw === undefined) return 'null';
          if (typeof raw === 'number') return Number(raw).toFixed(8);
          return String(raw);
        })();

        if (!valueMap.has(name)) {
          valueMap.set(name, new Set());
        }
        valueMap.get(name)!.add(valueKey);
      });
    });

    valueMap.forEach((values, name) => {
      if (values.size > 1) {
        differing.add(name);
      }
    });

    return differing;
  }, [dbVariablesNodes, showVariableDiffOnly]);

  const filteredDbVariablesNodes = React.useMemo(() => {
    const searchTerm = dbVariableSearch.trim().toLowerCase();

    return dbVariablesNodes
      .map((node: any) => {
        const filteredVariables = (node?.variables || []).filter((variable: any) => {
          if (dbVariableCategory !== 'all' && variable?.category !== dbVariableCategory) {
            return false;
          }

          if (showVariableDiffOnly && !diffVariableNames.has(variable?.name)) {
            return false;
          }

          if (searchTerm) {
            const label = (variable?.display_name || variable?.name || '').toString().toLowerCase();
            if (!label.includes(searchTerm)) {
              return false;
            }
          }

          return true;
        });

        return {
          ...node,
          variables: filteredVariables,
        };
      })
      .filter((node: any) => node.variables && node.variables.length > 0);
  }, [dbVariablesNodes, dbVariableCategory, dbVariableSearch, diffVariableNames, showVariableDiffOnly]);

  const hasDbVariableMatches = React.useMemo(() => {
    // Check if there are any nodes with filtered variables
    if (filteredDbVariablesNodes.length === 0) {
      return false;
    }
    // Double-check that at least one node has variables
    return filteredDbVariablesNodes.some((node: any) => {
      const variables = node?.variables || [];
      return variables.length > 0;
    });
  }, [filteredDbVariablesNodes]);

  const numberFormatter = React.useMemo(() => new Intl.NumberFormat('en-US'), []);

  const formatByteValue = React.useCallback((value: number) => {
    if (!Number.isFinite(value)) return 'N/A';
    if (value <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
    let current = value;
    let index = 0;
    while (current >= 1024 && index < units.length - 1) {
      current /= 1024;
      index += 1;
    }
    const digits = current >= 100 ? current.toFixed(0) : current >= 10 ? current.toFixed(1) : current.toFixed(2);
    return `${digits.replace(/\.0+$/, '')} ${units[index]}`;
  }, []);

  const formatVariableValue = React.useCallback((variable: any) => {
    if (!variable) return 'N/A';
    const rawValue = Number(variable.value);
    if (!Number.isFinite(rawValue)) return 'N/A';

    switch (variable.value_type) {
      case 'bytes':
        return formatByteValue(rawValue);
      case 'boolean':
        return rawValue ? 'Enabled' : 'Disabled';
      case 'ratio':
        return `${(rawValue * 100).toFixed(1).replace(/\.0$/, '')}%`;
      case 'float':
        return rawValue.toFixed(2).replace(/\.00$/, '.0');
      case 'integer':
      case 'count':
      case 'cost':
        return numberFormatter.format(Math.round(rawValue));
      default:
        return numberFormatter.format(rawValue);
    }
  }, [formatByteValue, numberFormatter]);

  const dbVariablesErrorMessage = typeof dbVariablesData?.error === 'string'
    ? dbVariablesData.error
    : dbVariablesData?.error?.message || '';

  const queryMonitorStats = React.useMemo<QueryMonitorStats>(() => {
    const instancesRaw = Array.isArray(postgresqlMetricsData?.instances) ? postgresqlMetricsData.instances : [];

    const instances: QueryMonitorInstance[] = instancesRaw.map((raw: any) => {
      const tps = Number(raw?.tps) || 0;
      const selectPerSec = Number(raw?.selectPerSec) || 0;
      const insertPerSec = Number(raw?.insertPerSec) || 0;
      const updatePerSec = Number(raw?.updatePerSec) || 0;
      const deletePerSec = Number(raw?.deletePerSec) || 0;
      const slowQueriesPerSec = Number(raw?.slowQueriesPerSec) || 0;
      const connections = Number(raw?.connections) || 0;
      const activeConnections = Number(raw?.activeConnections) || 0;
      const maxConnections = Number(raw?.maxConnections) || 0;
      const cacheHitRatio =
        typeof raw?.cacheHitRatio === 'number' && Number.isFinite(raw.cacheHitRatio) ? raw.cacheHitRatio : null;
      const replicationLag =
        typeof raw?.replicationLag === 'number' && Number.isFinite(raw.replicationLag) ? raw.replicationLag : null;
      const totalQueriesPerSec = selectPerSec + insertPerSec + updatePerSec + deletePerSec;
      const connectionsUsagePct = maxConnections > 0 ? (connections / maxConnections) * 100 : null;

      return {
        instance: raw?.instance || 'unknown',
        status: raw?.status || 'unknown',
        tps,
        selectPerSec,
        insertPerSec,
        updatePerSec,
        deletePerSec,
        slowQueriesPerSec,
        connections,
        activeConnections,
        maxConnections,
        cacheHitRatio,
        replicationLag,
        totalQueriesPerSec,
        connectionsUsagePct,
      };
    }).sort((a, b) => b.totalQueriesPerSec - a.totalQueriesPerSec);

    const aggregatesSeed = instances.reduce(
      (acc, instance) => {
        acc.tps += instance.tps;
        acc.selectPerSec += instance.selectPerSec;
        acc.insertPerSec += instance.insertPerSec;
        acc.updatePerSec += instance.updatePerSec;
        acc.deletePerSec += instance.deletePerSec;
        acc.totalQueriesPerSec += instance.totalQueriesPerSec;
        acc.slowQueriesPerSec += instance.slowQueriesPerSec;
        acc.connections += instance.connections;
        acc.activeConnections += instance.activeConnections;
        acc.maxConnections += instance.maxConnections;
        if (instance.cacheHitRatio !== null) {
          acc.cacheHitSum += instance.cacheHitRatio;
          acc.cacheHitCount += 1;
        }
        if (instance.replicationLag !== null) {
          if (acc.maxReplicationLag === null || instance.replicationLag > acc.maxReplicationLag) {
            acc.maxReplicationLag = instance.replicationLag;
          }
        }
        return acc;
      },
      {
        tps: 0,
        selectPerSec: 0,
        insertPerSec: 0,
        updatePerSec: 0,
        deletePerSec: 0,
        totalQueriesPerSec: 0,
        slowQueriesPerSec: 0,
        connections: 0,
        activeConnections: 0,
        maxConnections: 0,
        cacheHitSum: 0,
        cacheHitCount: 0,
        maxReplicationLag: null as number | null,
      }
    );

    const avgCacheHitRatio =
      aggregatesSeed.cacheHitCount > 0 ? aggregatesSeed.cacheHitSum / aggregatesSeed.cacheHitCount : null;

    const aggregates: QueryMonitorAggregates = {
      tps: aggregatesSeed.tps,
      selectPerSec: aggregatesSeed.selectPerSec,
      insertPerSec: aggregatesSeed.insertPerSec,
      updatePerSec: aggregatesSeed.updatePerSec,
      deletePerSec: aggregatesSeed.deletePerSec,
      totalQueriesPerSec: aggregatesSeed.totalQueriesPerSec,
      slowQueriesPerSec: aggregatesSeed.slowQueriesPerSec,
      connections: aggregatesSeed.connections,
      activeConnections: aggregatesSeed.activeConnections,
      maxConnections: aggregatesSeed.maxConnections,
      avgCacheHitRatio,
      maxReplicationLag: aggregatesSeed.maxReplicationLag,
    };

    const lastUpdated = postgresqlMetricsData?.timestamp ? new Date(postgresqlMetricsData.timestamp) : null;

    return {
      instances,
      aggregates,
      lastUpdated,
    };
  }, [postgresqlMetricsData]);

  const queryMonitorLastUpdatedText = queryMonitorStats.lastUpdated ? formatRelativeTime(queryMonitorStats.lastUpdated) : null;

  const topQueries = React.useMemo<QueryMonitorTopQuery[]>(() => {
    if (!topQueriesData || !Array.isArray(topQueriesData?.queries)) {
      return [];
    }

    return (topQueriesData.queries as any[]).map((item) => ({
      database: item?.database ?? null,
      username: item?.username ?? null,
      queryid: item?.queryid ?? null,
      calls: Number(item?.calls ?? 0),
      rows: Number(item?.rows ?? 0),
      total_exec_time: Number(item?.total_exec_time ?? 0),
      total_exec_time_pct: Number(item?.total_exec_time_pct ?? 0),
      mean_exec_time: Number(item?.mean_exec_time ?? 0),
      min_exec_time: Number(item?.min_exec_time ?? 0),
      max_exec_time: Number(item?.max_exec_time ?? 0),
      stddev_exec_time: Number(item?.stddev_exec_time ?? 0),
      shared_blks_hit: Number(item?.shared_blks_hit ?? 0),
      shared_blks_read: Number(item?.shared_blks_read ?? 0),
      shared_blks_dirtied: Number(item?.shared_blks_dirtied ?? 0),
      shared_blks_written: Number(item?.shared_blks_written ?? 0),
      temp_blks_read: Number(item?.temp_blks_read ?? 0),
      temp_blks_written: Number(item?.temp_blks_written ?? 0),
      local_blks_hit: Number(item?.local_blks_hit ?? 0),
      local_blks_read: Number(item?.local_blks_read ?? 0),
      wal_bytes: Number(item?.wal_bytes ?? 0),
      mean_rows: Number(item?.mean_rows ?? 0),
      cache_hit_ratio: typeof item?.cache_hit_ratio === 'number' ? item.cache_hit_ratio : null,
      query: item?.query ?? null,
    }));
  }, [topQueriesData]);

  const topQueriesGeneratedAt = topQueriesData?.generated_at ?? null;

const topQueriesLastUpdatedText = topQueriesGeneratedAt ? formatRelativeTime(topQueriesGeneratedAt) : null;

const handleTopQueriesLimitChange = React.useCallback((value: number) => {
  setTopQueriesLimit(value);
}, []);

  const topQueriesErrorMessage = React.useMemo(() => {
    if (topQueriesError instanceof Error) {
      return topQueriesError.message;
    }
    if (typeof topQueriesData?.error === 'string') {
      return topQueriesData.error;
    }
    if (topQueriesData?.error?.message) {
      return topQueriesData.error.message;
    }
    return '';
  }, [topQueriesError, topQueriesData]);

  const queryOutliersGeneratedAt = queryOutliersData?.generated_at ?? null;
  const queryOutliersLastUpdatedText = queryOutliersGeneratedAt ? formatRelativeTime(queryOutliersGeneratedAt) : null;

  const queryOutliers = React.useMemo<QueryOutlier[]>(() => {
    const items = queryOutliersData?.outliers;
    if (!Array.isArray(items)) return [];
    return items.map((item: any) => ({
      queryid: item?.queryid ?? '',
      query: item?.query ?? null,
      z_score: Number(item?.z_score ?? 0),
      mean_exec_time_window_ms: Number(item?.mean_exec_time_window_ms ?? 0),
      baseline_mean_exec_time_ms: Number(item?.baseline_mean_exec_time_ms ?? 0),
      baseline_stddev_ms: Number(item?.baseline_stddev_ms ?? 0),
      delta_calls: Number(item?.delta_calls ?? 0),
      total_exec_time_window_ms: Number(item?.total_exec_time_window_ms ?? 0),
      max_exec_time_ms: Number(item?.max_exec_time_ms ?? 0),
      min_exec_time_ms: Number(item?.min_exec_time_ms ?? 0),
      rows: Number(item?.rows ?? 0),
      wal_bytes: Number(item?.wal_bytes ?? 0),
      sample_count: Number(item?.sample_count ?? 0),
    }));
  }, [queryOutliersData]);

  const queryOutliersErrorMessage = React.useMemo(() => {
    if (queryOutliersError instanceof Error) {
      return queryOutliersError.message;
    }
    if (typeof queryOutliersData?.error === 'string') {
      return queryOutliersData.error;
    }
    if (queryOutliersData?.error?.message) {
      return queryOutliersData.error.message;
    }
    return '';
  }, [queryOutliersError, queryOutliersData]);

  const handleOutlierMinSamplesChange = React.useCallback((value: number) => {
    setOutlierMinSamples(value);
  }, []);

  const handleOutlierSigmaChange = React.useCallback((value: number) => {
    setOutlierSigmaThreshold(value);
  }, []);

  const dbVariablesGeneratedAt = dbVariablesData?.generated_at;
  const orphanDbVariableInstances = Array.isArray(dbVariablesData?.orphan_instances)
    ? dbVariablesData.orphan_instances
    : [];

  const nodeMetricsMap: Record<string, NodeMetricSnapshot> = React.useMemo(() => {
    const nodesResponse = nodeMetricsData?.nodes;
    if (!nodesResponse || typeof nodesResponse !== 'object') return {};
    return nodesResponse as Record<string, NodeMetricSnapshot>;
  }, [nodeMetricsData?.nodes]);

  const nodesData = React.useMemo(() => {
    const sourceNodes =
      servicesData?.nodes && servicesData.nodes.length > 0 ? servicesData.nodes : cluster?.nodes || [];

    const serviceIndex = (servicesData?.services || []).reduce((acc: Record<string, any[]>, service: any) => {
      const keys: string[] = [];
      if (service.node) {
        const normalizedNode = service.node.toString().toLowerCase();
        keys.push(normalizedNode);
        const hostOnly = normalizedNode.split(':')[0];
        if (hostOnly && hostOnly !== normalizedNode) {
          keys.push(hostOnly);
        }
      }

      if (service.name) {
        keys.push(service.name.toString().toLowerCase());
      }

      keys.forEach((k) => {
        if (!k) return;
        if (!acc[k]) acc[k] = [];
        acc[k].push(service);
      });
      return acc;
    }, {});

    const normalizeRole = (node: any) => {
      const rawRole = (node.role || '').toString().toLowerCase();
      if (node.is_leader || rawRole === 'leader' || rawRole === 'primary' || rawRole === 'master') {
        return 'primary';
      }
      if (node.is_replica || ['replica', 'secondary', 'follower'].includes(rawRole)) {
        return 'replica';
      }
      if (rawRole === 'standby') {
        return 'standby';
      }
      return rawRole || 'unknown';
    };

    let nodes = sourceNodes.map((node: any) => {
      const inventoryServices: Record<string, string> | undefined =
        node.services && typeof node.services === 'object' && !Array.isArray(node.services)
          ? node.services
          : undefined;
      const role = normalizeRole(node);
      const baseIdentifiers = [node.ip, node.hostname, node.name, node.id]
        .filter(Boolean)
        .map((value: string) => value.toString().toLowerCase());

      const servicesForNode = baseIdentifiers
        .flatMap((key) => serviceIndex[key] || [])
        .filter((value, index, self) => self.indexOf(value) === index);

      const postgresService = servicesForNode.find((s: any) => {
        const type = (s.type || s.name || '').toString().toLowerCase();
        return type.includes('postgres');
      });

      const labelPort =
        typeof node.labels === 'object'
          ? node.labels.port ||
            node.labels.server_port ||
            node.labels.postgresql_port ||
            node.labels.pg_port ||
            node.labels.database_port
          : undefined;

      const derivedPort =
        node.port ||
        (postgresService?.port ? Number(postgresService.port) : undefined) ||
        (labelPort ? Number(labelPort) : undefined) ||
        (cluster?.port || 5432);

      const extendedIdentifiers = [...baseIdentifiers];
      if (node.ip && derivedPort) {
        extendedIdentifiers.push(`${node.ip}:${derivedPort}`.toLowerCase());
      }
      if (node.hostname && derivedPort) {
        extendedIdentifiers.push(`${node.hostname}:${derivedPort}`.toLowerCase());
      }

      const extendedServices = extendedIdentifiers
        .flatMap((key) => serviceIndex[key] || [])
        .filter((value, index, self) => self.indexOf(value) === index);

      const allServicesForNode = Array.from(new Set([...servicesForNode, ...extendedServices]));

      const primaryService = allServicesForNode[0];
      const type = node.type || primaryService?.name || primaryService?.type || (role !== 'unknown' ? role : 'node');
      const version = node.version || primaryService?.version || cluster?.version || '-';
      const lastSeen =
        node.last_seen ||
        node.lastSeen ||
        node.last_heartbeat_at ||
        node.updated_at ||
        node.updatedAt ||
        servicesData?.timestamp ||
        null;
      // Try multiple keys to find metrics: IP first, then hostname, then IP:port combination
      const nodeIp = node.ip || '';
      const nodeHostname = node.hostname || '';
      const metricsSnapshot = nodeMetricsMap[nodeIp] || nodeMetricsMap[nodeHostname] || nodeMetricsMap[`${nodeIp}:${derivedPort}`] || {};
      const statusOverride = metricsSnapshot.status;
      // Patroni /services response sets patroni_state; DB node.state can lag—prefer live Patroni for chip color
      const patroniLive =
        node.patroni_state != null && String(node.patroni_state).trim() !== ''
          ? String(node.patroni_state)
          : null;
      // Prefer live Patroni/state over stale inventory/TCP status so list & topology stay consistent
      const effectiveStatusForCategory =
        patroniLive ||
        (node.state != null && String(node.state).trim() !== '' ? String(node.state) : '') ||
        (node.status != null && String(node.status).trim() !== '' ? String(node.status) : '') ||
        undefined;
      let statusCategory = getNodeStatusCategory(effectiveStatusForCategory, null);
      
      // Only override statusCategory if metrics are available and indicate a real problem
      // Priority: node.status/node.state > metrics status (to prevent false negatives)
      const isOperationalFromNodeStatus = statusCategory === 'operational';
      const metricsHasData = metricsSnapshot.hasData === true;
      const metricsStatusIsOffline = statusOverride === 'offline';
      const metricsStatusIsUnknown = statusOverride === 'unknown' && metricsSnapshot.hasData === false;
      
      // Only override to failed if:
      // 1. Metrics explicitly say offline
      // 2. Metrics have data (not just missing/loading)
      // 3. Node status is NOT operational (don't override operational status with stale metrics)
      if (metricsStatusIsOffline && metricsHasData && !isOperationalFromNodeStatus) {
        statusCategory = 'failed';
      }
      // Only override to unknown if:
      // 1. Metrics have no data (hasData === false, not undefined/null)
      // 2. Node status is NOT operational (trust operational status over missing metrics)
      else if (metricsStatusIsUnknown && !isOperationalFromNodeStatus) {
        statusCategory = 'unknown';
      }
      // If metrics are not available yet (hasData is undefined/null) or node is operational,
      // keep the original statusCategory from node.status/node.state

      const roleLowerInfra = (role || '').toString().toLowerCase();
      if (roleLowerInfra === 'haproxy' || roleLowerInfra === 'load_balancer') {
        const hs = inventoryServices?.haproxy?.toString().toLowerCase();
        if (hs === 'active') {
          statusCategory = 'operational';
        } else if (hs === 'inactive') {
          statusCategory = 'offline';
        } else {
          /* SSH unreachable or not checked — row exists because LB is in cluster metadata */
          statusCategory = 'operational';
        }
      }

      return {
        ...node,
        role,
        type,
        version,
        lastSeen,
        services: allServicesForNode,
        inventoryServices,
        statusCategory,
        port: derivedPort,
        // Use telemetryStatus from backend if available, otherwise fallback to metricsSnapshot
        telemetryStatus: node.telemetryStatus || statusOverride || 'unknown',
        // Use telemetryHasData from backend if available, otherwise fallback to metricsSnapshot
        telemetryHasData: node.telemetryHasData !== undefined ? node.telemetryHasData : (metricsSnapshot.hasData ?? false),
      };
    });

    // HAProxy on an IP not stored as a DB Node (e.g. external LB) — still in cluster.labels / endpoints
    // Applies to PostgreSQL and MySQL/MariaDB/Galera (topology already shows LB; node list should match).
    const engineLowerMerge = (cluster?.engine || '').toLowerCase();
    const topologyLowerMerge = (cluster?.topology || '').toLowerCase();
    const mergeExternalHaproxy =
      engineLowerMerge.includes('postgres') ||
      engineLowerMerge.includes('timescale') ||
      engineLowerMerge.includes('mysql') ||
      engineLowerMerge.includes('mariadb') ||
      engineLowerMerge.includes('percona') ||
      topologyLowerMerge.includes('galera') ||
      topologyLowerMerge.includes('group_replication');
    if (mergeExternalHaproxy) {
      const seenIps = new Set(
        nodes
          .map((n: any) => (n.ip || n.hostname || '').toString().toLowerCase())
          .filter(Boolean),
      );
      const extras: any[] = [];
      const defaultLbPort =
        engineLowerMerge.includes('mysql') ||
        engineLowerMerge.includes('mariadb') ||
        engineLowerMerge.includes('percona') ||
        topologyLowerMerge.includes('galera')
          ? 3306
          : 5432;
      const addHaproxyRow = (ip: string, portNum: number) => {
        const k = ip.toLowerCase();
        if (!ip || seenIps.has(k)) return;
        seenIps.add(k);
        extras.push({
          id: `synthetic-haproxy-${k}`,
          ip,
          hostname: ip,
          role: 'haproxy',
          type: 'haproxy',
          status: 'running',
          state: 'running',
          port: portNum,
          version: cluster?.version || '-',
          statusCategory: 'operational' as NodeStatusCategory,
          lastSeen: servicesData?.timestamp || cluster?.updated_at || null,
        });
      };
      const lbl = cluster?.labels || {};
      for (const key of ['haproxy', 'load_balancer'] as const) {
        const lb = (lbl as Record<string, any>)[key];
        if (!lb || typeof lb !== 'object') continue;
        let ip: string | undefined = lb.node_ip || lb.ip;
        const ep = lb.endpoint;
        if (!ip && typeof ep === 'string' && ep.trim()) {
          ip = ep.split(':')[0].trim();
        }
        let port = defaultLbPort;
        if (typeof ep === 'string' && ep.includes(':')) {
          const p = parseInt(ep.split(':').pop() || '', 10);
          if (!Number.isNaN(p)) port = p;
        }
        if (ip) addHaproxyRow(ip, port);
      }
      const eps = cluster?.endpoints || {};
      for (const ek of ['load_balancer', 'external_lb', 'internal_lb', 'haproxy'] as const) {
        const ep = (eps as Record<string, any>)[ek];
        if (typeof ep !== 'string' || !ep.trim()) continue;
        const parts = ep.split(':');
        const h = parts[0]?.trim();
        const port = parts[1] ? parseInt(parts[1], 10) || defaultLbPort : defaultLbPort;
        if (h) addHaproxyRow(h, port);
      }
      if (extras.length) {
        nodes = [...nodes, ...extras];
      }
    }

    const counts = nodes.reduce(
      (
        acc: {
          total: number;
          primary: number;
          replica: number;
          online: number;
          statusCounts: {
            operational: number;
            failed: number;
            offline: number;
            shutdown: number;
            recovering: number;
            unknown: number;
          };
        },
        nodeItem: any,
      ) => {
        acc.total += 1;
        const category: NodeStatusCategory =
          nodeItem.statusCategory ||
          getNodeStatusCategory(
            nodeItem.patroni_state || nodeItem.state || nodeItem.status,
            null,
          );
        switch (category) {
          case 'operational':
            acc.online += 1;
            acc.statusCounts.operational += 1;
            break;
          case 'failed':
            acc.statusCounts.failed += 1;
            break;
          case 'offline':
            acc.statusCounts.offline += 1;
            break;
          case 'shutdown':
            acc.statusCounts.shutdown += 1;
            break;
          case 'recovering':
            acc.statusCounts.recovering += 1;
            break;
          default:
            acc.statusCounts.unknown += 1;
            break;
        }

        const role = (nodeItem.role || '').toString().toLowerCase();
        if (role === 'primary') {
          acc.primary += 1;
        } else if (['replica', 'standby'].includes(role)) {
          acc.replica += 1;
        }
        return acc;
      },
      {
        total: 0,
        primary: 0,
        replica: 0,
        online: 0,
        statusCounts: {
          operational: 0,
          failed: 0,
          offline: 0,
          shutdown: 0,
          recovering: 0,
          unknown: 0,
        },
      },
    );

    return {
      list: nodes,
      total: counts.total,
      primary: counts.primary,
      replica: counts.replica,
      online: counts.online,
      statusCounts: counts.statusCounts,
    };
  }, [
    servicesData?.nodes,
    servicesData?.services,
    servicesData?.timestamp,
    cluster?.nodes,
    cluster?.version,
    cluster?.labels,
    cluster?.endpoints,
    cluster?.engine,
    cluster?.updated_at,
    nodeMetricsMap,
  ]);

  const backupHostOptions = React.useMemo(() => {
    const options: Array<{ value: string; label: string; role: string }> = [];
    const nodes = Array.isArray(nodesData.list) ? nodesData.list : [];
    const seen = new Set<string>();

    // Determine default port based on engine
    const engineLower = (cluster?.engine || '').toLowerCase();
    const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
    const isMongo = engineLower.includes('mongodb');
    const isClickhouse = engineLower === 'clickhouse';
    const defaultPort = isRedis ? 6379 : isMongo ? 27017 : isClickhouse ? 9000 : 5432;
    
    nodes.forEach((node: any) => {
      const host = node?.ip || node?.hostname;
      if (!host) return;
      // Get port from node.port, node.labels, or use default based on engine
      let port = node?.port;
      if (!port && node?.labels && typeof node.labels === 'object') {
        if (isRedis) {
          port = node.labels.redis_port || defaultPort;
        } else if (isMongo) {
          port = node.labels.mongodb_port || defaultPort;
        } else if (isClickhouse) {
          port = node.labels.clickhouse_port || defaultPort;
        } else {
          port = node.labels.postgres_port || defaultPort;
        }
      }
      port = port || cluster?.port || defaultPort;
      const value = `${host}:${port}`;
      if (seen.has(value)) return;
      seen.add(value);

      const role = (node?.role || '').toString().toLowerCase();
      const roleLabel =
        role === 'primary' || role === 'master'
          ? (isRedis ? 'Master' : 'Primary')
          : role === 'replica'
            ? 'Replica'
            : role
              ? role.charAt(0).toUpperCase() + role.slice(1)
              : 'Node';

      options.push({
        value,
        label: `${roleLabel} • ${host}:${port}`,
        role,
      });
    });

    return options;
  }, [nodesData.list, cluster?.port]);

  const preferredBackupHost = React.useMemo(() => {
    if (backupHostOptions.length > 0) {
      const engineLower = (cluster?.engine || '').toLowerCase();
      const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
      // For Redis/MongoDB, look for 'master' or 'primary'; for PostgreSQL/MySQL same
      const primaryOption = backupHostOptions.find((option) =>
        (isRedis || engineLower.includes('mongodb')) ? (option.role === 'master' || option.role === 'primary') : option.role === 'primary'
      );
      return primaryOption?.value || backupHostOptions[0].value;
    }
    return fallbackBackupHost || null;
  }, [backupHostOptions, fallbackBackupHost, cluster?.engine]);

  const initializeBackupForms = React.useCallback(
    (mode: 'on_demand' | 'schedule') => {
      const engineLower = (cluster?.engine || '').toLowerCase();
      const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
      const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
      const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
      const isMongo = engineLower.includes('mongodb');
      const isClickhouse = engineLower === 'clickhouse';
      
      // Determine default method and paths based on engine
      let defaultMethod: string;
      let defaultNodeDirectory: string;
      let defaultSubdirectory: string;
      
      if (isRedis) {
        defaultMethod = 'redis-rdb';
        defaultNodeDirectory = '/var/lib/redis/backups';
        defaultSubdirectory = 'REDIS-BACKUP-%I';
      } else if (isMongo) {
        defaultMethod = 'mongodump';
        defaultNodeDirectory = '/var/lib/mongodb/backups';
        defaultSubdirectory = 'MONGODB-BACKUP-%I';
      } else if (isMySQL) {
        defaultMethod = 'mysqldump';
        defaultNodeDirectory = '/var/lib/mysql/backups';
        defaultSubdirectory = 'MYSQL-BACKUP-%I';
      } else if (isClickhouse) {
        defaultMethod = 'clickhouse-native';
        defaultNodeDirectory = '/var/lib/clickhouse/backups';
        defaultSubdirectory = 'CLICKHOUSE-BACKUP-%I';
      } else {
        // PostgreSQL default
        defaultMethod = 'pg_basebackup';
        defaultNodeDirectory = '/var/lib/postgresql/backups';
        defaultSubdirectory = 'BACKUP-%I';
      }
      
      const baseForm: BackupCreatePayload = {
        method: defaultMethod,
        backup_host: preferredBackupHost,
        databases: isRedis ? null : null, // Redis doesn't use databases field
        include_all_databases: !isRedis, // Relevant for PostgreSQL and MySQL
        notes: '',
        advanced: {
          compression_enabled: true,
          compression_level: 6,
          retention_enabled: true,
          retention_days: 31,
          encryption_enabled: false,
        },
        storage: {
          location: 'controller',
          directory: '/home/ubuntu/backups',
          subdirectory: defaultSubdirectory,
          node_directory: defaultNodeDirectory,
        },
      };

      setBackupForm(baseForm);
      setBackupScheduleForm({
        ...baseForm,
        schedule_cron: '0 2 * * *',
        name: '',
        starts_at: new Date().toISOString(),
      });
      setBackupWizardMode(mode);
      setBackupWizardStep(1);
      setShowBackupEntryModal(false);
      setShowBackupWizard(true);
    },
    [preferredBackupHost, cluster?.engine],
  );

  const backupHostSelectValue = React.useMemo(() => {
    if (!backupForm) return 'auto';
    if (backupForm.backup_host === null) return 'auto';
    if (backupForm.backup_host === '') return 'custom';
    return backupHostOptions.some((option) => option.value === backupForm.backup_host)
      ? backupForm.backup_host
      : 'custom';
  }, [backupForm, backupHostOptions]);

  const backupHostSummaryLabel = React.useMemo(() => {
    if (!backupForm) return 'Primary endpoint (auto)';
    if (backupForm.backup_host === null) return 'Primary endpoint (auto)';
    if (backupHostSelectValue === 'custom' && backupForm.backup_host === '') {
      return 'Custom host';
    }
    return backupForm.backup_host || 'Primary endpoint (auto)';
  }, [backupForm, backupHostSelectValue]);

  const isEncryptionSupported = React.useMemo(
    () => backupMethodSupportsEncryption(backupForm?.method),
    [backupForm?.method, backupMethodSupportsEncryption],
  );

  const handleInstallPgBackrest = React.useCallback(async () => {
    if (!backupForm) return;
    const storageLocation = backupForm.storage?.location ?? 'controller';
    const storageType: 'local' | 's3' | 'gcs' =
      storageLocation === 'controller'
        ? 'local'
        : storageLocation === 'node'
          ? 'local'
          : storageLocation === 's3'
            ? 's3'
            : storageLocation === 'gcs'
              ? 'gcs'
              : 'local';
    const backupHostValue = backupForm.backup_host && backupForm.backup_host.trim().length > 0 ? backupForm.backup_host.trim() : null;
    try {
      await installPgBackrestMutation.mutateAsync({
        backup_host: backupHostValue,
        storage_type: storageType,
        install_on_all_nodes: true,
      });
    } catch {
      // Handled by mutation onError toast
    }
  }, [backupForm, installPgBackrestMutation]);

  const endpointsInfo = React.useMemo(() => {
    let readWrite = 'No endpoints available';
    let readOnly: string[] = [];

    const endpoints = cluster?.endpoints;
    if (endpoints) {
      if (typeof endpoints === 'string') {
        try {
          const parsed = JSON.parse(endpoints);
          readWrite = parsed.read_write || readWrite;
          readOnly = parsed.read_only ? (Array.isArray(parsed.read_only) ? parsed.read_only : [parsed.read_only]) : readOnly;
        } catch {
          readWrite = endpoints;
        }
      } else if (typeof endpoints === 'object') {
        readWrite = endpoints.read_write || readWrite;
        if (endpoints.read_only) {
          readOnly = Array.isArray(endpoints.read_only) ? endpoints.read_only : [endpoints.read_only];
        }
      }
    }

    // Use read_write_endpoint from services if available
    if (!readWrite || readWrite === 'No endpoints available') {
      if (servicesData?.read_write_endpoint) {
        readWrite = servicesData.read_write_endpoint;
      }
    }

    if (readOnly.length === 0 && servicesData?.read_only_endpoints) {
      readOnly = Array.isArray(servicesData.read_only_endpoints)
        ? servicesData.read_only_endpoints
        : [servicesData.read_only_endpoints];
    }

    // Determine default port based on engine
    const engineLowerE = (cluster?.engine || '').toLowerCase();
    const isRedisE = engineLowerE.startsWith('redis') || engineLowerE === 'valkey';
    const isMongoE = engineLowerE.includes('mongodb');
    const defaultPort = isRedisE ? 6379 : isMongoE ? 27017 : 5432;

    if (servicesData?.services) {
      const replicaServices = servicesData.services.filter((service: any) => (
        (service.role && ['replica', 'standby'].includes(service.role.toLowerCase())) ||
        (service.type && service.type.toLowerCase().includes('replica'))
      ));

      replicaServices.forEach((service: any) => {
        if (service.node) {
          const host = service.node;
          const port = service.port || defaultPort;
          readOnly.push(`${host}:${port}`);
        }
      });
    }

    if (readOnly.length === 0 && nodesData.list.length > 0) {
      nodesData.list
        .filter((node: any) => ['replica', 'standby'].includes((node.role || '').toLowerCase()))
        .forEach((node: any) => {
          const host = node.ip || node.hostname;
          if (!host) return;
          // Get port from node.port, node.labels, or use default based on engine
          let port = node.port;
          if (!port && node.labels && typeof node.labels === 'object') {
            port = isRedisE
              ? (node.labels.redis_port || defaultPort)
              : isMongoE
                ? (node.labels.mongodb_port || defaultPort)
                : (node.labels.server_port || defaultPort);
          }
          port = port || defaultPort;
          readOnly.push(`${host}:${port}`);
        });
    }

    const seen = new Set<string>();
    const normalizedReadOnly = readOnly
      .map((ep) => ep.trim())
      .filter((ep) => {
        if (!ep) return false;
        const lower = ep.toLowerCase();
        if (seen.has(lower)) return false;
        seen.add(lower);
        return true;
      });

    const normalizedReadWrite = (readWrite || '').trim();
    const filteredReadOnly = normalizedReadOnly.filter((ep) => ep && ep !== normalizedReadWrite);

    return {
      readWrite: normalizedReadWrite || 'No endpoints available',
      readOnly: filteredReadOnly,
    };
  }, [cluster?.endpoints, nodesData.list, servicesData?.services, servicesData?.read_only_endpoints]);

  // IPs that are the actual HAProxy host(s) — never the Galera/DB members.
  const knownHaproxyIps = React.useMemo(() => {
    const ips = new Set<string>();
    const add = (raw?: string | null) => {
      const ip = (raw || '').toString().split(':')[0].trim().toLowerCase();
      if (ip) ips.add(ip);
    };
    const endpoints = (cluster?.endpoints && typeof cluster.endpoints === 'object')
      ? (cluster.endpoints as Record<string, any>)
      : {};
    for (const key of ['load_balancer', 'external_lb', 'internal_lb', 'haproxy'] as const) {
      const ep = endpoints[key];
      if (typeof ep === 'string') add(ep);
    }
    const labels = (cluster?.labels && typeof cluster.labels === 'object')
      ? (cluster.labels as Record<string, any>)
      : {};
    for (const key of ['haproxy', 'load_balancer'] as const) {
      const lb = labels[key];
      if (!lb || typeof lb !== 'object') continue;
      add(lb.node_ip || lb.ip);
      if (typeof lb.endpoint === 'string') add(lb.endpoint);
    }
    for (const node of nodesData.list || []) {
      const role = (node.role || node.type || '').toString().toLowerCase();
      if (role === 'haproxy' || role === 'load_balancer') {
        add(node.ip || node.hostname);
      }
    }
    return ips;
  }, [cluster?.endpoints, cluster?.labels, nodesData.list]);

  const loadBalancerServices = React.useMemo(() => {
    return (servicesData?.services || []).filter((service: any) => {
      const type = (service.type || service.name || '').toString().toLowerCase();
      // Only HAProxy / dedicated LB — do NOT match ProxySQL (contains "proxy")
      return type.includes('haproxy') || type.includes('load_balancer') || type === 'load-balancer';
    }).map((service: any) => {
      const nodes = Array.isArray(service.nodes) ? service.nodes : [];
      // Keep only real LB hosts. Probing every DB node for haproxy=inactive used to inflate 1/4.
      const filteredNodes = nodes.filter((n: any) => {
        const ip = (n.ip || '').toString().toLowerCase();
        const st = (n.status || '').toString().toLowerCase();
        const isUp = st === 'running' || st === 'active';
        if (knownHaproxyIps.size > 0) {
          return knownHaproxyIps.has(ip);
        }
        return isUp;
      });
      return { ...service, nodes: filteredNodes };
    }).filter((service: any) => {
      const nodes = Array.isArray(service.nodes) ? service.nodes : [];
      if (nodes.length > 0) return true;
      const status = (service.overall_status || service.status || '').toString().toLowerCase();
      return status === 'running' || status === 'active' || status === 'healthy' || knownHaproxyIps.size > 0;
    });
  }, [servicesData?.services, knownHaproxyIps]);

  // Check if load balancer is configured in cluster endpoints
  const hasLoadBalancerInEndpoints = React.useMemo(() => {
    if (knownHaproxyIps.size > 0) return true;
    if (!cluster?.endpoints || typeof cluster.endpoints !== 'object') {
      return false;
    }
    const endpoints = cluster.endpoints as Record<string, any>;
    return !!(
      endpoints.load_balancer ||
      endpoints.internal_lb ||
      endpoints.external_lb ||
      (cluster.labels && typeof cluster.labels === 'object' && cluster.labels.load_balancer)
    );
  }, [cluster?.endpoints, cluster?.labels, knownHaproxyIps]);

  const monitoringServices = React.useMemo(() => {
    return (servicesData?.services || []).filter((service: any) => {
      const type = (service.type || service.name || '').toString().toLowerCase();
      return type.includes('prometheus') || type.includes('grafana') || type.includes('monitor');
    });
  }, [servicesData?.services]);

  const headerIndicatorChips = React.useMemo<Array<{
    key: string;
    label: string;
    state: IndicatorState;
    title?: string;
    content: React.ReactNode;
  }>>(() => {
    if (!cluster) return [];

    const chips: Array<{
      key: string;
      label: string;
      state: IndicatorState;
      title?: string;
      content: React.ReactNode;
    }> = [];
    const clusterLabels = (cluster.labels && typeof cluster.labels === 'object' && cluster.labels !== null)
      ? cluster.labels
      : {};

    const nodesList = Array.isArray(nodesData.list) ? nodesData.list : [];
    const topologyLower = (cluster.topology || '').toString().toLowerCase();
    const engineLowerChip = (cluster.engine || '').toString().toLowerCase();
    const isGaleraTopology =
      ['galera', 'wsrep'].includes(topologyLower) ||
      ((engineLowerChip.includes('mysql') || engineLowerChip.includes('mariadb') || engineLowerChip.includes('percona')) &&
        ['ha', 'multi-master'].includes(topologyLower));
    // All-primary topologies: pgedge / multi-master / Galera (no classic replicas)
    const isMasterMaster =
      topologyLower === 'master-master' ||
      topologyLower === 'multi-master' ||
      topologyLower === 'pgedge' ||
      isGaleraTopology;
    const isPgStandaloneHeader = clusterIsPgStandalone({
      engine: cluster?.engine,
      topology: cluster?.topology,
      labels: clusterLabels as Record<string, unknown>,
    });
    const primaryNodes = nodesList.filter((node: any) => (node.role || '').toString().toLowerCase() === 'primary');
    const primaryNode = primaryNodes[0];
    const replicaNodes = isMasterMaster ? [] : nodesList.filter((node: any) => (node.role || '').toString().toLowerCase() === 'replica');

    const parseBooleanFlag = (input: any): boolean | undefined => {
      if (input === undefined || input === null) return undefined;
      if (typeof input === 'boolean') return input;
      if (typeof input === 'number') return input !== 0;
      if (typeof input === 'string') {
        const normalized = input.trim().toLowerCase();
        if (['true', '1', 'yes', 'y', 'on', 'enabled', 'enable'].includes(normalized)) return true;
        if (['false', '0', 'no', 'n', 'off', 'disabled', 'disable'].includes(normalized)) return false;
      }
      return undefined;
    };

    const autoPrimaryFlag = parseBooleanFlag(
      clusterLabels.auto_recovery_primary
        ?? clusterLabels.autoRecoveryPrimary
        ?? clusterLabels.auto_recovery
        ?? clusterLabels.autoRecovery
    );
    const autoReplicaFlag = parseBooleanFlag(
      clusterLabels.auto_recovery_replica
        ?? clusterLabels.autoRecoveryReplica
        ?? clusterLabels.auto_recovery
        ?? clusterLabels.autoRecovery
    );

    const resolvedPrimaryAuto = autoPrimaryFlag ?? Boolean(primaryNode);
    const resolvedReplicaAuto = autoReplicaFlag ?? (replicaNodes.length > 0);

    const cloudHeader = clusterLabels.cluster_type === 'cloud_managed';
    const cloudInstances: Array<{ id?: string; role?: string; status?: string }> =
      cloudHeader ? (cloudHeaderActivity?.backup?.instances || []) : [];
    const autoItems: HeaderIndicatorItem[] = [];

    if (!cloudHeader && (primaryNode || autoPrimaryFlag !== undefined)) {
      // AUTO chip color = feature on/off (+ config gaps), not node health (see NODE • Primary for health).
      const primaryAutoVisualState: IndicatorState = !resolvedPrimaryAuto
        ? 'info'
        : primaryNode
          ? 'success'
          : 'warning';

      const primaryStatusLine = primaryNode
        ? `${primaryNode.hostname || primaryNode.ip}: ${(primaryNode.status || primaryNode.state || primaryNode.statusCategory || 'unknown').toString()}`
        : 'No primary node detected.';
      const primaryAutoTitle = [
        `Auto-recovery: ${resolvedPrimaryAuto ? 'enabled' : 'disabled'} (from cluster labels or default when a primary exists).`,
        'Chip color: green = enabled with a primary in metadata; amber = enabled but no primary row; gray = disabled. Primary health (red/amber/green) is on NODE • Primary.',
        primaryStatusLine,
      ].join('\n');

      autoItems.push({
        key: 'auto-primary',
        state: primaryAutoVisualState,
        title: primaryAutoTitle,
        content: (
          <span className="flex items-center gap-1">
            <span>Primary</span>
            <span className="font-semibold">{resolvedPrimaryAuto ? 'Enabled' : 'Disabled'}</span>
          </span>
        ),
      });
    }

    if (!cloudHeader && (replicaNodes.length > 0 || autoReplicaFlag !== undefined) && !isMasterMaster) {
      const replicaAutoVisualState: IndicatorState = !resolvedReplicaAuto
        ? 'info'
        : replicaNodes.length === 0
          ? 'warning'
          : 'success';

      const replicaDetailLines =
        replicaNodes.length > 0
          ? replicaNodes.map((node: any) => `${node.hostname || node.ip}: ${node.status || node.state || 'unknown'}`).join('\n')
          : 'No replica nodes in metadata.';
      const replicaAutoTitle = [
        `Replica auto-recovery: ${resolvedReplicaAuto ? 'enabled' : 'disabled'} (from cluster labels or default when replicas exist).`,
        'Chip color: green = enabled and at least one replica in metadata; amber = enabled but no replica rows; gray = disabled. Readiness (0/N Ready) and per-node health are on NODE • Replica.',
        replicaDetailLines,
      ].join('\n');

      autoItems.push({
        key: 'auto-replica',
        state: replicaAutoVisualState,
        title: replicaAutoTitle,
        content: (
          <span className="flex items-center gap-1">
            <span>{`Replica${replicaNodes.length > 1 ? 's' : ''}`}</span>
            <span className="font-semibold">{resolvedReplicaAuto ? 'Enabled' : 'Disabled'}</span>
          </span>
        ),
      });
    }

    if (autoItems.length > 0) {
      autoItems.forEach((item) => {
        chips.push({
          key: item.key,
          label: 'Auto',
          state: item.state,
          title: item.title,
          content: item.content,
        });
      });
    }

    const nodeItems: HeaderIndicatorItem[] = [];
    if (cloudHeader) {
      const writer = cloudInstances.find((item) => item.role === 'writer');
      const readers = cloudInstances.filter((item) => item.role === 'reader');
      nodeItems.push({
        key: 'node-primary',
        state: writer ? awsInstanceIndicator(writer.status) : 'info',
        title: writer
          ? `${writer.id} is ${writer.status || 'unknown'}. This follows the Aurora instance.`
          : 'Waiting for the Aurora instance status.',
        content: (
          <span className="flex items-center gap-1">
            <span>Primary</span>
            <span className="font-mono text-[0.65rem] leading-none text-gray-600 dark:text-neutral-300">
              {primaryNode?.hostname || primaryNode?.ip || writer?.id || 'Unknown'}
            </span>
            {writer?.status && <span className="font-semibold">{writer.status}</span>}
          </span>
        ),
      });
      if (readers.length === 0) {
        nodeItems.push({
          key: 'node-replica',
          state: 'info',
          title: 'This reader endpoint has no Aurora instance. Restarting the writer does not take a separate replica down.',
          content: (
            <span className="flex items-center gap-1">
              <span>Replica</span>
              <span className="font-semibold">No instance</span>
            </span>
          ),
        });
      } else {
        const ready = readers.filter((item) => (item.status || '').toLowerCase() === 'available').length;
        const states = readers.map((item) => awsInstanceIndicator(item.status));
        const replicaState: IndicatorState = states.every((item) => item === 'success')
          ? 'success'
          : states.some((item) => item === 'error')
            ? 'error'
            : 'warning';
        nodeItems.push({
          key: 'node-replica',
          state: replicaState,
          title: readers.map((item) => `${item.id}: ${item.status || 'unknown'}`).join('\n'),
          content: (
            <span className="flex items-center gap-1">
              <span>{readers.length > 1 ? 'Replicas' : 'Replica'}</span>
              <span className="font-semibold">{`${ready}/${readers.length} Ready`}</span>
            </span>
          ),
        });
      }
    } else if (isMasterMaster && primaryNodes.length > 0) {
      primaryNodes.forEach((node: any, idx: number) => {
        nodeItems.push({
          key: `node-primary-${node.ip || node.hostname || idx}`,
          state: mapNodeCategoryToIndicator(node.statusCategory),
          title: `Status: ${(node.status || node.state || node.statusCategory || 'unknown').toString()}`,
          content: (
            <span className="flex items-center gap-1">
              <span>Primary</span>
              <span className="font-mono text-[0.65rem] leading-none text-gray-600 dark:text-neutral-300">
                {node.hostname || node.ip}
              </span>
            </span>
          ),
        });
      });
    } else if (primaryNode) {
      nodeItems.push({
        key: 'node-primary',
        state: mapNodeCategoryToIndicator(primaryNode.statusCategory),
        title: `Status: ${(primaryNode.status || primaryNode.state || primaryNode.statusCategory || 'unknown').toString()}`,
        content: (
          <span className="flex items-center gap-1">
            <span>Primary</span>
            <span className="font-mono text-[0.65rem] leading-none text-gray-600 dark:text-neutral-300">
              {primaryNode.hostname || primaryNode.ip}
            </span>
          </span>
        ),
      });
    } else {
      nodeItems.push({
        key: 'node-primary-missing',
        state: 'error',
        title: 'No primary node detected',
        content: <span>Primary Missing</span>,
      });
    }

    if (!cloudHeader && replicaNodes.length > 0) {
      const healthyReplicaCount = replicaNodes.filter((node: any) => mapNodeCategoryToIndicator(node.statusCategory) === 'success').length;
      // Count operational nodes (including recovering/starting)
      const operationalReplicaCount = replicaNodes.filter((node: any) => {
        const indicator = mapNodeCategoryToIndicator(node.statusCategory);
        return indicator === 'success' || indicator === 'warning';
      }).length;
      
      const replicaState: IndicatorState =
        healthyReplicaCount === replicaNodes.length
          ? 'success'
          : healthyReplicaCount === 0 && operationalReplicaCount === 0
            ? 'error'
            : 'warning';

      nodeItems.push({
        key: 'node-replica',
        state: replicaState,
        title: replicaNodes.map((node: any) => `${node.hostname || node.ip}: ${node.status || node.state || 'unknown'}`).join('\n'),
        content: (
          <span className="flex items-center gap-1">
            <span>{`Replica${replicaNodes.length > 1 ? 's' : ''}`}</span>
            <span className="font-semibold">{`${healthyReplicaCount}/${replicaNodes.length} Ready`}</span>
            {operationalReplicaCount > healthyReplicaCount && (
              <span className="ml-1 text-xs text-gray-500 dark:text-neutral-400">
                ({operationalReplicaCount - healthyReplicaCount} recovering)
              </span>
            )}
          </span>
        ),
      });
    } else if (!cloudHeader && !isMasterMaster && !isPgStandaloneHeader) {
      nodeItems.push({
        key: 'node-replica-none',
        state: 'warning',
        title: 'No replica nodes detected',
        content: <span>Replica Not Detected</span>,
      });
    }

    nodeItems.forEach((item) => {
      chips.push({
        key: item.key,
        label: 'Node',
        state: item.state,
        title: item.title,
        content: item.content,
      });
    });

    const haproxyItems: HeaderIndicatorItem[] = [];

    if (loadBalancerServices.length > 0 || knownHaproxyIps.size > 0) {
      const isUp = (status: unknown) => {
        const s = (status || '').toString().toLowerCase();
        return s === 'running' || s === 'active' || s === 'healthy';
      };
      const hostStatus = new Map<string, string>();
      for (const service of loadBalancerServices) {
        for (const n of Array.isArray(service.nodes) ? service.nodes : []) {
          const ip = (n.ip || '').toString().toLowerCase();
          if (!ip) continue;
          if (knownHaproxyIps.size > 0 && !knownHaproxyIps.has(ip)) continue;
          hostStatus.set(ip, (n.status || 'unknown').toString());
        }
      }
      // Ensure designated LB IPs appear even if services payload omitted them
      for (const ip of knownHaproxyIps) {
        if (!hostStatus.has(ip)) hostStatus.set(ip, 'unknown');
      }
      const totalHosts = hostStatus.size || 1;
      const runningHosts = [...hostStatus.values()].filter((s) => isUp(s)).length;
      const haproxyState: IndicatorState =
        runningHosts === totalHosts && runningHosts > 0
          ? 'success'
          : runningHosts > 0
            ? 'warning'
            : 'warning';

      const haproxyTitleLines = [
        ...(runningHosts < totalHosts
          ? ['Amber means at least one HAProxy host is down or not reported.']
          : []),
        ...[...hostStatus.entries()].map(([ip, status]) => `Node: ${ip} • Status: ${status}`),
      ];

      haproxyItems.push({
        key: 'haproxy-status',
        state: haproxyState,
        title: haproxyTitleLines.join('\n'),
        content: (
          <span className="flex items-center gap-1">
            <span>Status</span>
            <span className="font-semibold">
              {`${runningHosts}/${totalHosts} Running`}
            </span>
          </span>
        ),
      });
    } else if (hasLoadBalancerInEndpoints) {
      // Load balancer is configured but service status not yet available
      // This can happen right after installation before services query refreshes
      const lbEndpoint = (cluster.endpoints as Record<string, any>)?.load_balancer ||
                         (cluster.endpoints as Record<string, any>)?.internal_lb ||
                         (cluster.endpoints as Record<string, any>)?.external_lb ||
                         '';
      haproxyItems.push({
        key: 'haproxy-configured',
        state: 'success',
        title: `Load balancer configured at ${lbEndpoint}. Service status will be available shortly.`,
        content: <span>Configured</span>,
      });
    } else if (
      (cluster.topology || '').toLowerCase().includes('ha') &&
      !isGaleraTopology
    ) {
      haproxyItems.push({
        key: 'haproxy-missing',
        state: 'warning',
        title: 'HA topology detected but HAProxy service not reported',
        content: <span>Pending Setup</span>,
      });
    } else {
      haproxyItems.push({
        key: 'haproxy-optional',
        state: 'info',
        title: isGaleraTopology
          ? 'Galera is multi-primary; HAProxy is optional and was not installed for this cluster.'
          : 'HAProxy is optional for this topology',
        content: <span>Not Configured</span>,
      });
    }

    haproxyItems.forEach((item) => {
      chips.push({
        key: item.key,
        label: 'HAProxy',
        state: item.state,
        title: item.title,
        content: item.content,
      });
    });

    // Check if this is a cloud-managed cluster
    const clusterType = clusterLabels.cluster_type || clusterLabels.imported_cluster_type;
    const isCloudManaged = clusterType === 'cloud_managed';
    
    const prometheusUrl = clusterLabels.prometheus_url || clusterLabels.prometheus_endpoint;
    const promItems: HeaderIndicatorItem[] = [];

    const prometheusServices = monitoringServices.filter((service: any) =>
      (service.name || service.type || '').toString().toLowerCase().includes('prometheus')
    );

    if (isCloudManaged) {
      // For cloud-managed clusters, Prometheus is not applicable (query-based monitoring)
      promItems.push({
        key: 'prometheus-cloud-managed',
        state: 'success',
        title: 'Cloud-managed cluster uses query-based monitoring',
        content: <span>Query-Based</span>,
      });
    } else if (prometheusServices.length > 0) {
      const runningCount = prometheusServices.filter((service: any) => (
        (service.status || '').toString().toLowerCase() === 'running'
      )).length;
      const promState: IndicatorState =
        runningCount === prometheusServices.length
          ? 'success'
          : runningCount === 0
            ? 'error'
            : 'warning';

      promItems.push({
        key: 'prometheus-status',
        state: promState,
        title: prometheusServices
          .map((service: any) => {
            const node = service.node || 'unknown';
            const port = service.port || '';
            const status = (service.status || 'unknown').toString();
            const label = service.service || service.name || 'prometheus';
            return `${label}: ${node}${port ? `:${port}` : ''} • Status: ${status}`;
          })
          .join('\n'),
        content: (
          <span className="flex items-center gap-1">
            <span>Status</span>
            <span className="font-semibold">
              {`${runningCount}/${prometheusServices.length} Running`}
            </span>
          </span>
        ),
      });
    } else if (prometheusUrl) {
      promItems.push({
        key: 'prometheus-linked',
        state: 'success',
        title: typeof prometheusUrl === 'string' ? prometheusUrl : undefined,
        content: <span>Linked</span>,
      });
    } else {
      // Lab/self-managed: Prometheus usually runs on the control plane and scrapes exporters via file_sd
      promItems.push({
        key: 'prometheus-external',
        state: 'success',
        title:
          'Prometheus is not installed on cluster nodes. Metrics use the platform Prometheus (exporters on :9100/:9104).',
        content: <span>External</span>,
      });
    }

    promItems.forEach((item) => {
      chips.push({
        key: item.key,
        label: 'Prometheus',
        state: item.state,
        title: item.title,
        content: item.content,
      });
    });

    return chips.map((chip) => ({
      ...chip,
      content: (
        <span className="flex items-center gap-1">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
            {chip.label}
          </span>
          <span aria-hidden="true" className="text-gray-400 dark:text-neutral-500">•</span>
          <span className="text-xs text-gray-700 dark:text-neutral-200">{chip.content}</span>
        </span>
      ),
    }));
  }, [cluster, nodesData, loadBalancerServices, monitoringServices, cloudHeaderActivity, knownHaproxyIps]);

  const tasksList = React.useMemo(
    () =>
      jobItems
        .filter((task) => task.cluster_id === id)
        .sort(
          (a, b) =>
            new Date(b.started_at || b.created_at || 0).getTime() -
            new Date(a.started_at || a.created_at || 0).getTime(),
        )
        .slice(0, 10),
    [jobItems, id],
  );

  const recentTask = tasksList[0];

  useEffect(() => {
    if (showRepairModal && recentTask?.status === 'failed' && recentTask?.payload) {
      const payload = recentTask.payload;
      setRepairFormData(prev => ({
        ...prev,
        sshUser: payload.ssh_config?.user || prev.sshUser,
        sshKeyPath: payload.ssh_config?.key_path || prev.sshKeyPath,
        primaryNodes: payload.nodes?.primary ? (Array.isArray(payload.nodes.primary) ? payload.nodes.primary.join(', ') : Object.keys(payload.nodes.primary || {}).join(', ')) : prev.primaryNodes,
        dbPassword: payload.node_config?.db_password || prev.dbPassword,
        replicationPassword: payload.node_config?.replication_password || prev.replicationPassword,
        extensions: payload.extensions?.join(', ') || prev.extensions,
      }));
    }
  }, [showRepairModal, recentTask]);

  // Port and data directory follow the cluster engine, not a fixed PostgreSQL path.
  useEffect(() => {
    if (!createReplicaFormData.usePackageDefault) return;
    const layout = replicaLayoutForEngine(cluster?.engine, cluster?.version);
    setCreateReplicaFormData(prev => ({
      ...prev,
      port: layout.port,
      dataDirectory: layout.dataDirectory,
      version: cluster?.version || prev.version,
    }));
  }, [cluster?.engine, cluster?.version, createReplicaFormData.usePackageDefault]);

  // Auto-select primary node when cluster data is available or modal is opened
  useEffect(() => {
    if (!showAddReplicaModal) return;
    
    // Get nodes from servicesData (Patroni) or cluster.nodes (database)
    const availableNodes = servicesData?.nodes || cluster?.nodes || [];
    
    if (availableNodes.length > 0) {
      // Find primary/leader node
      const primaryNodes = availableNodes.filter((n: any) => 
        n.role === 'primary' || 
        n.role === 'leader' || 
        n.is_leader || 
        (!n.role && !n.is_leader === false)
      );
      
      const primary = primaryNodes.length > 0 ? primaryNodes[0] : availableNodes[0];
      
      if (primary) {
        // Use IP as primary identifier (most reliable)
        const primaryIdentifier = primary.ip || primary.hostname || primary.id || primary.name || '';
        if (primaryIdentifier) {
          setCreateReplicaFormData(prev => {
            // Always update when modal opens or data changes, even if value is the same
            // This ensures the value is set immediately
            return {
              ...prev,
              primaryNode: primaryIdentifier,
              version: cluster?.version || prev.version
            };
          });
        }
      }
    }
  }, [cluster, servicesData, showAddReplicaModal, createReplicaStep]);

  // Auto-select primary node and load SSH config when entering step 3
  useEffect(() => {
    // Get nodes from servicesData (Patroni) or cluster.nodes (database)
    const availableNodes = servicesData?.nodes || cluster?.nodes || [];
    
    if (createReplicaStep === 3 && availableNodes.length > 0) {
      // Find primary/leader node
      const primary = availableNodes.find((n: any) => 
        n.role === 'primary' || 
        n.role === 'leader' || 
        n.is_leader || 
        (!n.role && !n.is_leader === false)
      ) || availableNodes[0]; // Fallback to first node if no primary found
      
      if (primary) {
        // Use IP as primary identifier (most reliable)
        const primaryIdentifier = primary.ip || primary.hostname || primary.id || primary.name || '';
        if (primaryIdentifier) {
          setCreateReplicaFormData(prev => {
            // Always update when entering step 3, even if already set
            return {
              ...prev,
              primaryNode: primaryIdentifier,
              version: cluster?.version || prev.version
            };
          });
        }
      }

      // Try to get SSH config from cluster metadata or recent jobs
      const recentProvisionJob = jobItems
        .filter((task) => task.cluster_id === id && task.type === 'provision_cluster')
        .sort(
          (a, b) =>
            new Date(b.started_at || b.created_at || 0).getTime() -
            new Date(a.started_at || a.created_at || 0).getTime(),
        )[0];

      const sshConfig = recentProvisionJob?.payload?.ssh_config;
      if (sshConfig) {
        setCreateReplicaFormData((prev) => ({
            ...prev,
            sshUser: sshConfig.user || prev.sshUser,
            sshKeyPath: sshConfig.key_path || prev.sshKeyPath,
            sshPort: sshConfig.port?.toString() || prev.sshPort,
            sshPassword: sshConfig.password || prev.sshPassword,
            sshSudoPassword: sshConfig.sudo_password || prev.sshSudoPassword,
          }));
        }
      }
  }, [createReplicaStep, cluster, servicesData, jobItems, id]);

  // Test SSH connection to a replica node
  const testSshConnection = async (host: string, index: number) => {
    // Skip if SSH credentials not ready
    if (!createReplicaFormData.sshUser || !createReplicaFormData.sshPort || (!createReplicaFormData.sshKeyPath && !createReplicaFormData.sshPassword)) {
      setNodeSshStatus(prev => ({
        ...prev,
        [index]: {
          status: 'error',
          message: `Missing SSH credentials. Please fill in:\n- SSH User: ${createReplicaFormData.sshUser || 'not set'}\n- SSH Port: ${createReplicaFormData.sshPort || 'not set'}\n- SSH Key Path or Password: ${createReplicaFormData.sshKeyPath ? 'key set' : createReplicaFormData.sshPassword ? 'password set' : 'not set'}`
        }
      }));
      return;
    }

    if (!host.trim()) {
      setNodeSshStatus(prev => ({ ...prev, [index]: { status: 'idle' } }));
      return;
    }

    // Set checking status
    setNodeSshStatus(prev => ({ ...prev, [index]: { status: 'checking' } }));

    try {
      // Prepare SSH config payload
      const sshPayload: any = {
        host,
        ssh_user: createReplicaFormData.sshUser,
        ssh_port: parseInt(createReplicaFormData.sshPort) || 22,
      };

      if (createReplicaFormData.sshKeyPath) {
        sshPayload.ssh_key_path = createReplicaFormData.sshKeyPath;
      }
      if (createReplicaFormData.sshPassword) {
        sshPayload.ssh_password = createReplicaFormData.sshPassword;
      }
      if (createReplicaFormData.sshSudoPassword) {
        sshPayload.ssh_sudo_password = createReplicaFormData.sshSudoPassword;
      }

      // Call API to test SSH connection (with longer timeout - 30 seconds)
      const response = await api.post('/clusters/test-ssh', sshPayload, {
        timeout: 30000, // 30 seconds for SSH connection test
      });

      if (response.data.success) {
        setNodeSshStatus(prev => ({
          ...prev,
          [index]: { status: 'success', message: 'SSH connection successful' }
        }));
      } else {
        const errorMsg = response.data.error || response.data.detail || 'SSH connection failed';
        throw new Error(errorMsg);
      }
    } catch (error: any) {
      let errorMessage = 'Cannot connect via SSH';
      
      // Try to extract detailed error message from various error formats
      if (error?.response?.data) {
        const data = error.response.data;
        if (typeof data === 'string') {
          errorMessage = data;
        } else if (data.detail) {
          errorMessage = data.detail;
        } else if (data.error) {
          errorMessage = data.error;
        } else if (data.message) {
          errorMessage = data.message;
        }
      } else if (error?.message) {
        errorMessage = error.message;
      }

      // Provide more specific error messages
      if (errorMessage.includes("Authentication failed") || errorMessage.toLowerCase().includes("authentication")) {
        errorMessage += "\n\nPlease check:\n- SSH user is correct\n- SSH key path is valid or password is correct\n- SSH key has proper permissions (chmod 600)";
      } else if (errorMessage.includes("Connection timeout") || errorMessage.includes("Connection refused") || errorMessage.includes("timeout") || errorMessage.includes("refused")) {
        errorMessage += "\n\nPlease check:\n- Host is reachable\n- SSH port is correct (default: 22)\n- Firewall allows SSH connections\n- SSH service is running on the target host";
      } else if (errorMessage.includes("Network unreachable") || errorMessage.includes("No route to host") || errorMessage.includes("unreachable")) {
        errorMessage += "\n\nPlease check:\n- Host IP/hostname is correct\n- Network connectivity to the host\n- VPN or network tunnel is established (if required)";
      } else if (errorMessage.includes("not found") || errorMessage.includes("404")) {
        errorMessage += "\n\nPlease check:\n- Backend server is running\n- API endpoint /clusters/test-ssh is available\n- CORS is configured correctly";
      } else if (errorMessage.includes("503") || errorMessage.includes("paramiko")) {
        errorMessage += "\n\nPlease check:\n- Backend: pip install paramiko\n- Backend server is running";
      }

      console.error('SSH connection test error:', error);
      setNodeSshStatus(prev => ({
        ...prev,
        [index]: { status: 'error', message: errorMessage }
      }));
    }
  };

  // Auto-test SSH for current input (debounced)
  useEffect(() => {
    if (currentNodeInput.trim() && createReplicaFormData.sshUser && createReplicaFormData.sshPort && (createReplicaFormData.sshKeyPath || createReplicaFormData.sshPassword)) {
      const timerKey = -1;
      if (sshTestTimers.current[timerKey]) {
        clearTimeout(sshTestTimers.current[timerKey]);
      }

      sshTestTimers.current[timerKey] = setTimeout(() => {
        testSshConnection(currentNodeInput.trim(), -1);
      }, 1000);
    } else if (!currentNodeInput.trim()) {
      setNodeSshStatus(prev => {
        const newStatus = { ...prev };
        delete newStatus[-1];
        return newStatus;
      });
    }

    return () => {
      if (sshTestTimers.current[-1]) {
        clearTimeout(sshTestTimers.current[-1]);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentNodeInput, createReplicaFormData.sshUser, createReplicaFormData.sshKeyPath, createReplicaFormData.sshPassword, createReplicaFormData.sshPort]);

  // Auto-test SSH when node IPs change (debounced)
  useEffect(() => {
    createReplicaFormData.nodes.forEach((node, index) => {
      const timerKey = index;
      if (sshTestTimers.current[timerKey]) {
        clearTimeout(sshTestTimers.current[timerKey]);
      }

      if (node.trim() && createReplicaFormData.sshUser && createReplicaFormData.sshPort && (createReplicaFormData.sshKeyPath || createReplicaFormData.sshPassword)) {
        sshTestTimers.current[timerKey] = setTimeout(() => {
          testSshConnection(node, index);
        }, 1000); // 1 second debounce
      } else {
        setNodeSshStatus(prev => ({ ...prev, [index]: { status: 'idle' } }));
      }
    });

    return () => {
      Object.values(sshTestTimers.current).forEach(timer => clearTimeout(timer));
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [createReplicaFormData.nodes.join(','), createReplicaFormData.sshUser, createReplicaFormData.sshKeyPath, createReplicaFormData.sshPassword, createReplicaFormData.sshPort, createReplicaFormData.sshSudoPassword]);

  const handleRepair = async () => {
    setRepairLoading(true);
    try {
      const primaryNodes = repairFormData.primaryNodes.split(',').map((n: string) => n.trim()).filter(Boolean);
      const response = await fetch(`/api/clusters/${id}/repair`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ssh_config: {
            user: repairFormData.sshUser,
            key_path: repairFormData.sshKeyPath,
            password: repairFormData.sshPassword || undefined,
            port: repairFormData.sshPort,
            sudo_password: repairFormData.sudoPassword || undefined,
          },
          node_config: {
            server_port: 5432,
            db_password: repairFormData.dbPassword,
            replication_password: repairFormData.replicationPassword,
          },
          primary_nodes: primaryNodes,
          extensions: repairFormData.extensions.split(',').map((e: string) => e.trim()).filter(Boolean),
        }),
      });
      
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to start repair' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to start repair');
      }
      
      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      invalidateJobs();
      setShowRepairModal(false);
      toast.success('Repair job started successfully');
      
      // Show job progress if job ID is returned
      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
    } catch (error: any) {
      toast.error(`Failed to start repair: ${error?.message || 'Unknown error'}`);
    } finally {
      setRepairLoading(false);
    }
  };

  const handleViewLogs = (taskId: string) => {
    window.open(`/tasks/${taskId}/logs`, '_blank');
  };

  // Handler for Add Replica Node
  const handleAddReplica = async () => {
    if (createReplicaFormData.nodes.length === 0) {
      toast.error('Please add at least one replica node');
      return;
    }

    setCreateReplicaLoading(true);
    try {
      const layout = replicaLayoutForEngine(cluster?.engine, cluster?.version);
      const dbPort = parseInt(createReplicaFormData.port, 10) || parseInt(layout.port, 10);
      const nodes = createReplicaFormData.nodes.map((node) => ({
        host: node.trim(),
        port: dbPort,
        data_directory: createReplicaFormData.dataDirectory || layout.dataDirectory,
      }));

      const response = await fetch(`/api/clusters/${id}/replicas`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          nodes,
          ssh_config: {
            user: createReplicaFormData.sshUser,
            key_path: createReplicaFormData.sshKeyPath || undefined,
            password: createReplicaFormData.sshPassword || undefined,
            port: parseInt(createReplicaFormData.sshPort) || 22,
            sudo_password: createReplicaFormData.sshSudoPassword || undefined,
          },
          primary_node: createReplicaFormData.primaryNode,
          port: dbPort,
          data_directory: createReplicaFormData.dataDirectory || layout.dataDirectory,
          use_package_default: createReplicaFormData.usePackageDefault,
          install_software: createReplicaFormData.installSoftware,
          include_in_load_balancer: createReplicaFormData.includeInLoadBalancer,
          synchronous_replication: createReplicaFormData.synchronousReplication,
          instance_name: createReplicaFormData.instanceName || undefined,
          version: createReplicaFormData.version || cluster?.version,
          replica_mode: replicaMode || 'create_new',
        }),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to add replica nodes' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to add replica nodes');
      }

      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      invalidateJobs();
      setShowAddReplicaModal(false);
      toast.success('Replica nodes addition started successfully');

      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
    } catch (error: any) {
      toast.error(`Failed to add replica nodes: ${error?.message || 'Unknown error'}`);
    } finally {
      setCreateReplicaLoading(false);
    }
  };

  const handleAddGaleraNode = async () => {
    const nodes = addGaleraFormData.nodesText.split(/[\n,]/).map((s) => s.trim()).filter(Boolean);
    if (nodes.length === 0) {
      toast.error('Enter at least one node IP or hostname');
      return;
    }
    if (!addGaleraFormData.sshUser || (!addGaleraFormData.sshKeyPath && !addGaleraFormData.sshPassword)) {
      toast.error('SSH user and either key path or password are required');
      return;
    }
    setAddGaleraLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/galera-nodes`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          nodes: nodes.map((host) => ({ host })),
          ssh_config: {
            user: addGaleraFormData.sshUser,
            port: parseInt(addGaleraFormData.sshPort, 10) || 22,
            key_path: addGaleraFormData.sshKeyPath || undefined,
            password: addGaleraFormData.sshPassword || undefined,
          },
        }),
      });
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.error || err.detail || 'Failed to add Galera node(s)');
      }
      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      invalidateJobs();
      setShowAddGaleraNodeModal(false);
      setAddGaleraFormData({ nodesText: '', sshUser: 'root', sshPort: '22', sshKeyPath: '', sshPassword: '' });
      toast.success(data.message || 'Add Galera node(s) job started');
      if (data.job_id) {
        setCurrentJobId(data.job_id);
        setShowJobProgress(true);
      }
    } catch (error: any) {
      toast.error(error?.message || 'Failed to add Galera node(s)');
    } finally {
      setAddGaleraLoading(false);
    }
  };

  // Handler for Add Load Balancer
  const handleAddLoadBalancer = async (formData: { lb_type?: string; health_check_path?: string; lb_node_ip?: string; node_id?: string; ssh_config?: any }) => {
    setLoadBalancerLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/load-balancer`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formData),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to add load balancer' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to add load balancer');
      }

      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      setShowLoadBalancerModal(false);
      toast.success('Load balancer addition started successfully');

      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
    } catch (error: any) {
      toast.error(`Failed to add load balancer: ${error?.message || 'Unknown error'}`);
    } finally {
      setLoadBalancerLoading(false);
    }
  };

  // Handler for Add PgBouncer
  const handleAddPgBouncer = async (formData: any) => {
    setPgBouncerLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/pgbouncer`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formData),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to add PgBouncer' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to add PgBouncer');
      }

      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      setShowPgBouncerModal(false);
      toast.success('PgBouncer addition started successfully');

      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
    } catch (error: any) {
      toast.error(`Failed to add PgBouncer: ${error?.message || 'Unknown error'}`);
    } finally {
      setPgBouncerLoading(false);
    }
  };

  // Handler for Change RPC Token
  const handleChangeRpcToken = async (newToken: string) => {
    setRpcTokenLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/rpc-token`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ new_token: newToken }),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to change RPC token' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to change RPC token');
      }

      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      setShowRpcTokenModal(false);
      toast.success('RPC token changed successfully');
    } catch (error: any) {
      toast.error(`Failed to change RPC token: ${error?.message || 'Unknown error'}`);
    } finally {
      setRpcTokenLoading(false);
    }
  };

  // Handler for Create Replica Cluster
  const handleCreateReplicaCluster = async (formData: { replica_name: string; region?: string; node_count?: number; machine_type?: string; storage_gb?: number; nodes?: any; ssh_config?: any; install_software?: boolean; extensions?: string[]; profile?: any }) => {
    setReplicaClusterLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/replica-cluster`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formData),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to create replica cluster' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to create replica cluster');
      }

      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['clusters'] });
      setShowReplicaClusterModal(false);
      toast.success('Replica cluster creation started successfully');

      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
    } catch (error: any) {
      toast.error(`Failed to create replica cluster: ${error?.message || 'Unknown error'}`);
    } finally {
      setReplicaClusterLoading(false);
    }
  };

  // Handler for Enable TimescaleDB
  const handleEnableTimescaleDB = async (enabled: boolean = true) => {
    setTimescaleLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/timescaledb`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled }),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to toggle TimescaleDB' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to toggle TimescaleDB');
      }

      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      setShowTimescaleModal(false);
      toast.success(`TimescaleDB ${enabled ? 'enabled' : 'disabled'} successfully`);
    } catch (error: any) {
      toast.error(`Failed to toggle TimescaleDB: ${error?.message || 'Unknown error'}`);
    } finally {
      setTimescaleLoading(false);
    }
  };

  // Handler for Schedule Maintenance
  const handleScheduleMaintenance = async (formData: {
    title: string;
    description?: string;
    window_start?: string;
    window_end?: string;
    pre_checks?: string[];
    steps?: string[];
    rollback_steps?: string[];
  }) => {
    setScheduleMaintenanceLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/schedule-maintenance`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formData),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to schedule maintenance' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to schedule maintenance');
      }

      await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      queryClient.invalidateQueries({ queryKey: ['jobs', id] });
      queryClient.invalidateQueries({ queryKey: ['maintenance-windows', id] });
      setShowScheduleMaintenanceModal(false);
      toast.success('Maintenance window scheduled. Alerts stay silent until it ends.');
    } catch (error: any) {
      toast.error(`Failed to schedule maintenance: ${error?.message || 'Unknown error'}`);
    } finally {
      setScheduleMaintenanceLoading(false);
    }
  };

  // Handler for Upgrade Cluster
  const handleUpgradeCluster = async (formData: {
    target_version: string;
    maintenance_window_start?: string;
    maintenance_window_end?: string;
    description?: string;
  }) => {
    setUpgradeLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/maintenance/upgrade`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formData),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ error: 'Failed to upgrade cluster' }));
        throw new Error(errorData.error || errorData.detail || 'Failed to upgrade cluster');
      }

      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      queryClient.invalidateQueries({ queryKey: ['jobs', id] });
      setShowUpgradeModal(false);
      toast.success(`Upgrade job created: ${cluster?.version} → ${formData.target_version}`);
      
      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
    } catch (error: any) {
      toast.error(`Failed to upgrade cluster: ${error?.message || 'Unknown error'}`);
    } finally {
      setUpgradeLoading(false);
    }
  };

  // Handler for Sync Prometheus Targets
  const [syncPrometheusLoading, setSyncPrometheusLoading] = useState(false);
  const [repairExportersLoading, setRepairExportersLoading] = useState(false);
  const handleRepairExporters = async () => {
    if (
      !confirm(
        'Repair / install missing exporters on all nodes?\n\nThis detects node/DB exporters, installs any that are missing, and rebinds localhost listeners. Runs as a background job so large clusters will not time out. The database engine is not restarted.'
      )
    ) {
      return;
    }
    setRepairExportersLoading(true);
    try {
      const response = await fetch(`/api/clusters/${id}/install-exporters`, { method: 'POST' });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data?.error || data?.detail || 'Repair exporters failed');
      }
      const jobId = data?.job?.id || data?.job_id;
      if (jobId) {
        setCurrentJobId(jobId);
        setShowJobProgress(true);
        toast.success(data?.message || 'Exporter repair queued');
      } else {
        toast.success(data?.message || 'Exporters repaired. Metrics may take ~30s to appear.');
      }
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      queryClient.invalidateQueries({ queryKey: ['anomaly-health-score', id] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-metrics'] });
      setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: ['anomaly-health-score', id] });
      }, 35000);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to repair exporters');
    } finally {
      setRepairExportersLoading(false);
    }
  };
  const handleSyncPrometheusTargets = async (allClusters: boolean = false) => {
    setSyncPrometheusLoading(true);
    try {
      const endpoint = allClusters 
        ? '/api/clusters/sync-all-prometheus-targets'
        : `/api/clusters/${id}/sync-prometheus-targets`;
      
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({ detail: 'Sync failed' }));
        throw new Error(errorData.error?.message || errorData.detail || 'Sync failed');
      }

      const data = await response.json();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      queryClient.invalidateQueries({ queryKey: ['dashboard-metrics'] });
      queryClient.invalidateQueries({ queryKey: ['monitoring-overview'] });
      
      if (allClusters) {
        if (data.failed_clusters === data.total_clusters && data.total_clusters > 0) {
          toast.warning(
            data.results?.[0]?.reason || data.results?.[0]?.error || 'No targets written for any cluster. Add nodes to clusters first.',
            { autoClose: 6000 }
          );
        } else {
          toast.success(
            `Prometheus targets synced for ${data.synced_clusters ?? 0} cluster(s). ${data.failed_clusters ? `${data.failed_clusters} skipped. ` : ''}Wait 30-60s for Prometheus to refresh.`,
            { autoClose: 5000 }
          );
        }
      } else if (data.success === false) {
        toast.warning(
          data.reason || data.note || 'No targets written. Add nodes to this cluster then sync again.',
          { autoClose: 6000 }
        );
      } else {
        toast.success(
          `Prometheus targets synced successfully. Please wait 30-60 seconds for Prometheus to refresh.`,
          { autoClose: 5000 }
        );
      }
    } catch (error: any) {
      toast.error(error?.message || 'Failed to sync Prometheus targets');
    } finally {
      setSyncPrometheusLoading(false);
    }
  };

  const setMongoLoading = (key: keyof typeof mongoOpsLoading, value: boolean) => {
    setMongoOpsLoading((prev) => ({ ...prev, [key]: value }));
  };

  const handleMongoRestart = async () => {
    setMongoOpFeedback({
      status: 'running',
      action: 'Rolling Restart',
      detail: 'Starting rolling restart. This can take a few minutes.',
      ts: new Date().toISOString(),
      jobId: null,
    });
    setMongoLoading('restart', true);
    try {
      const nodes = Array.isArray(nodesData?.list) ? nodesData.list : [];
      const dbNodes = nodes.filter((n: any) => {
        const role = (n?.role || '').toLowerCase();
        return ['primary', 'replica', 'secondary'].includes(role);
      });

      if (dbNodes.length === 0) {
        throw new Error('No MongoDB nodes detected for rolling restart.');
      }

      // Rolling order: restart replicas/secondaries first, primary last.
      const orderedNodes = [
        ...dbNodes.filter((n: any) => !['primary'].includes((n?.role || '').toLowerCase())),
        ...dbNodes.filter((n: any) => (n?.role || '').toLowerCase() === 'primary'),
      ];

      const createdJobIds: string[] = [];
      const failedNodes: string[] = [];

      for (const node of orderedNodes) {
        const nodeIp = node?.ip;
        if (!nodeIp) {
          failedNodes.push(node?.hostname || 'unknown-node');
          continue;
        }
        const response = await fetch(`/api/clusters/${id}/nodes/${encodeURIComponent(nodeIp)}/restart`, {
          method: 'POST',
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          failedNodes.push(nodeIp);
          continue;
        }
        const jobId = data?.job?.id || data?.job_id;
        if (jobId) createdJobIds.push(jobId);
      }

      if (createdJobIds.length === 0) {
        throw new Error('Failed to submit rolling restart jobs for all nodes.');
      }

      invalidateJobs();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      setMongoOpFeedback({
        status: 'success',
        action: 'Rolling Restart',
        detail:
          failedNodes.length > 0
            ? `Submitted ${createdJobIds.length} restart job(s); failed on ${failedNodes.length} node(s): ${failedNodes.join(', ')}`
            : `Submitted ${createdJobIds.length} restart job(s) in rolling order (replicas first, primary last).`,
        ts: new Date().toISOString(),
        jobId: createdJobIds[0] || null,
      });
      if (failedNodes.length > 0) {
        toast.warning(`Rolling restart partially submitted. Failed nodes: ${failedNodes.join(', ')}`);
      } else {
        toast.success('MongoDB rolling restart initiated.');
      }
    } catch (error: any) {
      setMongoOpFeedback({
        status: 'error',
        action: 'Rolling Restart',
        detail: error?.message || 'Failed to restart MongoDB cluster',
        ts: new Date().toISOString(),
        jobId: null,
      });
      toast.error(error?.message || 'Failed to restart MongoDB cluster');
    } finally {
      setMongoLoading('restart', false);
    }
  };

  const handleMongoCheckRsStatus = async () => {
    setMongoOpFeedback({
      status: 'running',
      action: 'Check Replica Set Status',
      detail: 'Checking replica set status on the active MongoDB cluster.',
      ts: new Date().toISOString(),
      jobId: null,
    });
    setMongoLoading('rsStatus', true);
    try {
      const response = await fetch(`/api/clusters/${id}/mongodb/rs-status`, { method: 'GET' });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data?.error || data?.detail || 'Failed to check replica set status');
      }
      const members = Array.isArray(data?.members) ? data.members : Array.isArray(data?.raw?.members) ? data.raw.members : [];
      const primary = members.find((m: any) => (m?.stateStr || '').toUpperCase() === 'PRIMARY');
      const healthy = members.filter((m: any) => Number(m?.health) === 1).length;
      setMongoOpFeedback({
        status: 'success',
        action: 'Check Replica Set Status',
        detail: `Healthy members: ${healthy}/${members.length || 0}${primary?.name ? ` | Primary: ${primary.name}` : ''}`,
        ts: new Date().toISOString(),
        jobId: null,
      });
      toast.success(
        `Replica set healthy members: ${healthy}/${members.length || 0}${primary?.name ? ` | Primary: ${primary.name}` : ''}`
      );
    } catch (error: any) {
      setMongoOpFeedback({
        status: 'error',
        action: 'Check Replica Set Status',
        detail: error?.message || 'Failed to check replica set status',
        ts: new Date().toISOString(),
        jobId: null,
      });
      toast.error(error?.message || 'Failed to check replica set status');
    } finally {
      setMongoLoading('rsStatus', false);
    }
  };

  const handleMongoRestartPrimaryNode = async () => {
    const primaryNode = (nodesData?.list || []).find((n: any) => (n?.role || '').toLowerCase() === 'primary');
    if (!primaryNode?.ip) {
      setMongoOpFeedback({
        status: 'error',
        action: 'Restart Primary Node',
        detail: 'Primary node not found. Refresh node list and retry.',
        ts: new Date().toISOString(),
        jobId: null,
      });
      toast.error('Primary node not found. Refresh node list and retry.');
      return;
    }
    setMongoOpFeedback({
      status: 'running',
      action: 'Restart Primary Node',
      detail: `Submitting restart for primary node ${primaryNode.ip}.`,
      ts: new Date().toISOString(),
      jobId: null,
    });
    setMongoLoading('restartPrimary', true);
    try {
      const response = await fetch(`/api/clusters/${id}/nodes/${encodeURIComponent(primaryNode.ip)}/restart`, {
        method: 'POST',
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data?.error || data?.detail || 'Failed to restart primary node');
      }
      invalidateJobs();
      queryClient.invalidateQueries({ queryKey: ['cluster', id] });
      const jobId = data?.job?.id || data?.job_id || null;
      setMongoOpFeedback({
        status: 'success',
        action: 'Restart Primary Node',
        detail: `Primary restart submitted for ${primaryNode.ip}.`,
        ts: new Date().toISOString(),
        jobId,
      });
      toast.success(`Primary node restart initiated: ${primaryNode.ip}`);
    } catch (error: any) {
      setMongoOpFeedback({
        status: 'error',
        action: 'Restart Primary Node',
        detail: error?.message || 'Failed to restart primary node',
        ts: new Date().toISOString(),
        jobId: null,
      });
      toast.error(error?.message || 'Failed to restart primary node');
    } finally {
      setMongoLoading('restartPrimary', false);
    }
  };


  const filteredNodes = React.useMemo(() => {
    const term = nodeSearchTerm.trim().toLowerCase();
    return nodesData.list.filter((node: any) => {
      const matchesSearch = term
        ? [node.hostname, node.ip, node.type, node.role, node.version]
            .filter(Boolean)
            .some((value: any) => value.toString().toLowerCase().includes(term))
        : true;
      const matchesStatus = nodeStatusFilter === 'all'
        ? true
        : (node.statusCategory || 'unknown') === nodeStatusFilter;
      return matchesSearch && matchesStatus;
    });
  }, [nodeSearchTerm, nodeStatusFilter, nodesData.list]);

  const primaryNodesList = React.useMemo(() => nodesData.list.filter((node: any) => node.role === 'primary'), [nodesData.list]);
  const replicaNodesList = React.useMemo(() => nodesData.list.filter((node: any) => node.role === 'replica'), [nodesData.list]);
  const standbyNodesList = React.useMemo(() => nodesData.list.filter((node: any) => node.role === 'standby'), [nodesData.list]);
  const supportingNodesList = React.useMemo(
    () => nodesData.list.filter((node: any) => !['primary', 'replica', 'standby'].includes((node.role || '').toLowerCase())),
    [nodesData.list]
  );

  const statusFilterOptions = React.useMemo(() => ([
    {
      key: 'all' as const,
      label: 'All Nodes',
      value: nodesData.total,
      description: 'Total inventory',
      accent: 'text-purple-600 dark:text-purple-300'
    },
    {
      key: 'operational' as const,
      label: 'Operational',
      value: nodesData.statusCounts.operational,
      description: 'Healthy & online',
      accent: 'text-emerald-600 dark:text-emerald-400'
    },
    {
      key: 'failed' as const,
      label: 'Failed',
      value: nodesData.statusCounts.failed,
      description: 'Attention required',
      accent: 'text-rose-600 dark:text-rose-400'
    },
    {
      key: 'offline' as const,
      label: 'Offline',
      value: nodesData.statusCounts.offline,
      description: 'Not reachable',
      accent: 'text-red-500 dark:text-red-300'
    },
    {
      key: 'shutdown' as const,
      label: 'Shut Down',
      value: nodesData.statusCounts.shutdown,
      description: 'Gracefully stopped',
      accent: 'text-gray-500 dark:text-neutral-400'
    },
    {
      key: 'recovering' as const,
      label: 'Recovering',
      value: nodesData.statusCounts.recovering,
      description: 'In progress',
      accent: 'text-amber-500 dark:text-amber-300'
    },
    {
      key: 'unknown' as const,
      label: 'Unknown',
      value: nodesData.statusCounts.unknown,
      description: 'Status not reported',
      accent: 'text-slate-500 dark:text-neutral-400'
    }
  ]), [nodesData.total, nodesData.statusCounts]);

  const performanceTabs = React.useMemo(() => ([
    { key: 'db_growth' as const, label: 'DB Growth' },
    { key: 'db_variables' as const, label: 'DB Variables' },
    { key: 'query_monitor' as const, label: 'Query Monitor' },
    { key: 'advisors' as const, label: 'Advisors' },
    { key: 'schema_analyzer' as const, label: 'Schema Analyzer' },
  ]), []);

  const performanceTabCopy = React.useMemo<Record<typeof performanceTabs[number]['key'], { title: string; description: string }>>(() => ({
    db_growth: {
      title: 'Top largest tables',
      description: 'Analyze growth trends and storage utilization across your databases. Charts will appear here once metrics are connected.'
    },
    db_variables: {
      title: 'Database variables snapshot',
      description: 'Review configuration variables and recent changes to tune performance parameters.'
    },
    query_monitor: {
      title: 'Query monitor timeline',
      description: 'Track top slow queries and throughput metrics. Integrate query sampling to populate this view.'
    },
    advisors: {
      title: 'Advisor insights',
      description: 'Automated recommendations for indexes, vacuum scheduling, and workload balancing will be listed here.'
    },
    schema_analyzer: {
      title: 'Schema analyzer',
      description: 'Inspect schema drift, constraint issues, and suggested normalization changes once schema scans are enabled.'
    }
  }), []);

  const EngineIcon = getEngineIcon(cluster?.engine || '');

  useEffect(() => {
    if (!nodeActionMenu) {
      return;
    }
    if (typeof document === 'undefined') {
      return;
    }

    const handleOutsideClick = (event: MouseEvent) => {
      const target = event.target as HTMLElement;
      if (!target.closest('[data-node-action-menu]')) {
        setNodeActionMenu(null);
      }
    };

    document.addEventListener('mousedown', handleOutsideClick);
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick);
    };
  }, [nodeActionMenu]);

  // Fetch failover preview (must be before early return)
  const { data: failoverPreview, isLoading: loadingPreview, refetch: refetchPreview } = useQuery({
    queryKey: ['failover-preview', id],
    queryFn: async () => {
      if (!id) {
        throw new Error('Cluster ID is required');
      }
      const response = await fetch(`/api/clusters/${id}/failover/preview`);
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.error || error.detail || 'Failed to fetch failover preview');
      }
      return response.json();
    },
    enabled: showFailoverPreview && Boolean(id),
    retry: false,
  });

  // Fetch failover history (must be before early return)
  const { data: failoverHistory, isLoading: loadingHistory, refetch: refetchHistory } = useQuery({
    queryKey: ['failover-history', id],
    queryFn: async () => {
      if (!id) {
        throw new Error('Cluster ID is required');
      }
      const response = await fetch(`/api/clusters/${id}/failover/history?limit=50`);
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.error || error.detail || 'Failed to fetch failover history');
      }
      return response.json();
    },
    enabled: showFailoverHistory && Boolean(id),
    refetchInterval: 10000, // Refresh every 10 seconds when modal is open
  });

  const failoverMutation = useMutation({
    mutationFn: async (payload: { candidate_node_id?: string; force?: boolean }) => {
      if (!id) {
        throw new Error('Cluster ID is required');
      }
      const response = await fetch(`/api/clusters/${id}/failover`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => ({ error: 'Failed to trigger failover' }));
        throw new Error(error.error || error.detail || 'Failed to trigger failover');
      }
      return response.json();
    },
    onSuccess: (data) => {
      toast.success('Manual failover initiated');
      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
      setShowFailoverPreview(false);
      if (id) {
        queryClient.invalidateQueries({ queryKey: ['clusters', id] });
        queryClient.invalidateQueries({ queryKey: ['tasks', id] });
        queryClient.invalidateQueries({ queryKey: ['failover-history', id] });
      }
    }  });

  // Rollback mutation (must be before early return)
  const rollbackMutation = useMutation({
    mutationFn: async (failoverId?: string) => {
      if (!id) {
        throw new Error('Cluster ID is required');
      }
      const url = failoverId
        ? `/api/clusters/${id}/failover/rollback?failover_id=${encodeURIComponent(failoverId)}`
        : `/api/clusters/${id}/failover/rollback`;
      const response = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });
      if (!response.ok) {
        const error = await response.json().catch(() => ({ error: 'Failed to rollback failover' }));
        throw new Error(error.error || error.detail || 'Failed to rollback failover');
      }
      return response.json();
    },
    onSuccess: (data) => {
      toast.success('Failover rollback initiated');
      if (data?.job?.id) {
        setCurrentJobId(data.job.id);
        setShowJobProgress(true);
      }
      if (id) {
        queryClient.invalidateQueries({ queryKey: ['clusters', id] });
        queryClient.invalidateQueries({ queryKey: ['tasks', id] });
        queryClient.invalidateQueries({ queryKey: ['failover-history', id] });
      }
    },
  });

  if (isLoadingCluster) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
      </div>
    );
  }

  if (clusterError || !cluster) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen">
        <AlertTriangle className="h-12 w-12 text-red-500 mb-4" />
        <p className="text-lg font-medium text-gray-900 dark:text-white">Failed to load cluster</p>
        <p className="text-sm text-gray-600 dark:text-neutral-400 mt-2">{clusterError?.message || 'Cluster not found'}</p>
        <button onClick={() => refetchCluster()} className="mt-4 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700">
          Retry
        </button>
      </div>
    );
  }

  const toggleNodeActionMenu = (nodeKey: string) => {
    setNodeActionMenu((prev) => (prev === nodeKey ? null : nodeKey));
  };

  const handleNodeAction = async (node: any, actionKey: string) => {
    const actionDef = NODE_ACTIONS.find((item) => item.key === actionKey);
    const actionLabel = actionDef?.label ?? actionKey;

    const metadata: Record<string, any> = {};
    if (node?.ip) metadata.node_ip = node.ip;
    if (node?.hostname) metadata.node_hostname = node.hostname;
    if (node?.port) metadata.node_port = node.port;
    if (node?.role) metadata.node_role = node.role;

    if (actionKey === 'schedule_maintenance') {
      const defaultWindow = new Date(Date.now() + 60 * 60 * 1000).toISOString();
      const scheduledAtInput = typeof window !== 'undefined' ? window.prompt('Enter maintenance start time (ISO 8601)', defaultWindow) : null;
      if (!scheduledAtInput) {
        toast.info('Maintenance scheduling cancelled.');
        setNodeActionMenu(null);
        return;
      }
      metadata.scheduled_at = scheduledAtInput;
    }

    if (actionKey === 'remove_node') {
      const normalizedRole = (node?.role || '').toString().toLowerCase();
      const isPgBouncer = normalizedRole === 'pgbouncer';
      const isHAProxy = normalizedRole === 'haproxy' || normalizedRole === 'load_balancer';
      const isPostgreSQLNode = ['replica', 'standby', 'secondary', 'follower'].includes(normalizedRole);
      const engineLowerRm = (cluster?.engine || '').toLowerCase();
      const isMongoDBEngine = engineLowerRm.includes('mongodb');
      const isReplicaLike = isPostgreSQLNode || (isMongoDBEngine && normalizedRole === 'replica');
      
      if (!isReplicaLike && !isPgBouncer && !isHAProxy) {
        const isRedisEngine = engineLowerRm.startsWith('redis') || engineLowerRm === 'valkey';
        toast.error(isRedisEngine 
          ? 'Remove Node is only supported for replica nodes. Please perform a failover before removing a master node.'
          : isMongoDBEngine
            ? 'Remove Node is only supported for replica nodes. Remove the node from the replica set (e.g. rs.remove()) before removing from the cluster.'
            : 'Remove Node is only supported for replica, PgBouncer, and HAProxy nodes. Please perform a switchover before removing a primary node.');
        setNodeActionMenu(null);
        return;
      }

      // Build confirmation message based on node type
      let confirmMessage = [
        `This will permanently remove ${node.hostname || node.ip || 'the selected node'} from the cluster.`,
        '',
      ];

      if (isPgBouncer) {
        confirmMessage.push(
          'The following actions will be performed:',
          '• Stop PgBouncer service',
          '• Uninstall PgBouncer and HAProxy (if present)',
          '• Remove node_exporter and associated binaries',
          '• Delete PgBouncer configuration files',
          '',
          'Continue?'
        );
      } else if (isHAProxy) {
        confirmMessage.push(
          'The following actions will be performed:',
          '• Stop HAProxy service',
          '• Uninstall HAProxy',
          '• Remove node_exporter and associated binaries',
          '• Delete HAProxy configuration files',
          '',
          'Continue?'
        );
      } else {
        const engineLower = (cluster?.engine || '').toLowerCase();
        const isRedisEngine = engineLower.startsWith('redis') || engineLower === 'valkey';
        const isMongoDBEngine = engineLower.includes('mongodb');
        
        if (isRedisEngine) {
          confirmMessage.push(
            'The following actions will be performed:',
            '• Stop Redis services',
            '• Uninstall Redis and Sentinel (if present)',
            '• Remove exporters and associated binaries',
            '• Delete Redis data directory',
          '',
          'Continue?'
        );
        } else if (isMongoDBEngine) {
          confirmMessage.push(
            'The following actions will be performed:',
            '• Stop MongoDB (mongod) service',
            '• Uninstall MongoDB and remove node_exporter',
            '• Delete MongoDB data directory',
            '',
            'Continue?'
          );
        } else if (isPgStandalone) {
          confirmMessage.push(
            'The following actions will be performed:',
            '• Stop PostgreSQL (systemd) service',
            '• Uninstall PostgreSQL packages (no Patroni/etcd)',
            '• Remove exporters and associated binaries',
            '• Delete the PostgreSQL data directory',
            '',
            'Continue?'
          );
        } else {
          confirmMessage.push(
        'The following actions will be performed:',
        '• Stop Patroni/PostgreSQL services',
        '• Uninstall PostgreSQL, Patroni, etcd, PgBouncer (if present)',
        '• Remove exporters and associated binaries',
        '• Delete the PostgreSQL data directory',
        '',
          'Continue?'
        );
        }
      }

      const finalConfirmMessage = confirmMessage.join('\n');

      const confirmed = typeof window === 'undefined' ? true : window.confirm(finalConfirmMessage);
      if (!confirmed) {
        toast.info('Remove Node cancelled.');
        setNodeActionMenu(null);
        return;
      }
    } else if (actionKey === 'restart_node') {
      const confirmed = typeof window === 'undefined'
        ? true
        : window.confirm(`Restart database services on ${node.hostname || node.ip || 'this node'} now? Connections will be briefly interrupted during the restart.`);
      if (!confirmed) {
        toast.info('Restart Node cancelled.');
        setNodeActionMenu(null);
        return;
      }
    } else if (actionKey === 'promote_to_primary') {
      const confirmed = typeof window === 'undefined'
        ? true
        : window.confirm(
            `Promote ${node.hostname || node.ip || 'this replica'} to primary? ` +
            `This will cause the current primary to step down and may cause brief write interruption.`
          );
      if (!confirmed) {
        toast.info('Promote to Primary cancelled.');
        setNodeActionMenu(null);
        return;
      }
      
      // Use promote replica mutation instead of node action
      // Backend requires UUID node ID, so we need to find the actual node from cluster.nodes or nodesData
      // Priority: 1) node.id (if valid UUID), 2) cluster.nodes (has UUIDs from backend), 3) nodesData.list
      let targetNodeId = node?.id;
      
      // Normalize IP addresses for comparison (remove whitespace, convert to string)
      const normalizeIp = (ip: any): string | null => {
        if (!ip) return null;
        return String(ip).trim();
      };
      
      // If node.id is not available or doesn't look like a UUID, try to find the node
      const isUUID = targetNodeId && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(targetNodeId));
      
      if (!targetNodeId || !isUUID) {
        // Priority 1: Try cluster.nodes first (these have UUIDs from backend API)
        const clusterNodes = cluster?.nodes || [];
        // Priority 2: Fallback to nodesData.list
        const nodesDataNodes = nodesData?.list || [];
        
        // Combine both sources, prioritizing cluster.nodes
        const allNodes = [...clusterNodes, ...nodesDataNodes];
        
        const nodeIp = normalizeIp(node?.ip);
        const nodeHostname = node?.hostname ? String(node.hostname).trim() : null;
        const nodeName = node?.name ? String(node.name).trim() : null;
        const nodePort = node?.port ? Number(node.port) : null;
        
        console.log('[Promote Replica] Searching for node:', {
          nodeFromAction: { 
            id: node?.id, 
            ip: nodeIp, 
            hostname: nodeHostname, 
            name: nodeName,
            port: nodePort 
          },
          clusterNodesCount: clusterNodes.length,
          nodesDataCount: nodesDataNodes.length,
          totalNodes: allNodes.length,
          clusterNodesSample: clusterNodes.slice(0, 2).map((n: any) => ({
            id: n.id,
            ip: n.ip,
            hostname: n.hostname
          })),
          nodesDataSample: nodesDataNodes.slice(0, 2).map((n: any) => ({
            id: n.id,
            ip: n.ip,
            hostname: n.hostname
          }))
        });
        
        const matchingNode = allNodes.find((n: any) => {
          // Match by ID first (if provided and matches)
          if (targetNodeId && n.id && String(n.id).toLowerCase() === String(targetNodeId).toLowerCase()) {
            return true;
          }
          
          // Match by IP (normalized comparison)
          const nIp = normalizeIp(n.ip);
          if (nodeIp && nIp && nIp === nodeIp) {
            return true;
          }
          
          // Match by hostname (case-insensitive, trimmed)
          const nHostname = n.hostname ? String(n.hostname).trim().toLowerCase() : null;
          if (nodeHostname && nHostname && nHostname === nodeHostname.toLowerCase()) {
            return true;
          }
          
          // Match by name (case-insensitive, trimmed)
          const nName = n.name ? String(n.name).trim().toLowerCase() : null;
          if (nodeName && nName && nName === nodeName.toLowerCase()) {
            return true;
          }
          
          // Match by IP:port combination
          if (nodeIp && nodePort && nIp === nodeIp && n.port && Number(n.port) === nodePort) {
            return true;
          }
          
          // Match by hostname:port combination
          if (nodeHostname && nodePort && nHostname === nodeHostname.toLowerCase() && n.port && Number(n.port) === nodePort) {
            return true;
          }
          
          return false;
        });
        
        if (matchingNode?.id) {
          const matchedId = String(matchingNode.id);
          const isMatchedIdUUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(matchedId);
          if (isMatchedIdUUID) {
            targetNodeId = matchedId;
            console.log('[Promote Replica] Found matching node with ID:', targetNodeId, 'Matched by:', {
              ip: nodeIp === normalizeIp(matchingNode.ip),
              hostname: nodeHostname && String(matchingNode.hostname).trim().toLowerCase() === nodeHostname.toLowerCase(),
              name: nodeName && String(matchingNode.name).trim().toLowerCase() === nodeName.toLowerCase(),
              port: nodePort && matchingNode.port && Number(matchingNode.port) === nodePort
            });
          } else {
            console.warn('[Promote Replica] Found matching node but ID is not a valid UUID:', matchedId);
          }
        } else if (matchingNode) {
          // If we found a match but no ID, log warning
          console.warn('[Promote Replica] Found matching node but no ID:', matchingNode);
        } else {
          console.warn('[Promote Replica] No matching node found. Available nodes:', {
            clusterNodes: clusterNodes.map((n: any) => ({ id: n.id, ip: n.ip, hostname: n.hostname })),
            nodesData: nodesDataNodes.map((n: any) => ({ id: n.id, ip: n.ip, hostname: n.hostname }))
          });
        }
      }
      
      if (!targetNodeId) {
        // Check both sources for available UUIDs
        const clusterNodeIds = (cluster?.nodes || [])
          .map((n: any) => n.id)
          .filter((id: any) => id && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(id)));
        const nodesDataNodeIds = (nodesData?.list || [])
          .map((n: any) => n.id)
          .filter((id: any) => id && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(id)));
        const totalValidIds = new Set([...clusterNodeIds, ...nodesDataNodeIds]).size;
        
        toast.error(
          'Unable to determine node ID for promotion. ' +
          'Please ensure the node has a valid UUID. ' +
          `Node info: ${node.ip || node.hostname || node.name || 'unknown'}. ` +
          (totalValidIds > 0 
            ? `Found ${totalValidIds} nodes with valid UUIDs in cluster data. ` 
            : 'No nodes with valid UUIDs found. ') +
          'Try refreshing the page or check the browser console for details.'
        );
        setNodeActionMenu(null);
        return;
      }
      
      // Ensure targetNodeId is a string
      const nodeIdString = String(targetNodeId);
      
      // Validate it looks like a UUID
      if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(nodeIdString)) {
        toast.error(
          `Invalid node ID format: ${nodeIdString}. ` +
          'Node ID must be a valid UUID. Please refresh the page and try again.'
        );
        setNodeActionMenu(null);
        return;
      }
      
      console.log('[Promote Replica] Using node ID for promotion:', nodeIdString);
      setNodeActionMenu(null);
      promoteReplicaMutation.mutate(nodeIdString);
      return;
    } else if (['stop_node', 'reboot_host'].includes(actionKey)) {
      const confirmed = typeof window === 'undefined'
        ? true
        : window.confirm(`Are you sure you want to ${actionLabel.toLowerCase()} ${node.hostname || node.ip || 'this node'}?`);
      if (!confirmed) {
        toast.info(`${actionLabel} cancelled.`);
        setNodeActionMenu(null);
        return;
      }
    }

    const targetNodeId = node?.id || node?.ip || node?.hostname;
    if (!targetNodeId) {
      toast.error('Unable to determine node identifier.');
      setNodeActionMenu(null);
      return;
    }

    const nodeKey = String(targetNodeId);
    const compositeKey = `${nodeKey}::${actionKey}`;
    setNodeActionLoadingKey(compositeKey);

    try {
      const response = await api.post(`/clusters/${id}/nodes/${encodeURIComponent(targetNodeId)}/actions`, {
        action: actionKey,
        metadata,
      });

      const message = response.data?.message || `${actionLabel} queued successfully`;
      toast.success(message);
      const responseJobId = response.data?.job?.id;
      if (responseJobId) {
        setCurrentJobId(responseJobId);
        setShowJobProgress(true);
      }
      queryClient.invalidateQueries({ queryKey: ['tasks', id] });
    } catch (error: any) {
      const message =
        error?.response?.data?.detail ||
        error?.response?.data?.error?.message ||
        (error?.message === 'Network Error' ? 'Failed to reach backend service (network error)' : error?.message) ||
        `Failed to ${actionLabel.toLowerCase()}`;
      toast.error(message);
    } finally {
      setNodeActionLoadingKey(null);
      setNodeActionMenu(null);
    }
  };

  const nodes = cluster.nodes || [];
  const nodeCount = nodes.length;

  // Calculate aggregated metrics from all instances
  const instances = postgresqlMetricsData?.instances || [];
  const primaryInstance = instances.find((inst: any) => inst.status === 'running') || instances[0];
  
  // Uptime: use PostgreSQL uptime if available, otherwise fallback to cluster created_at
  const uptimeSeconds = primaryInstance?.uptime || 0;
  const uptimeDays = uptimeSeconds > 0 
    ? Math.floor(uptimeSeconds / (60 * 60 * 24))
    : (cluster?.created_at ? Math.floor((Date.now() - new Date(cluster.created_at).getTime()) / (1000 * 60 * 60 * 24)) : 0);
  
  // Active Connections: sum from all instances
  const activeConnections = instances.reduce((sum: number, inst: any) => sum + (inst.activeConnections || 0), 0);
  // Max Connections: get from first running instance, or use default
  const maxConnections = primaryInstance?.maxConnections || instances[0]?.maxConnections || 100;
  
  // Replication Lag: max from all instances (for replicas)
  const replicationLag = instances.length > 0 
    ? Math.max(...instances.map((inst: any) => inst.replicationLag || 0))
    : 0;
  
  // TPS: sum from all instances
  const tps = instances.reduce((sum: number, inst: any) => sum + (inst.tps || 0), 0);

  const renderTopologyCard = (node: any, accentClassName: string) => {
    const statusInfo = resolveNodeStatus(node.status, node.state);
    const service = Array.isArray(node.services) ? node.services[0] : undefined;
    const cardKey = getStableNodeKey(node, node?.id || node?.ip || node?.hostname || 'node');

    return (
      <div key={cardKey} className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-sm font-semibold text-gray-900 dark:text-white">{node.hostname || node.ip || 'Unknown node'}</p>
            {node.ip && <p className="text-xs text-gray-500 dark:text-neutral-400">{node.ip}{node.port ? `:${node.port}` : ''}</p>}
          </div>
          <span className={`rounded-full px-3 py-1 text-xs font-semibold capitalize ${accentClassName}`}>{node.role || 'node'}</span>
        </div>
        <div className="mt-4 space-y-2 text-xs text-gray-600 dark:text-neutral-300">
          <div className="flex items-center justify-between">
            <span>Status</span>
            <span className={statusInfo.color}>{statusInfo.label}</span>
          </div>
          <div className="flex items-center justify-between">
            <span>Version</span>
            <span>{node.version || service?.version || cluster?.version || '—'}</span>
          </div>
          <div className="flex items-center justify-between">
            <span>Last seen</span>
            <span>{formatRelativeTime(node.lastSeen)}</span>
          </div>
          {service?.type && (
            <div className="flex items-center justify-between">
              <span>Service</span>
              <span>{service.type}</span>
            </div>
          )}
        </div>
      </div>
    );
  };

  const clusterInfoItems = [
    {
      label: 'Cluster Name',
      value: cluster?.name || '—',
      icon: Globe2,
      accent: 'blue',
      helper: cluster?.labels?.description,
    },
    {
      label: 'Engine',
      value: cluster?.engine ? `${cluster.engine.toUpperCase()}${cluster?.version ? ` ${cluster.version}` : ''}` : '—',
      icon: Database,
      accent: 'purple',
      helper: cluster?.labels?.engine_family ? `Family • ${cluster.labels.engine_family}` : undefined,
    },
    {
      label: 'Topology',
      value: cluster?.topology ? cluster.topology.toUpperCase() : '—',
      icon: Layers,
      accent: 'emerald',
      helper: cluster?.labels?.replication_mode ? `Replication • ${cluster.labels.replication_mode}` : undefined,
    },
    {
      label: 'Environment',
      value: cluster?.environment || '—',
      icon: Globe2,
      accent: 'amber',
    },
    {
      label: 'Region',
      value: cluster?.region || '—',
      icon: Globe2,
      accent: 'cyan',
    },
    {
      label: 'Created',
      value: formatDateTime(cluster?.created_at),
      icon: Calendar,
      accent: 'slate',
    },
    {
      label: 'Last Updated',
      value: formatDateTime(cluster?.updated_at),
      icon: RefreshCw,
      accent: 'slate',
    },
    {
      label: 'Encryption',
      value: (() => {
        const atRest = cluster?.labels?.encryption_at_rest ?? false;
        const inTransit = cluster?.labels?.encryption_in_transit ?? false;
        if (atRest && inTransit) return 'At Rest & In Transit';
        if (atRest) return 'At Rest Only';
        if (inTransit) return 'In Transit Only';
        return 'Disabled';
      })(),
      icon: ShieldCheck,
      accent: (() => {
        const atRest = cluster?.labels?.encryption_at_rest ?? false;
        const inTransit = cluster?.labels?.encryption_in_transit ?? false;
        if (atRest && inTransit) return 'green';
        if (atRest || inTransit) return 'amber';
        return 'red';
      })(),
      helper: (() => {
        const keyId = cluster?.labels?.encryption_key_id;
        if (keyId) return `KMS Key: ${keyId.split('/').pop()}`;
        return undefined;
      })(),
    },
  ];

  return (
    <main className="space-y-6">
      {/* Header with Status Bar */}
      <div className="relative overflow-visible rounded-xl border border-gray-200 bg-gradient-to-r from-blue-50 to-indigo-50 dark:from-blue-950/20 dark:to-indigo-950/20 dark:border-neutral-800">
        <div className={`absolute top-0 left-0 right-0 h-1 ${cluster.status === 'ready' ? 'bg-green-500' : cluster.status === 'failed' ? 'bg-red-500' : cluster.status === 'provisioning' ? 'bg-blue-500 animate-pulse' : 'bg-gray-400'}`} />
        <div className="p-6">
          <div className="flex items-start justify-between">
        <div className="flex items-center gap-4">
              <div className="rounded-xl bg-white/80 p-4 shadow-sm dark:bg-neutral-800/80">
                <EngineIcon className={clsx("h-8 w-8", !isRedis && "text-blue-600 dark:text-blue-400")} />
            </div>
            <div>
              <div className="flex items-center gap-3">
                  <h1 className="text-3xl font-bold text-gray-900 dark:text-white">{cluster.name}</h1>
                <StatusBadge status={cluster.status} />
              </div>
              <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
                  ID: {cluster.id} • {cluster.engine} {cluster.version} • {cluster.topology?.toUpperCase()} • {cluster.environment} • {cluster.region}
              </p>
              {headerIndicatorChips.length > 0 && (
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                  {headerIndicatorChips.map((chip) => (
                    <StatusIndicatorChip
                      key={chip.key}
                      state={chip.state}
                      title={chip.title}
                    >
                      {chip.content}
                    </StatusIndicatorChip>
                  ))}
                </div>
              )}
            </div>
          </div>
            <div className="flex items-center gap-2">
              {/* Actions button with dropdown */}
              <div className="relative z-10 overflow-visible">
                <button 
                  onClick={() => setShowActionsMenu(!showActionsMenu)}
                  className="flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                >
                  Actions...
                </button>
                
                {/* Actions Dropdown Menu */}
                {showActionsMenu && (
                  <>
                    <div 
                      className="fixed inset-0 z-[9998]" 
                      onClick={(e) => {
                        // Only close if clicking outside the menu area
                        const target = e.target as HTMLElement;
                        if (!target.closest('.actions-menu-container') && !target.closest('.submenu-container')) {
                          setShowActionsMenu(false);
                          setShowAddNewSubmenu(false);
                        }
                      }}
                    />
                    <div className="absolute right-0 top-full mt-2 z-[9999] w-64 rounded-lg border border-gray-200 bg-white shadow-lg dark:border-neutral-700 dark:bg-neutral-800 actions-menu-container">
                      <div className="py-2">
                        {canAddNew && (
                        <div 
                          className="relative submenu-container"
                          onMouseEnter={() => setShowAddNewSubmenu(true)}
                          onMouseLeave={() => setShowAddNewSubmenu(false)}
                        >
                          <button 
                            className="w-full flex items-center justify-between px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                          >
        <div className="flex items-center gap-3">
                              <Plus className="h-4 w-4" />
                              <span>Add new</span>
        </div>
                            <ChevronRight className="h-4 w-4 text-gray-400" />
                          </button>
                          {showAddNewSubmenu && (
                            <div 
                              className="absolute right-full top-0 mr-1 z-[10000] w-56 rounded-lg border border-gray-200 bg-white shadow-lg dark:border-neutral-700 dark:bg-neutral-800 submenu-container"
                              onMouseEnter={() => setShowAddNewSubmenu(true)}
                              onMouseLeave={() => setShowAddNewSubmenu(false)}
                            >
                              <div className="py-2">
                                {canAddReplica && (
          <button
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setShowActionsMenu(false);
                                    setShowAddNewSubmenu(false);
                                    setShowAddReplicaModal(true);
                                  }}
                                  className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                                >
                                  <Server className="h-4 w-4" />
                                  <span>Add Replica Node</span>
          </button>
                                )}
                                {canAddLoadBalancer && (
          <button
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setShowActionsMenu(false);
                                    setShowAddNewSubmenu(false);
                                    setShowLoadBalancerModal(true);
                                  }}
                                  className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                                >
                                  <Globe2 className="h-4 w-4" />
                                  <span>Add Load Balancer</span>
          </button>
                                )}
                                {canAddPgBouncer && (
          <button
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setShowActionsMenu(false);
                                    setShowAddNewSubmenu(false);
                                    setShowPgBouncerModal(true);
                                  }}
                                  className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                                >
                                  <Database className="h-4 w-4" />
                                  <span>Add PgBouncer</span>
          </button>
                                )}
        </div>
                            </div>
                          )}
      </div>
                        )}

                        {/* Schedule maintenance */}
              <button
                          onClick={() => { 
                            setShowActionsMenu(false);
                            setShowScheduleMaintenanceModal(true);
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                        >
                          <Wrench className="h-4 w-4" />
                          <span>Schedule maintenance</span>
              </button>
                        
                        {/* Auto Tune */}
                        {!isCloudManaged && (
              <button
                          onClick={() => { 
                            setShowActionsMenu(false);
                            setShowAutoTuneModal(true);
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                        >
                          <Sparkles className="h-4 w-4" />
                          <span>Auto Tune</span>
                        </button>
                        )}

                        {/* Encryption settings */}
                        {!isCloudManaged && (
                        <button 
                          onClick={() => { 
                            setShowActionsMenu(false);
                            setActiveTab('manage');
                            setTimeout(() => {
                              const sslPanel = document.getElementById('ssl-panel');
                              if (sslPanel) {
                                sslPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
                              }
                            }, 100);
                          }}
                          className="w-full flex items-center justify-between px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                        >
        <div className="flex items-center gap-3">
                            <Lock className="h-4 w-4" />
                            <span>Encryption settings</span>
      </div>
                          <ChevronRight className="h-4 w-4 text-gray-400" />
                        </button>
                        )}
                        
                        {!isCloudManaged && (
          <button
                          onClick={() => { setShowActionsMenu(false); setShowRepairModal(true); }}
                          className="w-full flex items-center justify-between px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                        >
        <div className="flex items-center gap-3">
                            <RotateCcw className="h-4 w-4" />
                            <span>Cluster/node recovery</span>
                  </div>
                          <ChevronRight className="h-4 w-4 text-gray-400" />
          </button>
                        )}
                        
                        {canChangeRpcToken && (
          <button
                          onClick={() => { 
                            setShowActionsMenu(false);
                            setShowRpcTokenModal(true);
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                        >
                          <Key className="h-4 w-4" />
                          <span>Change RPC API token</span>
                        </button>
                        )}
                        
                        {/* Divider */}
                        <div className="my-1 border-t border-gray-200 dark:border-neutral-700" />
                        
                        {/* Audit logging */}
                        <div className="w-full flex items-center justify-between px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700">
                          <span>Audit logging</span>
                          <label className="relative inline-flex items-center cursor-pointer">
                            <input 
                              type="checkbox" 
                              className="sr-only peer" 
                              checked={cluster?.labels?.audit_logging === true}
                              onChange={async (e) => {
                                try {
                                  const response = await fetch(`/api/clusters/${id}/audit-logging`, {
                                    method: 'POST',
                                    headers: { 'Content-Type': 'application/json' },
                                    body: JSON.stringify({ enabled: e.target.checked }),
                                  });
                                  if (!response.ok) {
                                    const error = await response.json().catch(() => ({ error: 'Failed to toggle audit logging' }));
                                    throw new Error(error.error || error.detail || 'Failed to toggle audit logging');
                                  }
                                  queryClient.invalidateQueries({ queryKey: ['clusters'] });
                                  toast.success(`Audit logging ${e.target.checked ? 'enabled' : 'disabled'}`);
                                } catch (error: any) {
                                  toast.error(error.message || 'Failed to toggle audit logging');
                                }
                              }}
                            />
                            <div className="w-11 h-6 bg-gray-200 peer-focus:outline-none peer-focus:ring-4 peer-focus:ring-blue-300 dark:peer-focus:ring-blue-800 rounded-full peer dark:bg-neutral-600 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-gray-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all dark:border-neutral-600 peer-checked:bg-blue-600"></div>
                          </label>
                  </div>
                        
                        {canCreateReplicaCluster && (
                        <button 
                          onClick={() => { 
                            setShowActionsMenu(false);
                            setShowReplicaClusterModal(true);
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                        >
                          <Layers className="h-4 w-4" />
                          <span>Create replica cluster</span>
                        </button>
                        )}
                        
                        {/* Add Node - Galera */}
                        {isGalera && !isCloudManaged && (
                          <button 
                            onClick={() => { 
                              setShowActionsMenu(false);
                              setShowAddGaleraNodeModal(true);
                            }}
                            className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                          >
                            <ArrowUpDown className="h-4 w-4" />
                            <span>Add Node</span>
                          </button>
                        )}
                        {/* Upgrades - PostgreSQL, MariaDB/Galera, ClickHouse */}
                        {(isPostgres || isMySQL || isClickhouse) && !isCloudManaged && (
                          <button 
                            onClick={() => { 
                              setShowActionsMenu(false);
                              setShowUpgradeModal(true);
                            }}
                            className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                          >
                            <ArrowUp className="h-4 w-4" />
                            <span>Upgrades</span>
                          </button>
                        )}
                        
                        {/* Enable TimescaleDB - PostgreSQL only */}
                        {isPostgres && !isCloudManaged && (
                          <button 
                            onClick={() => { 
                              setShowActionsMenu(false);
                              setShowTimescaleModal(true);
                            }}
                            className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                          >
                            <CheckSquare className="h-4 w-4" />
                            <span>Enable TimescaleDB</span>
                          </button>
                        )}
                        
                        {/* Divider */}
                        <div className="my-1 border-t border-gray-200 dark:border-neutral-700" />
                        
                        {/* Edit details */}
          <button
                          onClick={() => { 
                            setShowActionsMenu(false);
                            setShowEditDetailsModal(true);
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
                          <SettingsIcon className="h-4 w-4" />
                          <span>Edit Details</span>
          </button>
                        
                        {/* Sync Prometheus Targets */}
                        {!isCloudManaged && (
          <button
                          onClick={() => { 
                            setShowActionsMenu(false);
                            handleSyncPrometheusTargets(false);
                          }}
                          disabled={syncPrometheusLoading}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700 disabled:opacity-50"
          >
                          <RefreshCw className={`h-4 w-4 ${syncPrometheusLoading ? 'animate-spin' : ''}`} />
                          <span>{syncPrometheusLoading ? 'Syncing...' : 'Sync Prometheus Targets'}</span>
          </button>
                        )}
                        {/* Repair exporters (imported / self-managed) */}
                        {!isCloudManaged && ((cluster?.labels as any)?.imported ||
                          (cluster?.labels as any)?.cluster_type === 'self_managed' ||
                          !(cluster?.labels as any)?.cluster_type) && (
                          <button
                            onClick={() => {
                              setShowActionsMenu(false);
                              handleRepairExporters();
                            }}
                            disabled={repairExportersLoading}
                            className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700 disabled:opacity-50"
                          >
                            <Activity className={`h-4 w-4 ${repairExportersLoading ? 'animate-pulse' : ''}`} />
                            <span>{repairExportersLoading ? 'Repairing exporters...' : 'Repair exporters'}</span>
                          </button>
                        )}
                        {/* Prometheus diagnostic (why nodes down / empty metrics) */}
          <button
                          onClick={async () => {
                            setShowActionsMenu(false);
                            setPrometheusDiagnosticLoading(true);
                            setShowPrometheusDiagnostic(true);
                            setPrometheusDiagnosticData(null);
                            try {
                              const res = await fetch(`/api/clusters/${id}/prometheus-diagnostic`);
                              const data = await res.json().catch(() => ({}));
                              setPrometheusDiagnosticData(res.ok ? data : { error: data?.error?.message || data?.detail || res.statusText });
                            } catch (e: any) {
                              setPrometheusDiagnosticData({ error: e?.message || 'Network error' });
                            } finally {
                              setPrometheusDiagnosticLoading(false);
                            }
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
                          <Activity className="h-4 w-4" />
                          <span>Prometheus diagnostic</span>
          </button>
                        
                        {/* Unregister cluster (remove from control plane only; use when delete job failed) */}
          <button
                          onClick={() => {
                            setShowActionsMenu(false);
                            setClusterDeleteError('');
                            setClusterDeletePrompt('unregister');
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-amber-600 hover:bg-amber-50 dark:text-amber-400 dark:hover:bg-amber-900/20"
          >
                            <LogOut className="h-4 w-4" />
                            <span>Unregister cluster</span>
          </button>
                        
                        {/* Delete cluster */}
          <button
                          onClick={() => {
                            setShowActionsMenu(false);
                            setClusterDeleteError('');
                            setClusterDeletePrompt('delete');
                          }}
                          className="w-full flex items-center gap-3 px-4 py-2 text-sm text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20"
          >
            <Trash2 className="h-4 w-4" />
                          <span>Delete cluster</span>
          </button>
        </div>
      </div>
                  </>
                )}
                  </div>
            </div>
                  </div>
        </div>
      </div>

      {/* Modals */}
      {showAutoTuneModal && <AutoTuneModal clusterId={id} onClose={() => setShowAutoTuneModal(false)} />}

      {/* Cluster deletion progress (when delete job is running or failed) */}
      {showDeletionProgress && deletionJobId && (
        <ClusterDeletionProgress
          clusterId={id}
          clusterName={cluster?.name || ''}
          jobId={deletionJobId}
          onComplete={() => { setShowDeletionProgress(false); setDeletionJobId(null); router.push('/clusters'); }}
          onClose={() => { setShowDeletionProgress(false); setDeletionJobId(null); }}
          onFailure={() => {}}
          onJobCreated={(newJobId) => { setDeletionJobId(newJobId); }}
        />
      )}

      <TypedConfirmDialog
        open={clusterDeletePrompt !== null && Boolean(cluster?.name)}
        resetKey={clusterDeletePrompt || ''}
        title={
          clusterDeletePrompt === 'unregister'
            ? 'Unregister cluster'
            : clusterDeletePrompt === 'force'
              ? 'Force delete cluster'
              : 'Delete cluster'
        }
        description={
          clusterDeletePrompt === 'unregister'
            ? 'This removes the cluster from the control plane only. Servers and data are not touched.'
            : clusterDeletePrompt === 'force'
              ? `${clusterDeleteError ? `${clusterDeleteError} ` : ''}Hosts that cannot be reached are removed from the control plane only.`
              : isCloudManaged
              ? 'This removes the cluster from the dashboard and deletes its Vault secret. The cloud database is not deleted.'
              : isPgStandalone
              ? 'This stops systemd PostgreSQL, removes exporters, and deletes data. Patroni/etcd are not used on this cluster. This cannot be undone.'
              : 'This stops database services and deletes the cluster data. This cannot be undone.'
        }
        expected={cluster?.name || ''}
        confirmLabel={
          clusterDeletePrompt === 'unregister'
            ? 'Unregister cluster'
            : clusterDeletePrompt === 'force'
              ? 'Force delete'
              : 'Delete cluster'
        }
        busy={clusterDeleteBusy}
        onClose={() => {
          if (clusterDeleteBusy) return;
          setClusterDeletePrompt(null);
          setClusterDeleteError('');
        }}
        onConfirm={async () => {
          if (!id || !clusterDeletePrompt) return;
          if (clusterDeletePrompt === 'unregister') {
            setClusterDeleteBusy(true);
            try {
              const res = await fetch(`/api/clusters/${id}/unregister`, { method: 'POST' });
              const data = await res.json().catch(() => ({}));
              if (!res.ok) {
                toast.error(data?.error || data?.detail || 'Failed to unregister');
                return;
              }
              toast.success(data?.message || 'Cluster unregistered');
              setClusterDeletePrompt(null);
              router.push('/clusters');
            } catch (e: any) {
              toast.error(e?.message || 'Network error');
            } finally {
              setClusterDeleteBusy(false);
            }
            return;
          }

          const withForce = clusterDeletePrompt === 'force';
          setClusterDeleteBusy(true);
          try {
            const url = `/api/clusters/${id}${withForce ? '?force=true' : ''}`;
            const res = await fetch(url, { method: 'DELETE' });
            if (!res.ok) {
              const errorData = await res.json().catch(() => ({}));
              const msg = errorData.error?.message || errorData.detail || `Failed to delete cluster: ${res.status}`;
              const canForceDelete = /force=true/i.test(msg) || /unreachable/i.test(msg);
              if (canForceDelete && !withForce) {
                setClusterDeleteError(typeof msg === 'string' ? msg : 'Delete failed');
                setClusterDeletePrompt('force');
                return;
              }
              toast.error(typeof msg === 'string' ? msg : 'Delete failed');
              return;
            }
            const data = await res.json();
            setClusterDeletePrompt(null);
            setClusterDeleteError('');
            if (data?.cloud_database_deleted === false) {
              toast.success(data.message || 'Cluster removed from the dashboard. The cloud database was not deleted.');
              router.push('/clusters');
              return;
            }
            if (data?.job?.id) {
              setDeletionJobId(data.job.id);
              setShowDeletionProgress(true);
            } else {
              toast.success('Cluster deletion started');
              router.push('/clusters');
            }
          } catch (error: any) {
            toast.error(error?.message || 'Network error');
          } finally {
            setClusterDeleteBusy(false);
          }
        }}
      />

      <TypedConfirmDialog
        open={nodeDeletePrompt !== null}
        title="Remove node"
        description={
          nodeDeletePrompt
            ? `This stops services on ${nodeDeletePrompt.label} and removes the node from the cluster.`
            : ''
        }
        expected={nodeDeletePrompt?.expected || ''}
        confirmLabel="Remove node"
        busy={removeNodeLoading}
        onClose={() => {
          if (!removeNodeLoading) setNodeDeletePrompt(null);
        }}
        onConfirm={async () => {
          if (!nodeDeletePrompt || !id) return;
          setRemoveNodeTarget({
            ip: nodeDeletePrompt.ip,
            hostname: nodeDeletePrompt.hostname,
            role: nodeDeletePrompt.role,
          });
          setRemoveNodeLoading(true);
          try {
            const res = await fetch(`/api/clusters/${id}/nodes/${encodeURIComponent(nodeDeletePrompt.ip)}`, { method: 'DELETE' });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data?.error || data?.detail || 'Failed to remove node');
            toast.success('Node removal job queued');
            queryClient.invalidateQueries({ queryKey: ['cluster', id] });
            queryClient.invalidateQueries({ queryKey: ['cluster-nodes', id] });
            invalidateJobs();
            setShowRemoveNodeModal(false);
            setNodeDeletePrompt(null);
            setRemoveNodeTarget(null);
          } catch (e: any) {
            toast.error(e?.message || 'Failed to remove node');
          } finally {
            setRemoveNodeLoading(false);
            setRemoveNodeTarget(null);
          }
        }}
      />

      <TypedConfirmDialog
        open={backupPlanDelete !== null}
        title="Delete backup schedule"
        description="This removes the backup schedule. Existing backup files are not deleted."
        expected={backupPlanDelete?.name || ''}
        confirmLabel="Delete schedule"
        busy={isDeletingBackupPlan}
        onClose={() => {
          if (!isDeletingBackupPlan) setBackupPlanDelete(null);
        }}
        onConfirm={async () => {
          if (!backupPlanDelete) return;
          try {
            await deleteBackupPlanMutation.mutateAsync(backupPlanDelete.id);
            setBackupPlanDelete(null);
          } catch (error: any) {
            toast.error(error?.message || 'Failed to delete schedule');
          }
        }}
      />

      {/* Prometheus diagnostic modal */}
      {showPrometheusDiagnostic && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4" onClick={() => setShowPrometheusDiagnostic(false)}>
          <div className="w-full max-w-2xl max-h-[90vh] overflow-hidden rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 flex flex-col" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-gray-200 dark:border-neutral-700 px-4 py-3">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Prometheus diagnostic</h3>
              <button onClick={() => setShowPrometheusDiagnostic(false)} className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800"><X className="h-5 w-5" /></button>
            </div>
            <div className="p-4 overflow-y-auto flex-1 text-sm space-y-3">
              {prometheusDiagnosticLoading && <p className="text-gray-500">Loading...</p>}
              {!prometheusDiagnosticLoading && prometheusDiagnosticData && (
                <>
                  {'error' in prometheusDiagnosticData ? (
                    <p className="text-red-600 dark:text-red-400">{String(prometheusDiagnosticData.error)}</p>
                  ) : (prometheusDiagnosticData as any).cloud_managed ? (
                    <div>
                      <p className="text-gray-700 dark:text-neutral-300">Host metrics for this cluster come from CloudWatch.</p>
                      <ul className="list-disc list-inside mt-2 text-gray-600 dark:text-neutral-400">
                        {(((prometheusDiagnosticData as any).recommendation || []) as string[]).map((item: string) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ) : (
                    <>
                      <p><strong>SD dir:</strong> {(prometheusDiagnosticData as any).prom_sd_dir}</p>
                      <p><strong>Prometheus URL:</strong> {(prometheusDiagnosticData as any).prometheus_sees?.prometheus_url ?? '—'}</p>
                      {(prometheusDiagnosticData as any).sd_files && (
                        <div>
                          <strong>SD files:</strong>
                          <pre className="mt-1 p-2 bg-gray-50 dark:bg-neutral-800 rounded text-xs overflow-x-auto">{JSON.stringify((prometheusDiagnosticData as any).sd_files, null, 2)}</pre>
                        </div>
                      )}
                      {(prometheusDiagnosticData as any).prometheus_sees && (
                        <div>
                          <strong>Prometheus sees (mysql_up / node_exporter):</strong>
                          <pre className="mt-1 p-2 bg-gray-50 dark:bg-neutral-800 rounded text-xs overflow-x-auto">{JSON.stringify((prometheusDiagnosticData as any).prometheus_sees, null, 2)}</pre>
                        </div>
                      )}
                      {((prometheusDiagnosticData as any).recommendation?.length) > 0 && (
                        <div>
                          <strong>Recommendation:</strong>
                          <ul className="list-disc list-inside mt-1 text-amber-700 dark:text-amber-400">
                            {((prometheusDiagnosticData as any).recommendation as string[]).map((r: string, i: number) => <li key={i}>{r}</li>)}
                          </ul>
                        </div>
                      )}
                    </>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Add Replica Node Modal */}
      {showAddReplicaModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-4xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
            <div className="sticky top-0 bg-white dark:bg-neutral-900 border-b border-gray-200 dark:border-neutral-700 px-6 py-4 flex items-center justify-between">
              <div>
                <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Add Replica Node</h3>
                <p className="text-xs text-gray-500 dark:text-neutral-400">
                  {cluster?.engine || 'Database'} · port {createReplicaFormData.port} · {createReplicaFormData.dataDirectory}
                </p>
              </div>
              <button onClick={() => setShowAddReplicaModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Replica Node IPs (one per line)</label>
                <textarea
                  value={createReplicaFormData.nodes.join('\n')}
                  onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, nodes: e.target.value.split('\n').filter(Boolean) }))}
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  rows={5}
                  placeholder="192.0.2.11&#10;192.0.2.12"
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH User</label>
                  <input
                    type="text"
                    value={createReplicaFormData.sshUser}
                    onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, sshUser: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Port</label>
                  <input
                    type="number"
                    value={createReplicaFormData.sshPort}
                    onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, sshPort: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Key Path</label>
                  <input
                    type="text"
                    value={createReplicaFormData.sshKeyPath}
                    onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, sshKeyPath: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                    placeholder="~/.ssh/id_rsa"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Database port</label>
                  <input
                    type="text"
                    value={createReplicaFormData.port}
                    onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, port: e.target.value, usePackageDefault: false }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Data Directory</label>
                  <input
                    type="text"
                    value={createReplicaFormData.dataDirectory}
                    onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, dataDirectory: e.target.value, usePackageDefault: false }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
              </div>
              <div className="flex items-center gap-4">
                <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-neutral-300">
                  <input
                    type="checkbox"
                    checked={createReplicaFormData.installSoftware}
                    onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, installSoftware: e.target.checked }))}
                    className="h-4 w-4"
                  />
                  Install Software
                </label>
                <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-neutral-300">
                  <input
                    type="checkbox"
                    checked={createReplicaFormData.includeInLoadBalancer}
                    onChange={(e) => setCreateReplicaFormData(prev => ({ ...prev, includeInLoadBalancer: e.target.checked }))}
                    className="h-4 w-4"
                  />
                  Include in Load Balancer
                </label>
              </div>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowAddReplicaModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={handleAddReplica}
                  disabled={createReplicaLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {createReplicaLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  Add Replica Nodes
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Remove Node Modal - scaling: remove replica */}
      {showRemoveNodeModal && id && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-lg rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
            <div className="sticky top-0 bg-white dark:bg-neutral-900 border-b border-gray-200 dark:border-neutral-700 px-6 py-4 flex items-center justify-between">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Remove Node</h3>
              <button onClick={() => { setShowRemoveNodeModal(false); setRemoveNodeTarget(null); }} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                Select a replica (or proxy) node to remove from the cluster. Primary cannot be removed here; use Failover first if needed.
              </p>
              {(() => {
                const list = nodesData?.list || [];
                const removable = list.filter((n: any) => {
                  const r = (n.role || '').toString().toLowerCase();
                  return ['replica', 'standby', 'secondary', 'follower', 'pgbouncer', 'haproxy', 'load_balancer'].includes(r);
                });
                if (removable.length === 0) {
                  return (
                    <p className="text-sm text-amber-600 dark:text-amber-400">No removable nodes (replica / PgBouncer / HAProxy). Add a replica first or remove from Nodes tab actions.</p>
                  );
                }
                return (
                  <ul className="divide-y divide-gray-200 dark:divide-neutral-700">
                    {removable.map((node: any) => {
                      const ip = node.ip || node.hostname || '?';
                      const label = node.hostname ? `${node.hostname} (${ip})` : ip;
                      const isRemoving = removeNodeTarget?.ip === ip && removeNodeLoading;
                      return (
                        <li key={ip} className="py-3 flex items-center justify-between gap-2">
                          <span className="text-sm font-medium text-gray-900 dark:text-white">{label}</span>
                          <span className="text-xs text-gray-500 dark:text-neutral-400 capitalize">{node.role}</span>
                          <button
                            onClick={() => {
                              setNodeDeletePrompt({
                                ip,
                                expected: String(node.hostname || ip),
                                label,
                                hostname: node.hostname,
                                role: node.role,
                              });
                            }}
                            disabled={removeNodeLoading}
                            className="rounded px-3 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20 disabled:opacity-50 flex items-center gap-1"
                          >
                            {isRemoving ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
                            Remove
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                );
              })()}
            </div>
          </div>
        </div>
      )}

      {/* Add Galera Node Modal */}
      {showAddGaleraNodeModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-lg rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
            <div className="sticky top-0 bg-white dark:bg-neutral-900 border-b border-gray-200 dark:border-neutral-700 px-6 py-4 flex items-center justify-between">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Add Galera Node</h3>
              <button onClick={() => setShowAddGaleraNodeModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                Add one or more nodes to this Galera cluster. Enter IP or hostname (one per line or comma-separated).
              </p>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">New node IP(s) or hostname(s) *</label>
                <textarea
                  value={addGaleraFormData.nodesText}
                  onChange={(e) => setAddGaleraFormData((prev) => ({ ...prev, nodesText: e.target.value }))}
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  rows={3}
                  placeholder="192.0.2.20&#10;192.0.2.21"
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH User *</label>
                  <input
                    type="text"
                    value={addGaleraFormData.sshUser}
                    onChange={(e) => setAddGaleraFormData((prev) => ({ ...prev, sshUser: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Port</label>
                  <input
                    type="number"
                    value={addGaleraFormData.sshPort}
                    onChange={(e) => setAddGaleraFormData((prev) => ({ ...prev, sshPort: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div className="col-span-2">
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Key Path</label>
                  <input
                    type="text"
                    value={addGaleraFormData.sshKeyPath}
                    onChange={(e) => setAddGaleraFormData((prev) => ({ ...prev, sshKeyPath: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                    placeholder="~/.ssh/id_rsa"
                  />
                </div>
                <div className="col-span-2">
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Password (if not using key)</label>
                  <input
                    type="password"
                    value={addGaleraFormData.sshPassword}
                    onChange={(e) => setAddGaleraFormData((prev) => ({ ...prev, sshPassword: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                    placeholder="Optional"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowAddGaleraNodeModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={handleAddGaleraNode}
                  disabled={addGaleraLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {addGaleraLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  Add Node(s)
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Load Balancer Modal */}
      {showLoadBalancerModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Add Load Balancer</h3>
              <button onClick={() => setShowLoadBalancerModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Load Balancer Node IP *</label>
                <input
                  type="text"
                  id="lb-node-ip"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  placeholder="192.0.2.15"
                />
              </div>
              <div className="border-t border-gray-200 dark:border-neutral-700 pt-4">
                <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-3">SSH Configuration (Optional - will use cluster SSH config if not provided)</h4>
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH User</label>
                    <input
                      type="text"
                      id="lb-ssh-user"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder={cluster?.labels?.ssh_config?.user || cluster?.labels?.ssh_user || 'root'}
                      defaultValue={cluster?.labels?.ssh_config?.user || cluster?.labels?.ssh_user || ''}
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Port</label>
                    <input
                      type="number"
                      id="lb-ssh-port"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder={cluster?.labels?.ssh_config?.port || cluster?.labels?.ssh_port || '22'}
                      defaultValue={cluster?.labels?.ssh_config?.port || cluster?.labels?.ssh_port || '22'}
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Key Path</label>
                    <input
                      type="text"
                      id="lb-ssh-key-path"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder={cluster?.labels?.ssh_config?.key_path || cluster?.labels?.ssh_key_path || '/home/user/.ssh/id_rsa'}
                      defaultValue={cluster?.labels?.ssh_config?.key_path || cluster?.labels?.ssh_key_path || ''}
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Password (if not using key)</label>
                    <input
                      type="password"
                      id="lb-ssh-password"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder="Leave empty if using SSH key"
                    />
                  </div>
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowLoadBalancerModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const lbNodeIp = (document.getElementById('lb-node-ip') as HTMLInputElement)?.value;
                    if (!lbNodeIp) {
                      toast.error('Please enter load balancer node IP');
                      return;
                    }
                    const sshUser = (document.getElementById('lb-ssh-user') as HTMLInputElement)?.value;
                    const sshPort = (document.getElementById('lb-ssh-port') as HTMLInputElement)?.value;
                    const sshKeyPath = (document.getElementById('lb-ssh-key-path') as HTMLInputElement)?.value;
                    const sshPassword = (document.getElementById('lb-ssh-password') as HTMLInputElement)?.value;
                    
                    const sshConfig: any = {};
                    if (sshUser) sshConfig.user = sshUser;
                    if (sshPort) sshConfig.port = parseInt(sshPort) || 22;
                    if (sshKeyPath) sshConfig.key_path = sshKeyPath;
                    if (sshPassword) sshConfig.password = sshPassword;
                    
                    handleAddLoadBalancer({ 
                      lb_node_ip: lbNodeIp,
                      ssh_config: Object.keys(sshConfig).length > 0 ? sshConfig : undefined
                    });
                  }}
                  disabled={loadBalancerLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {loadBalancerLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {loadBalancerLoading ? 'Adding...' : 'Add Load Balancer'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* PgBouncer Modal */}
      {showPgBouncerModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Add PgBouncer</h3>
              <button onClick={() => setShowPgBouncerModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">PgBouncer Node IP *</label>
                <input
                  type="text"
                  id="pgbouncer-node-ip"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  placeholder="192.0.2.15"
                />
              </div>
              <div className="border-t border-gray-200 dark:border-neutral-700 pt-4">
                <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-3">SSH Configuration (Optional - will use cluster SSH config if not provided)</h4>
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH User</label>
                    <input
                      type="text"
                      id="pgbouncer-ssh-user"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder={cluster?.labels?.ssh_config?.user || cluster?.labels?.ssh_user || 'root'}
                      defaultValue={cluster?.labels?.ssh_config?.user || cluster?.labels?.ssh_user || ''}
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Port</label>
                    <input
                      type="number"
                      id="pgbouncer-ssh-port"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder={cluster?.labels?.ssh_config?.port || cluster?.labels?.ssh_port || '22'}
                      defaultValue={cluster?.labels?.ssh_config?.port || cluster?.labels?.ssh_port || '22'}
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Key Path</label>
                    <input
                      type="text"
                      id="pgbouncer-ssh-key-path"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder={cluster?.labels?.ssh_config?.key_path || cluster?.labels?.ssh_key_path || '/home/user/.ssh/id_rsa'}
                      defaultValue={cluster?.labels?.ssh_config?.key_path || cluster?.labels?.ssh_key_path || ''}
                    />
                  </div>
                  <div className="col-span-2">
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Password (if not using key)</label>
                    <input
                      type="password"
                      id="pgbouncer-ssh-password"
                      className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      placeholder="Leave empty if using SSH key"
                    />
                  </div>
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowPgBouncerModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const pgbouncerNodeIp = (document.getElementById('pgbouncer-node-ip') as HTMLInputElement)?.value;
                    if (!pgbouncerNodeIp) {
                      toast.error('Please enter PgBouncer node IP');
                      return;
                    }
                    const sshUser = (document.getElementById('pgbouncer-ssh-user') as HTMLInputElement)?.value;
                    const sshPort = (document.getElementById('pgbouncer-ssh-port') as HTMLInputElement)?.value;
                    const sshKeyPath = (document.getElementById('pgbouncer-ssh-key-path') as HTMLInputElement)?.value;
                    const sshPassword = (document.getElementById('pgbouncer-ssh-password') as HTMLInputElement)?.value;
                    
                    const sshConfig: any = {};
                    if (sshUser) sshConfig.user = sshUser;
                    if (sshPort) sshConfig.port = parseInt(sshPort) || 22;
                    if (sshKeyPath) sshConfig.key_path = sshKeyPath;
                    if (sshPassword) sshConfig.password = sshPassword;
                    
                    handleAddPgBouncer({ 
                      pgbouncer_node_ip: pgbouncerNodeIp,
                      ssh_config: Object.keys(sshConfig).length > 0 ? sshConfig : undefined
                    });
                  }}
                  disabled={pgBouncerLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {pgBouncerLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {pgBouncerLoading ? 'Adding...' : 'Add PgBouncer'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Repair Modal */}
      {showRepairModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Cluster/Node Recovery</h3>
              <button onClick={() => setShowRepairModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH User</label>
                  <input
                    type="text"
                    value={repairFormData.sshUser}
                    onChange={(e) => setRepairFormData(prev => ({ ...prev, sshUser: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">SSH Key Path</label>
                  <input
                    type="text"
                    value={repairFormData.sshKeyPath}
                    onChange={(e) => setRepairFormData(prev => ({ ...prev, sshKeyPath: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Primary Nodes (comma-separated)</label>
                  <input
                    type="text"
                    value={repairFormData.primaryNodes}
                    onChange={(e) => setRepairFormData(prev => ({ ...prev, primaryNodes: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                    placeholder="192.0.2.10, 192.0.2.11"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Database Password</label>
                  <input
                    type="password"
                    value={repairFormData.dbPassword}
                    onChange={(e) => setRepairFormData(prev => ({ ...prev, dbPassword: e.target.value }))}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowRepairModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={handleRepair}
                  disabled={repairLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {repairLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  Start Repair
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* RPC Token Modal */}
      {showRpcTokenModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Change RPC API Token</h3>
              <button onClick={() => setShowRpcTokenModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">New RPC Token</label>
                <input
                  type="text"
                  id="rpc-token-input"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  placeholder="Enter new RPC token"
                />
              </div>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowRpcTokenModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const newToken = (document.getElementById('rpc-token-input') as HTMLInputElement)?.value;
                    if (!newToken) {
                      toast.error('Please enter a new RPC token');
                      return;
                    }
                    handleChangeRpcToken(newToken);
                  }}
                  disabled={rpcTokenLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {rpcTokenLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {rpcTokenLoading ? 'Changing...' : 'Change Token'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Replica Cluster Modal */}
      {showReplicaClusterModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Create Replica Cluster</h3>
              <button onClick={() => setShowReplicaClusterModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Replica Cluster Name</label>
                <input
                  type="text"
                  id="replica-cluster-name"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  placeholder="replica-cluster-1"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Region (optional)</label>
                <input
                  type="text"
                  id="replica-cluster-region"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  placeholder="us-east-1"
                />
              </div>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowReplicaClusterModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const replicaName = (document.getElementById('replica-cluster-name') as HTMLInputElement)?.value;
                    if (!replicaName) {
                      toast.error('Please enter replica cluster name');
                      return;
                    }
                    const region = (document.getElementById('replica-cluster-region') as HTMLInputElement)?.value;
                    handleCreateReplicaCluster({ replica_name: replicaName, region: region || undefined });
                  }}
                  disabled={replicaClusterLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {replicaClusterLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {replicaClusterLoading ? 'Creating...' : 'Create Replica Cluster'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TimescaleDB Modal */}
      {showTimescaleModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Enable TimescaleDB</h3>
              <button onClick={() => setShowTimescaleModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <p className="text-sm text-gray-600 dark:text-neutral-400">
                TimescaleDB is a PostgreSQL extension for time-series data. Enabling it will install the extension on your cluster.
              </p>
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowTimescaleModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => handleEnableTimescaleDB(true)}
                  disabled={timescaleLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {timescaleLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {timescaleLoading ? 'Enabling...' : 'Enable TimescaleDB'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Upgrade Cluster Modal */}
      <UpgradeClusterModal
        clusterId={id}
        clusterName={cluster?.name || 'Cluster'}
        engine={cluster?.engine}
        isOpen={showUpgradeModal}
        onClose={() => setShowUpgradeModal(false)}
      />

      {/* Edit Cluster Details Modal */}
      {cluster && (
        <EditClusterModal
          isOpen={showEditDetailsModal}
          onClose={() => setShowEditDetailsModal(false)}
          onSuccess={() => refetchCluster()}
          cluster={{
            id: cluster.id,
            name: cluster.name,
            environment: cluster.environment,
            region: cluster.region,
            labels: cluster.labels,
            engine: cluster.engine,
            version: cluster.version,
            topology: cluster.topology,
          }}
        />
      )}

      {/* Schedule Maintenance Modal */}
      {showScheduleMaintenanceModal && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Schedule Maintenance</h3>
              <button onClick={() => setShowScheduleMaintenanceModal(false)} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Title <span className="text-red-500">*</span>
                </label>
                <input
                  type="text"
                  id="maintenance-title"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  placeholder="e.g., Database maintenance window"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Description (Optional)
                </label>
                <textarea
                  id="maintenance-description"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  rows={3}
                  placeholder="Optional description for this maintenance window"
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Window Start
                  </label>
                  <input
                    type="datetime-local"
                    id="maintenance-window-start"
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Window End
                  </label>
                  <input
                    type="datetime-local"
                    id="maintenance-window-end"
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                </div>
              </div>
              {id && (
                <div className="rounded-md border border-amber-200 bg-amber-50 p-3 dark:border-amber-900/40 dark:bg-amber-950/20">
                  <p className="mb-2 text-sm font-medium text-amber-900 dark:text-amber-200">Scheduled windows</p>
                  <MaintenanceWindowsList clusterId={id} />
                </div>
              )}
              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => setShowScheduleMaintenanceModal(false)}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const title = (document.getElementById('maintenance-title') as HTMLInputElement)?.value;
                    if (!title) {
                      toast.error('Please enter maintenance title');
                      return;
                    }
                    const description = (document.getElementById('maintenance-description') as HTMLTextAreaElement)?.value;
                    const windowStart = (document.getElementById('maintenance-window-start') as HTMLInputElement)?.value;
                    const windowEnd = (document.getElementById('maintenance-window-end') as HTMLInputElement)?.value;
                    if (!windowStart || !windowEnd) {
                      toast.error('Window start and end are required so alerts can be silenced');
                      return;
                    }
                    
                    handleScheduleMaintenance({
                      title,
                      description: description || undefined,
                      window_start: new Date(windowStart).toISOString(),
                      window_end: new Date(windowEnd).toISOString(),
                    });
                  }}
                  disabled={scheduleMaintenanceLoading}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {scheduleMaintenanceLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                  {scheduleMaintenanceLoading ? 'Scheduling...' : 'Schedule Maintenance'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-800">
        <nav className="-mb-px flex space-x-8 overflow-x-auto">
          {(() => {
            // Guard: return empty if cluster not loaded
            if (!cluster) {
              return [];
            }
            
            // Operator console tabs
            // Only show badge if data is loaded and count > 0
            const alarmsBadge = (!isLoadingAlertInstances && activeAlarmsCount > 0) ? activeAlarmsCount : undefined;
            const jobsBadge = (jobsData && runningCount > 0) ? runningCount : undefined;
            
            const tabs = [
              { key: 'dashboards', label: 'Dashboards', show: true },
              { key: 'nodes', label: 'Nodes', show: true },
              { key: 'query', label: 'SQL Editor', show: isPostgres || isMySQL || isClickhouse },
              { key: 'query-monitor', label: 'Query Monitor', show: isPostgres || isMySQL || isClickhouse || isRedis || isMongoDB },
              { key: 'backups', label: 'Backups', show: true },
              { key: 'alarms', label: 'Alarms', show: true, badge: alarmsBadge },
              { key: 'jobs', label: 'Jobs', show: true, badge: jobsBadge },
              { key: 'logs', label: 'Logs', show: true },
              { key: 'reports', label: 'Reports', show: true },
              { key: 'manage', label: 'Manage', show: true },
              { key: 'settings', label: 'Settings', show: true },
            ].filter(t => t.show);

            return tabs.map((tab: any) => (
              <button
                key={tab.key}
                onClick={() => setActiveTab(tab.key as any)}
                className={clsx(
                  'relative whitespace-nowrap border-b-2 px-4 py-4 text-sm font-medium transition-colors',
                  activeTab === tab.key
                    ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                    : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
                )}
              >
                {tab.label}
                {tab.badge !== undefined && tab.badge > 0 && (
                  <span className="absolute -top-1 -right-1 flex min-w-[20px] h-5 items-center justify-center rounded-full bg-red-500 px-1.5 text-[10px] font-bold text-white">
                    {tab.badge > 99 ? '99+' : tab.badge}
                  </span>
                )}
              </button>
            ));
          })()}
        </nav>
      </div>

      {/* Tab Content */}
      <div className="mt-6">
        {activeTab === 'dashboards' && (
          <div className="space-y-6">
            {/* AI Anomaly Detection Panel - Top of Dashboard */}
            <div id="anomaly-detection-panel">
              <AnomalyDetectionPanel 
                clusterId={id} 
                clusterEngine={cluster?.engine}
                clusterTopology={cluster?.topology}
                clusterLabels={(cluster?.labels as Record<string, string> | null | undefined) || null}
              />
            </div>

            {/* Dashboard Header */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-4">
                <select 
                  value={dashboardView}
                  onChange={(e) => setDashboardView(e.target.value as 'cluster' | 'database' | 'system')}
                  className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                >
                  <option value="cluster">Cluster Overview</option>
                  <option value="database">
                    {isRedis ? 'Redis Overview' : 
                     isMySQL ? (isGalera ? 'Galera Overview' : isMySQLOrchestrator ? 'MySQL + ProxySQL Overview' : 'MySQL Overview') : 
                     isMongoDB ? (isMongoShard ? 'MongoDB Shard Overview' : 'MongoDB Overview') :
                     isElasticsearch ? 'Elasticsearch Overview' :
                     isClickhouse ? 'ClickHouse Overview' :
                     isPostgres ? 'PostgreSQL Overview' : 'Database Overview'}
                  </option>
                  <option value="system">System Overview</option>
                </select>
              </div>
            </div>

            {/* Alerts overview widget - integrated metrics dashboard */}
            {alarmsData != null && (
              <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 p-4">
                <div className="flex items-center justify-between flex-wrap gap-3">
                  <div className="flex items-center gap-3">
                    <span className="text-sm font-semibold text-gray-900 dark:text-white">Alerts</span>
                    {isCloudManaged && (severitySummary?.critical ?? 0) === 0 && (severitySummary?.warning ?? 0) === 0 && totalAlarms > 0 ? (
                      <span className="text-xs font-medium text-green-700 dark:text-green-300">CloudWatch checks OK</span>
                    ) : totalAlarms > 0 ? (
                      <span className="flex items-center gap-2">
                        {(severitySummary?.critical ?? 0) > 0 && (
                          <span className="rounded px-2 py-0.5 text-xs font-medium bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300">
                            {severitySummary?.critical ?? 0} critical
                          </span>
                        )}
                        {(severitySummary?.warning ?? 0) > 0 && (
                          <span className="rounded px-2 py-0.5 text-xs font-medium bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300">
                            {severitySummary?.warning ?? 0} warning
                          </span>
                        )}
                        {(severitySummary?.info ?? 0) > 0 && (
                          <span className="rounded px-2 py-0.5 text-xs font-medium bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300">
                            {severitySummary?.info ?? 0} info
                          </span>
                        )}
                        {(severitySummary?.unknown ?? 0) > 0 && (
                          <span className="rounded px-2 py-0.5 text-xs font-medium bg-gray-100 text-gray-700 dark:bg-neutral-700 dark:text-neutral-300">
                            {severitySummary?.unknown ?? 0} other
                          </span>
                        )}
                      </span>
                    ) : (
                      <span className="text-xs text-gray-500 dark:text-neutral-400">No active alerts</span>
                    )}
                  </div>
                  <button
                    onClick={() => setActiveTab('alarms')}
                    className="text-sm font-medium text-blue-600 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-300"
                  >
                    View Alarms →
                  </button>
                </div>
              </div>
            )}

            {/* System Overview - Node-specific metrics */}
            {dashboardView === 'system' && (
              <NodeSystemOverviewPanel 
                clusterId={id} 
                nodes={nodesData?.list || []} 
              />
            )}

            {/* Cluster Overview */}
            {dashboardView === 'cluster' && (
              <>
                {/* Cluster Load Chart */}
                <ClusterLoadMetricsPanel clusterId={id} />

            {/* Database Overview Table - PostgreSQL or MySQL */}
            {isPostgres && (
              <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
                <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
                  <div className="flex items-center gap-3">
                    <h3 className="text-lg font-semibold text-gray-900 dark:text-white">PostgreSQL Overview</h3>
                    {isLoadingPostgresqlMetrics && (
                      <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => refetchPostgresqlMetrics()}
                      disabled={isFetchingPostgresqlMetrics}
                      className="flex items-center gap-1 rounded px-2 py-1 text-xs text-gray-500 hover:bg-gray-100 dark:hover:bg-neutral-800"
                    >
                      <RefreshCw className={clsx('h-3 w-3', isFetchingPostgresqlMetrics && 'animate-spin')} />
                      Refresh
                    </button>
                    <button className="rounded p-1 hover:bg-gray-100 dark:hover:bg-neutral-800">
                      <ExternalLink className="h-4 w-4 text-gray-500" />
                    </button>
                  </div>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-gray-200 bg-gray-50 dark:border-neutral-800 dark:bg-neutral-800/50">
                        <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Instance</th>
                        <th className="px-4 py-3 text-center text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Status</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">TPS</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">SELECT/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">INSERT/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">UPDATE/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">DELETE/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Slow Queries/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Connections</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Active Conn</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Cache Hit Ratio</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-200 dark:divide-neutral-800">
                      {(postgresqlMetricsData?.instances || []).length > 0 ? (
                        (postgresqlMetricsData?.instances || []).map((inst: any, idx: number) => (
                          <tr key={inst.instance || idx} className="hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                            <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                              {inst.instance}
                            </td>
                            <td className="px-4 py-3 text-center">
                              <span className={clsx(
                                'text-sm font-medium',
                                inst.status === 'running' ? 'text-green-600 dark:text-green-400' :
                                inst.status === 'warning' ? 'text-yellow-600 dark:text-yellow-400' :
                                'text-gray-500 dark:text-neutral-500'
                              )}>
                                {inst.status === 'running' ? 'Up' : inst.status === 'warning' ? 'Warning' : 'Down'}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.tps === 'number' ? inst.tps.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.selectPerSec === 'number' ? inst.selectPerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.insertPerSec === 'number' ? inst.insertPerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.updatePerSec === 'number' ? inst.updatePerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.deletePerSec === 'number' ? inst.deletePerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.slowQueriesPerSec === 'number' ? inst.slowQueriesPerSec.toFixed(2) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.connections === 'number' ? inst.connections : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-yellow-600 dark:text-yellow-400">
                              {typeof inst.activeConnections === 'number' ? inst.activeConnections : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm">
                              <span className={clsx(
                                typeof inst.cacheHitRatio === 'number' && inst.cacheHitRatio < 90 ? 'text-red-600 dark:text-red-400' :
                                typeof inst.cacheHitRatio === 'number' && inst.cacheHitRatio < 95 ? 'text-yellow-600 dark:text-yellow-400' :
                                'text-green-600 dark:text-green-400'
                              )}>
                                {typeof inst.cacheHitRatio === 'number' ? `${inst.cacheHitRatio.toFixed(1)} %` : '-'}
                              </span>
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={11} className="px-4 py-8 text-center text-sm text-gray-500 dark:text-neutral-400">
                            {isLoadingPostgresqlMetrics ? (
                              <div className="flex items-center justify-center gap-2">
                                <Loader2 className="h-5 w-5 animate-spin" />
                                Loading metrics from exporter...
                              </div>
                            ) : (
                              isCloudManaged
                                ? (postgresqlMetricsData?.message || 'CloudWatch has no database samples for this window.')
                                : 'No PostgreSQL metrics available. Ensure postgres_exporter is running.'
                            )}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
                {isCloudManaged && (
                  <p className="border-t border-gray-200 px-4 py-2 text-xs text-gray-500 dark:border-neutral-800 dark:text-neutral-500">
                    Cache hit, commits per second, and connections come from CloudWatch. Aurora PostgreSQL does not publish SELECT, INSERT, UPDATE, or DELETE rates.
                  </p>
                )}
                {postgresqlMetricsData?.timestamp && (
                  <div className="border-t border-gray-200 px-4 py-2 text-xs text-gray-500 dark:border-neutral-800 dark:text-neutral-500">
                    Last updated: {new Date(postgresqlMetricsData.timestamp).toLocaleString()}
                  </div>
                )}
              </div>
            )}

            {/* MySQL Overview Table */}
            {isMySQL && (
              <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
                <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
                  <div className="flex items-center gap-3">
                    <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MySQL Overview</h3>
                    {isLoadingMysqlMetrics && (
                      <Loader2 className="h-4 w-4 animate-spin text-blue-500" />
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => refetchMysqlMetrics()}
                      disabled={isFetchingMysqlMetrics}
                      className="flex items-center gap-1 rounded px-2 py-1 text-xs text-gray-500 hover:bg-gray-100 dark:hover:bg-neutral-800"
                    >
                      <RefreshCw className={clsx('h-3 w-3', isFetchingMysqlMetrics && 'animate-spin')} />
                      Refresh
                    </button>
                    <button className="rounded p-1 hover:bg-gray-100 dark:hover:bg-neutral-800">
                      <ExternalLink className="h-4 w-4 text-gray-500" />
                    </button>
                  </div>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-gray-200 bg-gray-50 dark:border-neutral-800 dark:bg-neutral-800/50">
                        <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Instance</th>
                        <th className="px-4 py-3 text-center text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Status</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">TPS</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">SELECT/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">INSERT/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">UPDATE/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">DELETE/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Slow Queries/s</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Connections</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Active Conn</th>
                        <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Cache Hit Ratio</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-200 dark:divide-neutral-800">
                      {(mysqlMetricsData?.instances || []).length > 0 ? (
                        (mysqlMetricsData?.instances || []).map((inst: any, idx: number) => (
                          <tr key={inst.instance || idx} className="hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                            <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                              {inst.instance}
                            </td>
                            <td className="px-4 py-3 text-center">
                              <span className={clsx(
                                'text-sm font-medium',
                                inst.status === 'running' ? 'text-green-600 dark:text-green-400' :
                                inst.status === 'warning' ? 'text-yellow-600 dark:text-yellow-400' :
                                'text-gray-500 dark:text-neutral-500'
                              )}>
                                {inst.status === 'running' ? 'Up' : inst.status === 'warning' ? 'Warning' : 'Down'}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.tps === 'number' ? inst.tps.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.selectPerSec === 'number' ? inst.selectPerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.insertPerSec === 'number' ? inst.insertPerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.updatePerSec === 'number' ? inst.updatePerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.deletePerSec === 'number' ? inst.deletePerSec.toFixed(1) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.slowQueriesPerSec === 'number' ? inst.slowQueriesPerSec.toFixed(2) : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-400">
                              {typeof inst.connections === 'number' ? inst.connections : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm text-yellow-600 dark:text-yellow-400">
                              {typeof inst.activeConnections === 'number' ? inst.activeConnections : '-'}
                            </td>
                            <td className="px-4 py-3 text-right text-sm">
                              <span className={clsx(
                                typeof inst.cacheHitRatio === 'number' && inst.cacheHitRatio < 90 ? 'text-red-600 dark:text-red-400' :
                                typeof inst.cacheHitRatio === 'number' && inst.cacheHitRatio < 95 ? 'text-yellow-600 dark:text-yellow-400' :
                                'text-green-600 dark:text-green-400'
                              )}>
                                {typeof inst.cacheHitRatio === 'number' ? `${inst.cacheHitRatio.toFixed(1)} %` : '-'}
                              </span>
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={11} className="px-4 py-8 text-center text-sm text-gray-500 dark:text-neutral-400">
                            {isLoadingMysqlMetrics ? (
                              <div className="flex items-center justify-center gap-2">
                                <Loader2 className="h-5 w-5 animate-spin" />
                                Loading metrics from exporter...
                              </div>
                            ) : (
                              'No MySQL metrics available. Ensure mysql_exporter is running.'
                            )}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
                {mysqlMetricsData?.timestamp && (
                  <div className="border-t border-gray-200 px-4 py-2 text-xs text-gray-500 dark:border-neutral-800 dark:text-neutral-500">
                    Last updated: {new Date(mysqlMetricsData.timestamp).toLocaleString()}
                  </div>
                )}
              </div>
            )}

            {/* Galera wsrep charts — cluster size, flow control, parallel apply */}
            {isGalera && (() => {
              const nodeMetrics = nodeMetricsData?.nodes || {};
              const nodeIPs = Object.keys(nodeMetrics).filter((ip) => {
                const n = (nodesData?.list || []).find((node: any) => node.ip === ip);
                const role = (n?.role || '').toLowerCase();
                return !['haproxy', 'load_balancer', 'proxysql', 'pooler'].includes(role);
              });
              const chartIPs = nodeIPs.length > 0
                ? nodeIPs
                : (nodesData?.list || [])
                    .filter((n: any) => n.ip && !['haproxy', 'load_balancer', 'proxysql', 'pooler'].includes((n.role || '').toLowerCase()))
                    .map((n: any) => n.ip as string);
              const nodeColors = ['bg-blue-500', 'bg-green-500', 'bg-purple-500', 'bg-orange-500', 'bg-pink-500'];
              if (chartIPs.length === 0) return null;
              return (
                <div className="space-y-4">
                  <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Galera Cluster Metrics</h3>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                    <SystemMetricsMiniChart
                      clusterId={id}
                      nodeIPs={chartIPs}
                      metricType="wsrep_cluster_size"
                      title="wsrep_cluster_size"
                      formatValue={(v) => (typeof v === 'number' && !isNaN(v) ? v.toFixed(0) : '-')}
                      icon={<Activity className="h-5 w-5 opacity-50" />}
                      nodeColors={nodeColors}
                      engine={cluster?.engine || 'mysql'}
                      unit=""
                    />
                    <SystemMetricsMiniChart
                      clusterId={id}
                      nodeIPs={chartIPs}
                      metricType="wsrep_flow_control_paused"
                      title="Flow control paused (ratio)"
                      formatValue={(v) => (typeof v === 'number' && !isNaN(v) ? v.toFixed(3) : '-')}
                      icon={<Activity className="h-5 w-5 opacity-50" />}
                      nodeColors={nodeColors}
                      engine={cluster?.engine || 'mysql'}
                      unit=""
                    />
                    <SystemMetricsMiniChart
                      clusterId={id}
                      nodeIPs={chartIPs}
                      metricType="wsrep_flow_control_recv"
                      title="Flow control recv/s"
                      formatValue={(v) => (typeof v === 'number' && !isNaN(v) ? v.toFixed(2) : '-')}
                      icon={<Activity className="h-5 w-5 opacity-50" />}
                      nodeColors={nodeColors}
                      engine={cluster?.engine || 'mysql'}
                      unit="/s"
                    />
                    <SystemMetricsMiniChart
                      clusterId={id}
                      nodeIPs={chartIPs}
                      metricType="wsrep_apply_window"
                      title="Parallel apply window"
                      formatValue={(v) => (typeof v === 'number' && !isNaN(v) ? v.toFixed(1) : '-')}
                      icon={<Cpu className="h-5 w-5 opacity-50" />}
                      nodeColors={nodeColors}
                      engine={cluster?.engine || 'mysql'}
                      unit=""
                    />
                    <SystemMetricsMiniChart
                      clusterId={id}
                      nodeIPs={chartIPs}
                      metricType="wsrep_local_recv_queue"
                      title="Local recv queue"
                      formatValue={(v) => (typeof v === 'number' && !isNaN(v) ? v.toFixed(0) : '-')}
                      icon={<Activity className="h-5 w-5 opacity-50" />}
                      nodeColors={nodeColors}
                      engine={cluster?.engine || 'mysql'}
                      unit=""
                    />
                    <SystemMetricsMiniChart
                      clusterId={id}
                      nodeIPs={chartIPs}
                      metricType="wsrep_cert_deps_distance"
                      title="Cert deps distance"
                      formatValue={(v) => (typeof v === 'number' && !isNaN(v) ? v.toFixed(1) : '-')}
                      icon={<Activity className="h-5 w-5 opacity-50" />}
                      nodeColors={nodeColors}
                      engine={cluster?.engine || 'mysql'}
                      unit=""
                    />
                  </div>
                </div>
              );
            })()}

            {/* System Metrics Grid - Data from Node Exporter with Charts */}
            {(() => {
              // Get all nodes from nodeMetricsData
              const nodeMetrics = nodeMetricsData?.nodes || {};
              const nodeIPs = Object.keys(nodeMetrics);
              const nodeColors = ['bg-blue-500', 'bg-green-500', 'bg-purple-500', 'bg-orange-500', 'bg-pink-500'];

              // Helper functions for formatting
              const formatLoad = (value: number) => {
                if (typeof value !== 'number' || isNaN(value)) return '-';
                return value.toFixed(2);
              };
              const formatMemoryPercent = (value: number) => {
                if (typeof value !== 'number' || isNaN(value)) return '-';
                return `${value.toFixed(1)}%`;
              };
              const formatBytes = (bytes: number) => {
                if (typeof bytes !== 'number' || isNaN(bytes)) return '-';
                if (bytes < 1024) return `${bytes.toFixed(0)} B/s`;
                if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB/s`;
                if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB/s`;
                return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB/s`;
              };
              const formatIOPS = (value: number) => {
                if (typeof value !== 'number' || isNaN(value)) return '-';
                return `${value.toFixed(1)} IOPS`;
              };

              if (nodeIPs.length === 0) {
                return (
                  <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                    <div className="flex items-center justify-center text-gray-400 text-sm">
                      <Activity className="h-5 w-5 mr-2 opacity-50" />
                      {isCloudManaged
                        ? 'Host charts use the CloudWatch key entered at import. This cluster was imported without that key.'
                        : 'No node metrics available. Ensure node_exporter is running on cluster nodes.'}
                    </div>
                  </div>
                );
              }

              return (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                  {isCloudManaged ? (
                    <SystemMetricsMiniChart
                      clusterId={id}
                      nodeIPs={nodeIPs}
                      metricType="connections"
                      title="Connections"
                      formatValue={(value: number) => (typeof value === 'number' && !isNaN(value) ? value.toFixed(0) : '-')}
                      icon={<Activity className="h-5 w-5 opacity-50" />}
                      nodeColors={nodeColors}
                      engine={cluster?.engine || 'postgresql'}
                      unit=""
                    />
                  ) : (
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType="load"
                    title="Load average 1m"
                    formatValue={formatLoad}
                    icon={<Activity className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit=""
                  />
                  )}

                  {/* Memory Usage */}
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType="memory"
                    title="Memory Usage (%)"
                    formatValue={formatMemoryPercent}
                    icon={<MemoryStick className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit="%"
                  />

                  {/* CPU Usage */}
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType="cpu"
                    title="CPU Usage (%)"
                    formatValue={formatMemoryPercent}
                    icon={<Cpu className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit="%"
                  />

                  {/* Network TX */}
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType="network_tx"
                    title="Network TX"
                    formatValue={formatBytes}
                    icon={<Upload className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit="bytes/s"
                  />

                  {/* Network RX */}
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType="network_rx"
                    title="Network RX"
                    formatValue={formatBytes}
                    icon={<Download className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit="bytes/s"
                  />

                  {/* Disk Read */}
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType="disk_read"
                    title="Disk Read"
                    formatValue={formatBytes}
                    icon={<HardDrive className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit="bytes/s"
                  />

                  {/* Disk Write */}
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType="disk_write"
                    title="Disk Write"
                    formatValue={formatBytes}
                    icon={<HardDrive className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit="bytes/s"
                  />

                  {/* Disk Usage */}
                  <SystemMetricsMiniChart
                    clusterId={id}
                    nodeIPs={nodeIPs}
                    metricType={(isCloudManaged && /\.cluster-/.test(JSON.stringify(cluster?.endpoints || {}))) ? 'volume_bytes' : 'disk'}
                    title={(isCloudManaged && /\.cluster-/.test(JSON.stringify(cluster?.endpoints || {}))) ? 'Aurora volume' : 'Disk Usage (%)'}
                    formatValue={(isCloudManaged && /\.cluster-/.test(JSON.stringify(cluster?.endpoints || {}))) ? (value: number) => {
                      if (typeof value !== 'number' || isNaN(value)) return '-';
                      if (value < 1024) return `${value.toFixed(0)} B`;
                      if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
                      if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MiB`;
                      return `${(value / (1024 * 1024 * 1024)).toFixed(1)} GiB`;
                    } : formatMemoryPercent}
                    icon={<HardDrive className="h-5 w-5 opacity-50" />}
                    nodeColors={nodeColors}
                    engine={cluster?.engine || 'postgresql'}
                    unit={(isCloudManaged && /\.cluster-/.test(JSON.stringify(cluster?.endpoints || {}))) ? '' : '%'}
                  />
                </div>
              );
            })()}
              </>
            )}

            {/* Database Overview - PostgreSQL specific metrics */}
            {dashboardView === 'database' && isPostgres && (
              <PostgreSQLDatabaseOverviewPanel 
                clusterId={id} 
                nodes={nodesData?.list || []} 
                cloudManaged={isCloudManaged}
                aurora={isCloudManaged && /\.cluster-/.test(JSON.stringify(cluster?.endpoints || {}))}
              />
            )}
            
            {/* Database Overview - MySQL */}
            {dashboardView === 'database' && isMySQL && (
              <MySQLDatabaseOverviewPanel 
                clusterId={id} 
                nodes={nodesData?.list || []} 
              />
            )}
            
            {/* Database Overview - Redis */}
            {dashboardView === 'database' && isRedis && (
              <RedisMetricsPanel 
                clusterId={id} 
                nodes={nodesData?.list || []} 
              />
            )}

            {/* Database Overview - MongoDB */}
            {dashboardView === 'database' && isClickhouse && (
              <ClickHouseOverviewPanel
                clusterId={id}
                endpoints={cluster?.endpoints}
                nodes={cluster?.nodes}
                engine={cluster?.engine}
              />
            )}
            {dashboardView === 'database' && isMongoDB && (
              <>
                <MongoDBOverviewPanel
                  clusterId={id}
                  endpoints={cluster?.endpoints as Record<string, unknown>}
                  nodes={nodesData?.list || []}
                  engine={cluster?.engine}
                />
                {isMongoShard && (
                  <MongoShardStatusBanner clusterId={id} />
                )}
                <LicenseFeatureGate feature="ai" hideWhenDisabled>
                  <CapacityCostAdvisorPanel clusterId={id} engine={cluster?.engine} />
                </LicenseFeatureGate>
              </>
            )}
            {dashboardView === 'database' && isElasticsearch && (
              <ElasticsearchOverviewPanel
                clusterId={id}
                endpoints={cluster?.endpoints as Record<string, unknown>}
                nodes={nodesData?.list || []}
                engine={cluster?.engine}
              />
            )}

            {/* AI Recommendations - Only show in PostgreSQL Overview */}
            {dashboardView === 'database' && isPostgres && (
              <LicenseFeatureGate feature="ai" hideWhenDisabled>
                <PostgresAIRecommendationsPanel clusterId={id} />
              </LicenseFeatureGate>
            )}

            {/* AI Recommendations - Only show in MySQL Overview */}
            {dashboardView === 'database' && isMySQL && (
              <>
                <LicenseFeatureGate feature="ai" hideWhenDisabled>
                  <MySQLAIRecommendationsPanel clusterId={id} />
                </LicenseFeatureGate>
                <LicenseFeatureGate feature="ai" hideWhenDisabled>
                  <CapacityCostAdvisorPanel clusterId={id} engine={cluster?.engine} />
                </LicenseFeatureGate>
              </>
            )}

            {/* SLO Panel - Only show in PostgreSQL Overview */}
            {dashboardView === 'database' && isPostgres && (
              <ClusterSLOPanel clusterId={id} engine={cluster?.engine || ''} />
            )}
          </div>
        )}
        {/* NODES TAB */}
        {activeTab === 'nodes' && cluster && id && (
          <ClusterComponentsPanel 
            clusterId={id}
            cluster={{
              engine: cluster.engine || '',
              version: cluster.version || '',
              topology: cluster.topology || '',
              nodes: nodesData?.list || [],
              labels: cluster.labels,
              endpoints: cluster.endpoints,
            }}
            services={servicesData?.services || []}
            onRefresh={() => {
              refetchCluster();
              queryClient.invalidateQueries({ queryKey: ['cluster-services', id] });
            }}
          />
        )}

        {/* SQL EDITOR TAB */}
        {activeTab === 'query' && id && isPostgres && (
          <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
            <h2 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">SQL Editor</h2>
            <SQLQueryEditor clusterId={id} />
          </div>
        )}
        {activeTab === 'query' && id && isMySQL && (
          <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
            <h2 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">
              {isGalera ? 'Galera SQL Editor' : 'MySQL SQL Editor'}
            </h2>
            <SQLQueryEditor clusterId={id} defaultDatabase="mysql" dialect="mysql" />
          </div>
        )}
        {activeTab === 'query' && id && isMongoDB && (
          <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
            <h2 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">MongoDB Shell</h2>
            <p className="text-sm text-gray-500 dark:text-neutral-400">
              Use <strong>mongosh</strong> or MongoDB Compass to run queries. Connection details are in <strong>Manage → Database & Users</strong> (connection string and primary endpoint).
            </p>
          </div>
        )}
        {activeTab === 'query' && id && isClickhouse && (
          <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
            <h2 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">ClickHouse SQL Editor</h2>
            <ClickHouseSQLEditor clusterId={id} />
          </div>
        )}

        {/* QUERY MONITOR TAB - Real-time query monitoring */}
        {activeTab === 'query-monitor' && (
          <>
            {isPostgres && <PerformancePanel clusterId={id} engine={cluster?.engine} cloudManaged={isCloudManaged} />}
            {isMySQL && <MySQLPerformancePanel clusterId={id} engine={cluster?.engine} />}
            {isMongoDB && (
              <MongoPerformancePanel clusterId={id} engine={cluster?.engine || 'mongodb'} />
            )}
            {isRedis && (
              <RedisPerformancePanel
                clusterId={id}
                engine={cluster?.engine || 'redis'}
                nodes={nodesData?.list || []}
              />
            )}
            {isClickhouse && (
              <ClickHouseQueryMonitor clusterId={id} engine={cluster?.engine || 'clickhouse'} />
            )}
          </>
        )}

        {/* BACKUPS TAB */}
        {activeTab === 'backups' && isCloudManaged && (
          <CloudBackupPanel clusterId={id} />
        )}
        {activeTab === 'backups' && !isCloudManaged && (
          <div className="space-y-6">
            {isRedis ? (
              <RedisBackupRestorePanel clusterId={id} />
            ) : (
              <>
                {/* Header with Create Backup Button */}
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-2xl font-bold text-gray-900 dark:text-white">Backups</h2>
                    <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
                      Manage backups, schedules, and verification
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => initializeBackupForms('on_demand')}
                      className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 transition-colors"
                    >
                      <Plus className="h-4 w-4" />
                      Create Backup
                    </button>
                    <button
                      onClick={() => initializeBackupForms('schedule')}
                      className="flex items-center gap-2 px-4 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-gray-300 dark:border-neutral-700 dark:hover:bg-neutral-700 transition-colors"
                    >
                      <Calendar className="h-4 w-4" />
                      Schedule Backup
                    </button>
                  </div>
                </div>
                <BackupRetentionPanel clusterId={id} />
                {/* Backup Schedules - list with last success, next run, Run now, Enable/Delete */}
                {sortedBackupPlans.length > 0 && (
                  <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
                    <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Backup Schedules</h3>
                      <p className="text-sm text-gray-500 dark:text-neutral-400 mt-0.5">Cron schedule, last success, next run. Run now, enable/disable, or delete.</p>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full">
                        <thead>
                          <tr className="border-b border-gray-200 bg-gray-50 dark:border-neutral-800 dark:bg-neutral-800/50">
                            <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Name / Schedule</th>
                            <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Retention</th>
                            <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Last success</th>
                            <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Next run</th>
                            <th className="px-4 py-3 text-center text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Status</th>
                            <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Actions</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-200 dark:divide-neutral-800">
                          {sortedBackupPlans.map((plan: BackupPlanItem) => (
                            <tr key={plan.id} className="hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                              <td className="px-4 py-3">
                                <div className="text-sm font-medium text-gray-900 dark:text-white">{plan.name || plan.schedule || '—'}</div>
                                <div className="text-xs text-gray-500 dark:text-neutral-400 font-mono">{plan.schedule}</div>
                              </td>
                              <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">{plan.retention || '—'}</td>
                              <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">
                                {plan.last_success_at ? formatRelativeTime(plan.last_success_at) : '—'}
                              </td>
                              <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">
                                {plan.next_run_at ? formatDateTime(plan.next_run_at) : '—'}
                              </td>
                              <td className="px-4 py-3 text-center">
                                <span className={clsx('text-xs font-medium px-2 py-0.5 rounded', plan.enabled ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' : 'bg-gray-100 text-gray-600 dark:bg-neutral-700 dark:text-neutral-300')}>
                                  {plan.enabled ? 'On' : 'Off'}
                                </span>
                              </td>
                              <td className="px-4 py-3 text-right">
                                <div className="flex items-center justify-end gap-1">
                                  <button
                                    onClick={() => handleRunBackupPlanNow(plan)}
                                    disabled={executingPlanId === plan.id}
                                    className="rounded px-2 py-1 text-xs font-medium text-blue-600 hover:bg-blue-50 dark:text-blue-400 dark:hover:bg-blue-900/20 disabled:opacity-50"
                                    title="Run now"
                                  >
                                    {executingPlanId === plan.id ? <Loader2 className="h-3 w-3 animate-spin inline" /> : 'Run now'}
                                  </button>
                                  <button
                                    onClick={() => handleToggleBackupPlan(plan)}
                                    disabled={updatingPlanId === plan.id}
                                    className="rounded px-2 py-1 text-xs font-medium text-gray-600 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700 disabled:opacity-50"
                                    title={plan.enabled ? 'Disable' : 'Enable'}
                                  >
                                    {plan.enabled ? 'Disable' : 'Enable'}
                                  </button>
                                  <button
                                    onClick={() => {
                                      setBackupPlanDelete({
                                        id: plan.id,
                                        name: String(plan.name || plan.schedule || plan.id),
                                      });
                                    }}
                                    disabled={isDeletingBackupPlan}
                                    className="rounded px-2 py-1 text-xs font-medium text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20 disabled:opacity-50"
                                    title="Delete"
                                  >
                                    Delete
                                  </button>
                                </div>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
                <BackupVerificationPanel clusterId={id} engine={cluster?.engine} />
                {(isPostgres || isClickhouse) && (
                  <PITRManagementPanel clusterId={id} clusterName={cluster?.name} clusterEngine={cluster?.engine} />
                )}
              </>
            )}
          </div>
        )}

        {/* ALARMS TAB - Cluster alarms (Prometheus) first, then rules/webhooks */}
        {activeTab === 'alarms' && (
          <div className="space-y-6">
            {/* Cluster alarms from same API as dashboard widget (Prometheus) */}
            <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
                <h3 className="text-sm font-semibold text-gray-900 dark:text-white">{isCloudManaged ? 'Cluster Alarms (CloudWatch)' : 'Cluster Alarms (Prometheus)'}</h3>
                <div className="flex items-center gap-2">
                  {(['all', 'critical', 'warning', 'info', 'unknown'] as const).map((sev) => (
                    <button
                      key={sev}
                      type="button"
                      onClick={() => setAlarmSeverityFilter(sev)}
                      className={clsx(
                        'rounded px-2 py-1 text-xs font-medium',
                        alarmSeverityFilter === sev
                          ? sev === 'critical'
                            ? 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300'
                            : sev === 'warning'
                              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
                              : sev === 'info'
                                ? 'bg-blue-100 text-blue-800 dark:bg-blue-900/40 dark:text-blue-300'
                                : 'bg-gray-200 text-gray-800 dark:bg-neutral-600 dark:text-neutral-200'
                          : 'bg-gray-100 text-gray-600 hover:bg-gray-200 dark:bg-neutral-800 dark:text-neutral-400 dark:hover:bg-neutral-700'
                      )}
                    >
                      {sev === 'all' ? 'All' : sev}
                      {sev !== 'all' && severitySummary?.[sev] != null ? ` (${severitySummary[sev]})` : ''}
                    </button>
                  ))}
                  <button
                    type="button"
                    onClick={() => refetchAlarms()}
                    disabled={isFetchingAlarms}
                    className="rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 disabled:opacity-50"
                  >
                    {isFetchingAlarms ? <Loader2 className="h-3.5 w-3.5 animate-spin inline" /> : <RefreshCw className="h-3.5 w-3.5 inline" />}
                    Refresh
                  </button>
                </div>
              </div>
              <div className="p-4">
                {isLoadingAlarms ? (
                  <div className="flex justify-center py-8">
                    <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
                  </div>
                ) : alarmsErrorMessage ? (
                  <p className="text-sm text-red-600 dark:text-red-400 py-4">{alarmsErrorMessage}</p>
                ) : filteredAlarms.length === 0 ? (
                  <p className="text-sm text-gray-500 dark:text-neutral-400 py-4">
                    No alarms match the current filter.
                    {alarmSeverityFilter !== 'all' && ' Try "All" to see all severities.'}
                  </p>
                ) : (
                  <ul className="space-y-3">
                    {filteredAlarms.map((alarm) => (
                      <li
                        key={alarm.id}
                        className={clsx(
                          'rounded-lg border p-3',
                          alarm.state === 'inactive'
                            ? 'border-green-200 bg-green-50 dark:border-green-900/40 dark:bg-green-900/20'
                            : alarm.severity === 'critical'
                              ? 'border-red-200 bg-red-50 dark:border-red-800 dark:bg-red-900/20'
                              : alarm.severity === 'warning'
                                ? 'border-amber-200 bg-amber-50 dark:border-amber-800 dark:bg-amber-900/20'
                                : alarm.severity === 'info'
                                  ? 'border-blue-200 bg-blue-50 dark:border-blue-800 dark:bg-blue-900/20'
                                  : 'border-gray-200 bg-gray-50 dark:border-neutral-800 dark:bg-neutral-800/50'
                        )}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <span className={clsx(
                              'inline-block rounded px-1.5 py-0.5 text-xs font-medium mr-2',
                              alarm.state === 'inactive' && 'bg-green-200 text-green-800 dark:bg-green-900/50 dark:text-green-200',
                              alarm.state !== 'inactive' && alarm.severity === 'critical' && 'bg-red-200 text-red-800 dark:bg-red-900/50 dark:text-red-200',
                              alarm.state !== 'inactive' && alarm.severity === 'warning' && 'bg-amber-200 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200',
                              alarm.state !== 'inactive' && alarm.severity === 'info' && 'bg-blue-200 text-blue-800 dark:bg-blue-900/50 dark:text-blue-200',
                              alarm.state !== 'inactive' && (alarm.severity === 'unknown' || !alarm.severity) && 'bg-gray-200 text-gray-700 dark:bg-neutral-600 dark:text-neutral-200'
                            )}>
                              {alarm.state === 'inactive' ? 'ok' : (alarm.severity || 'unknown')}
                            </span>
                            <span className="text-xs text-gray-500 dark:text-neutral-400">{alarm.category}</span>
                            {alarm.hostname && (
                              <span className="ml-2 text-xs text-gray-600 dark:text-neutral-300">• {alarm.hostname}</span>
                            )}
                            <p className="mt-1 text-sm font-medium text-gray-900 dark:text-white">{alarm.title}</p>
                            {alarm.description && (
                              <p className="mt-0.5 text-xs text-gray-600 dark:text-neutral-400">{alarm.description}</p>
                            )}
                          </div>
                          {alarm.generator_url && (
                            <a
                              href={alarm.generator_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="shrink-0 text-xs text-blue-600 hover:underline dark:text-blue-400"
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                            </a>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
            <AlertsWebhooksPanel clusterId={id} engine={cluster?.engine} />
          </div>
        )}

        {/* JOBS TAB */}
        {activeTab === 'jobs' && (
          <JobsPanel clusterId={id} />
        )}

        {/* LOGS TAB */}
        {activeTab === 'logs' && (
          <LogsPanel clusterId={id} nodes={nodesData?.list || []} engine={cluster?.engine} cloudManaged={isCloudManaged} />
        )}

        {/* REPORTS TAB */}
        {activeTab === 'reports' && (
          <ReportsPanel clusterId={id} engine={cluster?.engine} />
        )}

        {/* MANAGE TAB */}
        {activeTab === 'manage' && (
          <div className="space-y-6">
            {/* Sub-tabs Navigation - Reorganized for clarity */}
            <div className="border-b border-gray-200 dark:border-neutral-700">
              <nav className="-mb-px flex space-x-8 overflow-x-auto">
                {[
                  { key: 'operations', label: 'Operations', icon: Wrench },
                  { key: 'database-users', label: 'Database & Users', icon: Database },
                  { key: 'tuning', label: 'Tuning', icon: TrendingUp },
                  { key: 'connections', label: 'Connections', icon: Layers },
                  { key: 'replication', label: 'Replication', icon: ArrowUpDown },
                  { key: 'security', label: 'Security', icon: Shield },
                ].map((tab) => {
                  const Icon = tab.icon;
                  return (
                    <button
                      key={tab.key}
                      onClick={() => setActiveManageSubTab(tab.key as any)}
                      className={clsx(
                        'flex items-center gap-2 whitespace-nowrap border-b-2 px-1 py-4 text-sm font-medium transition-colors',
                        activeManageSubTab === tab.key
                          ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                          : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
                      )}
                    >
                      <Icon className="h-4 w-4" />
                      {tab.label}
                    </button>
                  );
                })}
              </nav>
            </div>

            {/* Sub-tab Content */}
            <div className="space-y-6">
              {/* Operations Sub-tab */}
              {activeManageSubTab === 'operations' && (
                <div className="space-y-6">
                  {isClickhouse ? (
                    <ClickHouseOperationsPanel
                      clusterId={id}
                      onOpenQueryTab={() => setActiveTab('query')}
                      onOpenQueryMonitorTab={() => setActiveTab('query-monitor')}
                      onOpenNodesTab={() => setActiveTab('nodes')}
                      onOpenTuningSubTab={() => setActiveManageSubTab('tuning')}
                      onOpenReplicationSubTab={() => setActiveManageSubTab('replication')}
                    />
                  ) : (
                    <>
                  {isCloudManaged && <CloudManagePanel clusterId={id} />}
                  {isCloudManaged && <CloudParametersPanel clusterId={id} />}
                  {/* Quick Actions */}
                  {!isCloudManaged && (
                  <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                    <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-6">Cluster Operations</h3>
                    <div className={clsx("grid grid-cols-1 gap-4", isPostgres ? "md:grid-cols-2 lg:grid-cols-4" : "md:grid-cols-3")}>
                      {isPostgres && (
                        <>
                          <button
                            onClick={() => setShowAddReplicaModal(true)}
                            className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                          >
                            <ArrowUpDown className="h-8 w-8 text-blue-500" />
                            <span className="text-sm font-medium text-gray-900 dark:text-white">Add Node</span>
                          </button>
                          <button
                            onClick={() => setShowRemoveNodeModal(true)}
                            className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                          >
                            <Server className="h-8 w-8 text-amber-500" />
                            <span className="text-sm font-medium text-gray-900 dark:text-white">Remove Node</span>
                          </button>
                        </>
                      )}
                      {isMySQL && isGalera && (
                        <button
                          onClick={() => setShowAddGaleraNodeModal(true)}
                          className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                        >
                          <ArrowUpDown className="h-8 w-8 text-blue-500" />
                          <span className="text-sm font-medium text-gray-900 dark:text-white">Add Galera Node</span>
                        </button>
                      )}
                      {isMySQL && !isGalera && !isCloudManaged && (
                        <button
                          onClick={() => setShowAddReplicaModal(true)}
                          className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                        >
                          <ArrowUpDown className="h-8 w-8 text-blue-500" />
                          <span className="text-sm font-medium text-gray-900 dark:text-white">Add Replica</span>
                        </button>
                      )}
                      {isPostgres && (
                        <button
                          onClick={() => {
                            setActiveManageSubTab('operations');
                            setTimeout(() => {
                              const failoverPanel = document.getElementById('failover-panel');
                              if (failoverPanel) {
                                failoverPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
                                setTimeout(() => {
                                  setTriggerFailoverPreview(true);
                                  setTimeout(() => setTriggerFailoverPreview(false), 100);
                                }, 300);
                              }
                            }, 100);
                          }}
                          className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                        >
                          <RotateCcw className="h-8 w-8 text-orange-500" />
                          <span className="text-sm font-medium text-gray-900 dark:text-white">Failover</span>
                        </button>
                      )}
                      {(isPostgres || isMySQL || isClickhouse) && (
                        <button
                          onClick={() => setShowUpgradeModal(true)}
                          className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                        >
                          <Zap className="h-8 w-8 text-purple-500" />
                          <span className="text-sm font-medium text-gray-900 dark:text-white">Upgrade</span>
                        </button>
                      )}
                      <button
                        onClick={() => {
                          setActiveManageSubTab('operations');
                          setTimeout(() => {
                            const maintenancePanel = document.getElementById('maintenance-panel');
                            if (maintenancePanel) {
                              maintenancePanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
                              setTimeout(() => {
                                setTriggerMaintenance(true);
                                setTimeout(() => setTriggerMaintenance(false), 100);
                              }, 300);
                            }
                          }, 100);
                        }}
                        className="flex flex-col items-center gap-2 rounded-lg border border-gray-200 p-4 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                      >
                        <Wrench className="h-8 w-8 text-green-500" />
                        <span className="text-sm font-medium text-gray-900 dark:text-white">Maintenance</span>
                      </button>
                    </div>
                  </div>
                  )}
                  {isMongoDB && (
                    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">MongoDB Operations</h3>
                      <p className="text-sm text-gray-500 dark:text-neutral-400 mb-5">
                        Run MongoDB operational actions directly from this page for recovery and observability updates.
                      </p>
                      <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
                        <button
                          onClick={handleMongoRestart}
                          disabled={mongoOpsLoading.restart}
                          className="flex items-center justify-center gap-2 rounded-lg border border-gray-200 px-4 py-3 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-60 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
                        >
                          {mongoOpsLoading.restart ? <Loader2 className="h-4 w-4 animate-spin" /> : <RotateCcw className="h-4 w-4" />}
                          Rolling Restart
                        </button>
                        <button
                          onClick={handleMongoRestartPrimaryNode}
                          disabled={mongoOpsLoading.restartPrimary}
                          className="flex items-center justify-center gap-2 rounded-lg border border-gray-200 px-4 py-3 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-60 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
                        >
                          {mongoOpsLoading.restartPrimary ? <Loader2 className="h-4 w-4 animate-spin" /> : <Server className="h-4 w-4" />}
                          Restart Primary Node
                        </button>
                        <button
                          onClick={handleMongoCheckRsStatus}
                          disabled={mongoOpsLoading.rsStatus}
                          className="flex items-center justify-center gap-2 rounded-lg border border-gray-200 px-4 py-3 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-60 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
                        >
                          {mongoOpsLoading.rsStatus ? <Loader2 className="h-4 w-4 animate-spin" /> : <Activity className="h-4 w-4" />}
                          Check Replica Set Status
                        </button>
                      </div>
                      <div className="mt-4 rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-neutral-700 dark:bg-neutral-800/40">
                        <div className="flex flex-wrap items-center gap-2 text-sm">
                          <span className="font-medium text-gray-700 dark:text-neutral-300">Operation status:</span>
                          {mongoOpFeedback.status === 'running' && (
                            <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2.5 py-1 text-xs font-semibold text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                              Running
                            </span>
                          )}
                          {mongoOpFeedback.status === 'success' && (
                            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
                              <CheckCircle2 className="h-3.5 w-3.5" />
                              Success
                            </span>
                          )}
                          {mongoOpFeedback.status === 'error' && (
                            <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2.5 py-1 text-xs font-semibold text-red-700 dark:bg-red-900/30 dark:text-red-300">
                              <XCircle className="h-3.5 w-3.5" />
                              Failed
                            </span>
                          )}
                          {mongoOpFeedback.status === 'idle' && (
                            <span className="inline-flex items-center rounded-full bg-gray-200 px-2.5 py-1 text-xs font-semibold text-gray-700 dark:bg-neutral-700 dark:text-neutral-200">
                              Not started
                            </span>
                          )}
                        </div>
                        {mongoOpFeedback.action && (
                          <p className="mt-2 text-xs text-gray-700 dark:text-neutral-300">
                            <span className="font-semibold">{mongoOpFeedback.action}:</span> {mongoOpFeedback.detail}
                          </p>
                        )}
                        {mongoOpFeedback.jobId && (
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
                            Job ID: <span className="font-mono">{mongoOpFeedback.jobId}</span>
                          </p>
                        )}
                        {mongoOpFeedback.ts && (
                          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-500">
                            Last update: {new Date(mongoOpFeedback.ts).toLocaleTimeString()}
                          </p>
                        )}
                        <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
                          For long-running actions, check the <strong>Tasks</strong> tab to see full job progress and logs.
                        </p>
                      </div>
                    </div>
                  )}
                  {isMongoDB && <MongoDBOperationsPanel clusterId={id} />}
                  {isPostgres && !isCloudManaged && isPgPatroni && (
                    <div id="patroni-replication-dashboard" className="space-y-6">
                      <PatroniReplicationDashboard clusterId={id} />
                    </div>
                  )}
                  {isPostgres && !isCloudManaged && isPgPatroni && (
                    <div id="failover-panel">
                      <FailoverManagementPanel 
                        clusterId={id} 
                        cluster={cluster} 
                        triggerPreview={triggerFailoverPreview}
                        setTriggerPreview={setTriggerFailoverPreview}
                      />
                    </div>
                  )}
                  {isPostgres && !isCloudManaged && isPgStandalone && (
                    <div id="standalone-ops-note" className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                      <div className="flex items-start gap-3">
                        <Database className="h-5 w-5 text-emerald-600 mt-0.5 flex-shrink-0" />
                        <div>
                          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">PostgreSQL Standalone</h3>
                          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                            This cluster runs systemd PostgreSQL only (no Patroni / etcd). Use Nodes for start/stop/restart,
                            and Monitoring for postgres_exporter health. Failover and Patroni replication do not apply.
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                  {isMySQL && isGalera && (
                    <div id="failover-panel" className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                      <div className="flex items-start gap-3">
                        <RotateCcw className="h-5 w-5 text-amber-500 mt-0.5 flex-shrink-0" />
                        <div>
                          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Galera / MariaDB / Percona</h3>
                          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                            Galera is multi-primary — classic replica promotion does not apply. Use node stop/start, bootstrap a donor after outage, or restore via XtraBackup with <code>galera_bootstrap</code>. Check <strong>Nodes</strong> and <strong>Replication</strong> for status.
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                  {isMySQL && !isGalera && !isCloudManaged && (
                    <div id="failover-panel">
                      <FailoverManagementPanel
                        clusterId={id}
                        cluster={cluster}
                        triggerPreview={triggerFailoverPreview}
                        setTriggerPreview={setTriggerFailoverPreview}
                      />
                    </div>
                  )}
                  {isClickhouse && (
                    <div id="failover-panel" className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                      <div className="flex items-start gap-3">
                        <Server className="h-5 w-5 text-cyan-500 mt-0.5 flex-shrink-0" />
                        <div>
                          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">ClickHouse Cluster</h3>
                          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                            ClickHouse runs as a distributed cluster. Scale by adding or removing nodes at the infrastructure level. Use the <strong>Nodes</strong> tab for status. For maintenance (e.g. OPTIMIZE TABLE), use the <strong>Query</strong> tab or clickhouse-client.
                          </p>
                        </div>
                      </div>
                    </div>
                  )}
                  <div id="maintenance-panel">
                    {(isPostgres || isMySQL) ? (
                      <MaintenanceOperationsPanel
                        clusterId={id}
                        defaultDatabase={isMySQL ? 'mysql' : 'postgres'}
                        triggerView={triggerMaintenance}
                        setTriggerView={setTriggerMaintenance}
                      />
                    ) : null}
                  </div>
                    </>
                  )}
                </div>
              )}

              {/* Database & Users Sub-tab */}
              {activeManageSubTab === 'database-users' && (
                <div className="space-y-6">
                  {isMongoDB ? (
                    <MongoDBDatabaseUsersPanel clusterId={id} />
                  ) : isRedis ? (
                    <>
                      <div id="redis-key-management-panel">
                        <RedisKeyManagementPanel clusterId={id} />
                      </div>
                      <div id="redis-command-panel">
                        <RedisCommandPanel clusterId={id} />
                      </div>
                      <div id="redis-security-panel">
                        <RedisSecurityPanel clusterId={id} />
                      </div>
                    </>
                  ) : isClickhouse ? (
                    <ClickHouseDatabaseUsersPanel
                      clusterId={id}
                      nodes={nodesData?.list || []}
                    />
                  ) : (
                    <>
                      <div id="database-management-panel">
                        <DatabaseManagementPanel clusterId={id} engine={cluster?.engine} />
                      </div>
                      {isPostgres && (
                        <div id="table-bloat-analysis-panel">
                          <TableBloatAnalysisPanel clusterId={id} />
                        </div>
                      )}
                      {(isPostgres || isMySQL) && (
                        <div id="index-management-panel">
                          <IndexManagementPanel clusterId={id} />
                        </div>
                      )}
                      <div id="user-security-panel">
                        <UserSecurityManagementPanel clusterId={id} />
                      </div>
                    </>
                  )}
                </div>
              )}

              {/* Tuning Sub-tab - parameter recommendations and query insights */}
              {activeManageSubTab === 'tuning' && (
                <div className="space-y-6">
                  {isMongoDB ? (
                    <MongoDBTuningPanel
                      clusterId={id}
                      endpoints={cluster?.endpoints as Record<string, unknown>}
                      nodes={nodesData?.list || []}
                    />
                  ) : isClickhouse ? (
                    <ClickHouseTuningPanel
                      clusterId={id}
                      onOpenQueryTab={() => setActiveTab('query')}
                    />
                  ) : isRedis ? (
                    <>
                      <div id="redis-memory-management-panel">
                        <RedisMemoryManagementPanel clusterId={id} />
                      </div>
                      <div id="redis-metrics-panel">
                        <RedisMetricsPanel 
                          clusterId={id} 
                          nodes={nodesData?.list || []} 
                        />
                      </div>
                    </>
                  ) : (
                    <>
                      {/* Info banner linking to Query Monitor */}
                      <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                        <div className="flex items-start gap-3">
                          <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                          <div className="flex-1">
                            <p className="text-sm text-blue-800 dark:text-blue-300">
                              <strong>Tip:</strong> For real-time query monitoring (active connections, top queries, query outliers), 
                              use the <button onClick={() => setActiveTab('query-monitor')} className="font-semibold underline hover:text-blue-600 dark:hover:text-blue-400">Query Monitor</button> tab.
                              Index and table maintenance are under Database &amp; Users.
                            </p>
                          </div>
                        </div>
                      </div>
                      {/* PostgreSQL-specific tuning panels */}
                      {isPostgres && (
                        <>
                          {isCloudManaged && (
                            <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm text-blue-800 dark:border-blue-800 dark:bg-blue-900/20 dark:text-blue-300">
                              Apply asks for confirmation, then writes the value to the Aurora parameter group and attaches that group. ALTER SYSTEM is not used. A static parameter waits for the next reboot.
                            </div>
                          )}
                          <div id="smart-parameter-tuning-panel">
                            <SmartTuningPanel clusterId={id} readOnly={isCloudManaged} />
                          </div>
                          <div id="query-performance-insights-panel">
                            <QueryPerformanceInsightsPanel clusterId={id} />
                          </div>
                          <div id="performance-tuning-panel">
                            <PerformanceTuningPanel clusterId={id} />
                          </div>
                        </>
                      )}
                      {/* MySQL: SHOW VARIABLES / status-based Smart Tuning + query insights */}
                      {isMySQL && (
                        <>
                          <div id="performance-tuning-panel">
                            <PerformanceTuningPanel clusterId={id} engine="mysql" />
                          </div>
                          <div id="query-performance-insights-panel">
                            <QueryPerformanceInsightsPanel clusterId={id} />
                          </div>
                        </>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Connections Sub-tab - Connection pooling (PgBouncer), HAProxy, Lock management */}
              {activeManageSubTab === 'connections' && (
                <div className="space-y-6">
                  {isMongoDB ? (
                    <MongoDBOverviewPanel
                      clusterId={id}
                      endpoints={cluster?.endpoints as Record<string, unknown>}
                      nodes={nodesData?.list || []}
                      engine={cluster?.engine}
                    />
                  ) : isRedis ? (
                    <>
                      <div id="redis-connection-management-panel">
                        <RedisConnectionManagementPanel clusterId={id} />
                      </div>
                      <div id="redis-metrics-panel">
                        <RedisMetricsPanel 
                          clusterId={id} 
                          nodes={nodesData?.list || []} 
                        />
                      </div>
                    </>
                  ) : isClickhouse ? (
                    <ClickHouseConnectionsPanel
                      clusterId={id}
                      nodes={nodesData?.list || []}
                      onOpenNodesTab={() => setActiveTab('nodes')}
                    />
                  ) : (
                    <>
                      {/* HAProxy config — when LB is present (Galera / MySQL / Postgres) */}
                      {!isCloudManaged && (isPostgres || isMySQL) && (hasLoadBalancerInEndpoints || loadBalancerServices.length > 0) && (
                        <div id="haproxy-config-management-panel">
                          <HAProxyConfigManagementPanel clusterId={id} />
                        </div>
                      )}
                      {/* PostgreSQL-specific connection management */}
                      {isPostgres && (
                        <>
                          {isCloudManaged ? (
                            <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm text-blue-800 dark:border-blue-800 dark:bg-blue-900/20 dark:text-blue-300">
                              Aurora has no PgBouncer on the instance. Active sessions and locks below use the database connection.
                            </div>
                          ) : (
                            <>
                              <div id="pgbouncer-management-panel">
                                <PgBouncerManagementPanel clusterId={id} />
                              </div>
                              <div id="pgbouncer-analytics-panel">
                                <PgBouncerAnalyticsPanel clusterId={id} />
                              </div>
                            </>
                          )}
                          <div id="lock-management-panel">
                            <LockManagementPanel clusterId={id} />
                          </div>
                        </>
                      )}
                      {/* MySQL connection info when no HAProxy yet */}
                      {isMySQL && !(hasLoadBalancerInEndpoints || loadBalancerServices.length > 0) && (
                        <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                          <div className="text-center py-8">
                            <Layers className="h-12 w-12 text-gray-400 mx-auto mb-4" />
                            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MySQL Connection Management</h3>
                            <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400 max-w-md mx-auto">
                              Add a load balancer (HAProxy) from the Nodes tab to manage TCP balancing here.
                              Connection pooling is typically handled via ProxySQL or application-level pooling.
                            </p>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Replication Sub-tab - Replication slots, Spock (master-master), MySQL replication */}
              {activeManageSubTab === 'replication' && (
                <div className="space-y-6">
                  {isMongoDB ? (
                    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                      <div className="text-center py-8">
                        <ArrowUpDown className="h-12 w-12 text-gray-400 mx-auto mb-4" />
                        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MongoDB Replica Set</h3>
                        <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400 max-w-md mx-auto">
                          Replica set replication and primary election are automatic. Use the connection string in <strong>Manage → Overview</strong> to connect; the driver will discover the current primary and secondaries.
                        </p>
                      </div>
                    </div>
                  ) : isRedis ? (
                    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                      <div className="text-center py-8">
                        <ArrowUpDown className="h-12 w-12 text-gray-400 mx-auto mb-4" />
                        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Redis Replication</h3>
                        <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400 max-w-md mx-auto">
                          Redis replication is managed automatically by Redis Sentinel or Cluster mode.
                          Check the Nodes tab for replication status.
                        </p>
                      </div>
                    </div>
                  ) : isClickhouse ? (
                    <ClickHouseReplicationPanel
                      clusterId={id}
                      onOpenNodesTab={() => setActiveTab('nodes')}
                      onOpenQueryTab={() => setActiveTab('query')}
                    />
                  ) : (
                    <>
                      {/* Spock Management - Only for PostgreSQL master-master (pgedge) clusters */}
                      {isPostgres && cluster?.topology?.toLowerCase() === 'master-master' && (
                        <div id="spock-management-panel">
                          <SpockManagementPanel clusterId={id} />
                        </div>
                      )}
                      {/* Info when Postgres but not master-master: Spock only for master-master */}
                      {isPostgres && cluster?.topology?.toLowerCase() !== 'master-master' && (
                        <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                          <p className="text-sm text-blue-800 dark:text-blue-300">
                            <strong>Spock (multi-master) management</strong> is available only for <strong>PostgreSQL master-master</strong> (pgEdge). This cluster uses <strong>{cluster?.topology || 'primary-replica'}</strong>. Use Replication Slots below for replication.
                          </p>
                        </div>
                      )}
                      {/* PostgreSQL-specific replication features */}
                      {isPostgres && (
                        <div id="replication-slots-panel">
                          <ReplicationSlotManagementPanel clusterId={id} />
                        </div>
                      )}
                      {/* MySQL Replication Monitoring */}
                      {isMySQL && (
                        <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                          <MySQLReplicationStatusContent clusterId={id} />
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              {/* Security Sub-tab - SSL/TLS, pg_hba, Security audit, Partition management */}
              {activeManageSubTab === 'security' && (
                <div className="space-y-6">
                  {isMongoDB ? (
                    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                      <div className="text-center py-8">
                        <Shield className="h-12 w-12 text-gray-400 mx-auto mb-4" />
                        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MongoDB Security</h3>
                        <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400 max-w-md mx-auto">
                          Enable authentication and TLS in mongod.conf on each node. Use the <strong>Overview</strong> tab for connection details. For keyFile-based replica set auth, configure security on all members.
                        </p>
                      </div>
                    </div>
                  ) : isRedis ? (
                    <>
                      <div id="redis-security-panel">
                        <RedisSecurityPanel clusterId={id} />
                      </div>
                      <div id="redis-config-management-panel">
                        <RedisConfigManagementPanel clusterId={id} />
                      </div>
                      <div id="ssl-management-panel">
                        <SSLManagementPanel clusterId={id} clusterName={cluster?.name} clusterEngine={cluster?.engine} />
                      </div>
                    </>
                  ) : isClickhouse ? (
                    <>
                      <div id="ssl-management-panel">
                        <SSLManagementPanel clusterId={id} clusterName={cluster?.name} clusterEngine={cluster?.engine} />
                      </div>
                      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
                        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-2">ClickHouse Security</h3>
                        <p className="text-sm text-gray-500 dark:text-neutral-400">
                          Configure users and TLS in server config (users.xml, config.xml) or via SQL. Use the <strong>Query</strong> tab to manage users and grants (e.g. CREATE USER, GRANT).
                        </p>
                      </div>
                    </>
                  ) : (
                    <>
                      {isCloudManaged ? (
                        <CloudSecurityPanel clusterId={id} />
                      ) : (
                        <>
                          <div id="ssl-management-panel">
                            <SSLManagementPanel clusterId={id} clusterName={cluster?.name} clusterEngine={cluster?.engine} />
                          </div>
                          {isPostgres && (
                            <div id="pg-hba-management-panel">
                              <PgHbaManagementPanel clusterId={id} />
                            </div>
                          )}
                        </>
                      )}

                      {/* MySQL-specific: User and Privilege Management */}
                      {isMySQL && (
                        <div id="mysql-user-security-panel">
                          <UserSecurityManagementPanel clusterId={id} />
                        </div>
                      )}

                      {/* Security Audit - Available for both PostgreSQL and MySQL */}
                      <div id="security-audit-panel">
                        <SecurityAuditPanel clusterId={id} />
                      </div>
                    </>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {/* SETTINGS TAB */}
        {activeTab === 'settings' && (
          <div className="space-y-6">
            <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-6">Cluster Settings</h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="space-y-4">
                  <h4 className="font-medium text-gray-900 dark:text-white">General</h4>
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-gray-600 dark:text-neutral-400">Cluster Name</span>
                      <span className="text-sm font-medium text-gray-900 dark:text-white">{cluster?.name}</span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-gray-600 dark:text-neutral-400">Engine</span>
                      <span className="text-sm font-medium text-gray-900 dark:text-white">{cluster?.engine} {cluster?.version}</span>
                    </div>
                    <div className="flex items-center justify-between">
                      <span className="text-sm text-gray-600 dark:text-neutral-400">Topology</span>
                      <span className="text-sm font-medium text-gray-900 dark:text-white uppercase">{cluster?.topology}</span>
                    </div>
                  </div>
                </div>
                <div className="space-y-4">
                  <h4 className="font-medium text-gray-900 dark:text-white">Configuration</h4>
                  <div className="space-y-3">
                    <button
                      onClick={() => {
                        const sslPanel = document.getElementById('ssl-panel');
                        if (sslPanel) {
                          sslPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
                        }
                      }}
                      className="w-full flex items-center justify-between rounded-lg border p-3 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                    >
                      <span className="text-sm text-gray-600 dark:text-neutral-400">SSL Certificates</span>
                      <ArrowRight className="h-4 w-4 text-gray-400" />
                    </button>
                    {/* Redis Config Management */}
                    {isRedis && (
                      <button
                        onClick={() => {
                          const configPanel = document.getElementById('redis-config-panel');
                          if (configPanel) {
                            configPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
                          }
                        }}
                        className="w-full flex items-center justify-between rounded-lg border p-3 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                      >
                        <span className="text-sm text-gray-600 dark:text-neutral-400">Redis Configuration</span>
                        <ArrowRight className="h-4 w-4 text-gray-400" />
                      </button>
                    )}
                    {/* Extensions - Only for PostgreSQL */}
                    {isPostgres && (
                      <button
                        onClick={() => {
                          const extensionPanel = document.getElementById('extension-panel');
                          if (extensionPanel) {
                            extensionPanel.scrollIntoView({ behavior: 'smooth', block: 'start' });
                          }
                        }}
                        className="w-full flex items-center justify-between rounded-lg border p-3 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                      >
                        <span className="text-sm text-gray-600 dark:text-neutral-400">Extensions</span>
                        <ArrowRight className="h-4 w-4 text-gray-400" />
                      </button>
                    )}
                    {/* MySQL Plugins/Modules info */}
                    {isMySQL && (
                      <button
                        onClick={() => {
                          const panel = document.getElementById('mysql-plugins-panel');
                          if (panel) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
                        }}
                        className="w-full flex items-center justify-between rounded-lg border p-3 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 transition-colors"
                      >
                        <span className="text-sm text-gray-600 dark:text-neutral-400">Plugins & Modules</span>
                        <ArrowRight className="h-4 w-4 text-gray-400" />
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>
            <div id="ssl-panel">
              <SSLManagementPanel clusterId={id} clusterEngine={cluster?.engine} />
            </div>
            {/* Redis Config Management */}
            {isRedis && (
              <div id="redis-config-panel">
                <RedisConfigManagementPanel clusterId={id} />
              </div>
            )}
            {/* Extensions - Only for PostgreSQL */}
            {isPostgres && (
              <div id="extension-panel">
                <ExtensionManagementPanel clusterId={id} />
              </div>
            )}
            {isMySQL && <MySQLPluginsPanel clusterId={id} />}
          </div>
        )}

      {/* Backup Wizard Modal */}
      {showBackupWizard && backupForm && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-4xl max-h-[90vh] overflow-y-auto rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                {backupWizardMode === 'on_demand' ? 'Create Backup' : 'Schedule Backup'}
              </h3>
              <button 
                onClick={resetBackupWizard}
                className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Backup Method
                </label>
                <select
                  value={backupForm.method || ''}
                  onChange={(e) => applyBackupFormChange('method', e.target.value)}
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                >
                  {(() => {
                    const engineLower = (cluster?.engine || '').toLowerCase();
                    const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
                    const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
                    const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
                    
                    const isMongo = engineLower.includes('mongodb');
                    const isClickhouse = engineLower === 'clickhouse';
                    if (isMySQL) {
                      return (
                        <>
                          <option value="mysqldump">mysqldump</option>
                          <option value="xtrabackup">Percona XtraBackup</option>
                        </>
                      );
                    } else if (isPostgres) {
                      return (
                        <>
                          <option value="pg_basebackup">pg_basebackup</option>
                          <option value="pgbackrest">pgBackRest</option>
                          <option value="pgdumpall">pg_dumpall</option>
                        </>
                      );
                    } else if (isRedis) {
                      return (
                        <>
                          <option value="redis-rdb">Redis RDB</option>
                          <option value="redis-aof">Redis AOF</option>
                        </>
                      );
                    } else if (isMongo) {
                      return (
                        <>
                          <option value="mongodump">mongodump</option>
                        </>
                      );
                    } else if (isClickhouse) {
                      return (
                        <>
                          <option value="clickhouse-native">ClickHouse Native</option>
                        </>
                      );
                    } else {
                      return (
                        <>
                          <option value="pg_basebackup">pg_basebackup</option>
                          <option value="pgbackrest">pgBackRest</option>
                          <option value="pgdumpall">pg_dumpall</option>
                          <option value="mysqldump">mysqldump</option>
                        </>
                      );
                    }
                  })()}
                </select>
                {(() => {
                  const engineLower = (cluster?.engine || '').toLowerCase();
                  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
                  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
                  const isClickhouse = engineLower === 'clickhouse';
                  
                  if (isMySQL) {
                    const selectedMethod = backupForm?.method?.toLowerCase() || '';
                    if (selectedMethod === 'xtrabackup' || selectedMethod === 'percona-xtrabackup') {
                      return (
                        <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                          Percona XtraBackup - Physical backup tool for MySQL. Supports hot backups with minimal downtime. Recommended for large databases.
                        </p>
                      );
                    } else {
                      return (
                        <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                          MySQL logical backup using mysqldump. Supports all databases or specific databases.
                        </p>
                      );
                    }
                  } else if (isPostgres) {
                    return (
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        PostgreSQL backup methods: pg_basebackup (physical), pgBackRest (incremental), or pg_dumpall (logical).
                      </p>
                    );
                  } else if (isClickhouse) {
                    return (
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        ClickHouse native backup. Full backup of data and metadata via native protocol.
                      </p>
                    );
                  }
                  return null;
                })()}
              </div>

              {backupWizardMode === 'schedule' && (
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Cron Schedule <span className="text-red-500">*</span>
                  </label>
                  <input
                    type="text"
                    value={backupScheduleForm?.schedule_cron || ''}
                    onChange={(e) => {
                      if (backupScheduleForm) {
                        setBackupScheduleForm({ ...backupScheduleForm, schedule_cron: e.target.value });
                      }
                    }}
                    placeholder="0 2 * * * (Daily at 2 AM)"
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                  <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                    Cron expression (e.g., "0 2 * * *" for daily at 2 AM)
                  </p>
                </div>
              )}

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Storage Location
                </label>
                <select
                  value={backupForm.storage?.location || 'controller'}
                  onChange={(e) => applyBackupFormChange('storage', {
                    ...backupForm.storage,
                    location: e.target.value as BackupLocation
                  })}
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                >
                  <option value="controller">Controller</option>
                  <option value="node">Node</option>
                  <option value="s3">S3</option>
                  <option value="gcs">GCS</option>
                </select>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Storage Directory
                </label>
                <input
                  type="text"
                  value={backupForm.storage?.directory || ''}
                  onChange={(e) => applyBackupFormChange('storage', {
                    ...backupForm.storage,
                    directory: e.target.value
                  })}
                  placeholder="/home/ubuntu/backups"
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                  Directory on controller node where backup files will be stored.
                </p>
              </div>

              {backupForm.storage?.location === 'node' && (
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Node Directory
                  </label>
                  <input
                    type="text"
                    value={backupForm.storage?.node_directory || ''}
                    onChange={(e) => applyBackupFormChange('storage', {
                      ...backupForm.storage,
                      node_directory: e.target.value
                    })}
                    placeholder={(() => {
                      const engineLower = (cluster?.engine || '').toLowerCase();
                      const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
                      const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
                      const isMongo = engineLower.includes('mongodb');
                      const isClickhouse = engineLower === 'clickhouse';
                      if (isMySQL) return '/var/lib/mysql/backups';
                      if (isPostgres) return '/var/lib/postgresql/backups';
                      if (isMongo) return '/var/lib/mongodb/backups';
                      if (isClickhouse) return '/var/lib/clickhouse/backups';
                      return '/var/lib/backups';
                    })()}
                    className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                  />
                  <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                    Directory on database node where backup files will be stored.
                  </p>
                </div>
              )}

              {(() => {
                const engineLower = (cluster?.engine || '').toLowerCase();
                const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
                const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
                const isRedis = engineLower.startsWith('redis') || engineLower === 'valkey';
                const isClickhouse = engineLower === 'clickhouse';
                
                if (!isRedis && (isMySQL || isPostgres || isClickhouse)) {
                  return (
                    <div>
                      <label className="flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                        <input
                          type="checkbox"
                          checked={backupForm.include_all_databases || false}
                          onChange={(e) => applyBackupFormChange('include_all_databases', e.target.checked)}
                          className="rounded border-gray-300"
                        />
                        Include All Databases
                      </label>
                      <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                        {isMySQL 
                          ? 'Backup all MySQL databases. Uncheck to select specific databases.'
                          : isClickhouse
                            ? 'Backup all ClickHouse databases. Uncheck to select specific databases.'
                            : 'Backup all PostgreSQL databases. Uncheck to select specific databases.'}
                      </p>
                    </div>
                  );
                }
                return null;
              })()}

              <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={resetBackupWizard}
                  className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    if (backupWizardMode === 'on_demand') {
                      handleSubmitBackup();
                    } else {
                      handleSubmitBackupPlan();
                    }
                  }}
                  disabled={isCreatingBackup || isCreatingBackupPlan}
                  className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
                >
                  {(isCreatingBackup || isCreatingBackupPlan) && <Loader2 className="h-4 w-4 animate-spin" />}
                  {backupWizardMode === 'on_demand' ? 'Create Backup' : 'Schedule Backup'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
      </div>
    </main>
  );
}
