"use client";

import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Loader2,
  AlertCircle,
  CheckCircle2,
  Radio,
  ExternalLink,
  Server,
  Bell,
} from 'lucide-react';

interface SnapshotPrometheus {
  url: string;
  reachable: boolean;
  error?: string | null;
}

interface SnapshotAlignment {
  cluster_id: string;
  cluster_name?: string | null;
  engine?: string;
  primary_filter_strategy: string;
  node_metrics_filter: string;
  description?: string;
}

interface NodeExporterRow {
  ip: string;
  role?: string | null;
  exporters: {
    database_up?: number | null;
    database_instance?: string;
    database_up_error?: string;
    node_exporter_up?: number | null;
    node_exporter_error?: string;
  };
}

interface UnifiedObservabilityPanelProps {
  clusterId: string;
}

interface PrometheusAlertItem {
  labels: Record<string, string>;
  annotations: Record<string, string>;
  state?: string;
}

export function UnifiedObservabilityPanel({ clusterId }: UnifiedObservabilityPanelProps) {
  const { data, isLoading, error, refetch, isFetching } = useQuery({
    queryKey: ['observability-snapshot', clusterId],
    queryFn: async () => {
      const res = await fetch(
        `/api/clusters/${clusterId}/observability/snapshot?include_pending_alerts=true`
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || 'Failed to load snapshot');
      }
      return res.json();
    },
    refetchInterval: 60000,
    retry: 1,
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-xl border border-slate-200 bg-white p-8 dark:border-neutral-700 dark:bg-neutral-900">
        <Loader2 className="h-6 w-6 animate-spin text-indigo-600" />
        <span className="text-sm text-slate-600 dark:text-neutral-400">Loading Prometheus alignment…</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/30">
        <div className="flex items-start gap-2">
          <AlertCircle className="h-5 w-5 shrink-0 text-red-600" />
          <div>
            <p className="text-sm font-medium text-red-800 dark:text-red-200">
              {error instanceof Error ? error.message : 'Failed to load'}
            </p>
            <button
              type="button"
              onClick={() => refetch()}
              className="mt-2 text-sm text-red-700 underline dark:text-red-300"
            >
              Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const prom = data?.prometheus as SnapshotPrometheus | undefined;
  const alignment = data?.alignment as SnapshotAlignment | undefined;
  const nodes = (data?.nodes as NodeExporterRow[]) || [];
  const alerts = data?.alerts as
    | {
        firing: PrometheusAlertItem[];
        pending: PrometheusAlertItem[];
        totals: { firing: number; pending: number };
      }
    | undefined;
  const warning = data?.warning as string | undefined;

  const promUi = prom?.url ? `${prom.url.replace(/\/$/, '')}/graph` : null;

  return (
    <div className="space-y-6 rounded-xl border border-indigo-100 bg-gradient-to-b from-indigo-50/80 to-white p-6 dark:border-indigo-900/50 dark:from-indigo-950/40 dark:to-neutral-900">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="rounded-lg bg-indigo-100 p-2 dark:bg-indigo-900/50">
            <Radio className="h-6 w-6 text-indigo-700 dark:text-indigo-300" />
          </div>
          <div>
            <h3 className="text-lg font-semibold text-slate-900 dark:text-white">
              Unified metrics and alerts (Prometheus)
            </h3>
            <p className="mt-1 max-w-3xl text-sm text-slate-600 dark:text-neutral-400">
              One snapshot uses the same PromQL filters as the cluster load cards and the engine panel, so the numbers stay aligned with the Prometheus UI.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => refetch()}
          disabled={isFetching}
          className="text-sm text-indigo-600 hover:underline disabled:opacity-50 dark:text-indigo-400"
        >
          {isFetching ? 'Loading...' : 'Refresh'}
        </button>
      </div>

      {warning && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
          {warning}
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-950">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-800 dark:text-neutral-200">
            {prom?.reachable ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            ) : (
              <AlertCircle className="h-4 w-4 text-red-500" />
            )}
            Prometheus connection
          </div>
          <p className="mt-2 break-all font-mono text-xs text-slate-600 dark:text-neutral-400">
            {prom?.url || '—'}
          </p>
          {prom?.error && (
            <p className="mt-2 text-xs text-red-600 dark:text-red-400">{prom.error}</p>
          )}
          {promUi && (
            <a
              href={promUi}
              target="_blank"
              rel="noreferrer"
              className="mt-3 inline-flex items-center gap-1 text-sm text-indigo-600 hover:underline dark:text-indigo-400"
            >
              Open Prometheus UI <ExternalLink className="h-3.5 w-3.5" />
            </a>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-950">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-800 dark:text-neutral-200">
            <Server className="h-4 w-4 text-slate-500" />
            Label strategy (node metrics)
          </div>
          <p className="mt-2 text-sm text-slate-600 dark:text-neutral-400">
            <span className="font-medium text-slate-800 dark:text-neutral-200">
              {alignment?.primary_filter_strategy || '—'}
            </span>
            {' — '}
            {alignment?.description ||
              'Prefers cluster_id from service discovery, then falls back to an instance regex.'}
          </p>
          {alignment?.node_metrics_filter ? (
            <pre className="mt-2 max-h-24 overflow-auto rounded bg-slate-100 p-2 text-xs dark:bg-neutral-800">
              {alignment.node_metrics_filter}
            </pre>
          ) : null}
        </div>
      </div>

      <div>
        <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-neutral-200">
          <Server className="h-4 w-4" />
          Status exporter per node
        </h4>
        <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-neutral-700">
          <table className="min-w-full divide-y divide-slate-200 text-sm dark:divide-neutral-700">
            <thead className="bg-slate-50 dark:bg-neutral-900/80">
              <tr>
                <th className="px-4 py-2 text-left font-medium text-slate-700 dark:text-neutral-300">Node</th>
                <th className="px-4 py-2 text-left font-medium text-slate-700 dark:text-neutral-300">Role</th>
                <th className="px-4 py-2 text-left font-medium text-slate-700 dark:text-neutral-300">DB exporter</th>
                <th className="px-4 py-2 text-left font-medium text-slate-700 dark:text-neutral-300">node_exporter</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white dark:divide-neutral-800 dark:bg-neutral-950">
              {nodes.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-6 text-center text-slate-500">
                    No nodes
                  </td>
                </tr>
              ) : (
                nodes.map((n) => (
                  <tr key={n.ip}>
                    <td className="px-4 py-2 font-mono text-slate-900 dark:text-neutral-100">{n.ip}</td>
                    <td className="px-4 py-2 text-slate-600 dark:text-neutral-400">{n.role || '—'}</td>
                    <td className="px-4 py-2">
                      {n.exporters?.database_up_error ? (
                        <span className="text-red-600 text-xs">{n.exporters.database_up_error}</span>
                      ) : (
                        <span
                          className={
                            n.exporters?.database_up === 1
                              ? 'text-emerald-600'
                              : n.exporters?.database_up === 0
                                ? 'text-red-600'
                                : 'text-slate-400'
                          }
                        >
                          {n.exporters?.database_up ?? '—'}
                        </span>
                      )}
                      {n.exporters?.database_instance && (
                        <div className="text-xs text-slate-500">{n.exporters.database_instance}</div>
                      )}
                    </td>
                    <td className="px-4 py-2">
                      <span
                        className={
                          n.exporters?.node_exporter_up === 1
                            ? 'text-emerald-600'
                            : n.exporters?.node_exporter_up === 0
                              ? 'text-red-600'
                              : 'text-slate-400'
                        }
                      >
                        {n.exporters?.node_exporter_up ?? '—'}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-neutral-200">
          <Bell className="h-4 w-4" />
          Alert Prometheus (filter <code className="rounded bg-slate-100 px-1 text-xs dark:bg-neutral-800">cluster_id</code>)
          {alerts?.totals ? (
            <span className="ml-2 rounded-full bg-red-100 px-2 py-0.5 text-xs font-normal text-red-800 dark:bg-red-900/50 dark:text-red-200">
              firing: {alerts.totals.firing}
            </span>
          ) : null}
          {alerts?.totals?.pending ? (
            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-normal text-amber-900 dark:bg-amber-900/40 dark:text-amber-100">
              pending: {alerts.totals.pending}
            </span>
          ) : null}
        </h4>
        {(alerts?.firing?.length || 0) === 0 && (alerts?.pending?.length || 0) === 0 ? (
          <p className="text-sm text-slate-600 dark:text-neutral-400">
            No firing or pending alerts for this cluster in Prometheus (cluster_id label).
          </p>
        ) : (
          <ul className="space-y-2">
            {[...(alerts?.firing || []), ...(alerts?.pending || [])].map((a, i) => (
              <li
                key={i}
                className="rounded-lg border border-slate-200 bg-white p-3 text-sm dark:border-neutral-700 dark:bg-neutral-950"
              >
                <div className="font-medium text-slate-900 dark:text-neutral-100">
                  {a.labels?.alertname || 'Alert'}
                  {a.state ? (
                    <span className="ml-2 text-xs font-normal text-slate-500">({a.state})</span>
                  ) : null}
                </div>
                {a.annotations?.summary && (
                  <p className="mt-1 text-slate-600 dark:text-neutral-400">{a.annotations.summary}</p>
                )}
                {a.annotations?.description && (
                  <p className="mt-1 text-xs text-slate-500 dark:text-neutral-500">{a.annotations.description}</p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <p className="text-xs text-slate-500 dark:text-neutral-500">
        Diambil pada {data?.fetched_at || '—'} · versi API {data?.version || '—'}
      </p>
    </div>
  );
}
