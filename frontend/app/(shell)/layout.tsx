'use client';

import { ReactNode, useEffect, useState } from 'react';
import { Sidebar } from '@/components/Sidebar';
import { Topbar } from '@/components/Topbar';
import { ToastProvider } from '@/components/ui/ToastProvider';
import { AuthGuard } from '@/components/auth/AuthGuard';
import { AuthFetchPatch } from '@/components/auth/AuthFetchPatch';
import { CompanyProfileProvider } from '@/components/company/CompanyProfileProvider';

export default function ShellLayout({ children }: { children: ReactNode }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  useEffect(() => {
    const handleToggle = (event: Event) => {
      const detail = (event as CustomEvent).detail;
      setSidebarOpen(!!detail);
    };
    window.addEventListener('sidebarToggle', handleToggle as EventListener);
    return () => window.removeEventListener('sidebarToggle', handleToggle as EventListener);
  }, []);

  useEffect(() => {
    // Keep drawer closed when crossing into mobile widths
    const mq = window.matchMedia('(max-width: 960px)');
    const apply = () => {
      if (mq.matches) {
        setSidebarOpen(false);
        window.dispatchEvent(new CustomEvent('sidebarToggle', { detail: false }));
      }
    };
    mq.addEventListener?.('change', apply);
    return () => mq.removeEventListener?.('change', apply);
  }, []);

  return (
    <AuthGuard>
      <AuthFetchPatch />
      <CompanyProfileProvider>
        <div className="flex min-h-screen min-h-[100dvh] w-full bg-gray-50 dark:bg-neutral-950">
          {sidebarOpen && (
            <button
              type="button"
              aria-label="Close menu"
              className="fixed inset-0 z-30 bg-gray-900/45 lg:hidden"
              onClick={() => window.dispatchEvent(new CustomEvent('sidebarToggle', { detail: false }))}
            />
          )}
          <Sidebar />
          <div className="flex min-h-screen min-h-[100dvh] min-w-0 flex-1 flex-col">
            <Topbar />
            <main className="w-full flex-1 px-[clamp(1rem,2.2vw,2rem)] py-[clamp(1rem,2vw,2rem)] pb-[clamp(2rem,6vh,4rem)]">
              {/* Full-bleed content — no max-width lane */}
              <div className="mx-0 w-full max-w-none">{children}</div>
            </main>
            <ToastProvider />
          </div>
        </div>
      </CompanyProfileProvider>
    </AuthGuard>
  );
}
