"use client";
import { useState, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  FileText, Search, Filter, Calendar, User, Activity, AlertCircle,
  Loader2, ChevronLeft, ChevronRight, Eye, Download, RefreshCw
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';
import { AdvancedFilters } from '@/components/audit/AdvancedFilters';
import { AuditLogDetailModal } from '@/components/audit/AuditLogDetailModal';
import { authHeaders, getActiveOrganizationId } from '@/lib/tenancy';

interface AuditLog {
  id: string;
  action: string;
  user_id?: string;
  user_email?: string;
  username?: string;
  ip_address?: string;
  method?: string;
  path?: string;
  status: string;
  status_code?: number;
  details?: any;
  error_message?: string;
  timestamp: string;
}

interface AuditStats {
  total: number;
  by_status: Record<string, number>;
  by_action: Record<string, number>;
}

export default function AuditLogsPage() {
  const [page, setPage] = useState(1);
  const [limit] = useState(50);
  const [selectedLog, setSelectedLog] = useState<AuditLog | null>(null);
  const [showDetailModal, setShowDetailModal] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [filters, setFilters] = useState({
    action: '',
    status: '',
    user_id: '',
    dateFrom: '',
    dateTo: '',
  });

  const activeOrgId = typeof window !== 'undefined' ? getActiveOrganizationId() : null;

  // Fetch audit logs
  const { data: logsData, isLoading, error, refetch } = useQuery({
    queryKey: ['audit-logs', page, limit, filters, activeOrgId],
    queryFn: async () => {
      const params = new URLSearchParams();
      params.set('limit', String(limit));
      params.set('offset', String((page - 1) * limit));
      if (filters.action) params.set('action', filters.action);
      if (filters.status) params.set('status', filters.status);
      if (filters.user_id) params.set('user_id', filters.user_id);
      if (filters.dateFrom) params.set('date_from', filters.dateFrom);
      if (filters.dateTo) params.set('date_to', filters.dateTo);

      const response = await fetch(`/api/audit/logs?${params.toString()}`, {
        headers: { ...authHeaders() },
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch audit logs');
      }
      return response.json() as Promise<{ logs: AuditLog[]; total: number; limit: number; offset: number }>;
    },
  });

  // Fetch audit stats
  const { data: stats } = useQuery({
    queryKey: ['audit-stats', activeOrgId],
    queryFn: async () => {
      const response = await fetch('/api/audit/stats', {
        headers: { ...authHeaders() },
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch audit stats');
      }
      return response.json() as Promise<AuditStats>;
    },
  });

  const handleViewDetail = (log: AuditLog) => {
    setSelectedLog(log);
    setShowDetailModal(true);
  };

  const handleClearFilters = () => {
    setFilters({
      action: '',
      status: '',
      user_id: '',
      dateFrom: '',
      dateTo: '',
    });
    setPage(1);
  };

  const formatDate = (dateString: string) => {
    try {
      const date = new Date(dateString);
      return date.toLocaleString('en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      });
    } catch {
      return dateString;
    }
  };

  const getStatusColor = (status: string) => {
    switch (status.toLowerCase()) {
      case 'success':
        return 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300';
      case 'failure':
        return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300';
      case 'error':
        return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300';
      default:
        return 'bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300';
    }
  };

  const totalPages = logsData ? Math.ceil(logsData.total / limit) : 0;

  return (
    <div className="space-y-6 p-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Audit Logs</h1>
          <p className="text-sm text-gray-500 dark:text-neutral-400">
            Track and monitor all system activities and user actions
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowFilters(!showFilters)}
            className="flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
            <Filter className="h-4 w-4" />
            Filters
          </button>
          <button
            onClick={() => refetch()}
            className="flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
        </div>
      </div>

      {/* Stats Cards */}
      {stats && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-gray-500 dark:text-neutral-400">Total Logs</p>
                <p className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">{stats.total.toLocaleString()}</p>
              </div>
              <FileText className="h-8 w-8 text-blue-600 dark:text-blue-400" />
            </div>
          </div>
          <div className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-gray-500 dark:text-neutral-400">Success</p>
                <p className="mt-1 text-2xl font-bold text-green-600 dark:text-green-400">
                  {stats.by_status?.success?.toLocaleString() || 0}
                </p>
              </div>
              <Activity className="h-8 w-8 text-green-600 dark:text-green-400" />
            </div>
          </div>
          <div className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-gray-500 dark:text-neutral-400">Failures</p>
                <p className="mt-1 text-2xl font-bold text-red-600 dark:text-red-400">
                  {(stats.by_status?.failure || 0) + (stats.by_status?.error || 0)}
                </p>
              </div>
              <AlertCircle className="h-8 w-8 text-red-600 dark:text-red-400" />
            </div>
          </div>
          <div className="rounded-lg border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-medium text-gray-500 dark:text-neutral-400">Top Action</p>
                <p className="mt-1 text-sm font-bold text-gray-900 dark:text-white">
                  {stats.by_action && Object.keys(stats.by_action).length > 0
                    ? Object.entries(stats.by_action).sort((a, b) => b[1] - a[1])[0][0]
                    : 'N/A'}
                </p>
              </div>
              <Activity className="h-8 w-8 text-purple-600 dark:text-purple-400" />
            </div>
          </div>
        </div>
      )}

      {/* Filters Panel */}
      {showFilters && (
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <AdvancedFilters
            filters={filters}
            onFiltersChange={setFilters}
            onClear={handleClearFilters}
          />
        </div>
      )}

      {/* Logs Table */}
      <div className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        {isLoading ? (
          <div className="flex items-center justify-center p-12">
            <Loader2 className="h-6 w-6 animate-spin text-blue-600 dark:text-blue-400" />
          </div>
        ) : error ? (
          <div className="rounded-lg border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
            <div className="flex items-center gap-3">
              <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
              <div>
                <h3 className="text-sm font-semibold text-red-800 dark:text-red-300">Error Loading Audit Logs</h3>
                <p className="mt-1 text-sm text-red-700 dark:text-red-400">
                  {error instanceof Error ? error.message : 'Failed to load audit logs'}
                </p>
              </div>
            </div>
          </div>
        ) : logsData && logsData.logs.length > 0 ? (
          <>
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Timestamp
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Action
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      User
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Method / Path
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Status
                    </th>
                    <th className="px-6 py-3 text-right text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-800 dark:bg-neutral-900">
                  {logsData.logs.map((log) => (
                    <tr key={log.id} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                      <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                        {formatDate(log.timestamp)}
                      </td>
                      <td className="px-6 py-4 text-sm font-medium text-gray-900 dark:text-white">
                        {log.action}
                      </td>
                      <td className="px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                        {log.username || log.user_email || log.user_id || '—'}
                      </td>
                      <td className="px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                        <div className="flex items-center gap-2">
                          {log.method && (
                            <span className="rounded px-2 py-0.5 text-xs font-mono font-semibold bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
                              {log.method}
                            </span>
                          )}
                          {log.path && (
                            <code className="text-xs font-mono text-gray-500 dark:text-neutral-400">
                              {log.path.length > 40 ? `${log.path.substring(0, 40)}...` : log.path}
                            </code>
                          )}
                        </div>
                      </td>
                      <td className="px-6 py-4 text-sm">
                        <span className={clsx(
                          "inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold",
                          getStatusColor(log.status)
                        )}>
                          {log.status}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-6 py-4 text-right text-sm font-medium">
                        <button
                          onClick={() => handleViewDetail(log)}
                          className="rounded-lg p-2 text-gray-600 hover:bg-blue-50 hover:text-blue-600 dark:text-neutral-400 dark:hover:bg-blue-950/20 dark:hover:text-blue-400"
                          title="View details"
                        >
                          <Eye className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Pagination */}
            {totalPages > 1 && (
              <div className="flex items-center justify-between border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
                <div className="text-sm text-gray-600 dark:text-neutral-400">
                  Showing {(page - 1) * limit + 1} to {Math.min(page * limit, logsData.total)} of {logsData.total} logs
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setPage(p => Math.max(1, p - 1))}
                    disabled={page === 1}
                    className="rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span className="text-sm text-gray-700 dark:text-neutral-300">
                    Page {page} of {totalPages}
                  </span>
                  <button
                    onClick={() => setPage(p => Math.min(totalPages, p + 1))}
                    disabled={page >= totalPages}
                    className="rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 disabled:cursor-not-allowed dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            )}
          </>
        ) : (
          <div className="p-12 text-center">
            <FileText className="mx-auto h-12 w-12 text-gray-400 dark:text-neutral-500" />
            <h3 className="mt-4 text-sm font-semibold text-gray-900 dark:text-white">No audit logs found</h3>
            <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">
              No audit logs match your current filters.
            </p>
          </div>
        )}
      </div>

      {/* Detail Modal */}
      {showDetailModal && selectedLog && (
        <AuditLogDetailModal
          log={selectedLog}
          onClose={() => {
            setShowDetailModal(false);
            setSelectedLog(null);
          }}
        />
      )}
    </div>
  );
}













