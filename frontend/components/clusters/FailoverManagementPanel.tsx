"use client";
import { useState, useEffect, useRef } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, Loader2, AlertCircle, Eye, History, RotateCcw, Play, X, CheckCircle2, XCircle, Clock } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface FailoverPreview {
  current_primary?: {
    name: string;
    ip?: string;
    role: string;
  };
  candidate_replica?: {
    name: string;
    ip?: string;
    role: string;
  };
  replication_lag_seconds?: number;
  estimated_downtime_seconds?: number;
  prerequisites_met?: boolean;
  warnings?: string[];
  /** ClickHouse: failover is managed by Keeper */
  failover_managed_by?: string;
  message?: string;
}

interface FailoverHistoryItem {
  id: string;
  type: string;
  timestamp: string;
  status: string;
  started_at?: string;
  completed_at?: string;
  duration_seconds?: number;
  candidate_node_id?: string;
  replica_node_id?: string;
  force?: boolean;
  error_message?: string;
}

interface FailoverManagementPanelProps {
  clusterId: string;
  cluster: any;
  triggerPreview?: boolean;
  setTriggerPreview?: (value: boolean) => void;
}

export function FailoverManagementPanel({ clusterId, cluster, triggerPreview = false, setTriggerPreview }: FailoverManagementPanelProps) {
  const [showPreviewModal, setShowPreviewModal] = useState(false);
  const [showHistoryModal, setShowHistoryModal] = useState(false);
  const [candidateNodeId, setCandidateNodeId] = useState<string | null>(null);
  const [skipHealthCheck, setSkipHealthCheck] = useState(false);
  const queryClient = useQueryClient();

  // Listen for triggerPreview prop change
  useEffect(() => {
    if (triggerPreview) {
      setShowPreviewModal(true);
      // Reset the trigger if callback is provided
      if (setTriggerPreview) {
        setTriggerPreview(false);
      }
    }
  }, [triggerPreview, setTriggerPreview]);

  const { data: previewData, isLoading: previewLoading, error: previewError, refetch: refetchPreview } = useQuery({
    queryKey: ['failover-preview', clusterId, candidateNodeId],
    queryFn: async () => {
      const params = candidateNodeId ? `?candidate_node_id=${candidateNodeId}` : '';
      const response = await fetch(`/api/clusters/${clusterId}/failover/preview${params}`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        const errorMessage = errorData.error || errorData.detail || 'Failed to fetch failover preview';
        throw new Error(errorMessage);
      }
      const data = await response.json();
      // Handle both old format (with preview wrapper) and new format
      return (data.preview || data) as FailoverPreview;
    },
    enabled: showPreviewModal && Boolean(clusterId),
    retry: false,
  });

  const { data: historyData, isLoading: historyLoading, refetch: refetchHistory } = useQuery({
    queryKey: ['failover-history', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/failover/history?limit=50`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch failover history');
      }
      return response.json() as Promise<{ failovers: FailoverHistoryItem[]; total: number }>;
    },
    enabled: showHistoryModal && Boolean(clusterId),
    refetchInterval: showHistoryModal ? 10000 : false,
  });

  const failoverMutation = useMutation({
    mutationFn: async (payload: { target_node?: string; candidate_node_id?: string; action?: string; force?: boolean; skip_health_check?: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/failover`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        const errorMessage = errorData.error || errorData.detail || 'Failed to trigger failover';
        throw new Error(errorMessage);
      }
      const data = await response.json();
      return data;
    },
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['failover-history', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['clusters', clusterId] });
      setShowPreviewModal(false);
      
      // If job ID is returned, poll for job status to show detailed error if it fails
      if (data.job?.id) {
        const jobId = data.job.id;
        // Poll job status for up to 5 minutes
        const maxAttempts = 60; // 5 minutes with 5s interval
        let attempts = 0;
        const pollInterval = setInterval(async () => {
          attempts++;
          try {
            const jobResponse = await fetch(`/api/tasks/${jobId}`);
            if (jobResponse.ok) {
              const jobData = await jobResponse.json();
              if (jobData.status === 'failed' || jobData.status === 'succeeded') {
                clearInterval(pollInterval);
                if (jobData.status === 'failed') {
                  const errorMsg = jobData.error_message || 'Failover failed';
                  // Show detailed error message (truncate if too long)
                  const displayMsg = errorMsg.length > 500 
                    ? errorMsg.substring(0, 500) + '...' 
                    : errorMsg;
                  toast.error(`Failover Failed: ${displayMsg}`, { 
                    autoClose: 15000,
                    style: { whiteSpace: 'pre-wrap', maxWidth: '600px' }
                  });
                } else {
                  toast.success('Failover completed successfully');
                }
                queryClient.invalidateQueries({ queryKey: ['failover-history', clusterId] });
                queryClient.invalidateQueries({ queryKey: ['clusters', clusterId] });
              }
            }
          } catch (e) {
            // Ignore polling errors
          }
          if (attempts >= maxAttempts) {
            clearInterval(pollInterval);
          }
        }, 5000); // Poll every 5 seconds
      } else {
        toast.success('Manual failover initiated');
      }
    },
    onError: (error: Error) => {
      const errorMessage = error.message || 'Failed to trigger failover';
      // Show detailed error message (truncate if too long)
      const displayMsg = errorMessage.length > 500 
        ? errorMessage.substring(0, 500) + '...' 
        : errorMessage;
      toast.error(`Failover Error: ${displayMsg}`, { 
        autoClose: 15000,
        style: { whiteSpace: 'pre-wrap', maxWidth: '600px' }
      });
    },
  });

  const rollbackMutation = useMutation({
    mutationFn: async (failoverId?: string) => {
      const params = failoverId ? `?failover_id=${failoverId}` : '';
      const response = await fetch(`/api/clusters/${clusterId}/failover/rollback${params}`, {
        method: 'POST',
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to rollback failover');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['failover-history', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['clusters', clusterId] });
      toast.success('Failover rollback initiated');
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to rollback failover');
    },
  });

  const handlePreview = () => {
    setShowPreviewModal(true);
    refetchPreview();
  };

  const handleFailover = (force: boolean = false) => {
    if (!previewData) return;
    
    const confirmMessage = skipHealthCheck 
      ? `⚠️ WARNING: You are about to trigger failover with health check SKIPPED. This is dangerous and may cause data loss. Are you absolutely sure?`
      : force
      ? `⚠️ WARNING: You are about to trigger FORCE failover. This may proceed even if replica is not fully ready. Are you sure?`
      : `Are you sure you want to trigger failover? This will cause a brief interruption in write operations.`;
    
    if (!confirm(confirmMessage)) {
      return;
    }
    
    // Use IP from preview data if available, otherwise use candidate_node_id
    const target_node = previewData.candidate_replica?.ip || previewData.candidate_replica?.name || candidateNodeId;
    if (!target_node) {
      toast.error('No target node specified');
      return;
    }
    failoverMutation.mutate({
      target_node,
      candidate_node_id: candidateNodeId || undefined,
      action: force ? 'failover' : 'switchover',
      force: force || skipHealthCheck, // Force if either force or skip_health_check is enabled
      skip_health_check: skipHealthCheck,
    });
  };

  const handleRollback = (failoverId?: string) => {
    if (!confirm(`Are you sure you want to rollback the failover? This will cause a brief interruption in write operations.`)) {
      return;
    }
    rollbackMutation.mutate(failoverId);
  };

  // Get replica nodes for candidate selection — never offer LB/pooler infra roles
  const INFRA_ROLES = new Set(['haproxy', 'load_balancer', 'proxysql', 'pgbouncer', 'pooler', 'sentinel']);
  const REPLICA_ROLES = new Set(['replica', 'standby', 'secondary', 'follower', 'slave']);
  const replicaNodes = cluster?.nodes?.filter((n: any) => {
    const dbRole = (n.role || '').toLowerCase();
    if (!dbRole || INFRA_ROLES.has(dbRole)) return false;
    if (dbRole === 'primary' || dbRole === 'leader' || dbRole === 'master') return false;
    return REPLICA_ROLES.has(dbRole);
  }) || [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Failover Management</h3>
          <p className="text-sm text-gray-500 dark:text-neutral-400">
            Manage manual failover operations and view history
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowHistoryModal(true)}
            className="flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
            <History className="h-4 w-4" />
            View History
          </button>
          <button
            onClick={handlePreview}
            className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700"
          >
            <Eye className="h-4 w-4" />
            Preview Failover
          </button>
        </div>
      </div>

      {/* Quick Actions */}
      <div className="grid gap-4 sm:grid-cols-3">
        <button
          onClick={() => setShowPreviewModal(true)}
          className="rounded-lg border border-gray-200 bg-white p-4 text-left hover:bg-gray-50 dark:border-neutral-800 dark:bg-neutral-900 dark:hover:bg-neutral-800 transition-colors"
        >
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-blue-100 p-2 dark:bg-blue-900/30">
              <Eye className="h-5 w-5 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <p className="text-sm font-medium text-gray-900 dark:text-white">Preview</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Dry-run failover</p>
            </div>
          </div>
        </button>
        <button
          onClick={() => setShowHistoryModal(true)}
          className="rounded-lg border border-gray-200 bg-white p-4 text-left hover:bg-gray-50 dark:border-neutral-800 dark:bg-neutral-900 dark:hover:bg-neutral-800 transition-colors"
        >
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-purple-100 p-2 dark:bg-purple-900/30">
              <History className="h-5 w-5 text-purple-600 dark:text-purple-400" />
            </div>
            <div>
              <p className="text-sm font-medium text-gray-900 dark:text-white">History</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">View past operations</p>
            </div>
          </div>
        </button>
        <button
          onClick={() => {
            if (confirm('Are you sure you want to rollback the last failover? This will cause a brief interruption in write operations.')) {
              handleRollback();
            }
          }}
          className="rounded-lg border border-gray-200 bg-white p-4 text-left hover:bg-gray-50 dark:border-neutral-800 dark:bg-neutral-900 dark:hover:bg-neutral-800 transition-colors"
        >
          <div className="flex items-center gap-3">
            <div className="rounded-lg bg-emerald-100 p-2 dark:bg-emerald-900/30">
              <RotateCcw className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
            </div>
            <div>
              <p className="text-sm font-medium text-gray-900 dark:text-white">Rollback</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Revert failover</p>
            </div>
          </div>
        </button>
      </div>

      {/* Preview Modal */}
      {showPreviewModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="relative w-full max-w-2xl rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Failover Preview</h3>
              <button
                onClick={() => {
                  setShowPreviewModal(false);
                  setCandidateNodeId(null);
                }}
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6 space-y-4">
              {previewLoading ? (
                <div className="flex items-center justify-center p-8">
                  <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
                </div>
              ) : previewError ? (
                <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
                  <div className="flex items-start gap-3">
                    <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400 mt-0.5" />
                    <div className="flex-1">
                      <p className="text-sm font-semibold text-red-800 dark:text-red-300">Preview Error</p>
                      <p className="mt-1 text-sm text-red-700 dark:text-red-400">
                        {previewError instanceof Error ? previewError.message : 'Failed to load preview data'}
                      </p>
                      {previewError instanceof Error && previewError.message.includes('not a replica') && (
                        <div className="mt-3 rounded-lg border border-red-300 bg-red-100 p-3 dark:border-red-800 dark:bg-red-900/30">
                          <p className="text-xs font-medium text-red-800 dark:text-red-300">
                            💡 Solution: The selected node is not a replica in Patroni cluster. This can happen if:
                          </p>
                          <ul className="mt-2 space-y-1 text-xs text-red-700 dark:text-red-400">
                            <li>• The node role in database is outdated</li>
                            <li>• The node is currently the leader/primary</li>
                            <li>• Please select a different node or use "Auto-select best replica"</li>
                          </ul>
                          <button
                            onClick={() => {
                              setCandidateNodeId(null);
                              refetchPreview();
                            }}
                            className="mt-3 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-red-700"
                          >
                            Use Auto-Select
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              ) : previewData?.failover_managed_by ? (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 dark:border-amber-800 dark:bg-amber-900/20">
                  <div className="flex items-start gap-3">
                    <AlertCircle className="h-6 w-6 text-amber-600 dark:text-amber-400 shrink-0 mt-0.5" />
                    <div>
                      <h4 className="font-semibold text-amber-900 dark:text-amber-200">
                        {previewData.failover_managed_by}
                      </h4>
                      <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
                        {previewData.message || 'Failover for this engine is managed externally. Use Manage → Operations for node status.'}
                      </p>
                    </div>
                  </div>
                </div>
              ) : previewData ? (
                <>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                      <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        Current Primary
                      </p>
                      <p className="mt-1 text-sm font-medium text-gray-900 dark:text-white">
                        {previewData.current_primary?.name || 'Unknown'}
                      </p>
                      {previewData.current_primary?.ip && (
                        <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
                          {previewData.current_primary.ip}
                        </p>
                      )}
                    </div>
                    <div className="rounded-lg border border-purple-200 bg-purple-50 p-4 dark:border-purple-900 dark:bg-purple-950/20">
                      <p className="text-xs font-semibold uppercase tracking-wide text-purple-600 dark:text-purple-400">
                        Candidate Replica
                      </p>
                      <p className="mt-1 text-sm font-medium text-purple-900 dark:text-purple-300">
                        {previewData.candidate_replica?.name || 'Unknown'}
                      </p>
                      {previewData.candidate_replica?.ip && (
                        <p className="mt-1 text-xs text-purple-700 dark:text-purple-400">
                          {previewData.candidate_replica.ip}
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="space-y-3">
                    <div className="flex items-center justify-between rounded-lg border border-gray-200 bg-white p-3 dark:border-neutral-700 dark:bg-neutral-800">
                      <span className="text-sm text-gray-600 dark:text-neutral-400">Replication Lag</span>
                      <span className="text-sm font-medium text-gray-900 dark:text-white">
                        {previewData.replication_lag_seconds != null 
                          ? `${previewData.replication_lag_seconds.toFixed(2)}s`
                          : 'N/A'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between rounded-lg border border-gray-200 bg-white p-3 dark:border-neutral-700 dark:bg-neutral-800">
                      <span className="text-sm text-gray-600 dark:text-neutral-400">Estimated Downtime</span>
                      <span className="text-sm font-medium text-gray-900 dark:text-white">
                        {previewData.estimated_downtime_seconds != null
                          ? `${previewData.estimated_downtime_seconds.toFixed(2)}s`
                          : 'N/A'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between rounded-lg border border-gray-200 bg-white p-3 dark:border-neutral-700 dark:bg-neutral-800">
                      <span className="text-sm text-gray-600 dark:text-neutral-400">Prerequisites</span>
                      {previewData.prerequisites_met ? (
                        <span className="flex items-center gap-1 text-sm font-medium text-emerald-600 dark:text-emerald-400">
                          <CheckCircle2 className="h-4 w-4" />
                          Met
                        </span>
                      ) : (
                        <span className="flex items-center gap-1 text-sm font-medium text-red-600 dark:text-red-400">
                          <XCircle className="h-4 w-4" />
                          Not Met
                        </span>
                      )}
                    </div>
                  </div>

                  {previewData.warnings && previewData.warnings.length > 0 && (
                    <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-900 dark:bg-amber-950/20">
                      <div className="flex items-start gap-3">
                        <AlertCircle className="h-5 w-5 text-amber-600 dark:text-amber-400 mt-0.5" />
                        <div>
                          <p className="text-sm font-semibold text-amber-800 dark:text-amber-300">Warnings</p>
                          <ul className="mt-2 space-y-1">
                            {previewData.warnings.map((warning, idx) => (
                              <li key={idx} className="text-sm text-amber-700 dark:text-amber-400">
                                • {warning}
                              </li>
                            ))}
                          </ul>
                        </div>
                      </div>
                    </div>
                  )}

                  {replicaNodes.length > 0 && (
                    <div>
                      <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                        Select Candidate Replica (optional)
                      </label>
                      <select
                        value={candidateNodeId || ''}
                        onChange={(e) => {
                          setCandidateNodeId(e.target.value || null);
                          refetchPreview();
                        }}
                        className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 focus:border-purple-500 focus:outline-none focus:ring-2 focus:ring-purple-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      >
                        <option value="">Auto-select best replica</option>
                        {replicaNodes.map((node: any) => (
                          <option key={node.id} value={node.id}>
                            {node.hostname || node.ip} ({node.role})
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                  {/* Advanced Options */}
                  <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                    <p className="text-sm font-semibold text-gray-900 dark:text-white mb-3">Advanced Options</p>
                    <div className="space-y-2">
                      <label className="flex items-start gap-3 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={skipHealthCheck}
                          onChange={(e) => setSkipHealthCheck(e.target.checked)}
                          className="mt-0.5 h-4 w-4 rounded border-gray-300 text-purple-600 focus:ring-purple-500 dark:border-neutral-600 dark:bg-neutral-700"
                        />
                        <div className="flex-1">
                          <span className="text-sm font-medium text-gray-900 dark:text-white">
                            Skip Health Check
                          </span>
                          <p className="mt-0.5 text-xs text-gray-600 dark:text-neutral-400">
                            ⚠️ Dangerous: Skip waiting for replica to reach healthy state. Use only if replica is known to be ready.
                          </p>
                        </div>
                      </label>
                    </div>
                  </div>
                </>
              ) : (
                <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
                  <div className="flex items-center gap-2">
                    <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
                    <p className="text-sm text-red-800 dark:text-red-300">
                      Failed to load preview data
                    </p>
                  </div>
                </div>
              )}
            </div>
            <div className="flex items-center justify-end gap-3 border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
              <button
                onClick={() => {
                  setShowPreviewModal(false);
                  setCandidateNodeId(null);
                }}
                className="rounded-lg border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
              >
                Cancel
              </button>
              {previewData && !previewData.failover_managed_by && (
                <>
                  <button
                    onClick={() => handleFailover(false)}
                    disabled={failoverMutation.isPending || !previewData.prerequisites_met}
                    className="rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {failoverMutation.isPending ? (
                      <span className="flex items-center gap-2">
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Initiating...
                      </span>
                    ) : (
                      <span className="flex items-center gap-2">
                        <Play className="h-4 w-4" />
                        Trigger Failover
                      </span>
                    )}
                  </button>
                  <button
                    onClick={() => handleFailover(true)}
                    disabled={failoverMutation.isPending}
                    className="rounded-lg border border-red-200 bg-red-50 px-4 py-2 text-sm font-medium text-red-700 hover:bg-red-100 dark:border-red-900 dark:bg-red-950/20 dark:text-red-300 dark:hover:bg-red-900/30"
                  >
                    Force Failover
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {/* History Modal */}
      {showHistoryModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="relative w-full max-w-4xl rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Failover History</h3>
              <button
                onClick={() => setShowHistoryModal(false)}
                className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-6">
              {historyLoading ? (
                <div className="flex items-center justify-center p-8">
                  <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
                </div>
              ) : historyData && historyData.failovers && historyData.failovers.length > 0 ? (
                <div className="space-y-4">
                  <div className="overflow-x-auto">
                    <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-800">
                      <thead className="bg-gray-50 dark:bg-neutral-800">
                        <tr>
                          <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Timestamp
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Type
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Status
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Duration
                          </th>
                          <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Details
                          </th>
                          <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                            Actions
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-800 dark:bg-neutral-900">
                        {historyData.failovers.map((failover) => (
                          <tr key={failover.id} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              {new Date(failover.timestamp).toLocaleString()}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-semibold text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
                                {failover.type.replace('_', ' ')}
                              </span>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm">
                              {failover.status === 'succeeded' || failover.status === 'completed' ? (
                                <span className="flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                                  <CheckCircle2 className="h-4 w-4" />
                                  {failover.status}
                                </span>
                              ) : failover.status === 'failed' || failover.status === 'error' ? (
                                <span className="flex items-center gap-1 text-red-600 dark:text-red-400">
                                  <XCircle className="h-4 w-4" />
                                  {failover.status}
                                </span>
                              ) : (
                                <span className="flex items-center gap-1 text-gray-600 dark:text-neutral-400">
                                  <Clock className="h-4 w-4" />
                                  {failover.status}
                                </span>
                              )}
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              {failover.duration_seconds ? `${failover.duration_seconds.toFixed(2)}s` : '—'}
                            </td>
                            <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                              <div className="space-y-1">
                                {failover.candidate_node_id && (
                                  <p className="text-xs">Candidate: {failover.candidate_node_id}</p>
                                )}
                                {failover.replica_node_id && (
                                  <p className="text-xs">Replica: {failover.replica_node_id}</p>
                                )}
                                {failover.force && (
                                  <p className="text-xs text-amber-600 dark:text-amber-400">Force: true</p>
                                )}
                                {failover.error_message && (
                                  <p className="text-xs text-red-600 dark:text-red-400">{failover.error_message}</p>
                                )}
                              </div>
                            </td>
                            <td className="whitespace-nowrap px-4 py-3 text-right text-sm">
                              {failover.status === 'succeeded' && (
                                <button
                                  onClick={() => handleRollback(failover.id)}
                                  disabled={rollbackMutation.isPending}
                                  className="rounded-lg p-2 text-gray-600 hover:bg-emerald-50 hover:text-emerald-600 dark:text-neutral-400 dark:hover:bg-emerald-950/20 dark:hover:text-emerald-400"
                                  title="Rollback this failover"
                                >
                                  {rollbackMutation.isPending ? (
                                    <Loader2 className="h-4 w-4 animate-spin" />
                                  ) : (
                                    <RotateCcw className="h-4 w-4" />
                                  )}
                                </button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="text-center text-sm text-gray-500 dark:text-neutral-400">
                    Total: {historyData?.total || historyData?.failovers?.length || 0} operations
                  </div>
                </div>
              ) : (
                <div className="rounded-lg border border-gray-200 bg-gray-50 p-8 text-center dark:border-neutral-700 dark:bg-neutral-800">
                  <History className="mx-auto h-12 w-12 text-gray-400" />
                  <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
                    No failover history found
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}





