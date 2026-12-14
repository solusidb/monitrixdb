"use client";

import React, { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, MoreVertical, Loader2, ArrowUp, ArrowDown, Trash2 } from 'lucide-react';
import { toast } from 'react-toastify';

interface DBConnectionsViewProps {
  clusterId: string;
}

type SortField = 'hostname' | 'schema' | 'user' | 'time' | 'client' | 'state' | null;
type SortDirection = 'asc' | 'desc';

export function DBConnectionsView({ clusterId }: DBConnectionsViewProps) {
  const [refreshInterval, setRefreshInterval] = useState(8);
  const [filter, setFilter] = useState('all');
  const [sortField, setSortField] = useState<SortField>(null);
  const [sortDirection, setSortDirection] = useState<SortDirection>('asc');
  const [openActionMenu, setOpenActionMenu] = useState<number | null>(null);
  const queryClient = useQueryClient();

  const {
    data: connectionsData,
    isLoading,
    refetch,
    error: connectionsError,
  } = useQuery({
    queryKey: ['db-connections', clusterId, filter],
    queryFn: async () => {
      // Build query params based on filter
      const params = new URLSearchParams();
      params.append('limit', '100');
      if (filter === 'active') {
        params.append('state', 'active');
      } else if (filter === 'idle') {
        params.append('state', 'idle');
      }
      
      const response = await fetch(`/api/clusters/${clusterId}/connections?${params.toString()}`);
      if (!response.ok) {
        if (response.status === 404) {
          return { connections: [] };
        }
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch connections');
      }
      const data = await response.json();
      // Return connections array from response
      return {
        connections: Array.isArray(data?.connections) ? data.connections : [],
        stats: data?.stats || {},
      };
    },
    refetchInterval: refreshInterval * 1000,
    retry: false,
  });

  const rawConnections = Array.isArray(connectionsData?.connections) ? connectionsData.connections : [];

  // Kill connection mutation
  const killConnectionMutation = useMutation({
    mutationFn: async (pid: number) => {
      const response = await fetch(`/api/clusters/${clusterId}/connections/${pid}/kill`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force: false, safety_check: true }),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => ({ error: 'Failed to kill connection' }));
        throw new Error(error.error || error.detail || 'Failed to kill connection');
      }
      return response.json();
    },
    onSuccess: () => {
      toast.success('Connection terminated successfully');
      queryClient.invalidateQueries({ queryKey: ['db-connections', clusterId] });
      setOpenActionMenu(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to kill connection');
      setOpenActionMenu(null);
    },
  });

  const handleKillConnection = (pid: number, username?: string) => {
    const confirmed = window.confirm(
      `Are you sure you want to terminate connection ${pid}${username ? ` (user: ${username})` : ''}?`
    );
    if (confirmed) {
      killConnectionMutation.mutate(pid);
    }
  };

  // Sort connections
  const connections = useMemo(() => {
    if (!sortField) return rawConnections;
    
    const sorted = [...rawConnections].sort((a, b) => {
      let aValue: any;
      let bValue: any;
      
      switch (sortField) {
        case 'hostname':
        case 'client':
          aValue = (a.client_addr || a.client_address || '').toLowerCase();
          bValue = (b.client_addr || b.client_address || '').toLowerCase();
          break;
        case 'schema':
          aValue = (a.database || a.datname || '').toLowerCase();
          bValue = (b.database || b.datname || '').toLowerCase();
          break;
        case 'user':
          aValue = (a.username || a.usename || '').toLowerCase();
          bValue = (b.username || b.usename || '').toLowerCase();
          break;
        case 'time':
          aValue = a.query_duration_seconds || a.query_duration || a.duration_seconds || 0;
          bValue = b.query_duration_seconds || b.query_duration || b.duration_seconds || 0;
          break;
        case 'state':
          aValue = (a.state || a.status || '').toLowerCase();
          bValue = (b.state || b.status || '').toLowerCase();
          break;
        default:
          return 0;
      }
      
      if (aValue < bValue) return sortDirection === 'asc' ? -1 : 1;
      if (aValue > bValue) return sortDirection === 'asc' ? 1 : -1;
      return 0;
    });
    
    return sorted;
  }, [rawConnections, sortField, sortDirection]);

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDirection(sortDirection === 'asc' ? 'desc' : 'asc');
    } else {
      setSortField(field);
      setSortDirection('asc');
    }
  };

  const SortIcon = ({ field }: { field: SortField }) => {
    if (sortField !== field) {
      return <ArrowUp className="h-3 w-3 opacity-30" />;
    }
    return sortDirection === 'asc' ? (
      <ArrowUp className="h-3 w-3" />
    ) : (
      <ArrowDown className="h-3 w-3" />
    );
  };

  return (
    <div className="space-y-3 w-full min-w-0">
      {/* Controls */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <select
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg dark:bg-neutral-800 dark:border-neutral-700 dark:text-white"
          >
            <option value="all">All</option>
            <option value="active">Active</option>
            <option value="idle">Idle</option>
          </select>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-sm text-gray-600 dark:text-neutral-400">{refreshInterval} sec</span>
          <button
            onClick={() => refetch()}
            className="p-2 rounded hover:bg-gray-100 dark:hover:bg-neutral-800"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-lg border border-gray-200 dark:bg-neutral-900 dark:border-neutral-800 overflow-hidden w-full min-w-0">
        {isLoading ? (
          <div className="flex items-center justify-center h-64">
            <Loader2 className="h-6 w-6 animate-spin text-purple-600" />
          </div>
        ) : connectionsError ? (
          <div className="flex flex-col items-center justify-center h-64 text-gray-500 dark:text-neutral-400 p-4">
            <p className="text-sm font-medium mb-2">Failed to load connections</p>
            <p className="text-xs text-center">
              {connectionsError instanceof Error ? connectionsError.message : 'Unknown error'}
            </p>
          </div>
        ) : connections.length > 0 ? (
          <div className="overflow-x-auto w-full min-w-0">
            <table className="w-full table-auto min-w-full">
              <thead>
                <tr className="border-b border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-800">
                  <th 
                    className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('hostname')}
                  >
                    <div className="flex items-center gap-1">
                      Hostname
                      <SortIcon field="hostname" />
                    </div>
                  </th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">ID</th>
                  <th 
                    className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('schema')}
                  >
                    <div className="flex items-center gap-1">
                      Schema
                      <SortIcon field="schema" />
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('user')}
                  >
                    <div className="flex items-center gap-1">
                      User
                      <SortIcon field="user" />
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('time')}
                  >
                    <div className="flex items-center gap-1">
                      Time (s)
                      <SortIcon field="time" />
                    </div>
                  </th>
                  <th 
                    className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('client')}
                  >
                    <div className="flex items-center gap-1">
                      Client
                      <SortIcon field="client" />
                    </div>
                  </th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Info</th>
                  <th 
                    className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300 cursor-pointer hover:bg-gray-100 dark:hover:bg-neutral-700 select-none"
                    onClick={() => handleSort('state')}
                  >
                    <div className="flex items-center gap-1">
                      State
                      <SortIcon field="state" />
                    </div>
                  </th>
                  <th className="text-left py-3 px-4 font-semibold text-sm text-gray-700 dark:text-neutral-300">Actions</th>
                </tr>
              </thead>
              <tbody>
                {connections.map((conn: any, index: number) => {
                  // Map fields from API response to display format
                  const pid = conn.pid || conn.process_id;
                  const clientAddr = conn.client_addr || conn.client_address || '—';
                  const database = conn.database || conn.datname || '—';
                  const username = conn.username || conn.usename || '—';
                  const state = conn.state || conn.status || '—';
                  const query = conn.query || conn.current_query || conn.query_text || '—';
                  const queryDuration = conn.query_duration_seconds || conn.query_duration || conn.duration_seconds || null;
                  
                  return (
                    <tr key={pid || index} className="border-b border-gray-100 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800">
                      <td className="py-3 px-4 text-sm text-gray-900 dark:text-white">{clientAddr}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{pid || '—'}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{database}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{username}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        {queryDuration ? queryDuration.toFixed(3) : '—'}
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">{clientAddr}</td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400 max-w-md truncate" title={query}>
                        {query}
                      </td>
                      <td className="py-3 px-4 text-sm text-gray-600 dark:text-neutral-400">
                        <span className={`px-2 py-1 rounded text-xs ${
                          state === 'active' 
                            ? 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400'
                            : state === 'idle in transaction'
                            ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400'
                            : 'bg-gray-100 text-gray-800 dark:bg-gray-900/30 dark:text-gray-400'
                        }`}>
                          {state}
                        </span>
                      </td>
                      <td className="py-3 px-4 relative">
                        <button 
                          className="p-1 rounded hover:bg-gray-200 dark:hover:bg-neutral-700"
                          onClick={() => setOpenActionMenu(openActionMenu === pid ? null : pid)}
                        >
                          <MoreVertical className="h-4 w-4 text-gray-500 dark:text-neutral-400" />
                        </button>
                        
                        {openActionMenu === pid && (
                          <>
                            <div 
                              className="fixed inset-0 z-10" 
                              onClick={() => setOpenActionMenu(null)}
                            />
                            <div className="absolute right-0 mt-1 z-20 w-48 bg-white dark:bg-neutral-800 rounded-lg shadow-lg border border-gray-200 dark:border-neutral-700 py-1">
                              <button
                                onClick={() => {
                                  handleKillConnection(pid, username);
                                }}
                                disabled={killConnectionMutation.isPending}
                                className="w-full text-left px-4 py-2 text-sm text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-900/20 flex items-center gap-2 disabled:opacity-50"
                              >
                                {killConnectionMutation.isPending ? (
                                  <Loader2 className="h-4 w-4 animate-spin" />
                                ) : (
                                  <Trash2 className="h-4 w-4" />
                                )}
                                Terminate Connection
                              </button>
                            </div>
                          </>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="flex items-center justify-center h-64 text-gray-500 dark:text-neutral-400">
            No connections
          </div>
        )}
      </div>
    </div>
  );
}





