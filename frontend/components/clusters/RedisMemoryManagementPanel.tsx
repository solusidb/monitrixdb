"use client";

import React, { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  MemoryStick, RefreshCw, TrendingUp, TrendingDown, AlertTriangle,
  CheckCircle2, Info, Settings, BarChart3, Search, Filter,
  Database, Key, Zap, Activity, Shield
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

import ReactMarkdown from 'react-markdown';
import { ChangePlanModal } from './ChangePlanModal';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

const CONTROL_PLANE_URL = process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || '';

interface MemoryStats {
  memory: {
    used_memory: number;
    used_memory_human: string;
    maxmemory: number;
    maxmemory_human: string;
    usage_percent: number;
    maxmemory_policy: string;
  };
  fragmentation: {
    mem_fragmentation_ratio: number;
    mem_fragmentation_bytes: number;
    mem_fragmentation_bytes_human: string;
  };
  evictions: {
    evicted_keys: number;
  };
  databases: Record<string, any>;
}

export function RedisMemoryManagementPanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const { aiAllowed } = useCompanyProfile();
  const [activeTab, setActiveTab] = useState<'overview' | 'by-pattern' | 'recommendations' | 'fragmentation' | 'evictions'>('overview');
  const [pattern, setPattern] = useState('*');
  const [patternLimit, setPatternLimit] = useState(100);
  const router = useRouter();
  const [changePlanOpen, setChangePlanOpen] = useState(false);

  const parseAiSections = (text: string) => {
    const sections: Record<string, string[]> = {
      summary: [],
      recommendations: [],
      actions: [],
      howto: [],
    };
    let current: keyof typeof sections | null = null;

    text.split('\n').forEach((rawLine) => {
      const line = rawLine.trim();
      if (!line) return;

      // Normalized heading without leading markdown hashes
      const normalized = line.replace(/^#+\s*/, '').trim().toLowerCase();

      if (normalized === 'current state summary') {
        current = 'summary';
        return;
      }
      if (normalized === 'recommendations') {
        current = 'recommendations';
        return;
      }
      if (normalized === 'action items') {
        current = 'actions';
        return;
      }
      if (normalized === 'how to execute in dbone dashboard') {
        current = 'howto';
        return;
      }
      if (!current) {
        // Ignore lines before a known section title
        return;
      }
      sections[current].push(rawLine);
    });

    // Normalize action items: ensure markdown checkboxes
    const normalizeActions = (lines: string[]) =>
      lines.map((l) => {
        const trimmed = l.trim();
        if (/^\[ \]/.test(trimmed)) {
          return `- ${trimmed}`;
        }
        if (/^- \[ \]/.test(trimmed)) {
          return trimmed;
        }
        return trimmed ? `- ${trimmed}` : '';
      });

    return {
      summary: sections.summary.join('\n'),
      recommendations: sections.recommendations.join('\n'),
      actions: normalizeActions(sections.actions).join('\n'),
      howto: sections.howto.join('\n'),
    };
  };

  const renderAiRecommendationsText = (text: string) => {
    const lines = text.split('\n');
    return (
      <div className="space-y-2 text-sm text-gray-800 dark:text-neutral-200">
        {lines.map((line, idx) => {
          const trimmed = line.trim();
          if (!trimmed) {
            return <div key={idx} className="h-1" />;
          }

          // Headings (### ...)
          if (trimmed.startsWith('### ')) {
            return (
              <h4
                key={idx}
                className="mt-4 text-sm font-semibold text-gray-900 dark:text-white border-b border-gray-200 pb-1 dark:border-neutral-700"
              >
                {trimmed.replace(/^###\s*/, '')}
              </h4>
            );
          }

          // Checklist items: - [ ]
          if (trimmed.startsWith('- [ ]')) {
            const label = trimmed.replace(/^-\s*\[\s*\]\s*/, '');
            return (
              <div key={idx} className="flex items-start gap-2">
                <div className="mt-0.5 h-3 w-3 rounded border border-gray-400 dark:border-neutral-500" />
                <p className="flex-1">{label}</p>
              </div>
            );
          }

          // Bullets: - ...
          if (trimmed.startsWith('- ')) {
            return (
              <p key={idx} className="pl-4">
                • {trimmed.slice(2)}
              </p>
            );
          }

          // Numbered steps: 1. ...
          if (/^\d+\.\s+/.test(trimmed)) {
            return (
              <p key={idx} className="pl-4">
                {trimmed}
              </p>
            );
          }

          // Default paragraph
          return (
            <p key={idx}>
              {trimmed}
            </p>
          );
        })}
      </div>
    );
  };

  // Fetch memory stats
  const { data: memoryStats, isLoading: statsLoading, refetch: refetchStats, error: statsError } = useQuery({
    queryKey: ['redis-memory-stats', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/memory/stats`);
      if (!response.ok) {
        const error = await response.json().catch(() => ({ detail: `HTTP ${response.status}: ${response.statusText}` }));
        const errorMsg = error.detail || error.message || `Failed to fetch memory stats (${response.status})`;
        console.error('Memory stats fetch error:', error);
        throw new Error(errorMsg);
      }
      return response.json() as Promise<MemoryStats>;
    },
    refetchInterval: 30000, // Refresh every 30 seconds
    retry: 2,
  });

  // Fetch memory usage (simplified)
  const { data: memoryUsage } = useQuery({
    queryKey: ['redis-memory-usage', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/memory/usage`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch memory usage');
      }
      return response.json();
    },
  });

  // Fetch memory by pattern
  const { data: patternData, isLoading: patternLoading } = useQuery({
    queryKey: ['redis-memory-pattern', clusterId, pattern, patternLimit],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/memory/by-pattern`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pattern, limit: patternLimit, samples: 5 }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to analyze memory by pattern');
      }
      return response.json();
    },
    enabled: activeTab === 'by-pattern',
  });

  // Fetch recommendations (prefer direct backend call using CONTROL_PLANE_URL)
  const { data: recommendationsData, isLoading: recommendationsLoading } = useQuery({
    queryKey: ['redis-memory-recommendations', clusterId],
    queryFn: async () => {
      const backendUrl = CONTROL_PLANE_URL
        ? `${CONTROL_PLANE_URL}/clusters/${clusterId}/redis/ai/recommendations?topic=memory`
        : `/api/clusters/${clusterId}/redis/memory/recommendations`;

      const response = await fetch(backendUrl);
      if (!response.ok) {
        let errorDetail = `Failed to fetch recommendations (${response.status})`;
        try {
        const error = await response.json();
          errorDetail = error.detail || error.message || errorDetail;
        } catch {
          // ignore JSON parse error
        }
        throw new Error(errorDetail);
      }
      return response.json();
    },
    enabled: activeTab === 'recommendations' && aiAllowed,
  });

  // Fetch fragmentation
  const { data: fragmentationData, isLoading: fragmentationLoading } = useQuery({
    queryKey: ['redis-memory-fragmentation', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/memory/fragmentation`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch fragmentation data');
      }
      return response.json();
    },
    enabled: activeTab === 'fragmentation',
  });

  // Fetch evictions
  const { data: evictionsData, isLoading: evictionsLoading } = useQuery({
    queryKey: ['redis-memory-evictions', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/memory/evictions`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch eviction data');
      }
      return response.json();
    },
    enabled: activeTab === 'evictions',
  });

  const handleOpenTab = (tab: string) => {
    if (!clusterId) return;
    router.push(`/clusters/${clusterId}?tab=${encodeURIComponent(tab)}`);
  };

  // Update memory policy
  const updatePolicyMutation = useMutation({
    mutationFn: async ({ policy, rewrite }: { policy: string; rewrite: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/memory/policy`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ policy, rewrite }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to update memory policy');
      }
      return response.json();
    },
    onSuccess: () => {
      toast.success('Memory policy updated successfully');
      // Refresh memory statistics so the updated policy is reflected in the UI
      queryClient.invalidateQueries({ queryKey: ['redis-memory-stats', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to update memory policy');
    },
  });

  const formatBytes = (bytes: number) => {
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
  };

  const getUsageColor = (percent: number) => {
    if (percent >= 90) return 'text-red-600 dark:text-red-400';
    if (percent >= 75) return 'text-orange-600 dark:text-orange-400';
    if (percent >= 50) return 'text-yellow-600 dark:text-yellow-400';
    return 'text-green-600 dark:text-green-400';
  };

  const getFragmentationColor = (ratio: number) => {
    if (ratio < 1.0) return 'text-red-600 dark:text-red-400';
    if (ratio > 1.5) return 'text-orange-600 dark:text-orange-400';
    if (ratio > 1.2) return 'text-yellow-600 dark:text-yellow-400';
    return 'text-green-600 dark:text-green-400';
  };

  const tabs = [
    { id: 'overview', label: 'Overview', icon: BarChart3 },
    { id: 'by-pattern', label: 'By Pattern', icon: Search },
    { id: 'recommendations', label: 'Recommendations', icon: Info },
    { id: 'fragmentation', label: 'Fragmentation', icon: Activity },
    { id: 'evictions', label: 'Evictions', icon: AlertTriangle },
  ];

  if (statsLoading) {
    return (
      <div className="flex items-center justify-center p-12">
        <RefreshCw className="h-8 w-8 animate-spin text-blue-600" />
        <span className="ml-3 text-gray-600 dark:text-neutral-400">Loading memory statistics...</span>
      </div>
    );
  }

  if (statsError || !memoryStats) {
    const errorMessage = statsError instanceof Error ? statsError.message : 'Failed to load memory statistics';
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-6 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
          <div className="flex-1">
            <p className="text-sm font-semibold text-red-800 dark:text-red-300">Failed to load memory statistics</p>
            <p className="mt-1 text-xs text-red-700 dark:text-red-400">{errorMessage}</p>
            <button
              onClick={() => refetchStats()}
              className="mt-3 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
            >
              Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Memory Management</h3>
          <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
            Monitor and optimize Redis memory usage
          </p>
        </div>
        <button
          onClick={() => refetchStats()}
          className="flex items-center gap-2 rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-800">
        <nav className="-mb-px flex space-x-8">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as any)}
                className={clsx(
                  'flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium',
                  activeTab === tab.id
                    ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
                    : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:border-neutral-700 dark:hover:text-neutral-300'
                )}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Overview Tab */}
      {activeTab === 'overview' && (
        <div className="space-y-6">
          {/* Memory Usage Card */}
          <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center justify-between">
              <div>
                <h4 className="text-sm font-medium text-gray-600 dark:text-neutral-400">Memory Usage</h4>
                <p className={clsx("mt-2 text-3xl font-bold", getUsageColor(memoryStats.memory.usage_percent))}>
                  {memoryStats.memory.usage_percent.toFixed(1)}%
                </p>
                <p className="mt-1 text-sm text-gray-500 dark:text-neutral-500">
                  {memoryStats.memory.used_memory_human} / {memoryStats.memory.maxmemory_human}
                </p>
              </div>
              <div className="rounded-full bg-blue-100 p-4 dark:bg-blue-900/30">
                <MemoryStick className="h-8 w-8 text-blue-600 dark:text-blue-400" />
              </div>
            </div>
            <div className="mt-4">
              <div className="h-2 w-full overflow-hidden rounded-full bg-gray-200 dark:bg-neutral-700">
                <div
                  className={clsx(
                    "h-full transition-all",
                    memoryStats.memory.usage_percent >= 90 ? "bg-red-500" :
                    memoryStats.memory.usage_percent >= 75 ? "bg-orange-500" :
                    memoryStats.memory.usage_percent >= 50 ? "bg-yellow-500" : "bg-green-500"
                  )}
                  style={{ width: `${Math.min(memoryStats.memory.usage_percent, 100)}%` }}
                />
              </div>
            </div>
          </div>

          {/* Stats Grid */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">Fragmentation Ratio</p>
                  <p className={clsx("mt-1 text-2xl font-bold", getFragmentationColor(memoryStats.fragmentation.mem_fragmentation_ratio))}>
                    {memoryStats.fragmentation.mem_fragmentation_ratio.toFixed(2)}
                  </p>
                </div>
                <Activity className="h-6 w-6 text-gray-400" />
              </div>
            </div>

            <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">Evicted Keys</p>
                  <p className={clsx(
                    "mt-1 text-2xl font-bold",
                    memoryStats.evictions.evicted_keys > 0 ? "text-orange-600 dark:text-orange-400" : "text-green-600 dark:text-green-400"
                  )}>
                    {memoryStats.evictions.evicted_keys.toLocaleString()}
                  </p>
                </div>
                <AlertTriangle className="h-6 w-6 text-gray-400" />
              </div>
            </div>

            <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex items-center justify-between">
                <div>
                  <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">Eviction Policy</p>
                  <p className="mt-1 text-lg font-semibold text-gray-900 dark:text-white">
                    {memoryStats.memory.maxmemory_policy}
                  </p>
                </div>
                <Settings className="h-6 w-6 text-gray-400" />
              </div>
            </div>
          </div>

          {/* Per-Database Stats */}
          {Object.keys(memoryStats.databases).length > 0 && (
            <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
              <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">Memory Usage by Database</h4>
              <div className="space-y-3">
                {Object.entries(memoryStats.databases).map(([db, stats]: [string, any]) => (
                  <div key={db} className="flex items-center justify-between rounded-lg border border-gray-100 bg-gray-50 p-3 dark:border-neutral-800 dark:bg-neutral-800/50">
                    <div className="flex items-center gap-3">
                      <Database className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                      <div>
                        <p className="font-medium text-gray-900 dark:text-white">Database {db.replace('db', '')}</p>
                        <p className="text-xs text-gray-500 dark:text-neutral-400">
                          {stats.keys || 0} keys, {stats.expires || 0} with expiration
                        </p>
                      </div>
                    </div>
                    <div className="text-right">
                      <p className="text-sm font-semibold text-gray-900 dark:text-white">
                        {stats.avg_ttl ? `${Math.round(stats.avg_ttl / 1000)}s avg TTL` : 'No expiration'}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Policy Management */}
          <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Maxmemory Policy</h4>
                <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
                  Current policy: <span className="font-mono font-semibold">{memoryStats.memory.maxmemory_policy}</span>
                </p>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <select
                value={memoryStats.memory.maxmemory_policy}
                onChange={(e) => {
                  updatePolicyMutation.mutate({ policy: e.target.value, rewrite: false });
                }}
                className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                disabled={updatePolicyMutation.isPending}
              >
                <option value="noeviction">noeviction</option>
                <option value="allkeys-lru">allkeys-lru</option>
                <option value="volatile-lru">volatile-lru</option>
                <option value="allkeys-random">allkeys-random</option>
                <option value="volatile-random">volatile-random</option>
                <option value="volatile-ttl">volatile-ttl</option>
                <option value="volatile-lfu">volatile-lfu</option>
                <option value="allkeys-lfu">allkeys-lfu</option>
              </select>
              <button
                onClick={() => {
                  updatePolicyMutation.mutate({
                    policy: memoryStats.memory.maxmemory_policy,
                    rewrite: true
                  });
                }}
                className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
                disabled={updatePolicyMutation.isPending}
              >
                {updatePolicyMutation.isPending ? 'Saving...' : 'Save to Config File'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* By Pattern Tab */}
      {activeTab === 'by-pattern' && (
        <div className="space-y-6">
          <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center gap-4 mb-4">
              <div className="flex-1">
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Key Pattern
                </label>
                <input
                  type="text"
                  value={pattern}
                  onChange={(e) => setPattern(e.target.value)}
                  placeholder="e.g., user:*"
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
              </div>
              <div className="w-32">
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                  Limit
                </label>
                <input
                  type="number"
                  value={patternLimit}
                  onChange={(e) => setPatternLimit(parseInt(e.target.value) || 100)}
                  min={1}
                  max={1000}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
              </div>
            </div>
            {patternLoading ? (
              <div className="flex items-center justify-center p-8">
                <RefreshCw className="h-6 w-6 animate-spin text-blue-600" />
                <span className="ml-3 text-gray-600 dark:text-neutral-400">Analyzing memory usage...</span>
              </div>
            ) : patternData ? (
              <div className="space-y-4">
                <div className="grid grid-cols-3 gap-4">
                  <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800/50">
                    <p className="text-sm text-gray-600 dark:text-neutral-400">Total Keys</p>
                    <p className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">
                      {patternData.total_keys}
                    </p>
                  </div>
                  <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800/50">
                    <p className="text-sm text-gray-600 dark:text-neutral-400">Total Memory</p>
                    <p className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">
                      {patternData.total_memory_human}
                    </p>
                  </div>
                  <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800/50">
                    <p className="text-sm text-gray-600 dark:text-neutral-400">Avg per Key</p>
                    <p className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">
                      {patternData.average_memory_per_key}
                    </p>
                  </div>
                </div>
                {patternData.keys && patternData.keys.length > 0 && (
                  <div className="rounded-lg border border-gray-200 dark:border-neutral-800 overflow-hidden">
                    <table className="w-full">
                      <thead className="bg-gray-50 dark:bg-neutral-800">
                        <tr>
                          <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 dark:text-neutral-400">Key</th>
                          <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 dark:text-neutral-400">Memory</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-200 dark:divide-neutral-800">
                        {patternData.keys.map((item: any, idx: number) => (
                          <tr key={idx} className="hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                            <td className="px-4 py-3 text-sm font-mono text-gray-900 dark:text-white">{item.key}</td>
                            <td className="px-4 py-3 text-sm text-right text-gray-600 dark:text-neutral-400">{item.memory_human}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            ) : null}
          </div>
        </div>
      )}

      {/* Recommendations Tab */}
      {activeTab === 'recommendations' && (
        <div className="space-y-6">
          {!aiAllowed ? (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/30 dark:text-amber-100">
              AI recommendations are not enabled for this tenant (license or AI token quota). Ask Tenant Admin to enable the <code>ai</code> feature or raise the AI token limit.
            </div>
          ) : recommendationsLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-6 w-6 animate-spin text-blue-600" />
              <span className="ml-3 text-gray-600 dark:text-neutral-400">Analyzing recommendations...</span>
            </div>
          ) : recommendationsData ? (
            <>
              {/* Legacy structured recommendations (array) */}
              {Array.isArray(recommendationsData.recommendations) ? (
            <>
              {recommendationsData.summary && (
                <div className="grid grid-cols-4 gap-4">
                  <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
                    <p className="text-sm text-gray-600 dark:text-neutral-400">Total</p>
                    <p className="mt-1 text-2xl font-bold text-gray-900 dark:text-white">
                      {recommendationsData.summary.total_recommendations}
                    </p>
                  </div>
                  <div className="rounded-xl border border-red-200 bg-red-50 p-4 shadow-sm dark:border-red-900 dark:bg-red-950/20">
                    <p className="text-sm text-red-600 dark:text-red-400">Critical</p>
                    <p className="mt-1 text-2xl font-bold text-red-600 dark:text-red-400">
                      {recommendationsData.summary.critical}
                    </p>
                  </div>
                  <div className="rounded-xl border border-orange-200 bg-orange-50 p-4 shadow-sm dark:border-orange-900 dark:bg-orange-950/20">
                    <p className="text-sm text-orange-600 dark:text-orange-400">Warnings</p>
                    <p className="mt-1 text-2xl font-bold text-orange-600 dark:text-orange-400">
                      {recommendationsData.summary.warnings}
                    </p>
                  </div>
                  <div className="rounded-xl border border-blue-200 bg-blue-50 p-4 shadow-sm dark:border-blue-900 dark:bg-blue-950/20">
                    <p className="text-sm text-blue-600 dark:text-blue-400">Info</p>
                    <p className="mt-1 text-2xl font-bold text-blue-600 dark:text-blue-400">
                      {recommendationsData.summary.info}
                    </p>
                  </div>
                </div>
              )}
              <div className="space-y-4">
                    {recommendationsData.recommendations.map((rec: any, idx: number) => (
                  <div
                    key={idx}
                    className={clsx(
                      "rounded-xl border p-6 shadow-sm",
                          rec.severity === 'critical'
                            ? "border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20"
                            : rec.severity === 'warning'
                            ? "border-orange-200 bg-orange-50 dark:border-orange-900 dark:bg-orange-950/20"
                            : "border-blue-200 bg-blue-50 dark:border-blue-900 dark:bg-blue-950/20"
                    )}
                  >
                    <div className="flex items-start gap-3">
                      {rec.severity === 'critical' ? (
                        <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
                      ) : rec.severity === 'warning' ? (
                        <AlertTriangle className="h-5 w-5 text-orange-600 dark:text-orange-400 mt-0.5" />
                      ) : (
                        <Info className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5" />
                      )}
                      <div className="flex-1">
                        <h4 className="font-semibold text-gray-900 dark:text-white">{rec.title}</h4>
                        <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">{rec.description}</p>
                        <p className="mt-2 text-sm font-medium text-gray-900 dark:text-white">Recommendation:</p>
                        <p className="mt-1 text-sm text-gray-700 dark:text-neutral-300">{rec.recommendation}</p>
                        <p className="mt-2 text-xs text-gray-500 dark:text-neutral-500">Impact: {rec.impact}</p>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
                </>
              ) : (
                // AI-based markdown/string recommendations
                <div className="space-y-4">
                  <div className="rounded-xl border border-blue-200 bg-blue-50 p-6 shadow-sm dark:border-blue-900 dark:bg-blue-950/20">
                    <h4 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">
                      AI Recommendations (Memory)
                    </h4>
                    {typeof recommendationsData.recommendations === 'string' ? (
                      (() => {
                        const { summary, recommendations, actions, howto } = parseAiSections(
                          recommendationsData.recommendations,
                        );
                        const hasStructured =
                          !!summary || !!recommendations || !!actions || !!howto;

                        if (!hasStructured) {
                          // Fallback: render full text as markdown if no sections detected
                          return (
                            <ReactMarkdown className="prose prose-sm max-w-none dark:prose-invert">
                              {recommendationsData.recommendations}
                            </ReactMarkdown>
                          );
                        }

                        return (
                          <div className="space-y-6">
                            {summary && (
                              <div>
                                <h5 className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">
                                  Current State Summary
                                </h5>
                                <ReactMarkdown className="prose prose-sm max-w-none dark:prose-invert">
                                  {summary}
                                </ReactMarkdown>
                              </div>
                            )}
                            {recommendations && (
                              <div>
                                <h5 className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">
                                  Recommendations
                                </h5>
                                <ReactMarkdown className="prose prose-sm max-w-none dark:prose-invert">
                                  {recommendations}
                                </ReactMarkdown>
                              </div>
                            )}
                            {actions && (
                              <div>
                                <h5 className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">
                                  Action Items
                                </h5>
                                <ReactMarkdown className="prose prose-sm max-w-none dark:prose-invert">
                                  {actions}
                                </ReactMarkdown>
                              </div>
                            )}
                            {howto && (
                              <div>
                                <h5 className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400 mb-1">
                                  How to Execute in dbOne Dashboard
                                </h5>
                                <ReactMarkdown className="prose prose-sm max-w-none dark:prose-invert">
                                  {howto}
                                </ReactMarkdown>
                                <div className="mt-3 flex flex-wrap gap-2">
                                  <button
                                    type="button"
                                    onClick={() => handleOpenTab('config')}
                                    className="inline-flex items-center rounded-full border border-emerald-300 bg-white px-3 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-50 dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-200 dark:hover:bg-neutral-800"
                                  >
                                    Open Configuration tab
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleOpenTab('memory')}
                                    className="inline-flex items-center rounded-full border border-emerald-300 bg-white px-3 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-50 dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-200 dark:hover:bg-neutral-800"
                                  >
                                    Open Memory tab
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleOpenTab('redis-backup')}
                                    className="inline-flex items-center rounded-full border border-emerald-300 bg-white px-3 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-50 dark:border-emerald-800 dark:bg-neutral-900 dark:text-emerald-200 dark:hover:bg-neutral-800"
                                  >
                                    Open Redis Backup tab
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })()
                    ) : (
                      <pre className="whitespace-pre-wrap text-sm text-gray-800 dark:text-neutral-200">
                        {JSON.stringify(recommendationsData, null, 2)}
                      </pre>
                    )}
                    <div className="mt-3 flex flex-wrap items-center justify-between border-t border-dashed border-blue-200 pt-2 text-[11px] text-blue-900/80 dark:border-blue-900/60 dark:text-blue-100/80">
                      <span>
                        Turn these Redis memory recommendations into a tracked change with a
                        maintenance window and rollback plan.
                      </span>
                      <button
                        type="button"
                        onClick={() => setChangePlanOpen(true)}
                        className="inline-flex items-center gap-1 rounded-md bg-blue-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-blue-700"
                      >
                        Create Change Plan
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </>
          ) : null}
        </div>
      )}

      <ChangePlanModal
        clusterId={clusterId}
        open={changePlanOpen}
        onClose={() => setChangePlanOpen(false)}
        defaultTitle="AI plan: Redis memory tuning"
        defaultDescription={
          typeof recommendationsData?.recommendations === 'string'
            ? recommendationsData.recommendations
            : undefined
        }
        defaultScope={{
          engine: 'redis',
          topic: 'memory',
        }}
        defaultSource={{
          origin_panel: 'redis_ai',
          ai_summary:
            typeof recommendationsData?.recommendations === 'string'
              ? recommendationsData.recommendations.slice(0, 500)
              : undefined,
        }}
      />

      {/* Fragmentation Tab */}
      {activeTab === 'fragmentation' && (
        <div className="space-y-6">
          {fragmentationLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-6 w-6 animate-spin text-blue-600" />
              <span className="ml-3 text-gray-600 dark:text-neutral-400">Loading fragmentation data...</span>
            </div>
          ) : fragmentationData ? (
            <div className="space-y-6">
              <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Fragmentation Ratio</h4>
                    <p className={clsx(
                      "mt-2 text-4xl font-bold",
                      getFragmentationColor(fragmentationData.fragmentation_ratio)
                    )}>
                      {fragmentationData.fragmentation_ratio.toFixed(2)}
                    </p>
                    <p className={clsx(
                      "mt-2 text-sm font-medium",
                      fragmentationData.severity === 'critical' ? "text-red-600 dark:text-red-400" :
                      fragmentationData.severity === 'warning' ? "text-orange-600 dark:text-orange-400" :
                      "text-green-600 dark:text-green-400"
                    )}>
                      Status: {fragmentationData.status}
                    </p>
                  </div>
                </div>
                <div className="mt-4 space-y-2">
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-neutral-400">Used Memory</span>
                    <span className="font-medium text-gray-900 dark:text-white">{fragmentationData.used_memory_human}</span>
                  </div>
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-neutral-400">RSS Memory</span>
                    <span className="font-medium text-gray-900 dark:text-white">{fragmentationData.used_memory_rss_human}</span>
                  </div>
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-neutral-400">Fragmentation</span>
                    <span className="font-medium text-gray-900 dark:text-white">{fragmentationData.fragmentation_bytes_human}</span>
                  </div>
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-neutral-400">Fragmentation %</span>
                    <span className="font-medium text-gray-900 dark:text-white">{fragmentationData.fragmentation_percent.toFixed(2)}%</span>
                  </div>
                </div>
                <div className="mt-4 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
                  <p className="text-sm text-blue-800 dark:text-blue-300">
                    <Info className="inline h-4 w-4 mr-2" />
                    {fragmentationData.recommendation}
                  </p>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      )}

      {/* Evictions Tab */}
      {activeTab === 'evictions' && (
        <div className="space-y-6">
          {evictionsLoading ? (
            <div className="flex items-center justify-center p-8">
              <RefreshCw className="h-6 w-6 animate-spin text-blue-600" />
              <span className="ml-3 text-gray-600 dark:text-neutral-400">Loading eviction data...</span>
            </div>
          ) : evictionsData ? (
            <div className="space-y-6">
              <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h4 className="text-sm font-semibold text-gray-900 dark:text-white">Evicted Keys</h4>
                    <p className={clsx(
                      "mt-2 text-4xl font-bold",
                      evictionsData.evicted_keys > 0 ? "text-orange-600 dark:text-orange-400" : "text-green-600 dark:text-green-400"
                    )}>
                      {evictionsData.evicted_keys.toLocaleString()}
                    </p>
                    <p className={clsx(
                      "mt-2 text-sm font-medium",
                      evictionsData.severity === 'critical' ? "text-red-600 dark:text-red-400" :
                      evictionsData.severity === 'warning' ? "text-orange-600 dark:text-orange-400" :
                      "text-green-600 dark:text-green-400"
                    )}>
                      Status: {evictionsData.status}
                    </p>
                  </div>
                  {evictionsData.alert && (
                    <div className="rounded-full bg-red-100 p-3 dark:bg-red-900/30">
                      <AlertTriangle className="h-6 w-6 text-red-600 dark:text-red-400" />
                    </div>
                  )}
                </div>
                <div className="mt-4 space-y-2">
                  <div className="flex justify-between text-sm">
                    <span className="text-gray-600 dark:text-neutral-400">Eviction Policy</span>
                    <span className="font-mono font-medium text-gray-900 dark:text-white">{evictionsData.maxmemory_policy}</span>
                  </div>
                  {evictionsData.raw_stats && (
                    <>
                      <div className="flex justify-between text-sm">
                        <span className="text-gray-600 dark:text-neutral-400">Keyspace Hits</span>
                        <span className="font-medium text-gray-900 dark:text-white">
                          {evictionsData.raw_stats.keyspace_hits?.toLocaleString() || 0}
                        </span>
                      </div>
                      <div className="flex justify-between text-sm">
                        <span className="text-gray-600 dark:text-neutral-400">Keyspace Misses</span>
                        <span className="font-medium text-gray-900 dark:text-white">
                          {evictionsData.raw_stats.keyspace_misses?.toLocaleString() || 0}
                        </span>
                      </div>
                      <div className="flex justify-between text-sm">
                        <span className="text-gray-600 dark:text-neutral-400">Expired Keys</span>
                        <span className="font-medium text-gray-900 dark:text-white">
                          {evictionsData.raw_stats.expired_keys?.toLocaleString() || 0}
                        </span>
                      </div>
                    </>
                  )}
                </div>
                {evictionsData.alert && (
                  <div className="mt-4 rounded-lg border border-orange-200 bg-orange-50 p-4 dark:border-orange-900 dark:bg-orange-950/20">
                    <p className="text-sm text-orange-800 dark:text-orange-300">
                      <AlertTriangle className="inline h-4 w-4 mr-2" />
                      {evictionsData.recommendation}
                    </p>
                  </div>
                )}
              </div>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}










