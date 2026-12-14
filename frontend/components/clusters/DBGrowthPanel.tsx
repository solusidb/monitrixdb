"use client";

import React, { useState, useCallback, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { BarChart3, ArrowLeft, ArrowRight, ZoomIn, ZoomOut, RefreshCw, Calendar, Loader2, AlertCircle, Database, Table2, Rows3, HardDrive } from 'lucide-react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';
import { toast } from 'react-toastify';

interface DBGrowthPanelProps {
  clusterId: string;
}

interface DatabaseStats {
  database_name: string;
  size_bytes: number;
  table_count: number;
  total_rows: number;
  index_size_bytes: number;
  total_scans?: number;
  total_modifications?: number;
}

interface DBStatsResponse {
  cluster_id: string;
  databases: DatabaseStats[];
  summary: {
    total_databases: number;
    total_tables: number;
    total_rows: number;
    total_size_bytes: number;
    total_index_size_bytes: number;
  };
  error?: string;
}

const DB_GROWTH_RANGE_OPTIONS: Array<{ key: string; label: string }> = [
  { key: '5m', label: 'last 5 minutes' },
  { key: '30m', label: 'last 30 minutes' },
  { key: '1h', label: 'last 1 hour' },
  { key: '6h', label: 'last 6 hours' },
  { key: '24h', label: 'last 24 hours' },
  { key: '7d', label: 'last 7 days' },
  { key: '31d', label: 'last 31 days' },
];

const DEFAULT_DB_GROWTH_RANGE = '31d';

export function DBGrowthPanel({ clusterId }: DBGrowthPanelProps) {
  const [dbGrowthRange, setDbGrowthRange] = useState<string>(DEFAULT_DB_GROWTH_RANGE);
  const [viewType, setViewType] = useState<'tables' | 'databases'>('tables');
  const queryClient = useQueryClient();

  // Fetch DB Stats (table count, row count, index size) - NEW
  const {
    data: dbStatsData,
    isLoading: isLoadingDbStats,
    isFetching: isFetchingDbStats,
    error: dbStatsError,
    refetch: refetchDbStats,
  } = useQuery<DBStatsResponse>({
    queryKey: ['db-stats', clusterId],
    queryFn: async () => {
      if (!clusterId) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${clusterId}/metrics/db-stats`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch DB stats');
      }
      return response.json();
    },
    refetchInterval: 60000,
    retry: false,
  });

  const {
    data: dbGrowthData,
    isLoading: isLoadingDbGrowth,
    isFetching: isFetchingDbGrowth,
    error: dbGrowthError,
    refetch: refetchDbGrowth,
  } = useQuery({
    queryKey: ['db-growth-metrics', clusterId, dbGrowthRange],
    queryFn: async () => {
      if (!clusterId) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${clusterId}/metrics/db-growth?range=${encodeURIComponent(dbGrowthRange)}`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch DB growth metrics');
      }
      const data = await response.json();
      // Check if there's an error in the response
      if (data.error) {
        throw new Error(data.error);
      }
      return data;
    },
    refetchInterval: 60000,
    retry: false,
  });

  const dbGrowthRangeIndex = useMemo(
    () => DB_GROWTH_RANGE_OPTIONS.findIndex((option) => option.key === dbGrowthRange),
    [dbGrowthRange],
  );

  const changeDbGrowthRangeByOffset = useCallback((offset: number) => {
    setDbGrowthRange((prev) => {
      const currentIndex = DB_GROWTH_RANGE_OPTIONS.findIndex((option) => option.key === prev);
      if (currentIndex === -1) {
        return DEFAULT_DB_GROWTH_RANGE;
      }
      const nextIndex = Math.min(
        DB_GROWTH_RANGE_OPTIONS.length - 1,
        Math.max(0, currentIndex + offset),
      );
      return DB_GROWTH_RANGE_OPTIONS[nextIndex]?.key ?? prev;
    });
  }, []);

  const canStepBackward = dbGrowthRangeIndex > 0;
  const canStepForward = dbGrowthRangeIndex !== -1 && dbGrowthRangeIndex < DB_GROWTH_RANGE_OPTIONS.length - 1;
  const canZoomIn = canStepBackward;
  const canZoomOut = canStepForward;
  const currentRangeLabel = DB_GROWTH_RANGE_OPTIONS.find((opt) => opt.key === dbGrowthRange)?.label || 'last 31 days';

  // Process data for chart - use dbStatsData for accurate sizes
  const chartData = useMemo(() => {
    // Prefer dbStatsData if available (more accurate)
    if (dbStatsData?.databases && dbStatsData.databases.length > 0) {
      return dbStatsData.databases
        .slice(0, 10)
        .map((db) => ({
          name: db.database_name,
          'Data size': (db.size_bytes - (db.index_size_bytes || 0)) / (1024 * 1024), // Data size in MB
          'Index size': (db.index_size_bytes || 0) / (1024 * 1024), // Index size in MB
        }));
    }

    // Fallback to Prometheus data
    if (!dbGrowthData?.series || !Array.isArray(dbGrowthData.series)) return [];

    // Filter for database-level data (no relname)
    const dbSeries = dbGrowthData.series
      .filter((series: any) => series?.labels?.datname && !series?.labels?.relname)
      .map((series: any) => {
        const label = series.labels?.datname || 'database';
        const datapoints = Array.isArray(series.datapoints)
          ? series.datapoints
              .filter((point: any) => typeof point?.timestamp === 'number' && typeof point?.value === 'number')
              .map((point: any) => ({
                timestamp: point.timestamp * 1000,
                value: point.value / (1024 * 1024), // Convert to MB
              }))
          : [];

        const latest = datapoints.length > 0 ? datapoints[datapoints.length - 1].value : 0;

        return {
          label,
          datapoints,
          latest,
        };
      })
      .filter((series: any) => series?.datapoints && Array.isArray(series.datapoints) && series.datapoints.length > 0)
      .sort((a: any, b: any) => b.latest - a.latest);

    // Get latest data point for each database
    const latestData = dbSeries
      .filter((series: any) => series?.datapoints && Array.isArray(series.datapoints) && series.datapoints.length > 0)
      .map((series: any) => {
        const latestPoint = series.datapoints[series.datapoints.length - 1];
        return {
          name: series.label,
          'Data size': latestPoint?.value || 0,
          'Index size': 0,
        };
      });

    return latestData.slice(0, 10); // Top 10
  }, [dbGrowthData, dbStatsData]);

  // Process data for table - use dbStatsData for accurate counts
  const tableData = useMemo(() => {
    // Prefer dbStatsData if available (has accurate table count, row count, index size)
    if (dbStatsData?.databases && dbStatsData.databases.length > 0) {
      return dbStatsData.databases.map((db) => ({
        name: db.database_name,
        tableCount: db.table_count || 0,
        rows: db.total_rows || 0,
        dataSize: (db.size_bytes - (db.index_size_bytes || 0)) / (1024 * 1024), // Data size in MB
        indexSize: (db.index_size_bytes || 0) / (1024 * 1024), // Index size in MB
        databaseSize: db.size_bytes / (1024 * 1024), // Total size in MB
      }));
    }

    // Fallback to Prometheus data
    if (!dbGrowthData?.series || !Array.isArray(dbGrowthData.series)) return [];

    const dbSeries = dbGrowthData.series
      .filter((series: any) => series?.labels?.datname && !series?.labels?.relname)
      .map((series: any) => {
        const label = series.labels?.datname || 'database';
        const datapoints = Array.isArray(series.datapoints)
          ? series.datapoints
              .filter((point: any) => typeof point?.timestamp === 'number' && typeof point?.value === 'number')
              .map((point: any) => ({
                timestamp: point.timestamp * 1000,
                value: point.value / (1024 * 1024), // Convert to MB
              }))
          : [];

        const latest = datapoints.length > 0 ? datapoints[datapoints.length - 1].value : 0;

        return {
          name: label,
          tableCount: 0, // Not available from Prometheus
          rows: 0, // Not available from Prometheus
          dataSize: latest,
          indexSize: 0, // Not available from Prometheus
          databaseSize: latest,
        };
      })
      .filter((series: any) => series?.datapoints && Array.isArray(series.datapoints) && series.datapoints.length > 0)
      .sort((a: any, b: any) => b.databaseSize - a.databaseSize);

    return dbSeries;
  }, [dbGrowthData, dbStatsData]);

  const formatBytes = (bytes: number) => {
    if (bytes === 0) return '0 B';
    if (bytes < 1024) return `${bytes.toFixed(2)} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(2)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  };

  // Check if error is MySQL host blocked error
  const isHostBlockedError = useMemo(() => {
    if (!dbGrowthError) return false;
    const errorMessage = dbGrowthError instanceof Error ? dbGrowthError.message : String(dbGrowthError);
    return errorMessage.includes('blocked because of many connection errors') || 
           errorMessage.includes('1129') ||
           errorMessage.includes('flush-hosts');
  }, [dbGrowthError]);

  // Check if error is password missing error
  const isPasswordMissingError = useMemo(() => {
    if (!dbGrowthError) return false;
    const errorMessage = dbGrowthError instanceof Error ? dbGrowthError.message : String(dbGrowthError);
    return errorMessage.includes('Monitoring and management user passwords not found') ||
           errorMessage.includes('passwords not found') ||
           errorMessage.includes('Cannot establish connection');
  }, [dbGrowthError]);

  // Flush hosts mutation
  const flushHostsMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/mysql/flush-hosts`, {
        method: 'POST',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to flush MySQL hosts');
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Successfully flushed MySQL hosts. Retrying connection...');
      // Refetch after a short delay to allow MySQL to process the flush
      setTimeout(() => {
        refetchDbGrowth();
      }, 1000);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to flush MySQL hosts');
    },
  });

  // Fix passwords mutation
  const fixPasswordsMutation = useMutation({
    mutationFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/mysql/fix-passwords`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fix passwords');
      }
      return response.json();
    },
    onSuccess: (data) => {
      toast.success(data.message || 'Passwords fixed successfully! Retrying...');
      queryClient.invalidateQueries({ queryKey: ['db-growth-metrics', clusterId] });
      setTimeout(() => {
        refetchDbGrowth();
      }, 1000);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to fix passwords');
    },
  });

  // Combined refetch
  const handleRefresh = useCallback(() => {
    refetchDbGrowth();
    refetchDbStats();
  }, [refetchDbGrowth, refetchDbStats]);

  // Combined loading state
  const isLoading = isLoadingDbGrowth || isLoadingDbStats;
  const isFetching = isFetchingDbGrowth || isFetchingDbStats;

  return (
    <div className="space-y-6">
      {/* Summary Cards - NEW */}
      {dbStatsData?.summary && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 p-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-purple-100 dark:bg-purple-900/30 rounded-lg">
                <Database className="h-5 w-5 text-purple-600 dark:text-purple-400" />
              </div>
              <div>
                <p className="text-sm text-gray-500 dark:text-neutral-400">Databases</p>
                <p className="text-xl font-semibold text-gray-900 dark:text-white">
                  {dbStatsData.summary.total_databases}
                </p>
              </div>
            </div>
          </div>
          <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 p-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-blue-100 dark:bg-blue-900/30 rounded-lg">
                <Table2 className="h-5 w-5 text-blue-600 dark:text-blue-400" />
              </div>
              <div>
                <p className="text-sm text-gray-500 dark:text-neutral-400">Tables</p>
                <p className="text-xl font-semibold text-gray-900 dark:text-white">
                  {dbStatsData.summary.total_tables.toLocaleString()}
                </p>
              </div>
            </div>
          </div>
          <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 p-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-green-100 dark:bg-green-900/30 rounded-lg">
                <Rows3 className="h-5 w-5 text-green-600 dark:text-green-400" />
              </div>
              <div>
                <p className="text-sm text-gray-500 dark:text-neutral-400">Total Rows</p>
                <p className="text-xl font-semibold text-gray-900 dark:text-white">
                  {dbStatsData.summary.total_rows.toLocaleString()}
                </p>
              </div>
            </div>
          </div>
          <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 p-4">
            <div className="flex items-center gap-3">
              <div className="p-2 bg-orange-100 dark:bg-orange-900/30 rounded-lg">
                <HardDrive className="h-5 w-5 text-orange-600 dark:text-orange-400" />
              </div>
              <div>
                <p className="text-sm text-gray-500 dark:text-neutral-400">Total Size</p>
                <p className="text-xl font-semibold text-gray-900 dark:text-white">
                  {formatBytes(dbStatsData.summary.total_size_bytes)}
                </p>
                <p className="text-xs text-gray-400 dark:text-neutral-500">
                  Index: {formatBytes(dbStatsData.summary.total_index_size_bytes)}
                </p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Chart Section */}
      <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 p-6">
        {/* Header with view type toggle and controls */}
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2">
            <button
              onClick={() => setViewType('tables')}
              className={`px-4 py-2 rounded-lg font-medium text-sm ${
                viewType === 'tables'
                  ? 'bg-purple-100 text-purple-700 dark:bg-purple-900 dark:text-purple-300'
                  : 'bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-neutral-300'
              }`}
            >
              Top largest databases
            </button>
          </div>

          {/* Time controls */}
          <div className="flex items-center gap-2">
            <button
              onClick={() => changeDbGrowthRangeByOffset(-1)}
              disabled={!canStepBackward}
              className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>
            <button className="flex items-center gap-2 px-3 py-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800">
              <Calendar className="h-4 w-4" />
              <span className="text-sm">{currentRangeLabel}</span>
            </button>
            <button
              onClick={() => changeDbGrowthRangeByOffset(1)}
              disabled={!canStepForward}
              className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <ArrowRight className="h-4 w-4" />
            </button>
            <button
              onClick={() => changeDbGrowthRangeByOffset(-1)}
              disabled={!canZoomIn}
              className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50 disabled:cursor-not-allowed"
              title="Zoom in"
            >
              <ZoomIn className="h-4 w-4" />
            </button>
            <button
              onClick={() => changeDbGrowthRangeByOffset(1)}
              disabled={!canZoomOut}
              className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50 disabled:cursor-not-allowed"
              title="Zoom out"
            >
              <ZoomOut className="h-4 w-4" />
            </button>
            <button
              onClick={handleRefresh}
              disabled={isFetching}
              className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800 disabled:opacity-50"
              title="Refresh data"
            >
              <RefreshCw className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} />
            </button>
            <button className="px-3 py-2 text-sm bg-purple-600 text-white rounded hover:bg-purple-700">
              Update data in controller
            </button>
          </div>
        </div>

        {/* Legend */}
        <div className="flex items-center gap-4 mb-4 text-sm">
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 bg-pink-500 rounded"></div>
            <span>Index size</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 bg-purple-600 rounded"></div>
            <span>Data size</span>
          </div>
        </div>

        {/* Chart */}
        {isLoading ? (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="h-8 w-8 animate-spin text-purple-600" />
          </div>
        ) : dbGrowthError ? (
          <div className="flex flex-col items-center justify-center h-64 text-red-500 dark:text-red-400 p-4">
            <AlertCircle className="h-8 w-8 mb-2" />
            <p className="text-sm font-medium mb-2">Failed to load database growth metrics</p>
            <p className="text-xs text-center text-gray-600 dark:text-neutral-400 mb-4 max-w-md">
              {dbGrowthError instanceof Error ? dbGrowthError.message : 'Unknown error'}
            </p>
            <div className="flex gap-2">
            {isHostBlockedError && (
              <button
                onClick={() => flushHostsMutation.mutate()}
                disabled={flushHostsMutation.isPending}
                className="px-4 py-2 text-sm bg-orange-600 text-white rounded hover:bg-orange-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
              >
                {flushHostsMutation.isPending ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Flushing...
                  </>
                ) : (
                  'Flush Hosts & Retry'
                )}
              </button>
            )}
            {isPasswordMissingError && (
              <button
                onClick={() => fixPasswordsMutation.mutate()}
                disabled={fixPasswordsMutation.isPending}
                className="px-4 py-2 text-sm bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
              >
                {fixPasswordsMutation.isPending ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Fixing passwords...
                  </>
                ) : (
                  <>
                    <AlertCircle className="h-4 w-4" />
                    Fix Passwords & Retry
                  </>
                )}
              </button>
            )}
              {isPasswordMissingError && (
                <button
                  onClick={() => fixPasswordsMutation.mutate()}
                  disabled={fixPasswordsMutation.isPending}
                  className="px-4 py-2 text-sm bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {fixPasswordsMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Fixing passwords...
                    </>
                  ) : (
                    <>
                      <AlertCircle className="h-4 w-4" />
                      Fix Passwords & Retry
                    </>
                  )}
                </button>
              )}
              <button
                onClick={handleRefresh}
                className="px-4 py-2 text-sm bg-purple-600 text-white rounded hover:bg-purple-700"
              >
                Retry
              </button>
            </div>
          </div>
        ) : chartData.length > 0 ? (
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="name" />
              <YAxis />
              <Tooltip formatter={(value: number) => formatBytes(value)} />
              <Legend />
              <Bar dataKey="Data size" fill="#9333ea" />
              <Bar dataKey="Index size" fill="#ec4899" />
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400 p-4">
            <p className="text-sm font-medium mb-2">No data available</p>
            <p className="text-xs text-center">
              {dbGrowthData?.error ? dbGrowthData.error : 'No database growth data found for the selected time range.'}
            </p>
            <button
              onClick={handleRefresh}
              className="mt-4 px-4 py-2 text-sm bg-purple-600 text-white rounded hover:bg-purple-700"
            >
              Refresh
            </button>
          </div>
        )}
      </div>

      {/* Table Section */}
      <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
            Top largest databases - {new Date().toLocaleDateString('en-US', { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })}
          </h3>
          <button className="p-1 rounded hover:bg-gray-100 dark:hover:bg-neutral-800">
            <BarChart3 className="h-5 w-5 text-gray-500 dark:text-neutral-400" />
          </button>
        </div>

        {isLoading ? (
          <div className="flex items-center justify-center h-32">
            <Loader2 className="h-6 w-6 animate-spin text-purple-600" />
          </div>
        ) : dbGrowthError ? (
          <div className="flex flex-col items-center justify-center h-32 text-red-500 dark:text-red-400 p-4">
            <p className="text-sm font-medium mb-2">Failed to load database growth metrics</p>
            <p className="text-xs text-center text-gray-600 dark:text-neutral-400">
              {dbGrowthError instanceof Error ? dbGrowthError.message : 'Unknown error'}
            </p>
            {isHostBlockedError && (
              <button
                onClick={() => flushHostsMutation.mutate()}
                disabled={flushHostsMutation.isPending}
                className="mt-2 px-3 py-1.5 text-xs bg-orange-600 text-white rounded hover:bg-orange-700 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {flushHostsMutation.isPending ? 'Flushing...' : 'Flush Hosts'}
              </button>
            )}
          </div>
        ) : tableData.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 dark:border-neutral-700">
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">name</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Table count</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Rows</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Data size</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Index size</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Database size</th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Actions</th>
                </tr>
              </thead>
              <tbody>
                {tableData.map((db: any, index: number) => (
                  <tr key={index} className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800">
                    <td className="py-3 px-4 text-sm text-gray-900 dark:text-white">{db.name}</td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{db.tableCount}</td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{db.rows}</td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{formatBytes(db.dataSize * 1024 * 1024)}</td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{formatBytes(db.indexSize * 1024 * 1024)}</td>
                    <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{formatBytes(db.databaseSize * 1024 * 1024)}</td>
                    <td className="py-3 px-4">
                      <button className="p-1 rounded hover:bg-gray-200 dark:hover:bg-neutral-700">
                        <span className="text-gray-500 dark:text-neutral-400">⋯</span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex items-center justify-center h-32 text-gray-500 dark:text-neutral-400">
            No records
          </div>
        )}
      </div>
    </div>
  );
}








