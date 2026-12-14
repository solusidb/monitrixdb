"use client";

import { useState, useEffect } from 'react';
import React from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  RefreshCw, Loader2, AlertCircle, Database, Search, Plus, Trash2, 
  TrendingUp, BarChart3, AlertTriangle, CheckCircle2, X, Wrench,
  FileText, Zap
} from 'lucide-react';
import { toast } from 'react-toastify';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, PieChart, Pie, Cell } from 'recharts';

interface IndexManagementPanelProps {
  clusterId: string;
  defaultDatabase?: string;
}

interface IndexInfo {
  index_name: string;
  schema_name: string;
  table_name: string;
  database_name: string;
  index_type: string;
  columns: string[];
  unique: boolean;
  primary: boolean;
  size_bytes: number;
  size_mb: number;
  scans: number;
  tuples_read: number;
  tuples_fetched: number;
  is_used: boolean;
  definition: string;
}

interface UnusedIndexRecommendation {
  index_name: string;
  schema_name: string;
  table_name: string;
  database_name: string;
  size_bytes: number;
  size_mb: number;
  last_scan: string | null;
  days_unused: number | null;
  recommendation: string;
  impact: "low" | "medium" | "high";
}

interface DuplicateIndex {
  indexes: string[];
  schema_name: string;
  table_name: string;
  database_name: string;
  columns: string[];
  total_size_bytes: number;
  total_size_mb: number;
  recommendation: string;
}

interface IndexSizeAnalysis {
  total_indexes: number;
  total_size_bytes: number;
  total_size_mb: number;
  largest_indexes: Array<{
    schema_name: string;
    table_name: string;
    index_name: string;
    size_bytes: number;
    size_mb: number;
    scans: number;
  }>;
  by_table: Array<{
    schema_name: string;
    table_name: string;
    index_count: number;
    total_size_bytes: number;
    total_size_mb: number;
  }>;
  by_schema: Array<{
    schema_name: string;
    index_count: number;
    total_size_bytes: number;
    total_size_mb: number;
  }>;
}

const COLORS = ['#3b82f6', '#ef4444', '#10b981', '#f59e0b', '#8b5cf6', '#ec4899'];

