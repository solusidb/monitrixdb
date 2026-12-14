"use client";

import React, { useState, useMemo, useEffect, useRef } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  MoreHorizontal, ChevronUp, ChevronDown, Filter,
  Play, Square, RotateCcw, Trash2, Settings, Terminal,
  ArrowUpCircle, X, AlertTriangle, Loader2
} from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'react-toastify';
import dynamic from 'next/dynamic';
import { ClusterProvisioningProgress } from '@/components/clusters/ClusterProvisioningProgress';

const TopologyDiagram = dynamic(
  () => import('@/components/clusters/TopologyDiagram'),
  { ssr: false, loading: () => <div className="flex items-center justify-center p-8 text-muted-foreground">Loading topology…</div> }
);

interface NodeData {
  id: string;
  ip: string;
  hostname?: string;
  role?: string;
  status?: string;
  state?: string;
  patroni_state?: string;
  /** Set by cluster page nodesData — same basis as topology dots */
  statusCategory?: string;
  port?: number;
  type?: string;
  version?: string;
  labels?: Record<string, any>;
  lastSeen?: string;
  updatedAt?: string;
}

interface ClusterComponentsPanelProps {
  clusterId: string;
  cluster: {
    engine: string;
    version: string;
    topology: string;
    nodes: NodeData[];
    labels?: Record<string, any>;
    endpoints?: Record<string, any>;
  };
  /** Optional — when set, HAProxy/PgBouncer cards use real service status from the API */
  services?: Array<{ type?: string; name?: string; node?: string; port?: number; status?: string }>;
  onRefresh?: () => void;
}

type SortField = 'hostname' | 'port' | 'status' | 'type' | 'role' | 'version' | 'lastSeen';
type SortDirection = 'asc' | 'desc';
type StatusFilter = 'all' | 'operational' | 'failed' | 'offline' | 'shutdown' | 'recovering' | 'unknown';

function getNodeStatus(node: NodeData): 'operational' | 'offline' | 'failed' | 'shutdown' | 'recovering' | 'unknown' {
  const cat = node.statusCategory;
  if (cat === 'operational') return 'operational';
  if (cat === 'offline') return 'offline';
  if (cat === 'failed') return 'failed';
  if (cat === 'shutdown') return 'shutdown';
  if (cat === 'recovering') return 'recovering';
  if (cat === 'unknown') return 'unknown';

  const effective =
    (node.patroni_state && String(node.patroni_state).trim()) ||
    (node.state && String(node.state).trim()) ||
    (node.status && String(node.status).trim()) ||
    '';
  const status = effective.toLowerCase();
  if (status === 'ready' || status === 'online' || status === 'running' || status === 'operational') {
    return 'operational';
  }
  if (
    status === 'streaming' ||
    status === 'replicating' ||
    status === 'standby' ||
    status === 'standby_leader' ||
    status === 'leader' ||
    status === 'master'
  ) {
    return 'operational';
  }
  if (status === 'offline' || status === 'stopped' || status === 'down') {
    return 'offline';
  }
  if (status === 'failed' || status === 'error') {
    return 'failed';
  }
  if (status === 'shutdown' || status === 'shutting_down') {
    return 'shutdown';
  }
  if (status === 'recovering' || status === 'starting' || status === 'initializing') {
    return 'recovering';
  }
  return 'unknown';
}

function getNodeType(node: NodeData, engine: string): string {
  const role = (node.role || '').toLowerCase();
  const type = (node.type || '').toLowerCase();
  
  if (role === 'pgbouncer' || type === 'pgbouncer') return 'PgBouncer';
  if (role === 'haproxy' || role === 'load_balancer' || type === 'haproxy') return 'HAProxy';
  if (role === 'etcd' || type === 'etcd') return 'Etcd';
  if (role === 'prometheus' || type === 'prometheus') return 'Prometheus';
  if (role === 'patroni' || type === 'patroni') return 'Patroni';
  
  if (engine.toLowerCase().includes('postgres')) return 'PostgreSQL';
  if (engine.toLowerCase().includes('redis')) return 'Redis';
  if (engine.toLowerCase().includes('mysql')) return 'MySQL';
  
  return engine || 'Unknown';
}

function getNodeRole(node: NodeData): string {
  const role = (node.role || '').toLowerCase();
  
  if (role === 'primary' || role === 'master' || role === 'leader') return 'Primary';
  if (role === 'replica' || role === 'slave' || role === 'standby') return 'Replica';
  if (role === 'pgbouncer') return 'Pooler';
  if (role === 'haproxy' || role === 'load_balancer') return 'LB';
  
  return 'None';
}

interface CloudInstanceAction {
  id: string;
  role?: string;
  status?: string;
  endpoint?: string;
}

