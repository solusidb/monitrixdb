"use client";

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, Plus, Trash2, UserCog, Shield } from 'lucide-react';
import { toast } from 'react-toastify';
import {
  DASHBOARD_MENUS,
  DASHBOARD_CAPABILITIES,
  ROLE_PRESETS,
  AccessMode,
  RoleKey,
  CapabilityKey,
} from '@/lib/dashboardAccess';
import { useRBAC } from '@/hooks/useRBAC';
import { authHeaders } from '@/lib/tenancy';

type AppUser = {
  id: string;
  username: string;
  email?: string | null;
  display_name?: string | null;
  auth_source: string;
  access_mode: AccessMode;
  allowed_menus: string[];
  role_key?: RoleKey | string;
  capabilities?: string[];
  is_active: boolean;
  is_builtin: boolean;
  has_password?: boolean;
  organization_id?: string | null;
  is_platform_admin?: boolean;
};

const fieldClass =
  'mt-1.5 w-full rounded-lg border border-gray-200 bg-white px-3 py-2.5 text-sm text-gray-900 shadow-sm outline-none transition focus:border-brand focus:ring-2 focus:ring-brand/20 dark:border-neutral-700 dark:bg-neutral-950 dark:text-white';

const emptyForm = {
  username: '',
  email: '',
  display_name: '',
  password: '',
  auth_source: 'password',
  role_key: 'viewer' as RoleKey,
  access_mode: 'view' as AccessMode,
  allowed_menus: [] as string[],
  capabilities: [] as string[],
  is_active: true,
  organization_id: '',
  is_platform_admin: false,
};

