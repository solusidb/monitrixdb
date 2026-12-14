"use client";
import { useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { toast } from 'react-toastify';
import { ArrowLeft, CheckCircle2, Loader2, ShieldCheck, Trash2 } from 'lucide-react';
import Link from 'next/link';
import { TypedConfirmDialog } from '@/components/ui/TypedConfirmDialog';
import { useRBAC } from '@/hooks/useRBAC';

export default function ProfileDetailPage() {
  const params = useParams();
  const router = useRouter();
  const { canWrite } = useRBAC();
  const id = String(params?.id || '');
  const [data, setData] = useState<any>(null);
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [sa, setSa] = useState<string>("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  const load = async () => {
    try {
      const r = await fetch(`/api/profiles/${id}`);
      const d = await r.json();
      if (r.ok) setData(d); else toast.error(d?.detail || 'Failed to load');
    } catch {
      toast.error('Failed to load');
    }
  };

  useEffect(()=>{ if (id) load(); }, [id]);

  const setDefault = async () => {
    if (!canWrite) { toast.error('View-only access'); return; }
    setSaving(true);
    try {
      const r = await fetch(`/api/profiles/${id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ is_default: true }) });
      const d = await r.json();
      if (r.ok) { toast.success('Set as default'); load(); } else { toast.error(d?.detail || 'Failed to update'); }
    } finally { setSaving(false); }
  };

  const validateNow = async () => {
    if (!canWrite) { toast.error('View-only access'); return; }
    setValidating(true);
    try {
      const r = await fetch(`/api/profiles/${id}/validate`, { method: 'POST' });
      const d = await r.json();
      if (r.ok) { toast.success(d?.message || 'Validated'); load(); } else { toast.error(d?.detail || 'Validation failed'); }
    } finally { setValidating(false); }
  };

  const saveCredential = async () => {
    if (!canWrite) { toast.error('View-only access'); return; }
    setSaving(true);
    try {
      const r = await fetch(`/api/profiles/${id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ credential: { service_account_json: sa } }) });
      const d = await r.json();
      if (r.ok) { toast.success('Credential saved'); setSa(''); load(); }
      else { toast.error(d?.detail || 'Failed to save credential'); }
    } finally { setSaving(false); }
  };

  const deleteProfile = async () => {
    if (!canWrite) { toast.error('View-only access'); return; }
    setSaving(true);
    try {
      const r = await fetch(`/api/profiles/${id}`, { method: 'DELETE' });
      if (r.status === 204) { toast.success('Deleted'); router.push('/profiles'); return; }
      const d = await r.json();
      if (r.ok) { toast.success('Deleted'); router.push('/profiles'); } else { toast.error(d?.detail || 'Failed to delete'); }
    } finally { setSaving(false); }
  };

  if (!data) {
    return (
      <div className="flex items-center gap-2 text-sm text-gray-500 dark:text-neutral-400">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading profile...
      </div>
    );
  }

  const statusClass =
    data.status === 'valid'
      ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300'
      : 'bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-neutral-300';

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <Link href="/settings" className="inline-flex items-center gap-1 text-sm text-gray-500 hover:text-gray-800 dark:text-neutral-400 dark:hover:text-neutral-200">
        <ArrowLeft className="h-4 w-4" /> Back to settings
      </Link>

      <div className="flex flex-col gap-4 rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-gray-500">Infrastructure profile</p>
          <h2 className="mt-1 text-2xl font-semibold text-gray-900 dark:text-white">{data.name}</h2>
          <p className="mt-2 font-mono text-xs text-gray-500">{data.id}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <span className="rounded-full bg-gray-100 px-2.5 py-1 text-xs font-semibold uppercase text-gray-700 dark:bg-neutral-800 dark:text-neutral-200">
              {data.provider_type}
            </span>
            <span className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${statusClass}`}>{data.status}</span>
            {data.is_default && (
              <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2.5 py-1 text-xs font-semibold text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
                <CheckCircle2 className="h-3 w-3" /> Default
              </span>
            )}
          </div>
        </div>
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            <button onClick={validateNow} disabled={validating} className="inline-flex items-center gap-2 rounded-lg border border-gray-200 px-3 py-2 text-sm font-medium dark:border-neutral-700">
              {validating ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
              {validating ? 'Validating...' : 'Validate'}
            </button>
            {!data.is_default && (
              <button onClick={setDefault} disabled={saving} className="rounded-lg border border-gray-200 px-3 py-2 text-sm font-medium dark:border-neutral-700">
                {saving ? 'Saving...' : 'Set default'}
              </button>
            )}
            <button onClick={() => setConfirmDelete(true)} disabled={saving} className="inline-flex items-center gap-2 rounded-lg border border-red-200 px-3 py-2 text-sm font-medium text-red-600 hover:bg-red-50 dark:border-red-900/50 dark:hover:bg-red-950/30">
              <Trash2 className="h-4 w-4" /> Delete
            </button>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <h3 className="text-base font-semibold text-gray-900 dark:text-white">Configuration</h3>
        {data.config && Object.keys(data.config).length > 0 ? (
          <dl className="mt-4 divide-y divide-gray-100 dark:divide-neutral-800">
            {Object.entries(data.config).map(([k, v]: any) => (
              <div key={k} className="flex items-center justify-between gap-4 py-3 text-sm">
                <dt className="text-gray-500">{k}</dt>
                <dd className="font-mono text-gray-900 dark:text-white">{String(v) || '—'}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="mt-3 text-sm text-gray-500">No extra configuration for this provider.</p>
        )}
      </div>

      {canWrite && data.provider_type === 'gcp' && (
        <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
          <h3 className="text-base font-semibold text-gray-900 dark:text-white">Credentials</h3>
          <p className="mt-1 text-sm text-gray-500">Paste a GCP service account JSON, then validate the profile.</p>
          <textarea
            rows={8}
            className="mt-4 w-full rounded-lg border border-gray-200 bg-white p-3 font-mono text-xs dark:border-neutral-700 dark:bg-neutral-950"
            value={sa}
            onChange={(e) => setSa(e.target.value)}
            placeholder="Paste GCP service account JSON"
          />
          <div className="mt-3 flex justify-end">
            <button
              onClick={saveCredential}
              disabled={saving || !sa}
              className="rounded-lg bg-brand px-4 py-2 text-sm font-semibold text-white hover:bg-brand-dark disabled:opacity-50"
            >
              {saving ? 'Saving...' : 'Save credential'}
            </button>
          </div>
        </div>
      )}
      {canWrite && (
        <TypedConfirmDialog
          open={confirmDelete}
          title="Delete profile"
          description="This removes the infrastructure profile. Clusters already created with it are not changed."
          expected={String(data.name || '')}
          confirmLabel="Delete profile"
          busy={saving}
          onClose={() => {
            if (!saving) setConfirmDelete(false);
          }}
          onConfirm={deleteProfile}
        />
      )}
    </div>
  );
}
