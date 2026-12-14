'use client';

import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Server, Copy, Check, Wifi, Globe, AlertCircle, ExternalLink, Loader2, Users } from 'lucide-react';
import { toast } from 'react-toastify';

interface ClickHouseConnectionsPanelProps {
  clusterId: string;
  nodes?: Array< { ip?: string; hostname?: string; role?: string }>;
  onOpenNodesTab?: () => void;
}

const NATIVE_PORT = 9000;
const HTTP_PORT = 8123;

export function ClickHouseConnectionsPanel({
  clusterId,
  nodes = [],
  onOpenNodesTab,
}: ClickHouseConnectionsPanelProps) {
  const [copied, setCopied] = useState<string | null>(null);

  const { data: connectionInfo, isLoading: loadingConnInfo } = useQuery({
    queryKey: ['cluster-connection-info', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/connection-info`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || err.detail || 'Failed to load connection info');
      }
      return res.json() as Promise<{
        default_ports?: { native: number; http: number };
        connection_string_http?: string | null;
        connection_string_native?: string | null;
        users?: string[];
        host?: string | null;
      }>;
    },
    retry: false,
  });

  const nodeHosts = nodes
    .map((n) => n.ip || n.hostname)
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
      {/* Protocol summary */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white">Protocols</h3>
          <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
            ClickHouse uses <strong>native protocol</strong> (port {NATIVE_PORT}) and <strong>HTTP</strong> (port {HTTP_PORT}). Connection pooling can be done at the application layer.
          </p>
        </div>
        <div className="p-4 grid gap-4 sm:grid-cols-2">
          <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
            <div className="flex items-center gap-2 text-gray-900 dark:text-white">
              <Wifi className="h-4 w-4 text-amber-500" />
              <span className="text-sm font-medium">Native (TCP)</span>
            </div>
            <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
              Port <strong>{NATIVE_PORT}</strong>. Used by <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">clickhouse-client</code> and native drivers.
            </p>
          </div>
          <div className="rounded-lg border border-gray-200 dark:border-neutral-700 p-4">
            <div className="flex items-center gap-2 text-gray-900 dark:text-white">
              <Globe className="h-4 w-4 text-amber-500" />
              <span className="text-sm font-medium">HTTP</span>
            </div>
            <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
              Port <strong>{HTTP_PORT}</strong>. REST API: <code className="rounded bg-gray-100 dark:bg-neutral-800 px-1">?query=SELECT 1</code>
            </p>
          </div>
        </div>
      </div>

      {/* Endpoints per node */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
          <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Server className="h-4 w-4" />
            Endpoints
          </h3>
          {onOpenNodesTab && (
            <button
              type="button"
              onClick={onOpenNodesTab}
              className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
            >
              <ExternalLink className="h-3.5 w-3.5" /> Nodes tab
            </button>
          )}
        </div>
        <div className="p-4">
          {uniqueHosts.length > 0 ? (
            <ul className="space-y-4">
              {uniqueHosts.map((host) => {
                const nativeCmd = `clickhouse-client -h ${host} --port ${NATIVE_PORT} -u default`;
                const httpUrl = `http://${host}:${HTTP_PORT}/`;
                const keyNative = `${host}-native`;
                const keyHttp = `${host}-http`;
                return (
                  <li
                    key={host}
                    className="rounded-lg border border-gray-200 dark:border-neutral-700 p-4 space-y-3"
                  >
                    <div className="flex items-center gap-2 font-mono text-sm font-medium text-gray-900 dark:text-white">
                      <Server className="h-4 w-4 text-gray-400" />
                      {host}
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div>
                        <p className="text-xs text-gray-500 dark:text-neutral-400 mb-1">Native (port {NATIVE_PORT})</p>
                        <div className="flex items-center gap-2 flex-wrap">
                          <code className="flex-1 min-w-0 truncate rounded border border-gray-200 bg-gray-50 px-2 py-1.5 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
                            {nativeCmd}
                          </code>
                          <button
                            type="button"
                            onClick={() => copyToClipboard(nativeCmd, keyNative)}
                            className="shrink-0 inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                          >
                            {copied === keyNative ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                            Copy
                          </button>
                        </div>
                      </div>
                      <div>
                        <p className="text-xs text-gray-500 dark:text-neutral-400 mb-1">HTTP (port {HTTP_PORT})</p>
                        <div className="flex items-center gap-2 flex-wrap">
                          <code className="flex-1 min-w-0 truncate rounded border border-gray-200 bg-gray-50 px-2 py-1.5 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
                            {httpUrl}
                          </code>
                          <button
                            type="button"
                            onClick={() => copyToClipboard(httpUrl, keyHttp)}
                            className="shrink-0 inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700"
                          >
                            {copied === keyHttp ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                            Copy
                          </button>
                        </div>
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-900/20 flex items-start gap-3">
              <AlertCircle className="h-5 w-5 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
              <div>
                <p className="text-sm text-amber-800 dark:text-amber-200">
                  No node endpoints available. Open the <strong>Nodes</strong> tab to see cluster nodes; use their IP or hostname with port <strong>{NATIVE_PORT}</strong> (native) or <strong>{HTTP_PORT}</strong> (HTTP).
                </p>
                <p className="mt-2 font-mono text-xs text-amber-700 dark:text-amber-300">
                  clickhouse-client -h &lt;host&gt; --port {NATIVE_PORT} -u default
                </p>
                {onOpenNodesTab && (
                  <button
                    type="button"
                    onClick={onOpenNodesTab}
                    className="mt-3 inline-flex items-center gap-1 rounded bg-amber-600 px-2 py-1.5 text-xs font-medium text-white hover:bg-amber-700"
                  >
                    <ExternalLink className="h-3.5 w-3.5" /> Open Nodes tab
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Connection info from API: users, masked connection string */}
      {(connectionInfo?.users != null || connectionInfo?.connection_string_http != null) && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="text-sm font-semibold text-gray-900 dark:text-white flex items-center gap-2">
              <Users className="h-4 w-4" />
              Connection info
            </h3>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
              Default ports: <strong>{connectionInfo.default_ports?.native ?? NATIVE_PORT}</strong> (native), <strong>{connectionInfo.default_ports?.http ?? HTTP_PORT}</strong> (HTTP). Connection string is masked for security.
            </p>
          </div>
          <div className="p-4 space-y-3">
            {loadingConnInfo ? (
              <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-neutral-400">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading…
              </div>
            ) : (
              <>
                {connectionInfo?.connection_string_http && (
                  <div>
                    <p className="text-xs text-gray-500 dark:text-neutral-400 mb-1">Connection string (HTTP, masked)</p>
                    <code className="block rounded border border-gray-200 bg-gray-50 px-2 py-1.5 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
                      {connectionInfo.connection_string_http}
                    </code>
                  </div>
                )}
                {connectionInfo?.users && connectionInfo.users.length > 0 && (
                  <div>
                    <p className="text-xs text-gray-500 dark:text-neutral-400 mb-1">Users</p>
                    <div className="flex flex-wrap gap-2">
                      {connectionInfo.users.map((u) => (
                        <span
                          key={u}
                          className="inline-flex items-center rounded-md bg-gray-100 dark:bg-neutral-800 px-2 py-1 text-xs font-medium text-gray-700 dark:text-neutral-300"
                        >
                          {u}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {/* Pooling note */}
      <div className="rounded-lg border border-blue-200 bg-blue-50 p-3 dark:border-blue-800 dark:bg-blue-900/20 flex items-start gap-3">
        <AlertCircle className="h-4 w-4 text-blue-600 dark:text-blue-400 shrink-0 mt-0.5" />
        <p className="text-xs text-blue-800 dark:text-blue-200">
          Connection pooling is typically done at the <strong>application layer</strong> (e.g. in your app or via a proxy). ClickHouse does not provide a built-in connection pooler like PgBouncer; use the endpoints above from your application or load balancer.
        </p>
      </div>
    </div>
  );
}
