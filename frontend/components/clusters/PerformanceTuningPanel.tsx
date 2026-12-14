"use client";

import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Zap, RefreshCw, Loader2, AlertCircle,
  Settings, Play, Activity, Database, X
} from 'lucide-react';
import { toast } from 'react-toastify';

interface PerformanceTuningPanelProps {
  clusterId: string;
  engine?: 'postgres' | 'mysql';
}

interface ParameterRecommendation {
  parameter: string;
  current_value: string;
  recommended_value: string;
  reason: string;
  impact: string;
  requires_restart: boolean;
  category: string;
}

interface WorkloadAnalysis {
  total_connections?: number;
  active_connections?: number;
  idle_connections?: number;
  database_size_bytes?: number;
  threads_connected?: number;
  threads_running?: number;
  max_used_connections?: number;
  max_connections?: number;
  buffer_pool_hit_ratio?: number | null;
  slow_queries?: number;
  tmp_disk_ratio?: number;
  version?: string;
  engine?: string;
}

interface TuningRecommendationsResponse {
  cluster_id: string;
  recommendations: ParameterRecommendation[];
  workload_analysis: WorkloadAnalysis;
  timestamp: string;
}

interface TuningTest {
  test_id: string;
  status: string;
  parameter: string;
  test_value: string;
  baseline_metrics: Record<string, any>;
  message: string;
}

