"use client";
import { useState } from 'react';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Database,
  Server,
  CheckCircle2,
  XCircle,
  Clock,
  Loader2,
  AlertTriangle,
  Plus,
  ArrowRight,
  Activity,
  Sparkles,
  Globe2,
  Zap,
  TrendingUp,
  Shield,
} from 'lucide-react';
import { SiMysql, SiMongodb } from 'react-icons/si';
import { CreateClusterModal } from '@/components/clusters/CreateClusterModal';
import { useRBAC } from '@/hooks/useRBAC';

interface Cluster {
  id: string;
  name: string;
  engine: string;
  version: string;
  topology: string;
  environment: string;
  region: string;
  status: string;
  created_at: string;
  endpoints: Record<string, string>;
  nodes: Array<{
    id: string;
    ip: string;
    hostname: string;
    role: string;
    status: string;
  }>;
}

const getStatusBadge = (status: string) => {
  switch (status?.toLowerCase()) {
    case 'ready':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2.5 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-400">
          <CheckCircle2 className="h-3 w-3" />
          Ready
        </span>
      );
    case 'provisioning':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
          <Clock className="h-3 w-3 animate-spin" />
          Provisioning
        </span>
      );
    case 'failed':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-medium text-red-800 dark:bg-red-900/30 dark:text-red-400">
          <XCircle className="h-3 w-3" />
          Failed
        </span>
      );
    default:
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2.5 py-0.5 text-xs font-medium text-gray-800 dark:bg-gray-900/30 dark:text-gray-400">
          {status || 'Unknown'}
        </span>
      );
  }
};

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

// Official PostgreSQL Logo SVG Component (Elephant)
const PostgreSQLLogo = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 432.071 445.383" className={className}>
    <g fill="#336791">
      <path d="M323.205 324.227c2.833-23.601 1.984-27.062 19.563-23.239l4.463.392c13.517.615 31.199-2.174 41.587-7c22.362-10.376 35.622-27.7 13.572-23.148-50.297 10.376-53.755-6.655-53.755-6.655 53.111-78.803 75.313-178.836 56.149-203.322-52.27-66.79-142.752-35.2-144.262-34.38l-.486.087c-9.938-2.063-21.06-3.292-33.554-3.496-22.761-.374-40.032 5.967-53.133 15.904 0 0-161.408-66.498-153.899 83.628 1.597 31.936 45.777 241.655 98.47 178.31 19.259-23.163 37.871-42.748 37.871-42.748 9.242 6.14 20.307 9.272 31.912 8.147l.897-.765c-.281 2.876-.157 5.689.359 9.019-13.572 15.167-9.584 17.83-36.723 23.416-27.457 5.659-11.326 15.734-.797 18.367 12.768 3.193 42.305 7.716 62.268-20.224l-.795 3.188c5.325 4.26 4.965 30.619 5.72 49.452.756 18.834 2.017 36.409 5.856 46.771 3.839 10.36 8.369 37.05 44.036 29.406 29.809-6.388 52.6-15.582 54.677-101.107"/>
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
  if (engineLower.includes('mysql') || engineLower.includes('mariadb') || engineLower.includes('percona')) {
    return SiMysql;
  }
  if (engineLower.includes('mongo')) {
    return SiMongodb;
  }
  if (engineLower.includes('clickhouse')) {
    return Database;
  }
  return Database;
};

// Check if engine uses official logo (has its own colors)
const hasOfficialLogo = (engine: string) => {
  const engineLower = engine?.toLowerCase() || '';
  return engineLower.includes('redis') || engineLower.includes('valkey') || 
         engineLower.includes('postgres') || engineLower.includes('timescale');
};

