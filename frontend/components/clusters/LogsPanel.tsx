"use client";

import React, { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import clsx from 'clsx';
import {
  FileText, Server, RefreshCw, Loader2, ExternalLink, Terminal,
  ChevronDown, ChevronRight, AlertCircle, Download, X, Copy, Check
} from 'lucide-react';
import { toast } from 'react-toastify';

interface LogsPanelProps {
  clusterId: string;
  nodes?: Array<{ ip?: string; hostname?: string; role?: string }>;
  engine?: string; // 'postgresql', 'mysql', 'mariadb', etc.
  cloudManaged?: boolean;
}

interface JobLogsResponse {
  task_id: string;
  status: string;
  logs: string[];
  log_file?: string | null;
  error_message?: string | null;
  total_lines: number;
  offset: number;
  next_offset: number;
  has_more: boolean;
}

interface NodeLogsResponse {
  cluster_id: string;
  node_ip: string;
  node_role: string;
  log_type: string;
  tail: number;
  lines: string[];
  total_lines: number;
  error?: string | null;
}

export function LogsPanel({ clusterId, nodes = [], engine, cloudManaged }: LogsPanelProps) {
  // Determine default log type based on engine
  const engineLower = (engine || '').toLowerCase();
  const isMySQL = engineLower.includes('mysql') || engineLower.includes('mariadb') || engineLower.includes('percona');
  const isClickhouse = engineLower === 'clickhouse';
  const defaultLogType = isMySQL ? 'error' : isClickhouse ? 'clickhouse_server' : 'postgresql';
  
  const [selectedNodeIp, setSelectedNodeIp] = useState<string | null>(null);
  const [selectedLogType, setSelectedLogType] = useState<string>(defaultLogType);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [expandedJobs, setExpandedJobs] = useState<Set<string>>(new Set());
  const [viewMode, setViewMode] = useState<'nodes' | 'jobs'>('nodes');
  const [showSshModal, setShowSshModal] = useState(false);
  const [sshNode, setSshNode] = useState<{ ip?: string; hostname?: string; role?: string } | null>(null);
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [logTail, setLogTail] = useState<number>(500);

  // Fetch recent jobs for this cluster
  const { data: jobsData, isLoading: isLoadingJobs } = useQuery({
    queryKey: ['cluster-jobs-for-logs', clusterId],
    queryFn: async () => {
      const params = new URLSearchParams();
      params.set('cluster_id', clusterId);
      params.set('limit', '20');
      const response = await api.get(`/tasks?${params.toString()}`);
      return response.data;
    },
    enabled: viewMode === 'jobs',
  });

  // Fetch node logs
  const { data: nodeLogs, isLoading: isLoadingNodeLogs, refetch: refetchNodeLogs } = useQuery<NodeLogsResponse>({
    queryKey: ['node-logs', clusterId, selectedNodeIp, selectedLogType, logTail],
    queryFn: async () => {
      if (!selectedNodeIp) throw new Error('Node IP required');
      const response = await fetch(
        `/api/clusters/${clusterId}/nodes/${selectedNodeIp}/logs?log_type=${selectedLogType}&tail=${logTail}`
      );
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.detail || errorData.error || 'Failed to fetch logs');
      }
      return response.json();
    },
    enabled: !!selectedNodeIp && viewMode === 'nodes',
    retry: false,
  });

  // Fetch job logs
  const { data: jobLogs, isLoading: isLoadingLogs } = useQuery<JobLogsResponse>({
    queryKey: ['job-logs', selectedJobId],
    queryFn: async () => {
      if (!selectedJobId) throw new Error('Job ID required');
      const response = await api.get(`/tasks/${selectedJobId}/logs`, { params: { tail: 500 } });
      return response.data;
    },
    enabled: !!selectedJobId && expandedJobs.has(selectedJobId || ''),
  });

  useEffect(() => {
    if (cloudManaged && !selectedNodeIp && nodes[0]?.ip) {
      setSelectedNodeIp(nodes[0].ip);
    }
  }, [cloudManaged, nodes, selectedNodeIp]);

  const jobs = jobsData?.items || [];

  const toggleJobExpansion = (jobId: string) => {
    setExpandedJobs((prev) => {
      const next = new Set(prev);
      if (next.has(jobId)) {
        next.delete(jobId);
        setSelectedJobId(null);
      } else {
        next.add(jobId);
        setSelectedJobId(jobId);
      }
      return next;
    });
  };

  const handleSshAccess = (node: { ip?: string; hostname?: string; role?: string }) => {
    setSshNode(node);
    setShowSshModal(true);
  };

  const copyToClipboard = async (text: string, fieldName: string) => {
    try {
      // Try modern clipboard API first
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        setCopiedField(fieldName);
        toast.success('Copied to clipboard');
        setTimeout(() => setCopiedField(null), 2000);
        return;
      }
      
      // Fallback: use execCommand for older browsers or non-secure contexts
      const textArea = document.createElement('textarea');
      textArea.value = text;
      textArea.style.position = 'fixed';
      textArea.style.left = '-999999px';
      textArea.style.top = '-999999px';
      document.body.appendChild(textArea);
      textArea.focus();
      textArea.select();
      
      try {
        const successful = document.execCommand('copy');
        if (successful) {
          setCopiedField(fieldName);
          toast.success('Copied to clipboard');
          setTimeout(() => setCopiedField(null), 2000);
        } else {
          throw new Error('execCommand failed');
        }
      } finally {
        document.body.removeChild(textArea);
      }
    } catch (err) {
      // Last resort: show text in alert or prompt
      console.error('Copy failed:', err);
      const userInput = prompt('Copy this text:', text);
      if (userInput !== null) {
        toast.info('Please copy the text manually');
      }
    }
  };

  const getSshCommand = (node: { ip?: string; hostname?: string }, user: string = 'root', port: number = 22, keyPath?: string) => {
    const host = node.ip || node.hostname || '';
    if (!host) return '';
    
    let command = `ssh ${user}@${host}`;
    if (port !== 22) {
      command += ` -p ${port}`;
    }
    if (keyPath) {
      command += ` -i ${keyPath}`;
    }
    return command;
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold text-gray-900 dark:text-white">Logs</h2>
          <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
            {cloudManaged
              ? 'PostgreSQL log files and RDS events from the Aurora instance. The database is only read.'
              : isMySQL
              ? 'View MySQL and system logs for cluster nodes and jobs'
              : isClickhouse
                ? 'View ClickHouse and system logs for cluster nodes and jobs'
                : 'View PostgreSQL and system logs for cluster nodes and jobs'}
          </p>
        </div>
      </div>

      {/* View Mode Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="flex space-x-8">
          <button
            onClick={() => setViewMode('nodes')}
            className={clsx(
              'py-4 px-1 border-b-2 font-medium text-sm transition-colors',
              viewMode === 'nodes'
                ? 'border-purple-600 text-purple-600 dark:border-purple-500 dark:text-purple-500'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            <div className="flex items-center gap-2">
              <Server className="h-4 w-4" />
              <span>{cloudManaged ? 'RDS events' : 'Node Logs'}</span>
            </div>
          </button>
          <button
            onClick={() => setViewMode('jobs')}
            className={clsx(
              'py-4 px-1 border-b-2 font-medium text-sm transition-colors',
              viewMode === 'jobs'
                ? 'border-purple-600 text-purple-600 dark:border-purple-500 dark:text-purple-500'
                : 'border-transparent text-gray-500 hover:text-gray-700 hover:border-gray-300 dark:text-neutral-400 dark:hover:text-neutral-300'
            )}
          >
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4" />
              <span>Job Logs</span>
            </div>
          </button>
        </nav>
      </div>

      {/* Content */}
      {viewMode === 'nodes' ? (
        <div className="space-y-4">
          {nodes.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
              <Server className="h-12 w-12 mb-4 opacity-50" />
              <p className="text-lg font-medium">No nodes available</p>
              <p className="text-sm mt-1">Nodes will appear here once the cluster is provisioned</p>
            </div>
          ) : (
            <div className="space-y-4">
              {/* Node Selection and Log Type Controls */}
              <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 p-4">
                <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                      Select Node
                    </label>
                    <select
                      value={selectedNodeIp || ''}
                      onChange={(e) => setSelectedNodeIp(e.target.value || null)}
                      className="w-full px-3 py-2 border border-gray-300 dark:border-neutral-700 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-white focus:ring-2 focus:ring-purple-500 focus:border-transparent"
                    >
                      <option value="">-- Select Node --</option>
                      {nodes.map((node, idx) => (
                        <option key={idx} value={node.ip || ''}>
                          {node.hostname || node.ip || `Node ${idx + 1}`} {node.ip && `(${node.ip})`}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                      Log Type
                    </label>
                    <select
                      value={selectedLogType}
                      onChange={(e) => setSelectedLogType(e.target.value)}
                      className="w-full px-3 py-2 border border-gray-300 dark:border-neutral-700 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-white focus:ring-2 focus:ring-purple-500 focus:border-transparent"
                      disabled={!selectedNodeIp}
                    >
                      {cloudManaged ? (
                        <>
                          <option value="postgresql">PostgreSQL log</option>
                          <option value="slow_query">Slow query</option>
                          <option value="rds_events">RDS events</option>
                        </>
                      ) : isMySQL ? (
                        <>
                          <option value="error">MySQL Error Log</option>
                          <option value="slow_query">Slow Query Log</option>
                          <option value="general">General Query Log</option>
                          <option value="syslog">System Logs</option>
                          <option value="journal">Journal Logs</option>
                        </>
                      ) : isClickhouse ? (
                        <>
                          <option value="clickhouse_server">ClickHouse Server Log</option>
                          <option value="clickhouse_err">ClickHouse Error Log</option>
                          <option value="slow_query">Slow Query</option>
                          <option value="syslog">System Logs</option>
                          <option value="journal">Journal Logs</option>
                        </>
                      ) : (
                        <>
                          <option value="postgresql">PostgreSQL Logs</option>
                          <option value="slow_query">Slow Query Log</option>
                          <option value="syslog">System Logs</option>
                          <option value="journal">Journal Logs</option>
                        </>
                      )}
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                      Lines (Tail)
                    </label>
                    <input
                      type="number"
                      value={logTail}
                      onChange={(e) => setLogTail(Math.max(1, Math.min(10000, parseInt(e.target.value) || 500)))}
                      min={1}
                      max={10000}
                      className="w-full px-3 py-2 border border-gray-300 dark:border-neutral-700 rounded-lg bg-white dark:bg-neutral-800 text-gray-900 dark:text-white focus:ring-2 focus:ring-purple-500 focus:border-transparent"
                      disabled={!selectedNodeIp}
                    />
                  </div>
                  <div className="flex items-end">
                    <button
                      onClick={() => refetchNodeLogs()}
                      disabled={!selectedNodeIp || isLoadingNodeLogs}
                      className="w-full px-4 py-2 bg-purple-600 hover:bg-purple-700 disabled:bg-gray-400 disabled:cursor-not-allowed text-white rounded-lg transition-colors flex items-center justify-center gap-2"
                    >
                      {isLoadingNodeLogs ? (
                        <>
                          <Loader2 className="h-4 w-4 animate-spin" />
                          <span>Loading...</span>
                        </>
                      ) : (
                        <>
                          <RefreshCw className="h-4 w-4" />
                          <span>Refresh</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </div>

              {/* Logs Display */}
              {selectedNodeIp && (
                <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden">
                  <div className="p-4 border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800 flex items-center justify-between">
                    <div>
                      <h3 className="font-semibold text-gray-900 dark:text-white">
                        {nodes.find(n => n.ip === selectedNodeIp)?.hostname || selectedNodeIp}
                      </h3>
                      <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
                        {cloudManaged && selectedLogType === 'postgresql' && 'Latest lines from the Aurora PostgreSQL log file.'}
                        {cloudManaged && selectedLogType === 'slow_query' && 'Lines in the PostgreSQL log that include a duration.'}
                        {cloudManaged && selectedLogType === 'rds_events' && 'RDS events from the last 24 hours.'}
                        {!cloudManaged && selectedLogType === 'postgresql' && 'PostgreSQL log files from /var/log/postgresql/'}
                        {selectedLogType === 'error' && 'MySQL error log from /var/log/mysql/'}
                        {selectedLogType === 'clickhouse_server' && 'ClickHouse server log from /var/log/clickhouse-server/'}
                        {selectedLogType === 'clickhouse_err' && 'ClickHouse error log from /var/log/clickhouse-server/'}
                        {selectedLogType === 'slow_query' && (isClickhouse ? 'Slow query entries from ClickHouse server log' : 'Slow query log (if enabled)')}
                        {selectedLogType === 'general' && 'General query log (if enabled)'}
                        {selectedLogType === 'syslog' && `System logs filtered for ${isMySQL ? 'MySQL' : isClickhouse ? 'ClickHouse' : 'PostgreSQL'}`}
                        {selectedLogType === 'journal' && `Systemd journal logs for ${isMySQL ? 'MySQL/MariaDB' : isClickhouse ? 'clickhouse-server' : 'PostgreSQL'}`}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      {!cloudManaged && (
                      <button
                        onClick={() => handleSshAccess(nodes.find(n => n.ip === selectedNodeIp) || {})}
                        className="flex items-center gap-2 px-3 py-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 text-sm"
                        title="Access logs via SSH"
                      >
                        <Terminal className="h-4 w-4" />
                        <span>SSH Access</span>
                      </button>
                      )}
                    </div>
                  </div>
                  <div className="p-4">
                    {isLoadingNodeLogs ? (
                      <div className="flex items-center justify-center h-64">
                        <Loader2 className="h-8 w-8 animate-spin text-purple-600" />
                      </div>
                    ) : nodeLogs?.error ? (
                      <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
                        <div className="flex items-start gap-2">
                          <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
                          <div>
                            <p className="font-medium text-red-900 dark:text-red-300">Error</p>
                            <p className="text-sm text-red-700 dark:text-red-400 mt-1">
                              {nodeLogs.error}
                            </p>
                          </div>
                        </div>
                      </div>
                    ) : nodeLogs?.lines && nodeLogs.lines.length > 0 ? (
                      <div className="space-y-2">
                        <div className="text-sm text-gray-600 dark:text-neutral-400 mb-2">
                          Showing {nodeLogs.lines.length} lines
                        </div>
                        <div className="bg-black rounded-lg p-4 font-mono text-xs text-green-400 overflow-x-auto max-h-[600px] overflow-y-auto">
                          <pre className="whitespace-pre-wrap">
                            {nodeLogs.lines.join('\n')}
                          </pre>
                        </div>
                      </div>
                    ) : (
                      <div className="text-center py-8 text-gray-500 dark:text-neutral-400">
                        No logs available for this node and log type
                      </div>
                    )}
                  </div>
                </div>
              )}

              {/* Node List (if no node selected) */}
              {!selectedNodeIp && (
                <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden">
                  <div className="p-4 border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                    <h3 className="font-semibold text-gray-900 dark:text-white">Cluster Nodes</h3>
                    <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
                      Select a node above to view its logs
                    </p>
                  </div>
                  <div className="divide-y divide-gray-200 dark:divide-neutral-800">
                    {nodes.map((node, idx) => (
                      <div key={idx} className="p-4 hover:bg-gray-50 dark:hover:bg-neutral-800">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-3">
                            <div className="rounded-lg bg-blue-100 p-2 dark:bg-blue-900/30">
                              <Server className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                            </div>
                            <div>
                              <div className="font-medium text-gray-900 dark:text-white">
                                {node.hostname || node.ip || `Node ${idx + 1}`}
                              </div>
                              <div className="text-sm text-gray-500 dark:text-neutral-400">
                                {node.ip && <span>{node.ip}</span>}
                                {node.role && (
                                  <>
                                    {node.ip && ' • '}
                                    <span className="capitalize">{node.role}</span>
                                  </>
                                )}
                              </div>
                            </div>
                          </div>
                          <div className="flex items-center gap-2">
                            <button
                              onClick={() => {
                                setSelectedNodeIp(node.ip || null);
                              }}
                              className="flex items-center gap-2 px-3 py-2 rounded-lg border border-purple-300 hover:bg-purple-50 dark:border-purple-700 dark:hover:bg-purple-900/30 text-sm text-purple-700 dark:text-purple-400"
                            >
                              <FileText className="h-4 w-4" />
                              <span>View Logs</span>
                            </button>
                            {!cloudManaged && (
                            <button
                              onClick={() => handleSshAccess(node)}
                              className="flex items-center gap-2 px-3 py-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800 text-sm"
                              title="Access logs via SSH"
                            >
                              <Terminal className="h-4 w-4" />
                              <span>SSH Access</span>
                            </button>
                            )}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4">
          {isLoadingJobs ? (
            <div className="flex items-center justify-center h-64">
              <Loader2 className="h-8 w-8 animate-spin text-purple-600" />
            </div>
          ) : jobs.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
              <FileText className="h-12 w-12 mb-4 opacity-50" />
              <p className="text-lg font-medium">No job logs available</p>
              <p className="text-sm mt-1">Job execution logs will appear here</p>
            </div>
          ) : (
            <div className="space-y-2">
              {jobs.map((job: any) => {
                const isExpanded = expandedJobs.has(job.id);
                const isLoading = isLoadingLogs && selectedJobId === job.id;

                return (
                  <div
                    key={job.id}
                    className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden"
                  >
                    <button
                      onClick={() => toggleJobExpansion(job.id)}
                      className="w-full flex items-center justify-between p-4 hover:bg-gray-50 dark:hover:bg-neutral-800 transition-colors"
                    >
                      <div className="flex items-center gap-3 flex-1 text-left">
                        {isExpanded ? (
                          <ChevronDown className="h-5 w-5 text-gray-400" />
                        ) : (
                          <ChevronRight className="h-5 w-5 text-gray-400" />
                        )}
                        <FileText className="h-5 w-5 text-gray-500 dark:text-neutral-400" />
                        <div className="flex-1">
                          <div className="font-medium text-gray-900 dark:text-white">{job.label}</div>
                          <div className="text-sm text-gray-500 dark:text-neutral-400">
                            {job.type} • {job.status} • {job.id.substring(0, 8)}
                          </div>
                        </div>
                      </div>
                      {job.logs_uri && (
                        <a
                          href={job.logs_uri}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-700"
                        >
                          <ExternalLink className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
                        </a>
                      )}
                    </button>

                    {isExpanded && (
                      <div className="border-t border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-900">
                        {isLoading ? (
                          <div className="flex items-center justify-center p-8">
                            <Loader2 className="h-6 w-6 animate-spin text-purple-600" />
                          </div>
                        ) : jobLogs ? (
                          <div className="p-4">
                            <div className="flex items-center justify-between mb-3">
                              <div className="text-sm text-gray-600 dark:text-neutral-400">
                                {jobLogs.total_lines > 0 ? (
                                  <>Showing {jobLogs.logs.length} of {jobLogs.total_lines} lines</>
                                ) : (
                                  <>No logs available</>
                                )}
                              </div>
                              {jobLogs.log_file && (
                                <a
                                  href={`/api/tasks/${job.id}/logs`}
                                  download
                                  className="flex items-center gap-2 px-3 py-1.5 rounded border border-gray-300 hover:bg-gray-100 dark:border-neutral-700 dark:hover:bg-neutral-800 text-sm"
                                >
                                  <Download className="h-4 w-4" />
                                  <span>Download</span>
                                </a>
                              )}
                            </div>
                            {jobLogs.logs.length > 0 ? (
                              <div className="bg-black rounded-lg p-4 font-mono text-xs text-green-400 overflow-x-auto max-h-96 overflow-y-auto">
                                <pre className="whitespace-pre-wrap">
                                  {jobLogs.logs.join('\n')}
                                </pre>
                              </div>
                            ) : jobLogs.error_message ? (
                              <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
                                <div className="flex items-start gap-2">
                                  <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
                                  <div>
                                    <p className="font-medium text-red-900 dark:text-red-300">Error</p>
                                    <p className="text-sm text-red-700 dark:text-red-400 mt-1">
                                      {jobLogs.error_message}
                                    </p>
                                  </div>
                                </div>
                              </div>
                            ) : (
                              <div className="text-center py-8 text-gray-500 dark:text-neutral-400">
                                No logs available for this job
                              </div>
                            )}
                          </div>
                        ) : (
                          <div className="p-4 text-center text-gray-500 dark:text-neutral-400">
                            Failed to load logs
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* SSH Access Modal */}
      {showSshModal && sshNode && (
        <>
          <div
            className="fixed inset-0 bg-black/50 z-40"
            onClick={() => {
              setShowSshModal(false);
              setSshNode(null);
            }}
          />
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
            <div
              className="bg-white dark:bg-neutral-900 rounded-xl border border-gray-200 dark:border-neutral-800 shadow-xl max-w-2xl w-full max-h-[90vh] overflow-y-auto"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="p-6">
                <div className="flex items-center justify-between mb-4">
                  <div>
                    <h3 className="text-xl font-bold text-gray-900 dark:text-white">SSH Access</h3>
                    <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
                      {sshNode.hostname || sshNode.ip || 'Node'}
                    </p>
                  </div>
                  <button
                    onClick={() => {
                      setShowSshModal(false);
                      setSshNode(null);
                    }}
                    className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-neutral-800"
                  >
                    <X className="h-5 w-5 text-gray-500 dark:text-neutral-400" />
                  </button>
                </div>

                <div className="space-y-4">
                  {/* SSH Command */}
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                      SSH Command
                    </label>
                    <div className="flex items-center gap-2">
                      <div className="flex-1 bg-gray-50 dark:bg-neutral-800 rounded-lg p-3 font-mono text-sm">
                        {getSshCommand(sshNode)}
                      </div>
                      <button
                        onClick={() => copyToClipboard(getSshCommand(sshNode), 'command')}
                        className="p-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
                        title="Copy command"
                      >
                        {copiedField === 'command' ? (
                          <Check className="h-4 w-4 text-green-600" />
                        ) : (
                          <Copy className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Connection Info */}
                  <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-4">
                    <h4 className="font-semibold text-blue-900 dark:text-blue-300 mb-2">Connection Information</h4>
                    <div className="space-y-2 text-sm">
                      <div className="flex items-center justify-between">
                        <span className="text-blue-700 dark:text-blue-400">Host:</span>
                        <span className="font-mono text-blue-900 dark:text-blue-300">
                          {sshNode.ip || sshNode.hostname || '—'}
                        </span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-blue-700 dark:text-blue-400">Hostname:</span>
                        <span className="font-mono text-blue-900 dark:text-blue-300">
                          {sshNode.hostname || sshNode.ip || '—'}
                        </span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-blue-700 dark:text-blue-400">Default User:</span>
                        <span className="font-mono text-blue-900 dark:text-blue-300">root</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span className="text-blue-700 dark:text-blue-400">Default Port:</span>
                        <span className="font-mono text-blue-900 dark:text-blue-300">22</span>
                      </div>
                    </div>
                  </div>

                  {/* Quick Commands */}
                  <div>
                    <h4 className="font-semibold text-gray-900 dark:text-white mb-2">Quick Commands</h4>
                    <div className="space-y-2">
                      {(isClickhouse
                        ? [
                            { label: 'View ClickHouse server log', command: 'tail -f /var/log/clickhouse-server/clickhouse-server.log' },
                            { label: 'View ClickHouse error log', command: 'tail -f /var/log/clickhouse-server/clickhouse-server.err.log' },
                            { label: 'View system logs', command: 'tail -f /var/log/syslog' },
                            { label: 'View ClickHouse service status', command: 'systemctl status clickhouse-server' },
                            { label: 'View ClickHouse journal logs', command: 'journalctl -u clickhouse-server -f' },
                          ]
                        : isMySQL
                          ? [
                              { label: 'View MySQL error log', command: 'tail -f /var/log/mysql/error.log' },
                              { label: 'View system logs', command: 'tail -f /var/log/syslog' },
                              { label: 'View MySQL service status', command: 'systemctl status mysql' },
                              { label: 'View MySQL journal logs', command: 'journalctl -u mysql -f' },
                            ]
                          : [
                              { label: 'View PostgreSQL logs', command: 'tail -f /var/log/postgresql/postgresql-*.log' },
                              { label: 'View system logs', command: 'tail -f /var/log/syslog' },
                              { label: 'View PostgreSQL service status', command: 'systemctl status postgresql' },
                              { label: 'View PostgreSQL journal logs', command: 'journalctl -u postgresql -f' },
                            ]
                      ).map((item, idx) => (
                        <div key={idx} className="flex items-center gap-2">
                          <div className="flex-1 bg-gray-50 dark:bg-neutral-800 rounded-lg p-2 font-mono text-xs">
                            {item.command}
                          </div>
                          <button
                            onClick={() => copyToClipboard(item.command, `cmd-${idx}`)}
                            className="p-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
                            title={`Copy: ${item.label}`}
                          >
                            {copiedField === `cmd-${idx}` ? (
                              <Check className="h-4 w-4 text-green-600" />
                            ) : (
                              <Copy className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
                            )}
                          </button>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Instructions */}
                  <div className="bg-gray-50 dark:bg-neutral-800 rounded-lg p-4">
                    <h4 className="font-semibold text-gray-900 dark:text-white mb-2">Instructions</h4>
                    <ol className="list-decimal list-inside space-y-1 text-sm text-gray-600 dark:text-neutral-400">
                      <li>Copy the SSH command above</li>
                      <li>Open your terminal</li>
                      <li>Paste and run the command</li>
                      <li>Enter your SSH password or use SSH key authentication</li>
                      <li>Use the quick commands above to view logs</li>
                    </ol>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

