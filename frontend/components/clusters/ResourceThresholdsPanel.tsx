"use client";

import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Gauge, Cpu, MemoryStick, HardDrive, Network, RefreshCw,
  Save, AlertTriangle, CheckCircle2, Settings, RotateCcw, Info
} from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'react-toastify';

interface ResourceThresholdsPanelProps {
  clusterId?: string;
}

interface ResourceThreshold {
  id: string;
  cluster_id?: string;
  resource_type: string;
  warning_threshold: number;
  critical_threshold: number;
  enabled: boolean;
  description?: string;
}

const resourceIcons: Record<string, any> = {
  cpu: Cpu,
  memory: MemoryStick,
  disk: HardDrive,
  connections: Network,
  replication_lag: RefreshCw,
};

const resourceLabels: Record<string, string> = {
  cpu: 'CPU Usage',
  memory: 'Memory Usage',
  disk: 'Disk Usage',
  connections: 'Database Connections',
  replication_lag: 'Replication Lag',
};

const resourceUnits: Record<string, string> = {
  cpu: '%',
  memory: '%',
  disk: '%',
  connections: '%',
  replication_lag: 's',
};

const resourceDescriptions: Record<string, string> = {
  cpu: 'Monitor CPU utilization across all cluster nodes',
  memory: 'Monitor memory consumption on database servers',
  disk: 'Monitor storage usage and prevent disk full situations',
  connections: 'Monitor percentage of max_connections in use',
  replication_lag: 'Monitor replication delay between primary and replicas',
};

