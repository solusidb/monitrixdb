"use client";

import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid, Legend } from 'recharts';
import { useMemo } from 'react';

interface SeriesData {
  name: string;
  data: { x: number; y: number }[];
  color?: string;
  strokeWidth?: number;
}

interface StackedAreaChartProps {
  title: string;
  series: SeriesData[];
  valueFormatter?: (value: number) => string | number;
  labelFormatter?: (value: number) => string;
  height?: number;
  showLegend?: boolean;
  showGrid?: boolean;
  yAxisLabel?: string;
  yAxisDomain?: [number, number];
}

const DEFAULT_COLORS = [
  '#10b981', // emerald (user)
  '#3b82f6', // blue (system)
  '#e5e7eb', // gray (idle)
  '#ef4444', // red (iowait)
  '#f59e0b', // amber (steal)
  '#8b5cf6', // purple (softirq)
  '#ec4899', // pink (irq)
  '#6366f1', // indigo (nice)
];

export function StackedAreaChart({
  title,
  series,
  valueFormatter,
  labelFormatter,
  height = 300,
  showLegend = true,
  showGrid = true,
  yAxisLabel,
  yAxisDomain = [0, 100],
}: StackedAreaChartProps) {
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

  const formatValue = (value: number): string => {
    if (valueFormatter) {
      const result = valueFormatter(value);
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
        {yAxisLabel && (
          <span className="text-xs text-gray-500 dark:text-neutral-400">{yAxisLabel}</span>
        )}
      </div>
      <div style={{ height: `${height}px` }}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={chartData} margin={{ top: 10, right: 16, bottom: 20, left: 0 }}>
            {showGrid && <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" className="dark:stroke-neutral-700" />}
            <XAxis
              dataKey="timestamp"
              tickFormatter={formatLabel}
              stroke="#6b7280"
              className="dark:stroke-neutral-400"
              fontSize={12}
            />
            <YAxis
              domain={yAxisDomain}
              tickFormatter={formatValue}
              stroke="#6b7280"
              className="dark:stroke-neutral-400"
              fontSize={12}
            />
            <Tooltip
              labelFormatter={formatLabel}
              formatter={(value: number) => [formatValue(value), '']}
              contentStyle={{
                backgroundColor: 'white',
                border: '1px solid #e5e7eb',
                borderRadius: '8px',
                padding: '8px 12px',
              }}
              labelStyle={{ color: '#374151', fontWeight: 600 }}
            />
            {showLegend && <Legend />}
            {series.map((s, index) => (
              <Area
                key={s.name}
                type="monotone"
                dataKey={s.name}
                stackId="1"
                stroke={s.color || DEFAULT_COLORS[index % DEFAULT_COLORS.length]}
                fill={s.color || DEFAULT_COLORS[index % DEFAULT_COLORS.length]}
                fillOpacity={0.6}
                strokeWidth={s.strokeWidth || 1}
                dot={false}
              />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}













