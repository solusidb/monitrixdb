"use client";
import { useState, useMemo } from 'react';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Server,
  Database,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Loader2,
  Search,
  Filter,
  RefreshCw,
  HardDrive,
  Cpu,
  MemoryStick,
  Activity,
  Globe,
  Clock,
} from 'lucide-react';
import clsx from 'clsx';

interface Node {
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
  // Cluster info
  cluster_id: string;
  cluster_name: string;
  cluster_engine: string;
  cluster_version: string;
  cluster_environment: string;
}

interface Cluster {
  id: string;
  name: string;
  engine: string;
  version: string;
  environment: string;
  region?: string;
  nodes?: any[];
}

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
      <path d="M402.395 271.23c-50.302 10.376-53.76-6.655-53.76-6.655 53.111-78.808 75.313-178.843 56.153-203.326-52.27-66.785-142.752-35.2-144.262-34.38l-.486.087c-9.938-2.063-21.06-3.292-33.554-3.496-22.761-.374-40.032 5.967-53.133 15.904 0 0-161.408-66.498-153.899 83.628 1.597 31.936 45.777 241.655 98.47 178.31 19.259-23.163 37.871-42.748 37.871-42.748 9.242 6.14 20.307 9.272 31.912 8.147l.897-.765c-.281 2.876-.157 5.689.359 9.019-13.572 15.167-9.584 17.83-36.723 23.416-27.457 5.659-11.326 15.734-.797 18.367 12.768 3.193 42.307 7.716 62.266-20.224l-.795 3.188c5.325 4.26 9.054 27.711 8.428 48.969-.626 21.259-1.044 35.854 3.147 47.254 4.191 11.4 8.368 37.05 44.042 29.406 29.809-6.388 45.256-22.942 47.405-50.555 1.525-19.631 4.976-16.729 5.194-34.28l2.768-8.309c3.192-26.611.507-35.196 18.872-31.203l4.463.392c13.517.615 31.208-2.174 41.591-7 22.358-10.376 35.618-27.7 13.573-23.148z" fill="#336791"/>
      <path d="M215.866 286.484c-1.385 49.516.348 99.377 5.193 111.495 4.848 12.118 15.223 35.688 50.9 28.045 29.806-6.39 40.651-18.756 45.357-46.051 3.466-20.082 10.148-75.854 11.005-87.281M173.104 38.256S11.583-27.76 19.092 122.37c1.597 31.938 45.779 241.664 98.473 178.316 19.256-23.166 36.671-41.335 36.671-41.335M260.349 26.207c-5.591 1.753 89.848-34.889 144.087 34.417 19.159 24.484-3.043 124.519-56.153 203.329" fill="none" stroke="#fff" strokeWidth="12.4651" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M348.282 263.953s3.461 17.036 53.764 6.653c22.04-4.552 8.776 12.774-13.577 23.155-18.345 8.514-59.474 10.696-60.146-1.069-1.729-30.355 21.647-21.133 19.96-28.739-1.525-6.85-11.979-13.573-18.894-36.471-5.942-19.663-7.143-55.173-7.143-55.173m-185.426 35.392c-.58 54.608-.15 114.86-2.636 135.838" fill="none" stroke="#fff" strokeWidth="12.4651" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M215.233 283.43s-62.725-26.853-25.621-24.547c37.101 2.307 60.008 1.61 94.312-8.017 34.303-9.627 38.313 12.611 38.313 12.611m-107.47-158.534c-.37 16.612-.166 33.301 1.071 38.887 2.626 11.854 10.324 23.611 25.901 22.313" fill="none" stroke="#fff" strokeWidth="12.4651" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M183.444 117.052a7.666 7.666 0 01-.003-15.332c8.848.187 11.377 7.563 11.377 7.563s-.18 7.58-11.374 7.769" fill="#fff"/>
      <path d="M330.185 115.165c-.063 3.986-3.065 7.233-6.712 7.254-3.647.021-6.582-3.186-6.521-7.172.063-3.983 3.065-7.232 6.712-7.253 3.646-.022 6.583 3.186 6.521 7.171z" fill="#fff"/>
      <path d="M350.925 83.963c1.348-3.122 4.512-4.893 7.066-3.956 2.555.937 3.671 4.322 2.323 7.444-1.349 3.122-4.512 4.893-7.066 3.956-2.555-.938-3.672-4.322-2.323-7.444z" fill="#336791"/>
    </g>
  </svg>
);

