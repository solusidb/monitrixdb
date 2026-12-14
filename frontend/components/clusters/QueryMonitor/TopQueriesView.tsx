"use client";

import React, { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, Loader2, X, ArrowUp, ArrowDown, ChevronsUpDown } from 'lucide-react';
import { toast } from 'react-toastify';

interface TopQueriesViewProps {
  clusterId: string;
}

type SortColumn = 'database' | 'calls' | 'rows' | 'max_time' | 'mean_time' | 'stddev_time' | 'total_time' | null;
type SortDirection = 'asc' | 'desc' | null;

export function TopQueriesView({ clusterId }: TopQueriesViewProps) {
  const [databaseFilter, setDatabaseFilter] = useState('all');
  const [userFilter, setUserFilter] = useState('all');
  const [truncateQuery, setTruncateQuery] = useState(true);
  const [refreshInterval, setRefreshInterval] = useState(5);
  const [sortColumn, setSortColumn] = useState<SortColumn>(null);
  const [sortDirection, setSortDirection] = useState<SortDirection>(null);

  const {
    data: topQueriesData,
    isLoading,
    refetch,
    error: topQueriesError,
  } = useQuery({
    queryKey: ['top-queries', clusterId, databaseFilter, userFilter],
    queryFn: async () => {
      let url = `/api/clusters/${clusterId}/queries/stats?limit=100`;
      if (databaseFilter !== 'all') {
        url += `&database=${encodeURIComponent(databaseFilter)}`;
      }
      if (userFilter !== 'all') {
        url += `&username=${encodeURIComponent(userFilter)}`;
      }
      const response = await fetch(url);
      if (!response.ok) {
        if (response.status === 404) {
          return [];
        }
        const body = await response.json().catch(() => ({}));
        throw new Error(body?.detail || body?.error || 'Failed to fetch top queries');
      }
      const data = await response.json();
      return Array.isArray(data) ? data : [];
    },
    refetchInterval: refreshInterval > 0 ? refreshInterval * 1000 : false,
    retry: false,
  });

  const rawQueries = Array.isArray(topQueriesData) ? topQueriesData : [];

  // Fetch databases list
  const { data: databasesData } = useQuery<string[]>({
    queryKey: ['databases', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/databases`);
      if (!response.ok) {
        return [];
      }
      const data = await response.json();
      // Ensure we always return an array of strings
      if (Array.isArray(data)) {
        return data.map((db: any) => {
          if (typeof db === 'string') return db;
          if (typeof db === 'object' && db !== null) {
            return db.name || db.database_name || String(db);
          }
          return String(db);
        }).filter(Boolean);
      }
      return [];
    },
    retry: false,
  });

  // Extract unique databases and users from queries
  const { databases, users } = useMemo(() => {
    const dbSet = new Set<string>();
    const userSet = new Set<string>();
    
    rawQueries.forEach((query: any) => {
      if (query.database) dbSet.add(query.database);
      if (query.username) userSet.add(query.username);
    });

    return {
      databases: Array.from(dbSet).sort(),
      users: Array.from(userSet).sort(),
    };
  }, [rawQueries]);

  // Clear queries mutation
  const queryClient = useQueryClient();
  const clearQueriesMutation = useMutation({
    mutationFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/queries/clear`, {
        method: 'POST',
      });
      if (!response.ok) {
        const error = await response.json().catch(() => ({ detail: 'Failed to clear queries' }));
        throw new Error(error.detail || error.error || 'Failed to clear queries');
      }
      return response.json();
    },
    onSuccess: () => {
      toast.success('Query statistics cleared successfully');
      queryClient.invalidateQueries({ queryKey: ['top-queries', clusterId] });
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to clear queries');
    },
  });

  const handleClearQueries = () => {
    if (window.confirm('Are you sure you want to clear all query statistics? This action cannot be undone.')) {
      clearQueriesMutation.mutate();
    }
  };

  // Filter and sort queries
  const queries = useMemo(() => {
    let filtered = rawQueries;
    
    // Apply database filter
    if (databaseFilter !== 'all') {
      filtered = filtered.filter((q: any) => q.database === databaseFilter);
    }
    
    // Apply user filter
    if (userFilter !== 'all') {
      filtered = filtered.filter((q: any) => q.username === userFilter);
    }

    // Apply sorting
    if (!sortColumn || !sortDirection) {
      return filtered;
    }

    const sorted = [...filtered].sort((a, b) => {
      let aValue: any = a[sortColumn];
      let bValue: any = b[sortColumn];

      // Handle null/undefined values
      if (aValue == null) aValue = sortDirection === 'asc' ? -Infinity : Infinity;
      if (bValue == null) bValue = sortDirection === 'asc' ? -Infinity : Infinity;

      // Compare values
      if (typeof aValue === 'string' && typeof bValue === 'string') {
        return sortDirection === 'asc' 
          ? aValue.localeCompare(bValue)
          : bValue.localeCompare(aValue);
      }

      // Numeric comparison
      const numA = Number(aValue);
      const numB = Number(bValue);
      
      return sortDirection === 'asc' ? numA - numB : numB - numA;
    });

    return sorted;
  }, [rawQueries, databaseFilter, userFilter, sortColumn, sortDirection]);

  const handleSort = (column: SortColumn) => {
    if (sortColumn === column) {
      // Toggle direction: asc -> desc -> null
      if (sortDirection === 'asc') {
        setSortDirection('desc');
      } else if (sortDirection === 'desc') {
        setSortColumn(null);
        setSortDirection(null);
      }
    } else {
      setSortColumn(column);
      setSortDirection('asc');
    }
  };

  const getSortIcon = (column: SortColumn) => {
    if (sortColumn !== column) {
      return <ChevronsUpDown className="h-4 w-4 text-gray-400" />;
    }
    return sortDirection === 'asc' 
      ? <ArrowUp className="h-4 w-4 text-purple-600" />
      : <ArrowDown className="h-4 w-4 text-purple-600" />;
  };

  return (
    <div className="space-y-4">
      {/* Filters and Controls */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div className="flex items-center gap-2">
          <select
            value={databaseFilter}
            onChange={(e) => setDatabaseFilter(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
          >
            <option value="all">All</option>
            {databases.map((db) => (
              <option key={db} value={db}>
                {db}
              </option>
            ))}
          </select>
          <select
            value={userFilter}
            onChange={(e) => setUserFilter(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
          >
            <option value="all">All</option>
            {users.map((user) => (
              <option key={user} value={user}>
                {user}
              </option>
            ))}
          </select>
        </div>

        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2">
            <span className="text-sm text-gray-700 dark:text-neutral-300">Truncate query</span>
            <button
              onClick={() => setTruncateQuery(!truncateQuery)}
              className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
                truncateQuery ? 'bg-purple-600' : 'bg-gray-300 dark:bg-neutral-600'
              }`}
            >
              <span
                className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                  truncateQuery ? 'translate-x-6' : 'translate-x-1'
                }`}
              />
            </button>
          </div>

          <div className="flex items-center gap-2">
            <span className="text-sm text-gray-600 dark:text-neutral-400">Refresh:</span>
            <select
              value={refreshInterval}
              onChange={(e) => setRefreshInterval(Number(e.target.value))}
              className="px-2 py-1 border border-gray-300 rounded dark:bg-neutral-800 dark:border-neutral-700 dark:text-white text-sm"
            >
              <option value={0}>Off</option>
              <option value={5}>5 sec</option>
              <option value={10}>10 sec</option>
              <option value={30}>30 sec</option>
              <option value={60}>1 min</option>
            </select>
            <button
              onClick={() => refetch()}
              className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800"
              title="Refresh now"
            >
              <RefreshCw className="h-4 w-4" />
            </button>
          </div>

          <button 
            onClick={handleClearQueries}
            disabled={clearQueriesMutation.isPending}
            className="px-4 py-2 bg-purple-600 text-white rounded-lg hover:bg-purple-700 disabled:opacity-50 disabled:cursor-not-allowed text-sm"
          >
            {clearQueriesMutation.isPending ? (
              <>
                <Loader2 className="h-4 w-4 inline animate-spin mr-2" />
                Clearing...
              </>
            ) : (
              'Clear all queries'
            )}
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden">
        {isLoading ? (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="h-6 w-6 animate-spin text-purple-600" />
          </div>
        ) : topQueriesError ? (
          <div className="flex items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
            <p className="text-sm">{(topQueriesError as Error).message || 'Failed to load top queries'}</p>
          </div>
        ) : queries.length > 0 ? (
          <div 
            className="overflow-x-auto border-t border-gray-200 dark:border-neutral-700"
            style={{ 
              maxWidth: '100%',
              WebkitOverflowScrolling: 'touch',
            }}
          >
            <table className="w-full" style={{ minWidth: '900px', tableLayout: 'fixed' }}>
              <colgroup>
                <col style={{ width: '16%' }} />
                <col style={{ width: '8%' }} />
                <col style={{ width: '7%' }} />
                <col style={{ width: '8%' }} />
                <col style={{ width: '8%' }} />
                <col style={{ width: '9%' }} />
                <col style={{ width: '9%' }} />
                <col style={{ width: '9%' }} />
                <col style={{ width: '13%' }} />
                <col style={{ width: '13%' }} />
              </colgroup>
              <thead>
                <tr className="border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                  <th className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300">Query</th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('database')}
                  >
                    <div className="flex items-center gap-1">
                      <span>DB</span>
                      {getSortIcon('database')}
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('calls')}
                  >
                    <div className="flex items-center gap-1">
                      <span>Count</span>
                      {getSortIcon('calls')}
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('rows')}
                  >
                    <div className="flex items-center gap-1">
                      <span>Rows Sent</span>
                      {getSortIcon('rows')}
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('rows')}
                  >
                    <div className="flex items-center gap-1">
                      <span>Rows Examined</span>
                      {getSortIcon('rows')}
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('max_time')}
                  >
                    <div className="flex items-center gap-1">
                      <span>Max</span>
                      {getSortIcon('max_time')}
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('mean_time')}
                  >
                    <div className="flex items-center gap-1">
                      <span>Avg</span>
                      {getSortIcon('mean_time')}
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('stddev_time')}
                  >
                    <div className="flex items-center gap-1">
                      <span>Stddev</span>
                      {getSortIcon('stddev_time')}
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('total_time')}
                  >
                    <div className="flex items-center gap-1">
                      <span>Total exec time</span>
                      {getSortIcon('total_time')}
                    </div>
                  </th>
                  <th className="text-left py-3 px-2 font-semibold text-sm text-gray-700 dark:text-neutral-300">Last seen</th>
                </tr>
              </thead>
              <tbody>
                {queries.map((query: any, index: number) => (
                  <tr key={index} className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800">
                    <td className="py-3 px-2 text-sm text-gray-900 dark:text-white">
                      <div 
                        className="break-words" 
                        style={{ 
                          maxHeight: '50px', 
                          overflow: 'hidden', 
                          lineHeight: '1.3',
                          wordBreak: 'break-word',
                          display: '-webkit-box',
                          WebkitLineClamp: 2,
                          WebkitBoxOrient: 'vertical'
                        }}
                        title={query.query_text || '—'}
                      >
                        {truncateQuery && query.query_text && query.query_text.length > 80
                          ? `${query.query_text.substring(0, 80)}...`
                          : query.query_text || '—'}
                      </div>
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 truncate" title={query.database || '—'}>
                      {query.database || '—'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 text-right">
                      {query.calls ? query.calls.toLocaleString() : '0'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 text-right">
                      {query.rows ? query.rows.toLocaleString() : '—'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 text-right">
                      {query.rows ? query.rows.toLocaleString() : '—'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 text-right whitespace-nowrap">
                      {query.max_time ? `${query.max_time.toFixed(2)}s` : '—'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 text-right whitespace-nowrap">
                      {query.mean_time ? `${query.mean_time.toFixed(2)}s` : '—'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 text-right whitespace-nowrap">
                      {query.stddev_time ? `${query.stddev_time.toFixed(2)}s` : '—'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 text-right whitespace-nowrap">
                      {query.total_time ? formatDuration(query.total_time) : '—'}
                    </td>
                    <td className="py-3 px-2 text-sm text-gray-600 dark:text-neutral-400 whitespace-nowrap">
                      {query.last_executed ? formatRelativeTime(query.last_executed) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
            No queries found
          </div>
        )}
      </div>
    </div>
  );
}

function formatDuration(seconds: number): string {
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

const relativeTimeFormatter = typeof Intl !== 'undefined'
  ? new Intl.RelativeTimeFormat('en', { numeric: 'auto' })
  : null;

function formatRelativeTime(dateInput?: string | number | Date | null): string {
  if (!dateInput) return '-';
  const date = new Date(dateInput);
  if (Number.isNaN(date.getTime())) return '-';

  const diffInSeconds = Math.floor((date.getTime() - Date.now()) / 1000);
  const ranges = [
    { limit: 60, divisor: 1, unit: 'second' },
    { limit: 3600, divisor: 60, unit: 'minute' },
    { limit: 86400, divisor: 3600, unit: 'hour' },
    { limit: 604800, divisor: 86400, unit: 'day' },
    { limit: 2629800, divisor: 604800, unit: 'week' },
    { limit: 31557600, divisor: 2629800, unit: 'month' },
    { limit: Infinity, divisor: 31557600, unit: 'year' },
  ];

  for (const range of ranges) {
    if (Math.abs(diffInSeconds) < range.limit) {
      const value = Math.round(diffInSeconds / range.divisor);
      if (relativeTimeFormatter) {
        return relativeTimeFormatter.format(value, range.unit as Intl.RelativeTimeFormatUnit);
      }
      const unit = range.unit.replace(/s$/, '');
      return `${Math.abs(value)} ${unit}${Math.abs(value) === 1 ? '' : 's'} ${value <= 0 ? 'ago' : 'from now'}`;
    }
  }

  return '-';
}



