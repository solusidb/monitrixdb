"use client";
import { useState, useEffect, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { X, Loader2, CheckCircle2, XCircle, Download, Clock, Trash2 } from 'lucide-react';
import { api } from '@/lib/api';
import { toast } from 'react-toastify';
import { TypedConfirmDialog } from '@/components/ui/TypedConfirmDialog';

// Helper function to format duration nicely
function formatDuration(seconds: number): string {
  if (seconds < 0) return '-';
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return secs > 0 ? `${mins}m ${secs}s` : `${mins}m`;
  }
  const hours = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`;
}

// Helper function to calculate job duration
function calculateDuration(startedAt: string | null, completedAt: string | null, status: string): number {
  if (!startedAt) return -1;
  
  const startTime = new Date(startedAt).getTime();
  
  // If job is finished (succeeded or failed), use completed_at
  if ((status === 'succeeded' || status === 'failed') && completedAt) {
    return Math.floor((new Date(completedAt).getTime() - startTime) / 1000);
  }
  
  // For running jobs, use current time
  return Math.floor((Date.now() - startTime) / 1000);
}

interface ClusterDeletionProgressProps {
  clusterId: string;
  clusterName?: string;
  jobId: string;
  onComplete?: () => void;
  onClose?: () => void;
  onFailure?: (errorMessage?: string) => void;
  /** When user retries with force, parent should set the new job id so this modal tracks the new job */
  onJobCreated?: (newJobId: string) => void;
}

export function ClusterDeletionProgress({ 
  clusterId, 
  clusterName = '',
  jobId, 
  onComplete, 
  onClose,
  onFailure,
  onJobCreated,
}: ClusterDeletionProgressProps) {
  const router = useRouter();
  const [forceConfirmOpen, setForceConfirmOpen] = useState(false);
  const [forceBusy, setForceBusy] = useState(false);
  const [logs, setLogs] = useState<string>('');
  const [logOffset, setLogOffset] = useState(0);
  const [autoScroll, setAutoScroll] = useState(true);
  const [isInitialLoad, setIsInitialLoad] = useState(true);
  const logsEndRef = useRef<HTMLDivElement>(null);
  const logsContainerRef = useRef<HTMLDivElement>(null);
  const failureHandledRef = useRef(false);
  const logsRef = useRef<string>(''); // Ref to track current logs without causing re-renders

  // Reset logs state when jobId changes (e.g. after force-delete retry)
  useEffect(() => {
    setLogs('');
    setIsInitialLoad(true);
    setLogOffset(0);
    logsRef.current = '';
    logOffsetRef.current = 0;
  }, [jobId]);

  // Poll job status (must use api client so Bearer token is sent)
  const { data: jobStatus } = useQuery({
    queryKey: ['job', jobId],
    queryFn: async () => {
      const { data } = await api.get(`/tasks/${jobId}`, {
        params: { t: Date.now() },
        headers: { 'Cache-Control': 'no-cache' },
      });
      return data;
    },
    refetchInterval: (query) => {
      // Stop polling if job is completed
      const data = query.state.data;
      if (data?.status === 'succeeded' || data?.status === 'failed') {
        return false;
      }
      return 2000; // Poll every 2 seconds
    },
    gcTime: 0, // Don't cache to always get fresh data
    staleTime: 0, // Always consider data stale
  });

  // Poll logs with incremental loading
  // Use a ref to track the latest logOffset without causing re-renders
  const logOffsetRef = useRef(0);
  const isInitialLoadRef = useRef(true);
  
  // Sync refs with state
  useEffect(() => {
    logOffsetRef.current = logOffset;
    isInitialLoadRef.current = isInitialLoad;
    logsRef.current = logs;
  }, [logOffset, isInitialLoad, logs]);

  const { data: logData, error: logError } = useQuery({
    queryKey: ['job-logs', jobId],
    queryFn: async () => {
      try {
        // Use refs to get the latest values without causing query key changes
        const currentOffset = logOffsetRef.current;
        const isInitial = isInitialLoadRef.current;
        
        // For initial load, get last 100 lines (tail)
        // For subsequent loads, use offset
        const { data } = await api.get(`/tasks/${jobId}/logs`, {
          params: isInitial
            ? { tail: 100, t: Date.now() }
            : { offset: currentOffset, t: Date.now() },
          headers: { 'Cache-Control': 'no-cache' },
        });
        return data;
      } catch (error: any) {
        console.error('Error fetching logs:', error);
        return { logs: '', offset: logOffsetRef.current, error: error.message };
      }
    },
    refetchInterval: (data) => {
      // Stop polling if job is completed
      if (jobStatus?.status === 'succeeded' || jobStatus?.status === 'failed') {
        return false;
      }
      return 1500; // Poll logs every 1.5 seconds
    },
    enabled: !!jobId,
    retry: 2,
    // Don't cache to always get fresh data
    gcTime: 0,
    staleTime: 0,
  });

  // Update logs when new data arrives
  useEffect(() => {
    if (!logData) return;
    
    // Handle error case
    if (logData.error) {
      setLogs(prev => prev + `\n[Error fetching logs: ${logData.error}]\n`);
      return;
    }
    
    // Handle logs
    if (logData.logs === undefined && logData.log === undefined) {
      // No logs in response
      if (isInitialLoad) {
        setLogs('Waiting for logs...\n');
      }
      return;
    }
    
    // Get logs from either 'logs' or 'log' field
    const newLogs = logData.logs !== undefined ? logData.logs : logData.log;
    if (newLogs === undefined || newLogs === null) {
      if (isInitialLoad) {
        setLogs('Waiting for logs...\n');
      }
      return;
    }
    
    const newLogsString = typeof newLogs === 'string' ? newLogs : String(newLogs || '');
    
    if (isInitialLoad) {
      // First load: replace with full logs
      setLogs(newLogsString);
      logsRef.current = newLogsString; // Update ref
      setIsInitialLoad(false);
      
      // Set offset for next poll
      if (logData.offset !== undefined) {
        setLogOffset(logData.offset);
      } else if (logData.total_lines !== undefined) {
        setLogOffset(logData.total_lines);
      } else if (newLogsString) {
        const lineCount = newLogsString.split('\n').length;
        setLogOffset(lineCount);
      }
    } else {
      // Subsequent loads: append only new lines
      // Use ref to get current logs without dependency
      const currentLogs = logsRef.current;
      const currentLines = currentLogs.split('\n');
      const newLines = newLogsString.split('\n');
      
      // Determine new offset
      const newOffset = logData.offset !== undefined 
        ? logData.offset 
        : (logData.total_lines !== undefined 
          ? logData.total_lines 
          : newLines.length);
      
      // Check if we have new content
      if (newOffset > logOffset) {
        // We have new content - append lines after current offset
        const linesToAppend = newLines.slice(logOffset);
        
        if (linesToAppend.length > 0) {
          setLogs(prev => {
            const prevLogs = typeof prev === 'string' ? prev : '';
            const combined = prevLogs + (prevLogs && !prevLogs.endsWith('\n') ? '\n' : '') + linesToAppend.join('\n');
            // Keep only last 50000 characters to avoid memory issues
            const result = combined.length > 50000 ? combined.slice(-50000) : combined;
            logsRef.current = result; // Update ref
            return result;
          });
        }
        
        // Update offset
        setLogOffset(newOffset);
      } else if (newLines.length > currentLines.length) {
        // Fallback: if offset didn't change but we have more lines, append the difference
        const linesToAppend = newLines.slice(currentLines.length);
        if (linesToAppend.length > 0) {
          setLogs(prev => {
            const prevLogs = typeof prev === 'string' ? prev : '';
            const combined = prevLogs + (prevLogs && !prevLogs.endsWith('\n') ? '\n' : '') + linesToAppend.join('\n');
            const result = combined.length > 50000 ? combined.slice(-50000) : combined;
            logsRef.current = result; // Update ref
            return result;
          });
          setLogOffset(newLines.length);
        }
      }
    }
  }, [logData, isInitialLoad, logOffset]);

  // Auto-scroll to bottom
  useEffect(() => {
    if (autoScroll && logsEndRef.current) {
      logsEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [logs, autoScroll]);

  // Handle scroll to detect user scrolling up
  const handleScroll = () => {
    if (logsContainerRef.current) {
      const { scrollTop, scrollHeight, clientHeight } = logsContainerRef.current;
      const isAtBottom = scrollHeight - scrollTop - clientHeight < 50;
      setAutoScroll(isAtBottom);
    }
  };

  // Notify completion
  useEffect(() => {
    if (jobStatus?.status === 'succeeded' && onComplete) {
      setTimeout(() => {
        onComplete();
      }, 2000);
    }
  }, [jobStatus?.status, onComplete]);

  // Notify failure
  useEffect(() => {
    if (jobStatus?.status === 'failed' && !failureHandledRef.current) {
      failureHandledRef.current = true;
      if (onFailure) {
        onFailure(jobStatus?.error_message);
      }
    }
  }, [jobStatus?.status, jobStatus?.error_message, onFailure]);

  const statusColors: Record<string, string> = {
    queued: 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400',
    running: 'bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400',
    succeeded: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    failed: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
  };

  const statusIcons: Record<string, any> = {
    queued: Clock,
    running: Loader2,
    succeeded: CheckCircle2,
    failed: XCircle,
  };

  const StatusIcon = statusIcons[jobStatus?.status || 'queued'] || Loader2;
  const isRunning = jobStatus?.status === 'running' || jobStatus?.status === 'queued';

  return (
    <>
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="w-full max-w-4xl mx-4 bg-white dark:bg-neutral-900 rounded-lg shadow-xl border border-gray-200 dark:border-neutral-800 flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="flex items-center justify-between p-6 border-b border-gray-200 dark:border-neutral-800">
          <div className="flex items-center gap-3">
            <StatusIcon 
              className={`h-5 w-5 ${isRunning ? 'animate-spin' : ''}`}
              style={{ color: jobStatus?.status === 'succeeded' ? 'green' : jobStatus?.status === 'failed' ? 'red' : 'blue' }}
            />
            <div>
              <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
                Cluster Deletion
              </h2>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                {clusterId}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <span className={`rounded-full px-3 py-1 text-xs font-semibold ${statusColors[jobStatus?.status || 'queued']}`}>
              {jobStatus?.status?.toUpperCase() || 'QUEUED'}
            </span>
            {onClose && (
              <button
                onClick={onClose}
                className="p-2 hover:bg-gray-100 dark:hover:bg-neutral-800 rounded-lg transition-colors"
              >
                <X className="h-5 w-5" />
              </button>
            )}
          </div>
        </div>

        {/* Progress Info */}
        <div className="p-4 border-b border-gray-200 dark:border-neutral-800 bg-gray-50 dark:bg-neutral-800/50">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
            <div>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Job Type</p>
              <p className="font-medium text-gray-900 dark:text-white">{jobStatus?.type || 'N/A'}</p>
            </div>
            <div>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Started At</p>
              <p className="font-medium text-gray-900 dark:text-white">
                {jobStatus?.started_at 
                  ? new Date(jobStatus.started_at).toLocaleTimeString()
                  : 'Not started'}
              </p>
            </div>
            <div>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Duration</p>
              <p className="font-medium text-gray-900 dark:text-white">
                {jobStatus?.started_at
                  ? formatDuration(calculateDuration(
                      jobStatus.started_at,
                      jobStatus.completed_at,
                      jobStatus.status
                    ))
                  : '-'}
              </p>
            </div>
            <div>
              <p className="text-xs text-gray-500 dark:text-neutral-400">Log Lines</p>
              <p className="font-medium text-gray-900 dark:text-white">
                {logData?.total_lines ?? (typeof logs === 'string' ? logs.split('\n').length : 0)}
              </p>
            </div>
          </div>
        </div>

        {/* Logs */}
        <div className="flex-1 overflow-hidden flex flex-col">
          <div className="flex items-center justify-between p-2 border-b border-gray-200 dark:border-neutral-800">
            <h3 className="text-sm font-medium text-gray-700 dark:text-neutral-300">
              Execution Logs
            </h3>
            <div className="flex items-center gap-2">
              <button
                onClick={() => setAutoScroll(!autoScroll)}
                className="text-xs px-2 py-1 rounded bg-gray-100 dark:bg-neutral-800 hover:bg-gray-200 dark:hover:bg-neutral-700 text-gray-700 dark:text-neutral-300"
              >
                {autoScroll ? 'Auto-scroll: ON' : 'Auto-scroll: OFF'}
              </button>
              <button
                onClick={() => {
                  const logsContent = typeof logs === 'string' ? logs : String(logs || '');
                  const blob = new Blob([logsContent], { type: 'text/plain' });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url;
                  a.download = `cluster-${clusterId}-deletion-logs.txt`;
                  a.click();
                  URL.revokeObjectURL(url);
                }}
                className="text-xs px-2 py-1 rounded bg-gray-100 dark:bg-neutral-800 hover:bg-gray-200 dark:hover:bg-neutral-700 text-gray-700 dark:text-neutral-300 flex items-center gap-1"
              >
                <Download className="h-3 w-3" />
                Download
              </button>
            </div>
          </div>
          <div
            ref={logsContainerRef}
            onScroll={handleScroll}
            className="flex-1 overflow-y-auto p-4 bg-gray-900 text-green-400 font-mono text-xs"
          >
            {logError && (
              <div className="text-red-400 mb-2">
                Error loading logs: {logError.message}
              </div>
            )}
            {logs ? (
              <pre className="whitespace-pre-wrap break-words">{logs}</pre>
            ) : (
              <div className="text-gray-500 dark:text-gray-400">
                {isRunning ? 'Waiting for logs...' : 'No logs available'}
              </div>
            )}
            <div ref={logsEndRef} />
          </div>
        </div>

        {/* Error Message */}
        {jobStatus?.error_message && (
          <div className="p-4 bg-red-50 dark:bg-red-900/20 border-t border-red-200 dark:border-red-900/30">
            <div className="flex items-start gap-2">
              <XCircle className="h-5 w-5 text-red-600 dark:text-red-400 flex-shrink-0 mt-0.5" />
              <div className="flex-1">
                <p className="font-medium text-red-900 dark:text-red-400">Error</p>
                <p className="text-sm text-red-700 dark:text-red-300 mt-1">
                  {jobStatus.error_message}
                </p>
              </div>
            </div>
          </div>
        )}

        {/* Actions */}
        <div className="flex items-center justify-end gap-2 p-4 border-t border-gray-200 dark:border-neutral-800">
          {jobStatus?.status === 'succeeded' && (
            <button
              onClick={() => {
                router.push('/clusters');
              }}
              className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
            >
              Back to Clusters
            </button>
          )}
          {jobStatus?.status === 'failed' && (
            <>
              {((jobStatus?.error_message || '').toLowerCase().includes('unreachable') && onJobCreated) && (
                <button
                  onClick={() => setForceConfirmOpen(true)}
                  className="px-4 py-2 bg-amber-600 text-white rounded-lg hover:bg-amber-700 transition-colors flex items-center gap-2"
                >
                  <Trash2 className="h-4 w-4" />
                  Force delete (remove from control plane only)
                </button>
              )}
              <button
                onClick={() => {
                  router.push('/clusters');
                }}
                className="px-4 py-2 bg-gray-600 text-white rounded-lg hover:bg-gray-700 transition-colors"
              >
                Back to Clusters
              </button>
            </>
          )}
          {onClose && (
            <button
              onClick={onClose}
              className="px-4 py-2 bg-gray-200 dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 rounded-lg hover:bg-gray-300 dark:hover:bg-neutral-700 transition-colors"
            >
              Close
            </button>
          )}
        </div>
      </div>
    </div>
    <TypedConfirmDialog
      open={forceConfirmOpen}
      title="Force delete cluster"
      description="Hosts that cannot be reached are removed from the control plane only. Database files on those hosts are left in place."
      expected={clusterName}
      confirmLabel="Force delete"
      busy={forceBusy}
      onClose={() => {
        if (!forceBusy) setForceConfirmOpen(false);
      }}
      onConfirm={async () => {
        setForceBusy(true);
        try {
          const res = await fetch(`/api/clusters/${clusterId}?force=true`, { method: 'DELETE' });
          const data = await res.json().catch(() => ({}));
          if (res.ok && data?.job?.id) {
            onJobCreated?.(data.job.id);
            failureHandledRef.current = false;
            setForceConfirmOpen(false);
          } else if (!res.ok) {
            const message = data?.error?.message || data?.detail || 'Force delete failed';
            toast.error(typeof message === 'string' ? message : 'Force delete failed');
          }
        } catch {
          // keep the dialog open so the name can be submitted again
        } finally {
          setForceBusy(false);
        }
      }}
    />
    </>
  );
}

