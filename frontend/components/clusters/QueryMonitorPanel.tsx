"use client";

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, Database, TrendingUp, AlertTriangle, Settings } from 'lucide-react';
import { DBConnectionsView } from './QueryMonitor/DBConnectionsView';
import { TopQueriesView } from './QueryMonitor/TopQueriesView';
import { QueryOutliersView } from './QueryMonitor/QueryOutliersView';
import { QueryMonitorSettingsView } from './QueryMonitor/QueryMonitorSettingsView';
import { QueryAnalyticsHistoryView } from './QueryMonitor/QueryAnalyticsHistoryView';

interface QueryMonitorPanelProps {
  clusterId: string;
}

type QueryMonitorSubView = 'db_connections' | 'top_queries' | 'qan_history' | 'query_outliers' | 'settings';

export function QueryMonitorPanel({ clusterId }: QueryMonitorPanelProps) {
  const [activeView, setActiveView] = useState<QueryMonitorSubView>('db_connections');

  // Fetch cluster info to determine engine
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');

  const hasQan = isPostgres || isMySQL;

  const subViews = [
    { key: 'db_connections' as const, label: 'DB connections', icon: Database },
    { key: 'top_queries' as const, label: 'Top queries', icon: TrendingUp },
    ...(hasQan
      ? [{ key: 'qan_history' as const, label: 'QAN history', icon: Activity }]
      : []),
    { key: 'query_outliers' as const, label: 'Query outliers', icon: AlertTriangle },
    { key: 'settings' as const, label: 'Settings', icon: Settings },
  ];

  return (
    <div className="space-y-4">
      {/* Info Banner */}
      <div className="rounded-lg border border-purple-200 bg-purple-50 p-4 dark:border-purple-800 dark:bg-purple-900/20">
        <div className="flex items-start gap-3">
          <svg className="h-5 w-5 text-purple-600 dark:text-purple-400 mt-0.5 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
          </svg>
          <div className="flex-1">
            <p className="text-sm text-purple-800 dark:text-purple-300">
              <strong>Tip:</strong> For advanced performance analysis ({isMySQL ? 'MySQL query analysis' : 'query fingerprints, trends'}, optimization suggestions, performance tuning, index management), 
              visit <strong>Manage → Performance</strong> tab.
            </p>
          </div>
        </div>
      </div>

      <div className="flex gap-3">
        {/* Left Sidebar */}
        <div className="w-52 flex-shrink-0">
          <nav className="space-y-1">
            {subViews.map((view) => {
              const Icon = view.icon;
              const isActive = activeView === view.key;
              return (
                <button
                  key={view.key}
                  onClick={() => setActiveView(view.key)}
                  className={`
                    w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-left transition-colors
                    ${
                      isActive
                        ? 'bg-purple-100 text-purple-700 dark:bg-purple-900 dark:text-purple-300'
                        : 'text-gray-700 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-800'
                    }
                  `}
                >
                  <Icon className="h-4 w-4" />
                  <span className="font-medium text-sm">{view.label}</span>
                  {isActive && (
                    <div className="ml-auto w-1 h-6 bg-purple-600 rounded-full"></div>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Main Content */}
        <div className="flex-1 min-w-0">
          {activeView === 'db_connections' && <DBConnectionsView clusterId={clusterId} />}
          {activeView === 'top_queries' && <TopQueriesView clusterId={clusterId} />}
          {activeView === 'qan_history' && hasQan && (
            <QueryAnalyticsHistoryView
              clusterId={clusterId}
              enginePath={isMySQL ? 'mysql' : 'postgresql'}
            />
          )}
          {activeView === 'query_outliers' && <QueryOutliersView clusterId={clusterId} />}
          {activeView === 'settings' && <QueryMonitorSettingsView clusterId={clusterId} />}
        </div>
      </div>
    </div>
  );
}





