"use client";

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Database, RefreshCw, Loader2, AlertCircle, Key, Trash2 } from 'lucide-react';
import clsx from 'clsx';

interface SchemaAnalyzerPanelProps {
  clusterId: string;
}

interface TableWithoutPrimaryKey {
  database: string;
  schema: string;
  table: string;
  row_estimate?: number;
  total_bytes?: number;
}

interface RedundantIndex {
  database: string;
  schema: string;
  table: string;
  redundant_index: string;
  redundant_columns: string[];
  covering_index: string;
  covering_columns: string[];
  recommendation: string;
  redundant_index_size_bytes?: number;
  covering_index_size_bytes?: number;
  redundant_index_scans?: number;
  covering_index_scans?: number;
}

interface SchemaAnalyzerResponse {
  cluster_id: string;
  generated_at: string;
  tables_without_primary_keys: TableWithoutPrimaryKey[];
  redundant_indexes: RedundantIndex[];
}

function formatBytes(bytes?: number): string {
  if (!bytes) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(2)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatNumber(num?: number): string {
  if (num === undefined || num === null) return '—';
  return num.toLocaleString();
}

export function SchemaAnalyzerPanel({ clusterId }: SchemaAnalyzerPanelProps) {
  const [activeTab, setActiveTab] = useState<'tables' | 'indexes'>('tables');

  // Fetch cluster info to determine engine
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');

  const {
    data: schemaData,
    isLoading,
    error,
    refetch,
  } = useQuery<SchemaAnalyzerResponse>({
    queryKey: ['schema-analyzer', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/schema-analyzer`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch schema analyzer data');
      }
      return response.json();
    },
    retry: false,
    enabled: !!clusterId,
  });

  const tablesWithoutPK = schemaData?.tables_without_primary_keys || [];
  const redundantIndexes = schemaData?.redundant_indexes || [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold text-gray-900 dark:text-white">Schema Analyzer</h2>
          <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
            Analyze database schema for missing primary keys and redundant indexes
          </p>
        </div>
        <button
          onClick={() => refetch()}
          disabled={isLoading}
          className="flex items-center gap-2 px-4 py-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 disabled:opacity-50"
        >
          {isLoading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          <span className="text-sm">Refresh</span>
        </button>
      </div>

      {/* Stats */}
      {schemaData && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="rounded-xl border border-orange-200 bg-orange-50 p-4 dark:border-orange-900 dark:bg-orange-950/20">
            <div className="flex items-center gap-2 mb-2">
              <Key className="h-4 w-4 text-orange-600 dark:text-orange-400" />
              <span className="text-sm font-medium text-orange-700 dark:text-orange-400">Tables without PK</span>
            </div>
            <p className="text-2xl font-bold text-orange-600 dark:text-orange-400">{tablesWithoutPK.length}</p>
          </div>
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
            <div className="flex items-center gap-2 mb-2">
              <Trash2 className="h-4 w-4 text-red-600 dark:text-red-400" />
              <span className="text-sm font-medium text-red-700 dark:text-red-400">Redundant Indexes</span>
            </div>
            <p className="text-2xl font-bold text-red-600 dark:text-red-400">{redundantIndexes.length}</p>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="flex space-x-8">
          <button
            onClick={() => setActiveTab('tables')}
            className={clsx(
              'py-4 px-1 border-b-2 font-medium text-sm transition-colors',
              activeTab === 'tables'
                ? 'border-purple-600 text-purple-600 dark:border-purple-500 dark:text-purple-500'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            Tables without Primary Keys ({tablesWithoutPK.length})
          </button>
          <button
            onClick={() => setActiveTab('indexes')}
            className={clsx(
              'py-4 px-1 border-b-2 font-medium text-sm transition-colors',
              activeTab === 'indexes'
                ? 'border-purple-600 text-purple-600 dark:border-purple-500 dark:text-purple-500'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            Redundant Indexes ({redundantIndexes.length})
          </button>
        </nav>
      </div>

      {/* Content */}
      {isLoading ? (
        <div className="flex items-center justify-center h-64">
          <Loader2 className="h-8 w-8 animate-spin text-purple-600" />
        </div>
      ) : error ? (
        <div className="rounded-xl border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
          <div className="flex items-start gap-3">
            <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
            <div>
              <h3 className="font-semibold text-red-900 dark:text-red-300 mb-1">Failed to load schema analyzer data</h3>
              <p className="text-sm text-red-700 dark:text-red-400">
                {error instanceof Error ? error.message : 'Unknown error occurred'}
              </p>
            </div>
          </div>
        </div>
      ) : activeTab === 'tables' ? (
        <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden">
          {tablesWithoutPK.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
              <Database className="h-12 w-12 mb-4 opacity-50" />
              <p className="text-lg font-medium">No tables without primary keys</p>
              <p className="text-sm mt-1">All tables have primary keys defined</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Database</th>
                    {!isMySQL && (
                      <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Schema</th>
                    )}
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Table</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Row Estimate</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Size</th>
                  </tr>
                </thead>
                <tbody>
                  {tablesWithoutPK.map((table, idx) => (
                    <tr
                      key={idx}
                      className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800"
                    >
                      <td className="py-3 px-4 text-sm text-gray-900 dark:text-white">{table.database}</td>
                      {!isMySQL && (
                        <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{table.schema || '—'}</td>
                      )}
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400 font-medium">{table.table}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{formatNumber(table.row_estimate)}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{formatBytes(table.total_bytes)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : (
        <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden">
          {redundantIndexes.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
              <Database className="h-12 w-12 mb-4 opacity-50" />
              <p className="text-lg font-medium">No redundant indexes found</p>
              <p className="text-sm mt-1">All indexes are efficiently used</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Database</th>
                    {!isMySQL && (
                      <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Schema</th>
                    )}
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Table</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Redundant Index</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Covering Index</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Size Saved</th>
                    <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Recommendation</th>
                  </tr>
                </thead>
                <tbody>
                  {redundantIndexes.map((index, idx) => (
                    <tr
                      key={idx}
                      className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800"
                    >
                      <td className="py-3 px-4 text-sm text-gray-900 dark:text-white">{index.database}</td>
                      {!isMySQL && (
                        <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{index.schema || '—'}</td>
                      )}
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400 font-medium">{index.table}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        <div>
                          <div className="font-medium">{index.redundant_index}</div>
                          <div className="text-xs text-gray-500 dark:text-neutral-500">
                            ({index.redundant_columns.join(', ')})
                          </div>
                        </div>
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        <div>
                          <div className="font-medium">{index.covering_index}</div>
                          <div className="text-xs text-gray-500 dark:text-neutral-500">
                            ({index.covering_columns.join(', ')})
                          </div>
                        </div>
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        {formatBytes(index.redundant_index_size_bytes)}
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400 max-w-md">
                        {index.recommendation}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {schemaData && (
        <div className="text-xs text-gray-500 dark:text-neutral-400 text-center">
          Generated at: {new Date(schemaData.generated_at).toLocaleString()}
        </div>
      )}
    </div>
  );
}








