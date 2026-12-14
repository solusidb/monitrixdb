"use client";

import React, { useState, useMemo } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { AlertTriangle, Info, RefreshCw, Sparkles, CheckCircle2, ArrowRight, Lightbulb, ListChecks, BookOpen } from 'lucide-react';
import clsx from 'clsx';
import { ChangePlanModal } from './ChangePlanModal';

type MySQLAiTopic = 'performance' | 'connections' | 'replication' | 'backup' | 'monitoring';

interface MySQLAiResponse {
  success: boolean;
  topic: string;
  cluster_id?: string | null;
  cluster_name?: string | null;
  engine?: string | null;
  version?: string | null;
  generated_at?: string | null;
  recommendations?: string;
  model?: string | null;
  usage?: any;
  error?: string;
  cached?: boolean;
}

interface MySQLAIRecommendationsPanelProps {
  clusterId: string;
}

interface ParsedSection {
  title: string;
  content: string[];
}

function splitMySQLAiSections(markdown: string): {
  summary: string;
  actionItems: string;
  howTo: string;
} {
  if (!markdown) {
    return { summary: '', actionItems: '', howTo: '' };
  }

  const lines = markdown.split('\n');
  let current: 'summary' | 'action' | 'how' = 'summary';
  const summaryLines: string[] = [];
  const actionLines: string[] = [];
  const howLines: string[] = [];

  for (const raw of lines) {
    const line = raw ?? '';
    const trimmed = line.trim();

    // Handle both old and new header formats
    if (trimmed.startsWith('### Action Items') || 
        trimmed.includes('Action Items') ||
        trimmed.includes('✅ Action Items')) {
      current = 'action';
      continue;
    }

    if (trimmed.startsWith('### How to Execute') || 
        trimmed.startsWith('### How to Apply') ||
        trimmed.includes('🖥️ How to') ||
        trimmed.includes('dbOne Implementation')) {
      current = 'how';
      continue;
    }

    if (current === 'summary') {
      summaryLines.push(line);
    } else if (current === 'action') {
      actionLines.push(line);
    } else {
      howLines.push(line);
    }
  }

  return {
    summary: summaryLines.join('\n').trim(),
    actionItems: actionLines.join('\n').trim(),
    howTo: howLines.join('\n').trim(),
  };
}

// Custom components for ReactMarkdown with proper table styling
const markdownComponents = {
  table: ({ children }: { children: React.ReactNode }) => (
    <div className="my-4 overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-700">
      <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
        {children}
      </table>
    </div>
  ),
  thead: ({ children }: { children: React.ReactNode }) => (
    <thead className="bg-gray-50 dark:bg-neutral-800">
      {children}
    </thead>
  ),
  tbody: ({ children }: { children: React.ReactNode }) => (
    <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
      {children}
    </tbody>
  ),
  tr: ({ children }: { children: React.ReactNode }) => (
    <tr className="hover:bg-gray-50 dark:hover:bg-neutral-800/50">
      {children}
    </tr>
  ),
  th: ({ children }: { children: React.ReactNode }) => (
    <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-600 dark:text-neutral-300">
      {children}
    </th>
  ),
  td: ({ children }: { children: React.ReactNode }) => (
    <td className="px-4 py-3 text-sm text-gray-700 dark:text-neutral-300">
      {children}
    </td>
  ),
  blockquote: ({ children }: { children: React.ReactNode }) => (
    <blockquote className="my-3 border-l-4 border-violet-400 bg-violet-50 py-3 pl-4 pr-3 rounded-r-lg dark:border-violet-600 dark:bg-violet-950/30">
      {children}
    </blockquote>
  ),
  h3: ({ children }: { children: React.ReactNode }) => (
    <h3 className="mt-5 mb-3 text-base font-bold text-gray-900 dark:text-neutral-100 flex items-center gap-2">
      {children}
    </h3>
  ),
  h4: ({ children }: { children: React.ReactNode }) => (
    <h4 className="mt-4 mb-2 text-sm font-semibold text-gray-800 dark:text-neutral-200">
      {children}
    </h4>
  ),
  hr: () => (
    <hr className="my-5 border-gray-200 dark:border-neutral-700" />
  ),
  ul: ({ children }: { children: React.ReactNode }) => (
    <ul className="my-3 space-y-2">
      {children}
    </ul>
  ),
  ol: ({ children }: { children: React.ReactNode }) => (
    <ol className="my-3 space-y-2 list-decimal list-inside">
      {children}
    </ol>
  ),
  li: ({ children }: { children: React.ReactNode }) => (
    <li className="text-sm text-gray-700 dark:text-neutral-300 flex items-start gap-2">
      <span className="mt-1.5 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-violet-500"></span>
      <span className="flex-1">{children}</span>
    </li>
  ),
  p: ({ children }: { children: React.ReactNode }) => (
    <p className="my-2 text-sm leading-relaxed text-gray-700 dark:text-neutral-300">
      {children}
    </p>
  ),
  strong: ({ children }: { children: React.ReactNode }) => (
    <strong className="font-semibold text-gray-900 dark:text-neutral-100">
      {children}
    </strong>
  ),
  code: ({ children }: { children: React.ReactNode }) => (
    <code className="rounded bg-gray-100 px-1.5 py-0.5 font-mono text-xs text-violet-700 dark:bg-neutral-800 dark:text-violet-300">
      {children}
    </code>
  ),
};

