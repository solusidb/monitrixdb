"use client";

import React, { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, SlidersHorizontal } from 'lucide-react';
import { toast } from 'react-toastify';

interface CloudParameter {
  name: string;
  value: string | null;
  description?: string | null;
  apply_method: string;
  modifiable: boolean;
  allowed_values?: string | null;
  source?: string | null;
  scope: string;
  group_name: string;
  group_editable: boolean;
}

interface ParameterGroup {
  name: string;
  scope: string;
  editable: boolean;
  custom_name: string;
}

interface CloudParametersPanelProps {
  clusterId: string;
}

const PINNED = [
  'max_connections',
  'work_mem',
  'shared_buffers',
  'maintenance_work_mem',
  'statement_timeout',
  'log_min_duration_statement',
];

export function CloudParametersPanel({ clusterId }: CloudParametersPanelProps) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [modifiableOnly, setModifiableOnly] = useState(true);
  const [drafts, setDrafts] = useState<Record<string, string>>({});

  const { data, isLoading, error } = useQuery({
    queryKey: ['cloud-parameters', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/cloud/parameters`);
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(payload.detail || 'Parameter groups are not available');
      }
      return payload as {
        groups?: ParameterGroup[];
        parameters?: CloudParameter[];
        message?: string | null;
      };
    },
  });

  const mutation = useMutation({
    mutationFn: async (body: { name: string; value: string; scope: string; create_custom_group: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/cloud/parameters`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const payload = await response.json().catch(() => ({}));
      if (!response.ok) {
        const detail = payload.detail || payload.message;
        throw new Error(typeof detail === 'string' ? detail : 'AWS rejected the parameter change.');
      }
      return payload;
    },
    onSuccess: (payload) => {
      toast.success(payload.message || 'Parameter saved.');
      setDrafts({});
      queryClient.invalidateQueries({ queryKey: ['cloud-parameters', clusterId] });
    },
    onError: (saveError: Error) => {
      toast.error(saveError.message);
    },
  });

  const parameters = data?.parameters || [];
  const groups = data?.groups || [];
  const usesDefault = groups.some((group) => !group.editable);

  const visible = useMemo(() => {
    const query = search.trim().toLowerCase();
    return parameters.filter((item) => {
      if (modifiableOnly && !item.modifiable) return false;
      if (!query) return PINNED.includes(item.name) || item.source === 'user';
      return item.name.toLowerCase().includes(query) || (item.description || '').toLowerCase().includes(query);
    }).slice(0, 40);
  }, [parameters, search, modifiableOnly]);

  const save = (item: CloudParameter) => {
    const value = (drafts[`${item.scope}:${item.name}`] ?? item.value ?? '').trim();
    if (!value) return;
    const group = groups.find((entry) => entry.scope === item.scope && entry.name === item.group_name);
    const copiesGroup = !item.group_editable;
    const reboot = item.apply_method === 'pending-reboot';
    const confirmText = copiesGroup
      ? `Copy ${item.group_name} to ${group?.custom_name || 'a dbone group'}, set ${item.name} to ${value}, and attach it? The instance is not deleted.`
      : reboot
        ? `Save ${item.name} as ${value}? It applies after the next reboot. This will not reboot the instance.`
        : `Save ${item.name} as ${value}? It applies immediately. The instance is not deleted.`;
    if (!window.confirm(confirmText)) return;
    mutation.mutate({
      name: item.name,
      value,
      scope: item.scope,
      create_custom_group: copiesGroup,
    });
  };

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex items-center gap-2">
        <SlidersHorizontal className="h-5 w-5 text-blue-500" />
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Parameter group</h3>
      </div>
      <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
        Change a database parameter once. Dynamic values apply immediately. Static values wait for the next reboot.
        The instance stays in AWS.
      </p>
      {usesDefault && (
        <p className="mt-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          This database uses an AWS default parameter group. The first save copies it to a dbone group and attaches that group.
        </p>
      )}
      {data?.message && (
        <p className="mt-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          {data.message}
        </p>
      )}
      {error && (
        <p className="mt-3 text-sm text-red-600">{error instanceof Error ? error.message : 'Could not load parameters.'}</p>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search parameters, for example max_connections"
          className="w-full max-w-md rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
        />
        <label className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-300">
          <input
            type="checkbox"
            checked={modifiableOnly}
            onChange={(event) => setModifiableOnly(event.target.checked)}
          />
          Modifiable only
        </label>
      </div>
      {isLoading ? (
        <div className="mt-4 flex items-center gap-2 text-sm text-gray-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          Loading parameters
        </div>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-gray-200 text-xs uppercase text-gray-500 dark:border-neutral-800 dark:text-neutral-400">
                <th className="px-2 py-2">Parameter</th>
                <th className="px-2 py-2">Value</th>
                <th className="px-2 py-2">Applies</th>
                <th className="px-2 py-2" />
              </tr>
            </thead>
            <tbody>
              {visible.map((item) => {
                const key = `${item.scope}:${item.name}`;
                return (
                  <tr key={key} className="border-b border-gray-100 dark:border-neutral-800">
                    <td className="px-2 py-3 align-top">
                      <div className="font-mono text-gray-900 dark:text-white">{item.name}</div>
                      <div className="mt-1 max-w-md text-xs text-gray-500 dark:text-neutral-400">
                        {item.scope} · {item.group_name}
                        {item.description ? ` · ${item.description}` : ''}
                      </div>
                    </td>
                    <td className="px-2 py-3 align-top">
                      <input
                        value={drafts[key] ?? item.value ?? ''}
                        disabled={!item.modifiable || mutation.isPending}
                        onChange={(event) => setDrafts((current) => ({ ...current, [key]: event.target.value }))}
                        className="w-full min-w-[12rem] rounded-md border border-gray-300 bg-white px-2 py-1 font-mono text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                      />
                      {item.allowed_values && (
                        <div className="mt-1 text-xs text-gray-400">Allowed {item.allowed_values}</div>
                      )}
                    </td>
                    <td className="px-2 py-3 align-top text-xs text-gray-600 dark:text-neutral-300">
                      {item.apply_method === 'pending-reboot' ? 'After reboot' : 'Immediately'}
                    </td>
                    <td className="px-2 py-3 align-top text-right">
                      <button
                        type="button"
                        disabled={!item.modifiable || mutation.isPending}
                        onClick={() => save(item)}
                        className="rounded-md bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                      >
                        Save
                      </button>
                    </td>
                  </tr>
                );
              })}
              {visible.length === 0 && (
                <tr>
                  <td colSpan={4} className="px-2 py-6 text-center text-sm text-gray-500">
                    {data?.message ? 'No parameters loaded.' : 'No parameters match this search.'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
