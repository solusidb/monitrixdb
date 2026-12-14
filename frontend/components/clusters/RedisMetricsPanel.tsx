"use client";
import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Database,
  Key,
  Zap,
  TrendingUp,
  MemoryStick,
  Users,
  Activity,
  Clock,
  AlertTriangle,
  CheckCircle2,
  RefreshCw,
  ArrowUpRight,
  ArrowDownRight,
  Wrench,
} from 'lucide-react';
import clsx from 'clsx';

interface RedisNodeMetrics {
  // Keys metrics
  totalKeys?: number;
  keysPerDatabase?: Record<string, number>;
  keyExpirationRate?: number;
  // Commands metrics
  commandsPerSecond?: number;
  topCommands?: Array<{ command: string; rate: number }>;
  commandLatency?: { p50?: number; p95?: number; p99?: number };
  // Cache hit rate
  cacheHits?: number;
  cacheMisses?: number;
  hitRate?: number;
  evictions?: number;
  // Memory breakdown
  memoryUsed?: number;
  memoryPeak?: number;
  memoryFragmentation?: number;
  memoryMax?: number;
  // Client connections
  connectedClients?: number;
  blockedClients?: number;
  clientList?: any[];
  // Replication
  replicationLag?: number;
  replicationStatus?: string;
  replicationOffset?: number;
  replicaHealth?: Record<string, any>;
  // Sentinel
  sentinelQuorum?: number;
  sentinelMasterDetected?: boolean;
  // Error handling
  hasData?: boolean;
  error?: string;
  debug?: string | string[];
}

interface RedisMetricsPanelProps {
  clusterId: string;
  nodes: Array<{ ip?: string; role?: string; [key: string]: any }>;
}

const formatBytes = (bytes: number) => {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
};

const formatNumber = (num: number | null | undefined) => {
  if (num === null || num === undefined) return '—';
  if (num >= 1000000) return (num / 1000000).toFixed(2) + 'M';
  if (num >= 1000) return (num / 1000).toFixed(2) + 'K';
  return num.toFixed(2);
};

