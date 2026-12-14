"use client";
import React from 'react';
import { Activity, HardDrive, Network, Cpu } from 'lucide-react';

interface MetricBoxProps {
  title: string;
  value: string | number;
  unit?: string;
  icon?: React.ComponentType<{ className?: string }>;
}

function MetricBox({ title, value, unit, icon: Icon }: MetricBoxProps) {
  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4 dark:bg-neutral-900 dark:border-neutral-800">
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs font-medium text-gray-600 dark:text-neutral-400 uppercase tracking-wide">
          {title}
        </span>
        {Icon && (
          <Icon className="h-4 w-4 text-gray-400 dark:text-neutral-500" />
        )}
      </div>
      <div className="flex items-baseline gap-1">
        <span className="text-xl font-bold text-gray-900 dark:text-white">
          {typeof value === 'number' ? value.toLocaleString() : value}
        </span>
        {unit && (
          <span className="text-sm text-gray-500 dark:text-neutral-400">
            {unit}
          </span>
        )}
      </div>
    </div>
  );
}

interface ClusterLoadPanelProps {
  monitoringType?: string;
  metrics?: {
    loadAverage1m?: number | null;
    loadAverage5m?: number | null;
    loadAverage15m?: number | null;
    memoryAvailable?: number | null;
    networkTX?: number | null;
    networkRX?: number | null;
    diskReadIOPS?: number | null;
    diskWriteIOPS?: number | null;
    diskTotalIOPS?: number | null;
    cpuUsed?: number | null;
    connections?: number | null;
    replicaLagMs?: number | null;
    memoryUsed?: number | null;
  };
  warning?: string;
  troubleshooting?: string[];
}

