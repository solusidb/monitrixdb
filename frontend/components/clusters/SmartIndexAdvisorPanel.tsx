"use client";

import { useState, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { 
  Search, RefreshCw, Loader2, AlertCircle, TrendingUp, 
  Database, Zap, CheckCircle2, AlertTriangle, Play, Copy,
  FileCode, BarChart3, Target, ArrowRight, FlaskConical, X, 
  HardDrive, Clock, Gauge, Info
} from 'lucide-react';
import { toast } from 'react-toastify';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, BarChart, Bar, Cell, PieChart, Pie } from 'recharts';

interface SmartIndexAdvisorPanelProps {
  clusterId: string;
  defaultDatabase?: string;
}

interface IndexImpactSimulation {
  index_name: string;
  columns: string[];
  estimated_size_mb: number;
  estimated_creation_time: string;
  affected_queries: number;
  estimated_improvement_pct: number;
  trade_offs: string[];
}

interface ColumnUsagePattern {
  schema_name: string;
  table_name: string;
  column_name: string;
  usage_type: string;
  frequency: number;
  query_samples: string[];
}

interface MissingIndexRecommendation {
  schema_name: string;
  table_name: string;
  columns: string[];
  index_type: string;
  is_composite: boolean;
  estimated_improvement: string;
  affected_queries: number;
  total_calls: number;
  total_time_ms: number;
  avg_time_ms: number;
  create_statement: string;
  reason: string;
  priority_score: number;
}

interface SmartIndexAdvisorResponse {
  cluster_id: string;
  database: string;
  analyzed_at: string;
  query_patterns: {
    total_queries_analyzed: number;
    unique_tables: number;
    unique_columns: number;
    column_patterns: ColumnUsagePattern[];
    slow_query_patterns: any[];
  };
  recommendations: MissingIndexRecommendation[];
  existing_coverage: {
    total_tables_with_queries: number;
    tables_with_indexes: number;
    coverage_percentage: number;
    total_existing_indexes: number;
  };
  health_score: number;
}

const COLORS = ['#10b981', '#3b82f6', '#f59e0b', '#ef4444', '#8b5cf6'];

