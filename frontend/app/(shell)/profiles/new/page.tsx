"use client";
import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { toast } from 'react-toastify';
import { useRBAC } from '@/hooks/useRBAC';

export default function NewProfilePage() {
  const router = useRouter();
  const { canWrite } = useRBAC();
  const [form, setForm] = useState<any>({
    project_id: '',
    name: '',
    provider_type: 'gcp',
    is_default: true,
    config: { projectId: '', region: 'us-central1' },
    credential: { service_account_json: '' }
  });
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!canWrite) {
      router.replace('/profiles');
    }
  }, [canWrite, router]);

  useEffect(() => {
    if (!canWrite) return;
    (async () => {
      try {
        const r = await fetch('/api/projects');
        if (r.ok) {
          const d = await r.json();
          setForm((f: any) => ({ ...f, project_id: d.id }));
        }
      } catch {}
    })();
  }, [canWrite]);

  const submit = async () => {
    if (!canWrite) {
      toast.error('View-only access: you cannot create profiles');
      return;
    }
    setLoading(true);
    try {
      const res = await fetch('/api/profiles', { 
        method: 'POST', 
        headers: { 'Content-Type': 'application/json' }, 
        body: JSON.stringify(form) 
      });
      const data = await res.json();
      if (res.ok) {
        toast.success('Profile created');
        window.location.href = '/profiles';
      } else {
        toast.error(data?.detail || 'Failed to create profile');
      }
    } finally {
      setLoading(false);
    }
  };

  if (!canWrite) {
    return (
      <div className="mx-auto max-w-lg rounded-2xl border border-amber-200 bg-amber-50 p-8 text-center dark:border-amber-900/40 dark:bg-amber-950/30">
        <h1 className="text-lg font-semibold text-amber-900 dark:text-amber-100">View-only access</h1>
        <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
          Your account cannot create profiles.
        </p>
        <Link
          href="/profiles"
          className="mt-4 inline-block text-sm font-medium text-blue-600 hover:underline dark:text-blue-400"
        >
          Back to profiles
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl">
      <h2 className="mb-4 text-xl font-semibold">Create Infrastructure Profile (GCP)</h2>
      <div className="space-y-4 rounded-xl border bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div>
          <label className="text-sm">Profile Name</label>
          <input 
            className="mt-1 w-full rounded-md border p-2 dark:border-neutral-700 dark:bg-neutral-800" 
            value={form.name} 
            onChange={(e) => setForm({...form, name: e.target.value})} 
          />
        </div>
        <div>
          <label className="text-sm">GCP ProjectId</label>
          <input 
            className="mt-1 w-full rounded-md border p-2 dark:border-neutral-700 dark:bg-neutral-800" 
            value={form.config.projectId} 
            onChange={(e) => setForm({...form, config: {...form.config, projectId: e.target.value}})} 
          />
        </div>
        <div>
          <label className="text-sm">Region</label>
          <input 
            className="mt-1 w-full rounded-md border p-2 dark:border-neutral-700 dark:bg-neutral-800" 
            value={form.config.region} 
            onChange={(e) => setForm({...form, config: {...form.config, region: e.target.value}})} 
          />
        </div>
        <div>
          <label className="text-sm">Service Account JSON</label>
          <textarea 
            rows={8} 
            className="mt-1 w-full rounded-md border p-2 font-mono text-xs dark:border-neutral-700 dark:bg-neutral-800" 
            value={form.credential.service_account_json} 
            onChange={(e) => setForm({...form, credential: {...form.credential, service_account_json: e.target.value}})} 
            placeholder='{"type": "service_account", ...}'
          />
        </div>
        <div className="flex items-center justify-between">
          <label className="text-sm">Set as default</label>
          <input 
            type="checkbox" 
            checked={form.is_default} 
            onChange={(e) => setForm({...form, is_default: e.target.checked})} 
          />
        </div>
        <div className="text-xs text-gray-500 dark:text-neutral-400">Project will be assigned automatically.</div>
        <div className="flex justify-end">
          <button 
            onClick={submit} 
            disabled={loading || !form.project_id} 
            className="rounded-md bg-brand px-4 py-2 text-white hover:bg-brand-dark"
          >
            {loading ? 'Saving...' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  );
}
