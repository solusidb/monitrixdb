"use client";
import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Users, Plus, Trash2, RefreshCw, Search, Edit, Shield, Key,
  AlertTriangle, CheckCircle2, Loader2, Info, X, Eye, EyeOff,
  Lock, Unlock, UserCheck, UserX, Database, Settings
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';
import { TypedConfirmDialog } from '@/components/ui/TypedConfirmDialog';

interface User {
  username: string;
  is_superuser: boolean;
  can_login: boolean;
  can_create_db: boolean;
  can_create_role: boolean;
  can_replicate: boolean;
  connection_limit: number | null;
  password_expires_at: string | null;
  password_expired: boolean;
}

interface UserSecurityManagementPanelProps {
  clusterId: string;
}

export function UserSecurityManagementPanel({ clusterId }: UserSecurityManagementPanelProps) {
  const queryClient = useQueryClient();
  const [searchTerm, setSearchTerm] = useState('');
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [selectedUser, setSelectedUser] = useState<User | null>(null);
  const [viewMode, setViewMode] = useState<'users' | 'permissions'>('users');
  const [selectedUserForPermissions, setSelectedUserForPermissions] = useState<string | null>(null);
  const [showGrantPrivilegeModal, setShowGrantPrivilegeModal] = useState(false);
  const [showGrantRoleModal, setShowGrantRoleModal] = useState(false);
  const [engineLower, setEngineLower] = useState('');
  const isMySQLEngine =
    engineLower.includes('mysql') || engineLower.includes('mariadb') || engineLower.includes('percona');
  const [privilegeForm, setPrivilegeForm] = useState({
    privilege_type: 'SELECT',
    object_type: 'TABLE',
    object_name: '',
    database: 'postgres',
    schema: 'public',
    column_name: '',
    with_grant_option: false,
  });
  const [roleForm, setRoleForm] = useState({
    role_name: '',
    with_admin_option: false,
  });
  const [userForm, setUserForm] = useState({
    username: '',
    password: '',
    is_superuser: false,
    can_create_db: false,
    can_create_role: false,
    can_login: true,
    can_replicate: false,
    connection_limit: null as number | null,
    password_expires_at: '',
    bypass_rls: false,
  });

  // Resolve engine so privilege grants default to mysql (not postgres) on MySQL-family clusters
  const { data: clusterMeta } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  useEffect(() => {
    const eng = String(clusterMeta?.engine || '').toLowerCase();
    setEngineLower(eng);
    const mysql = eng.includes('mysql') || eng.includes('mariadb') || eng.includes('percona');
    if (mysql) {
      setPrivilegeForm((prev) =>
        prev.database === 'postgres' || prev.schema === 'public'
          ? { ...prev, database: 'mysql', schema: '' }
          : prev,
      );
    }
  }, [clusterMeta]);

  // Fetch users
  const { data: usersData, isLoading: usersLoading, refetch: refetchUsers } = useQuery({
    queryKey: ['cluster-users', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/users`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch users');
      }
      const data = await res.json();
      // Backend returns array directly, not wrapped in object
      return Array.isArray(data) ? data : (data.users || []);
    },
  });

  // Create user mutation
  const createUserMutation = useMutation({
    mutationFn: async (payload: typeof userForm) => {
      const res = await fetch(`/api/clusters/${clusterId}/users`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data?.success === false) {
        throw new Error(data?.detail || data?.error || 'Failed to create user');
      }
      return data;
    },
    onSuccess: () => {
      toast.success('User created successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-users', clusterId] });
      setShowCreateModal(false);
      setUserForm({
        username: '',
        password: '',
        is_superuser: false,
        can_create_db: false,
        can_create_role: false,
        can_login: true,
        can_replicate: false,
        connection_limit: null,
        password_expires_at: '',
        bypass_rls: false,
      });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to create user');
    },
  });

  // Update user mutation
  const updateUserMutation = useMutation({
    mutationFn: async ({ username, ...payload }: { username: string } & Partial<typeof userForm>) => {
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(username)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to update user');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('User updated successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-users', clusterId] });
      setShowEditModal(false);
      setSelectedUser(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to update user');
    },
  });

  // Delete user mutation
  const deleteUserMutation = useMutation({
    mutationFn: async (username: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(username)}`, {
        method: 'DELETE',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to delete user');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('User deleted successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-users', clusterId] });
      setShowDeleteModal(false);
      setSelectedUser(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to delete user');
    },
  });

  // Fetch user details (includes role memberships)
  const { data: userDetailsData, isLoading: userDetailsLoading } = useQuery({
    queryKey: ['user-details', clusterId, selectedUserForPermissions],
    queryFn: async () => {
      if (!selectedUserForPermissions) return null;
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(selectedUserForPermissions)}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch user details');
      }
      return res.json();
    },
    enabled: viewMode === 'permissions' && !!selectedUserForPermissions,
  });

  // Fetch user privileges
  const { data: privilegesData, isLoading: privilegesLoading } = useQuery({
    queryKey: ['user-privileges', clusterId, selectedUserForPermissions],
    queryFn: async () => {
      if (!selectedUserForPermissions) return null;
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(selectedUserForPermissions)}/privileges`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch privileges');
      }
      return res.json();
    },
    enabled: viewMode === 'permissions' && !!selectedUserForPermissions,
  });

  // Grant privilege mutation
  const grantPrivilegeMutation = useMutation({
    mutationFn: async (payload: typeof privilegeForm & { username: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(payload.username)}/privileges/grant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...payload,
          column_name: payload.object_type === 'COLUMN' ? payload.column_name : undefined,
        }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to grant privilege');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Privilege granted successfully');
      queryClient.invalidateQueries({ queryKey: ['user-privileges', clusterId, selectedUserForPermissions] });
      setShowGrantPrivilegeModal(false);
      setPrivilegeForm({
        privilege_type: 'SELECT',
        object_type: 'TABLE',
        object_name: '',
        database: isMySQLEngine ? 'mysql' : 'postgres',
        schema: isMySQLEngine ? '' : 'public',
        column_name: '',
        with_grant_option: false,
      });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to grant privilege');
    },
  });

  // Revoke privilege mutation
  const revokePrivilegeMutation = useMutation({
    mutationFn: async (payload: typeof privilegeForm & { username: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(payload.username)}/privileges/revoke`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...payload,
          column_name: payload.object_type === 'COLUMN' ? payload.column_name : undefined,
        }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to revoke privilege');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Privilege revoked successfully');
      queryClient.invalidateQueries({ queryKey: ['user-privileges', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to revoke privilege');
    },
  });

  // Grant role mutation
  const grantRoleMutation = useMutation({
    mutationFn: async (payload: typeof roleForm & { username: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(payload.username)}/roles/grant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to grant role');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Role granted successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-users', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['user-details', clusterId, selectedUserForPermissions] });
      queryClient.invalidateQueries({ queryKey: ['user-privileges', clusterId, selectedUserForPermissions] });
      setShowGrantRoleModal(false);
      setRoleForm({
        role_name: '',
        with_admin_option: false,
      });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to grant role');
    },
  });

  // Revoke role mutation
  const revokeRoleMutation = useMutation({
    mutationFn: async ({ username, role_name }: { username: string; role_name: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(username)}/roles/revoke`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role_name }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to revoke role');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Role revoked successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-users', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['user-details', clusterId, selectedUserForPermissions] });
      queryClient.invalidateQueries({ queryKey: ['user-privileges', clusterId, selectedUserForPermissions] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to revoke role');
    },
  });

  // Backend returns array directly, handle both formats for compatibility
  const users: User[] = Array.isArray(usersData) ? usersData : (usersData?.users || []);
  // Filter out internal PostgreSQL users (pg_*)
  const filteredUsers = users
    .filter(user => !user.username.toLowerCase().startsWith('pg_'))
    .filter(user =>
      user.username.toLowerCase().includes(searchTerm.toLowerCase())
    );

  const handleCreate = () => {
    if (!userForm.username) {
      toast.error('Username is required');
      return;
    }
    createUserMutation.mutate(userForm);
  };

  const handleEdit = (user: User) => {
    setSelectedUser(user);
    setUserForm({
      username: user.username,
      password: '',
      is_superuser: user.is_superuser,
      can_create_db: user.can_create_db,
      can_create_role: user.can_create_role,
      can_login: user.can_login,
      can_replicate: user.can_replicate,
      connection_limit: user.connection_limit,
      password_expires_at: user.password_expires_at ? new Date(user.password_expires_at).toISOString().split('T')[0] : '',
      bypass_rls: false,
    });
    setShowEditModal(true);
  };

  const handleDelete = (user: User) => {
    setSelectedUser(user);
    setShowDeleteModal(true);
  };

  const handleUpdate = () => {
    if (!selectedUser) return;
    const updates: any = {};
    
    if (userForm.password) updates.password = userForm.password;
    if (userForm.is_superuser !== selectedUser.is_superuser) updates.is_superuser = userForm.is_superuser;
    if (userForm.can_create_db !== selectedUser.can_create_db) updates.can_create_db = userForm.can_create_db;
    if (userForm.can_create_role !== selectedUser.can_create_role) updates.can_create_role = userForm.can_create_role;
    if (userForm.can_login !== selectedUser.can_login) updates.can_login = userForm.can_login;
    if (userForm.can_replicate !== selectedUser.can_replicate) updates.can_replicate = userForm.can_replicate;
    if (userForm.connection_limit !== selectedUser.connection_limit) updates.connection_limit = userForm.connection_limit;
    if (userForm.password_expires_at) {
      updates.password_expires_at = userForm.password_expires_at ? new Date(userForm.password_expires_at).toISOString() : '';
    }
    
    if (Object.keys(updates).length === 0) {
      toast.info('No changes to save');
      return;
    }
    
    updateUserMutation.mutate({ username: selectedUser.username, ...updates });
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100 flex items-center gap-2">
            <Users className="h-5 w-5" />
            User & Security Management
          </h3>
          <div className="flex items-center gap-2">
            <button
              onClick={() => refetchUsers()}
              className="p-2 text-gray-500 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-200 rounded-lg hover:bg-gray-100 dark:hover:bg-neutral-700 transition-colors"
            >
              <RefreshCw className={clsx("h-4 w-4", usersLoading && "animate-spin")} />
            </button>
          </div>
        </div>

        {/* Tabs and Search */}
        <div className="flex items-center gap-4">
          <div className="flex rounded-lg border border-gray-200 dark:border-neutral-700 overflow-hidden">
            <button
              onClick={() => setViewMode('users')}
              className={clsx(
                "px-4 py-2 text-sm font-medium transition-colors",
                viewMode === 'users'
                  ? "bg-blue-600 text-white"
                  : "bg-white dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 hover:bg-gray-50 dark:hover:bg-neutral-700"
              )}
            >
              Users ({users.length})
            </button>
            <button
              onClick={() => setViewMode('permissions')}
              className={clsx(
                "px-4 py-2 text-sm font-medium transition-colors",
                viewMode === 'permissions'
                  ? "bg-blue-600 text-white"
                  : "bg-white dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 hover:bg-gray-50 dark:hover:bg-neutral-700"
              )}
            >
              Permissions
            </button>
          </div>

          <div className="flex-1 max-w-md">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search users..."
                className="w-full pl-10 pr-4 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
              />
            </div>
          </div>

          <button
            onClick={() => setShowCreateModal(true)}
            className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors flex items-center gap-2"
          >
            <Plus className="h-4 w-4" />
            Create User
          </button>
        </div>
      </div>

      {/* Users List */}
      {viewMode === 'users' && (
        <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700">
          <div className="p-6">
            {usersLoading ? (
              <div className="p-12 text-center">
                <Loader2 className="h-8 w-8 animate-spin mx-auto text-gray-400" />
                <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">Loading users...</p>
              </div>
            ) : filteredUsers.length === 0 ? (
              <div className="p-12 text-center">
                <Users className="h-12 w-12 mx-auto text-gray-400 mb-3" />
                <p className="text-sm text-gray-500 dark:text-neutral-400">
                  {searchTerm ? 'No users match your search' : 'No users found'}
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-gray-200 dark:border-neutral-700">
                      <th className="text-left py-3 px-4 text-gray-700 dark:text-neutral-300 font-semibold">Username</th>
                      <th className="text-left py-3 px-4 text-gray-700 dark:text-neutral-300 font-semibold">Attributes</th>
                      <th className="text-right py-3 px-4 text-gray-700 dark:text-neutral-300 font-semibold">Conn Limit</th>
                      <th className="text-left py-3 px-4 text-gray-700 dark:text-neutral-300 font-semibold">Password</th>
                      <th className="text-right py-3 px-4 text-gray-700 dark:text-neutral-300 font-semibold">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredUsers.map((user) => (
                      <tr key={user.username} className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-700/50">
                        <td className="py-3 px-4">
                          <div className="font-medium text-gray-900 dark:text-neutral-100">{user.username}</div>
                        </td>
                        <td className="py-3 px-4">
                          <div className="flex flex-wrap gap-1">
                            {user.is_superuser && (
                              <span className="px-2 py-0.5 text-xs bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded">Superuser</span>
                            )}
                            {user.can_login && (
                              <span className="px-2 py-0.5 text-xs bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400 rounded">Login</span>
                            )}
                            {user.can_create_db && (
                              <span className="px-2 py-0.5 text-xs bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded">Create DB</span>
                            )}
                            {user.can_create_role && (
                              <span className="px-2 py-0.5 text-xs bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400 rounded">Create Role</span>
                            )}
                            {user.can_replicate && (
                              <span className="px-2 py-0.5 text-xs bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-400 rounded">Replicate</span>
                            )}
                          </div>
                        </td>
                        <td className="py-3 px-4 text-right text-gray-900 dark:text-neutral-100">
                          {user.connection_limit === -1 || user.connection_limit === null ? 'Unlimited' : user.connection_limit}
                        </td>
                        <td className="py-3 px-4">
                          {user.password_expired ? (
                            <span className="px-2 py-0.5 text-xs bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded">Expired</span>
                          ) : user.password_expires_at ? (
                            <span className="px-2 py-0.5 text-xs bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400 rounded">
                              Expires {new Date(user.password_expires_at).toLocaleDateString()}
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 text-xs bg-gray-100 text-gray-700 dark:bg-gray-900/30 dark:text-gray-400 rounded">Never</span>
                          )}
                        </td>
                        <td className="py-3 px-4">
                          <div className="flex items-center justify-end gap-2">
                            <button
                              onClick={() => handleEdit(user)}
                              className="p-2 text-blue-600 hover:text-blue-700 hover:bg-blue-50 dark:text-blue-400 dark:hover:bg-blue-900/20 rounded transition-colors"
                              title="Edit user"
                            >
                              <Edit className="h-4 w-4" />
                            </button>
                            <button
                              onClick={() => handleDelete(user)}
                              className="p-2 text-red-600 hover:text-red-700 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20 rounded transition-colors"
                              title="Delete user"
                            >
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Permissions View */}
      {viewMode === 'permissions' && (
        <div className="space-y-6">
          {/* User Selector */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
            <div className="flex items-center gap-4">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Select User:</label>
              <select
                value={selectedUserForPermissions || ''}
                onChange={(e) => setSelectedUserForPermissions(e.target.value || null)}
                className="flex-1 max-w-md px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
              >
                <option value="">-- Select a user --</option>
                {users.map((user) => (
                  <option key={user.username} value={user.username}>
                    {user.username}
                  </option>
                ))}
              </select>
              {selectedUserForPermissions && (
                <div className="flex gap-2">
                  <button
                    onClick={() => setShowGrantPrivilegeModal(true)}
                    className="px-3 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors flex items-center gap-2"
                  >
                    <Plus className="h-4 w-4" />
                    Grant Privilege
                  </button>
                  <button
                    onClick={() => setShowGrantRoleModal(true)}
                    className="px-3 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors flex items-center gap-2"
                  >
                    <Plus className="h-4 w-4" />
                    Grant Role
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* User Details and Role Memberships */}
          {selectedUserForPermissions && userDetailsData && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
              <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100 mb-4 flex items-center gap-2">
                <UserCheck className="h-5 w-5" />
                User Details & Role Memberships
              </h4>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
                <div>
                  <div className="text-xs text-gray-500 dark:text-neutral-400 mb-1">Username</div>
                  <div className="text-sm font-medium text-gray-900 dark:text-neutral-100">{userDetailsData.username}</div>
                </div>
                <div>
                  <div className="text-xs text-gray-500 dark:text-neutral-400 mb-1">Attributes</div>
                  <div className="flex flex-wrap gap-1">
                    {userDetailsData.is_superuser && (
                      <span className="px-2 py-0.5 text-xs bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400 rounded">Superuser</span>
                    )}
                    {userDetailsData.can_login && (
                      <span className="px-2 py-0.5 text-xs bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400 rounded">Login</span>
                    )}
                    {userDetailsData.can_create_db && (
                      <span className="px-2 py-0.5 text-xs bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded">Create DB</span>
                    )}
                    {userDetailsData.can_create_role && (
                      <span className="px-2 py-0.5 text-xs bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400 rounded">Create Role</span>
                    )}
                  </div>
                </div>
              </div>
              
              {userDetailsData.role_memberships && userDetailsData.role_memberships.length > 0 && (
                <div>
                  <div className="text-xs text-gray-500 dark:text-neutral-400 mb-2">Role Memberships</div>
                  <div className="flex flex-wrap gap-2">
                    {userDetailsData.role_memberships.map((membership: any) => (
                      <div key={membership.role_name} className="flex items-center gap-2 px-3 py-1.5 bg-blue-50 dark:bg-blue-900/20 rounded-lg">
                        <span className="text-sm font-medium text-blue-700 dark:text-blue-400">{membership.role_name}</span>
                        {membership.is_admin && (
                          <span className="px-1.5 py-0.5 text-xs bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 rounded">Admin</span>
                        )}
                        <button
                          onClick={() => {
                            if (confirm(`Revoke role ${membership.role_name} from ${selectedUserForPermissions}?`)) {
                              revokeRoleMutation.mutate({
                                username: selectedUserForPermissions,
                                role_name: membership.role_name,
                              });
                            }
                          }}
                          disabled={revokeRoleMutation.isPending}
                          className="p-1 text-blue-600 hover:text-blue-700 dark:text-blue-400 dark:hover:text-blue-300 disabled:opacity-50"
                          title="Revoke role"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Privileges Display */}
          {selectedUserForPermissions && (
            <>
              {(privilegesLoading || userDetailsLoading) ? (
                <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-12 text-center">
                  <Loader2 className="h-8 w-8 animate-spin mx-auto text-gray-400" />
                  <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">Loading privileges...</p>
                </div>
              ) : privilegesData ? (
                <div className="space-y-6">
                  {/* Database Privileges */}
                  {privilegesData.database_privileges && privilegesData.database_privileges.length > 0 && (
                    <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
                      <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100 mb-4 flex items-center gap-2">
                        <Database className="h-5 w-5" />
                        Database Privileges
                      </h4>
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="border-b border-gray-200 dark:border-neutral-700">
                              <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Database</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">Connect</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">Create</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">Temp</th>
                            </tr>
                          </thead>
                          <tbody>
                            {privilegesData.database_privileges.map((priv: any) => (
                              <tr key={priv.database} className="border-b border-gray-100 dark:border-neutral-800">
                                <td className="py-2 px-3 text-gray-900 dark:text-neutral-100">{priv.database}</td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_connect ? (
                                    <CheckCircle2 className="h-5 w-5 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-5 w-5 text-gray-400 mx-auto" />
                                  )}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_create ? (
                                    <CheckCircle2 className="h-5 w-5 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-5 w-5 text-gray-400 mx-auto" />
                                  )}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_create_temp ? (
                                    <CheckCircle2 className="h-5 w-5 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-5 w-5 text-gray-400 mx-auto" />
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* Schema Privileges */}
                  {privilegesData.schema_privileges && privilegesData.schema_privileges.length > 0 && (
                    <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
                      <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100 mb-4">Schema Privileges</h4>
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="border-b border-gray-200 dark:border-neutral-700">
                              <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Schema</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">Usage</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">Create</th>
                            </tr>
                          </thead>
                          <tbody>
                            {privilegesData.schema_privileges.slice(0, 50).map((priv: any) => (
                              <tr key={priv.schema} className="border-b border-gray-100 dark:border-neutral-800">
                                <td className="py-2 px-3 text-gray-900 dark:text-neutral-100">{priv.schema}</td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_usage ? (
                                    <CheckCircle2 className="h-5 w-5 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-5 w-5 text-gray-400 mx-auto" />
                                  )}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_create ? (
                                    <CheckCircle2 className="h-5 w-5 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-5 w-5 text-gray-400 mx-auto" />
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* Table Privileges */}
                  {privilegesData.table_privileges && privilegesData.table_privileges.length > 0 && (
                    <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
                      <h4 className="text-md font-semibold text-gray-900 dark:text-neutral-100 mb-4">Table Privileges</h4>
                      <div className="overflow-x-auto">
                        <table className="w-full text-sm">
                          <thead>
                            <tr className="border-b border-gray-200 dark:border-neutral-700">
                              <th className="text-left py-2 px-3 text-gray-700 dark:text-neutral-300">Schema.Table</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">SELECT</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">INSERT</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">UPDATE</th>
                              <th className="text-center py-2 px-3 text-gray-700 dark:text-neutral-300">DELETE</th>
                            </tr>
                          </thead>
                          <tbody>
                            {privilegesData.table_privileges.slice(0, 100).map((priv: any, idx: number) => (
                              <tr key={`${priv.schema}.${priv.table}-${idx}`} className="border-b border-gray-100 dark:border-neutral-800">
                                <td className="py-2 px-3 text-gray-900 dark:text-neutral-100">{priv.schema}.{priv.table}</td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_select ? (
                                    <CheckCircle2 className="h-4 w-4 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-4 w-4 text-gray-400 mx-auto" />
                                  )}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_insert ? (
                                    <CheckCircle2 className="h-4 w-4 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-4 w-4 text-gray-400 mx-auto" />
                                  )}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_update ? (
                                    <CheckCircle2 className="h-4 w-4 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-4 w-4 text-gray-400 mx-auto" />
                                  )}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {priv.can_delete ? (
                                    <CheckCircle2 className="h-4 w-4 text-green-500 mx-auto" />
                                  ) : (
                                    <X className="h-4 w-4 text-gray-400 mx-auto" />
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
                  <p className="text-sm text-gray-500 dark:text-neutral-400">No privileges data available.</p>
                </div>
              )}
            </>
          )}

          {!selectedUserForPermissions && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-12 text-center">
              <Shield className="h-12 w-12 mx-auto text-gray-400 mb-3" />
              <p className="text-sm text-gray-500 dark:text-neutral-400">Select a user to view and manage their privileges</p>
            </div>
          )}
        </div>
      )}

      {/* Create User Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-2xl w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">Create User</h3>
                <button
                  onClick={() => setShowCreateModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Username *
                  </label>
                  <input
                    type="text"
                    value={userForm.username}
                    onChange={(e) => setUserForm(prev => ({ ...prev, username: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    required
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Password
                  </label>
                  <input
                    type="password"
                    value={userForm.password}
                    onChange={(e) => setUserForm(prev => ({ ...prev, password: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                  />
                </div>

                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Connection Limit
                    </label>
                    <input
                      type="number"
                      value={userForm.connection_limit || ''}
                      onChange={(e) => setUserForm(prev => ({ ...prev, connection_limit: e.target.value ? parseInt(e.target.value) : null }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                      placeholder="-1 for unlimited"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Password Expires
                    </label>
                    <input
                      type="date"
                      value={userForm.password_expires_at}
                      onChange={(e) => setUserForm(prev => ({ ...prev, password_expires_at: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="create-superuser"
                      checked={userForm.is_superuser}
                      onChange={(e) => setUserForm(prev => ({ ...prev, is_superuser: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="create-superuser" className="text-sm text-gray-700 dark:text-neutral-300">
                      Superuser
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="create-login"
                      checked={userForm.can_login}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_login: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="create-login" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Login
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="create-db"
                      checked={userForm.can_create_db}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_create_db: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="create-db" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Create Database
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="create-role"
                      checked={userForm.can_create_role}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_create_role: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="create-role" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Create Role
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="create-replicate"
                      checked={userForm.can_replicate}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_replicate: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="create-replicate" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Replicate
                    </label>
                  </div>
                </div>
              </div>

              <div className="flex gap-3 justify-end mt-6">
                <button
                  onClick={() => setShowCreateModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={handleCreate}
                  disabled={createUserMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {createUserMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Creating...
                    </>
                  ) : (
                    <>
                      <Plus className="h-4 w-4" />
                      Create User
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Edit User Modal */}
      {showEditModal && selectedUser && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-2xl w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">Edit User: {selectedUser.username}</h3>
                <button
                  onClick={() => setShowEditModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    New Password (leave empty to keep current)
                  </label>
                  <input
                    type="password"
                    value={userForm.password}
                    onChange={(e) => setUserForm(prev => ({ ...prev, password: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                  />
                </div>

                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Connection Limit
                    </label>
                    <input
                      type="number"
                      value={userForm.connection_limit || ''}
                      onChange={(e) => setUserForm(prev => ({ ...prev, connection_limit: e.target.value ? parseInt(e.target.value) : null }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                      placeholder="-1 for unlimited"
                    />
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Password Expires
                    </label>
                    <input
                      type="date"
                      value={userForm.password_expires_at}
                      onChange={(e) => setUserForm(prev => ({ ...prev, password_expires_at: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="edit-superuser"
                      checked={userForm.is_superuser}
                      onChange={(e) => setUserForm(prev => ({ ...prev, is_superuser: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="edit-superuser" className="text-sm text-gray-700 dark:text-neutral-300">
                      Superuser
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="edit-login"
                      checked={userForm.can_login}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_login: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="edit-login" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Login
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="edit-db"
                      checked={userForm.can_create_db}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_create_db: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="edit-db" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Create Database
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="edit-role"
                      checked={userForm.can_create_role}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_create_role: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="edit-role" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Create Role
                    </label>
                  </div>
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      id="edit-replicate"
                      checked={userForm.can_replicate}
                      onChange={(e) => setUserForm(prev => ({ ...prev, can_replicate: e.target.checked }))}
                      className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                    />
                    <label htmlFor="edit-replicate" className="text-sm text-gray-700 dark:text-neutral-300">
                      Can Replicate
                    </label>
                  </div>
                </div>
              </div>

              <div className="flex gap-3 justify-end mt-6">
                <button
                  onClick={() => setShowEditModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={handleUpdate}
                  disabled={updateUserMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {updateUserMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Updating...
                    </>
                  ) : (
                    <>
                      <Edit className="h-4 w-4" />
                      Update User
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Delete User Modal */}
      <TypedConfirmDialog
        open={showDeleteModal && selectedUser !== null}
        title="Delete user"
        description="This removes the database user. This cannot be undone."
        expected={selectedUser?.username || ''}
        confirmLabel="Delete user"
        busy={deleteUserMutation.isPending}
        onClose={() => {
          if (!deleteUserMutation.isPending) setShowDeleteModal(false);
        }}
        onConfirm={async () => {
          if (!selectedUser) return;
          await deleteUserMutation.mutateAsync(selectedUser.username);
        }}
      />

      {/* Grant Privilege Modal */}
      {showGrantPrivilegeModal && selectedUserForPermissions && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-2xl w-full mx-4 max-h-[90vh] overflow-y-auto">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">
                  Grant Privilege to {selectedUserForPermissions}
                </h3>
                <button
                  onClick={() => setShowGrantPrivilegeModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Privilege Type *
                  </label>
                  <select
                    value={privilegeForm.privilege_type}
                    onChange={(e) => setPrivilegeForm(prev => ({ ...prev, privilege_type: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                  >
                    <option value="SELECT">SELECT</option>
                    <option value="INSERT">INSERT</option>
                    <option value="UPDATE">UPDATE</option>
                    <option value="DELETE">DELETE</option>
                    <option value="TRUNCATE">TRUNCATE</option>
                    <option value="REFERENCES">REFERENCES</option>
                    <option value="TRIGGER">TRIGGER</option>
                    <option value="ALL">ALL</option>
                    <option value="CONNECT">CONNECT (Database)</option>
                    <option value="CREATE">CREATE (Database/Schema)</option>
                    <option value="USAGE">USAGE (Schema)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Object Type *
                  </label>
                  <select
                    value={privilegeForm.object_type}
                    onChange={(e) => setPrivilegeForm(prev => ({ ...prev, object_type: e.target.value, column_name: '' }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                  >
                    <option value="DATABASE">DATABASE</option>
                    <option value="SCHEMA">SCHEMA</option>
                    <option value="TABLE">TABLE</option>
                    <option value="COLUMN">COLUMN</option>
                    <option value="SEQUENCE">SEQUENCE</option>
                    <option value="FUNCTION">FUNCTION</option>
                  </select>
                </div>

                {privilegeForm.object_type !== 'DATABASE' && (
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Database
                    </label>
                    <input
                      type="text"
                      value={privilegeForm.database}
                      onChange={(e) => setPrivilegeForm(prev => ({ ...prev, database: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                      placeholder="postgres"
                    />
                  </div>
                )}

                {(privilegeForm.object_type === 'SCHEMA' || privilegeForm.object_type === 'TABLE' || privilegeForm.object_type === 'COLUMN' || privilegeForm.object_type === 'SEQUENCE' || privilegeForm.object_type === 'FUNCTION') && (
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Schema
                    </label>
                    <input
                      type="text"
                      value={privilegeForm.schema}
                      onChange={(e) => setPrivilegeForm(prev => ({ ...prev, schema: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                      placeholder="public"
                    />
                  </div>
                )}

                {(privilegeForm.object_type === 'TABLE' || privilegeForm.object_type === 'COLUMN' || privilegeForm.object_type === 'SEQUENCE' || privilegeForm.object_type === 'FUNCTION') && (
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      {privilegeForm.object_type === 'COLUMN' ? 'Table Name' : 'Object Name'} *
                    </label>
                    <input
                      type="text"
                      value={privilegeForm.object_name}
                      onChange={(e) => setPrivilegeForm(prev => ({ ...prev, object_name: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                      placeholder={privilegeForm.object_type === 'COLUMN' ? 'users' : 'table_name'}
                      required
                    />
                  </div>
                )}

                {privilegeForm.object_type === 'COLUMN' && (
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Column Name *
                    </label>
                    <input
                      type="text"
                      value={privilegeForm.column_name}
                      onChange={(e) => setPrivilegeForm(prev => ({ ...prev, column_name: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                      placeholder="email"
                      required
                    />
                  </div>
                )}

                {(privilegeForm.object_type === 'DATABASE' || privilegeForm.object_type === 'SCHEMA') && (
                  <div>
                    <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                      Object Name *
                    </label>
                    <input
                      type="text"
                      value={privilegeForm.object_name}
                      onChange={(e) => setPrivilegeForm(prev => ({ ...prev, object_name: e.target.value }))}
                      className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                      placeholder={privilegeForm.object_type === 'DATABASE' ? 'database_name' : 'schema_name'}
                      required
                    />
                  </div>
                )}

                <div className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    id="with-grant-option"
                    checked={privilegeForm.with_grant_option}
                    onChange={(e) => setPrivilegeForm(prev => ({ ...prev, with_grant_option: e.target.checked }))}
                    className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                  />
                  <label htmlFor="with-grant-option" className="text-sm text-gray-700 dark:text-neutral-300">
                    With Grant Option (allow user to grant this privilege to others)
                  </label>
                </div>
              </div>

              <div className="flex gap-3 justify-end mt-6">
                <button
                  onClick={() => setShowGrantPrivilegeModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    if (!privilegeForm.object_name) {
                      toast.error('Object name is required');
                      return;
                    }
                    if (privilegeForm.object_type === 'COLUMN' && !privilegeForm.column_name) {
                      toast.error('Column name is required for column-level privileges');
                      return;
                    }
                    grantPrivilegeMutation.mutate({
                      ...privilegeForm,
                      username: selectedUserForPermissions,
                    });
                  }}
                  disabled={grantPrivilegeMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {grantPrivilegeMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Granting...
                    </>
                  ) : (
                    <>
                      <Shield className="h-4 w-4" />
                      Grant Privilege
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Grant Role Modal */}
      {showGrantRoleModal && selectedUserForPermissions && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-md w-full mx-4">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">
                  Grant Role to {selectedUserForPermissions}
                </h3>
                <button
                  onClick={() => setShowGrantRoleModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Role Name *
                  </label>
                  <input
                    type="text"
                    value={roleForm.role_name}
                    onChange={(e) => setRoleForm(prev => ({ ...prev, role_name: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    placeholder="readonly_role"
                    required
                  />
                </div>

                <div className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    id="with-admin-option"
                    checked={roleForm.with_admin_option}
                    onChange={(e) => setRoleForm(prev => ({ ...prev, with_admin_option: e.target.checked }))}
                    className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                  />
                  <label htmlFor="with-admin-option" className="text-sm text-gray-700 dark:text-neutral-300">
                    With Admin Option (allow user to grant this role to others)
                  </label>
                </div>
              </div>

              <div className="flex gap-3 justify-end mt-6">
                <button
                  onClick={() => setShowGrantRoleModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    if (!roleForm.role_name) {
                      toast.error('Role name is required');
                      return;
                    }
                    grantRoleMutation.mutate({
                      ...roleForm,
                      username: selectedUserForPermissions,
                    });
                  }}
                  disabled={grantRoleMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {grantRoleMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Granting...
                    </>
                  ) : (
                    <>
                      <UserCheck className="h-4 w-4" />
                      Grant Role
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

