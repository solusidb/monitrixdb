"use client";

import React, { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import ReactMarkdown from 'react-markdown';
import {
  X, Sparkles, RefreshCw, AlertTriangle, Lightbulb,
  TrendingUp, TrendingDown, Activity, Clock,
  ListChecks, BookOpen, ArrowRight, Copy, Check,
  Crosshair, GitBranch, Search,
} from 'lucide-react';
import clsx from 'clsx';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

interface MetricDataPoint {
  x: number;
  y: number;
}

function finiteNumber(value: unknown, fallback = 0): number {
  const n = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(n) ? n : fallback;
}

interface MetricAIAnalysisModalProps {
  isOpen: boolean;
  onClose: () => void;
  clusterId: string;
  metricTitle: string;
  metricType: string;
  metricData: MetricDataPoint[];
  nodeIp?: string;
  engine?: string;
  unit?: string;
}

interface EvidenceSignal {
  value?: number;
  unit?: string;
  display?: string;
}

interface AIAnalysisResponse {
  success: boolean;
  analysis?: string;
  metric_family?: string;
  evidence?: {
    series_features?: Record<string, unknown>;
    correlated_signals?: Record<string, EvidenceSignal>;
    signals_checked?: string[];
    interpretation_hints?: string[];
    scope?: string;
    topology?: string;
  };
  summary?: {
    trend: string;
    anomalies: string[];
    recommendations: string[];
  };
  generated_at?: string;
  model?: string;
  error?: string;
}

function calculateMetricStats(data: MetricDataPoint[]) {
  if (data.length === 0) {
    return {
      current: 0,
      min: 0,
      max: 0,
      avg: 0,
      trend: 'stable' as const,
      changePercent: 0,
      dataPoints: 0,
      timeRange: { start: null, end: null },
    };
  }

  const values = data.map((d) => finiteNumber(d.y));
  const current = values[values.length - 1];
  const min = Math.min(...values);
  const max = Math.max(...values);
  const avg = values.reduce((a, b) => a + b, 0) / values.length;

  // Calculate trend based on first half vs second half
  const midPoint = Math.floor(values.length / 2);
  const firstHalfAvg = values.slice(0, midPoint).reduce((a, b) => a + b, 0) / midPoint || 0;
  const secondHalfAvg = values.slice(midPoint).reduce((a, b) => a + b, 0) / (values.length - midPoint) || 0;
  
  let trend: 'increasing' | 'decreasing' | 'stable' = 'stable';
  const changePercent = firstHalfAvg !== 0 ? ((secondHalfAvg - firstHalfAvg) / firstHalfAvg) * 100 : 0;
  
  if (changePercent > 5) trend = 'increasing';
  else if (changePercent < -5) trend = 'decreasing';

  return {
    current: finiteNumber(current),
    min: finiteNumber(min),
    max: finiteNumber(max),
    avg: finiteNumber(avg),
    trend,
    changePercent: finiteNumber(changePercent),
    dataPoints: data.length,
    timeRange: {
      start: data[0]?.x ? new Date(data[0].x) : null,
      end: data[data.length - 1]?.x ? new Date(data[data.length - 1].x) : null,
    },
  };
}

type DeepSectionKey =
  | 'current_state'
  | 'correlated'
  | 'hypotheses'
  | 'analysis'
  | 'actions'
  | 'next_steps'
  | 'other';

interface DeepSection {
  key: DeepSectionKey;
  title: string;
  body: string;
}

const SECTION_ALIASES: Array<{ key: DeepSectionKey; title: string; match: RegExp }> = [
  { key: 'current_state', title: 'Current State', match: /^#{1,3}\s*current\s*state\b/i },
  { key: 'correlated', title: 'Correlated Signals', match: /^#{1,3}\s*correlated\s*signals?\b/i },
  { key: 'hypotheses', title: 'Root Cause Hypotheses', match: /^#{1,3}\s*root\s*cause\b|^#{1,3}\s*hypothes/i },
  { key: 'analysis', title: 'Analysis', match: /^#{1,3}\s*analysis\b/i },
  { key: 'actions', title: 'Recommended Actions', match: /^#{1,3}\s*(recommended\s*)?actions?\b|^#{1,3}\s*action\s*items?\b/i },
  { key: 'next_steps', title: 'Next Steps', match: /^#{1,3}\s*next\s*steps?\b|^#{1,3}\s*how\s*to\b/i },
];

function parseDeepSections(markdown: string): DeepSection[] {
  if (!markdown.trim()) return [];

  const lines = markdown.split('\n');
  const sections: DeepSection[] = [];
  let current: DeepSection | null = null;

  const flush = () => {
    if (!current) return;
    const body = current.body.replace(/\n{3,}/g, '\n\n').trim();
    if (body) sections.push({ ...current, body });
    current = null;
  };

  for (const raw of lines) {
    const trimmed = raw.trim();
    const hit = SECTION_ALIASES.find((s) => s.match.test(trimmed));
    if (hit) {
      flush();
      current = { key: hit.key, title: hit.title, body: '' };
      continue;
    }
    if (!current) {
      current = { key: 'other', title: 'Overview', body: '' };
    }
    current.body += `${raw}\n`;
  }
  flush();
  return sections;
}

function parseActionItems(text: string): string[] {
  if (!text) return [];

  const items: string[] = [];
  for (const line of text.split('\n')) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith('#')) continue;
    const bullet = trimmed.match(/^[-*•]\s*(?:\[\s*[xX ]?\s*\]\s*)?(.+)$/);
    const numbered = trimmed.match(/^\d+\.\s*(?:\[\s*[xX ]?\s*\]\s*)?(.+)$/);
    const content = (bullet?.[1] || numbered?.[1] || '').trim();
    if (content) {
      items.push(content);
      continue;
    }
    // Keep indented sub-detail attached to previous item when useful
    if (items.length && /^[A-Za-z*]/.test(trimmed) && trimmed.length < 220) {
      items[items.length - 1] = `${items[items.length - 1]} — ${trimmed}`;
    }
  }
  return items;
}

function stripMdInline(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/`(.+?)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .trim();
}

function MarkdownBody({ content, compact }: { content: string; compact?: boolean }) {
  return (
    <div
      className={clsx(
        'prose prose-sm max-w-none text-gray-700 dark:prose-invert dark:text-neutral-300',
        '[&_p]:mb-2 [&_p]:text-[12px] [&_p]:leading-relaxed [&_p:last-child]:mb-0',
        '[&_ul]:my-1.5 [&_ul]:list-disc [&_ul]:space-y-1.5 [&_ul]:pl-4',
        '[&_ol]:my-1.5 [&_ol]:list-decimal [&_ol]:space-y-2 [&_ol]:pl-4',
        '[&_li]:text-[12px] [&_li]:leading-relaxed [&_li]:marker:text-gray-400',
        '[&_strong]:font-semibold [&_strong]:text-gray-900 dark:[&_strong]:text-white',
        '[&_code]:rounded [&_code]:bg-gray-100 [&_code]:px-1 [&_code]:py-0.5 [&_code]:text-[11px] dark:[&_code]:bg-neutral-800',
        '[&_h1]:mb-2 [&_h1]:text-sm [&_h1]:font-semibold',
        '[&_h2]:mb-2 [&_h2]:text-xs [&_h2]:font-semibold',
        '[&_h3]:mb-2 [&_h3]:text-[11px] [&_h3]:font-semibold [&_h3]:uppercase [&_h3]:tracking-wide [&_h3]:text-gray-500',
        compact && '[&_p]:text-[11px] [&_li]:text-[11px]'
      )}
    >
      <ReactMarkdown>{content}</ReactMarkdown>
    </div>
  );
}

function AnalysisSectionCard({
  title,
  icon,
  accent,
  children,
}: {
  title: string;
  icon: React.ReactNode;
  accent: string;
  children: React.ReactNode;
}) {
  return (
    <section className={clsx('rounded-xl border p-4', accent)}>
      <div className="mb-3 flex items-center gap-2 border-b border-black/5 pb-2 dark:border-white/10">
        <span className="flex h-6 w-6 items-center justify-center rounded-md bg-white/70 shadow-sm dark:bg-neutral-900/70">
          {icon}
        </span>
        <h4 className="text-[11px] font-bold uppercase tracking-wider text-gray-800 dark:text-neutral-100">
          {title}
        </h4>
      </div>
      {children}
    </section>
  );
}

export function MetricAIAnalysisModal({
  isOpen,
  onClose,
  clusterId,
  metricTitle,
  metricType,
  metricData,
  nodeIp,
  engine,
  unit,
}: MetricAIAnalysisModalProps) {
  const [copied, setCopied] = useState(false);
  const { aiAllowed } = useCompanyProfile();

  const stats = useMemo(() => calculateMetricStats(metricData), [metricData]);

  const {
    data,
    isLoading,
    error,
    refetch,
    isFetching,
  } = useQuery<AIAnalysisResponse>({
    queryKey: ['metric-ai-analysis', clusterId, metricType, metricData.length],
    queryFn: async () => {
      const sampleSource =
        metricData.length > 100
          ? metricData.filter((_, i) => i % Math.ceil(metricData.length / 100) === 0)
          : metricData;

      const payload = {
        cluster_id: clusterId,
        metric_title: metricTitle,
        metric_type: metricType,
        node_ip: nodeIp,
        engine: engine,
        unit: unit,
        stats: {
          current: finiteNumber(stats.current),
          min: finiteNumber(stats.min),
          max: finiteNumber(stats.max),
          avg: finiteNumber(stats.avg),
          trend: stats.trend,
          change_percent: finiteNumber(stats.changePercent),
          data_points: stats.dataPoints,
          time_range_start: stats.timeRange.start?.toISOString(),
          time_range_end: stats.timeRange.end?.toISOString(),
        },
        sample_data: sampleSource.map((d) => ({
          x: finiteNumber(d.x),
          y: finiteNumber(d.y),
        })),
      };

      // Go through Next.js proxy (avoids browser CORS / direct control-plane URL issues)
      const response = await fetch(`/api/clusters/${clusterId}/metrics/ai/analyze`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
        credentials: 'include',
        body: JSON.stringify(payload),
      });

      if (!response.ok) {
        let detail = `Failed to analyze metric (${response.status})`;
        try {
          const err = await response.json();
          detail =
            (typeof err.detail === 'string' && err.detail) ||
            err.message ||
            (typeof err.error === 'string' && err.error) ||
            detail;
        } catch {
          // ignore
        }
        throw new Error(detail);
      }

      return response.json();
    },
    enabled: isOpen && aiAllowed && metricData.length > 0,
    retry: 1,
  });

  const analysis = data?.analysis || '';
  const deepSections = useMemo(() => parseDeepSections(analysis), [analysis]);
  const sectionByKey = useMemo(() => {
    const map = new Map<DeepSectionKey, DeepSection>();
    for (const s of deepSections) map.set(s.key, s);
    return map;
  }, [deepSections]);
  const actionItemsList = useMemo(
    () => parseActionItems(sectionByKey.get('actions')?.body || ''),
    [sectionByKey]
  );
  const howToSteps = useMemo(
    () => parseActionItems(sectionByKey.get('next_steps')?.body || ''),
    [sectionByKey]
  );
  const currentState = sectionByKey.get('current_state');
  const correlated = sectionByKey.get('correlated');
  const hypotheses = sectionByKey.get('hypotheses');
  const deepAnalysis = sectionByKey.get('analysis');
  const overviewOther = sectionByKey.get('other');

  const handleCopyAnalysis = async () => {
    if (analysis) {
      await navigator.clipboard.writeText(analysis);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const formatValue = (value: number): string => {
    if (unit === '%') return `${value.toFixed(2)}%`;
    if (unit?.includes('B') || unit?.includes('bytes')) {
      if (value === 0) return '0 B';
      const k = 1024;
      const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
      const i = Math.floor(Math.log(value) / Math.log(k));
      return `${(value / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
    }
    if (unit?.includes('ops/s') || unit?.includes('/s')) {
      if (value >= 1000) return `${(value / 1000).toFixed(2)}K/s`;
      return `${value.toFixed(2)}/s`;
    }
    if (unit?.includes('ms')) return `${value.toFixed(2)} ms`;
    return value.toFixed(2);
  };

  const evidenceSignals = data?.evidence?.correlated_signals || {};
  const evidenceSignalEntries = Object.entries(evidenceSignals).slice(0, 16);
  const seriesFeatures = data?.evidence?.series_features || {};
  const interpretationHints = data?.evidence?.interpretation_hints || [];

  if (!isOpen) return null;

  if (!aiAllowed) {
    return (
      <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm">
        <div className="max-w-md rounded-xl border border-gray-200 bg-white p-6 shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">AI analysis unavailable</h3>
            <button type="button" onClick={onClose} className="rounded p-1 hover:bg-gray-100 dark:hover:bg-neutral-800">
              <X className="h-5 w-5" />
            </button>
          </div>
          <p className="text-sm text-gray-600 dark:text-neutral-300">
            AI Assistant is not enabled for this tenant (license feature or AI token quota). Ask Tenant Admin to update the license.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="relative w-full max-w-5xl max-h-[92vh] overflow-hidden rounded-2xl border border-gray-200/80 bg-white shadow-2xl dark:border-neutral-700/80 dark:bg-neutral-900">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-purple-600 shadow-lg shadow-violet-500/20">
              <Sparkles className="h-5 w-5 text-white" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
                AI Metric Analysis
              </h2>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                {metricTitle}
                {data?.metric_family ? (
                  <span className="ml-2 rounded bg-violet-100 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide text-violet-700 dark:bg-violet-950/40 dark:text-violet-300">
                    {data.metric_family}
                  </span>
                ) : null}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => refetch()}
              disabled={isFetching}
              className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs font-medium text-gray-700 shadow-sm transition-all hover:bg-gray-50 disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
            >
              <RefreshCw className={clsx('h-3.5 w-3.5', isFetching && 'animate-spin')} />
              Refresh
            </button>
            <button
              onClick={onClose}
              className="rounded-lg p-2 text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Content */}
        <div className="overflow-y-auto max-h-[calc(90vh-80px)] p-6">
          {/* Stats Summary */}
          <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-800/50">
              <div className="flex items-center gap-1.5 text-[10px] text-gray-500 dark:text-neutral-400">
                <Activity className="h-3 w-3" />
                Current
              </div>
              <p className="mt-0.5 text-sm font-bold text-gray-900 dark:text-white">
                {formatValue(stats.current)}
              </p>
            </div>
            <div className="rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-800/50">
              <div className="flex items-center gap-1.5 text-[10px] text-gray-500 dark:text-neutral-400">
                <TrendingUp className="h-3 w-3" />
                Max
              </div>
              <p className="mt-0.5 text-sm font-bold text-gray-900 dark:text-white">
                {formatValue(stats.max)}
              </p>
            </div>
            <div className="rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-800/50">
              <div className="flex items-center gap-1.5 text-[10px] text-gray-500 dark:text-neutral-400">
                <TrendingDown className="h-3 w-3" />
                Min
              </div>
              <p className="mt-0.5 text-sm font-bold text-gray-900 dark:text-white">
                {formatValue(stats.min)}
              </p>
            </div>
            <div className="rounded-lg border border-gray-200 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-800/50">
              <div className="flex items-center gap-1.5 text-[10px] text-gray-500 dark:text-neutral-400">
                {stats.trend === 'increasing' ? (
                  <TrendingUp className="h-3 w-3 text-emerald-500" />
                ) : stats.trend === 'decreasing' ? (
                  <TrendingDown className="h-3 w-3 text-rose-500" />
                ) : (
                  <Activity className="h-3 w-3 text-blue-500" />
                )}
                Trend
              </div>
              <p className={clsx(
                'mt-0.5 text-sm font-bold capitalize',
                stats.trend === 'increasing' && 'text-emerald-600 dark:text-emerald-400',
                stats.trend === 'decreasing' && 'text-rose-600 dark:text-rose-400',
                stats.trend === 'stable' && 'text-blue-600 dark:text-blue-400'
              )}>
                {stats.trend}
                {stats.changePercent !== 0 && (
                  <span className="ml-1 text-[10px] font-medium">
                    ({stats.changePercent > 0 ? '+' : ''}{stats.changePercent.toFixed(1)}%)
                  </span>
                )}
              </p>
            </div>
          </div>

          {/* Time Range Info */}
          {stats.timeRange.start && stats.timeRange.end && (
            <div className="mb-4 flex items-center gap-2 rounded-lg bg-gray-50 px-3 py-2 dark:bg-neutral-800/60">
              <Clock className="h-3 w-3 text-gray-400" />
              <span className="text-[10px] text-gray-600 dark:text-neutral-400">
                Analyzing {stats.dataPoints} data points from{' '}
                <span className="font-medium">{stats.timeRange.start.toLocaleString()}</span> to{' '}
                <span className="font-medium">{stats.timeRange.end.toLocaleString()}</span>
              </span>
            </div>
          )}

          {/* Loading State */}
          {isLoading && !data && (
            <div className="flex flex-col items-center justify-center py-12">
              <RefreshCw className="h-8 w-8 animate-spin text-violet-600 dark:text-violet-400" />
              <p className="mt-4 text-sm font-medium text-gray-900 dark:text-white">
                Gathering correlated signals + deep AI analysis...
              </p>
              <p className="mt-1 max-w-md text-center text-xs text-gray-500 dark:text-neutral-400">
                Checking CPU modes, load/cores, memory, disk I/O, network, and database workload metrics, then ranking root-cause hypotheses.
              </p>
            </div>
          )}

          {/* Error State */}
          {(error || (data && !data.success)) && (
            <div className="rounded-xl border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-5 w-5 text-red-600 dark:text-red-400" />
                <div className="flex-1">
                  <p className="text-sm font-semibold text-red-800 dark:text-red-300">
                    Failed to analyze metric
                  </p>
                  <p className="mt-1 text-xs text-red-700 dark:text-red-400">
                    {error instanceof Error ? error.message : data?.error || 'Unknown error'}
                  </p>
                  <button
                    onClick={() => refetch()}
                    className="mt-3 inline-flex items-center gap-1 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
                  >
                    <RefreshCw className="h-3 w-3" />
                    Retry
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* Analysis Content */}
          {data?.success && analysis && (
            <div className="space-y-4">
              {/* Copy Button */}
              <div className="flex justify-end">
                <button
                  onClick={handleCopyAnalysis}
                  className="inline-flex items-center gap-1 rounded-md border border-gray-200 bg-white px-2 py-1 text-[10px] font-medium text-gray-700 shadow-sm transition-all hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
                >
                  {copied ? (
                    <>
                      <Check className="h-3 w-3 text-emerald-500" />
                      Copied!
                    </>
                  ) : (
                    <>
                      <Copy className="h-3 w-3" />
                      Copy
                    </>
                  )}
                </button>
              </div>

              {/* Evidence: what was actually checked */}
              {(evidenceSignalEntries.length > 0 || interpretationHints.length > 0) && (
                <AnalysisSectionCard
                  title="Evidence gathered"
                  icon={<Activity className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />}
                  accent="border-sky-200 bg-sky-50/60 dark:border-sky-900/40 dark:bg-sky-950/20"
                >
                  <div className="mb-3 flex flex-wrap items-center gap-2">
                    <span className="text-[10px] text-sky-700/80 dark:text-sky-300/80">Live Prometheus</span>
                    {typeof seriesFeatures.severity_hint === 'string' && (
                      <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-sky-800 dark:bg-sky-900/50 dark:text-sky-200">
                        {String(seriesFeatures.severity_hint).replace(/_/g, ' ')}
                      </span>
                    )}
                    {(seriesFeatures.peak != null || seriesFeatures.peak_vs_avg_ratio != null) && (
                      <span className="text-[10px] text-sky-800/80 dark:text-sky-200/70">
                        {seriesFeatures.peak != null ? `peak ${String(seriesFeatures.peak)}` : ''}
                        {seriesFeatures.peak_vs_avg_ratio != null
                          ? ` · ${String(seriesFeatures.peak_vs_avg_ratio)}× avg`
                          : ''}
                        {seriesFeatures.last_spike_duration_seconds_approx != null
                          ? ` · ~${String(seriesFeatures.last_spike_duration_seconds_approx)}s`
                          : ''}
                      </span>
                    )}
                  </div>
                  {evidenceSignalEntries.length > 0 && (
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
                      {evidenceSignalEntries.map(([name, meta]) => (
                        <div
                          key={name}
                          className="rounded-lg border border-sky-100/80 bg-white/90 px-2.5 py-2 dark:border-sky-900/40 dark:bg-neutral-900/60"
                        >
                          <div className="truncate text-[9px] font-medium uppercase tracking-wide text-sky-700/70 dark:text-sky-300/70">
                            {name.replace(/_/g, ' ')}
                          </div>
                          <div className="mt-0.5 text-[12px] font-semibold tabular-nums text-gray-900 dark:text-white">
                            {meta?.display ?? meta?.value ?? 'n/a'}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                  {interpretationHints.length > 0 && (
                    <ul className="mt-3 space-y-1.5 border-t border-sky-100 pt-3 dark:border-sky-900/40">
                      {interpretationHints.map((hint, idx) => (
                        <li key={idx} className="flex items-start gap-2 text-[11px] leading-relaxed text-sky-950 dark:text-sky-100">
                          <ArrowRight className="mt-0.5 h-3 w-3 flex-shrink-0 text-sky-500" />
                          <span>{hint}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </AnalysisSectionCard>
              )}

              {/* Structured deep analysis cards */}
              <div className="space-y-3">
                {overviewOther?.body && !currentState && (
                  <AnalysisSectionCard
                    title="Overview"
                    icon={<Lightbulb className="h-3.5 w-3.5 text-amber-500" />}
                    accent="border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900/50"
                  >
                    <MarkdownBody content={overviewOther.body} />
                  </AnalysisSectionCard>
                )}

                {currentState?.body && (
                  <AnalysisSectionCard
                    title="Current State"
                    icon={<Crosshair className="h-3.5 w-3.5 text-amber-600" />}
                    accent="border-amber-200/80 bg-amber-50/40 dark:border-amber-900/40 dark:bg-amber-950/15"
                  >
                    <MarkdownBody content={currentState.body} />
                  </AnalysisSectionCard>
                )}

                <div className="grid gap-3 lg:grid-cols-2">
                  {correlated?.body && (
                    <AnalysisSectionCard
                      title="Correlated Signals"
                      icon={<GitBranch className="h-3.5 w-3.5 text-sky-600" />}
                      accent="border-sky-200/80 bg-sky-50/40 dark:border-sky-900/40 dark:bg-sky-950/15"
                    >
                      <MarkdownBody content={correlated.body} compact />
                    </AnalysisSectionCard>
                  )}

                  {hypotheses?.body && (
                    <AnalysisSectionCard
                      title="Root Cause Hypotheses"
                      icon={<Search className="h-3.5 w-3.5 text-rose-600" />}
                      accent="border-rose-200/80 bg-rose-50/40 dark:border-rose-900/40 dark:bg-rose-950/15"
                    >
                      <MarkdownBody content={hypotheses.body} compact />
                    </AnalysisSectionCard>
                  )}
                </div>

                {deepAnalysis?.body && (
                  <AnalysisSectionCard
                    title="Analysis"
                    icon={<Lightbulb className="h-3.5 w-3.5 text-violet-600" />}
                    accent="border-violet-200/70 bg-gradient-to-br from-violet-50/50 to-white dark:border-violet-900/40 dark:from-violet-950/20 dark:to-neutral-900/40"
                  >
                    <MarkdownBody content={deepAnalysis.body} />
                  </AnalysisSectionCard>
                )}
              </div>

              {/* Actions + Next Steps */}
              <div className="grid gap-3 lg:grid-cols-2">
                {actionItemsList.length > 0 && (
                  <AnalysisSectionCard
                    title="Recommended Actions"
                    icon={<ListChecks className="h-3.5 w-3.5 text-violet-600 dark:text-violet-400" />}
                    accent="border-violet-200 bg-gradient-to-br from-violet-50 to-purple-50/40 dark:border-violet-900/50 dark:from-violet-950/20 dark:to-purple-950/10"
                  >
                    <ul className="space-y-2.5">
                      {actionItemsList.map((item, idx) => (
                        <li key={idx} className="flex items-start gap-2.5">
                          <div className="mt-0.5 flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-md border border-violet-300 bg-white text-[10px] font-bold text-violet-700 dark:border-violet-700 dark:bg-neutral-800 dark:text-violet-300">
                            {idx + 1}
                          </div>
                          <span className="text-[12px] leading-relaxed text-gray-800 dark:text-neutral-200">
                            {stripMdInline(item)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </AnalysisSectionCard>
                )}

                {howToSteps.length > 0 && (
                  <AnalysisSectionCard
                    title="Next Steps"
                    icon={<BookOpen className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />}
                    accent="border-emerald-200 bg-gradient-to-br from-emerald-50 to-teal-50/40 dark:border-emerald-900/50 dark:from-emerald-950/20 dark:to-teal-950/10"
                  >
                    <ol className="space-y-2.5">
                      {howToSteps.map((step, idx) => (
                        <li key={idx} className="flex items-start gap-2.5">
                          <div className="flex h-5 w-5 flex-shrink-0 items-center justify-center rounded-full bg-emerald-500 text-[10px] font-bold text-white shadow-sm">
                            {idx + 1}
                          </div>
                          <span className="text-[12px] leading-relaxed text-gray-800 dark:text-neutral-200">
                            {stripMdInline(step)}
                          </span>
                        </li>
                      ))}
                    </ol>
                  </AnalysisSectionCard>
                )}
              </div>

              {/* Fallback if section parser got nothing useful */}
              {!currentState && !correlated && !hypotheses && !deepAnalysis && analysis && (
                <AnalysisSectionCard
                  title="Deep analysis"
                  icon={<Lightbulb className="h-3.5 w-3.5 text-amber-500" />}
                  accent="border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900/50"
                >
                  <MarkdownBody content={analysis} />
                </AnalysisSectionCard>
              )}

              {/* Meta Info */}
              {data.generated_at && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-gray-50 px-3 py-2 dark:bg-neutral-800/60">
                  <span className="text-[10px] text-gray-500 dark:text-neutral-400">
                    Generated: {new Date(data.generated_at).toLocaleString()}
                  </span>
                  {data.model && (
                    <span className="text-[10px] text-gray-500 dark:text-neutral-500">
                      Model: <code className="rounded bg-gray-200 px-1 py-0.5 text-[9px] dark:bg-neutral-700">{data.model}</code>
                    </span>
                  )}
                </div>
              )}

              {/* Warning */}
              <div className="flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 dark:bg-amber-950/20">
                <AlertTriangle className="h-3 w-3 flex-shrink-0 text-amber-600 dark:text-amber-400" />
                <p className="text-[10px] text-amber-800 dark:text-amber-300">
                  <strong>Note:</strong> This is an AI-generated analysis. Review recommendations carefully before taking action.
                </p>
              </div>
            </div>
          )}

          {/* No Data */}
          {!isLoading && !error && !analysis && (
            <div className="flex flex-col items-center justify-center py-12">
              <Lightbulb className="h-8 w-8 text-gray-300 dark:text-neutral-600" />
              <p className="mt-4 text-sm text-gray-500 dark:text-neutral-400">
                No analysis available. Click Refresh to generate.
              </p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
