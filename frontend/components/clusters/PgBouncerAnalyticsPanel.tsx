"use client";

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  BarChart3, RefreshCw, Loader2, AlertCircle, TrendingUp, 
  TrendingDown, Users, Database, Clock, AlertTriangle, CheckCircle2,
  Activity, Zap
} from 'lucide-react';
import { toast } from 'react-toastify';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, BarChart, Bar } from 'recharts';

interface PgBouncerAnalyticsPanelProps {
  clusterId: string;
}

interface PoolHealthMetrics {
  total_pools: number;
  active_pools: number;
  pools_with_waiting: number;
  total_client_connections: number;
  total_server_connections: number;
  max_wait_time: number;
  avg_wait_time: number;
  pool_utilization: number;
}

interface ConnectionPattern {
  hour: number;
  active_connections: number;
  waiting_connections: number;
  peak_connections: number;
}

interface PoolRecommendation {
  pool_name: string;
  database: string;
  user: string;
  current_size: number;
  recommended_size: number;
  reason: string;
  priority: string;
}

interface PoolAnalyticsResponse {
  cluster_id: string;
  health_metrics: PoolHealthMetrics;
  connection_patterns: ConnectionPattern[];
  recommendations: PoolRecommendation[];
  timestamp: string;
}

export function PgBouncerAnalyticsPanel({ clusterId }: PgBouncerAnalyticsPanelProps) {
  const [hours, setHours] = useState(24);

  const { data: analyticsData, isLoading, error, refetch } = useQuery<PoolAnalyticsResponse>({
    queryKey: ['pooler-analytics', clusterId, hours],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/pooler/analytics?hours=${hours}`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch pooler analytics');
      }
      return response.json();
    },
    refetchInterval: 30000, // Refresh every 30 seconds
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    const errorMessage = error instanceof Error ? error.message : 'Failed to load pooler analytics';
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <div className="flex-1">
            <p className="text-sm font-medium text-red-800 dark:text-red-300">
              Failed to load pooler analytics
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

  if (!analyticsData) {
    return (
      <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-900 dark:bg-amber-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-amber-600 dark:text-amber-400" />
          <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
            No analytics data available. PgBouncer may not be configured.
          </p>
        </div>
      </div>
    );
  }

  const { health_metrics, connection_patterns, recommendations } = analyticsData;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Connection Pooling Analytics</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Analyze connection patterns and optimize pool configuration
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
            className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
          >
            <option value={6}>Last 6 hours</option>
            <option value={24}>Last 24 hours</option>
            <option value={48}>Last 48 hours</option>
            <option value={168}>Last 7 days</option>
          </select>
          <button
            onClick={() => refetch()}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
        </div>
      </div>

      {/* Health Metrics Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Database className="h-5 w-5 text-blue-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Total Pools</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {health_metrics.total_pools}
              </p>
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-green-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Active Pools</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {health_metrics.active_pools}
              </p>
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Users className="h-5 w-5 text-purple-500" />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Client Connections</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {health_metrics.total_client_connections}
              </p>
            </div>
          </div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <Zap className={`h-5 w-5 ${health_metrics.pool_utilization > 80 ? 'text-red-500' : health_metrics.pool_utilization > 60 ? 'text-amber-500' : 'text-green-500'}`} />
            <div>
              <p className="text-sm text-gray-600 dark:text-neutral-400">Pool Utilization</p>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {health_metrics.pool_utilization.toFixed(1)}%
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Connection Patterns Chart */}
      {connection_patterns.length > 0 && (
        <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-neutral-700 dark:bg-neutral-800">
          <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
            Connection Patterns (Last {hours} hours)
          </h4>
          <ResponsiveContainer width="100%" height={300}>
            <LineChart data={connection_patterns}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis 
                dataKey="hour" 
                label={{ value: 'Hour', position: 'insideBottom', offset: -5 }}
              />
              <YAxis label={{ value: 'Connections', angle: -90, position: 'insideLeft' }} />
              <Tooltip />
              <Line 
                type="monotone" 
                dataKey="active_connections" 
                stroke="#3b82f6" 
                name="Active Connections"
                strokeWidth={2}
              />
              <Line 
                type="monotone" 
                dataKey="peak_connections" 
                stroke="#ef4444" 
                name="Peak Connections"
                strokeWidth={2}
                strokeDasharray="5 5"
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}

      {/* Recommendations */}
      {recommendations.length > 0 && (
        <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
          <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <AlertTriangle className="h-5 w-5 text-amber-500" />
              Optimization Recommendations
            </h4>
          </div>
          <div className="p-6 space-y-4">
            {recommendations.map((rec, idx) => (
              <div
                key={idx}
                className={`rounded-lg border p-4 ${
                  rec.priority === 'high'
                    ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                    : rec.priority === 'medium'
                    ? 'border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/20'
                    : 'border-blue-200 bg-blue-50 dark:border-blue-900 dark:bg-blue-950/20'
                }`}
              >
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-2">
                      <span className={`text-xs font-semibold px-2 py-1 rounded ${
                        rec.priority === 'high'
                          ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                          : rec.priority === 'medium'
                          ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400'
                          : 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400'
                      }`}>
                        {rec.priority.toUpperCase()} PRIORITY
                      </span>
                      <span className="text-sm font-medium text-gray-900 dark:text-white">
                        {rec.pool_name} ({rec.database}/{rec.user})
                      </span>
                    </div>
                    <p className="text-sm text-gray-700 dark:text-neutral-300 mb-2">
                      {rec.reason}
                    </p>
                    <div className="flex items-center gap-4 text-xs text-gray-600 dark:text-neutral-400">
                      <span>Current: {rec.current_size}</span>
                      <span>→</span>
                      <span className="font-semibold">Recommended: {rec.recommended_size}</span>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Waiting Connections Alert */}
      {health_metrics.pools_with_waiting > 0 && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
            <div>
              <p className="text-sm font-medium text-red-800 dark:text-red-300">
                Connection Pool Exhaustion Detected
              </p>
              <p className="mt-1 text-xs text-red-700 dark:text-red-400">
                {health_metrics.pools_with_waiting} pool(s) have waiting connections. 
                Consider increasing pool size or reviewing connection patterns.
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}


