"use client";
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { Database, Server, ShieldCheck, BarChart2, Users, Settings, Activity, HardDrive, FileText } from 'lucide-react';
import clsx from 'clsx';
import { useEffect, useState } from 'react';
import {
  DASHBOARD_MENUS,
  DashboardMenuKey,
  canAccessMenu,
  decodeAccessFromToken,
  menuKeyFromPath,
} from '@/lib/dashboardAccess';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

const ICONS: Record<DashboardMenuKey, typeof BarChart2> = {
  dashboard: BarChart2,
  clusters: Database,
  nodes: HardDrive,
  tasks: Activity,
  operations: Server,
  security: ShieldCheck,
  monitoring: BarChart2,
  audit: FileText,
  users: Users,
  settings: Settings,
};

export function Sidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const { company } = useCompanyProfile();
  const [open, setOpen] = useState(() =>
    typeof window !== 'undefined' ? !window.matchMedia('(max-width: 960px)').matches : true
  );
  const [access, setAccess] = useState(() => decodeAccessFromToken(
    typeof window !== 'undefined' ? localStorage.getItem('token') : null
  ));

  useEffect(() => {
    const handleToggle = (event: CustomEvent) => {
      setOpen(!!event.detail);
    };
    window.addEventListener('sidebarToggle', handleToggle as EventListener);
    return () => window.removeEventListener('sidebarToggle', handleToggle as EventListener);
  }, []);

  useEffect(() => {
    const refresh = () => setAccess(decodeAccessFromToken(localStorage.getItem('token')));
    refresh();
    window.addEventListener('storage', refresh);
    return () => window.removeEventListener('storage', refresh);
  }, []);

  useEffect(() => {
    const key = menuKeyFromPath(pathname);
    if (!key) return;
    if (!canAccessMenu(access.accessMode, access.menus, key)) {
      const first = DASHBOARD_MENUS.find((m) =>
        canAccessMenu(access.accessMode, access.menus, m.key)
      );
      router.replace(first?.href || '/');
    }
  }, [pathname, access, router]);

  // Close drawer after navigation on small screens
  useEffect(() => {
    if (typeof window === 'undefined') return;
    if (window.matchMedia('(max-width: 960px)').matches && open) {
      window.dispatchEvent(new CustomEvent('sidebarToggle', { detail: false }));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  const visible = DASHBOARD_MENUS.filter((item) =>
    canAccessMenu(access.accessMode, access.menus, item.key)
  );

  return (
    <aside
      className={clsx(
        'z-40 flex h-[100dvh] w-64 shrink-0 flex-col border-r border-gray-200 bg-white shadow-sm transition-transform duration-300 ease-in-out dark:border-neutral-800 dark:bg-neutral-900',
        // Desktop: sticky in flow; Mobile: fixed drawer
        'lg:sticky lg:top-0 lg:translate-x-0',
        'fixed inset-y-0 left-0 lg:relative',
        open ? 'translate-x-0' : '-translate-x-full lg:hidden'
      )}
    >
      <div className="mb-6 flex items-center gap-3 px-4 pb-4 pt-6">
        {company.logo_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={company.logo_url}
            alt={company.name}
            className="h-10 w-10 rounded-lg object-cover shadow-md ring-1 ring-gray-200 dark:ring-neutral-700"
          />
        ) : (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src="/icon.png"
            alt="MonitrixDB"
            className="h-10 w-10 rounded-lg object-cover shadow-md ring-1 ring-gray-200 dark:ring-neutral-700"
          />
        )}
        <div className="flex min-w-0 flex-col">
          <span
            className="truncate text-base font-bold text-gray-900 dark:text-white"
            style={{ fontFamily: 'var(--font-inter), system-ui, sans-serif', letterSpacing: '-0.01em' }}
            title={company.name}
          >
            {company.name || 'MonitrixDB'}
          </span>
          <span className="truncate text-xs text-gray-500 dark:text-neutral-400">
            Powered by MonitrixDB
          </span>
        </div>
      </div>
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 pb-6">
        {visible.map((item) => {
          const Icon = ICONS[item.key];
          const active = pathname === item.href || (item.href !== '/' && pathname?.startsWith(item.href));
          return (
            <Link
              key={item.href}
              href={item.href}
              className={clsx(
                'group flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200',
                active
                  ? 'bg-gradient-to-r from-brand to-brand-dark text-white shadow-md'
                  : 'text-gray-700 hover:bg-gray-100 hover:text-brand dark:text-neutral-300 dark:hover:bg-neutral-800 dark:hover:text-white'
              )}
            >
              <Icon className={clsx(
                'h-5 w-5 transition-transform group-hover:scale-110',
                active ? 'text-white' : 'text-gray-500 group-hover:text-brand dark:text-neutral-400'
              )} />
              <span className="font-medium">{item.label}</span>
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
