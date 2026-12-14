"use client";

import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  AlertTriangle, RefreshCw, Loader2, Activity, Shield, 
  TrendingUp, TrendingDown, Minus, Zap, Database, Server,
  Clock, CheckCircle2, XCircle, AlertCircle, ChevronDown,
  ChevronUp, Sparkles, Target, Lightbulb, Play, Copy,
  Heart, Cpu, HardDrive, Network, Users, Timer
} from 'lucide-react';
import { toast } from 'react-toastify';
import { isPgStandalone as clusterIsPgStandalone } from '@/lib/topology';

interface AnomalyDetectionPanelProps {
  clusterId: string;
  clusterEngine?: string;
  clusterTopology?: string;
  /** Cluster labels (e.g. ha_mode=standalone, ansible_role=postgresql_standalone) */
  clusterLabels?: Record<string, string> | null;
}

interface Anomaly {
  id: string;
  type: string;
  severity: 'critical' | 'warning' | 'info';
  metric_name: string;
  current_value: number;
  threshold: number;
  baseline_value: number;
  deviation_percent: number;
  node: string | null;
  database: string | null;
  detected_at: string;
  description: string;
  impact: string;
  trend: string;
}

interface RootCause {
  cause: string;
  confidence: number;
  evidence: string[];
  related_metrics: string[];
}

interface Recommendation {
  action: string;
  priority: string;
  command: string | null;
  impact: string;
  risk_level: string;
}

interface AnomalyReport {
  cluster_id: string;
  cluster_name: string;
  engine: string;
  analyzed_at: string;
  analysis_period_hours: number;
  total_anomalies: number;
  critical_count: number;
  warning_count: number;
  anomalies: Anomaly[];
  root_causes: RootCause[];
  recommendations: Recommendation[];
  health_score: number;
  ai_summary: string;
  metrics_analyzed: number;
}

interface HealthScore {
  cluster_id: string;
  cluster_name: string;
  health_score: number;
  status: string;
  components: Record<string, number>;
  components_has_data?: Record<string, boolean>;  // true when Prometheus returned data for that component (cpu/memory/disk)
  down_nodes?: string[];
  node_count?: number;  // CPU/Memory/Disk are average across this many nodes
  cluster_status?: string;  // failed | provisioning | pending | deleting
  message?: string;
  host_metrics?: string;
  cloud_managed?: boolean;
  cloud_provider?: string;
  fix_hints?: string[];  // when health_score is 0 (MySQL/Galera), backend returns actionable steps
  prometheus_reachable?: boolean;  // when health_score is 0, backend reports if it could reach Prometheus
  prometheus_url?: string;
  checked_at: string;
}

interface RealtimeAlerts {
  cluster_id: string;
  alerts: Array<{ 
    type: string; 
    description: string; 
    severity: string;
    node?: string;
    role?: string;
  }>;
  alert_count: number;
  has_critical?: boolean;  // NEW: Flag for critical alerts
  checked_at: string;
}

const anomalyTypeIcons: Record<string, any> = {
  node_down: XCircle,  // NEW: Node down
  node_unreachable: AlertTriangle,  // NEW: Node unreachable
  replication_broken: Network,  // NEW: Replication broken
  cpu_spike: Cpu,
  memory_leak: HardDrive,
  connection_surge: Users,
  disk_pressure: HardDrive,
  replication_lag: Network,
  slow_queries: Timer,
  lock_contention: AlertCircle,
  cache_miss: Database,
  io_bottleneck: HardDrive,
  network_latency: Network,
  oom_risk: AlertTriangle,
  deadlock: XCircle,
  buffer_pool: Database,
  query_rate_spike: Zap,
};

const trendIcons: Record<string, any> = {
  increasing: TrendingUp,
  decreasing: TrendingDown,
  stable: Minus,
  volatile: Activity,
};

