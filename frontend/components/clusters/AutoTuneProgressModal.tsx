"use client";
import React, { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, CheckCircle2, XCircle, X, Copy, Download } from 'lucide-react';
import { toast } from 'react-toastify';
import api from '@/lib/api';

interface AutoTuneProgressModalProps {
  jobId: string;
  clusterId: string;
  onClose: () => void;
}

export function AutoTuneProgressModal({ jobId, clusterId, onClose }: AutoTuneProgressModalProps) {
  const queryClient = useQueryClient();
  const [logs, setLogs] = useState<string[]>([]);
  const [logOffset, setLogOffset] = useState(0);
  const logEndRef = useRef<HTMLDivElement>(null);
  const errorHandledRef = useRef(false);
  const successHandledRef = useRef(false);

  // Poll job status
  const { data: jobData, error: jobError, isError, refetch: refetchJob } = useQuery({
    queryKey: ['job', jobId],
    queryFn: async () => {
      const response = await api.get(`/tasks/${jobId}`);
      return response.data;
    },
    enabled: !!jobId,
    refetchInterval: (query) => {
      if (query.state.error) return false;
      const data = query.state.data;
      if (!data) return 2000;
      const status = (data?.status || '').toLowerCase();
      if (status === 'succeeded' || status === 'completed' || status === 'success' || 
          status === 'failed' || status === 'cancelled' || status === 'error' || status === 'errored') {
        // Do one final refetch after a short delay to ensure we get the latest data including payload
        setTimeout(() => {
          refetchJob();
        }, 1000);
        return false;
      }
      if (data?.completed_at) {
        // Do one final refetch after a short delay to ensure we get the latest data including payload
        setTimeout(() => {
          refetchJob();
        }, 1000);
        return false;
      }
      return 2000;
    },
    retry: 1,
    retryDelay: 1000,
  });

  // Poll job logs
  const { data: logsData, error: logsError } = useQuery({
    queryKey: ['job-logs', jobId, logOffset],
    queryFn: async () => {
      try {
        const response = await api.get(`/tasks/${jobId}/logs`, {
          params: { offset: logOffset, tail: 100 },
        });
        const data = response.data;
        // Ensure logs is always an array
        if (data.logs && !Array.isArray(data.logs)) {
          if (typeof data.logs === 'string') {
            data.logs = data.logs.split('\n').filter((line: string) => line.trim() || line === '');
          } else {
            data.logs = [];
          }
        }
        return data;
      } catch (error: any) {
        console.error('Error fetching logs:', error);
        return { logs: [], next_offset: logOffset, error: error.message };
      }
    },
    enabled: !!jobId && (jobData?.status === 'running' || jobData?.status === 'queued' || jobData?.status === 'succeeded' || jobData?.status === 'failed'),
    refetchInterval: (query) => {
      if (query.state.error) {
        // Continue polling even on error, but less frequently
        return 5000;
      }
      const data = query.state.data;
      if (!data) return 2000;
      // Stop polling if job is completed
      const status = (jobData?.status || '').toLowerCase();
      if (status === 'succeeded' || status === 'failed' || status === 'cancelled') {
        // Still poll once more to get final logs
        return false;
      }
      return 2000;
    },
  });

  // Update logs when new data arrives
  useEffect(() => {
    if (logsData?.logs) {
      // Handle both array and string formats
      let logLines: string[] = [];
      if (Array.isArray(logsData.logs)) {
        logLines = logsData.logs;
      } else if (typeof logsData.logs === 'string') {
        // Split string into lines
        logLines = logsData.logs.split('\n').filter((line: string) => line.trim() || line === '');
      }
      
      if (logLines.length > 0) {
        setLogs(prev => {
          // Filter out duplicates and empty lines at the end
          const newLogs = logLines.filter((log: string, idx: number) => {
            // Avoid duplicates
            return !prev.some(p => p === log);
          });
          if (newLogs.length > 0) {
            return [...prev, ...newLogs];
          }
          return prev;
        });
      }
      
      if (logsData.next_offset !== undefined) {
        setLogOffset(logsData.next_offset);
      } else if (logsData.offset !== undefined) {
        // Fallback to offset if next_offset not available
        setLogOffset(logsData.offset + logLines.length);
      }
    }
  }, [logsData]);

  // Auto-scroll to bottom when new logs arrive
  useEffect(() => {
    if (logEndRef.current) {
      logEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [logs]);

  // Handle job completion
  useEffect(() => {
    if (!jobData) return;

    const status = (jobData.status || '').toLowerCase();
    
    if ((status === 'succeeded' || status === 'completed' || status === 'success') && !successHandledRef.current) {
      successHandledRef.current = true;
      queryClient.invalidateQueries({ queryKey: ['clusters'] });
      queryClient.invalidateQueries({ queryKey: ['cluster', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['jobs'] });
    } else if ((status === 'failed' || status === 'cancelled' || status === 'error' || status === 'errored') && !errorHandledRef.current) {
      errorHandledRef.current = true;
    }
  }, [jobData, queryClient, clusterId]);

  const jobStatus = (jobData?.status || '').toLowerCase();
  const isSuccess = jobStatus === 'succeeded' || jobStatus === 'completed' || jobStatus === 'success';
  const isFailed = jobStatus === 'failed' || jobStatus === 'cancelled' || jobStatus === 'error' || jobStatus === 'errored';
  // Check if logs indicate completion (fallback if status hasn't updated yet)
  const logsIndicateSuccess = logs.some(log => 
    typeof log === 'string' && (
      log.includes('APPLY TUNING TASK COMPLETED SUCCESSFULLY') ||
      log.includes('✅✅✅ APPLY TUNING TASK COMPLETED SUCCESSFULLY ✅✅✅')
    )
  );
  // isRunning is true only if job is actively running and not completed/failed
  const isRunning = !isSuccess && !isFailed && !isError && !logsIndicateSuccess && (jobStatus === 'queued' || jobStatus === 'running' || jobStatus === 'in_progress' || jobStatus === '');
  // Job is finished if it's success, failed, has completed_at timestamp, or logs indicate completion
  const isFinished = isSuccess || isFailed || (jobData?.completed_at != null) || logsIndicateSuccess;
  // Show close button if job is finished OR if jobData exists and not running
  const showCloseButton = isFinished || (jobData && !isRunning);

  // Extract before/after config from job payload
  const beforeConfig = jobData?.payload?.before_config || {};
  const afterConfig = jobData?.payload?.after_config || {};
  const hasConfigComparison = Object.keys(beforeConfig).length > 0 || Object.keys(afterConfig).length > 0;

  const copyLogs = () => {
    const logText = logs.join('\n');
    navigator.clipboard.writeText(logText);
    toast.success('Logs copied to clipboard');
  };

  const downloadLogs = () => {
    const logText = logs.join('\n');
    const blob = new Blob([logText], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `tuning-job-${jobId}.log`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    toast.success('Logs downloaded');
  };

  return (
    <div className="fixed inset-0 z-[10001] flex items-center justify-center bg-black/50 p-4">
      <div className="relative w-full max-w-4xl rounded-2xl border border-gray-200 bg-white shadow-2xl dark:border-neutral-700 dark:bg-neutral-900">
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">Auto Tune Progress</h2>
          {showCloseButton && (
            <button 
              onClick={onClose} 
              className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
              title="Close"
            >
              <X className="h-5 w-5" />
            </button>
          )}
        </div>

        <div className="p-6">
          {/* Status Header */}
          <div className="mb-4 flex items-center gap-4">
            {isRunning && !logsIndicateSuccess && <Loader2 className="h-8 w-8 animate-spin text-blue-600" />}
            {!isRunning && !jobData && !logsIndicateSuccess && <Loader2 className="h-8 w-8 animate-spin text-blue-600" />}
            {(isSuccess || logsIndicateSuccess) && <CheckCircle2 className="h-8 w-8 text-green-600" />}
            {isFailed && <XCircle className="h-8 w-8 text-red-600" />}
            <div className="flex-1">
              <div className="text-lg font-semibold text-gray-900 dark:text-white">
                {isRunning && !logsIndicateSuccess && 'Applying Tuning Recommendations...'}
                {(isSuccess || logsIndicateSuccess) && 'Tuning Applied Successfully'}
                {isFailed && 'Tuning Failed'}
                {!jobData && !logsIndicateSuccess && 'Loading...'}
              </div>
              <div className="text-sm text-gray-600 dark:text-neutral-400">
                Job ID: {jobId}
                {jobData?.status && ` • Status: ${jobData.status}`}
              </div>
            </div>
          </div>

          {/* Error Message */}
          {isFailed && jobData?.error_message && (
            <div className="mb-4 rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
              <div className="font-semibold text-red-800 dark:text-red-200">Error Details:</div>
              <div className="mt-2 text-sm text-red-700 dark:text-red-300 whitespace-pre-wrap">
                {jobData.error_message}
              </div>
            </div>
          )}

          {/* Tuning Summary - Changes Applied */}
          {(isSuccess || logsIndicateSuccess) && hasConfigComparison && (
            <div className="mb-4 rounded-lg border border-green-200 bg-green-50 p-4 dark:border-green-800 dark:bg-green-900/20">
              <div className="mb-3 flex items-center gap-2">
                <CheckCircle2 className="h-5 w-5 text-green-600 dark:text-green-400" />
                <div className="font-semibold text-green-900 dark:text-green-200">Tuning Summary - Changes Applied</div>
              </div>
              <div className="space-y-2">
                {Object.keys(afterConfig).length > 0 ? (
                  Object.entries(afterConfig).map(([key, afterValue]) => {
                    const beforeValue = beforeConfig[key];
                    const hasChanged = beforeValue !== afterValue;
                    return (
                      <div 
                        key={key} 
                        className={`rounded border p-3 text-sm ${
                          hasChanged 
                            ? 'border-green-300 bg-white dark:border-green-700 dark:bg-neutral-900' 
                            : 'border-gray-200 bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800'
                        }`}
                      >
                        <div className="font-medium text-gray-900 dark:text-white mb-1">
                          {key}
                        </div>
                        {hasChanged ? (
                          <div className="flex items-center gap-2 text-xs">
                            <span className="text-gray-600 dark:text-neutral-400 line-through">
                              {beforeValue || 'Not set'}
                            </span>
                            <span className="text-gray-400 dark:text-neutral-500">→</span>
                            <span className="font-semibold text-green-700 dark:text-green-300">
                              {String(afterValue)}
                            </span>
                          </div>
                        ) : (
                          <div className="text-xs text-gray-600 dark:text-neutral-400">
                            {String(afterValue)} (unchanged)
                          </div>
                        )}
                      </div>
                    );
                  })
                ) : (
                  <div className="text-sm text-gray-600 dark:text-neutral-400">
                    No configuration changes recorded
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Before/After Config Comparison (Detailed View) */}
          {(isSuccess || logsIndicateSuccess) && hasConfigComparison && (
            <details className="mb-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <summary className="cursor-pointer font-semibold text-gray-900 dark:text-white mb-3">
                Detailed Configuration Comparison
              </summary>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 mt-3">
                <div>
                  <div className="mb-2 text-sm font-medium text-gray-700 dark:text-neutral-300">Before</div>
                  <div className="max-h-64 overflow-auto rounded border border-gray-200 bg-white p-3 text-xs font-mono dark:border-neutral-600 dark:bg-neutral-900">
                    {Object.keys(beforeConfig).length > 0 ? (
                      Object.entries(beforeConfig).map(([key, value]) => (
                        <div key={key} className="mb-1">
                          <span className="text-gray-600 dark:text-neutral-400">{key}:</span>{' '}
                          <span className="text-gray-900 dark:text-white">{String(value)}</span>
                        </div>
                      ))
                    ) : (
                      <div className="text-gray-500 dark:text-neutral-400">No values recorded</div>
                    )}
                  </div>
                </div>
                <div>
                  <div className="mb-2 text-sm font-medium text-gray-700 dark:text-neutral-300">After</div>
                  <div className="max-h-64 overflow-auto rounded border border-gray-200 bg-white p-3 text-xs font-mono dark:border-neutral-600 dark:bg-neutral-900">
                    {Object.keys(afterConfig).length > 0 ? (
                      Object.entries(afterConfig).map(([key, value]) => (
                        <div key={key} className="mb-1">
                          <span className="text-gray-600 dark:text-neutral-400">{key}:</span>{' '}
                          <span className="text-gray-900 dark:text-white">{String(value)}</span>
                        </div>
                      ))
                    ) : (
                      <div className="text-gray-500 dark:text-neutral-400">No values recorded</div>
                    )}
                  </div>
                </div>
              </div>
            </details>
          )}

          {/* Logs Section */}
          <div className="mb-4">
            <div className="mb-2 flex items-center justify-between">
              <div className="text-sm font-medium text-gray-700 dark:text-neutral-300">Progress Logs</div>
              <div className="flex gap-2">
                <button
                  onClick={copyLogs}
                  className="flex items-center gap-1 rounded px-2 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
                  title="Copy logs"
                >
                  <Copy className="h-3 w-3" />
                  Copy
                </button>
                <button
                  onClick={downloadLogs}
                  className="flex items-center gap-1 rounded px-2 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
                  title="Download logs"
                >
                  <Download className="h-3 w-3" />
                  Download
                </button>
              </div>
            </div>
            <div className="max-h-96 overflow-auto rounded border border-gray-200 bg-gray-900 p-4 font-mono text-xs text-green-400 dark:border-neutral-700">
              {logs.length > 0 ? (
                <>
                  {logs.map((log, idx) => (
                    <div key={idx} className="mb-1 whitespace-pre-wrap">
                      {log}
                    </div>
                  ))}
                  <div ref={logEndRef} />
                </>
              ) : (
                <div className="text-gray-500">
                  {isRunning ? (
                    <>
                      <div>Waiting for logs...</div>
                      {logsData?.error && (
                        <div className="mt-2 text-yellow-400 text-xs">
                          Note: {logsData.error}
                        </div>
                      )}
                      {logsError && (
                        <div className="mt-2 text-yellow-400 text-xs">
                          Error: {logsError.message || 'Error fetching logs'}
                        </div>
                      )}
                      {jobData?.status === 'running' && logs.length === 0 && (
                        <div className="mt-2 text-xs text-gray-400">
                          Log file may not be created yet. This is normal for jobs that just started.
                        </div>
                      )}
                    </>
                  ) : (
                    'No logs available'
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Action Buttons */}
          <div className="flex justify-end gap-2">
            {showCloseButton && (
              <button
                onClick={onClose}
                className={`rounded-md px-4 py-2 text-sm font-medium text-white ${
                  (isSuccess || logsIndicateSuccess)
                    ? 'bg-green-600 hover:bg-green-700' 
                    : isFailed 
                    ? 'bg-red-600 hover:bg-red-700'
                    : 'bg-gray-600 hover:bg-gray-700'
                }`}
              >
                Close
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