function cloudInstanceForNode(node: NodeData, instances: CloudInstanceAction[]): CloudInstanceAction | null {
  const host = (node.hostname || node.ip || '').toLowerCase().replace(/:\d+$/, '');
  const exact = instances.find((item) => (item.endpoint || '').toLowerCase() === host);
  if (exact) return exact;
  const role = (node.role || '').toLowerCase();
  const readerRow = role === 'replica' || role === 'reader' || host.includes('.cluster-ro-');
  if (readerRow) {
    const readers = instances.filter((item) => item.role === 'reader');
    return readers.length === 1 ? readers[0] : null;
  }
  const writers = instances.filter((item) => item.role === 'writer');
  return writers.length === 1 ? writers[0] : null;
}

function CloudNodeMenu({
  node,
  instances,
  loading,
  error,
  onPromote,
  onRestart,
}: {
  node: NodeData;
  instances: CloudInstanceAction[];
  loading: boolean;
  error: string;
  onPromote: (instance: CloudInstanceAction) => void;
  onRestart: (instance: CloudInstanceAction) => void;
}) {
  if (loading) {
    return <div className="px-4 py-2 text-sm text-gray-500 dark:text-neutral-400">Loading...</div>;
  }
  if (error) {
    return <div className="px-4 py-2 text-sm text-red-600 dark:text-red-400">{error}</div>;
  }
  const instance = cloudInstanceForNode(node, instances);
  const host = (node.hostname || node.ip || '').toLowerCase();
  const readerRow = (node.role || '').toLowerCase() === 'replica' || host.includes('.cluster-ro-');
  if (!instance) {
    return (
      <div className="px-4 py-2 text-sm text-gray-500 dark:text-neutral-400">
        {readerRow ? 'No reader instance' : 'No instance'}
      </div>
    );
  }
  const restartAllowed = (instance.status || '').toLowerCase() === 'available';
  const itemClass = 'w-full flex items-center gap-2 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-50 dark:text-neutral-300 dark:hover:bg-neutral-700';
  return (
    <>
      {instance.role === 'reader' && (
        <>
          <button
            type="button"
            disabled={!restartAllowed}
            title={restartAllowed ? `Promote ${instance.id} to writer.` : `AWS status is ${instance.status || 'unknown'}.`}
            onClick={() => onPromote(instance)}
            className="w-full flex items-center gap-2 px-4 py-2 text-sm text-blue-600 hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-blue-400 dark:hover:bg-blue-900/20 font-medium"
          >
            <ArrowUpCircle className="h-4 w-4" />
            Promote to Primary
          </button>
          <div className="my-1 border-t border-gray-200 dark:border-neutral-700" />
        </>
      )}
      <button
        type="button"
        disabled={!restartAllowed}
        title={restartAllowed ? `Restart ${instance.id}. The instance stays in AWS.` : `AWS status is ${instance.status || 'unknown'}. Restart waits until the instance is available.`}
        onClick={() => onRestart(instance)}
        className={itemClass}
      >
        <RotateCcw className="h-4 w-4" />
        Restart Node
      </button>
    </>
  );
}

function formatLastSeen(timestamp?: string): string {
  if (!timestamp) return '—';
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return '—';
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffSec = Math.floor(diffMs / 1000);
  const diffMin = Math.floor(diffSec / 60);
  const diffHour = Math.floor(diffMin / 60);
  const diffDay = Math.floor(diffHour / 24);
  
  if (diffSec < 60) return 'a few seconds ago';
  if (diffMin < 60) return `${diffMin} minute${diffMin > 1 ? 's' : ''} ago`;
  if (diffHour < 24) return `${diffHour} hour${diffHour > 1 ? 's' : ''} ago`;
  return `${diffDay} day${diffDay > 1 ? 's' : ''} ago`;
}

