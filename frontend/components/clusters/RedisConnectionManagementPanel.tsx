'use client';

import { useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Users,
  Trash2,
  RefreshCw,
  Clock,
  Settings,
  AlertTriangle,
  XCircle,
  CheckCircle2,
  Activity,
  Database,
} from 'lucide-react';

interface Connection {
  id?: string;
  addr?: string;
  fd?: string;
  age?: string;
  idle?: string;
  flags?: string;
  db?: string;
  sub?: string;
  psub?: string;
  multi?: string;
  qbuf?: string;
  qbuf_free?: string;
  obl?: string;
  oll?: string;
  omem?: string;
  events?: string;
  cmd?: string;
  name?: string;
  [key: string]: any;
}

interface ConnectionListResponse {
  connections: Connection[];
  count: number;
}

interface ConnectionStats {
  connected_clients?: string;
  client_recent_max_input_buffer?: string;
  client_recent_max_output_buffer?: string;
  blocked_clients?: string;
  [key: string]: any;
}

interface ConnectionStatsResponse {
  stats: ConnectionStats;
}

interface ConnectionPoolInfo {
  total_connections: number;
  connected_clients: number;
  blocked_clients: number;
  client_recent_max_input_buffer?: string;
  client_recent_max_output_buffer?: string;
}

interface PoolInfoResponse {
  pool_info: ConnectionPoolInfo;
  connections: Connection[];
}

