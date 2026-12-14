"use client";
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Database, RefreshCw, Loader2, AlertCircle, Network, Users, Server, X, Trash2, Clock } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';
import { PgBouncerManagementPanel } from './PgBouncerManagementPanel';

interface ConnectionManagementPanelProps {
  clusterId: string;
  cluster?: any;
}

export function ConnectionManagementPanel({ clusterId, cluster }: ConnectionManagementPanelProps) {
  const [activeSubTab, setActiveSubTab] = useState<'pgbouncer' | 'direct'>('pgbouncer');
  const queryClient = useQueryClient();

  // Check if PgBouncer is available
  const { data: pgbouncerConfig, isLoading: checkingPgBouncer, refetch: refetchPgBouncerCheck } = useQuery({
    queryKey: ['pgbouncer-check', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/pooler/config`);
      if (!response.ok) {
        return null; // PgBouncer not available
      }
      return response.json();
    },
    retry: false,
    refetchOnWindowFocus: true,
  });

  // PgBouncer is available if:
  // 1. configured field is true, OR
  // 2. config field is not null and not empty object (for backward compatibility)
  const hasPgBouncer = pgbouncerConfig && (
    pgbouncerConfig.configured === true || 
    (pgbouncerConfig.config !== null && 
     pgbouncerConfig.config !== undefined && 
     (typeof pgbouncerConfig.config === 'object' ? Object.keys(pgbouncerConfig.config).length > 0 : true))
  );
  
  // Debug logging
  if (pgbouncerConfig) {
    console.log('[PgBouncer Check]', {
      configured: pgbouncerConfig.configured,
      config: pgbouncerConfig.config,
      hasPgBouncer,
      message: pgbouncerConfig.message
    });
  }

  // Kill connection mutation
  const killConnectionMutation = useMutation({
    mutationFn: async ({ pid, force = false }: { pid: number; force?: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/connections/${pid}/kill`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force, safety_check: true }),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => ({ error: 'Failed to kill connection' }));
        throw new Error(error.error || error.detail || 'Failed to kill connection');
      }
      return response.json();
    },
    onSuccess: () => {
      toast.success('Connection terminated successfully');
      queryClient.invalidateQueries({ queryKey: ['direct-connections', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['long-running-connections', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to kill connection');
    },
  });

  const handleKillConnection = (pid: number, username?: string) => {
    const confirmed = window.confirm(
      `Are you sure you want to terminate connection ${pid}${username ? ` (user: ${username})` : ''}?`
    );
    if (confirmed) {
      killConnectionMutation.mutate({ pid });
    }
  };

  // Get direct connection stats
  const { data: directConnections, isLoading: loadingDirect, refetch: refetchDirect } = useQuery({
    queryKey: ['direct-connections', clusterId],
    queryFn: async () => {
      // Get connection stats from dedicated endpoint
      const statsResponse = await fetch(`/api/clusters/${clusterId}/connections/stats`);
      if (!statsResponse.ok) {
        throw new Error('Failed to fetch connection stats');
      }
      const statsData = await statsResponse.json();
      
      // Get active connections list
      const connectionsResponse = await fetch(`/api/clusters/${clusterId}/connections?limit=100`);
      const connectionsData = connectionsResponse.ok ? await connectionsResponse.json() : { connections: [] };
      
      return {
        total: statsData.total_connections || 0,
        total_connections: statsData.total_connections || 0,
        active: statsData.active_connections || 0,
        active_connections: statsData.active_connections || 0,
        idle: statsData.idle_connections || 0,
        idle_connections: statsData.idle_connections || 0,
        idle_in_transaction: statsData.idle_in_transaction_connections || 0,
        idle_in_transaction_connections: statsData.idle_in_transaction_connections || 0,
        max_connections: statsData.max_connections,
        utilization_percentage: statsData.utilization_percentage || 0,
        connections: (connectionsData.connections || []).slice(0, 50),
        by_database: statsData.database_statistics || [],
        by_user: statsData.user_statistics || [],
      };
    },
    enabled: activeSubTab === 'direct',
    refetchInterval: 10000, // Refresh every 10 seconds
  });

  // Get long-running connections
  const [longRunningMinDuration, setLongRunningMinDuration] = useState(60.0);
  const { data: longRunningConnections, isLoading: loadingLongRunning, refetch: refetchLongRunning } = useQuery({
    queryKey: ['long-running-connections', clusterId, longRunningMinDuration],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/connections/long-running?min_duration_seconds=${longRunningMinDuration}&limit=50`);
      if (!response.ok) {
        throw new Error('Failed to fetch long-running connections');
      }
      return response.json();
    },
    enabled: activeSubTab === 'direct',
    refetchInterval: 15000, // Refresh every 15 seconds
  });

  // Get HAProxy info from cluster
  const haproxyEndpoint = cluster?.endpoints?.load_balancer || 
                          cluster?.endpoints?.internal_lb || 
                          cluster?.endpoints?.external_lb;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Connection Management</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Monitor and manage database connections via PgBouncer or direct connections
          </p>
        </div>
      </div>

      {/* Sub-tabs */}
      <div className="flex gap-2 border-b border-gray-200 dark:border-neutral-700">
        <button
          onClick={() => setActiveSubTab('pgbouncer')}
          className={`flex items-center gap-2 border-b-2 px-4 py-2 text-sm font-medium transition ${
            activeSubTab === 'pgbouncer'
              ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
              : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
          }`}
        >
          <Network className="h-4 w-4" />
          PgBouncer
          {!hasPgBouncer && !checkingPgBouncer && (
            <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs text-gray-600 dark:bg-neutral-700 dark:text-neutral-400">
              Not configured
            </span>
          )}
        </button>
            <button
          onClick={() => setActiveSubTab('direct')}
          className={`flex items-center gap-2 border-b-2 px-4 py-2 text-sm font-medium transition ${
            activeSubTab === 'direct'
              ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
              : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
          }`}
        >
          <Database className="h-4 w-4" />
          Direct / HAProxy
          {haproxyEndpoint && (
            <span className="rounded-full bg-green-100 px-2 py-0.5 text-xs text-green-600 dark:bg-green-900/30 dark:text-green-400">
              HAProxy
            </span>
          )}
            </button>
          </div>

      {/* PgBouncer Tab */}
      {activeSubTab === 'pgbouncer' && (
        <div>
          {checkingPgBouncer ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : hasPgBouncer ? (
            <PgBouncerManagementPanel clusterId={clusterId} />
          ) : (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-6 dark:border-amber-900 dark:bg-amber-950/20">
              <div className="flex items-center gap-3">
                <AlertCircle className="h-5 w-5 text-amber-600 dark:text-amber-400" />
                <div className="flex-1">
                  <h3 className="text-sm font-semibold text-amber-800 dark:text-amber-300">
                    PgBouncer Not Configured
                  </h3>
                  <p className="mt-1 text-sm text-amber-700 dark:text-amber-400">
                    PgBouncer connection pooling is not configured for this cluster. 
                    You can configure it during cluster setup or add it later via cluster management.
                  </p>
                  <p className="mt-2 text-xs text-amber-600 dark:text-amber-500">
                    Use the "Direct / HAProxy" tab to monitor direct database connections.
                  </p>
              </div>
                <button
                  onClick={() => refetchPgBouncerCheck()}
                  className="flex items-center gap-2 rounded-md bg-amber-100 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:hover:bg-amber-900/50"
                  title="Refresh PgBouncer status"
                >
                  <RefreshCw className="h-4 w-4" />
                  Refresh
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Direct / HAProxy Tab */}
      {activeSubTab === 'direct' && (
        <div className="space-y-4">
          {haproxyEndpoint && (
            <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
            <div className="flex items-center gap-2">
                <Server className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                <div>
                  <p className="text-sm font-medium text-blue-800 dark:text-blue-300">
                    HAProxy Load Balancer Active
                  </p>
                  <p className="mt-1 text-xs text-blue-700 dark:text-blue-400">
                    Endpoint: <code className="rounded bg-blue-100 px-1 py-0.5 dark:bg-blue-900/30">{haproxyEndpoint}</code>
                  </p>
            </div>
          </div>
            </div>
          )}

          {loadingDirect ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : directConnections ? (
            <>
              {/* Summary Cards */}
              <div className="grid gap-4 sm:grid-cols-4">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-2">
                    <Users className="h-5 w-5 text-blue-500" />
            <div className="flex-1">
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Total Connections</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {directConnections.total || directConnections.total_connections || 0}
                      </p>
                      {directConnections.max_connections && (
                        <>
                          <p className="text-xs text-gray-500 dark:text-neutral-400">
                            of {directConnections.max_connections} max
                          </p>
                          {directConnections.utilization_percentage !== undefined && (
                            <div className="mt-2">
                              <div className="flex items-center justify-between text-xs mb-1">
                                <span className="text-gray-600 dark:text-gray-400">Utilization</span>
                                <span className={clsx(
                                  'font-medium',
                                  directConnections.utilization_percentage > 90
                                    ? 'text-red-600 dark:text-red-400'
                                    : directConnections.utilization_percentage > 70
                                      ? 'text-orange-600 dark:text-orange-400'
                                      : 'text-green-600 dark:text-green-400'
                                )}>
                                  {directConnections.utilization_percentage.toFixed(1)}%
                                </span>
                              </div>
                              <div className="w-full bg-gray-200 rounded-full h-1.5 dark:bg-neutral-700">
                                <div
                                  className={clsx(
                                    'h-1.5 rounded-full',
                                    directConnections.utilization_percentage > 90
                                      ? 'bg-red-500'
                                      : directConnections.utilization_percentage > 70
                                        ? 'bg-orange-500'
                                        : 'bg-green-500'
                                  )}
                                  style={{ width: `${Math.min(100, directConnections.utilization_percentage)}%` }}
                                />
                              </div>
                            </div>
                          )}
                        </>
                      )}
            </div>
          </div>
        </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-2">
                    <Database className="h-5 w-5 text-green-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Active Queries</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {directConnections.active || directConnections.active_connections || 0}
                      </p>
                            </div>
                          </div>
                        </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-2">
                    <Users className="h-5 w-5 text-gray-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Idle</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {directConnections.idle || directConnections.idle_connections || 0}
                      </p>
                    </div>
                      </div>
                      </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-2">
                    <AlertCircle className="h-5 w-5 text-yellow-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Idle in Transaction</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {directConnections.idle_in_transaction || directConnections.idle_in_transaction_connections || 0}
                      </p>
                    </div>
                  </div>
                </div>
              </div>

              {/* Long-Running Connections Section */}
              {longRunningConnections && longRunningConnections.total_long_running > 0 && (
                <div className="rounded-lg border border-orange-200 bg-orange-50 dark:border-orange-800 dark:bg-orange-950/20">
                  <div className="border-b border-orange-200 px-4 py-3 dark:border-orange-800">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <AlertCircle className="h-5 w-5 text-orange-600 dark:text-orange-400" />
                        <h4 className="text-sm font-semibold text-orange-900 dark:text-orange-300">
                          Long-Running Connections
                        </h4>
                        <span className="rounded-full bg-orange-200 px-2 py-0.5 text-xs font-medium text-orange-800 dark:bg-orange-900/30 dark:text-orange-300">
                          {longRunningConnections.total_long_running}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <label className="text-xs text-orange-700 dark:text-orange-400">
                          Min duration:
                        </label>
                        <input
                          type="number"
                          value={longRunningMinDuration}
                          onChange={(e) => setLongRunningMinDuration(parseFloat(e.target.value) || 60)}
                          min="1"
                          step="1"
                          className="w-20 rounded border border-orange-300 bg-white px-2 py-1 text-xs dark:border-orange-700 dark:bg-neutral-800 dark:text-white"
                        />
                        <span className="text-xs text-orange-700 dark:text-orange-400">seconds</span>
                        <button
                          onClick={() => refetchLongRunning()}
                          className="inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-orange-700 hover:bg-orange-100 dark:text-orange-300 dark:hover:bg-orange-900/30"
                        >
                          <RefreshCw className="h-3 w-3" />
                          Refresh
                        </button>
                      </div>
                    </div>
                    {longRunningConnections.average_duration_seconds && (
                      <p className="mt-1 text-xs text-orange-600 dark:text-orange-400">
                        Average duration: {longRunningConnections.average_duration_seconds.toFixed(2)}s
                      </p>
                    )}
                  </div>
                  <div className="overflow-x-auto">
                    <table className="min-w-full divide-y divide-orange-200 dark:divide-orange-800">
                      <thead className="bg-orange-100 dark:bg-orange-900/30">
                        <tr>
                          <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-orange-800 dark:text-orange-300">
                            PID
                          </th>
                          <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-orange-800 dark:text-orange-300">
                            User
                          </th>
                          <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-orange-800 dark:text-orange-300">
                            Database
                          </th>
                          <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-orange-800 dark:text-orange-300">
                            State
                          </th>
                          <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-orange-800 dark:text-orange-300">
                            Duration
                          </th>
                          <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-orange-800 dark:text-orange-300">
                            Query
                          </th>
                          <th className="px-4 py-2 text-right text-xs font-medium uppercase tracking-wide text-orange-800 dark:text-orange-300">
                            Actions
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-orange-200 bg-white dark:divide-orange-800 dark:bg-neutral-900">
                        {longRunningConnections.connections.slice(0, 20).map((conn: any) => {
                          const duration = conn.query_duration_seconds || conn.transaction_duration_seconds || 0;
                          return (
                            <tr key={conn.pid} className="hover:bg-orange-50 dark:hover:bg-orange-950/10">
                              <td className="whitespace-nowrap px-4 py-2 text-sm font-medium text-gray-900 dark:text-white">
                                {conn.pid}
                              </td>
                              <td className="whitespace-nowrap px-4 py-2 text-sm text-gray-600 dark:text-neutral-300">
                                {conn.username || '-'}
                              </td>
                              <td className="whitespace-nowrap px-4 py-2 text-sm text-gray-600 dark:text-neutral-300">
                                {conn.database || '-'}
                              </td>
                              <td className="whitespace-nowrap px-4 py-2 text-sm">
                                <span className={clsx(
                                  'rounded-full px-2 py-1 text-xs',
                                  conn.state === 'active'
                                    ? 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400'
                                    : conn.state === 'idle in transaction'
                                      ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400'
                                      : 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400'
                                )}>
                                  {conn.state || 'unknown'}
                                </span>
                              </td>
                              <td className="whitespace-nowrap px-4 py-2 text-sm font-medium text-red-600 dark:text-red-400">
                                {duration >= 3600
                                  ? `${(duration / 3600).toFixed(1)}h`
                                  : duration >= 60
                                    ? `${(duration / 60).toFixed(1)}m`
                                    : `${duration.toFixed(1)}s`}
                              </td>
                              <td className="px-4 py-2 text-sm text-gray-600 dark:text-neutral-300">
                                <code className="max-w-xs truncate block text-xs">
                                  {conn.query ? (conn.query.length > 50 ? `${conn.query.substring(0, 50)}...` : conn.query) : '-'}
                                </code>
                              </td>
                              <td className="px-4 py-2 text-right">
                                <button
                                  onClick={() => handleKillConnection(conn.pid, conn.username)}
                                  disabled={killConnectionMutation.isPending}
                                  className="inline-flex items-center gap-1 rounded-md bg-red-50 px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-50 dark:bg-red-900/20 dark:text-red-400 dark:hover:bg-red-900/30"
                                  title={`Terminate long-running connection ${conn.pid}`}
                                >
                                  {killConnectionMutation.isPending ? (
                                    <Loader2 className="h-3 w-3 animate-spin" />
                                  ) : (
                                    <X className="h-3 w-3" />
                                  )}
                                  Kill
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Statistics Sections */}
              <div className="grid gap-4 md:grid-cols-2">
                {/* Database Statistics */}
                {directConnections.by_database && directConnections.by_database.length > 0 && (
                  <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
                    <div className="border-b border-gray-200 px-4 py-3 dark:border-neutral-700">
                      <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Connections by Database</h4>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                        <thead className="bg-gray-50 dark:bg-neutral-800">
                          <tr>
                            <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Database
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Total
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Active
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Idle
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Idle in TX
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                          {directConnections.by_database.map((db: any, idx: number) => (
                            <tr key={idx} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                              <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                                {db.database || '-'}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {db.total_connections || 0}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {db.active_connections || 0}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {db.idle_connections || 0}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {db.idle_in_transaction || 0}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {/* User Statistics */}
                {directConnections.by_user && directConnections.by_user.length > 0 && (
                  <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
                    <div className="border-b border-gray-200 px-4 py-3 dark:border-neutral-700">
                      <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Connections by User</h4>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                        <thead className="bg-gray-50 dark:bg-neutral-800">
                          <tr>
                            <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              User
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Total
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Active
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Idle
                            </th>
                            <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                              Idle in TX
                            </th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                          {directConnections.by_user.map((user: any, idx: number) => (
                            <tr key={idx} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                              <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                                {user.username || '-'}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {user.total_connections || 0}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {user.active_connections || 0}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {user.idle_connections || 0}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                                {user.idle_in_transaction || 0}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}
              </div>

              {/* Connections Table */}
              {directConnections.connections && directConnections.connections.length > 0 ? (
                <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-neutral-700">
                  <div className="flex items-center justify-between border-b border-gray-200 bg-gray-50 px-4 py-3 dark:border-neutral-700 dark:bg-neutral-800">
                    <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Active Connections</h4>
                    <button
                      onClick={() => refetchDirect()}
                      className="inline-flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Refresh
                    </button>
            </div>
                  <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                      <thead className="bg-gray-50 dark:bg-neutral-800">
                        <tr>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            PID
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            User
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Database
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            State
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Duration
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Application
                          </th>
                          <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Actions
                          </th>
                </tr>
              </thead>
                      <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                        {directConnections.connections.map((conn: any) => (
                          <tr key={conn.pid} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                            <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                      {conn.pid}
                    </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              {conn.username || '-'}
                    </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              {conn.database || '-'}
                    </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              <span className={`rounded-full px-2 py-1 text-xs ${
                                conn.state === 'active' 
                                  ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400'
                                  : conn.state === 'idle in transaction'
                                  ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400'
                                  : 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400'
                              }`}>
                                {conn.state || 'unknown'}
                      </span>
                    </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              {conn.query_duration_seconds 
                                ? `${conn.query_duration_seconds.toFixed(2)}s`
                                : '-'}
                    </td>
                            <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              {conn.application_name || '-'}
                            </td>
                            <td className="px-4 py-3 text-right">
                              <button
                                onClick={() => handleKillConnection(conn.pid, conn.username)}
                                disabled={killConnectionMutation.isPending}
                                className="inline-flex items-center gap-1 rounded-md bg-red-50 px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-50 dark:bg-red-900/20 dark:text-red-400 dark:hover:bg-red-900/30"
                                title={`Terminate connection ${conn.pid}`}
                              >
                                {killConnectionMutation.isPending ? (
                                  <Loader2 className="h-3 w-3 animate-spin" />
                                ) : (
                                  <X className="h-3 w-3" />
                                )}
                                Kill
                              </button>
                            </td>
                  </tr>
                ))}
              </tbody>
            </table>
        </div>
      </div>
              ) : (
                <div className="rounded-lg border border-dashed border-gray-300 p-8 text-center dark:border-neutral-700">
                  <Database className="mx-auto h-12 w-12 text-gray-400" />
                  <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
                    No active connections found
                  </p>
              </div>
              )}
                    </>
                  ) : (
            <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
              <div className="flex items-center gap-2">
                <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
                <div>
                  <p className="text-sm font-medium text-red-800 dark:text-red-300">
                    Failed to load connection statistics
                  </p>
                  <p className="mt-1 text-xs text-red-600 dark:text-red-400">
                    Unable to retrieve connection information from the database.
                  </p>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
