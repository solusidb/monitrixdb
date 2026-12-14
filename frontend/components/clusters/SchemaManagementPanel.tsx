"use client";
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Layers, Plus, Trash2, RefreshCw, Loader2, AlertCircle, Edit2, X } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';
import { TypedConfirmDialog } from '@/components/ui/TypedConfirmDialog';

interface SchemaInfo {
  name: string;
  owner: string;
  size_bytes?: number;
  size_human?: string;
  tables_count: number;
  indexes_count: number;
  functions_count: number;
}

interface SchemaManagementPanelProps {
  clusterId: string;
  databaseName: string;
}

export function SchemaManagementPanel({ clusterId, databaseName }: SchemaManagementPanelProps) {
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [selectedSchema, setSelectedSchema] = useState<SchemaInfo | null>(null);
  const [newSchemaName, setNewSchemaName] = useState('');
  const [newSchemaOwner, setNewSchemaOwner] = useState('');
  const [editSchemaName, setEditSchemaName] = useState('');
  const [editSchemaOwner, setEditSchemaOwner] = useState('');
  const [schemaToDelete, setSchemaToDelete] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const { data: schemas, isLoading, error, refetch } = useQuery({
    queryKey: ['schemas', clusterId, databaseName],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/databases/${databaseName}/schemas`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch schemas');
      }
      return response.json() as Promise<SchemaInfo[]>;
    },
    enabled: !!clusterId && !!databaseName,
  });

  const createMutation = useMutation({
    mutationFn: async (data: { name: string; owner?: string }) => {
      const response = await fetch(`/api/clusters/${clusterId}/databases/${databaseName}/schemas`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to create schema');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['schemas', clusterId, databaseName] });
      setShowCreateModal(false);
      setNewSchemaName('');
      setNewSchemaOwner('');
      toast.success('Schema created successfully');
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to create schema');
    },
  });

  const updateMutation = useMutation({
    mutationFn: async (data: { name?: string; owner?: string }) => {
      if (!selectedSchema) return;
      const response = await fetch(`/api/clusters/${clusterId}/databases/${databaseName}/schemas/${selectedSchema.name}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to update schema');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['schemas', clusterId, databaseName] });
      setShowEditModal(false);
      setSelectedSchema(null);
      setEditSchemaName('');
      setEditSchemaOwner('');
      toast.success('Schema updated successfully');
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to update schema');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (schemaName: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/databases/${databaseName}/schemas/${schemaName}?cascade=false&if_exists=true`, {
        method: 'DELETE',
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to delete schema');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['schemas', clusterId, databaseName] });
      toast.success('Schema deleted successfully');
      setSchemaToDelete(null);
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to delete schema');
    },
  });

  const handleCreate = () => {
    if (!newSchemaName.trim()) {
      toast.error('Schema name is required');
      return;
    }
    createMutation.mutate({
      name: newSchemaName,
      owner: newSchemaOwner || undefined,
    });
  };

  const handleEdit = (schema: SchemaInfo) => {
    setSelectedSchema(schema);
    setEditSchemaName(schema.name);
    setEditSchemaOwner(schema.owner);
    setShowEditModal(true);
  };

  const handleUpdate = () => {
    if (!selectedSchema) return;
    const updates: { name?: string; owner?: string } = {};
    if (editSchemaName !== selectedSchema.name) {
      updates.name = editSchemaName;
    }
    if (editSchemaOwner !== selectedSchema.owner) {
      updates.owner = editSchemaOwner;
    }
    if (Object.keys(updates).length === 0) {
      toast.info('No changes to save');
      return;
    }
    updateMutation.mutate(updates);
  };

  const handleDelete = (schemaName: string) => {
    setSchemaToDelete(schemaName);
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    const errorMessage = error instanceof Error ? error.message : 'Failed to load schemas';
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-3">
          <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <div>
            <h3 className="text-sm font-semibold text-red-800 dark:text-red-300">Error Loading Schemas</h3>
            <p className="mt-1 text-sm text-red-700 dark:text-red-400">{errorMessage}</p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Schema Management</h3>
          <p className="text-sm text-gray-500 dark:text-neutral-400">Manage database schemas for {databaseName}</p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => refetch()}
            className="flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
          <button
            onClick={() => setShowCreateModal(true)}
            className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700"
          >
            <Plus className="h-4 w-4" />
            Create Schema
          </button>
        </div>
      </div>

      {/* Schemas Table */}
      <div className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Schema Name
                </th>
                <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Owner
                </th>
                <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Size
                </th>
                <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Tables
                </th>
                <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Indexes
                </th>
                <th className="px-6 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Functions
                </th>
                <th className="px-6 py-3 text-right text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-800 dark:bg-neutral-900">
              {schemas && schemas.length > 0 ? (
                schemas.map((schema) => (
                  <tr key={schema.name} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                    <td className="whitespace-nowrap px-6 py-4 text-sm font-medium text-gray-900 dark:text-white">
                      {schema.name}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                      {schema.owner}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                      {schema.size_human || '—'}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                      {schema.tables_count}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                      {schema.indexes_count}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-sm text-gray-600 dark:text-neutral-300">
                      {schema.functions_count}
                    </td>
                    <td className="whitespace-nowrap px-6 py-4 text-right text-sm font-medium">
                      <div className="flex items-center justify-end gap-2">
                        <button
                          onClick={() => handleEdit(schema)}
                          className="rounded-lg p-2 text-gray-600 hover:bg-gray-100 hover:text-purple-600 dark:text-neutral-400 dark:hover:bg-neutral-700 dark:hover:text-purple-400"
                          title="Edit schema"
                        >
                          <Edit2 className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => handleDelete(schema.name)}
                          disabled={deleteMutation.isPending}
                          className="rounded-lg p-2 text-gray-600 hover:bg-red-50 hover:text-red-600 dark:text-neutral-400 dark:hover:bg-red-950/20 dark:hover:text-red-400"
                          title="Delete schema"
                        >
                          {deleteMutation.isPending ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <Trash2 className="h-4 w-4" />
                          )}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={7} className="px-6 py-8 text-center text-sm text-gray-500 dark:text-neutral-400">
                    No schemas found
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Create Schema Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="relative w-full max-w-md rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Create Schema</h3>
              <button
                onClick={() => setShowCreateModal(false)}
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Schema Name *
                </label>
                <input
                  type="text"
                  value={newSchemaName}
                  onChange={(e) => setNewSchemaName(e.target.value)}
                  placeholder="my_schema"
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 placeholder:text-gray-400 focus:border-purple-500 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white dark:placeholder:text-neutral-500"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Owner (optional)
                </label>
                <input
                  type="text"
                  value={newSchemaOwner}
                  onChange={(e) => setNewSchemaOwner(e.target.value)}
                  placeholder="postgres"
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 placeholder:text-gray-400 focus:border-purple-500 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white dark:placeholder:text-neutral-500"
                />
              </div>
            </div>
            <div className="flex items-center justify-end gap-3 border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
              <button
                onClick={() => setShowCreateModal(false)}
                className="rounded-lg border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
              >
                Cancel
              </button>
              <button
                onClick={handleCreate}
                disabled={createMutation.isPending || !newSchemaName.trim()}
                className="rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {createMutation.isPending ? (
                  <span className="flex items-center gap-2">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Creating...
                  </span>
                ) : (
                  'Create Schema'
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Edit Schema Modal */}
      {showEditModal && selectedSchema && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="relative w-full max-w-md rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Edit Schema</h3>
              <button
                onClick={() => {
                  setShowEditModal(false);
                  setSelectedSchema(null);
                }}
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Schema Name
                </label>
                <input
                  type="text"
                  value={editSchemaName}
                  onChange={(e) => setEditSchemaName(e.target.value)}
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 placeholder:text-gray-400 focus:border-purple-500 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white dark:placeholder:text-neutral-500"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Owner
                </label>
                <input
                  type="text"
                  value={editSchemaOwner}
                  onChange={(e) => setEditSchemaOwner(e.target.value)}
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 placeholder:text-gray-400 focus:border-purple-500 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white dark:placeholder:text-neutral-500"
                />
              </div>
            </div>
            <div className="flex items-center justify-end gap-3 border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
              <button
                onClick={() => {
                  setShowEditModal(false);
                  setSelectedSchema(null);
                }}
                className="rounded-lg border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
              >
                Cancel
              </button>
              <button
                onClick={handleUpdate}
                disabled={updateMutation.isPending}
                className="rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {updateMutation.isPending ? (
                  <span className="flex items-center gap-2">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Updating...
                  </span>
                ) : (
                  'Update Schema'
                )}
              </button>
            </div>
          </div>
        </div>
      )}
      <TypedConfirmDialog
        open={schemaToDelete !== null}
        title="Delete schema"
        description="This drops the schema. The drop fails if the schema still contains objects."
        expected={schemaToDelete || ''}
        confirmLabel="Delete schema"
        busy={deleteMutation.isPending}
        onClose={() => {
          if (!deleteMutation.isPending) setSchemaToDelete(null);
        }}
        onConfirm={async () => {
          if (!schemaToDelete) return;
          await deleteMutation.mutateAsync(schemaToDelete);
        }}
      />
    </div>
  );
}


















