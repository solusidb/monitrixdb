export const ACTIVE_ORG_KEY = 'activeOrganizationId';
export const TENANCY_CHANGED_EVENT = 'tenancy-changed';

export function getActiveOrganizationId(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(ACTIVE_ORG_KEY);
}

export function setActiveOrganizationId(id: string | null) {
  if (typeof window === 'undefined') return;
  if (id) localStorage.setItem(ACTIVE_ORG_KEY, id);
  else localStorage.removeItem(ACTIVE_ORG_KEY);
  window.dispatchEvent(new CustomEvent(TENANCY_CHANGED_EVENT, { detail: { organizationId: id } }));
}

export function authHeaders(): HeadersInit {
  const headers: HeadersInit = {};
  const token = typeof window !== 'undefined' ? localStorage.getItem('token') : null;
  if (token) headers['Authorization'] = `Bearer ${token}`;
  const org = getActiveOrganizationId();
  if (org) headers['X-Organization-Id'] = org;
  return headers;
}
