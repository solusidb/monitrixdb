'use client';

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Database,
  RefreshCw,
  Plus,
  Minus,
  CheckCircle,
  XCircle,
  AlertTriangle,
  Server,
  GitBranch,
  Table,
  Settings,
  Zap,
  Activity,
  ChevronDown,
  ChevronRight,
  AlertOctagon,
  Clock,
  TrendingUp,
  ArrowRight,
  RotateCcw,
  Shield,
  Hash,
  Layers,
  Copy,
  Key,
  FileCode,
  GitCompare,
  PlayCircle,
} from 'lucide-react';

interface SpockManagementPanelProps {
  clusterId: string;
}

interface SpockNode {
  node_id: number;
  node_name: string;
  location: string;
  country: string;
}

interface SpockSubscription {
  sub_id: number;
  sub_name: string;
  sub_enabled: boolean;
  sub_slot_name: string;
  sub_replication_sets: string[];
}

interface ReplicationSet {
  set_id: number;
  set_nodeid: number;
  set_name: string;
  replicate_insert: boolean;
  replicate_update: boolean;
  replicate_delete: boolean;
  replicate_truncate: boolean;
}

interface TableInfo {
  schema_name: string;
  table_name: string;
  size: string;
  in_replication_sets: string;
}

interface NodeHealth {
  node_ip: string;
  role: string;
  status: 'healthy' | 'warning' | 'error';
  spock_version: string | null;
  active_subscriptions: number;
  problem_subscriptions: number;
  is_read_only: boolean;
  error: string | null;
}

interface Conflict {
  conflict_id: string;
  conflict_type: string;
  conflict_resolution: string;
  schema_name: string;
  table_name: string;
  local_tuple: any;
  remote_tuple: any;
  conflict_time: string;
  sub_name: string;
  source_node: string;
}

interface LagInfo {
  source_node: string;
  target_node: string;
  application_name: string;
  state: string;
  lag_bytes: number;
  lag_readable: string;
  sent_lsn: string;
  replay_lsn: string;
}

interface TableSyncInfo {
  schema_name: string;
  table_name: string;
  full_name: string;
  node_counts: Record<string, { count: number; last_xid?: number; error?: string }>;
  is_synced: boolean;
  max_diff: number;
  max_count: number;
  min_count: number;
}

const api = {
  get: async (url: string) => {
    const response = await fetch(url);
    if (!response.ok) {
      const error = await response.json().catch(() => ({ error: 'Request failed' }));
      throw new Error(error.error || error.detail || 'Request failed');
    }
    return response.json();
  },
  post: async (url: string, body: any) => {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({ error: 'Request failed' }));
      throw new Error(error.error || error.detail || 'Request failed');
    }
    return response.json();
  },
};

