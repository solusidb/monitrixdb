"use client";

import React, { useState, useEffect, useRef } from 'react';
import { Sparkles, ZoomIn, Download, Copy, ExternalLink, X } from 'lucide-react';
import clsx from 'clsx';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

export interface ChartContextMenuProps {
  x: number;
  y: number;
  isOpen: boolean;
  onClose: () => void;
  onAnalyze?: () => void;
  onZoomIn?: () => void;
  onExport?: () => void;
  onCopyData?: () => void;
  onOpenDetail?: () => void;
  metricTitle?: string;
}

export function ChartContextMenu({
  x,
  y,
  isOpen,
  onClose,
  onAnalyze,
  onZoomIn,
  onExport,
  onCopyData,
  onOpenDetail,
  metricTitle,
}: ChartContextMenuProps) {
  const menuRef = useRef<HTMLDivElement>(null);
  const { aiAllowed } = useCompanyProfile();

  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        onClose();
      }
    };

    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };

    if (isOpen) {
      document.addEventListener('mousedown', handleClickOutside);
      document.addEventListener('keydown', handleEscape);
    }

    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  // Adjust position to keep menu within viewport
  const adjustedX = Math.min(x, window.innerWidth - 220);
  const adjustedY = Math.min(y, window.innerHeight - 280);

  return (
    <div
      ref={menuRef}
      className="fixed z-[100] min-w-[200px] rounded-xl border border-gray-200/80 bg-white/98 py-2 shadow-2xl backdrop-blur-md dark:border-neutral-700/80 dark:bg-neutral-900/98"
      style={{
        left: adjustedX,
        top: adjustedY,
      }}
    >
      {/* Header */}
      {metricTitle && (
        <div className="border-b border-gray-100 px-3 pb-2 dark:border-neutral-800">
          <p className="text-xs font-medium text-gray-500 dark:text-neutral-400 truncate">
            {metricTitle}
          </p>
        </div>
      )}

      {/* Menu Items */}
      <div className="py-1">
        {/* Always show when handler exists; quota/license is explained in subtitle + modal */}
        {onAnalyze && (
          <button
            type="button"
            onClick={() => {
              onAnalyze();
              onClose();
            }}
            className={clsx(
              'flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm transition-colors',
              aiAllowed
                ? 'hover:bg-violet-50 dark:hover:bg-violet-900/20'
                : 'opacity-80 hover:bg-amber-50 dark:hover:bg-amber-950/20'
            )}
          >
            <div
              className={clsx(
                'flex h-8 w-8 items-center justify-center rounded-lg shadow-md',
                aiAllowed
                  ? 'bg-gradient-to-br from-violet-500 to-purple-600 shadow-violet-500/20'
                  : 'bg-gradient-to-br from-amber-400 to-orange-500 shadow-amber-500/20'
              )}
            >
              <Sparkles className="h-4 w-4 text-white" />
            </div>
            <div>
              <p className="font-medium text-gray-900 dark:text-white">Analyze with AI</p>
              <p className="text-xs text-gray-500 dark:text-neutral-400">
                {aiAllowed
                  ? 'Get AI insights for this metric'
                  : 'AI license/quota blocked — click for details'}
              </p>
            </div>
          </button>
        )}

        {/* Divider */}
        {onAnalyze && (onZoomIn || onOpenDetail || onExport || onCopyData) && (
          <div className="my-1 border-t border-gray-100 dark:border-neutral-800" />
        )}

        {/* Zoom In */}
        {onZoomIn && (
          <button
            onClick={() => {
              onZoomIn();
              onClose();
            }}
            className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm text-gray-700 transition-colors hover:bg-gray-50 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <ZoomIn className="h-4 w-4 text-gray-400" />
            <span>Zoom In</span>
          </button>
        )}

        {/* Open Detail */}
        {onOpenDetail && (
          <button
            onClick={() => {
              onOpenDetail();
              onClose();
            }}
            className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm text-gray-700 transition-colors hover:bg-gray-50 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <ExternalLink className="h-4 w-4 text-gray-400" />
            <span>Open Detail View</span>
          </button>
        )}

        {/* Export */}
        {onExport && (
          <button
            onClick={() => {
              onExport();
              onClose();
            }}
            className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm text-gray-700 transition-colors hover:bg-gray-50 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <Download className="h-4 w-4 text-gray-400" />
            <span>Export Data</span>
          </button>
        )}

        {/* Copy Data */}
        {onCopyData && (
          <button
            onClick={() => {
              onCopyData();
              onClose();
            }}
            className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm text-gray-700 transition-colors hover:bg-gray-50 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <Copy className="h-4 w-4 text-gray-400" />
            <span>Copy Data</span>
          </button>
        )}
      </div>
    </div>
  );
}

// Hook for managing context menu state
export function useChartContextMenu() {
  const [contextMenu, setContextMenu] = useState<{
    isOpen: boolean;
    x: number;
    y: number;
  }>({
    isOpen: false,
    x: 0,
    y: 0,
  });

  const handleContextMenu = (event: React.MouseEvent) => {
    event.preventDefault();
    setContextMenu({
      isOpen: true,
      x: event.clientX,
      y: event.clientY,
    });
  };

  const closeContextMenu = () => {
    setContextMenu((prev) => ({ ...prev, isOpen: false }));
  };

  return {
    contextMenu,
    handleContextMenu,
    closeContextMenu,
  };
}
