"use client";
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, Loader2, AlertCircle, X, Clock, Database, User, Activity, Trash2, AlertTriangle, CheckCircle2 } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface LongRunningQuery {
  pid: number;
  username?: string;
  database?: string;
  application_name?: string;
  client_addr?: string;
  state?: string;
  query?: string;
  query_start?: string;
  query_duration_seconds?: number;
  wait_event_type?: string;
  wait_event?: string;
  backend_type?: string;
}

interface BlockingQuery {
  blocked_pid: number;
  blocked_user?: string;
  blocked_statement?: string;
  blocking_pid: number;
  blocking_user?: string;
  blocking_statement?: string;
  blocked_app?: string;
  blocking_app?: string;
}

interface LongRunningQueryManagementPanelProps {
  clusterId: string;
}

export function LongRunningQueryManagementPanel({ clusterId }: LongRunningQueryManagementPanelProps) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'long-running' | 'blocking'>('long-running');
  const [minDuration, setMinDuration] = useState(60);
  const [selectedDatabase, setSelectedDatabase] = useState<string>('');

  const { data: longRunningQueries, isLoading: longRunningLoading, error: longRunningError, refetch: refetchLongRunning } = useQuery({
    queryKey: ['long-running-queries', clusterId, minDuration, selectedDatabase],
    queryFn: async () => {
      const params = new URLSearchParams({
        min_duration: minDuration.toString(),
        limit: '50',
      });
      if (selectedDatabase) {
        params.append('database', selectedDatabase);
      }
      const res = await fetch(`/api/clusters/${clusterId}/queries/long-running?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch long running queries');
      }
      return res.json() as Promise<LongRunningQuery[]>;
    },
    refetchInterval: 10000, // Refresh every 10 seconds
  });

  const { data: blockingQueries, isLoading: blockingLoading, error: blockingError, refetch: refetchBlocking } = useQuery({
    queryKey: ['blocking-queries', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/queries/blocking`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch blocking queries');
      }
      return res.json() as Promise<BlockingQuery[]>;
    },
    enabled: activeTab === 'blocking',
    refetchInterval: activeTab === 'blocking' ? 10000 : false,
  });

  const killQueryMutation = useMutation({
    mutationFn: async ({ pid, force }: { pid: number; force?: boolean }) => {
      const params = force ? '?force=true' : '';
      const res = await fetch(`/api/clusters/${clusterId}/queries/kill/${pid}${params}`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to kill query');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Query terminated successfully');
      queryClient.invalidateQueries({ queryKey: ['long-running-queries', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['blocking-queries', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to kill query');
    },
  });

  const handleKillQuery = (pid: number, force: boolean = false) => {
    if (confirm(`Are you sure you want to ${force ? 'terminate' : 'cancel'} query with PID ${pid}?`)) {
      killQueryMutation.mutate({ pid, force });
    }
  };

  const formatDuration = (seconds?: number) => {
    if (!seconds) return '-';
    if (seconds < 60) return `${seconds.toFixed(1)}s`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${(seconds % 60).toFixed(0)}s`;
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
  };

  const formatQuery = (query?: string) => {
    if (!query) return '-';
    return query.length > 100 ? `${query.substring(0, 100)}...` : query;
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Long Running Query Management</h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Monitor and manage long running queries and blocking queries
          </p>
        </div>
        <button
          onClick={() => activeTab === 'long-running' ? refetchLongRunning() : refetchBlocking()}
          disabled={activeTab === 'long-running' ? longRunningLoading : blockingLoading}
          className="px-3 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-gray-300 dark:border-neutral-700 dark:hover:bg-neutral-700 disabled:opacity-50"
        >
          <RefreshCw className={clsx('w-4 h-4', (activeTab === 'long-running' ? longRunningLoading : blockingLoading) && 'animate-spin')} />
        </button>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="-mb-px flex space-x-8">
          <button
            onClick={() => setActiveTab('long-running')}
            className={clsx(
              'py-2 px-1 border-b-2 font-medium text-sm',
              activeTab === 'long-running'
                ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-gray-400 dark:hover:text-gray-300'
            )}
          >
            Long Running Queries
          </button>
          <button
            onClick={() => setActiveTab('blocking')}
            className={clsx(
              'py-2 px-1 border-b-2 font-medium text-sm',
              activeTab === 'blocking'
                ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-gray-400 dark:hover:text-gray-300'
            )}
          >
            Blocking Queries
          </button>
        </nav>
      </div>

      {/* Filters for Long Running */}
      {activeTab === 'long-running' && (
        <div className="flex items-center gap-4 p-4 bg-gray-50 rounded-lg dark:bg-neutral-800">
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Min Duration (seconds):</label>
            <input
              type="number"
              value={minDuration}
              onChange={(e) => setMinDuration(Number(e.target.value))}
              min="1"
              className="w-24 px-3 py-1 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
            />
          </div>
          <div className="flex items-center gap-2">
            <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Database:</label>
            <input
              type="text"
              value={selectedDatabase}
              onChange={(e) => setSelectedDatabase(e.target.value)}
              placeholder="Filter by database"
              className="w-40 px-3 py-1 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
            />
          </div>
        </div>
      )}

      {/* Long Running Queries Table */}
      {activeTab === 'long-running' && (
        <>
          {longRunningError && (
            <div className="p-4 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-800">
              <div className="flex items-center gap-2 text-red-800 dark:text-red-200">
                <AlertCircle className="w-5 h-5" />
                <span className="font-medium">Error loading queries</span>
              </div>
              <p className="mt-1 text-sm text-red-600 dark:text-red-300">{(longRunningError as Error).message}</p>
            </div>
          )}

          {longRunningLoading && !longRunningQueries ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="w-8 h-8 animate-spin text-gray-400" />
            </div>
          ) : !longRunningQueries || longRunningQueries.length === 0 ? (
            <div className="p-8 text-center bg-gray-50 rounded-lg dark:bg-neutral-800">
              <Clock className="w-12 h-12 mx-auto text-gray-400 mb-4" />
              <p className="text-gray-600 dark:text-gray-400">No long running queries found</p>
            </div>
          ) : (
            <div className="overflow-hidden border border-gray-200 rounded-lg dark:border-neutral-700">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">PID</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">User</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Database</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Duration</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Query</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Actions</th>
                  </tr>
                </thead>
                <tbody className="bg-white divide-y divide-gray-200 dark:bg-neutral-900 dark:divide-neutral-700">
                  {longRunningQueries.map((query) => (
                    <tr key={query.pid} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900 dark:text-white">
                        {query.pid}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                        {query.username || '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                        {query.database || '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-4 h-4" />
                          {formatDuration(query.query_duration_seconds)}
                        </span>
                      </td>
                      <td className="px-6 py-4 text-sm text-gray-500 dark:text-gray-400">
                        <code className="text-xs bg-gray-100 dark:bg-neutral-800 px-2 py-1 rounded">
                          {formatQuery(query.query)}
                        </code>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => handleKillQuery(query.pid, false)}
                            disabled={killQueryMutation.isPending}
                            className="text-orange-600 hover:text-orange-900 dark:text-orange-400 dark:hover:text-orange-300 disabled:opacity-50"
                            title="Cancel query"
                          >
                            Cancel
                          </button>
                          <button
                            onClick={() => handleKillQuery(query.pid, true)}
                            disabled={killQueryMutation.isPending}
                            className="text-red-600 hover:text-red-900 dark:text-red-400 dark:hover:text-red-300 disabled:opacity-50"
                            title="Terminate query"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {/* Blocking Queries Table */}
      {activeTab === 'blocking' && (
        <>
          {blockingError && (
            <div className="p-4 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-800">
              <div className="flex items-center gap-2 text-red-800 dark:text-red-200">
                <AlertCircle className="w-5 h-5" />
                <span className="font-medium">Error loading blocking queries</span>
              </div>
              <p className="mt-1 text-sm text-red-600 dark:text-red-300">{(blockingError as Error).message}</p>
            </div>
          )}

          {blockingLoading && !blockingQueries ? (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="w-8 h-8 animate-spin text-gray-400" />
            </div>
          ) : !blockingQueries || blockingQueries.length === 0 ? (
            <div className="p-8 text-center bg-gray-50 rounded-lg dark:bg-neutral-800">
              <CheckCircle2 className="w-12 h-12 mx-auto text-green-400 mb-4" />
              <p className="text-gray-600 dark:text-gray-400">No blocking queries found</p>
            </div>
          ) : (
            <div className="overflow-hidden border border-gray-200 rounded-lg dark:border-neutral-700">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Blocked PID</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Blocked User</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Blocking PID</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Blocking User</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Blocked Statement</th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Actions</th>
                  </tr>
                </thead>
                <tbody className="bg-white divide-y divide-gray-200 dark:bg-neutral-900 dark:divide-neutral-700">
                  {blockingQueries.map((blocking, idx) => (
                    <tr key={`${blocking.blocked_pid}-${blocking.blocking_pid}-${idx}`} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-red-600 dark:text-red-400">
                        {blocking.blocked_pid}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                        {blocking.blocked_user || '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-orange-600 dark:text-orange-400">
                        {blocking.blocking_pid}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                        {blocking.blocking_user || '-'}
                      </td>
                      <td className="px-6 py-4 text-sm text-gray-500 dark:text-gray-400">
                        <code className="text-xs bg-gray-100 dark:bg-neutral-800 px-2 py-1 rounded">
                          {formatQuery(blocking.blocked_statement)}
                        </code>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                        <button
                          onClick={() => handleKillQuery(blocking.blocking_pid, true)}
                          disabled={killQueryMutation.isPending}
                          className="text-red-600 hover:text-red-900 dark:text-red-400 dark:hover:text-red-300 disabled:opacity-50"
                          title="Kill blocking query"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

