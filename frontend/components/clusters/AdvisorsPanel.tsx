"use client";

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { FileText, AlertCircle, AlertTriangle, Info, RefreshCw, Loader2, CheckCircle2 } from 'lucide-react';
import clsx from 'clsx';
import { SmartIndexAdvisorPanel } from './SmartIndexAdvisorPanel';
import { QueryPerformanceAIPanel } from './QueryPerformanceAIPanel';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

interface AdvisorsPanelProps {
  clusterId: string;
  engine?: string;
}

interface AdvisorRecommendation {
  id: string;
  category: string;
  severity: 'critical' | 'warning' | 'info';
  title: string;
  summary: string;
  recommendation: string;
  impact: string;
  instance?: string;
  tags?: string[];
  evidence?: Array<{ label?: string; key?: string; value: string }>;
}

interface AdvisorsResponse {
  cluster_id: string;
  generated_at: string;
  total: number;
  severity_counts: {
    critical?: number;
    warning?: number;
    info?: number;
  };
  recommendations: AdvisorRecommendation[];
}

export function AdvisorsPanel({ clusterId, engine }: AdvisorsPanelProps) {
  const [severityFilter, setSeverityFilter] = useState<'all' | 'critical' | 'warning' | 'info'>('all');
  const { aiAllowed: aiEnabled } = useCompanyProfile();

  const {
    data: advisorsData,
    isLoading,
    error,
    refetch,
  } = useQuery<AdvisorsResponse>({
    queryKey: ['advisors', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/advisors`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch advisors');
      }
      return response.json();
    },
    retry: false,
  });

  const getSeverityIcon = (severity: string) => {
    switch (severity) {
      case 'critical':
        return <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />;
      case 'warning':
        return <AlertTriangle className="h-5 w-5 text-orange-600 dark:text-orange-400" />;
      case 'info':
        return <Info className="h-5 w-5 text-blue-600 dark:text-blue-400" />;
      default:
        return <Info className="h-5 w-5" />;
    }
  };

  const getSeverityColor = (severity: string) => {
    switch (severity) {
      case 'critical':
        return 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20';
      case 'warning':
        return 'border-orange-200 bg-orange-50 dark:border-orange-900 dark:bg-orange-950/20';
      case 'info':
        return 'border-blue-200 bg-blue-50 dark:border-blue-900 dark:bg-blue-950/20';
      default:
        return 'border-gray-200 bg-gray-50 dark:border-gray-800 dark:bg-gray-900/20';
    }
  };

  const filteredRecommendations = advisorsData?.recommendations?.filter((rec) => 
    severityFilter === 'all' || rec.severity === severityFilter
  ) || [];

  const severityCounts = advisorsData?.severity_counts || {};
  const engineLower = (engine || '').toLowerCase();
  const showSqlAdvisors =
    engineLower.includes('postgres') ||
    engineLower.includes('timescale') ||
    engineLower.includes('mysql') ||
    engineLower.includes('mariadb') ||
    engineLower.includes('percona') ||
    !engineLower; // default legacy path is SQL

  return (
    <div className="space-y-6">
      {/* Header with stats */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold text-gray-900 dark:text-white">Advisors</h2>
          <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
            Performance and configuration recommendations for your cluster
          </p>
        </div>
        <button
          onClick={() => refetch()}
          disabled={isLoading}
          className="flex items-center gap-2 px-4 py-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 disabled:opacity-50"
        >
          {isLoading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          <span className="text-sm">Refresh</span>
        </button>
      </div>

      {showSqlAdvisors && aiEnabled && (
        <>
          {/* Query Performance AI */}
          <div id="query-performance-ai-panel" className="rounded-xl border border-gray-200 bg-white p-6 dark:bg-neutral-900 dark:border-neutral-800">
            <QueryPerformanceAIPanel clusterId={clusterId} engine={engine} />
          </div>

          {/* Smart Index Advisor */}
          <div id="smart-index-advisor-panel">
            <SmartIndexAdvisorPanel clusterId={clusterId} />
          </div>
        </>
      )}
      {showSqlAdvisors && !aiEnabled && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/30 dark:text-amber-100">
          AI Assistant is not enabled for this tenant (license or AI token quota). Ask Tenant Admin to enable the <code>ai</code> feature or raise the AI token limit.
        </div>
      )}

      {/* Severity Stats */}
      {advisorsData && (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          <div className="rounded-xl border border-gray-200 bg-white p-4 dark:bg-neutral-900 dark:border-neutral-800">
            <div className="flex items-center gap-2 mb-2">
              <FileText className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
              <span className="text-sm font-medium text-gray-600 dark:text-neutral-400">Total</span>
            </div>
            <p className="text-2xl font-bold text-gray-900 dark:text-white">{advisorsData.total}</p>
          </div>
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
            <div className="flex items-center gap-2 mb-2">
              <AlertCircle className="h-4 w-4 text-red-600 dark:text-red-400" />
              <span className="text-sm font-medium text-red-700 dark:text-red-400">Critical</span>
            </div>
            <p className="text-2xl font-bold text-red-600 dark:text-red-400">{severityCounts.critical || 0}</p>
          </div>
          <div className="rounded-xl border border-orange-200 bg-orange-50 p-4 dark:border-orange-900 dark:bg-orange-950/20">
            <div className="flex items-center gap-2 mb-2">
              <AlertTriangle className="h-4 w-4 text-orange-600 dark:text-orange-400" />
              <span className="text-sm font-medium text-orange-700 dark:text-orange-400">Warning</span>
            </div>
            <p className="text-2xl font-bold text-orange-600 dark:text-orange-400">{severityCounts.warning || 0}</p>
          </div>
          <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
            <div className="flex items-center gap-2 mb-2">
              <Info className="h-4 w-4 text-blue-600 dark:text-blue-400" />
              <span className="text-sm font-medium text-blue-700 dark:text-blue-400">Info</span>
            </div>
            <p className="text-2xl font-bold text-blue-600 dark:text-blue-400">{severityCounts.info || 0}</p>
          </div>
        </div>
      )}

      {/* Filters */}
      {advisorsData && advisorsData.total > 0 && (
        <div className="flex items-center gap-2">
          <span className="text-sm text-gray-600 dark:text-neutral-400">Filter by severity:</span>
          <select
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value as any)}
            className="px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white"
          >
            <option value="all">All</option>
            <option value="critical">Critical</option>
            <option value="warning">Warning</option>
            <option value="info">Info</option>
          </select>
        </div>
      )}

      {/* Content */}
      {isLoading ? (
        <div className="flex items-center justify-center h-64">
          <Loader2 className="h-8 w-8 animate-spin text-purple-600" />
        </div>
      ) : error ? (
        <div className="rounded-xl border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
          <div className="flex items-start gap-3">
            <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
            <div>
              <h3 className="font-semibold text-red-900 dark:text-red-300 mb-1">Failed to load advisors</h3>
              <p className="text-sm text-red-700 dark:text-red-400">
                {error instanceof Error ? error.message : 'Unknown error occurred'}
              </p>
            </div>
          </div>
        </div>
      ) : filteredRecommendations.length === 0 ? (
        <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
          <CheckCircle2 className="h-12 w-12 mb-4 opacity-50" />
          <p className="text-lg font-medium">No recommendations found</p>
          <p className="text-sm mt-1">
            {severityFilter !== 'all' 
              ? `No ${severityFilter} recommendations available`
              : 'Your cluster is performing well!'}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {filteredRecommendations.map((rec) => (
            <div
              key={rec.id}
              className={clsx(
                'rounded-xl border p-6 shadow-sm',
                getSeverityColor(rec.severity)
              )}
            >
              <div className="flex items-start gap-3">
                <div className="flex-shrink-0 mt-0.5">
                  {getSeverityIcon(rec.severity)}
                </div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-start justify-between gap-4 mb-2">
                    <div>
                      <h3 className="font-semibold text-gray-900 dark:text-white mb-1">
                        {rec.title}
                      </h3>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="px-2 py-0.5 text-xs font-medium rounded bg-gray-200 text-gray-700 dark:bg-gray-700 dark:text-gray-300">
                          {rec.category}
                        </span>
                        {rec.instance && (
                          <span className="px-2 py-0.5 text-xs font-medium rounded bg-gray-200 text-gray-700 dark:bg-gray-700 dark:text-gray-300">
                            {rec.instance}
                          </span>
                        )}
                        {rec.tags?.map((tag, idx) => (
                          <span
                            key={idx}
                            className="px-2 py-0.5 text-xs font-medium rounded bg-gray-200 text-gray-700 dark:bg-gray-700 dark:text-gray-300"
                          >
                            {tag}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>
                  
                  <p className="text-sm text-gray-700 dark:text-neutral-300 mb-3">
                    {rec.summary}
                  </p>

                  {rec.impact && (
                    <div className="mb-3 p-3 bg-white/50 dark:bg-black/20 rounded-lg">
                      <p className="text-xs font-semibold text-gray-600 dark:text-neutral-400 mb-1">Impact:</p>
                      <p className="text-sm text-gray-700 dark:text-neutral-300">{rec.impact}</p>
                    </div>
                  )}

                  {rec.recommendation && (
                    <div className="mb-3 p-3 bg-white/50 dark:bg-black/20 rounded-lg">
                      <p className="text-xs font-semibold text-gray-600 dark:text-neutral-400 mb-1">Recommendation:</p>
                      <p className="text-sm text-gray-700 dark:text-neutral-300">{rec.recommendation}</p>
                    </div>
                  )}

                  {rec.evidence && rec.evidence.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-gray-200 dark:border-neutral-700">
                      <p className="text-xs font-semibold text-gray-600 dark:text-neutral-400 mb-2">Evidence:</p>
                      <div className="space-y-1">
                        {rec.evidence.map((ev, idx) => (
                          <div key={idx} className="text-xs text-gray-600 dark:text-neutral-400">
                            <span className="font-medium">{ev.label || ev.key}:</span> {ev.value}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {advisorsData && (
        <div className="text-xs text-gray-500 dark:text-neutral-400 text-center">
          Generated at: {new Date(advisorsData.generated_at).toLocaleString()}
        </div>
      )}
    </div>
  );
}








