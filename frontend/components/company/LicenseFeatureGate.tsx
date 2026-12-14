"use client";

import { ReactNode } from 'react';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';
import type { LicenseFeatureId } from '@/lib/companyProfile';

type Props = {
  feature: LicenseFeatureId;
  children: ReactNode;
  /** When true, render nothing instead of a disabled notice */
  hideWhenDisabled?: boolean;
  fallback?: ReactNode;
};

const LABELS: Record<LicenseFeatureId, string> = {
  ai: 'AI Assistant',
  backup: 'Backup & PITR',
  monitoring: 'Advanced monitoring',
  import_cluster: 'Import existing clusters',
  tuning: 'Auto-tuning',
};

export function LicenseFeatureGate({
  feature,
  children,
  hideWhenDisabled = false,
  fallback,
}: Props) {
  const { isFeatureEnabled, aiAllowed, company, loading } = useCompanyProfile();
  if (loading) return null;

  const allowed =
    feature === 'ai' ? aiAllowed : isFeatureEnabled(feature);

  if (allowed) return <>{children}</>;
  if (hideWhenDisabled) return null;
  if (fallback) return <>{fallback}</>;

  const quotaHint =
    feature === 'ai' && isFeatureEnabled('ai') && !aiAllowed
      ? ` AI token quota exhausted (${company.ai_tokens_used ?? company.tokens_used ?? 0}/${company.ai_token_limit ?? company.token_limit}).`
      : '';

  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-100">
      <strong>{LABELS[feature]}</strong> is not enabled for this tenant.
      {quotaHint} Ask a platform admin to update the license in Tenant Admin.
    </div>
  );
}
