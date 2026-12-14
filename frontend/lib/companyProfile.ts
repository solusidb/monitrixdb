export type LicenseFeatureId =
  | 'ai'
  | 'backup'
  | 'monitoring'
  | 'import_cluster'
  | 'tuning';

export type CompanyProfile = {
  id?: string;
  name: string;
  legal_name?: string | null;
  website?: string | null;
  primary_domain?: string | null;
  industry?: string | null;
  country?: string | null;
  timezone?: string | null;
  support_email?: string | null;
  contact_name?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  address?: string | null;
  logo_url?: string | null;
  description?: string | null;
  project_id?: string | null;
  project_name?: string | null;
  /** null/undefined = all technologies; list = allowlist from Tenant Admin */
  allowed_technologies?: string[] | null;
  /** null = all product features; list = allowlist from Tenant Admin license */
  license_features?: string[] | null;
  license_key?: string | null;
  token_limit?: number | null;
  tokens_used?: number | null;
  ai_token_limit?: number | null;
  ai_tokens_used?: number | null;
  features_enabled?: Partial<Record<LicenseFeatureId, boolean>> | null;
  /** AI feature on AND quota remaining (from control-plane) */
  ai_allowed?: boolean | null;
};

export function isLicenseFeatureEnabled(
  company: CompanyProfile | null | undefined,
  featureId: LicenseFeatureId,
): boolean {
  if (!company) return true;
  const map = company.features_enabled;
  if (map && typeof map[featureId] === 'boolean') return Boolean(map[featureId]);
  if (company.license_features == null) return true;
  return company.license_features.includes(featureId);
}

export function isAiAllowed(company: CompanyProfile | null | undefined): boolean {
  if (!company) return true;
  if (typeof company.ai_allowed === 'boolean') return company.ai_allowed;
  if (!isLicenseFeatureEnabled(company, 'ai')) return false;
  const limit = company.ai_token_limit ?? company.token_limit;
  if (limit == null) return true;
  const used = company.ai_tokens_used ?? company.tokens_used ?? 0;
  return used < limit;
}

export const COMPANY_PROFILE_EVENT = 'company-profile-updated';

export const DEFAULT_COMPANY: CompanyProfile = {
  name: 'MonitrixDB',
  logo_url: '/icon.png',
};

/** Map common country names to ISO-3166 alpha-2 for SSL certs. */
export function countryToIso2(country?: string | null): string {
  if (!country) return 'ID';
  const raw = country.trim();
  if (raw.length === 2) return raw.toUpperCase();
  const key = raw.toLowerCase();
  const map: Record<string, string> = {
    indonesia: 'ID',
    singapore: 'SG',
    malaysia: 'MY',
    thailand: 'TH',
    vietnam: 'VN',
    philippines: 'PH',
    india: 'IN',
    japan: 'JP',
    'south korea': 'KR',
    korea: 'KR',
    australia: 'AU',
    'united states': 'US',
    usa: 'US',
    'united kingdom': 'GB',
    uk: 'GB',
    germany: 'DE',
    netherlands: 'NL',
  };
  return map[key] || 'ID';
}

export async function fetchCompanyProfile(): Promise<CompanyProfile> {
  const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
  const res = await fetch('/api/organizations/current', {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: 'no-store',
  });
  if (!res.ok) return DEFAULT_COMPANY;
  const data = await res.json().catch(() => null);
  if (!data || typeof data !== 'object') return DEFAULT_COMPANY;
  return {
    ...DEFAULT_COMPANY,
    ...data,
    name: (data.name || DEFAULT_COMPANY.name).trim() || DEFAULT_COMPANY.name,
  };
}

export function notifyCompanyProfileUpdated(profile?: CompanyProfile) {
  if (typeof window === 'undefined') return;
  window.dispatchEvent(new CustomEvent(COMPANY_PROFILE_EVENT, { detail: profile }));
}
