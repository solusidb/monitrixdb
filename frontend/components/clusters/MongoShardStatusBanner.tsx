"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { AlertCircle, Loader2, RefreshCw, Layers } from "lucide-react";

export function MongoShardStatusBanner({ clusterId }: { clusterId: string }) {
  const { data, isLoading, error, refetch, isFetching } = useQuery<{
    shards?: Array<{ _id?: string; host?: string; state?: number }>;
    ok?: number;
  }>({
    queryKey: ["mongodb-shard-status", clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/mongodb/shard-status`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || "Failed to load shard status");
      }
      return res.json();
    },
    refetchInterval: 30000,
    staleTime: 10000,
  });

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-900">
      <div className="mb-3 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Layers className="h-4 w-4 text-gray-500" />
          <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Shard map</h4>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          className="inline-flex items-center gap-1 rounded-md border border-gray-200 px-2 py-1 text-xs dark:border-neutral-700"
        >
          {isFetching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
          Refresh
        </button>
      </div>
      {isLoading && (
        <div className="flex items-center gap-2 text-xs text-gray-500">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading shards…
        </div>
      )}
      {error && (
        <div className="flex items-start gap-2 text-xs text-rose-700 dark:text-rose-300">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{error instanceof Error ? error.message : "Failed to load"}</span>
        </div>
      )}
      {data && (
        <div className="space-y-1.5">
          {(data.shards || []).length === 0 && (
            <p className="text-xs text-gray-500">No shards reported yet.</p>
          )}
          {(data.shards || []).map((s) => (
            <div
              key={String(s._id || s.host)}
              className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-gray-50 px-2.5 py-1.5 text-xs dark:bg-neutral-800"
            >
              <span className="font-medium text-gray-900 dark:text-white">{s._id || "shard"}</span>
              <code className="text-[11px] text-gray-600 dark:text-neutral-300">{s.host || "—"}</code>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