export function ClusterComponentsPanel({ clusterId, cluster, services = [], onRefresh }: ClusterComponentsPanelProps) {
  const isCloudManaged = cluster.labels?.cluster_type === 'cloud_managed';
  const [activeSubTab, setActiveSubTab] = useState<'list' | 'topology'>('list');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [sortField, setSortField] = useState<SortField>('hostname');
  const [sortDirection, setSortDirection] = useState<SortDirection>('asc');
  const [actionMenuOpen, setActionMenuOpen] = useState<string | null>(null);
  const [menuPosition, setMenuPosition] = useState<{top: number; right: number} | null>(null);
  
  // Close menu when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as HTMLElement;
      // Check if click is outside any action menu
      if (!target.closest('.action-menu-container') && !target.closest('.action-menu-button')) {
        setActionMenuOpen(null);
        setMenuPosition(null);
      }
    };
    
    if (actionMenuOpen) {
      document.addEventListener('mousedown', handleClickOutside);
      return () => document.removeEventListener('mousedown', handleClickOutside);
    } else {
      setMenuPosition(null);
    }
  }, [actionMenuOpen]);
  
  // Modal states
  const [confirmModal, setConfirmModal] = useState<{
    open: boolean;
    action: string;
    node: NodeData | null;
    instanceId?: string;
    title: string;
    message: string;
    confirmText: string;
    confirmColor: string;
  }>({
    open: false,
    action: '',
    node: null,
    instanceId: '',
    title: '',
    message: '',
    confirmText: '',
    confirmColor: 'blue',
  });
  const [isLoading, setIsLoading] = useState(false);
  const [actionJob, setActionJob] = useState<{ id: string; title: string } | null>(null);
  const cloudActivity = useQuery({
    queryKey: ['cloud-activity', clusterId],
    enabled: isCloudManaged,
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/cloud/activity`);
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || 'Cloud inventory is not available');
      }
      return response.json();
    },
  });
  const cloudInstances: CloudInstanceAction[] = cloudActivity.data?.backup?.instances || [];

  // Action handlers
  const handlePromoteToPrimary = async (node: NodeData) => {
    console.log('handlePromoteToPrimary called:', { node, clusterId });
    if (!node || (!node.ip && !node.hostname)) {
      toast.error('Invalid node data');
      return;
    }
    if (!clusterId) {
      toast.error('Cluster ID is not available');
      return;
    }
    setActionMenuOpen(null);
    setMenuPosition(null);
    setConfirmModal({
      open: true,
      action: 'promote',
      node,
      title: 'Promote to Primary',
      message: `Are you sure you want to promote ${node.hostname || node.ip} to Primary? This will trigger a failover and the current Primary will become a Replica.`,
      confirmText: 'Promote',
      confirmColor: 'blue',
    });
  };

  const handleRestartNode = async (node: NodeData) => {
    setActionMenuOpen(null);
    setMenuPosition(null);
    setConfirmModal({
      open: true,
      action: 'restart',
      node,
      title: 'Restart Node',
      message: `Are you sure you want to restart ${node.hostname || node.ip}? This may cause temporary service interruption.`,
      confirmText: 'Restart',
      confirmColor: 'yellow',
    });
  };

  const handleStopNode = async (node: NodeData) => {
    setActionMenuOpen(null);
    setMenuPosition(null);
    setConfirmModal({
      open: true,
      action: 'stop',
      node,
      title: 'Stop Node',
      message: `Are you sure you want to stop ${node.hostname || node.ip}? The node will become unavailable until manually started.`,
      confirmText: 'Stop',
      confirmColor: 'red',
    });
  };

  const handleStartNode = async (node: NodeData) => {
    setActionMenuOpen(null);
    setMenuPosition(null);
    setConfirmModal({
      open: true,
      action: 'start',
      node,
      title: 'Start Node',
      message: `Are you sure you want to start ${node.hostname || node.ip}? The node service will be started.`,
      confirmText: 'Start',
      confirmColor: 'green',
    });
  };

  const handleRemoveNode = async (node: NodeData) => {
    setActionMenuOpen(null);
    setMenuPosition(null);
    setConfirmModal({
      open: true,
      action: 'remove',
      node,
      title: 'Remove Node',
      message: `Are you sure you want to remove ${node.hostname || node.ip} from the cluster? This action cannot be undone.`,
      confirmText: 'Remove',
      confirmColor: 'red',
    });
  };

  const handleSSHConsole = async (node: NodeData) => {
    setActionMenuOpen(null);
    setMenuPosition(null);
    
    const sshUser = 'root'; // Default user, bisa diambil dari node labels jika ada
    const sshCommand = `ssh ${sshUser}@${node.ip}`;
    
    // Show modal with SSH command
    setConfirmModal({
      open: true,
      action: 'ssh_console',
      node,
      title: 'SSH Connection Command',
      message: `Use this command to connect via SSH:\n\n${sshCommand}\n\nClick "Copy" to copy the command to clipboard, or copy it manually.`,
      confirmText: 'Copy Command',
      confirmColor: 'blue',
    });
  };

  const handleConfigure = (node: NodeData) => {
    setActionMenuOpen(null);
    setMenuPosition(null);
    // Navigate to node configuration page
    if (clusterId) {
      window.location.href = `/clusters/${clusterId}/nodes/${node.ip}`;
    } else {
      toast.error('Cluster ID not available');
    }
  };

  const executeAction = async () => {
    console.log('executeAction called:', { 
      node: confirmModal.node, 
      clusterId, 
      action: confirmModal.action 
    });
    
    if (!confirmModal.node) {
      console.error('Node is missing:', confirmModal);
      toast.error('Node information is missing');
      return;
    }
    
    if (!clusterId) {
      console.error('ClusterId is missing:', { clusterId, props: { clusterId, cluster } });
      toast.error('Cluster ID is missing');
      return;
    }

    const node = confirmModal.node;
    const nodeIdentifier = node.ip || node.hostname;
    
    if (!nodeIdentifier) {
      toast.error('Node IP or hostname is required');
      return;
    }

    setIsLoading(true);
    
    try {
      let endpoint = '';
      let method = 'POST';
      let body: any = {};

      switch (confirmModal.action) {
        case 'promote':
          endpoint = `/api/clusters/${clusterId}/failover`;
          body = { target_node: nodeIdentifier, action: 'switchover' };
          console.log('Promote request:', { endpoint, body });
          break;
        case 'ssh_console':
          // Handle SSH console - just copy command to clipboard
          const sshCommand = `ssh root@${nodeIdentifier}`;
          try {
            if (navigator.clipboard && navigator.clipboard.writeText) {
              await navigator.clipboard.writeText(sshCommand);
              toast.success(`✅ SSH command copied to clipboard!\n\n${sshCommand}`);
            } else {
              // Fallback: use legacy method
              const textArea = document.createElement('textarea');
              textArea.value = sshCommand;
              textArea.style.position = 'fixed';
              textArea.style.left = '-999999px';
              textArea.style.top = '-999999px';
              document.body.appendChild(textArea);
              textArea.focus();
              textArea.select();
              
              try {
                const successful = document.execCommand('copy');
                if (successful) {
                  toast.success(`✅ SSH command copied to clipboard!\n\n${sshCommand}`);
                } else {
                  toast.info(`📋 SSH command:\n${sshCommand}\n\nPlease copy manually`);
                }
              } catch (err) {
                toast.info(`📋 SSH command:\n${sshCommand}\n\nPlease copy manually`);
              } finally {
                document.body.removeChild(textArea);
              }
            }
          } catch (error: any) {
            toast.info(`📋 SSH command:\n${sshCommand}\n\nPlease copy manually`);
          }
          setIsLoading(false);
          setConfirmModal({ ...confirmModal, open: false });
          return; // Exit early for SSH console
        case 'cloud_reboot':
          endpoint = `/api/clusters/${clusterId}/cloud/reboot`;
          body = { instance_id: confirmModal.instanceId };
          break;
        case 'cloud_failover':
          endpoint = `/api/clusters/${clusterId}/cloud/failover`;
          body = { target_instance_id: confirmModal.instanceId };
          break;
        case 'restart':
          endpoint = `/api/clusters/${clusterId}/nodes/${encodeURIComponent(nodeIdentifier)}/restart`;
          break;
        case 'start':
          endpoint = `/api/clusters/${clusterId}/nodes/${encodeURIComponent(nodeIdentifier)}/start`;
          break;
        case 'stop':
          endpoint = `/api/clusters/${clusterId}/nodes/${encodeURIComponent(nodeIdentifier)}/stop`;
          break;
        case 'remove':
          endpoint = `/api/clusters/${clusterId}/nodes/${encodeURIComponent(nodeIdentifier)}`;
          method = 'DELETE';
          break;
        default:
          throw new Error('Unknown action');
      }

      const response = await fetch(endpoint, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body: method !== 'DELETE' ? JSON.stringify(body) : undefined,
      });

      if (!response.ok) {
        let errorData;
        try {
          const text = await response.text();
          errorData = text ? JSON.parse(text) : { error: 'Operation failed' };
        } catch {
          errorData = { error: 'Operation failed' };
        }
        const rawDetail = errorData.detail || errorData.error?.message || errorData.error || errorData.message;
        const errorMessage = typeof rawDetail === 'string' ? rawDetail : 'Operation failed';
        throw new Error(errorMessage);
      }

      const result = await response.json().catch(() => ({}));
      const jobId = result?.job?.id || result?.job_id;
      if (jobId && (confirmModal.action === 'cloud_reboot' || confirmModal.action === 'cloud_failover')) {
        setActionJob({
          id: String(jobId),
          title: confirmModal.action === 'cloud_reboot' ? 'Restart Node' : 'Promote to Primary',
        });
      }
      
      toast.success(
        result.message ||
        (confirmModal.action === 'promote' ? `Failover initiated. ${node.hostname || node.ip} will become Primary.` :
        confirmModal.action === 'cloud_reboot' || confirmModal.action === 'restart' ? `Restart initiated for ${node.hostname || node.ip}` :
        confirmModal.action === 'cloud_failover' ? `Failover initiated for ${node.hostname || node.ip}` :
        confirmModal.action === 'start' ? `Start initiated for ${node.hostname || node.ip}` :
        confirmModal.action === 'stop' ? `Stop initiated for ${node.hostname || node.ip}` :
        `Node ${node.hostname || node.ip} removed from cluster`)
      );

      // Refresh the cluster data after a short delay to ensure backend has committed
      if (onRefresh) {
        // Immediate refresh
        onRefresh();
        // Also refresh after 2 seconds to ensure we get the updated status
        setTimeout(() => {
          onRefresh();
        }, 2000);
      }

    } catch (error: any) {
      toast.error(error.message || 'Operation failed');
    } finally {
      setIsLoading(false);
      setConfirmModal({ ...confirmModal, open: false });
    }
  };

  // Calculate status counts
  const statusCounts = useMemo(() => {
    const counts = {
      operational: 0,
      failed: 0,
      offline: 0,
      shutdown: 0,
      recovering: 0,
      unknown: 0,
      all: cluster.nodes.length,
    };
    
    cluster.nodes.forEach(node => {
      const status = getNodeStatus(node);
      counts[status]++;
    });
    
    return counts;
  }, [cluster.nodes]);

  // Filter and sort nodes
  const filteredNodes = useMemo(() => {
    let nodes = [...cluster.nodes];
    
    // Filter by status
    if (statusFilter !== 'all') {
      nodes = nodes.filter(node => getNodeStatus(node) === statusFilter);
    }
    
    // Sort
    nodes.sort((a, b) => {
      let aVal: string | number = '';
      let bVal: string | number = '';
      
      switch (sortField) {
        case 'hostname':
          aVal = a.hostname || a.ip;
          bVal = b.hostname || b.ip;
          break;
        case 'port':
          aVal = a.port || 0;
          bVal = b.port || 0;
          break;
        case 'status':
          aVal = getNodeStatus(a);
          bVal = getNodeStatus(b);
          break;
        case 'type':
          aVal = getNodeType(a, cluster.engine);
          bVal = getNodeType(b, cluster.engine);
          break;
        case 'role':
          aVal = getNodeRole(a);
          bVal = getNodeRole(b);
          break;
        case 'version':
          aVal = a.version || cluster.version || '';
          bVal = b.version || cluster.version || '';
          break;
        case 'lastSeen':
          aVal = a.updatedAt || a.lastSeen || '';
          bVal = b.updatedAt || b.lastSeen || '';
          break;
      }
      
      if (typeof aVal === 'string' && typeof bVal === 'string') {
        return sortDirection === 'asc' 
          ? aVal.localeCompare(bVal) 
          : bVal.localeCompare(aVal);
      }
      
      return sortDirection === 'asc' 
        ? (aVal as number) - (bVal as number) 
        : (bVal as number) - (aVal as number);
    });
    
    return nodes;
  }, [cluster.nodes, cluster.engine, cluster.version, statusFilter, sortField, sortDirection]);

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDirection(sortDirection === 'asc' ? 'desc' : 'asc');
    } else {
      setSortField(field);
      setSortDirection('asc');
    }
  };

  const SortIcon = ({ field }: { field: SortField }) => {
    if (sortField !== field) {
      return <ChevronUp className="h-3 w-3 text-gray-300" />;
    }
    return sortDirection === 'asc' 
      ? <ChevronUp className="h-3 w-3 text-gray-600" />
      : <ChevronDown className="h-3 w-3 text-gray-600" />;
  };

  return (
    <div className="space-y-6">
      {/* Sub Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="flex gap-6">
          <button
            onClick={() => setActiveSubTab('list')}
            className={clsx(
              'pb-3 text-sm font-medium border-b-2 transition-colors',
              activeSubTab === 'list'
                ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            Node list
          </button>
          <button
            onClick={() => setActiveSubTab('topology')}
            className={clsx(
              'pb-3 text-sm font-medium border-b-2 transition-colors',
              activeSubTab === 'topology'
                ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            Topology
          </button>
        </nav>
            </div>

      {activeSubTab === 'list' && (
        <>
          {/* Status Summary Cards */}
          <div className="grid grid-cols-7 gap-4">
            {[
              { key: 'operational', label: 'Operational', color: 'text-green-600' },
              { key: 'failed', label: 'Failed', color: 'text-gray-900 dark:text-white' },
              { key: 'offline', label: 'Offline', color: 'text-red-600' },
              { key: 'shutdown', label: 'Shut Down', color: 'text-gray-900 dark:text-white' },
              { key: 'recovering', label: 'Recovering', color: 'text-gray-900 dark:text-white' },
              { key: 'unknown', label: 'Unknown State', color: 'text-gray-900 dark:text-white' },
              { key: 'all', label: 'All', color: 'text-gray-900 dark:text-white' },
            ].map(({ key, label, color }) => (
              <button
                key={key}
                onClick={() => setStatusFilter(key as StatusFilter)}
                className={clsx(
                  'rounded-lg border p-4 text-left transition-all',
                  statusFilter === key
                    ? 'border-blue-500 bg-blue-50 dark:bg-blue-900/20'
                    : 'border-gray-200 bg-white hover:border-gray-300 dark:border-neutral-700 dark:bg-neutral-900 dark:hover:border-neutral-600'
                )}
              >
                <div className="text-xs text-gray-500 dark:text-neutral-400">{label}</div>
                <div className={clsx('text-2xl font-semibold', color)}>
                  {statusCounts[key as keyof typeof statusCounts]}
                        </div>
              </button>
            ))}
                    </div>

          {/* Node List Table */}
          <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-visible">
            <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800">
                  <th className="px-4 py-3 text-left">
                    <button 
                      onClick={() => handleSort('hostname')}
                      className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400 hover:text-gray-900 dark:hover:text-white"
                    >
                      Hostname
                      <SortIcon field="hostname" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-left">
                    <button 
                      onClick={() => handleSort('port')}
                      className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400 hover:text-gray-900 dark:hover:text-white"
                    >
                      Port
                      <SortIcon field="port" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-left">
                    <button 
                      onClick={() => handleSort('status')}
                      className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400 hover:text-gray-900 dark:hover:text-white"
                    >
                      Status
                      <SortIcon field="status" />
                      <Filter className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-left">
                    <button 
                      onClick={() => handleSort('type')}
                      className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400 hover:text-gray-900 dark:hover:text-white"
                    >
                      Type
                      <SortIcon field="type" />
                      <Filter className="h-3 w-3" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-left">
                    <button 
                      onClick={() => handleSort('role')}
                      className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400 hover:text-gray-900 dark:hover:text-white"
                    >
                      Role
                      <SortIcon field="role" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-left">
                    <button 
                      onClick={() => handleSort('version')}
                      className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400 hover:text-gray-900 dark:hover:text-white"
                    >
                      Version
                      <SortIcon field="version" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-left">
                    <button 
                      onClick={() => handleSort('lastSeen')}
                      className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400 hover:text-gray-900 dark:hover:text-white"
                    >
                      Last seen
                      <SortIcon field="lastSeen" />
                    </button>
                  </th>
                  <th className="px-4 py-3 text-center text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-400">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 dark:divide-neutral-700">
                {filteredNodes.map((node) => {
                  const status = getNodeStatus(node);
                  const nodeType = getNodeType(node, cluster.engine);
                  const nodeRole = getNodeRole(node);
                  const nodeVersion = node.version || cluster.version || '';
                  
                  return (
                    <tr 
                      key={node.id} 
                      className="hover:bg-gray-50 dark:hover:bg-neutral-800/50"
                    >
                      <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                        {node.hostname || node.ip}
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">
                        {node.port || (nodeType === 'PostgreSQL' ? 5432 : nodeType === 'HAProxy' ? 9600 : '-')}
                      </td>
                      <td className="px-4 py-3">
                        <span className={clsx(
                          'inline-flex items-center gap-1.5 text-sm font-medium',
                          status === 'operational' && 'text-green-600',
                          status === 'offline' && 'text-red-600',
                          status === 'failed' && 'text-red-600',
                          status === 'recovering' && 'text-yellow-600',
                          status === 'unknown' && 'text-gray-500',
                        )}>
                          <span className={clsx(
                            'h-2 w-2 rounded-full',
                            status === 'operational' && 'bg-green-500',
                            status === 'offline' && 'bg-red-500',
                            status === 'failed' && 'bg-red-500',
                            status === 'recovering' && 'bg-yellow-500',
                            status === 'unknown' && 'bg-gray-400',
                          )} />
                          {status === 'operational' ? 'Operational' : 
                           status === 'offline' ? 'Offline' :
                           status === 'failed' ? 'Failed' :
                           status === 'recovering' ? 'Recovering' : 'Unknown'}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <span className={clsx(
                          'text-sm',
                          nodeType === 'PostgreSQL' && 'text-blue-600 dark:text-blue-400',
                          nodeType === 'HAProxy' && 'text-cyan-600 dark:text-cyan-400',
                          nodeType === 'PgBouncer' && 'text-green-600 dark:text-green-400',
                          nodeType === 'Prometheus' && 'text-orange-600 dark:text-orange-400',
                          nodeType === 'Redis' && 'text-red-600 dark:text-red-400',
                          !['PostgreSQL', 'HAProxy', 'PgBouncer', 'Prometheus', 'Redis'].includes(nodeType) && 'text-gray-600 dark:text-neutral-400'
                        )}>
                          {nodeType}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400">
                        {nodeRole}
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-400 max-w-[200px] truncate" title={nodeVersion}>
                        {nodeVersion || '-'}
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-500 dark:text-neutral-400">
                        {formatLastSeen(node.updatedAt || node.lastSeen)}
                      </td>
                      <td className="px-4 py-3 text-center relative">
                        <div className="relative">
                          <button
                            onClick={(e) => {
                              const rect = e.currentTarget.getBoundingClientRect();
                              setMenuPosition({
                                top: rect.bottom + window.scrollY,
                                right: window.innerWidth - rect.right,
                              });
                              setActionMenuOpen(actionMenuOpen === node.id ? null : node.id);
                            }}
                            className="action-menu-button inline-flex items-center justify-center rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
                          >
                            <MoreHorizontal className="h-4 w-4" />
                          </button>
                          
                          {actionMenuOpen === node.id && menuPosition && (
                            <div 
                              className="action-menu-container fixed z-50 mt-1 w-48 rounded-lg border border-gray-200 bg-white py-1 shadow-xl dark:border-neutral-700 dark:bg-neutral-800 max-h-96 overflow-y-auto"
                              style={{
                                top: `${menuPosition.top}px`,
                                right: `${menuPosition.right}px`,
                              }}
                            >
                            {isCloudManaged ? (
                              <CloudNodeMenu
                                node={node}
                                instances={cloudInstances}
                                loading={cloudActivity.isLoading}
                                error={cloudActivity.error instanceof Error ? cloudActivity.error.message : ''}
                                onPromote={(instance) => {
                                  setActionMenuOpen(null);
                                  setMenuPosition(null);
                                  setConfirmModal({
                                    open: true,
                                    action: 'cloud_failover',
                                    node,
                                    instanceId: instance.id,
                                    title: 'Promote to Primary',
                                    message: `Promote ${instance.id} to writer? Connections drop briefly. The instance is not deleted.`,
                                    confirmText: 'Promote',
                                    confirmColor: 'blue',
                                  });
                                }}
                                onRestart={(instance) => {
                                  setActionMenuOpen(null);
                                  setMenuPosition(null);
                                  setConfirmModal({
                                    open: true,
                                    action: 'cloud_reboot',
                                    node,
                                    instanceId: instance.id,
                                    title: 'Restart Node',
                                    message: `Restart ${instance.id}? It will be unavailable for a few minutes and will not be deleted.`,
                                    confirmText: 'Restart',
                                    confirmColor: 'yellow',
                                  });
                                }}
                              />
                            ) : (
                              <>
                            {nodeRole === 'Replica' && (
                              <>
                                <button 
                                  onClick={() => handlePromoteToPrimary(node)}
                                  className="w-full flex items-center gap-2 px-4 py-2 text-sm text-blue-600 hover:bg-blue-50 dark:text-blue-400 dark:hover:bg-blue-900/20 font-medium"
                                >
                                  <ArrowUpCircle className="h-4 w-4" />
                                  Promote to Primary
                                </button>
                                <div className="my-1 border-t border-gray-200 dark:border-neutral-700" />
                              </>
                            )}
                            <button 
                              onClick={() => handleSSHConsole(node)}
                              className="w-full flex items-center gap-2 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                            >
                              <Terminal className="h-4 w-4" />
                              SSH Console
                            </button>
                            {(status === 'offline' || status === 'failed' || status === 'shutdown') && (
                              <>
                                <button 
                                  onClick={() => handleStartNode(node)}
                                  className="w-full flex items-center gap-2 px-4 py-2 text-sm text-green-600 hover:bg-green-50 dark:text-green-400 dark:hover:bg-green-900/20"
                                >
                                  <Play className="h-4 w-4" />
                                  Start Node
                                </button>
                                <div className="my-1 border-t border-gray-200 dark:border-neutral-700" />
                              </>
                            )}
                            {status === 'operational' && (
                              <>
                                <button 
                                  onClick={() => handleRestartNode(node)}
                                  className="w-full flex items-center gap-2 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                                >
                                  <RotateCcw className="h-4 w-4" />
                                  Restart Node
                                </button>
                                <button 
                                  onClick={() => handleStopNode(node)}
                                  className="w-full flex items-center gap-2 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                                >
                                  <Square className="h-4 w-4" />
                                  Stop Node
                                </button>
                              </>
                            )}
                            <button 
                              onClick={() => handleConfigure(node)}
                              className="w-full flex items-center gap-2 px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                            >
                              <Settings className="h-4 w-4" />
                              Configure
                            </button>
                            <div className="my-1 border-t border-gray-200 dark:border-neutral-700" />
                            <button 
                              onClick={() => handleRemoveNode(node)}
                              className="w-full flex items-center gap-2 px-4 py-2 text-sm text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20"
                            >
                              <Trash2 className="h-4 w-4" />
                              Remove Node
                            </button>
                              </>
                            )}
                        </div>
                      )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            
            {/* Footer */}
            <div className="border-t border-gray-200 px-4 py-3 text-sm text-gray-500 dark:border-neutral-700 dark:text-neutral-400">
              Showing 1-{filteredNodes.length} out of {cluster.nodes.length}
                    </div>
            </div>
                  </div>
        </>
      )}

      {activeSubTab === 'topology' && (
        <TopologyDiagram 
          cluster={{
            name: '',
            engine: cluster.engine,
            version: cluster.version,
            topology: cluster.topology,
            nodes: cluster.nodes.map(n => ({
              ...n,
              type: getNodeType(n, cluster.engine).toLowerCase(),
            })),
            labels: cluster.labels,
            endpoints: cluster.endpoints,
          }}
          services={services}
        />
      )}

      {actionJob && (
        <ClusterProvisioningProgress
          clusterId={clusterId}
          jobId={actionJob.id}
          title={actionJob.title}
          onClose={() => setActionJob(null)}
          onComplete={() => onRefresh?.()}
        />
      )}

      {/* Confirmation Modal */}
      {confirmModal.open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          {/* Backdrop */}
          <div 
            className="absolute inset-0 bg-black/50" 
            onClick={() => !isLoading && setConfirmModal({ ...confirmModal, open: false })}
          />
          
          {/* Modal */}
          <div className="relative w-full max-w-md rounded-xl bg-white p-6 shadow-xl dark:bg-neutral-800">
            <button
              onClick={() => !isLoading && setConfirmModal({ ...confirmModal, open: false })}
              className="absolute right-4 top-4 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300"
              disabled={isLoading}
            >
              <X className="h-5 w-5" />
            </button>
            
            <div className="flex items-start gap-4">
              <div className={clsx(
                'flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-full',
                confirmModal.confirmColor === 'red' && 'bg-red-100 dark:bg-red-900/30',
                confirmModal.confirmColor === 'yellow' && 'bg-yellow-100 dark:bg-yellow-900/30',
                confirmModal.confirmColor === 'blue' && 'bg-blue-100 dark:bg-blue-900/30',
              )}>
                <AlertTriangle className={clsx(
                  'h-5 w-5',
                  confirmModal.confirmColor === 'red' && 'text-red-600',
                  confirmModal.confirmColor === 'yellow' && 'text-yellow-600',
                  confirmModal.confirmColor === 'blue' && 'text-blue-600',
                )} />
              </div>
              
              <div className="flex-1">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                  {confirmModal.title}
                </h3>
                {confirmModal.action === 'ssh_console' && confirmModal.node ? (
                  <div className="mt-4 space-y-3">
                    <p className="text-sm text-gray-600 dark:text-neutral-400">
                      Use this command to connect via SSH:
                    </p>
                    <div className="rounded-lg bg-gray-100 dark:bg-neutral-700 p-4 border border-gray-300 dark:border-neutral-600">
                      <code className="text-sm font-mono text-gray-900 dark:text-white break-all select-all">
                        ssh root@{confirmModal.node.ip || confirmModal.node.hostname}
                      </code>
                    </div>
                    <p className="text-xs text-gray-500 dark:text-neutral-400">
                      Click "Copy Command" to copy to clipboard
                    </p>
                  </div>
                ) : (
                  <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400 whitespace-pre-line">
                    {confirmModal.message}
                  </p>
                )}
              </div>
            </div>
            
            <div className="mt-6 flex justify-end gap-3">
              <button
                onClick={() => setConfirmModal({ ...confirmModal, open: false })}
                disabled={isLoading}
                className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-700"
              >
                Cancel
              </button>
              <button
                onClick={executeAction}
                disabled={isLoading}
                className={clsx(
                  'rounded-lg px-4 py-2 text-sm font-medium text-white disabled:opacity-50 flex items-center gap-2',
                  confirmModal.confirmColor === 'red' && 'bg-red-600 hover:bg-red-700',
                  confirmModal.confirmColor === 'yellow' && 'bg-yellow-600 hover:bg-yellow-700',
                  confirmModal.confirmColor === 'blue' && 'bg-blue-600 hover:bg-blue-700',
                  confirmModal.confirmColor === 'green' && 'bg-green-600 hover:bg-green-700',
                )}
              >
                {isLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                {confirmModal.confirmText}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