export function RedisMetricsPanel({ clusterId, nodes }: RedisMetricsPanelProps) {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['redis-metrics', clusterId],
    queryFn: async () => {
      try {
        const response = await fetch(`/api/clusters/${clusterId}/metrics/redis`);
        if (!response.ok) {
          const errorData = await response.json().catch(() => ({ error: { message: response.statusText } }));
          const errorMsg = errorData.error?.message || errorData.detail || `HTTP ${response.status}: ${response.statusText}`;
          throw new Error(errorMsg);
        }
        const jsonData = await response.json();
        return jsonData;
      } catch (err: any) {
        console.error('Error fetching Redis metrics:', err);
        throw err;
      }
    },
    refetchInterval: 15000, // Refresh every 15 seconds
    retry: 2,
  });

  const [isFixing, setIsFixing] = React.useState(false);

  const handleFixRedisExporter = async () => {
    setIsFixing(true);
    try {
      const response = await fetch(`/api/clusters/${clusterId}/fix-redis-exporter`, {
        method: 'POST',
      });
      const data = await response.json();
      if (response.ok) {
        // Wait a bit for redis_exporter to restart and connect
        setTimeout(() => {
          refetch();
        }, 5000);
      } else {
        alert(`Failed to fix redis_exporter: ${data.detail || data.error || 'Unknown error'}`);
      }
    } catch (err: any) {
      alert(`Error: ${err.message || 'Unknown error'}`);
    } finally {
      setIsFixing(false);
    }
  };

  if (isLoading) {
    return (
      <div className="rounded-xl border border-red-200 bg-white p-8 text-center dark:border-red-800 dark:bg-neutral-900">
        <RefreshCw className="mx-auto h-8 w-8 animate-spin text-red-600 dark:text-red-400" />
        <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">Loading Redis metrics...</p>
      </div>
    );
  }

  if (error) {
    const errorMessage = error instanceof Error ? error.message : 'Failed to load Redis metrics';
    return (
      <div className="rounded-xl border border-red-200 bg-white p-8 text-center dark:border-red-800 dark:bg-neutral-900">
        <AlertTriangle className="mx-auto h-8 w-8 text-red-600 dark:text-red-400" />
        <p className="mt-2 text-sm font-medium text-red-600 dark:text-red-400">Failed to load Redis metrics</p>
        {errorMessage && errorMessage !== 'Failed to fetch Redis metrics' && (
          <p className="mt-2 text-xs text-red-500 dark:text-red-400 break-words px-4">{errorMessage}</p>
        )}
        <div className="mt-4 flex items-center justify-center gap-2">
          <button
            onClick={() => refetch()}
            disabled={isFixing}
            className="inline-flex items-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <RefreshCw className={`h-4 w-4 ${isFixing ? 'animate-spin' : ''}`} />
            {isFixing ? 'Fixing...' : 'Retry'}
          </button>
        </div>
      </div>
    );
  }

  // Extract nodes metrics from data
  const nodesMetrics: Record<string, RedisNodeMetrics> = data?.nodes || {};
  
  // Check if we have any nodes with data
  const hasAnyData = Object.values(nodesMetrics).some((metrics) => (metrics as RedisNodeMetrics)?.hasData === true);
  
  // Handle case where data is null/undefined or no nodes with data
  if (!data || (!hasAnyData && Object.keys(nodesMetrics).length > 0)) {
    // Show error details if available
    const errorDetails = data?.error_details || [];
    const troubleshooting = data?.troubleshooting || [];
    const warning = data?.warning;
    
    return (
      <div className="rounded-xl border border-yellow-200 bg-white p-8 text-center dark:border-yellow-800 dark:bg-neutral-900">
        <AlertTriangle className="mx-auto h-8 w-8 text-yellow-600 dark:text-yellow-400" />
        <p className="mt-2 text-sm font-medium text-yellow-600 dark:text-yellow-400">
          {warning || 'No data available'}
        </p>
        {errorDetails.length > 0 && (
          <div className="mt-3 text-left text-xs text-yellow-700 dark:text-yellow-300">
            <p className="font-medium mb-1">Details:</p>
            <ul className="list-disc list-inside space-y-1">
              {errorDetails.slice(0, 3).map((detail: string, idx: number) => (
                <li key={idx} className="break-words">{detail}</li>
              ))}
            </ul>
          </div>
        )}
        {troubleshooting.length > 0 && (
          <div className="mt-4 text-left text-xs text-gray-500 dark:text-neutral-400">
            <p className="font-medium mb-2">Troubleshooting steps:</p>
            <ul className="list-disc list-inside space-y-1">
              {troubleshooting.map((step: string, idx: number) => (
                <li key={idx}>{step}</li>
              ))}
            </ul>
          </div>
        )}
        <button
          onClick={() => refetch()}
          disabled={isFixing}
          className="mt-4 inline-flex items-center gap-2 rounded-lg bg-yellow-600 px-4 py-2 text-sm font-medium text-white hover:bg-yellow-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          <RefreshCw className={`h-4 w-4 ${isFixing ? 'animate-spin' : ''}`} />
          {isFixing ? 'Fixing...' : 'Retry'}
        </button>
      </div>
    );
  }

  // Aggregate metrics from all nodes
  const aggregatedMetrics: RedisNodeMetrics = {
    totalKeys: 0,
    commandsPerSecond: 0,
    cacheHits: 0,
    cacheMisses: 0,
    memoryUsed: 0,
    connectedClients: 0,
    blockedClients: 0,
  };

  let nodesWithData = 0;
  Object.values(nodesMetrics).forEach((nodeMetrics) => {
    const metrics = nodeMetrics as RedisNodeMetrics;
    if (metrics.hasData) {
      nodesWithData++;
      if (metrics.totalKeys) aggregatedMetrics.totalKeys! += metrics.totalKeys;
      if (metrics.commandsPerSecond) aggregatedMetrics.commandsPerSecond! += metrics.commandsPerSecond;
      if (metrics.cacheHits) aggregatedMetrics.cacheHits! += metrics.cacheHits;
      if (metrics.cacheMisses) aggregatedMetrics.cacheMisses! += metrics.cacheMisses;
      if (metrics.memoryUsed) aggregatedMetrics.memoryUsed! += metrics.memoryUsed;
      if (metrics.connectedClients) aggregatedMetrics.connectedClients! += metrics.connectedClients;
      if (metrics.blockedClients) aggregatedMetrics.blockedClients! += metrics.blockedClients;
    }
  });

  // Calculate average hit rate
  let totalHits = 0;
  let totalMisses = 0;
  Object.values(nodesMetrics).forEach((nodeMetrics) => {
    const metrics = nodeMetrics as RedisNodeMetrics;
    if (metrics.cacheHits) totalHits += metrics.cacheHits;
    if (metrics.cacheMisses) totalMisses += metrics.cacheMisses;
  });
  const avgHitRate = totalHits + totalMisses > 0 
    ? ((totalHits / (totalHits + totalMisses)) * 100).toFixed(2) 
    : null;

  return (
    <div className="space-y-6">
      {/* Summary Cards - Top 5 Key Metrics */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-red-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-red-950/20">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-red-100 p-2 dark:bg-red-900/30">
              <Key className="h-5 w-5 text-red-600 dark:text-red-400" />
            </div>
            <div>
              <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Total Keys</p>
              <p className="text-xl font-bold text-gray-900 dark:text-white">
                {formatNumber(aggregatedMetrics.totalKeys)}
              </p>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-blue-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-blue-950/20">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-blue-100 p-2 dark:bg-blue-900/30">
              <Zap className="h-5 w-5 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Commands/sec</p>
              <p className="text-xl font-bold text-gray-900 dark:text-white">
                {formatNumber(aggregatedMetrics.commandsPerSecond)}
              </p>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-green-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-green-950/20">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-green-100 p-2 dark:bg-green-900/30">
              <TrendingUp className="h-5 w-5 text-green-600 dark:text-green-400" />
            </div>
            <div>
              <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Hit Rate</p>
              <p className="text-xl font-bold text-gray-900 dark:text-white">
                {avgHitRate ? `${avgHitRate}%` : '—'}
              </p>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-purple-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-purple-950/20">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-purple-100 p-2 dark:bg-purple-900/30">
              <MemoryStick className="h-5 w-5 text-purple-600 dark:text-purple-400" />
            </div>
            <div>
              <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Memory</p>
              <p className="text-xl font-bold text-gray-900 dark:text-white">
                {aggregatedMetrics.memoryUsed ? formatBytes(aggregatedMetrics.memoryUsed) : '—'}
              </p>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-orange-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-orange-950/20">
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-orange-100 p-2 dark:bg-orange-900/30">
              <Users className="h-5 w-5 text-orange-600 dark:text-orange-400" />
            </div>
            <div>
              <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Clients</p>
              <p className="text-xl font-bold text-gray-900 dark:text-white">
                {aggregatedMetrics.connectedClients || 0}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Detailed Metrics per Node */}
      {nodes.map((node) => {
        const nodeIp = node.ip;
        if (!nodeIp) return null;
        
        const metrics = nodesMetrics[nodeIp];
        if (!metrics || !metrics.hasData) {
          // Prioritize error message over debug messages
          let errorMsg = 'No metrics available. Ensure Redis Exporter is running on port 9121 and Prometheus is scraping metrics.';
          
          if (metrics?.error) {
            errorMsg = metrics.error;
          } else if (metrics?.debug) {
            // Filter out verbose debug messages and show only actionable ones
            const debugArray = Array.isArray(metrics.debug) ? metrics.debug : [metrics.debug];
            const importantMessages = debugArray.filter((msg: string) => {
              // Show messages about connection errors or missing targets
              return msg.includes('cannot connect') || 
                     msg.includes('Error:') || 
                     msg.includes('No redis_exporter targets') ||
                     msg.includes('No Redis metrics found');
            });
            
            if (importantMessages.length > 0) {
              errorMsg = importantMessages.join('. ');
            } else if (debugArray.length > 0) {
              // If no important messages, show first debug message
              errorMsg = debugArray[0];
            }
          }
          
          return (
            <div key={nodeIp} className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
              <div className="flex items-center justify-between">
                <div className="flex-1">
                  <div className="flex items-center gap-2 mb-2">
                    <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400" />
                    <p className="font-medium text-gray-900 dark:text-white">{nodeIp}</p>
                  </div>
                  <p className="text-sm text-red-700 dark:text-red-300">{errorMsg}</p>
                  {metrics?.error && metrics.error.includes('cannot connect') && (
                    <div className="mt-3 space-y-2">
                      <p className="text-xs text-red-600 dark:text-red-400">
                        Troubleshooting: Check if Redis is running and redis_exporter is configured with correct Redis connection string.
                      </p>
                      <button
                        onClick={async () => {
                          try {
                            const response = await fetch(`/api/clusters/${clusterId}/fix-redis-exporter`, {
                              method: 'POST',
                            });
                            const data = await response.json();
                            if (response.ok) {
                              // Wait a bit for redis_exporter to restart and connect
                              setTimeout(() => {
                                window.location.reload();
                              }, 5000);
                            } else {
                              alert(`Failed to fix redis_exporter: ${data.detail || data.error || 'Unknown error'}`);
                            }
                          } catch (err: any) {
                            alert(`Error: ${err.message || 'Unknown error'}`);
                          }
                        }}
                        className="inline-flex items-center gap-2 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
                      >
                        <Wrench className="h-3 w-3" />
                        Fix redis_exporter Configuration
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </div>
          );
        }

        return (
          <div key={nodeIp} className="space-y-4 rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            {/* Node Header */}
            <div className="flex items-center justify-between border-b border-gray-200 pb-3 dark:border-neutral-800">
              <div>
                <div className="flex items-center gap-2">
                  <p className="font-semibold text-gray-900 dark:text-white">{nodeIp}</p>
                  <span className={clsx(
                    "inline-flex rounded-full px-2 py-0.5 text-xs font-medium",
                    (node.role || '').toLowerCase() === 'primary' || (node.role || '').toLowerCase() === 'master'
                      ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
                      : "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                  )}>
                    {node.role || 'Node'}
                  </span>
                </div>
                <p className="text-xs text-gray-500 dark:text-neutral-400">Redis Instance Metrics</p>
              </div>
              {metrics.hasData && (
                <CheckCircle2 className="h-5 w-5 text-green-500" />
              )}
            </div>

            {/* Top 5 Key Metrics per Node */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
              {/* 1. Total Keys */}
              <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-red-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-red-950/20">
                <div className="flex items-center gap-3">
                  <div className="rounded-lg bg-red-100 p-2 dark:bg-red-900/30">
                    <Key className="h-5 w-5 text-red-600 dark:text-red-400" />
                  </div>
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Total Keys</p>
                    <p className="text-xl font-bold text-gray-900 dark:text-white">
                      {formatNumber(metrics.totalKeys)}
                    </p>
                  </div>
                </div>
              </div>

              {/* 2. Commands/sec */}
              <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-blue-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-blue-950/20">
                <div className="flex items-center gap-3">
                  <div className="rounded-lg bg-blue-100 p-2 dark:bg-blue-900/30">
                    <Zap className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                  </div>
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Commands/sec</p>
                    <p className="text-xl font-bold text-gray-900 dark:text-white">
                      {formatNumber(metrics.commandsPerSecond)}
                    </p>
                  </div>
                </div>
              </div>

              {/* 3. Hit Rate */}
              <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-green-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-green-950/20">
                <div className="flex items-center gap-3">
                  <div className="rounded-lg bg-green-100 p-2 dark:bg-green-900/30">
                    <TrendingUp className="h-5 w-5 text-green-600 dark:text-green-400" />
                  </div>
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Hit Rate</p>
                    <p className={clsx(
                      "text-xl font-bold",
                      (metrics.hitRate || 0) > 90 ? "text-green-600 dark:text-green-400"
                      : (metrics.hitRate || 0) > 70 ? "text-yellow-600 dark:text-yellow-400"
                      : "text-red-600 dark:text-red-400"
                    )}>
                      {metrics.hitRate !== null && metrics.hitRate !== undefined 
                        ? `${metrics.hitRate.toFixed(1)}%` 
                        : '—'}
                    </p>
                  </div>
                </div>
              </div>

              {/* 4. Memory Used */}
              <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-purple-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-purple-950/20">
                <div className="flex items-center gap-3">
                  <div className="rounded-lg bg-purple-100 p-2 dark:bg-purple-900/30">
                    <MemoryStick className="h-5 w-5 text-purple-600 dark:text-purple-400" />
                  </div>
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Memory</p>
                    <p className="text-xl font-bold text-gray-900 dark:text-white">
                      {metrics.memoryUsed ? formatBytes(metrics.memoryUsed) : '—'}
                    </p>
                  </div>
                </div>
              </div>

              {/* 5. Connected Clients */}
              <div className="rounded-xl border border-gray-200 bg-gradient-to-br from-white to-orange-50/50 p-4 shadow-sm dark:border-neutral-800 dark:from-neutral-900 dark:to-orange-950/20">
                <div className="flex items-center gap-3">
                  <div className="rounded-lg bg-orange-100 p-2 dark:bg-orange-900/30">
                    <Users className="h-5 w-5 text-orange-600 dark:text-orange-400" />
                  </div>
                  <div>
                    <p className="text-xs font-medium text-gray-500 dark:text-neutral-400">Clients</p>
                    <p className="text-xl font-bold text-gray-900 dark:text-white">
                      {metrics.connectedClients || 0}
                    </p>
                  </div>
                </div>
              </div>
            </div>

            {/* Keys Statistics & Command Statistics - Side by Side */}
            {((metrics.keysPerDatabase && Object.keys(metrics.keysPerDatabase).length > 0) ||
              (metrics.topCommands && metrics.topCommands.length > 0)) && (
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                {/* Keys Statistics - Top 5 Databases */}
                {metrics.keysPerDatabase && Object.keys(metrics.keysPerDatabase).length > 0 && (
                  <div className="rounded-xl border border-gray-200 bg-gray-50 p-4 dark:border-neutral-800 dark:bg-neutral-900/50">
                    <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-gray-900 dark:text-white">
                      <Key className="h-4 w-4" />
                      Keys Statistics - Top 5 Databases
                    </h4>
                    <div className="space-y-2">
                      {Object.entries(metrics.keysPerDatabase)
                        .map(([db, count]) => ({
                          db,
                          count: typeof count === 'number' ? count : 0
                        }))
                        .sort((a, b) => b.count - a.count)
                        .slice(0, 5)
                        .map(({ db, count }) => (
                          <div key={db} className="flex items-center justify-between rounded-lg bg-white px-3 py-2 dark:bg-neutral-800">
                            <span className="text-sm font-mono text-gray-600 dark:text-neutral-400">{db}</span>
                            <span className="text-sm font-semibold text-gray-900 dark:text-white">
                              {count.toLocaleString()}
                            </span>
                          </div>
                        ))}
                    </div>
                  </div>
                )}

                {/* Command Statistics */}
                {metrics.topCommands && metrics.topCommands.length > 0 && (
                  <div className="rounded-xl border border-gray-200 bg-gray-50 p-4 dark:border-neutral-800 dark:bg-neutral-900/50">
                    <h4 className="mb-3 flex items-center gap-2 text-sm font-semibold text-gray-900 dark:text-white">
                      <Zap className="h-4 w-4" />
                      Command Statistics
                    </h4>
                    <div className="space-y-2">
                      {metrics.topCommands.map((cmd, idx) => (
                        <div key={idx} className="flex items-center justify-between rounded-lg bg-white px-3 py-2 dark:bg-neutral-800">
                          <span className="text-sm font-mono font-medium text-gray-600 dark:text-neutral-400 uppercase">
                            {cmd.command}
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="text-sm font-semibold text-gray-900 dark:text-white">
                              {cmd.rate.toFixed(2)}
                            </span>
                            <span className="text-xs text-gray-500 dark:text-neutral-400">/s</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