export function AnomalyDetectionPanel({ clusterId, clusterEngine, clusterTopology, clusterLabels }: AnomalyDetectionPanelProps) {
  const isPgStandalone = clusterIsPgStandalone({
    engine: clusterEngine,
    topology: clusterTopology,
    labels: clusterLabels || null,
  });
  const isPgMasterMaster = (clusterTopology || '').toLowerCase() === 'master-master';
  const [analysisHours, setAnalysisHours] = useState(24);
  const [showFullReport, setShowFullReport] = useState(false);
  const [expandedAnomalies, setExpandedAnomalies] = useState<Set<string>>(new Set());
  const [showRecommendations, setShowRecommendations] = useState(true);
  
  const queryClient = useQueryClient();
  const [syncPrometheusLoading, setSyncPrometheusLoading] = useState(false);

  // Fetch health score (lightweight, auto-refresh)
  const { data: healthScore, isLoading: healthLoading } = useQuery<HealthScore>({
    queryKey: ['anomaly-health-score', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/anomaly-detection/health-score`);
      if (!res.ok) throw new Error('Failed to fetch health score');
      return res.json();
    },
    refetchInterval: 60000, // Refresh every minute
  });

  // Fetch realtime alerts (lightweight, auto-refresh)
  const { data: realtimeAlerts, isLoading: realtimeLoading } = useQuery<RealtimeAlerts>({
    queryKey: ['anomaly-realtime', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/anomaly-detection/realtime`);
      if (!res.ok) throw new Error('Failed to fetch realtime alerts');
      return res.json();
    },
    refetchInterval: 30000, // Refresh every 30 seconds
  });

  // Fetch full analysis (on demand)
  const { data: report, isLoading: reportLoading, error: reportError, refetch: refetchReport } = useQuery<AnomalyReport>({
    queryKey: ['anomaly-report', clusterId, analysisHours],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/anomaly-detection/analyze?hours=${analysisHours}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || 'Failed to analyze');
      }
      return res.json();
    },
    enabled: showFullReport,
    staleTime: 300000, // 5 minutes
  });

  // Acknowledge anomaly mutation
  const acknowledgeMutation = useMutation({
    mutationFn: async ({ anomalyId, note }: { anomalyId: string; note?: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/anomaly-detection/acknowledge/${anomalyId}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ note }),
      });
      if (!res.ok) throw new Error('Failed to acknowledge');
      return res.json();
    },
    onSuccess: () => {
      toast.success('Anomaly acknowledged');
    },
  });

  const toggleAnomalyExpand = (id: string) => {
    const newExpanded = new Set(expandedAnomalies);
    if (newExpanded.has(id)) {
      newExpanded.delete(id);
    } else {
      newExpanded.add(id);
    }
    setExpandedAnomalies(newExpanded);
  };

  const getHealthColor = (score: number) => {
    if (score >= 80) return 'text-green-600';
    if (score >= 60) return 'text-yellow-600';
    return 'text-red-600';
  };

  const getHealthBgColor = (score: number) => {
    if (score >= 80) return 'bg-green-500';
    if (score >= 60) return 'bg-yellow-500';
    return 'bg-red-500';
  };

  const getSeverityColor = (severity: string) => {
    switch (severity) {
      case 'critical': return 'bg-red-100 text-red-800 border-red-200 dark:bg-red-900/30 dark:text-red-300 dark:border-red-800';
      case 'warning': return 'bg-yellow-100 text-yellow-800 border-yellow-200 dark:bg-yellow-900/30 dark:text-yellow-300 dark:border-yellow-800';
      default: return 'bg-blue-100 text-blue-800 border-blue-200 dark:bg-blue-900/30 dark:text-blue-300 dark:border-blue-800';
    }
  };

  const getPriorityColor = (priority: string) => {
    switch (priority) {
      case 'immediate': return 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200';
      case 'soon': return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200';
      default: return 'bg-gray-100 text-gray-800 dark:bg-neutral-700 dark:text-gray-200';
    }
  };

  const getRiskColor = (risk: string) => {
    switch (risk) {
      case 'safe': return 'text-green-600';
      case 'moderate': return 'text-yellow-600';
      case 'careful': return 'text-red-600';
      default: return 'text-gray-600';
    }
  };

  const scoreDrift =
    report && healthScore
      ? Math.abs((report.health_score ?? 0) - (healthScore.health_score ?? 0))
      : 0;

  return (
    <div className="space-y-4">
      {/* Header with Health Score */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-lg bg-purple-100 dark:bg-purple-900">
            <Shield className="h-5 w-5 text-purple-600 dark:text-purple-400" />
          </div>
          <div>
            <h3 className="font-semibold text-gray-900 dark:text-white">AI Anomaly Detection</h3>
            <p className="text-sm text-gray-500">Real-time monitoring and root cause analysis</p>
          </div>
        </div>

        {/* Health Score Badge */}
        {healthLoading ? (
          <div className="flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" />
            <span className="text-sm text-gray-500">Loading...</span>
          </div>
        ) : healthScore ? (
          <div className="flex items-center gap-3">
            <div className="text-right">
              <div className="text-xs text-gray-500">Health Score</div>
              <div className={`text-2xl font-bold ${getHealthColor(healthScore.health_score)}`}>
                {healthScore.health_score.toFixed(0)}
              </div>
              {healthScore.message && (
                <div className={`text-xs font-medium mt-0.5 ${
                  healthScore.cluster_status === 'failed' || healthScore.cluster_status === 'error'
                    ? 'text-red-600 dark:text-red-400'
                    : 'text-amber-600 dark:text-amber-400'
                }`}>
                  {healthScore.message}
                </div>
              )}
            </div>
            <div className="relative w-12 h-12">
              <svg className="w-12 h-12 transform -rotate-90">
                <circle
                  cx="24"
                  cy="24"
                  r="20"
                  stroke="currentColor"
                  strokeWidth="4"
                  fill="none"
                  className="text-gray-200 dark:text-neutral-700"
                />
                <circle
                  cx="24"
                  cy="24"
                  r="20"
                  stroke="currentColor"
                  strokeWidth="4"
                  fill="none"
                  strokeDasharray={`${healthScore.health_score * 1.256} 125.6`}
                  className={getHealthColor(healthScore.health_score)}
                />
              </svg>
              <Heart className={`absolute top-1/2 left-1/2 transform -translate-x-1/2 -translate-y-1/2 h-5 w-5 ${getHealthColor(healthScore.health_score)}`} />
            </div>
          </div>
        ) : null}
      </div>

      {/* Cluster status banner (real-time: failed / metrics_unavailable / provisioning) */}
      {healthScore?.cluster_status === 'metrics_unavailable' && (
        <div className="rounded-lg border-2 border-amber-500 bg-amber-50 p-4 dark:border-amber-600 dark:bg-amber-950/50">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-6 w-6 shrink-0 text-amber-600 dark:text-amber-400 mt-0.5" />
              <div>
                <span className="font-bold text-amber-900 dark:text-amber-100">Metrics unavailable</span>
                <p className="text-sm text-amber-800 dark:text-amber-200 mt-0.5">
                  {healthScore.message || 'Prometheus cannot scrape cluster nodes. Ensure node_exporter (9100) and the DB exporter are reachable from Prometheus. Allow ports in firewall, then sync targets.'}
                </p>
              </div>
            </div>
            <div className="flex shrink-0 flex-col gap-2 sm:flex-row">
              <button
                type="button"
                onClick={async () => {
                  setSyncPrometheusLoading(true);
                  try {
                    const res = await fetch(`/api/clusters/${clusterId}/sync-prometheus-targets`, { method: 'POST' });
                    const data = await res.json().catch(() => ({}));
                    if (res.ok) {
                      toast.success(data?.message || 'Prometheus targets synced. Metrics may take ~30s to appear.');
                      await queryClient.invalidateQueries({ queryKey: ['anomaly-health-score', clusterId] });
                      setTimeout(() => queryClient.invalidateQueries({ queryKey: ['anomaly-health-score', clusterId] }), 35000);
                    } else {
                      toast.error(data?.error || data?.detail || 'Sync failed');
                    }
                  } catch (e: any) {
                    toast.error(e?.message || 'Network error');
                  } finally {
                    setSyncPrometheusLoading(false);
                  }
                }}
                disabled={syncPrometheusLoading}
                className="flex items-center gap-2 px-3 py-2 rounded-md bg-amber-600 text-white text-sm font-medium hover:bg-amber-700 disabled:opacity-60 dark:bg-amber-500 dark:hover:bg-amber-600"
              >
                <RefreshCw className={`h-4 w-4 ${syncPrometheusLoading ? 'animate-spin' : ''}`} />
                {syncPrometheusLoading ? 'Syncing...' : 'Sync Prometheus Targets'}
              </button>
              <button
                type="button"
                onClick={async () => {
                  setSyncPrometheusLoading(true);
                  try {
                    const res = await fetch(`/api/clusters/${clusterId}/install-exporters`, { method: 'POST' });
                    const data = await res.json().catch(() => ({}));
                    if (res.ok) {
                      toast.success(data?.message || 'Exporters repaired. Metrics may take ~30s to appear.');
                      await queryClient.invalidateQueries({ queryKey: ['anomaly-health-score', clusterId] });
                      setTimeout(() => queryClient.invalidateQueries({ queryKey: ['anomaly-health-score', clusterId] }), 35000);
                    } else {
                      toast.error(data?.error || data?.detail || 'Repair exporters failed');
                    }
                  } catch (e: any) {
                    toast.error(e?.message || 'Network error');
                  } finally {
                    setSyncPrometheusLoading(false);
                  }
                }}
                disabled={syncPrometheusLoading}
                className="flex items-center gap-2 px-3 py-2 rounded-md border border-amber-600 text-amber-800 text-sm font-medium hover:bg-amber-100 disabled:opacity-60 dark:border-amber-500 dark:text-amber-200 dark:hover:bg-amber-950/40"
              >
                <RefreshCw className={`h-4 w-4 ${syncPrometheusLoading ? 'animate-spin' : ''}`} />
                Repair exporters
              </button>
            </div>
          </div>
        </div>
      )}
      {healthScore?.cluster_status && (healthScore.cluster_status === 'failed' || healthScore.cluster_status === 'error') && (
        <div className="rounded-lg border-2 border-red-500 bg-red-50 p-4 dark:border-red-600 dark:bg-red-950/50">
          <div className="flex items-center gap-3">
            <XCircle className="h-6 w-6 text-red-600 dark:text-red-400" />
            <div>
              <span className="font-bold text-red-900 dark:text-red-100">Cluster failed</span>
              <p className="text-sm text-red-800 dark:text-red-200 mt-0.5">
                {healthScore.message || 'Provisioning failed or cluster in error state. Health metrics are not available.'}
              </p>
            </div>
          </div>
        </div>
      )}
      {healthScore?.cluster_status === 'provisioning' && (
        <div className="rounded-lg border border-amber-400 bg-amber-50 p-3 dark:border-amber-600 dark:bg-amber-950/30">
          <div className="flex items-center gap-2">
            <Loader2 className="h-5 w-5 text-amber-600 dark:text-amber-400 animate-spin" />
            <span className="text-sm font-medium text-amber-800 dark:text-amber-200">
              {healthScore.message || 'Cluster is provisioning. Metrics will appear when nodes are ready.'}
            </span>
          </div>
        </div>
      )}

      {/* Down Nodes Critical Alert */}
      {healthScore?.down_nodes && healthScore.down_nodes.length > 0 && (
        <div className="rounded-lg border-2 border-red-500 bg-red-100 p-4 dark:border-red-600 dark:bg-red-950/50 animate-pulse">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-full bg-red-500">
              <XCircle className="h-6 w-6 text-white" />
            </div>
            <div>
              <span className="font-bold text-red-900 dark:text-red-100 text-lg">
                CRITICAL: {healthScore.down_nodes.length} Node{healthScore.down_nodes.length > 1 ? 's' : ''} DOWN
              </span>
              <div className="text-sm text-red-800 dark:text-red-200 mt-1">
                Database service or monitoring exporter is not responding on: <strong>{healthScore.down_nodes.join(', ')}</strong>
              </div>
            </div>
          </div>
          {!healthScore.cloud_managed && (
          <div className="mt-3 p-2 bg-red-200 dark:bg-red-900/50 rounded text-sm text-red-900 dark:text-red-100">
            <strong>Immediate Action Required:</strong>{' '}
            {(() => {
              const engine = clusterEngine?.toLowerCase() ?? '';
              const host = healthScore.down_nodes[0];
              if (engine.includes('clickhouse')) {
                return 'Check clickhouse-server and clickhouse_exporter.';
              }
              if (engine.includes('mongo')) {
                return 'Check mongod and mongodb_exporter.';
              }
              if (engine.includes('redis') || engine.includes('valkey')) {
                return `Check ${engine.includes('valkey') ? 'valkey' : 'redis'} and redis_exporter.`;
              }
              if (['mysql', 'mariadb', 'percona'].includes(engine)) {
                return 'Check MySQL and mysqld_exporter.';
              }
              if (isPgStandalone || isPgMasterMaster) {
                return 'Check that PostgreSQL (5432) and postgres_exporter (9187) are listening.';
              }
              return 'Check PostgreSQL and postgres_exporter.';
            })()}
            <code className="block mt-1 text-xs bg-red-300 dark:bg-red-800 p-1 rounded">
              {(() => {
                const engine = clusterEngine?.toLowerCase() ?? '';
                const host = healthScore.down_nodes[0];
                if (engine.includes('clickhouse')) {
                  return `ssh ${host} 'sudo systemctl status clickhouse-server clickhouse_exporter'`;
                }
                if (engine.includes('mongo')) {
                  return `ssh ${host} 'sudo systemctl status mongod mongodb_exporter'`;
                }
                if (engine.includes('valkey')) {
                  return `ssh ${host} 'sudo systemctl status valkey redis_exporter'`;
                }
                if (engine.includes('redis')) {
                  return `ssh ${host} 'sudo systemctl status redis redis_exporter'`;
                }
                if (['mysql', 'mariadb', 'percona'].includes(engine)) {
                  return `ssh ${host} 'sudo systemctl status mysql mariadb mysqld_exporter'`;
                }
                if (isPgStandalone) {
                  return `ssh ${host} 'sudo systemctl status postgresql@*-main postgres_exporter; ss -tlnp | grep -E "5432|9187"'`;
                }
                if (isPgMasterMaster) {
                  return `ssh ${host} 'ss -tlnp | grep -E "5432|9187"'`;
                }
                return `ssh ${host} 'sudo systemctl status patroni postgres_exporter'`;
              })()}
            </code>
          </div>
          )}
          {healthScore.health_score === 0 && healthScore.prometheus_reachable === false && (
            <div className="mt-3 p-3 bg-red-50 dark:bg-red-950/40 rounded border border-red-200 dark:border-red-800 text-sm">
              <strong className="text-red-800 dark:text-red-200">Prometheus unreachable</strong>
              <p className="mt-1 text-xs text-red-700 dark:text-red-300">
                Backend cannot reach Prometheus at <code className="bg-red-200 dark:bg-red-900 px-1 rounded">{healthScore.prometheus_url ?? 'PROMETHEUS_URL'}</code>.
                Set <code>PROMETHEUS_URL</code> in control-plane <code>.env</code> to a URL reachable from the backend (e.g. <code>http://127.0.0.1:9090</code> if Prometheus runs on the same host). Remove duplicate <code>PROMETHEUS_URL</code> lines.
              </p>
            </div>
          )}
          {healthScore.health_score === 0 && healthScore.fix_hints && healthScore.fix_hints.length > 0 && (
            <div className="mt-3 p-3 bg-amber-50 dark:bg-amber-950/40 rounded border border-amber-200 dark:border-amber-800 text-sm">
              <strong className="text-amber-800 dark:text-amber-200">Fix checklist (Health Score 0):</strong>
              <ul className="mt-2 list-decimal list-inside space-y-1 text-amber-900 dark:text-amber-100">
                {healthScore.fix_hints.map((hint, i) => (
                  <li key={i} className="text-xs">{hint}</li>
                ))}
              </ul>
              {healthScore.cluster_id && ['mysql', 'mariadb', 'percona'].includes(clusterEngine?.toLowerCase() ?? '') && (
                <p className="mt-2 text-xs text-amber-800 dark:text-amber-200 font-mono break-all">
                  This cluster ID: <code className="bg-amber-200 dark:bg-amber-900 px-1 rounded">{healthScore.cluster_id}</code>
                  {' '}— In Prometheus run: <code className="bg-amber-200 dark:bg-amber-900 px-1 rounded">{`mysql_up{cluster_id="${healthScore.cluster_id}"}`}</code>
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {/* Realtime Alerts Banner */}
      {realtimeAlerts && realtimeAlerts.alert_count > 0 && (
        <div className={`rounded-lg border p-3 ${
          realtimeAlerts.has_critical 
            ? 'border-red-300 bg-red-50 dark:border-red-800 dark:bg-red-950/30' 
            : 'border-yellow-200 bg-yellow-50 dark:border-yellow-900 dark:bg-yellow-950/30'
        }`}>
          <div className="flex items-center gap-2">
            <AlertTriangle className={`h-5 w-5 ${realtimeAlerts.has_critical ? 'text-red-600 animate-pulse' : 'text-yellow-600'}`} />
            <span className={`font-medium ${realtimeAlerts.has_critical ? 'text-red-800 dark:text-red-200' : 'text-yellow-800 dark:text-yellow-200'}`}>
              {realtimeAlerts.alert_count} Active Alert{realtimeAlerts.alert_count > 1 ? 's' : ''}
              {realtimeAlerts.has_critical && ' (Critical)'}
            </span>
          </div>
          <div className="mt-2 space-y-1">
            {realtimeAlerts.alerts.map((alert, idx) => (
              <div key={idx} className={`text-sm flex items-center gap-2 ${
                alert.severity === 'critical' ? 'text-red-700 dark:text-red-300 font-medium' : 'text-yellow-700 dark:text-yellow-300'
              }`}>
                <span className={`w-2 h-2 rounded-full ${alert.severity === 'critical' ? 'bg-red-500 animate-pulse' : 'bg-yellow-500'}`} />
                {alert.description}
                {alert.node && <span className="text-xs bg-gray-200 dark:bg-neutral-700 px-1 rounded">{alert.node}</span>}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Health grid. Node metrics are averages. N/A when the cluster is not ready. */}
      {healthScore && (
        <div className="space-y-0">
          {healthScore.node_count != null && healthScore.node_count > 0 && (
            <p className="text-xs text-gray-500 dark:text-gray-400 mb-1.5">
              Average of {healthScore.node_count} {healthScore.node_count === 1 ? "node" : "nodes"}
            </p>
          )}
          <div className="grid grid-cols-6 gap-2">
            {Object.entries(healthScore.components).map(([name, score]) => {
              const isAvailability = name === 'availability';
              const hasDownNodes = healthScore.down_nodes && healthScore.down_nodes.length > 0;
              const isCritical = isAvailability && hasDownNodes;
              const hasNodeData = healthScore.components_has_data?.[name];
              const isNodeMetric = ['cpu', 'memory', 'disk'].includes(name);
              const blockingStatus = ['failed', 'error', 'provisioning', 'pending', 'deleting', 'metrics_unavailable'].includes(healthScore.cluster_status || '');
              const noData = blockingStatus || (isNodeMetric ? hasNodeData === false : (score === 0 && name !== 'availability'));
              const displayValue = noData ? 'N/A' : score.toFixed(0);
              const showBar = !noData;
              return (
                <div 
                  key={name} 
                  className={`rounded-lg border p-3 ${
                    isCritical 
                      ? 'border-red-400 bg-red-50 dark:border-red-700 dark:bg-red-950/30' 
                      : 'border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800'
                  }`}
                >
                  <div className={`text-xs capitalize flex items-center gap-1 ${isCritical ? 'text-red-600 font-medium' : 'text-gray-500'}`}>
                    {isAvailability && <Server className="h-3 w-3" />}
                    {name}
                    {isCritical && <AlertTriangle className="h-3 w-3 animate-pulse" />}
                  </div>
                  <div className="flex items-center justify-between mt-1">
                    <span className={`text-lg font-bold ${
                      displayValue === 'N/A' ? 'text-gray-500 dark:text-gray-400' : isCritical ? 'text-red-600' : getHealthColor(score)
                    }`}>
                      {displayValue}
                    </span>
                    {showBar && (
                      <div className="w-8 h-1.5 rounded-full bg-gray-200 dark:bg-neutral-700">
                        <div 
                          className={`h-full rounded-full ${isCritical ? 'bg-red-500' : getHealthBgColor(score)}`}
                          style={{ width: `${score}%` }}
                        />
                      </div>
                    )}
                  </div>
                  {isCritical && (
                    <div className="text-xs text-red-600 mt-1">
                      {healthScore.down_nodes?.length} node(s) down
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Full Analysis Section */}
      <div className="rounded-lg border border-purple-200 bg-gradient-to-r from-purple-50 to-indigo-50 dark:border-purple-900 dark:from-purple-950/30 dark:to-indigo-950/30">
        <div 
          className="p-4 flex items-center justify-between cursor-pointer"
          onClick={() => setShowFullReport(!showFullReport)}
        >
          <div className="flex items-center gap-3">
            <Sparkles className="h-5 w-5 text-purple-600" />
            <div>
              <h4 className="font-semibold text-gray-900 dark:text-white">Full Anomaly Analysis</h4>
              <p className="text-sm text-gray-600 dark:text-gray-400">
                Deep analysis with AI-powered root cause detection
              </p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <select
              value={analysisHours}
              onChange={(e) => setAnalysisHours(Number(e.target.value))}
              onClick={(e) => e.stopPropagation()}
              className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
            >
              <option value={6}>Last 6 hours</option>
              <option value={12}>Last 12 hours</option>
              <option value={24}>Last 24 hours</option>
              <option value={48}>Last 48 hours</option>
              <option value={72}>Last 72 hours</option>
              <option value={168}>Last 7 days</option>
            </select>
            {showFullReport ? <ChevronUp className="h-5 w-5" /> : <ChevronDown className="h-5 w-5" />}
          </div>
        </div>

        {showFullReport && (
          <div className="border-t border-purple-200 dark:border-purple-900 p-4 space-y-4">
            {/* Analysis Controls */}
            <div className="flex items-center gap-3">
              <button
                onClick={() => refetchReport()}
                disabled={reportLoading}
                className="flex items-center gap-2 px-4 py-2 rounded-lg bg-purple-600 text-white hover:bg-purple-700 disabled:opacity-50"
              >
                {reportLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
                {reportLoading ? 'Analyzing...' : 'Run Analysis'}
              </button>
              {report && (
                <span className="text-sm text-gray-500">
                  Last analyzed: {new Date(report.analyzed_at).toLocaleString()} • {report.metrics_analyzed} metrics
                </span>
              )}
            </div>

            {reportError && (
              <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
                <p className="text-sm text-red-700 dark:text-red-300">
                  {reportError instanceof Error ? reportError.message : 'Analysis failed'}
                </p>
              </div>
            )}

            {reportLoading && (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-8 w-8 animate-spin text-purple-500" />
                <span className="ml-3 text-gray-600 dark:text-gray-400">Analyzing metrics and detecting anomalies...</span>
              </div>
            )}

            {report && !reportLoading && (
              <div className="space-y-4">
                {healthScore && scoreDrift >= 10 && (
                  <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950/30 dark:text-amber-200">
                    <strong>Score context:</strong> Full Analysis score ({report.health_score.toFixed(0)}) is based on anomaly detection in the selected time window,
                    while top Realtime Health score ({healthScore.health_score.toFixed(0)}) is based on current component health. Values can differ.
                  </div>
                )}
                {/* Summary Stats */}
                <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
                  <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                    <div className="text-xs text-gray-500">Total Anomalies</div>
                    <div className="text-2xl font-bold text-gray-900 dark:text-white">{report.total_anomalies}</div>
                  </div>
                  <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                    <div className="text-xs text-gray-500">Critical</div>
                    <div className="text-2xl font-bold text-red-600">{report.critical_count}</div>
                  </div>
                  <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                    <div className="text-xs text-gray-500">Warnings</div>
                    <div className="text-2xl font-bold text-yellow-600">{report.warning_count}</div>
                  </div>
                  <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                    <div className="text-xs text-gray-500">Health Score</div>
                    <div className={`text-2xl font-bold ${getHealthColor(report.health_score)}`}>{report.health_score.toFixed(0)}</div>
                    <div className="text-[11px] text-gray-500 mt-0.5">Analysis window</div>
                  </div>
                  {healthScore && (
                    <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                      <div className="text-xs text-gray-500">Realtime Score</div>
                      <div className={`text-2xl font-bold ${getHealthColor(healthScore.health_score)}`}>{healthScore.health_score.toFixed(0)}</div>
                      <div className="text-[11px] text-gray-500 mt-0.5">Current status</div>
                    </div>
                  )}
                </div>
                {healthScore && (
                  <div className="text-xs text-gray-500 dark:text-gray-400">
                    Tip: use <strong>Realtime Score</strong> for current condition, and <strong>Health Score (Analysis window)</strong> for anomaly trend in selected period.
                  </div>
                )}

                {/* AI Summary */}
                <div className="rounded-lg bg-white p-4 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                  <h5 className="font-medium text-gray-900 dark:text-white mb-3 flex items-center gap-2">
                    <Sparkles className="h-4 w-4 text-purple-500" />
                    AI Analysis Summary
                  </h5>
                  <div className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap leading-relaxed">
                    {report.ai_summary.split('\n\n').map((point, idx) => {
                      // Check if line starts with a number (numbered list format)
                      const numberedMatch = point.match(/^(\d+)\.\s*(.+)$/);
                      if (numberedMatch) {
                        const [, number, content] = numberedMatch;
                        return (
                          <div key={idx} className="mb-3 last:mb-0">
                            <span className="font-semibold text-gray-900 dark:text-white">{number}.</span>{' '}
                            <span>{content}</span>
                          </div>
                        );
                      }
                      // Fallback for non-numbered format
                      return (
                        <div key={idx} className="mb-2 last:mb-0">
                          {point}
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Anomalies List */}
                {report.anomalies.length > 0 && (
                  <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                    <div className="p-4 border-b border-gray-200 dark:border-neutral-700">
                      <h5 className="font-medium text-gray-900 dark:text-white">
                        Detected Anomalies ({report.anomalies.length})
                      </h5>
                    </div>
                    <div className="divide-y divide-gray-100 dark:divide-neutral-700">
                      {report.anomalies.map((anomaly) => {
                        const IconComponent = anomalyTypeIcons[anomaly.type] || AlertCircle;
                        const TrendIcon = trendIcons[anomaly.trend] || Minus;
                        const isExpanded = expandedAnomalies.has(anomaly.id);
                        
                        return (
                          <div key={anomaly.id} className="p-4">
                            <div 
                              className="flex items-start justify-between cursor-pointer"
                              onClick={() => toggleAnomalyExpand(anomaly.id)}
                            >
                              <div className="flex items-start gap-3">
                                <div className={`p-2 rounded-lg ${
                                  anomaly.severity === 'critical' ? 'bg-red-100 dark:bg-red-900/30' :
                                  anomaly.severity === 'warning' ? 'bg-yellow-100 dark:bg-yellow-900/30' :
                                  'bg-blue-100 dark:bg-blue-900/30'
                                }`}>
                                  <IconComponent className={`h-5 w-5 ${
                                    anomaly.severity === 'critical' ? 'text-red-600' :
                                    anomaly.severity === 'warning' ? 'text-yellow-600' :
                                    'text-blue-600'
                                  }`} />
                                </div>
                                <div>
                                  <div className="flex items-center gap-2">
                                    <span className="font-medium text-gray-900 dark:text-white">
                                      {anomaly.type.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                                    </span>
                                    <span className={`px-2 py-0.5 rounded text-xs border ${getSeverityColor(anomaly.severity)}`}>
                                      {anomaly.severity}
                                    </span>
                                    <TrendIcon className={`h-4 w-4 ${
                                      anomaly.trend === 'increasing' ? 'text-red-500' :
                                      anomaly.trend === 'decreasing' ? 'text-green-500' :
                                      'text-gray-500'
                                    }`} />
                                  </div>
                                  <p className="text-sm text-gray-600 dark:text-gray-400 mt-1">
                                    {anomaly.description}
                                  </p>
                                </div>
                              </div>
                              <div className="flex items-center gap-2">
                                <div className="text-right">
                                  <div className="text-sm font-mono font-medium text-gray-900 dark:text-white">
                                    {anomaly.current_value.toFixed(1)}
                                  </div>
                                  <div className="text-xs text-gray-500">
                                    baseline: {anomaly.baseline_value.toFixed(1)}
                                  </div>
                                </div>
                                {isExpanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                              </div>
                            </div>
                            
                            {isExpanded && (
                              <div className="mt-3 ml-12 p-3 rounded-lg bg-gray-50 dark:bg-neutral-900 space-y-2">
                                <div className="grid grid-cols-2 gap-4 text-sm">
                                  <div>
                                    <span className="text-gray-500">Metric:</span>
                                    <span className="ml-2 font-mono text-gray-900 dark:text-white">{anomaly.metric_name}</span>
                                  </div>
                                  <div>
                                    <span className="text-gray-500">Deviation:</span>
                                    <span className={`ml-2 font-medium ${anomaly.deviation_percent > 0 ? 'text-red-600' : 'text-green-600'}`}>
                                      {anomaly.deviation_percent > 0 ? '+' : ''}{anomaly.deviation_percent.toFixed(1)}%
                                    </span>
                                  </div>
                                  <div>
                                    <span className="text-gray-500">Threshold:</span>
                                    <span className="ml-2 text-gray-900 dark:text-white">{anomaly.threshold.toFixed(1)}</span>
                                  </div>
                                  <div>
                                    <span className="text-gray-500">Node:</span>
                                    <span className="ml-2 text-gray-900 dark:text-white">{anomaly.node || 'All'}</span>
                                  </div>
                                </div>
                                <div className="text-sm">
                                  <span className="text-gray-500">Impact:</span>
                                  <span className="ml-2 text-gray-700 dark:text-gray-300">{anomaly.impact}</span>
                                </div>
                                <div className="flex items-center gap-2 pt-2">
                                  <button
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      acknowledgeMutation.mutate({ anomalyId: anomaly.id });
                                    }}
                                    className="px-3 py-1 text-xs rounded bg-gray-200 text-gray-700 hover:bg-gray-300 dark:bg-neutral-700 dark:text-gray-200"
                                  >
                                    Acknowledge
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Root Causes */}
                {report.root_causes.length > 0 && (
                  <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                    <div className="p-4 border-b border-gray-200 dark:border-neutral-700">
                      <h5 className="font-medium text-gray-900 dark:text-white flex items-center gap-2">
                        <Target className="h-4 w-4 text-orange-500" />
                        Root Cause Analysis
                      </h5>
                    </div>
                    <div className="divide-y divide-gray-100 dark:divide-neutral-700">
                      {report.root_causes.map((rc, idx) => (
                        <div key={idx} className="p-4">
                          <div className="flex items-start justify-between">
                            <div>
                              <div className="font-medium text-gray-900 dark:text-white">{rc.cause}</div>
                              <div className="mt-2 space-y-1">
                                {rc.evidence.map((ev, i) => (
                                  <div key={i} className="text-sm text-gray-600 dark:text-gray-400 flex items-center gap-2">
                                    <span className="w-1.5 h-1.5 rounded-full bg-orange-500" />
                                    {ev}
                                  </div>
                                ))}
                              </div>
                              <div className="mt-2 flex items-center gap-2 flex-wrap">
                                {rc.related_metrics.map((metric, i) => (
                                  <span key={i} className="px-2 py-0.5 rounded text-xs bg-gray-100 text-gray-700 dark:bg-neutral-700 dark:text-gray-300">
                                    {metric}
                                  </span>
                                ))}
                              </div>
                            </div>
                            <div className="text-right">
                              <div className="text-sm text-gray-500">Confidence</div>
                              <div className="text-lg font-bold text-orange-600">{(rc.confidence * 100).toFixed(0)}%</div>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Recommendations */}
                {report.recommendations.length > 0 && (
                  <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                    <div 
                      className="p-4 border-b border-gray-200 dark:border-neutral-700 flex items-center justify-between cursor-pointer"
                      onClick={() => setShowRecommendations(!showRecommendations)}
                    >
                      <h5 className="font-medium text-gray-900 dark:text-white flex items-center gap-2">
                        <Lightbulb className="h-4 w-4 text-green-500" />
                        Recommendations ({report.recommendations.length})
                      </h5>
                      {showRecommendations ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                    </div>
                    {showRecommendations && (
                      <div className="divide-y divide-gray-100 dark:divide-neutral-700">
                        {report.recommendations.map((rec, idx) => (
                          <div key={idx} className="p-4">
                            <div className="flex items-start justify-between">
                              <div className="flex-1">
                                <div className="flex items-center gap-2 mb-1">
                                  <span className="font-medium text-gray-900 dark:text-white">{rec.action}</span>
                                  <span className={`px-2 py-0.5 rounded text-xs ${getPriorityColor(rec.priority)}`}>
                                    {rec.priority}
                                  </span>
                                </div>
                                <p className="text-sm text-gray-600 dark:text-gray-400">{rec.impact}</p>
                                <p className={`text-xs mt-1 ${getRiskColor(rec.risk_level)}`}>
                                  Risk: {rec.risk_level}
                                </p>
                                {rec.command && (
                                  <div className="mt-2">
                                    <div className="flex items-center gap-2">
                                      <code className="text-xs bg-gray-900 text-green-400 px-2 py-1 rounded">
                                        {rec.command}
                                      </code>
                                      <button
                                        onClick={() => {
                                          navigator.clipboard.writeText(rec.command!);
                                          toast.success('Command copied');
                                        }}
                                        className="p-1 hover:bg-gray-100 rounded dark:hover:bg-neutral-700"
                                      >
                                        <Copy className="h-3 w-3" />
                                      </button>
                                    </div>
                                  </div>
                                )}
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* No Anomalies State */}
                {report.anomalies.length === 0 && (
                  <div className="rounded-lg bg-green-50 p-6 dark:bg-green-950/20 border border-green-200 dark:border-green-900 text-center">
                    <CheckCircle2 className="h-12 w-12 text-green-500 mx-auto mb-3" />
                    <h5 className="font-medium text-green-800 dark:text-green-200">No Anomalies Detected</h5>
                    <p className="text-sm text-green-600 dark:text-green-400 mt-1">
                      Your {report.engine} cluster is operating normally. Health score: {report.health_score.toFixed(0)}/100
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
