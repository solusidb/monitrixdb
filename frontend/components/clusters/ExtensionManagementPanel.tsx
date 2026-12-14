"use client";
import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Package, Plus, Trash2, RefreshCw, Search, Filter,
  AlertTriangle, CheckCircle2, Clock, Database, Server,
  Loader2, Info, TrendingUp, BarChart3, Download, Upload,
  Settings, X, ChevronDown, ChevronUp
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface AvailableExtension {
  name: string;
  default_version: string;
  comment: string | null;
  installed_version: string | null;
}

interface InstalledExtension {
  name: string;
  version: string;
  schema: string;
  relocatable: boolean;
  config_tables: string[] | null;
  conditions: string[] | null;
}

interface ExtensionVersion {
  name: string;
  version: string;
  superuser: boolean;
  trusted: boolean;
  relocatable: boolean;
  schema: string | null;
  requires: string[] | null;
  comment: string | null;
}

interface ExtensionManagementPanelProps {
  clusterId: string;
  defaultDatabase?: string;
}

export function ExtensionManagementPanel({ clusterId, defaultDatabase = "postgres" }: ExtensionManagementPanelProps) {
  const queryClient = useQueryClient();
  const [selectedDatabase, setSelectedDatabase] = useState<string>(defaultDatabase);
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [showInstallModal, setShowInstallModal] = useState(false);
  const [showUninstallModal, setShowUninstallModal] = useState(false);
  const [selectedExtension, setSelectedExtension] = useState<string | null>(null);
  const [installForm, setInstallForm] = useState({
    extension_name: '',
    database: defaultDatabase,
    version: '',
    schema: '',
    cascade: false,
  });
  const [viewMode, setViewMode] = useState<'available' | 'installed'>('installed');
  const [expandedExtension, setExpandedExtension] = useState<string | null>(null);

  // Fetch available extensions
  const { data: availableData, isLoading: availableLoading } = useQuery({
    queryKey: ['cluster-available-extensions', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/extensions/available`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch available extensions');
      }
      return res.json();
    },
    enabled: viewMode === 'available',
  });

  // Fetch installed extensions
  const { data: installedData, isLoading: installedLoading, refetch: refetchInstalled } = useQuery({
    queryKey: ['cluster-installed-extensions', clusterId, selectedDatabase],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/databases/${selectedDatabase}/extensions`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch installed extensions');
      }
      return res.json();
    },
    enabled: viewMode === 'installed',
  });

  // Fetch extension versions
  const { data: versionsData, isLoading: versionsLoading } = useQuery({
    queryKey: ['extension-versions', clusterId, selectedExtension],
    queryFn: async () => {
      if (!selectedExtension) return null;
      const res = await fetch(`/api/clusters/${clusterId}/extensions/${selectedExtension}/versions`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch extension versions');
      }
      return res.json();
    },
    enabled: !!selectedExtension && expandedExtension === selectedExtension,
  });

  // Install extension mutation
  const installMutation = useMutation({
    mutationFn: async (payload: typeof installForm) => {
      const res = await fetch(`/api/clusters/${clusterId}/databases/${payload.database}/extensions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to install extension');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Extension installed successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-installed-extensions', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['cluster-available-extensions', clusterId] });
      setShowInstallModal(false);
      setInstallForm({
        extension_name: '',
        database: selectedDatabase,
        version: '',
        schema: '',
        cascade: false,
      });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to install extension');
    },
  });

  // Uninstall extension mutation
  const uninstallMutation = useMutation({
    mutationFn: async ({ extension, cascade, if_exists }: { extension: string; cascade: boolean; if_exists: boolean }) => {
      const res = await fetch(`/api/clusters/${clusterId}/databases/${selectedDatabase}/extensions/${extension}?cascade=${cascade}&if_exists=${if_exists}`, {
        method: 'DELETE',
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to uninstall extension');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Extension uninstalled successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-installed-extensions', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['cluster-available-extensions', clusterId] });
      setShowUninstallModal(false);
      setSelectedExtension(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to uninstall extension');
    },
  });

  // Update extension mutation
  const updateMutation = useMutation({
    mutationFn: async ({ extension, version }: { extension: string; version?: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/databases/${selectedDatabase}/extensions/${extension}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ version }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to update extension');
      }
      return res.json();
    },
    onSuccess: () => {
      toast.success('Extension updated successfully');
      queryClient.invalidateQueries({ queryKey: ['cluster-installed-extensions', clusterId] });
      setExpandedExtension(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to update extension');
    },
  });

  const availableExtensions: AvailableExtension[] = availableData?.extensions || [];
  const installedExtensions: InstalledExtension[] = installedData?.extensions || [];
  const extensionVersions: ExtensionVersion[] = versionsData?.versions || [];

  const filteredAvailable = availableExtensions.filter(ext =>
    ext.name.toLowerCase().includes(searchTerm.toLowerCase()) ||
    (ext.comment && ext.comment.toLowerCase().includes(searchTerm.toLowerCase()))
  );

  const filteredInstalled = installedExtensions.filter(ext =>
    ext.name.toLowerCase().includes(searchTerm.toLowerCase()) ||
    ext.schema.toLowerCase().includes(searchTerm.toLowerCase())
  );

  const popularExtensions = ['postgis', 'pg_cron', 'pg_partman', 'pg_stat_statements', 'uuid-ossp', 'pg_trgm', 'btree_gin', 'btree_gist'];

  const handleInstall = (extensionName?: string) => {
    if (extensionName) {
      setInstallForm(prev => ({ ...prev, extension_name: extensionName }));
    }
    setShowInstallModal(true);
  };

  const handleUninstall = (extensionName: string) => {
    setSelectedExtension(extensionName);
    setShowUninstallModal(true);
  };

  const handleUpdate = (extensionName: string, version?: string) => {
    if (confirm(`Update extension ${extensionName}${version ? ` to version ${version}` : ' to latest version'}?`)) {
      updateMutation.mutate({ extension: extensionName, version });
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700 p-6">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100 flex items-center gap-2">
            <Package className="h-5 w-5" />
            Extension Management
          </h3>
          <div className="flex items-center gap-2">
            <button
              onClick={() => {
                if (viewMode === 'installed') {
                  refetchInstalled();
                } else {
                  queryClient.invalidateQueries({ queryKey: ['cluster-available-extensions', clusterId] });
                }
              }}
              className="p-2 text-gray-500 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-200 rounded-lg hover:bg-gray-100 dark:hover:bg-neutral-700 transition-colors"
            >
              <RefreshCw className={clsx("h-4 w-4", (installedLoading || availableLoading) && "animate-spin")} />
            </button>
          </div>
        </div>

        {/* View Mode Toggle */}
        <div className="flex items-center gap-4 mb-4">
          <div className="flex rounded-lg border border-gray-200 dark:border-neutral-700 overflow-hidden">
            <button
              onClick={() => setViewMode('installed')}
              className={clsx(
                "px-4 py-2 text-sm font-medium transition-colors",
                viewMode === 'installed'
                  ? "bg-blue-600 text-white"
                  : "bg-white dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 hover:bg-gray-50 dark:hover:bg-neutral-700"
              )}
            >
              Installed ({installedExtensions.length})
            </button>
            <button
              onClick={() => setViewMode('available')}
              className={clsx(
                "px-4 py-2 text-sm font-medium transition-colors",
                viewMode === 'available'
                  ? "bg-blue-600 text-white"
                  : "bg-white dark:bg-neutral-800 text-gray-700 dark:text-neutral-300 hover:bg-gray-50 dark:hover:bg-neutral-700"
              )}
            >
              Available ({availableExtensions.length})
            </button>
          </div>

          {/* Database Selector (for installed view) */}
          {viewMode === 'installed' && (
            <div className="flex items-center gap-2">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Database:</label>
              <input
                type="text"
                value={selectedDatabase}
                onChange={(e) => setSelectedDatabase(e.target.value)}
                className="px-3 py-1.5 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                placeholder="postgres"
              />
            </div>
          )}

          {/* Search */}
          <div className="flex-1 max-w-md">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
              <input
                type="text"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search extensions..."
                className="w-full pl-10 pr-4 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
              />
            </div>
          </div>

          {/* Install Button */}
          <button
            onClick={() => handleInstall()}
            className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors flex items-center gap-2"
          >
            <Plus className="h-4 w-4" />
            Install Extension
          </button>
        </div>
      </div>

      {/* Available Extensions View */}
      {viewMode === 'available' && (
        <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700">
          <div className="p-6">
            {availableLoading ? (
              <div className="p-12 text-center">
                <Loader2 className="h-8 w-8 animate-spin mx-auto text-gray-400" />
                <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">Loading available extensions...</p>
              </div>
            ) : filteredAvailable.length === 0 ? (
              <div className="p-12 text-center">
                <Package className="h-12 w-12 mx-auto text-gray-400 mb-3" />
                <p className="text-sm text-gray-500 dark:text-neutral-400">No extensions found</p>
              </div>
            ) : (
              <div className="space-y-3">
                {/* Popular Extensions */}
                {popularExtensions.length > 0 && (
                  <div className="mb-6">
                    <h4 className="text-sm font-semibold text-gray-700 dark:text-neutral-300 mb-3">Popular Extensions</h4>
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                      {popularExtensions
                        .map(name => availableExtensions.find(ext => ext.name.toLowerCase() === name.toLowerCase()))
                        .filter(Boolean)
                        .map((ext) => (
                          <div
                            key={ext!.name}
                            className="p-4 border border-gray-200 dark:border-neutral-700 rounded-lg hover:border-blue-300 dark:hover:border-blue-600 transition-colors"
                          >
                            <div className="flex items-start justify-between mb-2">
                              <h5 className="font-semibold text-gray-900 dark:text-neutral-100">{ext!.name}</h5>
                              {ext!.installed_version && (
                                <span className="text-xs bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400 px-2 py-1 rounded">
                                  Installed
                                </span>
                              )}
                            </div>
                            <p className="text-xs text-gray-600 dark:text-neutral-400 mb-3 line-clamp-2">
                              {ext!.comment || 'No description'}
                            </p>
                            <div className="flex items-center justify-between">
                              <span className="text-xs text-gray-500 dark:text-neutral-500">
                                v{ext!.default_version}
                              </span>
                              <button
                                onClick={() => handleInstall(ext!.name)}
                                disabled={!!ext!.installed_version}
                                className={clsx(
                                  "text-xs px-3 py-1 rounded transition-colors",
                                  ext!.installed_version
                                    ? "bg-gray-100 text-gray-400 dark:bg-neutral-700 dark:text-neutral-500 cursor-not-allowed"
                                    : "bg-blue-50 text-blue-600 hover:bg-blue-100 dark:bg-blue-900/20 dark:text-blue-400 dark:hover:bg-blue-900/30"
                                )}
                              >
                                {ext!.installed_version ? 'Installed' : 'Install'}
                              </button>
                            </div>
                          </div>
                        ))}
                    </div>
                  </div>
                )}

                {/* All Extensions */}
                <div>
                  <h4 className="text-sm font-semibold text-gray-700 dark:text-neutral-300 mb-3">All Extensions</h4>
                  <div className="space-y-2">
                    {filteredAvailable.map((ext) => (
                      <div
                        key={ext.name}
                        className="p-4 border border-gray-200 dark:border-neutral-700 rounded-lg hover:bg-gray-50 dark:hover:bg-neutral-700/50 transition-colors"
                      >
                        <div className="flex items-start justify-between">
                          <div className="flex-1">
                            <div className="flex items-center gap-2 mb-1">
                              <h5 className="font-medium text-gray-900 dark:text-neutral-100">{ext.name}</h5>
                              {ext.installed_version && (
                                <span className="text-xs bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400 px-2 py-0.5 rounded">
                                  Installed (v{ext.installed_version})
                                </span>
                              )}
                            </div>
                            <p className="text-sm text-gray-600 dark:text-neutral-400 mb-2">
                              {ext.comment || 'No description available'}
                            </p>
                            <div className="flex items-center gap-4 text-xs text-gray-500 dark:text-neutral-500">
                              <span>Default: v{ext.default_version}</span>
                            </div>
                          </div>
                          <button
                            onClick={() => {
                              setSelectedExtension(ext.name);
                              setExpandedExtension(expandedExtension === ext.name ? null : ext.name);
                            }}
                            className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300"
                          >
                            {expandedExtension === ext.name ? (
                              <ChevronUp className="h-4 w-4" />
                            ) : (
                              <ChevronDown className="h-4 w-4" />
                            )}
                          </button>
                        </div>

                        {/* Expanded View - Versions */}
                        {expandedExtension === ext.name && (
                          <div className="mt-4 pt-4 border-t border-gray-200 dark:border-neutral-700">
                            {versionsLoading ? (
                              <div className="text-center py-4">
                                <Loader2 className="h-5 w-5 animate-spin mx-auto text-gray-400" />
                              </div>
                            ) : extensionVersions.length > 0 ? (
                              <div className="space-y-2">
                                <h6 className="text-xs font-semibold text-gray-700 dark:text-neutral-300 mb-2">Available Versions:</h6>
                                {extensionVersions.map((version) => (
                                  <div
                                    key={version.version}
                                    className="flex items-center justify-between p-2 bg-gray-50 dark:bg-neutral-900 rounded text-xs"
                                  >
                                    <div>
                                      <span className="font-medium text-gray-900 dark:text-neutral-100">{version.version}</span>
                                      {version.comment && (
                                        <span className="text-gray-500 dark:text-neutral-400 ml-2">{version.comment}</span>
                                      )}
                                    </div>
                                    <button
                                      onClick={() => {
                                        setInstallForm(prev => ({
                                          ...prev,
                                          extension_name: ext.name,
                                          version: version.version,
                                        }));
                                        setShowInstallModal(true);
                                      }}
                                      className="px-2 py-1 bg-blue-50 text-blue-600 hover:bg-blue-100 dark:bg-blue-900/20 dark:text-blue-400 dark:hover:bg-blue-900/30 rounded text-xs"
                                    >
                                      Install
                                    </button>
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <p className="text-xs text-gray-500 dark:text-neutral-400">No version information available</p>
                            )}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Installed Extensions View */}
      {viewMode === 'installed' && (
        <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-gray-200 dark:border-neutral-700">
          <div className="p-6">
            {installedLoading ? (
              <div className="p-12 text-center">
                <Loader2 className="h-8 w-8 animate-spin mx-auto text-gray-400" />
                <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">Loading installed extensions...</p>
              </div>
            ) : filteredInstalled.length === 0 ? (
              <div className="p-12 text-center">
                <Package className="h-12 w-12 mx-auto text-gray-400 mb-3" />
                <p className="text-sm text-gray-500 dark:text-neutral-400">No extensions installed in database "{selectedDatabase}"</p>
                <button
                  onClick={() => {
                    setViewMode('available');
                    handleInstall();
                  }}
                  className="mt-4 px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors"
                >
                  Browse Available Extensions
                </button>
              </div>
            ) : (
              <div className="space-y-3">
                {filteredInstalled.map((ext) => (
                  <div
                    key={ext.name}
                    className="p-4 border border-gray-200 dark:border-neutral-700 rounded-lg hover:bg-gray-50 dark:hover:bg-neutral-700/50 transition-colors"
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1">
                        <div className="flex items-center gap-2 mb-2">
                          <h5 className="font-semibold text-gray-900 dark:text-neutral-100">{ext.name}</h5>
                          <span className="text-xs bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400 px-2 py-0.5 rounded">
                            v{ext.version}
                          </span>
                          <span className="text-xs text-gray-500 dark:text-neutral-400">in {ext.schema}</span>
                        </div>
                        <div className="flex items-center gap-4 text-xs text-gray-600 dark:text-neutral-400">
                          {ext.relocatable && (
                            <span className="flex items-center gap-1">
                              <Info className="h-3 w-3" />
                              Relocatable
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => {
                            setSelectedExtension(ext.name);
                            setExpandedExtension(expandedExtension === ext.name ? null : ext.name);
                          }}
                          className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300"
                        >
                          {expandedExtension === ext.name ? (
                            <ChevronUp className="h-4 w-4" />
                          ) : (
                            <ChevronDown className="h-4 w-4" />
                          )}
                        </button>
                        <button
                          onClick={() => handleUninstall(ext.name)}
                          className="p-2 text-red-600 hover:text-red-700 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-900/20 rounded transition-colors"
                          title="Uninstall extension"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </div>

                    {/* Expanded View - Update Options */}
                    {expandedExtension === ext.name && (
                      <div className="mt-4 pt-4 border-t border-gray-200 dark:border-neutral-700">
                        {versionsLoading ? (
                          <div className="text-center py-4">
                            <Loader2 className="h-5 w-5 animate-spin mx-auto text-gray-400" />
                          </div>
                        ) : extensionVersions.length > 0 ? (
                          <div className="space-y-2">
                            <h6 className="text-xs font-semibold text-gray-700 dark:text-neutral-300 mb-2">Update to Version:</h6>
                            {extensionVersions
                              .filter(v => v.version !== ext.version)
                              .map((version) => (
                                <div
                                  key={version.version}
                                  className="flex items-center justify-between p-2 bg-gray-50 dark:bg-neutral-900 rounded text-xs"
                                >
                                  <div>
                                    <span className="font-medium text-gray-900 dark:text-neutral-100">{version.version}</span>
                                    {version.comment && (
                                      <span className="text-gray-500 dark:text-neutral-400 ml-2">{version.comment}</span>
                                    )}
                                  </div>
                                  <button
                                    onClick={() => handleUpdate(ext.name, version.version)}
                                    disabled={updateMutation.isPending}
                                    className="px-2 py-1 bg-blue-50 text-blue-600 hover:bg-blue-100 dark:bg-blue-900/20 dark:text-blue-400 dark:hover:bg-blue-900/30 rounded text-xs disabled:opacity-50"
                                  >
                                    {updateMutation.isPending ? 'Updating...' : 'Update'}
                                  </button>
                                </div>
                              ))}
                            {extensionVersions.filter(v => v.version !== ext.version).length === 0 && (
                              <p className="text-xs text-gray-500 dark:text-neutral-400">Already at latest version</p>
                            )}
                          </div>
                        ) : (
                          <button
                            onClick={() => handleUpdate(ext.name)}
                            disabled={updateMutation.isPending}
                            className="px-3 py-1.5 text-xs font-medium bg-blue-50 text-blue-600 hover:bg-blue-100 dark:bg-blue-900/20 dark:text-blue-400 dark:hover:bg-blue-900/30 rounded transition-colors disabled:opacity-50"
                          >
                            {updateMutation.isPending ? 'Updating...' : 'Update to Latest'}
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Install Modal */}
      {showInstallModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-md w-full mx-4">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">
                  Install Extension
                </h3>
                <button
                  onClick={() => setShowInstallModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Extension Name *
                  </label>
                  <input
                    type="text"
                    value={installForm.extension_name}
                    onChange={(e) => setInstallForm(prev => ({ ...prev, extension_name: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    placeholder="e.g., postgis, pg_cron"
                    required
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Database
                  </label>
                  <input
                    type="text"
                    value={installForm.database}
                    onChange={(e) => setInstallForm(prev => ({ ...prev, database: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    placeholder="postgres"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Version (optional)
                  </label>
                  <input
                    type="text"
                    value={installForm.version}
                    onChange={(e) => setInstallForm(prev => ({ ...prev, version: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    placeholder="Leave empty for default version"
                  />
                </div>

                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                    Schema (optional, for relocatable extensions)
                  </label>
                  <input
                    type="text"
                    value={installForm.schema}
                    onChange={(e) => setInstallForm(prev => ({ ...prev, schema: e.target.value }))}
                    className="w-full px-3 py-2 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 text-gray-900 dark:text-neutral-100"
                    placeholder="public"
                  />
                </div>

                <div className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    id="cascade"
                    checked={installForm.cascade}
                    onChange={(e) => setInstallForm(prev => ({ ...prev, cascade: e.target.checked }))}
                    className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                  />
                  <label htmlFor="cascade" className="text-sm text-gray-700 dark:text-neutral-300">
                    Install dependencies automatically (CASCADE)
                  </label>
                </div>
              </div>

              <div className="flex gap-3 justify-end mt-6">
                <button
                  onClick={() => setShowInstallModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    if (!installForm.extension_name) {
                      toast.error('Extension name is required');
                      return;
                    }
                    installMutation.mutate(installForm);
                  }}
                  disabled={installMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {installMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Installing...
                    </>
                  ) : (
                    <>
                      <Download className="h-4 w-4" />
                      Install
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Uninstall Modal */}
      {showUninstallModal && selectedExtension && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl max-w-md w-full mx-4">
            <div className="p-6">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-gray-900 dark:text-neutral-100">
                  Uninstall Extension
                </h3>
                <button
                  onClick={() => setShowUninstallModal(false)}
                  className="p-2 text-gray-400 hover:text-gray-600 dark:hover:text-neutral-300 rounded-lg"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              <p className="text-sm text-gray-600 dark:text-neutral-400 mb-4">
                Are you sure you want to uninstall <strong>{selectedExtension}</strong> from database <strong>{selectedDatabase}</strong>?
              </p>

              <div className="flex items-center gap-2 mb-4">
                <input
                  type="checkbox"
                  id="cascade-uninstall"
                  className="rounded border-gray-300 text-blue-600 focus:ring-blue-500"
                />
                <label htmlFor="cascade-uninstall" className="text-sm text-gray-700 dark:text-neutral-300">
                  Also drop dependent objects (CASCADE)
                </label>
              </div>

              <div className="flex gap-3 justify-end">
                <button
                  onClick={() => setShowUninstallModal(false)}
                  className="px-4 py-2 text-sm font-medium text-gray-700 bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:text-neutral-200 dark:hover:bg-neutral-600 rounded-lg transition-colors"
                >
                  Cancel
                </button>
                <button
                  onClick={() => {
                    const cascade = (document.getElementById('cascade-uninstall') as HTMLInputElement)?.checked || false;
                    uninstallMutation.mutate({
                      extension: selectedExtension,
                      cascade,
                      if_exists: true,
                    });
                  }}
                  disabled={uninstallMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-red-600 hover:bg-red-700 rounded-lg transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  {uninstallMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Uninstalling...
                    </>
                  ) : (
                    <>
                      <Trash2 className="h-4 w-4" />
                      Uninstall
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


