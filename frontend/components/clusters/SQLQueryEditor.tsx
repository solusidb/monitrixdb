'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Play, Loader2, Download, FileJson } from 'lucide-react';
import { toast } from 'react-toastify';

const SQL_KEYWORDS = [
  'SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'NOT', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'FULL', 'OUTER', 'CROSS',
  'ON', 'GROUP', 'BY', 'ORDER', 'HAVING', 'LIMIT', 'OFFSET', 'AS', 'DISTINCT', 'INSERT', 'INTO', 'VALUES',
  'UPDATE', 'SET', 'DELETE', 'CREATE', 'ALTER', 'DROP', 'TABLE', 'INDEX', 'VIEW', 'WITH', 'UNION', 'ALL',
  'CASE', 'WHEN', 'THEN', 'ELSE', 'END', 'NULL', 'IN', 'EXISTS', 'LIKE', 'ILIKE', 'BETWEEN', 'IS',
  'TRUE', 'FALSE', 'ASC', 'DESC', 'RETURNING', 'COUNT', 'SUM', 'AVG', 'MIN', 'MAX', 'COALESCE', 'NOW',
];

const TABLE_LEADERS = new Set(['FROM', 'JOIN', 'UPDATE', 'INTO', 'TABLE', 'TRUNCATE']);
const COLUMN_LEADERS = new Set(['SELECT', 'WHERE', 'AND', 'OR', 'ON', 'SET', 'BY', 'HAVING', 'RETURNING', 'WHEN', 'THEN']);
const ALIAS_STOP = new Set(['WHERE', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'FULL', 'OUTER', 'CROSS', 'ON', 'GROUP', 'ORDER', 'LIMIT', 'OFFSET', 'UNION', 'SET', 'RETURNING']);

type CatalogColumn = { name: string; type?: string };
type CatalogTable = { schema: string; name: string; columns: CatalogColumn[] };
type Suggestion = { key: string; label: string; detail: string; insert: string; kind: 'keyword' | 'schema' | 'table' | 'column' | 'psql' };

const PSQL_COMMANDS = [
  { cmd: '\\d', detail: 'describe or list relations' },
  { cmd: '\\dt', detail: 'list tables' },
  { cmd: '\\dv', detail: 'list views' },
  { cmd: '\\dm', detail: 'list materialized views' },
  { cmd: '\\di', detail: 'list indexes' },
  { cmd: '\\ds', detail: 'list sequences' },
  { cmd: '\\dn', detail: 'list schemas' },
  { cmd: '\\du', detail: 'list roles' },
  { cmd: '\\df', detail: 'list functions' },
  { cmd: '\\l', detail: 'list databases' },
  { cmd: '\\c', detail: 'switch database' },
  { cmd: '\\?', detail: 'show psql commands' },
];

function quoteIdent(name: string, dialect: 'postgres' | 'mysql' = 'postgres'): string {
  if (/^[a-z_][a-z0-9_]*$/.test(name)) return name;
  if (dialect === 'mysql') {
    return `\`${name.replace(/`/g, '``')}\``;
  }
  return `"${name.replace(/"/g, '""')}"`;
}

function tokenAtCaret(sql: string, caret: number): { prefix: string; qualifier: string | null; start: number } {
  const left = sql.slice(0, caret);
  const match = left.match(/(?:([A-Za-z_][\w$]*)\.)?([A-Za-z_][\w$]*)?$/);
  const prefix = match?.[2] || '';
  const qualifier = match?.[1] || null;
  return { prefix, qualifier, start: caret - prefix.length };
}

function aliasMap(sql: string): Record<string, { schema?: string; table: string }> {
  const map: Record<string, { schema?: string; table: string }> = {};
  const pattern = /\b(?:FROM|JOIN|UPDATE)\s+(?:([A-Za-z_][\w$]*)\.)?([A-Za-z_][\w$]*)(?:\s+(?:AS\s+)?([A-Za-z_][\w$]*))?/gi;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(sql))) {
    const alias = match[3];
    if (!alias || ALIAS_STOP.has(alias.toUpperCase())) continue;
    map[alias.toLowerCase()] = { schema: match[1], table: match[2] };
  }
  return map;
}

