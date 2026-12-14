"use client";

import React, { useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import {
  Shield, ShieldCheck, ShieldOff, Plus, Trash2, Download, Upload,
  RefreshCw, Key, FileKey, Lock, Unlock, AlertTriangle, CheckCircle2,
  Clock, Settings, Eye, EyeOff, Copy, ExternalLink
} from 'lucide-react';
import clsx from 'clsx';
import { toast } from 'react-toastify';

interface SSLManagementPanelProps {
  clusterId: string;
  clusterName?: string;
  /** Engine name — Apply SSL is PostgreSQL-only today */
  clusterEngine?: string;
}

interface SSLConfig {
  ssl_enabled: boolean;
  ssl_mode: string;
  require_client_cert: boolean;
  min_tls_version: string;
  cipher_suites?: string;
  ca_cert_id?: string;
  server_cert_id?: string;
}

interface Certificate {
  id: string;
  cert_type: string;
  common_name: string;
  subject?: string;
  issuer?: string;
  not_before?: string;
  not_after?: string;
  fingerprint_sha256?: string;
  status: string;
  days_until_expiry?: number;
  created_at?: string;
}

export function SSLManagementPanel({ clusterId, clusterName, clusterEngine }: SSLManagementPanelProps) {
  const queryClient = useQueryClient();
  const [showGenerateModal, setShowGenerateModal] = useState(false);
  const [showUploadModal, setShowUploadModal] = useState(false);
  const [generatedCert, setGeneratedCert] = useState<any>(null);
  const engineLower = (clusterEngine || '').toLowerCase();
  const sslApplySupported =
    !clusterEngine ||
    engineLower.includes('postgres') ||
    engineLower.includes('timescale') ||
    engineLower === 'pgedge' ||
    engineLower === 'pgsql' ||
    engineLower.includes('mysql') ||
    engineLower.includes('mariadb') ||
    engineLower.includes('percona') ||
    engineLower.includes('galera');

  // Fetch SSL configuration
  const { data: sslConfig, isLoading: configLoading } = useQuery({
    queryKey: ['ssl-config', clusterId],
    queryFn: async () => {
      const res = await api.get(`/ssl/clusters/${clusterId}/config`);
      return res.data as SSLConfig;
    },
  });

  // Fetch certificates
  const { data: certificates, isLoading: certsLoading } = useQuery({
    queryKey: ['ssl-certificates', clusterId],
    queryFn: async () => {
      const res = await api.get(`/ssl/clusters/${clusterId}/certificates`);
      return res.data.certificates as Certificate[];
    },
  });

  // Update SSL configuration
  const updateConfigMutation = useMutation({
    mutationFn: async (config: Partial<SSLConfig>) => {
      const res = await api.put(`/ssl/clusters/${clusterId}/config`, config);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ssl-config', clusterId] });
      toast.success('SSL configuration updated');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to update SSL configuration');
    },
  });

  // Generate certificate
  const generateCertMutation = useMutation({
    mutationFn: async (data: any) => {
      const res = await api.post(`/ssl/clusters/${clusterId}/certificates/generate`, data);
      return res.data;
    },
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['ssl-certificates', clusterId] });
      setGeneratedCert(data);
      toast.success('Certificate generated successfully');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to generate certificate');
    },
  });

  // Delete certificate
  const deleteCertMutation = useMutation({
    mutationFn: async (certId: string) => {
      const res = await api.delete(`/ssl/clusters/${clusterId}/certificates/${certId}`);
      return res.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ssl-certificates', clusterId] });
      toast.success('Certificate deleted');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to delete certificate');
    },
  });

  // Apply SSL to cluster
  const applySSLMutation = useMutation({
    mutationFn: async () => {
      const res = await api.post(`/ssl/clusters/${clusterId}/apply`);
      return res.data;
    },
    onSuccess: () => {
      toast.success('SSL configuration is being applied to cluster');
    },
    onError: (err: any) => {
      toast.error(err.response?.data?.detail || 'Failed to apply SSL');
    },
  });

  const handleToggleSSL = () => {
    updateConfigMutation.mutate({ ssl_enabled: !sslConfig?.ssl_enabled });
  };

  const getCertStatusColor = (cert: Certificate) => {
    if (cert.status === 'revoked') return 'text-red-500';
    if (cert.days_until_expiry !== undefined && cert.days_until_expiry !== null) {
      if (cert.days_until_expiry < 0) return 'text-red-500';
      if (cert.days_until_expiry < 30) return 'text-amber-500';
    }
    return 'text-emerald-500';
  };

  const getCertStatusIcon = (cert: Certificate) => {
    if (cert.status === 'revoked') return <ShieldOff className="h-4 w-4" />;
    if (cert.days_until_expiry !== undefined && cert.days_until_expiry !== null && cert.days_until_expiry < 0) {
      return <AlertTriangle className="h-4 w-4" />;
    }
    return <ShieldCheck className="h-4 w-4" />;
  };

  if (configLoading || certsLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <RefreshCw className="h-6 w-6 animate-spin text-blue-500" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* SSL Status Card */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className={clsx(
              "rounded-lg p-2",
              sslConfig?.ssl_enabled
                ? "bg-emerald-100 dark:bg-emerald-900/30"
                : "bg-gray-100 dark:bg-neutral-800"
            )}>
              {sslConfig?.ssl_enabled ? (
                <Lock className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
              ) : (
                <Unlock className="h-5 w-5 text-gray-500 dark:text-neutral-400" />
              )}
            </div>
            <div>
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                SSL/TLS Encryption
              </h3>
              <p className="text-sm text-gray-500 dark:text-neutral-400">
                {sslConfig?.ssl_enabled ? 'Connections are encrypted' : 'Encryption is disabled'}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button
              onClick={handleToggleSSL}
              disabled={updateConfigMutation.isPending}
              className={clsx(
                "relative inline-flex h-6 w-11 items-center rounded-full transition-colors",
                sslConfig?.ssl_enabled ? "bg-emerald-500" : "bg-gray-300 dark:bg-neutral-600"
              )}
            >
              <span
                className={clsx(
                  "inline-block h-4 w-4 transform rounded-full bg-white transition-transform",
                  sslConfig?.ssl_enabled ? "translate-x-6" : "translate-x-1"
                )}
              />
            </button>
          </div>
        </div>

        {/* SSL Configuration */}
        {sslConfig?.ssl_enabled && (
          <div className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400">
                SSL Mode
              </label>
              <select
                value={sslConfig?.ssl_mode || 'require'}
                onChange={(e) => updateConfigMutation.mutate({ ssl_mode: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                <option value="disable">Disable</option>
                <option value="allow">Allow</option>
                <option value="prefer">Prefer</option>
                <option value="require">Require</option>
                <option value="verify-ca">Verify CA</option>
                <option value="verify-full">Verify Full</option>
              </select>
            </div>

            <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
              <label className="block text-xs font-medium text-gray-500 dark:text-neutral-400">
                Minimum TLS Version
              </label>
              <select
                value={sslConfig?.min_tls_version || 'TLSv1.2'}
                onChange={(e) => updateConfigMutation.mutate({ min_tls_version: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                <option value="TLSv1.2">TLS 1.2</option>
                <option value="TLSv1.3">TLS 1.3</option>
              </select>
            </div>

            <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
              <label className="flex items-center gap-2 text-xs font-medium text-gray-500 dark:text-neutral-400">
                <input
                  type="checkbox"
                  checked={sslConfig?.require_client_cert || false}
                  onChange={(e) => updateConfigMutation.mutate({ require_client_cert: e.target.checked })}
                  className="rounded border-gray-300"
                />
                Require Client Certificate
              </label>
              <p className="mt-1 text-xs text-gray-400">
                Enable mutual TLS (mTLS)
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Certificates Section */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <FileKey className="h-5 w-5" />
            Certificates
          </h3>
          <div className="flex gap-2">
            <button
              onClick={() => setShowUploadModal(true)}
              className="flex items-center gap-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              <Upload className="h-4 w-4" />
              Upload
            </button>
            <button
              onClick={() => setShowGenerateModal(true)}
              className="flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700"
            >
              <Plus className="h-4 w-4" />
              Generate
            </button>
          </div>
        </div>

        {certificates && certificates.length > 0 ? (
          <div className="space-y-3">
            {certificates.map((cert) => (
              <div
                key={cert.id}
                className="flex items-center justify-between rounded-lg border border-gray-200 p-4 dark:border-neutral-700"
              >
                <div className="flex items-center gap-3">
                  <div className={clsx("rounded-lg p-2", getCertStatusColor(cert))}>
                    {getCertStatusIcon(cert)}
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-gray-900 dark:text-white">
                        {cert.common_name}
                      </span>
                      <span className={clsx(
                        "rounded-full px-2 py-0.5 text-xs font-medium",
                        cert.cert_type === 'ca' && "bg-purple-100 text-purple-700 dark:bg-purple-900/30 dark:text-purple-400",
                        cert.cert_type === 'server' && "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400",
                        cert.cert_type === 'client' && "bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400"
                      )}>
                        {cert.cert_type.toUpperCase()}
                      </span>
                    </div>
                    <div className="flex items-center gap-4 text-xs text-gray-500 dark:text-neutral-400">
                      {cert.not_after && (
                        <span className="flex items-center gap-1">
                          <Clock className="h-3 w-3" />
                          Expires: {new Date(cert.not_after).toLocaleDateString()}
                          {cert.days_until_expiry !== undefined && cert.days_until_expiry !== null && (
                            <span className={clsx(
                              "ml-1",
                              cert.days_until_expiry < 30 ? "text-amber-500" : "text-gray-400"
                            )}>
                              ({cert.days_until_expiry} days)
                            </span>
                          )}
                        </span>
                      )}
                      {cert.fingerprint_sha256 && (
                        <span className="font-mono">
                          SHA256: {cert.fingerprint_sha256.substring(0, 16)}...
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    onClick={() => {
                      // Download certificate
                      api.get(`/ssl/clusters/${clusterId}/certificates/${cert.id}/download`)
                        .then(res => {
                          const blob = new Blob([res.data.certificate_pem], { type: 'text/plain' });
                          const url = window.URL.createObjectURL(blob);
                          const a = document.createElement('a');
                          a.href = url;
                          a.download = `${cert.common_name}.crt`;
                          a.click();
                        });
                    }}
                    className="rounded p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-neutral-800"
                    title="Download"
                  >
                    <Download className="h-4 w-4" />
                  </button>
                  <button
                    onClick={() => {
                      if (confirm('Are you sure you want to delete this certificate?')) {
                        deleteCertMutation.mutate(cert.id);
                      }
                    }}
                    className="rounded p-1.5 text-gray-400 hover:bg-red-100 hover:text-red-600 dark:hover:bg-red-900/30"
                    title="Delete"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="rounded-lg border-2 border-dashed border-gray-200 p-8 text-center dark:border-neutral-700">
            <Shield className="mx-auto h-12 w-12 text-gray-300 dark:text-neutral-600" />
            <p className="mt-2 text-sm text-gray-500 dark:text-neutral-400">
              No certificates configured
            </p>
            <p className="text-xs text-gray-400">
              Generate or upload certificates to enable SSL encryption
            </p>
          </div>
        )}

        {/* Apply SSL Button — Ansible apply_ssl is PostgreSQL-only */}
        {sslConfig?.ssl_enabled && certificates && certificates.length > 0 && (
          <div className="mt-4 flex flex-col items-end gap-2">
            {!sslApplySupported && (
              <p className="text-xs text-amber-600 dark:text-amber-400 max-w-md text-right">
                Automated SSL apply is available for PostgreSQL and MySQL-family. This engine is not supported yet — configure TLS on the hosts manually.
              </p>
            )}
            <button
              onClick={() => applySSLMutation.mutate()}
              disabled={applySSLMutation.isPending || !sslApplySupported}
              className="flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {applySSLMutation.isPending ? (
                <RefreshCw className="h-4 w-4 animate-spin" />
              ) : (
                <ShieldCheck className="h-4 w-4" />
              )}
              Apply SSL to Cluster
            </button>
          </div>
        )}
      </div>

      {/* Generate Certificate Modal */}
      {showGenerateModal && (
        <GenerateCertificateModal
          onClose={() => setShowGenerateModal(false)}
          onGenerate={(data) => generateCertMutation.mutate(data)}
          isLoading={generateCertMutation.isPending}
          clusterName={clusterName}
        />
      )}

      {/* Generated Certificate Display */}
      {generatedCert && (
        <GeneratedCertificateModal
          cert={generatedCert}
          onClose={() => setGeneratedCert(null)}
        />
      )}
    </div>
  );
}

// Generate Certificate Modal Component
function GenerateCertificateModal({
  onClose,
  onGenerate,
  isLoading,
  clusterName
}: {
  onClose: () => void;
  onGenerate: (data: any) => void;
  isLoading: boolean;
  clusterName?: string;
}) {
  const [formData, setFormData] = useState({
    common_name: clusterName ? `${clusterName}-server` : '',
    validity_days: 365,
    organization: 'MonitrixDB',
    organizational_unit: 'Database',
    country: 'ID',
    san_dns: '',
    san_ips: '',
  });

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { fetchCompanyProfile, countryToIso2 } = await import('@/lib/companyProfile');
        const company = await fetchCompanyProfile();
        if (cancelled) return;
        setFormData((prev) => ({
          ...prev,
          organization: company.name || prev.organization,
          country: countryToIso2(company.country) || prev.country,
        }));
      } catch {
        // keep defaults
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onGenerate({
      ...formData,
      san_dns: formData.san_dns ? formData.san_dns.split(',').map(s => s.trim()) : [],
      san_ips: formData.san_ips ? formData.san_ips.split(',').map(s => s.trim()) : [],
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="w-full max-w-md rounded-xl bg-white p-6 dark:bg-neutral-900">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">
          Generate Certificate
        </h3>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
              Common Name (CN)
            </label>
            <input
              type="text"
              value={formData.common_name}
              onChange={(e) => setFormData({ ...formData, common_name: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              placeholder="e.g., my-cluster-server or My-CA"
              required
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                Validity (days)
              </label>
              <input
                type="number"
                value={formData.validity_days}
                onChange={(e) => setFormData({ ...formData, validity_days: parseInt(e.target.value) })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                min={1}
                max={3650}
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
                Country
              </label>
              <input
                type="text"
                value={formData.country}
                onChange={(e) => setFormData({ ...formData, country: e.target.value })}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                maxLength={2}
              />
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
              Organization
            </label>
            <input
              type="text"
              value={formData.organization}
              onChange={(e) => setFormData({ ...formData, organization: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
              Subject Alternative Names (DNS)
            </label>
            <input
              type="text"
              value={formData.san_dns}
              onChange={(e) => setFormData({ ...formData, san_dns: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              placeholder="e.g., db1.example.com, db2.example.com"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300">
              Subject Alternative Names (IPs)
            </label>
            <input
              type="text"
              value={formData.san_ips}
              onChange={(e) => setFormData({ ...formData, san_ips: e.target.value })}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              placeholder="e.g., 10.0.0.1, 10.0.0.2"
            />
          </div>

          <div className="flex justify-end gap-3 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 dark:border-neutral-600 dark:text-neutral-300 dark:hover:bg-neutral-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isLoading}
              className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {isLoading && <RefreshCw className="h-4 w-4 animate-spin" />}
              Generate
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// Generated Certificate Display Modal
function GeneratedCertificateModal({
  cert,
  onClose
}: {
  cert: any;
  onClose: () => void;
}) {
  const [showKey, setShowKey] = useState(false);

  const copyToClipboard = (text: string, label: string) => {
    navigator.clipboard.writeText(text);
    toast.success(`${label} copied to clipboard`);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="w-full max-w-2xl rounded-xl bg-white p-6 dark:bg-neutral-900 max-h-[80vh] overflow-y-auto">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <CheckCircle2 className="h-5 w-5 text-emerald-500" />
            Certificate Generated
          </h3>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            ×
          </button>
        </div>

        <div className="rounded-lg bg-amber-50 border border-amber-200 p-4 mb-4 dark:bg-amber-900/20 dark:border-amber-800">
          <div className="flex items-start gap-2">
            <AlertTriangle className="h-5 w-5 text-amber-500 mt-0.5" />
            <div>
              <p className="font-medium text-amber-800 dark:text-amber-300">
                Save your private key securely!
              </p>
              <p className="text-sm text-amber-700 dark:text-amber-400">
                The private key will not be shown again. Store it in a secure location.
              </p>
            </div>
          </div>
        </div>

        <div className="space-y-4">
          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">
                Certificate (Public)
              </label>
              <button
                onClick={() => copyToClipboard(cert.certificate_pem, 'Certificate')}
                className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-700"
              >
                <Copy className="h-3 w-3" /> Copy
              </button>
            </div>
            <textarea
              readOnly
              value={cert.certificate_pem}
              className="w-full h-32 rounded-md border border-gray-300 bg-gray-50 px-3 py-2 font-mono text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">
                Private Key
              </label>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setShowKey(!showKey)}
                  className="flex items-center gap-1 text-xs text-gray-500 hover:text-gray-700"
                >
                  {showKey ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                  {showKey ? 'Hide' : 'Show'}
                </button>
                <button
                  onClick={() => copyToClipboard(cert.private_key_pem, 'Private Key')}
                  className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-700"
                >
                  <Copy className="h-3 w-3" /> Copy
                </button>
              </div>
            </div>
            <textarea
              readOnly
              value={showKey ? cert.private_key_pem : '••••••••••••••••••••••••••••••••'}
              className="w-full h-32 rounded-md border border-gray-300 bg-gray-50 px-3 py-2 font-mono text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
            />
          </div>

          <div className="grid grid-cols-2 gap-4 text-sm">
            <div>
              <span className="text-gray-500">Fingerprint:</span>
              <p className="font-mono text-xs">{cert.fingerprint_sha256?.substring(0, 32)}...</p>
            </div>
            <div>
              <span className="text-gray-500">Expires:</span>
              <p>{cert.not_after ? new Date(cert.not_after).toLocaleDateString() : 'N/A'}</p>
            </div>
          </div>
        </div>

        <div className="flex justify-end mt-6">
          <button
            onClick={onClose}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}






