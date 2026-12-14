"use client";

import { Area, AreaChart, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid, Legend } from 'recharts';
import { useMemo, useState } from 'react';
import { ChartContextMenu, useChartContextMenu } from './ChartContextMenu';
import { MetricAIAnalysisModal } from './MetricAIAnalysisModal';

interface SeriesData {
  name: string;
  data: { x: number; y: number }[];
  color?: string;
  strokeWidth?: number;
}

interface AdvancedTimeseriesChartProps {
  title: string;
  series: SeriesData[];
  type?: 'line' | 'area';
  valueFormatter?: (value: number) => string | number;
  labelFormatter?: (value: number) => string;
  height?: number;
  showLegend?: boolean;
  showGrid?: boolean;
  yAxisLabel?: string;
  // New props for AI analysis
  clusterId?: string;
  metricType?: string;
  nodeIp?: string;
  engine?: string;
  unit?: string;
  enableContextMenu?: boolean;
  onOpenDetail?: () => void;
}

const DEFAULT_COLORS = [
  '#6366f1', // indigo
  '#8b5cf6', // purple
  '#ec4899', // pink
  '#f59e0b', // amber
  '#10b981', // emerald
  '#3b82f6', // blue
  '#ef4444', // red
  '#14b8a6', // teal
];

export function AdvancedTimeseriesChart({
  title,
  series,
  type = 'line',
  valueFormatter,
  labelFormatter,
  height = 300,
  showLegend = true,
  showGrid = true,
  yAxisLabel,
  clusterId,
  metricType,
  nodeIp,
  engine,
  unit,
  enableContextMenu = true,
  onOpenDetail,
}: AdvancedTimeseriesChartProps) {
  const { contextMenu, handleContextMenu, closeContextMenu } = useChartContextMenu();
  const [showAIAnalysis, setShowAIAnalysis] = useState(false);

  // Combine all series data for AI analysis
  const combinedData = useMemo(() => {
    if (series.length === 0) return [];
    // Use the first series for AI analysis
    return series[0]?.data || [];
  }, [series]);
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

  const handleExportData = () => {
    if (series.length === 0) return;
    const csvContent = "data:text/csv;charset=utf-8," 
      + "timestamp," + series.map(s => s.name).join(",") + "\n"
      + chartData.map(row => {
        const values = [new Date(row.timestamp).toISOString()];
        series.forEach(s => values.push(row[s.name] ?? ''));
        return values.join(",");
      }).join("\n");
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `${title.replace(/\s+/g, '_')}_data.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const handleCopyData = async () => {
    if (series.length === 0) return;
    const text = chartData.map(row => {
      const values = [new Date(row.timestamp).toISOString()];
      series.forEach(s => values.push(`${s.name}: ${row[s.name] ?? 'N/A'}`));
      return values.join(" | ");
    }).join("\n");
    await navigator.clipboard.writeText(text);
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
    <>
    <div 
      className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900"
      onContextMenu={enableContextMenu ? handleContextMenu : undefined}
    >
      <div className="mb-4 flex items-center justify-between">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">{title}</h3>
        {yAxisLabel && (
          <span className="text-xs text-gray-500 dark:text-neutral-400">{yAxisLabel}</span>
        )}
      </div>
      <div style={{ height: `${height}px` }}>
        <ResponsiveContainer width="100%" height="100%">
          {type === 'area' ? (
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
                  stroke={s.color || DEFAULT_COLORS[index % DEFAULT_COLORS.length]}
                  fill={s.color || DEFAULT_COLORS[index % DEFAULT_COLORS.length]}
                  fillOpacity={0.2}
                  strokeWidth={s.strokeWidth || 2}
                  dot={false}
                />
              ))}
            </AreaChart>
          ) : (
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
                <Line
                  key={s.name}
                  type="monotone"
                  dataKey={s.name}
                  stroke={s.color || DEFAULT_COLORS[index % DEFAULT_COLORS.length]}
                  strokeWidth={s.strokeWidth || 2}
                  dot={false}
                  activeDot={{ r: 4 }}
                />
              ))}
            </LineChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>

      {/* Context Menu */}
      {enableContextMenu && (
        <ChartContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          isOpen={contextMenu.isOpen}
          onClose={closeContextMenu}
          metricTitle={title}
          onAnalyze={clusterId ? () => setShowAIAnalysis(true) : undefined}
          onOpenDetail={onOpenDetail}
          onExport={handleExportData}
          onCopyData={handleCopyData}
        />
      )}

      {/* AI Analysis Modal */}
      {clusterId && (
        <MetricAIAnalysisModal
          isOpen={showAIAnalysis}
          onClose={() => setShowAIAnalysis(false)}
          clusterId={clusterId}
          metricTitle={title}
          metricType={metricType || title.toLowerCase().replace(/\s+/g, '_')}
          metricData={combinedData}
          nodeIp={nodeIp}
          engine={engine}
          unit={unit}
        />
      )}
    </>
  );
}









