"use client";

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Bell, BellRing, Webhook, Plus, Trash2, Settings, RefreshCw,
  AlertTriangle, AlertCircle, Info, CheckCircle2, XCircle,
  Send, Clock, ExternalLink, Edit2, ToggleLeft, ToggleRight,
  Slack, MessageSquare, Mail, Globe, Zap, Server
} from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'react-toastify';

interface AlertsWebhooksPanelProps {
  clusterId?: string;
  projectId?: string;
  engine?: string;
}

type MetricOption = { value: string; label: string };

const HOST_METRICS: MetricOption[] = [
  { value: 'cpu_usage', label: 'CPU usage (%)' },
  { value: 'memory_usage', label: 'Memory usage (%)' },
  { value: 'disk_usage', label: 'Disk usage (%)' },
  { value: 'swap_mb', label: 'Swap used (MB)' },
];

function metricsForEngine(engine?: string): MetricOption[] {
  const name = (engine || '').toLowerCase();
  if (name.includes('mongo')) {
    return [
      ...HOST_METRICS,
      { value: 'mongodb_connections', label: 'Connection use (%)' },
      { value: 'mongodb_wiredtiger_cache', label: 'WiredTiger cache (%)' },
      { value: 'mongodb_replication_lag', label: 'Replication lag (seconds)' },
      { value: 'mongodb_queued_ops', label: 'Queued operations' },
    ];
  }
  if (name === 'clickhouse') {
    return [
      ...HOST_METRICS,
      { value: 'clickhouse_connections', label: 'TCP connections' },
      { value: 'clickhouse_replication_lag', label: 'Replica delay (seconds)' },
    ];
  }
  if (name.includes('mysql') || name.includes('mariadb') || name.includes('percona')) {
    return [
      ...HOST_METRICS,
      { value: 'mysql_up', label: 'MySQL up (1=up, 0=down)' },
      { value: 'mysql_galera_wsrep_ready', label: 'Galera wsrep_ready (1=ready)' },
      { value: 'mysql_galera_local_state', label: 'Galera local state (4=Synced)' },
      { value: 'mysql_galera_cluster_size', label: 'Galera cluster size' },
      { value: 'mysql_connections', label: 'Connection use (%)' },
      { value: 'mysql_replication_lag', label: 'Replication lag (seconds)' },
      { value: 'mysql_slow_queries', label: 'Slow queries per second' },
      { value: 'mysql_buffer_pool_hit', label: 'InnoDB buffer pool hit (%)' },
      { value: 'mysql_deadlocks', label: 'Deadlocks per second' },
      { value: 'mysql_aborted_connects', label: 'Aborted connections per second' },
    ];
  }
  if (name.includes('redis') || name.includes('valkey')) {
    return [
      ...HOST_METRICS,
      { value: 'redis_memory', label: 'Memory use of maxmemory (%)' },
      { value: 'redis_clients', label: 'Client use of maxclients (%)' },
      { value: 'redis_evicted_keys', label: 'Evicted keys per second' },
      { value: 'redis_rejected_connections', label: 'Rejected connections per second' },
      { value: 'redis_fragmentation', label: 'Memory fragmentation ratio' },
      { value: 'redis_hit_ratio', label: 'Keyspace hit ratio (%)' },
      { value: 'redis_replica_lag', label: 'Replica lag (seconds)' },
    ];
  }
  if (name.startsWith('postgres') || name === 'timescaledb' || name === 'pgedge' || name === '') {
    return [
      { value: 'cpu_usage', label: 'CPU usage (%)' },
      { value: 'memory_usage', label: 'Memory usage (%)' },
      { value: 'freeable_memory_mb', label: 'Freeable memory (MB)' },
      { value: 'disk_usage', label: 'Disk usage (%)' },
      { value: 'free_local_storage_gb', label: 'Free local storage (GB)' },
      { value: 'swap_mb', label: 'Swap used (MB)' },
      { value: 'disk_queue_depth', label: 'Disk queue depth' },
      { value: 'connections', label: 'Connections' },
      { value: 'active_connections', label: 'Active connections' },
      { value: 'replication_lag', label: 'Replication lag (seconds)' },
      { value: 'transaction_rate', label: 'Commits per second' },
      { value: 'cache_hit_ratio', label: 'Cache hit ratio (%)' },
      { value: 'deadlocks', label: 'Deadlocks' },
      { value: 'read_latency_ms', label: 'Read latency (ms)' },
      { value: 'write_latency_ms', label: 'Write latency (ms)' },
      { value: 'commit_latency_ms', label: 'Commit latency (ms)' },
      { value: 'transaction_id_age', label: 'Transaction ID age' },
      { value: 'temp_files', label: 'Temp files rate' },
      { value: 'locks_waiting', label: 'Lock waits' },
    ];
  }
  return HOST_METRICS;
}

