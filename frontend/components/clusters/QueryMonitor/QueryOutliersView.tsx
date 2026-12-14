"use client";

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { RefreshCw, Loader2, AlertCircle } from 'lucide-react';

interface QueryOutliersViewProps {
  clusterId: string;
}

interface QueryOutlier {
  queryid: string;
  query: string;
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
}

interface QueryOutliersResponse {
  cluster_id: string;
  generated_at: string;
  min_samples: number;
  sigma_threshold: number;
  outliers: QueryOutlier[];
}

export function QueryOutliersView({ clusterId }: QueryOutliersViewProps) {
  const [refreshInterval, setRefreshInterval] = useState(30);
  const [minSamples, setMinSamples] = useState(10);
  const [sigmaThreshold, setSigmaThreshold] = useState(2.0);

  // Fetch cluster info to determine engine
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');

  const {
    data: outliersData,
    isLoading,
    error,
    refetch,
  } = useQuery<QueryOutliersResponse>({
    queryKey: ['query-outliers', clusterId, minSamples, sigmaThreshold],
    queryFn: async () => {
      const params = new URLSearchParams({
        min_samples: minSamples.toString(),
        sigma_threshold: sigmaThreshold.toString(),
        limit: '50',
      });
      
      // Use appropriate endpoint based on engine
      let endpoint = `/api/clusters/${clusterId}/metrics/query-outliers?${params.toString()}`;
      if (isPostgres) {
        endpoint = `/api/clusters/${clusterId}/metrics/postgresql/query-outliers?${params.toString()}`;
      } else if (isMySQL) {
        endpoint = `/api/clusters/${clusterId}/metrics/mysql/query-outliers?${params.toString()}`;
      }
      
      const response = await fetch(endpoint);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch query outliers');
      }
      return response.json();
    },
    refetchInterval: refreshInterval * 1000,
    retry: false,
    enabled: !!clusterId && (isMySQL || isPostgres),
  });

  const outliers = outliersData?.outliers || [];

  const formatTime = (ms: number): string => {
    if (ms < 1) return `${(ms * 1000).toFixed(2)} μs`;
    if (ms < 1000) return `${ms.toFixed(2)} ms`;
    return `${(ms / 1000).toFixed(2)} s`;
  };

  const formatBytes = (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(2)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  };

  return (
    <div className="space-y-4">
      {/* Info Banner */}
      <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 dark:bg-blue-900/20 dark:border-blue-800">
        <div className="flex items-start gap-2">
          <AlertCircle className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5" />
          <div className="flex-1">
            <p className="text-sm text-blue-800 dark:text-blue-300 mb-1">
              Queries deviating more than {sigmaThreshold} sigmas from the baseline average time.
            </p>
            <p className="text-xs text-blue-700 dark:text-blue-400">
              At least {minSamples} samples of a query are required. Outliers are detected using statistical analysis of query performance over time.
            </p>
          </div>
        </div>
      </div>

      {/* Controls */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2">
            <label className="text-sm text-gray-600 dark:text-neutral-400">Min Samples:</label>
            <input
              type="number"
              min="10"
              max="1000"
              value={minSamples}
              onChange={(e) => setMinSamples(Math.max(10, parseInt(e.target.value) || 10))}
              className="w-20 px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
            />
          </div>
          <div className="flex items-center gap-2">
            <label className="text-sm text-gray-600 dark:text-neutral-400">Sigma Threshold:</label>
            <input
              type="number"
              min="0.1"
              max="10"
              step="0.1"
              value={sigmaThreshold}
              onChange={(e) => setSigmaThreshold(Math.max(0.1, parseFloat(e.target.value) || 2.0))}
              className="w-20 px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
            />
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-sm text-gray-600 dark:text-neutral-400">{refreshInterval} sec</span>
          <button
            onClick={() => refetch()}
            disabled={isLoading}
            className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden">
        {isLoading ? (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="h-6 w-6 animate-spin text-purple-600" />
          </div>
        ) : error ? (
          <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400 p-4">
            <AlertCircle className="h-8 w-8 mb-2 text-red-500" />
            <p className="text-sm font-medium mb-2">Failed to load query outliers</p>
            <p className="text-xs text-center">
              {error instanceof Error ? error.message : 'Unknown error'}
            </p>
          </div>
        ) : outliers.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Z-Score</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Query ID</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Query</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Current Avg</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Baseline Avg</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Stddev</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Max Time</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Calls</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Samples</th>
                </tr>
              </thead>
              <tbody>
                {outliers.map((outlier, index: number) => (
                  <tr key={outlier.queryid || index} className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800">
                    <td className="py-3 px-4 text-sm">
                      <span className={`px-2 py-1 rounded text-xs font-medium ${
                        outlier.z_score >= 3
                          ? 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400'
                          : outlier.z_score >= 2
                          ? 'bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-400'
                          : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400'
                      }`}>
                        {outlier.z_score.toFixed(2)}σ
                      </span>
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400 font-mono text-xs">
                      {outlier.queryid}
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400 max-w-md truncate" title={outlier.query}>
                      {outlier.query || '—'}
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                      {formatTime(outlier.mean_exec_time_window_ms)}
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                      {formatTime(outlier.baseline_mean_exec_time_ms)}
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                      {formatTime(outlier.baseline_stddev_ms)}
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                      {formatTime(outlier.max_exec_time_ms)}
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                      {outlier.delta_calls.toLocaleString()}
                    </td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                      {outlier.sample_count.toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
            <div className="w-24 h-24 mb-4 opacity-50">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                <path d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z" />
              </svg>
            </div>
            <p className="text-lg font-medium">No query outliers found</p>
            <p className="text-sm mt-1">All queries are performing within expected ranges</p>
          </div>
        )}
      </div>

      {outliersData && (
        <div className="text-xs text-gray-500 dark:text-neutral-400 text-center">
          Generated at: {new Date(outliersData.generated_at).toLocaleString()} | 
          Showing {outliers.length} outlier{outliers.length !== 1 ? 's' : ''} 
          {outliersData.min_samples && ` (min samples: ${outliersData.min_samples}, sigma: ${outliersData.sigma_threshold})`}
        </div>
      )}
    </div>
  );
}