export function PerformanceTuningPanel({ clusterId, engine = 'postgres' }: PerformanceTuningPanelProps) {
  const queryClient = useQueryClient();
  const [selectedParameter, setSelectedParameter] = useState<string | null>(null);
  const [testValue, setTestValue] = useState('');
  const [showTestModal, setShowTestModal] = useState(false);
  const isMysql = engine === 'mysql';
  const allowTests = !isMysql;

  const { data: recommendationsData, isLoading, error, refetch } = useQuery<TuningRecommendationsResponse>({
    queryKey: ['tuning-recommendations', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/tuning/live-recommendations`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch tuning recommendations');
      }
      return response.json();
    },
    refetchInterval: 300000,
  });

  const createTestMutation = useMutation({
    mutationFn: async (payload: { parameter: string; test_value: string; duration_minutes: number; rollback_on_degradation: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/tuning/test`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to create tuning test');
      }
      return response.json();
    },
    onSuccess: (data: TuningTest) => {
      toast.success(`Tuning test created: ${data.test_id}`);
      queryClient.invalidateQueries({ queryKey: ['tuning-tests', clusterId] });
      setShowTestModal(false);
      setSelectedParameter(null);
      setTestValue('');
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to create tuning test');
    },
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    const errorMessage = error instanceof Error ? error.message : 'Failed to load tuning recommendations';
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <div className="flex-1">
            <p className="text-sm font-medium text-red-800 dark:text-red-300">
              Failed to load tuning recommendations
            </p>
            <p className="mt-1 text-xs text-red-600 dark:text-red-400">
              {errorMessage}
            </p>
          </div>
          <button
            onClick={() => refetch()}
            className="rounded px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100 dark:text-red-300 dark:hover:bg-red-900/30"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!recommendationsData) {
    return null;
  }

  const { recommendations = [], workload_analysis = {} as WorkloadAnalysis } = recommendationsData;

  const recommendationsByCategory = (recommendations || []).reduce((acc, rec) => {
    if (!acc[rec.category]) {
      acc[rec.category] = [];
    }
    acc[rec.category].push(rec);
    return acc;
  }, {} as Record<string, ParameterRecommendation[]>);

  const handleTestParameter = (rec: ParameterRecommendation) => {
    setSelectedParameter(rec.parameter);
    setTestValue(rec.recommended_value);
    setShowTestModal(true);
  };

  const connTotal = isMysql
    ? (workload_analysis.threads_connected ?? workload_analysis.total_connections ?? 0)
    : (workload_analysis.total_connections || 0);
  const connActive = isMysql
    ? (workload_analysis.threads_running ?? workload_analysis.active_connections ?? 0)
    : (workload_analysis.active_connections || 0);
  const thirdLabel = isMysql ? 'Buffer Pool Hit' : 'Database Size';
  const thirdValue = isMysql
    ? (workload_analysis.buffer_pool_hit_ratio != null
        ? `${workload_analysis.buffer_pool_hit_ratio.toFixed(1)}%`
        : '—')
    : `${((workload_analysis.database_size_bytes || 0) / (1024 * 1024 * 1024)).toFixed(2)} GB`;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
            {isMysql ? 'MySQL Smart Tuning' : 'Automated Performance Tuning'}
          </h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            {isMysql
              ? 'Recommendations from SHOW VARIABLES / GLOBAL STATUS (buffer pool, connections, slow query)'
              : 'Get parameter recommendations and test changes safely'}
          </p>
        </div>
        <button
          onClick={() => refetch()}
          className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-blue-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">
                {isMysql ? 'Threads Connected' : 'Total Connections'}
              </p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{connTotal}</p>
              {isMysql && workload_analysis.max_connections != null && (
                <p className="text-xs text-gray-500 dark:text-neutral-400">
                  max {workload_analysis.max_connections}
                  {workload_analysis.max_used_connections != null
                    ? ` · peak ${workload_analysis.max_used_connections}`
                    : ''}
                </p>
              )}
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Zap className="h-5 w-5 text-green-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">
                {isMysql ? 'Threads Running' : 'Active Connections'}
              </p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{connActive}</p>
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Database className="h-5 w-5 text-purple-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">{thirdLabel}</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{thirdValue}</p>
              {isMysql && workload_analysis.slow_queries != null && (
                <p className="text-xs text-gray-500 dark:text-neutral-400">
                  slow queries: {workload_analysis.slow_queries}
                </p>
              )}
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Settings className="h-5 w-5 text-amber-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Recommendations</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {recommendations.length}
              </p>
            </div>
          </div>
        </div>
      </div>

      {Object.entries(recommendationsByCategory).map(([category, recs]) => (
        <div key={category} className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
          <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white capitalize">
              {category} Parameters
            </h4>
          </div>
          <div className="p-6 space-y-4">
            {recs.map((rec, idx) => (
              <div
                key={idx}
                className={`rounded-lg border p-4 ${
                  rec.impact === 'high'
                    ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                    : rec.impact === 'medium'
                    ? 'border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/20'
                    : 'border-blue-200 bg-blue-50 dark:border-blue-900 dark:bg-blue-950/20'
                }`}
              >
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-2">
                      <span className="text-sm font-semibold text-gray-900 dark:text-white">
                        {rec.parameter}
                      </span>
                      <span className={`text-xs font-semibold px-2 py-1 rounded ${
                        rec.impact === 'high'
                          ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                          : rec.impact === 'medium'
                          ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400'
                          : 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400'
                      }`}>
                        {rec.impact.toUpperCase()} IMPACT
                      </span>
                      {rec.requires_restart && (
                        <span className="text-xs px-2 py-1 rounded bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-neutral-300">
                          Requires Restart
                        </span>
                      )}
                    </div>
                    <p className="text-sm text-gray-700 dark:text-neutral-300 mb-2">
                      {rec.reason}
                    </p>
                    <div className="flex items-center gap-4 text-xs text-gray-600 dark:text-neutral-400">
                      <span>Current: <code className="bg-gray-100 dark:bg-neutral-900 px-1 rounded">{rec.current_value}</code></span>
                      <span>→</span>
                      <span className="font-semibold">Recommended: <code className="bg-gray-100 dark:bg-neutral-900 px-1 rounded">{rec.recommended_value}</code></span>
                    </div>
                  </div>
                  {allowTests && (
                    <button
                      onClick={() => handleTestParameter(rec)}
                      className="ml-4 flex items-center gap-2 rounded-md bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700"
                    >
                      <Play className="h-4 w-4" />
                      Test
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      ))}

      {showTestModal && selectedParameter && allowTests && (
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-md rounded-lg bg-white p-6 shadow-xl dark:bg-neutral-900">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-lg font-semibold text-gray-900 dark:text-white">Test Parameter Change</h4>
              <button onClick={() => setShowTestModal(false)} className="text-gray-400 hover:text-gray-600">
                <X className="h-5 w-5" />
              </button>
            </div>
            <p className="text-sm text-gray-600 dark:text-neutral-400 mb-4">
              Parameter: <code className="font-mono">{selectedParameter}</code>
            </p>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              Test value
            </label>
            <input
              type="text"
              value={testValue}
              onChange={(e) => setTestValue(e.target.value)}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                onClick={() => setShowTestModal(false)}
                className="rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600"
              >
                Cancel
              </button>
              <button
                onClick={() =>
                  createTestMutation.mutate({
                    parameter: selectedParameter,
                    test_value: testValue,
                    duration_minutes: 60,
                    rollback_on_degradation: true,
                  })
                }
                disabled={createTestMutation.isPending}
                className="rounded-md bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {createTestMutation.isPending ? 'Starting…' : 'Start Test'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
