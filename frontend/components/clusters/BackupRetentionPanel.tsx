"use client";
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'react-toastify';

export function BackupRetentionPanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [days, setDays] = useState(31);
  const [count, setCount] = useState('');

  const { data } = useQuery({
    queryKey: ['backup-retention', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/backups/retention`);
      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail || 'Failed to load retention');
      return json.retention_policy || {};
    },
  });

  useEffect(() => {
    if (!data) return;
    if (data.retention_days) setDays(Number(data.retention_days));
    setCount(data.retention_count != null ? String(data.retention_count) : '');
  }, [data]);

  const saveMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/backups/retention`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          retention_days: days,
          retention_count: count ? Number(count) : null,
        }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail || 'Failed to save retention');
      return json;
    },
    onSuccess: () => {
      toast.success('Retention policy saved');
      queryClient.invalidateQueries({ queryKey: ['backup-retention', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['backup-plans', clusterId] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const applyMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/backups/retention/apply`, { method: 'POST' });
      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail || 'Failed to apply retention');
      return json;
    },
    onSuccess: (json) => {
      toast.success(`Removed ${json.deleted_count ?? 0} backup record(s)`);
      queryClient.invalidateQueries({ queryKey: ['backup-runs', clusterId] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Retention</h3>
      <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
        Applies to scheduled backups on this cluster. Redis uses its own retention tab.
      </p>
      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
        <label className="text-sm">
          <span className="mb-1 block text-gray-600 dark:text-neutral-400">Keep backups (days)</span>
          <input
            type="number"
            min={1}
            value={days}
            onChange={(e) => setDays(Number(e.target.value) || 1)}
            className="w-full rounded-md border px-3 py-2 dark:border-neutral-700 dark:bg-neutral-800"
          />
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-gray-600 dark:text-neutral-400">Max backup count (optional)</span>
          <input
            type="number"
            min={1}
            value={count}
            onChange={(e) => setCount(e.target.value)}
            placeholder="No extra limit"
            className="w-full rounded-md border px-3 py-2 dark:border-neutral-700 dark:bg-neutral-800"
          />
        </label>
        <div className="flex items-end gap-2">
          <button
            onClick={() => saveMutation.mutate()}
            disabled={saveMutation.isPending}
            className="rounded-md bg-brand px-3 py-2 text-sm text-white disabled:opacity-50"
          >
            {saveMutation.isPending ? 'Saving…' : 'Save'}
          </button>
          <button
            onClick={() => {
              if (confirm('Delete backup records older than the retention policy?')) applyMutation.mutate();
            }}
            disabled={applyMutation.isPending}
            className="rounded-md border px-3 py-2 text-sm disabled:opacity-50 dark:border-neutral-700"
          >
            {applyMutation.isPending ? 'Applying…' : 'Apply now'}
          </button>
        </div>
      </div>
    </div>
  );
}
