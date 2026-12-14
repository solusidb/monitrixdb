'use client';

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Play,
  Loader2,
  Download,
  FileJson,
  Table as TableIcon,
  History,
  RefreshCw,
  Search,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import { toast } from 'react-toastify';

const HISTORY_KEY = (clusterId: string) => `clickhouse-sql-history-${clusterId}`;
const MAX_HISTORY = 20;
const PAGE_SIZES = [30, 100, 500, 1000];

interface QueryHistoryItem {
  sql: string;
  database: string;
  runAt: number;
}

interface ClickHouseSQLEditorProps {
  clusterId: string;
}

export function ClickHouseSQLEditor({ clusterId }: ClickHouseSQLEditorProps) {
  const [database, setDatabase] = useState('default');
  const [sql, setSql] = useState('SELECT 1 AS test');
  const [tables, setTables] = useState<string[]>([]);
  const [tablesLoading, setTablesLoading] = useState(false);
  const [history, setHistory] = useState<QueryHistoryItem[]>([]);
  const [resultSearch, setResultSearch] = useState('');
  const [pageSize, setPageSize] = useState(100);
  const [page, setPage] = useState(1);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(true);
  const [tablesOpen, setTablesOpen] = useState(true);
  const editorRef = useRef<HTMLTextAreaElement>(null);
  const queryClient = useQueryClient();

  const { data: databasesData } = useQuery<string[]>({
    queryKey: ['databases', clusterId],
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/databases`);
      if (!res.ok) return [];
      const data = await res.json();
      if (Array.isArray(data)) {
        return data.map((db: any) => (typeof db === 'string' ? db : db?.name ?? db?.database_name ?? String(db))).filter(Boolean);
      }
      return [];
    },
    retry: false,
  });

  const databases = Array.isArray(databasesData) ? databasesData : [];

  useEffect(() => {
    if (databases.length && !databases.includes(database)) {
      setDatabase(databases.includes('default') ? 'default' : databases[0]);
    }
  }, [databases, database]);

  const loadHistory = useCallback(() => {
    try {
      const raw = typeof window !== 'undefined' ? localStorage.getItem(HISTORY_KEY(clusterId)) : null;
      const list = raw ? (JSON.parse(raw) as QueryHistoryItem[]) : [];
      setHistory(Array.isArray(list) ? list.slice(0, MAX_HISTORY) : []);
    } catch {
      setHistory([]);
    }
  }, [clusterId]);

  const saveToHistory = useCallback(
    (runSql: string, runDb: string) => {
      const item: QueryHistoryItem = { sql: runSql.trim(), database: runDb, runAt: Date.now() };
      const next = [item, ...history.filter((h) => h.sql !== item.sql || h.database !== item.database)].slice(0, MAX_HISTORY);
      setHistory(next);
      try {
        localStorage.setItem(HISTORY_KEY(clusterId), JSON.stringify(next));
      } catch (_) {}
    },
    [clusterId, history]
  );

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  const fetchTables = useCallback(async () => {
    if (!database) return;
    setTablesLoading(true);
    try {
      const res = await fetch(`/api/clusters/${clusterId}/query/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          database,
          sql: 'SHOW TABLES',
          timeout_seconds: 30,
          max_rows: 10000,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || data?.error?.message || 'Failed to load tables');
      const cols = data.columns || [];
      const nameCol = cols[0] || 'name';
      const rows = data.rows || [];
      setTables(rows.map((r: Record<string, unknown>) => String(r[nameCol] ?? '')).filter(Boolean));
    } catch (e) {
      setTables([]);
      toast.error(e instanceof Error ? e.message : 'Failed to load tables');
    } finally {
      setTablesLoading(false);
    }
  }, [clusterId, database]);

  useEffect(() => {
    if (database) fetchTables();
  }, [database, fetchTables]);

  const executeMutation = useMutation({
    mutationFn: async (payload: { sql: string; database: string }) => {
      const res = await fetch(`/api/clusters/${clusterId}/query/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          database: payload.database,
          sql: payload.sql.trim(),
          timeout_seconds: 60,
          max_rows: 10000,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.detail || data?.error?.message || 'Query failed');
      return data;
    },
    onSuccess: (_data, variables) => {
      saveToHistory(variables.sql, variables.database);
      queryClient.invalidateQueries({ queryKey: ['query-execute', clusterId] });
    },
    onError: (e: Error) => {
      toast.error(e.message);
    },
  });

  const result = executeMutation.data as {
    columns?: string[];
    rows?: Record<string, unknown>[];
    row_count?: number;
  } | undefined;
  const columns = result?.columns ?? [];
  const allRows = result?.rows ?? [];

  const filteredRows = resultSearch.trim()
    ? allRows.filter((row) =>
        columns.some((col) => String(row[col] ?? '').toLowerCase().includes(resultSearch.toLowerCase()))
      )
    : allRows;
  const totalFiltered = filteredRows.length;
  const totalPages = Math.max(1, Math.ceil(totalFiltered / pageSize));
  const currentPage = Math.min(page, totalPages);
  const pageRows = filteredRows.slice((currentPage - 1) * pageSize, currentPage * pageSize);

  const runQuery = useCallback(
    (sqlToRun: string) => {
      const s = (sqlToRun || sql).trim();
      if (!s) return;
      executeMutation.mutate({ sql: s, database });
    },
    [database, sql, executeMutation]
  );

  const runAll = useCallback(() => {
    runQuery(sql);
  }, [runQuery, sql]);

  const runSelected = useCallback(() => {
    const ta = editorRef.current;
    if (!ta) {
      runQuery(sql);
      return;
    }
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    const selected = start !== end ? sql.slice(start, end).trim() : sql.trim();
    runQuery(selected || sql);
  }, [sql, runQuery]);

  const runAtCursor = useCallback(() => {
    const ta = editorRef.current;
    if (!ta) {
      runQuery(sql);
      return;
    }
    const pos = ta.selectionStart;
    const parts = sql.split(';');
    let offset = 0;
    for (let i = 0; i < parts.length; i++) {
      const part = parts[i];
      const nextOffset = offset + part.length + 1;
      if (pos <= nextOffset) {
        const stmt = part.trim();
        if (stmt) runQuery(stmt + ';');
        return;
      }
      offset = nextOffset;
    }
    const last = parts[parts.length - 1]?.trim();
    if (last) runQuery(last + ';');
    else runQuery(sql);
  }, [sql, runQuery]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!editorRef.current) return;
      const target = e.target as HTMLElement;
      if (target !== editorRef.current) return;
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        if (e.shiftKey) runAtCursor();
        else runSelected();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [runSelected, runAtCursor]);

  const insertTableQuery = (tableName: string) => {
    const safe = /^[a-zA-Z_][a-zA-Z0-9_]*$/.test(tableName) ? tableName : `\`${tableName}\``;
    setSql(`SELECT * FROM ${safe} LIMIT 100`);
  };

  const exportCSV = () => {
    if (!columns.length || !pageRows.length) return;
    const header = columns.join(',');
    const lines = pageRows.map((r) =>
      columns
        .map((c) => {
          const v = r[c];
          const s = v == null ? '' : String(v);
          return s.includes(',') || s.includes('"') ? `"${s.replace(/"/g, '""')}"` : s;
        })
        .join(',')
    );
    const csv = [header, ...lines].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `clickhouse-result-${Date.now()}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportJSON = () => {
    if (!pageRows.length) return;
    const blob = new Blob([JSON.stringify(pageRows, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `clickhouse-result-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="flex gap-0 rounded-xl border border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 overflow-hidden">
      {/* Sidebar */}
      <aside
        className={`relative flex flex-col border-r border-gray-200 bg-gray-50 dark:border-neutral-800 dark:bg-neutral-800/50 ${
          sidebarCollapsed ? 'w-11' : 'w-56'
        } shrink-0 transition-[width]`}
      >
        <button
          type="button"
          onClick={() => setSidebarCollapsed((c) => !c)}
          className="absolute right-0 top-2 z-10 rounded p-1.5 text-gray-500 hover:bg-gray-200 dark:hover:bg-neutral-700"
          title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {sidebarCollapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronDown className="h-4 w-4 rotate-[-90deg]" />}
        </button>
        {!sidebarCollapsed && (
          <>
            <div className="p-3 border-b border-gray-200 dark:border-neutral-700">
              <label className="text-xs font-medium text-gray-500 dark:text-neutral-400">Database</label>
              <select
                value={database}
                onChange={(e) => setDatabase(e.target.value)}
                className="mt-1 w-full rounded border border-gray-300 bg-white px-2 py-1.5 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
              >
                {databases.map((db) => (
                  <option key={db} value={db}>{db}</option>
                ))}
                {!databases.length && <option value="default">default</option>}
              </select>
            </div>

            <div className="flex-1 overflow-auto">
              <button
                type="button"
                onClick={() => setTablesOpen((o) => !o)}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-medium text-gray-700 dark:text-neutral-300 hover:bg-gray-100 dark:hover:bg-neutral-700"
              >
                <TableIcon className="h-4 w-4 shrink-0" />
                Tables
              </button>
              {tablesOpen && (
                <div className="pb-2">
                  <div className="flex items-center gap-1 px-3">
                    <button
                      type="button"
                      onClick={() => fetchTables()}
                      disabled={tablesLoading}
                      className="rounded p-1 text-gray-500 hover:bg-gray-200 dark:hover:bg-neutral-600 disabled:opacity-50"
                      title="Refresh tables"
                    >
                      <RefreshCw className={`h-3.5 w-3.5 ${tablesLoading ? 'animate-spin' : ''}`} />
                    </button>
                    <span className="text-xs text-gray-500 dark:text-neutral-400">
                      {tablesLoading ? 'Loading…' : `${tables.length} table(s)`}
                    </span>
                  </div>
                  <ul className="mt-1 max-h-48 overflow-y-auto">
                    {tables.map((t) => (
                      <li key={t}>
                        <button
                          type="button"
                          onClick={() => insertTableQuery(t)}
                          className="w-full truncate px-3 py-1 text-left text-xs text-gray-600 hover:bg-gray-100 hover:text-gray-900 dark:text-neutral-400 dark:hover:bg-neutral-600 dark:hover:text-white"
                        >
                          {t}
                        </button>
                      </li>
                    ))}
                    {!tablesLoading && !tables.length && (
                      <li className="px-3 py-1 text-xs text-gray-400 dark:text-neutral-500">No tables</li>
                    )}
                  </ul>
                </div>
              )}

              <button
                type="button"
                onClick={() => setHistoryOpen((o) => !o)}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm font-medium text-gray-700 dark:text-neutral-300 hover:bg-gray-100 dark:hover:bg-neutral-700"
              >
                <History className="h-4 w-4 shrink-0" />
                Query history
              </button>
              {historyOpen && (
                <ul className="max-h-48 overflow-y-auto pb-2">
                  {history.slice(0, MAX_HISTORY).map((h, i) => (
                    <li key={`${h.runAt}-${i}`}>
                      <button
                        type="button"
                        onClick={() => {
                          setSql(h.sql);
                          setDatabase(h.database);
                        }}
                        className="w-full truncate px-3 py-1.5 text-left text-xs text-gray-600 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-600 dark:hover:text-white"
                        title={h.sql}
                      >
                        {h.sql.replace(/\s+/g, ' ').slice(0, 50)}
                        {h.sql.length > 50 ? '…' : ''}
                      </button>
                    </li>
                  ))}
                  {!history.length && (
                    <li className="px-3 py-1 text-xs text-gray-400 dark:text-neutral-500">No history yet</li>
                  )}
                </ul>
              )}
            </div>
          </>
        )}
      </aside>

      {/* Main: editor + results */}
      <div className="flex flex-1 flex-col min-w-0">
        <div className="border-b border-gray-200 dark:border-neutral-700 p-2 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => runSelected()}
            disabled={executeMutation.isPending || !sql.trim()}
            className="inline-flex items-center gap-2 rounded-md bg-amber-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-amber-700 disabled:opacity-50"
          >
            {executeMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            Run
          </button>
          <span className="text-xs text-gray-500 dark:text-neutral-400">Ctrl+Enter</span>
          <button
            type="button"
            onClick={runAtCursor}
            disabled={executeMutation.isPending || !sql.trim()}
            className="rounded border border-gray-300 bg-white px-2 py-1.5 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white hover:bg-gray-50 dark:hover:bg-neutral-700 disabled:opacity-50"
          >
            Run at cursor
          </button>
          <span className="text-xs text-gray-500 dark:text-neutral-400">Ctrl+Shift+Enter</span>
        </div>

        <div className="p-3">
          <textarea
            ref={editorRef}
            value={sql}
            onChange={(e) => setSql(e.target.value)}
            placeholder="SELECT ... FROM ..."
            className="w-full rounded-md border border-gray-300 bg-white p-3 font-mono text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white min-h-[160px]"
            rows={8}
            spellCheck={false}
          />
        </div>

        {executeMutation.isError && (
          <div className="mx-3 mb-2 rounded-md bg-red-50 p-3 text-sm text-red-800 dark:bg-red-900/20 dark:text-red-200">
            {(executeMutation.error as Error).message}
          </div>
        )}

        {result && (
          <div className="flex flex-1 flex-col border-t border-gray-200 dark:border-neutral-700 mx-3 mt-2 pt-3">
            <div className="flex flex-wrap items-center gap-3 mb-2">
              <span className="text-sm text-gray-600 dark:text-neutral-400">
                {totalFiltered} row(s)
                {resultSearch.trim() && ` (filtered from ${allRows.length})`}
              </span>
              <div className="flex items-center gap-2">
                <div className="relative">
                  <Search className="absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
                  <input
                    type="text"
                    value={resultSearch}
                    onChange={(e) => {
                      setResultSearch(e.target.value);
                      setPage(1);
                    }}
                    placeholder="Search in results…"
                    className="rounded border border-gray-300 bg-white pl-8 pr-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white w-44"
                  />
                </div>
                <select
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number(e.target.value));
                    setPage(1);
                  }}
                  className="rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
                >
                  {PAGE_SIZES.map((n) => (
                    <option key={n} value={n}>{n} per page</option>
                  ))}
                </select>
              </div>
              <div className="flex gap-1">
                <button
                  type="button"
                  onClick={exportCSV}
                  className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-700"
                >
                  <Download className="h-3 w-3" /> CSV
                </button>
                <button
                  type="button"
                  onClick={exportJSON}
                  className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800 hover:bg-gray-50 dark:hover:bg-neutral-700"
                >
                  <FileJson className="h-3 w-3" /> JSON
                </button>
              </div>
            </div>

            <div className="overflow-x-auto rounded-md border border-gray-200 dark:border-neutral-700">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-neutral-700">
                <thead className="bg-gray-50 dark:bg-neutral-800">
                  <tr>
                    {columns.map((col) => (
                      <th
                        key={col}
                        className="px-3 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300 whitespace-nowrap"
                      >
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                  {pageRows.map((row, i) => (
                    <tr key={i}>
                      {columns.map((col) => (
                        <td
                          key={col}
                          className="px-3 py-2 text-sm text-gray-900 dark:text-neutral-200 max-w-xs truncate"
                          title={row[col] != null ? String(row[col]) : 'NULL'}
                        >
                          {row[col] != null ? String(row[col]) : 'NULL'}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="flex items-center justify-between mt-2 text-xs text-gray-500 dark:text-neutral-400">
                <span>
                  Page {currentPage} of {totalPages}
                </span>
                <div className="flex gap-1">
                  <button
                    type="button"
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    disabled={currentPage <= 1}
                    className="rounded border border-gray-300 bg-white px-2 py-1 dark:border-neutral-600 dark:bg-neutral-800 disabled:opacity-50"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    disabled={currentPage >= totalPages}
                    className="rounded border border-gray-300 bg-white px-2 py-1 dark:border-neutral-600 dark:bg-neutral-800 disabled:opacity-50"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
