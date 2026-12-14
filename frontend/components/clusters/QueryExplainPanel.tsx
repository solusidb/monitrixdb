"use client";

import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Play,
  Loader2,
  AlertTriangle,
  TrendingUp,
  TrendingDown,
  Database,
  Zap,
  FileText,
  CheckCircle2,
  XCircle,
  Info,
  ChevronRight,
  ChevronDown,
} from 'lucide-react';
import clsx from 'clsx';

interface QueryPlanNode {
  node_type: string;
  relation_name?: string;
  alias?: string;
  startup_cost?: number;
  total_cost?: number;
  plan_rows?: number;
  plan_width?: number;
  actual_startup_time?: number;
  actual_total_time?: number;
  actual_rows?: number;
  actual_loops?: number;
  shared_hit_blocks?: number;
  shared_read_blocks?: number;
  filter?: string;
  join_type?: string;
  index_name?: string;
  index_condition?: string;
  sort_key?: string;
  group_key?: string;
  children: QueryPlanNode[];
}

interface IndexRecommendation {
  table_name: string;
  columns: string[];
  index_type: string;
  reason: string;
  estimated_benefit?: string;
  priority: 'low' | 'medium' | 'high';
}

interface CostAnalysis {
  total_cost: number;
  total_time?: number;
  total_rows?: number;
  buffer_hit_ratio?: number;
  sequential_scans: number;
  index_scans: number;
  expensive_operations: string[];
  warnings: string[];
}

interface ExplainResponse {
  query: string;
  plan: QueryPlanNode;
  raw_plan: any;
  cost_analysis: CostAnalysis;
  index_recommendations: IndexRecommendation[];
  execution_time_ms?: number;
  format: string;
}

interface QueryExplainPanelProps {
  clusterId: string;
  /** When "clickhouse", uses ClickHouse EXPLAIN (SYNTAX, PLAN, PIPELINE) and adapts UI. */
  engine?: string;
  /** Prefill the SQL box, for example from Query Fingerprints. */
  initialQuery?: string;
  /** Prefill the database name when known. */
  initialDatabase?: string;
}

