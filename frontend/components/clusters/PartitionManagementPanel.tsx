"use client";

import { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  RefreshCw, Loader2, AlertCircle, Database, Search, Plus, Trash2, 
  Link, Unlink, BarChart3, X, ChevronDown, ChevronRight
} from 'lucide-react';
import { toast } from 'react-toastify';

interface PartitionManagementPanelProps {
  clusterId: string;
  defaultDatabase?: string;
  engine?: string;
}

interface PartitionInfo {
  parent_table: string;
  parent_schema: string;
  partition_name: string;
  partition_schema: string;
  partition_type: string;
  partition_key: string;
  partition_expression: string | null;
  size_bytes: number;
  size_mb: number;
  row_count: number | null;
  is_default: boolean;
  constraint_name: string | null;
}

interface PartitionTree {
  table_name: string;
  schema_name: string;
  partition_type: string;
  partition_key: string;
  partition_count: number;
  total_size_bytes: number;
  total_size_mb: number;
  partitions: PartitionInfo[];
}

export function PartitionManagementPanel({ clusterId, defaultDatabase, engine }: PartitionManagementPanelProps) {
  const [selectedDatabase, setSelectedDatabase] = useState(defaultDatabase);
  const [selectedSchema, setSelectedSchema] = useState('');
  const [selectedTable, setSelectedTable] = useState('');
  const [searchTerm, setSearchTerm] = useState('');
  const [expandedTables, setExpandedTables] = useState<Set<string>>(new Set());
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showAttachModal, setShowAttachModal] = useState(false);
  const [selectedPartition, setSelectedPartition] = useState<PartitionInfo | null>(null);
  
  const queryClient = useQueryClient();

  // Determine engine type
  const engineLower = (engine || '').toLowerCase();
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');

  // Partitions query
  const { data: partitionsData, isLoading, error, refetch } = useQuery<PartitionTree[]>({
    queryKey: ['partitions-list', clusterId, selectedDatabase, selectedSchema, selectedTable],
    queryFn: async () => {
      const params = new URLSearchParams({ database: selectedDatabase });
      if (selectedSchema) params.append('schema_name', selectedSchema);
      if (selectedTable) params.append('table_name', selectedTable);
      
      const res = await fetch(`/api/clusters/${clusterId}/partitions/list?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch partitions');
      }
      return res.json();
    },
    refetchInterval: 30000, // Refresh every 30 seconds
  });

  // Create partition mutation
  const createPartitionMutation = useMutation({
    mutationFn: async (data: any) => {
      const res = await fetch(`/api/clusters/${clusterId}/partitions/create`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to create partition');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Partition created successfully');
      queryClient.invalidateQueries({ queryKey: ['partitions-list'] });
      setShowCreateModal(false);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to create partition');
    },
  });

  // Drop partition mutation
  const dropPartitionMutation = useMutation({
    mutationFn: async (data: { database: string; schema_name: string; partition_name: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/partitions/drop`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to drop partition');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Partition dropped successfully');
      queryClient.invalidateQueries({ queryKey: ['partitions-list'] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to drop partition');
    },
  });

  // Attach partition mutation
  const attachPartitionMutation = useMutation({
    mutationFn: async (data: any) => {
      const res = await fetch(`/api/clusters/${clusterId}/partitions/attach`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to attach partition');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Partition attached successfully');
      queryClient.invalidateQueries({ queryKey: ['partitions-list'] });
      setShowAttachModal(false);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to attach partition');
    },
  });

  // Detach partition mutation
  const detachPartitionMutation = useMutation({
    mutationFn: async (data: { database: string; schema_name: string; table_name: string; partition_name: string; concurrently?: boolean }) => {
      const res = await fetch(`/api/clusters/${clusterId}/partitions/detach`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to detach partition');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Partition detached successfully');
      queryClient.invalidateQueries({ queryKey: ['partitions-list'] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to detach partition');
    },
  });

  const toggleTable = (tableKey: string) => {
    const newExpanded = new Set(expandedTables);
    if (newExpanded.has(tableKey)) {
      newExpanded.delete(tableKey);
    } else {
      newExpanded.add(tableKey);
    }
    setExpandedTables(newExpanded);
  };

  const filteredPartitions = partitionsData?.filter(tree => {
    const matchesSearch = 
      tree.table_name.toLowerCase().includes(searchTerm.toLowerCase()) ||
      tree.schema_name.toLowerCase().includes(searchTerm.toLowerCase());
    return matchesSearch;
  }) || [];

  const formatSize = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(2)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Partition Management</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Manage table partitions, create/drop partitions, attach/detach operations
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={selectedDatabase}
            onChange={(e) => setSelectedDatabase(e.target.value)}
            className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
          >
            {defaultDatabase === 'mysql' ? (
              <>
                <option value="mysql">mysql</option>
                <option value="information_schema">information_schema</option>
              </>
            ) : (
              <option value="postgres">postgres</option>
            )}
          </select>
          <button
            onClick={() => refetch()}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
          <button
            onClick={() => setShowCreateModal(true)}
            className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            <Plus className="h-4 w-4" />
            Create Partition
          </button>
          <button
            onClick={() => setShowAttachModal(true)}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <Link className="h-4 w-4" />
            Attach
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex items-center gap-4">
        <div className="flex-1">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
            <input
              type="text"
              placeholder="Search partitions..."
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full rounded-md border border-gray-300 bg-white pl-10 pr-4 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
            />
          </div>
        </div>
      </div>

      {/* Partitions Tree */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
        {isLoading ? (
          <div className="flex items-center justify-center p-8">
            <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
          </div>
        ) : error ? (
          <div className="flex items-center justify-center p-8 text-red-600 dark:text-red-400">
            <AlertCircle className="h-5 w-5 mr-2" />
            {error instanceof Error ? error.message : 'Failed to load partitions'}
          </div>
        ) : filteredPartitions.length === 0 ? (
          <div className="p-8 text-center text-gray-500 dark:text-neutral-400">
            No partitioned tables found
          </div>
        ) : (
          <div className="divide-y divide-gray-200 dark:divide-neutral-800">
            {filteredPartitions.map((tree) => {
              const tableKey = `${tree.schema_name}.${tree.table_name}`;
              const isExpanded = expandedTables.has(tableKey);
              
              return (
                <div key={tableKey}>
                  <div
                    className="flex items-center justify-between p-4 hover:bg-gray-50 dark:hover:bg-neutral-800 cursor-pointer"
                    onClick={() => toggleTable(tableKey)}
                  >
                    <div className="flex items-center gap-3 flex-1">
                      {isExpanded ? (
                        <ChevronDown className="h-4 w-4 text-gray-400" />
                      ) : (
                        <ChevronRight className="h-4 w-4 text-gray-400" />
                      )}
                      <Database className="h-5 w-5 text-blue-500" />
                      <div>
                        <div className="font-medium text-gray-900 dark:text-white">
                          {tree.schema_name}.{tree.table_name}
                        </div>
                        <div className="text-sm text-gray-500 dark:text-neutral-400">
                          {tree.partition_type} • {tree.partition_count} partitions • {formatSize(tree.total_size_bytes)}
                        </div>
                      </div>
                    </div>
                  </div>
                  
                  {isExpanded && (
                    <div className="bg-gray-50 dark:bg-neutral-800/50">
                      {tree.partitions.map((partition) => (
                        <div
                          key={partition.partition_name}
                          className="flex items-center justify-between p-4 pl-12 border-t border-gray-200 dark:border-neutral-700"
                        >
                          <div className="flex-1">
                            <div className="font-medium text-gray-900 dark:text-white">
                              {partition.partition_name}
                            </div>
                            <div className="text-sm text-gray-500 dark:text-neutral-400">
                              {partition.partition_type} • {formatSize(partition.size_bytes)}
                              {partition.row_count !== null && ` • ${partition.row_count.toLocaleString()} rows`}
                            </div>
                            {partition.partition_expression && (
                              <div className="text-xs text-gray-400 dark:text-neutral-500 mt-1 font-mono">
                                {partition.partition_expression}
                              </div>
                            )}
                          </div>
                          <div className="flex items-center gap-2">
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                if (confirm(`Detach partition ${partition.partition_name}?`)) {
                                  detachPartitionMutation.mutate({
                                    database: selectedDatabase,
                                    schema_name: partition.partition_schema,
                                    table_name: partition.parent_table,
                                    partition_name: partition.partition_name,
                                    concurrently: false,
                                  });
                                }
                              }}
                              className="p-2 text-orange-600 hover:bg-orange-50 dark:hover:bg-orange-900/20 rounded"
                              title="Detach partition"
                            >
                              <Unlink className="h-4 w-4" />
                            </button>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                if (confirm(`Drop partition ${partition.partition_name}? This cannot be undone!`)) {
                                  dropPartitionMutation.mutate({
                                    database: selectedDatabase,
                                    schema_name: partition.partition_schema,
                                    partition_name: partition.partition_name,
                                  });
                                }
                              }}
                              className="p-2 text-red-600 hover:bg-red-50 dark:hover:bg-red-900/20 rounded"
                              title="Drop partition"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Create Partition Modal */}
      {showCreateModal && (
        <CreatePartitionModal
          clusterId={clusterId}
          database={selectedDatabase}
          isMySQL={isMySQL}
          isPostgres={isPostgres}
          onClose={() => setShowCreateModal(false)}
          onCreate={(data) => createPartitionMutation.mutate(data)}
          isLoading={createPartitionMutation.isPending}
        />
      )}

      {/* Attach Partition Modal */}
      {showAttachModal && (
        <AttachPartitionModal
          clusterId={clusterId}
          database={selectedDatabase}
          onClose={() => setShowAttachModal(false)}
          onAttach={(data) => attachPartitionMutation.mutate(data)}
          isLoading={attachPartitionMutation.isPending}
        />
      )}
    </div>
  );
}

// Create Partition Modal Component
function CreatePartitionModal({
  clusterId,
  database,
  isMySQL,
  isPostgres,
  onClose,
  onCreate,
  isLoading,
}: {
  clusterId: string;
  database: string;
  isMySQL: boolean;
  isPostgres: boolean;
  onClose: () => void;
  onCreate: (data: any) => void;
  isLoading: boolean;
}) {
  const [formData, setFormData] = useState({
    schema_name: isMySQL ? (database || 'mysql') : 'public',
    table_name: '',
    partition_name: '',
    partition_type: 'RANGE',
    partition_expression: '',
    tablespace: '',
  });

  // Fetch tables list when database or schema changes
  const { data: tablesData, isLoading: tablesLoading } = useQuery({
    queryKey: ['tables-list', clusterId, database, formData.schema_name],
    queryFn: async () => {
      const params = new URLSearchParams({ database });
      if (formData.schema_name && isPostgres) {
        params.append('schema_name', formData.schema_name);
      }
      const res = await fetch(`/api/clusters/${clusterId}/tables?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch tables');
      }
      return res.json();
    },
    enabled: !!database && !!formData.schema_name,
  });

  const tables = tablesData?.tables || [];

  // Update schema_name when database changes (for MySQL)
  useEffect(() => {
    if (isMySQL && database) {
      setFormData(prev => ({ ...prev, schema_name: database }));
    }
  }, [database, isMySQL]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onCreate({
      database,
      ...formData,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Create Partition</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300">
            <X className="h-5 w-5" />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Schema Name
            </label>
            <input
              type="text"
              value={formData.schema_name}
              onChange={(e) => setFormData({ ...formData, schema_name: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Table Name
            </label>
            {tablesLoading ? (
              <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-neutral-400">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading tables...
              </div>
            ) : tables.length > 0 ? (
              <select
                value={formData.table_name}
                onChange={(e) => setFormData({ ...formData, table_name: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                required
              >
                <option value="">Select a table...</option>
                {tables.map((table: string) => (
                  <option key={table} value={table}>
                    {table}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                value={formData.table_name}
                onChange={(e) => setFormData({ ...formData, table_name: e.target.value })}
                placeholder="Enter table name manually"
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
                required
              />
            )}
            {tablesData && tables.length === 0 && (
              <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                No tables found in {isMySQL ? 'database' : 'schema'} "{formData.schema_name}". Enter table name manually.
              </p>
            )}
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Partition Name
            </label>
            <input
              type="text"
              value={formData.partition_name}
              onChange={(e) => setFormData({ ...formData, partition_name: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Partition Type
            </label>
            <select
              value={formData.partition_type}
              onChange={(e) => setFormData({ ...formData, partition_type: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
            >
              <option value="RANGE">RANGE</option>
              <option value="LIST">LIST</option>
              <option value="HASH">HASH</option>
            </select>
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Partition Expression
            </label>
            <textarea
              value={formData.partition_expression}
              onChange={(e) => setFormData({ ...formData, partition_expression: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm font-mono dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              rows={3}
              placeholder={
                isMySQL
                  ? formData.partition_type === 'RANGE'
                    ? "VALUES LESS THAN (20240101)"
                    : formData.partition_type === 'LIST'
                    ? "VALUES IN (1, 2, 3)"
                    : "PARTITIONS 4"
                  : "FOR VALUES FROM ('2024-01-01') TO ('2024-02-01')"
              }
              required
            />
            <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
              {isMySQL ? (
                <>
                  {formData.partition_type === 'RANGE' && (
                    <>Example: VALUES LESS THAN (20240101) for RANGE partitions</>
                  )}
                  {formData.partition_type === 'LIST' && (
                    <>Example: VALUES IN (1, 2, 3) for LIST partitions</>
                  )}
                  {formData.partition_type === 'HASH' && (
                    <>Example: PARTITIONS 4 for HASH partitions (number of partitions)</>
                  )}
                </>
              ) : (
                <>Example: FOR VALUES FROM ('2024-01-01') TO ('2024-02-01') for RANGE partitions</>
              )}
            </p>
          </div>
          {!isMySQL && (
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                Tablespace (Optional)
              </label>
              <input
                type="text"
                value={formData.tablespace}
                onChange={(e) => setFormData({ ...formData, tablespace: e.target.value })}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              />
            </div>
          )}
          {isMySQL && (
            <div className="rounded-lg border border-blue-200 bg-blue-50 p-3 dark:border-blue-800 dark:bg-blue-900/20">
              <p className="text-xs text-blue-800 dark:text-blue-300">
                <strong>Note:</strong> For MySQL, partition name is not required when using ADD PARTITION. 
                MySQL automatically names partitions. The partition expression format differs:
                <ul className="mt-2 ml-4 list-disc space-y-1">
                  <li><strong>RANGE:</strong> VALUES LESS THAN (value)</li>
                  <li><strong>LIST:</strong> VALUES IN (value1, value2, ...)</li>
                  <li><strong>HASH:</strong> PARTITIONS n (where n is number of partitions)</li>
                </ul>
              </p>
            </div>
          )}
          <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 dark:border-neutral-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isLoading}
              className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
            >
              {isLoading && <Loader2 className="h-4 w-4 animate-spin" />}
              Create Partition
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// Attach Partition Modal Component
function AttachPartitionModal({
  clusterId,
  database,
  onClose,
  onAttach,
  isLoading,
}: {
  clusterId: string;
  database: string;
  onClose: () => void;
  onAttach: (data: any) => void;
  isLoading: boolean;
}) {
  const [formData, setFormData] = useState({
    schema_name: 'public',
    table_name: '',
    partition_name: '',
    partition_expression: '',
  });

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onAttach({
      database,
      ...formData,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Attach Partition</h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300">
            <X className="h-5 w-5" />
          </button>
        </div>
        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Schema Name
            </label>
            <input
              type="text"
              value={formData.schema_name}
              onChange={(e) => setFormData({ ...formData, schema_name: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Parent Table Name
            </label>
            <input
              type="text"
              value={formData.table_name}
              onChange={(e) => setFormData({ ...formData, table_name: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Partition Table Name
            </label>
            <input
              type="text"
              value={formData.partition_name}
              onChange={(e) => setFormData({ ...formData, partition_name: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              required
            />
          </div>
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Partition Expression
            </label>
            <textarea
              value={formData.partition_expression}
              onChange={(e) => setFormData({ ...formData, partition_expression: e.target.value })}
              className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm font-mono dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200"
              rows={3}
              placeholder="FOR VALUES FROM ('2024-01-01') TO ('2024-02-01')"
              required
            />
          </div>
          <div className="flex justify-end gap-2 pt-4 border-t border-gray-200 dark:border-neutral-700">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 dark:border-neutral-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isLoading}
              className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
            >
              {isLoading && <Loader2 className="h-4 w-4 animate-spin" />}
              Attach Partition
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}


