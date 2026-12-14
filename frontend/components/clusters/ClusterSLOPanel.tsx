"use client";

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { AlertTriangle, CheckCircle2, Loader2, RefreshCw } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import clsx from 'clsx';
import { api } from '@/lib/api';
import { ChangePlanModal } from './ChangePlanModal';

type SLOStatus = 'met' | 'breached' | 'unknown' | 'not_configured';

interface MetricSLO {
  target: number | null;
  current: number | null;
  status: SLOStatus;
}

interface ClusterSLOResponse {
  cluster_id: string;
  engine: string;
  slo: {
    latency_p99_ms: MetricSLO;
    error_rate_pct: MetricSLO;
    replication_lag_s: MetricSLO;
  };
  overall_status: SLOStatus | 'partial';
  generated_at: string;
}

interface ClusterSLOPanelProps {
  clusterId: string;
  engine?: string | null;
}

function statusBadge(status: SLOStatus | 'partial') {
  switch (status) {
    case 'met':
      return {
        label: 'SLO Met',
        className:
          'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-900/20 dark:text-emerald-200 dark:border-emerald-800',
        icon: CheckCircle2,
      };
    case 'breached':
      return {
        label: 'SLO Breached',
        className:
          'bg-red-50 text-red-700 border-red-200 dark:bg-red-900/20 dark:text-red-200 dark:border-red-800',
        icon: AlertTriangle,
      };
    case 'partial':
      return {
        label: 'Partial / Unknown',
        className:
          'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/20 dark:text-amber-200 dark:border-amber-800',
        icon: AlertTriangle,
      };
    case 'unknown':
      return {
        label: 'Unknown',
        className:
          'bg-gray-50 text-gray-700 border-gray-200 dark:bg-neutral-900/40 dark:text-neutral-200 dark:border-neutral-700',
        icon: AlertTriangle,
      };
    case 'not_configured':
    default:
      return {
        label: 'SLO Not Configured',
        className:
          'bg-gray-50 text-gray-600 border-gray-200 dark:bg-neutral-900/40 dark:text-neutral-300 dark:border-neutral-700',
        icon: AlertTriangle,
      };
  }
}

