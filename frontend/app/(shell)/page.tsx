"use client";
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import {
  Database,
  Server,
  Clock,
  AlertTriangle,
  Loader2,
  CheckCircle2,
  XCircle,
  RefreshCw,
  ArrowRight,
  Activity,
  HardDrive,
  Calendar,
  Zap,
  Shield,
  LineChart,
  Sparkles,
  ArrowUpRight,
  Globe2,
} from 'lucide-react';
import { useMemo } from 'react';
import clsx from 'clsx';
import { api } from '@/lib/api';
import { deriveFootprintFromClusters } from '@/lib/footprint';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';
import { authHeaders, getActiveOrganizationId } from '@/lib/tenancy';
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

interface Job {
  id: string;
  type: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  cluster_id: string;
  error_message: string | null;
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
    case 'deleting':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-yellow-100 px-2.5 py-0.5 text-xs font-medium text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400">
          <Clock className="h-3 w-3 animate-spin" />
          Deleting
        </span>
      );
    case 'succeeded':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2.5 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-400">
          <CheckCircle2 className="h-3 w-3" />
          Succeeded
        </span>
      );
    case 'queued':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-gray-100 px-2.5 py-0.5 text-xs font-medium text-gray-800 dark:bg-gray-900/30 dark:text-gray-400">
          <Clock className="h-3 w-3 animate-spin" />
          Queued
        </span>
      );
    case 'running':
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2.5 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
          <Zap className="h-3 w-3 animate-pulse" />
          Running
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

