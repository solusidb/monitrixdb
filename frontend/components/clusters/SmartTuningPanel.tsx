"use client";

import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  Settings, RefreshCw, Loader2, AlertCircle, TrendingUp, 
  Cpu, HardDrive, Database, Zap, CheckCircle2, AlertTriangle,
  Play, Copy, Download, RotateCcw, Server, Activity
} from 'lucide-react';
import { toast } from 'react-toastify';

interface SmartTuningPanelProps {
  clusterId: string;
  readOnly?: boolean;
}

interface HardwareProfile {
  total_ram_bytes: number;
  total_ram_gb: number;
  cpu_cores: number;
  disk_type: string;
  os_type: string;
  pg_version: string;
  detected_at: string;
}

interface WorkloadProfile {
  workload_type: string;
  read_write_ratio: number;
  connection_pattern: string;
  avg_query_complexity: string;
  concurrent_users_estimate: number;
  peak_connections: number;
  avg_query_time_ms: number;
  transaction_rate_per_sec: number;
  confidence: number;
}

interface SmartParameterRecommendation {
  parameter: string;
  current_value: string;
  recommended_value: string;
  optimal_range: { min: string; max: string };
  reason: string;
  impact: string;
  category: string;
  requires_restart: boolean;
  risk_level: string;
  workload_sensitivity: string;
  estimated_improvement: string;
  apply_order: number;
  pending_value?: string | null;
  pending_reboot?: boolean;
  already_applied?: boolean;
  cloud_note?: string | null;
  aurora_limited?: boolean;
}

interface TuningPlan {
  cluster_id: string;
  database: string;
  created_at: string;
  hardware_profile: HardwareProfile;
  workload_profile: WorkloadProfile;
  current_score: number;
  projected_score: number;
  categories: Array<{
    name: string;
    description: string;
    parameters: SmartParameterRecommendation[];
  }>;
  all_recommendations: SmartParameterRecommendation[];
  apply_script: string;
  rollback_script: string;
}

const CATEGORY_ICONS: Record<string, any> = {
  memory: Database,
  query: Zap,
  connection: Activity,
  wal: HardDrive,
  checkpoint: HardDrive,
  parallel: Cpu,
  autovacuum: RotateCcw,
};

const CATEGORY_COLORS: Record<string, string> = {
  memory: 'blue',
  query: 'purple',
  connection: 'green',
  wal: 'orange',
  checkpoint: 'orange',
  parallel: 'cyan',
  autovacuum: 'pink',
};

