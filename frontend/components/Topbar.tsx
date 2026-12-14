"use client";
import { Moon, Sun, Bell, Menu, X, Search, LogOut, User, ChevronDown, Loader2, Building2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { toast } from 'react-toastify';
import { api } from '@/lib/api';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';
import {
  ACTIVE_ORG_KEY,
  TENANCY_CHANGED_EVENT,
  authHeaders,
  getActiveOrganizationId,
  setActiveOrganizationId,
} from '@/lib/tenancy';
import { decodeAccessFromToken } from '@/lib/dashboardAccess';

type HeaderUser = {
  username?: string;
  email?: string | null;
};

type HeaderAlert = {
  id: string;
  rule_name?: string;
  message?: string;
  severity?: string;
  cluster_id?: string | null;
  fired_at?: string;
};

export function Topbar() {
  const { company } = useCompanyProfile();
  const [dark, setDark] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(() =>
    typeof window !== 'undefined' ? !window.matchMedia('(max-width: 960px)').matches : true
  );
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [user, setUser] = useState<HeaderUser | null>(null);
  const [alerts, setAlerts] = useState<HeaderAlert[]>([]);
  const [alertCount, setAlertCount] = useState(0);
  const [alertsLoading, setAlertsLoading] = useState(false);
  const [alertsError, setAlertsError] = useState('');
  const [mtEnabled, setMtEnabled] = useState(false);
  const [tenants, setTenants] = useState<{ id: string; name: string }[]>([]);
  const [activeOrgId, setActiveOrgId] = useState<string>('');
  const [isPlatformAdmin, setIsPlatformAdmin] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const router = useRouter();

  useEffect(() => {
    if (dark) document.documentElement.classList.add('dark');
    else document.documentElement.classList.remove('dark');
  }, [dark]);

  useEffect(() => {
    window.dispatchEvent(new CustomEvent('sidebarToggle', { detail: sidebarOpen }));
  }, [sidebarOpen]);

  // Stay in sync when layout/sidebar close the drawer (mobile backdrop, route change)
  useEffect(() => {
    const onToggle = (event: Event) => {
      const next = !!(event as CustomEvent).detail;
      setSidebarOpen((prev) => (prev === next ? prev : next));
    };
    window.addEventListener('sidebarToggle', onToggle as EventListener);
    return () => window.removeEventListener('sidebarToggle', onToggle as EventListener);
  }, []);

  useEffect(() => {
    const token = localStorage.getItem('token');
    if (!token) return;
    const access = decodeAccessFromToken(token);
    try {
      const payload = JSON.parse(atob(token.split('.')[1]));
      setIsPlatformAdmin(!!payload.is_platform_admin || access.accessMode === 'full');
    } catch {
      setIsPlatformAdmin(access.accessMode === 'full');
    }
    fetch('/api/auth/me', {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && (data.username || data.email)) {
          setUser(data);
          if (data.username) localStorage.setItem('username', data.username);
          if (data.is_platform_admin != null) setIsPlatformAdmin(!!data.is_platform_admin);
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    let cancelled = false;
    const loadTenancy = async () => {
      try {
        const [tenancyRes, orgsRes] = await Promise.all([
          fetch('/api/organizations/tenancy', { headers: authHeaders() }),
          fetch('/api/organizations', { headers: authHeaders() }),
        ]);
        const tenancy = await tenancyRes.json().catch(() => ({}));
        const orgsBody = await orgsRes.json().catch(() => ({}));
        if (cancelled) return;
        const on = !!tenancy.multi_tenant_enabled;
        setMtEnabled(on);
        const list = Array.isArray(orgsBody.organizations) ? orgsBody.organizations : [];
        setTenants(list.map((o: { id: string; name: string }) => ({ id: o.id, name: o.name })));
        const current = getActiveOrganizationId() || '';
        // Drop stale ids (e.g. Tenant Admin portal UUID written into the same key)
        if (current && !list.some((o: { id: string }) => o.id === current)) {
          setActiveOrganizationId(null);
          setActiveOrgId('');
        } else {
          setActiveOrgId(current);
        }
      } catch {
        if (!cancelled) setMtEnabled(false);
      }
    };
    loadTenancy();
    const onChange = () => setActiveOrgId(getActiveOrganizationId() || '');
    window.addEventListener(TENANCY_CHANGED_EVENT, onChange);
    return () => {
      cancelled = true;
      window.removeEventListener(TENANCY_CHANGED_EVENT, onChange);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const loadCount = async () => {
      try {
        const res = await api.get('/alerts/instances', { params: { status: 'firing', limit: 20 } });
        const list = res.data?.alerts || res.data?.items || [];
        if (!cancelled) setAlertCount(Array.isArray(list) ? list.length : 0);
      } catch {
        if (!cancelled) setAlertCount(0);
      }
    };
    loadCount();
    const timer = window.setInterval(loadCount, 60000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (!userMenuOpen && !notifOpen) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) {
        setUserMenuOpen(false);
        setNotifOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [userMenuOpen, notifOpen]);

  const openNotifications = async () => {
    const next = !notifOpen;
    setUserMenuOpen(false);
    setNotifOpen(next);
    if (!next) return;
    setAlertsLoading(true);
    setAlertsError('');
    try {
      const res = await api.get('/alerts/instances', { params: { status: 'firing', limit: 8 } });
      const list = res.data?.alerts || res.data?.items || [];
      const rows = Array.isArray(list) ? list : [];
      setAlerts(rows);
      setAlertCount(rows.length);
    } catch {
      setAlerts([]);
      setAlertsError('Could not load alerts');
    } finally {
      setAlertsLoading(false);
    }
  };

  const openAlert = (alert: HeaderAlert) => {
    setNotifOpen(false);
    if (alert.cluster_id) router.push(`/clusters/${alert.cluster_id}`);
    else router.push('/monitoring');
  };

  const openProfile = () => {
    setUserMenuOpen(false);
    router.push('/account');
  };

  const handleLogout = () => {
    localStorage.removeItem('token');
    localStorage.removeItem(ACTIVE_ORG_KEY);
    sessionStorage.clear();
    toast.success('Logged out successfully');
    window.location.href = '/login';
  };

  const switchTenant = (orgId: string) => {
    setActiveOrganizationId(orgId || null);
    setActiveOrgId(orgId);
    toast.info(orgId ? 'Organization switched' : 'Showing all organizations');
    // Refresh lists that are organization-scoped
    window.location.reload();
  };

  const displayName = user?.username || 'Admin User';
  const displayEmail = user?.email || (user?.username ? '' : 'admin@dbaas.local');

  return (
    <header className="sticky top-0 z-50 border-b border-gray-200 bg-white shadow-sm backdrop-blur-sm dark:border-neutral-800 dark:bg-neutral-900">
      <div className="flex items-center justify-between px-6 py-4">
        <div className="flex items-center gap-4">
          <button
            onClick={() => setSidebarOpen(!sidebarOpen)}
            className="rounded-lg p-2 text-gray-600 transition-colors hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
            aria-label="Toggle sidebar"
          >
            {sidebarOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
          <div className="hidden md:flex items-center gap-3">
            <div className="hidden lg:block max-w-[220px]">
              <p className="truncate text-sm font-semibold text-gray-900 dark:text-white" title={company.name}>
                {company.name}
              </p>
              {company.industry || company.country ? (
                <p className="truncate text-xs text-gray-500 dark:text-neutral-400">
                  {[company.industry, company.country].filter(Boolean).join(' · ')}
                </p>
              ) : (
                <p className="truncate text-xs text-gray-500 dark:text-neutral-400">Company workspace</p>
              )}
            </div>
            {mtEnabled && isPlatformAdmin && tenants.length > 0 && (
              <div className="hidden md:flex items-center gap-2">
                <Building2 className="h-4 w-4 text-gray-400" />
                <select
                  value={activeOrgId}
                  onChange={(e) => switchTenant(e.target.value)}
                  className="max-w-[180px] rounded-lg border border-gray-300 bg-gray-50 py-1.5 pl-2 pr-8 text-xs font-medium text-gray-800 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                  title="Active organization"
                >
                  <option value="">All organizations</option>
                  {tenants.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <div className="relative">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
              <input
                type="search"
                placeholder="Search clusters, profiles..."
                className="w-64 rounded-lg border border-gray-300 bg-gray-50 py-2 pl-10 pr-4 text-sm placeholder:text-gray-400 focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white dark:placeholder:text-neutral-500"
              />
            </div>
          </div>
        </div>
        <div ref={menuRef} className="flex items-center gap-2">
          <button
            onClick={() => setDark((v) => !v)}
            className="rounded-lg p-2 text-gray-600 transition-colors hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
            aria-label="Toggle theme"
          >
            {dark ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
          </button>
          <div className="relative">
            <button
              onClick={openNotifications}
              className="relative rounded-lg p-2 text-gray-600 transition-colors hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
              aria-label="Notifications"
              aria-expanded={notifOpen}
            >
              <Bell className="h-5 w-5" />
              {alertCount > 0 && (
                <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-red-500"></span>
              )}
            </button>
            {notifOpen && (
              <div className="absolute right-0 top-full z-50 mt-2 w-80 rounded-lg border border-gray-200 bg-white shadow-lg dark:border-neutral-700 dark:bg-neutral-800">
                <div className="border-b border-gray-200 px-3 py-2 dark:border-neutral-700">
                  <p className="text-sm font-medium text-gray-900 dark:text-white">Notifications</p>
                  <p className="text-xs text-gray-500 dark:text-neutral-400">Firing alerts</p>
                </div>
                <div className="max-h-80 overflow-y-auto p-2">
                  {alertsLoading && (
                    <div className="flex items-center gap-2 px-2 py-3 text-sm text-gray-500">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Loading alerts...
                    </div>
                  )}
                  {!alertsLoading && alertsError && (
                    <p className="px-2 py-3 text-sm text-red-600">{alertsError}</p>
                  )}
                  {!alertsLoading && !alertsError && alerts.length === 0 && (
                    <p className="px-2 py-3 text-sm text-gray-500 dark:text-neutral-400">No firing alerts.</p>
                  )}
                  {!alertsLoading && alerts.map((alert) => (
                    <button
                      key={alert.id}
                      onClick={() => openAlert(alert)}
                      className="w-full rounded-lg px-2 py-2 text-left hover:bg-gray-100 dark:hover:bg-neutral-700"
                    >
                      <p className="text-sm font-medium text-gray-900 dark:text-white">
                        {alert.rule_name || 'Alert'}
                      </p>
                      <p className="line-clamp-2 text-xs text-gray-500 dark:text-neutral-400">
                        {alert.message || alert.severity || 'Firing'}
                      </p>
                    </button>
                  ))}
                </div>
                <button
                  onClick={() => {
                    setNotifOpen(false);
                    router.push('/monitoring');
                  }}
                  className="w-full border-t border-gray-200 px-3 py-2 text-left text-sm text-brand hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-700"
                >
                  Open monitoring
                </button>
              </div>
            )}
          </div>
          <div className="relative ml-2 border-l border-gray-200 pl-3 dark:border-neutral-700">
            <button
              onClick={() => {
                setNotifOpen(false);
                setUserMenuOpen((open) => !open);
              }}
              className="flex items-center gap-3 rounded-lg p-2 transition-colors hover:bg-gray-100 dark:hover:bg-neutral-800"
              aria-label="User menu"
              aria-expanded={userMenuOpen}
            >
              <div className="flex flex-col items-end">
                <span className="text-sm font-medium text-gray-900 dark:text-white">{displayName}</span>
                {displayEmail && (
                  <span className="text-xs text-gray-500 dark:text-neutral-400">{displayEmail}</span>
                )}
              </div>
              <div className="h-10 w-10 rounded-full bg-gradient-to-br from-brand to-brand-dark ring-2 ring-gray-200 dark:ring-neutral-700"></div>
              <ChevronDown className={`h-4 w-4 text-gray-500 transition-transform dark:text-neutral-400 ${userMenuOpen ? 'rotate-180' : ''}`} />
            </button>

            {userMenuOpen && (
              <div className="absolute right-0 top-full z-50 mt-2 w-56 rounded-lg border border-gray-200 bg-white shadow-lg dark:border-neutral-700 dark:bg-neutral-800">
                <div className="p-2">
                  <div className="border-b border-gray-200 px-3 py-2 dark:border-neutral-700">
                    <p className="text-sm font-medium text-gray-900 dark:text-white">{displayName}</p>
                    {displayEmail && (
                      <p className="text-xs text-gray-500 dark:text-neutral-400">{displayEmail}</p>
                    )}
                  </div>
                  <button
                    onClick={openProfile}
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm text-gray-700 transition-colors hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                  >
                    <User className="h-4 w-4" />
                    <span>My account</span>
                  </button>
                  <button
                    onClick={() => {
                      setUserMenuOpen(false);
                      router.push('/settings');
                    }}
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm text-gray-700 transition-colors hover:bg-gray-100 dark:text-neutral-300 dark:hover:bg-neutral-700"
                  >
                    <Building2 className="h-4 w-4" />
                    <span>Company settings</span>
                  </button>
                  <button
                    onClick={handleLogout}
                    className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm text-red-600 transition-colors hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20"
                  >
                    <LogOut className="h-4 w-4" />
                    <span>Logout</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
}
