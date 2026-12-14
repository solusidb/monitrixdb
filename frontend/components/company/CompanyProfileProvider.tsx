"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, ReactNode } from 'react';
import {
  COMPANY_PROFILE_EVENT,
  CompanyProfile,
  DEFAULT_COMPANY,
  LicenseFeatureId,
  fetchCompanyProfile,
  isAiAllowed,
  isLicenseFeatureEnabled,
} from '@/lib/companyProfile';

type CompanyContextValue = {
  company: CompanyProfile;
  loading: boolean;
  refresh: () => Promise<void>;
  aiAllowed: boolean;
  isFeatureEnabled: (featureId: LicenseFeatureId) => boolean;
};

const CompanyProfileContext = createContext<CompanyContextValue>({
  company: DEFAULT_COMPANY,
  loading: true,
  refresh: async () => {},
  aiAllowed: true,
  isFeatureEnabled: () => true,
});

export function CompanyProfileProvider({ children }: { children: ReactNode }) {
  const [company, setCompany] = useState<CompanyProfile>(DEFAULT_COMPANY);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const profile = await fetchCompanyProfile();
      setCompany(profile);
    } catch {
      setCompany(DEFAULT_COMPANY);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    const onUpdate = (event: Event) => {
      const detail = (event as CustomEvent<CompanyProfile>).detail;
      if (detail?.name) setCompany((prev) => ({ ...prev, ...detail }));
      else refresh();
    };
    window.addEventListener(COMPANY_PROFILE_EVENT, onUpdate);
    return () => window.removeEventListener(COMPANY_PROFILE_EVENT, onUpdate);
  }, [refresh]);

  const value = useMemo<CompanyContextValue>(
    () => ({
      company,
      loading,
      refresh,
      aiAllowed: isAiAllowed(company),
      isFeatureEnabled: (featureId: LicenseFeatureId) =>
        isLicenseFeatureEnabled(company, featureId),
    }),
    [company, loading, refresh],
  );

  return (
    <CompanyProfileContext.Provider value={value}>
      {children}
    </CompanyProfileContext.Provider>
  );
}

export function useCompanyProfile() {
  return useContext(CompanyProfileContext);
}
