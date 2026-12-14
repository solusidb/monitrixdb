"use client";

import { useAuth } from '@/hooks/useAuth';
import {
  AccessMode,
  CapabilityKey,
  DashboardMenuKey,
  RoleKey,
  canAccessMenu,
  canCapability,
  canMutate,
  decodeAccessFromToken,
  menuKeyFromPath,
} from '@/lib/dashboardAccess';

export type Role = 'admin' | 'operator' | 'viewer';

export function useRBAC() {
  const { token } = useAuth();
  const t = typeof token === 'function' ? token() : null;
  const access = decodeAccessFromToken(t);

  const roles: Role[] =
    access.accessMode === 'full'
      ? ['admin']
      : access.accessMode === 'view'
        ? ['viewer']
        : ['operator'];

  const can = (required: Role | Role[]) => {
    const req = Array.isArray(required) ? required : [required];
    if (req.includes('admin')) return roles.includes('admin');
    if (req.includes('operator')) return roles.includes('admin') || roles.includes('operator');
    return true;
  };

  const canMenu = (key: DashboardMenuKey) =>
    canAccessMenu(access.accessMode, access.menus, key);

  const canPath = (pathname: string | null | undefined) => {
    const key = menuKeyFromPath(pathname);
    if (!key) return true; // account / unknown → allow
    return canMenu(key);
  };

  const canCap = (required: CapabilityKey | CapabilityKey[]) =>
    canCapability(access.accessMode, access.capabilities, required);

  return {
    roles,
    can,
    accessMode: access.accessMode as AccessMode,
    menus: access.menus,
    capabilities: access.capabilities,
    roleKey: access.roleKey as RoleKey,
    canMenu,
    canPath,
    canCap,
    canWrite: canMutate(access.accessMode),
    isFullAdmin: access.accessMode === 'full',
    isPlatformAdmin: !!access.isPlatformAdmin,
    organizationId: access.organizationId || null,
  };
}
