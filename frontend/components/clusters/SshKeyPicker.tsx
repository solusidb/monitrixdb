'use client';

import { useCallback, useEffect, useState } from 'react';
import { Check, Copy, KeyRound, Loader2, RefreshCw } from 'lucide-react';

interface SshKey {
  name: string;
  path: string;
  source: 'mounted' | 'managed';
  public_key: string | null;
  fingerprint: string | null;
  secure_permissions: boolean;
}

const inputClass =
  'w-full rounded-lg border border-gray-300 bg-white px-4 py-2.5 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white';
const buttonClass =
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-gray-300 bg-white px-3 py-2.5 text-xs font-medium text-gray-700 transition-colors hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300';

function authHeaders(): Record<string, string> {
  const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
  return { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) };
}

export function SshKeyPicker({ value, onChange }: { value: string; onChange: (path: string) => void }) {
  const [keys, setKeys] = useState<SshKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [custom, setCustom] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [showGenerate, setShowGenerate] = useState(false);
  const [newName, setNewName] = useState('monitrixdb');
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch('/api/ssh-keys', { headers: authHeaders(), cache: 'no-store' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not load SSH keys');
      setKeys(Array.isArray(data.keys) ? data.keys : []);
    } catch (err: any) {
      setError(err?.message || 'Could not load SSH keys');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const selected = keys.find((k) => k.path === value);
  const isCustom = custom || (!!value && !selected && !loading);

  const generate = async () => {
    setGenerating(true);
    setError(null);
    try {
      const res = await fetch('/api/ssh-keys', {
        method: 'POST',
        headers: authHeaders(),
        body: JSON.stringify({ name: newName.trim() }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not generate SSH key');
      setKeys((prev) => [...prev, data]);
      setCustom(false);
      setShowGenerate(false);
      onChange(data.path);
    } catch (err: any) {
      setError(err?.message || 'Could not generate SSH key');
    } finally {
      setGenerating(false);
    }
  };

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setError('Clipboard is unavailable. Select and copy the public key manually.');
    }
  };

  return (
    <div className="space-y-2">
      <label htmlFor="ssh-key-select" className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
        SSH Key (Key-based Authentication)
      </label>
      <div className="flex flex-col gap-2 sm:flex-row">
        <select
          id="ssh-key-select"
          className={`${inputClass} flex-1`}
          value={isCustom ? '__custom__' : selected ? selected.path : ''}
          onChange={(e) => {
            const next = e.target.value;
            if (next === '__custom__') {
              setCustom(true);
              return;
            }
            setCustom(false);
            onChange(next);
          }}
        >
          <option value="">{loading ? 'Loading SSH keys…' : keys.length ? 'Select an SSH key' : 'No SSH keys found'}</option>
          {keys.map((k) => (
            <option key={k.path} value={k.path}>
              {k.name} ({k.source === 'managed' ? 'generated' : 'mounted'})
            </option>
          ))}
          <option value="__custom__">Enter a custom path…</option>
        </select>
        <button type="button" className={buttonClass} onClick={load} disabled={loading} aria-label="Refresh SSH keys">
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
        </button>
        <button type="button" className={buttonClass} onClick={() => setShowGenerate((v) => !v)}>
          <KeyRound className="h-3.5 w-3.5" />
          Generate key
        </button>
      </div>

      {isCustom && (
        <input
          type="text"
          aria-label="Custom SSH key path"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="Absolute path on the control plane, e.g. /root/.ssh/id_ed25519"
          className={inputClass}
        />
      )}

      {showGenerate && (
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            aria-label="New SSH key name"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                if (newName.trim() && !generating) generate();
              }
            }}
            placeholder="Key name"
            className={`${inputClass} flex-1`}
          />
          <button
            type="button"
            onClick={generate}
            disabled={generating || !newName.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand px-4 py-2.5 text-xs font-medium text-white disabled:opacity-50"
          >
            {generating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Create key pair
          </button>
        </div>
      )}

      {error && <p role="alert" className="text-xs text-red-600 dark:text-red-400">{error}</p>}

      {selected && (
        <div className="space-y-1.5 rounded-lg border border-gray-200 bg-white p-3 text-xs dark:border-neutral-700 dark:bg-neutral-900">
          <p className="text-gray-600 dark:text-neutral-400">
            Path: <code>{selected.path}</code>
            {selected.fingerprint ? ` · ${selected.fingerprint}` : ''}
          </p>
          {!selected.secure_permissions && (
            <p className="text-amber-700 dark:text-amber-400">Key permissions are too open. Run chmod 600 on this key file.</p>
          )}
          {selected.public_key && (
            <>
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium text-gray-700 dark:text-neutral-300">
                  Add this public key to ~/.ssh/authorized_keys on each target host
                </span>
                <button type="button" className={`${buttonClass} !py-1`} onClick={() => copy(selected.public_key!)}>
                  {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                  {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
              <code className="block break-all rounded bg-gray-50 p-2 text-[11px] text-gray-800 dark:bg-neutral-800 dark:text-neutral-200">
                {selected.public_key}
              </code>
            </>
          )}
        </div>
      )}
    </div>
  );
}
