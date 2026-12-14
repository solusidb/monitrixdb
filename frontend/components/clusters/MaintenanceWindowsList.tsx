"use client";
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'react-toastify';

type WindowItem = {
  id: string;
  title: string;
  window_start: string;
  window_end: string;
  state: string;
  silences_alerts?: boolean;
};

export function MaintenanceWindowsList({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const { data, isLoading } = useQuery({
    queryKey: ['maintenance-windows', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance-windows`);
      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail || 'Failed to load maintenance windows');
      return (json.windows || []) as WindowItem[];
    },
  });

  const cancelMutation = useMutation({
    mutationFn: async (jobId: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance-windows/${jobId}`, { method: 'DELETE' });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json?.detail || 'Failed to cancel window');
      return json;
    },
    onSuccess: () => {
      toast.success('Maintenance window cancelled. Alerts can fire again.');
      queryClient.invalidateQueries({ queryKey: ['maintenance-windows', clusterId] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const windows = (data || []).filter((item) => item.state !== 'ended');
  if (isLoading) return <p className="text-sm text-gray-500">Loading windows…</p>;
  if (windows.length === 0) {
    return (
      <p className="text-sm text-gray-500 dark:text-neutral-400">
        No upcoming or active windows. While a window is active, alerts for this cluster are silenced.
      </p>
    );
  }

  return (
    <ul className="space-y-2">
      {windows.map((item) => (
        <li key={item.id} className="flex items-start justify-between gap-3 rounded-md border px-3 py-2 text-sm dark:border-neutral-700">
          <div>
            <div className="font-medium text-gray-900 dark:text-white">{item.title}</div>
            <div className="text-xs text-gray-500">
              {new Date(item.window_start).toLocaleString()} — {new Date(item.window_end).toLocaleString()}
            </div>
            <div className="text-xs">
              {item.state === 'active' ? 'Active — alerts silenced' : item.state}
            </div>
          </div>
          {item.state !== 'cancelled' && (
            <button
              type="button"
              onClick={() => cancelMutation.mutate(item.id)}
              className="text-xs text-red-600 hover:underline"
            >
              Cancel
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}
