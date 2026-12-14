'use client';

import React, { useState } from 'react';
import { Database, FileText, BarChart3, Info, Copy, Check, Server } from 'lucide-react';
import { toast } from 'react-toastify';

interface MongoDBTuningPanelProps {
  clusterId: string;
  /** Optional: cluster endpoints (e.g. { connection_string, primary_endpoint }) */
  endpoints?: Record<string, unknown> | null;
  /** Optional: node list to show host:port for connection */
  nodes?: Array<{ ip?: string; hostname?: string; port?: number }>;
}

export function MongoDBTuningPanel({ clusterId, endpoints, nodes = [] }: MongoDBTuningPanelProps) {
  const [copied, setCopied] = useState<string | null>(null);

  const connectionString =
    endpoints && typeof endpoints.connection_string === 'string'
      ? endpoints.connection_string
      : endpoints && typeof endpoints.primary_endpoint === 'string'
        ? endpoints.primary_endpoint
        : null;

  const nodeHosts = nodes
    .map((n) => {
      const host = n.ip || n.hostname;
      const port = n.port || 27017;
      return host ? `${host}:${port}` : null;
    })
    .filter(Boolean) as string[];
  const uniqueHosts = Array.from(new Set(nodeHosts));

  const copyToClipboard = (text: string, key: string) => {
    navigator.clipboard.writeText(text);
    setCopied(key);
    toast.success('Copied to clipboard');
    setTimeout(() => setCopied(null), 2000);
  };

  return (
    <div className="space-y-6">
      {/* Connection */}
      {(connectionString || uniqueHosts.length > 0) && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <Server className="h-4 w-4" />
              Connection
            </h3>
          </div>
          <div className="p-4 space-y-3">
            {connectionString && (
              <div>
                <p className="text-xs text-gray-500 dark:text-neutral-400 mb-1">Connection string</p>
                <div className="flex items-center gap-2">
                  <code className="flex-1 truncate rounded border border-gray-200 bg-gray-50 px-2 py-2 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
                    {connectionString}
                  </code>
                  <button
                    type="button"
                    onClick={() => copyToClipboard(connectionString, 'conn')}
                    className="shrink-0 inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                  >
                    {copied === 'conn' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                    Copy
                  </button>
                </div>
              </div>
            )}
            {uniqueHosts.length > 0 && !connectionString && (
              <div>
                <p className="text-xs text-gray-500 dark:text-neutral-400 mb-1">Hosts (from nodes)</p>
                <ul className="space-y-1">
                  {uniqueHosts.slice(0, 5).map((host) => (
                    <li key={host} className="flex items-center gap-2">
                      <code className="text-xs text-gray-700 dark:text-neutral-300">{host}</code>
                      <button
                        type="button"
                        onClick={() => copyToClipboard(`mongodb://${host}`, host)}
                        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs hover:bg-gray-100 dark:hover:bg-neutral-700"
                      >
                        {copied === host ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      )}

      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 p-6">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
          <BarChart3 className="h-5 w-5" />
          MongoDB tuning
        </h3>
        <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">
          Use the <strong>Nodes</strong> tab for system metrics. For query and index tuning use <strong>mongosh</strong> or <strong>MongoDB Compass</strong>. Connection details are in <strong>Manage → Database & Users</strong>.
        </p>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
            <h4 className="text-sm font-medium text-gray-900 dark:text-white flex items-center gap-2">
              <Database className="h-4 w-4" />
              Indexes
            </h4>
            <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
              In mongosh: <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">db.collection.getIndexes()</code>, <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">db.collection.createIndex(...)</code>
            </p>
          </div>
          <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
            <h4 className="text-sm font-medium text-gray-900 dark:text-white flex items-center gap-2">
              <FileText className="h-4 w-4" />
              Explain &amp; profiling
            </h4>
            <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
              <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">db.collection.find(...).explain("executionStats")</code>, <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">db.setProfilingLevel(1)</code>
            </p>
          </div>
        </div>
        <div className="mt-4 rounded-lg border border-blue-200 bg-blue-50 p-3 dark:border-blue-800 dark:bg-blue-900/20 flex items-start gap-3">
          <Info className="h-4 w-4 text-blue-600 dark:text-blue-400 shrink-0 mt-0.5" />
          <p className="text-xs text-blue-800 dark:text-blue-200">
            For a guided tuning UI, connect this cluster to <strong>MongoDB Compass</strong> using the connection string from Manage → Database & Users. Compass provides index suggestions, explain plans, and slow query analysis.
          </p>
        </div>
      </div>
    </div>
  );
}
