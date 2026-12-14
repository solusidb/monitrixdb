"use client";

import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  RefreshCw, Loader2, AlertCircle, Lock, Search, X, 
  AlertTriangle, Zap, Activity, BarChart3, Shield, CheckCircle2
} from 'lucide-react';
import { toast } from 'react-toastify';

interface LockManagementPanelProps {
  clusterId: string;
  defaultDatabase?: string;
}

interface LockInfo {
  locktype: string;
  database: string;
  relation: string | null;
  page: number | null;
  tuple: number | null;
  virtualxid: string | null;
  transactionid: number | null;
  classid: number | null;
  objid: number | null;
  objsubid: number | null;
  virtualtransaction: string;
  pid: number;
  mode: string;
  granted: boolean;
  fastpath: boolean;
  wait_start: string | null;
  wait_duration_ms: number | null;
  query: string | null;
  query_start: string | null;
  state: string | null;
  application_name: string | null;
  client_addr: string | null;
  username: string | null;
}

interface BlockingChain {
  blocked_pid: number;
  blocked_query: string;
  blocked_username: string;
  blocked_application: string;
  blocking_pid: number;
  blocking_query: string;
  blocking_username: string;
  blocking_application: string;
  lock_mode: string;
  wait_duration_ms: number;
  lock_type: string;
}

interface DeadlockInfo {
  deadlock_time: string;
  deadlock_pids: number[];
  deadlock_queries: string[];
  deadlock_locks: Array<Record<string, any>>;
  resolution_recommendation: string;
}

interface LockSummary {
  total_locks: number;
  granted_locks: number;
  waiting_locks: number;
  blocking_chains: number;
  deadlocks_detected: number;
  lock_types: Record<string, number>;
  lock_modes: Record<string, number>;
}

