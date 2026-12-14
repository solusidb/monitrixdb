"use client";
import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { CreateClusterForm } from '@/components/clusters/CreateClusterForm';
import { useRBAC } from '@/hooks/useRBAC';
import { Shield } from 'lucide-react';
import Link from 'next/link';

export default function NewClusterPage() {
  const { canWrite } = useRBAC();
  const router = useRouter();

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
          Your account cannot create clusters. Contact a tenant admin for full access.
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

  return <CreateClusterForm />;
}
