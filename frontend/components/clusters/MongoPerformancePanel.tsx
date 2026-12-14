"use client";

import React, { useState } from 'react';
import { Activity, FileText, Info } from 'lucide-react';
import { QueryAnalyticsHistoryView } from './QueryMonitor/QueryAnalyticsHistoryView';
import { AdvisorsPanel } from './AdvisorsPanel';

interface MongoPerformancePanelProps {
  clusterId: string;
  engine?: string;
}

type SubTab = 'overview' | 'qan' | 'advisors';

export function MongoPerformancePanel({
  clusterId,
  engine = 'mongodb',
}: MongoPerformancePanelProps) {
  const [activeSubTab, setActiveSubTab] = useState<SubTab>('advisors');

  const subTabs: Array<{
    key: SubTab;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
  }> = [
    { key: 'overview', label: 'Overview', icon: Info },
    { key: 'qan', label: 'QAN history', icon: Activity },
    { key: 'advisors', label: 'Advisors', icon: FileText },
  ];

  return (
    <div className="space-y-6">
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="flex space-x-8" aria-label="MongoDB performance sub-tabs">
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
                    ? 'border-emerald-600 text-emerald-600 dark:border-emerald-500 dark:text-emerald-400'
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
        {activeSubTab === 'overview' && (
          <div className="rounded-xl border border-gray-200 bg-white p-8 text-center dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mx-auto max-w-md">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MongoDB Performance</h3>
              <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">
                Use the <strong>Nodes</strong> tab for system metrics. QAN history samples serverStatus
                opLatencies / opcounters. Advisors combine exporter health, connections, replication lag,
                and QAN digests. Connection details are in <strong>Manage → Database & Users</strong>.
              </p>
            </div>
          </div>
        )}
        {activeSubTab === 'qan' && (
          <div className="rounded-xl border border-gray-200 bg-white p-4 dark:border-neutral-800 dark:bg-neutral-900">
            <h3 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">
              QAN history (serverStatus)
            </h3>
            <QueryAnalyticsHistoryView clusterId={clusterId} enginePath="mongodb" />
          </div>
        )}
        {activeSubTab === 'advisors' && <AdvisorsPanel clusterId={clusterId} engine={engine} />}
      </div>
    </div>
  );
}
