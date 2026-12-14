"use client";

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Building2, ExternalLink, Loader2, Server } from 'lucide-react';
import { toast } from 'react-toastify';
import { useRBAC } from '@/hooks/useRBAC';
import { notifyCompanyProfileUpdated } from '@/lib/companyProfile';

const fieldClass =
  'mt-1.5 w-full rounded-lg border border-gray-200 bg-white px-3 py-2.5 text-sm text-gray-900 shadow-sm outline-none transition focus:border-brand focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-950 dark:text-white';

type CompanyProfile = {
  id?: string;
  name: string;
  legal_name?: string | null;
  website?: string | null;
  primary_domain?: string | null;
  industry?: string | null;
  country?: string | null;
  timezone?: string | null;
  support_email?: string | null;
  contact_name?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  address?: string | null;
  logo_url?: string | null;
  description?: string | null;
  project_id?: string | null;
  project_name?: string | null;
  license_features?: string[] | null;
  ai_token_limit?: number | null;
  ai_tokens_used?: number | null;
  token_limit?: number | null;
  tokens_used?: number | null;
  ai_allowed?: boolean | null;
  features_enabled?: Record<string, boolean> | null;
};

const empty: CompanyProfile = {
  name: '',
  legal_name: '',
  website: '',
  primary_domain: '',
  industry: '',
  country: '',
  timezone: '',
  support_email: '',
  contact_name: '',
  contact_email: '',
  contact_phone: '',
  address: '',
  logo_url: '',
  description: '',
};

