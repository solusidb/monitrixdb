"use client";

import React, { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { Loader2, Activity } from 'lucide-react';
import { QueryAnalyticsHistoryView } from '@/components/clusters/QueryMonitor/QueryAnalyticsHistoryView';

type ClusterRow = {
  id: string;
  name: string;
  engine: string;
  status?: string;
};

type EnginePath = 'postgresql' | 'mysql' | 'redis' | 'clickhouse' | 'mongodb';

function enginePathFor(engine: string): EnginePath | null {
  const e = (engine || '').toLowerCase();
  if (e.includes('postgres') || e.includes('timescale')) return 'postgresql';
  if (
    e === 'mysql' ||
    e === 'mariadb' ||
    e === 'percona' ||
    e.includes('mysql') ||
    e.includes('mariadb') ||
    e.includes('galera')
  ) {
    return 'mysql';
  }
  if (e.startsWith('redis') || e === 'valkey') return 'redis';
  if (e.includes('clickhouse')) return 'clickhouse';
  if (e.includes('mongo')) return 'mongodb';
  return null;
}

export function MonitoringQanSection() {
  const [selectedId, setSelectedId] = useState<string>('');

  const { data, isLoading, error } = useQuery<{ clusters: ClusterRow[] }>({
    queryKey: ['clusters-for-qan'],
    queryFn: async () => {
      const res = await fetch('/api/clusters');
      if (!res.ok) throw new Error('Failed to load clusters');
      const body = await res.json();
      const list: ClusterRow[] = Array.isArray(body)
        ? body
        : body.clusters || body.items || [];
      return { clusters: list };
    },
  });

  const qanClusters = useMemo(() => {
    return (data?.clusters || []).filter((c) => enginePathFor(c.engine) != null);
  }, [data]);

  useEffect(() => {
    if (!selectedId && qanClusters.length > 0) {
      setSelectedId(qanClusters[0].id);
    }
  }, [qanClusters, selectedId]);

  const selected = qanClusters.find((c) => c.id === selectedId) || null;
  const enginePath = selected ? enginePathFor(selected.engine) : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold text-gray-900 dark:text-white">
            <Activity className="h-5 w-5" />
            Query Analytics (QAN)
          </h2>
          <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
            Continuous digests for PostgreSQL, MySQL/MariaDB, Redis, ClickHouse, and MongoDB.
            Pick a cluster to inspect load over a time range.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-sm text-gray-600 dark:text-neutral-400">Cluster</label>
          <select
            value={selectedId}
            onChange={(e) => setSelectedId(e.target.value)}
            disabled={isLoading || qanClusters.length === 0}
            className="min-w-[220px] rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
          >
            {qanClusters.length === 0 && <option value="">No eligible clusters</option>}
            {qanClusters.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.engine}
                {c.status ? ` · ${c.status}` : ''})
              </option>
            ))}
          </select>
          {selected && (
            <Link
              href={`/clusters/${selected.id}?tab=query-monitor`}
              className="text-sm text-blue-600 hover:underline dark:text-blue-400"
            >
              Open cluster
            </Link>
          )}
        </div>
      </div>

      {isLoading && (
        <div className="flex items-center gap-2 text-sm text-gray-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading clusters…
        </div>
      )}

      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
          {(error as Error).message}
        </div>
      )}

      {!isLoading && qanClusters.length === 0 && (
        <div className="rounded-xl border border-dashed border-gray-300 bg-gray-50 px-4 py-8 text-center text-sm text-gray-600 dark:border-neutral-700 dark:bg-neutral-900/40 dark:text-neutral-400">
          No eligible clusters yet. Provision a supported database cluster, then return here for QAN
          history.
        </div>
      )}

      {selected && enginePath && (
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <QueryAnalyticsHistoryView clusterId={selected.id} enginePath={enginePath} />
        </div>
      )}
    </div>
  );
}
