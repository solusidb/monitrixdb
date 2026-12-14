"use client";

import React, { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { X, Calendar, ClipboardList, CornerUpLeft } from 'lucide-react';
import { api } from '@/lib/api';

interface ChangePlanModalProps {
  clusterId: string;
  open: boolean;
  onClose: () => void;
  defaultTitle?: string;
  defaultDescription?: string;
  defaultScope?: {
    engine?: string | null;
    topic?: string | null;
    database?: string | null;
    schema?: string | null;
    table?: string | null;
    index_name?: string | null;
    parameter?: string | null;
  };
  defaultSource?: {
    origin_panel?: string;
    ai_summary?: string;
  };
}

export function ChangePlanModal({
  clusterId,
  open,
  onClose,
  defaultTitle,
  defaultDescription,
  defaultScope,
  defaultSource,
}: ChangePlanModalProps) {
  const queryClient = useQueryClient();
  const [title, setTitle] = useState(defaultTitle || '');
  const [description, setDescription] = useState(defaultDescription || '');
  const [windowStart, setWindowStart] = useState('');
  const [windowEnd, setWindowEnd] = useState('');
  const [preChecks, setPreChecks] = useState<string>(
    '- Confirm backup status recent & healthy\n- Verify SLO / monitoring dashboards are green\n- Check active incidents / alerts',
  );
  const [steps, setSteps] = useState<string>(
    '- Apply change in maintenance window\n- Monitor key metrics and SLOs\n- Validate application behaviour / error rate',
  );
  const [rollbackSteps, setRollbackSteps] = useState<string>(
    '- Revert configuration / index change if regression\n- Re-run health checks and SLO validation\n- Document outcome in incident/change log',
  );

  const createPlanMutation = useMutation({
    mutationFn: async () => {
      const payload = {
        title: title || defaultTitle || 'Planned change',
        description: description || defaultDescription || '',
        scope: {
          engine: defaultScope?.engine || undefined,
          topic: defaultScope?.topic || undefined,
          database: defaultScope?.database || undefined,
          schema: defaultScope?.schema || undefined,
          table: defaultScope?.table || undefined,
          index_name: defaultScope?.index_name || undefined,
          parameter: defaultScope?.parameter || undefined,
        },
        source: {
          origin_panel: defaultSource?.origin_panel,
          ai_summary: defaultSource?.ai_summary,
        },
        window_start: windowStart ? new Date(windowStart).toISOString() : null,
        window_end: windowEnd ? new Date(windowEnd).toISOString() : null,
        pre_checks: preChecks
          .split('\n')
          .map((l) => l.trim())
          .filter((l) => !!l),
        steps: steps
          .split('\n')
          .map((l) => l.trim())
          .filter((l) => !!l),
        rollback_steps: rollbackSteps
          .split('\n')
          .map((l) => l.trim())
          .filter((l) => !!l),
      };

      const res = await api.post(`/clusters/${clusterId}/change-plans`, payload);
      return res.data as { job_id: string };
    },
    onSuccess: () => {
      // Refresh tasks list if currently viewed
      queryClient.invalidateQueries({ queryKey: ['tasks', { clusterId }] });
      onClose();
    },
  });

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="relative flex w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900">
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <div className="flex items-center gap-2">
            <Calendar className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
            <div>
              <h3 className="text-sm font-semibold text-gray-900 dark:text-white">
                Create Change Plan
              </h3>
              <p className="text-xs text-gray-600 dark:text-neutral-400">
                Capture scope, maintenance window, checks, and rollback steps before executing a
                change.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="grid max-h-[80vh] grid-cols-1 gap-4 overflow-y-auto px-6 py-4 md:grid-cols-[3fr,2fr]">
          <div className="space-y-4">
            <div>
              <label className="mb-1 block text-xs font-medium text-gray-700 dark:text-neutral-300">
                Title
              </label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={defaultTitle || 'E.g. Tune max_connections and add missing index'}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 placeholder:text-gray-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-gray-700 dark:text-neutral-300">
                Description (optional)
              </label>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                rows={3}
                placeholder={defaultDescription || 'High-level description of what will be changed.'}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 placeholder:text-gray-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-gray-700 dark:text-neutral-300">
                Maintenance window (UTC, optional)
              </label>
              <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                <input
                  type="datetime-local"
                  value={windowStart}
                  onChange={(e) => setWindowStart(e.target.value)}
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
                <input
                  type="datetime-local"
                  value={windowEnd}
                  onChange={(e) => setWindowEnd(e.target.value)}
                  className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-900 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-gray-700 dark:text-neutral-300">
                Pre-change checks
              </label>
              <textarea
                value={preChecks}
                onChange={(e) => setPreChecks(e.target.value)}
                rows={4}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs text-gray-900 placeholder:text-gray-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              />
            </div>
          </div>

          <div className="space-y-4">
            <div>
              <label className="mb-1 flex items-center gap-1 text-xs font-medium text-gray-700 dark:text-neutral-300">
                <ClipboardList className="h-3 w-3" />
                Execution steps
              </label>
              <textarea
                value={steps}
                onChange={(e) => setSteps(e.target.value)}
                rows={5}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs text-gray-900 placeholder:text-gray-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              />
            </div>

            <div>
              <label className="mb-1 flex items-center gap-1 text-xs font-medium text-gray-700 dark:text-neutral-300">
                <CornerUpLeft className="h-3 w-3" />
                Rollback plan
              </label>
              <textarea
                value={rollbackSteps}
                onChange={(e) => setRollbackSteps(e.target.value)}
                rows={4}
                className="w-full rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs text-gray-900 placeholder:text-gray-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              />
            </div>
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-gray-200 bg-gray-50 px-6 py-3 text-xs dark:border-neutral-800 dark:bg-neutral-900/80">
          <p className="text-[11px] text-gray-500 dark:text-neutral-400">
            Change plans are stored as tasks with type <span className="font-mono">change_plan</span>{' '}
            in the Tasks tab for this cluster.
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg px-3 py-1.5 text-xs font-medium text-gray-600 hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={createPlanMutation.isPending}
              onClick={() => createPlanMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
            >
              {createPlanMutation.isPending ? 'Saving...' : 'Save change plan'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}