const getEngineIcon = (engine: string) => {
  const engineLower = engine?.toLowerCase() || '';
  if (engineLower.includes('redis') || engineLower.includes('valkey')) {
    return RedisLogo;
  }
  if (engineLower.includes('postgres') || engineLower.includes('timescale')) {
    return PostgreSQLLogo;
  }
  return Database;
};

const getStatusBadge = (status?: string, state?: string) => {
  const value = (status || state || 'unknown').toLowerCase();
  
  if (['ready', 'running', 'online', 'healthy', 'operational'].includes(value)) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-green-100 px-2.5 py-1 text-xs font-medium text-green-700 dark:bg-green-900/30 dark:text-green-400">
        <CheckCircle2 className="h-3 w-3" />
        {value.charAt(0).toUpperCase() + value.slice(1)}
      </span>
    );
  }
  
  if (['provisioning', 'creating', 'starting', 'pending'].includes(value)) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-100 px-2.5 py-1 text-xs font-medium text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">
        <Loader2 className="h-3 w-3 animate-spin" />
        {value.charAt(0).toUpperCase() + value.slice(1)}
      </span>
    );
  }
  
  if (['failed', 'error', 'stopped', 'offline'].includes(value)) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full bg-red-100 px-2.5 py-1 text-xs font-medium text-red-700 dark:bg-red-900/30 dark:text-red-400">
        <XCircle className="h-3 w-3" />
        {value.charAt(0).toUpperCase() + value.slice(1)}
      </span>
    );
  }
  
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-gray-100 px-2.5 py-1 text-xs font-medium text-gray-700 dark:bg-gray-900/30 dark:text-gray-400">
      <AlertTriangle className="h-3 w-3" />
      {value.charAt(0).toUpperCase() + value.slice(1)}
    </span>
  );
};

const getRoleBadge = (role?: string, engine?: string) => {
  const roleLower = (role || 'unknown').toLowerCase();
  const isRedis = engine?.toLowerCase().includes('redis') || engine?.toLowerCase().includes('valkey');
  
  if (['primary', 'leader', 'master'].includes(roleLower)) {
    return (
      <span className={clsx(
        "inline-flex rounded-full px-2.5 py-1 text-xs font-medium",
        isRedis 
          ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
          : "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
      )}>
        {isRedis ? 'Master' : 'Primary'}
      </span>
    );
  }
  
  if (['replica', 'standby', 'follower'].includes(roleLower)) {
    return (
      <span className="inline-flex rounded-full bg-green-100 px-2.5 py-1 text-xs font-medium text-green-700 dark:bg-green-900/30 dark:text-green-400">
        Replica
      </span>
    );
  }
  
  if (['cluster_node', 'cluster'].includes(roleLower)) {
    return (
      <span className="inline-flex rounded-full bg-red-100 px-2.5 py-1 text-xs font-medium text-red-700 dark:bg-red-900/30 dark:text-red-400">
        Cluster Node
      </span>
    );
  }
  
  return (
    <span className="inline-flex rounded-full bg-gray-100 px-2.5 py-1 text-xs font-medium text-gray-700 dark:bg-gray-900/30 dark:text-gray-400">
      {role || 'Unknown'}
    </span>
  );
};