interface AlertRule {
  id: string;
  cluster_id?: string;
  name: string;
  description?: string;
  metric: string;
  condition: string;
  threshold: number;
  duration_seconds: number;
  severity: string;
  enabled: boolean;
  labels: Record<string, any>;
  created_at?: string;
}

interface WebhookEndpoint {
  id: string;
  project_id?: string;
  name: string;
  endpoint_type: string;
  url: string;
  auth_type?: string;
  enabled: boolean;
  events: string[];
  retry_count: number;
  timeout_seconds: number;
  created_at?: string;
}

interface AlertInstance {
  id: string;
  rule_id: string;
  rule_name: string;
  cluster_id?: string;
  node_id?: string;
  instance?: string;  // e.g., "10.10.0.210:9100"
  node?: {
    id: string;
    ip: string;
    hostname?: string;
    role?: string;
  };
  status: string;
  severity: string;
  metric: string;
  current_value?: number;
  threshold?: number;
  message?: string;
  fired_at?: string;
  resolved_at?: string;
  acknowledged_at?: string;
  acknowledged_by?: string;
}

export function AlertsWebhooksPanel({ clusterId, projectId, engine }: AlertsWebhooksPanelProps) {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'rules' | 'webhooks' | 'alerts'>('alerts');
  const [showRuleModal, setShowRuleModal] = useState(false);
  const [showWebhookModal, setShowWebhookModal] = useState(false);
  const [editingRule, setEditingRule] = useState<AlertRule | null>(null);
  const [editingWebhook, setEditingWebhook] = useState<WebhookEndpoint | null>(null);

  // Fetch alert rules
  const { data: rulesData, isLoading: rulesLoading } = useQuery({
    queryKey: ['alert-rules', clusterId],
    queryFn: async () => {
      const params = clusterId ? `?cluster_id=${clusterId}` : '';
      const res = await api.get(`/alerts/rules${params}`);
      return res.data;
    },
  });

  // Fetch webhooks
  const { data: webhooksData, isLoading: webhooksLoading } = useQuery({
    queryKey: ['webhooks', projectId],
    queryFn: async () => {
      const params = projectId ? `?project_id=${projectId}` : '';
      const res = await api.get(`/alerts/webhooks${params}`);
      return res.data;
    },
  });

  // Fetch alert instances
  const { data: alertsData, isLoading: alertsLoading, refetch: refetchAlerts } = useQuery({
    queryKey: ['alert-instances', clusterId],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (clusterId) {
        params.append('cluster_id', clusterId);
      }
      params.append('limit', '50');
      const res = await api.get(`/alerts/instances?${params.toString()}`);
      return res.data;
    },
    refetchInterval: 30000, // Refetch every 30 seconds
  });

  // Create/Update alert rule
  const saveRuleMutation = useMutation({
    mutationFn: async (rule: Partial<AlertRule>) => {
      if (editingRule) {
        const res = await api.put(`/alerts/rules/${editingRule.id}`, rule);
        return res.data;
      } else {
        const res = await api.post('/alerts/rules', { ...rule, cluster_id: clusterId });
        return res.data;
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['alert-rules'] });
      setShowRuleModal(false);
      setEditingRule(null);
      toast.success(editingRule ? 'Alert rule updated' : 'Alert rule created');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to save alert rule');
    },
  });

  // Delete alert rule
  const deleteRuleMutation = useMutation({
    mutationFn: async (ruleId: string) => {
      const res = await api.delete(`/alerts/rules/${ruleId}`);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['alert-rules'] });
      toast.success('Alert rule deleted');
    },
  });

  // Create/Update webhook
  const saveWebhookMutation = useMutation({
    mutationFn: async (webhook: Partial<WebhookEndpoint>) => {
      if (editingWebhook) {
        const res = await api.put(`/alerts/webhooks/${editingWebhook.id}`, webhook);
        return res.data;
      } else {
        const res = await api.post('/alerts/webhooks', { ...webhook, project_id: projectId });
        return res.data;
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['webhooks'] });
      setShowWebhookModal(false);
      setEditingWebhook(null);
      toast.success(editingWebhook ? 'Webhook updated' : 'Webhook created');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to save webhook');
    },
  });

  // Delete webhook
  const deleteWebhookMutation = useMutation({
    mutationFn: async (webhookId: string) => {
      const res = await api.delete(`/alerts/webhooks/${webhookId}`);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['webhooks'] });
      toast.success('Webhook deleted');
    },
  });

  // Test webhook
  const testWebhookMutation = useMutation({
    mutationFn: async (webhookId: string) => {
      const res = await api.post(`/alerts/webhooks/${webhookId}/test`, {
        message: 'Test notification from MonitrixDB'
      });
      return res.data;
    },
    onSuccess: (data) => {
      if (data.success) {
        toast.success('Test notification sent successfully');
      } else {
        toast.error(`Test failed: ${data.message}`);
      }
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to send test notification');
    },
  });

  const resolveAcknowledgedBy = async (): Promise<string> => {
    try {
      if (typeof window !== 'undefined') {
        const cached = localStorage.getItem('username')?.trim();
        if (cached) return cached;
        const token = localStorage.getItem('token');
        if (token) {
          const me = await fetch('/api/auth/me', {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (me.ok) {
            const data = await me.json();
            const name = (data?.username || data?.email || '').trim();
            if (name) {
              localStorage.setItem('username', name);
              return name;
            }
          }
        }
      }
    } catch {
      // fall through
    }
    return 'admin';
  };

  // Acknowledge alert (no window.prompt — often blocked / cancelled silently)
  const acknowledgeAlertMutation = useMutation({
    mutationFn: async (alertId: string) => {
      const by = await resolveAcknowledgedBy();
      const res = await api.post(`/alerts/instances/${alertId}/acknowledge`, {
        acknowledged_by: by,
      });
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['alert-instances'] });
      refetchAlerts();
      toast.success('Alert acknowledged');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || err.message || 'Failed to acknowledge alert');
    },
  });

  // Resolve alert
  const resolveAlertMutation = useMutation({
    mutationFn: async (alertId: string) => {
      const res = await api.post(`/alerts/instances/${alertId}/resolve`);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['alert-instances'] });
      refetchAlerts();
      toast.success('Alert resolved');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || err.message || 'Failed to resolve alert');
    },
  });

  // Manual trigger alert check
  const checkAlertsMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch('/api/alerts/check', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cluster_id: clusterId }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || 'Failed to check alerts');
      }
      return res.json();
    },
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['alert-instances'] });
      queryClient.invalidateQueries({ queryKey: ['alert-rules'] });
      const fired = data.alerts_fired || 0;
      const checked = data.rules_checked || 0;
      toast.success(`Alert check completed: ${checked} rules checked, ${fired} alerts fired`);
    },
    onError: (err: any) => {
      toast.error(err.message || 'Failed to check alerts');
    },
  });

  const rules = rulesData?.rules || [];
  const webhooks = webhooksData?.webhooks || [];
  const alerts = alertsData?.alerts || [];

  const firingAlerts = alerts.filter((a: AlertInstance) => a.status === 'firing');

  const getSeverityColor = (severity: string) => {
    switch (severity) {
      case 'critical': return 'text-red-500 bg-red-100 dark:bg-red-900/30';
      case 'warning': return 'text-amber-500 bg-amber-100 dark:bg-amber-900/30';
      case 'info': return 'text-blue-500 bg-blue-100 dark:bg-blue-900/30';
      default: return 'text-gray-500 bg-gray-100 dark:bg-gray-900/30';
    }
  };

  const getSeverityIcon = (severity: string) => {
    switch (severity) {
      case 'critical': return <AlertCircle className="h-4 w-4" />;
      case 'warning': return <AlertTriangle className="h-4 w-4" />;
      case 'info': return <Info className="h-4 w-4" />;
      default: return <Bell className="h-4 w-4" />;
    }
  };

  const getWebhookIcon = (type: string) => {
    switch (type) {
      case 'slack': return <Slack className="h-4 w-4" />;
      case 'teams': return <MessageSquare className="h-4 w-4" />;
      case 'email': return <Mail className="h-4 w-4" />;
      case 'pagerduty': return <Zap className="h-4 w-4" />;
      default: return <Globe className="h-4 w-4" />;
    }
  };

  return (
    <div className="space-y-6">
      {/* Firing Alerts Summary */}
      {firingAlerts.length > 0 && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <BellRing className="h-5 w-5 text-red-500 animate-pulse" />
              <span className="font-medium text-red-700 dark:text-red-300">
                {firingAlerts.length} Active Alert{firingAlerts.length > 1 ? 's' : ''}
              </span>
            </div>
            <button
              onClick={() => setActiveTab('alerts')}
              className="text-sm text-red-600 hover:text-red-700 dark:text-red-400"
            >
              View All →
            </button>
          </div>
        </div>
      )}

      {/* Tabs */}
      <div className="flex border-b border-gray-200 dark:border-neutral-700">
        {[
          { id: 'alerts', label: 'Active Alerts', icon: BellRing, count: firingAlerts.length },
          { id: 'rules', label: 'Alert Rules', icon: Bell, count: rules.length },
          { id: 'webhooks', label: 'Webhooks', icon: Webhook, count: webhooks.length },
        ].map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id as any)}
            className={clsx(
              "flex items-center gap-2 px-4 py-3 text-sm font-medium border-b-2 -mb-px transition-colors",
              activeTab === tab.id
                ? "border-blue-500 text-blue-600 dark:text-blue-400"
                : "border-transparent text-gray-500 hover:text-gray-700 dark:text-neutral-400"
            )}
          >
            <tab.icon className="h-4 w-4" />
            {tab.label}
            {tab.count > 0 && (
              <span className={clsx(
                "rounded-full px-2 py-0.5 text-xs",
                tab.id === 'alerts' && firingAlerts.length > 0
                  ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
                  : "bg-gray-100 text-gray-600 dark:bg-neutral-800 dark:text-neutral-400"
              )}>
                {tab.count}
              </span>
            )}
          </button>
        ))}
      </div>

      {/* Active Alerts Tab */}
      {activeTab === 'alerts' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center justify-between p-4 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="font-semibold text-gray-900 dark:text-white">Active Alerts</h3>
            <div className="flex items-center gap-2">
              <button
                onClick={() => checkAlertsMutation.mutate()}
                disabled={checkAlertsMutation.isPending}
                className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {checkAlertsMutation.isPending ? (
                  <RefreshCw className="h-4 w-4 animate-spin" />
                ) : (
                  <Zap className="h-4 w-4" />
                )}
                Check Now
              </button>
              <button
                onClick={() => refetchAlerts()}
                className="flex items-center gap-1 text-sm text-gray-500 hover:text-gray-700"
              >
                <RefreshCw className="h-4 w-4" />
                Refresh
              </button>
            </div>
          </div>

          {alertsLoading ? (
            <div className="flex items-center justify-center py-12">
              <RefreshCw className="h-6 w-6 animate-spin text-blue-500" />
            </div>
          ) : alerts.length > 0 ? (
            <div className="divide-y divide-gray-100 dark:divide-neutral-800">
              {alerts.map((alert: AlertInstance) => (
                <div key={alert.id} className="p-4 hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                  <div className="flex items-start justify-between">
                    <div className="flex items-start gap-3">
                      <div className={clsx("rounded-lg p-2", getSeverityColor(alert.severity))}>
                        {getSeverityIcon(alert.severity)}
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-gray-900 dark:text-white">
                            {alert.rule_name}
                          </span>
                          <span className={clsx(
                            "rounded-full px-2 py-0.5 text-xs font-medium",
                            alert.status === 'firing'
                              ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
                              : "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400"
                          )}>
                            {alert.status.toUpperCase()}
                          </span>
                        </div>
                        <p className="text-sm text-gray-600 dark:text-neutral-400 mt-1">
                          {alert.message}
                        </p>
                        <div className="flex items-center gap-4 mt-2 text-xs text-gray-500 flex-wrap">
                          {alert.node && (
                            <span className="flex items-center gap-1" title={`Node: ${alert.node.hostname || alert.node.ip} (${alert.node.role})`}>
                              <Server className="h-3 w-3" />
                              {alert.node.hostname || alert.node.ip}
                              {alert.node.role && (
                                <span className="px-1.5 py-0.5 rounded bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-300">
                                  {alert.node.role}
                                </span>
                              )}
                            </span>
                          )}
                          {!alert.node && alert.instance && (
                            <span className="flex items-center gap-1" title={`Instance: ${alert.instance}`}>
                              <Server className="h-3 w-3" />
                              {alert.instance}
                            </span>
                          )}
                          <span className="flex items-center gap-1">
                            <Clock className="h-3 w-3" />
                            {alert.fired_at ? new Date(alert.fired_at).toLocaleString() : 'N/A'}
                          </span>
                          {alert.acknowledged_at && (
                            <span className="flex items-center gap-1">
                              <CheckCircle2 className="h-3 w-3 text-emerald-500" />
                              Ack by {alert.acknowledged_by}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    {alert.status === 'firing' && (
                      <div className="flex items-center gap-2">
                        {!alert.acknowledged_at && (
                          <button
                            type="button"
                            disabled={acknowledgeAlertMutation.isPending}
                            onClick={() => acknowledgeAlertMutation.mutate(alert.id)}
                            className="rounded px-2 py-1 text-xs font-medium text-blue-600 hover:bg-blue-50 disabled:opacity-50 dark:hover:bg-blue-900/30"
                          >
                            {acknowledgeAlertMutation.isPending ? 'Acknowledging…' : 'Acknowledge'}
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={resolveAlertMutation.isPending}
                          onClick={() => resolveAlertMutation.mutate(alert.id)}
                          className="rounded px-2 py-1 text-xs font-medium text-emerald-600 hover:bg-emerald-50 disabled:opacity-50 dark:hover:bg-emerald-900/30"
                        >
                          {resolveAlertMutation.isPending ? 'Resolving…' : 'Resolve'}
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="py-12 text-center">
              <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-300" />
              <p className="mt-2 text-sm text-gray-500">No active alerts</p>
            </div>
          )}
        </div>
      )}

      {/* Alert Rules Tab */}
      {activeTab === 'rules' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center justify-between p-4 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="font-semibold text-gray-900 dark:text-white">Alert Rules</h3>
            <button
              onClick={() => {
                setEditingRule(null);
                setShowRuleModal(true);
              }}
              className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
            >
              <Plus className="h-4 w-4" />
              Add Rule
            </button>
          </div>

          {rulesLoading ? (
            <div className="flex items-center justify-center py-12">
              <RefreshCw className="h-6 w-6 animate-spin text-blue-500" />
            </div>
          ) : rules.length > 0 ? (
            <div className="divide-y divide-gray-100 dark:divide-neutral-800">
              {rules.map((rule: AlertRule) => (
                <div key={rule.id} className="p-4 hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-3">
                      <div className={clsx("rounded-lg p-2", getSeverityColor(rule.severity))}>
                        {getSeverityIcon(rule.severity)}
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-gray-900 dark:text-white">
                            {rule.name}
                          </span>
                          {!rule.enabled && (
                            <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-500 dark:bg-neutral-800">
                              Disabled
                            </span>
                          )}
                        </div>
                        <p className="text-sm text-gray-500 dark:text-neutral-400">
                          {rule.metric} {rule.condition} {rule.threshold} for {rule.duration_seconds}s
                        </p>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => {
                          setEditingRule(rule);
                          setShowRuleModal(true);
                        }}
                        className="rounded p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800"
                      >
                        <Edit2 className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => {
                          if (confirm('Delete this alert rule?')) {
                            deleteRuleMutation.mutate(rule.id);
                          }
                        }}
                        className="rounded p-1.5 text-gray-400 hover:bg-red-100 hover:text-red-600 dark:hover:bg-red-900/30"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="py-12 text-center">
              <Bell className="mx-auto h-12 w-12 text-gray-300" />
              <p className="mt-2 text-sm text-gray-500">No alert rules configured</p>
              <button
                onClick={() => setShowRuleModal(true)}
                className="mt-4 text-sm text-blue-600 hover:text-blue-700"
              >
                Create your first rule →
              </button>
            </div>
          )}
        </div>
      )}

      {/* Webhooks Tab */}
      {activeTab === 'webhooks' && (
        <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
          <div className="flex items-center justify-between p-4 border-b border-gray-200 dark:border-neutral-700">
            <h3 className="font-semibold text-gray-900 dark:text-white">Webhook Endpoints</h3>
            <button
              onClick={() => {
                setEditingWebhook(null);
                setShowWebhookModal(true);
              }}
              className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
            >
              <Plus className="h-4 w-4" />
              Add Webhook
            </button>
          </div>

          {webhooksLoading ? (
            <div className="flex items-center justify-center py-12">
              <RefreshCw className="h-6 w-6 animate-spin text-blue-500" />
            </div>
          ) : webhooks.length > 0 ? (
            <div className="divide-y divide-gray-100 dark:divide-neutral-800">
              {webhooks.map((webhook: WebhookEndpoint) => (
                <div key={webhook.id} className="p-4 hover:bg-gray-50 dark:hover:bg-neutral-800/50">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-3">
                      <div className="rounded-lg bg-gray-100 p-2 dark:bg-neutral-800">
                        {getWebhookIcon(webhook.endpoint_type)}
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-medium text-gray-900 dark:text-white">
                            {webhook.name}
                          </span>
                          <span className="rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600 dark:bg-neutral-800 dark:text-neutral-400">
                            {webhook.endpoint_type}
                          </span>
                          {!webhook.enabled && (
                            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">
                              Disabled
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-gray-500 dark:text-neutral-400 font-mono truncate max-w-md">
                          {webhook.url}
                        </p>
                        <div className="flex items-center gap-2 mt-1">
                          {webhook.events.map((event) => (
                            <span key={event} className="rounded bg-blue-50 px-1.5 py-0.5 text-xs text-blue-600 dark:bg-blue-900/30 dark:text-blue-400">
                              {event}
                            </span>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => testWebhookMutation.mutate(webhook.id)}
                        disabled={testWebhookMutation.isPending}
                        className="flex items-center gap-1 rounded px-2 py-1 text-xs font-medium text-blue-600 hover:bg-blue-50 dark:hover:bg-blue-900/30"
                      >
                        <Send className="h-3 w-3" />
                        Test
                      </button>
                      <button
                        onClick={() => {
                          setEditingWebhook(webhook);
                          setShowWebhookModal(true);
                        }}
                        className="rounded p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800"
                      >
                        <Edit2 className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => {
                          if (confirm('Delete this webhook?')) {
                            deleteWebhookMutation.mutate(webhook.id);
                          }
                        }}
                        className="rounded p-1.5 text-gray-400 hover:bg-red-100 hover:text-red-600 dark:hover:bg-red-900/30"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="py-12 text-center">
              <Webhook className="mx-auto h-12 w-12 text-gray-300" />
              <p className="mt-2 text-sm text-gray-500">No webhooks configured</p>
              <button
                onClick={() => setShowWebhookModal(true)}
                className="mt-4 text-sm text-blue-600 hover:text-blue-700"
              >
                Add your first webhook →
              </button>
            </div>
          )}
        </div>
      )}

      {/* Alert Rule Modal */}
      {showRuleModal && (
        <AlertRuleModal
          rule={editingRule}
          onClose={() => {
            setShowRuleModal(false);
            setEditingRule(null);
          }}
          onSave={(data) => saveRuleMutation.mutate(data)}
          isLoading={saveRuleMutation.isPending}
          engine={engine}
        />
      )}

      {/* Webhook Modal */}
      {showWebhookModal && (
        <WebhookModal
          webhook={editingWebhook}
          onClose={() => {
            setShowWebhookModal(false);
            setEditingWebhook(null);
          }}
          onSave={(data) => saveWebhookMutation.mutate(data)}
          isLoading={saveWebhookMutation.isPending}
        />
      )}
    </div>
  );
}

// Alert Rule Modal
function AlertRuleModal({
  rule,
  onClose,
  onSave,
  isLoading,
  engine,
}: {
  rule: AlertRule | null;
  onClose: () => void;
  onSave: (data: Partial<AlertRule>) => void;
  isLoading: boolean;
  engine?: string;
}) {
  const [formData, setFormData] = useState({
    name: rule?.name || '',
    description: rule?.description || '',
    metric: rule?.metric || 'cpu_usage',
    condition: rule?.condition || 'gt',
    threshold: rule?.threshold || 80,
    duration_seconds: rule?.duration_seconds || 60,
    severity: rule?.severity || 'warning',
    enabled: rule?.enabled ?? true,
  });

  const catalog = metricsForEngine(engine);
  const metrics = catalog.some((item) => item.value === formData.metric)
    ? catalog
    : [{ value: formData.metric, label: formData.metric }, ...catalog];

  const conditions = [
    { value: 'gt', label: 'Greater than (>)' },
    { value: 'gte', label: 'Greater or equal (>=)' },
    { value: 'lt', label: 'Less than (<)' },
    { value: 'lte', label: 'Less or equal (<=)' },
    { value: 'eq', label: 'Equal to (=)' },
  ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="w-full max-w-md rounded-xl bg-white p-6 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">
          {rule ? 'Edit Alert Rule' : 'Create Alert Rule'}
        </h3>

        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Name</label>
            <input
              type="text"
              value={formData.name}
              onChange={(e) => setFormData({ ...formData, name: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              placeholder="High CPU Usage"
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Metric</label>
              <select
                value={formData.metric}
                onChange={(e) => setFormData({ ...formData, metric: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                {metrics.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Condition</label>
              <select
                value={formData.condition}
                onChange={(e) => setFormData({ ...formData, condition: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                {conditions.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Threshold</label>
              <input
                type="number"
                value={formData.threshold}
                onChange={(e) => setFormData({ ...formData, threshold: parseFloat(e.target.value) })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Duration (seconds)</label>
              <input
                type="number"
                value={formData.duration_seconds}
                onChange={(e) => setFormData({ ...formData, duration_seconds: parseInt(e.target.value) })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              />
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Severity</label>
            <div className="mt-1 flex gap-2">
              {['info', 'warning', 'critical'].map((sev) => (
                <button
                  key={sev}
                  type="button"
                  onClick={() => setFormData({ ...formData, severity: sev })}
                  className={clsx(
                    "flex-1 rounded-lg border px-3 py-2 text-sm font-medium capitalize transition-colors",
                    formData.severity === sev
                      ? sev === 'critical' ? "border-red-500 bg-red-50 text-red-700" :
                        sev === 'warning' ? "border-amber-500 bg-amber-50 text-amber-700" :
                        "border-blue-500 bg-blue-50 text-blue-700"
                      : "border-gray-300 text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300"
                  )}
                >
                  {sev}
                </button>
              ))}
            </div>
          </div>

          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={formData.enabled}
              onChange={(e) => setFormData({ ...formData, enabled: e.target.checked })}
              className="rounded border-gray-300"
            />
            <span className="text-sm text-gray-700 dark:text-neutral-300">Enabled</span>
          </label>
        </div>

        <div className="flex justify-end gap-3 mt-6">
          <button onClick={onClose} className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800">
            Cancel
          </button>
          <button
            onClick={() => onSave(formData)}
            disabled={isLoading || !formData.name}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {isLoading && <RefreshCw className="h-4 w-4 animate-spin" />}
            {rule ? 'Update' : 'Create'}
          </button>
        </div>
      </div>
    </div>
  );
}

// Webhook Modal
function WebhookModal({
  webhook,
  onClose,
  onSave,
  isLoading
}: {
  webhook: WebhookEndpoint | null;
  onClose: () => void;
  onSave: (data: Partial<WebhookEndpoint>) => void;
  isLoading: boolean;
}) {
  const [formData, setFormData] = useState({
    name: webhook?.name || '',
    endpoint_type: webhook?.endpoint_type || 'slack',
    url: webhook?.url || '',
    auth_type: webhook?.auth_type || 'none',
    enabled: webhook?.enabled ?? true,
    events: webhook?.events || ['alert'],
    retry_count: webhook?.retry_count || 3,
    timeout_seconds: webhook?.timeout_seconds || 30,
  });

  const endpointTypes = [
    { value: 'slack', label: 'Slack' },
    { value: 'teams', label: 'Microsoft Teams' },
    { value: 'discord', label: 'Discord' },
    { value: 'pagerduty', label: 'PagerDuty' },
    { value: 'email', label: 'Email' },
    { value: 'generic', label: 'Generic HTTP' },
  ];

  const eventTypes = ['alert', 'backup', 'failover', 'maintenance'];

  const toggleEvent = (event: string) => {
    if (formData.events.includes(event)) {
      setFormData({ ...formData, events: formData.events.filter(e => e !== event) });
    } else {
      setFormData({ ...formData, events: [...formData.events, event] });
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="w-full max-w-md rounded-xl bg-white p-6 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">
          {webhook ? 'Edit Webhook' : 'Create Webhook'}
        </h3>

        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Name</label>
            <input
              type="text"
              value={formData.name}
              onChange={(e) => setFormData({ ...formData, name: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              placeholder="My Slack Webhook"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Type</label>
            <select
              value={formData.endpoint_type}
              onChange={(e) => setFormData({ ...formData, endpoint_type: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            >
              {endpointTypes.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Webhook URL</label>
            <input
              type="url"
              value={formData.url}
              onChange={(e) => setFormData({ ...formData, url: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              placeholder="https://hooks.slack.com/services/..."
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">Events</label>
            <div className="flex flex-wrap gap-2">
              {eventTypes.map((event) => (
                <button
                  key={event}
                  type="button"
                  onClick={() => toggleEvent(event)}
                  className={clsx(
                    "rounded-lg border px-3 py-1.5 text-sm font-medium capitalize transition-colors",
                    formData.events.includes(event)
                      ? "border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400"
                      : "border-gray-300 text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300"
                  )}
                >
                  {event}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Retry Count</label>
              <input
                type="number"
                value={formData.retry_count}
                onChange={(e) => setFormData({ ...formData, retry_count: parseInt(e.target.value) })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                min={0}
                max={10}
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">Timeout (seconds)</label>
              <input
                type="number"
                value={formData.timeout_seconds}
                onChange={(e) => setFormData({ ...formData, timeout_seconds: parseInt(e.target.value) })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                min={5}
                max={120}
              />
            </div>
          </div>

          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={formData.enabled}
              onChange={(e) => setFormData({ ...formData, enabled: e.target.checked })}
              className="rounded border-gray-300"
            />
            <span className="text-sm text-gray-700 dark:text-neutral-300">Enabled</span>
          </label>
        </div>

        <div className="flex justify-end gap-3 mt-6">
          <button onClick={onClose} className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800">
            Cancel
          </button>
          <button
            onClick={() => onSave(formData)}
            disabled={isLoading || !formData.name || !formData.url}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {isLoading && <RefreshCw className="h-4 w-4 animate-spin" />}
            {webhook ? 'Update' : 'Create'}
          </button>
        </div>
      </div>
    </div>
  );
}






