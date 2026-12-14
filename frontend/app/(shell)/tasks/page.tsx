/* eslint-disable @typescript-eslint/no-explicit-any */
"use client";

import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Filter,
  Loader2,
  RefreshCw,
} from 'lucide-react';
import { authHeaders, getActiveOrganizationId } from '@/lib/tenancy';

type JobStatusFilter = 'all' | 'running' | 'queued' | 'succeeded' | 'failed' | 'cancelled';

interface JobListItem {
  id: string;
  type: string;
  label: string;
  category: string;
  cluster_id?: string | null;
  cluster_name?: string | null;
  status: string;
  created_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  duration_seconds?: number | null;
  target?: string | null;
  error_message?: string | null;
  logs_uri?: string | null;
}

interface JobSummary {
  total: number;
  status_counts: Record<string, number>;
}

interface JobsApiResponse {
  total: number;
  limit: number;
  offset: number;
  items: JobListItem[];
  summary: JobSummary;
}

const STATUS_LABELS: Record<string, string> = {
  succeeded: 'Succeeded',
  completed: 'Succeeded',
  success: 'Succeeded',
  failed: 'Failed',
  error: 'Failed',
  errored: 'Failed',
  running: 'Running',
  in_progress: 'Running',
  processing: 'Running',
  queued: 'Queued',
  pending: 'Queued',
  waiting: 'Queued',
  cancelled: 'Cancelled',
};

const statusBadge = (status: string) => {
  const normalized = status?.toLowerCase?.() || 'unknown';
  const label = STATUS_LABELS[normalized] ?? (normalized || 'Unknown');

  switch (normalized) {
    case 'succeeded':
    case 'completed':
    case 'success':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-medium text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
          <CheckCircle2 className="h-3 w-3" />
          {label}
        </span>
      );
    case 'failed':
    case 'error':
    case 'errored':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-medium text-rose-700 dark:bg-rose-900/30 dark:text-rose-300">
          <AlertTriangle className="h-3 w-3" />
          {label}
        </span>
      );
    case 'running':
    case 'in_progress':
    case 'processing':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-medium text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
          <Loader2 className="h-3 w-3 animate-spin" />
          {label}
        </span>
      );
    case 'queued':
    case 'pending':
    case 'waiting':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2.5 py-0.5 text-xs font-medium text-gray-700 dark:bg-gray-900/30 dark:text-gray-400">
          <Clock className="h-3 w-3" />
          {label}
        </span>
      );
    case 'cancelled':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-200 px-2.5 py-0.5 text-xs font-medium text-gray-600 dark:bg-neutral-800 dark:text-neutral-300">
          {label}
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2.5 py-0.5 text-xs font-medium text-gray-700 dark:bg-gray-900/30 dark:text-gray-400">
          {label}
        </span>
      );
  }
};

