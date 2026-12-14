'use client';

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Database,
  Users,
  RefreshCw,
  Loader2,
  Copy,
  Check,
  Server,
  Plus,
  AlertCircle,
} from 'lucide-react';
import { toast } from 'react-toastify';

interface ClickHouseDatabaseUsersPanelProps {
  clusterId: string;
  nodes?: Array<{ ip?: string; hostname?: string; role?: string }>;
}

function runQuery(clusterId: string, database: string, sql: string) {
  return fetch(`/api/clusters/${clusterId}/query/execute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      database,
      sql,
      timeout_seconds: 30,
      max_rows: 5000,
    }),
  }).then(async (res) => {
    const data = await res.json();
    if (!res.ok) throw new Error(data?.detail || data?.error?.message || 'Query failed');
    return data as { columns: string[]; rows: Record<string, unknown>[] };
  });
}

export function ClickHouseDatabaseUsersPanel({ clusterId, nodes = [] }: ClickHouseDatabaseUsersPanelProps) {
  const [activeSection, setActiveSection] = useState<'databases' | 'users' | 'connection'>('databases');
  const [copiedHost, setCopiedHost] = useState<string | null>(null);
  const [showCreateDb, setShowCreateDb] = useState(false);
  const [newDbName, setNewDbName] = useState('');
  const [showCreateUser, setShowCreateUser] = useState(false);
  const [newUserName, setNewUserName] = useState('');
  const [newUserPassword, setNewUserPassword] = useState('');
  const queryClient = useQueryClient();

  const { data: databasesData, isLoading: dbLoading, refetch: refetchDb } = useQuery({
    queryKey: ['databases', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/databases`);
      if (!res.ok) return [];
      const data = await res.json();
      return Array.isArray(data)
        ? data.map((db: any) => (typeof db === 'string' ? db : db?.name ?? db?.database_name ?? String(db))).filter(Boolean)
        : [];
    },
    retry: false,
  });

  const databases = Array.isArray(databasesData) ? databasesData : [];

  const { data: usersData, isLoading: usersLoading, refetch: refetchUsers } = useQuery({
    queryKey: ['clickhouse-users', clusterId],
    queryFn: () =>
      runQuery(clusterId, 'system', 'SELECT name, storage FROM system.users ORDER BY name'),
    retry: 1,
  });

  const usersRows = usersData?.rows ?? [];
  const usersColumns = usersData?.columns ?? [];

  const createDbMutation = useMutation({
    mutationFn: (name: string) => runQuery(clusterId, 'default', `CREATE DATABASE IF NOT EXISTS ${quoteId(name)}`),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['databases', clusterId] });
      setShowCreateDb(false);
      setNewDbName('');
      toast.success('Database created');
    },
    onError: (e: Error) => toast.error(e.message),
  });

  const createUserMutation = useMutation({
    mutationFn: ({ name, password }: { name: string; password: string }) =>
      runQuery(
        clusterId,
        'system',
        `CREATE USER IF NOT EXISTS ${quoteId(name)} IDENTIFIED BY ${quoteString(password)}`
      ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['clickhouse-users', clusterId] });
      setShowCreateUser(false);
      setNewUserName('');
      setNewUserPassword('');
      toast.success('User created');
    },
    onError: (e: Error) => toast.error(e.message),
  });

  function quoteId(id: string) {
    if (/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(id)) return id;
    return '`' + id.replace(/`/g, '``') + '`';
  }
  function quoteString(s: string) {
    return "'" + s.replace(/'/g, "''") + "'";
  }

  const copyCommand = (host: string, port: number) => {
    const cmd = `clickhouse-client -h ${host} --port ${port} -u default`;
    navigator.clipboard.writeText(cmd);
    setCopiedHost(host);
    toast.success('Command copied');
    setTimeout(() => setCopiedHost(null), 2000);
  };

  const nodeHosts = nodes
    .map((n) => n.ip || n.hostname)
    .filter(Boolean) as string[];
  const uniqueHosts = Array.from(new Set(nodeHosts));
  const defaultPort = 9000;
  const httpPort = 8123;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap gap-2 border-b border-gray-200 dark:border-neutral-700 pb-4">
        <button
          type="button"
          onClick={() => setActiveSection('databases')}
          className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            activeSection === 'databases'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
              : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
          }`}
        >
          <Database className="h-4 w-4" />
          Databases
        </button>
        <button
          type="button"
          onClick={() => setActiveSection('users')}
          className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            activeSection === 'users'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
              : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
          }`}
        >
          <Users className="h-4 w-4" />
          Users
        </button>
        <button
          type="button"
          onClick={() => setActiveSection('connection')}
          className={`flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium ${
            activeSection === 'connection'
              ? 'bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300'
              : 'text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800'
          }`}
        >
          <Server className="h-4 w-4" />
          Connection
        </button>
      </div>

      {activeSection === 'databases' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Databases</h3>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => refetchDb()}
                disabled={dbLoading}
                className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
              >
                {dbLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                Refresh
              </button>
              <button
                type="button"
                onClick={() => setShowCreateDb(true)}
                className="inline-flex items-center gap-1 rounded bg-amber-600 px-2 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
              >
                <Plus className="h-3.5 w-3.5" /> Create database
              </button>
            </div>
          </div>
          {dbLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-amber-500" />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    <th className="px-4 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300">Name</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {databases.map((name) => (
                    <tr key={name}>
                      <td className="px-4 py-2 text-sm text-gray-900 dark:text-neutral-200">{name}</td>
                    </tr>
                  ))}
                  {databases.length === 0 && (
                    <tr>
                      <td className="px-4 py-4 text-sm text-gray-500 dark:text-neutral-400">No databases</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {activeSection === 'users' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Users (system.users)</h3>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => refetchUsers()}
                disabled={usersLoading}
                className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
              >
                {usersLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                Refresh
              </button>
              <button
                type="button"
                onClick={() => setShowCreateUser(true)}
                className="inline-flex items-center gap-1 rounded bg-amber-600 px-2 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
              >
                <Plus className="h-3.5 w-3.5" /> Create user
              </button>
            </div>
          </div>
          {usersLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-amber-500" />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    {usersColumns.map((col) => (
                      <th
                        key={col}
                        className="px-4 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300"
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {usersRows.map((row: Record<string, unknown>, i) => (
                    <tr key={i}>
                      {usersColumns.map((col) => (
                        <td key={col} className="px-4 py-2 text-sm text-gray-900 dark:text-neutral-200">
                          {row[col] != null ? String(row[col]) : '—'}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {usersRows.length === 0 && (
                    <tr>
                      <td colSpan={usersColumns.length || 1} className="px-4 py-4 text-sm text-gray-500 dark:text-neutral-400">
                        No users or unable to load
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {activeSection === 'connection' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Connection</h3>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
              Native port <strong>9000</strong>, HTTP interface <strong>8123</strong>. Use the <strong>Nodes</strong> tab for SSH access.
            </p>
          </div>
          <div className="p-4 space-y-4">
            {uniqueHosts.length > 0 ? (
              <ul className="space-y-3">
                {uniqueHosts.map((host) => (
                  <li
                    key={host}
                    className="flex flex-wrap items-center gap-3 rounded-lg border border-gray-200 dark:border-neutral-700 p-3"
                  >
                    <div className="flex items-center gap-2">
                      <Server className="h-4 w-4 text-gray-400" />
                      <span className="font-mono text-sm text-gray-900 dark:text-white">{host}</span>
                    </div>
                    <span className="text-xs text-gray-500 dark:text-neutral-400">
                      Native <strong>9000</strong> · HTTP <strong>8123</strong>
                    </span>
                    <button
                      type="button"
                      onClick={() => copyCommand(host, defaultPort)}
                      className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                    >
                      {copiedHost === host ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                      Copy clickhouse-client
                    </button>
                    <span className="font-mono text-xs text-gray-600 dark:text-neutral-400">
                      clickhouse-client -h {host} --port 9000 -u default
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-900/20 flex items-start gap-3">
                <AlertCircle className="h-5 w-5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                <div>
                  <p className="text-sm text-amber-800 dark:text-amber-200">
                    No node hosts available. Open the <strong>Nodes</strong> tab to see cluster nodes; use their IP/hostname with port <strong>9000</strong> (native) or <strong>8123</strong> (HTTP).
                  </p>
                  <p className="mt-2 font-mono text-xs text-amber-700 dark:text-amber-300">
                    clickhouse-client -h &lt;host&gt; --port 9000 -u default
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {showCreateDb && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setShowCreateDb(false)}>
          <div
            className="w-full max-w-sm rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-900"
            onClick={(e) => e.stopPropagation()}
          >
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-3">Create database</h4>
            <input
              type="text"
              value={newDbName}
              onChange={(e) => setNewDbName(e.target.value)}
              placeholder="Database name"
              className="w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreateDb(false)}
                className="rounded border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => newDbName.trim() && createDbMutation.mutate(newDbName.trim())}
                disabled={!newDbName.trim() || createDbMutation.isPending}
                className="rounded bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700 disabled:opacity-50"
              >
                {createDbMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin inline" /> : 'Create'}
              </button>
            </div>
          </div>
        </div>
      )}

      {showCreateUser && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => setShowCreateUser(false)}>
          <div
            className="w-full max-w-sm rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-900"
            onClick={(e) => e.stopPropagation()}
          >
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-3">Create user</h4>
            <input
              type="text"
              value={newUserName}
              onChange={(e) => setNewUserName(e.target.value)}
              placeholder="Username"
              className="w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white mb-2"
            />
            <input
              type="password"
              value={newUserPassword}
              onChange={(e) => setNewUserPassword(e.target.value)}
              placeholder="Password"
              className="w-full rounded border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            />
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowCreateUser(false)}
                className="rounded border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() =>
                  newUserName.trim() &&
                  newUserPassword &&
                  createUserMutation.mutate({ name: newUserName.trim(), password: newUserPassword })
                }
                disabled={!newUserName.trim() || !newUserPassword || createUserMutation.isPending}
                className="rounded bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700 disabled:opacity-50"
              >
                {createUserMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin inline" /> : 'Create'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
