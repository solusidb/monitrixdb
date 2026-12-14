export type AccessMode = 'full' | 'view' | 'menu';

export type RoleKey = 'admin' | 'viewer' | 'operator' | 'dba' | 'custom';

export type CapabilityKey =
  | 'cluster.create'
  | 'cluster.import'
  | 'cluster.delete'
  | 'cluster.failover'
  | 'cluster.scale'
  | 'node.stop'
  | 'node.delete'
  | 'backup.run'
  | 'backup.restore'
  | 'db_users.manage'
  | 'ssl.manage'
  | 'settings.manage'
  | 'users.manage'
  | 'audit.purge';

export type DashboardMenuKey =
  | 'dashboard'
  | 'clusters'
  | 'nodes'
  | 'tasks'
  | 'operations'
  | 'security'
  | 'monitoring'
  | 'audit'
  | 'users'
  | 'settings';

export const DASHBOARD_MENUS: { key: DashboardMenuKey; label: string; href: string }[] = [
  { key: 'dashboard', label: 'Dashboard', href: '/' },
  { key: 'clusters', label: 'Clusters', href: '/clusters' },
  { key: 'nodes', label: 'Nodes', href: '/nodes' },
  { key: 'tasks', label: 'Tasks & Jobs', href: '/tasks' },
  { key: 'operations', label: 'Operations', href: '/operations' },
  { key: 'security', label: 'Security', href: '/security' },
  { key: 'monitoring', label: 'Monitoring', href: '/monitoring' },
  { key: 'audit', label: 'Audit Logs', href: '/audit' },
  { key: 'users', label: 'DB Users', href: '/users' },
  { key: 'settings', label: 'Settings', href: '/settings' },
];

/** Fallback catalog when /api/auth/rbac-catalog is unavailable */
export const DASHBOARD_CAPABILITIES: { key: CapabilityKey; label: string; group: string }[] = [
  { key: 'cluster.create', label: 'Create / provision clusters', group: 'Clusters' },
  { key: 'cluster.import', label: 'Import existing clusters', group: 'Clusters' },
  { key: 'cluster.delete', label: 'Delete / unregister clusters', group: 'Clusters' },
  { key: 'cluster.failover', label: 'Failover / promote', group: 'Clusters' },
  { key: 'cluster.scale', label: 'Scale / add replica', group: 'Clusters' },
  { key: 'node.stop', label: 'Stop / reboot nodes', group: 'Nodes' },
  { key: 'node.delete', label: 'Remove nodes', group: 'Nodes' },
  { key: 'backup.run', label: 'Run backups', group: 'Backup' },
  { key: 'backup.restore', label: 'Restore / PITR', group: 'Backup' },
  { key: 'db_users.manage', label: 'Manage DB engine users & grants', group: 'Security' },
  { key: 'ssl.manage', label: 'SSL certificates apply / rotate', group: 'Security' },
  { key: 'settings.manage', label: 'Change platform settings / profiles', group: 'Platform' },
  { key: 'users.manage', label: 'Manage dashboard users & access', group: 'Platform' },
  { key: 'audit.purge', label: 'Purge audit logs', group: 'Platform' },
];

