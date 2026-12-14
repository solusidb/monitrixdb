"use client";

import { useState } from 'react';
import { Loader2, CheckCircle2, AlertCircle, Database, Cloud, ArrowRight, X } from 'lucide-react';
import { api } from '@/lib/api';
import { toast } from 'react-toastify';

interface ImportClusterFormProps {
  importType: 'self_managed' | 'cloud_managed';
  onCancel: () => void;
  onSuccess: (clusterId: string) => void;
}

type Step = 'discovery' | 'review' | 'importing';

export function ImportClusterForm({ importType, onCancel, onSuccess }: ImportClusterFormProps) {
  const [step, setStep] = useState<Step>('discovery');
  const [loading, setLoading] = useState(false);
  const [discoveryResult, setDiscoveryResult] = useState<any>(null);
  
  // Self-managed form state
  const [nodes, setNodes] = useState([{ ip: '', hostname: '' }]);
  const [sshUser, setSshUser] = useState('');
  const [sshKeyPath, setSshKeyPath] = useState('');
  const [sshPassword, setSshPassword] = useState('');
  const [sshPort, setSshPort] = useState('22');
  
  // Cloud-managed form state
  const [cloudProvider, setCloudProvider] = useState('aws');
  const [cloudEngine, setCloudEngine] = useState('postgresql');
  const [cloudHost, setCloudHost] = useState('');
  const [cloudPort, setCloudPort] = useState('5432');
  const [cloudDatabase, setCloudDatabase] = useState('');
  const [cloudUser, setCloudUser] = useState('');
  const [cloudPassword, setCloudPassword] = useState('');
  const [readerHost, setReaderHost] = useState('');
  const [awsAccessKeyId, setAwsAccessKeyId] = useState('');
  const [awsSecretAccessKey, setAwsSecretAccessKey] = useState('');
  const [awsRegion, setAwsRegion] = useState('');
  const [gcpServiceAccount, setGcpServiceAccount] = useState('');
  const [azureTenantId, setAzureTenantId] = useState('');
  const [azureClientId, setAzureClientId] = useState('');
  const [azureClientSecret, setAzureClientSecret] = useState('');
  
  // Common form state
  const [clusterName, setClusterName] = useState('');
  const [environment, setEnvironment] = useState('production');
  const [region, setRegion] = useState('');
  const [tags, setTags] = useState<Record<string, string>>({});
  
  // Database credentials for management user (not postgres)
  const [dbUser, setDbUser] = useState('');
  const [dbPassword, setDbPassword] = useState('');
  const [dbName, setDbName] = useState('postgres');
  // Self-managed: exporters required for dashboard health/metrics
  const [installExporters, setInstallExporters] = useState(true);

  const handleDiscovery = async () => {
    setLoading(true);
    try {
      let request: any = {
        name: clusterName || 'imported-cluster',
      };

      if (importType === 'self_managed') {
        // Validate SSH-based discovery
        if (!nodes.some(n => n.ip || n.hostname)) {
          toast.error('Please provide at least one node IP or hostname');
          return;
        }
        if (!sshUser) {
          toast.error('SSH user is required');
          return;
        }
        if (!sshKeyPath && !sshPassword) {
          toast.error('Either SSH key path or password is required');
          return;
        }

        request.nodes = nodes.filter(n => n.ip || n.hostname);
        request.ssh_config = {
          user: sshUser,
          key_path: sshKeyPath || undefined,
          password: sshPassword || undefined,
          port: parseInt(sshPort) || 22,
        };
      } else {
        // Validate connection-based discovery
        if (!cloudProvider) {
          toast.error('Cloud provider is required');
          return;
        }
        if (!cloudHost || !cloudDatabase || !cloudUser || !cloudPassword) {
          toast.error('Writer endpoint, database, username, and password are required');
          return;
        }
        if (cloudProvider === 'aws' && (!awsAccessKeyId.trim() || !awsSecretAccessKey)) {
          toast.error('AWS access key id and secret access key are required');
          return;
        }
        request.cloud_provider = cloudProvider;
        request.engine = cloudEngine;
        request.cloud_database = {
          engine: cloudEngine,
          host: cloudHost.trim(),
          port: parseInt(cloudPort, 10) || (cloudEngine === 'mysql' ? 3306 : 5432),
          database: cloudDatabase.trim(),
          username: cloudUser.trim(),
          password: cloudPassword,
          reader_host: readerHost.trim() || undefined,
        };
      }

      const response = await api.post('/clusters/import/discover', request);
      setDiscoveryResult(response.data);
      if (importType !== 'self_managed') {
        setCloudPassword('');
      }
      setStep('review');
      toast.success('Cluster discovery completed successfully');
    } catch (error: any) {
      const errorMsg = error.response?.data?.detail || error.message || 'Discovery failed';
      toast.error(`Discovery failed: ${errorMsg}`);
    } finally {
      setLoading(false);
    }
  };

  const handleImport = async () => {
    if (!discoveryResult) return;

    setLoading(true);
    setStep('importing');
    try {
      const clusterInfo = discoveryResult.cluster_info;
      
      const importRequest: any = {
        discovery_id: discoveryResult.discovery_id,
        name: clusterName || 'imported-cluster',
        environment,
        region: region || undefined,
        tags,
        engine: clusterInfo.engine,
        version: clusterInfo.version,
        options: {
          install_exporters: importType === 'self_managed' ? installExporters : false,
          enable_monitoring: true,
          enable_backups: false, // User can enable later
          preserve_existing_config: true,
        },
      };

      if (importType === 'self_managed') {
        // Use discovery results if available for complete node information
        if (clusterInfo.nodes && clusterInfo.nodes.length > 0) {
          importRequest.nodes = clusterInfo.nodes.map((node: any) => ({
            ip: node.ip,
            hostname: node.hostname || node.ip,
            role: node.role || 'primary',
            port: node.port || 5432,
            data_directory: node.data_directory || '',
          }));
        } else {
          // Fallback to form input if discovery results not available
          importRequest.nodes = nodes.filter(n => n.ip || n.hostname).map(n => ({
            ip: n.ip || n.hostname,
            hostname: n.hostname || n.ip,
            role: 'primary', // Default to primary
            port: 5432,
            data_directory: '',
          }));
        }
        importRequest.ssh_config = {
          user: sshUser,
          key_path: sshKeyPath || undefined,
          password: sshPassword || undefined,
          port: parseInt(sshPort) || 22,
        };
      } else {
        if (cloudProvider) {
          importRequest.cloud_provider = cloudProvider;
        }
        const cloudApi: Record<string, string> = {};
        if (cloudProvider === 'aws' && (awsAccessKeyId || awsSecretAccessKey)) {
          cloudApi.aws_access_key_id = awsAccessKeyId;
          cloudApi.aws_secret_access_key = awsSecretAccessKey;
          if (awsRegion) cloudApi.aws_region = awsRegion;
        } else if (cloudProvider === 'gcp' && gcpServiceAccount) {
          cloudApi.gcp_service_account_json = gcpServiceAccount;
        } else if (cloudProvider === 'azure' && (azureTenantId || azureClientId || azureClientSecret)) {
          cloudApi.azure_tenant_id = azureTenantId;
          cloudApi.azure_client_id = azureClientId;
          cloudApi.azure_client_secret = azureClientSecret;
        }
        if (Object.keys(cloudApi).length) {
          importRequest.cloud_api = cloudApi;
        }
      }
      
      // DB credentials: required for PG/MySQL/MSSQL; optional Redis AUTH for redis_exporter
      const eng = (clusterInfo.engine || '').toLowerCase();
      const needsDbCreds =
        importType !== 'cloud_managed' && (
          eng.includes('postgres') ||
          eng.includes('mysql') ||
          eng.includes('mariadb') ||
          eng.includes('percona') ||
          eng.includes('mssql') ||
          eng.includes('sqlserver')
        );
      const isRedis = eng.includes('redis') || eng.includes('valkey');
      if (needsDbCreds) {
        if (!dbUser || !dbPassword) {
          toast.error('Database username and password are required for this engine');
          setStep('review');
          return;
        }
        importRequest.db_user = dbUser;
        importRequest.db_password = dbPassword;
        importRequest.database =
          dbName ||
          (eng.includes('postgres')
            ? 'postgres'
            : eng.includes('mssql') || eng.includes('sqlserver')
              ? 'master'
              : 'mysql');
      } else if (isRedis && dbPassword) {
        importRequest.db_password = dbPassword;
      } else if (eng.includes('clickhouse')) {
        if (dbUser) importRequest.db_user = dbUser;
        if (dbPassword) importRequest.db_password = dbPassword;
      } else if (eng.includes('mongo')) {
        if (dbUser) importRequest.db_user = dbUser;
        if (dbPassword) importRequest.db_password = dbPassword;
      }

      const response = await api.post('/clusters/import', importRequest);
      setCloudPassword('');
      setAwsSecretAccessKey('');
      setGcpServiceAccount('');
      setAzureClientSecret('');
      toast.success('Cluster import started successfully');
      onSuccess(response.data.cluster_id);
    } catch (error: any) {
      const errorMsg = error.response?.data?.detail || error.message || 'Import failed';
      toast.error(`Import failed: ${errorMsg}`);
      setStep('review');
    } finally {
      setLoading(false);
    }
  };

  if (step === 'importing') {
    return (
      <div className="p-8 text-center">
        <Loader2 className="mx-auto h-12 w-12 animate-spin text-indigo-600" />
        <h3 className="mt-4 text-lg font-semibold text-gray-900 dark:text-white">
          Importing Cluster...
        </h3>
        <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
          {installExporters
            ? 'Registering cluster, detecting exporters, and installing any that are missing. Database services are not reinstalled.'
            : 'Registering cluster metadata and Prometheus targets only.'}
        </p>
      </div>
    );
  }

  if (step === 'review' && discoveryResult) {
    const clusterInfo = discoveryResult.cluster_info;
    return (
      <div className="p-6">
        <div className="mb-6 flex items-center justify-between">
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
            Review Discovery Results
          </h2>
          <button
            onClick={() => setStep('discovery')}
            className="text-sm text-indigo-600 hover:text-indigo-700 dark:text-indigo-400"
          >
            Back to Discovery
          </button>
        </div>

        {/* Cluster Information */}
        <div className="mb-6 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <h3 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">
            Cluster Information
          </h3>
          <div className="grid grid-cols-2 gap-4 text-sm">
            <div>
              <span className="text-gray-600 dark:text-neutral-400">Engine:</span>
              <p className="font-semibold text-gray-900 dark:text-white">{clusterInfo.engine}</p>
            </div>
            <div>
              <span className="text-gray-600 dark:text-neutral-400">Version:</span>
              <p className="font-semibold text-gray-900 dark:text-white">{clusterInfo.version || 'Unknown'}</p>
            </div>
            <div>
              <span className="text-gray-600 dark:text-neutral-400">Type:</span>
              <p className="font-semibold text-gray-900 dark:text-white">
                {clusterInfo.cluster_type === 'cloud_managed' ? 'Cloud-Managed' : 'Self-Managed'}
              </p>
            </div>
            {clusterInfo.cloud_provider && (
              <div>
                <span className="text-gray-600 dark:text-neutral-400">Cloud Provider:</span>
                <p className="font-semibold text-gray-900 dark:text-white">{clusterInfo.cloud_provider.toUpperCase()}</p>
              </div>
            )}
          </div>
        </div>

        {/* Nodes */}
        {clusterInfo.nodes && (
          <div className="mb-6 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
            <h3 className="mb-3 text-sm font-semibold text-gray-900 dark:text-white">
              Nodes ({clusterInfo.nodes.length})
            </h3>
            <div className="space-y-2">
              {clusterInfo.nodes.map((node: any, idx: number) => (
                <div key={idx} className="rounded bg-white p-3 text-sm dark:bg-neutral-900">
                  <div className="flex items-center justify-between">
                    <div>
                      <p className="font-semibold text-gray-900 dark:text-white">
                        {node.hostname || node.ip}
                      </p>
                      <p className="text-xs text-gray-600 dark:text-neutral-400">
                        {node.ip} • {node.role || 'unknown'} • Port: {node.port || 5432}
                        {node.proxysql?.present ? ' • ProxySQL' : ''}
                        {node.haproxy?.present ? ' • HAProxy' : ''}
                        {node.pgbouncer?.present ? ' • PgBouncer' : ''}
                        {node.patroni ? ' • Patroni' : ''}
                        {node.etcd?.present ? ' • etcd' : ''}
                        {node.sentinel?.present ? ' • Sentinel' : ''}
                      </p>
                    </div>
                    <div className="flex items-center gap-1">
                      {node.proxysql?.present && (
                        <span className="rounded bg-violet-100 px-2 py-1 text-xs text-violet-800 dark:bg-violet-900 dark:text-violet-200">
                          ProxySQL
                        </span>
                      )}
                      {node.haproxy?.present && (
                        <span className="rounded bg-amber-100 px-2 py-1 text-xs text-amber-800 dark:bg-amber-900 dark:text-amber-200">
                          HAProxy
                        </span>
                      )}
                      {node.pgbouncer?.present && (
                        <span className="rounded bg-sky-100 px-2 py-1 text-xs text-sky-800 dark:bg-sky-900 dark:text-sky-200">
                          PgBouncer
                        </span>
                      )}
                      {node.etcd?.present && (
                        <span className="rounded bg-teal-100 px-2 py-1 text-xs text-teal-800 dark:bg-teal-900 dark:text-teal-200">
                          etcd
                        </span>
                      )}
                      {node.sentinel?.present && (
                        <span className="rounded bg-rose-100 px-2 py-1 text-xs text-rose-800 dark:bg-rose-900 dark:text-rose-200">
                          Sentinel
                        </span>
                      )}
                      <span className={`rounded px-2 py-1 text-xs ${
                        node.status === 'running' 
                          ? 'bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200'
                          : 'bg-gray-100 text-gray-800 dark:bg-gray-700 dark:text-gray-200'
                      }`}>
                        {node.status || 'unknown'}
                      </span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Load balancer / proxy infra */}
        {(clusterInfo.infra?.proxysql_hosts?.length > 0 ||
          clusterInfo.infra?.haproxy_hosts?.length > 0 ||
          clusterInfo.infra?.pgbouncer_hosts?.length > 0 ||
          clusterInfo.infra?.etcd_hosts?.length > 0 ||
          clusterInfo.infra?.sentinel_hosts?.length > 0) && (
          <div className="mb-6 rounded-lg border border-violet-200 bg-violet-50 p-4 dark:border-violet-800 dark:bg-violet-900/20">
            <h3 className="mb-2 text-sm font-semibold text-violet-900 dark:text-violet-100">
              Discovered proxies / load balancers
            </h3>
            <ul className="space-y-1 text-sm text-violet-800 dark:text-violet-200">
              {(clusterInfo.infra?.proxysql_hosts || []).map((h: any, i: number) => (
                <li key={`px-${i}`}>
                  ProxySQL on {h.hostname || h.ip} — mysql :{h.mysql_port || 6033}, metrics :
                  {h.metrics_port || 6070}
                </li>
              ))}
              {(clusterInfo.infra?.haproxy_hosts || []).map((h: any, i: number) => (
                <li key={`ha-${i}`}>
                  HAProxy on {h.hostname || h.ip} — exporter :{h.exporter_port || 9101}
                </li>
              ))}
              {(clusterInfo.infra?.pgbouncer_hosts || []).map((h: any, i: number) => (
                <li key={`pb-${i}`}>
                  PgBouncer on {h.hostname || h.ip} — pool :{h.listen_port || 6432}, exporter :
                  {h.exporter_port || 9127}
                </li>
              ))}
              {(clusterInfo.infra?.etcd_hosts || []).map((h: any, i: number) => (
                <li key={`etcd-${i}`}>
                  Patroni etcd on {h.hostname || h.ip} — metrics :{h.client_port || 2379}
                </li>
              ))}
              {(clusterInfo.infra?.sentinel_hosts || []).map((h: any, i: number) => (
                <li key={`sent-${i}`}>
                  Redis Sentinel on {h.hostname || h.ip} — :{h.port || 26379}
                  {h.master_name ? ` (${h.master_name})` : ''} — already running, registered only
                </li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-violet-700 dark:text-violet-300">
              Import will register these for Prometheus scraping (no second Node row for same IP).
            </p>
          </div>
        )}

        {/* Databases, Users, Extensions */}
        <div className="mb-6 grid grid-cols-3 gap-4">
          {clusterInfo.databases && (
            <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <h4 className="mb-2 text-xs font-semibold text-gray-600 dark:text-neutral-400">
                Databases
              </h4>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {clusterInfo.databases.length}
              </p>
            </div>
          )}
          {clusterInfo.users && (
            <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <h4 className="mb-2 text-xs font-semibold text-gray-600 dark:text-neutral-400">
                Users
              </h4>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {clusterInfo.users.length}
              </p>
            </div>
          )}
          {clusterInfo.extensions && (
            <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <h4 className="mb-2 text-xs font-semibold text-gray-600 dark:text-neutral-400">
                Extensions
              </h4>
              <p className="text-2xl font-bold text-gray-900 dark:text-white">
                {clusterInfo.extensions.length}
              </p>
            </div>
          )}
        </div>

        {/* Warnings */}
        {discoveryResult.warnings && discoveryResult.warnings.length > 0 && (
          <div className="mb-6 rounded-lg border border-yellow-200 bg-yellow-50 p-4 dark:border-yellow-800 dark:bg-yellow-900/20">
            <div className="flex items-start gap-2">
              <AlertCircle className="h-5 w-5 text-yellow-600 dark:text-yellow-400" />
              <div>
                <h4 className="text-sm font-semibold text-yellow-800 dark:text-yellow-200">
                  Warnings
                </h4>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-yellow-700 dark:text-yellow-300">
                  {discoveryResult.warnings.map((warning: string, idx: number) => (
                    <li key={idx}>{warning}</li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        )}

        {/* Limitations (for cloud-managed) */}
        {clusterInfo.limitations && clusterInfo.limitations.length > 0 && (
          <div className="mb-6 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
            <div className="flex items-start gap-2">
              <AlertCircle className="h-5 w-5 text-blue-600 dark:text-blue-400" />
              <div>
                <h4 className="text-sm font-semibold text-blue-800 dark:text-blue-200">
                  Limitations
                </h4>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-blue-700 dark:text-blue-300">
                  {clusterInfo.limitations.map((limitation: string, idx: number) => (
                    <li key={idx}>{limitation}</li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        )}

        {/* Database Credentials Section */}
        {importType !== 'cloud_managed' && ['postgresql', 'mysql', 'mariadb', 'percona', 'mssql', 'sqlserver'].some((e) =>
          (clusterInfo.engine || '').toLowerCase().includes(e === 'postgresql' ? 'postgres' : e)
        ) && (
          <div className="mb-6 rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
            <div className="mb-3 flex items-start gap-2">
              <AlertCircle className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5" />
              <div className="flex-1">
                <h4 className="text-sm font-semibold text-blue-800 dark:text-blue-200">
                  Database Management User Credentials
                </h4>
                {(clusterInfo.engine || '').toLowerCase().includes('postgres') ? (
                  <>
                    <p className="mt-1 text-xs text-blue-700 dark:text-blue-300">
                      Provide a dedicated DB user (prefer pg_monitor). Used for monitoring and management.
                      <strong> Avoid the postgres superuser when possible.</strong>
                    </p>
                    <p className="mt-2 text-xs text-blue-600 dark:text-blue-400">
                      <strong>Required privileges:</strong> pg_monitor (PostgreSQL 10+) or pg_read_all_settings + pg_read_all_stats
                    </p>
                  </>
                ) : (clusterInfo.engine || '').toLowerCase().includes('mssql') || (clusterInfo.engine || '').toLowerCase().includes('sqlserver') ? (
                  <>
                    <p className="mt-1 text-xs text-blue-700 dark:text-blue-300">
                      Provide a SQL Server login (often <code className="mx-1">sa</code> or a dedicated management login)
                      used for connectivity checks and future operations.
                    </p>
                    <p className="mt-2 text-xs text-blue-600 dark:text-blue-400">
                      Default database is usually <code className="mx-1">master</code>.
                    </p>
                  </>
                ) : (
                  <>
                    <p className="mt-1 text-xs text-blue-700 dark:text-blue-300">
                      Provide a MySQL admin user (e.g. root or management). Import creates/updates the
                      <code className="mx-1">monitoring</code> user for mysqld_exporter and uses these
                      credentials for cluster management.
                    </p>
                    <p className="mt-2 text-xs text-blue-600 dark:text-blue-400">
                      <strong>Needed:</strong> CREATE USER / GRANT (or an existing monitoring user with
                      PROCESS, REPLICATION CLIENT, SELECT).
                    </p>
                  </>
                )}
              </div>
            </div>
            <div className="mt-4 space-y-3">
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Database Username *
                </label>
                <input
                  type="text"
                  value={dbUser}
                  onChange={(e) => setDbUser(e.target.value)}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                  placeholder={
                    (clusterInfo.engine || '').toLowerCase().includes('postgres')
                      ? 'dba_tools_user'
                      : (clusterInfo.engine || '').toLowerCase().includes('mssql') || (clusterInfo.engine || '').toLowerCase().includes('sqlserver')
                        ? 'sa'
                        : 'root'
                  }
                  required
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                  {(clusterInfo.engine || '').toLowerCase().includes('postgres')
                    ? 'Username for the management user (not postgres)'
                    : (clusterInfo.engine || '').toLowerCase().includes('mssql') || (clusterInfo.engine || '').toLowerCase().includes('sqlserver')
                      ? 'SQL Server login (sa or management login)'
                      : 'Admin user that can create the monitoring user'}
                </p>
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Database Password *
                </label>
                <input
                  type="password"
                  value={dbPassword}
                  onChange={(e) => setDbPassword(e.target.value)}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                  placeholder="Enter password"
                  required
                />
              </div>
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                  Database Name
                </label>
                <input
                  type="text"
                  value={dbName}
                  onChange={(e) => setDbName(e.target.value)}
                  className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                  placeholder={
                    (clusterInfo.engine || '').toLowerCase().includes('postgres')
                      ? 'postgres'
                      : (clusterInfo.engine || '').toLowerCase().includes('mssql') || (clusterInfo.engine || '').toLowerCase().includes('sqlserver')
                        ? 'master'
                        : 'mysql'
                  }
                />
                <p className="mt-1 text-xs text-gray-500 dark:text-neutral-400">
                  Default:{' '}
                  {(clusterInfo.engine || '').toLowerCase().includes('postgres')
                    ? 'postgres'
                    : (clusterInfo.engine || '').toLowerCase().includes('mssql') || (clusterInfo.engine || '').toLowerCase().includes('sqlserver')
                      ? 'master'
                      : 'mysql'}
                </p>
              </div>
            </div>
          </div>
        )}

        {/* MongoDB user (optional; required when auth is enabled) */}
        {(clusterInfo.engine || '').toLowerCase().includes('mongo') && (
          <div className="mb-6 rounded-lg border border-green-200 bg-green-50 p-4 dark:border-green-800 dark:bg-green-900/20">
            <h4 className="text-sm font-semibold text-green-900 dark:text-green-100">
              MongoDB user (optional)
            </h4>
            <p className="mt-1 text-xs text-green-800 dark:text-green-200">
              Used by mongodb_exporter on :9216. Leave empty when mongod has no authorization.
            </p>
            <div className="mt-3 space-y-3">
              <input
                type="text"
                value={dbUser}
                onChange={(e) => setDbUser(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                placeholder="admin"
              />
              <input
                type="password"
                value={dbPassword}
                onChange={(e) => setDbPassword(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                placeholder="Password, if authorization is enabled"
              />
            </div>
          </div>
        )}

        {/* ClickHouse user (optional; default user is often open) */}
        {(clusterInfo.engine || '').toLowerCase().includes('clickhouse') && (
          <div className="mb-6 rounded-lg border border-yellow-200 bg-yellow-50 p-4 dark:border-yellow-800 dark:bg-yellow-900/20">
            <h4 className="text-sm font-semibold text-yellow-900 dark:text-yellow-100">
              ClickHouse user (optional)
            </h4>
            <p className="mt-1 text-xs text-yellow-800 dark:text-yellow-200">
              Used by clickhouse_exporter to scrape the HTTP interface (:8123). Leave empty for the default user with no password.
            </p>
            <div className="mt-3 space-y-3">
              <input
                type="text"
                value={dbUser}
                onChange={(e) => setDbUser(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                placeholder="default"
              />
              <input
                type="password"
                value={dbPassword}
                onChange={(e) => setDbPassword(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                placeholder="Password, if required"
              />
            </div>
          </div>
        )}

        {/* Redis AUTH (optional) */}
        {['redis', 'valkey'].some((e) =>
          (clusterInfo.engine || '').toLowerCase().includes(e)
        ) && (
          <div className="mb-6 rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
            <h4 className="text-sm font-semibold text-red-800 dark:text-red-200">
              Redis AUTH (optional)
            </h4>
            <p className="mt-1 text-xs text-red-700 dark:text-red-300">
              If Redis requires a password, provide it so redis_exporter can scrape. Leave empty for open Redis.
            </p>
            <div className="mt-3">
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                Redis password
              </label>
              <input
                type="password"
                value={dbPassword}
                onChange={(e) => setDbPassword(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                placeholder="Leave empty if no AUTH"
              />
            </div>
          </div>
        )}

        {/* Import Form */}
        <div className="mb-6 space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              Cluster Name *
            </label>
            <input
              type="text"
              value={clusterName}
              onChange={(e) => setClusterName(e.target.value)}
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              placeholder="my-production-cluster"
              required
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                Environment
              </label>
              <select
                value={environment}
                onChange={(e) => setEnvironment(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              >
                <option value="production">Production</option>
                <option value="staging">Staging</option>
                <option value="development">Development</option>
              </select>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                Region (Optional)
              </label>
              <input
                type="text"
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                placeholder="us-east-1"
              />
            </div>
          </div>

          {importType === 'self_managed' && (
            <div className="space-y-3">
              {discoveryResult?.cluster_info?.exporters && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-950/40">
                  <p className="text-sm font-medium text-amber-900 dark:text-amber-100">
                    Exporter check (required for dashboard)
                  </p>
                  <ul className="mt-2 space-y-1 text-xs text-amber-800 dark:text-amber-200">
                    {(discoveryResult.cluster_info.exporters.nodes || []).map((row: any) => (
                      <li key={row.ip}>
                        <strong>{row.ip}</strong>
                        {row.missing?.length
                          ? ` — missing: ${row.missing.join(', ')} (will install)`
                          : ' — all required exporters present'}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-900">
                <label className="flex items-start gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={installExporters}
                    onChange={(e) => setInstallExporters(e.target.checked)}
                    className="mt-1 h-4 w-4 rounded border-gray-300 text-indigo-600 focus:ring-indigo-500"
                  />
                  <span>
                    <span className="block text-sm font-medium text-gray-900 dark:text-white">
                      Install missing exporters (required)
                    </span>
                    <span className="mt-1 block text-xs text-gray-600 dark:text-neutral-400">
                      On by default. Discovery reports what is already running; import installs only
                      missing node/postgres exporters (may restart exporter units, never the database).
                      Self-managed import always ensures exporters so health and metrics work.
                    </span>
                  </span>
                </label>
              </div>
            </div>
          )}
        </div>

        {/* Actions */}
        <div className="flex items-center justify-end gap-3">
          <button
            onClick={onCancel}
            className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
          >
            Cancel
          </button>
          <button
            onClick={handleImport}
            disabled={loading || !clusterName}
            className="flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Importing...
              </>
            ) : (
              <>
                Import Cluster
                <ArrowRight className="h-4 w-4" />
              </>
            )}
          </button>
        </div>
      </div>
    );
  }

  // Discovery step
  return (
    <div className="p-6">
      <div className="mb-6">
        <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
          Discover Cluster
        </h2>
        <p className="mt-1 text-sm text-gray-600 dark:text-neutral-400">
          {importType === 'self_managed'
            ? 'Provide SSH access to discover your cluster configuration'
            : 'Enter the writer endpoint. The database password stays in Vault.'}
        </p>
      </div>

      {importType === 'self_managed' ? (
        <div className="space-y-4">
          {/* Nodes */}
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-2">
              Nodes *
            </label>
            <div className="space-y-2">
              {nodes.map((node, idx) => (
                <div key={idx} className="flex gap-2">
                  <input
                    type="text"
                    value={node.ip}
                    onChange={(e) => {
                      const newNodes = [...nodes];
                      newNodes[idx].ip = e.target.value;
                      setNodes(newNodes);
                    }}
                    className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                    placeholder="IP Address or Hostname"
                  />
                  <input
                    type="text"
                    value={node.hostname}
                    onChange={(e) => {
                      const newNodes = [...nodes];
                      newNodes[idx].hostname = e.target.value;
                      setNodes(newNodes);
                    }}
                    className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                    placeholder="Hostname (optional)"
                  />
                  {nodes.length > 1 && (
                    <button
                      onClick={() => setNodes(nodes.filter((_, i) => i !== idx))}
                      className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm text-gray-700 hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  )}
                </div>
              ))}
              <button
                onClick={() => setNodes([...nodes, { ip: '', hostname: '' }])}
                className="text-sm text-indigo-600 hover:text-indigo-700 dark:text-indigo-400"
              >
                + Add Node
              </button>
            </div>
          </div>

          {/* SSH Config */}
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                SSH User *
              </label>
              <input
                type="text"
                value={sshUser}
                onChange={(e) => setSshUser(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                placeholder="root"
              />
            </div>
            <div>
              <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
                SSH Port
              </label>
              <input
                type="number"
                value={sshPort}
                onChange={(e) => setSshPort(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                placeholder="22"
              />
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              SSH Key Path (or use password)
            </label>
            <input
              type="text"
              value={sshKeyPath}
              onChange={(e) => setSshKeyPath(e.target.value)}
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              placeholder="~/.ssh/id_rsa"
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-neutral-300 mb-1">
              SSH Password (if not using key)
            </label>
            <input
              type="password"
              value={sshPassword}
              onChange={(e) => setSshPassword(e.target.value)}
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              placeholder="Password"
            />
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Use the writer endpoint from RDS, Aurora, Cloud SQL, Azure Database, or any other managed PostgreSQL or MySQL service. The password is stored in Vault and is not kept in the cluster record. TLS is required.
          </p>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Cloud provider *</label>
              <select
                value={cloudProvider}
                onChange={(e) => setCloudProvider(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              >
                <option value="aws">AWS RDS / Aurora</option>
                <option value="gcp">Google Cloud SQL</option>
                <option value="azure">Azure Database</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Engine *</label>
              <select
                value={cloudEngine}
                onChange={(e) => {
                  const next = e.target.value;
                  setCloudEngine(next);
                  setCloudPort(next === 'mysql' ? '3306' : '5432');
                }}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              >
                <option value="postgresql">PostgreSQL</option>
                <option value="mysql">MySQL</option>
              </select>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-4">
            <div className="col-span-2">
              <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Writer endpoint *</label>
              <input
                type="text"
                value={cloudHost}
                onChange={(e) => setCloudHost(e.target.value)}
                autoComplete="off"
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
                placeholder="mydb.cluster-xxxx.region.rds.amazonaws.com"
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Port *</label>
              <input
                type="number"
                value={cloudPort}
                onChange={(e) => setCloudPort(e.target.value)}
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Reader endpoint</label>
            <input
              type="text"
              value={readerHost}
              onChange={(e) => setReaderHost(e.target.value)}
              autoComplete="off"
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              placeholder="Optional Aurora or RDS reader endpoint"
            />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Database *</label>
              <input
                type="text"
                value={cloudDatabase}
                onChange={(e) => setCloudDatabase(e.target.value)}
                autoComplete="off"
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Username *</label>
              <input
                type="text"
                value={cloudUser}
                onChange={(e) => setCloudUser(e.target.value)}
                autoComplete="off"
                className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-neutral-300">Password *</label>
            <input
              type="password"
              value={cloudPassword}
              onChange={(e) => setCloudPassword(e.target.value)}
              autoComplete="new-password"
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white dark:focus:ring-indigo-800"
            />
          </div>
          <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-700">
            <p className="text-sm font-medium text-gray-900 dark:text-white">CloudWatch credentials</p>
            <p className="mt-1 text-xs text-gray-600 dark:text-neutral-400">
              Enter the read-only key here, during import. It is not asked again on the cluster page.
              AWS needs rds:DescribeDBInstances, rds:DescribeDBClusters, and cloudwatch:GetMetricStatistics.
              The secret stays in Vault, separate from the database user.
            </p>
            {cloudProvider === 'aws' && (
              <div className="mt-3 grid grid-cols-2 gap-3">
                <input type="text" value={awsAccessKeyId} onChange={(e) => setAwsAccessKeyId(e.target.value)} autoComplete="off" placeholder="Access key id *" required className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white" />
                <input type="password" value={awsSecretAccessKey} onChange={(e) => setAwsSecretAccessKey(e.target.value)} autoComplete="new-password" placeholder="Secret access key *" required className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white" />
                <input type="text" value={awsRegion} onChange={(e) => setAwsRegion(e.target.value)} placeholder="Region, optional. Leave empty to use the endpoint region" className="col-span-2 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white" />
              </div>
            )}
            {cloudProvider === 'gcp' && (
              <textarea value={gcpServiceAccount} onChange={(e) => setGcpServiceAccount(e.target.value)} placeholder="Service account JSON" className="mt-3 h-24 w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white" />
            )}
            {cloudProvider === 'azure' && (
              <div className="mt-3 grid grid-cols-2 gap-3">
                <input type="text" value={azureTenantId} onChange={(e) => setAzureTenantId(e.target.value)} autoComplete="off" placeholder="Tenant id" className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white" />
                <input type="text" value={azureClientId} onChange={(e) => setAzureClientId(e.target.value)} autoComplete="off" placeholder="Client id" className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white" />
                <input type="password" value={azureClientSecret} onChange={(e) => setAzureClientSecret(e.target.value)} autoComplete="new-password" placeholder="Client secret" className="col-span-2 rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white" />
              </div>
            )}
          </div>
        </div>
      )}

      {/* Actions */}
      <div className="mt-6 flex items-center justify-end gap-3">
        <button
          onClick={onCancel}
          className="rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 transition-colors hover:bg-gray-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700"
        >
          Cancel
        </button>
        <button
          onClick={handleDiscovery}
          disabled={loading}
          className="flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {loading ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Discovering...
            </>
          ) : (
            <>
              Discover Cluster
              <ArrowRight className="h-4 w-4" />
            </>
          )}
        </button>
      </div>
    </div>
  );
}

