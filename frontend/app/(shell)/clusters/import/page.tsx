"use client";

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { ArrowLeft, Database, Cloud, CheckCircle2, AlertCircle, Shield } from 'lucide-react';
import Link from 'next/link';
import { ImportClusterForm } from '@/components/clusters/ImportClusterForm';
import { useRBAC } from '@/hooks/useRBAC';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';
import { isLicenseFeatureEnabled } from '@/lib/companyProfile';

export default function ImportClusterPage() {
  const router = useRouter();
  const { canWrite } = useRBAC();
  const { company, loading: companyLoading } = useCompanyProfile();
  const importLicensed = isLicenseFeatureEnabled(company, 'import_cluster');
  const [importType, setImportType] = useState<'self_managed' | 'cloud_managed' | null>(null);

  useEffect(() => {
    if (!canWrite) {
      router.replace('/clusters');
    }
  }, [canWrite, router]);

  if (!canWrite) {
    return (
      <div className="mx-auto max-w-lg rounded-2xl border border-amber-200 bg-amber-50 p-8 text-center dark:border-amber-900/40 dark:bg-amber-950/30">
        <Shield className="mx-auto mb-3 h-8 w-8 text-amber-600 dark:text-amber-400" />
        <h1 className="text-lg font-semibold text-amber-900 dark:text-amber-100">View-only access</h1>
        <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
          Your account cannot import clusters. Contact a tenant admin for full access.
        </p>
        <Link
          href="/clusters"
          className="mt-4 inline-block text-sm font-medium text-blue-600 hover:underline dark:text-blue-400"
        >
          Back to clusters
        </Link>
      </div>
    );
  }

  if (!companyLoading && !importLicensed) {
    return (
      <div className="mx-auto max-w-lg rounded-2xl border border-amber-200 bg-amber-50 p-8 text-center dark:border-amber-900/40 dark:bg-amber-950/30">
        <Shield className="mx-auto mb-3 h-8 w-8 text-amber-600 dark:text-amber-400" />
        <h1 className="text-lg font-semibold text-amber-900 dark:text-amber-100">Import not licensed</h1>
        <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
          Cluster import is disabled for this tenant. Ask Tenant Admin to enable the{' '}
          <code>import_cluster</code> license feature.
        </p>
        <Link
          href="/clusters"
          className="mt-4 inline-block text-sm font-medium text-blue-600 hover:underline dark:text-blue-400"
        >
          Back to clusters
        </Link>
      </div>
    );
  }

  return (
    <div className="w-full max-w-none">
      <div className="w-full">
        {/* Header */}
        <div className="mb-8">
          <button
            onClick={() => router.back()}
            className="mb-4 flex items-center gap-2 text-sm text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-100"
          >
            <ArrowLeft className="h-4 w-4" />
            Back
          </button>
          <h1 className="text-3xl font-bold text-gray-900 dark:text-white">
            Import Existing Cluster
          </h1>
          <p className="mt-2 text-gray-600 dark:text-neutral-400">
            Import an existing database cluster to manage it through this platform
          </p>
        </div>

        {/* Import Type Selection */}
        {!importType && (
          <div className="mb-8 grid gap-6 md:grid-cols-2">
            {/* Self-Managed Option */}
            <button
              onClick={() => setImportType('self_managed')}
              className="group relative flex flex-col items-start rounded-lg border-2 border-gray-200 bg-white p-6 text-left transition-all hover:border-indigo-500 hover:shadow-lg dark:border-neutral-800 dark:bg-neutral-900 dark:hover:border-indigo-500"
            >
              <div className="mb-4 rounded-lg bg-gradient-to-br from-indigo-600 to-indigo-700 p-3 shadow-md">
                <Database className="h-6 w-6 text-white" />
              </div>
              <h3 className="mb-2 text-lg font-semibold text-gray-900 dark:text-white">
                Self-Managed Cluster
              </h3>
              <p className="text-sm text-gray-600 dark:text-neutral-400">
                Import a database cluster running on VMs or servers with SSH access.
                Full monitoring and management capabilities available.
              </p>
              <ul className="mt-4 space-y-2 text-xs text-gray-500 dark:text-neutral-500">
                <li className="flex items-center gap-2">
                  <CheckCircle2 className="h-3 w-3 text-green-500" />
                  SSH access required
                </li>
                <li className="flex items-center gap-2">
                  <CheckCircle2 className="h-3 w-3 text-green-500" />
                  Full monitoring support
                </li>
                <li className="flex items-center gap-2">
                  <CheckCircle2 className="h-3 w-3 text-green-500" />
                  Complete management
                </li>
              </ul>
            </button>

            {/* Cloud-Managed Option */}
            <button
              onClick={() => setImportType('cloud_managed')}
              className="group relative flex flex-col items-start rounded-lg border-2 border-gray-200 bg-white p-6 text-left transition-all hover:border-indigo-500 hover:shadow-lg dark:border-neutral-800 dark:bg-neutral-900 dark:hover:border-indigo-500"
            >
              <div className="mb-4 rounded-lg bg-gradient-to-br from-gray-600 to-gray-700 p-3 shadow-md">
                <Cloud className="h-6 w-6 text-white" />
              </div>
              <h3 className="mb-2 text-lg font-semibold text-gray-900 dark:text-white">
                Cloud-Managed Database
              </h3>
              <p className="text-sm text-gray-600 dark:text-neutral-400">
                Import an existing RDS, Aurora, Cloud SQL, Azure Database, or any other managed PostgreSQL or MySQL endpoint.
                Connection-based management with query monitoring.
              </p>
              <ul className="mt-4 space-y-2 text-xs text-gray-500 dark:text-neutral-500">
                <li className="flex items-center gap-2">
                  <CheckCircle2 className="h-3 w-3 text-green-500" />
                  Endpoint, database user, and read-only CloudWatch key; secrets stay in Vault
                </li>
                <li className="flex items-center gap-2">
                  <AlertCircle className="h-3 w-3 text-yellow-500" />
                  Query-based monitoring
                </li>
                <li className="flex items-center gap-2">
                  <AlertCircle className="h-3 w-3 text-yellow-500" />
                  Limited configuration
                </li>
              </ul>
            </button>
          </div>
        )}

        {/* Import Form */}
        {importType && (
          <div className="rounded-lg border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
            <ImportClusterForm
              importType={importType}
              onCancel={() => setImportType(null)}
              onSuccess={(clusterId) => {
                router.push(`/clusters/${clusterId}`);
              }}
            />
          </div>
        )}
      </div>
    </div>
  );
}

