export const ROLE_PRESETS: {
  key: RoleKey;
  label: string;
  description: string;
  access_mode: AccessMode;
  menus: DashboardMenuKey[];
  capabilities: CapabilityKey[];
}[] = [
  {
    key: 'admin',
    label: 'Administrator',
    description: 'Full access to all menus and actions',
    access_mode: 'full',
    menus: [],
    capabilities: DASHBOARD_CAPABILITIES.map((c) => c.key),
  },
  {
    key: 'viewer',
    label: 'Viewer',
    description: 'All menus, read-only (no mutations)',
    access_mode: 'view',
    menus: [],
    capabilities: [],
  },
  {
    key: 'operator',
    label: 'Operator',
    description: 'Day-to-day ops without destructive / admin actions',
    access_mode: 'menu',
    menus: ['dashboard', 'clusters', 'nodes', 'tasks', 'operations', 'monitoring'],
    capabilities: ['cluster.create', 'cluster.import', 'cluster.scale', 'backup.run'],
  },
  {
    key: 'dba',
    label: 'DBA',
    description: 'Clusters, backups, failover, DB users — no platform admin',
    access_mode: 'menu',
    menus: [
      'dashboard',
      'clusters',
      'nodes',
      'tasks',
      'operations',
      'security',
      'monitoring',
      'users',
      'audit',
    ],
    capabilities: [
      'cluster.create',
      'cluster.import',
      'cluster.failover',
      'cluster.scale',
      'node.stop',
      'backup.run',
      'backup.restore',
      'db_users.manage',
      'ssl.manage',
    ],
  },
  {
    key: 'custom',
    label: 'Custom',
    description: 'Pick menus and capabilities manually',
    access_mode: 'menu',
    menus: [],
    capabilities: [],
  },
];

export function menuKeyFromPath(pathname: string | null | undefined): DashboardMenuKey | null {
  if (!pathname) return null;
  if (pathname === '/' || pathname === '') return 'dashboard';
  if (pathname.startsWith('/clusters') || pathname.startsWith('/profiles')) return pathname.startsWith('/profiles') ? 'settings' : 'clusters';
  if (pathname.startsWith('/nodes')) return 'nodes';
  if (pathname.startsWith('/tasks')) return 'tasks';
  if (pathname.startsWith('/operations')) return 'operations';
  if (pathname.startsWith('/security')) return 'security';
  if (pathname.startsWith('/monitoring')) return 'monitoring';
  if (pathname.startsWith('/audit')) return 'audit';
  if (pathname.startsWith('/users')) return 'users';
  if (pathname.startsWith('/settings') || pathname.startsWith('/account')) {
    return pathname.startsWith('/account') ? null : 'settings';
  }
  return null;
}

export function decodeAccessFromToken(token: string | null | undefined): {
  accessMode: AccessMode;
  menus: DashboardMenuKey[];
  capabilities: CapabilityKey[];
  roleKey: RoleKey;
  username?: string;
  isPlatformAdmin?: boolean;
  organizationId?: string | null;
} {
  const fallback = {
    accessMode: 'full' as AccessMode,
    menus: [] as DashboardMenuKey[],
    capabilities: DASHBOARD_CAPABILITIES.map((c) => c.key),
    roleKey: 'admin' as RoleKey,
  };
  if (!token) return fallback;
  try {
    const payload = JSON.parse(atob(token.split('.')[1]));
    const mode = (payload.access_mode || 'full') as AccessMode;
    const menus = Array.isArray(payload.menus) ? payload.menus : [];
    const capabilities = Array.isArray(payload.capabilities) ? payload.capabilities : [];
    const roleKey = (payload.role_key || 'custom') as RoleKey;
    return {
      accessMode: ['full', 'view', 'menu'].includes(mode) ? mode : 'full',
      menus,
      capabilities,
      roleKey: ['admin', 'viewer', 'operator', 'dba', 'custom'].includes(roleKey)
        ? roleKey
        : 'custom',
      username: payload.username || payload.sub,
      isPlatformAdmin: !!payload.is_platform_admin,
      organizationId: payload.organization_id || null,
    };
  } catch {
    return fallback;
  }
}

export function canAccessMenu(
  accessMode: AccessMode,
  menus: DashboardMenuKey[],
  key: DashboardMenuKey
): boolean {
  if (accessMode === 'full' || accessMode === 'view') return true;
  return menus.includes(key);
}

export function canMutate(accessMode: AccessMode): boolean {
  return accessMode !== 'view';
}

export function canCapability(
  accessMode: AccessMode,
  capabilities: CapabilityKey[] | string[],
  required: CapabilityKey | CapabilityKey[]
): boolean {
  if (accessMode === 'full') return true;
  if (accessMode === 'view') return false;
  const need = Array.isArray(required) ? required : [required];
  return need.every((k) => capabilities.includes(k));
}
