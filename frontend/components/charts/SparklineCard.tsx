"use client";

import { Line, LineChart, ResponsiveContainer, Area, AreaChart } from 'recharts';
import { useMemo } from 'react';
import clsx from 'clsx';

interface SparklineCardProps {
  title: string;
  value: string | number;
  unit?: string;
  data: { x: number; y: number }[];
  color?: string;
  trend?: 'up' | 'down' | 'neutral';
  status?: 'up' | 'down' | 'warning';
  onClick?: () => void;
  nodeIp?: string;
  metricType?: string;
}

const ELEGANT_COLORS = [
  { primary: '#6366f1', secondary: '#8b5cf6', light: '#e0e7ff' },
  { primary: '#8b5cf6', secondary: '#a78bfa', light: '#ede9fe' },
  { primary: '#10b981', secondary: '#34d399', light: '#d1fae5' },
  { primary: '#3b82f6', secondary: '#60a5fa', light: '#dbeafe' },
  { primary: '#f59e0b', secondary: '#fbbf24', light: '#fef3c7' },
  { primary: '#ef4444', secondary: '#f87171', light: '#fee2e2' },
  { primary: '#14b8a6', secondary: '#5eead4', light: '#ccfbf1' },
  { primary: '#ec4899', secondary: '#f472b6', light: '#fce7f3' },
];

export function SparklineCard({
  title,
  value,
  unit = '',
  data,
  color = '#10b981',
  trend = 'neutral',
  status,
  onClick,
  nodeIp,
  metricType,
}: SparklineCardProps) {
  const chartData = useMemo(() => {
    if (data.length === 0) return [{ value: 0, timestamp: Date.now() }];
    return data.map((d, idx) => ({ value: d.y, timestamp: d.x || idx }));
  }, [data]);

  const colorIndex = useMemo(() => {
    let hash = 0;
    for (let i = 0; i < title.length; i++) {
      hash = title.charCodeAt(i) + ((hash << 5) - hash);
    }
    return Math.abs(hash) % ELEGANT_COLORS.length;
  }, [title]);

  const colorScheme = ELEGANT_COLORS[colorIndex];
  const gradientId = `sparkline-grad-${title.replace(/\s+/g, '-').toLowerCase()}`;
  const areaGradientId = `sparkline-area-${title.replace(/\s+/g, '-').toLowerCase()}`;

  const statusConfig = useMemo(() => {
    if (status === 'up') {
      return {
        bg: 'bg-emerald-50/80 dark:bg-emerald-950/30',
        text: 'text-emerald-700 dark:text-emerald-400',
        border: 'border-emerald-200 dark:border-emerald-800',
        label: 'UP',
      };
    } else if (status === 'down') {
      return {
        bg: 'bg-rose-50/80 dark:bg-rose-950/30',
        text: 'text-rose-700 dark:text-rose-400',
        border: 'border-rose-200 dark:border-rose-800',
        label: 'DOWN',
      };
    } else {
      return {
        bg: 'bg-amber-50/80 dark:bg-amber-950/30',
        text: 'text-amber-700 dark:text-amber-400',
        border: 'border-amber-200 dark:border-amber-800',
        label: 'WARNING',
      };
    }
  }, [status]);

  const displayValue = typeof value === 'number' ? value.toFixed(2) : value;
  const hasData = data.length > 0;

  return (
    <div className="group relative overflow-hidden rounded-xl border border-gray-200/80 bg-white/95 p-4 shadow-sm backdrop-blur-sm transition-all duration-300 hover:border-gray-300/80 hover:shadow-md dark:border-neutral-700/80 dark:bg-neutral-900/95 dark:hover:border-neutral-600/80">
      {/* Subtle accent line */}
      <div 
        className="absolute left-0 top-0 h-full w-1 opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        style={{ background: `linear-gradient(to bottom, ${colorScheme.primary}, ${colorScheme.secondary})` }}
      />
      
      {/* Subtle background glow */}
      <div 
        className="absolute inset-0 opacity-0 transition-opacity duration-300 group-hover:opacity-5"
        style={{ 
          background: `radial-gradient(circle at center, ${colorScheme.primary}, transparent)`,
        }}
      />

      <div className="relative z-10">
        {/* Title */}
        <div className="mb-3">
          <h3 className="text-xs font-semibold tracking-wide text-gray-600 dark:text-gray-400">
            {title}
          </h3>
        </div>

        {/* Value and Status */}
        <div className="mb-4 flex items-end justify-between">
          <div className="flex items-baseline gap-1.5">
            <span className="text-2xl font-bold tracking-tight text-gray-900 dark:text-white">
              {displayValue}
            </span>
            {unit && (
              <span className="text-sm font-medium text-gray-500 dark:text-neutral-400">
                {unit}
              </span>
            )}
          </div>
          {status && (
            <span
              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${statusConfig.bg} ${statusConfig.text} ${statusConfig.border}`}
            >
              {statusConfig.label}
            </span>
          )}
        </div>

        {/* Sparkline Chart */}
        <div 
          className={clsx("h-12", onClick && "cursor-pointer")}
          onClick={onClick}
        >
          {hasData ? (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData} margin={{ top: 2, right: 2, bottom: 2, left: 2 }}>
                <defs>
                  <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={colorScheme.primary} stopOpacity={0.8} />
                    <stop offset="100%" stopColor={colorScheme.secondary} stopOpacity={0.4} />
                  </linearGradient>
                  <linearGradient id={areaGradientId} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor={colorScheme.primary} stopOpacity={0.15} />
                    <stop offset="100%" stopColor={colorScheme.secondary} stopOpacity={0.03} />
                  </linearGradient>
                </defs>
                <Area
                  type="monotone"
                  dataKey="value"
                  stroke={`url(#${gradientId})`}
                  strokeWidth={2}
                  fill={`url(#${areaGradientId})`}
                  dot={false}
                  isAnimationActive={true}
                  animationDuration={1000}
                  animationEasing="ease-out"
                />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <div className="flex h-full items-center">
              <div className="h-0.5 w-full rounded-full bg-gray-100 dark:bg-neutral-800">
                <div 
                  className="h-full rounded-full transition-all duration-1000"
                  style={{
                    width: '50%',
                    background: `linear-gradient(to right, ${colorScheme.primary}, ${colorScheme.secondary})`,
                    opacity: 0.4
                  }}
                />
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}