const ClusterCard = ({ cluster }: { cluster: Cluster }) => {
  const EngineIcon = getEngineIcon(cluster.engine);
  const useOfficialLogo = hasOfficialLogo(cluster.engine);
  const nodeCount = cluster.nodes?.length || 0;
  const primaryNodes = cluster.nodes?.filter((n: any) => n.role === 'primary' || !n.role).length || 0;
  const replicaNodes = cluster.nodes?.filter((n: any) => n.role === 'replica').length || 0;
  
  const statusColor = cluster.status?.toLowerCase() === 'ready' || cluster.status?.toLowerCase() === 'running'
    ? 'from-emerald-500 to-teal-600' 
    : cluster.status?.toLowerCase() === 'provisioning'
    ? 'from-blue-500 to-indigo-600'
    : cluster.status?.toLowerCase() === 'failed'
    ? 'from-red-500 to-rose-600'
    : 'from-gray-500 to-slate-600';

  return (
    <Link href={`/clusters/${cluster.id}`}>
      <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-white p-6 shadow-sm ring-1 ring-gray-100 transition-all duration-300 hover:-translate-y-1 hover:border-blue-300 hover:shadow-xl hover:ring-blue-200 dark:border-neutral-800 dark:bg-neutral-900 dark:ring-neutral-800 dark:hover:border-blue-500/30 dark:hover:ring-blue-900/30">
        {/* Gradient accent bar */}
        <div className={`absolute inset-x-0 top-0 h-1 bg-gradient-to-r ${statusColor}`} />
        
        <div className="flex items-start justify-between">
          <div className="flex items-start gap-4 flex-1">
            {useOfficialLogo ? (
              <div className="relative rounded-2xl bg-white dark:bg-neutral-800 p-3 shadow-lg ring-1 ring-gray-200 dark:ring-neutral-700 transition-transform group-hover:scale-110">
                <EngineIcon className="h-7 w-7" />
              </div>
            ) : (
              <div className={`relative rounded-2xl bg-gradient-to-br ${statusColor} p-4 shadow-lg transition-transform group-hover:scale-110`}>
                <EngineIcon className="h-6 w-6 text-white" />
                <div className="absolute inset-0 rounded-2xl bg-white/20" />
              </div>
            )}
            <div className="flex-1 min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-lg font-bold text-gray-900 group-hover:text-blue-600 dark:text-white dark:group-hover:text-blue-400 transition-colors">
                  {cluster.name}
                </h3>
                {getStatusBadge(cluster.status)}
              </div>
              <p className="mt-1.5 text-sm font-medium text-gray-600 dark:text-neutral-400">
                {cluster.engine} {cluster.version}
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-gray-100 px-2.5 py-1 font-medium text-gray-700 dark:bg-neutral-800 dark:text-neutral-300">
                  <span className="font-semibold uppercase tracking-wide">{cluster.topology}</span>
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-2.5 py-1 font-medium text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
                  <Globe2 className="h-3 w-3" />
                  {cluster.environment}
                </span>
                {cluster.region && (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-purple-50 px-2.5 py-1 font-medium text-purple-700 dark:bg-purple-900/30 dark:text-purple-300">
                    {cluster.region}
                  </span>
                )}
              </div>
              <div className="mt-4 flex flex-wrap gap-4 text-sm">
                <div className="flex items-center gap-2 text-gray-600 dark:text-neutral-400">
                  <div className="rounded-lg bg-gray-100 p-1.5 dark:bg-neutral-800">
                    <Server className="h-4 w-4" />
                  </div>
                  <span className="font-medium">{nodeCount} node{nodeCount !== 1 ? 's' : ''}</span>
                  {primaryNodes > 0 && (
                    <span className="text-xs text-gray-400 dark:text-neutral-500">
                      ({primaryNodes} primary{replicaNodes > 0 ? `, ${replicaNodes} replica` : ''})
                    </span>
                  )}
                </div>
                {cluster.endpoints && Object.keys(cluster.endpoints).length > 0 && (
                  <div className="flex items-center gap-2 text-gray-600 dark:text-neutral-400">
                    <div className="rounded-lg bg-gray-100 p-1.5 dark:bg-neutral-800">
                      <Activity className="h-4 w-4" />
                    </div>
                    <span className="font-medium">{Object.keys(cluster.endpoints).length} endpoint{Object.keys(cluster.endpoints).length !== 1 ? 's' : ''}</span>
                  </div>
                )}
              </div>
              {cluster.created_at && (
                <div className="mt-3 flex items-center gap-1.5 text-xs text-gray-500 dark:text-neutral-400">
                  <Clock className="h-3 w-3" />
                  <span>Created {new Date(cluster.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}</span>
                </div>
              )}
            </div>
          </div>
          <div className="ml-4 flex-shrink-0">
            <div className="inline-flex items-center gap-2 rounded-xl border border-gray-200 bg-gray-50 px-4 py-2.5 text-sm font-semibold text-gray-700 transition-all group-hover:border-blue-300 group-hover:bg-blue-50 group-hover:text-blue-600 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:group-hover:border-blue-500 dark:group-hover:bg-blue-900/20 dark:group-hover:text-blue-400">
              View
              <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
            </div>
          </div>
        </div>
      </div>
    </Link>
  );
};

export default function ClustersPage() {
  const [showCreateModal, setShowCreateModal] = useState(false);
  const { canWrite } = useRBAC();

  const { data: clustersData, isLoading, error, refetch } = useQuery({
    queryKey: ['clusters'],
    queryFn: async () => {
      const response = await api.get('/clusters');
      return response.data;
    },
    refetchInterval: (query) => {
      const hasProvisioning = (query.state.data?.clusters || []).some((c: any) => c.status === 'provisioning');
      return hasProvisioning ? 5000 : false; // Refetch every 5 seconds if any cluster is provisioning
    },
  });

  // Ensure clustersList is always an array and filter out deleted/deleting clusters
  const clustersList: Cluster[] = (Array.isArray(clustersData)
    ? clustersData
    : (clustersData?.clusters && Array.isArray(clustersData.clusters))
    ? clustersData.clusters
    : (clustersData?.data && Array.isArray(clustersData.data))
    ? clustersData.data
    : []).filter((c: Cluster) => c.status !== 'deleted' && c.status !== 'deleting');

  // Calculate statistics (excluding deleted clusters)
  const totalClusters = clustersList.length;
  const readyClusters = clustersList.filter((c) => c.status === 'ready').length;
  const provisioningClusters = clustersList.filter((c) => c.status === 'provisioning').length;
  const failedClusters = clustersList.filter((c) => c.status === 'failed').length;

  if (isLoading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <p className="text-sm font-medium text-red-800 dark:text-red-300">
            Failed to load clusters.
          </p>
        </div>
        <button
          onClick={() => refetch()}
          className="mt-2 text-sm text-red-600 underline dark:text-red-400"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-8 pb-10">
      {/* Hero Header */}
      <section className="relative overflow-hidden rounded-3xl border border-blue-100 bg-gradient-to-br from-indigo-50 via-white to-blue-100 p-8 shadow-lg dark:border-blue-900/40 dark:from-blue-950/50 dark:via-neutral-950 dark:to-indigo-950">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_top,_rgba(255,255,255,0.8),_transparent_55%)] dark:bg-[radial-gradient(circle_at_top,_rgba(30,41,59,0.6),_transparent_60%)]" />
        <div className="relative flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-4">
            <div className="inline-flex items-center gap-2 rounded-full bg-white/70 px-3 py-1 text-xs font-semibold uppercase tracking-wide text-blue-600 shadow-sm ring-1 ring-blue-100 dark:bg-white/10 dark:text-blue-200 dark:ring-blue-900/40">
              <Sparkles className="h-3 w-3" />
              Database Clusters
            </div>
            <h1 className="text-4xl font-bold tracking-tight text-slate-900 dark:text-white sm:text-5xl">
              Manage Your Database Infrastructure
            </h1>
            <p className="max-w-2xl text-base text-slate-600 dark:text-slate-300">
              Deploy, monitor, and scale your database clusters with enterprise-grade reliability and performance.
            </p>
          </div>
          {canWrite ? (
            <button
              onClick={() => setShowCreateModal(true)}
              className="inline-flex items-center justify-center gap-2 rounded-full bg-blue-600 px-6 py-3 text-sm font-semibold text-white shadow-lg shadow-blue-600/30 transition hover:-translate-y-0.5 hover:bg-blue-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500 dark:bg-blue-500 dark:hover:bg-blue-400"
            >
              <Plus className="h-4 w-4" />
              Create Cluster
            </button>
          ) : (
            <span className="inline-flex items-center justify-center gap-2 rounded-full bg-slate-200 px-6 py-3 text-sm font-semibold text-slate-600 dark:bg-neutral-800 dark:text-neutral-300">
              <Shield className="h-4 w-4" />
              View-only
            </span>
          )}
        </div>
      </section>

      {/* Enhanced Stats Overview */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-indigo-500 via-indigo-400 to-indigo-600 p-6 text-white shadow-lg transition-transform hover:-translate-y-1 hover:shadow-xl dark:border-indigo-900/40">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,_rgba(255,255,255,0.2),_transparent_70%)]" />
          <div className="relative">
            <div className="mb-2 flex items-center justify-between">
              <div className="rounded-xl bg-white/20 p-2.5 backdrop-blur-sm">
                <Database className="h-5 w-5" />
              </div>
              <TrendingUp className="h-5 w-5 opacity-80" />
            </div>
            <div className="text-3xl font-bold">{totalClusters}</div>
            <div className="mt-1 text-sm font-medium opacity-90">Total Clusters</div>
            <div className="mt-2 text-xs opacity-75">{readyClusters} healthy</div>
          </div>
        </div>
        
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-emerald-500 via-teal-400 to-emerald-600 p-6 text-white shadow-lg transition-transform hover:-translate-y-1 hover:shadow-xl dark:border-emerald-900/40">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,_rgba(255,255,255,0.2),_transparent_70%)]" />
          <div className="relative">
            <div className="mb-2 flex items-center justify-between">
              <div className="rounded-xl bg-white/20 p-2.5 backdrop-blur-sm">
                <CheckCircle2 className="h-5 w-5" />
              </div>
              <Zap className="h-5 w-5 opacity-80" />
            </div>
            <div className="text-3xl font-bold">{readyClusters}</div>
            <div className="mt-1 text-sm font-medium opacity-90">Ready</div>
            <div className="mt-2 text-xs opacity-75">Operational</div>
          </div>
        </div>
        
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-blue-500 via-sky-400 to-blue-600 p-6 text-white shadow-lg transition-transform hover:-translate-y-1 hover:shadow-xl dark:border-blue-900/40">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,_rgba(255,255,255,0.2),_transparent_70%)]" />
          <div className="relative">
            <div className="mb-2 flex items-center justify-between">
              <div className="rounded-xl bg-white/20 p-2.5 backdrop-blur-sm">
                <Clock className="h-5 w-5" />
              </div>
              <Activity className="h-5 w-5 opacity-80 animate-pulse" />
            </div>
            <div className="text-3xl font-bold">{provisioningClusters}</div>
            <div className="mt-1 text-sm font-medium opacity-90">Provisioning</div>
            <div className="mt-2 text-xs opacity-75">In progress</div>
          </div>
        </div>
        
        <div className="group relative overflow-hidden rounded-2xl border border-gray-200 bg-gradient-to-br from-rose-500 via-red-400 to-rose-600 p-6 text-white shadow-lg transition-transform hover:-translate-y-1 hover:shadow-xl dark:border-rose-900/40">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,_rgba(255,255,255,0.2),_transparent_70%)]" />
          <div className="relative">
            <div className="mb-2 flex items-center justify-between">
              <div className="rounded-xl bg-white/20 p-2.5 backdrop-blur-sm">
                <XCircle className="h-5 w-5" />
              </div>
              <AlertTriangle className="h-5 w-5 opacity-80" />
            </div>
            <div className="text-3xl font-bold">{failedClusters}</div>
            <div className="mt-1 text-sm font-medium opacity-90">Failed</div>
            <div className="mt-2 text-xs opacity-75">Needs attention</div>
          </div>
        </div>
      </section>

      {/* Clusters List */}
      {clustersList.length === 0 ? (
        <section className="relative overflow-hidden rounded-3xl border border-gray-200 bg-gradient-to-br from-white via-slate-50 to-white p-16 text-center shadow-inner ring-1 ring-slate-100 dark:border-neutral-800 dark:from-neutral-950 dark:via-neutral-900 dark:to-neutral-950 dark:ring-neutral-900">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_center,_rgba(59,130,246,0.05),_transparent_70%)]" />
          <div className="relative">
            <div className="mx-auto mb-6 flex h-20 w-20 items-center justify-center rounded-3xl bg-gradient-to-br from-blue-100 to-indigo-100 dark:from-blue-900/30 dark:to-indigo-900/30">
              <Database className="h-10 w-10 text-blue-600 dark:text-blue-400" />
            </div>
            <h3 className="text-2xl font-bold text-gray-900 dark:text-white">No clusters found</h3>
            <p className="mt-3 max-w-md mx-auto text-base text-gray-600 dark:text-neutral-400">
              {canWrite
                ? 'Get started by creating your first database cluster. Deploy production-ready PostgreSQL, MySQL, or MongoDB clusters in minutes.'
                : 'No clusters in this tenant yet. Your account is view-only — ask an admin to create or import a cluster.'}
            </p>
            {canWrite && (
              <div className="mt-8 flex flex-col sm:flex-row gap-3 justify-center">
                <button
                  onClick={() => setShowCreateModal(true)}
                  className="inline-flex items-center justify-center gap-2 rounded-full bg-blue-600 px-6 py-3 text-sm font-semibold text-white shadow-lg shadow-blue-600/30 transition hover:-translate-y-0.5 hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-400"
                >
                  <Plus className="h-4 w-4" />
                  Create Your First Cluster
                </button>
                <button
                  onClick={() => setShowCreateModal(true)}
                  className="inline-flex items-center justify-center gap-2 rounded-full border border-blue-200 bg-white/80 px-6 py-3 text-sm font-semibold text-blue-600 transition hover:-translate-y-0.5 hover:border-blue-300 hover:text-blue-700 dark:border-blue-900/40 dark:bg-blue-900/20 dark:text-blue-200 dark:hover:text-blue-100"
                >
                  <Shield className="h-4 w-4" />
                  Import Existing
                </button>
              </div>
            )}
          </div>
        </section>
      ) : (
        <section className="space-y-6">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-xl font-bold text-gray-900 dark:text-white">Your Clusters</h2>
              <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
                {clustersList.length} cluster{clustersList.length !== 1 ? 's' : ''} deployed
              </p>
            </div>
          </div>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            {clustersList.map((cluster) => (
              <ClusterCard key={cluster.id} cluster={cluster} />
            ))}
          </div>
        </section>
      )}

      {/* Create Cluster Modal — only for users who can mutate */}
      {canWrite && (
        <CreateClusterModal
          isOpen={showCreateModal}
          onClose={() => setShowCreateModal(false)}
          onSelectCreateNew={() => {
            setShowCreateModal(false);
            window.location.href = '/clusters/new';
          }}
          onSelectImportExisting={() => {
            setShowCreateModal(false);
            window.location.href = '/clusters/import';
          }}
        />
      )}
    </div>
  );
}
