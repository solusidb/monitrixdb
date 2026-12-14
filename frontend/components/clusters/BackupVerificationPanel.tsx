"use client";

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  ShieldCheck, Database, Clock, RefreshCw, Play, CheckCircle2,
  XCircle, AlertTriangle, FileCheck, HardDrive, Loader2, Info,
  ChevronDown, ChevronRight, Calendar, Zap
} from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'react-toastify';

interface BackupVerificationPanelProps {
  clusterId: string;
  /** Engine e.g. postgresql, mysql, mariadb - used to show PITR Test only for Postgres */
  engine?: string;
}

interface Verification {
  id: string;
  backup_run_id: string;
  backup_name?: string;
  verification_type: string;
  status: string;
  result?: string;
  checks?: VerificationCheck[];
  started_at?: string;
  completed_at?: string;
  duration_seconds?: number;
  error_message?: string;
}

interface VerificationCheck {
  name: string;
  status: string;
  message?: string;
}

interface BackupRun {
  id: string;
  name?: string;
  backup_type?: string;
  status: string;
  size_bytes?: number;
  started_at?: string;
  completed_at?: string;
  metadata?: { backup_type?: string; [k: string]: unknown };
  verified?: boolean;
}

export function BackupVerificationPanel({ clusterId, engine = '' }: BackupVerificationPanelProps) {
  const engineLower = (engine || '').toLowerCase();
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');
  const isMySQL = engineLower.includes('mysql') || engineLower.includes('mariadb') || engineLower.includes('percona');
  const queryClient = useQueryClient();
  const [expandedVerification, setExpandedVerification] = useState<string | null>(null);

  const { data: verificationsData, isLoading: verificationsLoading } = useQuery({
    queryKey: ['backup-verifications', clusterId],
    queryFn: async () => {
      const res = await api.get(`/backup-verification/clusters/${clusterId}/verifications`);
      return res.data;
    },
    refetchInterval: 10000,
  });

  const { data: summaryData } = useQuery({
    queryKey: ['backup-verification-summary', clusterId],
    queryFn: async () => {
      const res = await api.get(`/backup-verification/clusters/${clusterId}/summary`);
      return res.data;
    },
  });

  const { data: backupsData } = useQuery({
    queryKey: ['backups-for-verification', clusterId],
    queryFn: async () => {
      const res = await api.get(`/backups/clusters/${clusterId}/runs?limit=10`);
      return res.data;
    },
  });

  const verifyLatestMutation = useMutation({
    mutationFn: async (verificationType: string) => {
      const res = await api.post(`/backup-verification/clusters/${clusterId}/verify-latest`, {
        verification_type: verificationType
      });
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['backup-verifications', clusterId] });
      toast.success('Backup verification started');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to start verification');
    },
  });

  const verifyBackupMutation = useMutation({
    mutationFn: async ({ backupId, verificationType }: { backupId: string; verificationType: string }) => {
      const res = await api.post(`/backup-verification/backups/${backupId}/verify`, {
        verification_type: verificationType
      });
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['backup-verifications', clusterId] });
      toast.success('Backup verification started');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to start verification');
    },
  });

  const rawVerifications = verificationsData?.verifications || [];
  const verifications = rawVerifications.map((v: any) => ({
    ...v,
    checks: v.results?.checks ?? v.checks ?? [],
    duration_seconds: v.duration_seconds ?? (v.started_at && v.completed_at
      ? (new Date(v.completed_at).getTime() - new Date(v.started_at).getTime()) / 1000
      : undefined),
    backup_name: v.backup_name ?? (v.verification_type ? `Verification (${v.verification_type.replace(/_/g, ' ')})` : 'Backup Verification'),
  }));
  const backups = backupsData?.items ?? backupsData?.runs ?? [];
  const summary = summaryData || { total_verifications: 0, successful: 0, failed: 0, verification_rate: 0, success_rate: 0 };

  const formatBytes = (bytes?: number) => {
    if (!bytes) return 'N/A';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let unitIndex = 0;
    let size = bytes;
    while (size >= 1024 && unitIndex < units.length - 1) {
      size /= 1024;
      unitIndex++;
    }
    return `${size.toFixed(1)} ${units[unitIndex]}`;
  };

  const formatDuration = (seconds?: number) => {
    if (!seconds) return 'N/A';
    if (seconds < 60) return `${seconds}s`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
  };

  const getStatusIcon = (status: string) => {
    switch (status) {
      case 'success': case 'completed': case 'passed': return <CheckCircle2 className="h-4 w-4 text-emerald-500" />;
      case 'failed': case 'error': return <XCircle className="h-4 w-4 text-red-500" />;
      case 'running': case 'pending': return <Loader2 className="h-4 w-4 text-blue-500 animate-spin" />;
      case 'warning': case 'skipped': return <AlertTriangle className="h-4 w-4 text-amber-500" />;
      default: return <Info className="h-4 w-4 text-gray-500" />;
    }
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'success': case 'completed': case 'passed': return 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400';
      case 'failed': case 'error': return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400';
      case 'running': case 'pending': return 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400';
      case 'warning': case 'skipped': return 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400';
      default: return 'bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-neutral-400';
    }
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-2 text-gray-500 dark:text-neutral-400">
            <FileCheck className="h-4 w-4" />
            <span className="text-xs font-medium">Total Verifications</span>
          </div>
          <p className="mt-2 text-2xl font-bold text-gray-900 dark:text-white">{summary.total_verifications}</p>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-2 text-emerald-500">
            <CheckCircle2 className="h-4 w-4" />
            <span className="text-xs font-medium">Successful</span>
          </div>
          <p className="mt-2 text-2xl font-bold text-emerald-600 dark:text-emerald-400">{summary.successful}</p>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-2 text-red-500">
            <XCircle className="h-4 w-4" />
            <span className="text-xs font-medium">Failed</span>
          </div>
          <p className="mt-2 text-2xl font-bold text-red-600 dark:text-red-400">{summary.failed}</p>
        </div>
        <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-2 text-blue-500">
            <Zap className="h-4 w-4" />
            <span className="text-xs font-medium">Success Rate</span>
          </div>
          <p className="mt-2 text-2xl font-bold text-blue-600 dark:text-blue-400">{Number(summary.success_rate ?? summary.verification_rate ?? 0).toFixed(0)}%</p>
        </div>
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
          <ShieldCheck className="h-5 w-5" />
          Quick Verification
        </h3>
        <div className={clsx("grid grid-cols-1 gap-4", isPostgres ? "md:grid-cols-3" : "md:grid-cols-2")}>
          <button onClick={() => verifyLatestMutation.mutate('integrity')} disabled={verifyLatestMutation.isPending}
            className="flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-gray-200 p-6 hover:border-blue-300 hover:bg-blue-50 transition-colors dark:border-neutral-700 dark:hover:border-blue-700 dark:hover:bg-blue-900/20">
            <div className="rounded-lg bg-blue-100 p-3 dark:bg-blue-900/30">
              <FileCheck className="h-6 w-6 text-blue-600 dark:text-blue-400" />
            </div>
            <span className="font-medium text-gray-900 dark:text-white">Integrity Check</span>
            <span className="text-xs text-gray-500 dark:text-neutral-400 text-center">Verify checksums and file presence</span>
          </button>
          <button onClick={() => verifyLatestMutation.mutate('restore_test')} disabled={verifyLatestMutation.isPending}
            className="flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-gray-200 p-6 hover:border-emerald-300 hover:bg-emerald-50 transition-colors dark:border-neutral-700 dark:hover:border-emerald-700 dark:hover:bg-emerald-900/20">
            <div className="rounded-lg bg-emerald-100 p-3 dark:bg-emerald-900/30">
              <Database className="h-6 w-6 text-emerald-600 dark:text-emerald-400" />
            </div>
            <span className="font-medium text-gray-900 dark:text-white">
              {isMySQL ? 'Test Restore (MySQL)' : 'Restore Test'}
            </span>
            <span className="text-xs text-gray-500 dark:text-neutral-400 text-center">
              {isMySQL ? 'Verify XtraBackup can be prepared and is restorable' : 'Test restore to sandbox environment'}
            </span>
          </button>
          {isPostgres && (
            <button onClick={() => verifyLatestMutation.mutate('pitr_test')} disabled={verifyLatestMutation.isPending}
              className="flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-gray-200 p-6 hover:border-purple-300 hover:bg-purple-50 transition-colors dark:border-neutral-700 dark:hover:border-purple-700 dark:hover:bg-purple-900/20">
              <div className="rounded-lg bg-purple-100 p-3 dark:bg-purple-900/30">
                <Clock className="h-6 w-6 text-purple-600 dark:text-purple-400" />
              </div>
              <span className="font-medium text-gray-900 dark:text-white">PITR Test</span>
              <span className="text-xs text-gray-500 dark:text-neutral-400 text-center">Verify point-in-time recovery capability</span>
            </button>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4 flex items-center gap-2">
          <HardDrive className="h-5 w-5" />
          Recent Backups
        </h3>
        {backups.length > 0 ? (
          <div className="space-y-2">
            {backups.slice(0, 5).map((backup: BackupRun) => (
              <div key={backup.id} className="flex items-center justify-between rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
                <div className="flex items-center gap-3">
                  <div className="rounded-lg bg-gray-100 p-2 dark:bg-neutral-800">
                    <Database className="h-4 w-4 text-gray-600 dark:text-neutral-400" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-gray-900 dark:text-white">{backup.name || `Backup ${backup.id.substring(0, 8)}`}</span>
                      <span className={clsx("rounded-full px-2 py-0.5 text-xs font-medium", getStatusColor(backup.status))}>{backup.status}</span>
                      {backup.verified && <CheckCircle2 className="h-4 w-4 text-emerald-500" aria-label="Verified" />}
                    </div>
                    <div className="flex items-center gap-4 text-xs text-gray-500 dark:text-neutral-400 mt-1">
                      <span>{backup.backup_type ?? backup.metadata?.backup_type ?? 'full'}</span>
                      <span>{formatBytes(backup.size_bytes)}</span>
                      {(backup.started_at || backup.completed_at) && (
                        <span>{new Date((backup.completed_at || backup.started_at) as string).toLocaleString()}</span>
                      )}
                    </div>
                  </div>
                </div>
                <button onClick={() => verifyBackupMutation.mutate({ backupId: backup.id, verificationType: 'integrity' })}
                  disabled={verifyBackupMutation.isPending || !['succeeded', 'completed'].includes(backup.status)}
                  className="flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800">
                  <Play className="h-4 w-4" />Verify
                </button>
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-lg border-2 border-dashed border-gray-200 p-8 text-center dark:border-neutral-700">
            <Database className="mx-auto h-12 w-12 text-gray-300 dark:text-neutral-600" />
            <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">No backups available</p>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Calendar className="h-5 w-5" />Verification History
          </h3>
          <button onClick={() => queryClient.invalidateQueries({ queryKey: ['backup-verifications', clusterId] })}
            className="flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700">
            <RefreshCw className="h-4 w-4" />Refresh
          </button>
        </div>
        {verificationsLoading ? (
          <div className="flex items-center justify-center py-12"><RefreshCw className="h-6 w-6 animate-spin text-blue-500" /></div>
        ) : verifications.length > 0 ? (
          <div className="space-y-2">
            {verifications.map((v: Verification) => (
              <div key={v.id} className="rounded-lg border border-gray-200 dark:border-neutral-700">
                <div className="flex items-center justify-between p-4 cursor-pointer hover:bg-gray-50 dark:hover:bg-neutral-800/50"
                  onClick={() => setExpandedVerification(expandedVerification === v.id ? null : v.id)}>
                  <div className="flex items-center gap-3">
                    {getStatusIcon(v.status)}
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-medium text-gray-900 dark:text-white">{v.backup_name || 'Backup Verification'}</span>
                        <span className={clsx("rounded-full px-2 py-0.5 text-xs font-medium", getStatusColor(v.status))}>{v.status}</span>
                        <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600 dark:bg-neutral-800 dark:text-neutral-400">{v.verification_type}</span>
                      </div>
                      <div className="flex items-center gap-4 text-xs text-gray-500 dark:text-neutral-400 mt-1">
                        {v.started_at && <span>{new Date(v.started_at).toLocaleString()}</span>}
                        {v.duration_seconds && <span>Duration: {formatDuration(v.duration_seconds)}</span>}
                      </div>
                    </div>
                  </div>
                  {expandedVerification === v.id ? <ChevronDown className="h-5 w-5 text-gray-400" /> : <ChevronRight className="h-5 w-5 text-gray-400" />}
                </div>
                {expandedVerification === v.id && (
                  <div className="border-t border-gray-200 p-4 bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800/50">
                    {v.checks && v.checks.length > 0 ? (
                      <div className="space-y-2">
                        <h4 className="text-sm font-medium text-gray-700 dark:text-neutral-300 mb-3">Verification Checks</h4>
                        {v.checks.map((check, idx) => (
                          <div key={idx} className="flex items-center justify-between rounded-lg bg-white p-3 dark:bg-neutral-900">
                            <div className="flex items-center gap-2">{getStatusIcon(check.status)}<span className="text-sm text-gray-900 dark:text-white">{check.name}</span></div>
                            <span className="text-xs text-gray-500 dark:text-neutral-400">{check.message}</span>
                          </div>
                        ))}
                      </div>
                    ) : v.error_message ? (
                      <div className="rounded-lg bg-red-50 border border-red-200 p-4 dark:bg-red-900/20 dark:border-red-800">
                        <p className="text-sm text-red-700 dark:text-red-300">{v.error_message}</p>
                      </div>
                    ) : <p className="text-sm text-gray-500 dark:text-neutral-400">{v.result || 'No additional details'}</p>}
                  </div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-lg border-2 border-dashed border-gray-200 p-8 text-center dark:border-neutral-700">
            <ShieldCheck className="mx-auto h-12 w-12 text-gray-300 dark:text-neutral-600" />
            <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">No verification history</p>
          </div>
        )}
      </div>
    </div>
  );
}