export function CompanyProfilePanel() {
  const { canWrite } = useRBAC();
  const [form, setForm] = useState<CompanyProfile>(empty);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        const token = localStorage.getItem('token');
        const res = await fetch('/api/organizations/current', {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          setError(typeof data.detail === 'string' ? data.detail : 'Could not load company profile');
          return;
        }
        setForm({
          ...empty,
          ...data,
          name: data.name || '',
        });
        setError('');
      } catch {
        setError('Could not load company profile');
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const set = (key: keyof CompanyProfile, value: string) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const save = async () => {
    if (!form.name.trim()) {
      toast.error('Company name is required');
      return;
    }
    setSaving(true);
    try {
      const token = localStorage.getItem('token');
      const res = await fetch('/api/organizations/current', {
        method: 'PATCH',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          name: form.name.trim(),
          legal_name: form.legal_name || null,
          website: form.website || null,
          primary_domain: form.primary_domain || null,
          industry: form.industry || null,
          country: form.country || null,
          timezone: form.timezone || null,
          support_email: form.support_email || null,
          contact_name: form.contact_name || null,
          contact_email: form.contact_email || null,
          contact_phone: form.contact_phone || null,
          address: form.address || null,
          logo_url: form.logo_url || null,
          description: form.description || null,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        toast.error(typeof data.detail === 'string' ? data.detail : 'Failed to save company profile');
        return;
      }
      const next = { ...empty, ...data, name: data.name || '' };
      setForm(next);
      notifyCompanyProfileUpdated(next);
      toast.success('Company profile saved');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex justify-center py-16">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand/10 text-brand">
            <Building2 className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-base font-semibold text-gray-900 dark:text-white">Company profile</h3>
            <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
              Company identity for this MonitrixDB workspace — used for account context, contacts, and reports.
            </p>
          </div>
        </div>

        {error && <p className="mt-4 text-sm text-red-600">{error}</p>}

        <div className="mt-6 rounded-lg border border-gray-100 bg-gray-50 p-4 text-sm dark:border-neutral-800 dark:bg-neutral-950/60">
          <p className="font-medium text-gray-900 dark:text-white">License (from Tenant Admin)</p>
          <p className="mt-1 text-gray-600 dark:text-neutral-400">
            Features:{' '}
            {form.license_features == null
              ? 'All enabled'
              : form.license_features.length === 0
                ? 'None'
                : form.license_features.join(', ')}
          </p>
          <p className="mt-1 text-gray-600 dark:text-neutral-400">
            AI tokens:{' '}
            {(form.ai_token_limit ?? form.token_limit) == null
              ? `${(form.ai_tokens_used ?? form.tokens_used ?? 0).toLocaleString()} used (unlimited)`
              : `${(form.ai_tokens_used ?? form.tokens_used ?? 0).toLocaleString()} / ${(form.ai_token_limit ?? form.token_limit)!.toLocaleString()}`}
            {form.ai_allowed === false ? ' — AI currently blocked' : ''}
          </p>
        </div>

        <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Company name</label>
            <input
              className={fieldClass}
              value={form.name}
              disabled={!canWrite}
              onChange={(e) => set('name', e.target.value)}
              placeholder="PT Contoh Teknologi"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Legal name</label>
            <input
              className={fieldClass}
              value={form.legal_name || ''}
              disabled={!canWrite}
              onChange={(e) => set('legal_name', e.target.value)}
              placeholder="Optional registered name"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Website</label>
            <input
              className={fieldClass}
              value={form.website || ''}
              disabled={!canWrite}
              onChange={(e) => set('website', e.target.value)}
              placeholder="https://company.com"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Primary domain</label>
            <input
              className={fieldClass}
              value={form.primary_domain || ''}
              disabled={!canWrite}
              onChange={(e) => set('primary_domain', e.target.value)}
              placeholder="company.com"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Industry</label>
            <input
              className={fieldClass}
              value={form.industry || ''}
              disabled={!canWrite}
              onChange={(e) => set('industry', e.target.value)}
              placeholder="Fintech, Retail, …"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Country</label>
            <input
              className={fieldClass}
              value={form.country || ''}
              disabled={!canWrite}
              onChange={(e) => set('country', e.target.value)}
              placeholder="Indonesia"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Timezone</label>
            <input
              className={fieldClass}
              value={form.timezone || ''}
              disabled={!canWrite}
              onChange={(e) => set('timezone', e.target.value)}
              placeholder="Asia/Jakarta"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Support email</label>
            <input
              className={fieldClass}
              value={form.support_email || ''}
              disabled={!canWrite}
              onChange={(e) => set('support_email', e.target.value)}
              placeholder="ops@company.com"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Contact name</label>
            <input
              className={fieldClass}
              value={form.contact_name || ''}
              disabled={!canWrite}
              onChange={(e) => set('contact_name', e.target.value)}
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Contact email</label>
            <input
              className={fieldClass}
              value={form.contact_email || ''}
              disabled={!canWrite}
              onChange={(e) => set('contact_email', e.target.value)}
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Contact phone</label>
            <input
              className={fieldClass}
              value={form.contact_phone || ''}
              disabled={!canWrite}
              onChange={(e) => set('contact_phone', e.target.value)}
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Logo URL</label>
            <input
              className={fieldClass}
              value={form.logo_url || ''}
              disabled={!canWrite}
              onChange={(e) => set('logo_url', e.target.value)}
              placeholder="https://…"
            />
          </div>
          <div className="md:col-span-2">
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Address</label>
            <textarea
              className={fieldClass}
              rows={2}
              value={form.address || ''}
              disabled={!canWrite}
              onChange={(e) => set('address', e.target.value)}
            />
          </div>
          <div className="md:col-span-2">
            <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">About / notes</label>
            <textarea
              className={fieldClass}
              rows={3}
              value={form.description || ''}
              disabled={!canWrite}
              onChange={(e) => set('description', e.target.value)}
              placeholder="Short description of how this company uses MonitrixDB"
            />
          </div>
        </div>

        {canWrite && (
          <div className="mt-5 flex justify-end">
            <button
              type="button"
              onClick={save}
              disabled={saving}
              className="inline-flex items-center gap-2 rounded-lg bg-brand px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-brand-dark disabled:opacity-50"
            >
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              {saving ? 'Saving…' : 'Save company profile'}
            </button>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-dashed border-gray-300 bg-gray-50 px-5 py-4 dark:border-neutral-700 dark:bg-neutral-950/50">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-2">
            <Server className="mt-0.5 h-4 w-4 text-gray-500" />
            <div>
              <p className="text-sm font-medium text-gray-900 dark:text-white">Cloud / infrastructure accounts</p>
              <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
                GCP/AWS/Azure credentials for cluster provisioning stay on the Infrastructure Profiles page.
              </p>
            </div>
          </div>
          <Link
            href="/profiles"
            className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
          >
            Open profiles <ExternalLink className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>
    </div>
  );
}
