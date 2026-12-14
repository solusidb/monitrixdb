"use client";
import React, { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { toast } from 'react-toastify';
import api from '@/lib/api';
import { AutoTuneProgressModal } from './AutoTuneProgressModal';

export function AutoTuneModal({ clusterId, onClose }: { clusterId: string; onClose: () => void }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [recs, setRecs] = useState<any[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [dryRun, setDryRun] = useState(true);
  const [jobId, setJobId] = useState<string | null>(null);
  const [showProgress, setShowProgress] = useState(false);

  useEffect(() => {
    let mounted = true;
    setLoading(true);
    setError(null);
    api.get(`/clusters/${clusterId}/tuning/recommendations`)
      .then((res) => {
        if (!mounted) return;
        setRecs(res.data || []);
        setSelectedKeys((res.data || []).map((r: any) => r.key));
      })
      .catch((e) => {
        const msg = e?.response?.data?.detail || e.message || 'Failed to load recommendations';
        setError(msg);
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });
    return () => { mounted = false; };
  }, [clusterId]);

  const toggleSelected = (key: string) => {
    setSelectedKeys((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    );
  };

  const apply = async () => {
    if (!confirm) {
      toast.error('Please confirm you understand the changes and potential costs.');
      return;
    }
    setSubmitting(true);
    try {
      const response = await api.post(`/clusters/${clusterId}/tuning/apply`, {
        selections: selectedKeys,
        dry_run: dryRun,
      });
      const jobId = response.data?.job_id;
      if (jobId) {
        setJobId(jobId);
        setShowProgress(true);
        toast.success('Tuning job queued.');
      } else {
        toast.success('Tuning job queued.');
        onClose();
      }
    } catch (e: any) {
      const status = e?.response?.status;
      const msg = e?.response?.data?.detail || e.message || 'Failed to queue tuning job';
      
      // Handle memory-related errors with special message
      if (status === 503 && (msg.toLowerCase().includes('memory') || msg.toLowerCase().includes('oom'))) {
        toast.error(`⚠️ Insufficient Memory: ${msg}`, { autoClose: 10000 });
      } else {
        toast.error(msg);
      }
    } finally {
      setSubmitting(false);
    }
  };

  // Show progress modal if job is queued
  if (showProgress && jobId) {
    return (
      <AutoTuneProgressModal
        jobId={jobId}
        clusterId={clusterId}
        onClose={() => {
          setShowProgress(false);
          setJobId(null);
          onClose();
        }}
      />
    );
  }

  return (
    <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white p-6 shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Auto Tune - Analyze & Recommend</h3>
          <button onClick={onClose} className="rounded-md p-2 hover:bg-gray-100 dark:hover:bg-neutral-800">
            ✕
          </button>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-300">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading recommendations...
          </div>
        ) : error ? (
          <div className="text-sm text-red-600 dark:text-red-400">{error}</div>
        ) : (
          <>
            <div className="mb-4 rounded-md border border-gray-200 p-3 text-sm dark:border-neutral-700">
              <div className="mb-1 font-medium text-gray-900 dark:text-white">Preview changes</div>
              <div className="text-gray-600 dark:text-neutral-300">
                Recommendations are adjusted to your database version and OS. Non-restart parameters are applied first; restart-required ones are scheduled or require a maintenance window. You can unselect any item.
              </div>
            </div>

            <div className="max-h-72 overflow-auto rounded-md border border-gray-200 dark:border-neutral-700">
              <table className="w-full text-left text-sm">
                <thead className="bg-gray-50 text-xs font-semibold text-gray-700 dark:bg-neutral-800 dark:text-neutral-300">
                  <tr>
                    <th className="px-3 py-2">Apply</th>
                    <th className="px-3 py-2">Title</th>
                    <th className="px-3 py-2">Current</th>
                    <th className="px-3 py-2">Scope</th>
                    <th className="px-3 py-2">Recommended</th>
                    <th className="px-3 py-2">Restart</th>
                  </tr>
                </thead>
                <tbody>
                  {recs.map((r: any, index: number) => (
                    <tr key={r.key || `rec-${index}`} className="border-t border-gray-100 dark:border-neutral-800">
                      <td className="px-3 py-2">
                        <input
                          type="checkbox"
                          className="h-4 w-4"
                          checked={selectedKeys.includes(r.key)}
                          onChange={() => toggleSelected(r.key)}
                        />
                      </td>
                      <td className="px-3 py-2">
                        <div className="font-medium text-gray-900 dark:text-white">{r.title}</div>
                        <div className="text-xs text-gray-600 dark:text-neutral-400">{r.description}</div>
                        {r.estimated_impact && (
                          <div className="mt-1 text-xs text-gray-600 dark:text-neutral-400">Impact: {r.estimated_impact}</div>
                        )}
                        {r.cost_impact && (
                          <div className="text-xs text-gray-600 dark:text-neutral-400">Cost: {r.cost_impact}</div>
                        )}
                      </td>
                      <td className="px-3 py-2">{r.current_value || '-'}</td>
                      <td className="px-3 py-2">{r.scope}</td>
                      <td className="px-3 py-2">{r.recommended_value || '-'}</td>
                      <td className="px-3 py-2">{r.restart_required ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mt-4 flex items-center justify-between">
              <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-neutral-300">
                <input
                  type="checkbox"
                  className="h-4 w-4"
                  checked={dryRun}
                  onChange={(e) => setDryRun(e.target.checked)}
                />
                Dry run (plan only, no changes)
              </label>
              <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-neutral-300">
                <input
                  type="checkbox"
                  className="h-4 w-4"
                  checked={confirm}
                  onChange={(e) => setConfirm(e.target.checked)}
                />
                I understand the changes and their potential performance and cost impact.
              </label>
            </div>

            <div className="mt-4 flex justify-end gap-2">
              <button onClick={onClose} className="rounded-md border border-gray-300 px-4 py-2 text-sm dark:border-neutral-700">
                Cancel
              </button>
              <button
                onClick={apply}
                disabled={submitting}
                className="inline-flex items-center gap-2 rounded-md bg-brand px-4 py-2 text-sm font-medium text-white hover:bg-brand-dark disabled:opacity-60"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                Apply
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}