export default function NodesPage() {
  const [searchQuery, setSearchQuery] = useState('');
  const [roleFilter, setRoleFilter] = useState<string>('all');
  const [engineFilter, setEngineFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');

  // Fetch all clusters
  const { data: clustersData, isLoading, error, refetch } = useQuery({
    queryKey: ['clusters'],
    queryFn: async () => {
      const response = await api.get('/clusters');
      return response.data;
    },
  });

  // Aggregate all nodes from clusters
  const allNodes = useMemo<Node[]>(() => {
    // Handle different response formats
    const clustersList: Cluster[] = (Array.isArray(clustersData)
      ? clustersData
      : (clustersData?.clusters && Array.isArray(clustersData.clusters))
      ? clustersData.clusters
      : (clustersData?.data && Array.isArray(clustersData.data))
      ? clustersData.data
      : []);
    
    if (!clustersList || clustersList.length === 0) return [];
    
    const nodes: Node[] = [];
    for (const cluster of clustersList) {
      if (cluster.nodes && Array.isArray(cluster.nodes)) {
        for (const node of cluster.nodes) {
          nodes.push({
            ...node,
            cluster_id: cluster.id,
            cluster_name: cluster.name,
            cluster_engine: cluster.engine,
            cluster_version: cluster.version,
            cluster_environment: cluster.environment,
          });
        }
      }
    }
    return nodes;
  }, [clustersData]);

  // Filter nodes
  const filteredNodes = useMemo(() => {
    return allNodes.filter(node => {
      // Search filter
      if (searchQuery) {
        const query = searchQuery.toLowerCase();
        const matchesSearch = 
          node.ip?.toLowerCase().includes(query) ||
          node.hostname?.toLowerCase().includes(query) ||
          node.cluster_name?.toLowerCase().includes(query);
        if (!matchesSearch) return false;
      }
      
      // Role filter
      if (roleFilter !== 'all') {
        const role = (node.role || '').toLowerCase();
        if (roleFilter === 'primary' && !['primary', 'leader', 'master'].includes(role)) return false;
        if (roleFilter === 'replica' && !['replica', 'standby', 'follower'].includes(role)) return false;
      }
      
      // Engine filter
      if (engineFilter !== 'all') {
        const engine = (node.cluster_engine || '').toLowerCase();
        if (engineFilter === 'postgresql' && !engine.includes('postgres')) return false;
        if (engineFilter === 'redis' && !engine.includes('redis') && engine !== 'valkey') return false;
      }
      
      // Status filter
      if (statusFilter !== 'all') {
        const status = (node.status || node.state || '').toLowerCase();
        if (statusFilter === 'running' && !['ready', 'running', 'online', 'healthy'].includes(status)) return false;
        if (statusFilter === 'stopped' && !['stopped', 'offline', 'failed'].includes(status)) return false;
      }
      
      return true;
    });
  }, [allNodes, searchQuery, roleFilter, engineFilter, statusFilter]);

  // Summary stats
  const stats = useMemo(() => {
    const total = allNodes.length;
    const running = allNodes.filter(n => ['ready', 'running', 'online', 'healthy'].includes((n.status || n.state || '').toLowerCase())).length;
    const primary = allNodes.filter(n => ['primary', 'leader', 'master'].includes((n.role || '').toLowerCase())).length;
    const replica = allNodes.filter(n => ['replica', 'standby', 'follower'].includes((n.role || '').toLowerCase())).length;
    const postgresql = allNodes.filter(n => (n.cluster_engine || '').toLowerCase().includes('postgres')).length;
    const redis = allNodes.filter(n => {
      const e = (n.cluster_engine || '').toLowerCase();
      return e.includes('redis') || e === 'valkey';
    }).length;
    
    return { total, running, primary, replica, postgresql, redis };
  }, [allNodes]);

  if (isLoading) {
    return (
      <div className="flex min-h-[400px] items-center justify-center">
        <div className="flex flex-col items-center gap-4">
          <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
          <p className="text-sm text-gray-500 dark:text-neutral-400">Loading nodes...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex min-h-[400px] items-center justify-center">
        <div className="flex flex-col items-center gap-4 text-center">
          <XCircle className="h-12 w-12 text-red-500" />
          <p className="text-lg font-medium text-gray-900 dark:text-white">Failed to load nodes</p>
          <p className="text-sm text-gray-500 dark:text-neutral-400">Please try again later</p>
          <button
            onClick={() => refetch()}
            className="mt-2 inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            <RefreshCw className="h-4 w-4" />
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Nodes</h1>
          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
            All server nodes across your database clusters
          </p>
        </div>
        <button
          onClick={() => refetch()}
          className="inline-flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {/* Stats Cards */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-blue-100 p-2 dark:bg-blue-900/30">
              <Server className="h-5 w-5 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{stats.total}</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Total Nodes</p>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-green-100 p-2 dark:bg-green-900/30">
              <Activity className="h-5 w-5 text-green-600 dark:text-green-400" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{stats.running}</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Running</p>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-purple-100 p-2 dark:bg-purple-900/30">
              <HardDrive className="h-5 w-5 text-purple-600 dark:text-purple-400" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{stats.primary}</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Primary/Master</p>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-orange-100 p-2 dark:bg-orange-900/30">
              <Server className="h-5 w-5 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{stats.replica}</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Replica</p>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-blue-50 p-2 dark:bg-blue-950/30">
              <PostgreSQLLogo className="h-5 w-5" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{stats.postgresql}</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">PostgreSQL</p>
            </div>
          </div>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-red-50 p-2 dark:bg-red-950/30">
              <RedisLogo className="h-5 w-5" />
            </div>
            <div>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">{stats.redis}</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Redis</p>
            </div>
          </div>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-4">
        <div className="relative flex-1 min-w-[200px] max-w-md">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input
            type="text"
            placeholder="Search by IP, hostname, or cluster..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full rounded-lg border border-gray-300 bg-white py-2 pl-10 pr-4 text-sm text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white dark:focus:border-blue-400"
          />
        </div>
        
        <select
          value={roleFilter}
          onChange={(e) => setRoleFilter(e.target.value)}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-700 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
        >
          <option value="all">All Roles</option>
          <option value="primary">Primary/Master</option>
          <option value="replica">Replica</option>
        </select>
        
        <select
          value={engineFilter}
          onChange={(e) => setEngineFilter(e.target.value)}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-700 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
        >
          <option value="all">All Engines</option>
          <option value="postgresql">PostgreSQL</option>
          <option value="redis">Redis</option>
        </select>
        
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-700 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200"
        >
          <option value="all">All Status</option>
          <option value="running">Running</option>
          <option value="stopped">Stopped/Failed</option>
        </select>
      </div>

      {/* Nodes Table */}
      <div className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
            <thead className="bg-gray-50 dark:bg-neutral-800/50">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">Node</th>
                <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">Status</th>
                <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">Role</th>
                <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">Cluster</th>
                <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">Engine</th>
                <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">Environment</th>
                <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">Zone</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
              {filteredNodes.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-12 text-center">
                    <Server className="mx-auto h-12 w-12 text-gray-300 dark:text-neutral-600" />
                    <p className="mt-2 text-sm font-medium text-gray-900 dark:text-white">No nodes found</p>
                    <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
                      {searchQuery || roleFilter !== 'all' || engineFilter !== 'all' || statusFilter !== 'all'
                        ? 'Try adjusting your filters'
                        : 'Create a cluster to add nodes'}
                    </p>
                  </td>
                </tr>
              ) : (
                filteredNodes.map((node, index) => {
                  const EngineIcon = getEngineIcon(node.cluster_engine);
                  return (
                    <tr key={node.id || `${node.ip}-${index}`} className="hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                      <td className="px-4 py-3">
                        <Link 
                          href={`/nodes/${encodeURIComponent(node.ip)}`}
                          className="group flex items-center gap-3"
                        >
                          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-gray-100 transition-colors group-hover:bg-blue-100 dark:bg-neutral-800 dark:group-hover:bg-blue-900/30">
                            <Server className="h-5 w-5 text-gray-500 transition-colors group-hover:text-blue-600 dark:text-neutral-400 dark:group-hover:text-blue-400" />
                          </div>
                          <div>
                            <p className="font-medium text-gray-900 transition-colors group-hover:text-blue-600 dark:text-white dark:group-hover:text-blue-400">{node.hostname || node.ip}</p>
                            <p className="text-xs font-mono text-gray-500 dark:text-neutral-400">{node.ip}</p>
                          </div>
                        </Link>
                      </td>
                      <td className="px-4 py-3">
                        {getStatusBadge(node.status, node.state)}
                      </td>
                      <td className="px-4 py-3">
                        {getRoleBadge(node.role, node.cluster_engine)}
                      </td>
                      <td className="px-4 py-3">
                        <Link 
                          href={`/clusters/${node.cluster_id}`}
                          className="group flex items-center gap-2 text-sm font-medium text-blue-600 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-300"
                        >
                          <span className="group-hover:underline">{node.cluster_name}</span>
                        </Link>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <div className="h-5 w-5">
                            <EngineIcon className="h-5 w-5" />
                          </div>
                          <span className="text-sm text-gray-700 dark:text-neutral-300">
                            {node.cluster_engine} {node.cluster_version}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <span className="inline-flex rounded-full bg-gray-100 px-2.5 py-1 text-xs font-medium text-gray-700 dark:bg-neutral-800 dark:text-neutral-300">
                          {node.cluster_environment || '—'}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        <span className="text-sm text-gray-500 dark:text-neutral-400">
                          {node.zone || '—'}
                        </span>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        
        {/* Footer */}
        <div className="border-t border-gray-200 bg-gray-50 px-4 py-3 dark:border-neutral-800 dark:bg-neutral-800/50">
          <p className="text-sm text-gray-500 dark:text-neutral-400">
            Showing {filteredNodes.length} of {allNodes.length} nodes
          </p>
        </div>
      </div>
    </div>
  );
}

