"use client";
import React, { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { ClusterLoadPanel } from './ClusterLoadPanel';
import { AlertTriangle } from 'lucide-react';

interface ClusterLoadMetricsPanelProps {
  clusterId: string;
}

export function ClusterLoadMetricsPanel({ clusterId }: ClusterLoadMetricsPanelProps) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['cluster-load-metrics', clusterId],
    queryFn: async () => {
      try {
        const response = await fetch(`/api/clusters/${clusterId}/metrics/cluster-load`);
        if (!response.ok) {
          const errorData = await response.json().catch(() => ({ error: { message: response.statusText } }));
          const errorMsg = errorData.error?.message || errorData.detail || errorData.warning || `HTTP ${response.status}: ${response.statusText}`;
          // Return data with error info instead of throwing, so we can show troubleshooting steps
          return { error: errorMsg, troubleshooting: errorData.troubleshooting, warning: errorData.warning };
        }
        return response.json();
      } catch (err: any) {
        console.error('Error fetching cluster load metrics:', err);
        return { error: err.message || 'Network error', troubleshooting: [] };
      }
    },
    refetchInterval: 15000, // Refresh every 15 seconds
    retry: 2,
  });

  // Transform data dari API ke format yang diharapkan oleh ClusterLoadPanel
  const metrics = data?.metrics ? {
    loadAverage1m: data.metrics.loadAverage1m ?? null,
    loadAverage5m: data.metrics.loadAverage5m ?? null,
    loadAverage15m: data.metrics.loadAverage15m ?? null,
    memoryAvailable: data.metrics.memoryAvailable ?? data.metrics.memoryAvailableGb ?? null,
    networkTX: data.metrics.networkTX ?? null,
    networkRX: data.metrics.networkRX ?? null,
    diskReadIOPS: data.metrics.diskReadIOPS ?? null,
    diskWriteIOPS: data.metrics.diskWriteIOPS ?? null,
    diskTotalIOPS: data.metrics.diskTotalIOPS ?? null,
    cpuUsed: data.metrics.cpuUsed ?? null,
    connections: data.metrics.connections ?? null,
    replicaLagMs: data.metrics.replicaLagMs ?? null,
    memoryUsed: data.metrics.memoryUsed ?? null,
  } : undefined;

  // Show error/warning if present
  if (error || data?.error) {
    const errorMessage = error instanceof Error ? error.message : data?.error || 'Failed to load cluster load metrics';
    return (
      <div className="rounded-xl border border-gray-200 bg-white p-8 text-center dark:border-neutral-800 dark:bg-neutral-900">
        <AlertTriangle className="mx-auto h-8 w-8 text-red-600 dark:text-red-400" />
        <p className="mt-2 text-sm text-red-600 dark:text-red-400">Failed to load cluster load metrics</p>
        {errorMessage && errorMessage !== 'Failed to fetch metrics' && (
          <p className="mt-2 text-xs text-red-500 dark:text-red-400 break-words px-4">{errorMessage}</p>
        )}
        {(data?.troubleshooting && data.troubleshooting.length > 0) && (
          <div className="mt-4 text-left text-xs text-gray-500 dark:text-neutral-400">
            <p className="font-medium mb-2">Troubleshooting steps:</p>
            <ul className="list-disc list-inside space-y-1">
              {data.troubleshooting.map((step: string, idx: number) => (
                <li key={idx}>{step}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  }

  return (
    <ClusterLoadPanel
      metrics={metrics}
      warning={data?.warning}
      troubleshooting={data?.troubleshooting}
      monitoringType={data?.monitoring_type}
    />
  );
}