function suggestionsFor(
  sql: string,
  caret: number,
  tables: CatalogTable[],
  dialect: 'postgres' | 'mysql' = 'postgres',
): Suggestion[] {
  const lineBreak = sql.lastIndexOf('\n', Math.max(0, caret - 1));
  const line = sql.slice(lineBreak + 1, caret);
  if (dialect === 'postgres' && line.trimStart().startsWith('\\')) {
    const typed = line.trim();
    const space = typed.search(/\s/);
    if (space === -1) {
      return PSQL_COMMANDS
        .filter((item) => item.cmd.startsWith(typed.toLowerCase()))
        .map((item) => ({
          key: `psql:${item.cmd}`,
          label: item.cmd,
          detail: item.detail,
          insert: `${item.cmd} `,
          kind: 'psql' as const,
        }));
    }
    const arg = typed.slice(space + 1).toLowerCase();
    return tables
      .filter((table) => `${table.schema}.${table.name}`.toLowerCase().startsWith(arg) || table.name.toLowerCase().startsWith(arg))
      .slice(0, 12)
      .map((table) => ({
        key: `psql-rel:${table.schema}.${table.name}`,
        label: `${table.schema}.${table.name}`,
        detail: 'relation',
        insert: `${table.schema}.${table.name}`,
        kind: 'psql' as const,
      }));
  }
  const token = tokenAtCaret(sql, caret);
  const prefix = token.prefix.toLowerCase();
  const before = sql.slice(0, token.qualifier ? token.start - token.qualifier.length - 1 : token.start);
  const words = before.toUpperCase().match(/[A-Z_]+/g) || [];
  const leader = words[words.length - 1] || '';
  const qualifier = token.qualifier?.toLowerCase() || '';
  const aliases = aliasMap(sql.slice(0, caret));
  const items: Suggestion[] = [];
  const seen = new Set<string>();
  const push = (item: Suggestion) => {
    if (seen.has(item.key)) return;
    seen.add(item.key);
    items.push(item);
  };
  const starts = (value: string) => !prefix || value.toLowerCase().startsWith(prefix);

  if (qualifier) {
    const schemaTables = tables.filter((table) => table.schema.toLowerCase() === qualifier);
    if (schemaTables.length) {
      schemaTables.filter((table) => starts(table.name)).forEach((table) => {
        push({
          key: `table:${table.schema}.${table.name}`,
          label: table.name,
          detail: table.schema,
          insert: quoteIdent(table.name, dialect),
          kind: 'table',
        });
      });
    }
    const named = tables.filter((table) => table.name.toLowerCase() === qualifier || aliases[qualifier]?.table.toLowerCase() === table.name.toLowerCase());
    named.forEach((table) => {
      table.columns.filter((column) => starts(column.name)).forEach((column) => {
        push({
          key: `column:${table.schema}.${table.name}.${column.name}`,
          label: column.name,
          detail: column.type || 'column',
          insert: quoteIdent(column.name, dialect),
          kind: 'column',
        });
      });
    });
    return rank(items, prefix).slice(0, 12);
  }

  const wantTables = TABLE_LEADERS.has(leader);
  const wantColumns = COLUMN_LEADERS.has(leader);
  if (prefix) {
    SQL_KEYWORDS.filter((word) => word.toLowerCase().startsWith(prefix)).forEach((word) => {
      push({ key: `kw:${word}`, label: word, detail: 'keyword', insert: `${word} `, kind: 'keyword' });
    });
  }
  if (wantTables || prefix) {
    tables.filter((table) => starts(table.name) || starts(table.schema)).forEach((table) => {
      push({
        key: `rel:${table.schema}.${table.name}`,
        label: `${table.schema}.${table.name}`,
        detail: 'table',
        insert: `${quoteIdent(table.schema, dialect)}.${quoteIdent(table.name, dialect)}`,
        kind: 'table',
      });
    });
  }
  if (wantColumns) {
    tables.forEach((table) => {
      table.columns.filter((column) => starts(column.name)).slice(0, 8).forEach((column) => {
        push({
          key: `col:${table.schema}.${table.name}.${column.name}`,
          label: column.name,
          detail: `${table.schema}.${table.name}`,
          insert: quoteIdent(column.name, dialect),
          kind: 'column',
        });
      });
    });
  }
  if (!prefix && !TABLE_LEADERS.has(leader) && !COLUMN_LEADERS.has(leader)) return [];
  return rank(items, prefix).slice(0, 12);
}

