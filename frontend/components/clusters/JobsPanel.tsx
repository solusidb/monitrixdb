"use client";

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Clock, CheckCircle2, XCircle, RefreshCw, Loader2, Search,
  ChevronLeft, ChevronRight, AlertCircle, Play, Pause, Filter, X, Eye
} from 'lucide-react';
import clsx from 'clsx';

interface JobsPanelProps {
  clusterId: string;
}

type JobStatusFilter = 'all' | 'active' | 'failed' | 'succeeded' | 'queued' | 'cancelled';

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
  target_details?: Record<string, any>;
  summary?: string | null;
  error_message?: string | null;
  logs_uri?: string | null;
}

interface JobsApiResponse {
  total: number;
  limit: number;
  offset: number;
  items: JobListItem[];
  summary?: {
    total: number;
    status_counts: Record<string, number>;
    category_counts: Array<{ category: string; count: number }>;
    type_counts: Array<{ type: string; label: string; count: number }>;
  };
}

const JOBS_PAGE_SIZE = 25;

/** Keys whose values must never be shown in UI (payload display). */
const SENSITIVE_PAYLOAD_KEYS = new Set([
  'password', 'db_password', 'sudo_password', 'replication_password', 'redis_password',
  'ssh_password', 'ssh_sudo_password', 'key', 'secret', 'token', 'api_key', 'private_key',
]);

/** Returns a deep copy of obj with sensitive values replaced so they are never shown in UI. */
function redactPayload(obj: unknown): unknown {
  if (obj === null || typeof obj !== 'object') return obj;
  if (Array.isArray(obj)) return obj.map(redactPayload);
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(obj as Record<string, unknown>)) {
    const keyLower = k.toLowerCase();
    if (SENSITIVE_PAYLOAD_KEYS.has(keyLower) && v != null && String(v).length > 0) {
      out[k] = '********';
    } else if (v !== null && typeof v === 'object') {
      out[k] = Array.isArray(v) ? v.map(redactPayload) : redactPayload(v);
    } else {
      out[k] = v;
    }
  }
  return out;
}

const JOB_STATUS_FILTER_MAP: Record<JobStatusFilter, string[]> = {
  all: [],
  active: ['running', 'in_progress', 'processing', 'queued', 'pending', 'waiting'],
  failed: ['failed', 'errored', 'error'],
  succeeded: ['succeeded', 'completed', 'success'],
  queued: ['queued', 'pending', 'waiting'],
  cancelled: ['cancelled', 'canceled'],
};

