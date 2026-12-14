"use client";

import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  X, 
  ArrowUpCircle, 
  AlertTriangle, 
  CheckCircle2, 
  Clock, 
  Server, 
  Shield,
  RefreshCw,
  Info
} from 'lucide-react';
import clsx from 'clsx';

interface UpgradeVersion {
  version: string;
  is_latest: boolean;
  release_date?: string;
  notes?: string;
}

interface AvailableUpgrades {
  cluster_id: string;
  current_version: string;
  major_version: string;
  available_versions: UpgradeVersion[];
  upgrade_type: string;
  has_upgrades: boolean;
  cluster_type: string;
  estimated_downtime: string;
  notes: string[];
  engine?: string;
}

interface UpgradeClusterModalProps {
  clusterId: string;
  clusterName: string;
  engine?: string;
  isOpen: boolean;
  onClose: () => void;
}

const upgradeTitle = (engine?: string) => {
  const e = (engine || '').toLowerCase();
  if (e.includes('clickhouse')) return 'Upgrade ClickHouse';
  if (e.includes('mariadb') || e.includes('mysql') || e.includes('percona')) return 'Upgrade MariaDB';
  return 'Upgrade PostgreSQL';
};

/** Display name for engine when showing version (e.g. "MariaDB 11.4" not "PostgreSQL 11.4"). */
const engineDisplayName = (engine?: string) => {
  const e = (engine || '').toLowerCase();
  if (e.includes('clickhouse')) return 'ClickHouse';
  if (e.includes('mariadb') || e.includes('mysql') || e.includes('percona')) return 'MariaDB';
  return 'PostgreSQL';
};

