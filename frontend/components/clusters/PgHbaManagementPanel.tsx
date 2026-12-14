"use client";
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, Loader2, AlertCircle, Plus, Save, Shield, X, CheckCircle2, Server } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';
import { api } from '@/lib/api';

interface PgHbaRule {
  type: string;
  database: string;
  user: string;
  address: string;
  method: string;
  raw: string;
  line_number?: number;
}

interface PgHbaManagementPanelProps {
  clusterId: string;
}

export function PgHbaManagementPanel({ clusterId }: PgHbaManagementPanelProps) {
  const queryClient = useQueryClient();
  const [showAddModal, setShowAddModal] = useState(false);
  const [selectedNodeIp, setSelectedNodeIp] = useState<string | null>(null);
  const [addForm, setAddForm] = useState({
    type: 'host',
    database: 'all',
    user: 'all',
    address: '0.0.0.0/0',
    method: 'md5',
  });

  // Fetch nodes list from cluster data
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const response = await api.get(`/clusters/${clusterId}`);
      return response.data;
    },
  });

  // Extract nodes from cluster data, filter out PgBouncer nodes
  const nodes = Array.isArray(clusterData?.nodes) 
    ? clusterData.nodes.filter((node: any) => {
        const role = (node.role || '').toLowerCase();
        return role !== 'pgbouncer' && role !== 'pooler';
      })
    : [];

  const isCloudManaged = clusterData?.labels?.cluster_type === 'cloud_managed';

  const { data: rulesData, isLoading, error, refetch } = useQuery({
    queryKey: ['pg-hba-rules', clusterId, selectedNodeIp],
    enabled: !!clusterData && !isCloudManaged,
    queryFn: async () => {
      const url = selectedNodeIp 
        ? `/api/clusters/${clusterId}/pg_hba/rules?node_ip=${encodeURIComponent(selectedNodeIp)}`
        : `/api/clusters/${clusterId}/pg_hba/rules`;
      const res = await fetch(url);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch pg_hba rules');
      }
      return res.json() as Promise<{ rules: PgHbaRule[]; count: number; file_path: string; node_ip?: string }>;
    },
  });

  const addRuleMutation = useMutation({
    mutationFn: async (payload: { type: string; database: string; user: string; address: string; method: string }) => {
      const url = selectedNodeIp 
        ? `/api/clusters/${clusterId}/pg_hba/rules?node_ip=${encodeURIComponent(selectedNodeIp)}`
        : `/api/clusters/${clusterId}/pg_hba/rules`;
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to add pg_hba rule');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Rule added successfully');
      queryClient.invalidateQueries({ queryKey: ['pg-hba-rules', clusterId] });
      setShowAddModal(false);
      setAddForm({ type: 'host', database: 'all', user: 'all', address: '0.0.0.0/0', method: 'md5' });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to add pg_hba rule');
    },
  });

  const applyChangesMutation = useMutation({
    mutationFn: async () => {
      const url = selectedNodeIp 
        ? `/api/clusters/${clusterId}/pg_hba/apply?node_ip=${encodeURIComponent(selectedNodeIp)}`
        : `/api/clusters/${clusterId}/pg_hba/apply`;
      const res = await fetch(url, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to apply changes');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'PostgreSQL configuration reloaded successfully');
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to apply changes');
    },
  });

  const handleAddRule = () => {
    if (!addForm.type || !addForm.database || !addForm.user || !addForm.address || !addForm.method) {
      toast.error('All fields are required');
      return;
    }
    addRuleMutation.mutate(addForm);
  };

  const rules = rulesData?.rules || [];
  const validRules = rules.filter(r => r.type !== 'raw');

  if (isCloudManaged) {
    return (
      <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 text-sm text-blue-800 dark:border-blue-800 dark:bg-blue-900/20 dark:text-blue-300">
        Aurora does not expose pg_hba.conf. TLS is enforced by AWS and shown on the Cloud security card.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">pg_hba.conf Management</h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Manage PostgreSQL host-based authentication rules
          </p>
          {rulesData?.file_path && (
            <div className="mt-1 space-y-1">
              <p className="text-xs text-gray-400 dark:text-gray-500">
                File: {rulesData.file_path}
              </p>
              {rulesData.node_ip && (
                <p className="text-xs text-gray-400 dark:text-gray-500 flex items-center gap-1">
                  <Server className="w-3 h-3" />
                  Node: {rulesData.node_ip}
                  {nodes.find(n => n.ip === rulesData.node_ip)?.role && (
                    <span className="px-1.5 py-0.5 text-xs bg-blue-100 text-blue-800 rounded dark:bg-blue-900 dark:text-blue-200">
                      {nodes.find(n => n.ip === rulesData.node_ip)?.role}
                    </span>
                  )}
                </p>
              )}
            </div>
          )}
        </div>
        <div className="flex items-center gap-2">
          <select
            value={selectedNodeIp || ''}
            onChange={(e) => setSelectedNodeIp(e.target.value || null)}
            className="px-3 py-2 text-sm border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white min-w-[200px]"
            disabled={nodes.length === 0}
          >
            <option value="">Auto (Primary Node)</option>
            {nodes.map((node: any) => (
              <option key={node.ip || node.id} value={node.ip}>
                {node.ip || node.hostname || 'Unknown'} {node.role ? `(${node.role})` : ''}
              </option>
            ))}
          </select>
          {nodes.length === 0 && (
            <span className="text-xs text-gray-400 dark:text-gray-500">Loading nodes...</span>
          )}
          <button
            onClick={() => refetch()}
            disabled={isLoading}
            className="px-3 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-gray-300 dark:border-neutral-700 dark:hover:bg-neutral-700 disabled:opacity-50"
          >
            <RefreshCw className={clsx('w-4 h-4', isLoading && 'animate-spin')} />
          </button>
          <button
            onClick={() => applyChangesMutation.mutate()}
            disabled={applyChangesMutation.isPending}
            className="px-4 py-2 text-sm font-medium text-white bg-green-600 rounded-lg hover:bg-green-700 dark:bg-green-500 dark:hover:bg-green-600 disabled:opacity-50"
          >
            <Save className="w-4 h-4 inline mr-1" />
            {applyChangesMutation.isPending ? 'Applying...' : 'Apply Changes'}
          </button>
          <button
            onClick={() => setShowAddModal(true)}
            className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600"
          >
            <Plus className="w-4 h-4 inline mr-1" />
            Add Rule
          </button>
        </div>
      </div>

      {error && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-800">
          <div className="flex items-center gap-2 text-red-800 dark:text-red-200">
            <AlertCircle className="w-5 h-5" />
            <span className="font-medium">Error loading pg_hba rules</span>
          </div>
          <p className="mt-1 text-sm text-red-600 dark:text-red-300">{(error as Error).message}</p>
        </div>
      )}

      {isLoading && !rulesData ? (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="w-8 h-8 animate-spin text-gray-400" />
        </div>
      ) : validRules.length === 0 ? (
        <div className="p-8 text-center bg-gray-50 rounded-lg dark:bg-neutral-800">
          <Shield className="w-12 h-12 mx-auto text-gray-400 mb-4" />
          <p className="text-gray-600 dark:text-gray-400">No pg_hba rules found</p>
        </div>
      ) : (
        <div className="overflow-hidden border border-gray-200 rounded-lg dark:border-neutral-700">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Type</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Database</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">User</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Address</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Method</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Raw</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-gray-200 dark:bg-neutral-900 dark:divide-neutral-700">
              {validRules.map((rule, idx) => (
                <tr key={`${rule.line_number || idx}`} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className="px-2 py-1 text-xs font-medium bg-blue-100 text-blue-800 rounded dark:bg-blue-900 dark:text-blue-200">
                      {rule.type}
                    </span>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {rule.database}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {rule.user}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    <code className="text-xs bg-gray-100 dark:bg-neutral-800 px-2 py-1 rounded">
                      {rule.address}
                    </code>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {rule.method}
                  </td>
                  <td className="px-6 py-4 text-sm text-gray-500 dark:text-gray-400">
                    <code className="text-xs bg-gray-100 dark:bg-neutral-800 px-2 py-1 rounded">
                      {rule.raw}
                    </code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Add Rule Modal */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50">
          <div className="bg-white rounded-lg shadow-xl max-w-md w-full mx-4 dark:bg-neutral-800">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Add pg_hba Rule</h3>
                <button
                  onClick={() => setShowAddModal(false)}
                  className="text-gray-400 hover:text-gray-500 dark:hover:text-gray-300"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Type *
                  </label>
                  <select
                    value={addForm.type}
                    onChange={(e) => setAddForm({ ...addForm, type: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                  >
                    <option value="host">host</option>
                    <option value="hostssl">hostssl</option>
                    <option value="hostnossl">hostnossl</option>
                    <option value="local">local</option>
                  </select>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Database *
                  </label>
                  <input
                    type="text"
                    value={addForm.database}
                    onChange={(e) => setAddForm({ ...addForm, database: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                    placeholder="all"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    User *
                  </label>
                  <input
                    type="text"
                    value={addForm.user}
                    onChange={(e) => setAddForm({ ...addForm, user: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                    placeholder="all"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Address *
                  </label>
                  <input
                    type="text"
                    value={addForm.address}
                    onChange={(e) => setAddForm({ ...addForm, address: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                    placeholder="0.0.0.0/0"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                    Method *
                  </label>
                  <select
                    value={addForm.method}
                    onChange={(e) => setAddForm({ ...addForm, method: e.target.value })}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
                  >
                    <option value="trust">trust</option>
                    <option value="reject">reject</option>
                    <option value="md5">md5</option>
                    <option value="password">password</option>
                    <option value="scram-sha-256">scram-sha-256</option>
                    <option value="ident">ident</option>
                    <option value="peer">peer</option>
                  </select>
                </div>

                <div className="flex justify-end gap-2 pt-4">
                  <button
                    onClick={() => setShowAddModal(false)}
                    className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 rounded-lg hover:bg-gray-200 dark:bg-neutral-700 dark:text-gray-300 dark:hover:bg-neutral-600"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleAddRule}
                    disabled={addRuleMutation.isPending}
                    className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600 disabled:opacity-50"
                  >
                    {addRuleMutation.isPending ? (
                      <>
                        <Loader2 className="w-4 h-4 inline mr-1 animate-spin" />
                        Adding...
                      </>
                    ) : (
                      'Add Rule'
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