export default function TasksPage() {
  const [statusFilter, setStatusFilter] = useState<JobStatusFilter>('all');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const activeOrgId = typeof window !== 'undefined' ? getActiveOrganizationId() : null;
  const { data, isLoading, error, refetch, isFetching } = useQuery<JobsApiResponse>({
    queryKey: ['tasks', statusFilter, activeOrgId],
    queryFn: async () => {
      const params = new URLSearchParams();
      params.set('limit', '200');
      params.set('offset', '0');
      if (statusFilter !== 'all') {
        params.set('status', statusFilter);
      }
      const queryString = params.toString();
      const response = await fetch(`/api/tasks${queryString ? `?${queryString}` : ''}`, {
        method: 'GET',
        headers: { Accept: 'application/json', ...authHeaders() },
        credentials: 'include',
      });
      if (!response.ok) {
        const message = await response.text();
        throw new Error(message || `Failed to fetch tasks (status ${response.status})`);
      }
      const payload = (await response.json()) as JobsApiResponse;
      if (!payload || !Array.isArray(payload.items)) {
        throw new Error('Unexpected response from /tasks endpoint.');
      }
      return payload;
    },
    refetchInterval: (query) => {
      const payload = query.state.data as JobsApiResponse | undefined;
      if (!payload) {
        return false;
      }
      const counts = payload.summary?.status_counts ?? {};
      const active =
        (counts.running || 0) +
        (counts.in_progress || 0) +
        (counts.processing || 0) +
        (counts.queued || 0) +
        (counts.pending || 0) +
        (counts.waiting || 0);
      return active > 0 ? 5000 : false;
    },
  });

  const tasksList = data?.items ?? [];
  const statusCounts = data?.summary?.status_counts ?? {};

  const stats = useMemo(() => {
    return {
      total: data?.summary?.total ?? data?.total ?? tasksList.length,
      succeeded: (statusCounts.succeeded || 0) + (statusCounts.completed || 0) + (statusCounts.success || 0),
      failed: (statusCounts.failed || 0) + (statusCounts.error || 0) + (statusCounts.errored || 0),
      running: (statusCounts.running || 0) + (statusCounts.in_progress || 0) + (statusCounts.processing || 0),
      queued: (statusCounts.queued || 0) + (statusCounts.pending || 0) + (statusCounts.waiting || 0),
      cancelled: statusCounts.cancelled || 0,
    };
  }, [data, statusCounts, tasksList.length]);

  if (isLoading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error || errorMessage) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <p className="text-sm font-medium text-red-800 dark:text-red-300">
            {errorMessage || 'Failed to load tasks.'}
          </p>
        </div>
        <button
          onClick={() => refetch()}
          className="mt-2 inline-flex items-center gap-2 text-sm text-red-600 underline dark:text-red-400"
        >
          {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Tasks &amp; Jobs</h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
            Monitor every provisioning, backup, and maintenance job in the platform.
          </p>
        </div>
        <button
          onClick={() => refetch()}
          className="inline-flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
        >
          {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-5">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-2xl font-bold text-gray-900 dark:text-white">{stats.total}</div>
          <div className="text-sm text-gray-600 dark:text-neutral-400">Total</div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-2xl font-bold text-emerald-600 dark:text-emerald-400">{stats.succeeded}</div>
          <div className="text-sm text-gray-600 dark:text-neutral-400">Succeeded</div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-2xl font-bold text-rose-600 dark:text-rose-400">{stats.failed}</div>
          <div className="text-sm text-gray-600 dark:text-neutral-400">Failed</div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-2xl font-bold text-blue-600 dark:text-blue-400">{stats.running}</div>
          <div className="text-sm text-gray-600 dark:text-neutral-400">Running</div>
        </div>
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="text-2xl font-bold text-gray-600 dark:text-gray-400">{stats.queued}</div>
          <div className="text-sm text-gray-600 dark:text-neutral-400">Queued</div>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <Filter className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
        <select
          value={statusFilter}
          onChange={(event) => setStatusFilter(event.target.value as JobStatusFilter)}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
        >
          <option value="all">All Status</option>
          <option value="running">Running</option>
          <option value="queued">Queued</option>
          <option value="succeeded">Succeeded</option>
          <option value="failed">Failed</option>
          <option value="cancelled">Cancelled</option>
        </select>
        <span className="text-xs text-gray-500 dark:text-neutral-500">
          {stats.total} job{stats.total === 1 ? '' : 's'} found
        </span>
      </div>

      <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
        {tasksList.length === 0 ? (
          <div className="p-8 text-center">
            <Activity className="mx-auto h-12 w-12 text-gray-400" />
            <p className="mt-4 text-sm font-medium text-gray-900 dark:text-white">No jobs to show</p>
            <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
              {statusFilter !== 'all'
                ? `No jobs with status "${statusFilter}".`
                : 'Once automation runs, jobs will appear here.'}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="border-b border-gray-200 bg-gray-50 text-xs uppercase tracking-wide text-gray-500 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-400">
                <tr>
                  <th className="px-6 py-3 text-left font-medium">Job</th>
                  <th className="px-6 py-3 text-left font-medium">Status</th>
                  <th className="px-6 py-3 text-left font-medium">Cluster</th>
                  <th className="px-6 py-3 text-left font-medium">Started</th>
                  <th className="px-6 py-3 text-left font-medium">Completed</th>
                  <th className="px-6 py-3 text-left font-medium">Error</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                {tasksList.map((task) => (
                  <tr key={task.id} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                    <td className="whitespace-nowrap px-6 py-4 text-sm font-medium text-gray-900 dark:text-white">
                      <div>{task.label || task.type.replace(/_/g, ' ').replace(/\b\w/g, (l) => l.toUpperCase())}</div>
                      <div className="text-xs text-gray-500 dark:text-neutral-400">{task.category || ''}</div>
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm">
                      {statusBadge(task.status)}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-400">
                      {task.cluster_id ? (
                        <Link
                          href={`/clusters/${task.cluster_id}`}
                          className="text-blue-600 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-500"
                        >
                          {task.cluster_name || `${task.cluster_id.substring(0, 8)}…`}
                        </Link>
                      ) : (
                        <span className="text-gray-400">—</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-400">
                      {task.started_at
                        ? new Date(task.started_at).toLocaleString()
                        : task.created_at
                          ? new Date(task.created_at).toLocaleString()
                          : '—'}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-400">
                      {task.completed_at ? new Date(task.completed_at).toLocaleString() : '—'}
                    </td>
                    <td className="px-6 py-4 text-sm">
                      {task.error_message ? (
                        <div className="max-w-md">
                          <div className="flex items-start gap-2">
                            <AlertTriangle className="h-4 w-4 text-rose-500 dark:text-rose-400" />
                            <span className="text-xs text-rose-600 dark:text-rose-300 break-words">
                              {task.error_message.length > 140
                                ? `${task.error_message.substring(0, 140)}…`
                                : task.error_message}
                            </span>
                          </div>
                        </div>
                      ) : (
                        <span className="text-gray-400">—</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

