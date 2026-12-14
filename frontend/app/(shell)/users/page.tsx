"use client";
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { UserSecurityManagementPanel } from '@/components/clusters/UserSecurityManagementPanel';

type ClusterOption = {
  id: string;
  name: string;
  engine: string;
  status?: string;
};

export default function UsersPage() {
  const [clusterId, setClusterId] = useState('');

  const { data, isLoading, error } = useQuery({
    queryKey: ['clusters-for-users'],
    queryFn: async () => {
      const res = await fetch('/api/clusters');
      const json = await res.json();
      if (!res.ok) throw new Error(json?.detail || 'Failed to load clusters');
      const list = Array.isArray(json) ? json : json?.clusters;
      return (Array.isArray(list) ? list : []) as ClusterOption[];
    },
  });

  const clusters = (data || []).filter((c) => {
    const engine = (c.engine || '').toLowerCase();
    return engine.includes('postgres') || engine.includes('mysql') || engine.includes('maria') || engine.includes('percona') || engine.includes('timescale');
  });
  const selected = clusterId || clusters[0]?.id || '';

  return (
    <main className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Database users</h1>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          Create users, reset passwords, grant roles, and remove accounts on a cluster.
        </p>
      </header>

      {isLoading && <p className="text-sm text-gray-500">Loading clusters…</p>}
      {error && <p className="text-sm text-red-600">{(error as Error).message}</p>}

      {!isLoading && clusters.length === 0 && (
        <section className="rounded-xl border p-6 text-sm text-gray-500 dark:border-neutral-800">
          No PostgreSQL or MySQL cluster is available yet. Create or import one first.
        </section>
      )}

      {clusters.length > 0 && (
        <>
          <label className="block max-w-md text-sm">
            <span className="mb-1 block text-gray-600 dark:text-neutral-400">Cluster</span>
            <select
              value={selected}
              onChange={(e) => setClusterId(e.target.value)}
              className="w-full rounded-md border p-2 dark:border-neutral-700 dark:bg-neutral-800"
            >
              {clusters.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.engine})
                </option>
              ))}
            </select>
          </label>
          {selected && <UserSecurityManagementPanel clusterId={selected} />}
        </>
      )}
    </main>
  );
}
