"use client";
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { Plus, Cloud, Server, Loader2, CheckCircle2 } from 'lucide-react';
import { useRBAC } from '@/hooks/useRBAC';

export default function ProfilesPage() {
  const { canWrite } = useRBAC();
  const { data, isLoading } = useQuery({ queryKey: ['profiles'], queryFn: async () => {
    const res = await fetch('/api/profiles');
    const json = await res.json();
    return Array.isArray(json) ? json : [];
  }});

  const profiles = (Array.isArray(data) ? data : []) as Array<any>;

  const getProviderIcon = (provider: string) => {
    switch (provider?.toLowerCase()) {
      case 'gcp':
      case 'google':
        return Cloud;
      default:
        return Server;
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Infrastructure Profiles</h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
            Configure cloud provider settings and infrastructure templates
          </p>
        </div>
        {canWrite && (
          <Link 
            href="/profiles/new" 
            className="flex items-center gap-2 rounded-lg bg-gradient-to-r from-brand to-brand-dark px-4 py-2.5 text-sm font-semibold text-white shadow-md transition-all hover:shadow-lg hover:scale-[1.02]"
          >
            <Plus className="h-4 w-4" />
            New Profile
          </Link>
        )}
      </div>

      {isLoading && (
        <div className="flex items-center justify-center rounded-xl border border-gray-200 bg-white p-12 dark:border-neutral-800 dark:bg-neutral-900">
          <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
          <span className="ml-3 text-sm text-gray-500 dark:text-neutral-400">Loading profiles...</span>
        </div>
      )}

      {!isLoading && profiles.length === 0 && (
        <div className="rounded-xl border border-gray-200 bg-white p-12 text-center dark:border-neutral-800 dark:bg-neutral-900">
          <Server className="mx-auto h-12 w-12 text-gray-400 dark:text-neutral-500" />
          <h3 className="mt-4 text-lg font-semibold text-gray-900 dark:text-white">No profiles found</h3>
          <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
            {canWrite
              ? 'Create an infrastructure profile to get started'
              : 'No infrastructure profiles yet.'}
          </p>
          {canWrite && (
            <Link 
              href="/profiles/new" 
              className="mt-4 inline-flex items-center gap-2 rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white hover:bg-brand-dark"
            >
              <Plus className="h-4 w-4" />
              Create Profile
            </Link>
          )}
        </div>
      )}

      {!isLoading && profiles.length > 0 && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {profiles.map((p: any) => {
            const ProviderIcon = getProviderIcon(p.provider_type);
            return (
              <Link 
                key={p.id} 
                href={`/profiles/${p.id}`} 
                className="group relative overflow-hidden rounded-xl border border-gray-200 bg-white p-6 shadow-sm transition-all duration-200 hover:border-brand/50 hover:shadow-lg dark:border-neutral-800 dark:bg-neutral-900"
              >
                <div className="mb-4 flex items-start justify-between">
                  <div className="rounded-lg bg-gradient-to-br from-gray-100 to-gray-200 p-2.5 dark:from-neutral-800 dark:to-neutral-700">
                    <ProviderIcon className="h-5 w-5 text-gray-700 dark:text-neutral-300" />
                  </div>
                  {p.is_default && (
                    <span className="flex items-center gap-1 rounded-full bg-blue-100 px-2.5 py-1 text-xs font-semibold text-blue-700 dark:bg-blue-900/30 dark:text-blue-400">
                      <CheckCircle2 className="h-3 w-3" />
                      Default
                    </span>
                  )}
                </div>
                <h3 className="mb-2 text-lg font-semibold text-gray-900 group-hover:text-brand dark:text-white">
                  {p.name}
                </h3>
                <div className="mb-3 flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-400">
                  <span className="font-medium capitalize">{p.provider_type}</span>
                  {p.status && (
                    <>
                      <span className="text-gray-400">•</span>
                      <span className="capitalize">{p.status}</span>
                    </>
                  )}
                </div>
                {p.description && (
                  <p className="line-clamp-2 text-sm text-gray-500 dark:text-neutral-400">{p.description}</p>
                )}
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}



