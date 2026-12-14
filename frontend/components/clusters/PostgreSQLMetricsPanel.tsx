"use client";
import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { PostgreSQLOverviewPanel } from './PostgreSQLOverviewPanel';

interface PostgreSQLInstance {
  instance: string;
  status: 'running' | 'stopped' | 'warning';
  tps: number;
  selectPerSec: number;
  insertPerSec: number;
  updatePerSec: number;
  deletePerSec: number;
  slowQueriesPerSec: number;
  connections: number;
  activeConnections: number;
  cacheHitRatio: number;
}

interface PostgreSQLMetricsPanelProps {
  clusterId: string;
  nodes: Array<{
    id: string;
    ip: string;
    hostname?: string;
    status?: string;
    state?: string;
    port?: number;
    role?: string;
    statusCategory?: string;
  }>;
}

export function PostgreSQLMetricsPanel({ clusterId, nodes }: PostgreSQLMetricsPanelProps) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['postgresql-metrics', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/metrics/postgresql`);
      if (!response.ok) throw new Error('Failed to fetch metrics');
      return response.json();
    },
    refetchInterval: 15000, // Refresh every 15 seconds
    retry: 2,
  });

  // Jika ada data dari API, gunakan itu. Jika tidak, buat instance dari nodes
  const instanceMap = new Map<string, PostgreSQLInstance>();

  if (data?.instances && data.instances.length > 0) {
    data.instances.forEach((inst: any) => {
      const key = inst.instance || inst.ip || inst.host;
      if (!key) return;
      instanceMap.set(key, {
        instance: inst.instance || key,
        status: (inst.status || 'stopped') as PostgreSQLInstance['status'],
        tps: inst.tps || 0,
        selectPerSec: inst.selectPerSec || 0,
        insertPerSec: inst.insertPerSec || 0,
        updatePerSec: inst.updatePerSec || 0,
        deletePerSec: inst.deletePerSec || 0,
        slowQueriesPerSec: inst.slowQueriesPerSec || 0,
        connections: inst.connections || 0,
        activeConnections: inst.activeConnections || 0,
        cacheHitRatio: inst.cacheHitRatio || 0,
      });
    });
  }

  nodes.forEach((node) => {
    const port = node.port || 5432;
    const key = `${node.ip || node.hostname}:${port}`;
    const displayName = node.hostname ? `${node.hostname} (${node.ip})` : `${node.ip}:${port}`;
    const nodeStatus = (node.status || node.state || '').toString().toLowerCase();
    const statusCategory = node.statusCategory || (['ready', 'running', 'online', 'healthy'].includes(nodeStatus) ? 'operational' : 'failed');
    const fallbackStatus: PostgreSQLInstance['status'] =
      statusCategory === 'operational' ? 'warning' : 'stopped';

    if (instanceMap.has(key)) {
      const existing = instanceMap.get(key)!;
      if (!existing.instance || existing.instance === key) {
        existing.instance = displayName;
      }
      if (!existing.status) {
        existing.status = fallbackStatus;
      }
      instanceMap.set(key, existing);
    } else {
      instanceMap.set(key, {
        instance: displayName,
        status: fallbackStatus,
        tps: 0,
        selectPerSec: 0,
        insertPerSec: 0,
        updatePerSec: 0,
        deletePerSec: 0,
        slowQueriesPerSec: 0,
        connections: 0,
        activeConnections: 0,
        cacheHitRatio: 0,
      });
    }
  });

  const instances = Array.from(instanceMap.values());

  return <PostgreSQLOverviewPanel instances={instances} />;
}

