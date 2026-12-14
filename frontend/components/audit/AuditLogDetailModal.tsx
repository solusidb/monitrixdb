"use client";
import { X, Copy, Calendar, User, Activity, Globe, FileText } from 'lucide-react';
import { toast } from 'react-toastify';
import clsx from 'clsx';

interface AuditLog {
  id: string;
  action: string;
  user_id?: string;
  user_email?: string;
  username?: string;
  ip_address?: string;
  user_agent?: string;
  method?: string;
  path?: string;
  status: string;
  status_code?: number;
  details?: any;
  error_message?: string;
  timestamp: string;
}

interface AuditLogDetailModalProps {
  log: AuditLog;
  onClose: () => void;
}

export function AuditLogDetailModal({ log, onClose }: AuditLogDetailModalProps) {
  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text).then(() => {
      toast.success('Copied to clipboard');
    }).catch(() => {
      toast.error('Failed to copy');
    });
  };

  const formatDate = (dateString: string) => {
    try {
      const date = new Date(dateString);
      return date.toLocaleString('en-US', {
        year: 'numeric',
        month: 'long',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        timeZoneName: 'short',
      });
    } catch {
      return dateString;
    }
  };

  const getStatusColor = (status: string) => {
    switch (status.toLowerCase()) {
      case 'success':
        return 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300';
      case 'failure':
        return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300';
      case 'error':
        return 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300';
      default:
        return 'bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300';
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="relative w-full max-w-4xl rounded-xl border border-gray-200 bg-white shadow-xl dark:border-neutral-700 dark:bg-neutral-900 max-h-[90vh] overflow-y-auto">
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white">Audit Log Details</h3>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="p-6 space-y-6">
          {/* Basic Info */}
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400 mb-1">
                <Calendar className="inline h-3 w-3 mr-1" />
                Timestamp
              </label>
              <div className="flex items-center gap-2">
                <p className="text-sm text-gray-900 dark:text-white">{formatDate(log.timestamp)}</p>
                <button
                  onClick={() => copyToClipboard(log.timestamp)}
                  className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
                >
                  <Copy className="h-3 w-3" />
                </button>
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400 mb-1">
                <Activity className="inline h-3 w-3 mr-1" />
                Status
              </label>
              <span className={clsx(
                "inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold",
                getStatusColor(log.status)
              )}>
                {log.status}
              </span>
            </div>
          </div>

          {/* Action */}
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400 mb-1">
              <FileText className="inline h-3 w-3 mr-1" />
              Action
            </label>
            <div className="flex items-center gap-2">
              <code className="text-sm font-mono text-gray-900 dark:text-white">{log.action}</code>
              <button
                onClick={() => copyToClipboard(log.action)}
                className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
              >
                <Copy className="h-3 w-3" />
              </button>
            </div>
          </div>

          {/* User Info */}
          {(log.user_id || log.username || log.user_email) && (
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400 mb-1">
                <User className="inline h-3 w-3 mr-1" />
                User Information
              </label>
              <div className="space-y-1 text-sm text-gray-900 dark:text-white">
                {log.username && <p>Username: {log.username}</p>}
                {log.user_email && <p>Email: {log.user_email}</p>}
                {log.user_id && <p>User ID: {log.user_id}</p>}
              </div>
            </div>
          )}

          {/* Request Info */}
          {(log.method || log.path || log.ip_address) && (
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400 mb-1">
                <Globe className="inline h-3 w-3 mr-1" />
                Request Information
              </label>
              <div className="space-y-1 text-sm text-gray-900 dark:text-white">
                {log.method && (
                  <div className="flex items-center gap-2">
                    <span className="rounded px-2 py-0.5 text-xs font-mono font-semibold bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300">
                      {log.method}
                    </span>
                    {log.path && <code className="text-xs font-mono">{log.path}</code>}
                  </div>
                )}
                {log.status_code && <p>Status Code: {log.status_code}</p>}
                {log.ip_address && <p>IP Address: {log.ip_address}</p>}
                {log.user_agent && <p className="text-xs text-gray-500 dark:text-neutral-400">User Agent: {log.user_agent}</p>}
              </div>
            </div>
          )}

          {/* Details */}
          {log.details && Object.keys(log.details).length > 0 && (
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400 mb-1">
                Details
              </label>
              <pre className="rounded-lg border border-gray-200 bg-gray-50 p-4 text-xs font-mono text-gray-900 dark:border-neutral-700 dark:bg-neutral-800 dark:text-white max-h-48 overflow-auto">
                {JSON.stringify(log.details, null, 2)}
              </pre>
            </div>
          )}

          {/* Error Message */}
          {log.error_message && (
            <div>
              <label className="block text-xs font-medium text-red-600 dark:text-red-400 mb-1">
                Error Message
              </label>
              <p className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/20 dark:text-red-300">
                {log.error_message}
              </p>
            </div>
          )}

          {/* Log ID */}
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400 mb-1">
              Log ID
            </label>
            <div className="flex items-center gap-2">
              <code className="text-xs font-mono text-gray-600 dark:text-neutral-400">{log.id}</code>
              <button
                onClick={() => copyToClipboard(log.id)}
                className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
              >
                <Copy className="h-3 w-3" />
              </button>
            </div>
          </div>
        </div>
        <div className="flex items-center justify-end gap-3 border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-200 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}













