"use client";
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, Area, AreaChart, CartesianGrid, ReferenceLine } from 'recharts';
import { useMemo, useState } from 'react';
import { TrendingUp, TrendingDown, ArrowDown, ArrowUp } from 'lucide-react';
import { ChartContextMenu, useChartContextMenu } from './ChartContextMenu';
import { MetricAIAnalysisModal } from './MetricAIAnalysisModal';

interface TimeseriesCardProps {
  title: string;
  data: { x: number; y: number }[];
  valueFormatter?: (value: number) => string | number;
  labelFormatter?: (value: number) => string | number;
  color?: { from: string; to: string; bg: string };
  showStats?: boolean;
  showAxis?: boolean;
  showLegend?: boolean;
  // New props for AI analysis
  clusterId?: string;
  metricType?: string;
  nodeIp?: string;
  engine?: string;
  unit?: string;
  enableContextMenu?: boolean;
  onOpenDetail?: () => void;
}

const GRADIENT_COLORS = [
  { from: '#6366f1', to: '#8b5cf6', bg: 'from-indigo-500/10 to-purple-500/10' }, // Indigo to Purple
  { from: '#8b5cf6', to: '#ec4899', bg: 'from-purple-500/10 to-pink-500/10' }, // Purple to Pink
  { from: '#3b82f6', to: '#06b6d4', bg: 'from-blue-500/10 to-cyan-500/10' }, // Blue to Cyan
  { from: '#10b981', to: '#3b82f6', bg: 'from-emerald-500/10 to-blue-500/10' }, // Emerald to Blue
];

