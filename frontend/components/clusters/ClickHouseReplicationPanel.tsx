'use client';

import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  ArrowUpDown,
  Server,
  RefreshCw,
  Loader2,
  ExternalLink,
  Database,
  AlertCircle,
} from 'lucide-react';

interface ClickHouseReplicationPanelProps {
  clusterId: string;
  onOpenNodesTab?: () => void;
  onOpenQueryTab?: () => void;
}

function runQuery(clusterId: string, database: string, sql: string) {
  return fetch(`/api/clusters/${clusterId}/query/execute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      database,
      sql,
      timeout_seconds: 30,
      max_rows: 5000,
    }),
  }).then(async (res) => {
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || data?.error?.message || 'Query failed');
    return data as { columns: string[]; rows: Record<string, unknown>[] };
  });
}

const REPLICAS_SQL = `SELECT database, table, is_leader, is_readonly, queue_size, total_replicas, active_replicas, absolute_delay FROM system.replicas ORDER BY database, table`;

export function ClickHouseReplicationPanel({
  clusterId,
  onOpenNodesTab,
  onOpenQueryTab,
}: ClickHouseReplicationPanelProps) {
  const {
    data: replicasData,
    isLoading: replicasLoading,
    isError: replicasError,
    error: replicasErr,
    refetch: refetchReplicas,
  } = useQuery({
    queryKey: ['clickhouse-replicas', clusterId],
    queryFn: () => runQuery(clusterId, 'system', REPLICAS_SQL),
    retry: 1,
  });

  const replicasRows = replicasData?.rows ?? [];
  const replicasColumns = replicasData?.columns ?? [];

  return (
    <div className="space-y-6">
      {/* Overview */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <ArrowUpDown className="h-4 w-4" />
            Replicated MergeTree
          </h3>
          <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
            Replication is handled internally with <strong>ReplicatedMergeTree</strong> (or ReplicatedReplacingMergeTree, etc.). Configure the replication path and replica name at table creation. Cluster topology is defined in server config and in ClickHouse Keeper/ZooKeeper.
          </p>
        </div>
        <div className="p-4 space-y-4">
          <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
            <h4 className="text-xs font-medium text-gray-700 dark:text-neutral-300 mb-2">Example: create a replicated table</h4>
            <pre className="text-xs bg-gray-50 dark:bg-neutral-800 rounded p-3 overflow-x-auto text-gray-800 dark:text-neutral-200">
{`CREATE TABLE my_db.my_table (
  date Date,
  id UInt32,
  value String
) ENGINE = ReplicatedMergeTree(
  '/clickhouse/tables/{shard}/my_table',
  '{replica}'
)
ORDER BY (date, id);`}
            </pre>
            <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
              Replace <code className="rounded bg-gray-100 dark:bg-neutral-700 px-1">&#123;shard&#125;</code> and <code className="rounded bg-gray-100 dark:bg-neutral-700 px-1">&#123;replica&#125;</code> with macros from your cluster config, or literal paths.
            </p>
            {onOpenQueryTab && (
              <button
                type="button"
                onClick={onOpenQueryTab}
                className="mt-3 inline-flex items-center gap-2 rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
              >
                <ExternalLink className="h-3.5 w-3.5" /> Open SQL Editor
              </button>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            {onOpenNodesTab && (
              <button
                type="button"
                onClick={onOpenNodesTab}
                className="inline-flex items-center gap-2 rounded border border-gray-300 bg-white px-3 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
              >
                <Server className="h-3.5 w-3.5" /> Nodes tab
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Replicas status (system.replicas) */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Database className="h-4 w-4" />
            Replicated tables (system.replicas)
          </h3>
          <button
            type="button"
            onClick={() => refetchReplicas()}
            disabled={replicasLoading}
            className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
          >
            {replicasLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            Refresh
          </button>
        </div>
        {replicasLoading ? (
          <div className="flex justify-center py-8">
            <Loader2 className="h-6 w-6 animate-spin text-amber-500" />
          </div>
        ) : replicasError ? (
          <div className="px-4 py-6 text-center">
            <p className="text-sm text-red-600 dark:text-red-400">
              {(replicasErr as Error)?.message || 'Failed to load replicas'}
            </p>
            <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
              Ensure the cluster uses ReplicatedMergeTree and ClickHouse Keeper or ZooKeeper. Single-node clusters have no replicas.
            </p>
            <button
              type="button"
              onClick={() => refetchReplicas()}
              className="mt-2 rounded border border-gray-300 bg-white px-3 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            >
              Retry
            </button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
              <thead className="bg-gray-50 dark:bg-neutral-800">
                <tr>
                  {replicasColumns.map((col) => (
                    <th
                      key={col}
                      className="px-4 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300 whitespace-nowrap"
                    >
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                {replicasRows.map((row: Record<string, unknown>, i) => (
                  <tr key={i}>
                    {replicasColumns.map((col) => (
                      <td
                        key={col}
                        className={`px-4 py-2 text-sm whitespace-nowrap ${
                          col === 'is_leader' && row[col] === 1
                            ? 'text-amber-600 dark:text-amber-400 font-medium'
                            : col === 'absolute_delay' && row[col] != null && Number(row[col]) > 0
                              ? 'text-orange-600 dark:text-orange-400'
                              : 'text-gray-900 dark:text-neutral-200'
                        }`}
                      >
                        {row[col] != null ? String(row[col]) : '—'}
                      </td>
                    ))}
                  </tr>
                ))}
                {replicasRows.length === 0 && (
                  <tr>
                    <td
                      colSpan={replicasColumns.length || 1}
                      className="px-4 py-6 text-center text-sm text-gray-500 dark:text-neutral-400"
                    >
                      No replicated tables on this node. Create tables with Engine = ReplicatedMergeTree(...) to use replication.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Config note */}
      <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-900/20 flex items-start gap-3">
        <AlertCircle className="h-4 w-4 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
        <div>
          <p className="text-xs text-amber-800 dark:text-amber-200">
            Cluster topology (shards and replicas) is defined in <strong>config.xml</strong> or <strong>config.d</strong> (e.g. <code className="rounded bg-amber-100 dark:bg-amber-900/40 px-1">&lt;remote_servers&gt;</code>, <code className="rounded bg-amber-100 dark:bg-amber-900/40 px-1">&lt;macros&gt;</code>). Use the <strong>Nodes</strong> tab to see cluster nodes; replication metadata is stored in ClickHouse Keeper or ZooKeeper.
          </p>
          {onOpenNodesTab && (
            <button
              type="button"
              onClick={onOpenNodesTab}
              className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-amber-800 dark:text-amber-200 hover:underline"
            >
              <ExternalLink className="h-3 w-3" /> Open Nodes tab
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
