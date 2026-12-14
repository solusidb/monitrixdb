"use client";

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { 
  Shield, RefreshCw, Loader2, AlertCircle, FileText,
  AlertTriangle, CheckCircle2, Clock, Search, Filter,
  Download, Calendar, TrendingUp, Users, Lock, Database, Settings
} from 'lucide-react';
import { toast } from 'react-toastify';

interface SecurityAuditPanelProps {
  clusterId: string;
}

interface SecurityEvent {
  id: string;
  action: string;
  user_id: string | null;
  username: string | null;
  ip_address: string | null;
  timestamp: string;
  status: string;
  details: Record<string, any>;
  risk_level: string;
}

interface SecurityAuditSummary {
  total_events: number;
  failed_logins: number;
  permission_changes: number;
  data_access_events: number;
  configuration_changes: number;
  high_risk_events: number;
  time_range: {
    start: string;
    end: string;
  };
}

interface ComplianceReport {
  cluster_id: string;
  report_type: string;
  period_start: string;
  period_end: string;
  total_events: number;
  security_events: SecurityEvent[];
  summary: SecurityAuditSummary;
  compliance_status: string;
  issues: string[];
}

export function SecurityAuditPanel({ clusterId }: SecurityAuditPanelProps) {
  const [activeView, setActiveView] = useState<'logs' | 'summary' | 'compliance'>('logs');
  const [searchTerm, setSearchTerm] = useState('');
  const [riskLevelFilter, setRiskLevelFilter] = useState<string>('all');
  const [actionFilter, setActionFilter] = useState<string>('all');
  const [reportType, setReportType] = useState<string>('monthly');

  const { data: auditLogsData, isLoading: logsLoading, refetch: refetchLogs } = useQuery<{
    cluster_id: string;
    events: SecurityEvent[];
    total: number;
    limit: number;
    offset: number;
  }>({
    queryKey: ['security-audit-logs', clusterId, riskLevelFilter, actionFilter],
    queryFn: async () => {
      let url = `/api/clusters/${clusterId}/security/audit-logs?limit=50&offset=0`;
      if (riskLevelFilter !== 'all') {
        url += `&risk_level=${riskLevelFilter}`;
      }
      if (actionFilter !== 'all') {
        url += `&action=${encodeURIComponent(actionFilter)}`;
      }
      const response = await fetch(url);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch security audit logs');
      }
      return response.json();
    },
    enabled: activeView === 'logs',
  });

  const { data: summaryData, isLoading: summaryLoading, refetch: refetchSummary } = useQuery<SecurityAuditSummary>({
    queryKey: ['security-audit-summary', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/security/audit-summary?days=30`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch security audit summary');
      }
      return response.json();
    },
    enabled: activeView === 'summary',
  });

  const { data: complianceData, isLoading: complianceLoading, refetch: refetchCompliance } = useQuery<ComplianceReport>({
    queryKey: ['security-compliance-report', clusterId, reportType],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/security/compliance-report?report_type=${reportType}`);
      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to fetch compliance report');
      }
      return response.json();
    },
    enabled: activeView === 'compliance',
  });

  const filteredEvents = auditLogsData?.events.filter(event => {
    if (searchTerm) {
      const searchLower = searchTerm.toLowerCase();
      return (
        event.action.toLowerCase().includes(searchLower) ||
        event.username?.toLowerCase().includes(searchLower) ||
        event.ip_address?.toLowerCase().includes(searchLower) ||
        JSON.stringify(event.details).toLowerCase().includes(searchLower)
      );
    }
    return true;
  }) || [];

  const getRiskLevelColor = (riskLevel: string) => {
    switch (riskLevel) {
      case 'high':
        return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400';
      case 'medium':
        return 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400';
      default:
        return 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400';
    }
  };

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'success':
        return 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400';
      case 'failure':
      case 'error':
        return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400';
      default:
        return 'bg-gray-100 text-gray-700 dark:bg-neutral-800 dark:text-neutral-400';
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Security Audit Logging</h3>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Monitor security events, access patterns, and compliance
          </p>
        </div>
        <button
          onClick={() => {
            if (activeView === 'logs') refetchLogs();
            else if (activeView === 'summary') refetchSummary();
            else refetchCompliance();
          }}
          className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {/* View Toggle */}
      <div className="flex gap-2 border-b border-gray-200 dark:border-neutral-700">
        <button
          onClick={() => setActiveView('logs')}
          className={`flex items-center gap-2 border-b-2 px-4 py-2 text-sm font-medium transition ${
            activeView === 'logs'
              ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
              : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
          }`}
        >
          <FileText className="h-4 w-4" />
          Audit Logs
        </button>
        <button
          onClick={() => setActiveView('summary')}
          className={`flex items-center gap-2 border-b-2 px-4 py-2 text-sm font-medium transition ${
            activeView === 'summary'
              ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
              : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
          }`}
        >
          <TrendingUp className="h-4 w-4" />
          Summary
        </button>
        <button
          onClick={() => setActiveView('compliance')}
          className={`flex items-center gap-2 border-b-2 px-4 py-2 text-sm font-medium transition ${
            activeView === 'compliance'
              ? 'border-blue-500 text-blue-600 dark:border-blue-400 dark:text-blue-400'
              : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-neutral-400 dark:hover:text-neutral-300'
          }`}
        >
          <Shield className="h-4 w-4" />
          Compliance
        </button>
      </div>

      {/* Audit Logs View */}
      {activeView === 'logs' && (
        <div className="space-y-4">
          {/* Filters */}
          <div className="flex items-center gap-4">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
              <input
                type="text"
                placeholder="Search events..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="w-full rounded-md border border-gray-300 bg-white pl-10 pr-4 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
              />
            </div>
            <select
              value={riskLevelFilter}
              onChange={(e) => setRiskLevelFilter(e.target.value)}
              className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
            >
              <option value="all">All Risk Levels</option>
              <option value="high">High Risk</option>
              <option value="medium">Medium Risk</option>
              <option value="low">Low Risk</option>
            </select>
            <select
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
              className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
            >
              <option value="all">All Actions</option>
              <option value="login">Login</option>
              <option value="failed_login">Failed Login</option>
              <option value="create_user">Create User</option>
              <option value="delete_user">Delete User</option>
              <option value="grant_permission">Grant Permission</option>
              <option value="revoke_permission">Revoke Permission</option>
            </select>
          </div>

          {logsLoading ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : filteredEvents.length > 0 ? (
            <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
              <div className="overflow-x-auto">
                <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                  <thead className="bg-gray-50 dark:bg-neutral-800">
                    <tr>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        Timestamp
                      </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        Action
                      </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        User
                      </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        IP Address
                      </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        Status
                      </th>
                      <th className="px-4 py-3 text-left text-xs font-medium uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                        Risk Level
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                    {filteredEvents.map((event) => (
                      <tr key={event.id} className="hover:bg-gray-50 dark:hover:bg-neutral-800">
                        <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                          {new Date(event.timestamp).toLocaleString()}
                        </td>
                        <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                          {event.action}
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                          {event.username || event.user_id || '-'}
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-600 dark:text-neutral-300">
                          {event.ip_address || '-'}
                        </td>
                        <td className="px-4 py-3">
                          <span className={`rounded-full px-2 py-1 text-xs font-medium ${getStatusColor(event.status)}`}>
                            {event.status}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <span className={`rounded-full px-2 py-1 text-xs font-medium ${getRiskLevelColor(event.risk_level)}`}>
                            {event.risk_level}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <div className="rounded-lg border border-gray-200 bg-white p-8 text-center dark:border-neutral-700 dark:bg-neutral-800">
              <FileText className="mx-auto h-12 w-12 text-gray-300 dark:text-neutral-600" />
              <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">No security events found</p>
            </div>
          )}
        </div>
      )}

      {/* Summary View */}
      {activeView === 'summary' && (
        <div className="space-y-4">
          {summaryLoading ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : summaryData ? (
            <>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-2">
                    <FileText className="h-5 w-5 text-blue-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Total Events</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {summaryData.total_events}
                      </p>
                    </div>
                  </div>
                </div>
                <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
                  <div className="flex items-center gap-2">
                    <AlertTriangle className="h-5 w-5 text-red-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Failed Logins</p>
                      <p className="text-2xl font-bold text-red-600 dark:text-red-400">
                        {summaryData.failed_logins}
                      </p>
                    </div>
                  </div>
                </div>
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-900 dark:bg-amber-950/20">
                  <div className="flex items-center gap-2">
                    <Lock className="h-5 w-5 text-amber-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Permission Changes</p>
                      <p className="text-2xl font-bold text-amber-600 dark:text-amber-400">
                        {summaryData.permission_changes}
                      </p>
                    </div>
                  </div>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-2">
                    <Database className="h-5 w-5 text-purple-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Data Access Events</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {summaryData.data_access_events}
                      </p>
                    </div>
                  </div>
                </div>
                <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                  <div className="flex items-center gap-2">
                    <Settings className="h-5 w-5 text-green-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">Config Changes</p>
                      <p className="text-2xl font-bold text-gray-900 dark:text-white">
                        {summaryData.configuration_changes}
                      </p>
                    </div>
                  </div>
                </div>
                <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20">
                  <div className="flex items-center gap-2">
                    <AlertCircle className="h-5 w-5 text-red-500" />
                    <div>
                      <p className="text-sm text-gray-600 dark:text-neutral-400">High Risk Events</p>
                      <p className="text-2xl font-bold text-red-600 dark:text-red-400">
                        {summaryData.high_risk_events}
                      </p>
                    </div>
                  </div>
                </div>
              </div>
              <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Period: {new Date(summaryData.time_range.start).toLocaleDateString()} - {new Date(summaryData.time_range.end).toLocaleDateString()}
                </p>
              </div>
            </>
          ) : null}
        </div>
      )}

      {/* Compliance Report View */}
      {activeView === 'compliance' && (
        <div className="space-y-4">
          <div className="flex items-center gap-4">
            <select
              value={reportType}
              onChange={(e) => setReportType(e.target.value)}
              className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
            >
              <option value="daily">Daily Report</option>
              <option value="weekly">Weekly Report</option>
              <option value="monthly">Monthly Report</option>
              <option value="yearly">Yearly Report</option>
            </select>
            <button
              onClick={() => refetchCompliance()}
              className="inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 shadow-sm hover:bg-gray-50 dark:border-neutral-600 dark:bg-neutral-800 dark:text-neutral-200 dark:hover:bg-neutral-700"
            >
              <Download className="h-4 w-4" />
              Export Report
            </button>
          </div>

          {complianceLoading ? (
            <div className="flex items-center justify-center p-8">
              <Loader2 className="h-6 w-6 animate-spin text-gray-400" />
            </div>
          ) : complianceData ? (
            <>
              <div className={`rounded-lg border p-6 ${
                complianceData.compliance_status === 'compliant'
                  ? 'border-green-200 bg-green-50 dark:border-green-900 dark:bg-green-950/20'
                  : complianceData.compliance_status === 'non-compliant'
                  ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                  : 'border-amber-200 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/20'
              }`}>
                <div className="flex items-center gap-2 mb-4">
                  {complianceData.compliance_status === 'compliant' ? (
                    <CheckCircle2 className="h-6 w-6 text-green-600 dark:text-green-400" />
                  ) : (
                    <AlertTriangle className="h-6 w-6 text-red-600 dark:text-red-400" />
                  )}
                  <h4 className="text-lg font-semibold text-gray-900 dark:text-white">
                    Compliance Status: {complianceData.compliance_status.toUpperCase()}
                  </h4>
                </div>
                {complianceData.issues.length > 0 && (
                  <div className="space-y-2">
                    <p className="text-sm font-medium text-gray-900 dark:text-white">Issues Found:</p>
                    <ul className="list-disc list-inside space-y-1 text-sm text-gray-700 dark:text-neutral-300">
                      {complianceData.issues.map((issue, idx) => (
                        <li key={idx}>{issue}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              <div className="rounded-lg border border-gray-200 bg-white p-6 dark:border-neutral-700 dark:bg-neutral-800">
                <h4 className="text-sm font-semibold text-gray-900 dark:text-white mb-4">
                  Report Summary
                </h4>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <p className="text-sm text-gray-600 dark:text-neutral-400">Period</p>
                    <p className="text-sm font-medium text-gray-900 dark:text-white">
                      {new Date(complianceData.period_start).toLocaleDateString()} - {new Date(complianceData.period_end).toLocaleDateString()}
                    </p>
                  </div>
                  <div>
                    <p className="text-sm text-gray-600 dark:text-neutral-400">Total Events</p>
                    <p className="text-sm font-medium text-gray-900 dark:text-white">
                      {complianceData.total_events}
                    </p>
                  </div>
                  <div>
                    <p className="text-sm text-gray-600 dark:text-neutral-400">Failed Logins</p>
                    <p className="text-sm font-medium text-gray-900 dark:text-white">
                      {complianceData.summary.failed_logins}
                    </p>
                  </div>
                  <div>
                    <p className="text-sm text-gray-600 dark:text-neutral-400">High Risk Events</p>
                    <p className="text-sm font-medium text-gray-900 dark:text-white">
                      {complianceData.summary.high_risk_events}
                    </p>
                  </div>
                </div>
              </div>
            </>
          ) : null}
        </div>
      )}
    </div>
  );
}

