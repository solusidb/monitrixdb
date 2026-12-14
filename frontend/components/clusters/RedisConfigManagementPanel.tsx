"use client";

import React, { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Settings, RefreshCw, Save, FileText, AlertTriangle, CheckCircle2,
  XCircle, Loader2, Search, Edit, X, ChevronDown, ChevronRight,
  Download, Upload, GitCompare, Info
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface ConfigParameter {
  key: string;
  value: string;
  category?: string;
}

export function RedisConfigManagementPanel({ clusterId }: { clusterId: string }) {
  const queryClient = useQueryClient();
  const [searchPattern, setSearchPattern] = useState('');
  const [editingParams, setEditingParams] = useState<Record<string, string>>({});
  const [showTemplateModal, setShowTemplateModal] = useState(false);
  const [selectedTemplate, setSelectedTemplate] = useState<string>('');
  const [showDiff, setShowDiff] = useState(false);
  const [expandedCategories, setExpandedCategories] = useState<Set<string>>(new Set(['general']));

  // Fetch configuration
  const { data: configData, isLoading: configLoading, refetch: refetchConfig } = useQuery({
    queryKey: ['redis-config', clusterId, searchPattern || '*'],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (searchPattern) params.set('pattern', searchPattern);
      else params.set('pattern', '*');
      
      const response = await fetch(`/api/clusters/${clusterId}/redis/config?${params}`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch configuration');
      }
      return response.json();
    },
  });

  // Fetch templates
  const { data: templatesData } = useQuery({
    queryKey: ['redis-config-templates'],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/config/templates`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch templates');
      }
      return response.json();
    },
  });

  // Fetch diff
  const { data: diffData, isLoading: diffLoading } = useQuery({
    queryKey: ['redis-config-diff', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/config/diff`);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to fetch config diff');
      }
      return response.json();
    },
    enabled: showDiff,
  });

  // Update configuration
  const updateConfigMutation = useMutation({
    mutationFn: async ({ parameters, rewrite }: { parameters: Record<string, string>; rewrite: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/config`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ parameters, rewrite }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to update configuration');
      }
      return response.json();
    },
    onSuccess: (data) => {
      const { updated, failed, warnings } = data;
      if (Object.keys(failed).length === 0) {
        toast.success(`Configuration updated: ${Object.keys(updated).length} parameters`);
        if (warnings && warnings.length > 0) {
          warnings.forEach((w: string) => toast.warning(w));
        }
      } else {
        toast.error(`Some parameters failed to update: ${Object.keys(failed).join(', ')}`);
      }
      setEditingParams({});
      queryClient.invalidateQueries({ queryKey: ['redis-config', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to update configuration');
    },
  });

  // Rewrite config file
  const rewriteConfigMutation = useMutation({
    mutationFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/config/rewrite`, {
        method: 'POST',
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to rewrite configuration');
      }
      return response.json();
    },
    onSuccess: () => {
      toast.success('Configuration file rewritten successfully');
      queryClient.invalidateQueries({ queryKey: ['redis-config', clusterId] });
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to rewrite configuration');
    },
  });

  // Apply template
  const applyTemplateMutation = useMutation({
    mutationFn: async ({ template, apply }: { template: string; apply: boolean }) => {
      const response = await fetch(`/api/clusters/${clusterId}/redis/config/templates/${template}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ template, apply }),
      });
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to apply template');
      }
      return response.json();
    },
    onSuccess: (data) => {
      if (data.applied) {
        const { updated, failed } = data;
        if (Object.keys(failed).length === 0) {
          toast.success(`Template applied: ${Object.keys(updated).length} parameters updated`);
        } else {
          toast.error(`Some parameters failed: ${Object.keys(failed).join(', ')}`);
        }
        setShowTemplateModal(false);
        queryClient.invalidateQueries({ queryKey: ['redis-config', clusterId] });
      } else {
        toast.info('Template preview loaded');
      }
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to apply template');
    },
  });

  const configParams: ConfigParameter[] = configData?.runtime_config
    ? Object.entries(configData.runtime_config).map(([key, value]) => ({
        key,
        value: String(value),
        category: getCategory(key),
      }))
    : [];

  function getCategory(key: string): string {
    if (key.includes('memory') || key.includes('maxmemory')) return 'memory';
    if (key.includes('save') || key.includes('append') || key.includes('rdb') || key.includes('aof')) return 'persistence';
    if (key.includes('replica') || key.includes('slave') || key.includes('master')) return 'replication';
    if (key.includes('client') || key.includes('timeout') || key.includes('tcp')) return 'network';
    if (key.includes('log') || key.includes('loglevel')) return 'logging';
    if (key.includes('security') || key.includes('password') || key.includes('acl')) return 'security';
    return 'general';
  }

  const groupedParams = configParams.reduce((acc, param) => {
    const category = param.category || 'general';
    if (!acc[category]) acc[category] = [];
    acc[category].push(param);
    return acc;
  }, {} as Record<string, ConfigParameter[]>);

  const handleEditParam = (key: string, value: string) => {
    setEditingParams({ ...editingParams, [key]: value });
  };

  const handleSaveChanges = () => {
    if (Object.keys(editingParams).length === 0) {
      toast.warning('No changes to save');
      return;
    }
    updateConfigMutation.mutate({ parameters: editingParams, rewrite: false });
  };

  const handleSaveAndRewrite = () => {
    if (Object.keys(editingParams).length === 0) {
      toast.warning('No changes to save');
      return;
    }
    if (confirm('This will update runtime config and rewrite the config file. Continue?')) {
      updateConfigMutation.mutate({ parameters: editingParams, rewrite: true });
    }
  };

  const toggleCategory = (category: string) => {
    const newExpanded = new Set(expandedCategories);
    if (newExpanded.has(category)) {
      newExpanded.delete(category);
    } else {
      newExpanded.add(category);
    }
    setExpandedCategories(newExpanded);
  };

  const filteredParams = searchPattern
    ? configParams.filter(p => 
        p.key.toLowerCase().includes(searchPattern.toLowerCase()) ||
        p.value.toLowerCase().includes(searchPattern.toLowerCase())
      )
    : configParams;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="rounded-xl border bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-lg font-semibold">Redis Configuration Management</h3>
          <div className="flex gap-2">
            <button
              onClick={() => setShowTemplateModal(true)}
              className="flex items-center gap-2 rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700"
            >
              <FileText className="h-4 w-4" />
              Templates
            </button>
            <button
              onClick={() => setShowDiff(!showDiff)}
              className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
            >
              <GitCompare className="h-4 w-4" />
              {showDiff ? 'Hide' : 'Show'} Diff
            </button>
            <button
              onClick={() => refetchConfig()}
              disabled={configLoading}
              className="flex items-center gap-2 rounded-lg bg-gray-100 px-4 py-2 text-sm font-medium hover:bg-gray-200 dark:bg-neutral-800 dark:hover:bg-neutral-700"
            >
              {configLoading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="h-4 w-4" />
              )}
              Refresh
            </button>
          </div>
        </div>

        {/* Search */}
        <div className="relative">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <input
            type="text"
            value={searchPattern}
            onChange={(e) => setSearchPattern(e.target.value)}
            placeholder="Search configuration parameters..."
            className="w-full rounded-lg border border-gray-300 bg-white py-2 pl-10 pr-4 text-sm dark:border-neutral-700 dark:bg-neutral-800"
          />
        </div>

        {/* Action buttons */}
        {Object.keys(editingParams).length > 0 && (
          <div className="mt-4 flex gap-2">
            <button
              onClick={handleSaveChanges}
              disabled={updateConfigMutation.isPending}
              className="flex items-center gap-2 rounded-lg bg-green-600 px-4 py-2 text-sm font-medium text-white hover:bg-green-700 disabled:opacity-50"
            >
              {updateConfigMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Save className="h-4 w-4" />
              )}
              Save Changes
            </button>
            <button
              onClick={handleSaveAndRewrite}
              disabled={updateConfigMutation.isPending}
              className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {updateConfigMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <FileText className="h-4 w-4" />
              )}
              Save & Rewrite File
            </button>
            <button
              onClick={() => setEditingParams({})}
              className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800"
            >
              Cancel
            </button>
          </div>
        )}
      </div>

      {/* Config Diff View */}
      {showDiff && (
        <div className="rounded-xl border bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
          <div className="mb-4 flex items-center gap-2">
            <Info className="h-5 w-5 text-blue-500" />
            <h4 className="text-md font-semibold">Configuration Diff</h4>
          </div>
          {diffLoading ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin" />
            </div>
          ) : (
            <div className="text-sm text-gray-600 dark:text-gray-400">
              {diffData?.note || 'Runtime configuration shown. File comparison requires SSH access.'}
            </div>
          )}
        </div>
      )}

      {/* Configuration Parameters */}
      <div className="space-y-4">
        {configLoading ? (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="h-8 w-8 animate-spin" />
          </div>
        ) : filteredParams.length === 0 ? (
          <div className="rounded-xl border bg-white p-6 text-center dark:border-neutral-800 dark:bg-neutral-900">
            <p className="text-gray-500">No configuration parameters found</p>
          </div>
        ) : (
          Object.entries(groupedParams).map(([category, params]) => (
            <div
              key={category}
              className="rounded-xl border bg-white dark:border-neutral-800 dark:bg-neutral-900"
            >
              <button
                onClick={() => toggleCategory(category)}
                className="w-full flex items-center justify-between p-4 text-left hover:bg-gray-50 dark:hover:bg-neutral-800"
              >
                <div className="flex items-center gap-2">
                  {expandedCategories.has(category) ? (
                    <ChevronDown className="h-4 w-4" />
                  ) : (
                    <ChevronRight className="h-4 w-4" />
                  )}
                  <span className="font-semibold capitalize">{category}</span>
                  <span className="text-xs text-gray-500">({params.length})</span>
                </div>
              </button>
              {expandedCategories.has(category) && (
                <div className="border-t dark:border-neutral-800">
                  {params.map((param) => (
                    <div
                      key={param.key}
                      className="border-b last:border-b-0 p-4 hover:bg-gray-50 dark:border-neutral-800 dark:hover:bg-neutral-800"
                    >
                      <div className="flex items-start gap-4">
                        <div className="flex-1">
                          <div className="mb-1 font-mono text-sm font-medium">{param.key}</div>
                          {editingParams[param.key] !== undefined ? (
                            <input
                              type="text"
                              value={editingParams[param.key]}
                              onChange={(e) => handleEditParam(param.key, e.target.value)}
                              className="w-full rounded border border-gray-300 bg-white px-3 py-1.5 text-sm dark:border-neutral-700 dark:bg-neutral-800"
                            />
                          ) : (
                            <div className="text-sm text-gray-600 dark:text-gray-400">
                              {param.value || '(empty)'}
                            </div>
                          )}
                        </div>
                        <button
                          onClick={() => {
                            if (editingParams[param.key] !== undefined) {
                              const newEditing = { ...editingParams };
                              delete newEditing[param.key];
                              setEditingParams(newEditing);
                            } else {
                              handleEditParam(param.key, param.value);
                            }
                          }}
                          className="rounded px-2 py-1 text-xs hover:bg-gray-100 dark:hover:bg-neutral-700"
                        >
                          {editingParams[param.key] !== undefined ? (
                            <X className="h-4 w-4" />
                          ) : (
                            <Edit className="h-4 w-4" />
                          )}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* Template Modal */}
      {showTemplateModal && templatesData && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-50">
          <div className="w-full max-w-2xl rounded-xl border bg-white p-6 shadow-xl dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mb-4 flex items-center justify-between">
              <h4 className="text-lg font-semibold">Configuration Templates</h4>
              <button
                onClick={() => {
                  setShowTemplateModal(false);
                  setSelectedTemplate('');
                }}
                className="text-gray-400 hover:text-gray-600"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-4">
              {Object.entries(templatesData.templates || {}).map(([name, params]: [string, any]) => (
                <div
                  key={name}
                  className={clsx(
                    "rounded-lg border p-4 cursor-pointer transition-colors",
                    selectedTemplate === name
                      ? "border-blue-500 bg-blue-50 dark:bg-blue-900/20"
                      : "border-gray-200 hover:border-gray-300 dark:border-neutral-700"
                  )}
                  onClick={() => setSelectedTemplate(name)}
                >
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="font-semibold capitalize">{name}</div>
                      <div className="text-sm text-gray-600 dark:text-gray-400">
                        {templatesData.descriptions?.[name] || ''}
                      </div>
                    </div>
                    {selectedTemplate === name && (
                      <CheckCircle2 className="h-5 w-5 text-blue-500" />
                    )}
                  </div>
                </div>
              ))}

              {selectedTemplate && (
                <div className="mt-4 flex justify-end gap-2">
                  <button
                    onClick={() => {
                      applyTemplateMutation.mutate({ template: selectedTemplate, apply: true });
                    }}
                    disabled={applyTemplateMutation.isPending}
                    className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                  >
                    {applyTemplateMutation.isPending ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Upload className="h-4 w-4" />
                    )}
                    Apply Template
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}