function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '-';
  return value.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function ClusterLoadPanel({ metrics, warning, troubleshooting, monitoringType }: ClusterLoadPanelProps) {
  // Default values jika metrics tidak ada
  const defaultMetrics = {
    loadAverage1m: metrics?.loadAverage1m ?? null,
    loadAverage5m: metrics?.loadAverage5m ?? null,
    loadAverage15m: metrics?.loadAverage15m ?? null,
    memoryAvailable: metrics?.memoryAvailable ?? null,
    networkTX: metrics?.networkTX ?? null,
    networkRX: metrics?.networkRX ?? null,
    diskReadIOPS: metrics?.diskReadIOPS ?? null,
    diskWriteIOPS: metrics?.diskWriteIOPS ?? null,
    diskTotalIOPS: metrics?.diskTotalIOPS ?? null,
  };

  const cloudHasData = monitoringType === 'cloudwatch' && [
    metrics?.cpuUsed, metrics?.connections, metrics?.replicaLagMs, metrics?.memoryAvailable,
    metrics?.networkTX, metrics?.networkRX, metrics?.diskReadIOPS, metrics?.diskWriteIOPS,
  ].some((value) => value !== null && value !== undefined);
  const hasData = cloudHasData || Object.values(defaultMetrics).some(v => v !== null);

  return (
    <div className="rounded-xl border border-gray-200 bg-white dark:bg-neutral-900 dark:border-neutral-800">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-700">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
          Cluster Load
        </h3>
        <button className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300">
          <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 8V4m0 0h4M4 4l5 5m11-1V4m0 0h-4m4 0l-5 5M4 16v4m0 0h4m-4 0l5-5m11 5l-5-5m5 5v-4m0 4h-4" />
          </svg>
        </button>
      </div>

      {/* Content */}
      <div className="p-6">
        {!hasData ? (
          <div className="flex flex-col items-center justify-center py-12">
            <div className="mb-4 text-gray-400 dark:text-neutral-600">
              <svg className="h-16 w-16" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M3.75 9.776c.112-.017.227-.026.344-.026h15.812c.117 0 .232.009.344.026m-16.5 0a2.25 2.25 0 00-1.883 2.542l.857 6a2.25 2.25 0 002.227 1.932H19.05a2.25 2.25 0 002.227-1.932l.857-6a2.25 2.25 0 00-1.883-2.542m-16.5 0V6A2.25 2.25 0 016 3.75h3.879a1.5 1.5 0 011.06.44l2.122 2.12a1.5 1.5 0 001.06.44H18A2.25 2.25 0 0121.75 9v.776" />
              </svg>
            </div>
            <p className="text-sm font-medium text-gray-600 dark:text-neutral-400 mb-2">
              There is no data to display
            </p>
            <p className="text-xs text-center text-gray-500 dark:text-neutral-500 max-w-md mb-4">
              {warning || "No node metrics available. Ensure node_exporter is running on cluster nodes."}
            </p>
            {troubleshooting && troubleshooting.length > 0 && (
              <div className="mt-4 text-left text-xs text-gray-500 dark:text-neutral-400 max-w-md">
                <p className="font-medium mb-2">Troubleshooting steps:</p>
                <ul className="list-disc list-inside space-y-1">
                  {troubleshooting.map((step, idx) => (
                    <li key={idx}>{step}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ) : monitoringType === 'cloudwatch' ? (
          <div className="grid grid-cols-3 gap-4">
            <MetricBox title="CPU used" value={formatNumber(metrics?.cpuUsed, 0)} unit="%" icon={Cpu} />
            <MetricBox title="Connections" value={formatNumber(metrics?.connections, 0)} icon={Activity} />
            <MetricBox title="Replica lag" value={formatNumber(metrics?.replicaLagMs, 0)} unit="ms" icon={Activity} />
            <MetricBox title="Freeable memory" value={formatNumber(metrics?.memoryAvailable, 2)} unit="GB" />
            <MetricBox title="Network TX" value={formatNumber(metrics?.networkTX, 2)} unit="Mbps" icon={Network} />
            <MetricBox title="Network RX" value={formatNumber(metrics?.networkRX, 2)} unit="Mbps" icon={Network} />
            <MetricBox title="Read IOPS" value={formatNumber(metrics?.diskReadIOPS, 0)} unit="IOPS" icon={HardDrive} />
            <MetricBox title="Write IOPS" value={formatNumber(metrics?.diskWriteIOPS, 0)} unit="IOPS" icon={HardDrive} />
            <MetricBox title="Read + write IOPS" value={formatNumber(metrics?.diskTotalIOPS, 0)} unit="IOPS" icon={HardDrive} />
          </div>
        ) : (
          <div className="grid grid-cols-3 gap-4">
            <MetricBox
              title="Load average 1m"
              value={defaultMetrics.loadAverage1m ?? 0}
              unit=""
              icon={Cpu}
            />
            <MetricBox
              title="Load average 5m"
              value={defaultMetrics.loadAverage5m ?? 0}
              unit=""
              icon={Cpu}
            />
            <MetricBox
              title="Load average 15m"
              value={defaultMetrics.loadAverage15m ?? 0}
              unit=""
              icon={Cpu}
            />
            <MetricBox
              title="Memory available for applications"
              value={defaultMetrics.memoryAvailable ?? 0}
              unit="GB"
            />
            <MetricBox
              title="Network TX"
              value={defaultMetrics.networkTX ?? 0}
              unit="Mbps"
              icon={Network}
            />
            <MetricBox
              title="Network RX"
              value={defaultMetrics.networkRX ?? 0}
              unit="Mbps"
              icon={Network}
            />
            <MetricBox
              title="Disk read IOPS"
              value={defaultMetrics.diskReadIOPS ?? 0}
              unit="IOPS"
              icon={HardDrive}
            />
            <MetricBox
              title="Disk write IOPS"
              value={defaultMetrics.diskWriteIOPS ?? 0}
              unit="IOPS"
              icon={HardDrive}
            />
            <MetricBox
              title="Disk write + read IOPS"
              value={defaultMetrics.diskTotalIOPS ?? 0}
              unit="IOPS"
              icon={HardDrive}
            />
          </div>
        )}
      </div>
    </div>
  );
}
