export function SmartIndexAdvisorPanel({ clusterId, defaultDatabase }: SmartIndexAdvisorPanelProps) {
  // Empty until engine + database list are known — avoids MySQL 500s from default "postgres".
  const [selectedDatabase, setSelectedDatabase] = useState(defaultDatabase ?? '');
  const [activeTab, setActiveTab] = useState<'recommendations' | 'patterns' | 'coverage'>('recommendations');
  const [selectedRecommendation, setSelectedRecommendation] = useState<MissingIndexRecommendation | null>(null);
  const [applyingIndex, setApplyingIndex] = useState<string | null>(null);
  const [isRefetching, setIsRefetching] = useState(false);
  const [simulatingIndex, setSimulatingIndex] = useState<string | null>(null);
  const [simulationResult, setSimulationResult] = useState<IndexImpactSimulation | null>(null);
  const [showSimulationModal, setShowSimulationModal] = useState(false);
  const [ensuringPgStat, setEnsuringPgStat] = useState(false);
  
  const queryClient = useQueryClient();

  // Fetch cluster info to determine engine
  const { data: clusterData, isLoading: isLoadingCluster } = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}`);
      if (!res.ok) return null;
      return res.json();
    },
  });

  const engineLower = clusterData?.engine?.toLowerCase() || '';
  const isMySQL = engineLower === 'mysql' || engineLower === 'mariadb' || engineLower === 'percona';
  const isPostgres = engineLower.includes('postgres') || engineLower.includes('timescale') || engineLower === 'pgedge';
  const engineReady = isMySQL || isPostgres;
  
  const analysisSource = isMySQL ? 'performance_schema' : isPostgres ? 'pg_stat_statements' : 'query statistics';
  const engineDefaultDb = isMySQL ? 'mysql' : isPostgres ? 'postgres' : '';
  const preferredDefaultDb = defaultDatabase || engineDefaultDb;

  // Fetch list of databases
  const { data: databasesData, isLoading: isLoadingDatabases } = useQuery<string[]>({
    queryKey: ['databases', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/databases`);
      if (!res.ok) {
        return preferredDefaultDb ? [preferredDefaultDb] : [];
      }
      const data = await res.json();
      // Ensure we always return an array of strings
      if (Array.isArray(data)) {
        return data.map((db: any) => {
          if (typeof db === 'string') return db;
          if (typeof db === 'object' && db !== null) {
            return db.name || db.database_name || String(db);
          }
          return String(db);
        }).filter(Boolean);
      }
      return preferredDefaultDb ? [preferredDefaultDb] : [];
    },
    enabled: engineReady,
  });

  const mysqlSystemDbs = new Set(['information_schema', 'performance_schema', 'mysql', 'sys']);
  const databases = (databasesData || []).filter((name) => {
    if (!name) return false;
    if (isMySQL && mysqlSystemDbs.has(name.toLowerCase())) return false;
    return true;
  });

  // Pick a valid DB once engine + list are ready (never analyze with the wrong engine default)
  useEffect(() => {
    if (!engineReady) return;
    const pool = databases.length > 0 ? databases : preferredDefaultDb ? [preferredDefaultDb] : [];
    if (pool.length === 0) return;
    if (selectedDatabase && pool.includes(selectedDatabase)) return;
    const next =
      (preferredDefaultDb && pool.includes(preferredDefaultDb) && preferredDefaultDb) ||
      pool[0];
    if (next && next !== selectedDatabase) {
      setSelectedDatabase(next);
    }
  }, [engineReady, databases, preferredDefaultDb, selectedDatabase]);

  const canAnalyze =
    engineReady &&
    !!selectedDatabase &&
    !isLoadingCluster &&
    !isLoadingDatabases &&
    // For MySQL, never call with a Postgres default leftover
    !(isMySQL && selectedDatabase.toLowerCase() === 'postgres') &&
    !(isPostgres && selectedDatabase.toLowerCase() === 'mysql' && databases.length > 0 && !databases.includes('mysql'));

  const { data: advisorData, isLoading, error, refetch, isFetching } = useQuery<SmartIndexAdvisorResponse>({
    queryKey: ['smart-index-advisor', clusterId, selectedDatabase],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/smart-index-advisor/analyze?database=${encodeURIComponent(selectedDatabase)}&_t=${Date.now()}`);
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to analyze indexes');
      }
      return res.json();
    },
    refetchInterval: 300000,
    enabled: canAnalyze,
    staleTime: 0, // Always consider data stale for manual refetch
  });

  const applyIndexMutation = useMutation({
    mutationFn: async (createStatement: string) => {
      const res = await fetch(`/api/clusters/${clusterId}/smart-index-advisor/apply`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ 
          create_statement: createStatement,
          database: selectedDatabase,
          concurrent: true,
        }),
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        const errorMessage = errorData.detail || errorData.error || errorData.message || 'Failed to apply index';
        throw new Error(errorMessage);
      }
      return res.json();
    },
    onSuccess: (data) => {
      toast.success(`Index created successfully in ${data.elapsed_seconds}s`);
      queryClient.invalidateQueries({ queryKey: ['smart-index-advisor', clusterId] });
      setApplyingIndex(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to create index');
      setApplyingIndex(null);
    },
  });

  // Simulate index impact mutation
  const simulateIndexMutation = useMutation({
    mutationFn: async (rec: MissingIndexRecommendation) => {
      const params = new URLSearchParams({
        database: selectedDatabase,
        table_name: rec.table_name,
        columns: rec.columns.join(','),
        index_type: rec.index_type,
      });
      const res = await fetch(
        `/api/clusters/${clusterId}/smart-index-advisor/simulate/rec_${rec.table_name}_${rec.columns[0]}?${params.toString()}`
      );
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || errorData.error || 'Failed to simulate index impact');
      }
      return res.json();
    },
    onSuccess: (data) => {
      setSimulationResult(data);
      setShowSimulationModal(true);
      setSimulatingIndex(null);
    },
    onError: (error: any) => {
      toast.error(error.message || 'Failed to simulate index impact');
      setSimulatingIndex(null);
    },
  });

  const handleSimulate = (rec: MissingIndexRecommendation) => {
    setSimulatingIndex(`${rec.table_name}_${rec.columns.join('_')}`);
    simulateIndexMutation.mutate(rec);
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text);
    toast.success('Copied to clipboard');
  };

  if (isLoading || isLoadingCluster || isLoadingDatabases || !canAnalyze) {
    return (
      <div className="flex items-center justify-center p-8">
        <Loader2 className="h-6 w-6 animate-spin text-blue-500" />
        <span className="ml-2 text-gray-600 dark:text-gray-400">
          {!engineReady || isLoadingCluster || isLoadingDatabases
            ? 'Loading databases...'
            : 'Analyzing query patterns...'}
        </span>
      </div>
    );
  }

  const errorMessage = error instanceof Error ? error.message : 'Failed to load analysis';
  const needsPgStat =
    isPostgres &&
    /pg_stat_statements|CREATE EXTENSION|connection timeout|Cannot establish connection/i.test(
      errorMessage
    );

  if (error) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-900 dark:bg-red-950/20 space-y-3">
        <div className="flex items-start gap-2">
          <AlertCircle className="h-5 w-5 text-red-600 mt-0.5 shrink-0" />
          <div className="flex-1 min-w-0">
            <p className="text-sm text-red-800 dark:text-red-300 break-words">{errorMessage}</p>
            {needsPgStat && (
              <p className="mt-2 text-xs text-red-700 dark:text-red-400">
                Aurora needs <code className="font-mono">pg_stat_statements</code> (preload is often
                already set). Ensure creates the extension; if preload was just changed, reboot writers
                first from Manage → Operations.
              </p>
            )}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {needsPgStat && (
            <button
              type="button"
              disabled={ensuringPgStat}
              onClick={async () => {
                setEnsuringPgStat(true);
                try {
                  const res = await fetch(`/api/clusters/${clusterId}/pg-stat-statements/ensure`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ database: selectedDatabase }),
                  });
                  const body = await res.json().catch(() => ({}));
                  if (!res.ok) {
                    throw new Error(body?.detail || body?.error || 'Ensure failed');
                  }
                  if (body.reboot_required) {
                    toast.info(body.message || 'Reboot Aurora, then Ensure again');
                  } else if (body.ready) {
                    toast.success(body.message || 'pg_stat_statements is ready');
                    await refetch();
                  } else {
                    toast.warning(body.message || 'Not ready yet — check actions_needed');
                  }
                } catch (err: any) {
                  toast.error(err?.message || 'Failed to ensure pg_stat_statements');
                } finally {
                  setEnsuringPgStat(false);
                }
              }}
              className="inline-flex items-center gap-2 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-violet-700 disabled:opacity-50"
            >
              {ensuringPgStat ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Zap className="h-3.5 w-3.5" />}
              Ensure pg_stat_statements
            </button>
          )}
          <button
            type="button"
            onClick={() => refetch()}
            className="rounded-lg border border-red-300 px-3 py-1.5 text-xs text-red-700 hover:bg-red-100 dark:border-red-800 dark:text-red-300"
          >
            Retry analysis
          </button>
        </div>
      </div>
    );
  }

  if (!advisorData) return null;

  const { recommendations, query_patterns, existing_coverage, health_score } = advisorData;

  const healthColor = health_score >= 80 ? 'text-green-600' : health_score >= 50 ? 'text-yellow-600' : 'text-red-600';

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold text-gray-900 dark:text-white flex items-center gap-2">
            <Search className="h-5 w-5 text-blue-500" />
            Smart Index Advisor
          </h3>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            AI-powered index recommendations based on {analysisSource} analysis
          </p>
        </div>
        <div className="flex items-center gap-3">
          <select
            value={selectedDatabase}
            onChange={(e) => setSelectedDatabase(e.target.value)}
            className="rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800"
          >
            {(databases.length > 0
              ? databases
              : selectedDatabase
                ? [selectedDatabase]
                : preferredDefaultDb
                  ? [preferredDefaultDb]
                  : []
            ).map((db) => (
              <option key={db} value={db}>
                {db}
              </option>
            ))}
          </select>
          <button
            onClick={async () => {
              setIsRefetching(true);
              try {
                await refetch();
                toast.success('Analysis refreshed successfully');
              } catch (err) {
                toast.error('Failed to refresh analysis');
              } finally {
                setIsRefetching(false);
              }
            }}
            disabled={isLoading || isFetching || isRefetching}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {(isLoading || isFetching || isRefetching) ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            {(isLoading || isFetching || isRefetching) ? 'Analyzing...' : 'Re-analyze'}
          </button>
        </div>
      </div>

      {/* Health Score Card */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-500 dark:text-gray-400">Health Score</span>
            <Target className="h-5 w-5 text-gray-400" />
          </div>
          <p className={`text-3xl font-bold ${healthColor}`}>{health_score}%</p>
          <p className="text-xs text-gray-500 mt-1">Index optimization level</p>
        </div>
        
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-500 dark:text-gray-400">Queries Analyzed</span>
            <BarChart3 className="h-5 w-5 text-gray-400" />
          </div>
          <p className="text-3xl font-bold text-gray-900 dark:text-white">
            {query_patterns.total_queries_analyzed}
          </p>
          <p className="text-xs text-gray-500 mt-1">{query_patterns.unique_tables} tables, {query_patterns.unique_columns} columns</p>
        </div>
        
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-500 dark:text-gray-400">Missing Indexes</span>
            <AlertTriangle className="h-5 w-5 text-yellow-500" />
          </div>
          <p className="text-3xl font-bold text-yellow-600 dark:text-yellow-400">
            {recommendations.length}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            {recommendations.filter(r => r.priority_score > 70).length} high priority
          </p>
        </div>
        
        <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-500 dark:text-gray-400">Coverage</span>
            <CheckCircle2 className="h-5 w-5 text-green-500" />
          </div>
          <p className="text-3xl font-bold text-green-600 dark:text-green-400">
            {existing_coverage.coverage_percentage}%
          </p>
          <p className="text-xs text-gray-500 mt-1">
            {existing_coverage.total_existing_indexes} existing indexes
          </p>
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-gray-200 dark:border-neutral-700">
        <nav className="-mb-px flex space-x-4">
          {[
            { id: 'recommendations', label: 'Recommendations', icon: Zap, count: recommendations.length },
            { id: 'patterns', label: 'Query Patterns', icon: BarChart3, count: query_patterns.column_patterns.length },
            { id: 'coverage', label: 'Coverage Report', icon: Target },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center gap-2 border-b-2 px-1 py-4 text-sm font-medium ${
                activeTab === tab.id
                  ? 'border-blue-500 text-blue-600 dark:text-blue-400'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              <tab.icon className="h-4 w-4" />
              {tab.label}
              {tab.count !== undefined && (
                <span className="ml-1 rounded-full bg-gray-100 px-2 py-0.5 text-xs dark:bg-neutral-700">
                  {tab.count}
                </span>
              )}
            </button>
          ))}
        </nav>
      </div>

      {/* Tab Content */}
      {activeTab === 'recommendations' && (
        <div className="space-y-4">
          {recommendations.length === 0 ? (
            <div className="text-center py-8 text-gray-500">
              <CheckCircle2 className="h-12 w-12 mx-auto text-green-500 mb-2" />
              <p>All queries are well-indexed! No missing indexes detected.</p>
            </div>
          ) : (
            recommendations.map((rec, idx) => (
              <div
                key={idx}
                className={`rounded-lg border p-4 ${
                  rec.priority_score > 70
                    ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/20'
                    : rec.priority_score > 40
                    ? 'border-yellow-200 bg-yellow-50 dark:border-yellow-900 dark:bg-yellow-950/20'
                    : 'border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800'
                }`}
              >
                <div className="flex items-start justify-between">
                  <div className="flex-1">
                    <div className="flex items-center gap-2 mb-2">
                      <span className={`px-2 py-1 rounded text-xs font-medium ${
                        rec.priority_score > 70
                          ? 'bg-red-100 text-red-800 dark:bg-red-900 dark:text-red-200'
                          : rec.priority_score > 40
                          ? 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200'
                          : 'bg-gray-100 text-gray-800 dark:bg-neutral-700 dark:text-gray-200'
                      }`}>
                        Priority: {Math.round(rec.priority_score)}
                      </span>
                      <span className="px-2 py-1 rounded text-xs bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200">
                        {rec.index_type.toUpperCase()}
                      </span>
                      {rec.is_composite && (
                        <span className="px-2 py-1 rounded text-xs bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200">
                          Composite
                        </span>
                      )}
                    </div>
                    
                    <h4 className="font-medium text-gray-900 dark:text-white">
                      {rec.schema_name}.{rec.table_name} ({rec.columns.join(', ')})
                    </h4>
                    <p className="text-sm text-gray-600 dark:text-gray-400 mt-1">{rec.reason}</p>
                    
                    <div className="flex items-center gap-4 mt-3 text-sm text-gray-500">
                      <span>{rec.affected_queries.toLocaleString()} queries affected</span>
                      <span>{rec.total_time_ms.toFixed(0)}ms total time</span>
                      <span className="text-green-600 font-medium">
                        Expected: {rec.estimated_improvement} improvement
                      </span>
                    </div>
                    
                    <div className="mt-3 p-3 bg-gray-100 dark:bg-neutral-900 rounded-lg">
                      <code className="text-xs text-gray-800 dark:text-gray-200 font-mono">
                        {rec.create_statement}
                      </code>
                    </div>
                  </div>
                  
                  <div className="flex flex-col gap-2 ml-4">
                    <button
                      onClick={() => copyToClipboard(rec.create_statement)}
                      className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm bg-gray-100 hover:bg-gray-200 dark:bg-neutral-700 dark:hover:bg-neutral-600"
                    >
                      <Copy className="h-4 w-4" />
                      Copy
                    </button>
                    <button
                      onClick={() => handleSimulate(rec)}
                      disabled={simulatingIndex === `${rec.table_name}_${rec.columns.join('_')}`}
                      className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-50"
                    >
                      {simulatingIndex === `${rec.table_name}_${rec.columns.join('_')}` ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <FlaskConical className="h-4 w-4" />
                      )}
                      Simulate
                    </button>
                    <button
                      onClick={() => {
                        setApplyingIndex(rec.create_statement);
                        applyIndexMutation.mutate(rec.create_statement);
                      }}
                      disabled={applyingIndex === rec.create_statement}
                      className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm bg-green-600 text-white hover:bg-green-700 disabled:opacity-50"
                    >
                      {applyingIndex === rec.create_statement ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Play className="h-4 w-4" />
                      )}
                      Apply
                    </button>
                  </div>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {activeTab === 'patterns' && (
        <div className="space-y-4">
          <div className="rounded-lg border border-gray-200 bg-white dark:border-neutral-700 dark:bg-neutral-800">
            <div className="p-4 border-b border-gray-200 dark:border-neutral-700">
              <h4 className="font-medium text-gray-900 dark:text-white">Column Usage Patterns</h4>
              <p className="text-sm text-gray-500">Most frequently queried columns from {analysisSource}</p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="bg-gray-50 dark:bg-neutral-900">
                  <tr>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Table</th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Column</th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500">Usage Type</th>
                    <th className="px-4 py-3 text-right text-xs font-medium text-gray-500">Frequency</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 dark:divide-neutral-700">
                  {query_patterns.column_patterns.slice(0, 20).map((pattern, idx) => (
                    <tr key={idx} className="hover:bg-gray-50 dark:hover:bg-neutral-900">
                      <td className="px-4 py-3 text-sm font-medium text-gray-900 dark:text-white">
                        {pattern.table_name}
                      </td>
                      <td className="px-4 py-3 text-sm text-gray-600 dark:text-gray-300">
                        {pattern.column_name}
                      </td>
                      <td className="px-4 py-3">
                        <span className={`px-2 py-1 rounded text-xs ${
                          pattern.usage_type === 'where'
                            ? 'bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200'
                            : pattern.usage_type === 'join'
                            ? 'bg-purple-100 text-purple-800 dark:bg-purple-900 dark:text-purple-200'
                            : 'bg-gray-100 text-gray-800 dark:bg-neutral-700 dark:text-gray-200'
                        }`}>
                          {pattern.usage_type}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-sm text-right font-mono text-gray-600 dark:text-gray-300">
                        {pattern.frequency.toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'coverage' && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <h4 className="font-medium text-gray-900 dark:text-white mb-4">Index Coverage</h4>
              <div className="h-48">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={[
                        { name: 'Covered', value: existing_coverage.tables_with_indexes },
                        { name: 'Not Covered', value: existing_coverage.total_tables_with_queries - existing_coverage.tables_with_indexes },
                      ]}
                      cx="50%"
                      cy="50%"
                      innerRadius={40}
                      outerRadius={70}
                      paddingAngle={5}
                      dataKey="value"
                    >
                      <Cell fill="#10b981" />
                      <Cell fill="#ef4444" />
                    </Pie>
                    <Tooltip />
                  </PieChart>
                </ResponsiveContainer>
              </div>
              <div className="flex justify-center gap-4 mt-2">
                <span className="flex items-center text-sm">
                  <span className="w-3 h-3 rounded-full bg-green-500 mr-2"></span>
                  Covered ({existing_coverage.tables_with_indexes})
                </span>
                <span className="flex items-center text-sm">
                  <span className="w-3 h-3 rounded-full bg-red-500 mr-2"></span>
                  Not Covered ({existing_coverage.total_tables_with_queries - existing_coverage.tables_with_indexes})
                </span>
              </div>
            </div>
            
            <div className="rounded-lg border border-gray-200 bg-white p-4 dark:border-neutral-700 dark:bg-neutral-800">
              <h4 className="font-medium text-gray-900 dark:text-white mb-4">Coverage Stats</h4>
              <dl className="space-y-3">
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500">Total Tables with Queries</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white">
                    {existing_coverage.total_tables_with_queries}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500">Tables with Indexes</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white">
                    {existing_coverage.tables_with_indexes}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-sm text-gray-500">Total Existing Indexes</dt>
                  <dd className="text-sm font-medium text-gray-900 dark:text-white">
                    {existing_coverage.total_existing_indexes}
                  </dd>
                </div>
                <div className="flex justify-between border-t pt-3 dark:border-neutral-700">
                  <dt className="text-sm font-medium text-gray-700 dark:text-gray-300">Coverage Percentage</dt>
                  <dd className="text-sm font-bold text-green-600">
                    {existing_coverage.coverage_percentage}%
                  </dd>
                </div>
              </dl>
            </div>
          </div>
        </div>
      )}

      {/* Index Impact Simulation Modal */}
      {showSimulationModal && simulationResult && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
          <div className="bg-white dark:bg-neutral-800 rounded-xl shadow-xl w-full max-w-lg mx-4 overflow-hidden">
            {/* Modal Header */}
            <div className="flex items-center justify-between px-6 py-4 border-b border-gray-200 dark:border-neutral-700">
              <div className="flex items-center gap-3">
                <div className="p-2 bg-blue-100 dark:bg-blue-900/30 rounded-lg">
                  <FlaskConical className="h-5 w-5 text-blue-600 dark:text-blue-400" />
                </div>
                <div>
                  <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                    Index Impact Simulation
                  </h3>
                  <p className="text-sm text-gray-500 dark:text-gray-400">
                    {simulationResult.index_name}
                  </p>
                </div>
              </div>
              <button
                onClick={() => {
                  setShowSimulationModal(false);
                  setSimulationResult(null);
                }}
                className="p-2 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
              >
                <X className="h-5 w-5 text-gray-500" />
              </button>
            </div>

            {/* Modal Content */}
            <div className="px-6 py-4 space-y-4">
              {/* Columns */}
              <div className="flex flex-wrap gap-2">
                {simulationResult.columns.map((col, idx) => (
                  <span
                    key={idx}
                    className="px-2 py-1 text-xs bg-purple-100 text-purple-800 dark:bg-purple-900/30 dark:text-purple-300 rounded-full"
                  >
                    {col}
                  </span>
                ))}
              </div>

              {/* Stats Grid */}
              <div className="grid grid-cols-2 gap-4">
                <div className="p-3 bg-gray-50 dark:bg-neutral-900 rounded-lg">
                  <div className="flex items-center gap-2 text-gray-500 dark:text-gray-400 mb-1">
                    <HardDrive className="h-4 w-4" />
                    <span className="text-xs">Estimated Size</span>
                  </div>
                  <p className="text-lg font-semibold text-gray-900 dark:text-white">
                    {simulationResult.estimated_size_mb.toFixed(1)} MB
                  </p>
                </div>
                <div className="p-3 bg-gray-50 dark:bg-neutral-900 rounded-lg">
                  <div className="flex items-center gap-2 text-gray-500 dark:text-gray-400 mb-1">
                    <Clock className="h-4 w-4" />
                    <span className="text-xs">Creation Time</span>
                  </div>
                  <p className="text-lg font-semibold text-gray-900 dark:text-white">
                    {simulationResult.estimated_creation_time}
                  </p>
                </div>
                <div className="p-3 bg-gray-50 dark:bg-neutral-900 rounded-lg">
                  <div className="flex items-center gap-2 text-gray-500 dark:text-gray-400 mb-1">
                    <Database className="h-4 w-4" />
                    <span className="text-xs">Affected Queries</span>
                  </div>
                  <p className="text-lg font-semibold text-gray-900 dark:text-white">
                    {simulationResult.affected_queries.toLocaleString()}
                  </p>
                </div>
                <div className="p-3 bg-green-50 dark:bg-green-900/20 rounded-lg">
                  <div className="flex items-center gap-2 text-green-600 dark:text-green-400 mb-1">
                    <Gauge className="h-4 w-4" />
                    <span className="text-xs">Est. Improvement</span>
                  </div>
                  <p className="text-lg font-bold text-green-600 dark:text-green-400">
                    {simulationResult.estimated_improvement_pct.toFixed(1)}%
                  </p>
                </div>
              </div>

              {/* Trade-offs */}
              {simulationResult.trade_offs.length > 0 && (
                <div className="p-4 bg-amber-50 dark:bg-amber-900/20 rounded-lg border border-amber-200 dark:border-amber-900/50">
                  <div className="flex items-center gap-2 mb-2">
                    <Info className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                    <span className="text-sm font-medium text-amber-800 dark:text-amber-300">
                      Trade-offs & Considerations
                    </span>
                  </div>
                  <ul className="space-y-1">
                    {simulationResult.trade_offs.map((tradeoff, idx) => (
                      <li key={idx} className="text-sm text-amber-700 dark:text-amber-400 flex items-start gap-2">
                        <span className="mt-1.5 h-1 w-1 bg-amber-500 rounded-full flex-shrink-0" />
                        {tradeoff}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            {/* Modal Footer */}
            <div className="flex items-center justify-end gap-3 px-6 py-4 border-t border-gray-200 dark:border-neutral-700 bg-gray-50 dark:bg-neutral-900">
              <button
                onClick={() => {
                  setShowSimulationModal(false);
                  setSimulationResult(null);
                }}
                className="px-4 py-2 text-sm font-medium text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

