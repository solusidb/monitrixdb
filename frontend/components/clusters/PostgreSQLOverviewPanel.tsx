"use client";
import React from 'react';
import { CheckCircle2, XCircle, AlertCircle } from 'lucide-react';

interface PostgreSQLInstance {
  instance: string;
  status: 'running' | 'stopped' | 'warning';
  tps: number;
  selectPerSec: number;
  insertPerSec: number;
  updatePerSec: number;
  deletePerSec: number;
  slowQueriesPerSec: number;
  connections: number;
  activeConnections: number;
  cacheHitRatio: number;
}

interface PostgreSQLOverviewPanelProps {
  instances?: PostgreSQLInstance[];
}

function StatusIndicator({ status }: { status: string }) {
  const statusConfig = {
    running: {
      icon: CheckCircle2,
      color: 'text-green-500',
      bg: 'bg-green-100 dark:bg-green-900/30',
      text: 'Running',
    },
    stopped: {
      icon: XCircle,
      color: 'text-red-500',
      bg: 'bg-red-100 dark:bg-red-900/30',
      text: 'Stopped',
    },
    warning: {
      icon: AlertCircle,
      color: 'text-yellow-500',
      bg: 'bg-yellow-100 dark:bg-yellow-900/30',
      text: 'Warning',
    },
  };

  const config = statusConfig[status as keyof typeof statusConfig] || statusConfig.stopped;
  const Icon = config.icon;

  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-1 text-xs font-medium ${config.bg} ${config.color}`}>
      <Icon className="h-3 w-3" />
      {config.text}
    </span>
  );
}

export function PostgreSQLOverviewPanel({ instances }: PostgreSQLOverviewPanelProps) {
  const hasData = instances && instances.length > 0;

  return (
    <div className="rounded-xl border border-gray-200 bg-white dark:bg-neutral-900 dark:border-neutral-800">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
          PostgreSQL Overview
        </h3>
        <button className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300">
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 8V4m0 0h4M4 4l5 5m11-1V4m0 0h-4m4 0l-5 5M4 16v4m0 0h4m-4 0l5-5m11 5l-5-5m5 5v-4m0 4h-4" />
          </svg>
        </button>
      </div>

      {/* Content */}
      <div className="overflow-x-auto">
        {!hasData ? (
          <div className="flex flex-col items-center justify-center py-12">
            <div className="mb-4 text-gray-400 dark:text-neutral-600">
              <svg className="h-16 w-16" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M3.75 9.776c.112-.017.227-.026.344-.026h15.812c.117 0 .232.009.344.026m-16.5 0a2.25 2.25 0 00-1.883 2.542l.857 6a2.25 2.25 0 002.227 1.932H19.05a2.25 2.25 0 002.227-1.932l.857-6a2.25 2.25 0 00-1.883-2.542m-16.5 0V6A2.25 2.25 0 016 3.75h3.879a1.5 1.5 0 011.06.44l2.122 2.12a1.5 1.5 0 001.06.44H18A2.25 2.25 0 0121.75 9v.776" />
              </svg>
            </div>
            <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">
              There is no data to display
            </p>
          </div>
        ) : (
          <table className="w-full">
            <thead>
              <tr className="border-b border-gray-200 bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800">
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  Instance
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  Status
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  TPS
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  SELECT/s
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  INSERT/s
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  UPDATE/s
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  DELETE/s
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  Slow Queries/s
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  Connections
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  Active Connections
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wider text-gray-700 dark:text-neutral-300">
                  Cache Hit Ratio
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 dark:divide-neutral-700">
              {instances!.map((instance, index) => (
                <tr key={instance.instance || `instance-${index}`} className="hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                  <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                    {instance.instance}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm">
                    <StatusIndicator status={instance.status} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.tps.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.selectPerSec.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.insertPerSec.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.updatePerSec.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.deletePerSec.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.slowQueriesPerSec.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.connections.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {instance.activeConnections.toLocaleString()}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm text-gray-900 dark:text-white">
                    {(instance.cacheHitRatio * 100).toFixed(1)}%
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}















