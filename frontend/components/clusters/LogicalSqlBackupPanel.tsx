'use client';

import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Database, Loader2 } from 'lucide-react';
import { toast } from 'react-toastify';

interface LogicalSqlBackupPanelProps {
  clusterId: string;
}

async function readJson(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = body.detail || body.message;
    throw new Error(typeof detail === 'string' ? detail : 'The backup request failed.');
  }
  return body;
}

export function LogicalSqlBackupPanel({ clusterId }: LogicalSqlBackupPanelProps) {
  const queryClient = useQueryClient();
  const [databases, setDatabases] = useState<string[]>([]);
  const [tables, setTables] = useState<string[]>([]);
  const [compress, setCompress] = useState(true);
  const [bucket, setBucket] = useState('');
  const [prefix, setPrefix] = useState('dbone/logical');
  const [retention, setRetention] = useState('7');
  const [scheduleName, setScheduleName] = useState('Nightly SQL backup');
  const [cron, setCron] = useState('0 2 * * *');

  const targets = useQuery({
    queryKey: ['logical-backup-targets', clusterId],
    queryFn: async () => readJson(await fetch(`/api/clusters/${clusterId}/cloud/logical-backups/targets`)),
  });
  const tableDatabase = databases.length === 1 ? databases[0] : '';
  const tableTargets = useQuery({
    queryKey: ['logical-backup-tables', clusterId, tableDatabase],
    enabled: Boolean(tableDatabase),
    queryFn: async () => readJson(
      await fetch(`/api/clusters/${clusterId}/cloud/logical-backups/targets?database=${encodeURIComponent(tableDatabase)}`),
    ),
  });
  const history = useQuery({
    queryKey: ['logical-backups', clusterId],
    queryFn: async () => readJson(await fetch(`/api/clusters/${clusterId}/cloud/logical-backups`)),
    refetchInterval: 5000,
  });

  const payload = {
    databases,
    tables: databases.length === 1 ? tables : [],
    mode: 'full' as const,
    compress,
    s3_bucket: bucket.trim(),
    s3_prefix: prefix.trim() || 'dbone/logical',
    retention_days: Number(retention) || 7,
  };
  const ready = databases.length > 0 && Boolean(bucket.trim());

  const run = useMutation({
    mutationFn: async () => readJson(await fetch(`/api/clusters/${clusterId}/cloud/logical-backups`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })),
    onSuccess: (body) => {
      toast.success(body.message || 'SQL backup started.');
      queryClient.invalidateQueries({ queryKey: ['logical-backups', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['jobs', clusterId] });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const save = useMutation({
    mutationFn: async () => readJson(await fetch(`/api/clusters/${clusterId}/cloud/logical-backups/plans`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...payload, name: scheduleName, schedule_cron: cron }),
    })),
    onSuccess: (body) => {
      toast.success(body.message || 'Schedule saved.');
      queryClient.invalidateQueries({ queryKey: ['logical-backups', clusterId] });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const remove = useMutation({
    mutationFn: async (planId: string) => readJson(await fetch(
      `/api/clusters/${clusterId}/cloud/logical-backups/plans/${planId}`,
      { method: 'DELETE' },
    )),
    onSuccess: (body) => {
      toast.success(body.message || 'Schedule removed.');
      queryClient.invalidateQueries({ queryKey: ['logical-backups', clusterId] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const toggle = (current: string[], value: string, setter: (next: string[]) => void) => {
    setter(current.includes(value) ? current.filter((item) => item !== value) : [...current, value]);
  };

  const databaseNames: string[] = targets.data?.databases || [];
  const tableNames: Array<{ name: string; kind?: string }> = tableTargets.data?.tables || [];
  const plans = history.data?.plans || [];
  const runs = history.data?.runs || [];

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex items-center gap-2">
        <Database className="h-4 w-4 text-indigo-500" />
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">SQL backup</h3>
      </div>
      <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
        Full logical export of the selected databases or tables. The file is plain SQL, optionally gzip-compressed, and stored in your S3 bucket. The database is only read. Point-in-time recovery stays on the AWS backup above.
      </p>

      {targets.isLoading ? (
        <div className="mt-4 flex items-center gap-2 text-sm text-gray-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          Reading databases
        </div>
      ) : targets.error ? (
        <p className="mt-4 text-sm text-red-700 dark:text-red-300">
          {targets.error instanceof Error ? targets.error.message : 'Databases are not available'}
        </p>
      ) : (
        <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
          <fieldset>
            <legend className="text-sm font-medium text-gray-700 dark:text-neutral-300">Databases</legend>
            <div className="mt-2 max-h-40 space-y-1 overflow-auto rounded-md border border-gray-200 p-2 dark:border-neutral-700">
              {databaseNames.map((name) => (
                <label key={name} className="flex items-center gap-2 text-sm text-gray-800 dark:text-neutral-200">
                  <input
                    type="checkbox"
                    checked={databases.includes(name)}
                    onChange={() => {
                      toggle(databases, name, setDatabases);
                      setTables([]);
                    }}
                  />
                  {name}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="text-sm font-medium text-gray-700 dark:text-neutral-300">
              Tables {databases.length === 1 ? `in ${databases[0]}` : '(select one database)'}
            </legend>
            <div className="mt-2 max-h-40 space-y-1 overflow-auto rounded-md border border-gray-200 p-2 dark:border-neutral-700">
              {databases.length !== 1 && (
                <p className="text-sm text-gray-500 dark:text-neutral-400">All tables in each selected database.</p>
              )}
              {databases.length === 1 && tableTargets.isLoading && (
                <p className="text-sm text-gray-500">Loading tables</p>
              )}
              {databases.length === 1 && tableNames.length === 0 && !tableTargets.isLoading && (
                <p className="text-sm text-gray-500 dark:text-neutral-400">No user tables, views, or sequences.</p>
              )}
              {databases.length === 1 && tableNames.map((item) => (
                <label key={item.name} className="flex items-center gap-2 text-sm text-gray-800 dark:text-neutral-200">
                  <input
                    type="checkbox"
                    checked={tables.includes(item.name)}
                    onChange={() => toggle(tables, item.name, setTables)}
                  />
                  {item.name}{item.kind && item.kind !== 'table' ? ` (${item.kind})` : ''}
                </label>
              ))}
            </div>
            {databases.length === 1 && (
              <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">Leave every table unchecked to back up all tables.</p>
            )}
          </fieldset>
        </div>
      )}

      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label className="block text-sm text-gray-700 dark:text-neutral-300">
          S3 bucket
          <input
            value={bucket}
            onChange={(event) => setBucket(event.target.value)}
            placeholder="my-backup-bucket"
            className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          />
        </label>
        <label className="block text-sm text-gray-700 dark:text-neutral-300">
          S3 prefix
          <input
            value={prefix}
            onChange={(event) => setPrefix(event.target.value)}
            className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          />
        </label>
        <label className="block text-sm text-gray-700 dark:text-neutral-300">
          Keep files (days)
          <input
            type="number"
            min={1}
            max={3650}
            value={retention}
            onChange={(event) => setRetention(event.target.value)}
            className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
          />
        </label>
      </div>
      <label className="mt-3 flex items-center gap-2 text-sm text-gray-700 dark:text-neutral-300">
        <input type="checkbox" checked={compress} onChange={(event) => setCompress(event.target.checked)} />
        Compress with gzip (.sql.gz)
      </label>
      <button
        type="button"
        disabled={!ready || run.isPending}
        onClick={() => {
          const scope = tables.length && databases.length === 1 ? tables.join(', ') : 'all tables';
          if (!window.confirm(`Back up ${databases.join(', ')} (${scope}) to s3://${bucket.trim()}/${prefix.trim() || 'dbone/logical'}? The database is only read.`)) return;
          run.mutate();
        }}
        className="mt-4 rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
      >
        {run.isPending ? 'Starting…' : 'Run backup'}
      </button>

      <div className="mt-6 border-t border-gray-200 pt-4 dark:border-neutral-800">
        <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Schedule</h4>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          Saves this full export on a cron. Aurora already keeps every change for the retention period, so there is no hourly incremental export.
        </p>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_12rem_auto] sm:items-end">
          <label className="block text-sm text-gray-700 dark:text-neutral-300">
            Name
            <input
              value={scheduleName}
              onChange={(event) => setScheduleName(event.target.value)}
              className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
          </label>
          <label className="block text-sm text-gray-700 dark:text-neutral-300">
            Cron (UTC)
            <input
              value={cron}
              onChange={(event) => setCron(event.target.value)}
              className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 font-mono text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
          </label>
          <button
            type="button"
            disabled={!ready || !cron.trim() || save.isPending}
            onClick={() => save.mutate()}
            className="rounded-md border border-gray-300 px-3 py-2 text-sm font-medium text-gray-800 hover:bg-gray-50 disabled:opacity-50 dark:border-neutral-600 dark:text-neutral-100 dark:hover:bg-neutral-800"
          >
            Save schedule
          </button>
        </div>
        <ul className="mt-3 space-y-2 text-sm text-gray-700 dark:text-neutral-300">
          {plans.length === 0 && <li>No SQL backup schedule yet.</li>}
          {plans.map((plan: any) => (
            <li key={plan.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-gray-200 px-3 py-2 dark:border-neutral-700">
              <span>
                {plan.name} · {plan.schedule} · {plan.mode} · next {plan.next_run_at ? new Date(plan.next_run_at).toLocaleString() : '-'}
              </span>
              <button
                type="button"
                onClick={() => remove.mutate(plan.id)}
                className="text-xs text-red-700 dark:text-red-300"
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-4">
        <h4 className="text-sm font-semibold text-gray-900 dark:text-white">SQL backup runs</h4>
        <ul className="mt-2 space-y-2 text-sm text-gray-700 dark:text-neutral-300">
          {runs.length === 0 && <li>No SQL backups yet.</li>}
          {runs.map((item: any) => (
            <li key={item.id} className="rounded-md border border-gray-200 px-3 py-2 dark:border-neutral-700">
              <span className="font-medium">{item.database}</span> · {item.mode} · {item.status}
              {item.compressed ? ' · gzip' : ''}
              {typeof item.size_bytes === 'number' ? ` · ${item.size_bytes} bytes` : ''}
              {item.artifact_uri ? ` · ${item.artifact_uri}` : ''}
              {item.error ? ` · ${item.error}` : ''}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
