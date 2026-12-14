'use client';

import React, { useState } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import {
  Zap,
  Search,
  AlertTriangle,
  CheckCircle,
  Clock,
  Database,
  TrendingUp,
  Code,
  Lightbulb,
  RefreshCw,
  ChevronDown,
  ChevronRight,
  Copy,
  Play,
  Filter,
  BarChart3,
  Brain,
  Target,
  Loader2,
} from 'lucide-react';

/** Same-origin Next proxy so AuthFetchPatch can attach the Bearer token. */
const API_BASE = '/api';

interface QueryAnalysisResult {
  query: string;
  queryid?: string;
  classification: string;
  complexity: string;
  issues: string[];
  recommendations: string[];
  rewrite_suggestion?: string;
  index_suggestions: string[];
  estimated_improvement?: string;
  priority: string;
}

interface AutoAnalysisResponse {
  cluster_id: string;
  engine: string;
  analyzed_at: string;
  slow_queries_found: number;
  threshold_ms: number;
  results: QueryAnalysisResult[];
  summary: Record<string, any>;
  immediate_actions: string[];
  long_term_recommendations: string[];
}

interface WorkloadClassification {
  cluster_id: string;
  classification: string;
  confidence: string;
  statistics: {
    total_queries_sampled: number;
    total_calls: number;
    read_write_ratio: string;
    by_type: Record<string, number>;
    by_complexity: Record<string, number>;
  };
  recommendations: string[];
}

interface SingleQueryAnalysisResponse {
  query: string;
  analysis: Record<string, any>;
  explain_interpretation?: string;
  bottlenecks: string[];
  optimization_steps: Array<{ step: number; action: string; reason: string; impact: string }>;
  rewrite_options: Array<{ option: string; query: string; trade_off: string }>;
  index_recommendations: Array<{ index: string; reason: string; impact: string }>;
  estimated_improvements: Record<string, string>;
  warnings: string[];
}

interface QueryPerformanceAIPanelProps {
  clusterId: string;
  engine?: string;
}

const priorityColors: Record<string, string> = {
  critical: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
  high: 'bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-400',
  medium: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
  low: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
};

const classificationColors: Record<string, string> = {
  OLTP: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
  OLAP: 'bg-purple-100 text-purple-800 dark:bg-purple-900/30 dark:text-purple-400',
  DML_INSERT: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
  DML_UPDATE: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
  DML_DELETE: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
  DDL: 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400',
  Mixed: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-400',
};