export function SmartTuningPanel({ clusterId, readOnly = false }: SmartTuningPanelProps) {
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null);
  const [showApplyScript, setShowApplyScript] = useState(false);
  const [showRollbackScript, setShowRollbackScript] = useState(false);
  const [applyingParam, setApplyingParam] = useState<string | null>(null);
  
  const queryClient = useQueryClient();

  const { data: cloudParameters } = useQuery<{ parameters?: { name: string; modifiable: boolean }[] }>({
    queryKey: ['cloud-parameters', clusterId],
    enabled: readOnly,
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/cloud/parameters`);
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) return { parameters: [] };
      return payload;
    },
  });
  const changeable = new Set(
    (cloudParameters?.parameters || []).filter((item) => item.modifiable).map((item) => item.name),
  );
  const parameterCatalogReady = readOnly && Array.isArray(cloudParameters?.parameters);

  const { data: tuningPlan, isLoading, isFetching, error, refetch } = useQuery<TuningPlan>({
    queryKey: ['smart-tuning', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/smart-tuning/analyze`, { cache: 'no-store' });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || errorData.error || 'Failed to analyze parameters');
      }
      return res.json();
    },
    refetchInterval: 300000,
  });

  const applyParamMutation = useMutation({
    mutationFn: async ({ parameter, value }: { parameter: string; value: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/smart-tuning/apply`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ parameter, value }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        const errorMessage = errorData.detail || errorData.error || errorData.message || `Failed to apply parameter (${res.status})`;
        throw new Error(errorMessage);
      }
      return res.json();
    },
    onSuccess: (data) => {
      if (data.message) {
        toast.success(data.message);
      } else if (data.requires_restart) {
        toast.warning(`Parameter ${data.parameter} changed. Restart required.`);
      } else {
        toast.success(`Parameter ${data.parameter} applied successfully.`);
      }
      queryClient.invalidateQueries({ queryKey: ['smart-tuning', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['cloud-parameters', clusterId] });
      setApplyingParam(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to apply parameter');
      setApplyingParam(null);
    },
  });

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    toast.success('Copied to clipboard');
  };

  if (isLoading && !tuningPlan) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
        <span className="ml-2 text-gray-600 dark:text-gray-400">Analyzing configuration...</span>
      </div>
    );
  }

  if (error && !tuningPlan) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-red-600" />
          <p className="text-sm text-red-800 dark:text-red-300">
            {error instanceof Error ? error.message : 'Failed to load analysis'}
          </p>
          <button onClick={() => refetch()} className="ml-auto text-red-700 hover:underline text-sm">
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!tuningPlan) return null;

  const { hardware_profile, workload_profile, all_recommendations, current_score, projected_score, apply_script, rollback_script, categories } = tuningPlan;

  const filteredRecommendations = selectedCategory
    ? all_recommendations.filter(r => r.category === selectedCategory)
    : all_recommendations;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Settings className="h-5 w-5 text-purple-500" />
            Smart Parameter Tuning
          </h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Hardware-aware PostgreSQL configuration optimization
            {tuningPlan.created_at ? ` · Analyzed ${new Date(tuningPlan.created_at).toLocaleTimeString()}` : ''}
          </p>
        </div>
        <button
          type="button"
          onClick={() => { void refetch(); }}
          disabled={isFetching}
          className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-60"
        >
          <RefreshCw className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
          {isFetching ? 'Analyzing...' : 'Re-analyze'}
        </button>
      </div>

      {/* Hardware & Workload Profile */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <h4 className="font-medium text-gray-900 dark:text-white flex items-center gap-2 mb-3">
            <Server className="h-4 w-4 text-blue-500" />
            Detected Hardware
          </h4>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between">
              <dt className="text-gray-500">RAM</dt>
              <dd className="font-medium text-gray-900 dark:text-white">{hardware_profile.total_ram_gb} GB</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-gray-500">CPU Cores</dt>
              <dd className="font-medium text-gray-900 dark:text-white">{hardware_profile.cpu_cores}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-gray-500">Disk Type</dt>
              <dd className="font-medium text-gray-900 dark:text-white uppercase">{hardware_profile.disk_type}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-gray-500">PostgreSQL</dt>
              <dd className="font-medium text-gray-900 dark:text-white">{hardware_profile.pg_version}</dd>
            </div>
          </dl>
        </div>

        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <h4 className="font-medium text-gray-900 dark:text-white flex items-center gap-2 mb-3">
            <Activity className="h-4 w-4 text-green-500" />
            Workload Profile
          </h4>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between">
              <dt className="text-gray-500">Type</dt>
              <dd className="font-medium">
                <span className="px-2 py-0.5 rounded bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200">
                  {workload_profile.workload_type.toUpperCase()}
                </span>
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-gray-500">Read/Write Ratio</dt>
              <dd className="font-medium text-gray-900 dark:text-white">
                {(workload_profile.read_write_ratio * 100).toFixed(0)}% reads
              </dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-gray-500">Peak Connections</dt>
              <dd className="font-medium text-gray-900 dark:text-white">{workload_profile.peak_connections}</dd>
            </div>
            <div className="flex justify-between">
              <dt className="text-gray-500">Transaction Rate</dt>
              <dd className="font-medium text-gray-900 dark:text-white">
                {workload_profile.transaction_rate_per_sec.toFixed(1)} TPS
              </dd>
            </div>
          </dl>
        </div>
      </div>

      {/* Score Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-gray-500">Current Score</span>
          </div>
          <p className={`text-3xl font-bold ${current_score >= 70 ? 'text-green-600' : current_score >= 40 ? 'text-yellow-600' : 'text-red-600'}`}>
            {current_score.toFixed(0)}%
          </p>
          <p className="text-xs text-gray-500 mt-1">Configuration optimization</p>
        </div>
        
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-gray-500">Projected Score</span>
            <TrendingUp className="h-4 w-4 text-green-500" />
          </div>
          <p className="text-3xl font-bold text-green-600">{projected_score.toFixed(0)}%</p>
          <p className="text-xs text-gray-500 mt-1">After applying recommendations</p>
        </div>
        
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm text-gray-500">Recommendations</span>
            <AlertTriangle className="h-4 w-4 text-yellow-500" />
          </div>
          <p className="text-3xl font-bold text-gray-900 dark:text-white">{all_recommendations.length}</p>
          <p className="text-xs text-gray-500 mt-1">
            {all_recommendations.filter(r => r.requires_restart).length} require restart
          </p>
        </div>
      </div>

      {/* Category Filter */}
      <div className="flex flex-wrap gap-2">
        <button
          onClick={() => setSelectedCategory(null)}
          className={`px-3 py-1.5 rounded-lg text-sm font-medium ${
            selectedCategory === null
              ? 'bg-gray-900 text-white dark:bg-white dark:text-gray-900'
              : 'bg-gray-100 text-gray-700 hover:bg-gray-200 dark:bg-neutral-800 dark:text-gray-300'
          }`}
        >
          All ({all_recommendations.length})
        </button>
        {categories.map((cat) => {
          const Icon = CATEGORY_ICONS[cat.name] || Settings;
          return (
            <button
              key={cat.name}
              onClick={() => setSelectedCategory(cat.name)}
              className={`flex items-center gap-1 px-3 py-1.5 rounded-lg text-sm font-medium ${
                selectedCategory === cat.name
                  ? 'bg-gray-900 text-white dark:bg-white dark:text-gray-900'
                  : 'bg-gray-100 text-gray-700 hover:bg-gray-200 dark:bg-neutral-800 dark:text-gray-300'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {cat.name} ({cat.parameters.length})
            </button>
          );
        })}
      </div>

      {!readOnly && (
      <div className="flex gap-2">
        <button
          onClick={() => setShowApplyScript(!showApplyScript)}
          className="flex items-center gap-2 px-4 py-2 rounded-lg border border-gray-300 text-sm font-medium hover:bg-gray-50 dark:border-neutral-600 dark:hover:bg-neutral-800"
        >
          <Download className="h-4 w-4" />
          {showApplyScript ? 'Hide' : 'Show'} Apply Script
        </button>
        <button
          onClick={() => setShowRollbackScript(!showRollbackScript)}
          className="flex items-center gap-2 px-4 py-2 rounded-lg border border-gray-300 text-sm font-medium hover:bg-gray-50 dark:border-neutral-600 dark:hover:bg-neutral-800"
        >
          <RotateCcw className="h-4 w-4" />
          {showRollbackScript ? 'Hide' : 'Show'} Rollback Script
        </button>
      </div>
      )}

      {/* Script Display */}
      {showApplyScript && (
        <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-900">
          <div className="flex items-center justify-between mb-2">
            <h5 className="font-medium text-gray-900 dark:text-white">Apply Script</h5>
            <button
              onClick={() => copyToClipboard(apply_script)}
              className="flex items-center gap-1 text-sm text-blue-600 hover:underline"
            >
              <Copy className="h-3.5 w-3.5" />
              Copy
            </button>
          </div>
          <pre className="text-xs text-gray-800 dark:text-gray-200 whitespace-pre-wrap font-mono overflow-x-auto">
            {apply_script}
          </pre>
        </div>
      )}

      {showRollbackScript && (
        <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-900">
          <div className="flex items-center justify-between mb-2">
            <h5 className="font-medium text-gray-900 dark:text-white">Rollback Script</h5>
            <button
              onClick={() => copyToClipboard(rollback_script)}
              className="flex items-center gap-1 text-sm text-blue-600 hover:underline"
            >
              <Copy className="h-3.5 w-3.5" />
              Copy
            </button>
          </div>
          <pre className="text-xs text-gray-800 dark:text-gray-200 whitespace-pre-wrap font-mono overflow-x-auto">
            {rollback_script}
          </pre>
        </div>
      )}

      {/* Recommendations List */}
      <div className="space-y-3">
        {filteredRecommendations.length === 0 ? (
          <div className="text-center py-8 text-gray-500">
            <CheckCircle2 className="h-12 w-12 mx-auto text-green-500 mb-2" />
            <p>All parameters are optimally configured!</p>
          </div>
        ) : (
          filteredRecommendations.map((rec, idx) => (
            <div
              key={idx}
              className={`rounded-lg border p-4 ${
                rec.impact === 'critical'
                  ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                  : rec.impact === 'high'
                  ? 'border-yellow-200 bg-yellow-50 dark:border-yellow-900 dark:bg-yellow-950/20'
                  : 'border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800'
              }`}
            >
              <div className="flex items-start justify-between">
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-2">
                    <span className={`px-2 py-1 rounded text-xs font-medium ${
                      rec.impact === 'critical'
                        ? 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200'
                        : rec.impact === 'high'
                        ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
                        : 'bg-gray-100 text-gray-800 dark:bg-neutral-700 dark:text-gray-200'
                    }`}>
                      {rec.impact.toUpperCase()}
                    </span>
                    <span className="px-2 py-1 rounded text-xs bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200">
                      {rec.category}
                    </span>
                    {(rec.requires_restart || rec.pending_reboot) && (
                      <span className="px-2 py-1 rounded text-xs bg-orange-100 text-orange-800 dark:bg-orange-900 dark:text-orange-200">
                        {rec.pending_reboot ? 'Pending reboot' : 'Restart Required'}
                      </span>
                    )}
                    {rec.aurora_limited && (
                      <span className="px-2 py-1 rounded text-xs bg-sky-100 text-sky-800 dark:bg-sky-900 dark:text-sky-200">
                        Aurora limited effect
                      </span>
                    )}
                    <span className={`px-2 py-1 rounded text-xs ${
                      rec.risk_level === 'safe'
                        ? 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200'
                        : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
                    }`}>
                      {rec.risk_level}
                    </span>
                  </div>
                  
                  <h4 className="font-medium text-gray-900 dark:text-white font-mono">
                    {rec.parameter}
                  </h4>
                  
                  <div className="flex flex-wrap items-center gap-4 mt-2 text-sm">
                    <span className="text-gray-500">
                      Live: <span className="font-mono text-gray-900 dark:text-white">{rec.current_value}</span>
                    </span>
                    {rec.pending_value && rec.pending_value !== rec.current_value && (
                      <span className="text-amber-700 dark:text-amber-300">
                        Saved: <span className="font-mono">{rec.pending_value}</span>
                      </span>
                    )}
                    <span className="text-gray-400">→</span>
                    <span className="text-green-600 font-medium">
                      Recommended: <span className="font-mono">{rec.recommended_value}</span>
                    </span>
                  </div>
                  
                  <p className="text-sm text-gray-600 dark:text-gray-400 mt-2">{rec.reason}</p>
                  {rec.cloud_note && (
                    <p className="text-xs text-sky-700 dark:text-sky-300 mt-1">{rec.cloud_note}</p>
                  )}
                  {rec.pending_reboot && (
                    <p className="text-xs text-amber-700 dark:text-amber-300 mt-1">
                      Reboot from Manage → Operations to make the saved value live. Apply does not reboot.
                    </p>
                  )}
                  
                  <p className="text-xs text-green-600 mt-1 font-medium">
                    ✓ {rec.estimated_improvement}
                  </p>
                </div>
                
                {(() => {
                  const locked = parameterCatalogReady && !changeable.has(rec.parameter);
                  const applied = Boolean(rec.already_applied);
                  return (
                <button
                  onClick={() => {
                    if (locked || applied) return;
                    const effect = rec.requires_restart
                      ? 'It takes effect after the next reboot. This will not reboot the instance.'
                      : 'It applies immediately.';
                    const confirmText = readOnly
                      ? `Set ${rec.parameter} to ${rec.recommended_value} on the Aurora parameter group? ${effect} If the group is still being attached, this waits until AWS accepts the change. The instance is not deleted.`
                      : `Set ${rec.parameter} to ${rec.recommended_value}? ${effect}`;
                    if (!window.confirm(confirmText)) return;
                    setApplyingParam(rec.parameter);
                    applyParamMutation.mutate({
                      parameter: rec.parameter,
                      value: rec.recommended_value,
                    });
                  }}
                  disabled={locked || applied || applyingParam === rec.parameter}
                  className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm bg-green-600 text-white hover:bg-green-700 disabled:opacity-50 ml-4"
                >
                  {applyingParam === rec.parameter ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : applied ? (
                    <CheckCircle2 className="h-4 w-4" />
                  ) : (
                    <Play className="h-4 w-4" />
                  )}
                  {locked ? 'Not changeable' : applied ? 'Applied' : 'Apply'}
                </button>
                  );
                })()}
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}