export function DashboardUsersPanel() {
  const { isFullAdmin, isPlatformAdmin, organizationId: tokenOrgId } = useRBAC();
  const queryClient = useQueryClient();
  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<AppUser | null>(null);
  const [form, setForm] = useState(emptyForm);

  const activeOrgId = typeof window !== 'undefined' ? localStorage.getItem('activeOrganizationId') : null;
  // When scoped to a tenant (Topbar or tenant JWT), hide global platform/org controls
  const tenantScopedOrgId = activeOrgId || (!isPlatformAdmin ? tokenOrgId : null) || null;

  const { data, isLoading, error } = useQuery({
    queryKey: ['dashboard-users', activeOrgId, tokenOrgId],
    queryFn: async () => {
      const res = await fetch('/api/auth/users', { headers: authHeaders() });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Failed to load users');
      return body as { users: AppUser[] };
    },
    enabled: isFullAdmin,
  });

  const tenancyQuery = useQuery({
    queryKey: ['tenancy'],
    queryFn: async () => {
      const res = await fetch('/api/organizations/tenancy', { headers: authHeaders() });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Failed to load tenancy');
      return body as { multi_tenant_enabled: boolean };
    },
    enabled: isFullAdmin,
  });

  const orgsQuery = useQuery({
    queryKey: ['organizations'],
    queryFn: async () => {
      const res = await fetch('/api/organizations', { headers: authHeaders() });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'Failed to load organizations');
      return body as { organizations: { id: string; name: string }[] };
    },
    enabled: isFullAdmin && !!tenancyQuery.data?.multi_tenant_enabled && isPlatformAdmin && !tenantScopedOrgId,
  });

  const mtEnabled = !!tenancyQuery.data?.multi_tenant_enabled;
  const orgs = orgsQuery.data?.organizations || [];
  const showGlobalTenancyFields = mtEnabled && isPlatformAdmin && !tenantScopedOrgId;
  const scopedOrgName =
    orgs.find((o) => o.id === tenantScopedOrgId)?.name ||
    (tenantScopedOrgId ? 'this organization' : null);

  const saveMutation = useMutation({
    mutationFn: async () => {
      const headers: HeadersInit = {
        'Content-Type': 'application/json',
        ...authHeaders(),
      };
      const boundOrg = tenantScopedOrgId || form.organization_id || null;
      const payload: Record<string, unknown> = {
        email: form.email.trim() || null,
        display_name: form.display_name.trim() || form.username.trim(),
        auth_source: form.auth_source,
        role_key: form.role_key,
        access_mode: form.access_mode,
        allowed_menus: form.access_mode === 'menu' ? form.allowed_menus : [],
        capabilities:
          form.access_mode === 'full'
            ? DASHBOARD_CAPABILITIES.map((c) => c.key)
            : form.access_mode === 'view'
              ? []
              : form.capabilities,
        is_active: form.is_active,
        is_platform_admin: showGlobalTenancyFields ? form.is_platform_admin : false,
        organization_id: showGlobalTenancyFields && form.is_platform_admin ? null : boundOrg,
      };
      if (form.password.trim()) payload.password = form.password.trim();

      if (editing) {
        const res = await fetch(`/api/auth/users/${editing.id}`, {
          method: 'PATCH',
          headers,
          body: JSON.stringify(payload),
        });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Update failed');
        return body;
      }

      const res = await fetch('/api/auth/users', {
        method: 'POST',
        headers,
        body: JSON.stringify({
          username: form.username.trim(),
          ...payload,
          password: form.password.trim() || undefined,
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Create failed');
      return body;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['dashboard-users'] });
      toast.success(editing ? 'User updated' : 'User created');
      setShowForm(false);
      setEditing(null);
      setForm(emptyForm);
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await fetch(`/api/auth/users/${id}`, {
        method: 'DELETE',
        headers: authHeaders(),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Delete failed');
      return body;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['dashboard-users'] });
      toast.success('User deleted');
    },
    onError: (err: Error) => toast.error(err.message),
  });

  const users = data?.users || [];

  const modeLabel = useMemo(
    () => ({
      full: 'Full access',
      view: 'View only',
      menu: 'Selected menus',
    }),
    []
  );

  const roleLabel = useMemo(() => {
    const map: Record<string, string> = {};
    ROLE_PRESETS.forEach((r) => {
      map[r.key] = r.label;
    });
    return map;
  }, []);

  const applyRole = (key: RoleKey) => {
    const preset = ROLE_PRESETS.find((r) => r.key === key) || ROLE_PRESETS.find((r) => r.key === 'custom')!;
    setForm((prev) => ({
      ...prev,
      role_key: key,
      access_mode: preset.access_mode,
      allowed_menus: [...preset.menus],
      capabilities: [...preset.capabilities],
    }));
  };

  const capabilityGroups = useMemo(() => {
    const groups: Record<string, typeof DASHBOARD_CAPABILITIES> = {};
    DASHBOARD_CAPABILITIES.forEach((c) => {
      (groups[c.group] ||= []).push(c);
    });
    return groups;
  }, []);

  if (!isFullAdmin) {
    return (
      <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-900 dark:border-amber-900/40 dark:bg-amber-950/30 dark:text-amber-200">
        Only full-access accounts can manage dashboard users.
      </div>
    );
  }

  const openCreate = () => {
    setEditing(null);
    setForm({
      ...emptyForm,
      organization_id: tenantScopedOrgId || '',
      is_platform_admin: false,
    });
    setShowForm(true);
  };

  const openEdit = (u: AppUser) => {
    setEditing(u);
    setForm({
      username: u.username,
      email: u.email || '',
      display_name: u.display_name || '',
      password: '',
      auth_source: u.auth_source || 'password',
      role_key: (u.role_key as RoleKey) || (u.access_mode === 'full' ? 'admin' : u.access_mode === 'view' ? 'viewer' : 'custom'),
      access_mode: u.access_mode || 'view',
      allowed_menus: u.allowed_menus || [],
      capabilities: u.capabilities || [],
      is_active: u.is_active,
      organization_id: u.organization_id || '',
      is_platform_admin: !!u.is_platform_admin || !!u.is_builtin,
    });
    setShowForm(true);
  };

  const orgName = (id?: string | null) =>
    orgs.find((o) => o.id === id)?.name || (id ? id.slice(0, 8) : '—');

  const toggleMenu = (key: string) => {
    setForm((prev) => ({
      ...prev,
      role_key: 'custom',
      allowed_menus: prev.allowed_menus.includes(key)
        ? prev.allowed_menus.filter((k) => k !== key)
        : [...prev.allowed_menus, key],
    }));
  };

  const toggleCap = (key: string) => {
    setForm((prev) => ({
      ...prev,
      role_key: 'custom',
      capabilities: prev.capabilities.includes(key)
        ? prev.capabilities.filter((k) => k !== key)
        : [...prev.capabilities, key],
    }));
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-gray-900 dark:text-white">Users & access</h3>
          <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
            Assign a role template (Admin, Viewer, Operator, DBA) or custom menus + function capabilities.
          </p>
        </div>
        <button
          type="button"
          onClick={openCreate}
          className="inline-flex items-center gap-2 rounded-lg bg-brand px-3.5 py-2 text-sm font-semibold text-white shadow-sm hover:bg-brand-dark"
        >
          <Plus className="h-4 w-4" /> Add user
        </button>
      </div>

      {showForm && (
        <div className="rounded-xl border border-gray-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center gap-2">
            <UserCog className="h-4 w-4 text-brand" />
            <h4 className="text-sm font-semibold text-gray-900 dark:text-white">
              {editing ? `Edit ${editing.username}` : 'New dashboard user'}
            </h4>
          </div>
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Username</label>
              <input
                className={fieldClass}
                value={form.username}
                disabled={!!editing}
                onChange={(e) => setForm({ ...form, username: e.target.value })}
                placeholder="operator1"
              />
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Display name</label>
              <input
                className={fieldClass}
                value={form.display_name}
                onChange={(e) => setForm({ ...form, display_name: e.target.value })}
              />
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Email (Google SSO)</label>
              <input
                className={fieldClass}
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                placeholder="user@company.com"
              />
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">
                Password {editing ? '(leave blank to keep)' : ''}
              </label>
              <input
                type="password"
                className={fieldClass}
                value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
                placeholder="min 8 characters"
              />
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Sign-in method</label>
              <select
                className={fieldClass}
                value={form.auth_source}
                onChange={(e) => setForm({ ...form, auth_source: e.target.value })}
              >
                <option value="password">Password only</option>
                <option value="google">Google only</option>
                <option value="both">Password + Google</option>
              </select>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Role</label>
              <select
                className={fieldClass}
                value={form.role_key}
                disabled={!!editing?.is_builtin}
                onChange={(e) => applyRole(e.target.value as RoleKey)}
              >
                {ROLE_PRESETS.map((r) => (
                  <option key={r.key} value={r.key}>
                    {r.label}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                {ROLE_PRESETS.find((r) => r.key === form.role_key)?.description}
              </p>
            </div>
          </div>

          {form.role_key === 'custom' && (
            <div className="mt-4">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Access mode</label>
              <select
                className={fieldClass}
                value={form.access_mode}
                disabled={!!editing?.is_builtin}
                onChange={(e) =>
                  setForm({
                    ...form,
                    access_mode: e.target.value as AccessMode,
                    allowed_menus: e.target.value === 'menu' ? form.allowed_menus : [],
                    capabilities:
                      e.target.value === 'full'
                        ? DASHBOARD_CAPABILITIES.map((c) => c.key)
                        : e.target.value === 'view'
                          ? []
                          : form.capabilities,
                  })
                }
              >
                <option value="full">Full access</option>
                <option value="view">View only</option>
                <option value="menu">Selected menus + capabilities</option>
              </select>
            </div>
          )}

          {form.access_mode === 'menu' && (
            <div className="mt-4 space-y-4">
              <div>
                <p className="text-sm font-medium text-gray-700 dark:text-neutral-300">Allowed menus</p>
                <div className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-3 lg:grid-cols-5">
                  {DASHBOARD_MENUS.map((m) => (
                    <label
                      key={m.key}
                      className="flex items-center gap-2 rounded-lg border border-gray-200 px-3 py-2 text-sm dark:border-neutral-700"
                    >
                      <input
                        type="checkbox"
                        checked={form.allowed_menus.includes(m.key)}
                        onChange={() => toggleMenu(m.key)}
                        disabled={form.role_key === 'admin' || form.role_key === 'viewer'}
                        className="h-4 w-4 rounded border-gray-300 text-brand"
                      />
                      {m.label}
                    </label>
                  ))}
                </div>
              </div>
              <div>
                <p className="text-sm font-medium text-gray-700 dark:text-neutral-300">Capabilities (functions)</p>
                <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
                  Gate destructive / privileged actions within the allowed menus.
                </p>
                <div className="mt-2 space-y-3">
                  {Object.entries(capabilityGroups).map(([group, caps]) => (
                    <div key={group}>
                      <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        {group}
                      </p>
                      <div className="mt-1.5 grid grid-cols-1 gap-2 md:grid-cols-2">
                        {caps.map((c) => (
                          <label
                            key={c.key}
                            className="flex items-start gap-2 rounded-lg border border-gray-200 px-3 py-2 text-sm dark:border-neutral-700"
                          >
                            <input
                              type="checkbox"
                              checked={form.capabilities.includes(c.key)}
                              onChange={() => toggleCap(c.key)}
                              className="mt-0.5 h-4 w-4 rounded border-gray-300 text-brand"
                            />
                            <span>
                              <span className="font-medium text-gray-900 dark:text-white">{c.label}</span>
                              <span className="mt-0.5 block font-mono text-[11px] text-gray-400">{c.key}</span>
                            </span>
                          </label>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {tenantScopedOrgId && (
            <p className="mt-4 rounded-lg border border-blue-100 bg-blue-50 px-3 py-2 text-xs text-blue-800 dark:border-blue-900/40 dark:bg-blue-950/30 dark:text-blue-200">
              User will belong to {scopedOrgName}. Platform admin / org picker is only for global platform admins.
            </p>
          )}

          {showGlobalTenancyFields && (
            <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="flex items-center gap-2 md:col-span-2">
                <input
                  id="user-platform-admin"
                  type="checkbox"
                  checked={form.is_platform_admin}
                  disabled={!!editing?.is_builtin}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      is_platform_admin: e.target.checked,
                      organization_id: e.target.checked ? '' : form.organization_id,
                    })
                  }
                  className="h-4 w-4 rounded border-gray-300 text-brand"
                />
                <label htmlFor="user-platform-admin" className="text-sm text-gray-700 dark:text-neutral-300">
                  Platform admin (all organizations)
                </label>
              </div>
              {!form.is_platform_admin && (
                <div className="md:col-span-2">
                  <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Organization</label>
                  <select
                    className={fieldClass}
                    value={form.organization_id}
                    onChange={(e) => setForm({ ...form, organization_id: e.target.value })}
                  >
                    <option value="">Select organization</option>
                    {orgs.map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
          )}

          <div className="mt-4 flex items-center gap-2">
            <input
              id="user-active"
              type="checkbox"
              checked={form.is_active}
              disabled={!!editing?.is_builtin}
              onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
              className="h-4 w-4 rounded border-gray-300 text-brand"
            />
            <label htmlFor="user-active" className="text-sm text-gray-700 dark:text-neutral-300">
              Active
            </label>
          </div>

          <div className="mt-5 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => {
                setShowForm(false);
                setEditing(null);
              }}
              className="rounded-lg border border-gray-200 px-3.5 py-2 text-sm font-medium text-gray-700 dark:border-neutral-700 dark:text-neutral-200"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saveMutation.isPending || (!editing && !form.username.trim())}
              onClick={() => saveMutation.mutate()}
              className="inline-flex items-center gap-2 rounded-lg bg-brand px-3.5 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              {saveMutation.isPending && <Loader2 className="h-4 w-4 animate-spin" />}
              {editing ? 'Save changes' : 'Create user'}
            </button>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        {isLoading ? (
          <div className="flex justify-center py-12">
            <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
          </div>
        ) : error ? (
          <p className="p-6 text-sm text-red-600">{(error as Error).message}</p>
        ) : users.length === 0 ? (
          <p className="p-6 text-sm text-gray-500">No users yet.</p>
        ) : (
          <ul className="divide-y divide-gray-100 dark:divide-neutral-800">
            {users.map((u) => (
              <li key={u.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-gray-900 dark:text-white">{u.display_name || u.username}</span>
                    {u.is_builtin && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-blue-100 px-2 py-0.5 text-[11px] font-semibold text-blue-800 dark:bg-blue-900/40 dark:text-blue-200">
                        <Shield className="h-3 w-3" /> built-in
                      </span>
                    )}
                    {mtEnabled && u.is_platform_admin && (
                      <span className="rounded-full bg-violet-100 px-2 py-0.5 text-[11px] font-semibold text-violet-800 dark:bg-violet-900/40 dark:text-violet-200">
                        platform
                      </span>
                    )}
                    {!u.is_active && (
                      <span className="rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600 dark:bg-neutral-800 dark:text-neutral-300">
                        disabled
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
                    @{u.username}
                    {u.email ? ` · ${u.email}` : ''}
                    {' · '}
                    {roleLabel[u.role_key || ''] || modeLabel[u.access_mode] || u.access_mode}
                    {u.access_mode === 'menu' && u.allowed_menus?.length
                      ? ` · menus: ${u.allowed_menus.join(', ')}`
                      : ''}
                    {u.capabilities?.length ? ` · ${u.capabilities.length} caps` : ''}
                    {' · '}
                    {u.auth_source}
                    {mtEnabled
                      ? ` · ${u.is_platform_admin ? 'all organizations' : orgName(u.organization_id)}`
                      : ''}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => openEdit(u)}
                    className="rounded-lg border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-800"
                  >
                    Edit
                  </button>
                  {!u.is_builtin && (
                    <button
                      type="button"
                      onClick={() => {
                        if (confirm(`Delete user ${u.username}?`)) deleteMutation.mutate(u.id);
                      }}
                      className="rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-medium text-red-600 hover:bg-red-50 dark:border-red-900/50 dark:hover:bg-red-950/30"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
