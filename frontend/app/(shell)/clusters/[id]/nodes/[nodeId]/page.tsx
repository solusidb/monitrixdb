'use client';

import React, { useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  ArrowLeft,
  Server,
  Activity,
  Settings,
  FileText,
  RefreshCw,
  Play,
  Square,
  RotateCcw,
  Database,
  Shield,
  Cpu,
  HardDrive,
  Clock,
  CheckCircle,
  XCircle,
  AlertCircle,
  Copy,
  Eye,
  EyeOff,
  ChevronDown,
  ChevronUp,
} from 'lucide-react';
import { toast } from 'react-toastify';

interface NodeInfo {
  id: string;
  ip: string;
  hostname: string;
  role: string;
  state: string;
  zone: string;
  machine_type: string;
  storage_gb: number;
  labels: Record<string, any>;
  created_at: string;
  cluster: {
    id: string;
    name: string;
    engine: string;
    version: string;
  };
  services: Record<string, string>;
  replication?: {
    is_replica: boolean;
    receive_lsn: string;
    replay_lsn: string;
  };
  patroni?: Record<string, any>;
  ssh_error?: string;
}

interface PostgresConfig {
  node_ip: string;
  config_path: string;
  settings: Record<string, string>;
  raw_content: string;
}

interface PatroniConfig {
  node_ip: string;
  config_path: string | null;
  settings: Record<string, any> | null;
  raw_content: string | null;
  error?: string;
}

interface ServicesStatus {
  node_ip: string;
  services: Record<string, {
    active: string;
    sub: string;
    pid: string;
  }>;
}

const CONTROL_PLANE_URL = process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || 'http://localhost:8000';