export function QueryPerformanceAIPanel({ clusterId, engine: engineProp }: QueryPerformanceAIPanelProps) {
  const engine = (engineProp || 'postgresql').toLowerCase();
  const [thresholdMs, setThresholdMs] = useState(100);
  const [limit, setLimit] = useState(10);
  const [expandedQueries, setExpandedQueries] = useState<Set<number>>(new Set());
  const [activeTab, setActiveTab] = useState<'auto' | 'workload' | 'deep'>('auto');
  const [deepQueryInput, setDeepQueryInput] = useState('');
  const [explainPlanInput, setExplainPlanInput] = useState('');

  // Auto Analysis Query
  const {
    data: autoAnalysis,
    isLoading: isLoadingAuto,
    error: autoError,
    refetch: refetchAuto,
  } = useQuery<AutoAnalysisResponse>({
    queryKey: ['query-performance-ai-auto', clusterId, thresholdMs, limit],
    queryFn: async () => {
      const res = await fetch(
        `${API_BASE}/clusters/${clusterId}/queries/ai/analyze/auto?threshold_ms=${thresholdMs}&limit=${limit}`
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Failed to fetch auto analysis');
      }
      return res.json();
    },
    enabled: activeTab === 'auto',
    staleTime: 5 * 60 * 1000, // 5 minutes
  });

  // Workload Classification Query
  const {
    data: workloadData,
    isLoading: isLoadingWorkload,
    error: workloadError,
    refetch: refetchWorkload,
  } = useQuery<WorkloadClassification>({
    queryKey: ['query-performance-ai-workload', clusterId],
    queryFn: async () => {
      const res = await fetch(
        `${API_BASE}/clusters/${clusterId}/queries/ai/workload/classification?sample_size=50`
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Failed to fetch workload classification');
      }
      return res.json();
    },
    enabled: activeTab === 'workload',
    staleTime: 10 * 60 * 1000, // 10 minutes
  });

  // Deep Analysis Mutation
  const deepAnalysisMutation = useMutation<SingleQueryAnalysisResponse, Error, { query: string; explain_plan?: string }>({
    mutationFn: async ({ query, explain_plan }) => {
      const res = await fetch(`${API_BASE}/clusters/${clusterId}/queries/ai/analyze/deep`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query,
          explain_plan: explain_plan || null,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Failed to analyze query');
      }
      return res.json();
    },
  });

  const toggleQueryExpand = (index: number) => {
    const newExpanded = new Set(expandedQueries);
    if (newExpanded.has(index)) {
      newExpanded.delete(index);
    } else {
      newExpanded.add(index);
    }
    setExpandedQueries(newExpanded);
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
  };

  const handleDeepAnalysis = () => {
    if (deepQueryInput.trim()) {
      deepAnalysisMutation.mutate({
        query: deepQueryInput,
        explain_plan: explainPlanInput || undefined,
      });
    }
  };

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Brain className="h-5 w-5 text-purple-500" />
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
            Query Performance AI
          </h3>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-2 border-b border-gray-200 dark:border-neutral-700">
        <button
          onClick={() => setActiveTab('auto')}
          className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
            activeTab === 'auto'
              ? 'border-purple-500 text-purple-600 dark:text-purple-400'
              : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400'
          }`}
        >
          <Zap className="inline h-4 w-4 mr-1" />
          Auto Detect
        </button>
        <button
          onClick={() => setActiveTab('workload')}
          className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
            activeTab === 'workload'
              ? 'border-purple-500 text-purple-600 dark:text-purple-400'
              : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400'
          }`}
        >
          <BarChart3 className="inline h-4 w-4 mr-1" />
          Workload Analysis
        </button>
        <button
          onClick={() => setActiveTab('deep')}
          className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
            activeTab === 'deep'
              ? 'border-purple-500 text-purple-600 dark:text-purple-400'
              : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400'
          }`}
        >
          <Search className="inline h-4 w-4 mr-1" />
          Deep Analysis
        </button>
      </div>

      {/* Auto Detect Tab */}
      {activeTab === 'auto' && (
        <div className="space-y-4">
          {/* Controls */}
          <div className="flex flex-wrap items-center gap-4 p-3 bg-gray-50 dark:bg-neutral-800/50 rounded-lg">
            <div className="flex items-center gap-2">
              <label className="text-xs text-gray-600 dark:text-gray-400">Threshold (ms):</label>
              <input
                type="number"
                value={thresholdMs}
                onChange={(e) => setThresholdMs(Number(e.target.value))}
                className="w-20 px-2 py-1 text-sm border rounded dark:bg-neutral-800 dark:border-neutral-700"
              />
            </div>
            <div className="flex items-center gap-2">
              <label className="text-xs text-gray-600 dark:text-gray-400">Limit:</label>
              <input
                type="number"
                value={limit}
                onChange={(e) => setLimit(Number(e.target.value))}
                className="w-16 px-2 py-1 text-sm border rounded dark:bg-neutral-800 dark:border-neutral-700"
              />
            </div>
            <button
              onClick={() => refetchAuto()}
              disabled={isLoadingAuto}
              className="flex items-center gap-1 px-3 py-1 text-sm bg-purple-600 text-white rounded hover:bg-purple-700 disabled:opacity-50"
            >
              {isLoadingAuto ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="h-4 w-4" />
              )}
              Analyze
            </button>
          </div>

          {/* Error */}
          {autoError && (
            <div className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
              <p className="text-sm text-red-600 dark:text-red-400">{autoError.message}</p>
            </div>
          )}

          {/* Loading */}
          {isLoadingAuto && (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="h-8 w-8 animate-spin text-purple-500" />
              <span className="ml-2 text-gray-600 dark:text-gray-400">Analyzing slow queries...</span>
            </div>
          )}

          {/* Results */}
          {autoAnalysis && !isLoadingAuto && (
            <div className="space-y-4">
              {/* Summary */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                  <div className="text-2xl font-bold text-gray-900 dark:text-white">
                    {autoAnalysis.slow_queries_found}
                  </div>
                  <div className="text-xs text-gray-500">Slow Queries Found</div>
                </div>
                <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                  <div className="text-2xl font-bold text-red-600">
                    {autoAnalysis.summary?.critical_count || 0}
                  </div>
                  <div className="text-xs text-gray-500">Critical Priority</div>
                </div>
                <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                  <div className="text-2xl font-bold text-orange-600">
                    {autoAnalysis.summary?.high_count || 0}
                  </div>
                  <div className="text-xs text-gray-500">High Priority</div>
                </div>
                <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                  <div className={`text-2xl font-bold ${
                    autoAnalysis.summary?.workload_type === 'OLTP' ? 'text-blue-600' :
                    autoAnalysis.summary?.workload_type === 'OLAP' ? 'text-purple-600' : 'text-indigo-600'
                  }`}>
                    {autoAnalysis.summary?.workload_type || 'Mixed'}
                  </div>
                  <div className="text-xs text-gray-500">Workload Type</div>
                </div>
              </div>

              {/* Immediate Actions */}
              {autoAnalysis.immediate_actions?.length > 0 && (
                <div className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-red-800 dark:text-red-300 mb-2 flex items-center gap-1">
                    <AlertTriangle className="h-4 w-4" />
                    Immediate Actions Required
                  </h4>
                  <ul className="space-y-1">
                    {autoAnalysis.immediate_actions.map((action, i) => (
                      <li key={i} className="flex items-start gap-2 text-xs text-red-700 dark:text-red-400">
                        <span className="mt-1">•</span>
                        <code className="flex-1 bg-red-100 dark:bg-red-900/40 px-2 py-1 rounded font-mono">
                          {action}
                        </code>
                        <button
                          onClick={() => copyToClipboard(action)}
                          className="p-1 hover:bg-red-200 dark:hover:bg-red-800 rounded"
                        >
                          <Copy className="h-3 w-3" />
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Long Term Recommendations */}
              {autoAnalysis.long_term_recommendations?.length > 0 && (
                <div className="p-3 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-blue-800 dark:text-blue-300 mb-2 flex items-center gap-1">
                    <Lightbulb className="h-4 w-4" />
                    Long-term Recommendations
                  </h4>
                  <ul className="space-y-1">
                    {autoAnalysis.long_term_recommendations.map((rec, i) => (
                      <li key={i} className="text-xs text-blue-700 dark:text-blue-400 flex items-start gap-2">
                        <CheckCircle className="h-3 w-3 mt-0.5 flex-shrink-0" />
                        <span>{rec}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Query Results */}
              <div className="space-y-2">
                <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-300">
                  Analyzed Queries ({autoAnalysis.results?.length || 0})
                </h4>
                {autoAnalysis.results?.map((result, index) => (
                  <div
                    key={index}
                    className="border dark:border-neutral-700 rounded-lg overflow-hidden"
                  >
                    {/* Query Header */}
                    <div
                      className="flex items-center gap-2 p-3 bg-gray-50 dark:bg-neutral-800 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700"
                      onClick={() => toggleQueryExpand(index)}
                    >
                      {expandedQueries.has(index) ? (
                        <ChevronDown className="h-4 w-4 text-gray-500" />
                      ) : (
                        <ChevronRight className="h-4 w-4 text-gray-500" />
                      )}
                      <span className={`px-2 py-0.5 text-[10px] font-medium rounded ${priorityColors[result.priority]}`}>
                        {result.priority.toUpperCase()}
                      </span>
                      <span className={`px-2 py-0.5 text-[10px] font-medium rounded ${classificationColors[result.classification] || 'bg-gray-100'}`}>
                        {result.classification}
                      </span>
                      <span className="text-xs text-gray-500">{result.complexity}</span>
                      <code className="flex-1 text-xs text-gray-700 dark:text-gray-300 truncate font-mono">
                        {result.query.substring(0, 80)}...
                      </code>
                    </div>

                    {/* Query Details */}
                    {expandedQueries.has(index) && (
                      <div className="p-3 space-y-3 bg-white dark:bg-neutral-900">
                        {/* Full Query */}
                        <div>
                          <h5 className="text-xs font-semibold text-gray-600 dark:text-gray-400 mb-1">Query</h5>
                          <pre className="text-[10px] bg-gray-100 dark:bg-neutral-800 p-2 rounded overflow-x-auto font-mono">
                            {result.query}
                          </pre>
                        </div>

                        {/* Issues */}
                        {result.issues?.length > 0 && (
                          <div>
                            <h5 className="text-xs font-semibold text-red-600 dark:text-red-400 mb-1">Issues</h5>
                            <ul className="space-y-1">
                              {result.issues.map((issue, i) => (
                                <li key={i} className="text-[10px] text-gray-700 dark:text-gray-300 flex items-start gap-1">
                                  <AlertTriangle className="h-3 w-3 text-red-500 mt-0.5 flex-shrink-0" />
                                  {issue}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {/* Recommendations */}
                        {result.recommendations?.length > 0 && (
                          <div>
                            <h5 className="text-xs font-semibold text-green-600 dark:text-green-400 mb-1">Recommendations</h5>
                            <ul className="space-y-1">
                              {result.recommendations.map((rec, i) => (
                                <li key={i} className="text-[10px] text-gray-700 dark:text-gray-300 flex items-start gap-1">
                                  <Lightbulb className="h-3 w-3 text-green-500 mt-0.5 flex-shrink-0" />
                                  {rec}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}

                        {/* Rewrite Suggestion */}
                        {result.rewrite_suggestion && (
                          <div>
                            <h5 className="text-xs font-semibold text-purple-600 dark:text-purple-400 mb-1 flex items-center gap-1">
                              <Code className="h-3 w-3" />
                              Suggested Rewrite
                            </h5>
                            <pre className="text-[10px] bg-purple-50 dark:bg-purple-900/20 p-2 rounded overflow-x-auto font-mono text-purple-800 dark:text-purple-300">
                              {result.rewrite_suggestion}
                            </pre>
                            <button
                              onClick={() => copyToClipboard(result.rewrite_suggestion!)}
                              className="mt-1 text-[10px] text-purple-600 hover:text-purple-800 flex items-center gap-1"
                            >
                              <Copy className="h-3 w-3" /> Copy
                            </button>
                          </div>
                        )}

                        {/* Index Suggestions */}
                        {result.index_suggestions?.length > 0 && (
                          <div>
                            <h5 className="text-xs font-semibold text-blue-600 dark:text-blue-400 mb-1 flex items-center gap-1">
                              <Database className="h-3 w-3" />
                              Index Recommendations
                            </h5>
                            {result.index_suggestions.map((idx, i) => (
                              <div key={i} className="flex items-center gap-2 mb-1">
                                <code className="flex-1 text-[10px] bg-blue-50 dark:bg-blue-900/20 p-2 rounded font-mono text-blue-800 dark:text-blue-300">
                                  {idx}
                                </code>
                                <button
                                  onClick={() => copyToClipboard(idx)}
                                  className="p-1 hover:bg-blue-100 dark:hover:bg-blue-900 rounded"
                                >
                                  <Copy className="h-3 w-3 text-blue-600" />
                                </button>
                              </div>
                            ))}
                          </div>
                        )}

                        {/* Estimated Improvement */}
                        {result.estimated_improvement && (
                          <div className="flex items-center gap-2 p-2 bg-green-50 dark:bg-green-900/20 rounded">
                            <TrendingUp className="h-4 w-4 text-green-600" />
                            <span className="text-xs text-green-700 dark:text-green-400">
                              Estimated Improvement: <strong>{result.estimated_improvement}</strong>
                            </span>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Workload Analysis Tab */}
      {activeTab === 'workload' && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button
              onClick={() => refetchWorkload()}
              disabled={isLoadingWorkload}
              className="flex items-center gap-1 px-3 py-1 text-sm bg-purple-600 text-white rounded hover:bg-purple-700 disabled:opacity-50"
            >
              {isLoadingWorkload ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="h-4 w-4" />
              )}
              Analyze Workload
            </button>
          </div>

          {workloadError && (
            <div className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
              <p className="text-sm text-red-600 dark:text-red-400">{workloadError.message}</p>
            </div>
          )}

          {isLoadingWorkload && (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="h-8 w-8 animate-spin text-purple-500" />
              <span className="ml-2 text-gray-600 dark:text-gray-400">Analyzing workload patterns...</span>
            </div>
          )}

          {workloadData && !isLoadingWorkload && (
            <div className="space-y-4">
              {/* When API returns unknown + message (no queries / error), show message only */}
              {'message' in workloadData && workloadData.classification === 'unknown' ? (
                <div className="p-4 bg-amber-50 dark:bg-amber-900/20 rounded-lg border border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-200">
                  {(workloadData as { message?: string }).message}
                </div>
              ) : (
                <>
                  {/* Classification */}
                  <div className="p-4 bg-gradient-to-r from-purple-50 to-blue-50 dark:from-purple-900/20 dark:to-blue-900/20 rounded-lg border border-purple-200 dark:border-purple-800">
                    <div className="flex items-center justify-between">
                      <div>
                        <h4 className="text-sm text-gray-600 dark:text-gray-400">Workload Classification</h4>
                        <div className={`text-3xl font-bold ${
                          workloadData.classification === 'OLTP' ? 'text-blue-600' :
                          workloadData.classification === 'OLAP' ? 'text-purple-600' : 'text-indigo-600'
                        }`}>
                          {workloadData.classification}
                        </div>
                      </div>
                      <div className="text-right">
                        <div className="text-xs text-gray-500">Confidence</div>
                        <div className={`text-lg font-semibold ${
                          workloadData.confidence === 'high' ? 'text-green-600' : 'text-yellow-600'
                        }`}>
                          {workloadData.confidence ?? '—'}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Statistics */}
                  <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                    <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                      <div className="text-xl font-bold text-gray-900 dark:text-white">
                        {workloadData.statistics?.total_queries_sampled ?? 0}
                      </div>
                      <div className="text-xs text-gray-500">Queries Sampled</div>
                    </div>
                    <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                      <div className="text-xl font-bold text-gray-900 dark:text-white">
                        {(workloadData.statistics?.total_calls ?? 0).toLocaleString()}
                      </div>
                      <div className="text-xs text-gray-500">Total Calls</div>
                    </div>
                    <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                      <div className="text-xl font-bold text-gray-900 dark:text-white">
                        {workloadData.statistics?.read_write_ratio ?? '—'}
                      </div>
                      <div className="text-xs text-gray-500">Read/Write Ratio</div>
                    </div>
                  </div>

                  {/* Query Type Distribution */}
                  {workloadData.statistics?.by_type && Object.keys(workloadData.statistics.by_type).length > 0 && (
                    <div className="p-3 bg-white dark:bg-neutral-800 rounded-lg border dark:border-neutral-700">
                      <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-2">Query Type Distribution</h4>
                      <div className="space-y-2">
                        {Object.entries(workloadData.statistics.by_type).map(([type, count]) => {
                          const total = workloadData.statistics?.total_calls ?? 0;
                          const percentage = total > 0 ? (count / total) * 100 : 0;
                          return (
                            <div key={type} className="flex items-center gap-2">
                              <span className={`px-2 py-0.5 text-[10px] font-medium rounded ${classificationColors[type] || 'bg-gray-100'}`}>
                                {type}
                              </span>
                              <div className="flex-1 h-2 bg-gray-200 dark:bg-neutral-700 rounded overflow-hidden">
                                <div
                                  className="h-full bg-purple-500"
                                  style={{ width: `${percentage}%` }}
                                />
                              </div>
                              <span className="text-xs text-gray-500 w-16 text-right">
                                {percentage.toFixed(1)}%
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Recommendations */}
                  {workloadData.recommendations?.length > 0 && (
                <div className="p-3 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-blue-800 dark:text-blue-300 mb-2 flex items-center gap-1">
                    <Target className="h-4 w-4" />
                    Workload Optimization Recommendations
                  </h4>
                  <ul className="space-y-1">
                    {workloadData.recommendations.map((rec, i) => (
                      <li key={i} className="text-xs text-blue-700 dark:text-blue-400 flex items-start gap-2">
                        <CheckCircle className="h-3 w-3 mt-0.5 flex-shrink-0" />
                        <span>{rec}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* Deep Analysis Tab */}
      {activeTab === 'deep' && (
        <div className="space-y-4">
          {/* Input */}
          <div className="space-y-3">
            <div>
              <label className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                SQL Query to Analyze
              </label>
              <textarea
                value={deepQueryInput}
                onChange={(e) => setDeepQueryInput(e.target.value)}
                placeholder="Paste your SQL query here..."
                className="w-full h-32 px-3 py-2 text-sm font-mono border rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                EXPLAIN ANALYZE Output (optional)
              </label>
              <textarea
                value={explainPlanInput}
                onChange={(e) => setExplainPlanInput(e.target.value)}
                placeholder="Paste EXPLAIN ANALYZE output here for deeper analysis..."
                className="w-full h-24 px-3 py-2 text-sm font-mono border rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white"
              />
            </div>
            <button
              onClick={handleDeepAnalysis}
              disabled={!deepQueryInput.trim() || deepAnalysisMutation.isPending}
              className="flex items-center gap-2 px-4 py-2 bg-purple-600 text-white rounded-lg hover:bg-purple-700 disabled:opacity-50"
            >
              {deepAnalysisMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Play className="h-4 w-4" />
              )}
              Analyze Query
            </button>
          </div>

          {/* Error */}
          {deepAnalysisMutation.error && (
            <div className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
              <p className="text-sm text-red-600 dark:text-red-400">{deepAnalysisMutation.error.message}</p>
            </div>
          )}

          {/* Results */}
          {deepAnalysisMutation.data && (
            <div className="space-y-4">
              {/* Bottlenecks */}
              {deepAnalysisMutation.data.bottlenecks?.length > 0 && (
                <div className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-red-800 dark:text-red-300 mb-2 flex items-center gap-1">
                    <AlertTriangle className="h-4 w-4" />
                    Identified Bottlenecks
                  </h4>
                  <ul className="space-y-1">
                    {deepAnalysisMutation.data.bottlenecks.map((b, i) => (
                      <li key={i} className="text-xs text-red-700 dark:text-red-400">• {b}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Optimization Steps */}
              {deepAnalysisMutation.data.optimization_steps?.length > 0 && (
                <div className="p-3 bg-white dark:bg-neutral-800 border dark:border-neutral-700 rounded-lg">
                  <h4 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-2">
                    Optimization Steps
                  </h4>
                  <div className="space-y-2">
                    {deepAnalysisMutation.data.optimization_steps.map((step, i) => (
                      <div key={i} className="flex items-start gap-2 p-2 bg-gray-50 dark:bg-neutral-900 rounded">
                        <span className="flex-shrink-0 w-6 h-6 flex items-center justify-center bg-purple-100 dark:bg-purple-900 text-purple-600 dark:text-purple-400 rounded-full text-xs font-bold">
                          {step.step}
                        </span>
                        <div className="flex-1">
                          <div className="text-xs font-medium text-gray-800 dark:text-gray-200">{step.action}</div>
                          <div className="text-[10px] text-gray-500">{step.reason}</div>
                        </div>
                        <span className={`px-2 py-0.5 text-[10px] rounded ${
                          step.impact === 'high' ? 'bg-red-100 text-red-700' :
                          step.impact === 'medium' ? 'bg-yellow-100 text-yellow-700' :
                          'bg-green-100 text-green-700'
                        }`}>
                          {step.impact}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Rewrite Options */}
              {deepAnalysisMutation.data.rewrite_options?.length > 0 && (
                <div className="p-3 bg-purple-50 dark:bg-purple-900/20 border border-purple-200 dark:border-purple-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-purple-800 dark:text-purple-300 mb-2 flex items-center gap-1">
                    <Code className="h-4 w-4" />
                    Query Rewrite Options
                  </h4>
                  {deepAnalysisMutation.data.rewrite_options.map((opt, i) => (
                    <div key={i} className="mb-3 last:mb-0">
                      <div className="text-xs font-medium text-purple-700 dark:text-purple-400 mb-1">
                        Option {i + 1}: {opt.option}
                      </div>
                      <pre className="text-[10px] bg-white dark:bg-neutral-800 p-2 rounded font-mono overflow-x-auto">
                        {opt.query}
                      </pre>
                      <div className="text-[10px] text-gray-500 mt-1">Trade-off: {opt.trade_off}</div>
                    </div>
                  ))}
                </div>
              )}

              {/* Index Recommendations */}
              {deepAnalysisMutation.data.index_recommendations?.length > 0 && (
                <div className="p-3 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-blue-800 dark:text-blue-300 mb-2 flex items-center gap-1">
                    <Database className="h-4 w-4" />
                    Index Recommendations
                  </h4>
                  {deepAnalysisMutation.data.index_recommendations.map((idx, i) => (
                    <div key={i} className="mb-2 last:mb-0 p-2 bg-white dark:bg-neutral-800 rounded">
                      <code className="text-[10px] font-mono text-blue-700 dark:text-blue-400 block mb-1">
                        {idx.index}
                      </code>
                      <div className="text-[10px] text-gray-600 dark:text-gray-400">
                        <strong>Reason:</strong> {idx.reason}
                      </div>
                      <div className="text-[10px] text-gray-600 dark:text-gray-400">
                        <strong>Impact:</strong> {idx.impact}
                      </div>
                      <button
                        onClick={() => copyToClipboard(idx.index)}
                        className="mt-1 text-[10px] text-blue-600 hover:text-blue-800 flex items-center gap-1"
                      >
                        <Copy className="h-3 w-3" /> Copy
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {/* Estimated Improvements */}
              {Object.keys(deepAnalysisMutation.data.estimated_improvements || {}).length > 0 && (
                <div className="p-3 bg-green-50 dark:bg-green-900/20 border border-green-200 dark:border-green-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-green-800 dark:text-green-300 mb-2 flex items-center gap-1">
                    <TrendingUp className="h-4 w-4" />
                    Estimated Improvements
                  </h4>
                  <div className="grid grid-cols-3 gap-2">
                    {Object.entries(deepAnalysisMutation.data.estimated_improvements).map(([key, value]) => (
                      <div key={key} className="text-center p-2 bg-white dark:bg-neutral-800 rounded">
                        <div className="text-xs text-gray-500 capitalize">{key.replace(/_/g, ' ')}</div>
                        <div className="text-sm font-bold text-green-600">{value}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Warnings */}
              {deepAnalysisMutation.data.warnings?.length > 0 && (
                <div className="p-3 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
                  <h4 className="text-sm font-semibold text-yellow-800 dark:text-yellow-300 mb-2">Warnings</h4>
                  <ul className="space-y-1">
                    {deepAnalysisMutation.data.warnings.map((w, i) => (
                      <li key={i} className="text-xs text-yellow-700 dark:text-yellow-400">⚠️ {w}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default QueryPerformanceAIPanel;
