"use client";

import { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { X, Calendar, Clock, Filter } from 'lucide-react';
import { api } from '@/lib/api';
import { AdvancedTimeseriesChart } from '@/components/charts/AdvancedTimeseriesChart';
import clsx from 'clsx';

interface MetricDetailModalProps {
  isOpen: boolean;
  onClose: () => void;
  title: string;
  nodeIp?: string;
  serviceId?: string;
  metricType?: string;
  initialData?: { x: number; y: number }[];
  color?: string;
  unit?: string;
  onMetricTypeChange?: (metricType: string) => void;
  clusterId?: string;
  engine?: string;
}

const TIME_RANGE_OPTIONS = [
  { value: 5 / 60, label: 'Last 5 minutes', step: '10s' },
  { value: 15 / 60, label: 'Last 15 minutes', step: '30s' },
  { value: 1, label: 'Last 1 hour', step: '1m' },
  { value: 6, label: 'Last 6 hours', step: '5m' },
  { value: 24, label: 'Last 24 hours', step: '15m' },
  { value: 168, label: 'Last 7 days', step: '1h' },
  { value: 720, label: 'Last 30 days', step: '6h' },
];

function parsePrometheusData(data: any): Array<{ name: string; data: { x: number; y: number }[] }> {
  if (!data?.data?.data?.result) {
    return [];
  }

  const result = data.data.data.result;
  if (result.length === 0) {
    return [];
  }

  return result.map((series: any) => {
    const seriesName = series.metric.instance || series.metric.job || 'default';
    const datapoints = series.values.map(([timestamp, value]: [number, string]) => ({
      x: Number(timestamp) * 1000,
      y: parseFloat(value) || 0,
    }));

    return {
      name: seriesName,
      data: datapoints.sort((a, b) => a.x - b.x),
    };
  });
}

export function MetricDetailModal({
  isOpen,
  onClose,
  title,
  nodeIp,
  serviceId,
  metricType: initialMetricType,
  initialData = [],
  color = '#10b981',
  unit = '',
  onMetricTypeChange,
  clusterId,
  engine,
}: MetricDetailModalProps) {
  const [timeRange, setTimeRange] = useState(24); // Default: Last 24 hours
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [useCustomRange, setUseCustomRange] = useState(false);
  const [currentMetricType, setCurrentMetricType] = useState(initialMetricType || 'cpu');
  
  const isServiceMetric = !!serviceId;

  // Calculate step based on time range
  const getStep = (hours: number) => {
    if (hours <= 0.25) return '10s';
    if (hours <= 1) return '1m';
    if (hours <= 6) return '5m';
    if (hours <= 24) return '15m';
    if (hours <= 168) return '1h';
    return '6h';
  };

  // Fetch detailed metrics
  const metricsQuery = useQuery({
    queryKey: ['metric-detail', nodeIp, serviceId, currentMetricType, timeRange, customStart, customEnd, useCustomRange],
    queryFn: async () => {
      const params: any = {
        metric_type: currentMetricType || 'cpu',
      };

      if (useCustomRange && customStart && customEnd) {
        // Calculate hours from custom range
        const start = new Date(customStart).getTime();
        const end = new Date(customEnd).getTime();
        const hours = (end - start) / (1000 * 60 * 60);
        params.hours = hours;
        params.step = getStep(hours);
      } else {
        params.hours = timeRange;
        params.step = getStep(timeRange);
      }

      const endpoint = isServiceMetric 
        ? `/clusters/monitoring/services/${serviceId}/timeseries`
        : `/clusters/monitoring/nodes/${nodeIp}/timeseries`;
      
      const response = await api.get(endpoint, { params });
      return response.data;
    },
    enabled: Boolean(isOpen && !!currentMetricType && (!useCustomRange || (customStart && customEnd)) && (!!nodeIp || !!serviceId)),
  });

  const chartData = useMemo(() => {
    if (metricsQuery.data) {
      const parsed = parsePrometheusData(metricsQuery.data);
      return parsed[0]?.data || [];
    }
    return initialData;
  }, [metricsQuery.data, initialData]);

  const formatValue = (value: number) => {
    if (unit === '%') {
      return `${value.toFixed(2)}%`;
    }
    if (unit.includes('B') || unit.includes('bytes')) {
      if (value === 0) return '0 B';
      const k = 1024;
      const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
      const i = Math.floor(Math.log(value) / Math.log(k));
      return `${(value / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
    }
    if (unit.includes('ops/s') || unit.includes('/s')) {
      if (value >= 1000) {
        return `${(value / 1000).toFixed(2)}K ops/s`;
      }
      return `${value.toFixed(2)} ops/s`;
    }
    if (unit.includes('ms')) {
      return `${value.toFixed(2)} ms`;
    }
    return value.toFixed(2);
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="relative w-full max-w-6xl max-h-[90vh] rounded-2xl border border-gray-200/80 bg-white/98 shadow-2xl backdrop-blur-md dark:border-neutral-700/80 dark:bg-neutral-900/98">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-gray-200/60 px-6 py-4 dark:border-neutral-700/60">
          <div className="flex items-center gap-3">
            <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
              {currentMetricType !== initialMetricType 
                ? `${title} (${currentMetricType})` 
                : title}
            </h2>
            <span className="rounded-full bg-gray-100 px-2.5 py-1 text-xs font-medium text-gray-600 dark:bg-neutral-800 dark:text-neutral-400">
              {nodeIp || serviceId}
            </span>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-2 text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Controls */}
        <div className="border-b border-gray-200/60 bg-gray-50/50 p-4 dark:border-neutral-700/60 dark:bg-neutral-800/30">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {/* Time Range Selector */}
            <div>
              <label className="mb-2 flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-neutral-300">
                <Clock className="h-4 w-4" />
                Time Range
              </label>
              {!useCustomRange ? (
                <select
                  value={timeRange}
                  onChange={(e) => setTimeRange(Number(e.target.value))}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                >
                  {TIME_RANGE_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              ) : (
                <div className="space-y-2">
                  <input
                    type="datetime-local"
                    value={customStart}
                    onChange={(e) => setCustomStart(e.target.value)}
                    className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                  />
                  <input
                    type="datetime-local"
                    value={customEnd}
                    onChange={(e) => setCustomEnd(e.target.value)}
                    className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                  />
                </div>
              )}
              <label className="mt-2 flex items-center gap-2 text-xs text-gray-600 dark:text-neutral-400">
                <input
                  type="checkbox"
                  checked={useCustomRange}
                  onChange={(e) => setUseCustomRange(e.target.checked)}
                  className="rounded border-gray-300"
                />
                <span>Custom time range</span>
              </label>
            </div>

            {/* Metric Type Selector */}
            <div>
              <label className="mb-2 flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-neutral-300">
                <Filter className="h-4 w-4" />
                Metric Type
              </label>
              <select
                value={currentMetricType || (isServiceMetric ? 'connections' : 'cpu')}
                onChange={(e) => {
                  setCurrentMetricType(e.target.value);
                  if (onMetricTypeChange) {
                    onMetricTypeChange(e.target.value);
                  }
                }}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              >
                {isServiceMetric ? (
                  <>
                    <option value="connections">Connections</option>
                    <option value="tps">Transactions/sec</option>
                    <option value="cache_hit_ratio">Cache Hit Ratio</option>
                    <option value="replication_lag">Replication Lag</option>
                    <option value="slow_queries">Slow Queries</option>
                    <option value="tuples_fetched">Tuples Fetched</option>
                    <option value="tuples_returned">Tuples Returned</option>
                    <option value="tuples_inserted">Tuples Inserted</option>
                    <option value="tuples_updated">Tuples Updated</option>
                    <option value="tuples_deleted">Tuples Deleted</option>
                    <option value="commits">Commits</option>
                    <option value="rollbacks">Rollbacks</option>
                    <option value="transaction_duration">Transaction Duration</option>
                    <option value="shared_buffers">Shared Buffers</option>
                  </>
                ) : (
                  <>
                    <option value="cpu">CPU Usage</option>
                    <option value="memory">Memory Usage</option>
                    <option value="disk">Disk Usage</option>
                    <option value="load">Load Average</option>
                    <option value="network_rx">Network RX</option>
                    <option value="network_tx">Network TX</option>
                    <option value="disk_read">Disk Read</option>
                    <option value="disk_write">Disk Write</option>
                    <option value="uptime">Uptime</option>
                    <option value="memory_total">Memory Total</option>
                    <option value="memory_available">Memory Available</option>
                    <option value="disk_total">Disk Total</option>
                    <option value="disk_available">Disk Available</option>
                  </>
                )}
              </select>
            </div>

            {/* Current Value Display */}
            <div>
              <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                Current Value
              </label>
              <div className="rounded-lg border border-gray-200 bg-white px-4 py-3 dark:border-neutral-700 dark:bg-neutral-800">
                <div className="flex items-baseline gap-2">
                  <span className="text-2xl font-bold text-gray-900 dark:text-white">
                    {chartData.length > 0
                      ? formatValue(chartData[chartData.length - 1]?.y || 0)
                      : 'N/A'}
                  </span>
                  {unit && (
                    <span className="text-sm text-gray-500 dark:text-neutral-400">{unit}</span>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Chart */}
        <div className="p-6">
          {metricsQuery.isLoading ? (
            <div className="flex h-96 items-center justify-center">
              <div className="text-center">
                <div className="mb-4 inline-block h-8 w-8 animate-spin rounded-full border-4 border-indigo-500 border-t-transparent" />
                <p className="text-sm text-gray-500 dark:text-neutral-400">Loading metrics...</p>
              </div>
            </div>
          ) : chartData.length > 0 ? (
            <AdvancedTimeseriesChart
              title={currentMetricType !== initialMetricType 
                ? `${title} (${currentMetricType})` 
                : title}
              series={[
                {
                  name: title,
                  data: chartData,
                  color: color,
                },
              ]}
              type="area"
              valueFormatter={formatValue}
              labelFormatter={(timestamp) => new Date(timestamp).toLocaleString()}
              height={400}
              showLegend={false}
              showGrid={true}
              clusterId={clusterId}
              metricType={currentMetricType}
              nodeIp={nodeIp}
              engine={engine}
              unit={unit}
            />
          ) : (
            <div className="flex h-96 items-center justify-center rounded-lg border-2 border-dashed border-gray-200 dark:border-neutral-700">
              <p className="text-sm text-gray-500 dark:text-neutral-400">No data available</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

