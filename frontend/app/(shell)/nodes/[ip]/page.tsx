"use client";
import { useState, useMemo, useEffect } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Server,
  Database,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Loader2,
  ArrowLeft,
  RefreshCw,
  HardDrive,
  Cpu,
  MemoryStick,
  Activity,
  Globe,
  Clock,
  Layers,
  Play,
  Square,
  Info,
  Monitor,
  Disc,
  Network,
  Box,
} from 'lucide-react';
import clsx from 'clsx';

// Official Redis Logo SVG Component
const RedisLogo = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 128 128" className={className}>
    <path fill="#A41E11" d="M121.8 93.1c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1S13 98.1 6.3 94.9c-3.3-1.6-5.1-2.9-5.1-4.2V75.1s48-10.5 55.8-13.2c7.8-2.8 10.4-2.9 17-.5s46.1 9.5 52.6 11.9v15.6c0 1.3-1.5 2.7-4.8 4.2z"/>
    <path fill="#D82C20" d="M121.8 77.5c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1-5.8-2.8-42.7-17.7-49.4-20.6C-.3 76.4-.3 74.5 6.3 71.6 13 68.7 48.3 54.2 55.7 51.6c7.4-2.6 10.4-2.8 17-.6 6.6 2.2 41.4 16.6 48.2 19.5 6.6 2.9 7.6 3.9.9 7z"/>
    <path fill="#A41E11" d="M121.8 71.9c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1S13 76.8 6.3 73.6c-3.3-1.6-5.1-2.9-5.1-4.2V53.8s48-10.5 55.8-13.2c7.8-2.8 10.4-2.9 17-.5s46.1 9.5 52.6 11.9v15.6c0 1.3-1.5 2.7-4.8 4.3z"/>
    <path fill="#D82C20" d="M121.8 56.2c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1-5.8-2.8-42.7-17.7-49.4-20.6-6.6-2.9-6.6-4.8.1-7.7 6.7-2.9 42-17.4 49.4-20 7.4-2.6 10.4-2.8 17-.6 6.6 2.2 41.4 16.6 48.2 19.5 6.6 2.9 7.5 3.9.8 6.8z"/>
    <path fill="#A41E11" d="M121.8 50.4c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1S13 55.2 6.3 52.1c-3.3-1.6-5.1-2.9-5.1-4.2V32.3s48-10.5 55.8-13.2c7.8-2.8 10.4-2.9 17-.5s46.1 9.5 52.6 11.9v15.6c0 1.3-1.5 2.7-4.8 4.3z"/>
    <path fill="#D82C20" d="M121.8 34.7c-6.7 3.5-41.4 17.7-48.8 21.6-7.4 3.9-11.5 3.8-17.3 1-5.8-2.8-42.7-17.7-49.4-20.6-6.6-3-6.6-4.9.1-7.8C13 26 48.3 11.5 55.7 8.9c7.4-2.6 10.4-2.8 17-.6 6.6 2.2 41.4 16.6 48.2 19.5 6.6 2.9 7.5 3.9.9 6.9z"/>
    <path fill="#FFF" d="M80.4 26.1 67.9 31l-3.5-5.5-7.7 8.2-11.8-4.1 6.1 8.5-3.6 5.7 11.1-1.3 4.5 7.7 3.4-10.5 14-3.3-9.7-4.7 9.7-5.6zm-31.6 8.4-15.8 6.4 15.8 6.1 16.1-6.1-16.1-6.4z"/>
    <ellipse fill="#FFF" cx="91.4" cy="38.3" rx="10.2" ry="4"/>
  </svg>
);

// Official PostgreSQL Logo SVG Component
const PostgreSQLLogo = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 432.071 445.383" className={className}>
    <g fill="#336791">
      <path d="M323.205 324.227c2.833-23.601 1.984-27.062 19.563-23.239l4.463.392c13.517.615 31.199-2.174 41.587-7 22.362-10.376 35.622-27.7 13.572-23.148-50.297 10.376-53.755-6.655-53.755-6.655 53.111-78.803 75.313-178.836 56.149-203.322-52.27-66.79-142.752-35.2-144.262-34.38l-.486.087c-9.938-2.063-21.06-3.292-33.554-3.496-22.761-.374-40.032 5.967-53.133 15.904 0 0-161.408-66.498-153.899 83.628 1.597 31.936 45.777 241.655 98.47 178.31 19.259-23.163 37.871-42.748 37.871-42.748 9.242 6.14 20.307 9.272 31.912 8.147l.897-.765c-.281 2.876-.157 5.689.359 9.019-13.572 15.167-9.584 17.83-36.723 23.416-27.457 5.659-11.326 15.734-.797 18.367 12.768 3.193 42.305 7.716 62.268-20.224l-.795 3.188c5.325 4.26 4.965 30.619 5.72 49.452.756 18.834 2.017 36.409 5.856 46.771 3.839 10.36 8.369 37.05 44.036 29.406 29.809-6.388 52.6-15.582 54.677-101.107"/>
    </g>
  </svg>
);

interface NodeInfo {
  id: string;
  ip: string;
  hostname?: string;
  role?: string;
  state?: string;
  status?: string;
  zone?: string;
  machine_type?: string;
  storage_gb?: number;
  labels?: Record<string, any>;
  created_at?: string;
  cluster_id: string;
  cluster_name: string;
  cluster_engine: string;
  cluster_version: string;
  cluster_environment: string;
}

interface ServiceInfo {
  name: string;
  type?: string;
  port?: number | string;
  status?: string;
  role?: string;
  version?: string;
}

interface NodeMetrics {
  cpuUsage?: number;
  memoryUsage?: number;
  memoryTotal?: number;
  memoryUsed?: number;
  diskUsage?: number;
  diskTotal?: number;
  diskUsed?: number;
  cpuCores?: number;
  cpuModel?: string;
  loadAverage?: (number | null)[];
  uptime?: number;
  // Network metrics
  networkRxBytes?: number;
  networkTxBytes?: number;
  networkRxPackets?: number;
  networkTxPackets?: number;
  networkRxErrors?: number;
  networkTxErrors?: number;
  networkRxDrops?: number;
  networkTxDrops?: number;
  // Disk I/O metrics
  diskReadBytes?: number;
  diskWriteBytes?: number;
  diskReadIOPS?: number;
  diskWriteIOPS?: number;
  diskReadTime?: number;
  diskWriteTime?: number;
  // Swap metrics
  swapTotal?: number;
  swapUsed?: number;
  swapFree?: number;
  swapUsage?: number;
  // File descriptors
  fileDescriptorsOpen?: number;
  fileDescriptorsMax?: number;
  fileDescriptorsUsage?: number;
  status?: string;
}

