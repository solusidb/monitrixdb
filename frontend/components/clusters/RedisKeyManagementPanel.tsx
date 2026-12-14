"use client";

import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Search, Plus, Trash2, RefreshCw, Key, Eye, Edit, Copy, CheckCircle2,
  XCircle, Loader2, AlertTriangle, Filter, X, ChevronRight, ChevronLeft,
  Clock, Hash, List, Layers, Database, Zap, Upload, FileText
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface RedisKey {
  key: string;
  type?: string;
  ttl?: number;
  ttl_human?: string;
  size?: number;
  value_preview?: any;
  exists?: boolean;
}

interface KeyInspection extends RedisKey {
  success: boolean;
  error?: string;
}

export function RedisKeyManagementPanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [searchPattern, setSearchPattern] = useState('*');
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [inspectedKey, setInspectedKey] = useState<string | null>(null);
  const [keyInspection, setKeyInspection] = useState<KeyInspection | null>(null);
  const [showSetKeyModal, setShowSetKeyModal] = useState(false);
  const [showImportModal, setShowImportModal] = useState(false);
  const [newKeyName, setNewKeyName] = useState('');
  const [newKeyValue, setNewKeyValue] = useState('');
  const [newKeyTTL, setNewKeyTTL] = useState<number | null>(null);
  const [importData, setImportData] = useState('');
  const [importFormat, setImportFormat] = useState('auto');
  const [importOverwrite, setImportOverwrite] = useState(false);
  const [cursor, setCursor] = useState(0);
  const [hasMore, setHasMore] = useState(false);

  // Fetch keys
  const { data: keysData, isLoading: keysLoading, refetch: refetchKeys } = useQuery({
    queryKey: ['redis-keys', clusterId, searchPattern, cursor],
    queryFn: async () => {
      const params = new URLSearchParams({
        pattern: searchPattern,
        cursor: cursor.toString(),
        limit: '100',
      });
      const response = await fetch(`/api/clusters/${clusterId}/redis/keys?${params}`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch keys');
      }
      return response.json();
    },
  });

  // Inspect key
  const inspectKeyMutation = useMutation({
    mutationFn: async (key: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/keys/${encodeURIComponent(key)}`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to inspect key');
      }
      return response.json();
    },
    onSuccess: (data) => {
      setKeyInspection(data);
      setInspectedKey(data.key);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to inspect key');
    },
  });

  // Get key value
  const getKeyValueMutation = useMutation({
    mutationFn: async (key: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/keys/${encodeURIComponent(key)}/value`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to get key value');
      }
      return response.json();
    },
    onSuccess: (data) => {
      setKeyInspection({
        ...keyInspection!,
        value_preview: data.value,
      });
      toast.success('Key value retrieved');
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to get key value');
    },
  });

  // Set key
  const setKeyMutation = useMutation({
    mutationFn: async ({ key, value, ttl }: { key: string; value: string; ttl?: number }) => {
      const body: any = { value };
      if (ttl) body.ex = ttl;
      
      const response = await fetch(`/api/clusters/${clusterId}/redis/keys/${encodeURIComponent(key)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to set key');
      }
      return response.json();
    },
    onSuccess: () => {
      toast.success('Key set successfully');
      setShowSetKeyModal(false);
      setNewKeyName('');
      setNewKeyValue('');
      setNewKeyTTL(null);
      queryClient.invalidateQueries({ queryKey: ['redis-keys', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to set key');
    },
  });

  // Import keys
  const importKeysMutation = useMutation({
    mutationFn: async ({ data, format, overwrite }: { data: string; format: string; overwrite: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/keys/import`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data, format, overwrite }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to import keys');
      }
      return response.json();
    },
    onSuccess: (data: any) => {
      const { successful, failed, skipped, total } = data;
      let message = `Import completed: ${successful} successful`;
      if (failed > 0) message += `, ${failed} failed`;
      if (skipped > 0) message += `, ${skipped} skipped`;
      toast.success(message);
      setShowImportModal(false);
      setImportData('');
      setImportFormat('auto');
      setImportOverwrite(false);
      queryClient.invalidateQueries({ queryKey: ['redis-keys', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to import keys');
    },
  });

  const handleFileUpload = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (e) => {
      const content = e.target?.result as string;
      setImportData(content);
      
      // Auto-detect format from file extension
      const ext = file.name.split('.').pop()?.toLowerCase();
      if (ext === 'json') setImportFormat('json');
      else if (ext === 'csv') setImportFormat('csv');
      else if (ext === 'txt') setImportFormat('text');
    };
    reader.readAsText(file);
  };

  const handleImport = () => {
    if (!importData.trim()) {
      toast.error('Import data is required');
      return;
    }
    importKeysMutation.mutate({
      data: importData,
      format: importFormat,
      overwrite: importOverwrite,
    });
  };

  // Delete key
  const deleteKeyMutation = useMutation({
    mutationFn: async (key: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/keys/${encodeURIComponent(key)}`, {
        method: 'DELETE',
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to delete key');
      }
      return response.json();
    },
    onSuccess: () => {
      toast.success('Key deleted successfully');
      queryClient.invalidateQueries({ queryKey: ['redis-keys', clusterId] });
      if (inspectedKey) {
        setInspectedKey(null);
        setKeyInspection(null);
      }
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to delete key');
    },
  });

  // Batch delete
  const batchDeleteMutation = useMutation({
    mutationFn: async (keys: string[]) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/keys/batch-delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ keys }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to delete keys');
      }
      return response.json();
    },
    onSuccess: (data) => {
      toast.success(`Deleted ${data.keys_deleted} out of ${data.keys_requested} keys`);
      setSelectedKeys(new Set());
      queryClient.invalidateQueries({ queryKey: ['redis-keys', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to delete keys');
    },
  });

  const keys = keysData?.keys || [];
  const totalKeys = keysData?.total || 0;

  useEffect(() => {
    if (keysData) {
      setHasMore(keysData.has_more || false);
    }
  }, [keysData]);

  const handleSearch = () => {
    setCursor(0);
    refetchKeys();
  };

  const handleInspect = (key: string) => {
    inspectKeyMutation.mutate(key);
  };

  const handleDelete = (key: string) => {
    if (confirm(`Are you sure you want to delete key "${key}"?`)) {
      deleteKeyMutation.mutate(key);
    }
  };

  const handleBatchDelete = () => {
    if (selectedKeys.size === 0) return;
    if (confirm(`Are you sure you want to delete ${selectedKeys.size} key(s)?`)) {
      batchDeleteMutation.mutate(Array.from(selectedKeys));
    }
  };

  const handleSetKey = () => {
    if (!newKeyName || !newKeyValue) {
      toast.error('Key name and value are required');
      return;
    }
    setKeyMutation.mutate({
      key: newKeyName,
      value: newKeyValue,
      ttl: newKeyTTL || undefined,
    });
  };

  const toggleKeySelection = (key: string) => {
    const newSelected = new Set(selectedKeys);
    if (newSelected.has(key)) {
      newSelected.delete(key);
    } else {
      newSelected.add(key);
    }
    setSelectedKeys(newSelected);
  };

  const getTypeIcon = (type?: string) => {
    switch (type?.toLowerCase()) {
      case 'string': return <Hash className="h-4 w-4" />;
      case 'list': return <List className="h-4 w-4" />;
      case 'set': return <Layers className="h-4 w-4" />;
      case 'hash': return <Database className="h-4 w-4" />;
      case 'zset': return <Zap className="h-4 w-4" />;
      default: return <Key className="h-4 w-4" />;
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="rounded-xl border bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-semibold">Redis Key Management</h3>
          <div className="flex gap-2">
            <button
              onClick={() => setShowImportModal(true)}
              className="flex items-center gap-2 rounded-lg bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700"
            >
              <Upload className="h-4 w-4" />
              Import Keys
            </button>
            <button
              onClick={() => setShowSetKeyModal(true)}
              className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
            >
              <Plus className="h-4 w-4" />
              Add Key
            </button>
            {selectedKeys.size > 0 && (
              <button
                onClick={handleBatchDelete}
                disabled={batchDeleteMutation.isPending}
                className="flex items-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
              >
                {batchDeleteMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Trash2 className="h-4 w-4" />
                )}
                Delete Selected ({selectedKeys.size})
              </button>
            )}
          </div>
        </div>

        {/* Search */}
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              type="text"
              value={searchPattern}
              onChange={(e) => setSearchPattern(e.target.value)}
              onKeyPress={(e) => e.key === 'Enter' && handleSearch()}
              placeholder="Pattern (e.g., user:*, session:*)"
              className="w-full rounded-lg border border-gray-300 bg-white py-2 pl-10 pr-4 text-sm dark:border-neutral-700 dark:bg-neutral-800"
            />
          </div>
          <button
            onClick={handleSearch}
            disabled={keysLoading}
            className="flex items-center gap-2 rounded-lg bg-gray-100 px-4 py-2 text-sm font-medium hover:bg-gray-200 dark:bg-neutral-800 dark:hover:bg-neutral-700"
          >
            {keysLoading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            Search
          </button>
        </div>

        {/* Stats */}
        {keysData && (
          <div className="mt-4 text-sm text-gray-600 dark:text-neutral-400">
            Found {totalKeys} key(s) matching pattern "{searchPattern}"
          </div>
        )}
      </div>

      {/* Keys List */}
      <div className="rounded-xl border bg-white dark:border-neutral-800 dark:bg-neutral-900">
        {keysLoading ? (
          <div className="flex items-center justify-center p-12">
            <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
          </div>
        ) : keys.length === 0 ? (
          <div className="p-12 text-center text-gray-500 dark:text-neutral-400">
            No keys found. Try a different pattern.
          </div>
        ) : (
          <>
            <div className="divide-y dark:divide-neutral-800">
              {keys.map((key: string) => (
                <div
                  key={key}
                  className="flex items-center gap-4 p-4 hover:bg-gray-50 dark:hover:bg-neutral-800/50"
                >
                  <input
                    type="checkbox"
                    checked={selectedKeys.has(key)}
                    onChange={() => toggleKeySelection(key)}
                    className="h-4 w-4 rounded border-gray-300"
                  />
                  <div className="flex-1">
                    <div className="font-mono text-sm font-medium">{key}</div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => handleInspect(key)}
                      className="rounded-lg p-2 text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-700"
                      title="Inspect"
                    >
                      <Eye className="h-4 w-4" />
                    </button>
                    <button
                      onClick={() => handleDelete(key)}
                      disabled={deleteKeyMutation.isPending}
                      className="rounded-lg p-2 text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20"
                      title="Delete"
                    >
                      {deleteKeyMutation.isPending ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Trash2 className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Pagination */}
            {hasMore && (
              <div className="flex items-center justify-between border-t p-4 dark:border-neutral-800">
                <button
                  onClick={() => setCursor(Math.max(0, cursor - 100))}
                  disabled={cursor === 0}
                  className="flex items-center gap-2 rounded-lg border px-4 py-2 text-sm disabled:opacity-50"
                >
                  <ChevronLeft className="h-4 w-4" />
                  Previous
                </button>
                <button
                  onClick={() => setCursor(cursor + 100)}
                  className="flex items-center gap-2 rounded-lg border px-4 py-2 text-sm"
                >
                  Next
                  <ChevronRight className="h-4 w-4" />
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {/* Key Inspection Modal */}
      {inspectedKey && keyInspection && (
        <div className="rounded-xl border bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="mb-4 flex items-center justify-between">
            <h4 className="text-lg font-semibold">Key Inspection</h4>
            <button
              onClick={() => {
                setInspectedKey(null);
                setKeyInspection(null);
              }}
              className="text-gray-400 hover:text-gray-600"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <div className="space-y-4">
            <div>
              <div className="text-sm font-medium text-gray-600 dark:text-neutral-400">Key</div>
              <div className="font-mono text-sm">{keyInspection.key}</div>
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div>
                <div className="text-sm font-medium text-gray-600 dark:text-neutral-400">Type</div>
                <div className="flex items-center gap-2 text-sm">
                  {getTypeIcon(keyInspection.type)}
                  {keyInspection.type || 'unknown'}
                </div>
              </div>
              <div>
                <div className="text-sm font-medium text-gray-600 dark:text-neutral-400">TTL</div>
                <div className="flex items-center gap-2 text-sm">
                  <Clock className="h-4 w-4" />
                  {keyInspection.ttl_human || 'No expiration'}
                </div>
              </div>
            </div>

            {keyInspection.size !== undefined && (
              <div>
                <div className="text-sm font-medium text-gray-600 dark:text-neutral-400">Size</div>
                <div className="text-sm">{keyInspection.size} items</div>
              </div>
            )}

            {keyInspection.value_preview !== undefined && (
              <div>
                <div className="mb-2 flex items-center justify-between">
                  <div className="text-sm font-medium text-gray-600 dark:text-neutral-400">Value Preview</div>
                  <button
                    onClick={() => getKeyValueMutation.mutate(keyInspection.key)}
                    disabled={getKeyValueMutation.isPending}
                    className="text-xs text-blue-600 hover:text-blue-700"
                  >
                    {getKeyValueMutation.isPending ? 'Loading...' : 'Load Full Value'}
                  </button>
                </div>
                <div className="rounded-lg border bg-gray-50 p-3 font-mono text-xs dark:border-neutral-700 dark:bg-neutral-800">
                  {typeof keyInspection.value_preview === 'object'
                    ? JSON.stringify(keyInspection.value_preview, null, 2)
                    : String(keyInspection.value_preview)}
                </div>
              </div>
            )}

            <div className="flex gap-2">
              <button
                onClick={() => handleDelete(keyInspection.key)}
                disabled={deleteKeyMutation.isPending}
                className="flex items-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
              >
                <Trash2 className="h-4 w-4" />
                Delete Key
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Set Key Modal */}
      {showSetKeyModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-md rounded-xl border bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mb-4 flex items-center justify-between">
              <h4 className="text-lg font-semibold">Set Key</h4>
              <button
                onClick={() => {
                  setShowSetKeyModal(false);
                  setNewKeyName('');
                  setNewKeyValue('');
                  setNewKeyTTL(null);
                }}
                className="text-gray-400 hover:text-gray-600"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4">
              <div>
                <label className="mb-1 block text-sm font-medium">Key Name</label>
                <input
                  type="text"
                  value={newKeyName}
                  onChange={(e) => setNewKeyName(e.target.value)}
                  placeholder="e.g., user:123"
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
                />
              </div>

              <div>
                <label className="mb-1 block text-sm font-medium">Value</label>
                <textarea
                  value={newKeyValue}
                  onChange={(e) => setNewKeyValue(e.target.value)}
                  placeholder="Enter value"
                  rows={4}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
                />
              </div>

              <div>
                <label className="mb-1 block text-sm font-medium">TTL (seconds, optional)</label>
                <input
                  type="number"
                  value={newKeyTTL || ''}
                  onChange={(e) => setNewKeyTTL(e.target.value ? parseInt(e.target.value) : null)}
                  placeholder="Leave empty for no expiration"
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
                />
              </div>

              <div className="flex gap-2">
                <button
                  onClick={handleSetKey}
                  disabled={setKeyMutation.isPending || !newKeyName || !newKeyValue}
                  className="flex-1 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {setKeyMutation.isPending ? (
                    <span className="flex items-center justify-center gap-2">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Setting...
                    </span>
                  ) : (
                    'Set Key'
                  )}
                </button>
                <button
                  onClick={() => {
                    setShowSetKeyModal(false);
                    setNewKeyName('');
                    setNewKeyValue('');
                    setNewKeyTTL(null);
                  }}
                  className="rounded-lg border px-4 py-2 text-sm font-medium"
                >
                  Cancel
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Import Keys Modal */}
      {showImportModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50">
          <div className="w-full max-w-3xl rounded-xl border bg-white p-6 shadow-xl dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mb-4 flex items-center justify-between">
              <h4 className="text-lg font-semibold">Import Keys</h4>
              <button
                onClick={() => {
                  setShowImportModal(false);
                  setImportData('');
                  setImportFormat('auto');
                  setImportOverwrite(false);
                }}
                className="text-gray-400 hover:text-gray-600"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4">
              {/* Format Selection */}
              <div>
                <label className="mb-1 block text-sm font-medium">Format</label>
                <select
                  value={importFormat}
                  onChange={(e) => setImportFormat(e.target.value)}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
                >
                  <option value="auto">Auto-detect</option>
                  <option value="json">JSON</option>
                  <option value="csv">CSV</option>
                  <option value="text">Plain Text</option>
                </select>
                <p className="mt-1 text-xs text-gray-500">
                  JSON: {"{"}"key1": "value1", "key2": "value2"{"}"} or [{"{"}"key": "k1", "value": "v1", "ttl": 3600{"}"}]
                  <br />
                  CSV: key,value,ttl (header optional)
                  <br />
                  Text: key=value or key:value (one per line)
                </p>
              </div>

              {/* File Upload */}
              <div>
                <label className="mb-1 block text-sm font-medium">Upload File</label>
                <input
                  type="file"
                  accept=".json,.csv,.txt"
                  onChange={handleFileUpload}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
                />
              </div>

              {/* Text Input */}
              <div>
                <label className="mb-1 block text-sm font-medium">Or Paste Data</label>
                <textarea
                  value={importData}
                  onChange={(e) => setImportData(e.target.value)}
                  placeholder="Paste your key-value data here..."
                  rows={12}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 font-mono text-sm dark:border-neutral-700 dark:bg-neutral-800"
                />
              </div>

              {/* Options */}
              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="overwrite"
                  checked={importOverwrite}
                  onChange={(e) => setImportOverwrite(e.target.checked)}
                  className="h-4 w-4 rounded border-gray-300"
                />
                <label htmlFor="overwrite" className="text-sm">
                  Overwrite existing keys
                </label>
              </div>

              {/* Import Result */}
              {importKeysMutation.data && (
                <div className="rounded-lg border border-green-200 bg-green-50 p-3 dark:border-green-800 dark:bg-green-900/20">
                  <div className="text-sm">
                    <div className="font-medium text-green-800 dark:text-green-200">
                      Import Summary:
                    </div>
                    <div className="mt-1 text-green-700 dark:text-green-300">
                      Total: {importKeysMutation.data.total} | 
                      Successful: {importKeysMutation.data.successful} | 
                      Failed: {importKeysMutation.data.failed} | 
                      Skipped: {importKeysMutation.data.skipped}
                    </div>
                    {importKeysMutation.data.format_detected && (
                      <div className="mt-1 text-xs text-green-600 dark:text-green-400">
                        Format detected: {importKeysMutation.data.format_detected}
                      </div>
                    )}
                    {importKeysMutation.data.errors && importKeysMutation.data.errors.length > 0 && (
                      <div className="mt-2 max-h-32 overflow-y-auto text-xs">
                        <div className="font-medium">Errors:</div>
                        {importKeysMutation.data.errors.slice(0, 10).map((err: string, idx: number) => (
                          <div key={idx} className="text-red-600 dark:text-red-400">{err}</div>
                        ))}
                        {importKeysMutation.data.errors.length > 10 && (
                          <div className="text-gray-500">... and {importKeysMutation.data.errors.length - 10} more</div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Actions */}
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => {
                    setShowImportModal(false);
                    setImportData('');
                    setImportFormat('auto');
                    setImportOverwrite(false);
                  }}
                  className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:hover:bg-neutral-700"
                >
                  Cancel
                </button>
                <button
                  onClick={handleImport}
                  disabled={importKeysMutation.isPending || !importData.trim()}
                  className="flex items-center gap-2 rounded-lg bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700 disabled:opacity-50"
                >
                  {importKeysMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Importing...
                    </>
                  ) : (
                    <>
                      <Upload className="h-4 w-4" />
                      Import Keys
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
