"use client";
import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Wrench, RefreshCw, Play, Settings, Database, FileText,
  AlertTriangle, CheckCircle2, Clock, Loader2, Info,
  TrendingUp, BarChart3, Archive, HardDrive, X, ChevronDown, ChevronUp,
  Search, Filter, Calendar, Activity
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface MaintenanceOperationsPanelProps {
  clusterId: string;
  defaultDatabase?: string;
  triggerView?: boolean;
  setTriggerView?: (value: boolean) => void;
}

export function MaintenanceOperationsPanel({ clusterId, defaultDatabase, triggerView = false, setTriggerView }: MaintenanceOperationsPanelProps) {
  const queryClient = useQueryClient();
  
  // Fetch cluster info to determine engine
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
  const computedDefaultDatabase = defaultDatabase || (isMySQL ? 'mysql' : 'postgres');
  
  // Set default active tab based on engine type
  const defaultActiveTab: 'vacuum' | 'wal' | 'optimize' = isMySQL ? 'optimize' : 'vacuum';
  const [activeTab, setActiveTab] = useState<'vacuum' | 'wal' | 'optimize'>(defaultActiveTab);
  const [selectedDatabase, setSelectedDatabase] = useState<string>(computedDefaultDatabase);
  const [showVacuumModal, setShowVacuumModal] = useState(false);

  // Handle triggerView prop - ensure panel is visible and active
  useEffect(() => {
    if (triggerView) {
      // Set appropriate tab based on engine type
      const appropriateTab = isMySQL ? 'optimize' : 'vacuum';
      setActiveTab(appropriateTab);
      // Panel is already scrolled to by parent, just ensure it's active
      // Reset the trigger if callback is provided
      if (setTriggerView) {
        setTriggerView(false);
      }
    }
  }, [triggerView, setTriggerView, isMySQL]);
  const [showAutovacuumConfigModal, setShowAutovacuumConfigModal] = useState(false);
  const [showRetentionPolicyModal, setShowRetentionPolicyModal] = useState(false);
  const [showOptimizeModal, setShowOptimizeModal] = useState(false);
  const [optimizeOperation, setOptimizeOperation] = useState<'analyze' | 'optimize'>('analyze');
  const [optimizeTableName, setOptimizeTableName] = useState<string>('');
  const [autovacuumFormSettings, setAutovacuumFormSettings] = useState<Record<string, string>>({});
  const [retentionFormSettings, setRetentionFormSettings] = useState<Record<string, string>>({});
  const [vacuumForm, setVacuumForm] = useState({
    database: computedDefaultDatabase,
    table: '',
    schema: '',
    full: false,
    analyze: false,
    verbose: false,
    freeze: false,
    disable_page_skipping: false,
  });

  // Vacuum Status Query
  const { data: vacuumStatus, isLoading: vacuumLoading, refetch: refetchVacuum } = useQuery({
    queryKey: ['vacuum-status', clusterId, selectedDatabase],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/vacuum/status?database=${selectedDatabase}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch vacuum status');
      }
      return res.json();
    },
    enabled: activeTab === 'vacuum',
  });

  // Autovacuum Config Query
  const { data: autovacuumConfig, isLoading: autovacuumLoading } = useQuery({
    queryKey: ['autovacuum-config', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/vacuum/autovacuum-config`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch autovacuum config');
      }
      return res.json();
    },
    enabled: activeTab === 'vacuum',
  });

  // WAL Status Query
  const { data: walStatus, isLoading: walLoading, error: walError, refetch: refetchWAL } = useQuery({
    queryKey: ['wal-status', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/wal/status`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch WAL status');
      }
      return res.json();
    },
    enabled: activeTab === 'wal',
    retry: 1,
  });

  // WAL Files Query
  const { data: walFiles, isLoading: walFilesLoading } = useQuery({
    queryKey: ['wal-files', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/wal/files?limit=100`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch WAL files');
      }
      return res.json();
    },
    enabled: activeTab === 'wal',
  });

  // Archive Status Query
  const { data: archiveStatus, isLoading: archiveLoading } = useQuery({
    queryKey: ['archive-status', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/wal/archive-status`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch archive status');
      }
      return res.json();
    },
    enabled: activeTab === 'wal',
  });

  // Retention Policy Query
  const { data: retentionPolicy, isLoading: retentionLoading } = useQuery({
    queryKey: ['retention-policy', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/wal/retention-policy`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch retention policy');
      }
      return res.json();
    },
    enabled: activeTab === 'wal',
  });

  // Run Vacuum Mutation
  const vacuumMutation = useMutation({
    mutationFn: async (payload: typeof vacuumForm) => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/vacuum/run`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to run vacuum');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Vacuum operation started successfully');
      queryClient.invalidateQueries({ queryKey: ['vacuum-status', clusterId] });
      setShowVacuumModal(false);
      setVacuumForm({
        database: selectedDatabase,
        table: '',
        schema: '',
        full: false,
        analyze: false,
        verbose: false,
        freeze: false,
        disable_page_skipping: false,
      });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to run vacuum operation');
    },
  });

  // Update Autovacuum Config Mutation
  const updateAutovacuumMutation = useMutation({
    mutationFn: async (settings: Record<string, any>) => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/vacuum/autovacuum-config`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ settings }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to update autovacuum config');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Autovacuum configuration updated successfully');
      queryClient.invalidateQueries({ queryKey: ['autovacuum-config', clusterId] });
      setShowAutovacuumConfigModal(false);
      setAutovacuumFormSettings({});
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to update autovacuum configuration');
    },
  });

  // Update Retention Policy Mutation
  const updateRetentionMutation = useMutation({
    mutationFn: async (settings: Record<string, any>) => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/wal/retention-policy`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ settings }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to update retention policy');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Retention policy updated successfully');
      queryClient.invalidateQueries({ queryKey: ['retention-policy', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['wal-status', clusterId] });
      setShowRetentionPolicyModal(false);
      setRetentionFormSettings({});
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to update retention policy');
    },
  });

  const vacuumSummary = vacuumStatus?.summary || {};
  const tableStats = vacuumStatus?.table_statistics || [];
  const activeVacuumOps = vacuumStatus?.active_vacuum_operations || [];
  const autovacuumSettings = autovacuumConfig?.autovacuum_settings || [];
  const walSummary = walStatus?.summary || {};
  const walFilesList = walFiles?.files || [];
  const archiveStats = archiveStatus?.archive_statistics || {};
  const retentionSettings = retentionPolicy?.retention_settings || [];
  
  // Fetch tables for MySQL optimization tab
  const { data: tablesData, isLoading: tablesLoading } = useQuery({
    queryKey: ['mysql-tables', clusterId, selectedDatabase],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/mysql/tables?database=${selectedDatabase}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch tables');
      }
      return res.json();
    },
    enabled: activeTab === 'optimize' && isMySQL,
  });

  // Optimize table mutation
  const optimizeTableMutation = useMutation({
    mutationFn: async (payload: { operation: 'analyze' | 'optimize'; database: string; table_name: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/maintenance/mysql/table-optimize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to optimize table');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Table optimization completed successfully');
      setShowOptimizeModal(false);
      setOptimizeTableName('');
      queryClient.invalidateQueries({ queryKey: ['mysql-tables', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to optimize table');
    },
  });
  
  // Debug: Log WAL status to help troubleshoot
  if (walStatus && activeTab === 'wal') {
    console.log('WAL Status:', walStatus);
    console.log('WAL Summary:', walSummary);
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100 flex items-center gap-2">
            <Wrench className="h-5 w-5" />
            Maintenance Operations
          </h3>
          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                if (activeTab === 'vacuum') {
                  refetchVacuum();
                } else if (activeTab === 'wal') {
                  refetchWAL();
                }
                // For optimize tab, no refresh needed yet
              }}
              className="p-2 text-gray-500 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-200 rounded-lg hover:bg-gray-100 dark:hover:bg-neutral-700 transition-colors"
            >
              <RefreshCw className={clsx("h-4 w-4", (vacuumLoading || walLoading) && "animate-spin")} />
            </button>
          </div>
        </div>

        {/* Tabs */}
        <div className="flex items-center gap-4">
          <div className="flex rounded-lg border border-gray-200 dark:border-neutral-700 overflow-hidden">
            {isPostgres && (
              <>
                <button
                  onClick={() => setActiveTab('vacuum')}
                  className={clsx(
                    "px-4 py-2 text-sm font-medium transition-colors",
                    activeTab === 'vacuum'
                      ? "bg-blue-600 text-white"
                      : "bg-white dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 hover:bg-gray-50 dark:hover:bg-neutral-700"
                  )}
                >
                  Vacuum Management
                </button>
                <button
                  onClick={() => setActiveTab('wal')}
                  className={clsx(
                    "px-4 py-2 text-sm font-medium transition-colors",
                    activeTab === 'wal'
                      ? "bg-blue-600 text-white"
                      : "bg-white dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 hover:bg-gray-50 dark:hover:bg-neutral-700"
                  )}
                >
                  WAL Management
                </button>
              </>
            )}
            {isMySQL && (
              <button
                onClick={() => setActiveTab('optimize')}
                className={clsx(
                  "px-4 py-2 text-sm font-medium transition-colors",
                  activeTab === 'optimize'
                    ? "bg-blue-600 text-white"
                    : "bg-white dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 hover:bg-gray-50 dark:hover:bg-neutral-700"
                )}
              >
                Table Optimization
              </button>
            )}
          </div>

          {(activeTab === 'vacuum' || activeTab === 'optimize') && (
            <div className="flex items-center gap-2">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Database:</label>
              <input
                type="text"
                value={selectedDatabase}
                onChange={(e) => setSelectedDatabase(e.target.value)}
                className="px-3 py-1.5 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                placeholder={isMySQL ? "mysql" : "postgres"}
              />
            </div>
          )}
        </div>
      </div>

      {/* Vacuum Management Tab */}
      {activeTab === 'vacuum' && (
        <div className="space-y-6">
          {/* Summary Cards */}
          <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
              <div className="text-sm text-gray-600 dark:text-neutral-400">Active Vacuum Operations</div>
              <div className="text-2xl font-semibold text-gray-900 dark:text-neutral-100 mt-1">
                {vacuumSummary.active_vacuum_count || 0}
              </div>
            </div>
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
              <div className="text-sm text-gray-600 dark:text-neutral-400">Tables with Dead Tuples</div>
              <div className="text-2xl font-semibold text-gray-900 dark:text-neutral-100 mt-1">
                {vacuumSummary.tables_with_dead_tuples || 0}
              </div>
            </div>
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
              <div className="text-sm text-gray-600 dark:text-neutral-400">Total Dead Tuples</div>
              <div className="text-2xl font-semibold text-gray-900 dark:text-neutral-100 mt-1">
                {vacuumSummary.total_dead_tuples?.toLocaleString() || '0'}
              </div>
            </div>
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
              <div className="text-sm text-gray-600 dark:text-neutral-400">Total Live Tuples</div>
              <div className="text-2xl font-semibold text-gray-900 dark:text-neutral-100 mt-1">
                {vacuumSummary.total_live_tuples?.toLocaleString() || '0'}
              </div>
            </div>
          </div>

          {/* Actions */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100">Actions</h4>
            </div>
            <div className="flex gap-3">
              <button
                onClick={() => setShowVacuumModal(true)}
                className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors flex items-center gap-2"
              >
                <Play className="h-4 w-4" />
                Run Manual VACUUM
              </button>
              <button
                onClick={() => setShowAutovacuumConfigModal(true)}
                className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors flex items-center gap-2"
              >
                <Settings className="h-4 w-4" />
                Configure Autovacuum
              </button>
            </div>
          </div>

          {/* Active Vacuum Operations */}
          {activeVacuumOps.length > 0 && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
              <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100 mb-4">Active Vacuum Operations</h4>
              <div className="space-y-2">
                {activeVacuumOps.map((op: any, idx: number) => (
                  <div key={idx} className="p-3 bg-gray-50 dark:bg-neutral-900 rounded-lg">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="text-sm font-medium text-gray-900 dark:text-neutral-100">
                          PID: {op.pid} - {op.datname}
                        </div>
                        <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">
                          {op.query}
                        </div>
                      </div>
                      <span className={clsx(
                        "px-2 py-1 text-xs rounded",
                        op.state === 'active' ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400" :
                        "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400"
                      )}>
                        {op.state}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Table Statistics */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100 mb-4">Table Statistics</h4>
            {vacuumLoading ? (
              <div className="p-12 text-center">
                <Loader2 className="h-8 w-8 animate-spin mx-auto text-gray-400" />
                <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">Loading table statistics...</p>
              </div>
            ) : tableStats.length === 0 ? (
              <p className="text-sm text-gray-500 dark:text-neutral-400">No table statistics available</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-200 dark:border-neutral-700">
                      <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Schema</th>
                      <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Table</th>
                      <th className="text-right py-2 px-3 text-gray-700 dark:text-neutral-300">Dead Tuples</th>
                      <th className="text-right py-2 px-3 text-gray-700 dark:text-neutral-300">Live Tuples</th>
                      <th className="text-right py-2 px-3 text-gray-700 dark:text-neutral-300">Dead %</th>
                      <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Last Vacuum</th>
                      <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Last Auto Vacuum</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tableStats.slice(0, 50).map((stat: any, idx: number) => (
                      <tr key={idx} className="border-b border-gray-100 dark:border-neutral-800">
                        <td className="py-2 px-3 text-gray-900 dark:text-neutral-100">{stat.schemaname}</td>
                        <td className="py-2 px-3 text-gray-900 dark:text-neutral-100">{stat.tablename}</td>
                        <td className="py-2 px-3 text-right text-gray-900 dark:text-neutral-100">{stat.n_dead_tup?.toLocaleString() || '0'}</td>
                        <td className="py-2 px-3 text-right text-gray-900 dark:text-neutral-100">{stat.n_live_tup?.toLocaleString() || '0'}</td>
                        <td className="py-2 px-3 text-right">
                          <span className={clsx(
                            "px-2 py-1 rounded text-xs",
                            (stat.dead_tuple_pct || 0) > 20 ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400" :
                            (stat.dead_tuple_pct || 0) > 10 ? "bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400" :
                            "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                          )}>
                            {(stat.dead_tuple_pct || 0).toFixed(1)}%
                          </span>
                        </td>
                        <td className="py-2 px-3 text-gray-600 dark:text-neutral-400 text-xs">
                          {stat.last_vacuum ? new Date(stat.last_vacuum).toLocaleString() : 'Never'}
                        </td>
                        <td className="py-2 px-3 text-gray-600 dark:text-neutral-400 text-xs">
                          {stat.last_autovacuum ? new Date(stat.last_autovacuum).toLocaleString() : 'Never'}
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

      {/* WAL Management Tab */}
      {activeTab === 'wal' && (
        <div className="space-y-6">
          {/* Error Display */}
          {walError && (
            <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
              <div className="flex items-center gap-2 text-red-800 dark:text-red-200">
                <AlertTriangle className="h-5 w-5" />
                <span className="font-medium">Error loading WAL status</span>
              </div>
              <p className="mt-1 text-sm text-red-600 dark:text-red-300">
                {(walError as Error).message || 'Failed to fetch WAL status'}
              </p>
            </div>
          )}

          {/* WAL Summary Cards */}
          {walLoading ? (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {[1, 2, 3].map((i) => (
                <div key={i} className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
                  <div className="text-sm text-gray-600 dark:text-neutral-400">Loading...</div>
                  <div className="text-lg font-semibold text-gray-900 dark:text-neutral-100 mt-1">
                    <Loader2 className="h-5 w-5 animate-spin text-gray-400" />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
                <div className="text-sm text-gray-600 dark:text-neutral-400">Current WAL File</div>
                <div className="text-lg font-semibold text-gray-900 dark:text-neutral-100 mt-1 truncate">
                  {walSummary.current_wal_file || walStatus?.wal_size?.current_wal_file || 'N/A'}
                </div>
              </div>
              <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
                <div className="text-sm text-gray-600 dark:text-neutral-400">Total WAL Size</div>
                <div className="text-lg font-semibold text-gray-900 dark:text-neutral-100 mt-1">
                  {walSummary.total_wal_size || walStatus?.wal_statistics?.total_size || 'N/A'}
                </div>
              </div>
              <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
                <div className="text-sm text-gray-600 dark:text-neutral-400">WAL File Count</div>
                <div className="text-lg font-semibold text-gray-900 dark:text-neutral-100 mt-1">
                  {walSummary.wal_file_count ?? walStatus?.wal_statistics?.file_count ?? 0}
                </div>
              </div>
            </div>
          )}

          {/* Archive Status */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100">Archive Status</h4>
              <button
                onClick={() => setShowRetentionPolicyModal(true)}
                className="px-3 py-1.5 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors flex items-center gap-2"
              >
                <Settings className="h-4 w-4" />
                Retention Policy
              </button>
            </div>
            {archiveLoading ? (
              <div className="p-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-gray-400" />
              </div>
            ) : (
              <div className="space-y-4">
                <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                  <div>
                    <div className="text-xs text-gray-500 dark:text-neutral-400">Archive Enabled</div>
                    <div className="text-sm font-medium text-gray-900 dark:text-neutral-100 mt-1">
                      {archiveStatus?.archive_enabled ? (
                        <span className="text-green-600 dark:text-green-400">Yes</span>
                      ) : (
                        <span className="text-gray-500 dark:text-neutral-400">No</span>
                      )}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-gray-500 dark:text-neutral-400">Archived Count</div>
                    <div className="text-sm font-medium text-gray-900 dark:text-neutral-100 mt-1">
                      {archiveStats.archived_count?.toLocaleString() || '0'}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-gray-500 dark:text-neutral-400">Failed Count</div>
                    <div className="text-sm font-medium text-gray-900 dark:text-neutral-100 mt-1">
                      {archiveStats.failed_count?.toLocaleString() || '0'}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-gray-500 dark:text-neutral-400">Last Archived</div>
                    <div className="text-sm font-medium text-gray-900 dark:text-neutral-100 mt-1">
                      {archiveStats.last_archived_wal || 'N/A'}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* WAL Files */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100 mb-4">WAL Files</h4>
            {walFilesLoading ? (
              <div className="p-8 text-center">
                <Loader2 className="h-6 w-6 animate-spin mx-auto text-gray-400" />
              </div>
            ) : walFilesList.length === 0 ? (
              <p className="text-sm text-gray-500 dark:text-neutral-400">No WAL files found</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-200 dark:border-neutral-700">
                      <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">File Name</th>
                      <th className="text-right py-2 px-3 text-gray-700 dark:text-neutral-300">Size</th>
                      <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Modified</th>
                    </tr>
                  </thead>
                  <tbody>
                    {walFilesList.map((file: any, idx: number) => (
                      <tr key={idx} className="border-b border-gray-100 dark:border-neutral-800">
                        <td className="py-2 px-3 text-gray-900 dark:text-neutral-100 font-mono text-xs">{file.name}</td>
                        <td className="py-2 px-3 text-right text-gray-900 dark:text-neutral-100">{file.size_pretty || file.size}</td>
                        <td className="py-2 px-3 text-gray-600 dark:text-neutral-400 text-xs">
                          {file.modification ? new Date(file.modification).toLocaleString() : 'N/A'}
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

      {/* Vacuum Modal */}
      {showVacuumModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-2xl w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">Run Manual VACUUM</h3>
                <button
                  onClick={() => setShowVacuumModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Database *
                  </label>
                  <input
                    type="text"
                    value={vacuumForm.database}
                    onChange={(e) => setVacuumForm(prev => ({ ...prev, database: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    required
                  />
                </div>

                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Schema (optional)
                    </label>
                    <input
                      type="text"
                      value={vacuumForm.schema}
                      onChange={(e) => setVacuumForm(prev => ({ ...prev, schema: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Table (optional)
                    </label>
                    <input
                      type="text"
                      value={vacuumForm.table}
                      onChange={(e) => setVacuumForm(prev => ({ ...prev, table: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="full"
                      checked={vacuumForm.full}
                      onChange={(e) => setVacuumForm(prev => ({ ...prev, full: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="full" className="text-sm text-gray-700 dark:text-neutral-300">
                      VACUUM FULL (requires exclusive lock, reclaims space)
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="analyze"
                      checked={vacuumForm.analyze}
                      onChange={(e) => setVacuumForm(prev => ({ ...prev, analyze: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="analyze" className="text-sm text-gray-700 dark:text-neutral-300">
                      ANALYZE (update statistics)
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="verbose"
                      checked={vacuumForm.verbose}
                      onChange={(e) => setVacuumForm(prev => ({ ...prev, verbose: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="verbose" className="text-sm text-gray-700 dark:text-neutral-300">
                      VERBOSE (detailed output)
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="freeze"
                      checked={vacuumForm.freeze}
                      onChange={(e) => setVacuumForm(prev => ({ ...prev, freeze: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="freeze" className="text-sm text-gray-700 dark:text-neutral-300">
                      FREEZE (freeze tuple ages)
                    </label>
                  </div>
                </div>
              </div>

              <div className="flex gap-3 justify-end mt-6">
                <button
                  onClick={() => setShowVacuumModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    if (!vacuumForm.database) {
                      toast.error('Database is required');
                      return;
                    }
                    vacuumMutation.mutate(vacuumForm);
                  }}
                  disabled={vacuumMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {vacuumMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Running...
                    </>
                  ) : (
                    <>
                      <Play className="h-4 w-4" />
                      Run VACUUM
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Autovacuum Config Modal */}
      {showAutovacuumConfigModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-4xl w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">Autovacuum Configuration</h3>
                <button
                  onClick={() => setShowAutovacuumConfigModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div className="rounded-lg border border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/20 p-4">
                  <div className="flex items-start gap-3">
                    <Info className="h-5 w-5 text-amber-600 dark:text-amber-400 mt-0.5" />
                    <div className="text-sm text-amber-800 dark:text-amber-300">
                      <p className="font-medium mb-1">Configuration Notice</p>
                      <p>Autovacuum configuration requires superuser privileges. Some settings may require PostgreSQL server restart to take effect (marked with ⚠️).</p>
                    </div>
                  </div>
                </div>

                {autovacuumLoading ? (
                  <div className="p-8 text-center">
                    <Loader2 className="h-6 w-6 animate-spin mx-auto text-gray-400" />
                  </div>
                ) : (
                  <div className="space-y-4">
                    {/* Autovacuum Settings */}
                    <div>
                      <h4 className="text-sm font-semibold text-gray-700 dark:text-neutral-300 mb-3">Autovacuum Settings</h4>
                      <div className="space-y-3">
                        {autovacuumSettings.map((setting: any) => {
                          const requiresRestart = setting.context === 'postmaster' || setting.context === 'sighup';
                          const currentValue = autovacuumFormSettings[setting.name] || setting.setting || '';
                          const hasChanged = currentValue !== setting.setting;
                          
                          return (
                            <div key={setting.name} className="p-4 bg-gray-50 dark:bg-neutral-900 rounded-lg border border-gray-200 dark:border-neutral-700">
                              <div className="flex items-start justify-between mb-2">
                                <div className="flex-1">
                                  <div className="flex items-center gap-2">
                                    <label className="text-sm font-medium text-gray-900 dark:text-neutral-100">
                                      {setting.name}
                                    </label>
                                    {requiresRestart && (
                                      <span className="px-2 py-0.5 text-xs bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 rounded">
                                        ⚠️ Restart Required
                                      </span>
                                    )}
                                    {hasChanged && (
                                      <span className="px-2 py-0.5 text-xs bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded">
                                        Modified
                                      </span>
                                    )}
                                  </div>
                                  <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">{setting.short_desc}</div>
                                </div>
                              </div>
                              <div className="mt-3 flex items-center gap-2">
                                <input
                                  type="text"
                                  value={currentValue}
                                  onChange={(e) => {
                                    setAutovacuumFormSettings(prev => ({
                                      ...prev,
                                      [setting.name]: e.target.value
                                    }));
                                  }}
                                  className="flex-1 px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-neutral-100"
                                  placeholder={setting.setting || ''}
                                />
                                {setting.unit && (
                                  <span className="text-sm text-gray-500 dark:text-neutral-400">{setting.unit}</span>
                                )}
                                {hasChanged && (
                                  <button
                                    onClick={() => {
                                      setAutovacuumFormSettings(prev => ({
                                        ...prev,
                                        [setting.name]: setting.setting || ''
                                      }));
                                    }}
                                    className="px-3 py-2 text-xs text-gray-600 hover:text-gray-800 dark:text-neutral-400 dark:hover:text-neutral-200"
                                    title="Reset to original value"
                                  >
                                    Reset
                                  </button>
                                )}
                              </div>
                              {setting.min_val && setting.max_val && (
                                <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">
                                  Range: {setting.min_val} - {setting.max_val}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>

                    {/* Vacuum Cost Settings */}
                    {autovacuumConfig?.vacuum_cost_settings && autovacuumConfig.vacuum_cost_settings.length > 0 && (
                      <div>
                        <h4 className="text-sm font-semibold text-gray-700 dark:text-neutral-300 mb-3">Vacuum Cost Settings</h4>
                        <div className="space-y-3">
                          {autovacuumConfig.vacuum_cost_settings.map((setting: any) => {
                            const requiresRestart = setting.context === 'postmaster' || setting.context === 'sighup';
                            const currentValue = autovacuumFormSettings[setting.name] || setting.setting || '';
                            const hasChanged = currentValue !== setting.setting;
                            
                            return (
                              <div key={setting.name} className="p-4 bg-gray-50 dark:bg-neutral-900 rounded-lg border border-gray-200 dark:border-neutral-700">
                                <div className="flex items-start justify-between mb-2">
                                  <div className="flex-1">
                                    <div className="flex items-center gap-2">
                                      <label className="text-sm font-medium text-gray-900 dark:text-neutral-100">
                                        {setting.name}
                                      </label>
                                      {requiresRestart && (
                                        <span className="px-2 py-0.5 text-xs bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 rounded">
                                          ⚠️ Restart Required
                                        </span>
                                      )}
                                      {hasChanged && (
                                        <span className="px-2 py-0.5 text-xs bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded">
                                          Modified
                                        </span>
                                      )}
                                    </div>
                                    <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">{setting.short_desc}</div>
                                  </div>
                                </div>
                                <div className="mt-3 flex items-center gap-2">
                                  <input
                                    type="text"
                                    value={currentValue}
                                    onChange={(e) => {
                                      setAutovacuumFormSettings(prev => ({
                                        ...prev,
                                        [setting.name]: e.target.value
                                      }));
                                    }}
                                    className="flex-1 px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-neutral-100"
                                    placeholder={setting.setting || ''}
                                  />
                                  {setting.unit && (
                                    <span className="text-sm text-gray-500 dark:text-neutral-400">{setting.unit}</span>
                                  )}
                                  {hasChanged && (
                                    <button
                                      onClick={() => {
                                        setAutovacuumFormSettings(prev => ({
                                          ...prev,
                                          [setting.name]: setting.setting || ''
                                        }));
                                      }}
                                      className="px-3 py-2 text-xs text-gray-600 hover:text-gray-800 dark:text-neutral-400 dark:hover:text-neutral-200"
                                      title="Reset to original value"
                                    >
                                      Reset
                                    </button>
                                  )}
                                </div>
                                {setting.min_val && setting.max_val && (
                                  <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">
                                    Range: {setting.min_val} - {setting.max_val}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="flex gap-3 justify-end mt-6 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => {
                    // Reset all to original values
                    const settings: Record<string, string> = {};
                    (autovacuumConfig?.autovacuum_settings || []).forEach((setting: any) => {
                      settings[setting.name] = setting.setting || '';
                    });
                    (autovacuumConfig?.vacuum_cost_settings || []).forEach((setting: any) => {
                      settings[setting.name] = setting.setting || '';
                    });
                    setAutovacuumFormSettings(settings);
                  }}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Reset All
                </button>
                <button
                  onClick={() => setShowAutovacuumConfigModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    // Only send changed settings
                    const changedSettings: Record<string, any> = {};
                    Object.keys(autovacuumFormSettings).forEach(key => {
                      const originalSetting = [...(autovacuumConfig?.autovacuum_settings || []), ...(autovacuumConfig?.vacuum_cost_settings || [])]
                        .find((s: any) => s.name === key);
                      if (originalSetting && autovacuumFormSettings[key] !== originalSetting.setting) {
                        changedSettings[key] = autovacuumFormSettings[key];
                      }
                    });
                    
                    if (Object.keys(changedSettings).length === 0) {
                      toast.info('No changes to save');
                      return;
                    }
                    
                    updateAutovacuumMutation.mutate(changedSettings);
                  }}
                  disabled={updateAutovacuumMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {updateAutovacuumMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Saving...
                    </>
                  ) : (
                    <>
                      <Settings className="h-4 w-4" />
                      Save Changes
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Table Optimization Tab (MySQL) */}
      {activeTab === 'optimize' && isMySQL && (
        <div className="space-y-6">
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center justify-between mb-4">
              <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100">MySQL Table Optimization</h4>
            </div>
            <div className="space-y-4">
              <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                <div className="flex items-start gap-3">
                  <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                  <div className="flex-1">
                    <p className="text-sm text-blue-800 dark:text-blue-300">
                      <strong>MySQL Table Optimization:</strong> Use this section to optimize MySQL tables using ANALYZE TABLE and OPTIMIZE TABLE commands.
                      These operations help update table statistics and reclaim unused space.
                    </p>
                    <p className="text-xs text-blue-700 dark:text-blue-400 mt-2">
                      <strong>ANALYZE TABLE:</strong> Updates table statistics used by the query optimizer.
                    </p>
                    <p className="text-xs text-blue-700 dark:text-blue-400">
                      <strong>OPTIMIZE TABLE:</strong> Reorganizes the physical storage of table data and associated index data to reduce storage space and improve I/O efficiency.
                    </p>
                  </div>
                </div>
              </div>
              
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <button
                  onClick={() => {
                    setOptimizeOperation('analyze');
                    setShowOptimizeModal(true);
                  }}
                  className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700 hover:bg-gray-50 dark:hover:bg-neutral-700 transition-colors text-left"
                >
                  <div className="flex items-center gap-3">
                    <BarChart3 className="h-6 w-6 text-blue-500" />
                    <div>
                      <div className="font-medium text-gray-900 dark:text-white">ANALYZE TABLE</div>
                      <div className="text-sm text-gray-500 dark:text-neutral-400">Update table statistics</div>
                    </div>
                  </div>
                </button>
                
                <button
                  onClick={() => {
                    setOptimizeOperation('optimize');
                    setShowOptimizeModal(true);
                  }}
                  className="p-4 rounded-lg border border-gray-200 dark:border-neutral-700 hover:bg-gray-50 dark:hover:bg-neutral-700 transition-colors text-left"
                >
                  <div className="flex items-center gap-3">
                    <TrendingUp className="h-6 w-6 text-green-500" />
                    <div>
                      <div className="font-medium text-gray-900 dark:text-white">OPTIMIZE TABLE</div>
                      <div className="text-sm text-gray-500 dark:text-neutral-400">Reorganize table storage</div>
                    </div>
                  </div>
                </button>
              </div>

              <div className="mt-6 rounded-lg border border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-900/50 p-4">
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  <strong>Note:</strong> For index maintenance operations (CREATE INDEX, DROP INDEX, REINDEX), use <strong>Manage → Database &amp; Users → Index Management</strong>.
                </p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Table Optimization Modal (MySQL) */}
      {showOptimizeModal && isMySQL && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-2xl w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">
                  {optimizeOperation === 'analyze' ? 'ANALYZE TABLE' : 'OPTIMIZE TABLE'}
                </h3>
                <button
                  onClick={() => {
                    setShowOptimizeModal(false);
                    setOptimizeTableName('');
                  }}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
                  <div className="flex items-start gap-3">
                    <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                    <div className="text-sm text-blue-800 dark:text-blue-300">
                      {optimizeOperation === 'analyze' ? (
                        <p><strong>ANALYZE TABLE</strong> updates table statistics used by the MySQL query optimizer. This helps improve query performance by providing accurate statistics for the optimizer to make better decisions.</p>
                      ) : (
                        <p><strong>OPTIMIZE TABLE</strong> reorganizes the physical storage of table data and associated index data. This can reduce storage space and improve I/O efficiency, especially after deleting a large amount of data.</p>
                      )}
                    </div>
                  </div>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Database
                  </label>
                    <input
                      type="text"
                      value={selectedDatabase}
                      onChange={(e) => {
                        setSelectedDatabase(e.target.value);
                        setOptimizeTableName(''); // Reset table selection when database changes
                      }}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-neutral-100"
                      placeholder="mysql"
                    />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Table Name <span className="text-red-500">*</span>
                  </label>
                  {tablesLoading ? (
                    <div className="flex items-center gap-2 px-3 py-2 text-sm text-gray-500 dark:text-neutral-400">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Loading tables...
                    </div>
                  ) : (
                    <select
                      value={optimizeTableName}
                      onChange={(e) => setOptimizeTableName(e.target.value)}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-neutral-100"
                    >
                      <option value="">-- Select Table --</option>
                      {tablesData?.tables?.map((table: any) => (
                        <option key={table.name} value={table.name}>
                          {table.name} {table.size_mb ? `(${table.size_mb} MB)` : ''}
                        </option>
                      ))}
                    </select>
                  )}
                  {!tablesLoading && tablesData?.tables?.length === 0 && (
                    <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                      No tables found in database "{selectedDatabase}"
                    </p>
                  )}
                </div>

                <div className="flex gap-3 justify-end pt-4 border-t border-gray-200 dark:border-neutral-700">
                  <button
                    onClick={() => {
                      setShowOptimizeModal(false);
                      setOptimizeTableName('');
                    }}
                    className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={() => {
                      if (!optimizeTableName) {
                        toast.error('Please select a table');
                        return;
                      }
                      optimizeTableMutation.mutate({
                        operation: optimizeOperation,
                        database: selectedDatabase,
                        table_name: optimizeTableName,
                      });
                    }}
                    disabled={optimizeTableMutation.isPending || !optimizeTableName}
                    className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                  >
                    {optimizeTableMutation.isPending ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Running...
                      </>
                    ) : (
                      <>
                        <Play className="h-4 w-4" />
                        Run {optimizeOperation.toUpperCase()} TABLE
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Retention Policy Modal */}
      {showRetentionPolicyModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-4xl w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">WAL Retention Policy</h3>
                <button
                  onClick={() => setShowRetentionPolicyModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div className="rounded-lg border border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/20 p-4">
                  <div className="flex items-start gap-3">
                    <Info className="h-5 w-5 text-amber-600 dark:text-amber-400 mt-0.5" />
                    <div className="text-sm text-amber-800 dark:text-amber-300">
                      <p className="font-medium mb-1">Configuration Notice</p>
                      <p>WAL retention policy settings require superuser privileges. Some settings may require PostgreSQL server restart to take effect (marked with ⚠️).</p>
                    </div>
                  </div>
                </div>

                {retentionLoading ? (
                  <div className="p-8 text-center">
                    <Loader2 className="h-6 w-6 animate-spin mx-auto text-gray-400" />
                  </div>
                ) : (
                  <div className="space-y-3">
                    {retentionSettings.map((setting: any) => {
                      const requiresRestart = setting.context === 'postmaster' || setting.context === 'sighup';
                      const currentValue = retentionFormSettings[setting.name] || setting.setting || '';
                      const hasChanged = currentValue !== setting.setting;
                      
                      return (
                        <div key={setting.name} className="p-4 bg-gray-50 dark:bg-neutral-900 rounded-lg border border-gray-200 dark:border-neutral-700">
                          <div className="flex items-start justify-between mb-2">
                            <div className="flex-1">
                              <div className="flex items-center gap-2">
                                <label className="text-sm font-medium text-gray-900 dark:text-neutral-100">
                                  {setting.name}
                                </label>
                                {requiresRestart && (
                                  <span className="px-2 py-0.5 text-xs bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400 rounded">
                                    ⚠️ Restart Required
                                  </span>
                                )}
                                {hasChanged && (
                                  <span className="px-2 py-0.5 text-xs bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded">
                                    Modified
                                  </span>
                                )}
                              </div>
                              <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">{setting.short_desc}</div>
                            </div>
                          </div>
                          <div className="mt-3 flex items-center gap-2">
                            <input
                              type="text"
                              value={currentValue}
                              onChange={(e) => {
                                setRetentionFormSettings(prev => ({
                                  ...prev,
                                  [setting.name]: e.target.value
                                }));
                              }}
                              className="flex-1 px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-neutral-100"
                              placeholder={setting.setting || ''}
                            />
                            {setting.unit && (
                              <span className="text-sm text-gray-500 dark:text-neutral-400">{setting.unit}</span>
                            )}
                            {hasChanged && (
                              <button
                                onClick={() => {
                                  setRetentionFormSettings(prev => ({
                                    ...prev,
                                    [setting.name]: setting.setting || ''
                                  }));
                                }}
                                className="px-3 py-2 text-xs text-gray-600 hover:text-gray-800 dark:text-neutral-400 dark:hover:text-neutral-200"
                                title="Reset to original value"
                              >
                                Reset
                              </button>
                            )}
                          </div>
                          {setting.min_val && setting.max_val && (
                            <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">
                              Range: {setting.min_val} - {setting.max_val}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              <div className="flex gap-3 justify-end mt-6 pt-4 border-t border-gray-200 dark:border-neutral-700">
                <button
                  onClick={() => {
                    // Reset all to original values
                    const settings: Record<string, string> = {};
                    (retentionPolicy?.retention_settings || []).forEach((setting: any) => {
                      settings[setting.name] = setting.setting || '';
                    });
                    setRetentionFormSettings(settings);
                  }}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Reset All
                </button>
                <button
                  onClick={() => setShowRetentionPolicyModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    // Only send changed settings
                    const changedSettings: Record<string, any> = {};
                    Object.keys(retentionFormSettings).forEach(key => {
                      const originalSetting = (retentionPolicy?.retention_settings || [])
                        .find((s: any) => s.name === key);
                      if (originalSetting && retentionFormSettings[key] !== originalSetting.setting) {
                        changedSettings[key] = retentionFormSettings[key];
                      }
                    });
                    
                    if (Object.keys(changedSettings).length === 0) {
                      toast.info('No changes to save');
                      return;
                    }
                    
                    updateRetentionMutation.mutate(changedSettings);
                  }}
                  disabled={updateRetentionMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {updateRetentionMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Saving...
                    </>
                  ) : (
                    <>
                      <Settings className="h-4 w-4" />
                      Save Changes
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