export default function NodeConfigurationPage() {
  const params = useParams();
  const router = useRouter();
  const queryClient = useQueryClient();
  
  const clusterId = params.id as string;
  const nodeId = params.nodeId as string;
  
  const [activeTab, setActiveTab] = useState<'overview' | 'postgresql' | 'patroni' | 'logs' | 'services'>('overview');
  const [showRawConfig, setShowRawConfig] = useState(false);
  const [logType, setLogType] = useState('postgresql');
  const [logLines, setLogLines] = useState(200);
  
  // Fetch node info
  const { data: nodeInfo, isLoading: nodeLoading, error: nodeError, refetch: refetchNode } = useQuery<NodeInfo>({
    queryKey: ['node-info', clusterId, nodeId],
    queryFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/info`);
      if (!res.ok) throw new Error('Failed to fetch node info');
      return res.json();
    },
  });
  
  // Fetch PostgreSQL config
  const { data: pgConfig, isLoading: pgConfigLoading, refetch: refetchPgConfig } = useQuery<PostgresConfig>({
    queryKey: ['node-pg-config', clusterId, nodeId],
    queryFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/config/postgresql`);
      if (!res.ok) throw new Error('Failed to fetch PostgreSQL config');
      return res.json();
    },
    enabled: activeTab === 'postgresql',
  });
  
  // Fetch Patroni config
  const { data: patroniConfig, isLoading: patroniConfigLoading, refetch: refetchPatroniConfig } = useQuery<PatroniConfig>({
    queryKey: ['node-patroni-config', clusterId, nodeId],
    queryFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/config/patroni`);
      if (!res.ok) throw new Error('Failed to fetch Patroni config');
      return res.json();
    },
    enabled: activeTab === 'patroni',
  });
  
  // Fetch services status
  const { data: servicesStatus, isLoading: servicesLoading, refetch: refetchServices } = useQuery<ServicesStatus>({
    queryKey: ['node-services', clusterId, nodeId],
    queryFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/services`);
      if (!res.ok) throw new Error('Failed to fetch services');
      return res.json();
    },
    enabled: activeTab === 'services' || activeTab === 'overview',
  });
  
  // Fetch logs
  const { data: logsData, isLoading: logsLoading, refetch: refetchLogs } = useQuery({
    queryKey: ['node-logs', clusterId, nodeId, logType, logLines],
    queryFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/logs?log_type=${logType}&tail=${logLines}`);
      if (!res.ok) throw new Error('Failed to fetch logs');
      return res.json();
    },
    enabled: activeTab === 'logs',
  });
  
  // Node action mutations
  const restartMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/restart`, {
        method: 'POST',
      });
      if (!res.ok) throw new Error('Failed to restart node');
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(`Restart initiated. Job ID: ${data.job?.id}`);
      queryClient.invalidateQueries({ queryKey: ['node-info', clusterId, nodeId] });
    },
    onError: (error: any) => {
      toast.error(`Failed to restart: ${error.message}`);
    },
  });
  
  const startMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/start`, {
        method: 'POST',
      });
      if (!res.ok) throw new Error('Failed to start node');
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(`Start initiated. Job ID: ${data.job?.id}`);
      queryClient.invalidateQueries({ queryKey: ['node-info', clusterId, nodeId] });
    },
    onError: (error: any) => {
      toast.error(`Failed to start: ${error.message}`);
    },
  });
  
  const stopMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`${CONTROL_PLANE_URL}/clusters/${clusterId}/nodes/${nodeId}/stop`, {
        method: 'POST',
      });
      if (!res.ok) throw new Error('Failed to stop node');
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(`Stop initiated. Job ID: ${data.job?.id}`);
      queryClient.invalidateQueries({ queryKey: ['node-info', clusterId, nodeId] });
    },
    onError: (error: any) => {
      toast.error(`Failed to stop: ${error.message}`);
    },
  });
  
  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    toast.success('Copied to clipboard');
  };
  
  const getServiceStatusColor = (status: string) => {
    switch (status) {
      case 'active':
        return 'text-green-600 bg-green-100 dark:text-green-400 dark:bg-green-900/30';
      case 'inactive':
        return 'text-gray-600 bg-gray-100 dark:text-gray-400 dark:bg-gray-900/30';
      case 'failed':
        return 'text-red-600 bg-red-100 dark:text-red-400 dark:bg-red-900/30';
      default:
        return 'text-yellow-600 bg-yellow-100 dark:text-yellow-400 dark:bg-yellow-900/30';
    }
  };
  
  const getRoleColor = (role: string) => {
    switch (role) {
      case 'primary':
        return 'text-blue-600 bg-blue-100 dark:text-blue-400 dark:bg-blue-900/30';
      case 'replica':
        return 'text-purple-600 bg-purple-100 dark:text-purple-400 dark:bg-purple-900/30';
      case 'pgbouncer':
        return 'text-orange-600 bg-orange-100 dark:text-orange-400 dark:bg-orange-900/30';
      default:
        return 'text-gray-600 bg-gray-100 dark:text-gray-400 dark:bg-gray-900/30';
    }
  };
  
  if (nodeLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <RefreshCw className="h-8 w-8 animate-spin text-blue-600" />
        <span className="ml-2 text-gray-600">Loading node information...</span>
      </div>
    );
  }
  
  if (nodeError) {
    return (
      <div className="p-8">
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-6">
          <div className="flex items-center gap-2 text-red-600 dark:text-red-400">
            <XCircle className="h-5 w-5" />
            <span className="font-medium">Error loading node</span>
          </div>
          <p className="mt-2 text-sm text-red-700 dark:text-red-300">
            {(nodeError as any).message}
          </p>
          <button
            onClick={() => router.push(`/clusters/${clusterId}`)}
            className="mt-4 px-4 py-2 bg-red-100 dark:bg-red-900/40 text-red-700 dark:text-red-300 rounded-lg hover:bg-red-200"
          >
            Back to Cluster
          </button>
        </div>
      </div>
    );
  }
  
  return (
    <div className="w-full max-w-none">
      {/* Header */}
      <div className="mb-6">
        <button
          onClick={() => router.push(`/clusters/${clusterId}`)}
          className="flex items-center gap-2 text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-200 mb-4"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Cluster
        </button>
        
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-4">
            <div className="p-3 bg-blue-100 dark:bg-blue-900/30 rounded-lg">
              <Server className="h-8 w-8 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
                {nodeInfo?.ip || nodeId}
              </h1>
              <div className="flex items-center gap-3 mt-1">
                <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${getRoleColor(nodeInfo?.role || '')}`}>
                  {nodeInfo?.role || 'Unknown'}
                </span>
                <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${getServiceStatusColor(nodeInfo?.state || '')}`}>
                  {nodeInfo?.state || 'Unknown'}
                </span>
                <span className="text-sm text-gray-500 dark:text-gray-400">
                  {nodeInfo?.cluster?.name} • {nodeInfo?.cluster?.engine} {nodeInfo?.cluster?.version}
                </span>
              </div>
            </div>
          </div>
          
          {/* Action Buttons */}
          <div className="flex items-center gap-2">
            <button
              onClick={() => refetchNode()}
              className="p-2 text-gray-600 hover:bg-gray-100 dark:text-gray-400 dark:hover:bg-neutral-800 rounded-lg"
              title="Refresh"
            >
              <RefreshCw className="h-5 w-5" />
            </button>
            <button
              onClick={() => startMutation.mutate()}
              disabled={startMutation.isPending}
              className="flex items-center gap-2 px-3 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-50"
            >
              <Play className="h-4 w-4" />
              Start
            </button>
            <button
              onClick={() => stopMutation.mutate()}
              disabled={stopMutation.isPending}
              className="flex items-center gap-2 px-3 py-2 bg-yellow-600 text-white rounded-lg hover:bg-yellow-700 disabled:opacity-50"
            >
              <Square className="h-4 w-4" />
              Stop
            </button>
            <button
              onClick={() => restartMutation.mutate()}
              disabled={restartMutation.isPending}
              className="flex items-center gap-2 px-3 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
            >
              <RotateCcw className="h-4 w-4" />
              Restart
            </button>
          </div>
        </div>
      </div>
      
      {/* SSH Error Warning */}
      {nodeInfo?.ssh_error && (
        <div className="mb-4 p-4 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
          <div className="flex items-center gap-2 text-yellow-700 dark:text-yellow-300">
            <AlertCircle className="h-5 w-5" />
            <span className="font-medium">SSH Connection Issue</span>
          </div>
          <p className="mt-1 text-sm text-yellow-600 dark:text-yellow-400">
            {nodeInfo.ssh_error}
          </p>
        </div>
      )}
      
      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700 mb-6">
        <nav className="flex gap-6">
          {[
            { id: 'overview', label: 'Overview', icon: Activity },
            { id: 'postgresql', label: 'PostgreSQL Config', icon: Database },
            { id: 'patroni', label: 'Patroni Config', icon: Shield },
            { id: 'services', label: 'Services', icon: Settings },
            { id: 'logs', label: 'Logs', icon: FileText },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center gap-2 pb-3 border-b-2 transition-colors ${
                activeTab === tab.id
                  ? 'border-blue-600 text-blue-600 dark:border-blue-400 dark:text-blue-400'
                  : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-200'
              }`}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
            </button>
          ))}
        </nav>
      </div>
      
      {/* Tab Content */}
      <div className="space-y-6">
        {/* Overview Tab */}
        {activeTab === 'overview' && (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {/* Node Info Card */}
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
                <Server className="h-5 w-5 text-blue-600" />
                Node Information
              </h3>
              <dl className="space-y-3">
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500 dark:text-gray-400">IP Address</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white flex items-center gap-1">
                    {nodeInfo?.ip}
                    <button onClick={() => copyToClipboard(nodeInfo?.ip || '')} className="text-gray-400 hover:text-gray-600">
                      <Copy className="h-3 w-3" />
                    </button>
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500 dark:text-gray-400">Hostname</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white">{nodeInfo?.hostname || 'N/A'}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500 dark:text-gray-400">Role</dt>
                  <dd className={`text-sm font-medium px-2 py-0.5 rounded ${getRoleColor(nodeInfo?.role || '')}`}>
                    {nodeInfo?.role}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500 dark:text-gray-400">State</dt>
                  <dd className={`text-sm font-medium px-2 py-0.5 rounded ${getServiceStatusColor(nodeInfo?.state || '')}`}>
                    {nodeInfo?.state}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500 dark:text-gray-400">Zone</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white">{nodeInfo?.zone || 'N/A'}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500 dark:text-gray-400">Machine Type</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white">{nodeInfo?.machine_type || 'N/A'}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500 dark:text-gray-400">Storage</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white">
                    {nodeInfo?.storage_gb ? `${nodeInfo.storage_gb} GB` : 'N/A'}
                  </dd>
                </div>
              </dl>
            </div>
            
            {/* Services Card */}
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
                <Settings className="h-5 w-5 text-green-600" />
                Services
              </h3>
              {servicesLoading ? (
                <div className="flex items-center justify-center py-8">
                  <RefreshCw className="h-5 w-5 animate-spin text-gray-400" />
                </div>
              ) : (
                <div className="space-y-2">
                  {Object.entries(servicesStatus?.services || nodeInfo?.services || {}).map(([name, status]) => {
                    const statusValue = typeof status === 'object' ? (status as any).active : status;
                    const services = servicesStatus?.services || nodeInfo?.services || {};
                    const patroniActive = (services.patroni === 'active' || (services.patroni as any)?.active === 'active');
                    const isPostgresInactiveWithPatroni = name === 'postgresql' && statusValue === 'inactive' && patroniActive;
                    
                    return (
                      <div key={name} className="flex items-center justify-between py-2 border-b border-gray-100 dark:border-neutral-700 last:border-0">
                        <div className="flex items-center gap-2">
                          <span className="text-sm text-gray-700 dark:text-gray-300">{name}</span>
                          {isPostgresInactiveWithPatroni && (
                            <span className="text-xs text-blue-600 dark:text-blue-400" title="Patroni manages PostgreSQL directly, not via systemd">
                              (managed by Patroni)
                            </span>
                          )}
                        </div>
                        <span className={`text-xs font-medium px-2 py-1 rounded ${
                          isPostgresInactiveWithPatroni 
                            ? 'text-blue-600 bg-blue-100 dark:text-blue-400 dark:bg-blue-900/30' 
                            : getServiceStatusColor(statusValue)
                        }`}>
                          {isPostgresInactiveWithPatroni ? 'via Patroni' : statusValue}
                        </span>
                      </div>
                    );
                  })}
                  {Object.keys(servicesStatus?.services || nodeInfo?.services || {}).length === 0 && (
                    <p className="text-sm text-gray-500 dark:text-gray-400 text-center py-4">
                      No services detected
                    </p>
                  )}
                  
                  {/* Info note when Patroni is managing PostgreSQL */}
                  {(() => {
                    const services = servicesStatus?.services || nodeInfo?.services || {};
                    const patroniActive = (services.patroni === 'active' || (services.patroni as any)?.active === 'active');
                    const pgInactive = (services.postgresql === 'inactive' || (services.postgresql as any)?.active === 'inactive');
                    if (patroniActive && pgInactive) {
                      return (
                        <div className="mt-3 p-2 bg-blue-50 dark:bg-blue-900/20 rounded-lg">
                          <p className="text-xs text-blue-700 dark:text-blue-300">
                            <strong>Note:</strong> PostgreSQL systemd service is inactive because Patroni manages the PostgreSQL process directly. This is normal for HA clusters.
                          </p>
                        </div>
                      );
                    }
                    return null;
                  })()}
                </div>
              )}
            </div>
            
            {/* Patroni Status Card */}
            {nodeInfo?.patroni && (
              <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
                  <Shield className="h-5 w-5 text-purple-600" />
                  Patroni Status
                </h3>
                <dl className="space-y-3">
                  <div className="flex justify-between">
                    <dt className="text-sm text-gray-500 dark:text-gray-400">State</dt>
                    <dd className="text-sm font-medium text-gray-900 dark:text-white">{nodeInfo.patroni.state}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-sm text-gray-500 dark:text-gray-400">Role</dt>
                    <dd className="text-sm font-medium text-gray-900 dark:text-white">{nodeInfo.patroni.role}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-sm text-gray-500 dark:text-gray-400">Timeline</dt>
                    <dd className="text-sm font-medium text-gray-900 dark:text-white">{nodeInfo.patroni.timeline}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-sm text-gray-500 dark:text-gray-400">Cluster</dt>
                    <dd className="text-sm font-medium text-gray-900 dark:text-white">{nodeInfo.patroni.cluster_name}</dd>
                  </div>
                </dl>
              </div>
            )}
            
            {/* Replication Card */}
            {nodeInfo?.replication && (
              <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
                  <Database className="h-5 w-5 text-indigo-600" />
                  Replication Status
                </h3>
                <dl className="space-y-3">
                  <div className="flex justify-between">
                    <dt className="text-sm text-gray-500 dark:text-gray-400">Is Replica</dt>
                    <dd className="text-sm font-medium text-gray-900 dark:text-white">
                      {nodeInfo.replication.is_replica ? 'Yes' : 'No'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-sm text-gray-500 dark:text-gray-400">Receive LSN</dt>
                    <dd className="text-sm font-mono text-gray-900 dark:text-white">
                      {nodeInfo.replication.receive_lsn || 'N/A'}
                    </dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-sm text-gray-500 dark:text-gray-400">Replay LSN</dt>
                    <dd className="text-sm font-mono text-gray-900 dark:text-white">
                      {nodeInfo.replication.replay_lsn || 'N/A'}
                    </dd>
                  </div>
                </dl>
              </div>
            )}
            
            {/* Labels Card */}
            {nodeInfo?.labels && Object.keys(nodeInfo.labels).length > 0 && (
              <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
                  <Settings className="h-5 w-5 text-gray-600" />
                  Labels
                </h3>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(nodeInfo.labels).map(([key, value]) => (
                    <span
                      key={key}
                      className="px-2 py-1 bg-gray-100 dark:bg-neutral-700 rounded text-xs text-gray-700 dark:text-gray-300"
                    >
                      {key}: {String(value)}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
        
        {/* PostgreSQL Config Tab */}
        {activeTab === 'postgresql' && (
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
                <Database className="h-5 w-5 text-blue-600" />
                PostgreSQL Configuration
              </h3>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setShowRawConfig(!showRawConfig)}
                  className="flex items-center gap-1 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded"
                >
                  {showRawConfig ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
                  {showRawConfig ? 'Show Parsed' : 'Show Raw'}
                </button>
                <button
                  onClick={() => refetchPgConfig()}
                  className="p-1.5 text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded"
                >
                  <RefreshCw className={`h-4 w-4 ${pgConfigLoading ? 'animate-spin' : ''}`} />
                </button>
              </div>
            </div>
            
            {pgConfigLoading ? (
              <div className="flex items-center justify-center py-12">
                <RefreshCw className="h-6 w-6 animate-spin text-gray-400" />
              </div>
            ) : pgConfig?.config_path ? (
              <>
                <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
                  Config file: <code className="bg-gray-100 dark:bg-neutral-700 px-2 py-0.5 rounded">{pgConfig.config_path}</code>
                </p>
                
                {showRawConfig ? (
                  <pre className="bg-gray-900 text-gray-100 p-4 rounded-lg overflow-x-auto text-sm max-h-[600px] overflow-y-auto">
                    {pgConfig.raw_content}
                  </pre>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead className="bg-gray-50 dark:bg-neutral-700">
                        <tr>
                          <th className="px-4 py-2 text-left font-medium text-gray-700 dark:text-gray-300">Parameter</th>
                          <th className="px-4 py-2 text-left font-medium text-gray-700 dark:text-gray-300">Value</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-200 dark:divide-neutral-600">
                        {Object.entries(pgConfig.settings || {}).map(([key, value]) => (
                          <tr key={key} className="hover:bg-gray-50 dark:hover:bg-neutral-700/50">
                            <td className="px-4 py-2 font-mono text-gray-900 dark:text-white">{key}</td>
                            <td className="px-4 py-2 font-mono text-gray-600 dark:text-gray-300">{value}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            ) : (
              <p className="text-gray-500 dark:text-gray-400 text-center py-8">
                PostgreSQL configuration not available
              </p>
            )}
          </div>
        )}
        
        {/* Patroni Config Tab */}
        {activeTab === 'patroni' && (
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
                <Shield className="h-5 w-5 text-purple-600" />
                Patroni Configuration
              </h3>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setShowRawConfig(!showRawConfig)}
                  className="flex items-center gap-1 px-3 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded"
                >
                  {showRawConfig ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
                  {showRawConfig ? 'Show Parsed' : 'Show Raw'}
                </button>
                <button
                  onClick={() => refetchPatroniConfig()}
                  className="p-1.5 text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded"
                >
                  <RefreshCw className={`h-4 w-4 ${patroniConfigLoading ? 'animate-spin' : ''}`} />
                </button>
              </div>
            </div>
            
            {patroniConfigLoading ? (
              <div className="flex items-center justify-center py-12">
                <RefreshCw className="h-6 w-6 animate-spin text-gray-400" />
              </div>
            ) : patroniConfig?.error ? (
              <p className="text-yellow-600 dark:text-yellow-400 text-center py-8">
                {patroniConfig.error}
              </p>
            ) : patroniConfig?.config_path ? (
              <>
                <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
                  Config file: <code className="bg-gray-100 dark:bg-neutral-700 px-2 py-0.5 rounded">{patroniConfig.config_path}</code>
                </p>
                
                {showRawConfig ? (
                  <pre className="bg-gray-900 text-gray-100 p-4 rounded-lg overflow-x-auto text-sm max-h-[600px] overflow-y-auto">
                    {patroniConfig.raw_content}
                  </pre>
                ) : (
                  <pre className="bg-gray-50 dark:bg-neutral-900 p-4 rounded-lg overflow-x-auto text-sm max-h-[600px] overflow-y-auto">
                    {JSON.stringify(patroniConfig.settings, null, 2)}
                  </pre>
                )}
              </>
            ) : (
              <p className="text-gray-500 dark:text-gray-400 text-center py-8">
                Patroni configuration not available
              </p>
            )}
          </div>
        )}
        
        {/* Services Tab */}
        {activeTab === 'services' && (
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
                <Settings className="h-5 w-5 text-green-600" />
                System Services
              </h3>
              <button
                onClick={() => refetchServices()}
                className="p-1.5 text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded"
              >
                <RefreshCw className={`h-4 w-4 ${servicesLoading ? 'animate-spin' : ''}`} />
              </button>
            </div>
            
            {/* Info banner for Patroni-managed clusters */}
            {(() => {
              const services = servicesStatus?.services || {};
              const patroniActive = services.patroni?.active === 'active';
              const pgInactive = services.postgresql?.active === 'inactive';
              if (patroniActive && pgInactive) {
                return (
                  <div className="mb-4 p-3 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg">
                    <div className="flex items-start gap-2">
                      <AlertCircle className="h-5 w-5 text-blue-600 dark:text-blue-400 flex-shrink-0 mt-0.5" />
                      <div>
                        <p className="text-sm font-medium text-blue-800 dark:text-blue-300">
                          PostgreSQL is managed by Patroni
                        </p>
                        <p className="text-xs text-blue-700 dark:text-blue-400 mt-1">
                          The <code className="bg-blue-100 dark:bg-blue-800 px-1 rounded">postgresql</code> systemd service shows as inactive because Patroni manages the PostgreSQL process directly. 
                          This is the expected behavior for high-availability clusters. Check the Patroni service status to verify PostgreSQL is running.
                        </p>
                      </div>
                    </div>
                  </div>
                );
              }
              return null;
            })()}
            
            {servicesLoading ? (
              <div className="flex items-center justify-center py-12">
                <RefreshCw className="h-6 w-6 animate-spin text-gray-400" />
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50 dark:bg-neutral-700">
                    <tr>
                      <th className="px-4 py-2 text-left font-medium text-gray-700 dark:text-gray-300">Service</th>
                      <th className="px-4 py-2 text-left font-medium text-gray-700 dark:text-gray-300">Status</th>
                      <th className="px-4 py-2 text-left font-medium text-gray-700 dark:text-gray-300">Sub-State</th>
                      <th className="px-4 py-2 text-left font-medium text-gray-700 dark:text-gray-300">PID</th>
                      <th className="px-4 py-2 text-left font-medium text-gray-700 dark:text-gray-300">Note</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 dark:divide-neutral-600">
                    {Object.entries(servicesStatus?.services || {}).map(([name, status]) => {
                      const services = servicesStatus?.services || {};
                      const patroniActive = services.patroni?.active === 'active';
                      const isPostgresInactiveWithPatroni = name === 'postgresql' && status.active === 'inactive' && patroniActive;
                      
                      return (
                        <tr key={name} className="hover:bg-gray-50 dark:hover:bg-neutral-700/50">
                          <td className="px-4 py-2 font-medium text-gray-900 dark:text-white">{name}</td>
                          <td className="px-4 py-2">
                            <span className={`px-2 py-1 rounded text-xs font-medium ${
                              isPostgresInactiveWithPatroni 
                                ? 'text-blue-600 bg-blue-100 dark:text-blue-400 dark:bg-blue-900/30'
                                : getServiceStatusColor(status.active)
                            }`}>
                              {isPostgresInactiveWithPatroni ? 'via Patroni' : status.active}
                            </span>
                          </td>
                          <td className="px-4 py-2 text-gray-600 dark:text-gray-300">{status.sub}</td>
                          <td className="px-4 py-2 font-mono text-gray-600 dark:text-gray-300">
                            {status.pid !== '0' ? status.pid : '-'}
                          </td>
                          <td className="px-4 py-2 text-xs text-gray-500 dark:text-gray-400">
                            {isPostgresInactiveWithPatroni && 'Managed by Patroni'}
                            {name === 'patroni' && status.active === 'active' && 'Controls PostgreSQL'}
                            {name === 'etcd' && status.active === 'active' && 'Cluster coordination'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {Object.keys(servicesStatus?.services || {}).length === 0 && (
                  <p className="text-gray-500 dark:text-gray-400 text-center py-8">
                    No services detected
                  </p>
                )}
              </div>
            )}
          </div>
        )}
        
        {/* Logs Tab */}
        {activeTab === 'logs' && (
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
                <FileText className="h-5 w-5 text-orange-600" />
                Node Logs
              </h3>
              <div className="flex items-center gap-3">
                <select
                  value={logType}
                  onChange={(e) => setLogType(e.target.value)}
                  className="px-3 py-1.5 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-white"
                >
                  <option value="postgresql">PostgreSQL Log</option>
                  <option value="journal">Systemd Journal</option>
                  <option value="syslog">Syslog</option>
                  <option value="slow_query">Slow Query Log</option>
                </select>
                <select
                  value={logLines}
                  onChange={(e) => setLogLines(parseInt(e.target.value))}
                  className="px-3 py-1.5 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-white"
                >
                  <option value="100">100 lines</option>
                  <option value="200">200 lines</option>
                  <option value="500">500 lines</option>
                  <option value="1000">1000 lines</option>
                </select>
                <button
                  onClick={() => refetchLogs()}
                  className="p-1.5 text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded"
                >
                  <RefreshCw className={`h-4 w-4 ${logsLoading ? 'animate-spin' : ''}`} />
                </button>
              </div>
            </div>
            
            {logsLoading ? (
              <div className="flex items-center justify-center py-12">
                <RefreshCw className="h-6 w-6 animate-spin text-gray-400" />
              </div>
            ) : (
              <pre className="bg-gray-900 text-gray-100 p-4 rounded-lg overflow-x-auto text-xs font-mono max-h-[600px] overflow-y-auto whitespace-pre-wrap">
                {logsData?.content || logsData?.logs || 'No logs available'}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