export function JobsPanel({ clusterId }: JobsPanelProps) {
  const [statusFilter, setStatusFilter] = useState<JobStatusFilter>('all');
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [searchTerm, setSearchTerm] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [page, setPage] = useState(0);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);

  React.useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedSearch(searchTerm.trim());
      setPage(0);
    }, 350);
    return () => clearTimeout(handler);
  }, [searchTerm]);

  // Fetch selected job details
  const { data: jobDetails } = useQuery({
    queryKey: ['job-details', selectedJobId],
    queryFn: async () => {
      if (!selectedJobId) return null;
      const response = await api.get(`/tasks/${selectedJobId}`);
      return response.data;
    },
    enabled: !!selectedJobId,
  });

  const {
    data: jobsData,
    isLoading,
    isFetching,
    refetch,
  } = useQuery<JobsApiResponse>({
    queryKey: ['jobs', clusterId, statusFilter, typeFilter, debouncedSearch, page],
    queryFn: async () => {
      const params = new URLSearchParams();
      params.set('cluster_id', clusterId);
      params.set('limit', String(JOBS_PAGE_SIZE));
      params.set('offset', String(page * JOBS_PAGE_SIZE));
      
      const statusValues = JOB_STATUS_FILTER_MAP[statusFilter];
      if (statusFilter !== 'all' && statusValues.length > 0) {
        params.set('status', statusValues.join(','));
      }
      
      if (typeFilter && typeFilter !== 'all') {
        params.set('type', typeFilter);
      }
      
      if (debouncedSearch) {
        params.set('search', debouncedSearch);
      }

      const response = await api.get(`/tasks?${params.toString()}`);
      return response.data as JobsApiResponse;
    },
    refetchInterval: 10000,
    retry: 2,
    enabled: Boolean(clusterId),
  });

  const jobs = jobsData?.items ?? [];
  const total = jobsData?.total ?? 0;
  const totalPages = Math.ceil(total / JOBS_PAGE_SIZE);
  const summary = jobsData?.summary;

  const getStatusIcon = (status: string) => {
    const statusLower = status.toLowerCase();
    if (['succeeded', 'completed', 'success'].includes(statusLower)) {
      return <CheckCircle2 className="h-4 w-4 text-green-600 dark:text-green-400" />;
    }
    if (['failed', 'errored', 'error'].includes(statusLower)) {
      return <XCircle className="h-4 w-4 text-red-600 dark:text-red-400" />;
    }
    if (['running', 'in_progress', 'processing'].includes(statusLower)) {
      return <RefreshCw className="h-4 w-4 text-blue-600 dark:text-blue-400 animate-spin" />;
    }
    return <Clock className="h-4 w-4 text-gray-600 dark:text-neutral-400" />;
  };

  const getStatusColor = (status: string) => {
    const statusLower = status.toLowerCase();
    if (['succeeded', 'completed', 'success'].includes(statusLower)) {
      return 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400';
    }
    if (['failed', 'errored', 'error'].includes(statusLower)) {
      return 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400';
    }
    if (['running', 'in_progress', 'processing'].includes(statusLower)) {
      return 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400';
    }
    if (['queued', 'pending', 'waiting'].includes(statusLower)) {
      return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400';
    }
    return 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400';
  };

  const formatDuration = (seconds?: number | null): string => {
    if (!seconds) return '—';
    if (seconds < 60) return `${seconds.toFixed(1)}s`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`;
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    return `${hours}h ${minutes}m`;
  };

  const formatTimeAgo = (dateString?: string | null): string => {
    if (!dateString) return '—';
    try {
      const date = new Date(dateString);
      const now = new Date();
      const diffMs = now.getTime() - date.getTime();
      const diffSecs = Math.floor(diffMs / 1000);
      const diffMins = Math.floor(diffSecs / 60);
      const diffHours = Math.floor(diffMins / 60);
      const diffDays = Math.floor(diffHours / 24);

      if (diffSecs < 60) return `${diffSecs} second${diffSecs !== 1 ? 's' : ''} ago`;
      if (diffMins < 60) return `${diffMins} minute${diffMins !== 1 ? 's' : ''} ago`;
      if (diffHours < 24) return `${diffHours} hour${diffHours !== 1 ? 's' : ''} ago`;
      if (diffDays < 30) return `${diffDays} day${diffDays !== 1 ? 's' : ''} ago`;
      return date.toLocaleDateString();
    } catch {
      return '—';
    }
  };

  const typeOptions = React.useMemo(() => {
    const options: Array<{ value: string; label: string; count?: number }> = [
      { value: 'all', label: 'All job types' },
    ];
    if (summary) {
      summary.category_counts.forEach((item) => {
        options.push({
          value: `category:${item.category}`,
          label: `${item.category} (all)`,
          count: item.count,
        });
      });
      summary.type_counts.forEach((item) => {
        options.push({
          value: item.type,
          label: item.label,
          count: item.count,
        });
      });
    }
    return options;
  }, [summary]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold text-gray-900 dark:text-white">Jobs</h2>
          <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
            View and manage cluster jobs and tasks
          </p>
        </div>
        <button
          onClick={() => refetch()}
          disabled={isFetching}
          className="flex items-center gap-2 px-4 py-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 disabled:opacity-50"
        >
          {isFetching ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          <span className="text-sm">Refresh</span>
        </button>
      </div>

      {/* Stats */}
      {summary && (
        <div className="grid grid-cols-1 md:grid-cols-5 gap-4">
          <div className="rounded-xl border border-gray-200 bg-white p-4 dark:bg-neutral-900 dark:border-neutral-800">
            <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">Total</div>
            <div className="text-2xl font-bold text-gray-900 dark:text-white">{summary.total}</div>
          </div>
          <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
            <div className="text-sm text-blue-700 dark:text-blue-400 mb-1">Running</div>
            <div className="text-2xl font-bold text-blue-600 dark:text-blue-400">
              {(summary.status_counts.running || 0) + (summary.status_counts.in_progress || 0)}
            </div>
          </div>
          <div className="rounded-xl border border-green-200 bg-green-50 p-4 dark:border-green-900 dark:bg-green-950/20">
            <div className="text-sm text-green-700 dark:text-green-400 mb-1">Succeeded</div>
            <div className="text-2xl font-bold text-green-600 dark:text-green-400">
              {(summary.status_counts.succeeded || 0) + (summary.status_counts.completed || 0)}
            </div>
          </div>
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
            <div className="text-sm text-red-700 dark:text-red-400 mb-1">Failed</div>
            <div className="text-2xl font-bold text-red-600 dark:text-red-400">
              {(summary.status_counts.failed || 0) + (summary.status_counts.error || 0)}
            </div>
          </div>
          <div className="rounded-xl border border-yellow-200 bg-yellow-50 p-4 dark:border-yellow-900 dark:bg-yellow-950/20">
            <div className="text-sm text-yellow-700 dark:text-yellow-400 mb-1">Queued</div>
            <div className="text-2xl font-bold text-yellow-600 dark:text-yellow-400">
              {(summary.status_counts.queued || 0) + (summary.status_counts.pending || 0)}
            </div>
          </div>
        </div>
      )}

      {/* Filters */}
      <div className="flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2">
          <Filter className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as JobStatusFilter);
              setPage(0);
            }}
            className="px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
          >
            <option value="all">All Status</option>
            <option value="active">Active</option>
            <option value="succeeded">Succeeded</option>
            <option value="failed">Failed</option>
            <option value="queued">Queued</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </div>

        <select
          value={typeFilter}
          onChange={(e) => {
            setTypeFilter(e.target.value);
            setPage(0);
          }}
          className="px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
        >
          {typeOptions.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label} {opt.count !== undefined ? `(${opt.count})` : ''}
            </option>
          ))}
        </select>

        <div className="flex-1 min-w-[200px]">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
            <input
              type="text"
              placeholder="Search jobs..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full pl-10 pr-4 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
            />
          </div>
        </div>
      </div>

      {/* Jobs Table */}
      <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden">
        {isLoading ? (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="h-8 w-8 animate-spin text-purple-600" />
          </div>
        ) : jobs.length === 0 ? (
          <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
            <AlertCircle className="h-12 w-12 mb-4 opacity-50" />
            <p className="text-lg font-medium">No jobs found</p>
            <p className="text-sm mt-1">
              {debouncedSearch || statusFilter !== 'all' || typeFilter !== 'all'
                ? 'Try adjusting your filters'
                : 'No jobs have been created for this cluster yet'}
            </p>
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Status</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Job</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Category</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Created</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Duration</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Summary</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((job) => (
                    <tr
                      key={job.id}
                      className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800"
                    >
                      <td className="py-3 px-4">
                        <div className="flex items-center gap-2">
                          {getStatusIcon(job.status)}
                          <span className={clsx('px-2 py-1 rounded text-xs font-medium', getStatusColor(job.status))}>
                            {job.status}
                          </span>
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <div>
                          <div className="font-medium text-gray-900 dark:text-white">{job.label}</div>
                          <div className="text-xs text-gray-500 dark:text-neutral-400 font-mono">{job.id.substring(0, 8)}</div>
                        </div>
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        {job.category}
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        {formatTimeAgo(job.created_at)}
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        {formatDuration(job.duration_seconds)}
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400 max-w-md">
                        {(job.summary || job.error_message) ? (
                          <button
                            onClick={() => setSelectedJobId(job.id)}
                            className="text-left w-full truncate hover:text-purple-600 dark:hover:text-purple-400 transition-colors cursor-pointer flex items-center gap-1 group"
                            title="Click to view details"
                          >
                            <span className="truncate">{job.summary || job.error_message}</span>
                            <Eye className="h-3 w-3 opacity-0 group-hover:opacity-100 transition-opacity flex-shrink-0" />
                          </button>
                        ) : (
                          <span className="text-gray-400 dark:text-neutral-500">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Job Details Modal */}
            {selectedJobId && (
              <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50" onClick={() => setSelectedJobId(null)}>
                <div className="relative w-full max-w-3xl max-h-[90vh] rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 flex flex-col" onClick={(e) => e.stopPropagation()}>
                  <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
                    <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Job Details</h3>
                    <button
                      onClick={() => setSelectedJobId(null)}
                      className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
                    >
                      <X className="h-5 w-5" />
                    </button>
                  </div>
                  <div className="flex-1 overflow-y-auto p-6">
                    {jobDetails ? (
                      <div className="space-y-4">
                        {/* Basic Info */}
                        <div className="grid grid-cols-2 gap-4">
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Job ID</p>
                            <p className="text-sm font-mono text-gray-900 dark:text-white">{jobDetails.id}</p>
                          </div>
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Status</p>
                            <div className="flex items-center gap-2">
                              {getStatusIcon(jobDetails.status)}
                              <span className={clsx('px-2 py-1 rounded text-xs font-medium', getStatusColor(jobDetails.status))}>
                                {jobDetails.status}
                              </span>
                            </div>
                          </div>
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Type</p>
                            <p className="text-sm text-gray-900 dark:text-white">{jobDetails.type || '—'}</p>
                          </div>
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Category</p>
                            <p className="text-sm text-gray-900 dark:text-white">{jobDetails.category || '—'}</p>
                          </div>
                          {jobDetails.created_at && (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Created</p>
                              <p className="text-sm text-gray-900 dark:text-white">{new Date(jobDetails.created_at).toLocaleString()}</p>
                            </div>
                          )}
                          {jobDetails.started_at && (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Started</p>
                              <p className="text-sm text-gray-900 dark:text-white">{new Date(jobDetails.started_at).toLocaleString()}</p>
                            </div>
                          )}
                          {jobDetails.completed_at && (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Completed</p>
                              <p className="text-sm text-gray-900 dark:text-white">{new Date(jobDetails.completed_at).toLocaleString()}</p>
                            </div>
                          )}
                          {jobDetails.duration_seconds && (
                            <div>
                              <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">Duration</p>
                              <p className="text-sm text-gray-900 dark:text-white">{formatDuration(jobDetails.duration_seconds)}</p>
                            </div>
                          )}
                        </div>

                        {/* Summary */}
                        {jobDetails.summary && (
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-2">Summary</p>
                            <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                              <p className="text-sm text-gray-900 dark:text-white whitespace-pre-wrap">{jobDetails.summary}</p>
                            </div>
                          </div>
                        )}

                        {/* Error Message */}
                        {jobDetails.error_message && (
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-wide text-red-600 dark:text-red-400 mb-2">Error Message</p>
                            <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
                              <p className="text-sm text-red-800 dark:text-red-300 whitespace-pre-wrap">{jobDetails.error_message}</p>
                            </div>
                          </div>
                        )}

                        {/* Payload (sensitive fields redacted) */}
                        {jobDetails.payload && Object.keys(jobDetails.payload).length > 0 && (
                          <div>
                            <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-2">Payload</p>
                            <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                              <pre className="text-xs text-gray-900 dark:text-white overflow-x-auto">
                                {JSON.stringify(redactPayload(jobDetails.payload), null, 2)}
                              </pre>
                            </div>
                          </div>
                        )}

                        {/* Logs Link */}
                        {jobDetails.logs_uri && (
                          <div>
                            <a
                              href={jobDetails.logs_uri}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-2 text-sm text-purple-600 hover:text-purple-700 dark:text-purple-400 dark:hover:text-purple-300"
                            >
                              <Eye className="h-4 w-4" />
                              View Logs
                            </a>
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="flex items-center justify-center p-8">
                        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
                      </div>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* Pagination */}
            {totalPages > 1 && (
              <div className="flex items-center justify-between border-t border-gray-200 dark:border-neutral-700 px-4 py-3">
                <div className="text-sm text-gray-600 dark:text-neutral-400">
                  Showing {page * JOBS_PAGE_SIZE + 1} to {Math.min((page + 1) * JOBS_PAGE_SIZE, total)} of {total} jobs
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                    disabled={page === 0}
                    className="p-2 rounded border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span className="text-sm text-gray-600 dark:text-neutral-400">
                    Page {page + 1} of {totalPages}
                  </span>
                  <button
                    onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                    disabled={page >= totalPages - 1}
                    className="p-2 rounded border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

