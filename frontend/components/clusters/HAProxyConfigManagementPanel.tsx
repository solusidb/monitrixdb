'use client';

import React, { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckCircle2,
  FileCode2,
  Loader2,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  ExternalLink,
  AlertTriangle,
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

type Template = {
  id: string;
  title: string;
  kind: string;
  content: string;
  notes?: string[];
};

export function HAProxyConfigManagementPanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<string | null>(null);
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>('');

  const { data, isLoading, error, refetch, isFetching } = useQuery({
    queryKey: ['haproxy-config', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/haproxy/config`);
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Failed to load HAProxy config');
      return body;
    },
    retry: 1,
  });

  const { data: suggestions } = useQuery({
    queryKey: ['haproxy-suggestions', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/haproxy/config/suggestions`);
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Failed to load suggestions');
      return body;
    },
  });

  React.useEffect(() => {
    if (data?.content != null && draft === null) {
      setDraft(data.content);
    }
  }, [data?.content, draft]);

  React.useEffect(() => {
    if (suggestions?.recommended_id && !selectedTemplateId) {
      setSelectedTemplateId(suggestions.recommended_id);
    }
  }, [suggestions?.recommended_id, selectedTemplateId]);

  const content = draft ?? data?.content ?? '';
  const dirty = useMemo(() => content !== (data?.content ?? ''), [content, data?.content]);

  const validateMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/haproxy/config/validate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Validation failed');
      return body;
    },
    onSuccess: (body) => {
      if (body.ok) toast.success(body.message || 'Configuration is valid');
      else toast.error(body.message || 'Configuration invalid');
    },
    onError: (e: any) => toast.error(e.message || 'Validation failed'),
  });

  const saveMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/haproxy/config`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content, reload: true }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Failed to save config');
      return body;
    },
    onSuccess: () => {
      toast.success('HAProxy config saved and reloaded');
      setDraft(null);
      queryClient.invalidateQueries({ queryKey: ['haproxy-config', clusterId] });
    },
    onError: (e: any) => toast.error(e.message || 'Failed to save HAProxy config'),
  });

  const applySuggestionMutation = useMutation({
    mutationFn: async (templateId: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/haproxy/config/apply-suggestion`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ template_id: templateId, reload: true }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Failed to apply suggestion');
      return body;
    },
    onSuccess: (body) => {
      toast.success(`Applied: ${body.title || 'best-practice template'}`);
      setDraft(null);
      queryClient.invalidateQueries({ queryKey: ['haproxy-config', clusterId] });
    },
    onError: (e: any) => toast.error(e.message || 'Failed to apply suggestion'),
  });

  const reloadMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/haproxy/reload`, { method: 'POST' });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Reload failed');
      return body;
    },
    onSuccess: () => toast.success('HAProxy reloaded'),
    onError: (e: any) => toast.error(e.message || 'Reload failed'),
  });

  const templates: Template[] = suggestions?.templates || [];
  const selectedTemplate = templates.find((t) => t.id === selectedTemplateId) || templates[0];

  if (isLoading) {
    return (
      <div className="rounded-xl border border-gray-200 bg-white p-8 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2 text-sm text-gray-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading HAProxy configuration…
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 dark:border-amber-900/50 dark:bg-amber-950/30">
        <div className="flex items-start gap-3">
          <AlertTriangle className="h-5 w-5 text-amber-600 mt-0.5" />
          <div>
            <h3 className="font-semibold text-amber-900 dark:text-amber-200">HAProxy config unavailable</h3>
            <p className="mt-1 text-sm text-amber-800 dark:text-amber-300">
              {(error as Error).message}
            </p>
            <p className="mt-2 text-xs text-amber-700 dark:text-amber-400">
              Add a load balancer first (Operations → Add Load Balancer), then open this panel again.
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <FileCode2 className="h-5 w-5 text-blue-600" />
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">HAProxy Configuration</h3>
            </div>
            <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
              Host <span className="font-mono text-gray-800 dark:text-neutral-200">{data?.host}</span>
              {data?.service_active && (
                <span className="ml-2 inline-flex items-center gap-1 text-xs text-emerald-600">
                  <CheckCircle2 className="h-3.5 w-3.5" /> {data.service_active}
                </span>
              )}
              {data?.path && <span className="ml-2 font-mono text-xs text-gray-400">{data.path}</span>}
            </p>
            {data?.stats_url && (
              <a
                href={data.stats_url}
                target="_blank"
                rel="noreferrer"
                className="mt-1 inline-flex items-center gap-1 text-xs text-blue-600 hover:underline"
              >
                Open stats <ExternalLink className="h-3 w-3" />
              </a>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => { setDraft(null); refetch(); }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm dark:border-neutral-700"
              disabled={isFetching}
            >
              {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
              Refresh
            </button>
            <button
              onClick={() => validateMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm dark:border-neutral-700"
              disabled={validateMutation.isPending || !content}
            >
              {validateMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
              Validate
            </button>
            <button
              onClick={() => reloadMutation.mutate()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm dark:border-neutral-700"
              disabled={reloadMutation.isPending}
            >
              {reloadMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
              Reload service
            </button>
            <button
              onClick={() => saveMutation.mutate()}
              disabled={!dirty || saveMutation.isPending || !content}
              className={clsx(
                'inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm text-white',
                dirty ? 'bg-blue-600 hover:bg-blue-700' : 'bg-gray-400 cursor-not-allowed'
              )}
            >
              {saveMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
              Save & reload
            </button>
          </div>
        </div>

        <textarea
          value={content}
          onChange={(e) => setDraft(e.target.value)}
          spellCheck={false}
          className="mt-4 h-[420px] w-full rounded-lg border border-gray-200 bg-neutral-950 p-4 font-mono text-xs leading-relaxed text-emerald-100 dark:border-neutral-700"
        />
        {dirty && (
          <p className="mt-2 text-xs text-amber-600 dark:text-amber-400">Unsaved changes — validate before save.</p>
        )}
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-2">
          <Sparkles className="h-5 w-5 text-violet-600" />
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Best-practice suggestions</h3>
        </div>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          Templates tailored to this cluster ({suggestions?.detected_kind || 'auto'}). Applying replaces{' '}
          <span className="font-mono">/etc/haproxy/haproxy.cfg</span> after validation and reloads HAProxy.
        </p>

        <div className="mt-4 grid gap-3 md:grid-cols-2">
          {templates.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => {
                setSelectedTemplateId(t.id);
                setDraft(t.content);
              }}
              className={clsx(
                'rounded-lg border p-4 text-left transition-colors',
                selectedTemplateId === t.id
                  ? 'border-violet-500 bg-violet-50 dark:border-violet-400 dark:bg-violet-950/40'
                  : 'border-gray-200 hover:border-gray-300 dark:border-neutral-700'
              )}
            >
              <div className="font-medium text-gray-900 dark:text-white">{t.title}</div>
              <ul className="mt-2 space-y-1 text-xs text-gray-600 dark:text-neutral-400">
                {(t.notes || []).slice(0, 4).map((n) => (
                  <li key={n}>• {n}</li>
                ))}
              </ul>
            </button>
          ))}
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          <button
            onClick={() => selectedTemplate && setDraft(selectedTemplate.content)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 px-3 py-1.5 text-sm dark:border-neutral-700"
            disabled={!selectedTemplate}
          >
            Preview in editor
          </button>
          <button
            onClick={() => selectedTemplate && applySuggestionMutation.mutate(selectedTemplate.id)}
            disabled={!selectedTemplate || applySuggestionMutation.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-sm text-white hover:bg-violet-700 disabled:opacity-50"
          >
            {applySuggestionMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Sparkles className="h-4 w-4" />
            )}
            Apply recommended config
          </button>
        </div>
      </div>
    </div>
  );
}
