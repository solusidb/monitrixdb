"use client";

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Clock, History, RotateCcw, Settings, Database, HardDrive, Cloud,
  RefreshCw, Play, Plus, Calendar, CheckCircle2, AlertTriangle,
  Archive, Zap, ChevronRight, Info
} from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'react-toastify';

interface PITRManagementPanelProps {
  clusterId: string;
  clusterName?: string;
  clusterEngine?: string;
}

interface PITRConfig {
  enabled?: boolean;
  supported?: boolean;
  message?: string;
  archive_mode?: string;
  archive_timeout?: number;
  wal_keep_size?: string;
  max_wal_senders?: number;
  storage_type?: string;
  storage_path?: string;
  retention_days?: number;
  earliest_recoverable_time?: string;
  latest_recoverable_time?: string;
}

interface RestorePoint {
  id: string;
  type: string;
  name: string;
  backup_run_id?: string;
  wal_segment?: string;
  timeline_id?: number;
  lsn?: string;
  restore_timestamp?: string;
  size_bytes?: number;
  is_consistent: boolean;
}

export function PITRManagementPanel({ clusterId, clusterName, clusterEngine }: PITRManagementPanelProps) {
  const queryClient = useQueryClient();
  const [showRestoreModal, setShowRestoreModal] = useState(false);
  const [showCreatePointModal, setShowCreatePointModal] = useState(false);
  const [selectedRestorePoint, setSelectedRestorePoint] = useState<RestorePoint | null>(null);

  // Fetch PITR configuration
  const { data: pitrConfig, isLoading: configLoading } = useQuery({
    queryKey: ['pitr-config', clusterId],
    queryFn: async () => {
      const res = await api.get(`/pitr/clusters/${clusterId}/config`);
      return res.data as PITRConfig;
    },
  });

  // Fetch restore points
  const { data: restorePointsData, isLoading: pointsLoading } = useQuery({
    queryKey: ['pitr-restore-points', clusterId],
    queryFn: async () => {
      const res = await api.get(`/pitr/clusters/${clusterId}/restore-points`);
      return res.data;
    },
  });

  // Fetch WAL status
  const { data: walStatus } = useQuery({
    queryKey: ['pitr-wal-status', clusterId],
    queryFn: async () => {
      const res = await api.get(`/pitr/clusters/${clusterId}/wal-status`);
      return res.data;
    },
    enabled: pitrConfig?.enabled,
  });

  // Update PITR configuration
  const updateConfigMutation = useMutation({
    mutationFn: async (config: Partial<PITRConfig>) => {
      const res = await api.put(`/pitr/clusters/${clusterId}/config`, config);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['pitr-config', clusterId] });
      toast.success('PITR configuration updated');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to update PITR configuration');
    },
  });

  // Create restore point
  const createRestorePointMutation = useMutation({
    mutationFn: async (name: string) => {
      const res = await api.post(`/pitr/clusters/${clusterId}/restore-points`, { name });
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['pitr-restore-points', clusterId] });
      setShowCreatePointModal(false);
      toast.success('Restore point created');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to create restore point');
    },
  });

  // Initiate restore
  const restoreMutation = useMutation({
    mutationFn: async (data: any) => {
      const res = await api.post(`/pitr/clusters/${clusterId}/restore`, data);
      return res.data;
    },
    onSuccess: () => {
      setShowRestoreModal(false);
      toast.success('PITR restore initiated');
    },
    onError: (err: any) => {
      const detail = err.response?.data?.detail || '';
      if (typeof detail === 'string' && detail.includes('PITR is not enabled')) {
        toast.error('PITR is not enabled. Turn on the switch above first, then try restore again.');
      } else {
        toast.error(detail || 'Failed to initiate restore');
      }
    },
  });

  const handleTogglePITR = () => {
    updateConfigMutation.mutate({ enabled: !pitrConfig?.enabled });
  };

  const formatBytes = (bytes?: number) => {
    if (!bytes) return 'N/A';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let unitIndex = 0;
    let size = bytes;
    while (size >= 1024 && unitIndex < units.length - 1) {
      size /= 1024;
      unitIndex++;
    }
    return `${size.toFixed(1)} ${units[unitIndex]}`;
  };

  if (configLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <RefreshCw className="h-6 w-6 animate-spin text-blue-500" />
      </div>
    );
  }

  // ClickHouse (and other engines) may return supported: false with a message
  const supported = (pitrConfig as { supported?: boolean })?.supported !== false;
  const engineLower = (clusterEngine || '').toLowerCase();
  const isMysqlPitr =
    engineLower.includes('mysql') ||
    engineLower.includes('mariadb') ||
    engineLower.includes('percona') ||
    engineLower.includes('galera');
  if (!supported && (pitrConfig as { message?: string })?.message) {
    return (
      <div className="space-y-6">
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 dark:border-amber-800 dark:bg-amber-900/20">
          <div className="flex items-start gap-3">
            <AlertTriangle className="h-6 w-6 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
            <div>
              <h3 className="text-lg font-semibold text-amber-900 dark:text-amber-200">Point-in-Time Recovery (PITR)</h3>
              <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
                {(pitrConfig as { message?: string }).message}
              </p>
              <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">
                Use the <strong>Backups</strong> tab for backup and restore.
              </p>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const restorePoints = restorePointsData?.restore_points || [];
  const recoveryWindow = restorePointsData?.recovery_window || {};

  return (
    <div className="space-y-6">
      {isMysqlPitr && (
        <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 dark:border-sky-800 dark:bg-sky-900/20">
          <p className="text-sm text-sky-900 dark:text-sky-200">
            <strong>MySQL binlog PITR:</strong> enable archiving below, keep regular full backups,
            restore the base backup first, then apply binlogs to a target time.
            {(pitrConfig as { message?: string })?.message
              ? ` ${(pitrConfig as { message?: string }).message}`
              : ''}
          </p>
        </div>
      )}
      {/* PITR Status Card */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className={clsx(
              "rounded-lg p-2",
              pitrConfig?.enabled
                ? "bg-blue-100 dark:bg-blue-900/30"
                : "bg-gray-100 dark:bg-neutral-800"
            )}>
              <History className={clsx(
                "h-5 w-5",
                pitrConfig?.enabled ? "text-blue-600 dark:text-blue-400" : "text-gray-500"
              )} />
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                Point-in-Time Recovery
              </h3>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                {pitrConfig?.enabled ? 'WAL archiving is enabled' : 'PITR is disabled'}
              </p>
              {!pitrConfig?.enabled && (
                <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
                  Turn on the switch to enable PITR, then you can create restore points and restore to a point in time.
                </p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={handleTogglePITR}
              disabled={updateConfigMutation.isPending}
              className={clsx(
                "relative inline-flex h-6 w-11 items-center rounded-full transition-colors",
                pitrConfig?.enabled ? "bg-blue-500" : "bg-gray-300 dark:bg-neutral-600"
              )}
            >
              <span
                className={clsx(
                  "inline-block h-4 w-4 transform rounded-full bg-white transition-transform",
                  pitrConfig?.enabled ? "translate-x-6" : "translate-x-1"
                )}
              />
            </button>
          </div>
        </div>

        {/* Recovery Window */}
        {pitrConfig?.enabled && (recoveryWindow.earliest || recoveryWindow.latest) && (
          <div className="mt-4 rounded-lg bg-blue-50 border border-blue-100 p-4 dark:bg-blue-900/20 dark:border-blue-800">
            <div className="flex items-center gap-2 text-blue-700 dark:text-blue-300 mb-2">
              <Clock className="h-4 w-4" />
              <span className="font-medium">Recovery Window</span>
            </div>
            <div className="grid grid-cols-2 gap-4 text-sm">
              <div>
                <span className="text-blue-600 dark:text-blue-400">Earliest:</span>
                <p className="font-mono">
                  {recoveryWindow.earliest
                    ? new Date(recoveryWindow.earliest).toLocaleString()
                    : 'N/A'}
                </p>
              </div>
              <div>
                <span className="text-blue-600 dark:text-blue-400">Latest:</span>
                <p className="font-mono">
                  {recoveryWindow.latest
                    ? new Date(recoveryWindow.latest).toLocaleString()
                    : 'Now'}
                </p>
              </div>
            </div>
          </div>
        )}

        {/* PITR Configuration */}
        {pitrConfig?.enabled && (
          <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-4">
            <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400">
                Archive Mode
              </label>
              <select
                value={pitrConfig?.archive_mode || 'on'}
                onChange={(e) => updateConfigMutation.mutate({ archive_mode: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                <option value="off">Off</option>
                <option value="on">On</option>
                <option value="always">Always</option>
              </select>
            </div>

            <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400">
                Storage Type
              </label>
              <select
                value={pitrConfig?.storage_type || 'local'}
                onChange={(e) => updateConfigMutation.mutate({ storage_type: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                <option value="local">Local</option>
                <option value="s3">Amazon S3</option>
                <option value="gcs">Google Cloud Storage</option>
                <option value="azure">Azure Blob</option>
              </select>
            </div>

            <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400">
                WAL Keep Size
              </label>
              <input
                type="text"
                value={pitrConfig?.wal_keep_size || '1GB'}
                onChange={(e) => updateConfigMutation.mutate({ wal_keep_size: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              />
            </div>

            <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400">
                Retention (days)
              </label>
              <input
                type="number"
                value={pitrConfig?.retention_days || 7}
                onChange={(e) => updateConfigMutation.mutate({ retention_days: parseInt(e.target.value) })}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                min={1}
                max={365}
              />
            </div>
          </div>
        )}
      </div>

      {/* WAL Status */}
      {pitrConfig?.enabled && walStatus && (
        <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2 mb-4">
            <Archive className="h-5 w-5" />
            WAL Archiving Status
          </h3>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <div className="rounded-lg bg-gray-50 p-4 dark:bg-neutral-800">
              <span className="text-xs text-gray-500 dark:text-neutral-400">Status</span>
              <p className={clsx(
                "font-medium mt-1",
                walStatus.archive_command_status === 'ok'
                  ? "text-emerald-600"
                  : "text-amber-600"
              )}>
                {walStatus.archive_command_status === 'ok' ? 'Active' : walStatus.archive_command_status}
              </p>
            </div>

            <div className="rounded-lg bg-gray-50 p-4 dark:bg-neutral-800">
              <span className="text-xs text-gray-500 dark:text-neutral-400">Failed Count</span>
              <p className="font-medium mt-1 text-gray-900 dark:text-white">
                {walStatus.failed_count || 0}
              </p>
            </div>

            <div className="rounded-lg bg-gray-50 p-4 dark:bg-neutral-800">
              <span className="text-xs text-gray-500 dark:text-neutral-400">Storage Used</span>
              <p className="font-medium mt-1 text-gray-900 dark:text-white">
                {formatBytes(walStatus.storage_used_bytes)}
              </p>
            </div>

            <div className="rounded-lg bg-gray-50 p-4 dark:bg-neutral-800">
              <span className="text-xs text-gray-500 dark:text-neutral-400">Replay Lag</span>
              <p className="font-medium mt-1 text-gray-900 dark:text-white">
                {formatBytes(walStatus.replay_lag_bytes)}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Restore Points */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Calendar className="h-5 w-5" />
            Restore Points
          </h3>
          <div className="flex gap-2">
            {pitrConfig?.enabled && (
              <button
                onClick={() => setShowCreatePointModal(true)}
                className="flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
              >
                <Plus className="h-4 w-4" />
                Create Point
              </button>
            )}
            <button
              onClick={() => setShowRestoreModal(true)}
              disabled={restorePoints.length === 0 && !pitrConfig?.enabled}
              className="flex items-center gap-1 rounded-lg bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700 disabled:opacity-50"
            >
              <RotateCcw className="h-4 w-4" />
              Restore
            </button>
          </div>
        </div>

        {pointsLoading ? (
          <div className="flex items-center justify-center py-8">
            <RefreshCw className="h-5 w-5 animate-spin text-gray-400" />
          </div>
        ) : restorePoints.length > 0 ? (
          <div className="space-y-2">
            {restorePoints.map((point: RestorePoint) => (
              <div
                key={point.id}
                className={clsx(
                  "flex items-center justify-between rounded-lg border p-4 cursor-pointer transition-colors",
                  selectedRestorePoint?.id === point.id
                    ? "border-blue-500 bg-blue-50 dark:bg-blue-900/20"
                    : "border-gray-200 hover:border-gray-300 dark:border-neutral-700 dark:hover:border-neutral-600"
                )}
                onClick={() => setSelectedRestorePoint(point)}
              >
                <div className="flex items-center gap-3">
                  <div className={clsx(
                    "rounded-lg p-2",
                    point.type === 'backup' && "bg-emerald-100 dark:bg-emerald-900/30",
                    point.type === 'named' && "bg-purple-100 dark:bg-purple-900/30",
                    point.type === 'wal' && "bg-blue-100 dark:bg-blue-900/30"
                  )}>
                    {point.type === 'backup' ? (
                      <Database className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                    ) : point.type === 'named' ? (
                      <Zap className="h-4 w-4 text-purple-600 dark:text-purple-400" />
                    ) : (
                      <Archive className="h-4 w-4 text-blue-600 dark:text-blue-400" />
                    )}
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-gray-900 dark:text-white">
                        {point.name}
                      </span>
                      <span className={clsx(
                        "rounded-full px-2 py-0.5 text-xs font-medium",
                        point.type === 'backup' && "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400",
                        point.type === 'named' && "bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400",
                        point.type === 'wal' && "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
                      )}>
                        {point.type.toUpperCase()}
                      </span>
                      {point.is_consistent && (
                        <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                      )}
                    </div>
                    <div className="flex items-center gap-4 text-xs text-gray-500 dark:text-neutral-400 mt-1">
                      {point.restore_timestamp && (
                        <span className="flex items-center gap-1">
                          <Clock className="h-3 w-3" />
                          {new Date(point.restore_timestamp).toLocaleString()}
                        </span>
                      )}
                      {point.size_bytes && (
                        <span>{formatBytes(point.size_bytes)}</span>
                      )}
                      {point.lsn && (
                        <span className="font-mono">LSN: {point.lsn}</span>
                      )}
                    </div>
                  </div>
                </div>

                <ChevronRight className="h-5 w-5 text-gray-400" />
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-lg border-2 border-dashed border-gray-200 p-8 text-center dark:border-neutral-700">
            <History className="mx-auto h-12 w-12 text-gray-300 dark:text-neutral-600" />
            <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">
              No restore points available
            </p>
            <p className="text-xs text-gray-400">
              {pitrConfig?.enabled
                ? 'Create a backup or named restore point'
                : 'Enable PITR to start creating restore points'}
            </p>
          </div>
        )}
      </div>

      {/* Create Restore Point Modal */}
      {showCreatePointModal && (
        <CreateRestorePointModal
          onClose={() => setShowCreatePointModal(false)}
          onCreate={(name) => createRestorePointMutation.mutate(name)}
          isLoading={createRestorePointMutation.isPending}
        />
      )}

      {/* Restore Modal */}
      {showRestoreModal && (
        <RestoreModal
          onClose={() => setShowRestoreModal(false)}
          onRestore={(data) => restoreMutation.mutate(data)}
          isLoading={restoreMutation.isPending}
          restorePoints={restorePoints}
          selectedPoint={selectedRestorePoint}
          recoveryWindow={recoveryWindow}
          pitrEnabled={pitrConfig?.enabled || false}
        />
      )}
    </div>
  );
}

// Create Restore Point Modal
function CreateRestorePointModal({
  onClose,
  onCreate,
  isLoading
}: {
  onClose: () => void;
  onCreate: (name: string) => void;
  isLoading: boolean;
}) {
  const [name, setName] = useState(`rp_${new Date().toISOString().slice(0, 19).replace(/[:-]/g, '')}`);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="w-full max-w-md rounded-xl bg-white p-6 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">
          Create Restore Point
        </h3>

        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
              Restore Point Name
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              placeholder="my_restore_point"
            />
          </div>

          <div className="rounded-lg bg-blue-50 border border-blue-100 p-4 dark:bg-blue-900/20 dark:border-blue-800">
            <div className="flex items-start gap-2">
              <Info className="h-4 w-4 text-blue-500 mt-0.5" />
              <p className="text-sm text-blue-700 dark:text-blue-300">
                This will create a named restore point using <code className="font-mono">pg_create_restore_point()</code>. 
                You can restore to this exact point in time later.
              </p>
            </div>
          </div>
        </div>

        <div className="flex justify-end gap-3 mt-6">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            Cancel
          </button>
          <button
            onClick={() => onCreate(name)}
            disabled={isLoading || !name.trim()}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {isLoading && <RefreshCw className="h-4 w-4 animate-spin" />}
            Create
          </button>
        </div>
      </div>
    </div>
  );
}

// Restore Modal
function RestoreModal({
  onClose,
  onRestore,
  isLoading,
  restorePoints,
  selectedPoint,
  recoveryWindow,
  pitrEnabled
}: {
  onClose: () => void;
  onRestore: (data: any) => void;
  isLoading: boolean;
  restorePoints: RestorePoint[];
  selectedPoint: RestorePoint | null;
  recoveryWindow: any;
  pitrEnabled: boolean;
}) {
  const [restoreType, setRestoreType] = useState<'point' | 'time' | 'latest'>('point');
  const [targetTime, setTargetTime] = useState('');
  const [selectedPointId, setSelectedPointId] = useState(selectedPoint?.id || '');
  const [createNewCluster, setCreateNewCluster] = useState(false);
  const [newClusterName, setNewClusterName] = useState('');

  const handleRestore = () => {
    const data: any = {
      create_new_cluster: createNewCluster,
      new_cluster_name: createNewCluster ? newClusterName : undefined,
    };

    if (restoreType === 'point' && selectedPointId) {
      const point = restorePoints.find(p => p.id === selectedPointId);
      if (point?.type === 'named') {
        data.restore_type = 'name';
        data.target_name = point.name;
      } else if (point?.lsn) {
        data.restore_type = 'lsn';
        data.target_lsn = point.lsn;
      } else if (point?.restore_timestamp) {
        data.restore_type = 'time';
        data.target_time = point.restore_timestamp;
      }
    } else if (restoreType === 'time' && targetTime) {
      data.restore_type = 'time';
      data.target_time = new Date(targetTime).toISOString();
    } else {
      data.restore_type = 'latest';
    }

    onRestore(data);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="w-full max-w-lg rounded-xl bg-white p-6 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
          <RotateCcw className="h-5 w-5" />
          Point-in-Time Recovery
        </h3>

        <div className="rounded-lg bg-amber-50 border border-amber-200 p-4 mb-4 dark:bg-amber-900/20 dark:border-amber-800">
          <div className="flex items-start gap-2">
            <AlertTriangle className="h-5 w-5 text-amber-500 mt-0.5" />
            <div>
              <p className="font-medium text-amber-800 dark:text-amber-300">
                Warning: This is a destructive operation
              </p>
              <p className="text-sm text-amber-700 dark:text-amber-400">
                Restoring will replace all data after the target point. Consider restoring to a new cluster first.
              </p>
            </div>
          </div>
        </div>

        <div className="space-y-4">
          {/* Restore Type Selection */}
          <div className="space-y-2">
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
              Restore Method
            </label>
            <div className="flex gap-2">
              <button
                onClick={() => setRestoreType('point')}
                className={clsx(
                  "flex-1 rounded-lg border px-3 py-2 text-sm font-medium transition-colors",
                  restoreType === 'point'
                    ? "border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
                    : "border-gray-300 text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300"
                )}
              >
                Restore Point
              </button>
              <button
                onClick={() => setRestoreType('time')}
                disabled={!pitrEnabled}
                className={clsx(
                  "flex-1 rounded-lg border px-3 py-2 text-sm font-medium transition-colors",
                  restoreType === 'time'
                    ? "border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
                    : "border-gray-300 text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300",
                  !pitrEnabled && "opacity-50 cursor-not-allowed"
                )}
              >
                Specific Time
              </button>
              <button
                onClick={() => setRestoreType('latest')}
                className={clsx(
                  "flex-1 rounded-lg border px-3 py-2 text-sm font-medium transition-colors",
                  restoreType === 'latest'
                    ? "border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
                    : "border-gray-300 text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300"
                )}
              >
                Latest
              </button>
            </div>
          </div>

          {/* Restore Point Selection */}
          {restoreType === 'point' && (
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                Select Restore Point
              </label>
              <select
                value={selectedPointId}
                onChange={(e) => setSelectedPointId(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                <option value="">Select a restore point...</option>
                {restorePoints.map((point) => (
                  <option key={point.id} value={point.id}>
                    {point.name} ({point.type}) - {point.restore_timestamp ? new Date(point.restore_timestamp).toLocaleString() : 'N/A'}
                  </option>
                ))}
              </select>
            </div>
          )}

          {/* Time Selection */}
          {restoreType === 'time' && (
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                Target Time
              </label>
              <input
                type="datetime-local"
                value={targetTime}
                onChange={(e) => setTargetTime(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              />
              {recoveryWindow.earliest && recoveryWindow.latest && (
                <p className="mt-1 text-xs text-gray-500">
                  Available: {new Date(recoveryWindow.earliest).toLocaleString()} - {new Date(recoveryWindow.latest).toLocaleString()}
                </p>
              )}
            </div>
          )}

          {/* Create New Cluster Option */}
          <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={createNewCluster}
                onChange={(e) => setCreateNewCluster(e.target.checked)}
                className="rounded border-gray-300"
              />
              <span className="text-sm font-medium text-gray-700 dark:text-neutral-300">
                Restore to new cluster
              </span>
            </label>
            {createNewCluster && (
              <input
                type="text"
                value={newClusterName}
                onChange={(e) => setNewClusterName(e.target.value)}
                placeholder="New cluster name"
                className="mt-2 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              />
            )}
          </div>
        </div>

        <div className="flex justify-end gap-3 mt-6">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            Cancel
          </button>
          <button
            onClick={handleRestore}
            disabled={isLoading || (restoreType === 'point' && !selectedPointId) || (restoreType === 'time' && !targetTime)}
            className="flex items-center gap-2 rounded-lg bg-amber-600 px-4 py-2 text-sm font-medium text-white hover:bg-amber-700 disabled:opacity-50"
          >
            {isLoading && <RefreshCw className="h-4 w-4 animate-spin" />}
            Restore
          </button>
        </div>
      </div>
    </div>
  );
}



























