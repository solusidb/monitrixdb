"use client";

import React, { useState } from 'react';
import { Activity, BarChart3, FileText } from 'lucide-react';
import { RedisMetricsPanel } from './RedisMetricsPanel';
import { QueryAnalyticsHistoryView } from './QueryMonitor/QueryAnalyticsHistoryView';
import { AdvisorsPanel } from './AdvisorsPanel';

interface RedisPerformancePanelProps {
  clusterId: string;
  engine?: string;
  nodes?: Array<{ ip?: string; hostname?: string; role?: string; [key: string]: any }>;
}

type SubTab = 'metrics' | 'qan' | 'advisors';

export function RedisPerformancePanel({
  clusterId,
  engine = 'redis',
  nodes = [],
}: RedisPerformancePanelProps) {
  const [activeSubTab, setActiveSubTab] = useState<SubTab>('metrics');

  const subTabs: Array<{
    key: SubTab;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
  }> = [
    { key: 'metrics', label: 'Metrics', icon: BarChart3 },
    { key: 'qan', label: 'QAN history', icon: Activity },
    { key: 'advisors', label: 'Advisors', icon: FileText },
  ];

  return (
    <div className="space-y-6">
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="flex space-x-8" aria-label="Redis performance sub-tabs">
          {subTabs.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeSubTab === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => setActiveSubTab(tab.key)}
                className={`flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium transition-colors ${
                  isActive
                    ? 'border-red-600 text-red-600 dark:border-red-500 dark:text-red-400'
                    : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
                }`}
              >
                <Icon className="h-4 w-4" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>
      </div>

      <div className="mt-6">
        {activeSubTab === 'metrics' && (
          <div className="space-y-4">
            <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
              <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Redis metrics</h3>
              <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                Memory, commands, hit rate, and replication from redis_exporter. Advisors use the same signals.
              </p>
            </div>
            <RedisMetricsPanel clusterId={clusterId} nodes={nodes} />
          </div>
        )}
        {activeSubTab === 'qan' && (
          <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
            <h3 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">
              QAN history (commandstats)
            </h3>
            <QueryAnalyticsHistoryView clusterId={clusterId} enginePath="redis" />
          </div>
        )}
        {activeSubTab === 'advisors' && <AdvisorsPanel clusterId={clusterId} engine={engine} />}
      </div>
    </div>
  );
}
