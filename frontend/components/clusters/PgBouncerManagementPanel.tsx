"use client";

import { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  Users, RefreshCw, Loader2, AlertCircle, Plus, Trash2, 
  Key, Copy, Eye, EyeOff, Server, Activity, Settings,
  Play, Pause, RotateCcw, CheckCircle2, XCircle, Shield,
  Database, Clock, Zap, Sparkles, TrendingUp, AlertTriangle,
  ArrowRight, Download, ChevronDown, ChevronUp
} from 'lucide-react';
import { toast } from 'react-toastify';

interface PgBouncerManagementPanelProps {
  clusterId: string;
}

interface PgBouncerUser {
  username: string;
  password_hash: string;
  auth_type: string;
  is_admin?: boolean;
}

interface PoolStats {
  database: string;
  user: string;
  cl_active: number;
  cl_waiting: number;
  sv_active: number;
  sv_idle: number;
  sv_used: number;
  sv_tested: number;
  sv_login: number;
  maxwait: number;
  pool_mode: string;
}

interface PgBouncerStats {
  cluster_id: string;
  pgbouncer_node: string;
  timestamp: string;
  pools: PoolStats[];
  database_stats: any[];
  total_clients: number;
  total_servers: number;
  summary: {
    total_client_active: number;
    total_client_waiting: number;
    total_server_active: number;
    total_server_idle: number;
    total_server_connections: number;
  };
}

interface ServiceStatus {
  status: string;
  is_running: boolean;
  pid: number | null;
  version: string;
  uptime: string | null;
  recent_logs: string[];
}

interface TuningRecommendation {
  parameter: string;
  current_value: string;
  recommended_value: string;
  reason: string;
  impact: string;
  category: string;
  risk_level: string;
}

interface LoadMetrics {
  avg_client_active: number;
  max_client_active: number;
  avg_client_waiting: number;
  max_client_waiting: number;
  avg_server_active: number;
  max_server_active: number;
  avg_server_idle: number;
  avg_query_time_us: number;
  avg_xact_time_us: number;
  total_xact_count: number;
  total_query_count: number;
  pool_utilization_percent: number;
  peak_utilization_percent: number;
  waiting_ratio: number;
  period_hours: number;
}

interface AITuningResponse {
  cluster_id: string;
  pgbouncer_node: string;
  analyzed_at: string;
  current_config: any;
  load_metrics: LoadMetrics;
  workload_classification: string;
  recommendations: TuningRecommendation[];
  summary: string;
  estimated_improvement: string;
  apply_script: string;
}

interface ConfigParameter {
  name: string;
  current_value: string;
  default_value: string;
  type: string;
  description: string;
  min?: number;
  max?: number;
  values?: string[];
}

interface ConfigParametersResponse {
  cluster_id: string;
  pgbouncer_node: string;
  parameters: ConfigParameter[];
  databases: Record<string, string>;
}

interface ConfigBackup {
  filename: string;
  timestamp: string;
  size: string;
  date: string;
}