export function ClusterSLOPanel({ clusterId, engine }: ClusterSLOPanelProps) {
  const queryClient = useQueryClient();
  const engineLower = (engine || '').toLowerCase();
  const router = useRouter();

  // For now we only surface SLO panel for PostgreSQL clusters
  if (!engineLower.startsWith('postgres')) {
    return null;
  }

  const { data, isLoading, error, refetch, isFetching } = useQuery<ClusterSLOResponse>({
    queryKey: ['cluster-slo', clusterId],
    queryFn: async () => {
      const response = await api.get(`/clusters/${clusterId}/slo`);
      return response.data as ClusterSLOResponse;
    },
    refetchInterval: 30000,
  });

  const [latencyTarget, setLatencyTarget] = useState<string>('');
  const [errorTarget, setErrorTarget] = useState<string>('');
  const [lagTarget, setLagTarget] = useState<string>('');

  React.useEffect(() => {
    if (!data) return;
    setLatencyTarget(
      data.slo.latency_p99_ms.target != null ? String(data.slo.latency_p99_ms.target) : '',
    );
    setErrorTarget(
      data.slo.error_rate_pct.target != null ? String(data.slo.error_rate_pct.target) : '',
    );
    setLagTarget(
      data.slo.replication_lag_s.target != null ? String(data.slo.replication_lag_s.target) : '',
    );
  }, [data?.cluster_id]);

  const mutation = useMutation({
    mutationFn: async () => {
      const payload: {
        latency_p99_ms?: number | null;
        error_rate_pct?: number | null;
        replication_lag_s?: number | null;
      } = {};

      payload.latency_p99_ms = latencyTarget === '' ? null : Number(latencyTarget);
      payload.error_rate_pct = errorTarget === '' ? null : Number(errorTarget);
      payload.replication_lag_s = lagTarget === '' ? null : Number(lagTarget);

      const response = await api.put(`/clusters/${clusterId}/slo`, payload);
      return response.data as ClusterSLOResponse;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['cluster-slo', clusterId] });
    },
  });

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    mutation.mutate();
  };

  if (isLoading && !data) {
    return (
      <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-300">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading SLO status...
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-start gap-2">
          <AlertTriangle className="mt-0.5 h-4 w-4 text-red-600 dark:text-red-400" />
          <div className="flex-1">
            <p className="text-sm font-semibold text-red-800 dark:text-red-200">
              Failed to load SLO status
            </p>
            <p className="mt-1 text-xs text-red-700 dark:text-red-400">
              {error instanceof Error ? error.message : 'Unknown error'}
            </p>
            <button
              type="button"
              onClick={() => refetch()}
              className="mt-2 inline-flex items-center gap-1 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
            >
              <RefreshCw className="h-3 w-3" />
              Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const badge = statusBadge(data.overall_status);
  const BadgeIcon = badge.icon;

  const latency = data.slo.latency_p99_ms;
  const err = data.slo.error_rate_pct;
  const lag = data.slo.replication_lag_s;

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
            Service Level Objectives (PostgreSQL)
          </h3>
          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
            Configure SLO targets per cluster and see whether current metrics meet them.
          </p>
        </div>
        <div
          className={clsx(
            'inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[11px] font-medium',
            badge.className,
          )}
        >
          <BadgeIcon className="h-3 w-3" />
          <span>{badge.label}</span>
          {isFetching && <Loader2 className="h-3 w-3 animate-spin opacity-70" />}
        </div>
      </div>

      <div className="mt-4 grid gap-4 md:grid-cols-3">
        {/* Latency p99 */}
        <div className="rounded-lg border border-gray-100 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-900/60">
          <div className="flex items-center justify-between">
            <p className="text-xs font-medium text-gray-600 dark:text-neutral-400">Latency p99</p>
            <span
              className={clsx(
                'rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                latency.status === 'met'
                  ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-200'
                  : latency.status === 'breached'
                  ? 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-200'
                  : 'bg-gray-100 text-gray-600 dark:bg-neutral-800 dark:text-neutral-300',
              )}
            >
              {latency.status.replace('_', ' ')}
            </span>
          </div>
          <p className="mt-2 text-xs text-gray-600 dark:text-neutral-400">
            Target:{' '}
            <span className="font-mono">
              {latency.target != null ? `${latency.target} ms` : 'not set'}
            </span>
          </p>
          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
            Current:{' '}
            <span className="font-mono">
              {latency.current != null ? `${latency.current.toFixed(1)} ms` : 'unknown'}
            </span>
          </p>
        </div>

        {/* Error rate */}
        <div className="rounded-lg border border-gray-100 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-900/60">
          <div className="flex items-center justify-between">
            <p className="text-xs font-medium text-gray-600 dark:text-neutral-400">Error rate</p>
            <span
              className={clsx(
                'rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                err.status === 'met'
                  ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-200'
                  : err.status === 'breached'
                  ? 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-200'
                  : 'bg-gray-100 text-gray-600 dark:bg-neutral-800 dark:text-neutral-300',
              )}
            >
              {err.status.replace('_', ' ')}
            </span>
          </div>
          <p className="mt-2 text-xs text-gray-600 dark:text-neutral-400">
            Target:{' '}
            <span className="font-mono">
              {err.target != null ? `${err.target}%` : 'not set'}
            </span>
          </p>
          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
            Current:{' '}
            <span className="font-mono">
              {err.current != null ? `${err.current.toFixed(2)}%` : 'unknown'}
            </span>
          </p>
        </div>

        {/* Replication lag */}
        <div className="rounded-lg border border-gray-100 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-900/60">
          <div className="flex items-center justify-between">
            <p className="text-xs font-medium text-gray-600 dark:text-neutral-400">
              Replication lag
            </p>
            <span
              className={clsx(
                'rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
                lag.status === 'met'
                  ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-200'
                  : lag.status === 'breached'
                  ? 'bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-200'
                  : 'bg-gray-100 text-gray-600 dark:bg-neutral-800 dark:text-neutral-300',
              )}
            >
              {lag.status.replace('_', ' ')}
            </span>
          </div>
          <p className="mt-2 text-xs text-gray-600 dark:text-neutral-400">
            Target:{' '}
            <span className="font-mono">
              {lag.target != null ? `${lag.target} s` : 'not set'}
            </span>
          </p>
          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
            Current:{' '}
            <span className="font-mono">
              {lag.current != null ? `${lag.current.toFixed(2)} s` : 'unknown'}
            </span>
          </p>
        </div>
      </div>

      {/* SLO Incident Assistant */}
      {data.overall_status === 'breached' && (
        <SLOIncidentAssistant clusterId={clusterId} />
      )}

      {/* Edit form */}
      <form onSubmit={onSubmit} className="mt-5 border-t border-gray-200 pt-4 dark:border-neutral-800">
        <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
          Configure SLO targets
        </p>
        <div className="grid gap-4 md:grid-cols-3">
          <div>
            <label className="block text-xs font-medium text-gray-700 dark:text-neutral-300">
              Latency p99 target (ms)
            </label>
            <input
              type="number"
              min={0}
              value={latencyTarget}
              onChange={(e) => setLatencyTarget(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-900 focus:ring-2 focus:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-900 dark:text-white"
              placeholder="e.g. 200"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-700 dark:text-neutral-300">
              Error rate target (%)
            </label>
            <input
              type="number"
              min={0}
              step="0.01"
              value={errorTarget}
              onChange={(e) => setErrorTarget(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-900 focus:ring-2 focus:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-900 dark:text-white"
              placeholder="e.g. 1.0"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-700 dark:text-neutral-300">
              Replication lag target (s)
            </label>
            <input
              type="number"
              min={0}
              step="0.1"
              value={lagTarget}
              onChange={(e) => setLagTarget(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 bg-white px-2 py-1.5 text-xs text-gray-900 focus:ring-2 focus:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-900 dark:text-white"
              placeholder="e.g. 5"
            />
          </div>
        </div>
        <div className="mt-4 flex items-center gap-2">
          <button
            type="submit"
            disabled={mutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-60"
          >
            {mutation.isPending ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Saving...
              </>
            ) : (
              <>
                <CheckCircle2 className="h-3.5 w-3.5" />
                Save SLO
              </>
            )}
          </button>
          <button
            type="button"
            onClick={() => refetch()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800"
          >
            <RefreshCw className={clsx('h-3.5 w-3.5', isFetching && 'animate-spin')} />
            Refresh
          </button>
        </div>
      </form>
    </div>
  );
}

interface SLOIncidentResponse {
  cluster_id: string;
  engine: string;
  slo: {
    latency_p99_ms: MetricSLO;
    error_rate_pct: MetricSLO;
    replication_lag_s: MetricSLO;
  };
  overall_status: SLOStatus | 'partial';
  breached_dimensions: string[];
  generated_at: string;
  ai_report?: string;
  ai_model?: string;
}

function SLOIncidentAssistant({ clusterId }: { clusterId: string }) {
  const router = useRouter();
  const [windowMinutes, setWindowMinutes] = useState(10);
  const [changePlanOpen, setChangePlanOpen] = useState(false);

  const killQueriesMutation = useMutation({
    mutationFn: async (maxItems: number = 3) => {
      const res = await api.post(`/clusters/${clusterId}/slo/incident/mitigate`, {
        action: 'kill_long_running_queries',
        max_items: maxItems,
      });
      return res.data as {
        action: string;
        killed?: {
          pid: number;
          duration_seconds: number;
          terminated: boolean;
        }[];
      };
    },
  });

  const vacuumBloatMutation = useMutation({
    mutationFn: async (maxItems: number = 3) => {
      const res = await api.post(`/clusters/${clusterId}/slo/incident/mitigate`, {
        action: 'vacuum_bloat_tables',
        max_items: maxItems,
      });
      return res.data as {
        action: string;
        vacuumed?: {
          schema: string;
          table: string;
        }[];
        skipped?: {
          schema: string;
          table: string;
          reason?: string;
        }[];
      };
    },
  });

  const {
    data,
    isLoading,
    isFetching,
    error,
    refetch,
  } = useQuery<SLOIncidentResponse>({
    queryKey: ['cluster-slo-incident', clusterId, windowMinutes],
    queryFn: async () => {
      const res = await api.get(
        `/clusters/${clusterId}/slo/incident?window_minutes=${windowMinutes}`,
      );
      return res.data as SLOIncidentResponse;
    },
    enabled: false, // only run when user clicks Analyze
  });

  const onAnalyze = () => {
    refetch();
  };

  const incidentLoading = isLoading || isFetching;

  return (
    <div className="mt-6 rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-950/60">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h4 className="text-sm font-semibold text-gray-900 dark:text-white">
            SLO Incident Assistant (beta)
          </h4>
          <p className="text-xs text-gray-600 dark:text-neutral-400">
            When SLOs are breached, summarize likely root causes and recommended actions.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-xs text-gray-600 dark:text-neutral-400">
            Window (min):
          </label>
          <input
            type="number"
            min={1}
            max={60}
            value={windowMinutes}
            onChange={(e) =>
              setWindowMinutes(Math.min(60, Math.max(1, Number(e.target.value) || 10)))
            }
            className="w-16 rounded-md border border-gray-300 px-2 py-1 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          />
          <button
            type="button"
            onClick={onAnalyze}
            disabled={incidentLoading}
            className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
          >
            {incidentLoading ? (
              <>
                <Loader2 className="h-3 w-3 animate-spin" />
                <span>Analyzing...</span>
              </>
            ) : (
              <>
                <AlertTriangle className="h-3 w-3" />
                <span>Analyze incident</span>
              </>
            )}
          </button>
        </div>
      </div>

      {error && (
        <p className="mt-3 text-xs text-red-600 dark:text-red-400">
          {error instanceof Error ? error.message : 'Failed to analyze SLO incident'}
        </p>
      )}

      {data?.ai_report && (
        <div className="mt-4 grid gap-4 lg:grid-cols-[2fr,1fr]">
          <div className="max-h-80 overflow-auto rounded-md border border-gray-200 bg-white p-3 text-xs dark:border-neutral-700 dark:bg-neutral-900">
            <ReactMarkdown>{data.ai_report}</ReactMarkdown>
          </div>
          <div className="space-y-3 text-xs text-gray-600 dark:text-neutral-300">
            <div className="rounded-md border border-gray-200 bg-gray-50 p-2 dark:border-neutral-700 dark:bg-neutral-900/60">
              <p className="font-semibold text-gray-800 dark:text-white">
                Quick navigation
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => router.push(`/clusters/${clusterId}?tab=performance`)}
                  className="rounded-md bg-gray-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-gray-700"
                >
                  Open Performance tab
                </button>
                <button
                  type="button"
                  onClick={() => router.push(`/clusters/${clusterId}?tab=queries`)}
                  className="rounded-md bg-gray-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-gray-700"
                >
                  Open Queries tab
                </button>
                <button
                  type="button"
                  onClick={() => router.push(`/clusters/${clusterId}?tab=monitoring`)}
                  className="rounded-md bg-gray-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-gray-700"
                >
                  Open Monitoring tab
                </button>
              </div>
            </div>
            {data.overall_status === 'breached' && (
              <div className="rounded-md border border-red-100 bg-red-50 p-2 dark:border-red-900/60 dark:bg-red-950/40">
                <p className="font-semibold text-red-800 dark:text-red-100">
                  One-click mitigation (beta)
                </p>
                <p className="mt-1 text-[11px] text-red-700/80 dark:text-red-200/80">
                  Safely trigger limited, automated actions when SLOs are breached. These
                  operations act only on a small, capped subset of queries/tables.
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={killQueriesMutation.isPending}
                    onClick={() => killQueriesMutation.mutate(3)}
                    className="rounded-md bg-red-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-red-700 disabled:opacity-60"
                  >
                    {killQueriesMutation.isPending ? 'Terminating queries…' : 'Kill long-running queries'}
                  </button>
                  <button
                    type="button"
                    disabled={vacuumBloatMutation.isPending}
                    onClick={() => vacuumBloatMutation.mutate(3)}
                    className="rounded-md bg-amber-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-amber-700 disabled:opacity-60"
                  >
                    {vacuumBloatMutation.isPending ? 'Running VACUUM…' : 'VACUUM top bloated tables'}
                  </button>
                </div>
                {(killQueriesMutation.error || vacuumBloatMutation.error) && (
                  <p className="mt-2 text-[11px] text-red-800 dark:text-red-200">
                    {(
                      (killQueriesMutation.error as any)?.message ||
                      (vacuumBloatMutation.error as any)?.message ||
                      'Failed to run mitigation action'
                    ).toString()}
                  </p>
                )}
                {killQueriesMutation.data && (
                  <p className="mt-2 text-[11px] text-red-800 dark:text-red-200">
                    Terminated{' '}
                    {killQueriesMutation.data.killed
                      ? killQueriesMutation.data.killed.filter((k) => k.terminated).length
                      : 0}{' '}
                    active queries (up to 3 longest running).
                  </p>
                )}
                {vacuumBloatMutation.data && (
                  <p className="mt-1 text-[11px] text-red-800 dark:text-red-200">
                    Triggered VACUUM (ANALYZE) on{' '}
                    {vacuumBloatMutation.data.vacuumed
                      ? vacuumBloatMutation.data.vacuumed.length
                      : 0}{' '}
                    tables with highest dead-tuple ratio.
                  </p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-dashed border-red-200 pt-2 dark:border-red-900/60">
                  <button
                    type="button"
                    onClick={() => setChangePlanOpen(true)}
                    className="rounded-md bg-white px-2.5 py-1 text-[11px] font-medium text-red-700 ring-1 ring-red-300 hover:bg-red-50 dark:bg-red-900/40 dark:text-red-100 dark:ring-red-800 dark:hover:bg-red-900/70"
                  >
                    Create Change Plan from incident
                  </button>
                  <span className="text-[11px] text-red-800/80 dark:text-red-100/80">
                    Capture this incident analysis as a planned change with clear checks and rollback.
                  </span>
                </div>
              </div>
            )}
            <p className="text-[11px] text-gray-500 dark:text-neutral-400">
              Generated at {new Date(data.generated_at).toLocaleString()} using model{' '}
              {data.ai_model || 'N/A'}.
            </p>
          </div>
        </div>
      )}
      <ChangePlanModal
        clusterId={clusterId}
        open={changePlanOpen}
        onClose={() => setChangePlanOpen(false)}
        defaultTitle="SLO incident remediation plan"
        defaultDescription={data?.ai_report}
        defaultScope={{
          engine: 'postgresql',
          topic: 'slo_incident',
        }}
        defaultSource={{
          origin_panel: 'slo_incident',
          ai_summary: data?.ai_report?.slice(0, 500),
        }}
      />
    </div>
  );
}





