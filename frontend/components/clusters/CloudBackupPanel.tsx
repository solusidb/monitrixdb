'use client';

import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Camera, Copy, Loader2, RotateCcw, Shield, Trash2 } from 'lucide-react';
import { toast } from 'react-toastify';
import { LogicalSqlBackupPanel } from '@/components/clusters/LogicalSqlBackupPanel';

interface CloudBackupPanelProps {
  clusterId: string;
}

interface SnapshotRow {
  id: string;
  type?: string;
  status?: string;
  created_at?: string;
  encrypted?: boolean;
  percent_progress?: number;
}

function formatBytes(value?: number | null): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '-';
  let size = value;
  for (const unit of ['B', 'KiB', 'MiB', 'GiB', 'TiB']) {
    if (size < 1024 || unit === 'TiB') return `${size.toFixed(1)} ${unit}`;
    size /= 1024;
  }
  return `${size.toFixed(1)} TiB`;
}

function defaultSnapshotName(): string {
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\..+/, '').replace('T', '-').toLowerCase();
  return `dbone-${stamp}`;
}

async function postAction(clusterId: string, action: string, body: Record<string, unknown>) {
  const response = await fetch(`/api/clusters/${clusterId}/cloud/${action}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = payload.detail || payload.error?.message || payload.message;
    throw new Error(typeof detail === 'string' ? detail : 'The AWS request failed.');
  }
  return payload;
}

export function CloudBackupPanel({ clusterId }: CloudBackupPanelProps) {
  const queryClient = useQueryClient();
  const [retention, setRetention] = useState('');
  const [backupWindow, setBackupWindow] = useState('');
  const [settingsReady, setSettingsReady] = useState(false);
  const [snapshotId, setSnapshotId] = useState(defaultSnapshotName);
  const [copySource, setCopySource] = useState('');
  const [copyTarget, setCopyTarget] = useState('');
  const [restoreMode, setRestoreMode] = useState<'latest' | 'time' | 'snapshot'>('latest');
  const [restoreTime, setRestoreTime] = useState('');
  const [restoreSnapshot, setRestoreSnapshot] = useState('');
  const [newClusterId, setNewClusterId] = useState('');

  const activity = useQuery({
    queryKey: ['cloud-activity', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/cloud/activity`);
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || body.message || 'Cloud inventory is not available');
      }
      return response.json();
    },
    refetchInterval: 60000,
  });

  const snapshotsQuery = useQuery({
    queryKey: ['cloud-snapshots', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/cloud/snapshots`);
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(body.detail || 'Snapshots are not available');
      }
      return body as { snapshots?: SnapshotRow[] };
    },
    refetchInterval: 15000,
  });

  const backup = activity.data?.backup || {};
  useEffect(() => {
    if (!activity.data?.backup || settingsReady) return;
    setRetention(backup.backup_retention_days != null ? String(backup.backup_retention_days) : '7');
    setBackupWindow(backup.backup_window || '');
    setSettingsReady(true);
  }, [activity.data, backup.backup_retention_days, backup.backup_window, settingsReady]);

  const mutation = useMutation({
    mutationFn: ({ action, body }: { action: string; body: Record<string, unknown> }) =>
      postAction(clusterId, action, body),
    onSuccess: (payload) => {
      toast.success(payload.message || 'AWS accepted the request.');
      queryClient.invalidateQueries({ queryKey: ['cloud-activity', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['cloud-snapshots', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['jobs', clusterId] });
      setCopySource('');
      setCopyTarget('');
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });

  const run = (action: string, body: Record<string, unknown>, confirmText: string) => {
    if (!window.confirm(confirmText)) return;
    mutation.mutate({ action, body });
  };

  if (activity.isLoading) {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-500 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-400">
        <Loader2 className="h-4 w-4 animate-spin" />
        Reading RDS backup inventory
      </div>
    );
  }

  if (activity.error || activity.data?.status === 'error' || activity.data?.status === 'needs_credentials') {
    return (
      <div className="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-600 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-300">
        {activity.data?.message || (activity.error instanceof Error ? activity.error.message : 'CloudWatch key was not included when this cluster was imported.')}
      </div>
    );
  }

  const snapshots = snapshotsQuery.data?.snapshots || [];
  const availableSnapshots = snapshots.filter((item) => (item.status || '').toLowerCase() === 'available');

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-start gap-3">
          <Shield className="mt-0.5 h-5 w-5 text-blue-600 dark:text-blue-400" />
          <div>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white">AWS backups</h2>
            <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
              This is the incremental backup. Aurora continuously stores changes and can restore any second between the earliest and latest restorable time. Retention is how long that history is kept. The backup window is when the daily snapshot is taken. Manual snapshots, copy, and restore follow the RDS console. Restore creates a new cluster. This cluster is not deleted.
            </p>
          </div>
        </div>
        <dl className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <dt className="text-xs uppercase tracking-wide text-gray-500 dark:text-neutral-400">Latest restorable time</dt>
            <dd className="mt-1 text-sm font-medium text-gray-900 dark:text-white">
              {backup.latest_restorable_time ? new Date(backup.latest_restorable_time).toLocaleString() : '-'}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-gray-500 dark:text-neutral-400">Earliest restorable time</dt>
            <dd className="mt-1 text-sm font-medium text-gray-900 dark:text-white">
              {backup.earliest_restorable_time ? new Date(backup.earliest_restorable_time).toLocaleString() : '-'}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-wide text-gray-500 dark:text-neutral-400">Encryption</dt>
            <dd className="mt-1 text-sm font-medium text-gray-900 dark:text-white">{backup.storage_encrypted ? 'Enabled' : 'Off'}</dd>
          </div>
        </dl>
        <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-[8rem_12rem_auto] sm:items-end">
          <label className="block text-sm text-gray-700 dark:text-neutral-300">
            Retention (days)
            <input
              type="number"
              min={1}
              max={35}
              value={retention}
              onChange={(event) => setRetention(event.target.value)}
              className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
          </label>
          <label className="block text-sm text-gray-700 dark:text-neutral-300">
            Backup window (UTC)
            <input
              value={backupWindow}
              onChange={(event) => setBackupWindow(event.target.value)}
              placeholder="08:34-09:04"
              className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
          </label>
          <button
            type="button"
            disabled={mutation.isPending || !retention || !backupWindow}
            onClick={() => run(
              'backup-settings',
              { retention_days: Number(retention), backup_window: backupWindow.trim() },
              `Change automated backups to ${retention} days, window ${backupWindow.trim()} UTC? The cluster stays in AWS. Aurora retention cannot be turned off.`,
            )}
            className="rounded-md bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            Save backup settings
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2">
          <Camera className="h-4 w-4 text-emerald-500" />
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Take snapshot</h3>
        </div>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          A manual snapshot is kept until you delete it. The database stays online.
        </p>
        <div className="mt-4 flex flex-col gap-3 sm:flex-row">
          <input
            value={snapshotId}
            onChange={(event) => setSnapshotId(event.target.value)}
            className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          />
          <button
            type="button"
            disabled={mutation.isPending || !snapshotId.trim()}
            onClick={() => run(
              'snapshot',
              { snapshot_id: snapshotId.trim() },
              `Create snapshot ${snapshotId.trim()}? The database stays online and is not deleted.`,
            )}
            className="rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
          >
            Create snapshot
          </button>
        </div>
      </div>

      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
        <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Snapshots</h3>
          <p className="mt-0.5 text-sm text-gray-500 dark:text-neutral-400">
            Automated snapshots expire with the retention window. Delete and copy apply to snapshots of this cluster.
          </p>
        </div>
        {snapshotsQuery.isLoading ? (
          <div className="flex items-center gap-2 px-6 py-4 text-sm text-gray-500">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading snapshots
          </div>
        ) : snapshotsQuery.error ? (
          <div className="px-6 py-4 text-sm text-red-700 dark:text-red-300">
            {snapshotsQuery.error instanceof Error ? snapshotsQuery.error.message : 'Snapshots are not available'}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 bg-gray-50 dark:border-neutral-800 dark:bg-neutral-800/50">
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Snapshot</th>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Type</th>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Status</th>
                  <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Created</th>
                  <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-neutral-800">
                {snapshots.length === 0 && (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-sm text-gray-500 dark:text-neutral-400">
                      No snapshots yet. Automated backups appear here after the first backup window.
                    </td>
                  </tr>
                )}
                {snapshots.map((item) => {
                  const manual = (item.type || '').toLowerCase() === 'manual';
                  const available = (item.status || '').toLowerCase() === 'available';
                  return (
                    <tr key={item.id}>
                      <td className="px-4 py-3 text-sm text-gray-900 dark:text-white">{item.id}</td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">{item.type || '-'}</td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                        {item.status || '-'}
                        {typeof item.percent_progress === 'number' && item.percent_progress < 100 ? ` ${item.percent_progress}%` : ''}
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                        {item.created_at ? new Date(item.created_at).toLocaleString() : '-'}
                      </td>
                      <td className="px-4 py-3 text-right text-sm">
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            disabled={!available || mutation.isPending}
                            onClick={() => {
                              setCopySource(item.id);
                              setCopyTarget(`${item.id}-copy`.replace(/[^A-Za-z0-9-]/g, '-').slice(0, 200));
                              setRestoreSnapshot(item.id);
                            }}
                            className="inline-flex items-center gap-1 rounded border border-gray-300 px-2 py-1 text-xs dark:border-neutral-600 disabled:opacity-40"
                          >
                            <Copy className="h-3 w-3" /> Copy
                          </button>
                          <button
                            type="button"
                            disabled={!manual || mutation.isPending}
                            title={manual ? 'Delete this manual snapshot' : 'Automated backups are removed by the retention window'}
                            onClick={() => run(
                              'snapshots/delete',
                              { snapshot_id: item.id },
                              `Delete manual snapshot ${item.id}? The database and automated backups stay in AWS.`,
                            )}
                            className="inline-flex items-center gap-1 rounded border border-red-300 px-2 py-1 text-xs text-red-700 disabled:opacity-40 dark:border-red-900 dark:text-red-300"
                          >
                            <Trash2 className="h-3 w-3" /> Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {copySource && (
          <div className="flex flex-col gap-3 border-t border-gray-200 px-6 py-4 sm:flex-row sm:items-center dark:border-neutral-800">
            <span className="text-sm text-gray-600 dark:text-neutral-300">Copy {copySource} to</span>
            <input
              value={copyTarget}
              onChange={(event) => setCopyTarget(event.target.value)}
              className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
            <button
              type="button"
              disabled={mutation.isPending || !copyTarget.trim()}
              onClick={() => run(
                'snapshots/copy',
                { source_snapshot_id: copySource, target_snapshot_id: copyTarget.trim() },
                `Copy ${copySource} to ${copyTarget.trim()} in the same region? The database stays online.`,
              )}
              className="rounded-md bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              Start copy
            </button>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2">
          <RotateCcw className="h-4 w-4 text-amber-500" />
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Restore to a new cluster</h3>
        </div>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          Restore uses the continuous backup above, or a snapshot. AWS creates a separate billed Aurora cluster and one writer. {backup.cluster_identifier || 'This cluster'} is not replaced and is not deleted. The new cluster is not added to this dashboard. Deletion protection on it is off.
        </p>
        <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-2">
          <label className="block text-sm text-gray-700 dark:text-neutral-300">
            New cluster name
            <input
              value={newClusterId}
              onChange={(event) => setNewClusterId(event.target.value)}
              placeholder="database-1-restore"
              className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
          </label>
          <label className="block text-sm text-gray-700 dark:text-neutral-300">
            Restore from
            <select
              value={restoreMode}
              onChange={(event) => setRestoreMode(event.target.value as 'latest' | 'time' | 'snapshot')}
              className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            >
              <option value="latest">Latest restorable time</option>
              <option value="time">Point in time</option>
              <option value="snapshot">Snapshot</option>
            </select>
          </label>
          {restoreMode === 'time' && (
            <label className="block text-sm text-gray-700 dark:text-neutral-300">
              Time
              <input
                type="datetime-local"
                value={restoreTime}
                onChange={(event) => setRestoreTime(event.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              />
            </label>
          )}
          {restoreMode === 'snapshot' && (
            <label className="block text-sm text-gray-700 dark:text-neutral-300">
              Snapshot
              <select
                value={restoreSnapshot}
                onChange={(event) => setRestoreSnapshot(event.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              >
                <option value="">Select a snapshot</option>
                {availableSnapshots.map((item) => (
                  <option key={item.id} value={item.id}>{item.id}</option>
                ))}
              </select>
            </label>
          )}
        </div>
        <button
          type="button"
          disabled={mutation.isPending || !newClusterId.trim() || (restoreMode === 'snapshot' && !restoreSnapshot) || (restoreMode === 'time' && !restoreTime)}
          onClick={() => {
            const body: Record<string, unknown> = { new_cluster_id: newClusterId.trim() };
            if (restoreMode === 'snapshot') body.snapshot_id = restoreSnapshot;
            if (restoreMode === 'latest') body.use_latest = true;
            if (restoreMode === 'time') body.restore_time = new Date(restoreTime).toISOString();
            run(
              'restore',
              body,
              `Create a new Aurora cluster named ${newClusterId.trim()}? It is billed separately. ${backup.cluster_identifier || 'The current cluster'} is not changed or deleted.`,
            );
          }}
          className="mt-4 rounded-md bg-amber-600 px-4 py-2 text-sm font-medium text-white hover:bg-amber-700 disabled:opacity-50"
        >
          Restore
        </button>
        <p className="mt-3 text-xs text-gray-500 dark:text-neutral-400">
          Volume {formatBytes(backup.volume_bytes)}. Engine {backup.engine} {backup.engine_version}. Region {backup.region}.
        </p>
      </div>

      <LogicalSqlBackupPanel clusterId={clusterId} />
    </div>
  );
}
