'use client';

import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Database,
  Download,
  Upload,
  CheckCircle2,
  XCircle,
  Clock,
  HardDrive,
  Trash2,
  RefreshCw,
  AlertTriangle,
  Settings,
  FileText,
  Shield,
  Calendar,
} from 'lucide-react';

// Date formatting helper
const formatDate = (date: string | null) => {
  if (!date) return '-';
  try {
    const d = new Date(date);
    return d.toLocaleString('en-US', {
      month: 'short',
      day: '2-digit',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return date;
  }
};

interface Backup {
  id: string;
  status: string;
  method: string;
  started_at: string | null;
  completed_at: string | null;
  artifact_uri: string | null;
  size_bytes: number | null;
  checksum: string | null;
  metadata: any;
}

interface BackupListResponse {
  backups: Backup[];
  total: number;
  limit: number;
  offset: number;
}

interface StorageInfo {
  total_backups: number;
  total_size_bytes: number;
  total_size_human: string;
  storage_locations: Record<string, { count: number; total_size: number }>;
}

interface BackupPlan {
  id: string;
  schedule: string;
  method?: string;
  settings?: {
    method?: string;
    [key: string]: any;
  };
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  retention: string;
}

interface SchedulerListResponse {
  plans: BackupPlan[];
  count: number;
}

function RetentionPolicyForm({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [retentionDays, setRetentionDays] = useState(30);
  const [retentionCount, setRetentionCount] = useState<string>('');
  const [keepDaily, setKeepDaily] = useState<string>('');
  const [keepWeekly, setKeepWeekly] = useState<string>('');
  const [keepMonthly, setKeepMonthly] = useState<string>('');
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { isLoading } = useQuery({
    queryKey: ['redis-retention-policy', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/retention/policy`);
      if (!response.ok) {
        throw new Error('Failed to load retention policy');
      }
      const data = await response.json();
      const policy = data.retention_policy || {};
      setRetentionDays(Number(policy.retention_days) || 30);
      setRetentionCount(policy.retention_count != null ? String(policy.retention_count) : '');
      setKeepDaily(policy.keep_daily != null ? String(policy.keep_daily) : '');
      setKeepWeekly(policy.keep_weekly != null ? String(policy.keep_weekly) : '');
      setKeepMonthly(policy.keep_monthly != null ? String(policy.keep_monthly) : '');
      return data;
    },
  });

  const saveMutation = useMutation({
    mutationFn: async () => {
      const body: Record<string, number | null> = {
        retention_days: retentionDays,
        retention_count: retentionCount ? parseInt(retentionCount, 10) : null,
        keep_daily: keepDaily ? parseInt(keepDaily, 10) : null,
        keep_weekly: keepWeekly ? parseInt(keepWeekly, 10) : null,
        keep_monthly: keepMonthly ? parseInt(keepMonthly, 10) : null,
      };
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/retention/policy`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || err.error || 'Failed to save retention policy');
      }
      return response.json();
    },
    onSuccess: () => {
      setError(null);
      setMessage('Retention policy saved.');
      queryClient.invalidateQueries({ queryKey: ['redis-retention-policy', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['redis-backup-schedulers', clusterId] });
    },
    onError: (err: any) => {
      setMessage(null);
      setError(err.message || 'Failed to save retention policy');
    },
  });

  const applyMutation = useMutation({
    mutationFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/retention/apply`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      });
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || err.error || 'Failed to apply retention policy');
      }
      return response.json();
    },
    onSuccess: (data: any) => {
      setError(null);
      setMessage(
        `Applied retention: deleted ${data.deleted_count ?? 0} backup record(s)` +
          (data.files_deleted != null ? ` (${data.files_deleted} file(s) removed).` : '.')
      );
      queryClient.invalidateQueries({ queryKey: ['redis-backups', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['redis-storage-info', clusterId] });
    },
    onError: (err: any) => {
      setMessage(null);
      setError(err.message || 'Failed to apply retention policy');
    },
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <RefreshCw className="h-6 w-6 animate-spin text-blue-600" />
      </div>
    );
  }

  return (
    <div className="space-y-4 rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">
            Retain for (days)
          </label>
          <input
            type="number"
            min={1}
            value={retentionDays}
            onChange={(e) => setRetentionDays(parseInt(e.target.value, 10) || 1)}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">
            Max backups to keep (optional)
          </label>
          <input
            type="number"
            min={1}
            value={retentionCount}
            onChange={(e) => setRetentionCount(e.target.value)}
            placeholder="e.g. 20"
            className="w-full rounded-lg border border-gray-300 px-3 py-2 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">
            Keep daily (days, optional)
          </label>
          <input
            type="number"
            min={1}
            value={keepDaily}
            onChange={(e) => setKeepDaily(e.target.value)}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">
            Keep weekly (weeks, optional)
          </label>
          <input
            type="number"
            min={1}
            value={keepWeekly}
            onChange={(e) => setKeepWeekly(e.target.value)}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
          />
        </div>
        <div>
          <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">
            Keep monthly (months, optional)
          </label>
          <input
            type="number"
            min={1}
            value={keepMonthly}
            onChange={(e) => setKeepMonthly(e.target.value)}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
          />
        </div>
      </div>

      {message && (
        <p className="text-sm text-green-700 dark:text-green-400">{message}</p>
      )}
      {error && (
        <p className="text-sm text-red-600 dark:text-red-400">{error}</p>
      )}

      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          onClick={() => saveMutation.mutate()}
          disabled={saveMutation.isPending}
          className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {saveMutation.isPending ? 'Saving…' : 'Save policy'}
        </button>
        <button
          type="button"
          onClick={() => {
            if (confirm('Delete backups that fall outside the retention policy now?')) {
              applyMutation.mutate();
            }
          }}
          disabled={applyMutation.isPending}
          className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-200 dark:hover:bg-neutral-700 disabled:opacity-50"
        >
          {applyMutation.isPending ? 'Applying…' : 'Apply now'}
        </button>
      </div>
    </div>
  );
}

// Scheduler List Component
function SchedulerList({ clusterId }: { clusterId: string }) {
  const { data, isLoading, refetch, error } = useQuery<SchedulerListResponse>({
    queryKey: ['redis-backup-schedulers', clusterId],
    queryFn: async () => {
      try {
        const response = await fetch(`/api/clusters/${clusterId}/redis/backup/scheduler/list`);
        if (!response.ok) {
          throw new Error(`Failed to fetch schedulers: ${response.statusText}`);
        }
        return await response.json();
      } catch (err: any) {
        console.error('Error fetching schedulers:', err);
        throw new Error(err.message || 'Failed to fetch schedulers');
      }
    },
    retry: 1,
  });

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <RefreshCw className="h-6 w-6 animate-spin text-blue-600" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="p-4 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-900">
        <p className="text-sm text-red-800 dark:text-red-300">
          Error loading schedulers: {error instanceof Error ? error.message : 'Unknown error'}
        </p>
      </div>
    );
  }

  if (!data || data.plans.length === 0) {
    return (
      <div className="p-4 bg-gray-50 border border-gray-200 rounded-lg dark:bg-neutral-900 dark:border-neutral-700">
        <p className="text-sm text-gray-500 dark:text-neutral-400 text-center">
          No scheduled backups configured. Create one below.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h4 className="text-md font-semibold">Scheduled Backups ({data.count})</h4>
        <button
          onClick={() => refetch()}
          className="flex items-center gap-2 px-3 py-1.5 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-neutral-200 dark:border-neutral-700 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>
      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
          <thead className="bg-gray-50 dark:bg-neutral-900">
            <tr>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                Schedule
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                Method
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                Status
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                Next Run
              </th>
              <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                Last Run
              </th>
            </tr>
          </thead>
          <tbody className="bg-white dark:bg-neutral-800 divide-y divide-gray-200 dark:divide-neutral-700">
            {data.plans.map((plan) => {
              // Safely extract method with fallback - check both plan.method and plan.settings.method
              const method = plan.method || plan.settings?.method || 'unknown';
              const displayMethod = typeof method === 'string' 
                ? method.replace('redis-', '').toUpperCase() 
                : 'UNKNOWN';
              
              return (
                <tr key={plan.id}>
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-mono">
                    {plan.schedule || '-'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200">
                      {displayMethod}
                    </span>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    {plan.enabled ? (
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200">
                        Enabled
                      </span>
                    ) : (
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-gray-100 text-gray-800 dark:bg-gray-900 dark:text-gray-200">
                        Disabled
                      </span>
                    )}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                    {formatDate(plan.next_run_at)}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                    {formatDate(plan.last_run_at)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// Scheduler Form Component
function SchedulerForm({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [method, setMethod] = useState<'rdb' | 'aof' | 'both'>('rdb');
  const [cronExpression, setCronExpression] = useState('0 2 * * *'); // Daily at 2 AM
  const [storageLocation, setStorageLocation] = useState('controller');
  const [compression, setCompression] = useState(true);
  const [verify, setVerify] = useState(true);
  const [retentionDays, setRetentionDays] = useState(30);
  const [controllerDirectory, setControllerDirectory] = useState('/home/ubuntu/backups');

  const createSchedulerMutation = useMutation({
    mutationFn: async (data: any) => {
      try {
        const response = await fetch(`/api/clusters/${clusterId}/redis/backup/scheduler/create`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(data),
        });
        
        if (!response.ok) {
          let errorMessage = 'Failed to create scheduler';
          try {
            const errorData = await response.json();
            errorMessage = errorData.detail || errorData.error || errorMessage;
          } catch (e) {
            // If response is not JSON, use status text
            errorMessage = response.statusText || errorMessage;
          }
          throw new Error(errorMessage);
        }
        
        return await response.json();
      } catch (error: any) {
        // Re-throw with better error message
        throw new Error(error.message || 'Failed to create scheduler');
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-backup-schedulers', clusterId] });
      // Reset form
      setCronExpression('0 2 * * *');
      setMethod('rdb');
      setRetentionDays(30);
    },
    onError: (error: any) => {
      console.error('Scheduler creation error:', error);
    },
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const storage_config: any = {};
    if (storageLocation === 'controller' && controllerDirectory) {
      storage_config.directory = controllerDirectory;
    }
    createSchedulerMutation.mutate({
      method,
      schedule_cron: cronExpression,
      storage_location: storageLocation,
      ...(Object.keys(storage_config).length ? { storage_config } : {}),
      compression,
      verify,
      retention_days: retentionDays,
    });
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
          Cron Expression
        </label>
        <input
          type="text"
          value={cronExpression}
          onChange={(e) => setCronExpression(e.target.value)}
          placeholder="0 2 * * *"
          className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200 font-mono"
          required
        />
        <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
          Format: minute hour day month weekday (e.g., "0 2 * * *" = daily at 2 AM)
        </p>
      </div>

      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
          Backup Method
        </label>
        <div className="grid grid-cols-3 gap-4">
          {(['rdb', 'aof', 'both'] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMethod(m)}
              className={`
                p-3 border-2 rounded-lg text-center
                ${
                  method === m
                    ? 'border-blue-600 bg-blue-50 dark:border-blue-400 dark:bg-blue-900/20'
                    : 'border-gray-200 dark:border-neutral-700 hover:border-gray-300 dark:hover:border-neutral-600'
                }
              `}
            >
              <div className="font-medium">{m.toUpperCase()}</div>
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
            Storage Location
          </label>
          <select
            value={storageLocation}
            onChange={(e) => setStorageLocation(e.target.value)}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
          >
            <option value="controller">Controller (Local)</option>
            <option value="s3">S3 (Cloud)</option>
            <option value="node">Node (Remote)</option>
          </select>
        </div>

        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
            Retention (Days)
          </label>
          <input
            type="number"
            value={retentionDays}
            onChange={(e) => setRetentionDays(parseInt(e.target.value) || 30)}
            min="1"
            className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
          />
        </div>
      </div>

      {storageLocation === 'controller' && (
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
            Backup Directory (Controller)
          </label>
          <input
            type="text"
            value={controllerDirectory}
            onChange={(e) => setControllerDirectory(e.target.value)}
            className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
            placeholder="/home/ubuntu/backups"
          />
          <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
            Directory on controller node where backup files will be stored.
          </p>
        </div>
      )}

      <div className="flex items-center gap-4">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={compression}
            onChange={(e) => setCompression(e.target.checked)}
            className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
          />
          <span className="text-sm text-gray-700 dark:text-neutral-300">Enable Compression</span>
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={verify}
            onChange={(e) => setVerify(e.target.checked)}
            className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
          />
          <span className="text-sm text-gray-700 dark:text-neutral-300">Verify Backup</span>
        </label>
      </div>

      <button
        type="submit"
        disabled={createSchedulerMutation.isPending}
        className="w-full px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
      >
        {createSchedulerMutation.isPending ? (
          <>
            <RefreshCw className="h-4 w-4 animate-spin" />
            Creating Schedule...
          </>
        ) : (
          <>
            <Calendar className="h-4 w-4" />
            Create Schedule
          </>
        )}
      </button>

      {createSchedulerMutation.isError && (
        <div className="p-3 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-900">
          <p className="text-sm text-red-800 dark:text-red-300">
            {createSchedulerMutation.error?.message || 'Failed to create scheduler'}
          </p>
        </div>
      )}

      {createSchedulerMutation.isSuccess && (
        <div className="p-3 bg-green-50 border border-green-200 rounded-lg dark:bg-green-900/20 dark:border-green-900">
          <p className="text-sm text-green-800 dark:text-green-300">
            Scheduler created successfully!
          </p>
        </div>
      )}
    </form>
  );
}

export function RedisBackupRestorePanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'backups' | 'create' | 'scheduler' | 'restore' | 'retention' | 'storage'>('backups');
  const [createMethod, setCreateMethod] = useState<'rdb' | 'aof' | 'both'>('rdb');
  const [storageLocation, setStorageLocation] = useState('controller');
  const [compression, setCompression] = useState(true);
  const [verifyBackup, setVerifyBackup] = useState(true);
  const [controllerDirectory, setControllerDirectory] = useState('/home/ubuntu/backups');
  const [nodeDirectory, setNodeDirectory] = useState('/home/ubuntu/backups');
  const [nodeSubdirectory, setNodeSubdirectory] = useState('REDIS-BACKUP-%I');
  const [nodeDataDirectory, setNodeDataDirectory] = useState('/var/lib/redis/backups');

  // Fetch backups list
  const { data: backupsData, isLoading: backupsLoading, refetch: refetchBackups } = useQuery<BackupListResponse>({
    queryKey: ['redis-backups', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/list`);
      if (!response.ok) throw new Error('Failed to fetch backups');
      return response.json();
    },
    refetchInterval: 5000, // Poll every 5 seconds to catch status updates quickly
  });

  // Fetch storage info
  const { data: storageInfo } = useQuery<StorageInfo>({
    queryKey: ['redis-backup-storage', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/storage/info`);
      if (!response.ok) throw new Error('Failed to fetch storage info');
      return response.json();
    },
  });

  // Create backup mutation
  const createBackupMutation = useMutation({
    mutationFn: async (data: any) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to create backup');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-backups', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['redis-backup-storage', clusterId] });
      setActiveTab('backups');
    },
  });

  // Verify backup mutation
  const verifyBackupMutation = useMutation({
    mutationFn: async ({ backupId, verifyChecksum, verifyIntegrity }: { backupId: string; verifyChecksum: boolean; verifyIntegrity: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/${backupId}/verify`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ verify_checksum: verifyChecksum, verify_integrity: verifyIntegrity }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to verify backup');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-backups', clusterId] });
    },
  });

  // Restore backup mutation
  const restoreBackupMutation = useMutation({
    mutationFn: async (data: any) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/backup/restore`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to restore backup');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-backups', clusterId] });
    },
  });

  const handleCreateBackup = () => {
    const storage_config: any = {};
    if (storageLocation === 'controller' && controllerDirectory) {
      storage_config.directory = controllerDirectory;
    } else if (storageLocation === 'node') {
      if (nodeDirectory) storage_config.directory = nodeDirectory;
      if (nodeSubdirectory) storage_config.subdirectory = nodeSubdirectory;
      if (nodeDataDirectory) storage_config.node_directory = nodeDataDirectory;
    }

    createBackupMutation.mutate({
      method: createMethod,
      storage_location: storageLocation,
      ...(Object.keys(storage_config).length ? { storage_config } : {}),
      compression: compression,
      verify: verifyBackup,
    });
  };

  const formatBytes = (bytes: number | null) => {
    if (!bytes) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let size = bytes;
    let unitIndex = 0;
    while (size >= 1024 && unitIndex < units.length - 1) {
      size /= 1024;
      unitIndex++;
    }
    return `${size.toFixed(2)} ${units[unitIndex]}`;
  };

  const getStatusColor = (status: string) => {
    switch (status.toLowerCase()) {
      case 'succeeded':
      case 'completed':
        return 'text-green-600 dark:text-green-400';
      case 'failed':
      case 'error':
        return 'text-red-600 dark:text-red-400';
      case 'running':
      case 'in_progress':
        return 'text-blue-600 dark:text-blue-400';
      default:
        return 'text-gray-600 dark:text-gray-400';
    }
  };

  const getStatusIcon = (status: string) => {
    switch (status.toLowerCase()) {
      case 'succeeded':
      case 'completed':
        return <CheckCircle2 className="h-4 w-4 text-green-600 dark:text-green-400" />;
      case 'failed':
      case 'error':
        return <XCircle className="h-4 w-4 text-red-600 dark:text-red-400" />;
      case 'running':
      case 'in_progress':
        return <RefreshCw className="h-4 w-4 text-blue-600 dark:text-blue-400 animate-spin" />;
      default:
        return <Clock className="h-4 w-4 text-gray-600 dark:text-gray-400" />;
    }
  };

  const tabs = [
    { id: 'backups', label: 'Backups', icon: Database },
    { id: 'create', label: 'Create Backup', icon: Download },
    { id: 'scheduler', label: 'Scheduler', icon: Calendar },
    { id: 'restore', label: 'Restore', icon: Upload },
    { id: 'retention', label: 'Retention', icon: Calendar },
    { id: 'storage', label: 'Storage', icon: HardDrive },
  ];

  return (
    <div className="space-y-6">
      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-800">
        <nav className="-mb-px flex space-x-8">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as any)}
                className={`
                  flex items-center gap-2 py-4 px-1 border-b-2 font-medium text-sm
                  ${
                    activeTab === tab.id
                      ? 'border-blue-600 text-blue-600 dark:border-blue-400 dark:text-blue-400'
                      : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-neutral-400 dark:hover:text-neutral-300'
                  }
                `}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Backups List Tab */}
      {activeTab === 'backups' && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-lg font-semibold">Backup History</h3>
            <button
              onClick={() => refetchBackups()}
              className="flex items-center gap-2 px-3 py-1.5 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-neutral-200 dark:border-neutral-700 dark:hover:bg-neutral-700"
            >
              <RefreshCw className="h-4 w-4" />
              Refresh
            </button>
          </div>

          {backupsLoading ? (
            <div className="flex items-center justify-center p-12">
              <RefreshCw className="h-8 w-8 animate-spin text-blue-600" />
            </div>
          ) : backupsData?.backups.length === 0 ? (
            <div className="text-center py-12 text-gray-500 dark:text-neutral-400">
              No backups found
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
                <thead className="bg-gray-50 dark:bg-neutral-900">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Method
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Status
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Started
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Size
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400 uppercase tracking-wider">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="bg-white dark:bg-neutral-800 divide-y divide-gray-200 dark:divide-neutral-700">
                  {backupsData?.backups.map((backup) => (
                    <tr key={backup.id}>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200">
                          {backup.method.toUpperCase()}
                        </span>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap">
                        <div className="flex items-center gap-2">
                          {getStatusIcon(backup.status)}
                          <span className={getStatusColor(backup.status)}>{backup.status}</span>
                        </div>
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                        {formatDate(backup.started_at)}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-neutral-400">
                        {formatBytes(backup.size_bytes)}
                      </td>
                      <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => {
                              verifyBackupMutation.mutate({
                                backupId: backup.id,
                                verifyChecksum: true,
                                verifyIntegrity: true,
                              });
                            }}
                            className="text-blue-600 hover:text-blue-900 dark:text-blue-400 dark:hover:text-blue-300"
                            disabled={verifyBackupMutation.isPending}
                          >
                            <Shield className="h-4 w-4" />
                          </button>
                          {backup.status === 'succeeded' && (
                            <button
                              onClick={() => {
                                restoreBackupMutation.mutate({
                                  backup_run_id: backup.id,
                                  method: backup.method,
                                  flush_before_restore: true,
                                  verify_after_restore: true,
                                });
                              }}
                              className="text-green-600 hover:text-green-900 dark:text-green-400 dark:hover:text-green-300"
                              disabled={restoreBackupMutation.isPending}
                            >
                              <Upload className="h-4 w-4" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Create Backup Tab */}
      {activeTab === 'create' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Create New Backup</h3>
          
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                Backup Method
              </label>
              <div className="grid grid-cols-3 gap-4">
                {(['rdb', 'aof', 'both'] as const).map((method) => (
                  <button
                    key={method}
                    onClick={() => setCreateMethod(method)}
                    className={`
                      p-4 border-2 rounded-lg text-center
                      ${
                        createMethod === method
                          ? 'border-blue-600 bg-blue-50 dark:border-blue-400 dark:bg-blue-900/20'
                          : 'border-gray-200 dark:border-neutral-700 hover:border-gray-300 dark:hover:border-neutral-600'
                      }
                    `}
                  >
                    <div className="font-medium">{method.toUpperCase()}</div>
                    <div className="text-xs text-gray-500 dark:text-neutral-400 mt-1">
                      {method === 'rdb' && 'Snapshot backup'}
                      {method === 'aof' && 'Append-only file'}
                      {method === 'both' && 'Both methods'}
                    </div>
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                Storage Location
              </label>
              <select
                value={storageLocation}
                onChange={(e) => setStorageLocation(e.target.value)}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
              >
                <option value="controller">Controller (Local)</option>
                <option value="s3">S3 (Cloud)</option>
                <option value="node">Node (Remote)</option>
              </select>
            </div>

            {storageLocation === 'controller' && (
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Backup Directory (Controller)
                </label>
                <input
                  type="text"
                  value={controllerDirectory}
                  onChange={(e) => setControllerDirectory(e.target.value)}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
                  placeholder="/home/ubuntu/backups"
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                  Directory on controller node where backup files will be stored.
                </p>
              </div>
            )}

            {storageLocation === 'node' && (
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Backup Directory on Controller
                  </label>
                  <input
                    type="text"
                    value={nodeDirectory}
                    onChange={(e) => setNodeDirectory(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
                    placeholder="/home/ubuntu/backups"
                  />
                  <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                    Local directory on controller where backup files from Redis nodes will be copied.
                  </p>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Subdirectory Pattern (per-node)
                  </label>
                  <input
                    type="text"
                    value={nodeSubdirectory}
                    onChange={(e) => setNodeSubdirectory(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
                    placeholder="REDIS-BACKUP-%I"
                  />
                  <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                    Subdirectory pattern on controller (e.g. <code>REDIS-BACKUP-%I</code> where %I is node index).
                  </p>
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Backup Directory on Redis Nodes
                  </label>
                  <input
                    type="text"
                    value={nodeDataDirectory}
                    onChange={(e) => setNodeDataDirectory(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
                    placeholder="/var/lib/redis/backups"
                  />
                  <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                    Directory on Redis nodes where RDB/AOF files are stored or copied before transfer.
                  </p>
                </div>
              </div>
            )}

            <div className="flex items-center gap-4 mt-2">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={compression}
                  onChange={(e) => setCompression(e.target.checked)}
                  className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                />
                <span className="text-sm text-gray-700 dark:text-neutral-300">Enable Compression</span>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={verifyBackup}
                  onChange={(e) => setVerifyBackup(e.target.checked)}
                  className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                />
                <span className="text-sm text-gray-700 dark:text-neutral-300">Verify Backup</span>
              </label>
            </div>

            <button
              onClick={handleCreateBackup}
              disabled={createBackupMutation.isPending}
              className="w-full px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
            >
              {createBackupMutation.isPending ? (
                <>
                  <RefreshCw className="h-4 w-4 animate-spin" />
                  Creating Backup...
                </>
              ) : (
                <>
                  <Download className="h-4 w-4" />
                  Create Backup
                </>
              )}
            </button>

            {createBackupMutation.isError && (
              <div className="p-3 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-900">
                <p className="text-sm text-red-800 dark:text-red-300">
                  {createBackupMutation.error?.message || 'Failed to create backup'}
                </p>
              </div>
            )}

            {createBackupMutation.isSuccess && (
              <div className="p-3 bg-green-50 border border-green-200 rounded-lg dark:bg-green-900/20 dark:border-green-900">
                <p className="text-sm text-green-800 dark:text-green-300">
                  Backup job created successfully!
                </p>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Restore Tab */}
      {activeTab === 'restore' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Restore from Backup</h3>
          
          <div className="p-4 bg-yellow-50 border border-yellow-200 rounded-lg dark:bg-yellow-900/20 dark:border-yellow-900">
            <div className="flex items-start gap-2">
              <AlertTriangle className="h-5 w-5 text-yellow-600 dark:text-yellow-400 mt-0.5" />
              <div className="text-sm text-yellow-800 dark:text-yellow-300">
                <p className="font-medium mb-1">Warning: Restore will replace all current data</p>
                <p>Make sure you have a recent backup before proceeding.</p>
              </div>
            </div>
          </div>

          {backupsData?.backups.filter((b) => b.status === 'succeeded').length === 0 ? (
            <div className="text-center py-8 text-gray-500 dark:text-neutral-400">
              No successful backups available for restore
            </div>
          ) : (
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Select Backup to Restore
                </label>
                <select
                  id="restore-backup-select"
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-neutral-200"
                >
                  {backupsData?.backups
                    .filter((b) => b.status === 'succeeded')
                    .map((backup) => (
                      <option key={backup.id} value={backup.id}>
                        {backup.method.toUpperCase()} - {formatDate(backup.started_at)} ({formatBytes(backup.size_bytes)})
                      </option>
                    ))}
                </select>
              </div>

              <button
                onClick={() => {
                  const select = document.getElementById('restore-backup-select') as HTMLSelectElement;
                  const backupId = select.value;
                  const backup = backupsData?.backups.find((b) => b.id === backupId);
                  if (backup) {
                    restoreBackupMutation.mutate({
                      backup_run_id: backup.id,
                      method: backup.method,
                      flush_before_restore: true,
                      verify_after_restore: true,
                    });
                  }
                }}
                disabled={restoreBackupMutation.isPending}
                className="w-full px-4 py-2 bg-green-600 text-white rounded-lg hover:bg-green-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
              >
                {restoreBackupMutation.isPending ? (
                  <>
                    <RefreshCw className="h-4 w-4 animate-spin" />
                    Restoring...
                  </>
                ) : (
                  <>
                    <Upload className="h-4 w-4" />
                    Restore Backup
                  </>
                )}
              </button>

              {restoreBackupMutation.isError && (
                <div className="p-3 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-900">
                  <p className="text-sm text-red-800 dark:text-red-300">
                    {restoreBackupMutation.error?.message || 'Failed to restore backup'}
                  </p>
                </div>
              )}

              {restoreBackupMutation.isSuccess && (
                <div className="p-3 bg-green-50 border border-green-200 rounded-lg dark:bg-green-900/20 dark:border-green-900">
                  <p className="text-sm text-green-800 dark:text-green-300">
                    Restore job started successfully!
                  </p>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Scheduler Tab */}
      {activeTab === 'scheduler' && (
        <div className="space-y-6">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-lg font-semibold">Backup Scheduler</h3>
              <p className="text-sm text-gray-600 dark:text-neutral-400 mt-1">
                Create scheduled backups that run automatically based on cron schedule.
              </p>
            </div>
          </div>

          {/* Scheduler List */}
          <SchedulerList clusterId={clusterId} />

          {/* Create Scheduler Form */}
          <div className="border-t border-gray-200 dark:border-neutral-700 pt-6">
            <h4 className="text-md font-semibold mb-4">Create New Schedule</h4>
            <SchedulerForm clusterId={clusterId} />
          </div>
        </div>
      )}

      {/* Retention Tab */}
      {activeTab === 'retention' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Backup Retention Policy</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Configure how long backups should be retained before automatic deletion.
          </p>
          <RetentionPolicyForm clusterId={clusterId} />
        </div>
      )}

      {/* Storage Tab */}
      {activeTab === 'storage' && (
        <div className="space-y-6">
          <h3 className="text-lg font-semibold">Backup Storage Information</h3>
          
          {storageInfo ? (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                <div className="text-sm text-gray-500 dark:text-neutral-400">Total Backups</div>
                <div className="text-2xl font-semibold mt-1">{storageInfo.total_backups}</div>
              </div>
              <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                <div className="text-sm text-gray-500 dark:text-neutral-400">Total Size</div>
                <div className="text-2xl font-semibold mt-1">{storageInfo.total_size_human}</div>
              </div>
              <div className="p-4 bg-white border border-gray-200 rounded-lg dark:bg-neutral-800 dark:border-neutral-700">
                <div className="text-sm text-gray-500 dark:text-neutral-400">Storage Locations</div>
                <div className="text-2xl font-semibold mt-1">
                  {Object.keys(storageInfo.storage_locations).length}
                </div>
              </div>
            </div>
          ) : (
            <div className="text-center py-8 text-gray-500 dark:text-neutral-400">
              Loading storage information...
            </div>
          )}
        </div>
      )}
    </div>
  );
}









