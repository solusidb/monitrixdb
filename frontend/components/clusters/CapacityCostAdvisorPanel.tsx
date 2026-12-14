"use client";

import React from 'react';
import { useQuery } from '@tanstack/react-query';
import ReactMarkdown from 'react-markdown';
import { Activity, ArrowUpRight, BarChart3, Loader2, Server } from 'lucide-react';
import clsx from 'clsx';

interface CapacityAdvisorResponse {
  success: boolean;
  topic: string;
  cluster_id?: string | null;
  cluster_name?: string | null;
  engine?: string | null;
  version?: string | null;
  generated_at?: string | null;
  advisor_report?: string;
  model?: string | null;
  usage?: any;
  error?: string;
}

interface CapacityCostAdvisorPanelProps {
  clusterId: string;
  engine?: string | null;
}

export function CapacityCostAdvisorPanel({ clusterId, engine }: CapacityCostAdvisorPanelProps) {
  const {
    data,
    isLoading,
    isFetching,
    error,
    refetch,
  } = useQuery<CapacityAdvisorResponse>({
    queryKey: ['capacity-cost-advisor', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/capacity/ai/advisor`);
      const body = await res.json().catch(() => ({}));
      if (!res.ok || body.error) {
        const detail = body.detail || body.error || `Failed to fetch capacity advisor report (${res.status})`;
        throw new Error(detail);
      }
      return body as CapacityAdvisorResponse;
    },
    enabled: !!clusterId,
  });

  if (isLoading && !data) {
    return (
      <div className="mt-6 rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-3">
          <Loader2 className="h-5 w-5 animate-spin text-indigo-600 dark:text-indigo-400" />
          <div>
            <p className="text-sm font-medium text-gray-900 dark:text-white">
              Loading Capacity &amp; Cost Advisor...
            </p>
            <p className="text-xs text-gray-500 dark:text-neutral-400">
              Aggregating node load, database growth, and connection metrics for this cluster.
            </p>
          </div>
        </div>
      </div>
    );
  }

  if (error || data?.success === false || data?.error) {
    const message =
      error instanceof Error
        ? error.message
        : data?.error || 'Failed to load capacity & cost advisor report';

    return (
      <div className="mt-6 rounded-xl border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-start gap-3">
          <Activity className="mt-0.5 h-5 w-5 text-red-600 dark:text-red-400" />
          <div className="flex-1">
            <p className="text-sm font-semibold text-red-800 dark:text-red-300">
              Failed to load Capacity &amp; Cost Advisor
            </p>
            <p className="mt-1 text-xs text-red-700 dark:text-red-400">{message}</p>
            <button
              onClick={() => refetch()}
              className="mt-3 inline-flex items-center gap-1 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
            >
              <Loader2 className={clsx('h-3 w-3', isFetching && 'animate-spin')} />
              Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const report = data?.advisor_report || '';

  return (
    <div className="mt-6 rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-emerald-100 dark:bg-emerald-900/30">
            <BarChart3 className="h-5 w-5 text-emerald-600 dark:text-emerald-300" />
          </div>
          <div>
            <h3 className="text-base font-semibold text-gray-900 dark:text-white">
              Capacity &amp; Cost Advisor
            </h3>
            <p className="mt-0.5 text-xs text-gray-600 dark:text-neutral-400">
              High-level guidance for when to scale up/down CPU, memory, storage, and connections for
              this cluster.
            </p>
          </div>
        </div>
        <button
          onClick={() => refetch()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
        >
          <Loader2 className={clsx('h-3.5 w-3.5', isFetching && 'animate-spin')} />
          Refresh
        </button>
      </div>

      <div className="mt-4 border-t border-gray-200 pt-4 text-xs text-gray-600 dark:border-neutral-800 dark:text-neutral-300">
        {report ? (
          <div className="prose prose-sm max-w-none dark:prose-invert prose-p:my-1 prose-li:my-0.5 prose-headings:mt-3 prose-headings:mb-2">
            <ReactMarkdown>{report}</ReactMarkdown>
          </div>
        ) : (
          <p className="text-xs text-gray-500 dark:text-neutral-400">
            No capacity report available yet. Ensure monitoring and metrics are configured for this
            cluster.
          </p>
        )}
        {data?.generated_at && (
          <p className="mt-3 text-[11px] text-gray-500 dark:text-neutral-400">
            Generated at {new Date(data.generated_at).toLocaleString()} using model{' '}
            {data.model || 'N/A'}.
          </p>
        )}
      </div>

      <div className="mt-3 flex flex-wrap gap-2 border-t border-dashed border-gray-200 pt-3 text-[11px] text-gray-600 dark:border-neutral-800 dark:text-neutral-300">
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-gray-700 dark:bg-neutral-800 dark:text-neutral-200">
          <Server className="h-3 w-3" />
          {engine || 'Cluster'}
        </span>
        <span>
          Use this view together with <strong>Performance → DB Growth</strong> and{' '}
          <strong>Nodes / Scale</strong> actions to plan safe capacity changes.
        </span>
      </div>
    </div>
  );
}














