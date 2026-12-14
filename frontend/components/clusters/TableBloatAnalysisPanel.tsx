"use client";
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { RefreshCw, Loader2, AlertCircle, Database, TrendingUp, BarChart3, Search, Filter } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface TableBloat {
  schemaname: string;
  table_name: string;
  live_tuples: number;
  dead_tuples: number;
  dead_ratio_pct: number;
  total_size: string;
  total_size_bytes: number;
  last_vacuum?: string;
  last_autovacuum?: string;
}

interface TableBloatAnalysisPanelProps {
  clusterId: string;
  defaultDatabase?: string;
}

export function TableBloatAnalysisPanel({ clusterId, defaultDatabase = "postgres" }: TableBloatAnalysisPanelProps) {
  const [selectedDatabase, setSelectedDatabase] = useState(defaultDatabase);
  const [selectedSchema, setSelectedSchema] = useState('');
  const [minDeadRatio, setMinDeadRatio] = useState(5.0);
  const [searchTerm, setSearchTerm] = useState('');

  const { data: bloatData, isLoading, error, refetch } = useQuery({
    queryKey: ['table-bloat', clusterId, selectedDatabase, selectedSchema, minDeadRatio],
    queryFn: async () => {
      const params = new URLSearchParams({
        min_dead_ratio: minDeadRatio.toString(),
        limit: '100',
      });
      if (selectedDatabase) params.append('database', selectedDatabase);
      if (selectedSchema) params.append('schema', selectedSchema);
      
      const res = await fetch(`/api/clusters/${clusterId}/bloat/tables?${params}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch table bloat');
      }
      return res.json() as Promise<{ tables: TableBloat[]; count: number }>;
    },
    refetchInterval: 60000, // Refresh every minute
  });

  const tables = bloatData?.tables || [];
  const filteredTables = tables.filter(table =>
    table.table_name.toLowerCase().includes(searchTerm.toLowerCase()) ||
    table.schemaname.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const formatBytes = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(2)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Table Bloat Analysis</h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Analyze table bloat and identify tables that need vacuum
          </p>
        </div>
        <button
          onClick={() => refetch()}
          disabled={isLoading}
          className="px-3 py-2 text-sm font-medium text-gray-700 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 dark:bg-neutral-800 dark:text-gray-300 dark:border-neutral-700 dark:hover:bg-neutral-700 disabled:opacity-50"
        >
          <RefreshCw className={clsx('w-4 h-4', isLoading && 'animate-spin')} />
        </button>
      </div>

      {/* Filters */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4 p-4 bg-gray-50 rounded-lg dark:bg-neutral-800">
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Database</label>
          <input
            type="text"
            value={selectedDatabase}
            onChange={(e) => setSelectedDatabase(e.target.value)}
            className="w-full px-3 py-1 text-sm border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
            placeholder="postgres"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Schema</label>
          <input
            type="text"
            value={selectedSchema}
            onChange={(e) => setSelectedSchema(e.target.value)}
            className="w-full px-3 py-1 text-sm border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
            placeholder="Filter by schema"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Min Dead Ratio (%)</label>
          <input
            type="number"
            value={minDeadRatio}
            onChange={(e) => setMinDeadRatio(Number(e.target.value))}
            min="0"
            max="100"
            step="0.1"
            className="w-full px-3 py-1 text-sm border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">Search</label>
          <div className="relative">
            <Search className="absolute left-2 top-1/2 transform -translate-y-1/2 w-4 h-4 text-gray-400" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full pl-8 pr-3 py-1 text-sm border border-gray-300 rounded-lg dark:bg-neutral-700 dark:border-neutral-600 dark:text-white"
              placeholder="Search tables..."
            />
          </div>
        </div>
      </div>

      {error && (
        <div className="p-4 bg-red-50 border border-red-200 rounded-lg dark:bg-red-900/20 dark:border-red-800">
          <div className="flex items-center gap-2 text-red-800 dark:text-red-200">
            <AlertCircle className="w-5 h-5" />
            <span className="font-medium">Error loading table bloat</span>
          </div>
          <p className="mt-1 text-sm text-red-600 dark:text-red-300">{(error as Error).message}</p>
        </div>
      )}

      {isLoading && !bloatData ? (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="w-8 h-8 animate-spin text-gray-400" />
        </div>
      ) : filteredTables.length === 0 ? (
        <div className="p-8 text-center bg-gray-50 rounded-lg dark:bg-neutral-800">
          <Database className="w-12 h-12 mx-auto text-gray-400 mb-4" />
          <p className="text-gray-600 dark:text-gray-400">No tables with bloat found</p>
        </div>
      ) : (
        <div className="overflow-hidden border border-gray-200 rounded-lg dark:border-neutral-700">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Schema</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Table</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Live Tuples</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Dead Tuples</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Dead Ratio</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Total Size</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider dark:text-gray-400">Last Vacuum</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-gray-200 dark:bg-neutral-900 dark:divide-neutral-700">
              {filteredTables.map((table) => (
                <tr key={`${table.schemaname}.${table.table_name}`} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {table.schemaname}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900 dark:text-white">
                    {table.table_name}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {table.live_tuples.toLocaleString()}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {table.dead_tuples.toLocaleString()}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap">
                    <span className={clsx(
                      'px-2 py-1 text-xs font-medium rounded',
                      table.dead_ratio_pct > 20
                        ? 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200'
                        : table.dead_ratio_pct > 10
                        ? 'bg-orange-100 text-orange-800 dark:bg-orange-900 dark:text-orange-200'
                        : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
                    )}>
                      {table.dead_ratio_pct.toFixed(2)}%
                    </span>
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {table.total_size}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500 dark:text-gray-400">
                    {table.last_autovacuum || table.last_vacuum || '-'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {filteredTables.length > 0 && (
        <div className="text-sm text-gray-500 dark:text-gray-400">
          Showing {filteredTables.length} of {tables.length} tables with bloat
        </div>
      )}
    </div>
  );
}



