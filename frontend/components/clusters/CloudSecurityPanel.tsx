"use client";

import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Loader2, ShieldCheck } from 'lucide-react';

interface CloudSecurityStatus {
  tls: boolean | null;
  force_ssl: boolean | null;
  min_protocol: string | null;
  password_encryption: string | null;
  tls_sessions: number | null;
  sessions: number | null;
  storage_encrypted: boolean | null;
  login_roles: number | null;
  message: string | null;
}

function label(value: boolean | null): string {
  if (value === null) return 'Unknown';
  return value ? 'On' : 'Off';
}

export function CloudSecurityPanel({ clusterId }: { clusterId: string }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['cloud-security', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/cloud/security`);
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || 'Could not read cloud security settings');
      }
      return res.json() as Promise<CloudSecurityStatus>;
    },
  });

  const rows = [
    ['TLS', label(data?.tls ?? null)],
    ['Force TLS', label(data?.force_ssl ?? null)],
    ['Minimum protocol', data?.min_protocol || '—'],
    ['Password encryption', data?.password_encryption || '—'],
    ['Storage encryption', label(data?.storage_encrypted ?? null)],
    ['Sessions on TLS', data ? `${data.tls_sessions ?? 0} / ${data.sessions ?? 0}` : '—'],
    ['Login roles', data?.login_roles == null ? '—' : String(data.login_roles)],
  ];

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="mb-4 flex items-center gap-2">
        <ShieldCheck className="h-5 w-5 text-blue-600" />
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Cloud security</h3>
      </div>
      <p className="mb-4 text-sm text-gray-600 dark:text-neutral-400">
        Aurora requires TLS on the database port. Client certificates and pg_hba.conf stay with AWS. This card only reads the current settings.
      </p>
      {isLoading && (
        <div className="flex items-center gap-2 text-sm text-gray-500">
          <Loader2 className="h-4 w-4 animate-spin" />
          Reading security settings
        </div>
      )}
      {error && (
        <p className="text-sm text-red-600">{error instanceof Error ? error.message : 'Could not read security settings'}</p>
      )}
      {data && (
        <>
          {data.message && <p className="mb-3 text-sm text-amber-700 dark:text-amber-300">{data.message}</p>}
          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {rows.map(([name, value]) => (
              <div key={name} className="rounded-lg border border-gray-100 px-3 py-2 dark:border-neutral-800">
                <dt className="text-xs text-gray-500 dark:text-neutral-400">{name}</dt>
                <dd className="text-sm font-medium text-gray-900 dark:text-white">{value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </div>
  );
}