// Parse overview into structured sections
function parseOverview(text: string): ParsedSection[] {
  if (!text) return [];
  
  const sections: ParsedSection[] = [];
  const lines = text.split('\n');
  let currentTitle = 'Overview';
  let currentContent: string[] = [];
  
  for (const line of lines) {
    const trimmed = line.trim();
    
    // Check for section headers (## or ###)
    if (trimmed.startsWith('## ') || trimmed.startsWith('### ')) {
      // Save previous section if it has content
      if (currentContent.length > 0) {
        sections.push({ title: currentTitle, content: currentContent });
      }
      currentTitle = trimmed.replace(/^#+\s*/, '');
      currentContent = [];
    } else if (trimmed) {
      currentContent.push(trimmed);
    }
  }
  
  // Save last section
  if (currentContent.length > 0) {
    sections.push({ title: currentTitle, content: currentContent });
  }
  
  return sections;
}

// Parse action items into a list
function parseActionItems(text: string): string[] {
  if (!text) return [];
  
  const items: string[] = [];
  const lines = text.split('\n');
  
  for (const line of lines) {
    const trimmed = line.trim();
    // Match bullet points, checkboxes, or numbered items
    if (trimmed.match(/^[-*•]\s*\[?\s*\]?\s*(.+)/) || trimmed.match(/^\d+\.\s*\[?\s*\]?\s*(.+)/)) {
      const content = trimmed
        .replace(/^[-*•]\s*\[?\s*\]?\s*/, '')
        .replace(/^\d+\.\s*\[?\s*\]?\s*/, '')
        .trim();
      if (content) {
        items.push(content);
      }
    } else if (trimmed && !trimmed.startsWith('#')) {
      // Non-list paragraph content
      items.push(trimmed);
    }
  }
  
  return items;
}

// Parse how-to into steps
function parseHowTo(text: string): string[] {
  if (!text) return [];
  
  const steps: string[] = [];
  const lines = text.split('\n');
  
  for (const line of lines) {
    const trimmed = line.trim();
    if (trimmed && !trimmed.startsWith('#')) {
      steps.push(trimmed);
    }
  }
  
  return steps;
}

export function MySQLAIRecommendationsPanel({ clusterId }: MySQLAIRecommendationsPanelProps) {
  const [topic, setTopic] = useState<MySQLAiTopic>('performance');
  const router = useRouter();
  const [changePlanOpen, setChangePlanOpen] = useState(false);

  const {
    data,
    isLoading,
    error,
    refetch,
    isFetching,
  } = useQuery<MySQLAiResponse>({
    queryKey: ['mysql-ai-recommendations', clusterId, topic],
    queryFn: async () => {
      const params = new URLSearchParams({ topic });
      const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
      const orgId =
        typeof window !== 'undefined'
          ? localStorage.getItem('activeOrganizationId') || localStorage.getItem('organizationId')
          : null;
      const headers: Record<string, string> = { Accept: 'application/json' };
      if (token) headers.Authorization = `Bearer ${token}`;
      if (orgId) headers['X-Organization-Id'] = orgId;

      // Same-origin Next proxy (forwards JWT) — avoids CORS + ENABLE_AUTH 401
      const response = await fetch(
        `/api/clusters/${clusterId}/mysql/ai/recommendations?${params.toString()}`,
        {
          method: 'GET',
          headers,
          cache: 'no-store',
        },
      );

      if (!response.ok) {
        let detail = `Failed to fetch MySQL AI recommendations (${response.status})`;
        try {
          const err = await response.json();
          detail = err.detail || err.message || detail;
        } catch {
          // ignore JSON parse error
        }
        throw new Error(detail);
      }

      return response.json();
    },
  });

  const activeTopicLabel = (() => {
    switch (topic) {
      case 'performance':
        return 'Performance';
      case 'connections':
        return 'Connections';
      case 'replication':
        return 'Replication';
      case 'backup':
        return 'Backup';
      case 'monitoring':
        return 'Monitoring';
      default:
        return topic;
    }
  })();

  const tabs: { id: MySQLAiTopic; label: string; description: string }[] = [
    {
      id: 'performance',
      label: 'Performance',
      description: 'InnoDB buffer pool, query optimization, slow queries, and index tuning',
    },
    {
      id: 'connections',
      label: 'Connections',
      description: 'max_connections, thread pool, ProxySQL, and connection management',
    },
    {
      id: 'replication',
      label: 'Replication',
      description: 'Replication lag, GTID, parallel replication, and replica health',
    },
    {
      id: 'backup',
      label: 'Backup',
      description: 'Backup frequency, retention, mysqldump/xtrabackup, and restore readiness',
    },
    {
      id: 'monitoring',
      label: 'Monitoring',
      description: 'End-to-end health: CPU, IO, InnoDB metrics, slow queries, and replication status',
    },
  ];

  // Parse data - MUST be before any conditional returns (React hooks rule)
  const recommendations = data?.recommendations || '';
  const { summary, actionItems, howTo } = splitMySQLAiSections(recommendations);
  const hasStructuredSections = !!(actionItems || howTo);

  // Parse sections for better display
  const overviewSections = useMemo(() => parseOverview(summary), [summary]);
  const actionItemsList = useMemo(() => parseActionItems(actionItems), [actionItems]);
  const howToSteps = useMemo(() => parseHowTo(howTo), [howTo]);

  const handleOpenTab = (tab: string) => {
    if (!clusterId) return;
    router.push(`/clusters/${clusterId}?tab=${encodeURIComponent(tab)}`);
  };

  if (isLoading && !data) {
    return (
      <div className="mt-6 rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-3">
          <RefreshCw className="h-5 w-5 animate-spin text-orange-600 dark:text-orange-400" />
          <div>
            <p className="text-sm font-medium text-gray-900 dark:text-white">
              Loading MySQL AI recommendations...
            </p>
            <p className="text-xs text-gray-500 dark:text-neutral-400">
              Analyzing cluster metrics and configuration. This may take a few seconds.
            </p>
          </div>
        </div>
      </div>
    );
  }

  if (error || (data && data.success === false && data.error)) {
    const message =
      error instanceof Error
        ? error.message
        : data?.error || 'Failed to load MySQL AI recommendations';

    return (
      <div className="mt-6 rounded-xl border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 text-red-600 dark:text-red-400" />
          <div className="flex-1">
            <p className="text-sm font-semibold text-red-800 dark:text-red-300">
              Failed to load MySQL AI recommendations
            </p>
            <p className="mt-1 text-xs text-red-700 dark:text-red-400">{message}</p>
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
    );
  }

  return (
    <div className="mt-6 rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
      {/* Header */}
      <div className="flex items-center justify-between gap-4 border-b border-gray-100 px-6 py-4 dark:border-neutral-800">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-orange-500 to-amber-600 shadow-lg shadow-orange-500/20">
            <Sparkles className="h-5 w-5 text-white" />
          </div>
          <div>
            <h3 className="text-base font-semibold text-gray-900 dark:text-white">
              AI Recommendations (MySQL)
            </h3>
            <p className="text-xs text-gray-500 dark:text-neutral-400">
              Model-assisted tuning for performance, connections, replication, and backup hygiene.
            </p>
          </div>
        </div>
        <button
          onClick={() => refetch()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs font-medium text-gray-700 shadow-sm transition-all hover:bg-gray-50 hover:shadow dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
        >
          <RefreshCw className={clsx('h-3.5 w-3.5', isFetching && 'animate-spin')} />
          Refresh
        </button>
      </div>

      {/* Topic Tabs */}
      <div className="border-b border-gray-100 px-6 py-3 dark:border-neutral-800">
        <nav className="flex flex-wrap gap-1">
          {tabs.map((t) => (
            <button
              key={t.id}
              onClick={() => setTopic(t.id)}
              className={clsx(
                'flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium transition-all',
                topic === t.id
                  ? 'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-300'
                  : 'text-gray-500 hover:bg-gray-100 hover:text-gray-700 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-neutral-200'
              )}
            >
              <Info className="h-3.5 w-3.5" />
              {t.label}
            </button>
          ))}
        </nav>
        <p className="mt-2 text-xs text-gray-500 dark:text-neutral-400">
          {tabs.find((t) => t.id === topic)?.description}
        </p>
      </div>

      {/* Content */}
      <div className="p-6">
        {/* Meta bar */}
        {data?.generated_at && (
          <div className="mb-5 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-gray-50 px-4 py-2.5 dark:bg-neutral-800/60">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-xs font-medium text-gray-600 dark:text-neutral-300">
                Snapshot:
              </span>
              <span className="rounded bg-white px-2 py-0.5 font-mono text-xs text-gray-700 shadow-sm dark:bg-neutral-700 dark:text-neutral-200">
                {new Date(data.generated_at).toLocaleString()}
              </span>
              {data.cached && (
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-700 dark:bg-amber-900/30 dark:text-amber-300">
                  Cached
                </span>
              )}
            </div>
            {data.model && (
              <span className="text-xs text-gray-500 dark:text-neutral-500">
                Model: <code className="rounded bg-gray-200 px-1.5 py-0.5 text-[10px] dark:bg-neutral-700">{data.model}</code>
              </span>
            )}
          </div>
        )}

        {/* Body */}
        {!recommendations ? (
          <div className="flex items-center justify-center py-8 text-sm text-gray-500 dark:text-neutral-400">
            <Lightbulb className="mr-2 h-5 w-5 opacity-50" />
            No recommendations available yet for this topic.
          </div>
        ) : hasStructuredSections ? (
          <div className="space-y-6">
            {/* Overview Section - Always use ReactMarkdown */}
            {summary && (
              <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-gray-50 to-white p-5 dark:border-neutral-800 dark:from-neutral-900 dark:to-neutral-900/60">
                <div className="max-w-none">
                  <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                    {summary}
                  </ReactMarkdown>
                </div>
              </div>
            )}

            {/* Action Items + How to Execute */}
            <div className="grid gap-5 lg:grid-cols-2">
              {/* Action Items */}
              {actionItems && (
                <div className="rounded-xl border border-orange-200 bg-gradient-to-br from-orange-50 to-amber-50/50 p-5 dark:border-orange-900/50 dark:from-orange-950/20 dark:to-amber-950/10">
                  <div className="mb-4 flex items-center gap-2">
                    <ListChecks className="h-4 w-4 text-orange-600 dark:text-orange-400" />
                    <h4 className="text-xs font-bold uppercase tracking-wider text-orange-700 dark:text-orange-300">
                      Action Items
                    </h4>
                  </div>
                  
                  <div className="max-w-none">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                      {actionItems}
                    </ReactMarkdown>
                  </div>
                  
                  <div className="mt-5 flex items-center gap-3 border-t border-orange-200 pt-4 dark:border-orange-900/50">
                    <button
                      type="button"
                      onClick={() => setChangePlanOpen(true)}
                      className="inline-flex items-center gap-2 rounded-lg bg-gradient-to-r from-orange-600 to-amber-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-orange-500/25 transition-all hover:shadow-xl hover:shadow-orange-500/30"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      Create Change Plan
                    </button>
                    <span className="text-xs text-orange-700/70 dark:text-orange-300/70">
                      Track changes with checks & rollback
                    </span>
                  </div>
                </div>
              )}

              {/* How to Execute */}
              {howTo && (
                <div className="rounded-xl border border-emerald-200 bg-gradient-to-br from-emerald-50 to-teal-50/50 p-5 dark:border-emerald-900/50 dark:from-emerald-950/20 dark:to-teal-950/10">
                  <div className="mb-4 flex items-center gap-2">
                    <BookOpen className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                    <h4 className="text-xs font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-300">
                      How to Execute in dbOne
                    </h4>
                  </div>
                  
                  <div className="max-w-none">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                      {howTo}
                    </ReactMarkdown>
                  </div>
                  
                  <div className="mt-5 flex flex-wrap gap-2 border-t border-emerald-200 pt-4 dark:border-emerald-900/50">
                    {(topic === 'performance' || topic === 'monitoring') && (
                      <button
                        type="button"
                        onClick={() => handleOpenTab('performance')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-xs font-medium text-emerald-700 shadow-sm transition-all hover:bg-emerald-50 hover:shadow dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-300 dark:hover:bg-neutral-800"
                      >
                        Open Performance
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    )}
                    {topic === 'connections' && (
                      <button
                        type="button"
                        onClick={() => handleOpenTab('manage')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-xs font-medium text-emerald-700 shadow-sm transition-all hover:bg-emerald-50 hover:shadow dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-300 dark:hover:bg-neutral-800"
                      >
                        Open Manage
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    )}
                    {topic === 'replication' && (
                      <button
                        type="button"
                        onClick={() => handleOpenTab('manage')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-xs font-medium text-emerald-700 shadow-sm transition-all hover:bg-emerald-50 hover:shadow dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-300 dark:hover:bg-neutral-800"
                      >
                        Open Replication
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    )}
                    {topic === 'backup' && (
                      <button
                        type="button"
                        onClick={() => handleOpenTab('backups')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-xs font-medium text-emerald-700 shadow-sm transition-all hover:bg-emerald-50 hover:shadow dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-300 dark:hover:bg-neutral-800"
                      >
                        Open Backups
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    )}
                    {topic === 'monitoring' && (
                      <button
                        type="button"
                        onClick={() => handleOpenTab('dashboards')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-xs font-medium text-emerald-700 shadow-sm transition-all hover:bg-emerald-50 hover:shadow dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-300 dark:hover:bg-neutral-800"
                      >
                        Open Dashboards
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>

            {/* Footer Note */}
            <div className="flex items-center gap-2 rounded-lg bg-amber-50 px-4 py-3 dark:bg-amber-950/20">
              <AlertTriangle className="h-4 w-4 flex-shrink-0 text-amber-600 dark:text-amber-400" />
              <p className="text-xs text-amber-800 dark:text-amber-300">
                <strong>Note:</strong> These are AI-generated recommendations. Review them carefully before applying changes in production.
              </p>
            </div>
          </div>
        ) : (
          <div className="rounded-xl border border-gray-200 bg-gray-50/70 p-5 dark:border-neutral-800 dark:bg-neutral-900/40">
            <div className="max-w-none">
              <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                {recommendations}
              </ReactMarkdown>
            </div>
            <div className="mt-4 flex items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 dark:bg-amber-950/20">
              <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" />
              <p className="text-xs text-amber-800 dark:text-amber-300">
                These are AI-generated recommendations. Review them before applying changes.
              </p>
            </div>
          </div>
        )}
      </div>
      
      <ChangePlanModal
        clusterId={clusterId}
        open={changePlanOpen}
        onClose={() => setChangePlanOpen(false)}
        defaultTitle={`AI plan: ${activeTopicLabel} tuning`}
        defaultDescription={summary || recommendations}
        defaultScope={{
          engine: 'mysql',
          topic,
        }}
        defaultSource={{
          origin_panel: 'mysql_ai',
          ai_summary: summary || recommendations?.slice(0, 500),
        }}
      />
    </div>
  );
}