export function UpgradeClusterModal({ 
  clusterId, 
  clusterName, 
  engine,
  isOpen, 
  onClose 
}: UpgradeClusterModalProps) {
  const [selectedVersion, setSelectedVersion] = useState<string>('');
  const [backupBeforeUpgrade, setBackupBeforeUpgrade] = useState(true);
  const [confirmText, setConfirmText] = useState('');
  const queryClient = useQueryClient();

  // Fetch available upgrades
  const { data: upgradeData, isLoading, error, refetch } = useQuery<AvailableUpgrades>({
    queryKey: ['cluster-upgrades', clusterId],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/upgrade`);
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || err.error || 'Failed to fetch upgrade options');
      }
      return response.json();
    },
    enabled: isOpen,
  });

  // Initiate upgrade mutation
  const upgradeMutation = useMutation({
    mutationFn: async (targetVersion: string) => {
      const response = await fetch(`/api/clusters/${clusterId}/upgrade`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          target_version: targetVersion,
          backup_before_upgrade: backupBeforeUpgrade,
          maintenance_window: 'immediate',
          notify_on_completion: true,
        }),
      });
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || err.error || 'Failed to initiate upgrade');
      }
      return response.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['cluster', clusterId] });
      queryClient.invalidateQueries({ queryKey: ['tasks'] });
      onClose();
    },
  });

  // Set default selected version when data loads
  React.useEffect(() => {
    if (upgradeData?.available_versions?.length && !selectedVersion) {
      // Select latest version by default
      const latest = upgradeData.available_versions.find(v => v.is_latest);
      setSelectedVersion(latest?.version || upgradeData.available_versions[0].version);
    }
  }, [upgradeData, selectedVersion]);

  if (!isOpen) return null;

  const canUpgrade = confirmText === 'UPGRADE' && selectedVersion;
  const isHA = upgradeData?.cluster_type === 'ha';
  const displayEngine = engine ?? upgradeData?.engine;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
      <div className="relative w-full max-w-2xl rounded-2xl bg-white shadow-2xl dark:bg-neutral-900">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500 to-cyan-600">
              <ArrowUpCircle className="h-5 w-5 text-white" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-gray-900 dark:text-white">
                {upgradeTitle(engine)}
              </h2>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                {clusterName}
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-2 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Content */}
        <div className="max-h-[70vh] overflow-y-auto p-6">
          {isLoading ? (
            <div className="flex items-center justify-center py-12">
              <RefreshCw className="h-8 w-8 animate-spin text-blue-500" />
              <span className="ml-3 text-gray-600 dark:text-neutral-400">
                Checking available upgrades...
              </span>
            </div>
          ) : error ? (
            <div className="rounded-lg bg-red-50 p-4 dark:bg-red-950/20">
              <div className="flex items-center gap-2 text-red-700 dark:text-red-400">
                <AlertTriangle className="h-5 w-5" />
                <span>{(error as Error).message}</span>
              </div>
              <button
                onClick={() => refetch()}
                className="mt-3 text-sm text-red-600 underline hover:no-underline"
              >
                Retry
              </button>
            </div>
          ) : !upgradeData?.has_upgrades ? (
            <div className="rounded-lg bg-green-50 p-6 text-center dark:bg-green-950/20">
              <CheckCircle2 className="mx-auto h-12 w-12 text-green-500" />
              <h3 className="mt-3 text-lg font-medium text-green-800 dark:text-green-300">
                Already up to date!
              </h3>
              <p className="mt-1 text-sm text-green-600 dark:text-green-400">
                Your cluster is running {engineDisplayName(displayEngine)} {upgradeData?.current_version},{' '}
                which is the latest available version for this major release.
              </p>
            </div>
          ) : (
            <div className="space-y-6">
              {/* Current Version Info */}
              <div className="rounded-lg bg-gray-50 p-4 dark:bg-neutral-800">
                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">
                      Current Version
                    </p>
                    <p className="text-2xl font-bold text-gray-900 dark:text-white">
                      {engineDisplayName(displayEngine)} {upgradeData.current_version}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">
                      Cluster Type
                    </p>
                    <div className="flex items-center gap-2">
                      <Server className="h-4 w-4 text-gray-500" />
                      <span className="text-lg font-semibold text-gray-900 dark:text-white">
                        {isHA ? 'High Availability' : 'Standalone'}
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Target Version Selection */}
              <div>
                <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Select Target Version
                </label>
                <div className="grid gap-2">
                  {upgradeData.available_versions.map((v) => (
                    <label
                      key={v.version}
                      className={clsx(
                        'flex cursor-pointer items-center justify-between rounded-lg border-2 p-4 transition-all',
                        selectedVersion === v.version
                          ? 'border-blue-500 bg-blue-50 dark:border-blue-600 dark:bg-blue-950/30'
                          : 'border-gray-200 hover:border-gray-300 dark:border-neutral-700 dark:hover:border-neutral-600'
                      )}
                    >
                      <div className="flex items-center gap-3">
                        <input
                          type="radio"
                          name="version"
                          value={v.version}
                          checked={selectedVersion === v.version}
                          onChange={(e) => setSelectedVersion(e.target.value)}
                          className="h-4 w-4 text-blue-600"
                        />
                        <div>
                          <p className="font-medium text-gray-900 dark:text-white">
                            {engineDisplayName(displayEngine)} {v.version}
                          </p>
                          {v.notes && (
                            <p className="text-sm text-gray-500 dark:text-neutral-400">
                              {v.notes}
                            </p>
                          )}
                        </div>
                      </div>
                      {v.is_latest && (
                        <span className="rounded-full bg-green-100 px-2 py-1 text-xs font-semibold text-green-700 dark:bg-green-900/30 dark:text-green-400">
                          Latest
                        </span>
                      )}
                    </label>
                  ))}
                </div>
              </div>

              {/* Downtime Estimate */}
              <div className="flex items-start gap-3 rounded-lg bg-amber-50 p-4 dark:bg-amber-950/20">
                <Clock className="mt-0.5 h-5 w-5 flex-shrink-0 text-amber-600 dark:text-amber-400" />
                <div>
                  <p className="font-medium text-amber-800 dark:text-amber-300">
                    Estimated Downtime
                  </p>
                  <p className="text-sm text-amber-700 dark:text-amber-400">
                    {upgradeData.estimated_downtime}
                  </p>
                </div>
              </div>

              {/* Options */}
              <div className="space-y-3">
                <label className="flex items-center gap-3">
                  <input
                    type="checkbox"
                    checked={backupBeforeUpgrade}
                    onChange={(e) => setBackupBeforeUpgrade(e.target.checked)}
                    className="h-4 w-4 rounded border-gray-300 text-blue-600"
                  />
                  <div>
                    <p className="font-medium text-gray-900 dark:text-white">
                      Create backup before upgrade
                    </p>
                    <p className="text-sm text-gray-500 dark:text-neutral-400">
                      Recommended for safety
                    </p>
                  </div>
                </label>
              </div>

              {/* Notes */}
              <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-900 dark:bg-blue-950/20">
                <div className="mb-2 flex items-center gap-2">
                  <Info className="h-4 w-4 text-blue-600 dark:text-blue-400" />
                  <p className="font-medium text-blue-800 dark:text-blue-300">
                    Upgrade Notes
                  </p>
                </div>
                <ul className="space-y-1 text-sm text-blue-700 dark:text-blue-400">
                  {upgradeData.notes.map((note, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <span className="mt-1.5 h-1 w-1 flex-shrink-0 rounded-full bg-blue-500" />
                      {note}
                    </li>
                  ))}
                </ul>
              </div>

              {/* Confirmation */}
              <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
                <p className="mb-2 text-sm font-medium text-gray-700 dark:text-neutral-300">
                  Type <span className="font-mono font-bold text-red-600">UPGRADE</span> to confirm
                </p>
                <input
                  type="text"
                  value={confirmText}
                  onChange={(e) => setConfirmText(e.target.value)}
                  placeholder="UPGRADE"
                  className="w-full rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-neutral-600 dark:bg-neutral-900 dark:text-white"
                />
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        {upgradeData?.has_upgrades && (
          <div className="flex items-center justify-between border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
            <button
              onClick={onClose}
              className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              Cancel
            </button>
            <button
              onClick={() => upgradeMutation.mutate(selectedVersion)}
              disabled={!canUpgrade || upgradeMutation.isPending}
              className={clsx(
                'flex items-center gap-2 rounded-lg px-6 py-2 text-sm font-semibold transition-all',
                canUpgrade && !upgradeMutation.isPending
                  ? 'bg-gradient-to-r from-blue-600 to-cyan-600 text-white shadow-lg shadow-blue-500/25 hover:shadow-xl'
                  : 'cursor-not-allowed bg-gray-300 text-gray-500 dark:bg-neutral-700 dark:text-neutral-500'
              )}
            >
              {upgradeMutation.isPending ? (
                <>
                  <RefreshCw className="h-4 w-4 animate-spin" />
                  Starting Upgrade...
                </>
              ) : (
                <>
                  <ArrowUpCircle className="h-4 w-4" />
                  Upgrade to {selectedVersion}
                </>
              )}
            </button>
          </div>
        )}

        {/* Error Display */}
        {upgradeMutation.isError && (
          <div className="border-t border-red-200 bg-red-50 px-6 py-3 dark:border-red-900 dark:bg-red-950/20">
            <p className="text-sm text-red-700 dark:text-red-400">
              {(upgradeMutation.error as Error).message}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