export function ResourceThresholdsPanel({ clusterId }: ResourceThresholdsPanelProps) {
  const queryClient = useQueryClient();
  const [editedThresholds, setEditedThresholds] = useState<Record<string, ResourceThreshold>>({});
  const [hasChanges, setHasChanges] = useState(false);

  // Fetch thresholds
  const { data: thresholdsData, isLoading } = useQuery({
    queryKey: ['resource-thresholds', clusterId],
    queryFn: async () => {
      const params = clusterId ? `?cluster_id=${clusterId}` : '';
      const res = await api.get(`/alerts/thresholds${params}`);
      return res.data;
    },
  });

  // Update thresholds when data changes
  useEffect(() => {
    if (thresholdsData?.thresholds) {
      const thresholdsMap: Record<string, ResourceThreshold> = {};
      thresholdsData.thresholds.forEach((t: ResourceThreshold) => {
        thresholdsMap[t.resource_type] = t;
      });
      setEditedThresholds(thresholdsMap);
      setHasChanges(false);
    }
  }, [thresholdsData]);

  // Update threshold
  const updateThresholdMutation = useMutation({
    mutationFn: async (threshold: Partial<ResourceThreshold> & { id: string }) => {
      const res = await api.put(`/alerts/thresholds/${threshold.id}`, threshold);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['resource-thresholds', clusterId] });
      toast.success('Threshold updated');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to update threshold');
    },
  });

  // Save all changes
  const saveAllMutation = useMutation({
    mutationFn: async (thresholds: ResourceThreshold[]) => {
      const promises = thresholds.map(t => 
        api.put(`/alerts/thresholds/${t.id}`, t)
      );
      return Promise.all(promises);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['resource-thresholds', clusterId] });
      setHasChanges(false);
      toast.success('All thresholds saved');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to save thresholds');
    },
  });

  // Initialize defaults
  const initDefaultsMutation = useMutation({
    mutationFn: async () => {
      const res = await api.post('/alerts/thresholds/init-defaults', {
        cluster_id: clusterId
      });
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['resource-thresholds', clusterId] });
      toast.success('Default thresholds initialized');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to initialize defaults');
    },
  });

  const handleThresholdChange = (resourceType: string, field: string, value: number | boolean) => {
    setEditedThresholds(prev => ({
      ...prev,
      [resourceType]: {
        ...prev[resourceType],
        [field]: value
      }
    }));
    setHasChanges(true);
  };

  const handleSaveAll = () => {
    const thresholds = Object.values(editedThresholds);
    saveAllMutation.mutate(thresholds);
  };

  const handleReset = () => {
    if (thresholdsData?.thresholds) {
      const thresholdsMap: Record<string, ResourceThreshold> = {};
      thresholdsData.thresholds.forEach((t: ResourceThreshold) => {
        thresholdsMap[t.resource_type] = t;
      });
      setEditedThresholds(thresholdsMap);
      setHasChanges(false);
    }
  };

  const thresholds = Object.values(editedThresholds);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <RefreshCw className="h-6 w-6 animate-spin text-blue-500" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Gauge className="h-5 w-5" />
            Resource Thresholds
          </h3>
          <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
            Configure warning and critical thresholds for resource monitoring
          </p>
        </div>
        <div className="flex items-center gap-2">
          {hasChanges && (
            <>
              <button
                onClick={handleReset}
                className="flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
              >
                <RotateCcw className="h-4 w-4" />
                Reset
              </button>
              <button
                onClick={handleSaveAll}
                disabled={saveAllMutation.isPending}
                className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {saveAllMutation.isPending ? (
                  <RefreshCw className="h-4 w-4 animate-spin" />
                ) : (
                  <Save className="h-4 w-4" />
                )}
                Save Changes
              </button>
            </>
          )}
          {thresholds.length === 0 && (
            <button
              onClick={() => initDefaultsMutation.mutate()}
              disabled={initDefaultsMutation.isPending}
              className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              <Settings className="h-4 w-4" />
              Initialize Defaults
            </button>
          )}
        </div>
      </div>

      {/* Info Banner */}
      <div className="rounded-lg bg-blue-50 border border-blue-100 p-4 dark:bg-blue-900/20 dark:border-blue-800">
        <div className="flex items-start gap-2">
          <Info className="h-5 w-5 text-blue-500 mt-0.5" />
          <div>
            <p className="text-sm text-blue-700 dark:text-blue-300">
              <strong>Warning threshold:</strong> Triggers an alert when the metric exceeds this value.
              <br />
              <strong>Critical threshold:</strong> Triggers a critical alert requiring immediate attention.
            </p>
          </div>
        </div>
      </div>

      {/* Threshold Cards */}
      {thresholds.length > 0 ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {thresholds.map((threshold) => {
            const Icon = resourceIcons[threshold.resource_type] || Gauge;
            const label = resourceLabels[threshold.resource_type] || threshold.resource_type;
            const unit = resourceUnits[threshold.resource_type] || '';
            const description = resourceDescriptions[threshold.resource_type] || '';

            return (
              <div
                key={threshold.id}
                className={clsx(
                  "rounded-xl border bg-white p-6 dark:bg-neutral-900 transition-colors",
                  threshold.enabled
                    ? "border-gray-200 dark:border-neutral-800"
                    : "border-gray-100 bg-gray-50 dark:border-neutral-800/50 dark:bg-neutral-900/50"
                )}
              >
                <div className="flex items-start justify-between mb-4">
                  <div className="flex items-center gap-3">
                    <div className={clsx(
                      "rounded-lg p-2",
                      threshold.enabled
                        ? "bg-blue-100 dark:bg-blue-900/30"
                        : "bg-gray-100 dark:bg-neutral-800"
                    )}>
                      <Icon className={clsx(
                        "h-5 w-5",
                        threshold.enabled
                          ? "text-blue-600 dark:text-blue-400"
                          : "text-gray-400"
                      )} />
                    </div>
                    <div>
                      <h4 className={clsx(
                        "font-medium",
                        threshold.enabled
                          ? "text-gray-900 dark:text-white"
                          : "text-gray-400"
                      )}>
                        {label}
                      </h4>
                      <p className="text-xs text-gray-500 dark:text-neutral-400">
                        {description}
                      </p>
                    </div>
                  </div>

                  {/* Enable Toggle */}
                  <button
                    onClick={() => handleThresholdChange(
                      threshold.resource_type,
                      'enabled',
                      !threshold.enabled
                    )}
                    className={clsx(
                      "relative inline-flex h-6 w-11 items-center rounded-full transition-colors",
                      threshold.enabled ? "bg-blue-500" : "bg-gray-300 dark:bg-neutral-600"
                    )}
                  >
                    <span
                      className={clsx(
                        "inline-block h-4 w-4 transform rounded-full bg-white transition-transform",
                        threshold.enabled ? "translate-x-6" : "translate-x-1"
                      )}
                    />
                  </button>
                </div>

                {/* Threshold Sliders */}
                <div className={clsx(
                  "space-y-4",
                  !threshold.enabled && "opacity-50 pointer-events-none"
                )}>
                  {/* Warning Threshold */}
                  <div>
                    <div className="flex items-center justify-between mb-2">
                      <label className="flex items-center gap-1 text-sm font-medium text-amber-600 dark:text-amber-400">
                        <AlertTriangle className="h-3 w-3" />
                        Warning
                      </label>
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          value={threshold.warning_threshold}
                          onChange={(e) => handleThresholdChange(
                            threshold.resource_type,
                            'warning_threshold',
                            parseFloat(e.target.value) || 0
                          )}
                          className="w-20 rounded border border-gray-300 px-2 py-1 text-sm text-right dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                          min={0}
                          max={unit === 's' ? 3600 : 100}
                          step={unit === 's' ? 1 : 5}
                        />
                        <span className="text-sm text-gray-500 w-4">{unit}</span>
                      </div>
                    </div>
                    <input
                      type="range"
                      value={threshold.warning_threshold}
                      onChange={(e) => handleThresholdChange(
                        threshold.resource_type,
                        'warning_threshold',
                        parseFloat(e.target.value)
                      )}
                      className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer dark:bg-neutral-700 accent-amber-500"
                      min={0}
                      max={unit === 's' ? 300 : 100}
                      step={unit === 's' ? 1 : 5}
                    />
                  </div>

                  {/* Critical Threshold */}
                  <div>
                    <div className="flex items-center justify-between mb-2">
                      <label className="flex items-center gap-1 text-sm font-medium text-red-600 dark:text-red-400">
                        <AlertTriangle className="h-3 w-3" />
                        Critical
                      </label>
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          value={threshold.critical_threshold}
                          onChange={(e) => handleThresholdChange(
                            threshold.resource_type,
                            'critical_threshold',
                            parseFloat(e.target.value) || 0
                          )}
                          className="w-20 rounded border border-gray-300 px-2 py-1 text-sm text-right dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                          min={0}
                          max={unit === 's' ? 3600 : 100}
                          step={unit === 's' ? 1 : 5}
                        />
                        <span className="text-sm text-gray-500 w-4">{unit}</span>
                      </div>
                    </div>
                    <input
                      type="range"
                      value={threshold.critical_threshold}
                      onChange={(e) => handleThresholdChange(
                        threshold.resource_type,
                        'critical_threshold',
                        parseFloat(e.target.value)
                      )}
                      className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer dark:bg-neutral-700 accent-red-500"
                      min={0}
                      max={unit === 's' ? 300 : 100}
                      step={unit === 's' ? 1 : 5}
                    />
                  </div>

                  {/* Visual Indicator */}
                  <div className="h-3 rounded-full bg-gray-100 dark:bg-neutral-800 overflow-hidden flex">
                    <div
                      className="bg-emerald-400 dark:bg-emerald-500"
                      style={{ width: `${threshold.warning_threshold}%` }}
                    />
                    <div
                      className="bg-amber-400 dark:bg-amber-500"
                      style={{ width: `${threshold.critical_threshold - threshold.warning_threshold}%` }}
                    />
                    <div
                      className="bg-red-400 dark:bg-red-500"
                      style={{ width: `${100 - threshold.critical_threshold}%` }}
                    />
                  </div>
                  <div className="flex justify-between text-xs text-gray-500">
                    <span className="text-emerald-600">Normal</span>
                    <span className="text-amber-600">Warning</span>
                    <span className="text-red-600">Critical</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rounded-xl border-2 border-dashed border-gray-200 p-12 text-center dark:border-neutral-700">
          <Gauge className="mx-auto h-12 w-12 text-gray-300 dark:text-neutral-600" />
          <p className="mt-4 text-sm text-gray-500 dark:text-neutral-400">
            No resource thresholds configured
          </p>
          <p className="text-xs text-gray-400 mt-1">
            Click &quot;Initialize Defaults&quot; to set up default thresholds
          </p>
        </div>
      )}

      {/* Alert Behavior Info */}
      {thresholds.length > 0 && (
        <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
          <h4 className="font-medium text-gray-900 dark:text-white mb-4 flex items-center gap-2">
            <Settings className="h-4 w-4" />
            Alert Behavior
          </h4>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-sm">
            <div className="flex items-start gap-2">
              <CheckCircle2 className="h-4 w-4 text-emerald-500 mt-0.5" />
              <div>
                <p className="font-medium text-gray-700 dark:text-neutral-300">Auto-resolve</p>
                <p className="text-gray-500 dark:text-neutral-400">
                  Alerts automatically resolve when metrics return to normal
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2">
              <RefreshCw className="h-4 w-4 text-blue-500 mt-0.5" />
              <div>
                <p className="font-medium text-gray-700 dark:text-neutral-300">Check Interval</p>
                <p className="text-gray-500 dark:text-neutral-400">
                  Resources are checked every 30 seconds
                </p>
              </div>
            </div>
            <div className="flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-500 mt-0.5" />
              <div>
                <p className="font-medium text-gray-700 dark:text-neutral-300">Webhook Integration</p>
                <p className="text-gray-500 dark:text-neutral-400">
                  Alerts are sent to configured webhooks
                </p>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}



