export function TimeseriesCard({ 
  title, 
  data, 
  valueFormatter, 
  labelFormatter,
  color,
  showStats = true,
  showAxis = true,
  showLegend = false,
  clusterId,
  metricType,
  nodeIp,
  engine,
  unit,
  enableContextMenu = true,
  onOpenDetail,
}: TimeseriesCardProps) {
  const { contextMenu, handleContextMenu, closeContextMenu } = useChartContextMenu();
  const [showAIAnalysis, setShowAIAnalysis] = useState(false);
  const chartData = useMemo(() => {
    return data.map(d => ({ timestamp: d.x, value: d.y }));
  }, [data]);

  const stats = useMemo(() => {
    if (data.length === 0) return null;
    const values = data.map(d => d.y);
    const current = values[values.length - 1];
    const previous = values.length > 1 ? values[values.length - 2] : current;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const trend = current > previous ? 'up' : current < previous ? 'down' : 'neutral';
    const changePercent = previous !== 0 ? ((current - previous) / previous) * 100 : 0;
    
    return { current, min, max, trend, changePercent };
  }, [data]);

  const colorIndex = useMemo(() => {
    // Generate consistent color index based on title hash
    let hash = 0;
    for (let i = 0; i < title.length; i++) {
      hash = title.charCodeAt(i) + ((hash << 5) - hash);
    }
    return Math.abs(hash) % GRADIENT_COLORS.length;
  }, [title]);

  const gradientColors = color || GRADIENT_COLORS[colorIndex];
  const gradientId = `gradient-${title.replace(/\s+/g, '-').toLowerCase()}`;
  const areaGradientId = `areaGradient-${title.replace(/\s+/g, '-').toLowerCase()}`;

  const formatLabel = (value: number): string => {
    if (labelFormatter) {
      const result = labelFormatter(value);
      return typeof result === 'string' ? result : String(result);
    }
    return new Date(value).toLocaleString();
  };

  const formatValue = (value: number): string => {
    if (valueFormatter) {
      const result = valueFormatter(value);
      return typeof result === 'string' ? result : String(result);
    }
    return value.toFixed(2);
  };

  if (data.length === 0) {
    return (
      <div className="group relative overflow-hidden rounded-2xl border border-gray-200/50 bg-white/80 p-6 shadow-lg backdrop-blur-sm transition-all duration-300 hover:shadow-2xl dark:border-neutral-700/50 dark:bg-neutral-900/80">
        <div className="mb-2 text-sm font-medium text-gray-500 dark:text-neutral-400">{title}</div>
        <div className="flex h-56 items-center justify-center">
          <p className="text-sm text-gray-400 dark:text-neutral-500">No data available</p>
        </div>
      </div>
    );
  }

  const handleExportData = () => {
    const csvContent = "data:text/csv;charset=utf-8," 
      + "timestamp,value\n"
      + data.map(d => `${new Date(d.x).toISOString()},${d.y}`).join("\n");
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `${title.replace(/\s+/g, '_')}_data.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const handleCopyData = async () => {
    const text = data.map(d => `${new Date(d.x).toISOString()}: ${d.y}`).join("\n");
    await navigator.clipboard.writeText(text);
  };

  return (
    <>
      <div 
        className="group relative overflow-hidden rounded-2xl border border-gray-200/50 bg-gradient-to-br from-white/90 to-white/70 p-6 shadow-xl backdrop-blur-sm transition-all duration-500 hover:scale-[1.02] hover:shadow-2xl dark:border-neutral-700/50 dark:from-neutral-900/90 dark:to-neutral-800/70"
        onContextMenu={enableContextMenu ? handleContextMenu : undefined}
      >
        {/* Animated background gradient */}
        <div className={`absolute inset-0 bg-gradient-to-br ${gradientColors.bg} opacity-0 transition-opacity duration-500 group-hover:opacity-100`} />
        
        {/* Glow effect */}
        <div className="absolute -inset-1 bg-gradient-to-r from-indigo-500 via-purple-500 to-pink-500 opacity-0 blur-xl transition-opacity duration-500 group-hover:opacity-20" />
        
        <div className="relative z-10">
        {/* Header Section */}
        <div className="mb-5">
          <div className="mb-3 flex items-start justify-between">
            <div className="flex-1">
              <h3 className="mb-2 text-sm font-semibold leading-tight text-gray-700 dark:text-gray-300">
                {title}
              </h3>
              {showStats && stats && (
                <div className="flex items-baseline gap-2.5">
                  <span className="text-2xl font-bold tracking-tight text-gray-900 dark:text-white">
                    {formatValue(stats.current)}
                  </span>
                  {stats.trend !== 'neutral' && (
                    <div className={`flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold ${
                      stats.trend === 'up' 
                        ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400' 
                        : 'bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-400'
                    }`}>
                      {stats.trend === 'up' ? (
                        <TrendingUp className="h-3 w-3" />
                      ) : (
                        <TrendingDown className="h-3 w-3" />
                      )}
                      <span>{Math.abs(stats.changePercent).toFixed(1)}%</span>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
          
          {/* Legend/Color Indicator */}
          {showLegend && (
            <div className="mb-3 flex items-center gap-2">
              <div 
                className="h-3 w-3 rounded-full shadow-sm"
                style={{
                  background: `linear-gradient(135deg, ${gradientColors.from}, ${gradientColors.to})`
                }}
              />
              <span className="text-xs font-medium text-gray-600 dark:text-gray-400">
                {title}
              </span>
            </div>
          )}
        </div>

        {/* Chart Section */}
        <div className="mb-4 h-56">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart 
              data={chartData} 
              margin={{ 
                top: 8, 
                right: showAxis ? 8 : 4, 
                bottom: showAxis ? 24 : 4, 
                left: showAxis ? 8 : 4 
              }}
            >
              <defs>
                {/* Gradient for line */}
                <linearGradient id={gradientId} x1="0" y1="0" x2="1" y2="0">
                  <stop offset="0%" stopColor={gradientColors.from} stopOpacity={1} />
                  <stop offset="100%" stopColor={gradientColors.to} stopOpacity={1} />
                </linearGradient>
                {/* Gradient for area fill */}
                <linearGradient id={areaGradientId} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={gradientColors.from} stopOpacity={0.4} />
                  <stop offset="100%" stopColor={gradientColors.to} stopOpacity={0.1} />
                </linearGradient>
              </defs>
              
              <CartesianGrid 
                strokeDasharray="3 3" 
                stroke="currentColor" 
                className="opacity-15 dark:opacity-8" 
                vertical={false}
              />
              
              {showAxis && (
                <>
                  <XAxis 
                    dataKey="timestamp" 
                    tick={{ 
                      fontSize: 11, 
                      fill: 'currentColor',
                      className: 'text-gray-500 dark:text-gray-400'
                    }}
                    axisLine={{ 
                      stroke: 'currentColor',
                      className: 'text-gray-300 dark:text-gray-600'
                    }}
                    tickLine={{ 
                      stroke: 'currentColor',
                      className: 'text-gray-300 dark:text-gray-600'
                    }}
                    tickFormatter={(value) => {
                      const date = new Date(value);
                      return date.toLocaleTimeString('en-US', { 
                        hour: '2-digit', 
                        minute: '2-digit',
                        hour12: false 
                      });
                    }}
                    interval="preserveStartEnd"
                  />
                  
                  <YAxis 
                    tick={{ 
                      fontSize: 11, 
                      fill: 'currentColor',
                      className: 'text-gray-500 dark:text-gray-400'
                    }}
                    axisLine={{ 
                      stroke: 'currentColor',
                      className: 'text-gray-300 dark:text-gray-600'
                    }}
                    tickLine={{ 
                      stroke: 'currentColor',
                      className: 'text-gray-300 dark:text-gray-600'
                    }}
                    tickFormatter={formatValue}
                    width={50}
                  />
                </>
              )}
              
              <Tooltip
                content={({ active, payload, label }) => {
                  if (active && payload && payload.length) {
                    return (
                      <div className="rounded-lg border border-gray-200/60 bg-white/98 px-3 py-2 shadow-xl backdrop-blur-sm dark:border-neutral-700/60 dark:bg-neutral-800/98">
                        <p className="mb-1.5 text-xs font-medium text-gray-500 dark:text-gray-400">
                          {formatLabel(label)}
                        </p>
                        <div className="flex items-center gap-2">
                          <div 
                            className="h-2 w-2 rounded-full"
                            style={{ backgroundColor: gradientColors.from }}
                          />
                          <p className="text-sm font-bold text-gray-900 dark:text-white">
                            {formatValue(payload[0].value as number)}
                          </p>
                        </div>
                      </div>
                    );
                  }
                  return null;
                }}
                cursor={{ 
                  stroke: gradientColors.from, 
                  strokeWidth: 1, 
                  strokeDasharray: '5 5',
                  opacity: 0.5 
                }}
              />
              
              {/* Area fill with gradient */}
              <Area
                type="monotone"
                dataKey="value"
                stroke={`url(#${gradientId})`}
                strokeWidth={2.5}
                fill={`url(#${areaGradientId})`}
                dot={false}
                activeDot={{ 
                  r: 5, 
                  fill: gradientColors.from,
                  stroke: 'white',
                  strokeWidth: 2,
                  className: 'drop-shadow-md'
                }}
                animationDuration={1000}
                animationEasing="ease-out"
              />
              
              {/* Reference line for current value */}
              {stats && (
                <ReferenceLine 
                  y={stats.current} 
                  stroke={gradientColors.from}
                  strokeDasharray="4 4"
                  strokeOpacity={0.4}
                  className="hidden group-hover:block"
                  label={{ 
                    value: 'Current', 
                    position: 'right',
                    fill: gradientColors.from,
                    fontSize: 10,
                    offset: 5
                  }}
                />
              )}
            </AreaChart>
          </ResponsiveContainer>
        </div>

        {/* Stats Footer */}
        {showStats && stats && (
          <div className="mt-4 space-y-2 border-t border-gray-200/60 pt-3 dark:border-neutral-700/60">
            <div className="flex items-center justify-between gap-4">
              <div className="flex items-center gap-1.5 text-xs text-gray-500 dark:text-neutral-400">
                <ArrowDown className="h-3 w-3 text-rose-500" />
                <span className="font-medium">Min:</span>
                <span className="ml-1 font-semibold text-gray-700 dark:text-gray-300">
                  {formatValue(stats.min)}
                </span>
              </div>
              <div className="flex items-center gap-1.5 text-xs text-gray-500 dark:text-neutral-400">
                <ArrowUp className="h-3 w-3 text-emerald-500" />
                <span className="font-medium">Max:</span>
                <span className="ml-1 font-semibold text-gray-700 dark:text-gray-300">
                  {formatValue(stats.max)}
                </span>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <span className="text-xs text-gray-500 dark:text-neutral-400">Range:</span>
              <div className="h-2 flex-1 overflow-hidden rounded-full bg-gray-200 dark:bg-neutral-700">
                <div 
                  className="h-full rounded-full bg-gradient-to-r transition-all duration-1000 shadow-sm"
                  style={{
                    width: `${((stats.current - stats.min) / (stats.max - stats.min || 1)) * 100}%`,
                    background: `linear-gradient(to right, ${gradientColors.from}, ${gradientColors.to})`
                  }}
                />
              </div>
            </div>
          </div>
        )}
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
          metricData={data}
          nodeIp={nodeIp}
          engine={engine}
          unit={unit}
        />
      )}
    </>
  );
}





