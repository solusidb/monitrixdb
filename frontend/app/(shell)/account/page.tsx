"use client";

import { FormEvent, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2, LogOut, ShieldCheck } from 'lucide-react';
import { toast } from 'react-toastify';

type Account = {
  username?: string;
  email?: string | null;
  auth_method?: 'password' | 'google';
};

const fieldClass =
  'mt-1.5 w-full rounded-lg border border-gray-200 bg-white px-3 py-2.5 text-sm text-gray-900 outline-none transition focus:border-brand focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-950 dark:text-white';

export default function AccountPage() {
  const router = useRouter();
  const [account, setAccount] = useState<Account | null>(null);
  const [loadError, setLoadError] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const token = localStorage.getItem('token');
    if (!token) return;
    fetch('/api/auth/me', { headers: { Authorization: `Bearer ${token}` } })
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data?.detail || 'Could not load account');
        setAccount(data);
      })
      .catch((error: Error) => setLoadError(error.message));
  }, []);

  const logout = () => {
    localStorage.removeItem('token');
    sessionStorage.clear();
    toast.success('Logged out successfully');
    window.location.href = '/login';
  };

  const changePassword = async (event: FormEvent) => {
    event.preventDefault();
    if (newPassword.length < 8) {
      toast.error('New password must be at least 8 characters');
      return;
    }
    if (newPassword !== confirmPassword) {
      toast.error('New password and confirmation do not match');
      return;
    }
    const token = localStorage.getItem('token');
    if (!token) {
      router.replace('/login');
      return;
    }
    setSaving(true);
    try {
      const res = await fetch('/api/auth/password', {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = data?.detail;
        throw new Error(typeof detail === 'string' ? detail : 'Could not change password');
      }
      if (data.access_token) localStorage.setItem('token', data.access_token);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      toast.success('Password updated');
    } catch (error: any) {
      toast.error(error?.message || 'Could not change password');
    } finally {
      setSaving(false);
    }
  };

  const isGoogle = account?.auth_method === 'google';
  const displayName = account?.username || 'Account';
  const initial = displayName.trim().charAt(0).toUpperCase() || 'A';
  const signInLabel = isGoogle ? 'Google' : 'Password';

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-gray-900 dark:text-white">Profile</h1>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          Identity for the operator signed in to this control plane.
        </p>
      </header>

      {loadError && (
        <p className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900/50 dark:bg-red-950/40 dark:text-red-300">
          {loadError}
        </p>
      )}

      <section className="overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-4 border-b border-gray-100 px-6 py-5 dark:border-neutral-800">
          <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-brand to-brand-dark text-lg font-semibold text-white">
            {account ? initial : '·'}
          </div>
          <div className="min-w-0">
            <h2 className="truncate text-lg font-semibold text-gray-900 dark:text-white">
              {account ? displayName : 'Loading account'}
            </h2>
            <p className="mt-0.5 truncate text-sm text-gray-500 dark:text-neutral-400">
              {account?.email || 'No email on this account'}
            </p>
          </div>
          {account && (
            <span className="ml-auto inline-flex items-center gap-1.5 rounded-full bg-gray-100 px-2.5 py-1 text-xs font-medium text-gray-700 dark:bg-neutral-800 dark:text-neutral-200">
              <ShieldCheck className="h-3.5 w-3.5" />
              {signInLabel}
            </span>
          )}
        </div>

        <dl className="grid gap-px bg-gray-100 sm:grid-cols-3 dark:bg-neutral-800">
          <IdentityCell label="Username" value={account?.username || '—'} />
          <IdentityCell label="Email" value={account?.email || 'Not set'} />
          <IdentityCell label="Sign-in" value={account ? signInLabel : '—'} />
        </dl>

        <div className="flex justify-end px-6 py-4">
          <button
            type="button"
            onClick={logout}
            className="inline-flex items-center gap-2 rounded-lg border border-gray-200 px-3.5 py-2 text-sm font-medium text-gray-700 transition hover:bg-gray-50 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
          >
            <LogOut className="h-4 w-4" />
            Sign out
          </button>
        </div>
      </section>

      {account && !isGoogle && (
        <section className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
          <div className="border-b border-gray-100 px-6 py-5 dark:border-neutral-800">
            <h2 className="text-base font-semibold text-gray-900 dark:text-white">Password</h2>
            <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
              At least 8 characters. This replaces the password for the local account.
            </p>
          </div>
          <form onSubmit={changePassword}>
            <div className="grid gap-4 px-6 py-5 sm:grid-cols-2">
              <label className="block text-sm font-medium text-gray-700 sm:col-span-2 dark:text-neutral-300">
                Current password
                <input
                  type="password"
                  autoComplete="current-password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  className={fieldClass}
                  required
                />
              </label>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                New password
                <input
                  type="password"
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className={fieldClass}
                  minLength={8}
                  required
                />
              </label>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                Confirm new password
                <input
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className={fieldClass}
                  minLength={8}
                  required
                />
              </label>
            </div>
            <div className="flex justify-end border-t border-gray-100 px-6 py-4 dark:border-neutral-800">
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-2 rounded-lg bg-brand px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-brand-dark disabled:opacity-50"
              >
                {saving && <Loader2 className="h-4 w-4 animate-spin" />}
                {saving ? 'Saving...' : 'Update password'}
              </button>
            </div>
          </form>
        </section>
      )}

      {isGoogle && (
        <section className="rounded-xl border border-gray-200 bg-white px-6 py-5 text-sm text-gray-600 shadow-sm dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-300">
          Signed in with Google. The password for this account is managed by Google.
        </section>
      )}
    </div>
  );
}

function IdentityCell({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-white px-6 py-4 dark:bg-neutral-900">
      <dt className="text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">{label}</dt>
      <dd className="mt-1 truncate text-sm font-medium text-gray-900 dark:text-white">{value}</dd>
    </div>
  );
}
