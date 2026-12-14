'use client';

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  RefreshCw,
  PauseCircle,
  PlayCircle,
  RotateCcw,
  ServerCrash,
  AlertTriangle,
  CheckCircle2,
} from 'lucide-react';
import { toast } from 'react-toastify';

interface MemberRow {
  name: string;
  host?: string;
  role?: string;
  state?: string;
  timeline?: number;
  lag?: number;
  receive_lsn?: string;
  replay_lsn?: string;
  matched_node_ip?: string | null;
  match_reason?: string | null;
  pending_restart?: boolean | null;
  pending_restart_reason?: Record<string, unknown> | null;
  sync_replication?: string | null;
  rpo_hint?: string;
  patroni_detail_unavailable?: boolean;
}

interface DashboardData {
  cluster_name?: string;
  scope?: string;
  pause?: boolean | null;
  synchronous_mode_hint?: string | null;
  maximum_lag_on_failover?: number | null;
  scheduled_switchover?: unknown;
  members?: MemberRow[];
}

export function PatroniReplicationDashboard({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [reinitMember, setReinitMember] = useState<string | null>(null);
  const [reinitForce, setReinitForce] = useState(false);

  const { data, isLoading, error, refetch, isFetching } = useQuery<DashboardData>({
    queryKey: ['patroni-dashboard', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/patroni/dashboard`, { cache: 'no-store' });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error?.message || err.detail || `HTTP ${res.status}`);
      }
      return res.json();
    },
    refetchInterval: 30000,
  });

  const pauseMutation = useMutation({
    mutationFn: async (paused: boolean) => {
      const res = await fetch(`/api/clusters/${clusterId}/patroni/pause`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paused }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || 'Pause failed');
      }
      return res.json();
    },
    onSuccess: (_, paused) => {
      toast.success(paused ? 'Patroni cluster paused' : 'Patroni cluster resumed');
      queryClient.invalidateQueries({ queryKey: ['patroni-dashboard', clusterId] });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const reinitMutation = useMutation({
    mutationFn: async ({ member, force }: { member: string; force: boolean }) => {
      const res = await fetch(`/api/clusters/${clusterId}/patroni/reinitialize`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ member_name: member, force }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || 'Reinitialize failed');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Reinitialize requested');
      setReinitMember(null);
      setReinitForce(false);
      queryClient.invalidateQueries({ queryKey: ['patroni-dashboard', clusterId] });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const restartMutation = useMutation({
    mutationFn: async (payload: { member_name: string; restart_pending_only: boolean }) => {
      const res = await fetch(`/api/clusters/${clusterId}/patroni/restart`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || 'Restart failed');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Restart requested');
      queryClient.invalidateQueries({ queryKey: ['patroni-dashboard', clusterId] });
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const members = data?.members || [];
  const isPaused = data?.pause === true;

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Patroni replication</h3>
          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
            Live topology from Patroni REST API — lag, sync vs async, RPO hints, pause/resume, reinit & restart (no SSH).
          </p>
          {data?.scope && (
            <p className="mt-1 text-xs text-gray-400 dark:text-neutral-500">
              Scope: <code className="rounded bg-gray-100 px-1 dark:bg-neutral-800">{data.scope}</code>
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
            Refresh
          </button>
          <button
            type="button"
            disabled={pauseMutation.isPending || isLoading}
            onClick={() => {
              if (
                !isPaused &&
                !confirm(
                  'Pause Patroni? Automatic failover and most scheduled actions stop until you resume. Continue?'
                )
              ) {
                return;
              }
              pauseMutation.mutate(!isPaused);
            }}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ${
              isPaused
                ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                : 'bg-amber-600 text-white hover:bg-amber-700'
            }`}
          >
            {isPaused ? <PlayCircle className="h-4 w-4" /> : <PauseCircle className="h-4 w-4" />}
            {isPaused ? 'Resume' : 'Pause cluster'}
          </button>
        </div>
      </div>

      {data?.synchronous_mode_hint && (
        <div className="mt-4 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-900 dark:border-blue-900/50 dark:bg-blue-950/30 dark:text-blue-200">
          <strong>Replication mode:</strong> {data.synchronous_mode_hint}
        </div>
      )}
      {data?.maximum_lag_on_failover != null && (
        <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
          maximum_lag_on_failover (Patroni config): {String(data.maximum_lag_on_failover)} bytes
        </p>
      )}
      {data?.scheduled_switchover && (
        <div className="mt-2 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-2 text-sm text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/20 dark:text-amber-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>Scheduled switchover: {JSON.stringify(data.scheduled_switchover)}</span>
        </div>
      )}

      {isLoading && (
        <p className="mt-6 text-sm text-gray-500 dark:text-neutral-400">Loading Patroni dashboard…</p>
      )}
      {error && (
        <p className="mt-6 text-sm text-red-600 dark:text-red-400">
          {(error as Error).message || 'Failed to load'}
        </p>
      )}

      {!isLoading && !error && members.length === 0 && (
        <p className="mt-6 text-sm text-gray-500">No members returned from Patroni.</p>
      )}

      {members.length > 0 && (
        <div className="mt-6 overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead>
              <tr className="border-b border-gray-200 text-xs uppercase text-gray-500 dark:border-neutral-700 dark:text-neutral-400">
                <th className="pb-2 pr-3">Member</th>
                <th className="pb-2 pr-3">Role / state</th>
                <th className="pb-2 pr-3">Lag / LSN</th>
                <th className="pb-2 pr-3">Sync</th>
                <th className="pb-2 pr-3">RPO</th>
                <th className="pb-2 pr-3">Node match</th>
                <th className="pb-2 pr-3">Pending restart</th>
                <th className="pb-2">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
              {members.map((m) => {
                const role = (m.role || '').toLowerCase();
                const isLeader = role === 'leader';
                return (
                  <tr key={m.name} className="text-gray-800 dark:text-neutral-200">
                    <td className="py-2 pr-3 font-mono text-xs">
                      <div className="font-semibold text-gray-900 dark:text-white">{m.name}</div>
                      <div className="text-gray-500 dark:text-neutral-500">
                        {m.host}:{m.timeline != null ? ` tl ${m.timeline}` : ''}
                      </div>
                    </td>
                    <td className="py-2 pr-3">
                      <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs dark:bg-neutral-800">
                        {m.role}
                      </span>
                      <div className="mt-0.5 text-xs text-gray-500">{m.state}</div>
                    </td>
                    <td className="py-2 pr-3 text-xs">
                      {m.lag != null && <div>lag: {m.lag}</div>}
                      {m.receive_lsn && <div className="text-gray-500">recv {m.receive_lsn}</div>}
                      {m.replay_lsn && <div className="text-gray-500">replay {m.replay_lsn}</div>}
                      {m.patroni_detail_unavailable && (
                        <div className="text-amber-600 dark:text-amber-400">detail: n/a (API unreachable)</div>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-xs">{m.sync_replication || '—'}</td>
                    <td className="py-2 pr-3 text-xs text-gray-600 dark:text-neutral-400 max-w-xs">
                      {m.rpo_hint}
                    </td>
                    <td className="py-2 pr-3 text-xs">
                      {m.matched_node_ip ? (
                        <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          {m.matched_node_ip}
                        </span>
                      ) : (
                        <span className="text-amber-600 dark:text-amber-400">Unmatched</span>
                      )}
                      {m.match_reason && (
                        <div className="text-[10px] text-gray-400">{m.match_reason}</div>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-xs">
                      {m.pending_restart ? (
                        <span className="text-amber-700 dark:text-amber-300">Yes</span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="py-2">
                      <div className="flex flex-wrap gap-1">
                        <button
                          type="button"
                          disabled={restartMutation.isPending}
                          onClick={() => {
                            if (
                              !confirm(
                                `Restart PostgreSQL on member "${m.name}" via Patroni? Brief disruption possible.`
                              )
                            ) {
                              return;
                            }
                            restartMutation.mutate({
                              member_name: m.name,
                              restart_pending_only: false,
                            });
                          }}
                          className="inline-flex items-center gap-1 rounded border border-gray-300 px-2 py-0.5 text-xs hover:bg-gray-50 dark:border-neutral-600 dark:hover:bg-neutral-800"
                        >
                          <RotateCcw className="h-3 w-3" />
                          Restart
                        </button>
                        {m.pending_restart && (
                          <button
                            type="button"
                            disabled={restartMutation.isPending}
                            onClick={() =>
                              restartMutation.mutate({
                                member_name: m.name,
                                restart_pending_only: true,
                              })
                            }
                            className="inline-flex items-center gap-1 rounded border border-amber-300 px-2 py-0.5 text-xs text-amber-800 hover:bg-amber-50 dark:border-amber-700 dark:text-amber-200 dark:hover:bg-amber-950/40"
                          >
                            Restart if pending
                          </button>
                        )}
                        {!isLeader && (
                          <button
                            type="button"
                            disabled={reinitMutation.isPending}
                            onClick={() => {
                              setReinitForce(false);
                              setReinitMember(m.name);
                            }}
                            className="inline-flex items-center gap-1 rounded border border-red-300 px-2 py-0.5 text-xs text-red-800 hover:bg-red-50 dark:border-red-800 dark:text-red-200 dark:hover:bg-red-950/30"
                          >
                            <ServerCrash className="h-3 w-3" />
                            Reinit
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {reinitMember && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="max-w-md rounded-xl bg-white p-6 shadow-xl dark:bg-neutral-900 dark:ring-1 dark:ring-neutral-700">
            <h4 className="font-semibold text-gray-900 dark:text-white">Reinitialize replica</h4>
            <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
              This destroys local data on <code className="rounded bg-gray-100 px-1 dark:bg-neutral-800">{reinitMember}</code> and
              re-clones from the primary. Use only for broken replicas.
            </p>
            <label className="mt-3 flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={reinitForce}
                onChange={(e) => setReinitForce(e.target.checked)}
                className="rounded border-gray-300"
              />
              Force (if Patroni requires it)
            </label>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm dark:border-neutral-600"
                onClick={() => setReinitMember(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="rounded-lg bg-red-600 px-3 py-1.5 text-sm text-white hover:bg-red-700"
                onClick={() => {
                  if (!confirm('Proceed with reinitialize? This wipes local data on the replica.')) return;
                  reinitMutation.mutate({ member: reinitMember, force: reinitForce });
                }}
              >
                Reinitialize
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