export function LockManagementPanel({ clusterId, defaultDatabase = "postgres" }: LockManagementPanelProps) {
  const [selectedDatabase, setSelectedDatabase] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'overview' | 'locks' | 'blocking' | 'deadlocks'>('overview');
  const [searchTerm, setSearchTerm] = useState('');
  const [autoRefresh, setAutoRefresh] = useState(true);
  
  const queryClient = useQueryClient();

  // Lock summary query
  const { data: summaryData, isLoading: isLoadingSummary } = useQuery<LockSummary>({
    queryKey: ['locks-summary', clusterId, selectedDatabase],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (selectedDatabase) params.append('database', selectedDatabase);
      
      const res = await fetch(`/api/clusters/${clusterId}/locks/summary?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch lock summary');
      }
      return res.json();
    },
    refetchInterval: autoRefresh ? 5000 : false,
  });

  // Locks list query
  const { data: locksData, isLoading: isLoadingLocks, refetch: refetchLocks } = useQuery<LockInfo[]>({
    queryKey: ['locks-list', clusterId, selectedDatabase],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (selectedDatabase) params.append('database', selectedDatabase);
      
      const res = await fetch(`/api/clusters/${clusterId}/locks/list?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch locks');
      }
      return res.json();
    },
    enabled: activeTab === 'locks',
    refetchInterval: autoRefresh ? 5000 : false,
  });

  // Blocking chains query
  const { data: blockingData, isLoading: isLoadingBlocking, refetch: refetchBlocking } = useQuery<BlockingChain[]>({
    queryKey: ['locks-blocking', clusterId, selectedDatabase],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (selectedDatabase) params.append('database', selectedDatabase);
      
      const res = await fetch(`/api/clusters/${clusterId}/locks/blocking?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch blocking chains');
      }
      return res.json();
    },
    enabled: activeTab === 'blocking',
    refetchInterval: autoRefresh ? 5000 : false,
  });

  // Deadlocks query
  const { data: deadlocksData, isLoading: isLoadingDeadlocks, refetch: refetchDeadlocks } = useQuery<DeadlockInfo[]>({
    queryKey: ['locks-deadlocks', clusterId, selectedDatabase],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (selectedDatabase) params.append('database', selectedDatabase);
      
      const res = await fetch(`/api/clusters/${clusterId}/locks/deadlocks?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to detect deadlocks');
      }
      return res.json();
    },
    enabled: activeTab === 'deadlocks',
    refetchInterval: autoRefresh ? 5000 : false,
  });

  // Kill query mutation
  const killQueryMutation = useMutation({
    mutationFn: async (data: { pid: number; terminate?: boolean }) => {
      const res = await fetch(`/api/clusters/${clusterId}/locks/kill`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to kill query');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Query/process terminated successfully');
      queryClient.invalidateQueries({ queryKey: ['locks'] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to kill query');
    },
  });

  const filteredLocks = locksData?.filter(lock => {
    if (!searchTerm) return true;
    const search = searchTerm.toLowerCase();
    return (
      lock.pid.toString().includes(search) ||
      lock.username?.toLowerCase().includes(search) ||
      lock.query?.toLowerCase().includes(search) ||
      lock.relation?.toLowerCase().includes(search) ||
      lock.mode.toLowerCase().includes(search)
    );
  }) || [];

  const formatDuration = (ms: number | null) => {
    if (!ms) return '-';
    if (ms < 1000) return `${ms.toFixed(0)}ms`;
    if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`;
    return `${(ms / 60000).toFixed(1)}m`;
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Lock Management & Deadlock Detection</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Monitor locks, detect blocking queries and deadlocks, manage query termination
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={selectedDatabase || ''}
            onChange={(e) => setSelectedDatabase(e.target.value || null)}
            className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
          >
            <option value="">All Databases</option>
            <option value="postgres">postgres</option>
          </select>
          <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-neutral-300">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="h-4 w-4"
            />
            Auto-refresh
          </label>
          <button
            onClick={() => {
              refetchLocks();
              refetchBlocking();
              refetchDeadlocks();
            }}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="flex space-x-8">
          {[
            { key: 'overview', label: 'Overview', icon: BarChart3 },
            { key: 'locks', label: 'All Locks', icon: Lock },
            { key: 'blocking', label: 'Blocking Chains', icon: AlertTriangle },
            { key: 'deadlocks', label: 'Deadlocks', icon: Zap },
          ].map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.key;
            return (
              <button
                key={tab.key}
                onClick={() => setActiveTab(tab.key as any)}
                className={`flex items-center gap-2 border-b-2 py-4 px-1 text-sm font-medium transition-colors ${
                  isActive
                    ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                    : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Overview Tab */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          {isLoadingSummary ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
            </div>
          ) : summaryData ? (
            <>
              {/* Summary Cards */}
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
                  <div className="text-sm text-gray-600 dark:text-neutral-400">Total Locks</div>
                  <div className="text-2xl font-bold text-gray-900 dark:text-white">{summaryData.total_locks}</div>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
                  <div className="text-sm text-gray-600 dark:text-neutral-400">Granted</div>
                  <div className="text-2xl font-bold text-green-600 dark:text-green-400">{summaryData.granted_locks}</div>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
                  <div className="text-sm text-gray-600 dark:text-neutral-400">Waiting</div>
                  <div className="text-2xl font-bold text-yellow-600 dark:text-yellow-400">{summaryData.waiting_locks}</div>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
                  <div className="text-sm text-gray-600 dark:text-neutral-400">Blocking Chains</div>
                  <div className="text-2xl font-bold text-red-600 dark:text-red-400">{summaryData.blocking_chains}</div>
                </div>
              </div>

              {/* Lock Types */}
              <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
                <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
                  <h4 className="font-semibold text-gray-900 dark:text-white">Lock Types</h4>
                </div>
                <div className="p-6">
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                    {Object.entries(summaryData.lock_types).map(([type, count]) => (
                      <div key={type} className="text-center">
                        <div className="text-2xl font-bold text-gray-900 dark:text-white">{count as number}</div>
                        <div className="text-sm text-gray-600 dark:text-neutral-400">{type}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Lock Modes */}
              <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
                <div className="border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
                  <h4 className="font-semibold text-gray-900 dark:text-white">Lock Modes</h4>
                </div>
                <div className="p-6">
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                    {Object.entries(summaryData.lock_modes).map(([mode, count]) => (
                      <div key={mode} className="text-center">
                        <div className="text-2xl font-bold text-gray-900 dark:text-white">{count as number}</div>
                        <div className="text-sm text-gray-600 dark:text-neutral-400">{mode}</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </>
          ) : null}
        </div>
      )}

      {/* All Locks Tab */}
      {activeTab === 'locks' && (
        <div className="space-y-4">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              type="text"
              placeholder="Search locks by PID, username, query, relation..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full rounded-md border border-gray-300 bg-white pl-10 pr-4 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
            />
          </div>

          <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
            {isLoadingLocks ? (
              <div className="flex items-center justify-center p-8">
                <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
              </div>
            ) : filteredLocks.length === 0 ? (
              <div className="p-8 text-center text-gray-500 dark:text-neutral-400">
                No locks found
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-gray-50 dark:bg-neutral-800">
                    <tr>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">PID</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">Username</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">Lock Type</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">Mode</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">Relation</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">Status</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">Wait Duration</th>
                      <th className="px-4 py-3 text-left text-xs font-semibold text-gray-600 dark:text-neutral-400">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 dark:divide-neutral-800">
                    {filteredLocks.map((lock, idx) => (
                      <tr key={idx} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                        <td className="px-4 py-3 text-sm font-mono text-gray-900 dark:text-white">{lock.pid}</td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">{lock.username || '-'}</td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">{lock.locktype}</td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">{lock.mode}</td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">{lock.relation || '-'}</td>
                        <td className="px-4 py-3 text-sm">
                          {lock.granted ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-1 text-xs font-medium text-green-800 dark:bg-green-900 dark:text-green-200">
                              <Shield className="h-3 w-3" />
                              Granted
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded-full bg-yellow-100 px-2 py-1 text-xs font-medium text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200">
                              <AlertCircle className="h-3 w-3" />
                              Waiting
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">
                          {formatDuration(lock.wait_duration_ms)}
                        </td>
                        <td className="px-4 py-3 text-sm">
                          <button
                            onClick={() => {
                              if (confirm(`Kill process ${lock.pid}?`)) {
                                killQueryMutation.mutate({ pid: lock.pid, terminate: true });
                              }
                            }}
                            className="text-red-600 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
                            title="Kill process"
                          >
                            <X className="h-4 w-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Blocking Chains Tab */}
      {activeTab === 'blocking' && (
        <div className="space-y-4">
          {isLoadingBlocking ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
            </div>
          ) : blockingData && blockingData.length > 0 ? (
            <div className="space-y-4">
              {blockingData.map((chain, idx) => (
                <div key={idx} className="rounded-xl border border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-900/20 p-6">
                  <div className="flex items-start justify-between mb-4">
                    <div>
                      <h4 className="font-semibold text-red-900 dark:text-red-200 mb-2">Blocking Chain</h4>
                      <div className="text-sm text-red-700 dark:text-red-300">
                        Wait Duration: {formatDuration(chain.wait_duration_ms)}
                      </div>
                    </div>
                    <div className="flex gap-2">
                      <button
                        onClick={() => {
                          if (confirm(`Kill blocking process ${chain.blocking_pid}?`)) {
                            killQueryMutation.mutate({ pid: chain.blocking_pid, terminate: true });
                          }
                        }}
                        className="rounded-md bg-red-600 px-3 py-1 text-sm font-medium text-white hover:bg-red-700"
                      >
                        Kill Blocking
                      </button>
                      <button
                        onClick={() => {
                          if (confirm(`Kill blocked process ${chain.blocked_pid}?`)) {
                            killQueryMutation.mutate({ pid: chain.blocked_pid, terminate: true });
                          }
                        }}
                        className="rounded-md border border-red-600 px-3 py-1 text-sm font-medium text-red-600 hover:bg-red-50 dark:border-red-400 dark:text-red-400"
                      >
                        Kill Blocked
                      </button>
                    </div>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="rounded-lg border border-red-200 bg-white p-4 dark:border-red-800 dark:bg-neutral-900">
                      <div className="text-xs font-semibold text-red-700 dark:text-red-300 mb-2">BLOCKED (PID: {chain.blocked_pid})</div>
                      <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">
                        <strong>User:</strong> {chain.blocked_username}
                      </div>
                      <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">
                        <strong>App:</strong> {chain.blocked_application}
                      </div>
                      <div className="text-xs font-mono text-gray-500 dark:text-neutral-500 mt-2 bg-gray-50 dark:bg-neutral-800 p-2 rounded">
                        {chain.blocked_query?.substring(0, 200) || 'No query'}...
                      </div>
                    </div>
                    <div className="rounded-lg border border-red-200 bg-white p-4 dark:border-red-800 dark:bg-neutral-900">
                      <div className="text-xs font-semibold text-red-700 dark:text-red-300 mb-2">BLOCKING (PID: {chain.blocking_pid})</div>
                      <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">
                        <strong>User:</strong> {chain.blocking_username}
                      </div>
                      <div className="text-sm text-gray-600 dark:text-neutral-400 mb-1">
                        <strong>App:</strong> {chain.blocking_application}
                      </div>
                      <div className="text-xs font-mono text-gray-500 dark:text-neutral-500 mt-2 bg-gray-50 dark:bg-neutral-800 p-2 rounded">
                        {chain.blocking_query?.substring(0, 200) || 'No query'}...
                      </div>
                    </div>
                  </div>
                  <div className="mt-4 text-xs text-gray-500 dark:text-neutral-400">
                    <strong>Lock:</strong> {chain.lock_type} / {chain.lock_mode}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="rounded-xl border border-gray-200 bg-white p-8 text-center dark:border-neutral-800 dark:bg-neutral-900">
              <CheckCircle2 className="h-12 w-12 text-green-500 mx-auto mb-4" />
              <div className="text-lg font-semibold text-gray-900 dark:text-white mb-2">No Blocking Chains</div>
              <div className="text-sm text-gray-600 dark:text-neutral-400">All queries are running smoothly</div>
            </div>
          )}
        </div>
      )}

      {/* Deadlocks Tab */}
      {activeTab === 'deadlocks' && (
        <div className="space-y-4">
          {isLoadingDeadlocks ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
            </div>
          ) : deadlocksData && deadlocksData.length > 0 ? (
            <div className="space-y-4">
              {deadlocksData.map((deadlock, idx) => (
                <div key={idx} className="rounded-xl border border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-900/20 p-6">
                  <div className="flex items-start justify-between mb-4">
                    <div>
                      <h4 className="font-semibold text-red-900 dark:text-red-200 mb-2">Deadlock Detected</h4>
                      <div className="text-sm text-red-700 dark:text-red-300">
                        Time: {new Date(deadlock.deadlock_time).toLocaleString()}
                      </div>
                      <div className="text-sm text-red-700 dark:text-red-300">
                        PIDs: {deadlock.deadlock_pids.join(', ')}
                      </div>
                    </div>
                    <button
                      onClick={() => {
                        if (confirm(`Kill all deadlocked processes?`)) {
                          deadlock.deadlock_pids.forEach(pid => {
                            killQueryMutation.mutate({ pid, terminate: true });
                          });
                        }
                      }}
                      className="rounded-md bg-red-600 px-3 py-1 text-sm font-medium text-white hover:bg-red-700"
                    >
                      Kill All
                    </button>
                  </div>
                  <div className="mb-4">
                    <div className="text-sm font-semibold text-red-900 dark:text-red-200 mb-2">Queries:</div>
                    {deadlock.deadlock_queries.map((query, qIdx) => (
                      <div key={qIdx} className="text-xs font-mono text-gray-600 dark:text-neutral-400 mb-2 bg-white dark:bg-neutral-900 p-2 rounded">
                        PID {deadlock.deadlock_pids[qIdx]}: {query.substring(0, 200)}...
                      </div>
                    ))}
                  </div>
                  <div className="text-sm text-red-700 dark:text-red-300 bg-red-100 dark:bg-red-900/40 p-3 rounded">
                    <strong>Recommendation:</strong> {deadlock.resolution_recommendation}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="rounded-xl border border-gray-200 bg-white p-8 text-center dark:border-neutral-800 dark:bg-neutral-900">
              <CheckCircle2 className="h-12 w-12 text-green-500 mx-auto mb-4" />
              <div className="text-lg font-semibold text-gray-900 dark:text-white mb-2">No Deadlocks Detected</div>
              <div className="text-sm text-gray-600 dark:text-neutral-400">No circular blocking detected</div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

