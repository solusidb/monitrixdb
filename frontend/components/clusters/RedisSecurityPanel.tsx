"use client";

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Shield, Key, Lock, Unlock, RefreshCw, Eye, EyeOff, AlertTriangle,
  CheckCircle2, Network, Settings, UserCheck, Ban, Save, Copy
} from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'react-toastify';
import { api } from '@/lib/api';

interface RedisSecurityPanelProps {
  clusterId: string;
  clusterName?: string;
}

interface RedisSecurityConfig {
  password_enabled: boolean;
  protected_mode: boolean;
  bind_address: string;
  acl_enabled: boolean;
  dangerous_commands_disabled: boolean;
}

interface ACLUser {
  username: string;
  enabled: boolean;
  keys: string;
  commands: string;
  channels: string;
  passwords: string[];
}

export function RedisSecurityPanel({ clusterId, clusterName }: RedisSecurityPanelProps) {
  const queryClient = useQueryClient();
  const [showChangePasswordModal, setShowChangePasswordModal] = useState(false);
  const [showACLModal, setShowACLModal] = useState(false);
  const [showCommandRenameModal, setShowCommandRenameModal] = useState(false);
  const [passwordForm, setPasswordForm] = useState({
    currentPassword: '',
    newPassword: '',
    confirmPassword: '',
  });
  const [showPassword, setShowPassword] = useState(false);

  // Fetch Redis security configuration
  const { data: securityConfig, isLoading: configLoading } = useQuery({
    queryKey: ['redis-security-config', clusterId],
    queryFn: async () => {
      try {
        const res = await api.get(`/clusters/${clusterId}/security/config`);
        return res.data as RedisSecurityConfig;
      } catch (err: any) {
        // If endpoint doesn't exist, return default config
        if (err.response?.status === 404) {
          return {
            password_enabled: false,
            protected_mode: true,
            bind_address: '0.0.0.0',
            acl_enabled: false,
            dangerous_commands_disabled: false,
          } as RedisSecurityConfig;
        }
        throw err;
      }
    },
  });

  // Fetch ACL users
  const { data: aclUsers, isLoading: aclLoading } = useQuery({
    queryKey: ['redis-acl-users', clusterId],
    queryFn: async () => {
      try {
        const res = await api.get(`/clusters/${clusterId}/security/acl`);
        return res.data.users as ACLUser[];
      } catch (err: any) {
        if (err.response?.status === 404) {
          return [] as ACLUser[];
        }
        throw err;
      }
    },
    enabled: securityConfig?.acl_enabled === true,
  });

  // Update security configuration
  const updateConfigMutation = useMutation({
    mutationFn: async (config: Partial<RedisSecurityConfig>) => {
      const res = await api.put(`/clusters/${clusterId}/security/config`, config);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-security-config', clusterId] });
      toast.success('Security configuration updated');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to update security configuration');
    },
  });

  // Change password mutation
  const changePasswordMutation = useMutation({
    mutationFn: async (data: { currentPassword: string; newPassword: string }) => {
      const res = await api.post(`/clusters/${clusterId}/security/password`, data);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['redis-security-config', clusterId] });
      setShowChangePasswordModal(false);
      setPasswordForm({ currentPassword: '', newPassword: '', confirmPassword: '' });
      toast.success('Password changed successfully');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to change password');
    },
  });

  const handleChangePassword = () => {
    if (!passwordForm.newPassword || passwordForm.newPassword.length < 8) {
      toast.error('Password must be at least 8 characters long');
      return;
    }
    if (passwordForm.newPassword !== passwordForm.confirmPassword) {
      toast.error('Passwords do not match');
      return;
    }
    changePasswordMutation.mutate({
      currentPassword: passwordForm.currentPassword,
      newPassword: passwordForm.newPassword,
    });
  };

  const handleToggleProtectedMode = () => {
    updateConfigMutation.mutate({
      protected_mode: !securityConfig?.protected_mode,
    });
  };

  const handleToggleACL = () => {
    updateConfigMutation.mutate({
      acl_enabled: !securityConfig?.acl_enabled,
    });
  };

  const handleToggleDangerousCommands = () => {
    updateConfigMutation.mutate({
      dangerous_commands_disabled: !securityConfig?.dangerous_commands_disabled,
    });
  };

  return (
    <div className="space-y-6">
      {/* Password Management */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className={clsx(
              "rounded-lg p-2",
              securityConfig?.password_enabled
                ? "bg-emerald-100 dark:bg-emerald-900/30"
                : "bg-gray-100 dark:bg-neutral-800"
            )}>
              {securityConfig?.password_enabled ? (
                <Lock className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
              ) : (
                <Unlock className="h-5 w-5 text-gray-500 dark:text-neutral-400" />
              )}
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                Password Authentication
              </h3>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                {securityConfig?.password_enabled
                  ? 'Password authentication is enabled'
                  : 'Password authentication is disabled'}
              </p>
            </div>
          </div>
          <button
            onClick={() => setShowChangePasswordModal(true)}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <Key className="h-4 w-4" />
            Change Password
          </button>
        </div>

        {securityConfig?.password_enabled && (
          <div className="mt-4 rounded-lg bg-blue-50 p-4 dark:bg-blue-950/20">
            <div className="flex items-start gap-2">
              <CheckCircle2 className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5" />
              <div>
                <p className="text-sm font-medium text-blue-900 dark:text-blue-200">
                  Password Protection Active
                </p>
                <p className="mt-1 text-xs text-blue-700 dark:text-blue-300">
                  All connections require authentication using the AUTH command or password in connection string.
                </p>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Network Security */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="rounded-lg p-2 bg-blue-100 dark:bg-blue-900/30">
              <Network className="h-5 w-5 text-blue-600 dark:text-blue-400" />
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                Network Security
              </h3>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                Configure network access and protection settings
              </p>
            </div>
          </div>
        </div>

        <div className="space-y-4">
          {/* Protected Mode */}
          <div className="flex items-center justify-between rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
            <div className="flex-1">
              <div className="flex items-center gap-2">
                <Shield className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
                <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                  Protected Mode
                </h4>
              </div>
              <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                {securityConfig?.protected_mode
                  ? 'Redis will only accept connections from localhost when no password is set'
                  : 'Redis will accept connections from any network interface'}
              </p>
            </div>
            <button
              onClick={handleToggleProtectedMode}
              disabled={updateConfigMutation.isPending}
              className={clsx(
                "relative inline-flex h-6 w-11 items-center rounded-full transition-colors",
                securityConfig?.protected_mode ? "bg-emerald-500" : "bg-gray-300 dark:bg-neutral-600"
              )}
            >
              <span
                className={clsx(
                  "inline-block h-4 w-4 transform rounded-full bg-white transition-transform",
                  securityConfig?.protected_mode ? "translate-x-6" : "translate-x-1"
                )}
              />
            </button>
          </div>

          {/* Bind Address */}
          <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
            <div className="flex items-center gap-2 mb-2">
              <Settings className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
              <h4 className="text-sm font-medium text-gray-900 dark:text-white">
                Bind Address
              </h4>
            </div>
            <p className="text-xs text-gray-500 dark:text-neutral-400 mb-2">
              Network interface to bind Redis server. Use 0.0.0.0 for all interfaces or specific IP for restricted access.
            </p>
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={securityConfig?.bind_address || '0.0.0.0'}
                onChange={(e) => {
                  updateConfigMutation.mutate({ bind_address: e.target.value });
                }}
                className="flex-1 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                placeholder="0.0.0.0"
              />
              <button
                onClick={() => {
                  updateConfigMutation.mutate({ bind_address: '127.0.0.1' });
                }}
                className="rounded-md border border-gray-300 bg-white px-3 py-2 text-xs text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
              >
                Localhost
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* ACL Management (Redis 6+) */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="rounded-lg p-2 bg-purple-100 dark:bg-purple-900/30">
              <UserCheck className="h-5 w-5 text-purple-600 dark:text-purple-400" />
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                Access Control List (ACL)
              </h3>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                Fine-grained access control for Redis users (Redis 6.0+)
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handleToggleACL}
              disabled={updateConfigMutation.isPending}
              className={clsx(
                "relative inline-flex h-6 w-11 items-center rounded-full transition-colors",
                securityConfig?.acl_enabled ? "bg-emerald-500" : "bg-gray-300 dark:bg-neutral-600"
              )}
            >
              <span
                className={clsx(
                  "inline-block h-4 w-4 transform rounded-full bg-white transition-transform",
                  securityConfig?.acl_enabled ? "translate-x-6" : "translate-x-1"
                )}
              />
            </button>
            {securityConfig?.acl_enabled && (
              <button
                onClick={() => setShowACLModal(true)}
                className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700"
              >
                <UserCheck className="h-4 w-4" />
                Manage ACL Users
              </button>
            )}
          </div>
        </div>

        {securityConfig?.acl_enabled && (
          <div className="mt-4">
            {aclUsers && aclUsers.length > 0 ? (
              <div className="space-y-2">
                {aclUsers.map((user) => (
                  <div
                    key={user.username}
                    className="flex items-center justify-between rounded-lg border border-gray-200 p-3 dark:border-neutral-700"
                  >
                    <div className="flex-1">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium text-gray-900 dark:text-white">
                          {user.username}
                        </span>
                        {user.enabled ? (
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400">
                            Enabled
                          </span>
                        ) : (
                          <span className="rounded-full bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-700 dark:bg-neutral-800 dark:text-neutral-400">
                            Disabled
                          </span>
                        )}
                      </div>
                      <div className="mt-1 flex flex-wrap gap-2 text-xs text-gray-500 dark:text-neutral-400">
                        <span>Keys: {user.keys || '*'}</span>
                        <span>Commands: {user.commands || 'all'}</span>
                        <span>Channels: {user.channels || '*'}</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="rounded-lg border-2 border-dashed border-gray-200 p-6 text-center dark:border-neutral-700">
                <UserCheck className="mx-auto h-8 w-8 text-gray-300 dark:text-neutral-600" />
                <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">
                  No ACL users configured
                </p>
                <p className="text-xs text-gray-400">
                  Create ACL users to manage fine-grained access control
                </p>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Command Renaming */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="rounded-lg p-2 bg-red-100 dark:bg-red-900/30">
              <Ban className="h-5 w-5 text-red-600 dark:text-red-400" />
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                Dangerous Commands
              </h3>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                Disable or rename dangerous commands (FLUSHALL, FLUSHDB, CONFIG, etc.)
              </p>
            </div>
          </div>
          <button
            onClick={handleToggleDangerousCommands}
            disabled={updateConfigMutation.isPending}
            className={clsx(
              "relative inline-flex h-6 w-11 items-center rounded-full transition-colors",
              securityConfig?.dangerous_commands_disabled ? "bg-emerald-500" : "bg-gray-300 dark:bg-neutral-600"
            )}
          >
            <span
              className={clsx(
                "inline-block h-4 w-4 transform rounded-full bg-white transition-transform",
                securityConfig?.dangerous_commands_disabled ? "translate-x-6" : "translate-x-1"
              )}
            />
          </button>
        </div>

        {securityConfig?.dangerous_commands_disabled && (
          <div className="mt-4 rounded-lg bg-amber-50 p-4 dark:bg-amber-950/20">
            <div className="flex items-start gap-2">
              <AlertTriangle className="h-5 w-5 text-amber-600 dark:text-amber-400 mt-0.5" />
              <div>
                <p className="text-sm font-medium text-amber-900 dark:text-amber-200">
                  Dangerous Commands Disabled
                </p>
                <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                  Commands like FLUSHALL, FLUSHDB, CONFIG, SHUTDOWN, and DEBUG are disabled or renamed to prevent accidental data loss.
                </p>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Change Password Modal */}
      {showChangePasswordModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="w-full max-w-md rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                Change Redis Password
              </h3>
              <button
                onClick={() => setShowChangePasswordModal(false)}
                className="text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
              >
                ×
              </button>
            </div>

            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Current Password
                </label>
                <div className="relative">
                  <input
                    type={showPassword ? "text" : "password"}
                    value={passwordForm.currentPassword}
                    onChange={(e) => setPasswordForm({ ...passwordForm, currentPassword: e.target.value })}
                    className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                    placeholder="Enter current password"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-2 top-2 text-gray-400 hover:text-gray-600"
                  >
                    {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  New Password
                </label>
                <input
                  type={showPassword ? "text" : "password"}
                  value={passwordForm.newPassword}
                  onChange={(e) => setPasswordForm({ ...passwordForm, newPassword: e.target.value })}
                  className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                  placeholder="Enter new password (min 8 characters)"
                />
              </div>

              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Confirm New Password
                </label>
                <input
                  type={showPassword ? "text" : "password"}
                  value={passwordForm.confirmPassword}
                  onChange={(e) => setPasswordForm({ ...passwordForm, confirmPassword: e.target.value })}
                  className="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                  placeholder="Confirm new password"
                />
              </div>
            </div>

            <div className="mt-6 flex justify-end gap-2">
              <button
                onClick={() => setShowChangePasswordModal(false)}
                className="rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
              >
                Cancel
              </button>
              <button
                onClick={handleChangePassword}
                disabled={changePasswordMutation.isPending}
                className="flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {changePasswordMutation.isPending ? (
                  <RefreshCw className="h-4 w-4 animate-spin" />
                ) : (
                  <Save className="h-4 w-4" />
                )}
                Change Password
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}


























