"use client";
import { X, Download, Plus } from 'lucide-react';
import { useCompanyProfile } from '@/components/company/CompanyProfileProvider';

interface CreateClusterModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSelectCreateNew: () => void;
  onSelectImportExisting: () => void;
}

export function CreateClusterModal({
  isOpen,
  onClose,
  onSelectCreateNew,
  onSelectImportExisting,
}: CreateClusterModalProps) {
  const { isFeatureEnabled } = useCompanyProfile();
  const canImport = isFeatureEnabled('import_cluster');
  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div
        className="absolute inset-0 bg-black/50 backdrop-blur-sm"
        onClick={onClose}
      />

      <div className="relative z-50 w-full max-w-2xl rounded-xl border border-gray-200 bg-white shadow-2xl dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-neutral-800">
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
            Create Cluster
          </h2>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800 dark:hover:text-neutral-300"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="p-6">
          <p className="mb-6 text-sm text-gray-600 dark:text-neutral-400">
            Choose how you want to create your database cluster
          </p>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <button
              onClick={() => {
                onSelectCreateNew();
                onClose();
              }}
              className="group relative flex flex-col items-start rounded-lg border-2 border-gray-200 bg-white p-6 text-left transition-all hover:border-brand hover:shadow-lg dark:border-neutral-800 dark:bg-neutral-900"
            >
              <div className="mb-4 rounded-lg bg-gradient-to-br from-brand to-brand-dark p-3 shadow-md">
                <Plus className="h-6 w-6 text-white" />
              </div>
              <h3 className="mb-2 text-lg font-semibold text-gray-900 dark:text-white">
                Create New Cluster
              </h3>
              <p className="text-sm text-gray-600 dark:text-neutral-400">
                Provision a new database cluster from scratch with full configuration options
              </p>
            </button>

            {canImport && (
              <button
                onClick={() => {
                  onSelectImportExisting();
                  onClose();
                }}
                className="group relative flex flex-col items-start rounded-lg border-2 border-gray-200 bg-white p-6 text-left transition-all hover:border-brand hover:shadow-lg dark:border-neutral-800 dark:bg-neutral-900"
              >
                <div className="mb-4 rounded-lg bg-gradient-to-br from-gray-600 to-gray-700 p-3 shadow-md">
                  <Download className="h-6 w-6 text-white" />
                </div>
                <h3 className="mb-2 text-lg font-semibold text-gray-900 dark:text-white">
                  Import Existing Cluster
                </h3>
                <p className="text-sm text-gray-600 dark:text-neutral-400">
                  Import an existing database cluster to manage it through this platform
                </p>
              </button>
            )}
          </div>
        </div>

        <div className="flex items-center justify-end gap-3 border-t border-gray-200 px-6 py-4 dark:border-neutral-800">
          <button
            onClick={onClose}
            className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
