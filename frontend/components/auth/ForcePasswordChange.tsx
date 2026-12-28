'use client';

import { FormEvent, useState } from 'react';
import { Loader2, Lock } from 'lucide-react';

interface Props {
  initialCurrentPassword?: string;
  onDone: () => void;
  onCancel: () => void;
}

const inputClass =
  'block w-full rounded-xl border border-gray-300 bg-white py-3 pl-12 pr-4 text-sm font-medium text-gray-900 placeholder-gray-400 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-4 focus:ring-blue-500/10 disabled:cursor-not-allowed disabled:bg-gray-50';

export function ForcePasswordChange({ initialCurrentPassword = '', onDone, onCancel }: Props) {
  const [currentPassword, setCurrentPassword] = useState(initialCurrentPassword);
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('New password and confirmation do not match.');
      return;
    }
    const token = localStorage.getItem('token');
    if (!token) {
      onCancel();
      return;
    }
    setSaving(true);
    try {
      const res = await fetch('/api/auth/password', {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.access_token) {
        throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not change password');
      }
      localStorage.setItem('token', data.access_token);
      onDone();
    } catch (err: any) {
      setError(err?.message || 'Could not change password');
    } finally {
      setSaving(false);
    }
  };

  const field = (id: string, label: string, value: string, set: (v: string) => void, autoComplete: string) => (
    <div className="space-y-2">
      <label htmlFor={id} className="block text-sm font-semibold text-gray-900">
        {label}
      </label>
      <div className="relative">
        <div className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-4">
          <Lock className="h-5 w-5 text-gray-400" />
        </div>
        <input
          id={id}
          name={id}
          type="password"
          required
          autoComplete={autoComplete}
          value={value}
          onChange={(e) => set(e.target.value)}
          disabled={saving}
          className={inputClass}
        />
      </div>
    </div>
  );

  return (
    <form onSubmit={submit} className="space-y-5">
      {error && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50/80 p-4 text-sm text-red-800">
          {error}
        </div>
      )}
      {!initialCurrentPassword && field('current-password', 'Current password', currentPassword, setCurrentPassword, 'current-password')}
      {field('new-password', 'New password', newPassword, setNewPassword, 'new-password')}
      {field('confirm-password', 'Confirm new password', confirmPassword, setConfirmPassword, 'new-password')}
      <button
        type="submit"
        disabled={saving}
        className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 px-6 py-4 text-sm font-semibold text-white shadow-lg shadow-blue-500/25 disabled:opacity-60"
      >
        {saving && <Loader2 className="h-5 w-5 animate-spin" />}
        Update password and continue
      </button>
      <button type="button" onClick={onCancel} disabled={saving} className="w-full text-sm font-medium text-gray-600 hover:text-gray-900">
        Back to sign in
      </button>
    </form>
  );
}