export function IndexManagementPanel({ clusterId, defaultDatabase }: IndexManagementPanelProps) {
  // Fetch cluster info to determine engine
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  // Determine default database based on engine
  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const computedDefaultDatabase = defaultDatabase || (isMySQL ? 'mysql' : 'postgres');

  // Fetch databases list
  const { data: databasesData, error: databasesError, isLoading: isLoadingDatabases } = useQuery<string[]>({
    queryKey: ['databases', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/databases`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        console.warn('Failed to fetch databases:', errorData);
        // Fallback to default based on engine
        return isMySQL ? ['mysql'] : ['postgres'];
      }
      const data = await res.json();
      console.log('Databases response:', data);
      // Handle both array of objects with .name property and array of strings
      if (Array.isArray(data)) {
        const dbNames = data.map((db: any) => {
          if (typeof db === 'string') return db;
          if (typeof db === 'object' && db !== null) {
            return db.name || db.database_name || String(db);
          }
          return String(db);
        }).filter(Boolean);
        return dbNames.length > 0 ? dbNames : (isMySQL ? ['mysql'] : ['postgres']);
      }
      return isMySQL ? ['mysql'] : ['postgres'];
    },
    enabled: !!clusterId && !!clusterData, // Only fetch when clusterId and clusterData are available
    retry: 1,
  });

  const databases = databasesData || (isMySQL ? ['mysql'] : ['postgres']);

  const [selectedDatabase, setSelectedDatabase] = useState(computedDefaultDatabase);
  const [selectedSchema, setSelectedSchema] = useState('');
  const [selectedTable, setSelectedTable] = useState('');
  const [searchTerm, setSearchTerm] = useState('');
  const [activeTab, setActiveTab] = useState<'list' | 'unused' | 'duplicates' | 'size' | 'maintenance'>('list');
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showDropModal, setShowDropModal] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState<IndexInfo | null>(null);
  const [previewData, setPreviewData] = useState<any>(null);
  
  const queryClient = useQueryClient();

  // Update selectedDatabase when databases are loaded or default changes
  useEffect(() => {
    if (databases.length > 0) {
      // If current selection is not in available databases, use first available or default
      if (!databases.includes(selectedDatabase)) {
        const newDatabase = databases.includes(computedDefaultDatabase) ? computedDefaultDatabase : databases[0];
        setSelectedDatabase(newDatabase);
      }
    }
  }, [databases, computedDefaultDatabase, selectedDatabase]);

  // Index list query
  const { data: indexesData, isLoading: isLoadingIndexes, error: indexesError, refetch: refetchIndexes } = useQuery<IndexInfo[]>({
    queryKey: ['indexes-list', clusterId, selectedDatabase, selectedSchema, selectedTable],
    queryFn: async () => {
      const params = new URLSearchParams({ database: selectedDatabase });
      if (selectedSchema) params.append('schema_name', selectedSchema);
      if (selectedTable) params.append('table_name', selectedTable);
      
      const res = await fetch(`/api/clusters/${clusterId}/indexes/list?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch indexes');
      }
      return res.json();
    },
    enabled: activeTab === 'list',
  });

  // Unused indexes query
  const { data: unusedIndexes, isLoading: isLoadingUnused, refetch: refetchUnused } = useQuery<UnusedIndexRecommendation[]>({
    queryKey: ['indexes-unused', clusterId, selectedDatabase],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/indexes/unused?database=${selectedDatabase}&min_size_mb=1.0&days_unused=7`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch unused indexes');
      }
      return res.json();
    },
    enabled: activeTab === 'unused',
  });

  // Duplicate indexes query
  const { data: duplicateIndexes, isLoading: isLoadingDuplicates, refetch: refetchDuplicates } = useQuery<DuplicateIndex[]>({
    queryKey: ['indexes-duplicates', clusterId, selectedDatabase],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/indexes/duplicates?database=${selectedDatabase}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch duplicate indexes');
      }
      return res.json();
    },
    enabled: activeTab === 'duplicates',
  });

  // Size analysis query
  const { data: sizeAnalysis, isLoading: isLoadingSize, refetch: refetchSize } = useQuery<IndexSizeAnalysis>({
    queryKey: ['indexes-size-analysis', clusterId, selectedDatabase],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/indexes/size-analysis?database=${selectedDatabase}&limit=20`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch size analysis');
      }
      return res.json();
    },
    enabled: activeTab === 'size',
  });

  // Create index mutation
  const createIndexMutation = useMutation({
    mutationFn: async (data: { preview?: boolean; indexData: any }) => {
      const url = `/api/clusters/${clusterId}/indexes/create${data.preview ? '?preview=true' : ''}`;
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data.indexData),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to create index');
      }
      return res.json();
    },
    onSuccess: (data, variables) => {
      if (variables.preview) {
        setPreviewData(data);
      } else {
        queryClient.invalidateQueries({ queryKey: ['indexes-list', clusterId] });
      setShowCreateModal(false);
      toast.success('Index created successfully');
      }
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to create index');
    },
  });

  // Drop index mutation
  const dropIndexMutation = useMutation({
    mutationFn: async (data: { preview?: boolean; indexData: any }) => {
      const url = `/api/clusters/${clusterId}/indexes/drop${data.preview ? '?preview=true' : ''}`;
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data.indexData),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to drop index');
      }
      return res.json();
    },
    onSuccess: (data, variables) => {
      if (variables.preview) {
        setPreviewData(data);
      } else {
        queryClient.invalidateQueries({ queryKey: ['indexes-list', clusterId] });
        queryClient.invalidateQueries({ queryKey: ['indexes-unused', clusterId] });
        queryClient.invalidateQueries({ queryKey: ['indexes-duplicates', clusterId] });
        setShowDropModal(false);
        setSelectedIndex(null);
        toast.success('Index dropped successfully');
      }
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to drop index');
    },
  });

  // Maintenance mutation
  const maintenanceMutation = useMutation({
    mutationFn: async (data: any) => {
      const res = await fetch(`/api/clusters/${clusterId}/indexes/maintenance`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to perform maintenance');
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['indexes-list', clusterId] });
      toast.success('Index maintenance completed successfully');
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to perform maintenance');
    },
  });

  // Reindex single index mutation
  const reindexIndexMutation = useMutation({
    mutationFn: async ({ database, schema_name, index_name, concurrent }: { database: string; schema_name: string; index_name: string; concurrent?: boolean }) => {
      const params = new URLSearchParams();
      if (concurrent) params.append('concurrent', 'true');
      
      const res = await fetch(`/api/clusters/${clusterId}/databases/${database}/indexes/${index_name}/reindex?${params}`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to reindex index');
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['indexes-list', clusterId] });
      toast.success('Index reindexed successfully');
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to reindex index');
    },
  });

  // Analyze table mutation
  const analyzeTableMutation = useMutation({
    mutationFn: async ({ database, schema_name, table_name }: { database: string; schema_name: string; table_name: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/indexes/maintenance`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          database,
          schema_name,
          table_name,
          maintenance_type: 'analyze',
          concurrent: false,
        }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to analyze table');
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['indexes-list', clusterId] });
      toast.success('Table analyzed successfully');
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to analyze table');
    },
  });

  const filteredIndexes = (indexesData || []).filter(idx =>
    idx.index_name.toLowerCase().includes(searchTerm.toLowerCase()) ||
    idx.table_name.toLowerCase().includes(searchTerm.toLowerCase()) ||
    idx.schema_name.toLowerCase().includes(searchTerm.toLowerCase())
  );

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Index Management</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Manage indexes, detect unused/duplicate indexes, and analyze index sizes
          </p>
        </div>
        <div className="flex items-center gap-2">
          {isLoadingDatabases ? (
            <div className="flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span className="text-gray-600 dark:text-neutral-400">Loading databases...</span>
            </div>
          ) : databasesError ? (
            <div className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-700 dark:bg-red-900/30 dark:text-red-300">
              Error loading databases
            </div>
          ) : (
            <select
              value={selectedDatabase}
              onChange={(e) => setSelectedDatabase(e.target.value)}
              className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
            >
              {databases.length > 0 ? (
                databases.map((db) => (
                  <option key={db} value={db}>
                    {db}
                  </option>
                ))
              ) : (
                <option value={computedDefaultDatabase}>{computedDefaultDatabase}</option>
              )}
            </select>
          )}
          <button
            onClick={() => {
              refetchIndexes();
              refetchUnused();
              refetchDuplicates();
              refetchSize();
            }}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="-mb-px flex space-x-8">
          {[
            { id: 'list', label: 'Index List', icon: Database },
            { id: 'unused', label: 'Unused Indexes', icon: AlertTriangle },
            { id: 'duplicates', label: 'Duplicates', icon: FileText },
            { id: 'size', label: 'Size Analysis', icon: BarChart3 },
            { id: 'maintenance', label: 'Maintenance', icon: Wrench },
          ].map(({ id, label, icon: Icon }) => (
          <button
              key={id}
              onClick={() => setActiveTab(id as any)}
              className={`
                flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium transition-colors
                ${activeTab === id
                  ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                  : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
                }
              `}
            >
              <Icon className="h-4 w-4" />
              {label}
          </button>
          ))}
        </nav>
      </div>

      {/* Tab Content */}
      {activeTab === 'list' && (
        <div className="space-y-4">
          {/* Filters and Actions */}
          <div className="flex items-center gap-4">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input
            type="text"
                placeholder="Search indexes..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="w-full rounded-md border border-gray-300 bg-white pl-10 pr-4 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
          />
        </div>
            <button
              onClick={() => setShowCreateModal(true)}
              className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
            >
              <Plus className="h-4 w-4" />
              Create Index
            </button>
      </div>

      {/* Indexes Table */}
          {isLoadingIndexes ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : indexesError ? (
            <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
              <div className="flex items-center gap-2">
                <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
                <p className="text-sm text-red-800 dark:text-red-300">
                  {indexesError instanceof Error ? indexesError.message : 'Failed to load indexes'}
                </p>
              </div>
            </div>
          ) : (
            <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
        <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Index Name
                </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Table
                </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Columns
                </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Type
                </th>
                      <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Size
                </th>
                      <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        Scans
                </th>
                      <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Actions
                </th>
              </tr>
            </thead>
                  <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                    {filteredIndexes.map((idx) => (
                      <tr key={`${idx.schema_name}.${idx.index_name}`} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                        <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                            <code className="text-xs text-gray-900 dark:text-white">
                              {idx.index_name}
                            </code>
                            {idx.primary && (
                              <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-medium text-blue-800 dark:bg-blue-900/30 dark:text-blue-300">
                                PK
                              </span>
                            )}
                            {idx.unique && (
                              <span className="rounded bg-green-100 px-2 py-0.5 text-xs font-medium text-green-800 dark:bg-green-900/30 dark:text-green-300">
                            UNIQUE
                          </span>
                        )}
                      </div>
                    </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                          {idx.schema_name}.{idx.table_name}
                    </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                          <code className="text-xs">{idx.columns.join(', ')}</code>
                    </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                          {idx.index_type}
                    </td>
                        <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                          {idx.size_mb.toFixed(2)} MB
                    </td>
                        <td className="px-4 py-3 text-right text-sm text-gray-600 dark:text-neutral-300">
                          {idx.scans.toLocaleString()}
                    </td>
                        <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-2">
                            {!idx.primary && (
                              <>
                        <button
                                  onClick={() => {
                                    if (confirm(`Reindex index "${idx.index_name}"? This may take some time.`)) {
                                      reindexIndexMutation.mutate({
                                        database: selectedDatabase,
                                        schema_name: idx.schema_name,
                                        index_name: idx.index_name,
                                        concurrent: true,
                                      });
                                    }
                                  }}
                                  disabled={reindexIndexMutation.isPending}
                                  className="text-xs text-blue-600 hover:text-blue-700 dark:text-blue-400 disabled:opacity-50"
                                  title="Reindex this index"
                                >
                                  Reindex
                        </button>
                        <button
                                  onClick={() => {
                                    analyzeTableMutation.mutate({
                                      database: selectedDatabase,
                                      schema_name: idx.schema_name,
                                      table_name: idx.table_name,
                                    });
                                  }}
                                  disabled={analyzeTableMutation.isPending}
                                  className="text-xs text-green-600 hover:text-green-700 dark:text-green-400 disabled:opacity-50"
                                  title="Analyze table statistics"
                                >
                                  Analyze
                        </button>
                                <button
                                  onClick={() => {
                                    setSelectedIndex(idx);
                                    setShowDropModal(true);
                                  }}
                                  className="text-xs text-red-600 hover:text-red-700 dark:text-red-400"
                                  title="Drop this index"
                                >
                                  Drop
                                </button>
                              </>
                            )}
                      </div>
                    </td>
                  </tr>
                    ))}
            </tbody>
          </table>
        </div>
      </div>
          )}
        </div>
      )}

      {/* Unused Indexes Tab */}
      {activeTab === 'unused' && (
        <div className="space-y-4">
          {isLoadingUnused ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : (
            <div className="space-y-4">
              {(unusedIndexes || []).map((idx) => (
                <div
                  key={`${idx.schema_name}.${idx.index_name}`}
                  className={`rounded-lg border p-4 ${
                    idx.impact === 'high'
                      ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                      : idx.impact === 'medium'
                      ? 'border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/20'
                      : 'border-blue-200 bg-blue-50 dark:border-blue-900 dark:bg-blue-950/20'
                  }`}
                >
                  <div className="flex items-start justify-between">
                    <div className="flex-1">
                      <div className="flex items-center gap-2 mb-2">
                        <code className="text-sm font-semibold text-gray-900 dark:text-white">
                          {idx.schema_name}.{idx.index_name}
                        </code>
                        <span className={`text-xs font-semibold px-2 py-1 rounded ${
                          idx.impact === 'high'
                            ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                            : idx.impact === 'medium'
                            ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400'
                            : 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400'
                        }`}>
                          {idx.impact.toUpperCase()} IMPACT
                        </span>
                      </div>
                      <p className="text-sm text-gray-700 dark:text-neutral-300 mb-1">
                        Table: {idx.table_name}
                      </p>
                      <p className="text-sm text-gray-700 dark:text-neutral-300 mb-2">
                        Size: {idx.size_mb.toFixed(2)} MB
                      </p>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">
                        {idx.recommendation}
              </p>
            </div>
              <button
                      onClick={() => {
                        // Find index info and drop it
                        const indexInfo = indexesData?.find(
                          i => i.index_name === idx.index_name && i.schema_name === idx.schema_name
                        );
                        if (indexInfo) {
                          setSelectedIndex(indexInfo);
                          setShowDropModal(true);
                        }
                      }}
                      className="ml-4 text-xs text-red-600 hover:text-red-700 dark:text-red-400"
                    >
                      Drop
              </button>
            </div>
          </div>
              ))}
              {(!unusedIndexes || unusedIndexes.length === 0) && (
                <div className="rounded-lg border border-gray-200 bg-white p-8 text-center dark:border-neutral-700 dark:bg-neutral-800">
                  <CheckCircle2 className="mx-auto h-12 w-12 text-green-500" />
                  <p className="mt-4 text-sm font-medium text-gray-900 dark:text-white">
                    No unused indexes found
                  </p>
                  <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">
                    All indexes are being used efficiently
                  </p>
                </div>
              )}
            </div>
          )}
            </div>
          )}

      {/* Duplicate Indexes Tab */}
      {activeTab === 'duplicates' && (
        <div className="space-y-4">
          {isLoadingDuplicates ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : (
            <div className="space-y-4">
              {(duplicateIndexes || []).map((dup, idx) => (
                <div
                  key={idx}
                  className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-900 dark:bg-amber-950/20"
                >
                  <div className="flex items-start justify-between">
                    <div className="flex-1">
                      <div className="flex items-center gap-2 mb-2">
                        <AlertTriangle className="h-5 w-5 text-amber-600 dark:text-amber-400" />
                        <p className="text-sm font-semibold text-gray-900 dark:text-white">
                          {dup.schema_name}.{dup.table_name}
                        </p>
                      </div>
                      <p className="text-sm text-gray-700 dark:text-neutral-300 mb-2">
                        Duplicate indexes: {dup.indexes.join(', ')}
                      </p>
                      <p className="text-sm text-gray-700 dark:text-neutral-300 mb-2">
                        Columns: {dup.columns.join(', ')}
                      </p>
                      <p className="text-sm text-gray-700 dark:text-neutral-300 mb-2">
                        Total size: {dup.total_size_mb.toFixed(2)} MB
                      </p>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">
                        {dup.recommendation}
                      </p>
                    </div>
                  </div>
                </div>
              ))}
              {(!duplicateIndexes || duplicateIndexes.length === 0) && (
                <div className="rounded-lg border border-gray-200 bg-white p-8 text-center dark:border-neutral-700 dark:bg-neutral-800">
                  <CheckCircle2 className="mx-auto h-12 w-12 text-green-500" />
                  <p className="mt-4 text-sm font-medium text-gray-900 dark:text-white">
                    No duplicate indexes found
                  </p>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Size Analysis Tab */}
      {activeTab === 'size' && (
        <div className="space-y-6">
          {isLoadingSize ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : sizeAnalysis ? (
            <>
              {/* Summary Cards */}
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-sm text-gray-600 dark:text-neutral-400">Total Indexes</p>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {sizeAnalysis.total_indexes}
                  </p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-sm text-gray-600 dark:text-neutral-400">Total Size</p>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {sizeAnalysis.total_size_mb.toFixed(2)} MB
                  </p>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <p className="text-sm text-gray-600 dark:text-neutral-400">Avg Size per Index</p>
                  <p className="text-2xl font-bold text-gray-900 dark:text-white">
                    {sizeAnalysis.total_indexes > 0 
                      ? (sizeAnalysis.total_size_mb / sizeAnalysis.total_indexes).toFixed(2)
                      : '0.00'
                    } MB
                  </p>
                </div>
              </div>

              {/* Largest Indexes */}
              <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-neutral-700 dark:bg-neutral-800">
                <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
                  Largest Indexes
                </h4>
                <ResponsiveContainer width="100%" height={300}>
                  <BarChart data={sizeAnalysis.largest_indexes.slice(0, 10)}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis 
                      dataKey="index_name" 
                      angle={-45}
                      textAnchor="end"
                      height={100}
                      tick={{ fontSize: 10 }}
                    />
                    <YAxis label={{ value: 'Size (MB)', angle: -90, position: 'insideLeft' }} />
                    <Tooltip />
                    <Bar dataKey="size_mb" fill="#3b82f6" />
                  </BarChart>
                </ResponsiveContainer>
              </div>

              {/* By Schema */}
              <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-neutral-700 dark:bg-neutral-800">
                <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
                  Indexes by Schema
                </h4>
                <ResponsiveContainer width="100%" height={300}>
                  <PieChart>
                    <Pie
                      data={sizeAnalysis.by_schema}
                      dataKey="total_size_mb"
                      nameKey="schema_name"
                      cx="50%"
                      cy="50%"
                      outerRadius={100}
                      label={(entry) => `${entry.schema_name}: ${entry.total_size_mb.toFixed(2)}MB`}
                    >
                      {sizeAnalysis.by_schema.map((entry, index) => (
                        <Cell key={`cell-${index}`} fill={COLORS[index % COLORS.length]} />
                      ))}
                    </Pie>
                    <Tooltip />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </>
          ) : null}
        </div>
      )}

      {/* Maintenance Tab */}
      {activeTab === 'maintenance' && (
        <div className="space-y-4">
          <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-neutral-700 dark:bg-neutral-800">
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
              Index Maintenance Operations
            </h4>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Maintenance Type
                </label>
                <select
                  id="maintenance-type"
                  className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                >
                  <option value="reindex">REINDEX</option>
                  <option value="vacuum">VACUUM ANALYZE</option>
                  <option value="analyze">ANALYZE</option>
                </select>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Schema (optional)
                </label>
                <input
                  type="text"
                  id="maintenance-schema"
                  placeholder="public"
                  className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Table (optional)
                </label>
                <input
                  type="text"
                  id="maintenance-table"
                  placeholder="users"
                  className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                />
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="maintenance-concurrent"
                  className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                />
                <label htmlFor="maintenance-concurrent" className="text-sm text-gray-700 dark:text-neutral-300">
                  Use CONCURRENTLY (recommended for production)
                </label>
              </div>
            <button
                onClick={() => {
                  const type = (document.getElementById('maintenance-type') as HTMLSelectElement)?.value;
                  const schema = (document.getElementById('maintenance-schema') as HTMLInputElement)?.value;
                  const table = (document.getElementById('maintenance-table') as HTMLInputElement)?.value;
                  const concurrent = (document.getElementById('maintenance-concurrent') as HTMLInputElement)?.checked;
                  
                  maintenanceMutation.mutate({
                    database: selectedDatabase,
                    schema_name: schema || null,
                    table_name: table || null,
                    maintenance_type: type,
                    concurrent,
                  });
                }}
                disabled={maintenanceMutation.isPending}
                className="w-full rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {maintenanceMutation.isPending ? (
                  <>
                    <Loader2 className="mr-2 inline h-4 w-4 animate-spin" />
                    Running...
                  </>
                ) : (
                  'Run Maintenance'
                )}
            </button>
            </div>
          </div>
        </div>
      )}

      {/* Create Index Modal */}
      {showCreateModal && (
        <CreateIndexModal
          clusterId={clusterId}
          database={selectedDatabase}
          onClose={() => {
                  setShowCreateModal(false);
            setPreviewData(null);
          }}
          onCreate={(indexData) => {
            createIndexMutation.mutate({ preview: false, indexData });
          }}
          onPreview={(indexData) => {
            createIndexMutation.mutate({ preview: true, indexData });
          }}
          previewData={previewData}
          isLoading={createIndexMutation.isPending}
        />
      )}

      {/* Drop Index Modal */}
      {showDropModal && selectedIndex && (
        <DropIndexModal
          clusterId={clusterId}
          database={selectedDatabase}
          index={selectedIndex}
          onClose={() => {
            setShowDropModal(false);
            setSelectedIndex(null);
            setPreviewData(null);
          }}
          onDrop={(indexData) => {
            dropIndexMutation.mutate({ preview: false, indexData });
          }}
          onPreview={(indexData) => {
            dropIndexMutation.mutate({ preview: true, indexData });
          }}
          previewData={previewData}
          isLoading={dropIndexMutation.isPending}
        />
      )}
    </div>
  );
}

// Create Index Modal Component
function CreateIndexModal({
  clusterId,
  database,
  onClose,
  onCreate,
  onPreview,
  previewData,
  isLoading,
}: {
  clusterId: string;
  database: string;
  onClose: () => void;
  onCreate: (data: any) => void;
  onPreview: (data: any) => void;
  previewData: any;
  isLoading: boolean;
}) {
  // Fetch cluster info to determine engine
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  // Determine if MySQL
  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';

  const [schemaName, setSchemaName] = useState(isMySQL ? '' : 'public');
  const [tableName, setTableName] = useState('');
  const [indexName, setIndexName] = useState('');
  const [columns, setColumns] = useState('');
  const [unique, setUnique] = useState(false);
  const [concurrent, setConcurrent] = useState(false);
  const [method, setMethod] = useState('btree');
  const [whereClause, setWhereClause] = useState('');
  const [includeColumns, setIncludeColumns] = useState('');

  const handleSubmit = (preview: boolean) => {
    // For MySQL, schema_name is not required (or can be empty)
    if ((!isMySQL && !schemaName) || !tableName || !indexName || !columns) {
      toast.error('Please fill in all required fields');
      return;
    }

    const indexData = {
      database,
      schema_name: isMySQL ? null : schemaName, // MySQL doesn't use schema
      table_name: tableName,
      index_name: indexName,
      columns: columns.split(',').map(c => c.trim()),
      unique,
      concurrent: isMySQL ? false : concurrent, // MySQL doesn't support CONCURRENTLY
      method: isMySQL ? (method === 'btree' ? 'btree' : 'btree') : method, // MySQL only supports BTREE, HASH, FULLTEXT, SPATIAL
      where_clause: whereClause || null,
      include_columns: isMySQL ? null : (includeColumns ? includeColumns.split(',').map(c => c.trim()) : null), // MySQL doesn't support INCLUDE
    };

    if (preview) {
      onPreview(indexData);
    } else {
      onCreate(indexData);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative w-full max-w-2xl rounded-xl bg-white p-6 shadow-xl dark:bg-neutral-800">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Create Index</h3>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

        <div className="space-y-4">
              <div className={isMySQL ? "grid grid-cols-1 gap-4" : "grid grid-cols-2 gap-4"}>
                {!isMySQL && (
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Schema *
                    </label>
                    <input
                      type="text"
                      value={schemaName}
                      onChange={(e) => setSchemaName(e.target.value)}
                      className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                      required
                    />
                  </div>
                )}
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Table *
                  </label>
                  <input
                    type="text"
                    value={tableName}
                    onChange={(e) => setTableName(e.target.value)}
                    className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                    required
                  />
                </div>
              </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              Index Name *
            </label>
            <input
              type="text"
              value={indexName}
              onChange={(e) => setIndexName(e.target.value)}
              className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              required
            />
          </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Columns * (comma-separated)
                </label>
                <input
                  type="text"
              value={columns}
              onChange={(e) => setColumns(e.target.value)}
              placeholder="id, created_at"
              className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              required
                />
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Index Method
                  </label>
                  <select
                    value={method}
                    onChange={(e) => setMethod(e.target.value)}
                    className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                  >
                    {isMySQL ? (
                      <>
                        <option value="btree">BTREE</option>
                        <option value="hash">HASH</option>
                        <option value="fulltext">FULLTEXT</option>
                        <option value="spatial">SPATIAL</option>
                      </>
                    ) : (
                      <>
                        <option value="btree">btree</option>
                        <option value="hash">hash</option>
                        <option value="gist">gist</option>
                        <option value="gin">gin</option>
                        <option value="brin">brin</option>
                      </>
                    )}
                  </select>
                </div>
          </div>

          <div className="flex items-center gap-4">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={unique}
                      onChange={(e) => setUnique(e.target.checked)}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">UNIQUE</span>
                  </label>
                  {!isMySQL && (
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={concurrent}
                        onChange={(e) => setConcurrent(e.target.checked)}
                        className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                      />
                      <span className="text-sm text-gray-700 dark:text-neutral-300">CONCURRENTLY</span>
                    </label>
                  )}
                </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  WHERE Clause {isMySQL ? '(for functional index)' : '(for partial index)'}
                </label>
                <input
                  type="text"
                  value={whereClause}
                  onChange={(e) => setWhereClause(e.target.value)}
                  placeholder={isMySQL ? "status = 'active'" : "status = 'active'"}
                  className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                />
              </div>

              {!isMySQL && (
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    INCLUDE Columns (comma-separated)
                  </label>
                  <input
                    type="text"
                    value={includeColumns}
                    onChange={(e) => setIncludeColumns(e.target.value)}
                    placeholder="email, name"
                    className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                  />
                </div>
              )}

          {previewData && (
            <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
              <h4 className="text-sm font-semibold text-blue-900 dark:text-blue-300 mb-2">
                Preview Impact
              </h4>
              <pre className="text-xs text-blue-800 dark:text-blue-200 mb-2 overflow-x-auto">
                {previewData.sql}
              </pre>
              {previewData.estimated_impact && (
                <div className="text-sm text-blue-700 dark:text-blue-300">
                  <p>Table Size: {(previewData.estimated_impact.table_size_bytes / (1024 * 1024)).toFixed(2)} MB</p>
                  <p>Estimated Rows: {previewData.estimated_impact.estimated_rows?.toLocaleString()}</p>
                  <p>Current Index Count: {previewData.estimated_impact.current_index_count}</p>
            </div>
              )}
            </div>
          )}

          <div className="flex justify-end gap-3">
              <button
              onClick={onClose}
              className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
              >
                Cancel
              </button>
              <button
              onClick={() => handleSubmit(true)}
              disabled={isLoading}
              className="rounded-md border border-blue-300 bg-blue-50 px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-100 dark:border-blue-700 dark:bg-blue-900/30 dark:text-blue-300"
            >
              Preview
            </button>
            <button
              onClick={() => handleSubmit(false)}
              disabled={isLoading}
              className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {isLoading ? (
                <>
                  <Loader2 className="mr-2 inline h-4 w-4 animate-spin" />
                    Creating...
                </>
                ) : (
                  'Create Index'
                )}
              </button>
            </div>
          </div>
        </div>
    </div>
  );
}

// Drop Index Modal Component
function DropIndexModal({
  clusterId,
  database,
  index,
  onClose,
  onDrop,
  onPreview,
  previewData,
  isLoading,
}: {
  clusterId: string;
  database: string;
  index: IndexInfo;
  onClose: () => void;
  onDrop: (data: any) => void;
  onPreview: (data: any) => void;
  previewData: any;
  isLoading: boolean;
}) {
  const [concurrent, setConcurrent] = useState(false);

  const handleSubmit = (preview: boolean) => {
    const indexData = {
      database,
      schema_name: index.schema_name,
      index_name: index.index_name,
      concurrent,
      if_exists: true,
    };

    if (preview) {
      onPreview(indexData);
    } else {
      onDrop(indexData);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} />
      <div className="relative w-full max-w-md rounded-xl bg-white p-6 shadow-xl dark:bg-neutral-800">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Drop Index</h3>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-4">
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-900 dark:bg-amber-950/20">
            <AlertTriangle className="h-5 w-5 text-amber-600 dark:text-amber-400 mb-2" />
            <p className="text-sm text-amber-800 dark:text-amber-300">
              Are you sure you want to drop index <strong>{index.schema_name}.{index.index_name}</strong>?
            </p>
            <p className="text-sm text-amber-700 dark:text-amber-400 mt-2">
              Size: {index.size_mb.toFixed(2)} MB | Scans: {index.scans.toLocaleString()}
            </p>
          </div>

          {previewData && (
            <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
              <h4 className="text-sm font-semibold text-blue-900 dark:text-blue-300 mb-2">
                Preview Impact
              </h4>
              <pre className="text-xs text-blue-800 dark:text-blue-200 mb-2 overflow-x-auto">
                {previewData.sql}
              </pre>
              {previewData.estimated_impact && (
                <div className="text-sm text-blue-700 dark:text-blue-300">
                  <p>Size to Free: {(previewData.estimated_impact.size_bytes / (1024 * 1024)).toFixed(2)} MB</p>
                  <p>Scans: {previewData.estimated_impact.scans}</p>
                  {previewData.estimated_impact.warning && (
                    <p className="text-amber-700 dark:text-amber-300 mt-2">
                      ⚠️ {previewData.estimated_impact.warning}
                    </p>
                  )}
                </div>
              )}
            </div>
          )}

          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={concurrent}
              onChange={(e) => setConcurrent(e.target.checked)}
              className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
            />
            <span className="text-sm text-gray-700 dark:text-neutral-300">Use CONCURRENTLY</span>
          </label>

          <div className="flex justify-end gap-3">
            <button
              onClick={onClose}
              className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
            >
              Cancel
            </button>
            <button
              onClick={() => handleSubmit(true)}
              disabled={isLoading}
              className="rounded-md border border-blue-300 bg-blue-50 px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-100 dark:border-blue-700 dark:bg-blue-900/30 dark:text-blue-300"
            >
              Preview
            </button>
            <button
              onClick={() => handleSubmit(false)}
              disabled={isLoading}
              className="rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
            >
              {isLoading ? (
                <>
                  <Loader2 className="mr-2 inline h-4 w-4 animate-spin" />
                  Dropping...
                </>
              ) : (
                'Drop Index'
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