export function PgBouncerManagementPanel({ clusterId }: PgBouncerManagementPanelProps) {
  const [activeTab, setActiveTab] = useState<'users' | 'stats' | 'config' | 'service'>('users');
  const [showCreateUser, setShowCreateUser] = useState(false);
  const [newUser, setNewUser] = useState({ username: '', password: '', auth_type: 'scram-sha-256' });
  const [showPasswords, setShowPasswords] = useState<Record<string, boolean>>({});
  const [createdPassword, setCreatedPassword] = useState<string | null>(null);
  const [showAITuning, setShowAITuning] = useState(false);
  const [tuningHours, setTuningHours] = useState(24);
  const [showApplyScript, setShowApplyScript] = useState(false);
  
  // Config editor state
  const [showConfigEditor, setShowConfigEditor] = useState(false);
  const [editedParams, setEditedParams] = useState<Record<string, string>>({});
  const [showAddPool, setShowAddPool] = useState(false);
  const [newPool, setNewPool] = useState({ name: '', host: '', port: '5432', dbname: '', auth_user: '', pool_size: '', pool_mode: '' });
  const [showBackups, setShowBackups] = useState(false);
  const [configFilter, setConfigFilter] = useState<'all' | 'pool' | 'connection' | 'timeout' | 'logging'>('all');
  
  const queryClient = useQueryClient();

  // Check if cluster is PostgreSQL
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  const isPostgres = clusterData?.engine?.toLowerCase().includes('postgres') || 
                     clusterData?.engine?.toLowerCase().includes('timescale');

  // Fetch users
  const { data: users, isLoading: usersLoading, error: usersError, refetch: refetchUsers } = useQuery<PgBouncerUser[]>({
    queryKey: ['pgbouncer-users', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/users`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch users');
      }
      return res.json();
    },
    enabled: isPostgres && activeTab === 'users',
  });

  // Fetch stats
  const { data: stats, isLoading: statsLoading, refetch: refetchStats } = useQuery<PgBouncerStats>({
    queryKey: ['pgbouncer-stats', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/stats`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch stats');
      }
      return res.json();
    },
    enabled: isPostgres && activeTab === 'stats',
    refetchInterval: 10000, // Refresh every 10 seconds
  });

  // Fetch service status
  const { data: serviceStatus, isLoading: serviceLoading, refetch: refetchService } = useQuery<ServiceStatus>({
    queryKey: ['pgbouncer-service', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/service-status`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch service status');
      }
      return res.json();
    },
    enabled: isPostgres && activeTab === 'service',
    refetchInterval: 5000,
  });

  // Fetch config
  const { data: config, isLoading: configLoading } = useQuery({
    queryKey: ['pgbouncer-config', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch config');
      }
      return res.json();
    },
    enabled: isPostgres && activeTab === 'config',
  });

  // Fetch AI tuning recommendations
  const { data: aiTuning, isLoading: aiTuningLoading, error: aiTuningError, refetch: refetchAITuning } = useQuery<AITuningResponse>({
    queryKey: ['pgbouncer-ai-tuning', clusterId, tuningHours],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/ai-tuning?hours=${tuningHours}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to get AI tuning');
      }
      return res.json();
    },
    enabled: isPostgres && activeTab === 'config' && showAITuning,
    staleTime: 300000, // 5 minutes
  });

  // Apply recommendation mutation
  const applyRecommendationMutation = useMutation({
    mutationFn: async ({ parameter, value }: { parameter: string; value: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/apply-recommendation`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ parameter, value }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to apply recommendation');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Recommendation applied successfully');
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-ai-tuning', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config-params', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to apply recommendation');
    },
  });

  // Fetch config parameters for editor
  const { data: configParams, isLoading: configParamsLoading, refetch: refetchConfigParams } = useQuery<ConfigParametersResponse>({
    queryKey: ['pgbouncer-config-params', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/parameters`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to get parameters');
      }
      return res.json();
    },
    enabled: isPostgres && activeTab === 'config' && showConfigEditor,
  });

  // Fetch config backups
  const { data: configBackups, isLoading: backupsLoading, refetch: refetchBackups } = useQuery<{ backups: ConfigBackup[] }>({
    queryKey: ['pgbouncer-config-backups', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/backups`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to list backups');
      }
      return res.json();
    },
    enabled: isPostgres && activeTab === 'config' && showBackups,
  });

  // Update config parameters mutation
  const updateConfigMutation = useMutation({
    mutationFn: async (params: Record<string, string>) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/parameters`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ parameters: params, auto_reload: true }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to update config');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Configuration updated successfully');
      setEditedParams({});
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config-params', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to update configuration');
    },
  });

  // Add database pool mutation
  const addPoolMutation = useMutation({
    mutationFn: async (poolData: typeof newPool) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/databases`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: poolData.name,
          host: poolData.host,
          port: parseInt(poolData.port) || 5432,
          dbname: poolData.dbname,
          auth_user: poolData.auth_user || undefined,
          pool_size: poolData.pool_size ? parseInt(poolData.pool_size) : undefined,
          pool_mode: poolData.pool_mode || undefined,
        }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to add pool');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Database pool added successfully');
      setShowAddPool(false);
      setNewPool({ name: '', host: '', port: '5432', dbname: '', auth_user: '', pool_size: '', pool_mode: '' });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config-params', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to add database pool');
    },
  });

  // Delete database pool mutation
  const deletePoolMutation = useMutation({
    mutationFn: async (poolName: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/databases/${poolName}`, {
        method: 'DELETE',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to delete pool');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Database pool deleted');
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config-params', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to delete database pool');
    },
  });

  // Restore backup mutation
  const restoreBackupMutation = useMutation({
    mutationFn: async (timestamp: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/config/restore/${timestamp}`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to restore backup');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Backup restored successfully');
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config-params', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-config-backups', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to restore backup');
    },
  });

  // Filter parameters by category
  const getFilteredParams = (params: ConfigParameter[]) => {
    if (configFilter === 'all') return params;
    const categoryMap: Record<string, string[]> = {
      pool: ['default_pool_size', 'min_pool_size', 'reserve_pool_size', 'reserve_pool_timeout', 'pool_mode'],
      connection: ['max_client_conn', 'max_db_connections', 'max_user_connections'],
      timeout: ['query_timeout', 'query_wait_timeout', 'client_idle_timeout', 'client_login_timeout', 'server_connect_timeout', 'server_idle_timeout', 'server_login_retry', 'server_lifetime', 'server_check_delay'],
      logging: ['log_connections', 'log_disconnections', 'log_pooler_errors', 'log_stats', 'stats_period'],
    };
    return params.filter(p => categoryMap[configFilter]?.includes(p.name));
  };

  // Create user mutation
  const createUserMutation = useMutation({
    mutationFn: async (userData: { username: string; password?: string; auth_type: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/users`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(userData),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to create user');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(`User '${data.username}' created successfully`);
      setCreatedPassword(data.password);
      setShowCreateUser(false);
      setNewUser({ username: '', password: '', auth_type: 'scram-sha-256' });
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-users', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to create user');
    },
  });

  // Delete user mutation
  const deleteUserMutation = useMutation({
    mutationFn: async (username: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/users/${username}`, {
        method: 'DELETE',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to delete user');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'User deleted successfully');
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-users', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to delete user');
    },
  });

  // Rotate password mutation
  const rotatePasswordMutation = useMutation({
    mutationFn: async (username: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/users/${username}/rotate-password`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to rotate password');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(`Password rotated for '${data.username}'`);
      setCreatedPassword(data.password);
      queryClient.invalidateQueries({ queryKey: ['pgbouncer-users', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to rotate password');
    },
  });

  // Reload PgBouncer mutation
  const reloadMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/reload`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to reload');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('PgBouncer configuration reloaded');
      refetchStats();
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to reload');
    },
  });

  // Restart PgBouncer mutation
  const restartMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/restart`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to restart');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('PgBouncer restarted');
      refetchService();
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to restart');
    },
  });

  // Pause mutation
  const pauseMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/pause`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to pause');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('PgBouncer paused');
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to pause');
    },
  });

  // Resume mutation
  const resumeMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/pgbouncer/resume`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to resume');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('PgBouncer resumed');
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to resume');
    },
  });

  const copyToClipboard = (text: string, label: string) => {
    navigator.clipboard.writeText(text);
    toast.success(`${label} copied to clipboard`);
  };

  if (!isPostgres) {
    return (
      <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-4 dark:border-yellow-900 dark:bg-yellow-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-yellow-600" />
          <p className="text-sm text-yellow-800 dark:text-yellow-300">
            PgBouncer management is only available for PostgreSQL clusters.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Shield className="h-5 w-5 text-blue-500" />
            PgBouncer Management
          </h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Manage connection pooling users, pools, and configuration
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => reloadMutation.mutate()}
            disabled={reloadMutation.isPending}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {reloadMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            Reload Config
          </button>
        </div>
      </div>

      {/* Created Password Alert */}
      {createdPassword && (
        <div className="rounded-lg border border-green-200 bg-green-50 p-4 dark:border-green-900 dark:bg-green-950/20">
          <div className="flex items-start justify-between">
            <div>
              <p className="text-sm font-medium text-green-800 dark:text-green-300">
                New Password Generated
              </p>
              <p className="text-xs text-green-600 dark:text-green-400 mt-1">
                Save this password now - it won't be shown again!
              </p>
              <code className="mt-2 block rounded bg-green-100 px-3 py-2 font-mono text-sm text-green-900 dark:bg-green-900 dark:text-green-100">
                {createdPassword}
              </code>
            </div>
            <div className="flex gap-2">
              <button
                onClick={() => copyToClipboard(createdPassword, 'Password')}
                className="rounded p-1 hover:bg-green-200 dark:hover:bg-green-800"
              >
                <Copy className="h-4 w-4 text-green-700 dark:text-green-300" />
              </button>
              <button
                onClick={() => setCreatedPassword(null)}
                className="rounded p-1 hover:bg-green-200 dark:hover:bg-green-800"
              >
                <XCircle className="h-4 w-4 text-green-700 dark:text-green-300" />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="-mb-px flex space-x-4">
          {[
            { id: 'users', label: 'Users', icon: Users },
            { id: 'stats', label: 'Statistics', icon: Activity },
            { id: 'config', label: 'Configuration', icon: Settings },
            { id: 'service', label: 'Service', icon: Server },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium ${
                activeTab === tab.id
                  ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {/* Users Tab */}
      {activeTab === 'users' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h4 className="font-medium text-gray-900 dark:text-white">PgBouncer Users</h4>
            <button
              onClick={() => setShowCreateUser(true)}
              className="flex items-center gap-2 rounded-lg bg-green-600 px-3 py-2 text-sm font-medium text-white hover:bg-green-700"
            >
              <Plus className="h-4 w-4" />
              Add User
            </button>
          </div>

          {/* Create User Form */}
          {showCreateUser && (
            <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <h5 className="font-medium text-gray-900 dark:text-white mb-4">Create New User</h5>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Username
                  </label>
                  <input
                    type="text"
                    value={newUser.username}
                    onChange={(e) => setNewUser({ ...newUser, username: e.target.value })}
                    placeholder="app_user"
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-900"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Password (optional)
                  </label>
                  <input
                    type="password"
                    value={newUser.password}
                    onChange={(e) => setNewUser({ ...newUser, password: e.target.value })}
                    placeholder="Auto-generate if empty"
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-900"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Auth Type
                  </label>
                  <select
                    value={newUser.auth_type}
                    onChange={(e) => setNewUser({ ...newUser, auth_type: e.target.value })}
                    className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-900"
                  >
                    <option value="scram-sha-256">SCRAM-SHA-256 (Recommended)</option>
                    <option value="md5">MD5</option>
                  </select>
                </div>
              </div>
              <div className="flex justify-end gap-2 mt-4">
                <button
                  onClick={() => setShowCreateUser(false)}
                  className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium hover:bg-gray-50 dark:border-neutral-600 dark:hover:bg-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={() => createUserMutation.mutate({
                    username: newUser.username,
                    password: newUser.password || undefined,
                    auth_type: newUser.auth_type
                  })}
                  disabled={!newUser.username || createUserMutation.isPending}
                  className="flex items-center gap-2 rounded-lg bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700 disabled:opacity-50"
                >
                  {createUserMutation.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
                  Create User
                </button>
              </div>
            </div>
          )}

          {/* Users List */}
          {usersLoading ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-600 dark:text-gray-400">Loading users...</span>
            </div>
          ) : usersError ? (
            <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
              <div className="flex items-center gap-2">
                <AlertCircle className="h-5 w-5 text-red-600" />
                <p className="text-sm text-red-800 dark:text-red-300">
                  {usersError instanceof Error ? usersError.message : 'Failed to load users'}
                </p>
                <button onClick={() => refetchUsers()} className="ml-auto text-red-700 hover:underline text-sm">
                  Retry
                </button>
              </div>
            </div>
          ) : (
            <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-gray-50 dark:bg-neutral-900">
                    <tr>
                      <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Username</th>
                      <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Auth Type</th>
                      <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Password Hash</th>
                      <th className="px-4 py-3 text-right text-xs font-medium text-gray-500">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 dark:divide-neutral-700">
                    {users && users.length > 0 ? (
                      users.map((user) => (
                        <tr key={user.username} className="hover:bg-gray-50 dark:hover:bg-neutral-900">
                          <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                            <div className="flex items-center gap-2">
                              <Users className="h-4 w-4 text-gray-400" />
                              {user.username}
                              {user.is_admin && (
                                <span className="px-2 py-0.5 text-xs rounded bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200">
                                  Admin
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-4 py-3 text-sm">
                            <span className={`px-2 py-1 rounded text-xs ${
                              user.auth_type === 'scram-sha-256'
                                ? 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200'
                                : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
                            }`}>
                              {user.auth_type.toUpperCase()}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-sm font-mono text-gray-500">
                            <div className="flex items-center gap-2">
                              {showPasswords[user.username] ? (
                                <span className="truncate max-w-[200px]">{user.password_hash}</span>
                              ) : (
                                <span>••••••••••••</span>
                              )}
                              <button
                                onClick={() => setShowPasswords({ ...showPasswords, [user.username]: !showPasswords[user.username] })}
                                className="text-gray-400 hover:text-gray-600"
                              >
                                {showPasswords[user.username] ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                              </button>
                            </div>
                          </td>
                          <td className="px-4 py-3 text-right">
                            <div className="flex items-center justify-end gap-2">
                              <button
                                onClick={() => rotatePasswordMutation.mutate(user.username)}
                                disabled={rotatePasswordMutation.isPending}
                                title="Rotate Password"
                                className="rounded p-1 text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-900/20"
                              >
                                <Key className="h-4 w-4" />
                              </button>
                              {!['postgres', 'replicator', 'pgbouncer'].includes(user.username) && (
                                <button
                                  onClick={() => {
                                    if (confirm(`Delete user '${user.username}'? This cannot be undone.`)) {
                                      deleteUserMutation.mutate(user.username);
                                    }
                                  }}
                                  disabled={deleteUserMutation.isPending}
                                  title="Delete User"
                                  className="rounded p-1 text-red-600 hover:bg-red-50 dark:hover:bg-red-900/20"
                                >
                                  <Trash2 className="h-4 w-4" />
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))
                    ) : (
                      <tr>
                        <td colSpan={4} className="px-4 py-8 text-center text-gray-500">
                          No users found
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Best Practices Info */}
          <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
            <h5 className="font-medium text-blue-800 dark:text-blue-200 mb-2">Best Practices</h5>
            <ul className="text-sm text-blue-700 dark:text-blue-300 space-y-1 list-disc list-inside">
              <li>Create separate users for each application</li>
              <li>Use SCRAM-SHA-256 authentication (more secure than MD5)</li>
              <li>Rotate passwords regularly using the key icon</li>
              <li>PgBouncer users are independent of PostgreSQL users</li>
            </ul>
          </div>
        </div>
      )}

      {/* Statistics Tab */}
      {activeTab === 'stats' && (
        <div className="space-y-4">
          {statsLoading ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-600 dark:text-gray-400">Loading statistics...</span>
            </div>
          ) : stats ? (
            <>
              {/* Summary Cards */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center justify-between">
                    <span className="text-sm text-gray-500">Active Clients</span>
                    <Users className="h-5 w-5 text-green-500" />
                  </div>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white mt-1">
                    {stats.summary?.total_client_active || 0}
                  </p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center justify-between">
                    <span className="text-sm text-gray-500">Waiting Clients</span>
                    <Clock className="h-5 w-5 text-yellow-500" />
                  </div>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white mt-1">
                    {stats.summary?.total_client_waiting || 0}
                  </p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center justify-between">
                    <span className="text-sm text-gray-500">Active Servers</span>
                    <Server className="h-5 w-5 text-blue-500" />
                  </div>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white mt-1">
                    {stats.summary?.total_server_active || 0}
                  </p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center justify-between">
                    <span className="text-sm text-gray-500">Idle Servers</span>
                    <Zap className="h-5 w-5 text-gray-500" />
                  </div>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white mt-1">
                    {stats.summary?.total_server_idle || 0}
                  </p>
                </div>
              </div>

              {/* Pool Details */}
              <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
                <div className="p-4 border-b border-gray-200 dark:border-neutral-700">
                  <h4 className="font-medium text-gray-900 dark:text-white">Pool Details</h4>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full">
                    <thead className="bg-gray-50 dark:bg-neutral-900">
                      <tr>
                        <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Database</th>
                        <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">User</th>
                        <th className="px-4 py-3 text-right text-xs font-medium text-gray-500">Cl Active</th>
                        <th className="px-4 py-3 text-right text-xs font-medium text-gray-500">Cl Waiting</th>
                        <th className="px-4 py-3 text-right text-xs font-medium text-gray-500">Sv Active</th>
                        <th className="px-4 py-3 text-right text-xs font-medium text-gray-500">Sv Idle</th>
                        <th className="px-4 py-3 text-right text-xs font-medium text-gray-500">Max Wait</th>
                        <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Mode</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-200 dark:divide-neutral-700">
                      {stats.pools && stats.pools.length > 0 ? (
                        stats.pools.map((pool, idx) => (
                          <tr key={idx} className="hover:bg-gray-50 dark:hover:bg-neutral-900">
                            <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                              <div className="flex items-center gap-2">
                                <Database className="h-4 w-4 text-gray-400" />
                                {pool.database}
                              </div>
                            </td>
                            <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">{pool.user}</td>
                            <td className="px-4 py-3 text-sm text-right font-mono text-green-600">{pool.cl_active}</td>
                            <td className="px-4 py-3 text-sm text-right font-mono text-yellow-600">{pool.cl_waiting}</td>
                            <td className="px-4 py-3 text-sm text-right font-mono text-blue-600">{pool.sv_active}</td>
                            <td className="px-4 py-3 text-sm text-right font-mono text-gray-600">{pool.sv_idle}</td>
                            <td className="px-4 py-3 text-sm text-right font-mono">{pool.maxwait.toFixed(2)}s</td>
                            <td className="px-4 py-3 text-sm">
                              <span className="px-2 py-1 rounded text-xs bg-gray-100 text-gray-800 dark:bg-neutral-700 dark:text-gray-200">
                                {pool.pool_mode || 'transaction'}
                              </span>
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={8} className="px-4 py-8 text-center text-gray-500">
                            No pool data available
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : (
            <div className="text-center py-8 text-gray-500">
              No statistics available
            </div>
          )}
        </div>
      )}

      {/* Configuration Tab */}
      {activeTab === 'config' && (
        <div className="space-y-4">
          {configLoading ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-600 dark:text-gray-400">Loading configuration...</span>
            </div>
          ) : config ? (
            <>
              {/* AI Tuning Section */}
              <div className="rounded-lg border border-purple-200 bg-gradient-to-r from-purple-50 to-blue-50 dark:border-purple-900 dark:from-purple-950/30 dark:to-blue-950/30">
                <div 
                  className="p-4 flex items-center justify-between cursor-pointer"
                  onClick={() => setShowAITuning(!showAITuning)}
                >
                  <div className="flex items-center gap-3">
                    <div className="p-2 rounded-lg bg-purple-100 dark:bg-purple-900">
                      <Sparkles className="h-5 w-5 text-purple-600 dark:text-purple-400" />
                    </div>
                    <div>
                      <h4 className="font-semibold text-gray-900 dark:text-white">AI-Powered Configuration Tuning</h4>
                      <p className="text-sm text-gray-600 dark:text-gray-400">
                        Analyze load history and get optimized configuration recommendations
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    {!showAITuning && (
                      <span className="px-3 py-1 rounded-full text-xs font-medium bg-purple-100 text-purple-700 dark:bg-purple-900 dark:text-purple-300">
                        Click to analyze
                      </span>
                    )}
                    {showAITuning ? <ChevronUp className="h-5 w-5 text-gray-500" /> : <ChevronDown className="h-5 w-5 text-gray-500" />}
                  </div>
                </div>

                {showAITuning && (
                  <div className="border-t border-purple-200 dark:border-purple-900 p-4 space-y-4">
                    {/* Analysis Period Selector */}
                    <div className="flex items-center gap-4">
                      <label className="text-sm text-gray-600 dark:text-gray-400">Analysis Period:</label>
                      <select
                        value={tuningHours}
                        onChange={(e) => setTuningHours(Number(e.target.value))}
                        className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                      >
                        <option value={6}>Last 6 hours</option>
                        <option value={12}>Last 12 hours</option>
                        <option value={24}>Last 24 hours</option>
                        <option value={48}>Last 48 hours</option>
                        <option value={72}>Last 72 hours</option>
                        <option value={168}>Last 7 days</option>
                      </select>
                      <button
                        onClick={() => refetchAITuning()}
                        disabled={aiTuningLoading}
                        className="flex items-center gap-2 rounded-lg bg-purple-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50"
                      >
                        {aiTuningLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
                        {aiTuningLoading ? 'Analyzing...' : 'Analyze'}
                      </button>
                    </div>

                    {aiTuningLoading && (
                      <div className="flex items-center justify-center py-8">
                        <Loader2 className="h-6 w-6 animate-spin text-purple-500" />
                        <span className="ml-2 text-gray-600 dark:text-gray-400">Analyzing load metrics and generating recommendations...</span>
                      </div>
                    )}

                    {aiTuningError && (
                      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
                        <p className="text-sm text-red-700 dark:text-red-300">
                          {aiTuningError instanceof Error ? aiTuningError.message : 'Failed to analyze'}
                        </p>
                      </div>
                    )}

                    {aiTuning && !aiTuningLoading && (
                      <div className="space-y-4">
                        {/* Load Metrics Summary */}
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                          <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                            <div className="text-xs text-gray-500">Workload</div>
                            <div className={`text-lg font-bold ${
                              aiTuning.workload_classification === 'very_high' ? 'text-red-600' :
                              aiTuning.workload_classification === 'high' ? 'text-orange-600' :
                              aiTuning.workload_classification === 'moderate' ? 'text-yellow-600' : 'text-green-600'
                            }`}>
                              {aiTuning.workload_classification.replace('_', ' ').toUpperCase()}
                            </div>
                          </div>
                          <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                            <div className="text-xs text-gray-500">Pool Utilization</div>
                            <div className="text-lg font-bold text-blue-600">{aiTuning.load_metrics.pool_utilization_percent.toFixed(1)}%</div>
                          </div>
                          <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                            <div className="text-xs text-gray-500">Avg Waiting</div>
                            <div className={`text-lg font-bold ${aiTuning.load_metrics.avg_client_waiting > 1 ? 'text-yellow-600' : 'text-green-600'}`}>
                              {aiTuning.load_metrics.avg_client_waiting.toFixed(1)}
                            </div>
                          </div>
                          <div className="rounded-lg bg-white p-3 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                            <div className="text-xs text-gray-500">Peak Clients</div>
                            <div className="text-lg font-bold text-gray-900 dark:text-white">{aiTuning.load_metrics.max_client_active.toFixed(0)}</div>
                          </div>
                        </div>

                        {/* AI Summary */}
                        <div className="rounded-lg bg-white p-4 dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                          <h5 className="font-medium text-gray-900 dark:text-white mb-2 flex items-center gap-2">
                            <Sparkles className="h-4 w-4 text-purple-500" />
                            AI Analysis
                          </h5>
                          <div className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">
                            {aiTuning.summary}
                          </div>
                          {aiTuning.estimated_improvement && (
                            <div className="mt-3 flex items-center gap-2 text-sm text-green-600 dark:text-green-400">
                              <TrendingUp className="h-4 w-4" />
                              {aiTuning.estimated_improvement}
                            </div>
                          )}
                        </div>

                        {/* Recommendations */}
                        {aiTuning.recommendations.length > 0 ? (
                          <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                            <div className="p-4 border-b border-gray-200 dark:border-neutral-700">
                              <h5 className="font-medium text-gray-900 dark:text-white">
                                Recommendations ({aiTuning.recommendations.length})
                              </h5>
                            </div>
                            <div className="divide-y divide-gray-200 dark:divide-neutral-700">
                              {aiTuning.recommendations.map((rec, idx) => (
                                <div key={idx} className="p-4">
                                  <div className="flex items-start justify-between">
                                    <div className="flex-1">
                                      <div className="flex items-center gap-2 mb-1">
                                        <span className="font-mono text-sm font-medium text-gray-900 dark:text-white">
                                          {rec.parameter}
                                        </span>
                                        <span className={`px-2 py-0.5 rounded text-xs ${
                                          rec.impact === 'high' ? 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200' :
                                          rec.impact === 'medium' ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200' :
                                          'bg-gray-100 text-gray-800 dark:bg-neutral-700 dark:text-gray-200'
                                        }`}>
                                          {rec.impact} impact
                                        </span>
                                        <span className={`px-2 py-0.5 rounded text-xs ${
                                          rec.risk_level === 'safe' ? 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200' :
                                          rec.risk_level === 'moderate' ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200' :
                                          'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200'
                                        }`}>
                                          {rec.risk_level}
                                        </span>
                                      </div>
                                      <div className="flex items-center gap-2 text-sm mb-2">
                                        <span className="text-gray-500">{rec.current_value}</span>
                                        <ArrowRight className="h-4 w-4 text-gray-400" />
                                        <span className="font-medium text-green-600 dark:text-green-400">{rec.recommended_value}</span>
                                      </div>
                                      <p className="text-sm text-gray-600 dark:text-gray-400">{rec.reason}</p>
                                    </div>
                                    <button
                                      onClick={() => {
                                        if (confirm(`Apply ${rec.parameter} = ${rec.recommended_value}? This will reload PgBouncer.`)) {
                                          applyRecommendationMutation.mutate({ 
                                            parameter: rec.parameter, 
                                            value: rec.recommended_value 
                                          });
                                        }
                                      }}
                                      disabled={applyRecommendationMutation.isPending}
                                      className="ml-4 flex items-center gap-1 px-3 py-1.5 rounded-lg text-sm bg-green-600 text-white hover:bg-green-700 disabled:opacity-50"
                                    >
                                      {applyRecommendationMutation.isPending ? (
                                        <Loader2 className="h-4 w-4 animate-spin" />
                                      ) : (
                                        <Play className="h-4 w-4" />
                                      )}
                                      Apply
                                    </button>
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        ) : (
                          <div className="rounded-lg bg-green-50 p-4 dark:bg-green-950/20 border border-green-200 dark:border-green-900">
                            <div className="flex items-center gap-2 text-green-700 dark:text-green-300">
                              <CheckCircle2 className="h-5 w-5" />
                              <span className="font-medium">Configuration is well-optimized!</span>
                            </div>
                            <p className="text-sm text-green-600 dark:text-green-400 mt-1">
                              No changes recommended based on current workload.
                            </p>
                          </div>
                        )}

                        {/* Apply Script */}
                        {aiTuning.apply_script && aiTuning.recommendations.length > 0 && (
                          <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                            <div 
                              className="p-4 flex items-center justify-between cursor-pointer"
                              onClick={() => setShowApplyScript(!showApplyScript)}
                            >
                              <div className="flex items-center gap-2">
                                <Download className="h-4 w-4 text-gray-500" />
                                <span className="font-medium text-gray-900 dark:text-white">Apply All (Shell Script)</span>
                              </div>
                              {showApplyScript ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                            </div>
                            {showApplyScript && (
                              <div className="border-t border-gray-200 dark:border-neutral-700 p-4">
                                <pre className="text-xs bg-gray-900 text-green-400 p-4 rounded-lg overflow-x-auto">
                                  {aiTuning.apply_script}
                                </pre>
                                <button
                                  onClick={() => {
                                    navigator.clipboard.writeText(aiTuning.apply_script);
                                    toast.success('Script copied to clipboard');
                                  }}
                                  className="mt-2 flex items-center gap-2 text-sm text-blue-600 hover:text-blue-700"
                                >
                                  <Copy className="h-4 w-4" />
                                  Copy Script
                                </button>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Configuration Editor Section */}
              <div className="rounded-lg border border-blue-200 bg-gradient-to-r from-blue-50 to-cyan-50 dark:border-blue-900 dark:from-blue-950/30 dark:to-cyan-950/30">
                <div 
                  className="p-4 flex items-center justify-between cursor-pointer"
                  onClick={() => setShowConfigEditor(!showConfigEditor)}
                >
                  <div className="flex items-center gap-3">
                    <div className="p-2 rounded-lg bg-blue-100 dark:bg-blue-900">
                      <Settings className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                    </div>
                    <div>
                      <h4 className="font-semibold text-gray-900 dark:text-white">Configuration Editor</h4>
                      <p className="text-sm text-gray-600 dark:text-gray-400">
                        Edit PgBouncer parameters and database pools
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    {!showConfigEditor && (
                      <span className="px-3 py-1 rounded-full text-xs font-medium bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-300">
                        Click to edit
                      </span>
                    )}
                    {showConfigEditor ? <ChevronUp className="h-5 w-5 text-gray-500" /> : <ChevronDown className="h-5 w-5 text-gray-500" />}
                  </div>
                </div>

                {showConfigEditor && (
                  <div className="border-t border-blue-200 dark:border-blue-900 p-4 space-y-4">
                    {/* Toolbar */}
                    <div className="flex items-center justify-between flex-wrap gap-3">
                      <div className="flex items-center gap-2">
                        <label className="text-sm text-gray-600 dark:text-gray-400">Filter:</label>
                        <select
                          value={configFilter}
                          onChange={(e) => setConfigFilter(e.target.value as any)}
                          className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                        >
                          <option value="all">All Parameters</option>
                          <option value="pool">Pool Settings</option>
                          <option value="connection">Connection Limits</option>
                          <option value="timeout">Timeouts</option>
                          <option value="logging">Logging</option>
                        </select>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => {
                            setShowBackups(!showBackups);
                            if (!showBackups) refetchBackups();
                          }}
                          className="flex items-center gap-2 px-3 py-1.5 text-sm rounded-lg border border-gray-300 bg-white hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-700 dark:hover:bg-neutral-600"
                        >
                          <RotateCcw className="h-4 w-4" />
                          Backups
                        </button>
                        <button
                          onClick={() => refetchConfigParams()}
                          disabled={configParamsLoading}
                          className="flex items-center gap-2 px-3 py-1.5 text-sm rounded-lg border border-gray-300 bg-white hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-700 dark:hover:bg-neutral-600"
                        >
                          <RefreshCw className={`h-4 w-4 ${configParamsLoading ? 'animate-spin' : ''}`} />
                          Refresh
                        </button>
                      </div>
                    </div>

                    {/* Backups Panel */}
                    {showBackups && (
                      <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700 p-4">
                        <h5 className="font-medium text-gray-900 dark:text-white mb-3">Configuration Backups</h5>
                        {backupsLoading ? (
                          <div className="flex items-center justify-center py-4">
                            <Loader2 className="h-5 w-5 animate-spin text-blue-500" />
                          </div>
                        ) : configBackups?.backups?.length ? (
                          <div className="space-y-2">
                            {configBackups.backups.map((backup) => (
                              <div key={backup.timestamp} className="flex items-center justify-between p-2 rounded bg-gray-50 dark:bg-neutral-900">
                                <div>
                                  <span className="font-mono text-sm text-gray-900 dark:text-white">{backup.timestamp}</span>
                                  <span className="ml-2 text-xs text-gray-500">{backup.date} ({backup.size})</span>
                                </div>
                                <button
                                  onClick={() => {
                                    if (confirm(`Restore configuration from backup ${backup.timestamp}?`)) {
                                      restoreBackupMutation.mutate(backup.timestamp);
                                    }
                                  }}
                                  disabled={restoreBackupMutation.isPending}
                                  className="px-2 py-1 text-xs rounded bg-yellow-100 text-yellow-800 hover:bg-yellow-200 dark:bg-yellow-900 dark:text-yellow-200"
                                >
                                  {restoreBackupMutation.isPending ? 'Restoring...' : 'Restore'}
                                </button>
                              </div>
                            ))}
                          </div>
                        ) : (
                          <p className="text-sm text-gray-500">No backups available</p>
                        )}
                      </div>
                    )}

                    {/* Parameters Table */}
                    {configParamsLoading ? (
                      <div className="flex items-center justify-center py-8">
                        <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
                        <span className="ml-2 text-gray-600 dark:text-gray-400">Loading parameters...</span>
                      </div>
                    ) : configParams ? (
                      <>
                        {/* Parameters Grid */}
                        <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                          <div className="p-3 border-b border-gray-200 dark:border-neutral-700 flex items-center justify-between">
                            <h5 className="font-medium text-gray-900 dark:text-white">Parameters</h5>
                            {Object.keys(editedParams).length > 0 && (
                              <div className="flex items-center gap-2">
                                <span className="text-sm text-yellow-600">{Object.keys(editedParams).length} changes pending</span>
                                <button
                                  onClick={() => setEditedParams({})}
                                  className="px-2 py-1 text-xs rounded border border-gray-300 hover:bg-gray-100 dark:border-neutral-600 dark:hover:bg-neutral-700"
                                >
                                  Discard
                                </button>
                                <button
                                  onClick={() => {
                                    if (confirm(`Apply ${Object.keys(editedParams).length} changes? PgBouncer will be reloaded.`)) {
                                      updateConfigMutation.mutate(editedParams);
                                    }
                                  }}
                                  disabled={updateConfigMutation.isPending}
                                  className="flex items-center gap-1 px-3 py-1 text-xs rounded bg-green-600 text-white hover:bg-green-700 disabled:opacity-50"
                                >
                                  {updateConfigMutation.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : <CheckCircle2 className="h-3 w-3" />}
                                  Apply Changes
                                </button>
                              </div>
                            )}
                          </div>
                          <div className="divide-y divide-gray-100 dark:divide-neutral-700 max-h-[400px] overflow-y-auto">
                            {getFilteredParams(configParams.parameters).map((param) => (
                              <div key={param.name} className="p-3 hover:bg-gray-50 dark:hover:bg-neutral-900">
                                <div className="flex items-start justify-between gap-4">
                                  <div className="flex-1 min-w-0">
                                    <div className="flex items-center gap-2">
                                      <span className="font-mono text-sm font-medium text-gray-900 dark:text-white">{param.name}</span>
                                      {editedParams[param.name] && (
                                        <span className="px-1.5 py-0.5 rounded text-xs bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200">
                                          modified
                                        </span>
                                      )}
                                    </div>
                                    <p className="text-xs text-gray-500 mt-0.5">{param.description}</p>
                                    {param.default_value && (
                                      <p className="text-xs text-gray-400 mt-0.5">Default: {param.default_value}</p>
                                    )}
                                  </div>
                                  <div className="flex-shrink-0 w-48">
                                    {param.type === 'enum' && param.values ? (
                                      <select
                                        value={editedParams[param.name] ?? param.current_value}
                                        onChange={(e) => {
                                          if (e.target.value === param.current_value) {
                                            const newEdited = { ...editedParams };
                                            delete newEdited[param.name];
                                            setEditedParams(newEdited);
                                          } else {
                                            setEditedParams({ ...editedParams, [param.name]: e.target.value });
                                          }
                                        }}
                                        className="w-full rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                      >
                                        {param.values.map((v) => (
                                          <option key={v} value={v}>{v}</option>
                                        ))}
                                      </select>
                                    ) : param.type === 'bool' ? (
                                      <select
                                        value={editedParams[param.name] ?? param.current_value}
                                        onChange={(e) => {
                                          if (e.target.value === param.current_value) {
                                            const newEdited = { ...editedParams };
                                            delete newEdited[param.name];
                                            setEditedParams(newEdited);
                                          } else {
                                            setEditedParams({ ...editedParams, [param.name]: e.target.value });
                                          }
                                        }}
                                        className="w-full rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                      >
                                        <option value="1">Yes (1)</option>
                                        <option value="0">No (0)</option>
                                      </select>
                                    ) : (
                                      <input
                                        type={param.type === 'int' || param.type === 'float' ? 'number' : 'text'}
                                        value={editedParams[param.name] ?? param.current_value}
                                        onChange={(e) => {
                                          if (e.target.value === param.current_value) {
                                            const newEdited = { ...editedParams };
                                            delete newEdited[param.name];
                                            setEditedParams(newEdited);
                                          } else {
                                            setEditedParams({ ...editedParams, [param.name]: e.target.value });
                                          }
                                        }}
                                        min={param.min}
                                        max={param.max}
                                        className="w-full rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                      />
                                    )}
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>

                        {/* Database Pools */}
                        <div className="rounded-lg bg-white dark:bg-neutral-800 border border-gray-200 dark:border-neutral-700">
                          <div className="p-3 border-b border-gray-200 dark:border-neutral-700 flex items-center justify-between">
                            <h5 className="font-medium text-gray-900 dark:text-white">Database Pools</h5>
                            <button
                              onClick={() => setShowAddPool(!showAddPool)}
                              className="flex items-center gap-1 px-2 py-1 text-xs rounded bg-blue-600 text-white hover:bg-blue-700"
                            >
                              <Plus className="h-3 w-3" />
                              Add Pool
                            </button>
                          </div>

                          {/* Add Pool Form */}
                          {showAddPool && (
                            <div className="p-4 border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-900">
                              <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                                <div>
                                  <label className="text-xs text-gray-500">Pool Name *</label>
                                  <input
                                    type="text"
                                    value={newPool.name}
                                    onChange={(e) => setNewPool({ ...newPool, name: e.target.value })}
                                    placeholder="mydb"
                                    className="w-full mt-1 rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                  />
                                </div>
                                <div>
                                  <label className="text-xs text-gray-500">Host *</label>
                                  <input
                                    type="text"
                                    value={newPool.host}
                                    onChange={(e) => setNewPool({ ...newPool, host: e.target.value })}
                                    placeholder="10.0.0.1"
                                    className="w-full mt-1 rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                  />
                                </div>
                                <div>
                                  <label className="text-xs text-gray-500">Port</label>
                                  <input
                                    type="number"
                                    value={newPool.port}
                                    onChange={(e) => setNewPool({ ...newPool, port: e.target.value })}
                                    placeholder="5432"
                                    className="w-full mt-1 rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                  />
                                </div>
                                <div>
                                  <label className="text-xs text-gray-500">Database Name *</label>
                                  <input
                                    type="text"
                                    value={newPool.dbname}
                                    onChange={(e) => setNewPool({ ...newPool, dbname: e.target.value })}
                                    placeholder="mydb"
                                    className="w-full mt-1 rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                  />
                                </div>
                                <div>
                                  <label className="text-xs text-gray-500">Pool Size (optional)</label>
                                  <input
                                    type="number"
                                    value={newPool.pool_size}
                                    onChange={(e) => setNewPool({ ...newPool, pool_size: e.target.value })}
                                    placeholder="default"
                                    className="w-full mt-1 rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                  />
                                </div>
                                <div>
                                  <label className="text-xs text-gray-500">Pool Mode (optional)</label>
                                  <select
                                    value={newPool.pool_mode}
                                    onChange={(e) => setNewPool({ ...newPool, pool_mode: e.target.value })}
                                    className="w-full mt-1 rounded border border-gray-300 px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800"
                                  >
                                    <option value="">Default</option>
                                    <option value="session">session</option>
                                    <option value="transaction">transaction</option>
                                    <option value="statement">statement</option>
                                  </select>
                                </div>
                              </div>
                              <div className="mt-3 flex items-center gap-2">
                                <button
                                  onClick={() => addPoolMutation.mutate(newPool)}
                                  disabled={!newPool.name || !newPool.host || !newPool.dbname || addPoolMutation.isPending}
                                  className="flex items-center gap-1 px-3 py-1.5 text-sm rounded bg-green-600 text-white hover:bg-green-700 disabled:opacity-50"
                                >
                                  {addPoolMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
                                  Add Pool
                                </button>
                                <button
                                  onClick={() => {
                                    setShowAddPool(false);
                                    setNewPool({ name: '', host: '', port: '5432', dbname: '', auth_user: '', pool_size: '', pool_mode: '' });
                                  }}
                                  className="px-3 py-1.5 text-sm rounded border border-gray-300 hover:bg-gray-100 dark:border-neutral-600 dark:hover:bg-neutral-700"
                                >
                                  Cancel
                                </button>
                              </div>
                            </div>
                          )}

                          {/* Pool List */}
                          <div className="divide-y divide-gray-100 dark:divide-neutral-700">
                            {Object.entries(configParams.databases || {}).length > 0 ? (
                              Object.entries(configParams.databases).map(([name, connStr]) => (
                                <div key={name} className="p-3 flex items-center justify-between hover:bg-gray-50 dark:hover:bg-neutral-900">
                                  <div className="flex-1 min-w-0">
                                    <div className="flex items-center gap-2">
                                      <Database className="h-4 w-4 text-gray-400" />
                                      <span className="font-medium text-gray-900 dark:text-white">{name}</span>
                                    </div>
                                    <code className="text-xs text-gray-500 truncate block mt-1">{String(connStr)}</code>
                                  </div>
                                  <button
                                    onClick={() => {
                                      if (confirm(`Delete database pool '${name}'? This cannot be undone.`)) {
                                        deletePoolMutation.mutate(name);
                                      }
                                    }}
                                    disabled={deletePoolMutation.isPending}
                                    className="ml-2 p-1.5 rounded text-red-600 hover:bg-red-50 dark:hover:bg-red-950/20"
                                    title="Delete pool"
                                  >
                                    <Trash2 className="h-4 w-4" />
                                  </button>
                                </div>
                              ))
                            ) : (
                              <div className="p-4 text-center text-gray-500">
                                No database pools configured
                              </div>
                            )}
                          </div>
                        </div>
                      </>
                    ) : null}
                  </div>
                )}
              </div>

              {/* Current PgBouncer Settings (Read-only view) */}
              <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
                <div className="p-4 border-b border-gray-200 dark:border-neutral-700">
                  <h4 className="font-medium text-gray-900 dark:text-white">Current Settings Overview</h4>
                </div>
                <div className="p-4 grid grid-cols-2 md:grid-cols-4 gap-4">
                  {Object.entries(config.config?.pgbouncer || {}).slice(0, 16).map(([key, value]) => (
                    <div key={key}>
                      <dt className="text-xs text-gray-500">{key}</dt>
                      <dd className="text-sm font-medium text-gray-900 dark:text-white truncate">
                        {String(value)}
                      </dd>
                    </div>
                  ))}
                </div>
              </div>
            </>
          ) : (
            <div className="text-center py-8 text-gray-500">
              No configuration available
            </div>
          )}
        </div>
      )}

      {/* Service Tab */}
      {activeTab === 'service' && (
        <div className="space-y-4">
          {serviceLoading ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
              <span className="ml-2 text-gray-600 dark:text-gray-400">Loading service status...</span>
            </div>
          ) : serviceStatus ? (
            <>
              {/* Service Status */}
              <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-4">
                    <div className={`w-3 h-3 rounded-full ${
                      serviceStatus.is_running ? 'bg-green-500 animate-pulse' : 'bg-red-500'
                    }`} />
                    <div>
                      <h4 className="font-medium text-gray-900 dark:text-white">PgBouncer Service</h4>
                      <p className="text-sm text-gray-500">
                        Status: <span className={serviceStatus.is_running ? 'text-green-600' : 'text-red-600'}>
                          {serviceStatus.status}
                        </span>
                        {serviceStatus.pid && ` • PID: ${serviceStatus.pid}`}
                        {serviceStatus.uptime && ` • Uptime: ${serviceStatus.uptime}`}
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => pauseMutation.mutate()}
                      disabled={pauseMutation.isPending}
                      className="flex items-center gap-1 rounded-lg border border-yellow-500 px-3 py-2 text-sm font-medium text-yellow-600 hover:bg-yellow-50 disabled:opacity-50"
                    >
                      <Pause className="h-4 w-4" />
                      Pause
                    </button>
                    <button
                      onClick={() => resumeMutation.mutate()}
                      disabled={resumeMutation.isPending}
                      className="flex items-center gap-1 rounded-lg border border-green-500 px-3 py-2 text-sm font-medium text-green-600 hover:bg-green-50 disabled:opacity-50"
                    >
                      <Play className="h-4 w-4" />
                      Resume
                    </button>
                    <button
                      onClick={() => {
                        if (confirm('Restart PgBouncer? This will drop all current connections.')) {
                          restartMutation.mutate();
                        }
                      }}
                      disabled={restartMutation.isPending}
                      className="flex items-center gap-1 rounded-lg bg-red-600 px-3 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
                    >
                      {restartMutation.isPending ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <RotateCcw className="h-4 w-4" />
                      )}
                      Restart
                    </button>
                  </div>
                </div>
              </div>

              {/* Version Info */}
              <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                <h4 className="font-medium text-gray-900 dark:text-white mb-2">Version</h4>
                <code className="text-sm text-gray-600 dark:text-gray-300">{serviceStatus.version}</code>
              </div>

              {/* Recent Logs */}
              <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
                <div className="p-4 border-b border-gray-200 dark:border-neutral-700">
                  <h4 className="font-medium text-gray-900 dark:text-white">Recent Logs</h4>
                </div>
                <div className="p-4 max-h-[300px] overflow-y-auto">
                  <pre className="text-xs text-gray-600 dark:text-gray-300 font-mono whitespace-pre-wrap">
                    {serviceStatus.recent_logs?.join('\n') || 'No logs available'}
                  </pre>
                </div>
              </div>
            </>
          ) : (
            <div className="text-center py-8 text-gray-500">
              No service status available
            </div>
          )}
        </div>
      )}
    </div>
  );
}
