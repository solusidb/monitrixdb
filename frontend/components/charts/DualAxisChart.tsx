"use client";

import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid, Legend } from 'recharts';
import { useMemo } from 'react';

interface SeriesData {
  name: string;
  data: { x: number; y: number }[];
  color?: string;
  strokeWidth?: number;
  yAxisId?: 'left' | 'right';
}

interface DualAxisChartProps {
  title: string;
  series: SeriesData[];
  valueFormatter?: (value: number, yAxisId?: 'left' | 'right') => string | number;
  labelFormatter?: (value: number) => string;
  height?: number;
  showLegend?: boolean;
  showGrid?: boolean;
  leftYAxisLabel?: string;
  rightYAxisLabel?: string;
  leftYAxisDomain?: [number, number];
  rightYAxisDomain?: [number, number];
}

export function DualAxisChart({
  title,
  series,
  valueFormatter,
  labelFormatter,
  height = 300,
  showLegend = true,
  showGrid = true,
  leftYAxisLabel,
  rightYAxisLabel,
  leftYAxisDomain,
  rightYAxisDomain,
}: DualAxisChartProps) {
  // Transform series data into format suitable for Recharts
  const chartData = useMemo(() => {
    if (series.length === 0) return [];

    // Get all unique timestamps
    const allTimestamps = new Set<number>();
    series.forEach((s) => {
      s.data.forEach((point) => allTimestamps.add(point.x));
    });

    const sortedTimestamps = Array.from(allTimestamps).sort((a, b) => a - b);

    // Create data points for each timestamp
    return sortedTimestamps.map((timestamp) => {
      const point: any = { timestamp };
      series.forEach((s) => {
        const dataPoint = s.data.find((d) => d.x === timestamp);
        point[s.name] = dataPoint ? dataPoint.y : null;
      });
      return point;
    });
  }, [series]);

  const formatLabel = (value: number) => {
    if (labelFormatter) {
      return labelFormatter(value);
    }
    return new Date(value).toLocaleTimeString();
  };

  const formatValue = (value: number, yAxisId?: 'left' | 'right'): string => {
    if (valueFormatter) {
      const result = valueFormatter(value, yAxisId);
      return typeof result === 'string' ? result : String(result);
    }
    return value.toFixed(2);
  };

  if (chartData.length === 0) {
    return (
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">{title}</div>
        <div className="flex h-64 items-center justify-center rounded-lg border-2 border-dashed border-gray-200 dark:border-neutral-700">
          <p className="text-sm text-gray-500 dark:text-neutral-400">No data available</p>
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">{title}</h3>
        <div className="flex gap-4 text-xs text-gray-500 dark:text-neutral-400">
          {leftYAxisLabel && <span>Left: {leftYAxisLabel}</span>}
          {rightYAxisLabel && <span>Right: {rightYAxisLabel}</span>}
        </div>
      </div>
      <div style={{ height: `${height}px` }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ top: 10, right: 16, bottom: 20, left: 0 }}>
            {showGrid && <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" className="dark:stroke-neutral-700" />}
            <XAxis
              dataKey="timestamp"
              tickFormatter={formatLabel}
              stroke="#6b7280"
              className="dark:stroke-neutral-400"
              fontSize={12}
            />
            <YAxis
              yAxisId="left"
              domain={leftYAxisDomain}
              tickFormatter={(value) => formatValue(value, 'left')}
              stroke="#3b82f6"
              className="dark:stroke-blue-400"
              fontSize={12}
              label={leftYAxisLabel ? { value: leftYAxisLabel, angle: -90, position: 'insideLeft' } : undefined}
            />
            <YAxis
              yAxisId="right"
              orientation="right"
              domain={rightYAxisDomain}
              tickFormatter={(value) => formatValue(value, 'right')}
              stroke="#ef4444"
              className="dark:stroke-red-400"
              fontSize={12}
              label={rightYAxisLabel ? { value: rightYAxisLabel, angle: 90, position: 'insideRight' } : undefined}
            />
            <Tooltip
              labelFormatter={formatLabel}
              formatter={(value: number, name: string) => {
                const seriesItem = series.find((s) => s.name === name);
                return [formatValue(value, seriesItem?.yAxisId), name];
              }}
              contentStyle={{
                backgroundColor: 'white',
                border: '1px solid #e5e7eb',
                borderRadius: '8px',
                padding: '8px 12px',
              }}
              labelStyle={{ color: '#374151', fontWeight: 600 }}
            />
            {showLegend && <Legend />}
            {series.map((s) => (
              <Line
                key={s.name}
                yAxisId={s.yAxisId || 'left'}
                type="monotone"
                dataKey={s.name}
                stroke={s.color || '#3b82f6'}
                strokeWidth={s.strokeWidth || 2}
                dot={s.yAxisId === 'right' ? { r: 3 } : false}
                activeDot={{ r: 4 }}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