export default function DashboardPage() {
  const { company } = useCompanyProfile();
  const { canWrite } = useRBAC();
  const companyBadge = `${company.name} · MonitrixDB`;
  const companyHeadline = company.name
    ? `${company.name} database operations`
    : 'First-class orchestration for mission-critical data platforms.';
  const companySubhead = company.description?.trim()
    || (company.industry
      ? `Observe and govern ${company.industry.toLowerCase()} database estates with confidence—health, maintenance, and audit-ready automation in one console.`
      : 'Observe, automate, and govern heterogeneous database estates with confidence. Real-time health scoring, zero-touch maintenance, and audit-grade automation—refined into a single executive console.');

  const activeOrgId = typeof window !== 'undefined' ? getActiveOrganizationId() : null;
  const { data: clustersData, isLoading: isLoadingClusters, error: clustersError, refetch: refetchClusters } = useQuery({
    queryKey: ['clusters', activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters', { timeout: 45000 });
      return response.data;
    },
    refetchInterval: (query) => {
      const hasProvisioning = (query.state.data?.clusters || []).some((c: any) => c.status === 'provisioning');
      return hasProvisioning ? 5000 : false; // Refetch every 5 seconds if any cluster is provisioning
    },
    retry: 2, // Retry up to 2 times on failure
    retryDelay: 1000, // Wait 1 second between retries
  });

  const { data: tasksData, isLoading: isLoadingTasks, error: tasksError, refetch: refetchTasks } = useQuery({
    queryKey: ['tasks', 'dashboard', activeOrgId],
    queryFn: async () => {
      const response = await fetch('/api/tasks?limit=10', {
        method: 'GET',
        headers: { Accept: 'application/json', ...authHeaders() },
        credentials: 'include',
      });
      if (!response.ok) {
        const message = await response.text();
        throw new Error(message || `Failed to fetch tasks (status ${response.status})`);
      }
      return response.json();
    },
    refetchInterval: (query) => {
      const data = query.state.data;
      const items = Array.isArray(data?.items) ? data.items : data?.tasks || [];
      const hasRunningTasks = items.some((t: any) => ['queued', 'running', 'processing'].includes((t.status || '').toLowerCase()));
      return hasRunningTasks ? 5000 : false; // Refetch every 5 seconds if any task is queued or running
    },
    retry: 2, // Retry up to 2 times on failure
    retryDelay: 1000, // Wait 1 second between retries
  });

  const { data: dashboardMetrics, isLoading: isLoadingMetrics, error: metricsError, refetch: refetchMetrics } = useQuery({
    queryKey: ['dashboard-metrics', activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/dashboard/metrics', { timeout: 45000 });
      return response.data;
    },
    refetchInterval: 30000, // Refetch every 30 seconds
    retry: 2, // Retry up to 2 times on failure
    retryDelay: 1000, // Wait 1 second between retries
  });

  const { data: globalFootprint, isLoading: isLoadingFootprint, refetch: refetchFootprint } = useQuery({
    queryKey: ['global-footprint', activeOrgId],
    queryFn: async () => {
      const response = await api.get('/clusters/dashboard/global-footprint', { timeout: 45000 });
      return response.data;
    },
    refetchInterval: 30000, // Align with metrics — footprint is derived from same cluster inventory
    retry: 2, // Retry up to 2 times on failure
    retryDelay: 1000, // Wait 1 second between retries
  });

  // Ensure clustersList is always an array
  const clustersList = useMemo(() => {
    const data = clustersData?.clusters || clustersData?.data;
    return Array.isArray(data) ? data : [];
  }, [clustersData]);

  // Ensure tasksList is always an array
  const tasksList = useMemo(() => {
    if (!tasksData) return [];
    if (Array.isArray(tasksData.items)) return tasksData.items;
    if (Array.isArray(tasksData.tasks)) return tasksData.tasks;
    if (Array.isArray(tasksData.data)) return tasksData.data;
    return [];
  }, [tasksData]);

  // Calculate statistics
  const totalClusters = clustersList.length;
  const readyClusters = clustersList.filter((c: any) => c.status === 'ready').length;
  const provisioningClusters = clustersList.filter((c: any) => c.status === 'provisioning').length;
  const failedClusters = clustersList.filter((c: any) => c.status === 'failed').length;

  const footprintCards = useMemo(() => {
    const raw = globalFootprint?.footprint;
    if (Array.isArray(raw)) {
      // Prefer API (already tenant-scoped); only derive locally if API omitted payload
      if (raw.length > 0 || globalFootprint?.total_clusters === 0) return raw;
    }
    if (clustersList.length > 0) {
      return deriveFootprintFromClusters(clustersList).filter((c) => {
        // Drop empty "0 regions · 0 clusters" style cards
        return !/^0\s/.test(c.footprint || '') && !c.footprint?.includes('0 clusters');
      });
    }
    return [];
  }, [globalFootprint, clustersList]);

  // Real tenant metrics only — no marketing defaults
  const operationalScore =
    dashboardMetrics?.operational_score?.score != null
      ? Number(dashboardMetrics.operational_score.score)
      : totalClusters > 0
        ? Math.round((readyClusters / totalClusters) * 1000) / 10
        : null;
  const operationalGrade =
    dashboardMetrics?.operational_score?.grade ??
    (operationalScore == null ? '—' : '—');
  const scheduledBackups = dashboardMetrics?.scheduled_backups ?? 0;
  const pendingApprovals = dashboardMetrics?.pending_approvals ?? failedClusters;
  const optimizationInsights = dashboardMetrics?.optimization_insights ?? 0;

  if (isLoadingClusters || isLoadingTasks || isLoadingMetrics) {
    return (
      <div className="flex h-64 items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
      </div>
    );
  }

  if (clustersError || tasksError || metricsError) {
    const errorMessages = [
      clustersError && `Clusters: ${clustersError instanceof Error ? clustersError.message : 'Failed to load'}`,
      tasksError && `Tasks: ${tasksError instanceof Error ? tasksError.message : 'Failed to load'}`,
      metricsError && `Metrics: ${metricsError instanceof Error ? metricsError.message : 'Failed to load'}`,
    ].filter(Boolean);

    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <p className="text-sm font-medium text-red-800 dark:text-red-300">
            Failed to load dashboard data.
          </p>
        </div>
        {errorMessages.length > 0 && (
          <div className="mt-2 text-xs text-red-700 dark:text-red-400">
            <ul className="list-disc list-inside space-y-1">
              {errorMessages.map((msg, idx) => (
                <li key={idx}>{msg}</li>
              ))}
            </ul>
          </div>
        )}
        <button
          onClick={() => { 
            refetchClusters(); 
            refetchTasks(); 
            refetchMetrics(); 
            refetchFootprint(); 
          }}
          className="mt-3 rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 dark:bg-red-500 dark:hover:bg-red-600"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="space-y-10 pb-10">
      <section className="relative overflow-hidden rounded-3xl border border-blue-100 bg-gradient-to-br from-indigo-50 via-white to-blue-100 p-8 shadow-lg dark:border-blue-900/40 dark:from-blue-950/50 dark:via-neutral-950 dark:to-indigo-950">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_top,_rgba(255,255,255,0.8),_transparent_55%)] dark:bg-[radial-gradient(circle_at_top,_rgba(30,41,59,0.6),_transparent_60%)]" />
        <div className="relative flex flex-col gap-8 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-2xl space-y-4">
            <div className="inline-flex items-center gap-2 rounded-full bg-white/70 px-3 py-1 text-xs font-semibold uppercase tracking-wide text-blue-600 shadow-sm ring-1 ring-blue-100 dark:bg-white/10 dark:text-blue-200 dark:ring-blue-900/40">
              <Sparkles className="h-3 w-3" />
              {companyBadge}
            </div>
            <h1 className="text-4xl font-bold tracking-tight text-slate-900 dark:text-white sm:text-5xl">
              {companyHeadline}
            </h1>
            <p className="text-base text-slate-600 dark:text-slate-300">
              {companySubhead}
            </p>
            <div className="flex flex-col gap-3 sm:flex-row">
              {canWrite ? (
                <Link
                  href="/clusters/new"
                  className="inline-flex items-center justify-center gap-2 rounded-full bg-blue-600 px-6 py-3 text-sm font-semibold text-white shadow-lg shadow-blue-600/30 transition hover:-translate-y-0.5 hover:bg-blue-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-500 dark:bg-blue-500 dark:hover:bg-blue-400"
                >
                  <Database className="h-4 w-4" />
                  Create Production Cluster
                  <ArrowUpRight className="h-4 w-4" />
                </Link>
              ) : (
                <span className="inline-flex items-center justify-center gap-2 rounded-full bg-slate-200 px-6 py-3 text-sm font-semibold text-slate-600 dark:bg-neutral-800 dark:text-neutral-300">
                  <Shield className="h-4 w-4" />
                  View-only access
                </span>
              )}
              <Link
                href="/clusters"
                className="inline-flex items-center justify-center gap-2 rounded-full border border-blue-200 bg-white/80 px-6 py-3 text-sm font-semibold text-blue-600 transition hover:-translate-y-0.5 hover:border-blue-300 hover:text-blue-700 dark:border-blue-900/40 dark:bg-blue-900/20 dark:text-blue-200 dark:hover:text-blue-100"
              >
                <LineChart className="h-4 w-4" />
                View Fleet Insights
              </Link>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              {[
                {
                  label: 'Clusters',
                  value: String(totalClusters),
                  helper: totalClusters === 0 ? 'No clusters yet for this tenant' : `${readyClusters} ready · ${failedClusters} failed`,
                },
                {
                  label: 'Jobs',
                  value: String(tasksList.length),
                  helper: tasksList.length === 0 ? 'No recent jobs' : 'Recent tasks for this tenant',
                },
                {
                  label: 'Attention',
                  value: String(pendingApprovals),
                  helper: pendingApprovals === 0 ? 'Nothing needs attention' : 'Failed / degraded clusters',
                },
              ].map((item) => (
                <div
                  key={item.label}
                  className="rounded-2xl bg-white/80 p-4 text-sm shadow-sm ring-1 ring-slate-100 transition hover:-translate-y-0.5 hover:shadow-md dark:bg-white/5 dark:ring-slate-800"
                >
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                    {item.label}
                  </p>
                  <p className="mt-2 text-2xl font-bold text-slate-900 dark:text-white">{item.value}</p>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{item.helper}</p>
                </div>
              ))}
            </div>
          </div>
          <div className="relative w-full max-w-sm rounded-3xl border border-white/60 bg-white/80 p-6 shadow-xl ring-1 ring-blue-100 dark:border-white/10 dark:bg-white/5 dark:ring-blue-900/30">
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-500 dark:text-slate-300">Operational Score</span>
                <span className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300">
                  {operationalGrade}
                </span>
              </div>
              <p className="text-4xl font-bold text-slate-900 dark:text-white">
                {operationalScore == null ? '—' : `${operationalScore.toFixed(1)}%`}
              </p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {totalClusters === 0
                  ? 'Score appears after this tenant has at least one cluster.'
                  : 'Health index for this tenant’s clusters (ready vs total).'}
              </p>
              <div className="space-y-3">
                {[
                  { label: 'Automated backups', value: `${scheduledBackups} scheduled`, icon: HardDrive },
                  { label: 'Pending approvals', value: `${pendingApprovals} change controls`, icon: Shield },
                  { label: 'Advisories', value: `${optimizationInsights} optimization insights`, icon: Sparkles },
                ].map((item) => (
                  <div key={item.label} className="flex items-center gap-3 rounded-2xl border border-blue-100/60 bg-blue-50/50 px-3 py-2 text-xs font-medium text-blue-700 dark:border-blue-900/50 dark:bg-blue-900/10 dark:text-blue-200">
                    <item.icon className="h-4 w-4" />
                    <div className="flex-1">
                      <p className="font-semibold">{item.value}</p>
                      <p className="text-[11px] uppercase tracking-wide opacity-80">{item.label}</p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          {
            title: 'Total Clusters',
            value: totalClusters,
            accent: 'bg-gradient-to-br from-indigo-500 via-indigo-400 to-indigo-600',
            icon: Database,
            footer: `${readyClusters} healthy`,
          },
          {
            title: 'Provisioning',
            value: provisioningClusters,
            accent: 'bg-gradient-to-br from-blue-500 via-sky-400 to-blue-600',
            icon: Server,
            footer: 'in orchestrated rollout',
          },
          {
            title: 'Maintenance Windows',
            value: `${tasksList.filter((t: any) => (t.type || '').includes('maintenance')).length}`,
            accent: 'bg-gradient-to-br from-purple-500 via-fuchsia-400 to-purple-600',
            icon: Calendar,
            footer: 'upcoming change controls',
          },
          {
            title: 'Incidents',
            value: failedClusters,
            accent: 'bg-gradient-to-br from-rose-500 via-amber-400 to-rose-600',
            icon: AlertTriangle,
            footer: 'requiring follow-up',
          },
        ].map((card) => (
          <div
            key={card.title}
            className={clsx(
              'relative overflow-hidden rounded-2xl p-5 text-white shadow-lg transition-transform hover:-translate-y-1',
              card.accent,
            )}
          >
            <div className="absolute inset-0 opacity-30 mix-blend-lighten">
              <div className="absolute -top-10 -right-10 h-32 w-32 rounded-full bg-white/30 blur-3xl" />
              <div className="absolute bottom-0 left-0 h-20 w-20 rounded-full bg-white/20 blur-2xl" />
            </div>
            <div className="relative flex items-center justify-between">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide opacity-80">{card.title}</p>
                <p className="mt-2 text-3xl font-bold">{card.value}</p>
                <p className="mt-1 text-xs opacity-90">{card.footer}</p>
              </div>
              <span className="rounded-2xl bg-white/20 p-3 text-white">
                <card.icon className="h-6 w-6" />
              </span>
            </div>
          </div>
        ))}
      </section>

      <section className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm ring-1 ring-slate-100 transition hover:shadow-md dark:border-neutral-800 dark:bg-neutral-900 dark:ring-neutral-800">
          <div className="mb-5 flex items-center justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-neutral-400">
                Premium fleet
              </p>
              <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Recent Clusters</h2>
            </div>
            <Link
              href="/clusters"
              className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-3 py-1 text-xs font-semibold text-slate-600 transition hover:border-blue-300 hover:text-blue-600 dark:border-neutral-700 dark:text-neutral-300 dark:hover:border-blue-500 dark:hover:text-blue-300"
            >
              View all
              <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
        {clustersList.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-sm text-slate-500 dark:border-neutral-700 dark:text-neutral-400">
              No clusters have been provisioned yet.
            </div>
        ) : (
            <div className="space-y-3">
            {clustersList.slice(0, 5).map((cluster: Cluster) => (
                <Link
                  key={cluster.id}
                  href={`/clusters/${cluster.id}`}
                  className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50/60 px-4 py-3 text-sm transition hover:-translate-y-0.5 hover:border-indigo-200 hover:bg-white dark:border-neutral-800 dark:bg-neutral-900/40 dark:hover:border-indigo-500/40"
                >
                <div className="flex items-center gap-3">
                    <span className="rounded-xl bg-white p-3 text-slate-500 shadow-sm dark:bg-neutral-900 dark:text-neutral-300">
                      <Database className="h-4 w-4" />
                    </span>
                  <div>
                      <p className="font-semibold text-slate-900 dark:text-white">{cluster.name}</p>
                      <p className="text-xs text-slate-500 dark:text-neutral-400">
                        {cluster.engine} {cluster.version} • {cluster.topology.toUpperCase()} • {cluster.environment}
                    </p>
                  </div>
                </div>
                {getStatusBadge(cluster.status)}
                </Link>
            ))}
          </div>
        )}
      </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm ring-1 ring-slate-100 transition hover:shadow-md dark:border-neutral-800 dark:bg-neutral-900 dark:ring-neutral-800">
          <div className="mb-5 flex items-center justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-neutral-400">
                Automation cockpit
              </p>
              <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Recent Jobs</h2>
            </div>
            <Link
              href="/tasks"
              className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-3 py-1 text-xs font-semibold text-slate-600 transition hover:border-blue-300 hover:text-blue-600 dark:border-neutral-700 dark:text-neutral-300 dark:hover:border-blue-500 dark:hover:text-blue-300"
            >
              View all
              <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
        {tasksList.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-sm text-slate-500 dark:border-neutral-700 dark:text-neutral-400">
              No automation jobs in the last 24 hours.
            </div>
        ) : (
            <div className="space-y-3">
            {tasksList.slice(0, 5).map((task: Job) => (
                <div
                  key={task.id}
                  className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50/60 px-4 py-3 text-sm transition hover:-translate-y-0.5 hover:border-indigo-200 hover:bg-white dark:border-neutral-800 dark:bg-neutral-900/40 dark:hover:border-indigo-500/40"
                >
                <div className="flex items-center gap-3">
                    <span className="rounded-xl bg-white p-3 text-slate-500 shadow-sm dark:bg-neutral-900 dark:text-neutral-300">
                      <Activity className="h-4 w-4" />
                    </span>
                  <div>
                      <p className="font-semibold text-slate-900 dark:text-white">
                        {task.type.replace(/_/g, ' ')}
                      </p>
                      <p className="text-xs text-slate-500 dark:text-neutral-400">
                        Cluster: {task.cluster_id ? clustersList.find((c) => c.id === task.cluster_id)?.name || task.cluster_id.substring(0, 8) : 'N/A'}
                    </p>
                  </div>
                </div>
                {getStatusBadge(task.status)}
              </div>
            ))}
          </div>
        )}
      </div>
      </section>

      {/* Regional footprint (tenant-scoped) */}
      <section className="rounded-3xl border border-slate-200 bg-gradient-to-br from-white via-slate-50 to-white p-6 shadow-inner ring-1 ring-slate-100 dark:border-neutral-800 dark:from-neutral-950 dark:via-neutral-900 dark:to-neutral-950 dark:ring-neutral-900">
        <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-xl">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-neutral-400">
              Regional footprint
            </p>
            <h2 className="text-2xl font-semibold text-slate-900 dark:text-white">
              {totalClusters === 0 ? 'No regions yet' : 'Where this tenant runs'}
            </h2>
            <p className="mt-2 text-sm text-slate-500 dark:text-neutral-400">
              {totalClusters === 0
                ? 'Create or import a cluster for this tenant to populate regions.'
                : 'Regions and cluster counts from this tenant’s inventory only.'}
            </p>
          </div>
          <div className="grid w-full gap-4 sm:grid-cols-2 lg:w-auto">
            {isLoadingFootprint && footprintCards.length === 0 ? (
              <div className="col-span-full flex items-center justify-center gap-2 rounded-2xl border border-dashed border-slate-200 py-8 text-sm text-slate-500 dark:border-neutral-700 dark:text-neutral-400 sm:col-span-2">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading footprint…
              </div>
            ) : footprintCards.length === 0 ? (
              <div className="col-span-full rounded-2xl border border-dashed border-slate-200 py-8 text-center text-sm text-slate-500 dark:border-neutral-700 dark:text-neutral-400 sm:col-span-2">
                Empty — no cluster regions for this tenant.
              </div>
            ) : (
              footprintCards.map((entry: { continent: string; footprint: string; subtitle?: string; latency?: string }) => (
                <div
                  key={entry.continent}
                  className="rounded-2xl border border-slate-200 bg-white/80 p-4 text-sm shadow-sm transition hover:-translate-y-0.5 hover:border-blue-300 dark:border-neutral-800 dark:bg-neutral-900/60"
                >
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-neutral-400">
                    {entry.continent}
                  </p>
                  <p className="mt-2 text-lg font-semibold text-slate-900 dark:text-white">{entry.footprint}</p>
                  <p className="text-xs text-slate-500 dark:text-neutral-400">
                    Activity • {entry.subtitle ?? entry.latency ?? '—'}
                  </p>
                </div>
              ))
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