export function SpockManagementPanel({ clusterId }: SpockManagementPanelProps) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'overview' | 'conflicts' | 'lag' | 'sync' | 'tables' | 'sequences' | 'schema' | 'replication-sets' | 'ddl'>('overview');
  const [selectedDatabase, setSelectedDatabase] = useState('postgres');
  const [expandedNodes, setExpandedNodes] = useState<Set<string>>(new Set());
  const [showAddTableModal, setShowAddTableModal] = useState(false);
  const [selectedTable, setSelectedTable] = useState<TableInfo | null>(null);
  const [newRepSetName, setNewRepSetName] = useState('');
  const [selectedSchema, setSelectedSchema] = useState('public');
  const [newSeqName, setNewSeqName] = useState('');
  const [selectedSequence, setSelectedSequence] = useState<string | null>(null);

  // Fetch list of databases for replication management
  const { data: databasesData } = useQuery({
    queryKey: ['spock-databases', clusterId],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/databases`),
  });
  const databases: string[] = databasesData?.databases?.length ? databasesData.databases : ['postgres'];

  // Fetch Spock status
  const { data: spockStatus, isLoading: statusLoading, error: statusError, refetch: refetchStatus } = useQuery({
    queryKey: ['spock-status', clusterId],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/status`),
    refetchInterval: 30000,
  });

  // Fetch health
  const { data: healthData, isLoading: healthLoading, refetch: refetchHealth } = useQuery({
    queryKey: ['spock-health', clusterId],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/health`),
    refetchInterval: 30000,
  });

  // Fetch conflicts
  const { data: conflictsData, isLoading: conflictsLoading, refetch: refetchConflicts } = useQuery({
    queryKey: ['spock-conflicts', clusterId],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/conflicts`),
    enabled: activeTab === 'conflicts',
    refetchInterval: 15000,
  });

  // Fetch replication lag
  const { data: lagData, isLoading: lagLoading, refetch: refetchLag } = useQuery({
    queryKey: ['spock-lag', clusterId],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/lag`),
    enabled: activeTab === 'lag',
    refetchInterval: 10000,
  });

  // Fetch table sync status
  const { data: syncData, isLoading: syncLoading, refetch: refetchSync } = useQuery({
    queryKey: ['spock-sync', clusterId, selectedDatabase, selectedSchema],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/table-sync?database=${selectedDatabase}&schema_name=${selectedSchema}`),
    enabled: activeTab === 'sync',
    refetchInterval: 30000,
  });

  // Fetch available tables
  const { data: tablesData, isLoading: tablesLoading, refetch: refetchTables } = useQuery({
    queryKey: ['spock-tables', clusterId, selectedDatabase],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/tables?database=${selectedDatabase}`),
    enabled: activeTab === 'tables',
  });

  // Fetch detailed tables
  const { data: detailedTablesData, isLoading: detailedTablesLoading, refetch: refetchDetailedTables } = useQuery({
    queryKey: ['spock-tables-detailed', clusterId, selectedDatabase, selectedSchema],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/tables-detailed?database=${selectedDatabase}&schema_name=${selectedSchema}`),
    enabled: activeTab === 'tables',
  });

  // Fetch sequences
  const { data: sequencesData, isLoading: sequencesLoading, refetch: refetchSequences } = useQuery({
    queryKey: ['spock-sequences', clusterId, selectedDatabase, selectedSchema],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/sequences?database=${selectedDatabase}&schema_name=${selectedSchema}`),
    enabled: activeTab === 'sequences',
  });

  // Fetch schema comparison
  const { data: schemaData, isLoading: schemaLoading, refetch: refetchSchema } = useQuery({
    queryKey: ['spock-schema', clusterId, selectedDatabase, selectedSchema],
    queryFn: () => api.get(`/api/clusters/${clusterId}/spock/schema-compare?database=${selectedDatabase}&schema_name=${selectedSchema}`),
    enabled: activeTab === 'schema',
  });

  // Mutations
  const addTableMutation = useMutation({
    mutationFn: (data: { schema_name: string; table_name: string; replication_set: string; database?: string }) =>
      api.post(`/api/clusters/${clusterId}/spock/tables`, { action: 'add', ...data }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-status', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['spock-tables', clusterId] });
      setShowAddTableModal(false);
      setSelectedTable(null);
    },
  });

  const removeTableMutation = useMutation({
    mutationFn: (data: { schema_name: string; table_name: string; replication_set: string; database?: string }) =>
      api.post(`/api/clusters/${clusterId}/spock/tables`, { action: 'remove', ...data }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-status', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['spock-tables', clusterId] });
    },
  });

  const createRepSetMutation = useMutation({
    mutationFn: (data: { set_name: string }) =>
      api.post(`/api/clusters/${clusterId}/spock/replication-sets`, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-status', clusterId] });
      setNewRepSetName('');
    },
  });

  const enableDDLMutation = useMutation({
    mutationFn: (data: { replication_set: string; ddl_filter: string }) =>
      api.post(`/api/clusters/${clusterId}/spock/ddl`, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-status', clusterId] });
    },
  });

  const resyncTableMutation = useMutation({
    mutationFn: (data: { schema_name: string; table_name: string; source_node: string; target_nodes: string[] }) =>
      api.post(`/api/clusters/${clusterId}/spock/table-sync/resync`, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-sync', clusterId] });
    },
  });

  // Add all tables mutation
  const addAllTablesMutation = useMutation({
    mutationFn: (data: { database: string; schema_name: string; replication_set: string; only_with_pk: boolean }) =>
      api.post(`/api/clusters/${clusterId}/spock/tables-detailed`, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-tables', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['spock-tables-detailed', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['spock-status', clusterId] });
    },
  });

  // Configure sequence mutation
  const configureSequenceMutation = useMutation({
    mutationFn: (data: { database: string; schema_name: string; sequence_name: string; increment_by: number }) =>
      api.post(`/api/clusters/${clusterId}/spock/sequences`, { action: 'configure', ...data }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-sequences', clusterId] });
    },
  });

  // Create safe sequence mutation
  const createSafeSequenceMutation = useMutation({
    mutationFn: (data: { database: string; schema_name: string; sequence_name: string }) =>
      api.post(`/api/clusters/${clusterId}/spock/sequences`, { action: 'create-safe', ...data }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-sequences', clusterId] });
      setNewSeqName('');
    },
  });

  // Sync schema object mutation
  const syncSchemaMutation = useMutation({
    mutationFn: (data: { database: string; object_type: string; object_name: string; source_node: string; target_nodes: string[] }) =>
      api.post(`/api/clusters/${clusterId}/spock/schema-compare`, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['spock-schema', clusterId] });
    },
  });

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'healthy':
        return <CheckCircle className="h-5 w-5 text-green-500" />;
      case 'warning':
        return <AlertTriangle className="h-5 w-5 text-yellow-500" />;
      case 'error':
        return <XCircle className="h-5 w-5 text-red-500" />;
      default:
        return <Activity className="h-5 w-5 text-gray-500" />;
    }
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'healthy':
        return 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400';
      case 'warning':
        return 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400';
      case 'error':
        return 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400';
      default:
        return 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400';
    }
  };

  const formatBytes = (bytes: number): string => {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
  };

  if (statusLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <RefreshCw className="h-6 w-6 animate-spin text-blue-500" />
        <span className="ml-2 text-gray-600 dark:text-gray-400">Loading Spock status...</span>
      </div>
    );
  }

  if (statusError) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
        <div className="flex items-center gap-2 text-red-700 dark:text-red-400">
          <XCircle className="h-5 w-5" />
          <span>Failed to load Spock status: {(statusError as Error).message}</span>
        </div>
        <p className="mt-2 text-sm text-red-600 dark:text-red-300">
          Spock management is only available for master-master (pgedge) clusters.
        </p>
      </div>
    );
  }

  const nodes: SpockNode[] = spockStatus?.nodes || [];
  const subscriptions: SpockSubscription[] = spockStatus?.subscriptions || [];
  const replicationSets: ReplicationSet[] = spockStatus?.replication_sets || [];
  const tablesInSets = spockStatus?.tables_in_replication_sets || [];
  const healthNodes: NodeHealth[] = healthData?.nodes || [];
  const clusterNodes = spockStatus?.cluster_nodes || [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="rounded-lg bg-purple-100 p-2 dark:bg-purple-900/30">
            <GitBranch className="h-6 w-6 text-purple-600 dark:text-purple-400" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
              Spock Replication Management
            </h2>
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Manage multi-master replication for pgedge cluster
            </p>
          </div>
        </div>
        <button
          onClick={() => {
            refetchStatus();
            refetchHealth();
            if (activeTab === 'conflicts') refetchConflicts();
            if (activeTab === 'lag') refetchLag();
            if (activeTab === 'sync') refetchSync();
            if (activeTab === 'tables') refetchTables();
          }}
          className="flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-gray-300 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {/* Overall Health Status */}
      {healthData && (
        <div className={`rounded-lg border p-4 ${getStatusColor(healthData.overall_status)}`}>
          <div className="flex items-center gap-3">
            {getStatusIcon(healthData.overall_status)}
            <div>
              <span className="font-medium">Cluster Replication Status: </span>
              <span className="capitalize">{healthData.overall_status}</span>
            </div>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="-mb-px flex space-x-4 overflow-x-auto">
          {[
            { id: 'overview', label: 'Overview', icon: Activity },
            { id: 'conflicts', label: 'Conflicts', icon: AlertOctagon },
            { id: 'lag', label: 'Lag Dashboard', icon: Clock },
            { id: 'sync', label: 'Table Sync', icon: TrendingUp },
            { id: 'tables', label: 'Tables', icon: Table },
            { id: 'sequences', label: 'Sequences', icon: Hash },
            { id: 'schema', label: 'Schema Compare', icon: GitCompare },
            { id: 'replication-sets', label: 'Replication Sets', icon: Database },
            { id: 'ddl', label: 'DDL', icon: Zap },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center gap-2 whitespace-nowrap border-b-2 px-1 py-4 text-sm font-medium ${
                activeTab === tab.id
                  ? 'border-purple-500 text-purple-600 dark:border-purple-400 dark:text-purple-400'
                  : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-300'
              }`}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {/* ======================== OVERVIEW TAB ======================== */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          {/* Nodes Grid */}
          <div>
            <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
              Spock Nodes ({nodes.length})
            </h3>
            <div className="grid gap-4 md:grid-cols-3">
              {healthNodes.map((node) => (
                <div
                  key={node.node_ip}
                  className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800"
                >
                  <div className="flex items-start justify-between">
                    <div className="flex items-center gap-2">
                      <Server className="h-5 w-5 text-gray-500" />
                      <div>
                        <p className="font-medium text-gray-900 dark:text-white">{node.node_ip}</p>
                        <p className="text-xs text-gray-500 capitalize">{node.role}</p>
                      </div>
                    </div>
                    {getStatusIcon(node.status)}
                  </div>
                  <div className="mt-3 space-y-1 text-sm">
                    <div className="flex justify-between">
                      <span className="text-gray-500">Spock Version:</span>
                      <span className="text-gray-900 dark:text-white">{node.spock_version || 'N/A'}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-gray-500">Subscriptions:</span>
                      <span className="text-gray-900 dark:text-white">{node.active_subscriptions}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-gray-500">Read-Only:</span>
                      <span className={node.is_read_only ? 'text-yellow-600' : 'text-green-600'}>
                        {node.is_read_only ? 'Yes' : 'No'}
                      </span>
                    </div>
                  </div>
                  {node.error && (
                    <p className="mt-2 text-xs text-red-500">{node.error}</p>
                  )}
                </div>
              ))}
            </div>
          </div>

          {/* Subscriptions */}
          <div>
            <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
              Active Subscriptions ({subscriptions.length})
            </h3>
            <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Name</th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Status</th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Replication Sets</th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Slot Name</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {subscriptions.map((sub) => (
                    <tr key={sub.sub_id}>
                      <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                        {sub.sub_name}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-sm">
                        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs font-medium ${
                          sub.sub_enabled
                            ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400'
                            : 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400'
                        }`}>
                          {sub.sub_enabled ? (
                            <>
                              <CheckCircle className="h-3 w-3" />
                              Enabled
                            </>
                          ) : (
                            <>
                              <XCircle className="h-3 w-3" />
                              Disabled
                            </>
                          )}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                        {Array.isArray(sub.sub_replication_sets)
                          ? sub.sub_replication_sets.join(', ')
                          : sub.sub_replication_sets}
                      </td>
                      <td className="px-4 py-3 text-xs text-gray-500 dark:text-gray-400 font-mono">
                        {sub.sub_slot_name}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ======================== CONFLICTS TAB ======================== */}
      {activeTab === 'conflicts' && (
        <div className="space-y-6">
          {conflictsLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-5 w-5 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-500">Loading conflict data...</span>
            </div>
          ) : (
            <>
              {/* Conflict Statistics */}
              <div className="grid gap-4 md:grid-cols-4">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-3">
                    <div className="rounded-lg bg-red-100 p-2 dark:bg-red-900/30">
                      <AlertOctagon className="h-5 w-5 text-red-600 dark:text-red-400" />
                    </div>
                    <div>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {conflictsData?.statistics?.total || 0}
                      </p>
                      <p className="text-sm text-gray-500">Total Conflicts</p>
                    </div>
                  </div>
                </div>
                
                {Object.entries(conflictsData?.statistics?.by_type || {}).slice(0, 3).map(([type, count]) => (
                  <div key={type} className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <p className="text-2xl font-bold text-gray-900 dark:text-white">{count as number}</p>
                    <p className="text-sm text-gray-500 capitalize">{type.replace(/_/g, ' ')}</p>
                  </div>
                ))}
              </div>

              {/* Recent Conflicts */}
              <div>
                <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Recent Conflicts
                </h3>
                {(conflictsData?.recent_conflicts || []).length === 0 ? (
                  <div className="rounded-lg border border-dashed border-green-300 bg-green-50 p-8 text-center dark:border-green-700 dark:bg-green-900/20">
                    <CheckCircle className="mx-auto h-12 w-12 text-green-500" />
                    <p className="mt-2 text-sm font-medium text-green-700 dark:text-green-400">
                      No conflicts detected
                    </p>
                    <p className="text-xs text-green-600 dark:text-green-500">
                      All nodes are in sync
                    </p>
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
                    <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                      <thead className="bg-gray-50 dark:bg-neutral-800">
                        <tr>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Time</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Type</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Table</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Resolution</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Source</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                        {(conflictsData?.recent_conflicts || []).map((conflict: Conflict, idx: number) => (
                          <tr key={idx}>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                              {new Date(conflict.conflict_time).toLocaleString()}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              <span className="rounded-full bg-orange-100 px-2 py-1 text-xs font-medium text-orange-800 dark:bg-orange-900/30 dark:text-orange-400">
                                {conflict.conflict_type}
                              </span>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm font-mono text-gray-900 dark:text-white">
                              {conflict.schema_name}.{conflict.table_name}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                              {conflict.conflict_resolution || 'Pending'}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                              {conflict.source_node}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Conflict Resolution Strategy Info */}
              <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                <div className="flex items-start gap-3">
                  <Shield className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                  <div>
                    <h4 className="font-medium text-blue-800 dark:text-blue-300">Conflict Resolution Strategies</h4>
                    <p className="mt-1 text-sm text-blue-700 dark:text-blue-400">
                      Spock handles conflicts automatically using configured strategies. 
                      Common strategies include: <strong>last_update_wins</strong>, <strong>first_update_wins</strong>, 
                      <strong>apply_remote</strong>, and <strong>error</strong>.
                    </p>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* ======================== LAG DASHBOARD TAB ======================== */}
      {activeTab === 'lag' && (
        <div className="space-y-6">
          {lagLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-5 w-5 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-500">Loading replication lag...</span>
            </div>
          ) : (
            <>
              {/* Lag Summary */}
              <div className="grid gap-4 md:grid-cols-4">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-3">
                    <div className={`rounded-lg p-2 ${
                      (lagData?.summary?.max_lag_bytes || 0) > 1048576 
                        ? 'bg-red-100 dark:bg-red-900/30' 
                        : 'bg-green-100 dark:bg-green-900/30'
                    }`}>
                      <Clock className={`h-5 w-5 ${
                        (lagData?.summary?.max_lag_bytes || 0) > 1048576 
                          ? 'text-red-600 dark:text-red-400' 
                          : 'text-green-600 dark:text-green-400'
                      }`} />
                    </div>
                    <div>
                      <p className="text-lg font-bold text-gray-900 dark:text-white">
                        {lagData?.summary?.max_lag_readable || '0 bytes'}
                      </p>
                      <p className="text-sm text-gray-500">Max Lag</p>
                    </div>
                  </div>
                </div>
                
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-lg font-bold text-gray-900 dark:text-white">
                    {formatBytes(lagData?.summary?.avg_lag_bytes || 0)}
                  </p>
                  <p className="text-sm text-gray-500">Average Lag</p>
                </div>
                
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-lg font-bold text-gray-900 dark:text-white">
                    {lagData?.summary?.nodes_with_lag || 0}
                  </p>
                  <p className="text-sm text-gray-500">Nodes with Lag</p>
                </div>
                
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-lg font-bold text-gray-900 dark:text-white">
                    {lagData?.summary?.total_nodes || 0}
                  </p>
                  <p className="text-sm text-gray-500">Total Nodes</p>
                </div>
              </div>

              {/* Lag Matrix */}
              <div>
                <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Replication Lag Matrix
                </h3>
                {(lagData?.lag_matrix || []).length === 0 ? (
                  <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-8 text-center dark:border-neutral-600 dark:bg-neutral-800">
                    <Clock className="mx-auto h-12 w-12 text-gray-400" />
                    <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
                      No replication data available
                    </p>
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
                    <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                      <thead className="bg-gray-50 dark:bg-neutral-800">
                        <tr>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Source</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Target</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">State</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Lag</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Application</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                        {(lagData?.lag_matrix || []).map((lag: LagInfo, idx: number) => (
                          <tr key={idx}>
                            <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                              <div className="flex items-center gap-2">
                                <Server className="h-4 w-4 text-gray-400" />
                                {lag.source_node}
                              </div>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              <div className="flex items-center gap-2">
                                <ArrowRight className="h-4 w-4 text-gray-400" />
                                <Server className="h-4 w-4 text-gray-400" />
                                {lag.target_node || 'Unknown'}
                              </div>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              <span className={`rounded-full px-2 py-1 text-xs font-medium ${
                                lag.state === 'streaming' || lag.state === 'replicating'
                                  ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400'
                                  : lag.state === 'error'
                                  ? 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400'
                                  : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400'
                              }`}>
                                {lag.state || 'unknown'}
                              </span>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              <span className={`font-medium ${
                                (lag.lag_bytes || 0) > 1048576 
                                  ? 'text-red-600 dark:text-red-400' 
                                  : (lag.lag_bytes || 0) > 0 
                                  ? 'text-yellow-600 dark:text-yellow-400'
                                  : 'text-green-600 dark:text-green-400'
                              }`}>
                                {lag.lag_readable || formatBytes(lag.lag_bytes || 0)}
                              </span>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-xs font-mono text-gray-500 dark:text-gray-400">
                              {lag.application_name || '-'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Lag Alert Thresholds */}
              <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-4 dark:border-yellow-800 dark:bg-yellow-900/20">
                <div className="flex items-start gap-3">
                  <AlertTriangle className="h-5 w-5 text-yellow-600 dark:text-yellow-400" />
                  <div>
                    <h4 className="font-medium text-yellow-800 dark:text-yellow-300">Lag Thresholds</h4>
                    <div className="mt-2 flex gap-4 text-sm text-yellow-700 dark:text-yellow-400">
                      <span>🟢 &lt; 1 KB: Healthy</span>
                      <span>🟡 1 KB - 1 MB: Warning</span>
                      <span>🔴 &gt; 1 MB: Critical</span>
                    </div>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* ======================== TABLE SYNC TAB ======================== */}
      {activeTab === 'sync' && (
        <div className="space-y-6">
          {/* Filters */}
          <div className="flex items-center gap-4">
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Database:</label>
              <select
                value={selectedDatabase}
                onChange={(e) => setSelectedDatabase(e.target.value)}
                className="ml-2 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                {databases.map((db) => (
                  <option key={db} value={db}>{db}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Schema:</label>
              <select
                value={selectedSchema}
                onChange={(e) => setSelectedSchema(e.target.value)}
                className="ml-2 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                <option value="public">public</option>
              </select>
            </div>
          </div>

          {syncLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-5 w-5 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-500">Loading sync status...</span>
            </div>
          ) : (
            <>
              {/* Sync Summary */}
              <div className="grid gap-4 md:grid-cols-4">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {syncData?.summary?.total_tables || 0}
                  </p>
                  <p className="text-sm text-gray-500">Total Tables</p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-2xl font-bold text-green-600 dark:text-green-400">
                    {syncData?.summary?.synced_tables || 0}
                  </p>
                  <p className="text-sm text-gray-500">Synced Tables</p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-2xl font-bold text-red-600 dark:text-red-400">
                    {syncData?.summary?.out_of_sync_tables || 0}
                  </p>
                  <p className="text-sm text-gray-500">Out of Sync</p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {syncData?.summary?.sync_percentage || 100}%
                  </p>
                  <p className="text-sm text-gray-500">Sync Rate</p>
                </div>
              </div>

              {/* Table Sync Status */}
              <div>
                <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Table Row Count Comparison
                </h3>
                {(syncData?.tables || []).length === 0 ? (
                  <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-8 text-center dark:border-neutral-600 dark:bg-neutral-800">
                    <Table className="mx-auto h-12 w-12 text-gray-400" />
                    <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
                      No tables found in replication
                    </p>
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
                    <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                      <thead className="bg-gray-50 dark:bg-neutral-800">
                        <tr>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Table</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Status</th>
                          {(syncData?.nodes || []).map((node: string) => (
                            <th key={node} className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">
                              {node}
                            </th>
                          ))}
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Diff</th>
                          <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                        {(syncData?.tables || []).map((table: TableSyncInfo) => (
                          <tr key={table.full_name}>
                            <td className="whitespace-nowrap px-4 py-3 text-sm font-mono text-gray-900 dark:text-white">
                              {table.table_name}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              {table.is_synced ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-1 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-400">
                                  <CheckCircle className="h-3 w-3" />
                                  Synced
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2 py-1 text-xs font-medium text-red-800 dark:bg-red-900/30 dark:text-red-400">
                                  <XCircle className="h-3 w-3" />
                                  Out of Sync
                                </span>
                              )}
                            </td>
                            {(syncData?.nodes || []).map((node: string) => {
                              const nodeData = table.node_counts[node];
                              return (
                                <td key={node} className="whitespace-nowrap px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                                  {nodeData?.error ? (
                                    <span className="text-red-500" title={nodeData.error}>Error</span>
                                  ) : (
                                    <span className={
                                      nodeData?.count === table.max_count 
                                        ? 'font-medium text-gray-900 dark:text-white' 
                                        : 'text-yellow-600'
                                    }>
                                      {nodeData?.count?.toLocaleString() || 'N/A'}
                                    </span>
                                  )}
                                </td>
                              );
                            })}
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              {table.max_diff > 0 ? (
                                <span className="font-medium text-red-600 dark:text-red-400">
                                  ±{table.max_diff.toLocaleString()}
                                </span>
                              ) : (
                                <span className="text-green-600 dark:text-green-400">0</span>
                              )}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              {!table.is_synced && (
                                <button
                                  onClick={() => {
                                    const sourceNode = syncData?.nodes?.[0];
                                    const targetNodes = syncData?.nodes?.slice(1) || [];
                                    if (sourceNode && targetNodes.length > 0) {
                                      resyncTableMutation.mutate({
                                        schema_name: table.schema_name,
                                        table_name: table.table_name,
                                        source_node: sourceNode,
                                        target_nodes: targetNodes,
                                      });
                                    }
                                  }}
                                  disabled={resyncTableMutation.isPending}
                                  className="flex items-center gap-1 rounded bg-blue-100 px-2 py-1 text-xs font-medium text-blue-700 hover:bg-blue-200 dark:bg-blue-900/30 dark:text-blue-400"
                                >
                                  <RotateCcw className="h-3 w-3" />
                                  Resync
                                </button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* ======================== TABLES TAB ======================== */}
      {activeTab === 'tables' && (
        <div className="space-y-4">
          {/* Controls */}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-4">
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Database:</label>
              <select
                value={selectedDatabase}
                onChange={(e) => setSelectedDatabase(e.target.value)}
                className="rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                {databases.map((db) => (
                  <option key={db} value={db}>{db}</option>
                ))}
              </select>
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Schema:</label>
              <select
                value={selectedSchema}
                onChange={(e) => setSelectedSchema(e.target.value)}
                className="rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                <option value="public">public</option>
              </select>
            </div>
            <button
              onClick={() => {
                if (confirm(`Add all tables with primary keys in database "${selectedDatabase}" to the default replication set?`)) {
                  addAllTablesMutation.mutate({
                    database: selectedDatabase,
                    schema_name: selectedSchema,
                    replication_set: 'default',
                    only_with_pk: true,
                  });
                }
              }}
              disabled={addAllTablesMutation.isPending}
              className="flex items-center gap-2 rounded-lg bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700 disabled:opacity-50"
            >
              <PlayCircle className="h-4 w-4" />
              {addAllTablesMutation.isPending ? 'Adding...' : 'Add All Tables'}
            </button>
          </div>

          {addAllTablesMutation.isSuccess && (
            <div className="rounded-lg border border-green-200 bg-green-50 p-3 dark:border-green-800 dark:bg-green-900/20">
              <p className="text-sm text-green-700 dark:text-green-400">
                Added {(addAllTablesMutation.data as any)?.success_count || 0} tables to replication.
                {(addAllTablesMutation.data as any)?.error_count > 0 && (
                  <span className="text-red-600"> ({(addAllTablesMutation.data as any)?.error_count} errors)</span>
                )}
              </p>
            </div>
          )}

          {tablesLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-5 w-5 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-500">Loading tables...</span>
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Schema</th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Table</th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Size</th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">In Replication Sets</th>
                    <th className="px-4 py-3 text-left text-xs font-medium uppercase text-gray-500">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {(tablesData?.tables || []).map((table: TableInfo) => (
                    <tr key={`${table.schema_name}.${table.table_name}`}>
                      <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                        {table.schema_name}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-sm font-mono text-gray-900 dark:text-white">
                        {table.table_name}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-500 dark:text-gray-400">
                        {table.size}
                      </td>
                      <td className="px-4 py-3 text-sm">
                        {table.in_replication_sets ? (
                          <span className="inline-flex items-center rounded-full bg-green-100 px-2 py-1 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-400">
                            {table.in_replication_sets}
                          </span>
                        ) : (
                          <span className="text-gray-400">None</span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-sm">
                        {table.in_replication_sets ? (
                          <button
                            onClick={() => {
                              if (confirm(`Remove ${table.schema_name}.${table.table_name} from replication?`)) {
                                removeTableMutation.mutate({
                                  schema_name: table.schema_name,
                                  table_name: table.table_name,
                                  replication_set: 'default',
                                });
                              }
                            }}
                            disabled={removeTableMutation.isPending}
                            className="flex items-center gap-1 rounded bg-red-100 px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-200 dark:bg-red-900/30 dark:text-red-400"
                          >
                            <Minus className="h-3 w-3" />
                            Remove
                          </button>
                        ) : (
                          <button
                            onClick={() => {
                              setSelectedTable(table);
                              setShowAddTableModal(true);
                            }}
                            className="flex items-center gap-1 rounded bg-green-100 px-2 py-1 text-xs font-medium text-green-700 hover:bg-green-200 dark:bg-green-900/30 dark:text-green-400"
                          >
                            <Plus className="h-3 w-3" />
                            Add
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ======================== SEQUENCES TAB ======================== */}
      {activeTab === 'sequences' && (
        <div className="space-y-6">
          {/* Filters */}
          <div className="flex items-center gap-4">
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Database:</label>
              <select
                value={selectedDatabase}
                onChange={(e) => setSelectedDatabase(e.target.value)}
                className="ml-2 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                <option value="postgres">postgres</option>
              </select>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Schema:</label>
              <select
                value={selectedSchema}
                onChange={(e) => setSelectedSchema(e.target.value)}
                className="ml-2 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                <option value="public">public</option>
              </select>
            </div>
          </div>

          {/* Create Safe Sequence */}
          <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
            <h4 className="mb-3 text-sm font-medium text-gray-700 dark:text-gray-300">
              Create Multi-Master Safe Sequence
            </h4>
            <p className="mb-3 text-xs text-gray-500 dark:text-gray-400">
              Creates a sequence with proper INCREMENT BY and START values for each node to avoid conflicts.
            </p>
            <div className="flex items-center gap-3">
              <input
                type="text"
                value={newSeqName}
                onChange={(e) => setNewSeqName(e.target.value)}
                placeholder="Sequence name..."
                className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700"
              />
              <button
                onClick={() => {
                  if (newSeqName) {
                    createSafeSequenceMutation.mutate({
                      database: selectedDatabase,
                      schema_name: selectedSchema,
                      sequence_name: newSeqName,
                    });
                  }
                }}
                disabled={!newSeqName || createSafeSequenceMutation.isPending}
                className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50"
              >
                <Plus className="h-4 w-4" />
                {createSafeSequenceMutation.isPending ? 'Creating...' : 'Create Safe Sequence'}
              </button>
            </div>
            {createSafeSequenceMutation.isSuccess && (
              <p className="mt-2 text-sm text-green-600 dark:text-green-400">
                Sequence created successfully on all nodes!
              </p>
            )}
          </div>

          {sequencesLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-5 w-5 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-500">Loading sequences...</span>
            </div>
          ) : (
            <>
              {/* Summary */}
              <div className="grid gap-4 md:grid-cols-3">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {sequencesData?.total_sequences || 0}
                  </p>
                  <p className="text-sm text-gray-500">Total Sequences</p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-2xl font-bold text-green-600 dark:text-green-400">
                    {(sequencesData?.sequences || []).filter((s: any) => s.is_consistent).length}
                  </p>
                  <p className="text-sm text-gray-500">Consistent</p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-2xl font-bold text-yellow-600 dark:text-yellow-400">
                    {(sequencesData?.sequences || []).filter((s: any) => s.recommendations?.length > 0).length}
                  </p>
                  <p className="text-sm text-gray-500">Need Attention</p>
                </div>
              </div>

              {/* Sequences List */}
              <div>
                <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Sequences
                </h3>
                {(sequencesData?.sequences || []).length === 0 ? (
                  <div className="rounded-lg border border-dashed border-gray-300 bg-gray-50 p-8 text-center dark:border-neutral-600 dark:bg-neutral-800">
                    <Hash className="mx-auto h-12 w-12 text-gray-400" />
                    <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">No sequences found</p>
                  </div>
                ) : (
                  <div className="space-y-4">
                    {(sequencesData?.sequences || []).map((seq: any) => (
                      <div
                        key={seq.name}
                        className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800"
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-3">
                            <Hash className="h-5 w-5 text-purple-500" />
                            <span className="font-mono font-medium text-gray-900 dark:text-white">
                              {seq.name}
                            </span>
                          </div>
                          <div className="flex items-center gap-2">
                            {seq.is_consistent ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2 py-1 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-400">
                                <CheckCircle className="h-3 w-3" />
                                Consistent
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded-full bg-yellow-100 px-2 py-1 text-xs font-medium text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400">
                                <AlertTriangle className="h-3 w-3" />
                                Inconsistent
                              </span>
                            )}
                          </div>
                        </div>

                        {/* Node values */}
                        <div className="mt-3 grid gap-2 md:grid-cols-3">
                          {Object.entries(seq.nodes || {}).map(([nodeIp, nodeData]: [string, any]) => (
                            <div
                              key={nodeIp}
                              className="rounded-md border border-gray-100 bg-gray-50 p-2 text-sm dark:border-neutral-700 dark:bg-neutral-900"
                            >
                              <p className="font-medium text-gray-700 dark:text-gray-300">{nodeIp}</p>
                              {nodeData.error ? (
                                <p className="text-xs text-red-500">{nodeData.error}</p>
                              ) : (
                                <div className="mt-1 space-y-1 text-xs text-gray-500">
                                  <p>Increment: {nodeData.increment_by}</p>
                                  <p>Start: {nodeData.start_value}</p>
                                  <p>Last: {nodeData.last_value ?? 'N/A'}</p>
                                </div>
                              )}
                            </div>
                          ))}
                        </div>

                        {/* Recommendations */}
                        {seq.recommendations?.length > 0 && (
                          <div className="mt-3 rounded-md bg-yellow-50 p-3 dark:bg-yellow-900/20">
                            <p className="text-sm font-medium text-yellow-800 dark:text-yellow-300">
                              Recommendations:
                            </p>
                            <ul className="mt-1 list-inside list-disc text-xs text-yellow-700 dark:text-yellow-400">
                              {seq.recommendations.map((rec: string, idx: number) => (
                                <li key={idx}>{rec}</li>
                              ))}
                            </ul>
                            <button
                              onClick={() => {
                                const numNodes = Object.keys(seq.nodes || {}).length;
                                if (numNodes > 0) {
                                  configureSequenceMutation.mutate({
                                    database: selectedDatabase,
                                    schema_name: seq.name.split('.')[0],
                                    sequence_name: seq.name.split('.')[1],
                                    increment_by: numNodes,
                                  });
                                }
                              }}
                              disabled={configureSequenceMutation.isPending}
                              className="mt-2 flex items-center gap-1 rounded bg-yellow-200 px-2 py-1 text-xs font-medium text-yellow-800 hover:bg-yellow-300 dark:bg-yellow-800 dark:text-yellow-200"
                            >
                              <Settings className="h-3 w-3" />
                              Auto-Configure for Multi-Master
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Info Box */}
              <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                <div className="flex items-start gap-3">
                  <Key className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                  <div>
                    <h4 className="font-medium text-blue-800 dark:text-blue-300">Multi-Master Sequence Configuration</h4>
                    <p className="mt-1 text-sm text-blue-700 dark:text-blue-400">
                      In multi-master replication, sequences can cause conflicts if multiple nodes generate 
                      the same value. Configure sequences with different START values and INCREMENT BY = number of nodes.
                      Example: 3 nodes → Node1 starts at 1, Node2 at 2, Node3 at 3, all increment by 3.
                    </p>
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* ======================== SCHEMA COMPARE TAB ======================== */}
      {activeTab === 'schema' && (
        <div className="space-y-6">
          {/* Filters */}
          <div className="flex items-center gap-4">
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Database:</label>
              <select
                value={selectedDatabase}
                onChange={(e) => setSelectedDatabase(e.target.value)}
                className="ml-2 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                {databases.map((db) => (
                  <option key={db} value={db}>{db}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-gray-300">Schema:</label>
              <select
                value={selectedSchema}
                onChange={(e) => setSelectedSchema(e.target.value)}
                className="ml-2 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              >
                <option value="public">public</option>
              </select>
            </div>
            <button
              onClick={() => refetchSchema()}
              className="flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-gray-300"
            >
              <RefreshCw className="h-4 w-4" />
              Compare
            </button>
          </div>

          {schemaLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-5 w-5 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-500">Comparing schemas...</span>
            </div>
          ) : (
            <>
              {/* Summary */}
              <div className={`rounded-lg border p-4 ${
                schemaData?.summary?.is_consistent
                  ? 'border-green-200 bg-green-50 dark:border-green-800 dark:bg-green-900/20'
                  : 'border-red-200 bg-red-50 dark:border-red-800 dark:bg-red-900/20'
              }`}>
                <div className="flex items-center gap-3">
                  {schemaData?.summary?.is_consistent ? (
                    <CheckCircle className="h-6 w-6 text-green-600 dark:text-green-400" />
                  ) : (
                    <XCircle className="h-6 w-6 text-red-600 dark:text-red-400" />
                  )}
                  <div>
                    <p className={`font-medium ${
                      schemaData?.summary?.is_consistent
                        ? 'text-green-800 dark:text-green-300'
                        : 'text-red-800 dark:text-red-300'
                    }`}>
                      {schemaData?.summary?.is_consistent
                        ? 'Schemas are consistent across all nodes'
                        : `${schemaData?.summary?.total_differences || 0} differences found`}
                    </p>
                    <p className="text-sm text-gray-600 dark:text-gray-400">
                      Compared {schemaData?.summary?.total_nodes || 0} nodes
                    </p>
                  </div>
                </div>
              </div>

              {/* Differences */}
              {(schemaData?.differences || []).length > 0 && (
                <div>
                  <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
                    Schema Differences
                  </h3>
                  <div className="space-y-3">
                    {(schemaData?.differences || []).map((diff: any, idx: number) => (
                      <div
                        key={idx}
                        className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800"
                      >
                        <div className="flex items-start justify-between">
                          <div>
                            <span className={`inline-flex items-center rounded-full px-2 py-1 text-xs font-medium ${
                              diff.type === 'missing_table' || diff.type === 'extra_table'
                                ? 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400'
                                : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400'
                            }`}>
                              {diff.type.replace(/_/g, ' ').toUpperCase()}
                            </span>
                            <p className="mt-2 font-mono font-medium text-gray-900 dark:text-white">
                              {diff.object}
                            </p>
                          </div>
                          {diff.type === 'missing_table' && (
                            <button
                              onClick={() => {
                                const nodes = schemaData?.summary?.nodes_compared || [];
                                const targetNodes = nodes.filter((n: string) => n !== diff.present_in);
                                if (targetNodes.length > 0) {
                                  syncSchemaMutation.mutate({
                                    database: selectedDatabase,
                                    object_type: 'table',
                                    object_name: diff.object,
                                    source_node: diff.present_in,
                                    target_nodes: targetNodes,
                                  });
                                }
                              }}
                              disabled={syncSchemaMutation.isPending}
                              className="flex items-center gap-1 rounded bg-blue-100 px-2 py-1 text-xs font-medium text-blue-700 hover:bg-blue-200 dark:bg-blue-900/30 dark:text-blue-400"
                            >
                              <Copy className="h-3 w-3" />
                              Sync to Other Nodes
                            </button>
                          )}
                        </div>
                        
                        {diff.type === 'missing_table' && (
                          <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
                            Present in <span className="font-medium">{diff.present_in}</span>, 
                            missing in <span className="font-medium">{diff.missing_in}</span>
                          </p>
                        )}
                        
                        {diff.type === 'column_mismatch' && (
                          <div className="mt-2 grid gap-2 md:grid-cols-2">
                            <div>
                              <p className="text-xs font-medium text-gray-500">Node 1 Columns:</p>
                              <p className="text-xs text-gray-700 dark:text-gray-300">
                                {(diff.base_columns || []).join(', ')}
                              </p>
                            </div>
                            <div>
                              <p className="text-xs font-medium text-gray-500">Node 2 Columns:</p>
                              <p className="text-xs text-gray-700 dark:text-gray-300">
                                {(diff.other_columns || []).join(', ')}
                              </p>
                            </div>
                          </div>
                        )}
                        
                        {diff.type === 'index_mismatch' && (
                          <div className="mt-2 space-y-1 text-sm">
                            {diff.missing_in_other?.length > 0 && (
                              <p className="text-yellow-600 dark:text-yellow-400">
                                Missing: {diff.missing_in_other.join(', ')}
                              </p>
                            )}
                            {diff.extra_in_other?.length > 0 && (
                              <p className="text-blue-600 dark:text-blue-400">
                                Extra: {diff.extra_in_other.join(', ')}
                              </p>
                            )}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Schema Overview per Node */}
              <div>
                <h3 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Schema Overview by Node
                </h3>
                <div className="grid gap-4 md:grid-cols-3">
                  {Object.entries(schemaData?.schemas_by_node || {}).map(([nodeIp, nodeSchema]: [string, any]) => (
                    <div
                      key={nodeIp}
                      className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800"
                    >
                      <div className="flex items-center gap-2">
                        <Server className="h-5 w-5 text-gray-500" />
                        <p className="font-medium text-gray-900 dark:text-white">{nodeIp}</p>
                      </div>
                      {nodeSchema.error ? (
                        <p className="mt-2 text-sm text-red-500">{nodeSchema.error}</p>
                      ) : (
                        <div className="mt-3 space-y-2 text-sm">
                          <div className="flex justify-between">
                            <span className="text-gray-500">Tables:</span>
                            <span className="font-medium text-gray-900 dark:text-white">
                              {nodeSchema.table_count}
                            </span>
                          </div>
                          <div className="flex justify-between">
                            <span className="text-gray-500">Functions:</span>
                            <span className="font-medium text-gray-900 dark:text-white">
                              {nodeSchema.function_count}
                            </span>
                          </div>
                          <div className="flex justify-between">
                            <span className="text-gray-500">Triggers:</span>
                            <span className="font-medium text-gray-900 dark:text-white">
                              {nodeSchema.trigger_count}
                            </span>
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* ======================== REPLICATION SETS TAB ======================== */}
      {activeTab === 'replication-sets' && (
        <div className="space-y-6">
          <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
            <h4 className="mb-3 text-sm font-medium text-gray-700 dark:text-gray-300">Create New Replication Set</h4>
            <div className="flex items-center gap-3">
              <input
                type="text"
                value={newRepSetName}
                onChange={(e) => setNewRepSetName(e.target.value)}
                placeholder="Replication set name..."
                className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700"
              />
              <button
                onClick={() => {
                  if (newRepSetName) {
                    createRepSetMutation.mutate({ set_name: newRepSetName });
                  }
                }}
                disabled={!newRepSetName || createRepSetMutation.isPending}
                className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50"
              >
                <Plus className="h-4 w-4" />
                Create
              </button>
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            {replicationSets.map((repSet) => (
              <div
                key={repSet.set_id}
                className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800"
              >
                <div className="flex items-center justify-between">
                  <h4 className="font-medium text-gray-900 dark:text-white">{repSet.set_name}</h4>
                  <Database className="h-5 w-5 text-purple-500" />
                </div>
                <div className="mt-3 grid grid-cols-2 gap-2 text-sm">
                  <div className="flex items-center gap-2">
                    {repSet.replicate_insert ? (
                      <CheckCircle className="h-4 w-4 text-green-500" />
                    ) : (
                      <XCircle className="h-4 w-4 text-red-500" />
                    )}
                    <span className="text-gray-600 dark:text-gray-400">INSERT</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {repSet.replicate_update ? (
                      <CheckCircle className="h-4 w-4 text-green-500" />
                    ) : (
                      <XCircle className="h-4 w-4 text-red-500" />
                    )}
                    <span className="text-gray-600 dark:text-gray-400">UPDATE</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {repSet.replicate_delete ? (
                      <CheckCircle className="h-4 w-4 text-green-500" />
                    ) : (
                      <XCircle className="h-4 w-4 text-red-500" />
                    )}
                    <span className="text-gray-600 dark:text-gray-400">DELETE</span>
                  </div>
                  <div className="flex items-center gap-2">
                    {repSet.replicate_truncate ? (
                      <CheckCircle className="h-4 w-4 text-green-500" />
                    ) : (
                      <XCircle className="h-4 w-4 text-red-500" />
                    )}
                    <span className="text-gray-600 dark:text-gray-400">TRUNCATE</span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ======================== DDL TAB ======================== */}
      {activeTab === 'ddl' && (
        <div className="space-y-6">
          <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-4 dark:border-yellow-800 dark:bg-yellow-900/20">
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-5 w-5 text-yellow-600 dark:text-yellow-400" />
              <div>
                <h4 className="font-medium text-yellow-800 dark:text-yellow-300">DDL Replication</h4>
                <p className="mt-1 text-sm text-yellow-700 dark:text-yellow-400">
                  DDL replication allows automatic sync of schema changes across all nodes.
                </p>
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-neutral-700 dark:bg-neutral-800">
            <h4 className="mb-4 text-sm font-semibold text-gray-700 dark:text-gray-300">Enable DDL Replication</h4>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Replication Set
                </label>
                <select
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700"
                  defaultValue="default"
                  id="ddl-repset"
                >
                  {replicationSets.map((rs) => (
                    <option key={rs.set_id} value={rs.set_name}>{rs.set_name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">DDL Filter</label>
                <select
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700"
                  defaultValue="{all}"
                  id="ddl-filter"
                >
                  <option value="{all}">All DDL commands</option>
                  <option value="{create}">CREATE only</option>
                  <option value="{alter}">ALTER only</option>
                  <option value="{drop}">DROP only</option>
                  <option value="{create,alter}">CREATE and ALTER</option>
                </select>
              </div>
              <button
                onClick={() => {
                  const repSet = (document.getElementById('ddl-repset') as HTMLSelectElement).value;
                  const filter = (document.getElementById('ddl-filter') as HTMLSelectElement).value;
                  enableDDLMutation.mutate({ replication_set: repSet, ddl_filter: filter });
                }}
                disabled={enableDDLMutation.isPending}
                className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50"
              >
                <Zap className="h-4 w-4" />
                {enableDDLMutation.isPending ? 'Enabling...' : 'Enable DDL Replication'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Add Table Modal */}
      {showAddTableModal && selectedTable && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-md rounded-lg bg-white p-6 dark:bg-neutral-800">
            <h3 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">
              Add Table to Replication Set
            </h3>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Table</label>
                <p className="font-mono text-gray-900 dark:text-white">
                  {selectedTable.schema_name}.{selectedTable.table_name}
                </p>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Replication Set</label>
                <select
                  className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700"
                  defaultValue="default"
                  id="repset-select"
                >
                  {replicationSets.map((rs) => (
                    <option key={rs.set_id} value={rs.set_name}>{rs.set_name}</option>
                  ))}
                </select>
              </div>
            </div>
            <div className="mt-6 flex justify-end gap-3">
              <button
                onClick={() => {
                  setShowAddTableModal(false);
                  setSelectedTable(null);
                }}
                className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-gray-300 dark:hover:bg-neutral-700"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  const repSet = (document.getElementById('repset-select') as HTMLSelectElement).value;
                  addTableMutation.mutate({
                    schema_name: selectedTable.schema_name,
                    table_name: selectedTable.table_name,
                    replication_set: repSet,
                    database: selectedDatabase,
                  });
                }}
                disabled={addTableMutation.isPending}
                className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50"
              >
                <Plus className="h-4 w-4" />
                {addTableMutation.isPending ? 'Adding...' : 'Add Table'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
