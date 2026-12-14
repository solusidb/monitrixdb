"use client";
import { useEffect, useState } from 'react';
import { useTheme } from 'next-themes';
import { Bell, Building2, Moon, Sun, Users } from 'lucide-react';
import { AlertsWebhooksPanel } from '@/components/clusters/AlertsWebhooksPanel';
import { DashboardUsersPanel } from '@/components/settings/DashboardUsersPanel';
import { CompanyProfilePanel } from '@/components/settings/CompanyProfilePanel';
import { useRBAC } from '@/hooks/useRBAC';

export default function SettingsPage() {
  const [tab, setTab] = useState<'company' | 'notifications' | 'theme' | 'users'>('company');
  const { theme, setTheme } = useTheme();
  const [themeReady, setThemeReady] = useState(false);
  const { isFullAdmin } = useRBAC();

  const [projectId, setProjectId] = useState('');

  useEffect(() => {
    setThemeReady(true);
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const r = await fetch('/api/projects');
        const d = await r.json().catch(() => ({}));
        if (!r.ok) return;
        const id = Array.isArray(d) ? (d[0]?.id || d[0]?.project_id) : (d.id || d.project_id);
        if (id) setProjectId(id);
      } catch {
        // notifications can still render without project
      }
    })();
  }, []);

  const tabClass = (active: boolean) =>
    `inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition ${
      active
        ? 'bg-brand text-white shadow-sm'
        : 'border border-gray-200 bg-white text-gray-700 hover:bg-gray-50 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800'
    }`;

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight text-gray-900 dark:text-white">Settings</h2>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          Company profile, dashboard users, alert delivery, and appearance.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        <button onClick={() => setTab('company')} className={tabClass(tab === 'company')}>
          <Building2 className="h-4 w-4" /> Company
        </button>
        {isFullAdmin && (
          <button onClick={() => setTab('users')} className={tabClass(tab === 'users')}>
            <Users className="h-4 w-4" /> Users & access
          </button>
        )}
        <button onClick={() => setTab('notifications')} className={tabClass(tab === 'notifications')}>
          <Bell className="h-4 w-4" /> Notifications
        </button>
        <button onClick={() => setTab('theme')} className={tabClass(tab === 'theme')}>
          {theme === 'dark' ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />} Theme
        </button>
      </div>

      {tab === 'company' && <CompanyProfilePanel />}

      {tab === 'users' && isFullAdmin && <DashboardUsersPanel />}

      {tab === 'notifications' && (
        <AlertsWebhooksPanel projectId={projectId || undefined} />
      )}

      {tab === 'theme' && (
        <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
          <h3 className="text-base font-semibold text-gray-900 dark:text-white">Appearance</h3>
          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">Choose light or dark mode for this browser.</p>
          <div className="mt-5 grid max-w-md grid-cols-2 gap-3">
            {([
              { value: 'light' as const, label: 'Light', icon: Sun },
              { value: 'dark' as const, label: 'Dark', icon: Moon },
            ]).map(({ value, label, icon: Icon }) => {
              const selected = themeReady && theme === value;
              return (
                <button
                  key={value}
                  disabled={!themeReady}
                  onClick={() => setTheme(value)}
                  className={`flex items-center justify-center gap-2 rounded-xl border px-4 py-4 text-sm font-medium transition ${
                    selected
                      ? 'border-brand bg-brand/10 text-brand'
                      : 'border-gray-200 bg-white text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-950 dark:text-neutral-200'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {label}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