export function QueryExplainPanel({ clusterId, engine, initialQuery, initialDatabase }: QueryExplainPanelProps) {
  const engineLower = (engine || '').toLowerCase();
  const isClickhouse = engineLower.includes('clickhouse');
  const isMysql =
    engineLower.includes('mysql') ||
    engineLower.includes('mariadb') ||
    engineLower.includes('percona') ||
    engineLower.includes('galera');
  const [query, setQuery] = useState(
    initialQuery ||
      (isClickhouse
        ? 'SELECT 1'
        : isMysql
          ? 'SELECT 1'
          : 'SELECT * FROM pg_stat_activity LIMIT 10;'),
  );
  const [database, setDatabase] = useState(
    initialDatabase || (isClickhouse ? 'default' : isMysql ? 'mysql' : 'postgres'),
  );
  // MySQL/MariaDB: default off — digests use ? placeholders; ANALYZE may be unsupported
  const [analyze, setAnalyze] = useState(!isMysql);
  const [verbose, setVerbose] = useState(false);
  const [buffers, setBuffers] = useState(false);
  const [expandedNodes, setExpandedNodes] = useState<Set<string>>(new Set());

  useEffect(() => {
    if (initialQuery !== undefined) {
      setQuery(initialQuery);
    }
  }, [initialQuery]);

  useEffect(() => {
    if (initialDatabase) {
      setDatabase(initialDatabase);
    }
  }, [initialDatabase]);

  const { data, isLoading, error, refetch } = useQuery<ExplainResponse>({
    queryKey: ['query-explain', clusterId, query, database, analyze, verbose, buffers, engine],
    queryFn: async () => {
      const response = await fetch(`/api/clusters/${clusterId}/queries/explain`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(
          isClickhouse
            ? { query, database, format: 'json' }
            : { query, database, analyze, verbose, buffers, format: 'json' }
        ),
      });

      if (!response.ok) {
        const errorData = await response.json().catch(() => ({}));
        throw new Error(errorData.error || errorData.detail || 'Failed to explain query');
      }

      return response.json();
    },
    enabled: false, // Only run on manual trigger
    retry: false,
  });

  const handleExplain = () => {
    if (!query.trim()) {
      return;
    }
    setExpandedNodes(new Set()); // Reset expanded nodes
    refetch();
  };

  const toggleNode = (nodeId: string) => {
    const newExpanded = new Set(expandedNodes);
    if (newExpanded.has(nodeId)) {
      newExpanded.delete(nodeId);
    } else {
      newExpanded.add(nodeId);
    }
    setExpandedNodes(newExpanded);
  };

  const getNodeId = (node: QueryPlanNode, path: string = ''): string => {
    return `${path}-${node.node_type}-${node.relation_name || ''}-${node.alias || ''}`;
  };

  const renderPlanNode = (node: QueryPlanNode, level: number = 0, path: string = ''): JSX.Element => {
    const nodeId = getNodeId(node, path);
    const isExpanded = expandedNodes.has(nodeId);
    const hasChildren = node.children && node.children.length > 0;

    const costColor = node.total_cost
      ? node.total_cost > 1000
        ? 'text-red-600 dark:text-red-400'
        : node.total_cost > 100
          ? 'text-orange-600 dark:text-orange-400'
          : 'text-green-600 dark:text-green-400'
      : 'text-gray-600 dark:text-gray-400';

    const timeColor = node.actual_total_time
      ? node.actual_total_time > 100
        ? 'text-red-600 dark:text-red-400'
        : node.actual_total_time > 10
          ? 'text-orange-600 dark:text-orange-400'
          : 'text-green-600 dark:text-green-400'
      : 'text-gray-600 dark:text-gray-400';

    return (
      <div key={nodeId} className="select-none">
        <div
          className={clsx(
            'flex items-start gap-2 p-3 rounded-lg border transition-colors',
            level === 0
              ? 'bg-purple-50 dark:bg-purple-900/20 border-purple-200 dark:border-purple-800'
              : 'bg-white dark:bg-neutral-900 border-gray-200 dark:border-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-800',
            level > 0 && 'ml-4'
          )}
        >
          {hasChildren && (
            <button
              onClick={() => toggleNode(nodeId)}
              className="mt-0.5 flex-shrink-0"
            >
              {isExpanded ? (
                <ChevronDown className="h-4 w-4 text-gray-500" />
              ) : (
                <ChevronRight className="h-4 w-4 text-gray-500" />
              )}
            </button>
          )}
          {!hasChildren && <div className="w-5" />}

          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-semibold text-gray-900 dark:text-white">
                {node.node_type}
              </span>
              {node.relation_name && (
                <span className="text-sm text-blue-600 dark:text-blue-400">
                  on {node.relation_name}
                </span>
              )}
              {node.alias && node.alias !== node.relation_name && (
                <span className="text-xs text-gray-500 dark:text-gray-400">
                  ({node.alias})
                </span>
              )}
              {node.index_name && (
                <span className="text-xs px-2 py-0.5 rounded bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300">
                  using {node.index_name}
                </span>
              )}
            </div>

            <div className="mt-2 grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
              {node.total_cost !== null && node.total_cost !== undefined && (
                <div>
                  <span className="text-gray-500 dark:text-gray-400">Cost: </span>
                  <span className={clsx('font-medium', costColor)}>
                    {node.startup_cost?.toFixed(2) || '0.00'}..{node.total_cost.toFixed(2)}
                  </span>
                </div>
              )}
              {node.actual_total_time !== null && node.actual_total_time !== undefined && (
                <div>
                  <span className="text-gray-500 dark:text-gray-400">Time: </span>
                  <span className={clsx('font-medium', timeColor)}>
                    {node.actual_startup_time?.toFixed(2) || '0.00'}..{node.actual_total_time.toFixed(2)}ms
                  </span>
                </div>
              )}
              {node.plan_rows !== null && node.plan_rows !== undefined && (
                <div>
                  <span className="text-gray-500 dark:text-gray-400">Rows: </span>
                  <span className="font-medium text-gray-700 dark:text-gray-300">
                    {node.plan_rows.toLocaleString()}
                    {node.actual_rows !== null && node.actual_rows !== undefined && node.actual_rows !== node.plan_rows && (
                      <span className="text-orange-600 dark:text-orange-400 ml-1">
                        (actual: {node.actual_rows.toLocaleString()})
                      </span>
                    )}
                  </span>
                </div>
              )}
              {node.actual_loops && node.actual_loops > 1 && (
                <div>
                  <span className="text-gray-500 dark:text-gray-400">Loops: </span>
                  <span className="font-medium text-gray-700 dark:text-gray-300">
                    {node.actual_loops}
                  </span>
                </div>
              )}
            </div>

            {node.filter && (
              <div className="mt-1 text-xs text-gray-600 dark:text-gray-400">
                <span className="font-medium">Filter: </span>
                <code className="px-1 py-0.5 rounded bg-gray-100 dark:bg-neutral-800 text-gray-800 dark:text-gray-200">
                  {node.filter}
                </code>
              </div>
            )}

            {node.index_condition && (
              <div className="mt-1 text-xs text-gray-600 dark:text-gray-400">
                <span className="font-medium">Index Cond: </span>
                <code className="px-1 py-0.5 rounded bg-gray-100 dark:bg-neutral-800 text-gray-800 dark:text-gray-200">
                  {node.index_condition}
                </code>
              </div>
            )}

            {node.sort_key && (
              <div className="mt-1 text-xs text-gray-600 dark:text-gray-400">
                <span className="font-medium">Sort Key: </span>
                <code className="px-1 py-0.5 rounded bg-gray-100 dark:bg-neutral-800 text-gray-800 dark:text-gray-200">
                  {node.sort_key}
                </code>
              </div>
            )}
          </div>
        </div>

        {hasChildren && isExpanded && (
          <div className="mt-2 space-y-2">
            {node.children.map((child, idx) =>
              renderPlanNode(child, level + 1, `${path}-${idx}`)
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      {/* Query Input Section */}
      <div className="rounded-xl border border-gray-200 bg-white p-6 dark:bg-neutral-900 dark:border-neutral-800">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">
          {isClickhouse ? 'ClickHouse EXPLAIN' : isMysql ? 'MySQL / MariaDB EXPLAIN' : 'Query Explain'}
        </h3>

        <div className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
              Database
            </label>
            <input
              type="text"
              value={database}
              onChange={(e) => setDatabase(e.target.value)}
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              placeholder={isClickhouse ? 'default' : isMysql ? 'mysql' : 'postgres'}
            />
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
              SQL Query
            </label>
            <textarea
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              rows={6}
              className="w-full rounded-lg border border-gray-300 bg-white px-3 py-2 font-mono text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              placeholder={
                isClickhouse
                  ? 'SELECT 1'
                  : isMysql
                    ? 'SELECT c FROM sbtest1 WHERE id = 1'
                    : 'SELECT * FROM table_name WHERE condition;'
              }
            />
          </div>

          {!isClickhouse && (
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={analyze}
                  onChange={(e) => setAnalyze(e.target.checked)}
                  className="rounded border-gray-300"
                />
                <span className="text-sm text-gray-700 dark:text-gray-300">ANALYZE</span>
              </label>
              {!isMysql && (
                <>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={verbose}
                      onChange={(e) => setVerbose(e.target.checked)}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-gray-300">VERBOSE</span>
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={buffers}
                      onChange={(e) => setBuffers(e.target.checked)}
                      className="rounded border-gray-300"
                    />
                    <span className="text-sm text-gray-700 dark:text-gray-300">BUFFERS</span>
                  </label>
                </>
              )}
            </div>
          )}

          <button
            onClick={handleExplain}
            disabled={isLoading || !query.trim()}
            className={clsx(
              'inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium text-white transition',
              isLoading || !query.trim()
                ? 'bg-gray-400 cursor-not-allowed'
                : 'bg-purple-600 hover:bg-purple-700'
            )}
          >
            {isLoading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Explaining...
              </>
            ) : (
              <>
                <Play className="h-4 w-4" />
                Explain Query
              </>
            )}
          </button>
        </div>
      </div>

      {/* Error Display */}
      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-5 w-5 text-red-600 dark:text-red-400" />
            <div>
              <h4 className="font-semibold text-red-800 dark:text-red-300">Error</h4>
              <p className="text-sm text-red-700 dark:text-red-400">
                {error instanceof Error ? error.message : 'Failed to explain query'}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Results */}
      {data && (
        <div className="space-y-6">
          {/* ClickHouse: SYNTAX / PLAN / PIPELINE */}
          {data.plan?.node_type === 'ClickHouse' && data.raw_plan && typeof data.raw_plan === 'object' && (
            <div className="space-y-4">
              {['syntax', 'plan', 'pipeline'].map((key) => {
                const value = data.raw_plan[key];
                if (value == null || value === '') return null;
                const label = key.charAt(0).toUpperCase() + key.slice(1);
                return (
                  <div
                    key={key}
                    className="rounded-xl border border-gray-200 bg-white p-4 dark:bg-neutral-900 dark:border-neutral-800"
                  >
                    <h3 className="text-sm font-semibold text-gray-900 dark:text-white mb-2">
                      EXPLAIN {label.toUpperCase()}
                    </h3>
                    <pre className="overflow-x-auto rounded-lg bg-gray-50 dark:bg-neutral-800 p-4 text-sm font-mono text-gray-800 dark:text-gray-200 whitespace-pre-wrap break-words">
                      {String(value)}
                    </pre>
                  </div>
                );
              })}
            </div>
          )}

          {/* PostgreSQL: Cost Analysis Summary */}
          {data.plan?.node_type !== 'ClickHouse' && (
          <div className="rounded-xl border border-gray-200 bg-white p-6 dark:bg-neutral-900 dark:border-neutral-800">
            <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">
              Cost Analysis
            </h3>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              <div className="p-4 rounded-lg bg-blue-50 dark:bg-blue-900/20">
                <div className="text-sm text-blue-600 dark:text-blue-400">Total Cost</div>
                <div className="text-2xl font-bold text-blue-900 dark:text-blue-300">
                  {data.cost_analysis.total_cost.toFixed(2)}
                </div>
              </div>

              {data.cost_analysis.total_time && (
                <div className="p-4 rounded-lg bg-purple-50 dark:bg-purple-900/20">
                  <div className="text-sm text-purple-600 dark:text-purple-400">Total Time</div>
                  <div className="text-2xl font-bold text-purple-900 dark:text-purple-300">
                    {data.cost_analysis.total_time.toFixed(2)}ms
                  </div>
                </div>
              )}

              <div className="p-4 rounded-lg bg-green-50 dark:bg-green-900/20">
                <div className="text-sm text-green-600 dark:text-green-400">Index Scans</div>
                <div className="text-2xl font-bold text-green-900 dark:text-green-300">
                  {data.cost_analysis.index_scans}
                </div>
              </div>

              <div className="p-4 rounded-lg bg-orange-50 dark:bg-orange-900/20">
                <div className="text-sm text-orange-600 dark:text-orange-400">Seq Scans</div>
                <div className="text-2xl font-bold text-orange-900 dark:text-orange-300">
                  {data.cost_analysis.sequential_scans}
                </div>
              </div>
            </div>

            {data.cost_analysis.buffer_hit_ratio !== null && data.cost_analysis.buffer_hit_ratio !== undefined && (
              <div className="mt-4">
                <div className="flex items-center justify-between text-sm mb-1">
                  <span className="text-gray-600 dark:text-gray-400">Buffer Hit Ratio</span>
                  <span className="font-medium text-gray-900 dark:text-white">
                    {(data.cost_analysis.buffer_hit_ratio * 100).toFixed(1)}%
                  </span>
                </div>
                <div className="w-full bg-gray-200 rounded-full h-2 dark:bg-neutral-700">
                  <div
                    className={clsx(
                      'h-2 rounded-full',
                      data.cost_analysis.buffer_hit_ratio > 0.9
                        ? 'bg-green-500'
                        : data.cost_analysis.buffer_hit_ratio > 0.7
                          ? 'bg-yellow-500'
                          : 'bg-red-500'
                    )}
                    style={{ width: `${data.cost_analysis.buffer_hit_ratio * 100}%` }}
                  />
                </div>
              </div>
            )}

            {data.cost_analysis.warnings.length > 0 && (
              <div className="mt-4 space-y-2">
                {data.cost_analysis.warnings.map((warning, idx) => (
                  <div
                    key={idx}
                    className="flex items-start gap-2 p-2 rounded bg-yellow-50 dark:bg-yellow-900/20 text-sm text-yellow-800 dark:text-yellow-300"
                  >
                    <AlertTriangle className="h-4 w-4 mt-0.5 flex-shrink-0" />
                    <span>{warning}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
          )}

          {/* Index Recommendations - PostgreSQL only */}
          {data.plan?.node_type !== 'ClickHouse' && data.index_recommendations.length > 0 && (
            <div className="rounded-xl border border-gray-200 bg-white p-6 dark:bg-neutral-900 dark:border-neutral-800">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white mb-4">
                Index Recommendations
              </h3>

              <div className="space-y-3">
                {data.index_recommendations.map((rec, idx) => (
                  <div
                    key={idx}
                    className={clsx(
                      'p-4 rounded-lg border',
                      rec.priority === 'high'
                        ? 'border-red-200 bg-red-50 dark:border-red-800 dark:bg-red-900/20'
                        : rec.priority === 'medium'
                          ? 'border-orange-200 bg-orange-50 dark:border-orange-800 dark:bg-orange-900/20'
                          : 'border-blue-200 bg-blue-50 dark:border-blue-800 dark:bg-blue-900/20'
                    )}
                  >
                    <div className="flex items-start justify-between">
                      <div className="flex-1">
                        <div className="flex items-center gap-2 mb-1">
                          <Database className="h-4 w-4 text-gray-600 dark:text-gray-400" />
                          <span className="font-semibold text-gray-900 dark:text-white">
                            {rec.table_name}
                          </span>
                          <span className={clsx(
                            'text-xs px-2 py-0.5 rounded',
                            rec.priority === 'high'
                              ? 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300'
                              : rec.priority === 'medium'
                                ? 'bg-orange-100 text-orange-700 dark:bg-orange-900/30 dark:text-orange-300'
                                : 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300'
                          )}>
                            {rec.priority.toUpperCase()}
                          </span>
                        </div>
                        <div className="text-sm text-gray-600 dark:text-gray-400 mt-1">
                          <code className="px-2 py-1 rounded bg-gray-100 dark:bg-neutral-800 text-gray-800 dark:text-gray-200">
                            CREATE INDEX ON {rec.table_name} ({rec.columns.join(', ')});
                          </code>
                        </div>
                        <div className="text-sm text-gray-600 dark:text-gray-400 mt-2">
                          {rec.reason}
                        </div>
                        {rec.estimated_benefit && (
                          <div className="text-xs text-gray-500 dark:text-gray-500 mt-1">
                            {rec.estimated_benefit}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Query Plan Tree - PostgreSQL only */}
          {data.plan?.node_type !== 'ClickHouse' && (
          <div className="rounded-xl border border-gray-200 bg-white p-6 dark:bg-neutral-900 dark:border-neutral-800">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-gray-900 dark:text-white">
                Execution Plan
              </h3>
              {data.execution_time_ms != null && (
                <span className="text-sm text-gray-500 dark:text-gray-400">
                  Executed in {data.execution_time_ms.toFixed(2)}ms
                </span>
              )}
            </div>

            <div className="space-y-2">
              {renderPlanNode(data.plan)}
            </div>
          </div>
          )}
        </div>
      )}
    </div>
  );
}



















