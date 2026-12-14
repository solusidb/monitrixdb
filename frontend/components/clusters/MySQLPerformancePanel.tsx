"use client";

import React, { useState } from 'react';
import { Database, BarChart3, Settings, Activity, FileText, TrendingUp, Radio } from 'lucide-react';
import { DBGrowthPanel } from './DBGrowthPanel';
import { DBVariablesPanel } from './DBVariablesPanel';
import { QueryMonitorPanel } from './QueryMonitorPanel';
import { AdvisorsPanel } from './AdvisorsPanel';
import { SchemaAnalyzerPanel } from './SchemaAnalyzerPanel';
import { WorkloadPredictorPanel } from './WorkloadPredictorPanel';
import { UnifiedObservabilityPanel } from './UnifiedObservabilityPanel';

interface MySQLPerformancePanelProps {
  clusterId: string;
  engine?: string;
}

type MySQLPerformanceSubTab =
  | 'observability_unified'
  | 'db_growth'
  | 'db_variables'
  | 'query_monitor'
  | 'advisors'
  | 'schema_analyzer'
  | 'workload_predictor';

export function MySQLPerformancePanel({ clusterId, engine }: MySQLPerformancePanelProps) {
  const [activeSubTab, setActiveSubTab] = useState<MySQLPerformanceSubTab>('db_growth');

  const subTabs: Array<{
    key: MySQLPerformanceSubTab;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    badge?: string;
  }> = [
    { key: 'observability_unified' as const, label: 'Prometheus & alerts', icon: Radio, badge: 'unified' },
    { key: 'db_growth' as const, label: 'DB Growth', icon: BarChart3 },
    { key: 'db_variables' as const, label: 'DB Variables', icon: Settings },
    { key: 'query_monitor' as const, label: 'Query Monitor', icon: Activity },
    { key: 'advisors' as const, label: 'Advisors', icon: FileText },
    { key: 'schema_analyzer' as const, label: 'Schema Analyzer', icon: Database },
    { key: 'workload_predictor' as const, label: 'Workload Predictor', icon: TrendingUp },
  ];

  return (
    <div className="space-y-6">
      {/* Sub-tabs Navigation */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="flex space-x-8" aria-label="MySQL Performance sub-tabs">
          {subTabs.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeSubTab === tab.key;
            return (
              <button
                key={tab.key}
                onClick={() => setActiveSubTab(tab.key)}
                className={`
                  flex items-center gap-2 py-4 px-1 border-b-2 font-medium text-sm transition-colors
                  ${
                    isActive
                      ? 'border-blue-600 text-blue-600 dark:border-blue-500 dark:text-blue-500'
                      : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-neutral-400 dark:hover:text-neutral-300'
                  }
                `}
              >
                <Icon className="h-4 w-4" />
                <span>{tab.label}</span>
                {tab.badge && (
                  <span className="ml-1 px-1.5 py-0.5 text-xs font-medium bg-blue-100 text-blue-700 rounded dark:bg-blue-900 dark:text-blue-300">
                    {tab.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Content Area */}
      <div className="mt-6">
        {activeSubTab === 'observability_unified' && <UnifiedObservabilityPanel clusterId={clusterId} />}
        {activeSubTab === 'db_growth' && <DBGrowthPanel clusterId={clusterId} />}
        {activeSubTab === 'db_variables' && <DBVariablesPanel clusterId={clusterId} />}
        {activeSubTab === 'query_monitor' && <QueryMonitorPanel clusterId={clusterId} />}
        {activeSubTab === 'advisors' && <AdvisorsPanel clusterId={clusterId} engine={engine} />}
        {activeSubTab === 'schema_analyzer' && <SchemaAnalyzerPanel clusterId={clusterId} />}
        {activeSubTab === 'workload_predictor' && <WorkloadPredictorPanel clusterId={clusterId} />}
      </div>
    </div>
  );
}

