"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, AlertCircle, Loader2, RefreshCw, Server } from "lucide-react";

interface ElasticsearchOverviewPanelProps {
  clusterId: string;
  endpoints?: Record<string, unknown> | null;
  nodes?: Array<{ ip?: string; hostname?: string; role?: string }>;
  engine?: string;
}

interface EsHealthResponse {
  status?: string;
  cluster_name?: string;
  number_of_nodes?: number;
  number_of_data_nodes?: number;
  active_primary_shards?: number;
  active_shards?: number;
  relocating_shards?: number;
  initializing_shards?: number;
  unassigned_shards?: number;
  nodes?: Array<Record<string, unknown>>;
}

const statusTone = (status?: string) => {
  const s = (status || "").toLowerCase();
  if (s === "green") return "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200";
  if (s === "yellow") return "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200";
  if (s === "red") return "bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-200";
  return "bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-neutral-200";
};

export function ElasticsearchOverviewPanel({
  clusterId,
  endpoints,
  nodes = [],
  engine,
}: ElasticsearchOverviewPanelProps) {
  const { data, isLoading, error, refetch, isFetching } = useQuery<EsHealthResponse>({
    queryKey: ["elasticsearch-health", clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/elasticsearch/health`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || "Failed to load Elasticsearch health");
      }
      return res.json();
    },
    refetchInterval: 30000,
    staleTime: 10000,
  });

  const rw =
    endpoints && typeof endpoints === "object" && "read_write" in endpoints
      ? String((endpoints as Record<string, string>).read_write || "")
      : "";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Elasticsearch Overview</h3>
          <p className="text-xs text-gray-500 dark:text-neutral-400">
            {engine || "elasticsearch"}
            {data?.cluster_name ? ` · ${data.cluster_name}` : ""}
          </p>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          className="inline-flex items-center gap-1.5 rounded-md border border-gray-200 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
        >
          {isFetching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
          Refresh
        </button>
      </div>

      {isLoading && (
        <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-neutral-400">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading cluster health…
        </div>
      )}

      {error && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800 dark:border-rose-900/50 dark:bg-rose-950/30 dark:text-rose-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error instanceof Error ? error.message : "Failed to load health"}</span>
        </div>
      )}

      {data && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded-lg border border-gray-200 bg-white p-3 dark:border-neutral-700 dark:bg-neutral-900">
              <div className="text-[11px] uppercase tracking-wide text-gray-500 dark:text-neutral-400">Status</div>
              <div className={`mt-1 inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${statusTone(data.status)}`}>
                {(data.status || "unknown").toUpperCase()}
              </div>
            </div>
            <div className="rounded-lg border border-gray-200 bg-white p-3 dark:border-neutral-700 dark:bg-neutral-900">
              <div className="text-[11px] uppercase tracking-wide text-gray-500 dark:text-neutral-400">Nodes</div>
              <div className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">
                {data.number_of_nodes ?? "—"}
              </div>
            </div>
            <div className="rounded-lg border border-gray-200 bg-white p-3 dark:border-neutral-700 dark:bg-neutral-900">
              <div className="text-[11px] uppercase tracking-wide text-gray-500 dark:text-neutral-400">Active shards</div>
              <div className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">
                {data.active_shards ?? "—"}
              </div>
            </div>
            <div className="rounded-lg border border-gray-200 bg-white p-3 dark:border-neutral-700 dark:bg-neutral-900">
              <div className="text-[11px] uppercase tracking-wide text-gray-500 dark:text-neutral-400">Unassigned</div>
              <div className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">
                {data.unassigned_shards ?? "—"}
              </div>
            </div>
          </div>

          {rw && (
            <div className="rounded-lg border border-gray-200 bg-white p-3 text-sm dark:border-neutral-700 dark:bg-neutral-900">
              <div className="mb-1 flex items-center gap-1.5 text-xs font-medium text-gray-500 dark:text-neutral-400">
                <Activity className="h-3.5 w-3.5" /> HTTP endpoint
              </div>
              <code className="text-xs text-gray-900 dark:text-neutral-100">{rw}</code>
            </div>
          )}

          <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-900">
            <div className="border-b border-gray-100 px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:border-neutral-800 dark:text-neutral-400">
              Nodes
            </div>
            <div className="divide-y divide-gray-100 dark:divide-neutral-800">
              {(data.nodes || []).length === 0 &&
                nodes.map((n) => (
                  <div key={n.ip || n.hostname} className="flex items-center gap-2 px-3 py-2 text-sm">
                    <Server className="h-3.5 w-3.5 text-gray-400" />
                    <span className="font-medium text-gray-900 dark:text-white">{n.hostname || n.ip}</span>
                    <span className="text-xs text-gray-500">{n.role || "node"}</span>
                  </div>
                ))}
              {(data.nodes || []).map((n, idx) => (
                <div key={String(n.name || n.ip || idx)} className="grid grid-cols-2 gap-2 px-3 py-2 text-sm md:grid-cols-4">
                  <div className="flex items-center gap-1.5 font-medium text-gray-900 dark:text-white">
                    <Server className="h-3.5 w-3.5 text-gray-400" />
                    {String(n.name || n.ip || "node")}
                  </div>
                  <div className="text-xs text-gray-500 dark:text-neutral-400">
                    role: {String(n["node.role"] || n.role || "—")}
                    {String(n.master) === "*" ? " · master" : ""}
                  </div>
                  <div className="text-xs text-gray-500 dark:text-neutral-400">
                    heap {String(n["heap.percent"] ?? "—")}% · ram {String(n["ram.percent"] ?? "—")}%
                  </div>
                  <div className="text-xs text-gray-500 dark:text-neutral-400">
                    disk {String(n["disk.used_percent"] ?? "—")}% · cpu {String(n.cpu ?? "—")}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