function rank(items: Suggestion[], prefix: string): Suggestion[] {
  const order = { keyword: 0, psql: 0, table: 1, column: 2, schema: 3 };
  return items.sort((a, b) => {
    const aStart = a.label.toLowerCase().startsWith(prefix) ? 0 : 1;
    const bStart = b.label.toLowerCase().startsWith(prefix) ? 0 : 1;
    if (aStart !== bStart) return aStart - bStart;
    if (order[a.kind] !== order[b.kind]) return order[a.kind] - order[b.kind];
    return a.label.localeCompare(b.label);
  });
}

interface SQLQueryEditorProps {
  clusterId: string;
  /** Default database when list is empty or for initial selection (e.g. "default" for ClickHouse). */
  defaultDatabase?: string;
  /** SQL dialect — MySQL hides psql meta-commands and uses backtick quoting. */
  dialect?: 'postgres' | 'mysql';
}

export function SQLQueryEditor({
  clusterId,
  defaultDatabase = 'postgres',
  dialect = 'postgres',
}: SQLQueryEditorProps) {
  const [database, setDatabase] = useState(defaultDatabase);
  const [sql, setSql] = useState(
    dialect === 'mysql' ? 'SELECT 1 AS test;' : defaultDatabase === 'postgres' ? 'SELECT 1 as test;' : 'SELECT 1 AS test',
  );
  const [caret, setCaret] = useState(0);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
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
  const { data: catalog } = useQuery<{ tables?: CatalogTable[] }>({
    queryKey: ['sql-suggest', clusterId, database],
    enabled: Boolean(database),
    staleTime: 60_000,
    queryFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/query/suggest?database=${encodeURIComponent(database)}`);
      if (!res.ok) return { tables: [] };
      return res.json();
    },
  });
  const tables = catalog?.tables ?? [];
  const suggestions = useMemo(
    () => (suggestOpen ? suggestionsFor(sql, caret, tables, dialect) : []),
    [suggestOpen, sql, caret, tables, dialect],
  );
  useEffect(() => {
    setActiveIndex(0);
  }, [suggestions.map((item) => item.key).join('|')]);

  const rememberCaret = (element: HTMLTextAreaElement) => {
    setCaret(element.selectionStart ?? 0);
  };

  const applySuggestion = (item: Suggestion) => {
    const element = editorRef.current;
    const position = element?.selectionStart ?? caret;
    let start = tokenAtCaret(sql, position).start;
    if (item.kind === 'psql') {
      const lineBreak = sql.lastIndexOf('\n', Math.max(0, position - 1));
      const from = lineBreak + 1;
      const typed = sql.slice(from, position);
      const indent = typed.length - typed.trimStart().length;
      const command = typed.trimStart();
      const space = command.search(/\s/);
      start = space === -1 || item.insert.startsWith('\\') ? from + indent : from + indent + space + 1;
    }
    const token = { start };
    const next = sql.slice(0, token.start) + item.insert + sql.slice(position);
    const nextCaret = token.start + item.insert.length;
    setSql(next);
    setCaret(nextCaret);
    setSuggestOpen(true);
    requestAnimationFrame(() => {
      element?.focus();
      element?.setSelectionRange(nextCaret, nextCaret);
    });
  };

  useEffect(() => {
    if (databases.length && !databases.includes(database)) {
      setDatabase(databases.includes(defaultDatabase) ? defaultDatabase : databases[0]);
    }
  }, [databases, database, defaultDatabase]);

  const executeMutation = useMutation({
    mutationFn: async () => {
      const res = await fetch(`/api/clusters/${clusterId}/query/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ database, sql: sql.trim(), timeout_seconds: 30, max_rows: 10000 }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.error?.message || data?.detail || 'Query failed');
      if (data?.command === '\\c' || data?.command === 'connect') {
        const name = String(data.database || '');
        if (!databases.includes(name)) {
          throw new Error(`Database ${name} was not found`);
        }
        setDatabase(name);
      }
      return data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['query-execute', clusterId] });
    },
    onError: (e: Error) => {
      toast.error(e.message);
    },
  });

  const result = executeMutation.data as { columns?: string[]; rows?: Record<string, unknown>[]; row_count?: number; notice?: string } | undefined;
  const columns = result?.columns ?? [];
  const rows = result?.rows ?? [];

  const exportCSV = () => {
    if (!columns.length || !rows.length) return;
    const header = columns.join(',');
    const lines = rows.map((r) => columns.map((c) => {
      const v = r[c];
      const s = v == null ? '' : String(v);
      return s.includes(',') || s.includes('"') ? `"${s.replace(/"/g, '""')}"` : s;
    }).join(','));
    const csv = [header, ...lines].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `query-result-${Date.now()}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportJSON = () => {
    if (!rows.length) return;
    const blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `query-result-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <label className="text-sm font-medium text-gray-700 dark:text-neutral-300">Database</label>
        <select
          value={database}
          onChange={(e) => setDatabase(e.target.value)}
          className="rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
        >
          {databases.map((db) => (
            <option key={db} value={db}>{db}</option>
          ))}
          {!databases.length && <option value={defaultDatabase}>{defaultDatabase}</option>}
        </select>
        <button
          onClick={() => executeMutation.mutate()}
          disabled={executeMutation.isPending || !sql.trim()}
          className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {executeMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          Run
        </button>
      </div>
      <div className="relative">
        <textarea
          ref={editorRef}
          value={sql}
          onChange={(e) => {
            setSql(e.target.value);
            rememberCaret(e.target);
            setSuggestOpen(true);
          }}
          onKeyUp={(e) => {
            if (['ArrowDown', 'ArrowUp', 'Enter', 'Tab', 'Escape'].includes(e.key)) return;
            rememberCaret(e.currentTarget);
          }}
          onClick={(e) => {
            rememberCaret(e.currentTarget);
            setSuggestOpen(true);
          }}
          onBlur={() => {
            window.setTimeout(() => setSuggestOpen(false), 150);
          }}
          onKeyDown={(e) => {
            if (!suggestOpen || suggestions.length === 0) return;
            if (e.key === 'ArrowDown') {
              e.preventDefault();
              setActiveIndex((index) => (index + 1) % suggestions.length);
            } else if (e.key === 'ArrowUp') {
              e.preventDefault();
              setActiveIndex((index) => (index - 1 + suggestions.length) % suggestions.length);
            } else if (e.key === 'Escape') {
              e.preventDefault();
              setSuggestOpen(false);
            } else if (e.key === 'Tab' || e.key === 'Enter') {
              e.preventDefault();
              applySuggestion(suggestions[Math.min(activeIndex, suggestions.length - 1)]);
            }
          }}
          placeholder="SELECT * FROM ..."
          className="w-full rounded-md border border-gray-300 bg-white p-3 font-mono text-sm dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
          rows={8}
          spellCheck={false}
        />
        {suggestOpen && suggestions.length > 0 && (
          <ul className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-md border border-gray-200 bg-white shadow-lg dark:border-neutral-700 dark:bg-neutral-900">
            {suggestions.map((item, index) => (
              <li key={item.key}>
                <button
                  type="button"
                  onMouseDown={(event) => {
                    event.preventDefault();
                    applySuggestion(item);
                  }}
                  className={`flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left text-sm ${
                    index === activeIndex
                      ? 'bg-indigo-50 text-indigo-900 dark:bg-indigo-950 dark:text-indigo-100'
                      : 'text-gray-800 hover:bg-gray-50 dark:text-neutral-200 dark:hover:bg-neutral-800'
                  }`}
                >
                  <span className="font-mono">{item.label}</span>
                  <span className="truncate text-xs text-gray-500 dark:text-neutral-400">{item.detail}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {executeMutation.isError && (
        <div className="rounded-md bg-red-50 p-3 text-sm text-red-800 dark:bg-red-900/20 dark:text-red-200">
          {(executeMutation.error as Error).message}
        </div>
      )}
      {result && (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-sm text-gray-600 dark:text-neutral-400">
              {result.notice ? `${result.notice} ` : ''}
              {result.row_count ?? rows.length} row(s)
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={exportCSV}
                className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800"
              >
                <Download className="h-3 w-3" /> CSV
              </button>
              <button
                type="button"
                onClick={exportJSON}
                className="inline-flex items-center gap-1 rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-neutral-600 dark:bg-neutral-800"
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
                    <th key={col} className="px-3 py-2 text-left text-xs font-medium text-gray-700 dark:text-neutral-300">
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-200 bg-white dark:divide-neutral-700 dark:bg-neutral-900">
                {rows.map((row, i) => (
                  <tr key={i}>
                    {columns.map((col) => (
                      <td key={col} className="whitespace-nowrap px-3 py-2 text-sm text-gray-900 dark:text-neutral-200">
                        {row[col] != null ? String(row[col]) : 'NULL'}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
