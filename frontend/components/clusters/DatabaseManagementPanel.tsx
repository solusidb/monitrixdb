"use client";
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Database, Plus, Trash2, RefreshCw, Loader2, AlertCircle, Layers, Table2 } from 'lucide-react';
import { toast } from 'react-toastify';
import { SchemaManagementPanel } from './SchemaManagementPanel';
import { PartitionManagementPanel } from './PartitionManagementPanel';
import { TypedConfirmDialog } from '@/components/ui/TypedConfirmDialog';
import clsx from 'clsx';

interface DatabaseInfo {
  name: string;
  owner: string;
  encoding: string;
  size_human: string;
  tables_count: number;
  indexes_count: number;
}

interface DatabaseManagementPanelProps {
  clusterId: string;
  engine?: string;
}

export function DatabaseManagementPanel({ clusterId, engine }: DatabaseManagementPanelProps) {
  const [activeSubTab, setActiveSubTab] = useState<'databases' | 'schemas' | 'partitions'>('databases');
  const [selectedDatabase, setSelectedDatabase] = useState<string | null>(null);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newDbName, setNewDbName] = useState('');
  const [newDbOwner, setNewDbOwner] = useState('');
  const [databaseToDelete, setDatabaseToDelete] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const { data: databases, isLoading, error, refetch } = useQuery<DatabaseInfo[]>({
    queryKey: ['databases-full', clusterId], // Use different query key to avoid cache conflicts
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/databases`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch databases');
      }
      const data = await response.json();
      // Ensure we always return array of DatabaseInfo objects
      if (Array.isArray(data)) {
        return data.map((db: any) => {
          if (typeof db === 'object' && db !== null) {
            return {
              name: db.name || String(db),
              owner: db.owner || '',
              encoding: db.encoding || '',
              size_human: db.size_human || '0 B',
              tables_count: db.tables_count || 0,
              indexes_count: db.indexes_count || 0,
            };
          }
          // If it's a string, create a minimal DatabaseInfo object
          return {
            name: String(db),
            owner: '',
            encoding: '',
            size_human: '0 B',
            tables_count: 0,
            indexes_count: 0,
          };
        });
      }
      return [];
    },
  });

  const createMutation = useMutation({
    mutationFn: async (data: { name: string; owner?: string }) => {
      const response = await fetch(`/api/clusters/${clusterId}/databases`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.detail || errorData.error || 'Failed to create database');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['databases', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['databases-full', clusterId] });
      toast.success('Database created');
      setShowCreateModal(false);
      setNewDbName('');
      setNewDbOwner('');
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to create database');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (databaseName: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/databases/${databaseName}`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to delete database');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['databases', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['databases-full', clusterId] });
      toast.success('Database deleted');
      setDatabaseToDelete(null);
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to delete database');
    },
  });

  const handleCreate = () => {
    if (!newDbName.trim()) return;
    createMutation.mutate({
      name: newDbName,
      owner: newDbOwner || undefined,
    });
  };

  const handleDelete = (databaseName: string) => {
    setDatabaseToDelete(databaseName);
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    const errorMessage = error instanceof Error ? error.message : 'Failed to load databases';
    // Check if it's a connection error
    const isConnectionError = errorMessage.includes('Connection refused') || 
                              errorMessage.includes('could not receive data') ||
                              errorMessage.includes('Cannot connect to PostgreSQL') ||
                              errorMessage.includes('Cannot connect to MySQL');
    
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-start gap-3">
          <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
          <div className="flex-1">
            <p className="text-sm font-medium text-red-800 dark:text-red-300">
              Failed to load databases
            </p>
            <p className="mt-1 text-xs text-red-600 dark:text-red-400">
              {errorMessage}
            </p>
            {isConnectionError && (
              <div className="mt-3 rounded-md bg-red-100 p-3 dark:bg-red-900/20">
                <p className="text-xs font-semibold text-red-800 dark:text-red-300 mb-1">
                  Troubleshooting Steps:
                </p>
                <ul className="text-xs text-red-700 dark:text-red-400 space-y-1 list-disc list-inside">
                  <li>Verify PostgreSQL is running on the cluster nodes</li>
                  <li>Check that cluster endpoints are configured correctly</li>
                  <li>Ensure network connectivity to the database host</li>
                  <li>Verify database credentials are set in cluster labels</li>
                  <li>Check firewall rules allow connections on port 5432</li>
                </ul>
              </div>
            )}
          </div>
          <button
            onClick={() => refetch()}
            className="rounded px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100 dark:text-red-300 dark:hover:bg-red-900/30 whitespace-nowrap"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Sub-tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-800">
        <nav className="-mb-px flex space-x-8">
          <button
            onClick={() => setActiveSubTab('databases')}
            className={clsx(
              'whitespace-nowrap border-b-2 py-4 px-1 text-sm font-medium transition-colors',
              activeSubTab === 'databases'
                ? 'border-purple-500 text-purple-600 dark:text-purple-400'
                : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4" />
              Databases
            </div>
          </button>
          <button
            onClick={() => setActiveSubTab('schemas')}
            className={clsx(
              'whitespace-nowrap border-b-2 py-4 px-1 text-sm font-medium transition-colors',
              activeSubTab === 'schemas'
                ? 'border-purple-500 text-purple-600 dark:text-purple-400'
                : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4" />
              Schemas
            </div>
          </button>
          <button
            onClick={() => setActiveSubTab('partitions')}
            className={clsx(
              'whitespace-nowrap border-b-2 py-4 px-1 text-sm font-medium transition-colors',
              activeSubTab === 'partitions'
                ? 'border-purple-500 text-purple-600 dark:text-purple-400'
                : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            <div className="flex items-center gap-2">
              <Table2 className="h-4 w-4" />
              Partitions
            </div>
          </button>
        </nav>
      </div>

      {/* Schema Management */}
      {activeSubTab === 'schemas' && (
        <div className="space-y-4">
          {!selectedDatabase ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-6 dark:border-amber-900 dark:bg-amber-950/20">
              <div className="flex items-center gap-3">
                <AlertCircle className="h-5 w-5 text-amber-600 dark:text-amber-400" />
                <div>
                  <h3 className="text-sm font-semibold text-amber-800 dark:text-amber-300">
                    Select a Database
                  </h3>
                  <p className="mt-1 text-sm text-amber-700 dark:text-amber-400">
                    Please select a database from the list below to manage its schemas.
                  </p>
                </div>
              </div>
              <div className="mt-4">
                <div className="grid gap-2">
                  {databases && databases.length > 0 ? (
                    databases.map((db) => (
                      <button
                        key={db.name}
                        onClick={() => setSelectedDatabase(db.name)}
                        className="rounded-lg border border-amber-200 bg-white px-4 py-2 text-left text-sm font-medium text-gray-900 hover:bg-amber-50 dark:border-amber-800 dark:bg-neutral-800 dark:text-white dark:hover:bg-amber-950/20"
                      >
                        <div className="flex items-center gap-2">
                          <Database className="h-4 w-4 text-gray-400" />
                          {db.name}
                        </div>
                      </button>
                    ))
                  ) : (
                    <p className="text-sm text-amber-700 dark:text-amber-400">
                      No databases available. Create a database first.
                    </p>
                  )}
                </div>
              </div>
            </div>
          ) : (
            <div>
              <div className="mb-4 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setSelectedDatabase(null)}
                    className="text-sm text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-white"
                  >
                    ← Back to database list
                  </button>
                  <span className="text-gray-400">•</span>
                  <span className="text-sm font-medium text-gray-900 dark:text-white">
                    Managing schemas in: {selectedDatabase}
                  </span>
                </div>
              </div>
              <SchemaManagementPanel clusterId={clusterId} databaseName={selectedDatabase} />
            </div>
          )}
        </div>
      )}

      {activeSubTab === 'partitions' && (
        <PartitionManagementPanel
          clusterId={clusterId}
          defaultDatabase={(engine || '').toLowerCase().includes('mysql') || (engine || '').toLowerCase().includes('maria') ? 'mysql' : 'postgres'}
          engine={engine}
        />
      )}

      {/* Database Management */}
      {activeSubTab === 'databases' && (
        <>
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Databases</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Manage databases in this cluster
          </p>
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => refetch()}
            className="inline-flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 transition hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
          <button
            onClick={() => setShowCreateModal(true)}
            className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white transition hover:bg-blue-700"
          >
            <Plus className="h-4 w-4" />
            Create Database
          </button>
        </div>
      </div>

      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-md rounded-lg border border-gray-200 bg-white p-6 shadow-lg dark:border-neutral-700 dark:bg-neutral-800">
            <h4 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">
              Create Database
            </h4>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Database Name
                </label>
                <input
                  type="text"
                  value={newDbName}
                  onChange={(e) => setNewDbName(e.target.value)}
                  className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
                  placeholder="my_database"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Owner (optional)
                </label>
                <input
                  type="text"
                  value={newDbOwner}
                  onChange={(e) => setNewDbOwner(e.target.value)}
                  className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
                  placeholder="postgres"
                />
              </div>
              <div className="flex gap-2">
                <button
                  onClick={handleCreate}
                  disabled={!newDbName.trim() || createMutation.isPending}
                  className="flex-1 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white transition hover:bg-blue-700 disabled:opacity-50"
                >
                  {createMutation.isPending ? (
                    <span className="flex items-center justify-center gap-2">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Creating...
                    </span>
                  ) : (
                    'Create'
                  )}
                </button>
                <button
                  onClick={() => {
                    setShowCreateModal(false);
                    setNewDbName('');
                    setNewDbOwner('');
                  }}
                  className="flex-1 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-700 dark:text-neutral-200"
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {databases && databases.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-neutral-700">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Name
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Owner
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Size
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Tables
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Indexes
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
              {databases.map((db) => (
                <tr key={db.name} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                  <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                    <div className="flex items-center gap-2">
                      <Database className="h-4 w-4 text-gray-400" />
                      {db.name}
                    </div>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    {db.owner}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    {db.size_human}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    {db.tables_count}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    {db.indexes_count}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm">
                    <button
                      onClick={() => handleDelete(db.name)}
                      disabled={deleteMutation.isPending}
                      className="inline-flex items-center gap-1 rounded px-2 py-1 text-red-600 transition hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/20"
                    >
                      <Trash2 className="h-4 w-4" />
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="rounded-lg border border-dashed border-gray-300 p-8 text-center dark:border-neutral-700">
          <Database className="mx-auto h-12 w-12 text-gray-400" />
          <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
            No databases found. Create your first database to get started.
          </p>
        </div>
      )}
        </>
      )}
      <TypedConfirmDialog
        open={databaseToDelete !== null}
        title="Delete database"
        description="This drops the database and its data. This cannot be undone."
        expected={databaseToDelete || ''}
        confirmLabel="Delete database"
        busy={deleteMutation.isPending}
        onClose={() => {
          if (!deleteMutation.isPending) setDatabaseToDelete(null);
        }}
        onConfirm={async () => {
          if (!databaseToDelete) return;
          await deleteMutation.mutateAsync(databaseToDelete);
        }}
      />
    </div>
  );
}

