"use client";
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { User, Plus, Trash2, RefreshCw, Loader2, AlertCircle, Edit, Shield, X, Eye, EyeOff } from 'lucide-react';
import { toast } from 'react-toastify';
import { TypedConfirmDialog } from '@/components/ui/TypedConfirmDialog';

interface UserInfo {
  username: string;
  is_superuser?: boolean;
  can_create_db?: boolean;
  can_create_role?: boolean;
  can_login?: boolean;
  can_replicate?: boolean;
  connection_limit?: number;
  password_expires_at?: string;
  bypass_rls?: boolean;
  member_of?: string[];
  attributes?: Record<string, any>;
}

interface UserManagementPanelProps {
  clusterId: string;
}

export function UserManagementPanel({ clusterId }: UserManagementPanelProps) {
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  const [selectedUser, setSelectedUser] = useState<UserInfo | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  const [userToDelete, setUserToDelete] = useState<string | null>(null);
  const [formData, setFormData] = useState({
    username: '',
    password: '',
    is_superuser: false,
    can_create_db: false,
    can_create_role: false,
    can_login: true,
    can_replicate: false,
    connection_limit: -1,
    password_expires_at: '',
    bypass_rls: false,
  });
  const queryClient = useQueryClient();

  const { data: usersData, isLoading, error, refetch } = useQuery({
    queryKey: ['users', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/users`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch users');
      }
      return response.json() as Promise<{ users: UserInfo[]; total: number }>;
    },
  });

  const createMutation = useMutation({
    mutationFn: async (data: any) => {
      const response = await fetch(`/api/clusters/${clusterId}/users`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to create user');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['users', clusterId] });
      setShowCreateModal(false);
      resetForm();
    },
  });

  const updateMutation = useMutation({
    mutationFn: async ({ username, data }: { username: string; data: any }) => {
      const response = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(username)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to update user');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['users', clusterId] });
      setShowEditModal(false);
      setSelectedUser(null);
      resetForm();
    },
  });

  const deleteMutation = useMutation({
    mutationFn: async (username: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/users/${encodeURIComponent(username)}`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
      });
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to delete user');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['users', clusterId] });
      toast.success('User deleted');
      setUserToDelete(null);
    },
    onError: (error: Error) => {
      toast.error(error.message || 'Failed to delete user');
    },
  });

  const resetForm = () => {
    setFormData({
      username: '',
      password: '',
      is_superuser: false,
      can_create_db: false,
      can_create_role: false,
      can_login: true,
      can_replicate: false,
      connection_limit: -1,
      password_expires_at: '',
      bypass_rls: false,
    });
  };

  const handleCreate = () => {
    if (!formData.username.trim()) return;
    const payload: any = {
      username: formData.username,
      is_superuser: formData.is_superuser,
      can_create_db: formData.can_create_db,
      can_create_role: formData.can_create_role,
      can_login: formData.can_login,
      can_replicate: formData.can_replicate,
      bypass_rls: formData.bypass_rls,
    };
    if (formData.password) {
      payload.password = formData.password;
    }
    if (formData.connection_limit !== -1) {
      payload.connection_limit = formData.connection_limit;
    }
    if (formData.password_expires_at) {
      payload.password_expires_at = formData.password_expires_at;
    }
    createMutation.mutate(payload);
  };

  const handleEdit = (user: UserInfo) => {
    setSelectedUser(user);
    setFormData({
      username: user.username,
      password: '',
      is_superuser: user.is_superuser || false,
      can_create_db: user.can_create_db || false,
      can_create_role: user.can_create_role || false,
      can_login: user.can_login !== false,
      can_replicate: user.can_replicate || false,
      connection_limit: user.connection_limit || -1,
      password_expires_at: user.password_expires_at || '',
      bypass_rls: user.bypass_rls || false,
    });
    setShowEditModal(true);
  };

  const handleUpdate = () => {
    if (!selectedUser) return;
    const payload: any = {
      is_superuser: formData.is_superuser,
      can_create_db: formData.can_create_db,
      can_create_role: formData.can_create_role,
      can_login: formData.can_login,
      can_replicate: formData.can_replicate,
      bypass_rls: formData.bypass_rls,
    };
    if (formData.password) {
      payload.password = formData.password;
    }
    if (formData.connection_limit !== -1) {
      payload.connection_limit = formData.connection_limit;
    }
    if (formData.password_expires_at !== selectedUser.password_expires_at) {
      payload.password_expires_at = formData.password_expires_at || null;
    }
    updateMutation.mutate({ username: selectedUser.username, data: payload });
  };

  const handleDelete = (username: string) => {
    setUserToDelete(username);
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
      </div>
    );
  }

  if (error) {
    const errorMessage = error instanceof Error ? error.message : 'Failed to load users';
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
        <div className="flex items-center gap-2">
          <AlertCircle className="h-5 w-5 text-red-600 dark:text-red-400" />
          <div className="flex-1">
            <p className="text-sm font-medium text-red-800 dark:text-red-300">
              Failed to load users
            </p>
            <p className="mt-1 text-xs text-red-600 dark:text-red-400">
              {errorMessage}
            </p>
          </div>
          <button
            onClick={() => refetch()}
            className="rounded px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100 dark:text-red-300 dark:hover:bg-red-900/30"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  const users = usersData?.users || [];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">User Management</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Manage database users and their permissions
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => refetch()}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
          <button
            onClick={() => {
              resetForm();
              setShowCreateModal(true);
            }}
            className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-blue-700 dark:bg-blue-500 dark:hover:bg-blue-600"
          >
            <Plus className="h-4 w-4" />
            Create User
          </button>
        </div>
      </div>

      {users.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-neutral-700">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
            <thead className="bg-gray-50 dark:bg-neutral-800">
              <tr>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Username
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Permissions
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Connection Limit
                </th>
                <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Status
                </th>
                <th className="px-4 py-3 text-right text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
              {users.map((user) => (
                <tr key={user.username} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                  <td className="whitespace-nowrap px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                    <div className="flex items-center gap-2">
                      <User className="h-4 w-4 text-gray-400" />
                      {user.username}
                      {user.is_superuser && (
                        <Shield className="h-4 w-4 text-yellow-500" aria-label="Superuser" />
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    <div className="flex flex-wrap gap-1">
                      {user.can_login && (
                        <span className="rounded bg-green-100 px-2 py-0.5 text-xs text-green-800 dark:bg-green-900/30 dark:text-green-400">
                          Login
                        </span>
                      )}
                      {user.can_create_db && (
                        <span className="rounded bg-blue-100 px-2 py-0.5 text-xs text-blue-800 dark:bg-blue-900/30 dark:text-blue-400">
                          Create DB
                        </span>
                      )}
                      {user.can_create_role && (
                        <span className="rounded bg-purple-100 px-2 py-0.5 text-xs text-purple-800 dark:bg-purple-900/30 dark:text-purple-400">
                          Create Role
                        </span>
                      )}
                      {user.can_replicate && (
                        <span className="rounded bg-orange-100 px-2 py-0.5 text-xs text-orange-800 dark:bg-orange-900/30 dark:text-orange-400">
                          Replicate
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                    {user.connection_limit === -1 || user.connection_limit === null ? (
                      <span className="text-gray-400">Unlimited</span>
                    ) : (
                      user.connection_limit
                    )}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm">
                    {user.can_login !== false ? (
                      <span className="rounded-full bg-green-100 px-2 py-1 text-xs text-green-800 dark:bg-green-900/30 dark:text-green-400">
                        Active
                      </span>
                    ) : (
                      <span className="rounded-full bg-gray-100 px-2 py-1 text-xs text-gray-800 dark:bg-gray-900/30 dark:text-gray-400">
                        Disabled
                      </span>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm">
                    <div className="flex items-center justify-end gap-2">
                      <button
                        onClick={() => handleEdit(user)}
                        className="inline-flex items-center gap-1 rounded px-2 py-1 text-blue-600 transition hover:bg-blue-50 dark:text-blue-400 dark:hover:bg-blue-950/20"
                      >
                        <Edit className="h-4 w-4" />
                        Edit
                      </button>
                      <button
                        onClick={() => handleDelete(user.username)}
                        className="inline-flex items-center gap-1 rounded px-2 py-1 text-red-600 transition hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/20"
                      >
                        <Trash2 className="h-4 w-4" />
                        Delete
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="rounded-lg border border-dashed border-gray-300 p-8 text-center dark:border-neutral-700">
          <User className="mx-auto h-12 w-12 text-gray-400" />
          <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
            No users found
          </p>
        </div>
      )}

      {/* Create User Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white p-6 shadow-lg dark:border-neutral-700 dark:bg-neutral-800">
            <div className="mb-4 flex items-center justify-between">
              <h4 className="text-lg font-semibold text-gray-900 dark:text-white">Create User</h4>
              <button
                onClick={() => {
                  setShowCreateModal(false);
                  resetForm();
                }}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Username *
                </label>
                <input
                  type="text"
                  value={formData.username}
                  onChange={(e) => setFormData({ ...formData, username: e.target.value })}
                  className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
                  placeholder="Enter username"
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Password *
                </label>
                <div className="relative">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={formData.password}
                    onChange={(e) => setFormData({ ...formData, password: e.target.value })}
                    className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 pr-10 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
                    placeholder="Enter password"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.is_superuser}
                      onChange={(e) => setFormData({ ...formData, is_superuser: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Superuser</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_create_db}
                      onChange={(e) => setFormData({ ...formData, can_create_db: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Create DB</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_create_role}
                      onChange={(e) => setFormData({ ...formData, can_create_role: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Create Role</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_login}
                      onChange={(e) => setFormData({ ...formData, can_login: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Login</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_replicate}
                      onChange={(e) => setFormData({ ...formData, can_replicate: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Replicate</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.bypass_rls}
                      onChange={(e) => setFormData({ ...formData, bypass_rls: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Bypass RLS</span>
                  </label>
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Connection Limit (-1 for unlimited)
                </label>
                <input
                  type="number"
                  value={formData.connection_limit === -1 ? '' : formData.connection_limit}
                  onChange={(e) => setFormData({ ...formData, connection_limit: e.target.value ? parseInt(e.target.value) : -1 })}
                  className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
                  placeholder="-1"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => {
                    setShowCreateModal(false);
                    resetForm();
                  }}
                  className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-700 dark:text-neutral-200"
                >
                  Cancel
                </button>
                <button
                  onClick={handleCreate}
                  disabled={!formData.username || !formData.password || createMutation.isPending}
                  className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 dark:bg-blue-500 dark:hover:bg-blue-600"
                >
                  {createMutation.isPending ? 'Creating...' : 'Create User'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Edit User Modal */}
      {showEditModal && selectedUser && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-2xl rounded-lg border border-gray-200 bg-white p-6 shadow-lg dark:border-neutral-700 dark:bg-neutral-800">
            <div className="mb-4 flex items-center justify-between">
              <h4 className="text-lg font-semibold text-gray-900 dark:text-white">
                Edit User: {selectedUser.username}
              </h4>
              <button
                onClick={() => {
                  setShowEditModal(false);
                  setSelectedUser(null);
                  resetForm();
                }}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  New Password (leave empty to keep current)
                </label>
                <div className="relative">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    value={formData.password}
                    onChange={(e) => setFormData({ ...formData, password: e.target.value })}
                    className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 pr-10 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
                    placeholder="Enter new password"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.is_superuser}
                      onChange={(e) => setFormData({ ...formData, is_superuser: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Superuser</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_create_db}
                      onChange={(e) => setFormData({ ...formData, can_create_db: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Create DB</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_create_role}
                      onChange={(e) => setFormData({ ...formData, can_create_role: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Create Role</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_login}
                      onChange={(e) => setFormData({ ...formData, can_login: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Login</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.can_replicate}
                      onChange={(e) => setFormData({ ...formData, can_replicate: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Can Replicate</span>
                  </label>
                </div>
                <div>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={formData.bypass_rls}
                      onChange={(e) => setFormData({ ...formData, bypass_rls: e.target.checked })}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-neutral-300">Bypass RLS</span>
                  </label>
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Connection Limit (-1 for unlimited)
                </label>
                <input
                  type="number"
                  value={formData.connection_limit === -1 ? '' : formData.connection_limit}
                  onChange={(e) => setFormData({ ...formData, connection_limit: e.target.value ? parseInt(e.target.value) : -1 })}
                  className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700 dark:text-white"
                  placeholder="-1"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => {
                    setShowEditModal(false);
                    setSelectedUser(null);
                    resetForm();
                  }}
                  className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-700 dark:text-neutral-200"
                >
                  Cancel
                </button>
                <button
                  onClick={handleUpdate}
                  disabled={updateMutation.isPending}
                  className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 dark:bg-blue-500 dark:hover:bg-blue-600"
                >
                  {updateMutation.isPending ? 'Updating...' : 'Update User'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
      <TypedConfirmDialog
        open={userToDelete !== null}
        title="Delete user"
        description="This removes the database user. This cannot be undone."
        expected={userToDelete || ''}
        confirmLabel="Delete user"
        busy={deleteMutation.isPending}
        onClose={() => {
          if (!deleteMutation.isPending) setUserToDelete(null);
        }}
        onConfirm={async () => {
          if (!userToDelete) return;
          await deleteMutation.mutateAsync(userToDelete);
        }}
      />
    </div>
  );
}


