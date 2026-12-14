"use client";

import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';

interface QueryMonitorSettingsViewProps {
  clusterId: string;
}

interface QueryMonitorSettings {
  sampling_interval_ms: number;
  top_queries_limit: number;
  outlier_min_samples: number;
  outlier_sigma_threshold: number;
  retention_hours?: number;
}

interface QueryMonitorSettingsResponse {
  cluster_id: string;
  settings: QueryMonitorSettings;
  defaults: QueryMonitorSettings;
}

const samplingIntervalOptions = [
  { value: 5000, label: 'Every 5 seconds' },
  { value: 10000, label: 'Every 10 seconds' },
  { value: 15000, label: 'Every 15 seconds' },
  { value: 30000, label: 'Every 30 seconds' },
  { value: 60000, label: 'Every 1 minute' },
  { value: 300000, label: 'Every 5 minutes' },
];

const topQueryLimitOptions = [10, 25, 50, 100];

export function QueryMonitorSettingsView({ clusterId }: QueryMonitorSettingsViewProps) {
  const queryClient = useQueryClient();
  const [settings, setSettings] = useState<QueryMonitorSettings | null>(null);
  const [defaults, setDefaults] = useState<QueryMonitorSettings | null>(null);

  const {
    data: settingsData,
    isLoading,
    error,
  } = useQuery<QueryMonitorSettingsResponse>({
    queryKey: ['query-monitor-settings', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/query-monitor/settings`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData?.error?.message || 'Failed to fetch settings');
      }
      return response.json();
    },
  });

  useEffect(() => {
    if (settingsData?.settings) {
      setSettings(settingsData.settings);
    }
    if (settingsData?.defaults) {
      setDefaults(settingsData.defaults);
    }
  }, [settingsData]);

  const saveMutation = useMutation<QueryMonitorSettingsResponse, Error, QueryMonitorSettings>({
    mutationFn: async (newSettings: QueryMonitorSettings) => {
      // Only send fields that are in the backend model (exclude retention_hours if backend doesn't support it)
      const payload: any = {
        sampling_interval_ms: newSettings.sampling_interval_ms,
        top_queries_limit: newSettings.top_queries_limit,
        outlier_min_samples: newSettings.outlier_min_samples,
        outlier_sigma_threshold: newSettings.outlier_sigma_threshold,
      };
      // Include retention_hours if present (backend may store it even if not in model)
      if (newSettings.retention_hours !== undefined) {
        payload.retention_hours = newSettings.retention_hours;
      }
      
      const response = await fetch(`/api/clusters/${clusterId}/query-monitor/settings`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData?.error?.message || 'Failed to save settings');
      }
      return response.json();
    },
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['query-monitor-settings', clusterId] });
      if (data.settings) {
        setSettings(data.settings);
      }
    },
  });

  const handleSave = () => {
    if (settings) {
      saveMutation.mutate(settings);
    }
  };

  const handleCancel = () => {
    if (settingsData?.settings) {
      setSettings(settingsData.settings);
    }
  };

  const handleReset = () => {
    if (defaults) {
      setSettings(defaults);
    }
  };

  const isDirty = settings && settingsData?.settings
    ? JSON.stringify(settings) !== JSON.stringify(settingsData.settings)
    : false;

  if (isLoading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-6 w-6 animate-spin text-purple-600" />
      </div>
    );
  }

  if (error || !settings) {
    return (
      <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-4 text-sm text-gray-500 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
        {error instanceof Error ? error.message : 'Unable to load query monitor settings for this cluster.'}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="space-y-6">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="flex flex-col gap-2 text-sm text-gray-700 dark:text-neutral-300">
            <span className="font-medium text-gray-900 dark:text-white">Sampling interval</span>
            <select
              value={settings.sampling_interval_ms}
              onChange={(e) =>
                setSettings({ ...settings, sampling_interval_ms: Number(e.target.value) })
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
              value={settings.top_queries_limit}
              onChange={(e) =>
                setSettings({ ...settings, top_queries_limit: Number(e.target.value) })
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
              max={2000}
              step={10}
              value={settings.outlier_min_samples}
              onChange={(e) =>
                setSettings({ ...settings, outlier_min_samples: Number(e.target.value) })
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
              max={10.0}
              step={0.1}
              value={settings.outlier_sigma_threshold}
              onChange={(e) =>
                setSettings({ ...settings, outlier_sigma_threshold: parseFloat(e.target.value) || 0 })
              }
              className="rounded-full border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
            />
            <span className="text-xs text-gray-500 dark:text-neutral-500">
              Higher thresholds reduce sensitivity; lower thresholds surface potential regressions faster.
            </span>
          </label>
        </div>

        {settings.retention_hours !== undefined && (
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex flex-col gap-2 text-sm text-gray-700 dark:text-neutral-300">
              <span className="font-medium text-gray-900 dark:text-white">Retention window (hours)</span>
              <input
                type="number"
                min={1}
                step={1}
                value={settings.retention_hours}
                onChange={(e) =>
                  setSettings({ ...settings, retention_hours: Number(e.target.value) })
                }
                className="rounded-full border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:focus:border-purple-500 dark:focus:ring-purple-500/40"
              />
              <span className="text-xs text-gray-500 dark:text-neutral-500">
                Defines how long historic samples are retained for outlier learning.
              </span>
            </label>
          </div>
        )}
      </div>

      {/* Action Buttons */}
      <div className="flex items-center justify-end gap-3 pt-4 border-t border-gray-200 dark:border-neutral-700">
        <button
          onClick={handleReset}
          disabled={!defaults || saveMutation.isPending || !isDirty}
          className="px-4 py-2 border border-gray-300 rounded-lg text-gray-700 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800"
        >
          Reset to Defaults
        </button>
        <button
          onClick={handleCancel}
          disabled={!isDirty || saveMutation.isPending}
          className="px-4 py-2 border border-gray-300 rounded-lg text-gray-700 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800"
        >
          Cancel
        </button>
        <button
          onClick={handleSave}
          disabled={saveMutation.isPending || !isDirty}
          className="px-4 py-2 bg-purple-600 text-white rounded-lg hover:bg-purple-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {saveMutation.isPending ? 'Saving...' : 'Save'}
        </button>
      </div>
    </div>
  );
}



