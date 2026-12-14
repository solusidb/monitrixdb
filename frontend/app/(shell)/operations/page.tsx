"use client";

import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Clock, Database, Loader2, Shield, Server, XCircle } from 'lucide-react';
import { authHeaders, getActiveOrganizationId } from '@/lib/tenancy';

interface JobItem {
  id: string;
  type: string;
  label: string;
  category: string;
  cluster_id?: string | null;
  cluster_name?: string | null;
  status: string;
  created_at?: string | null;
  error_message?: string | null;
  payload?: { target_timestamp?: string; pitr?: boolean } | null;
}

interface JobsResponse {
  items: JobItem[];
  total: number;
}

const SECTIONS = [
  {
    key: 'backups',
    title: 'Backups',
    description: 'Backup runs for every cluster.',
    category: 'Backup & Recovery',
    types: ['backup_run'],
    icon: Database,
  },
  {
    key: 'recovery',
    title: 'Restore and PITR',
    description: 'Restores, including point-in-time recovery when a target time was set.',
    category: 'Backup & Recovery',
    types: ['restore_run'],
    icon: Clock,
  },
  {
    key: 'failover',
    title: 'Failover',
    description: 'Promotions and failbacks.',
    category: 'Failover',
    types: ['failover', 'failover_rollback'],
    icon: Shield,
  },
  {
    key: 'scaling',
    title: 'Scaling',
    description: 'Added replicas and removed nodes.',
    category: 'Scaling',
    types: ['add_replica_nodes', 'add_galera_nodes', 'node_action:remove_node'],
    icon: Server,
  },
] as const;

async function loadCategory(category: string): Promise<JobsResponse> {
  const response = await fetch(`/api/tasks?type=${encodeURIComponent(`category:${category}`)}&limit=50`, {
    headers: { Accept: 'application/json', ...authHeaders() },
    credentials: 'include',
  });
  if (!response.ok) {
    const message = await response.text();
    throw new Error(message || `Failed to load ${category}`);
  }
  return response.json();
}

function badge(status: string) {
  const value = (status || 'unknown').toLowerCase();
  if (['succeeded', 'completed', 'success'].includes(value)) {
    return <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-300"><CheckCircle2 className="h-3.5 w-3.5" />Succeeded</span>;
  }
  if (['failed', 'error'].includes(value)) {
    return <span className="inline-flex items-center gap-1 text-red-700 dark:text-red-300"><XCircle className="h-3.5 w-3.5" />Failed</span>;
  }
  if (['running', 'queued', 'pending'].includes(value)) {
    return <span className="inline-flex items-center gap-1 text-blue-700 dark:text-blue-300"><Clock className="h-3.5 w-3.5" />{value}</span>;
  }
  return <span className="text-slate-500">{status}</span>;
}

export default function OperationsPage() {
  const activeOrgId = typeof window !== 'undefined' ? getActiveOrganizationId() : null;
  const queries = SECTIONS.map((section) => ({
    queryKey: ['operations', section.key, activeOrgId],
    queryFn: () => loadCategory(section.category),
  }));

  const backups = useQuery(queries[0]);
  const recoverySource = useQuery(queries[1]);
  const failover = useQuery(queries[2]);
  const scaling = useQuery(queries[3]);
  const results = [backups, recoverySource, failover, scaling];

  const filtered = SECTIONS.map((section, index) => {
    const items = (results[index].data?.items || []).filter((job) =>
      section.types.some((type) => job.type === type || job.type.endsWith(type)),
    );
    return { section, query: results[index], items };
  });

  const loading = results.some((query) => query.isLoading);
  const failed = results.find((query) => query.error);

  return (
    <div className="space-y-8 pb-8">
      <div className="max-w-3xl">
        <h2 className="text-2xl font-semibold text-slate-900 dark:text-white">Operations</h2>
        <p className="mt-2 text-sm leading-6 text-slate-600 dark:text-neutral-300">
          What has run across your clusters: backups, restore and point-in-time recovery, failover, and scaling.
          Start or change one of these from the cluster page.
        </p>
      </div>

      {loading ? (
        <div className="flex h-40 items-center justify-center">
          <Loader2 className="h-8 w-8 animate-spin text-slate-400" />
        </div>
      ) : failed ? (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/20 dark:text-red-200">
          <AlertTriangle className="mr-2 inline h-4 w-4" />
          {failed.error instanceof Error ? failed.error.message : 'Failed to load operations.'}
        </div>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          {filtered.map(({ section, items }) => {
            const Icon = section.icon;
            return (
              <section key={section.key} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
                <div className="mb-4 flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <Icon className="h-4 w-4 text-blue-600 dark:text-blue-300" />
                      <h3 className="text-lg font-semibold text-slate-900 dark:text-white">{section.title}</h3>
                    </div>
                    <p className="mt-1 text-sm text-slate-500 dark:text-neutral-400">{section.description}</p>
                  </div>
                  <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 dark:bg-neutral-800 dark:text-neutral-200">
                    {items.length}
                  </span>
                </div>
                {items.length === 0 ? (
                  <p className="rounded-xl border border-dashed border-slate-200 px-4 py-6 text-sm text-slate-500 dark:border-neutral-700 dark:text-neutral-400">
                    None yet.
                  </p>
                ) : (
                  <ul className="space-y-2">
                    {items.slice(0, 8).map((job) => {
                      const pitr = Boolean(job.payload?.target_timestamp || job.payload?.pitr);
                      return (
                        <li key={job.id} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2 dark:border-neutral-800 dark:bg-neutral-950">
                          <div className="flex items-center justify-between gap-3">
                            <div className="min-w-0">
                              <p className="truncate text-sm font-medium text-slate-900 dark:text-white">
                                {job.cluster_id ? (
                                  <Link href={`/clusters/${job.cluster_id}`} className="hover:underline">
                                    {job.cluster_name || 'Cluster'}
                                  </Link>
                                ) : (
                                  job.cluster_name || 'Cluster'
                                )}
                              </p>
                              <p className="truncate text-xs text-slate-500 dark:text-neutral-400">
                                {pitr ? 'Point-in-time recovery' : job.label}
                                {job.created_at ? ` · ${new Date(job.created_at).toLocaleString()}` : ''}
                              </p>
                              {job.error_message ? (
                                <p className="mt-1 line-clamp-2 text-xs text-red-600 dark:text-red-300">{job.error_message}</p>
                              ) : null}
                            </div>
                            <div className="shrink-0 text-xs">{badge(job.status)}</div>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            );
          })}
        </div>
      )}
    </div>
  );
}
