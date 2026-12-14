"use client";
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, Loader2, AlertCircle, Plus, Trash2, Clock, Database, Activity, X, CheckCircle2, XCircle } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface ReplicationSlot {
  slot_name: string;
  plugin?: string;
  slot_type: string;
  database?: string;
  active: boolean;
  active_pid?: number;
  lag_size?: string;
  lag_bytes?: number;
  restart_lsn?: string;
  confirmed_flush_lsn?: string;
}

interface ReplicationSlotManagementPanelProps {
  clusterId: string;
}

export function ReplicationSlotManagementPanel({ clusterId }: ReplicationSlotManagementPanelProps) {
  const queryClient = useQueryClient();
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [createForm, setCreateForm] = useState({
    slot_name: '',
    slot_type: 'physical' as 'physical' | 'logical',
    plugin: '',
  });

  const { data: slotsData, isLoading, error, refetch } = useQuery({
    queryKey: ['replication-slots', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/replication/slots`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch replication slots');
      }
      return res.json() as Promise<{ slots: ReplicationSlot[]; count: number }>;
    },
    refetchInterval: 30000, // Refresh every 30 seconds
  });

  const createSlotMutation = useMutation({
    mutationFn: async (payload: { slot_name: string; slot_type: string; plugin?: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/replication/slots`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to create replication slot');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Replication slot created successfully');
      queryClient.invalidateQueries({ queryKey: ['replication-slots', clusterId] });
      setShowCreateModal(false);
      setCreateForm({ slot_name: '', slot_type: 'physical', plugin: '' });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to create replication slot');
    },
  });

  const deleteSlotMutation = useMutation({
    mutationFn: async (slotName: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/replication/slots/${encodeURIComponent(slotName)}`, {
        method: 'DELETE',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to delete replication slot');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Replication slot deleted successfully');
      queryClient.invalidateQueries({ queryKey: ['replication-slots', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to delete replication slot');
    },
  });

  const handleCreate = () => {
    if (!createForm.slot_name.trim()) {
      toast.error('Slot name is required');
      return;
    }
    if (createForm.slot_type === 'logical' && !createForm.plugin.trim()) {
      toast.error('Plugin is required for logical replication slots');
      return;
    }
    createSlotMutation.mutate({
      slot_name: createForm.slot_name,
      slot_type: createForm.slot_type,
      plugin: createForm.slot_type === 'logical' ? createForm.plugin : undefined,
    });
  };

  const handleDelete = (slotName: string, isActive: boolean) => {
    if (isActive) {
      toast.error('Cannot delete active replication slot. Please stop replication first.');
      return;
    }
    if (confirm(`Are you sure you want to delete replication slot "${slotName}"?`)) {
      deleteSlotMutation.mutate(slotName);
    }
  };

  const slots = slotsData?.slots || [];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Replication Slot Management</h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Manage PostgreSQL replication slots for logical and physical replication
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => refetch()}
            disabled={isLoading}
            className="px-3 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-gray-300 dark:border-neutral-700 dark:hover:bg-neutral-700 disabled:opacity-50"
          >
            <RefreshCw className={clsx('w-4 h-4', isLoading && 'animate-spin')} />
          </button>
          <button
            onClick={() => setShowCreateModal(true)}
            className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600"
          >
            <Plus className="w-4 h-4 inline mr-1" />
            Create Slot
          </button>
        </div>
      </div>

      {error && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-800">
          <div className="flex items-center gap-2 text-red-800 dark:text-red-200">
            <AlertCircle className="w-5 h-5" />
            <span className="font-medium">Error loading replication slots</span>
          </div>
          <p className="mt-1 text-sm text-red-600 dark:text-red-300">{(error as Error).message}</p>
        </div>
      )}

      {isLoading && !slotsData ? (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="w-8 h-8 animate-spin text-gray-400" />
        </div>
      ) : slots.length === 0 ? (
        <div className="p-8 text-center bg-gray-50 rounded-lg dark:bg-neutral-800">
          <Database className="w-12 h-12 mx-auto text-gray-400 mb-4" />
          <p className="text-gray-600 dark:text-gray-400">No replication slots found</p>
        </div>
      ) : (
        <div className="overflow-hidden border border-gray-200 rounded-lg dark:border-neutral-700">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Slot Name</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Type</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Database</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Status</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Lag</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Actions</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-gray-200 dark:bg-neutral-900 dark:divide-neutral-700">
              {slots.map((slot) => (
                <tr key={slot.slot_name} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                  <td className="px-6 py-4 whitespace-nowrap">
                    <div className="text-sm font-medium text-gray-900 dark:text-white">{slot.slot_name}</div>
                    {slot.plugin && (
                      <div className="text-xs text-gray-500 dark:text-gray-400">Plugin: {slot.plugin}</div>
                    )}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className={clsx(
                      'px-2 py-1 text-xs font-medium rounded',
                      slot.slot_type === 'physical' 
                        ? 'bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200'
                        : 'bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200'
                    )}>
                      {slot.slot_type}
                    </span>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {slot.database || '-'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    {slot.active ? (
                      <span className="inline-flex items-center gap-1 px-2 py-1 text-xs font-medium text-green-800 bg-green-100 rounded dark:bg-green-900 dark:text-green-200">
                        <Activity className="w-3 h-3" />
                        Active
                      </span>
                    ) : (
                      <span className="px-2 py-1 text-xs font-medium text-gray-800 bg-gray-100 rounded dark:bg-gray-700 dark:text-gray-200">
                        Inactive
                      </span>
                    )}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {slot.lag_size || '-'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-medium">
                    <button
                      onClick={() => handleDelete(slot.slot_name, slot.active)}
                      disabled={deleteSlotMutation.isPending}
                      className="text-red-600 hover:text-red-900 dark:text-red-400 dark:hover:text-red-300 disabled:opacity-50"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Create Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50">
          <div className="bg-white rounded-lg shadow-xl max-w-md w-full mx-4 dark:bg-neutral-800">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Create Replication Slot</h3>
                <button
                  onClick={() => setShowCreateModal(false)}
                  className="text-gray-400 hover:text-gray-500 dark:hover:text-gray-300"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Slot Name *
                  </label>
                  <input
                    type="text"
                    value={createForm.slot_name}
                    onChange={(e) => setCreateForm({ ...createForm, slot_name: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                    placeholder="my_replication_slot"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Slot Type *
                  </label>
                  <select
                    value={createForm.slot_type}
                    onChange={(e) => setCreateForm({ ...createForm, slot_type: e.target.value as 'physical' | 'logical', plugin: '' })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                  >
                    <option value="physical">Physical</option>
                    <option value="logical">Logical</option>
                  </select>
                </div>

                {createForm.slot_type === 'logical' && (
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                      Plugin * (e.g., pgoutput, test_decoding)
                    </label>
                    <input
                      type="text"
                      value={createForm.plugin}
                      onChange={(e) => setCreateForm({ ...createForm, plugin: e.target.value })}
                      className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                      placeholder="pgoutput"
                    />
                  </div>
                )}

                <div className="flex justify-end gap-2 pt-4">
                  <button
                    onClick={() => setShowCreateModal(false)}
                    className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 rounded-lg hover:bg-gray-200 dark:bg-neutral-700 dark:text-gray-300 dark:hover:bg-neutral-600"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleCreate}
                    disabled={createSlotMutation.isPending}
                    className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 disabled:opacity-50"
                  >
                    {createSlotMutation.isPending ? (
                      <>
                        <Loader2 className="w-4 h-4 inline mr-1 animate-spin" />
                        Creating...
                      </>
                    ) : (
                      'Create'
                    )}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}