const formatBytes = (bytes: number) => {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
};

const formatUptime = (seconds: number) => {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${mins}m`;
  return `${mins}m`;
};

const getStatusColor = (status?: string) => {
  const s = (status || '').toLowerCase();
  if (['ready', 'running', 'online', 'healthy', 'active'].includes(s)) return 'text-green-500';
  if (['stopped', 'offline', 'failed', 'error', 'inactive'].includes(s)) return 'text-red-500';
  if (['starting', 'stopping', 'pending'].includes(s)) return 'text-yellow-500';
  return 'text-gray-500';
};

const getServiceIcon = (type?: string, name?: string) => {
  const t = (type || name || '').toLowerCase();
  if (t.includes('postgres')) return PostgreSQLLogo;
  if (t.includes('redis')) return RedisLogo;
  if (t.includes('patroni')) return Layers;
  if (t.includes('etcd')) return Database;
  if (t.includes('haproxy')) return Network;
  if (t.includes('pgbouncer')) return Layers;
  if (t.includes('exporter')) return Activity;
  if (t.includes('sentinel')) return Monitor;
  return Box;
};

export default function NodeDetailPage() {
  const params = useParams();
  const router = useRouter();
  const nodeIp = decodeURIComponent(params.ip as string);
  
  const [activeTab, setActiveTab] = useState<'overview' | 'services' | 'clusters'>('overview');

  // Fetch all clusters to find this node
  const { data: clustersData, isLoading: isLoadingClusters } = useQuery({
    queryKey: ['clusters'],
    queryFn: async () => {
      const response = await api.get('/clusters');
      return response.data;
    },
  });

  // Find node info and related clusters
  const { nodeInfo, relatedClusters, allServicesOnNode } = useMemo(() => {
    const clustersList = Array.isArray(clustersData)
      ? clustersData
      : clustersData?.clusters || clustersData?.data || [];
    
    let foundNode: NodeInfo | null = null;
    const clusters: any[] = [];
    const services: ServiceInfo[] = [];

    for (const cluster of clustersList) {
      if (cluster.nodes && Array.isArray(cluster.nodes)) {
        for (const node of cluster.nodes) {
          if (node.ip === nodeIp) {
            if (!foundNode) {
              foundNode = {
                ...node,
                cluster_id: cluster.id,
                cluster_name: cluster.name,
                cluster_engine: cluster.engine,
                cluster_version: cluster.version,
                cluster_environment: cluster.environment,
              };
            }
            clusters.push({
              id: cluster.id,
              name: cluster.name,
              engine: cluster.engine,
              version: cluster.version,
              environment: cluster.environment,
              topology: cluster.topology,
              status: cluster.status,
              role: node.role,
            });
          }
        }
      }
    }

    return {
      nodeInfo: foundNode,
      relatedClusters: clusters,
      allServicesOnNode: services,
    };
  }, [clustersData, nodeIp]);

  // Fetch services for each related cluster
  const { data: servicesData } = useQuery({
    queryKey: ['node-services', nodeIp, relatedClusters.map(c => c.id)],
    queryFn: async () => {
      const allServices: ServiceInfo[] = [];
      for (const cluster of relatedClusters) {
        try {
          const response = await api.get(`/clusters/${cluster.id}/services`);
          const data = response.data;
          if (data?.services) {
            for (const service of data.services) {
              if (service.node === nodeIp) {
                allServices.push(service);
              }
            }
          }
        } catch (e) {
          console.error(`Failed to fetch services for cluster ${cluster.id}:`, e);
        }
      }
      return allServices;
    },
    enabled: relatedClusters.length > 0,
  });

  // Fetch node metrics from first related cluster
  const { data: metricsData, isLoading: isLoadingMetrics, refetch: refetchMetrics } = useQuery({
    queryKey: ['node-metrics', nodeIp, relatedClusters[0]?.id],
    queryFn: async () => {
      if (!relatedClusters[0]?.id) return null;
      try {
        const response = await api.get(`/clusters/${relatedClusters[0].id}/metrics/nodes`);
        const data = response.data;
        return data?.nodes?.[nodeIp] || null;
      } catch (e) {
        console.error('Failed to fetch node metrics:', e);
        return null;
      }
    },
    enabled: relatedClusters.length > 0,
    refetchInterval: 15000, // Refresh every 15 seconds
  });

  const nodeMetrics: NodeMetrics = metricsData || {};
  const services = servicesData || [];

  const isLoading = isLoadingClusters;

  if (isLoading) {
    return (
      <div className="flex min-h-[400px] items-center justify-center">
        <div className="flex flex-col items-center gap-4">
          <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
          <p className="text-sm text-gray-500 dark:text-neutral-400">Loading node details...</p>
        </div>
      </div>
    );
  }

  if (!nodeInfo) {
    return (
      <div className="flex min-h-[400px] items-center justify-center">
        <div className="flex flex-col items-center gap-4 text-center">
          <Server className="h-12 w-12 text-gray-400" />
          <p className="text-lg font-medium text-gray-900 dark:text-white">Node not found</p>
          <p className="text-sm text-gray-500 dark:text-neutral-400">
            No node with IP {nodeIp} was found in any cluster
          </p>
          <Link
            href="/nodes"
            className="mt-2 inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to Nodes
          </Link>
        </div>
      </div>
    );
  }

  const cpuUsage = nodeMetrics.cpuUsage ?? 0;
  const memoryUsage = nodeMetrics.memoryUsage ?? 0;
  const diskUsage = nodeMetrics.diskUsage ?? 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex items-start gap-4">
          <Link
            href="/nodes"
            className="mt-1 rounded-lg border border-gray-300 p-2 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
          >
            <ArrowLeft className="h-5 w-5 text-gray-600 dark:text-neutral-400" />
          </Link>
          <div>
            <div className="flex items-center gap-3">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500 to-indigo-600 shadow-lg">
                <Server className="h-6 w-6 text-white" />
              </div>
              <div>
                <h1 className="text-2xl font-bold text-gray-900 dark:text-white">
                  {nodeInfo.hostname || nodeInfo.ip}
                </h1>
                <p className="font-mono text-sm text-gray-500 dark:text-neutral-400">{nodeInfo.ip}</p>
              </div>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <span className={clsx(
                "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium",
                ['ready', 'running', 'online', 'healthy'].includes((nodeInfo.status || nodeInfo.state || '').toLowerCase())
                  ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                  : "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300"
              )}>
                {['ready', 'running', 'online', 'healthy'].includes((nodeInfo.status || nodeInfo.state || '').toLowerCase()) 
                  ? <CheckCircle2 className="h-3 w-3" /> 
                  : <AlertTriangle className="h-3 w-3" />}
                {nodeInfo.status || nodeInfo.state || 'Unknown'}
              </span>
              <span className="inline-flex rounded-full bg-blue-100 px-3 py-1 text-xs font-medium text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">
                {nodeInfo.role || 'Node'}
              </span>
              {nodeInfo.zone && (
                <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-3 py-1 text-xs font-medium text-gray-700 dark:bg-gray-800 dark:text-gray-300">
                  <Globe className="h-3 w-3" />
                  {nodeInfo.zone}
                </span>
              )}
            </div>
          </div>
        </div>
        <button
          onClick={() => refetchMetrics()}
          className="inline-flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {/* Resource Usage Cards - Enhanced Design */}
      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        {/* CPU Usage */}
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-blue-50/50 p-6 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-blue-950/20">
          <div className="relative z-10">
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="rounded-xl bg-gradient-to-br from-blue-500 to-blue-600 p-3 shadow-lg">
                  <Cpu className="h-6 w-6 text-white" />
                </div>
                <div>
                  <p className="text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">CPU</p>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {cpuUsage > 0 ? `${cpuUsage.toFixed(1)}%` : '—'}
                  </p>
                </div>
              </div>
            </div>
            {nodeMetrics.cpuCores && (
              <p className="mb-3 text-xs text-gray-600 dark:text-neutral-400">
                {nodeMetrics.cpuCores} cores {nodeMetrics.cpuModel && `• ${nodeMetrics.cpuModel.split(' ').slice(0, 2).join(' ')}`}
              </p>
            )}
            <div className="relative h-3 w-full overflow-hidden rounded-full bg-gray-200/60 dark:bg-neutral-700/60">
              <div 
                className={clsx(
                  "h-full rounded-full transition-all duration-500 ease-out",
                  cpuUsage > 90 ? "bg-gradient-to-r from-red-500 to-red-600" 
                  : cpuUsage > 70 ? "bg-gradient-to-r from-yellow-500 to-yellow-600" 
                  : "bg-gradient-to-r from-blue-500 to-blue-600"
                )}
                style={{ width: `${Math.min(cpuUsage, 100)}%` }}
              />
            </div>
          </div>
          <div className="absolute -right-8 -top-8 h-24 w-24 rounded-full bg-blue-500/10 blur-2xl" />
        </div>

        {/* Memory Usage */}
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-purple-50/50 p-6 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-purple-950/20">
          <div className="relative z-10">
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="rounded-xl bg-gradient-to-br from-purple-500 to-purple-600 p-3 shadow-lg">
                  <MemoryStick className="h-6 w-6 text-white" />
                </div>
                <div>
                  <p className="text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Memory</p>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {memoryUsage > 0 ? `${memoryUsage.toFixed(1)}%` : '—'}
                  </p>
                </div>
              </div>
            </div>
            {nodeMetrics.memoryTotal && (
              <p className="mb-3 text-xs font-medium text-gray-700 dark:text-neutral-300">
                {nodeMetrics.memoryUsed ? formatBytes(nodeMetrics.memoryUsed) : '—'} / {formatBytes(nodeMetrics.memoryTotal)}
              </p>
            )}
            <div className="relative h-3 w-full overflow-hidden rounded-full bg-gray-200/60 dark:bg-neutral-700/60">
              <div 
                className={clsx(
                  "h-full rounded-full transition-all duration-500 ease-out",
                  memoryUsage > 90 ? "bg-gradient-to-r from-red-500 to-red-600" 
                  : memoryUsage > 70 ? "bg-gradient-to-r from-yellow-500 to-yellow-600" 
                  : "bg-gradient-to-r from-purple-500 to-purple-600"
                )}
                style={{ width: `${Math.min(memoryUsage, 100)}%` }}
              />
            </div>
          </div>
          <div className="absolute -right-8 -top-8 h-24 w-24 rounded-full bg-purple-500/10 blur-2xl" />
        </div>

        {/* Disk Usage */}
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-orange-50/50 p-6 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-orange-950/20">
          <div className="relative z-10">
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="rounded-xl bg-gradient-to-br from-orange-500 to-orange-600 p-3 shadow-lg">
                  <HardDrive className="h-6 w-6 text-white" />
                </div>
                <div>
                  <p className="text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Disk</p>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {diskUsage > 0 ? `${diskUsage.toFixed(1)}%` : '—'}
                  </p>
                </div>
              </div>
            </div>
            {nodeMetrics.diskTotal ? (
              <p className="mb-3 text-xs font-medium text-gray-700 dark:text-neutral-300">
                {nodeMetrics.diskUsed ? formatBytes(nodeMetrics.diskUsed) : '—'} / {formatBytes(nodeMetrics.diskTotal)}
              </p>
            ) : nodeInfo.storage_gb ? (
              <p className="mb-3 text-xs font-medium text-gray-700 dark:text-neutral-300">
                Total: {nodeInfo.storage_gb} GB
              </p>
            ) : null}
            <div className="relative h-3 w-full overflow-hidden rounded-full bg-gray-200/60 dark:bg-neutral-700/60">
              <div 
                className={clsx(
                  "h-full rounded-full transition-all duration-500 ease-out",
                  diskUsage > 90 ? "bg-gradient-to-r from-red-500 to-red-600" 
                  : diskUsage > 70 ? "bg-gradient-to-r from-yellow-500 to-yellow-600" 
                  : "bg-gradient-to-r from-orange-500 to-orange-600"
                )}
                style={{ width: `${Math.min(diskUsage, 100)}%` }}
              />
            </div>
          </div>
          <div className="absolute -right-8 -top-8 h-24 w-24 rounded-full bg-orange-500/10 blur-2xl" />
        </div>

        {/* Uptime & Load */}
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-green-50/50 p-6 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-green-950/20">
          <div className="relative z-10">
            <div className="mb-4 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <div className="rounded-xl bg-gradient-to-br from-green-500 to-green-600 p-3 shadow-lg">
                  <Clock className="h-6 w-6 text-white" />
                </div>
                <div>
                  <p className="text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Uptime</p>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {nodeMetrics.uptime ? formatUptime(nodeMetrics.uptime) : '—'}
                  </p>
                </div>
              </div>
            </div>
            {nodeMetrics.loadAverage && nodeMetrics.loadAverage.filter(l => l !== null).length > 0 && (
              <div className="space-y-2">
                <p className="text-xs font-medium text-gray-600 dark:text-neutral-400">Load Average</p>
                <div className="flex gap-2">
                  {nodeMetrics.loadAverage.filter(l => l !== null).map((load, idx) => (
                    <div key={idx} className="flex-1 rounded-lg bg-gray-100/80 px-2 py-1.5 text-center dark:bg-neutral-800/80">
                      <p className="text-xs font-semibold text-gray-900 dark:text-white">{load!.toFixed(2)}</p>
                      <p className="text-[10px] text-gray-500 dark:text-neutral-400">
                        {idx === 0 ? '1m' : idx === 1 ? '5m' : '15m'}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
          <div className="absolute -right-8 -top-8 h-24 w-24 rounded-full bg-green-500/10 blur-2xl" />
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-800">
        <nav className="-mb-px flex space-x-8">
          {[
            { key: 'overview', label: 'Overview', icon: Info },
            { key: 'services', label: 'Services', icon: Layers },
            { key: 'clusters', label: 'Clusters', icon: Database },
          ].map((tab) => (
            <button
              key={tab.key}
              onClick={() => setActiveTab(tab.key as any)}
              className={clsx(
                'group inline-flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium',
                activeTab === tab.key
                  ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
                  : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
              )}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
              {tab.key === 'services' && services.length > 0 && (
                <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs dark:bg-neutral-800">
                  {services.length}
                </span>
              )}
              {tab.key === 'clusters' && (
                <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs dark:bg-neutral-800">
                  {relatedClusters.length}
                </span>
              )}
            </button>
          ))}
        </nav>
      </div>

      {/* Tab Content */}
      <div className="py-4">
        {activeTab === 'overview' && (
          <div className="space-y-6">
            {/* Server Information & Hardware Specs Grid */}
            <div className="grid gap-6 lg:grid-cols-3">
              {/* Server Information */}
              <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-gray-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-neutral-800/50">
                <div className="relative z-10">
                  <div className="border-b border-gray-200 bg-gradient-to-r from-gray-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-neutral-800/50">
                    <div className="flex items-center gap-3">
                      <div className="rounded-xl bg-gradient-to-br from-gray-500 to-gray-600 p-2.5 shadow-md">
                        <Server className="h-5 w-5 text-white" />
                      </div>
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Server Information</h3>
                    </div>
                  </div>
                  <div className="divide-y divide-gray-100 dark:divide-neutral-800">
                    <div className="flex items-center justify-between px-6 py-3.5 transition-colors hover:bg-gray-50/50 dark:hover:bg-neutral-800/30">
                      <span className="text-sm font-medium text-gray-600 dark:text-neutral-400">IP Address</span>
                      <span className="font-mono text-sm font-semibold text-gray-900 dark:text-white">{nodeInfo.ip}</span>
                    </div>
                    <div className="flex items-center justify-between px-6 py-3.5 transition-colors hover:bg-gray-50/50 dark:hover:bg-neutral-800/30">
                      <span className="text-sm font-medium text-gray-600 dark:text-neutral-400">Hostname</span>
                      <span className="text-sm font-semibold text-gray-900 dark:text-white">{nodeInfo.hostname || '—'}</span>
                    </div>
                    <div className="flex items-center justify-between px-6 py-3.5 transition-colors hover:bg-gray-50/50 dark:hover:bg-neutral-800/30">
                      <span className="text-sm font-medium text-gray-600 dark:text-neutral-400">Role</span>
                      <span className="text-sm font-semibold text-gray-900 dark:text-white">{nodeInfo.role || '—'}</span>
                    </div>
                    <div className="flex items-center justify-between px-6 py-3.5 transition-colors hover:bg-gray-50/50 dark:hover:bg-neutral-800/30">
                      <span className="text-sm font-medium text-gray-600 dark:text-neutral-400">Zone</span>
                      <span className="text-sm font-semibold text-gray-900 dark:text-white">{nodeInfo.zone || '—'}</span>
                    </div>
                    <div className="flex items-center justify-between px-6 py-3.5 transition-colors hover:bg-gray-50/50 dark:hover:bg-neutral-800/30">
                      <span className="text-sm font-medium text-gray-600 dark:text-neutral-400">Machine Type</span>
                      <span className="text-sm font-semibold text-gray-900 dark:text-white">{nodeInfo.machine_type || '—'}</span>
                    </div>
                    <div className="flex items-center justify-between px-6 py-3.5 transition-colors hover:bg-gray-50/50 dark:hover:bg-neutral-800/30">
                      <span className="text-sm font-medium text-gray-600 dark:text-neutral-400">Created</span>
                      <span className="text-sm font-semibold text-gray-900 dark:text-white">
                        {nodeInfo.created_at ? new Date(nodeInfo.created_at).toLocaleDateString() : '—'}
                      </span>
                    </div>
                  </div>
                </div>
                <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-gray-400/5 blur-2xl" />
              </div>

              {/* CPU Specifications */}
              <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-blue-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-blue-950/20">
                <div className="relative z-10">
                  <div className="border-b border-gray-200 bg-gradient-to-r from-blue-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-blue-950/20">
                    <div className="flex items-center gap-3">
                      <div className="rounded-xl bg-gradient-to-br from-blue-500 to-blue-600 p-2.5 shadow-md">
                        <Cpu className="h-5 w-5 text-white" />
                      </div>
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">CPU</h3>
                    </div>
                  </div>
                  <div className="space-y-4 px-6 py-4">
                    <div className="rounded-xl bg-blue-50/50 p-4 dark:bg-blue-950/10">
                      <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Cores</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {nodeMetrics.cpuCores ? `${nodeMetrics.cpuCores}` : '—'}
                      </p>
                    </div>
                    {nodeMetrics.cpuModel && (
                      <div>
                        <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Model</p>
                        <p className="text-sm font-semibold text-gray-900 dark:text-white line-clamp-2">{nodeMetrics.cpuModel}</p>
                      </div>
                    )}
                    {nodeMetrics.cpuUsage !== null && nodeMetrics.cpuUsage !== undefined && (
                      <div>
                        <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Usage</p>
                        <p className="text-lg font-bold text-gray-900 dark:text-white">{nodeMetrics.cpuUsage.toFixed(1)}%</p>
                      </div>
                    )}
                  </div>
                </div>
                <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-blue-400/5 blur-2xl" />
              </div>

              {/* Memory Specifications */}
              <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-purple-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-purple-950/20">
                <div className="relative z-10">
                  <div className="border-b border-gray-200 bg-gradient-to-r from-purple-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-purple-950/20">
                    <div className="flex items-center gap-3">
                      <div className="rounded-xl bg-gradient-to-br from-purple-500 to-purple-600 p-2.5 shadow-md">
                        <MemoryStick className="h-5 w-5 text-white" />
                      </div>
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Memory</h3>
                    </div>
                  </div>
                  <div className="space-y-4 px-6 py-4">
                    {nodeMetrics.memoryTotal && (
                      <>
                        <div className="rounded-xl bg-purple-50/50 p-4 dark:bg-purple-950/10">
                          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Total</p>
                          <p className="text-xl font-bold text-gray-900 dark:text-white">{formatBytes(nodeMetrics.memoryTotal)}</p>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                          <div>
                            <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Used</p>
                            <p className="text-sm font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.memoryUsed ? formatBytes(nodeMetrics.memoryUsed) : '—'}
                            </p>
                          </div>
                          <div>
                            <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Available</p>
                            <p className="text-sm font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.memoryTotal && nodeMetrics.memoryUsed 
                                ? formatBytes(nodeMetrics.memoryTotal - nodeMetrics.memoryUsed) 
                                : '—'}
                            </p>
                          </div>
                        </div>
                        {nodeMetrics.memoryUsage !== null && nodeMetrics.memoryUsage !== undefined && (
                          <div>
                            <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Usage</p>
                            <p className="text-lg font-bold text-gray-900 dark:text-white">{nodeMetrics.memoryUsage.toFixed(1)}%</p>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </div>
                <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-purple-400/5 blur-2xl" />
              </div>
            </div>

            {/* Disk & System Info Grid */}
            <div className="grid gap-6 lg:grid-cols-2">
              {/* Disk Specifications */}
              <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-orange-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-orange-950/20">
                <div className="relative z-10">
                  <div className="border-b border-gray-200 bg-gradient-to-r from-orange-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-orange-950/20">
                    <div className="flex items-center gap-3">
                      <div className="rounded-xl bg-gradient-to-br from-orange-500 to-orange-600 p-2.5 shadow-md">
                        <HardDrive className="h-5 w-5 text-white" />
                      </div>
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Disk Storage</h3>
                    </div>
                  </div>
                  <div className="space-y-4 px-6 py-4">
                    {nodeMetrics.diskTotal ? (
                      <>
                        <div className="rounded-xl bg-orange-50/50 p-4 dark:bg-orange-950/10">
                          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Total</p>
                          <p className="text-xl font-bold text-gray-900 dark:text-white">{formatBytes(nodeMetrics.diskTotal)}</p>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                          <div>
                            <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Used</p>
                            <p className="text-sm font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.diskUsed ? formatBytes(nodeMetrics.diskUsed) : '—'}
                            </p>
                          </div>
                          <div>
                            <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Free</p>
                            <p className="text-sm font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.diskTotal && nodeMetrics.diskUsed 
                                ? formatBytes(nodeMetrics.diskTotal - nodeMetrics.diskUsed) 
                                : '—'}
                            </p>
                          </div>
                        </div>
                        {nodeMetrics.diskUsage !== null && nodeMetrics.diskUsage !== undefined && (
                          <div>
                            <p className="mb-1 text-xs font-medium text-gray-500 dark:text-neutral-400">Usage</p>
                            <p className="text-lg font-bold text-gray-900 dark:text-white">{nodeMetrics.diskUsage.toFixed(1)}%</p>
                          </div>
                        )}
                      </>
                    ) : nodeInfo.storage_gb ? (
                      <div className="rounded-xl bg-orange-50/50 p-4 dark:bg-orange-950/10">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Total</p>
                        <p className="text-xl font-bold text-gray-900 dark:text-white">{nodeInfo.storage_gb} GB</p>
                      </div>
                    ) : (
                      <p className="py-4 text-sm text-gray-500 dark:text-neutral-400">No disk information available</p>
                    )}
                  </div>
                </div>
                <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-orange-400/5 blur-2xl" />
              </div>

              {/* System Info */}
              <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-green-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-green-950/20">
                <div className="relative z-10">
                  <div className="border-b border-gray-200 bg-gradient-to-r from-green-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-green-950/20">
                    <div className="flex items-center gap-3">
                      <div className="rounded-xl bg-gradient-to-br from-green-500 to-green-600 p-2.5 shadow-md">
                        <Activity className="h-5 w-5 text-white" />
                      </div>
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">System</h3>
                    </div>
                  </div>
                  <div className="space-y-4 px-6 py-4">
                    {nodeMetrics.uptime && (
                      <div className="rounded-xl bg-green-50/50 p-4 dark:bg-green-950/10">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Uptime</p>
                        <p className="text-xl font-bold text-gray-900 dark:text-white">{formatUptime(nodeMetrics.uptime)}</p>
                      </div>
                    )}
                    {nodeMetrics.loadAverage && nodeMetrics.loadAverage.filter(l => l !== null).length > 0 && (
                      <div>
                        <p className="mb-2 text-xs font-medium text-gray-500 dark:text-neutral-400">Load Average</p>
                        <div className="grid grid-cols-3 gap-2">
                          {nodeMetrics.loadAverage.filter(l => l !== null).map((load, idx) => (
                            <div key={idx} className="rounded-lg bg-gray-100/80 px-3 py-2.5 text-center dark:bg-neutral-800/80">
                              <p className="text-sm font-bold text-gray-900 dark:text-white">{load!.toFixed(2)}</p>
                              <p className="text-[10px] font-medium text-gray-500 dark:text-neutral-400">
                                {idx === 0 ? '1 min' : idx === 1 ? '5 min' : '15 min'}
                              </p>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
                <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-green-400/5 blur-2xl" />
              </div>
            </div>

            {/* Network & Disk I/O Metrics */}
            <div className="grid gap-6 lg:grid-cols-2">
              {/* Network I/O */}
              <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-indigo-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-indigo-950/20">
                <div className="relative z-10">
                  <div className="border-b border-gray-200 bg-gradient-to-r from-indigo-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-indigo-950/20">
                    <div className="flex items-center gap-3">
                      <div className="rounded-xl bg-gradient-to-br from-indigo-500 to-indigo-600 p-2.5 shadow-md">
                        <Network className="h-5 w-5 text-white" />
                      </div>
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Network I/O</h3>
                    </div>
                  </div>
                  <div className="space-y-4 px-6 py-4">
                    <div className="grid grid-cols-2 gap-4">
                      <div className="rounded-xl bg-indigo-50/50 p-4 dark:bg-indigo-950/10">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Receive</p>
                        <p className="text-lg font-bold text-gray-900 dark:text-white">
                          {nodeMetrics.networkRxBytes ? formatBytes(nodeMetrics.networkRxBytes) + '/s' : '—'}
                        </p>
                        {nodeMetrics.networkRxPackets && (
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
                            {nodeMetrics.networkRxPackets.toFixed(0)} packets/s
                          </p>
                        )}
                      </div>
                      <div className="rounded-xl bg-indigo-50/50 p-4 dark:bg-indigo-950/10">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Transmit</p>
                        <p className="text-lg font-bold text-gray-900 dark:text-white">
                          {nodeMetrics.networkTxBytes ? formatBytes(nodeMetrics.networkTxBytes) + '/s' : '—'}
                        </p>
                        {nodeMetrics.networkTxPackets && (
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
                            {nodeMetrics.networkTxPackets.toFixed(0)} packets/s
                          </p>
                        )}
                      </div>
                    </div>
                    {(nodeMetrics.networkRxErrors || nodeMetrics.networkTxErrors || nodeMetrics.networkRxDrops || nodeMetrics.networkTxDrops) && (
                      <div className="space-y-2 rounded-xl bg-red-50/50 p-3 dark:bg-red-950/10">
                        <p className="text-xs font-medium text-gray-700 dark:text-neutral-300">Errors & Drops</p>
                        <div className="grid grid-cols-2 gap-2 text-xs">
                          {nodeMetrics.networkRxErrors !== null && nodeMetrics.networkRxErrors !== undefined && (
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Rx Errors: </span>
                              <span className="font-semibold text-red-600 dark:text-red-400">{nodeMetrics.networkRxErrors.toFixed(2)}/s</span>
                            </div>
                          )}
                          {nodeMetrics.networkTxErrors !== null && nodeMetrics.networkTxErrors !== undefined && (
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Tx Errors: </span>
                              <span className="font-semibold text-red-600 dark:text-red-400">{nodeMetrics.networkTxErrors.toFixed(2)}/s</span>
                            </div>
                          )}
                          {nodeMetrics.networkRxDrops !== null && nodeMetrics.networkRxDrops !== undefined && (
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Rx Drops: </span>
                              <span className="font-semibold text-orange-600 dark:text-orange-400">{nodeMetrics.networkRxDrops.toFixed(2)}/s</span>
                            </div>
                          )}
                          {nodeMetrics.networkTxDrops !== null && nodeMetrics.networkTxDrops !== undefined && (
                            <div>
                              <span className="text-gray-600 dark:text-neutral-400">Tx Drops: </span>
                              <span className="font-semibold text-orange-600 dark:text-orange-400">{nodeMetrics.networkTxDrops.toFixed(2)}/s</span>
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                </div>
                <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-indigo-400/5 blur-2xl" />
              </div>

              {/* Disk I/O */}
              <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-amber-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-amber-950/20">
                <div className="relative z-10">
                  <div className="border-b border-gray-200 bg-gradient-to-r from-amber-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-amber-950/20">
                    <div className="flex items-center gap-3">
                      <div className="rounded-xl bg-gradient-to-br from-amber-500 to-amber-600 p-2.5 shadow-md">
                        <Disc className="h-5 w-5 text-white" />
                      </div>
                      <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Disk I/O</h3>
                    </div>
                  </div>
                  <div className="space-y-4 px-6 py-4">
                    <div className="grid grid-cols-2 gap-4">
                      <div className="rounded-xl bg-amber-50/50 p-4 dark:bg-amber-950/10">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Read</p>
                        <p className="text-lg font-bold text-gray-900 dark:text-white">
                          {nodeMetrics.diskReadBytes ? formatBytes(nodeMetrics.diskReadBytes) + '/s' : '—'}
                        </p>
                        {nodeMetrics.diskReadIOPS && (
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
                            {nodeMetrics.diskReadIOPS.toFixed(0)} IOPS
                          </p>
                        )}
                        {nodeMetrics.diskReadTime && (
                          <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
                            {nodeMetrics.diskReadTime.toFixed(2)} ms avg
                          </p>
                        )}
                      </div>
                      <div className="rounded-xl bg-amber-50/50 p-4 dark:bg-amber-950/10">
                        <p className="mb-1 text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">Write</p>
                        <p className="text-lg font-bold text-gray-900 dark:text-white">
                          {nodeMetrics.diskWriteBytes ? formatBytes(nodeMetrics.diskWriteBytes) + '/s' : '—'}
                        </p>
                        {nodeMetrics.diskWriteIOPS && (
                          <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
                            {nodeMetrics.diskWriteIOPS.toFixed(0)} IOPS
                          </p>
                        )}
                        {nodeMetrics.diskWriteTime && (
                          <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
                            {nodeMetrics.diskWriteTime.toFixed(2)} ms avg
                          </p>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
                <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-amber-400/5 blur-2xl" />
              </div>
            </div>

            {/* Swap & File Descriptors */}
            {(nodeMetrics.swapTotal || nodeMetrics.fileDescriptorsMax) && (
              <div className="grid gap-6 lg:grid-cols-2">
                {/* Swap Usage */}
                {nodeMetrics.swapTotal && nodeMetrics.swapTotal > 0 && (
                  <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-pink-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-pink-950/20">
                    <div className="relative z-10">
                      <div className="border-b border-gray-200 bg-gradient-to-r from-pink-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-pink-950/20">
                        <div className="flex items-center gap-3">
                          <div className="rounded-xl bg-gradient-to-br from-pink-500 to-pink-600 p-2.5 shadow-md">
                            <MemoryStick className="h-5 w-5 text-white" />
                          </div>
                          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Swap</h3>
                        </div>
                      </div>
                      <div className="space-y-4 px-6 py-4">
                        <div>
                          <div className="mb-2 flex items-center justify-between text-sm">
                            <span className="text-gray-600 dark:text-neutral-400">Usage</span>
                            <span className="font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.swapUsage !== null && nodeMetrics.swapUsage !== undefined 
                                ? `${nodeMetrics.swapUsage.toFixed(1)}%` 
                                : '—'}
                            </span>
                          </div>
                          <div className="relative h-3 w-full overflow-hidden rounded-full bg-gray-200/60 dark:bg-neutral-700/60">
                            <div 
                              className={clsx(
                                "h-full rounded-full transition-all duration-500 ease-out",
                                (nodeMetrics.swapUsage || 0) > 50 ? "bg-gradient-to-r from-red-500 to-red-600" 
                                : (nodeMetrics.swapUsage || 0) > 20 ? "bg-gradient-to-r from-yellow-500 to-yellow-600" 
                                : "bg-gradient-to-r from-pink-500 to-pink-600"
                              )}
                              style={{ width: `${Math.min(nodeMetrics.swapUsage || 0, 100)}%` }}
                            />
                          </div>
                        </div>
                        <div className="grid grid-cols-3 gap-2 text-xs">
                          <div>
                            <p className="text-gray-500 dark:text-neutral-400">Total</p>
                            <p className="font-semibold text-gray-900 dark:text-white">{formatBytes(nodeMetrics.swapTotal)}</p>
                          </div>
                          <div>
                            <p className="text-gray-500 dark:text-neutral-400">Used</p>
                            <p className="font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.swapUsed ? formatBytes(nodeMetrics.swapUsed) : '—'}
                            </p>
                          </div>
                          <div>
                            <p className="text-gray-500 dark:text-neutral-400">Free</p>
                            <p className="font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.swapFree ? formatBytes(nodeMetrics.swapFree) : '—'}
                            </p>
                          </div>
                        </div>
                      </div>
                    </div>
                    <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-pink-400/5 blur-2xl" />
                  </div>
                )}

                {/* File Descriptors */}
                {nodeMetrics.fileDescriptorsMax && (
                  <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-cyan-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-cyan-950/20">
                    <div className="relative z-10">
                      <div className="border-b border-gray-200 bg-gradient-to-r from-cyan-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-cyan-950/20">
                        <div className="flex items-center gap-3">
                          <div className="rounded-xl bg-gradient-to-br from-cyan-500 to-cyan-600 p-2.5 shadow-md">
                            <Box className="h-5 w-5 text-white" />
                          </div>
                          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">File Descriptors</h3>
                        </div>
                      </div>
                      <div className="space-y-4 px-6 py-4">
                        <div>
                          <div className="mb-2 flex items-center justify-between text-sm">
                            <span className="text-gray-600 dark:text-neutral-400">Usage</span>
                            <span className="font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.fileDescriptorsUsage !== null && nodeMetrics.fileDescriptorsUsage !== undefined 
                                ? `${nodeMetrics.fileDescriptorsUsage.toFixed(1)}%` 
                                : '—'}
                            </span>
                          </div>
                          <div className="relative h-3 w-full overflow-hidden rounded-full bg-gray-200/60 dark:bg-neutral-700/60">
                            <div 
                              className={clsx(
                                "h-full rounded-full transition-all duration-500 ease-out",
                                (nodeMetrics.fileDescriptorsUsage || 0) > 80 ? "bg-gradient-to-r from-red-500 to-red-600" 
                                : (nodeMetrics.fileDescriptorsUsage || 0) > 60 ? "bg-gradient-to-r from-yellow-500 to-yellow-600" 
                                : "bg-gradient-to-r from-cyan-500 to-cyan-600"
                              )}
                              style={{ width: `${Math.min(nodeMetrics.fileDescriptorsUsage || 0, 100)}%` }}
                            />
                          </div>
                        </div>
                        <div className="grid grid-cols-2 gap-2 text-xs">
                          <div>
                            <p className="text-gray-500 dark:text-neutral-400">Open</p>
                            <p className="font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.fileDescriptorsOpen?.toLocaleString() || '—'}
                            </p>
                          </div>
                          <div>
                            <p className="text-gray-500 dark:text-neutral-400">Max</p>
                            <p className="font-semibold text-gray-900 dark:text-white">
                              {nodeMetrics.fileDescriptorsMax?.toLocaleString() || '—'}
                            </p>
                          </div>
                        </div>
                      </div>
                    </div>
                    <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-cyan-400/5 blur-2xl" />
                  </div>
                )}
              </div>
            )}

            {/* Labels */}
            <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-white to-gray-50/50 shadow-lg transition-all hover:shadow-xl dark:border-neutral-800 dark:from-neutral-900 dark:to-neutral-800/50">
              <div className="relative z-10">
                <div className="border-b border-gray-200 bg-gradient-to-r from-gray-50 to-transparent px-6 py-4 dark:border-neutral-800 dark:from-neutral-800/50">
                  <div className="flex items-center gap-3">
                    <div className="rounded-xl bg-gradient-to-br from-gray-500 to-gray-600 p-2.5 shadow-md">
                      <Layers className="h-5 w-5 text-white" />
                    </div>
                    <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Labels & Metadata</h3>
                  </div>
                </div>
                <div className="p-6">
                  {nodeInfo.labels && Object.keys(nodeInfo.labels).length > 0 ? (
                    <div className="flex flex-wrap gap-2">
                      {Object.entries(nodeInfo.labels).map(([key, value]) => (
                        <span
                          key={key}
                          className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-gray-100 to-gray-50 px-4 py-2 text-xs font-medium shadow-sm transition-all hover:shadow-md dark:from-neutral-800 dark:to-neutral-700"
                        >
                          <span className="font-semibold text-gray-700 dark:text-neutral-300">{key}:</span>
                          <span className="text-gray-600 dark:text-neutral-400">{String(value)}</span>
                        </span>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm text-gray-500 dark:text-neutral-400">No labels configured</p>
                  )}
                </div>
              </div>
              <div className="absolute -right-12 -top-12 h-32 w-32 rounded-full bg-gray-400/5 blur-2xl" />
            </div>
          </div>
        )}

        {activeTab === 'services' && (
          <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
            <div className="border-b border-gray-200 px-5 py-4 dark:border-neutral-800">
              <h3 className="font-semibold text-gray-900 dark:text-white">Running Services</h3>
              <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                Services detected on this server
              </p>
            </div>
            {services.length > 0 ? (
              <div className="divide-y divide-gray-100 dark:divide-neutral-800">
                {services.map((service, idx) => {
                  const ServiceIcon = getServiceIcon(service.type, service.name);
                  const isRunning = (service.status || '').toLowerCase() === 'running';
                  return (
                    <div key={`${service.name}-${idx}`} className="flex items-center justify-between px-5 py-4">
                      <div className="flex items-center gap-4">
                        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-gray-100 dark:bg-neutral-800">
                          {typeof ServiceIcon === 'function' && ServiceIcon.toString().includes('svg') ? (
                            <ServiceIcon className="h-5 w-5" />
                          ) : (
                            <ServiceIcon className="h-5 w-5 text-gray-500 dark:text-neutral-400" />
                          )}
                        </div>
                        <div>
                          <p className="font-medium text-gray-900 dark:text-white">{service.name}</p>
                          <p className="text-xs text-gray-500 dark:text-neutral-400">
                            {service.type || 'Service'} {service.port && `• Port ${service.port}`}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-3">
                        {service.version && (
                          <span className="text-sm text-gray-500 dark:text-neutral-400">v{service.version}</span>
                        )}
                        <span className={clsx(
                          "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium",
                          isRunning
                            ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                            : "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
                        )}>
                          {isRunning ? <Play className="h-3 w-3" /> : <Square className="h-3 w-3" />}
                          {service.status || 'Unknown'}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center py-12 text-center">
                <Layers className="h-12 w-12 text-gray-300 dark:text-neutral-600" />
                <p className="mt-2 text-sm font-medium text-gray-900 dark:text-white">No services detected</p>
                <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                  Services will appear here once detected
                </p>
              </div>
            )}
          </div>
        )}

        {activeTab === 'clusters' && (
          <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
            <div className="border-b border-gray-200 px-5 py-4 dark:border-neutral-800">
              <h3 className="font-semibold text-gray-900 dark:text-white">Related Clusters</h3>
              <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                Clusters that use this node
              </p>
            </div>
            {relatedClusters.length > 0 ? (
              <div className="divide-y divide-gray-100 dark:divide-neutral-800">
                {relatedClusters.map((cluster) => {
                  const isPostgres = cluster.engine?.toLowerCase().includes('postgres');
                  const isRedis = cluster.engine?.toLowerCase().includes('redis') || cluster.engine?.toLowerCase() === 'valkey';
                  return (
                    <Link
                      key={cluster.id}
                      href={`/clusters/${cluster.id}`}
                      className="flex items-center justify-between px-5 py-4 hover:bg-gray-50 dark:hover:bg-neutral-800/50"
                    >
                      <div className="flex items-center gap-4">
                        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-white shadow ring-1 ring-gray-200 dark:bg-neutral-800 dark:ring-neutral-700">
                          {isPostgres && <PostgreSQLLogo className="h-6 w-6" />}
                          {isRedis && <RedisLogo className="h-6 w-6" />}
                          {!isPostgres && !isRedis && <Database className="h-6 w-6 text-gray-500" />}
                        </div>
                        <div>
                          <p className="font-medium text-gray-900 dark:text-white">{cluster.name}</p>
                          <p className="text-xs text-gray-500 dark:text-neutral-400">
                            {cluster.engine} {cluster.version} • {cluster.topology}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="inline-flex rounded-full bg-blue-100 px-2.5 py-1 text-xs font-medium text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">
                          {cluster.role || 'Node'}
                        </span>
                        <span className={clsx(
                          "inline-flex rounded-full px-2.5 py-1 text-xs font-medium",
                          (cluster.status || '').toLowerCase() === 'running' || (cluster.status || '').toLowerCase() === 'ready'
                            ? "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                            : "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300"
                        )}>
                          {cluster.status || 'Unknown'}
                        </span>
                      </div>
                    </Link>
                  );
                })}
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center py-12 text-center">
                <Database className="h-12 w-12 text-gray-300 dark:text-neutral-600" />
                <p className="mt-2 text-sm font-medium text-gray-900 dark:text-white">No clusters found</p>
                <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                  This node is not part of any cluster
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

