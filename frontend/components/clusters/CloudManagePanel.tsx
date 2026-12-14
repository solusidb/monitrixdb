"use client";

import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Camera, Loader2, Play, RotateCcw, Server, Square } from 'lucide-react';
import { toast } from 'react-toastify';

interface CloudManagePanelProps {
  clusterId: string;
}

async function postAction(clusterId: string, action: string, body: Record<string, string>) {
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

function defaultSnapshotName(): string {
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\..+/, '').replace('T', '-').toLowerCase();
  return `dbone-${stamp}`;
}

export function CloudManagePanel({ clusterId }: CloudManagePanelProps) {
  const queryClient = useQueryClient();
  const [targetId, setTargetId] = useState('');
  const [rebootId, setRebootId] = useState('');
  const [snapshotId, setSnapshotId] = useState(defaultSnapshotName);

  const { data, isLoading } = useQuery({
    queryKey: ['cloud-activity', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/cloud/activity`);
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || 'Cloud inventory is not available');
      }
      return response.json();
    },
    refetchInterval: (query) => {
      const status = query.state.data?.power?.status;
      return status === 'stopping' || status === 'starting' ? 8000 : false;
    },
  });

  const mutation = useMutation({
    mutationFn: ({ action, body }: { action: string; body: Record<string, string> }) =>
      postAction(clusterId, action, body),
    onSuccess: (payload) => {
      toast.success(payload.message || 'AWS accepted the request.');
      queryClient.invalidateQueries({ queryKey: ['cloud-activity', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['jobs', clusterId] });
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });

  const instances = data?.backup?.instances || [];
  const readers = instances.filter((item: { role?: string }) => item.role === 'reader');
  const aurora = Boolean(data?.backup?.aurora);
  const power = data?.power;
  const powerOperation = power?.operation as 'stop' | 'start' | null | undefined;

  const run = (action: string, body: Record<string, string>, confirmText: string) => {
    if (!window.confirm(confirmText)) return;
    mutation.mutate({ action, body });
  };

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">AWS operations</h3>
      <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
        Failover, reboot, snapshot, and cluster start or stop run through the RDS API with the key stored at import.
        These actions leave the database in AWS. Aurora start and stop apply to the whole cluster.
      </p>
      {isLoading && (
        <div className="mt-4 flex items-center gap-2 text-sm text-gray-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading instances
        </div>
      )}
      {power && (
        <div className="mt-6 rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-900 dark:text-white">
            {powerOperation === 'start' ? <Play className="h-4 w-4 text-emerald-600" /> : <Square className="h-4 w-4 text-rose-600" />}
            {powerOperation === 'start' ? 'Start cluster' : powerOperation === 'stop' ? 'Stop cluster' : 'Cluster power'}
          </div>
          <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">{power.reason}</p>
          <ul className="mt-3 list-disc space-y-1 pl-4 text-xs text-gray-500 dark:text-neutral-400">
            {(power.rules || []).map((rule: string) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
          <button
            type="button"
            disabled={!power.allowed || !powerOperation || mutation.isPending}
            onClick={() => run(
              powerOperation || 'stop',
              {},
              powerOperation === 'start'
                ? 'Start this Aurora cluster? Every instance comes back. The cluster is not recreated.'
                : 'Stop this Aurora cluster? Readers stop first, then the writer. AWS starts it again after 7 days if you do not. The cluster is not deleted.',
            )}
            className={`mt-3 rounded-md px-3 py-2 text-sm font-medium text-white disabled:opacity-50 ${
              powerOperation === 'start' ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-rose-700 hover:bg-rose-800'
            }`}
          >
            {mutation.isPending
              ? 'Working...'
              : powerOperation === 'start'
                ? 'Start cluster'
                : powerOperation === 'stop'
                  ? 'Stop cluster'
                  : power?.status === 'starting'
                    ? 'Starting'
                    : 'Stopping'}
          </button>
        </div>
      )}
      <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-900 dark:text-white">
            <RotateCcw className="h-4 w-4 text-orange-500" />
            Failover
          </div>
          <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
            {readers.length > 0
              ? 'Promote a reader to writer. The cluster endpoint address does not change.'
              : 'This cluster has one instance. Add a reader in AWS before failover is available.'}
          </p>
          <select
            value={targetId}
            onChange={(event) => setTargetId(event.target.value)}
            disabled={!aurora || readers.length === 0 || mutation.isPending}
            className="mt-3 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          >
            <option value="">Let AWS choose the new writer</option>
            {readers.map((item: { id: string }) => (
              <option key={item.id} value={item.id}>{item.id}</option>
            ))}
          </select>
          <button
            type="button"
            disabled={!aurora || readers.length === 0 || mutation.isPending}
            onClick={() => run(
              'failover',
              targetId ? { target_instance_id: targetId } : {},
              'Start Aurora failover? Connections drop briefly. The instance is not deleted.',
            )}
            className="mt-3 w-full rounded-md bg-orange-600 px-3 py-2 text-sm font-medium text-white hover:bg-orange-700 disabled:opacity-50"
          >
            {mutation.isPending ? 'Working...' : 'Start failover'}
          </button>
        </div>

        <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-900 dark:text-white">
            <Server className="h-4 w-4 text-blue-500" />
            Reboot instance
          </div>
          <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
            Reboot one instance. The database record in AWS stays.
          </p>
          <select
            value={rebootId}
            onChange={(event) => setRebootId(event.target.value)}
            disabled={mutation.isPending}
            className="mt-3 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          >
            <option value="">Select an instance</option>
            {instances.map((item: { id: string; role?: string }) => (
              <option key={item.id} value={item.id}>{item.id} ({item.role})</option>
            ))}
          </select>
          <button
            type="button"
            disabled={!rebootId || mutation.isPending}
            onClick={() => run(
              'reboot',
              { instance_id: rebootId },
              `Reboot ${rebootId}? It will be unavailable for a few minutes and will not be deleted.`,
            )}
            className="mt-3 w-full rounded-md bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            Reboot
          </button>
        </div>

        <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
          <div className="flex items-center gap-2 text-sm font-medium text-gray-900 dark:text-white">
            <Camera className="h-4 w-4 text-emerald-500" />
            Manual snapshot
          </div>
          <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
            Create one snapshot in addition to the automated backup window.
          </p>
          <input
            value={snapshotId}
            onChange={(event) => setSnapshotId(event.target.value)}
            disabled={mutation.isPending}
            className="mt-3 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          />
          <button
            type="button"
            disabled={!snapshotId.trim() || mutation.isPending}
            onClick={() => run(
              'snapshot',
              { snapshot_id: snapshotId.trim() },
              `Create snapshot ${snapshotId.trim()}? The database stays online.`,
            )}
            className="mt-3 w-full rounded-md bg-emerald-600 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
          >
            Create snapshot
          </button>
        </div>
      </div>
    </div>
  );
}
