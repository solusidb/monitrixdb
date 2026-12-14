"use client";
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, Puzzle, Trash2 } from 'lucide-react';
import { toast } from 'react-toastify';

type PluginRow = {
  name: string;
  status?: string;
  type?: string;
  library?: string;
  license?: string;
};

export function MySQLPluginsPanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [library, setLibrary] = useState('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['mysql-plugins', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/mysql/plugins`);
      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail || json?.error || 'Failed to load plugins');
      return (json.plugins || []) as PluginRow[];
    },
  });

  const installMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/mysql/plugins`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), library: library.trim() || undefined }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail || json?.error || 'Install failed');
      return json;
    },
    onSuccess: () => {
      toast.success('Plugin installed');
      setName('');
      setLibrary('');
      queryClient.invalidateQueries({ queryKey: ['mysql-plugins', clusterId] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const uninstallMutation = useMutation({
    mutationFn: async (pluginName: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/mysql/plugins/${encodeURIComponent(pluginName)}`, {
        method: 'DELETE',
      });
      const json = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(json?.detail || json?.error || 'Uninstall failed');
      return json;
    },
    onSuccess: () => {
      toast.success('Plugin uninstalled');
      queryClient.invalidateQueries({ queryKey: ['mysql-plugins', clusterId] });
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const plugins = data || [];

  return (
    <div id="mysql-plugins-panel" className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Puzzle className="h-5 w-5 text-gray-500" />
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Plugins & modules</h3>
        </div>
        <button onClick={() => refetch()} className="text-sm text-blue-600 hover:underline">Refresh</button>
      </div>
      <p className="mb-4 text-sm text-gray-500 dark:text-neutral-400">
        Installed MySQL plugins from SHOW PLUGINS. Install requires the shared library on the primary node.
      </p>

      <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-3">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Plugin name"
          className="rounded-md border px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
        />
        <input
          value={library}
          onChange={(e) => setLibrary(e.target.value)}
          placeholder="Library (optional, e.g. ha_example.so)"
          className="rounded-md border px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
        />
        <button
          onClick={() => installMutation.mutate()}
          disabled={!name.trim() || installMutation.isPending}
          className="rounded-md bg-brand px-3 py-2 text-sm text-white disabled:opacity-50"
        >
          {installMutation.isPending ? 'Installing…' : 'Install plugin'}
        </button>
      </div>

      {isLoading && <div className="flex items-center gap-2 text-sm text-gray-500"><Loader2 className="h-4 w-4 animate-spin" /> Loading plugins…</div>}
      {error && <p className="text-sm text-red-600">{(error as Error).message}</p>}

      {!isLoading && plugins.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-xs uppercase text-gray-500 dark:border-neutral-800">
                <th className="py-2">Name</th>
                <th>Status</th>
                <th>Type</th>
                <th>Library</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {plugins.map((plugin) => (
                <tr key={plugin.name} className="border-b dark:border-neutral-800">
                  <td className="py-2 font-medium">{plugin.name}</td>
                  <td>{plugin.status || '—'}</td>
                  <td>{plugin.type || '—'}</td>
                  <td className="font-mono text-xs">{plugin.library || 'built-in'}</td>
                  <td className="text-right">
                    {plugin.library ? (
                      <button
                        onClick={() => {
                          if (confirm(`Uninstall plugin ${plugin.name}?`)) uninstallMutation.mutate(plugin.name);
                        }}
                        className="rounded p-1 text-red-600 hover:bg-red-50"
                        title="Uninstall"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
