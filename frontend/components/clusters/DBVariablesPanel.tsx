"use client";

import React, { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Search, Loader2, ToggleLeft, ToggleRight, AlertTriangle, RefreshCw, CheckCircle2, XCircle } from 'lucide-react';

interface DBVariablesPanelProps {
  clusterId: string;
}

export function DBVariablesPanel({ clusterId }: DBVariablesPanelProps) {
  const [searchTerm, setSearchTerm] = useState('');
  const [showDifferences, setShowDifferences] = useState(false);

  const {
    data: dbVariablesData,
    isLoading: isLoadingDbVariables,
    error: dbVariablesError,
  } = useQuery({
    queryKey: ['db-variables', clusterId],
    queryFn: async () => {
      if (!clusterId) throw new Error('Cluster ID is required');
      const response = await fetch(`/api/clusters/${clusterId}/metrics/db-variables`);
      if (!response.ok) {
        // If 404, return empty data instead of throwing
        if (response.status === 404) {
          return { variables: [] };
        }
        throw new Error('Failed to fetch DB variables');
      }
      return response.json();
    },
    refetchInterval: 60000,
    retry: false, // Don't retry on 404
  });

  // Get nodes and variables structure
  const { nodes, allVariables } = useMemo(() => {
    if (!dbVariablesData || !dbVariablesData.nodes || !Array.isArray(dbVariablesData.nodes)) {
      console.log('DB Variables: No nodes data', { dbVariablesData });
      return { nodes: [], allVariables: [] };
    }
    
    const nodesList = dbVariablesData.nodes.map((node: any) => ({
      id: node.node_id,
      hostname: node.hostname || node.ip || 'unknown',
      ip: node.ip,
      role: node.role,
      instance: node.instance,
    }));
    
    console.log('DB Variables: Processing nodes', { nodesCount: nodesList.length, nodes: nodesList });
    
    const variableMap = new Map<string, any>();
    
    // Collect all variables from all nodes
    dbVariablesData.nodes.forEach((node: any) => {
      const nodeKey = node.hostname || node.ip || node.node_id || 'unknown';
      
      console.log('DB Variables: Processing node', { nodeKey, hasVariables: !!node.variables, variablesCount: node.variables?.length || 0 });
      
      if (node.variables && Array.isArray(node.variables)) {
        node.variables.forEach((variable: any) => {
          const varName = variable.name || variable.display_name;
          if (!varName) {
            console.warn('DB Variables: Variable without name', variable);
            return;
          }
          
          if (!variableMap.has(varName)) {
            variableMap.set(varName, {
              name: varName,
              displayName: variable.display_name || variable.name,
              unit: variable.unit || '',
              valueType: variable.value_type || 'string',
              category: variable.category || '',
              description: variable.description || '',
              nodeValues: new Map(), // Map nodeKey -> value
            });
          }
          
          const varEntry = variableMap.get(varName);
          varEntry.nodeValues.set(nodeKey, {
            value: variable.value,
            nodeId: node.node_id,
            instance: node.instance,
          });
        });
      } else {
        console.warn('DB Variables: Node without variables array', { nodeKey, node });
      }
    });
    
    console.log('DB Variables: Total variables collected', { count: variableMap.size });
    
    // Convert to array and populate nodeValues for all nodes
    const variablesList = Array.from(variableMap.values()).map((varEntry) => {
      const nodeValuesMap = new Map();
      nodesList.forEach((node) => {
        const nodeKey = node.hostname || node.ip || node.id || 'unknown';
        const value = varEntry.nodeValues.get(nodeKey);
        nodeValuesMap.set(node.id, value ? value.value : null);
      });
      
      return {
        ...varEntry,
        nodeValues: nodeValuesMap,
      };
    });
    
    return { nodes: nodesList, allVariables: variablesList };
  }, [dbVariablesData]);

  // Filter variables based on search and show differences
  const variables = useMemo(() => {
    let filtered = allVariables;
    
    // Filter by search term
    if (searchTerm) {
      const searchLower = searchTerm.toLowerCase();
      filtered = filtered.filter((v: any) => 
        v.name?.toLowerCase().includes(searchLower) ||
        v.displayName?.toLowerCase().includes(searchLower) ||
        v.description?.toLowerCase().includes(searchLower)
      );
    }
    
    // Filter to show only differences
    if (showDifferences) {
      filtered = filtered.filter((v: any) => {
        if (nodes.length <= 1) return true; // Show all if only one node
        // Check if all node values are the same
        const values = Array.from(v.nodeValues.values()).filter(val => val !== null);
        if (values.length <= 1) return false;
        const firstValue = values[0];
        return values.some((val: any) => val !== firstValue);
      });
    }
    
    // Sort by display name
    return filtered.sort((a: any, b: any) => 
      (a.displayName || a.name || '').localeCompare(b.displayName || b.name || '')
    );
  }, [allVariables, nodes, searchTerm, showDifferences]);

  return (
    <div className="space-y-4">
      {/* Filters */}
      <div className="flex items-center gap-4">
        <button className="flex items-center gap-2 px-3 py-2 border border-gray-300 rounded-lg hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800">
          <span className="text-sm">All</span>
          <span className="text-xs text-gray-500 dark:text-neutral-400">x</span>
        </button>
        
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
          <input
            type="text"
            placeholder="Search variable"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full pl-10 pr-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-purple-500 focus:border-transparent dark:bg-neutral-800 dark:border-neutral-700 dark:text-white"
          />
        </div>

        <div className="flex items-center gap-2">
          <span className="text-sm text-gray-700 dark:text-neutral-300">Show differences</span>
          <button
            onClick={() => setShowDifferences(!showDifferences)}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
              showDifferences ? 'bg-purple-600' : 'bg-gray-300 dark:bg-neutral-600'
            }`}
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                showDifferences ? 'translate-x-6' : 'translate-x-1'
              }`}
            />
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800">
        {isLoadingDbVariables ? (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="h-8 w-8 animate-spin text-purple-600" />
          </div>
        ) : dbVariablesError ? (
          <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
            <p className="text-sm">Failed to load DB variables</p>
            <p className="text-xs mt-2">{dbVariablesError instanceof Error ? dbVariablesError.message : 'Unknown error'}</p>
          </div>
        ) : dbVariablesData?.error ? (
          <PrometheusTroubleshootingPanel clusterId={clusterId} error={dbVariablesData.error} />
        ) : variables.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">
                    <div className="flex items-center gap-2">
                      <span>Variable</span>
                      <span className="text-gray-400">⇅</span>
                    </div>
                  </th>
                  {nodes.map((node: any) => (
                    <th key={node.id} className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">
                      {node.hostname}
                      {node.role && (
                        <span className="ml-2 text-xs text-gray-500 dark:text-neutral-400">({node.role})</span>
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {variables.map((variable: any, index: number) => {
                  const formatValue = (val: any) => {
                    if (val === null || val === undefined) return '—';
                    if (variable.valueType === 'bytes') {
                      const bytes = Number(val);
                      if (bytes === 0) return '0 B';
                      const k = 1024;
                      const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
                      const i = Math.floor(Math.log(bytes) / Math.log(k));
                      return `${(bytes / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
                    }
                    if (variable.valueType === 'boolean') {
                      return val ? 'on' : 'off';
                    }
                    return String(val) + (variable.unit && variable.unit !== 'count' && variable.unit !== 'boolean' ? ` ${variable.unit}` : '');
                  };
                  
                  return (
                    <tr key={index} className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800">
                      <td className="py-3 px-4 text-sm font-medium text-gray-900 dark:text-white">
                        {variable.displayName || variable.name}
                      </td>
                      {nodes.map((node: any) => {
                        const value = variable.nodeValues.get(node.id);
                        const formattedValue = formatValue(value);
                        const hasValue = value !== null && value !== undefined;
                        
                        return (
                          <td key={node.id} className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                            {hasValue ? formattedValue : '—'}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
            <div className="w-24 h-24 mb-4 opacity-50">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
                <path d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z" />
              </svg>
            </div>
            <p className="text-lg font-medium">No records</p>
          </div>
        )}
      </div>
    </div>
  );
}

// Component untuk troubleshooting Prometheus issues
function PrometheusTroubleshootingPanel({ clusterId, error }: { clusterId: string; error: string }) {
  const [isVerifying, setIsVerifying] = useState(false);
  const [isSyncing, setIsSyncing] = useState(false);
  const [verifyResult, setVerifyResult] = useState<any>(null);
  const queryClient = useQueryClient();
  
  // Fetch cluster info to determine engine
  const { data: clusterData } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale');

  const verifyPgSettings = async () => {
    if (isMySQL) {
      alert('MySQL variables are queried directly from the database, not from Prometheus. This verification is only for PostgreSQL.');
      return;
    }
    setIsVerifying(true);
    try {
      const response = await fetch(`/api/clusters/${clusterId}/verify-pg-settings`);
      if (!response.ok) throw new Error('Failed to verify pg_settings');
      const data = await response.json();
      setVerifyResult(data);
    } catch (err) {
      console.error('Error verifying pg_settings:', err);
    } finally {
      setIsVerifying(false);
    }
  };

  const syncPrometheusTargets = async () => {
    if (isMySQL) {
      alert('MySQL variables are queried directly from the database, not from Prometheus. This sync is only for PostgreSQL.');
      return;
    }
    setIsSyncing(true);
    try {
      const response = await fetch(`/api/clusters/${clusterId}/sync-prometheus-targets`, {
        method: 'POST',
      });
      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || 'Failed to sync Prometheus targets');
      }
      const data = await response.json();
      // Show success message
      alert(`Prometheus targets synced successfully! ${data.target_count || 0} target(s) updated.\n\nPlease wait 30-60 seconds for Prometheus to refresh service discovery, then refresh this page.`);
      // Invalidate queries to refetch data
      queryClient.invalidateQueries({ queryKey: ['db-variables', clusterId] });
    } catch (err: any) {
      alert(`Failed to sync Prometheus targets: ${err.message || 'Unknown error'}`);
    } finally {
      setIsSyncing(false);
    }
  };

  return (
    <div className="flex flex-col items-center justify-center min-h-64 p-6 space-y-4">
      <div className="flex items-center gap-3 text-yellow-600 dark:text-yellow-500">
        <AlertTriangle className="h-6 w-6" />
        <p className="text-sm font-medium">Prometheus Metrics Not Available</p>
      </div>
      
      <div className="max-w-2xl w-full bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg p-4">
        <p className="text-xs text-yellow-800 dark:text-yellow-200 whitespace-pre-line mb-4">{error}</p>
        
        {!isMySQL && (
          <div className="flex gap-2 mb-4">
            <button
              onClick={verifyPgSettings}
              disabled={isVerifying || isSyncing}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed text-sm"
            >
              {isVerifying ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Verifying...
                </>
              ) : (
                <>
                  <CheckCircle2 className="h-4 w-4" />
                  Verify pg_settings
                </>
              )}
            </button>
            
            <button
              onClick={syncPrometheusTargets}
              disabled={isVerifying || isSyncing}
              className="flex items-center gap-2 px-4 py-2 bg-purple-600 text-white rounded-lg hover:bg-purple-700 disabled:opacity-50 disabled:cursor-not-allowed text-sm"
            >
              {isSyncing ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Syncing...
                </>
              ) : (
                <>
                  <RefreshCw className="h-4 w-4" />
                  Sync Prometheus Targets
                </>
              )}
            </button>
          </div>
        )}

        {verifyResult && (
          <div className="mt-4 space-y-2">
            <div className="flex items-center gap-2 text-sm font-medium">
              <span>Verification Results:</span>
              <span className={`px-2 py-1 rounded text-xs ${
                verifyResult.status === 'ok' 
                  ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300' 
                  : 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-300'
              }`}>
                {verifyResult.summary?.nodes_with_pg_settings || 0} / {verifyResult.summary?.total_nodes || 0} nodes have pg_settings
              </span>
            </div>
            
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {verifyResult.nodes?.map((node: any, idx: number) => (
                <div key={idx} className="bg-white dark:bg-neutral-800 rounded p-3 border border-gray-200 dark:border-neutral-700">
                  <div className="flex items-center justify-between mb-2">
                    <div className="flex items-center gap-2">
                      {node.pg_settings_found ? (
                        <CheckCircle2 className="h-4 w-4 text-green-600" />
                      ) : (
                        <XCircle className="h-4 w-4 text-red-600" />
                      )}
                      <span className="text-sm font-medium">{node.node_ip}</span>
                      <span className="text-xs text-gray-500">({node.node_role})</span>
                    </div>
                    {node.exporter_port && (
                      <span className="text-xs text-gray-500">Port: {node.exporter_port}</span>
                    )}
                  </div>
                  
                  {node.issues && node.issues.length > 0 && (
                    <div className="mt-2 space-y-1">
                      {node.issues.map((issue: string, issueIdx: number) => (
                        <p key={issueIdx} className="text-xs text-red-600 dark:text-red-400">• {issue}</p>
                      ))}
                    </div>
                  )}
                  
                  {node.recommendations && node.recommendations.length > 0 && (
                    <div className="mt-2 p-2 bg-blue-50 dark:bg-blue-900/20 rounded text-xs">
                      {node.recommendations.map((rec: string, recIdx: number) => (
                        <p key={recIdx} className="text-blue-800 dark:text-blue-300 whitespace-pre-line">{rec}</p>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}