export function RedisConnectionManagementPanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'connections' | 'stats' | 'timeout' | 'client-name' | 'pool'>('connections');
  const [selectedConnection, setSelectedConnection] = useState<Connection | null>(null);
  const [timeoutValue, setTimeoutValue] = useState<number>(0);
  const [clientName, setClientName] = useState<string>('');

  // Fetch connections list
  const { data: connectionsData, isLoading: connectionsLoading, refetch: refetchConnections } = useQuery<ConnectionListResponse>({
    queryKey: ['redis-connections', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/list`);
      if (!response.ok) throw new Error('Failed to fetch connections');
      return response.json();
    },
    refetchInterval: 5000, // Poll every 5 seconds
  });

  // Fetch connection stats
  const { data: statsData } = useQuery<ConnectionStatsResponse>({
    queryKey: ['redis-connection-stats', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/stats`);
      if (!response.ok) throw new Error('Failed to fetch connection stats');
      return response.json();
    },
    refetchInterval: 10000, // Poll every 10 seconds
  });

  // Fetch timeout
  const { data: timeoutData, refetch: refetchTimeout } = useQuery({
    queryKey: ['redis-connection-timeout', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/timeout`);
      if (!response.ok) throw new Error('Failed to fetch timeout');
      return response.json();
    },
  });

  useEffect(() => {
    if (timeoutData) {
      setTimeoutValue(timeoutData.timeout || 0);
    }
  }, [timeoutData]);

  // Fetch client name
  const { data: clientNameData, refetch: refetchClientName } = useQuery({
    queryKey: ['redis-client-name', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/client-name`);
      if (!response.ok) throw new Error('Failed to fetch client name');
      return response.json();
    },
  });

  useEffect(() => {
    if (clientNameData) {
      setClientName(clientNameData.client_name || '');
    }
  }, [clientNameData]);

  // Fetch pool info
  const { data: poolData } = useQuery<PoolInfoResponse>({
    queryKey: ['redis-connection-pool', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/pool`);
      if (!response.ok) throw new Error('Failed to fetch pool info');
      return response.json();
    },
    refetchInterval: 10000,
  });

  // Kill connection mutation
  const killConnectionMutation = useMutation({
    mutationFn: async (data: { client_id?: string; ip_port?: string; client_type?: string; skip_me?: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/kill`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to kill connection');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-connections', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['redis-connection-stats', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['redis-connection-pool', clusterId] });
      setSelectedConnection(null);
    },
  });

  // Set timeout mutation
  const setTimeoutMutation = useMutation({
    mutationFn: async (timeout: number) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/timeout`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ timeout, rewrite: false }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to set timeout');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-connection-timeout', clusterId] });
    },
  });

  // Set client name mutation
  const setClientNameMutation = useMutation({
    mutationFn: async (name: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/connections/client-name`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to set client name');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-client-name', clusterId] });
      refetchClientName();
    },
  });

  const formatDuration = (seconds: string) => {
    const sec = parseInt(seconds || '0');
    if (sec < 60) return `${sec}s`;
    if (sec < 3600) return `${Math.floor(sec / 60)}m ${sec % 60}s`;
    return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m`;
  };

  const formatBytes = (bytes: string) => {
    const b = parseInt(bytes || '0');
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(2)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  };

  const tabs = [
    { id: 'connections', label: 'Connections', icon: Users },
    { id: 'stats', label: 'Statistics', icon: Activity },
    { id: 'timeout', label: 'Timeout', icon: Clock },
    { id: 'client-name', label: 'Client Name', icon: Settings },
    { id: 'pool', label: 'Pool Monitor', icon: Database },
  ];

  return (
    <div className="space-y-6">
      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-800">
        <nav className="-mb-px flex space-x-8">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as any)}
                className={`
                  flex items-center gap-2 py-4 px-1 border-b-2 font-medium text-sm
                  ${
                    activeTab === tab.id
                      ? 'border-blue-600 text-blue-600 dark:border-blue-400 dark:text-blue-400'
                      : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-neutral-400 dark:hover:text-neutral-300'
                  }
                `}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Connections Tab */}
      {activeTab === 'connections' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-lg font-semibold">Active Connections ({connectionsData?.count || 0})</h3>
            <button
              onClick={() => refetchConnections()}
              className="flex items-center gap-2 px-3 py-1.5 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-neutral-200 dark:border-neutral-700 dark:hover:bg-neutral-700"
            >
              <RefreshCw className="h-4 w-4" />
              Refresh
            </button>
          </div>

          {connectionsLoading ? (
            <div className="flex items-center justify-center p-12">
              <RefreshCw className="h-8 w-8 animate-spin text-blue-600" />
            </div>
          ) : connectionsData?.connections.length === 0 ? (
            <div className="text-center py-12 text-gray-500 dark:text-neutral-400">
              No active connections
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
                <thead className="bg-gray-50 dark:bg-neutral-900">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      ID
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Address
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Age
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Idle
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Database
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Command
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Name
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="bg-white dark:bg-neutral-800 divide-y divide-gray-200 dark:divide-neutral-700">
                  {connectionsData?.connections.map((conn, idx) => (
                    <tr key={conn.id || idx}>
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-mono">
                        {conn.id || '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm">
                        {conn.addr || '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                        {formatDuration(conn.age || '0')}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                        {formatDuration(conn.idle || '0')}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                        {conn.db || '0'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                        {conn.cmd || '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                        {conn.name || '-'}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                        <button
                          onClick={() => {
                            if (conn.id) {
                              killConnectionMutation.mutate({ client_id: conn.id });
                            } else if (conn.addr) {
                              killConnectionMutation.mutate({ ip_port: conn.addr });
                            }
                          }}
                          className="text-red-600 hover:text-red-900 dark:text-red-400 dark:hover:text-red-300"
                          disabled={killConnectionMutation.isPending}
                          title="Kill connection"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {killConnectionMutation.isError && (
            <div className="p-3 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-900">
              <p className="text-sm text-red-800 dark:text-red-300">
                {killConnectionMutation.error?.message || 'Failed to kill connection'}
              </p>
            </div>
          )}
        </div>
      )}

      {/* Statistics Tab */}
      {activeTab === 'stats' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Connection Statistics</h3>
          
          {statsData?.stats ? (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                <div className="text-sm text-gray-500 dark:text-neutral-400">Connected Clients</div>
                <div className="text-2xl font-semibold mt-1">{statsData.stats.connected_clients || '0'}</div>
              </div>
              <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                <div className="text-sm text-gray-500 dark:text-neutral-400">Blocked Clients</div>
                <div className="text-2xl font-semibold mt-1">{statsData.stats.blocked_clients || '0'}</div>
              </div>
              <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                <div className="text-sm text-gray-500 dark:text-neutral-400">Max Input Buffer</div>
                <div className="text-lg font-semibold mt-1">
                  {formatBytes(statsData.stats.client_recent_max_input_buffer || '0')}
                </div>
              </div>
              <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                <div className="text-sm text-gray-500 dark:text-neutral-400">Max Output Buffer</div>
                <div className="text-lg font-semibold mt-1">
                  {formatBytes(statsData.stats.client_recent_max_output_buffer || '0')}
                </div>
              </div>
            </div>
          ) : (
            <div className="text-center py-8 text-gray-500 dark:text-neutral-400">
              Loading statistics...
            </div>
          )}
        </div>
      )}

      {/* Timeout Tab */}
      {activeTab === 'timeout' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Connection Timeout Management</h3>
          
          <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Timeout (seconds)
                </label>
                <input
                  type="number"
                  value={timeoutValue}
                  onChange={(e) => setTimeoutValue(parseInt(e.target.value) || 0)}
                  min="0"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-neutral-200"
                  placeholder="0 (disabled)"
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                  Set to 0 to disable timeout. Connection will be closed after this many seconds of inactivity.
                </p>
              </div>

              <button
                onClick={() => setTimeoutMutation.mutate(timeoutValue)}
                disabled={setTimeoutMutation.isPending}
                className="w-full px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
              >
                {setTimeoutMutation.isPending ? (
                  <>
                    <RefreshCw className="h-4 w-4 animate-spin" />
                    Setting Timeout...
                  </>
                ) : (
                  <>
                    <Clock className="h-4 w-4" />
                    Set Timeout
                  </>
                )}
              </button>

              {setTimeoutMutation.isError && (
                <div className="p-3 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-900">
                  <p className="text-sm text-red-800 dark:text-red-300">
                    {setTimeoutMutation.error?.message || 'Failed to set timeout'}
                  </p>
                </div>
              )}

              {setTimeoutMutation.isSuccess && (
                <div className="p-3 bg-green-50 border border-green-200 rounded-lg dark:bg-green-900/20 dark:border-green-900">
                  <p className="text-sm text-green-800 dark:text-green-300">
                    Timeout updated successfully!
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Client Name Tab */}
      {activeTab === 'client-name' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Client Name Management</h3>
          
          <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Current Client Name
                </label>
                <input
                  type="text"
                  value={clientName}
                  readOnly
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg bg-gray-50 dark:bg-neutral-900 dark:border-neutral-600 dark:text-neutral-200"
                  placeholder="No name set"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Set New Client Name
                </label>
                <input
                  type="text"
                  value={clientName}
                  onChange={(e) => setClientName(e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-neutral-200"
                  placeholder="Enter client name"
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                  Set a name for the current client connection for easier identification.
                </p>
              </div>

              <button
                onClick={() => setClientNameMutation.mutate(clientName)}
                disabled={setClientNameMutation.isPending}
                className="w-full px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
              >
                {setClientNameMutation.isPending ? (
                  <>
                    <RefreshCw className="h-4 w-4 animate-spin" />
                    Setting Name...
                  </>
                ) : (
                  <>
                    <Settings className="h-4 w-4" />
                    Set Client Name
                  </>
                )}
              </button>

              {setClientNameMutation.isError && (
                <div className="p-3 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-900">
                  <p className="text-sm text-red-800 dark:text-red-300">
                    {setClientNameMutation.error?.message || 'Failed to set client name'}
                  </p>
                </div>
              )}

              {setClientNameMutation.isSuccess && (
                <div className="p-3 bg-green-50 border border-green-200 rounded-lg dark:bg-green-900/20 dark:border-green-900">
                  <p className="text-sm text-green-800 dark:text-green-300">
                    Client name updated successfully!
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Pool Monitor Tab */}
      {activeTab === 'pool' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Connection Pool Monitoring</h3>
          
          {poolData?.pool_info ? (
            <div className="space-y-4">
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                  <div className="text-sm text-gray-500 dark:text-neutral-400">Total Connections</div>
                  <div className="text-2xl font-semibold mt-1">{poolData.pool_info.total_connections}</div>
                </div>
                <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                  <div className="text-sm text-gray-500 dark:text-neutral-400">Connected Clients</div>
                  <div className="text-2xl font-semibold mt-1">{poolData.pool_info.connected_clients}</div>
                </div>
                <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                  <div className="text-sm text-gray-500 dark:text-neutral-400">Blocked Clients</div>
                  <div className="text-2xl font-semibold mt-1">{poolData.pool_info.blocked_clients}</div>
                </div>
                <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                  <div className="text-sm text-gray-500 dark:text-neutral-400">Active Connections</div>
                  <div className="text-2xl font-semibold mt-1">
                    {poolData.pool_info.connected_clients - poolData.pool_info.blocked_clients}
                  </div>
                </div>
              </div>

              {poolData.connections && poolData.connections.length > 0 && (
                <div>
                  <h4 className="text-md font-semibold mb-3">Sample Connections (first 10)</h4>
                  <div className="overflow-x-auto">
                    <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
                      <thead className="bg-gray-50 dark:bg-neutral-900">
                        <tr>
                          <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                            ID
                          </th>
                          <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                            Address
                          </th>
                          <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                            Database
                          </th>
                          <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                            Command
                          </th>
                        </tr>
                      </thead>
                      <tbody className="bg-white dark:bg-neutral-800 divide-y divide-gray-200 dark:divide-neutral-700">
                        {poolData.connections.map((conn, idx) => (
                          <tr key={conn.id || idx}>
                            <td className="px-6 py-4 whitespace-nowrap text-sm font-mono">
                              {conn.id || '-'}
                            </td>
                            <td className="px-6 py-4 whitespace-nowrap text-sm">
                              {conn.addr || '-'}
                            </td>
                            <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                              {conn.db || '0'}
                            </td>
                            <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                              {conn.cmd || '-'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="text-center py-8 text-gray-500 dark:text-neutral-400">
              Loading pool information...
            </div>
          )}
        </div>
      )}
    </div>
  );
}








