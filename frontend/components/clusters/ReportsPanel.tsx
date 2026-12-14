"use client";

import React, { useEffect, useState } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  FileText, Activity, HardDrive, Download, Calendar, Loader2,
  CheckCircle2, XCircle, Clock, AlertTriangle, RefreshCw
} from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface ReportsPanelProps {
  clusterId: string;
  engine?: string;
}

interface ReportType {
  id: string;
  name: string;
  description: string;
  icon: React.ElementType;
  color: string;
}

const REPORT_TYPES: ReportType[] = [
  {
    id: 'operational',
    name: 'Operational Report',
    description: 'Daily operations summary including cluster health, node status, and service availability',
    icon: FileText,
    color: 'text-blue-500',
  },
  {
    id: 'performance',
    name: 'Performance Report',
    description: 'Query performance analysis, slow queries, and database metrics',
    icon: Activity,
    color: 'text-green-500',
  },
  {
    id: 'backup',
    name: 'Backup Report',
    description: 'Backup status, history, and verification results',
    icon: HardDrive,
    color: 'text-orange-500',
  },
];

function reportDocument(report: any) {
  const document = report?.content?.document;
  return document && typeof document === 'object' ? document : null;
}

function ReportSheet({ report }: { report: any }) {
  const document = reportDocument(report);
  if (!document) {
    return (
      <div className="rounded-xl border border-gray-200 bg-white p-6 text-sm text-gray-600 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-300">
        This report was saved in the previous layout. Download it to open the updated document.
      </div>
    );
  }
  const highlights = Array.isArray(document.highlights) ? document.highlights : [];
  const sections = Array.isArray(document.sections) ? document.sections : [];
  const period = report.start_date && report.end_date ? `${report.start_date} – ${report.end_date}` : '';
  return (
    <article className="overflow-hidden rounded-xl border border-gray-200 bg-white text-gray-900 dark:border-neutral-700">
      <header className="flex items-start justify-between gap-6 border-b border-gray-100 px-6 py-5">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-cyan-700">MonitrixDB</p>
          <h3 className="mt-1 text-2xl font-semibold">{document.title || report.name}</h3>
        </div>
        <div className="text-right text-xs text-gray-500">
          <p className="font-medium text-gray-900">{period}</p>
          <p className="mt-1">{report.created_at ? new Date(report.created_at).toLocaleString() : ''}</p>
        </div>
      </header>
      {document.summary && (
        <p className="px-6 pt-4 text-sm leading-6 text-gray-700">{document.summary}</p>
      )}
      {highlights.length > 0 && (
        <div className="grid grid-cols-2 gap-3 px-6 py-4 md:grid-cols-4">
          {highlights.map((item: any) => (
            <div key={item.label} className="rounded-lg bg-gray-50 px-3 py-2">
              <p className="text-[11px] uppercase tracking-wide text-gray-500">{item.label}</p>
              <p className="mt-1 text-lg font-semibold">{item.value}</p>
            </div>
          ))}
        </div>
      )}
      {sections.map((section: any) => (
        <section key={section.title} className="px-6 pb-5">
          <h4 className="text-sm font-semibold">{section.title}</h4>
          {section.intro && <p className="mt-1 text-sm text-gray-500">{section.intro}</p>}
          {Array.isArray(section.rows) && section.rows.length > 0 ? (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-gray-200 text-[11px] uppercase tracking-wide text-gray-500">
                    {(section.columns || []).map((column: string) => (
                      <th key={column} className="py-2 pr-3 font-medium">{column}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {section.rows.map((row: string[], index: number) => (
                    <tr key={index} className="border-b border-gray-100">
                      {row.map((cell, cellIndex) => (
                        <td key={cellIndex} className="py-2 pr-3 align-top">{cell || '—'}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="mt-2 text-sm text-gray-500">No rows in this period.</p>
          )}
        </section>
      ))}
    </article>
  );
}

const CLICKHOUSE_REPORT_TYPE: ReportType = {
  id: 'clickhouse',
  name: 'ClickHouse Cluster Report',
  description: 'Cluster summary, nodes, default ports (9000/8123), and backup/export notes',
  icon: FileText,
  color: 'text-amber-500',
};

export function ReportsPanel({ clusterId, engine }: ReportsPanelProps) {
  const engineLower = (engine || '').toLowerCase();
  const isClickhouse = engineLower === 'clickhouse';
  const reportTypes = isClickhouse ? [...REPORT_TYPES, CLICKHOUSE_REPORT_TYPE] : REPORT_TYPES;
  const [selectedReportType, setSelectedReportType] = useState<string | null>(null);
  const [dateRange, setDateRange] = useState<'7d' | '30d' | '90d' | 'custom'>('30d');
  const [customStartDate, setCustomStartDate] = useState<string>('');
  const [customEndDate, setCustomEndDate] = useState<string>('');
  const [previewId, setPreviewId] = useState<string | null>(null);

  // Store generated reports locally (since backend doesn't persist them yet)
  const [localReports, setLocalReports] = useState<any[]>([]);

  // Generate report mutation
  const generateReportMutation = useMutation({
    mutationFn: async ({ reportType, startDate, endDate }: { reportType: string; startDate?: string; endDate?: string }) => {
      const params = new URLSearchParams();
      params.set('report_type', reportType);
      if (startDate) params.set('start_date', startDate);
      if (endDate) params.set('end_date', endDate);
      
      const response = await api.get(`/clusters/${clusterId}/reports?${params.toString()}`);
      const data = response.data;
      // Ensure we return the report object with all necessary fields
      return {
        id: data.id,
        name: data.name || `${reportType.charAt(0).toUpperCase() + reportType.slice(1)} Report`,
        report_type: reportType,
        status: data.status || 'completed',
        created_at: data.created_at || new Date().toISOString(),
        start_date: data.start_date || startDate,
        end_date: data.end_date || endDate,
        download_url: data.download_url,
        content: data.content,
        ...data,
      };
    },
    onSuccess: (data) => {
      toast.success('Report generated successfully');
      // Add to local reports list
      if (data && data.id) {
        const reportData = {
          id: data.id,
          name: data.name || `${data.report_type || 'Report'} Report`,
          report_type: data.report_type,
          status: data.status || 'completed',
          created_at: data.created_at || new Date().toISOString(),
          start_date: data.start_date,
          end_date: data.end_date,
          download_url: data.download_url,
        };
        setLocalReports((prev) => {
          const filtered = prev.filter((r) => r.id !== reportData.id);
          return [{ ...reportData, content: data.content }, ...filtered].slice(0, 10);
        });
        setPreviewId(reportData.id);
      }
      // Refetch recent reports from backend
      refetchReports();
    },
    onError: (error: any) => {
      const errorMessage = error.response?.data?.detail || error.message || 'Failed to generate report';
      toast.error(errorMessage);
    },
  });

  // Fetch recent reports
  const { data: recentReports, isLoading: isLoadingReports, refetch: refetchReports } = useQuery({
    queryKey: ['cluster-reports', clusterId],
    queryFn: async () => {
      const response = await api.get(`/clusters/${clusterId}/reports?limit=10`);
      return response.data;
    },
    retry: 2,
  });

  const handleGenerateReport = () => {
    if (!selectedReportType) {
      toast.error('Please select a report type');
      return;
    }

    let startDate: string | undefined;
    let endDate: string | undefined;

    if (dateRange === 'custom') {
      if (!customStartDate || !customEndDate) {
        toast.error('Please select both start and end dates for custom range');
        return;
      }
      startDate = customStartDate;
      endDate = customEndDate;
    } else {
      const end = new Date();
      const start = new Date();
      
      switch (dateRange) {
        case '7d':
          start.setDate(end.getDate() - 7);
          break;
        case '30d':
          start.setDate(end.getDate() - 30);
          break;
        case '90d':
          start.setDate(end.getDate() - 90);
          break;
      }
      
      startDate = start.toISOString().split('T')[0];
      endDate = end.toISOString().split('T')[0];
    }

    generateReportMutation.mutate({
      reportType: selectedReportType,
      startDate,
      endDate,
    });
  };

  const handleDownloadReport = async (report: any) => {
    try {
      const response = await api.get(`/clusters/${clusterId}/reports/${report.id}/download`, {
        responseType: 'blob',
      });
      const blob = new Blob([response.data], { type: 'application/pdf' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const slug = String(report.name || report.report_type || 'report').toLowerCase().replace(/[^a-z0-9]+/g, '-');
      link.href = url;
      link.download = `${slug}.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error: any) {
      toast.error(error.response?.data?.detail || 'Failed to download report');
    }
  };

  // Combine backend reports with locally generated reports
  const backendReports = recentReports?.reports || [];
  const allReports = [...localReports, ...backendReports]
    .filter((report, index, self) => 
      index === self.findIndex((r) => r.id === report.id)
    )
    .sort((a, b) => {
      const dateA = a.created_at ? new Date(a.created_at).getTime() : 0;
      const dateB = b.created_at ? new Date(b.created_at).getTime() : 0;
      return dateB - dateA;
    });
  const previewReport = allReports.find((report) => report.id === previewId) || null;

  useEffect(() => {
    if (!previewId && allReports[0]?.id) {
      setPreviewId(allReports[0].id);
    }
  }, [previewId, allReports]);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h2 className="text-2xl font-bold text-gray-900 dark:text-white">Reports</h2>
        <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
          Generate a cluster report, review it here, and download the same document.
        </p>
      </div>

      {/* Report Type Selection */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">Select Report Type</h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {reportTypes.map((reportType) => {
            const Icon = reportType.icon;
            const isSelected = selectedReportType === reportType.id;
            return (
              <button
                key={reportType.id}
                onClick={() => setSelectedReportType(reportType.id)}
                className={clsx(
                  'flex items-start gap-3 rounded-lg border p-4 text-left transition-colors',
                  isSelected
                    ? 'border-purple-500 bg-purple-50 dark:border-purple-500 dark:bg-purple-900/20'
                    : 'border-gray-200 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800'
                )}
              >
                <Icon className={clsx('h-8 w-8 flex-shrink-0 mt-0.5', reportType.color)} />
                <div className="flex-1">
                  <p className="font-medium text-gray-900 dark:text-white">{reportType.name}</p>
                  <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">{reportType.description}</p>
                </div>
                {isSelected && (
                  <CheckCircle2 className="h-5 w-5 text-purple-600 dark:text-purple-400 flex-shrink-0" />
                )}
              </button>
            );
          })}
        </div>
      </div>

      {/* Date Range Selection */}
      {selectedReportType && (
        <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">Date Range</h3>
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2">
              {(['7d', '30d', '90d', 'custom'] as const).map((range) => (
                <button
                  key={range}
                  onClick={() => setDateRange(range)}
                  className={clsx(
                    'px-4 py-2 rounded-lg border text-sm font-medium transition-colors',
                    dateRange === range
                      ? 'border-purple-500 bg-purple-50 text-purple-700 dark:border-purple-500 dark:bg-purple-900/20 dark:text-purple-400'
                      : 'border-gray-200 text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-800'
                  )}
                >
                  {range === '7d' && 'Last 7 days'}
                  {range === '30d' && 'Last 30 days'}
                  {range === '90d' && 'Last 90 days'}
                  {range === 'custom' && 'Custom Range'}
                </button>
              ))}
            </div>

            {dateRange === 'custom' && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    Start Date
                  </label>
                  <input
                    type="date"
                    value={customStartDate}
                    onChange={(e) => setCustomStartDate(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg bg-white dark:border-neutral-700 dark:bg-neutral-800 text-gray-900 dark:text-white"
                  />
                </div>
                <div>
                  <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
                    End Date
                  </label>
                  <input
                    type="date"
                    value={customEndDate}
                    onChange={(e) => setCustomEndDate(e.target.value)}
                    className="w-full px-3 py-2 border border-gray-300 rounded-lg bg-white dark:border-neutral-700 dark:bg-neutral-800 text-gray-900 dark:text-white"
                  />
                </div>
              </div>
            )}

            <button
              onClick={handleGenerateReport}
              disabled={generateReportMutation.isPending || !selectedReportType}
              className="w-full md:w-auto px-6 py-2 bg-purple-600 hover:bg-purple-700 disabled:bg-gray-400 disabled:cursor-not-allowed text-white rounded-lg transition-colors flex items-center justify-center gap-2"
            >
              {generateReportMutation.isPending ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>Generating...</span>
                </>
              ) : (
                <>
                  <FileText className="h-4 w-4" />
                  <span>Generate Report</span>
                </>
              )}
            </button>
          </div>
        </div>
      )}

      {previewReport && <ReportSheet report={previewReport} />}

      {/* Recent Reports */}
      <div className="rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
        <div className="p-6 border-b border-gray-200 dark:border-neutral-700 flex items-center justify-between">
          <div>
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Recent Reports</h3>
            <p className="text-sm text-gray-500 dark:text-neutral-400 mt-1">
              Previously generated reports
            </p>
          </div>
          <button
            onClick={() => refetchReports()}
            disabled={isLoadingReports}
            className="p-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
          >
            <RefreshCw className={clsx('h-4 w-4', isLoadingReports && 'animate-spin')} />
          </button>
        </div>
        <div className="p-6">
          {isLoadingReports ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-purple-600" />
            </div>
          ) : allReports.length === 0 ? (
            <div className="text-center py-8 text-gray-500 dark:text-neutral-400">
              <FileText className="h-12 w-12 mx-auto mb-4 opacity-50" />
              <p className="text-lg font-medium">No reports generated yet</p>
              <p className="text-sm mt-1">Generate your first report using the options above</p>
            </div>
          ) : (
            <div className="space-y-3">
              {allReports.map((report: any) => (
                <div
                  key={report.id}
                  className={clsx(
                    'flex items-center justify-between p-4 rounded-lg border hover:bg-gray-50 dark:hover:bg-neutral-800',
                    previewId === report.id
                      ? 'border-purple-500 bg-purple-50/60 dark:bg-purple-900/10'
                      : 'border-gray-200 dark:border-neutral-700'
                  )}
                >
                  <button
                    type="button"
                    onClick={() => setPreviewId(report.id)}
                    className="flex min-w-0 flex-1 items-center gap-3 text-left"
                  >
                    <FileText className="h-5 w-5 flex-shrink-0 text-gray-500 dark:text-neutral-400" />
                    <div className="min-w-0">
                      <p className="font-medium text-gray-900 dark:text-white">{report.name || report.report_type}</p>
                      <p className="text-sm text-gray-500 dark:text-neutral-400">
                        {report.start_date && report.end_date ? `${report.start_date} – ${report.end_date}` : ''}
                        {report.created_at ? ` · ${new Date(report.created_at).toLocaleString()}` : ''}
                      </p>
                    </div>
                  </button>
                  <div className="flex items-center gap-2">
                    {report.status === 'completed' && (
                      <span className="flex items-center gap-1 text-sm text-green-600 dark:text-green-400">
                        <CheckCircle2 className="h-4 w-4" />
                        Ready
                      </span>
                    )}
                    {report.status === 'generating' && (
                      <span className="flex items-center gap-1 text-sm text-blue-600 dark:text-blue-400">
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Generating
                      </span>
                    )}
                    {report.status === 'failed' && (
                      <span className="flex items-center gap-1 text-sm text-red-600 dark:text-red-400">
                        <XCircle className="h-4 w-4" />
                        Failed
                      </span>
                    )}
                    {(report.download_url || report.id) && (
                      <button
                        onClick={() => handleDownloadReport(report)}
                        className="p-2 rounded-lg border border-gray-300 hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
                        title="Download report"
                      >
                        <Download className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

