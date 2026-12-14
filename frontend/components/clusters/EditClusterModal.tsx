'use client';

import React, { useState, useEffect } from 'react';
import { X, Save, Loader2, Tag, Globe, Server, AlertCircle } from 'lucide-react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'react-toastify';

interface ClusterData {
  id: string;
  name: string;
  environment: string;
  region: string;
  labels?: Record<string, any>;
  engine?: string;
  version?: string;
  topology?: string;
}

interface EditClusterModalProps {
  isOpen: boolean;
  onClose: () => void;
  cluster: ClusterData;
  onSuccess?: () => void;
}

export default function EditClusterModal({ isOpen, onClose, cluster, onSuccess }: EditClusterModalProps) {
  const queryClient = useQueryClient();
  
  // Form state
  const [name, setName] = useState(cluster.name);
  const [environment, setEnvironment] = useState(cluster.environment);
  const [region, setRegion] = useState(cluster.region);
  const [customLabels, setCustomLabels] = useState<Record<string, string>>({});
  const [newLabelKey, setNewLabelKey] = useState('');
  const [newLabelValue, setNewLabelValue] = useState('');
  
  // Extract custom labels from cluster labels (exclude system labels)
  useEffect(() => {
    if (cluster.labels) {
      const systemLabels = ['postgres_exporter_port', 'pgbouncer', 'timescaledb_enabled', 'timescaledb_enabled_at'];
      const userLabels: Record<string, string> = {};
      
      Object.entries(cluster.labels).forEach(([key, value]) => {
        if (!systemLabels.includes(key) && typeof value === 'string') {
          userLabels[key] = value;
        }
      });
      
      setCustomLabels(userLabels);
    }
  }, [cluster.labels]);
  
  // Reset form when modal opens
  useEffect(() => {
    if (isOpen) {
      setName(cluster.name);
      setEnvironment(cluster.environment);
      setRegion(cluster.region);
    }
  }, [isOpen, cluster]);
  
  // Update mutation
  const updateMutation = useMutation({
    mutationFn: async (data: { name?: string; environment?: string; region?: string; labels?: Record<string, any> }) => {
      const response = await fetch(`/api/clusters/${cluster.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || error.error || 'Failed to update cluster');
      }
      
      return response.json();
    },
    onSuccess: async () => {
      // Invalidate and refetch all cluster-related queries
      await queryClient.invalidateQueries({ queryKey: ['cluster', cluster.id] });
      await queryClient.invalidateQueries({ queryKey: ['clusters'] });
      await queryClient.refetchQueries({ queryKey: ['cluster', cluster.id] });
      
      toast.success('Cluster details updated successfully');
      onSuccess?.();
      onClose();
    },
    onError: (error: Error) => {
      toast.error(error.message);
    },
  });
  
  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    
    const updates: { name?: string; environment?: string; region?: string; labels?: Record<string, any> } = {};
    
    if (name !== cluster.name) {
      updates.name = name;
    }
    if (environment !== cluster.environment) {
      updates.environment = environment;
    }
    if (region !== cluster.region) {
      updates.region = region;
    }
    
    // Include custom labels
    if (Object.keys(customLabels).length > 0) {
      updates.labels = customLabels;
    }
    
    if (Object.keys(updates).length === 0) {
      toast.info('No changes to save');
      return;
    }
    
    updateMutation.mutate(updates);
  };
  
  const addLabel = () => {
    if (newLabelKey.trim() && newLabelValue.trim()) {
      setCustomLabels(prev => ({
        ...prev,
        [newLabelKey.trim()]: newLabelValue.trim()
      }));
      setNewLabelKey('');
      setNewLabelValue('');
    }
  };
  
  const removeLabel = (key: string) => {
    setCustomLabels(prev => {
      const updated = { ...prev };
      delete updated[key];
      return updated;
    });
  };
  
  if (!isOpen) return null;
  
  const environments = ['production', 'staging', 'development', 'testing', 'demo'];
  
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="relative w-full max-w-lg mx-4 bg-white dark:bg-neutral-900 rounded-xl shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between p-4 border-b border-gray-200 dark:border-neutral-700">
          <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
            Edit Cluster Details
          </h2>
          <button
            onClick={onClose}
            className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-neutral-800 transition-colors"
          >
            <X className="h-5 w-5 text-gray-500" />
          </button>
        </div>
        
        {/* Form */}
        <form onSubmit={handleSubmit} className="p-4 space-y-4">
          {/* Cluster Info (Read-only) */}
          <div className="p-3 bg-gray-50 dark:bg-neutral-800 rounded-lg">
            <div className="flex items-center gap-2 text-sm text-gray-600 dark:text-neutral-400">
              <Server className="h-4 w-4" />
              <span>{cluster.engine} {cluster.version}</span>
              <span className="text-gray-400">•</span>
              <span>{cluster.topology}</span>
            </div>
          </div>
          
          {/* Name */}
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              Cluster Name
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 border border-gray-300 dark:border-neutral-600 rounded-lg 
                       bg-white dark:bg-neutral-800 text-gray-900 dark:text-white
                       focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              placeholder="Enter cluster name"
              required
            />
          </div>
          
          {/* Environment */}
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              Environment
            </label>
            <select
              value={environment}
              onChange={(e) => setEnvironment(e.target.value)}
              className="w-full px-3 py-2 border border-gray-300 dark:border-neutral-600 rounded-lg 
                       bg-white dark:bg-neutral-800 text-gray-900 dark:text-white
                       focus:ring-2 focus:ring-blue-500 focus:border-transparent"
            >
              {environments.map((env) => (
                <option key={env} value={env}>
                  {env.charAt(0).toUpperCase() + env.slice(1)}
                </option>
              ))}
            </select>
          </div>
          
          {/* Region */}
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              Region
            </label>
            <div className="relative">
              <Globe className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
              <input
                type="text"
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                className="w-full pl-10 pr-3 py-2 border border-gray-300 dark:border-neutral-600 rounded-lg 
                         bg-white dark:bg-neutral-800 text-gray-900 dark:text-white
                         focus:ring-2 focus:ring-blue-500 focus:border-transparent"
                placeholder="e.g., us-east-1, asia-southeast1"
              />
            </div>
          </div>
          
          {/* Custom Labels */}
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              Custom Labels
            </label>
            
            {/* Existing labels */}
            <div className="flex flex-wrap gap-2 mb-2">
              {Object.entries(customLabels).map(([key, value]) => (
                <span
                  key={key}
                  className="inline-flex items-center gap-1 px-2 py-1 bg-blue-100 dark:bg-blue-900/30 
                           text-blue-800 dark:text-blue-300 text-sm rounded-md"
                >
                  <Tag className="h-3 w-3" />
                  {key}: {value}
                  <button
                    type="button"
                    onClick={() => removeLabel(key)}
                    className="ml-1 hover:text-red-600"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
              {Object.keys(customLabels).length === 0 && (
                <span className="text-sm text-gray-500 dark:text-neutral-500">No custom labels</span>
              )}
            </div>
            
            {/* Add new label */}
            <div className="flex gap-2">
              <input
                type="text"
                value={newLabelKey}
                onChange={(e) => setNewLabelKey(e.target.value)}
                placeholder="Key"
                className="flex-1 px-3 py-1.5 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg 
                         bg-white dark:bg-neutral-800 text-gray-900 dark:text-white"
              />
              <input
                type="text"
                value={newLabelValue}
                onChange={(e) => setNewLabelValue(e.target.value)}
                placeholder="Value"
                className="flex-1 px-3 py-1.5 text-sm border border-gray-300 dark:border-neutral-600 rounded-lg 
                         bg-white dark:bg-neutral-800 text-gray-900 dark:text-white"
              />
              <button
                type="button"
                onClick={addLabel}
                disabled={!newLabelKey.trim() || !newLabelValue.trim()}
                className="px-3 py-1.5 text-sm bg-gray-100 dark:bg-neutral-700 text-gray-700 dark:text-neutral-300
                         rounded-lg hover:bg-gray-200 dark:hover:bg-neutral-600 disabled:opacity-50"
              >
                Add
              </button>
            </div>
          </div>
          
          {/* Warning */}
          <div className="flex items-start gap-2 p-3 bg-yellow-50 dark:bg-yellow-900/20 rounded-lg text-sm">
            <AlertCircle className="h-4 w-4 text-yellow-600 dark:text-yellow-500 mt-0.5" />
            <p className="text-yellow-800 dark:text-yellow-200">
              Changing cluster details will not affect the running database configuration.
            </p>
          </div>
          
          {/* Actions */}
          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-sm font-medium text-gray-700 dark:text-neutral-300 
                       bg-gray-100 dark:bg-neutral-800 rounded-lg hover:bg-gray-200 dark:hover:bg-neutral-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={updateMutation.isPending}
              className="px-4 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg 
                       hover:bg-blue-700 disabled:opacity-50 flex items-center gap-2"
            >
              {updateMutation.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Saving...
                </>
              ) : (
                <>
                  <Save className="h-4 w-4" />
                  Save Changes
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
