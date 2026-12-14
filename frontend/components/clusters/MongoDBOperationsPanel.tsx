"use client";

import { useEffect, useMemo, useState } from 'react';
import { Loader2, Play, History, AlertTriangle, ShieldCheck } from 'lucide-react';
import { toast } from 'react-toastify';

type MongoOp =
  | 'insertOne'
  | 'insertMany'
  | 'find'
  | 'findOne'
  | 'updateOne'
  | 'updateMany'
  | 'deleteOne'
  | 'deleteMany'
  | 'aggregate'
  | 'createIndex'
  | 'listIndexes';

interface MongoDBOperationsPanelProps {
  clusterId: string;
}

type HistoryItem = {
  ts: string;
  operation: MongoOp;
  database: string;
  collection: string;
  ok: boolean;
  summary: string;
};

type ExecutionContext = {
  target_host?: string;
  target_port?: number;
  ssh_user?: string;
  mongo_auth_mode?: string;
};

type OperationContext = {
  cluster_name?: string;
  engine?: string;
  target_host?: string;
  target_port?: number;
  ssh_user?: string;
  mongodb_user?: string;
  auth_db?: string;
  auth_enabled?: boolean;
  credential_source?: string;
};

type ServerHistoryItem = {
  id: string;
  timestamp?: string;
  status: string;
  user_id?: string;
  user_email?: string;
  username?: string;
  details?: Record<string, any>;
  error_message?: string;
};

const TEMPLATES: Array<{
  id: string;
  label: string;
  operation: MongoOp;
  database: string;
  collection: string;
  filter?: string;
  document?: string;
  documents?: string;
  update?: string;
  projection?: string;
  sort?: string;
  pipeline?: string;
  indexKeys?: string;
  indexOptions?: string;
  limit?: number;
  skip?: number;
}> = [
  {
    id: 'find-active-users',
    label: 'Find active users',
    operation: 'find',
    database: 'admin',
    collection: 'users',
    filter: '{"status":"active"}',
    projection: '{"_id":1,"name":1,"email":1}',
    sort: '{"createdAt":-1}',
    limit: 20,
    skip: 0,
  },
  {
    id: 'insert-user',
    label: 'Insert one user',
    operation: 'insertOne',
    database: 'admin',
    collection: 'users',
    document: '{"name":"Alice","email":"alice@example.com","status":"active"}',
  },
  {
    id: 'bulk-disable',
    label: 'Update many: disable inactive accounts',
    operation: 'updateMany',
    database: 'admin',
    collection: 'users',
    filter: '{"lastLogin":{"$lt":"2026-01-01"}}',
    update: '{"$set":{"status":"inactive"}}',
  },
  {
    id: 'top-customers',
    label: 'Aggregation: top customers',
    operation: 'aggregate',
    database: 'admin',
    collection: 'orders',
    pipeline:
      '[{"$match":{"status":"paid"}},{"$group":{"_id":"$customerId","totalSpent":{"$sum":"$total"}}},{"$sort":{"totalSpent":-1}},{"$limit":10}]',
  },
  {
    id: 'email-index',
    label: 'Create unique email index',
    operation: 'createIndex',
    database: 'admin',
    collection: 'users',
    indexKeys: '{"email":1}',
    indexOptions: '{"unique":true,"name":"idx_users_email_unique"}',
  },
];

function safeJsonParse(input: string, label: string) {
  try {
    return input.trim() ? JSON.parse(input) : undefined;
  } catch {
    throw new Error(`${label} is not valid JSON`);
  }
}

function operationLabel(operation: string): string {
  return operation.replace(/([a-z])([A-Z])/g, '$1 $2');
}

export function MongoDBOperationsPanel({ clusterId }: MongoDBOperationsPanelProps) {
  const historyKey = `mongodb-ops-history-${clusterId}`;
  const [operation, setOperation] = useState<MongoOp>('find');
  const [database, setDatabase] = useState('admin');
  const [collection, setCollection] = useState('users');
  const [filter, setFilter] = useState('{"status":"active"}');
  const [document, setDocument] = useState('{"name":"Alice","email":"alice@example.com"}');
  const [documents, setDocuments] = useState('[{"name":"Bob"},{"name":"Charlie"}]');
  const [update, setUpdate] = useState('{"$set":{"status":"inactive"}}');
  const [projection, setProjection] = useState('{"_id":1,"name":1,"email":1}');
  const [sort, setSort] = useState('{"createdAt":-1}');
  const [pipeline, setPipeline] = useState('[{"$match":{"status":"active"}},{"$limit":10}]');
  const [indexKeys, setIndexKeys] = useState('{"email":1}');
  const [indexOptions, setIndexOptions] = useState('{"unique":true}');
  const [limit, setLimit] = useState(20);
  const [skip, setSkip] = useState(0);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [executionContext, setExecutionContext] = useState<ExecutionContext | null>(null);
  const [operationContext, setOperationContext] = useState<OperationContext | null>(null);
  const [contextLoading, setContextLoading] = useState(false);
  const [authTesting, setAuthTesting] = useState(false);
  const [serverHistory, setServerHistory] = useState<ServerHistoryItem[]>([]);
  const [serverHistoryLoading, setServerHistoryLoading] = useState(false);
  const [templateId, setTemplateId] = useState<string>('');
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [confirmText, setConfirmText] = useState('');

  const show = useMemo(
    () => ({
      filter: ['find', 'findOne', 'updateOne', 'updateMany', 'deleteOne', 'deleteMany'].includes(operation),
      document: operation === 'insertOne',
      documents: operation === 'insertMany',
      update: ['updateOne', 'updateMany'].includes(operation),
      projection: ['find', 'findOne'].includes(operation),
      sort: operation === 'find',
      pagination: operation === 'find',
      pipeline: operation === 'aggregate',
      index: operation === 'createIndex',
      collection: operation !== 'listIndexes' ? true : true,
    }),
    [operation]
  );

  useEffect(() => {
    try {
      const raw = localStorage.getItem(historyKey);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) setHistory(parsed.slice(0, 20));
      }
    } catch {
      // ignore
    }
  }, [historyKey]);

  useEffect(() => {
    let cancelled = false;
    const loadContext = async () => {
      setContextLoading(true);
      try {
        const res = await fetch(`/api/clusters/${clusterId}/mongodb/operation`, {
          method: 'GET',
          cache: 'no-store',
        });
        const data = await res.json().catch(() => ({}));
        if (!cancelled && res.ok) {
          setOperationContext(data);
        }
      } catch {
        if (!cancelled) {
          setOperationContext(null);
        }
      } finally {
        if (!cancelled) setContextLoading(false);
      }
    };
    loadContext();
    return () => {
      cancelled = true;
    };
  }, [clusterId]);

  const loadServerHistory = async () => {
    setServerHistoryLoading(true);
    try {
      const res = await fetch(`/api/clusters/${clusterId}/mongodb/operation/history?limit=20`, {
        method: 'GET',
        cache: 'no-store',
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        setServerHistory(Array.isArray(data?.items) ? data.items : []);
      }
    } catch {
      // ignore
    } finally {
      setServerHistoryLoading(false);
    }
  };

  useEffect(() => {
    loadServerHistory();
  }, [clusterId]);

  useEffect(() => {
    if (operation !== 'deleteMany' && operation !== 'deleteOne') {
      setConfirmText('');
    }
  }, [operation]);

  const appendHistory = (item: HistoryItem) => {
    setHistory((prev) => {
      const next = [item, ...prev].slice(0, 20);
      try {
        localStorage.setItem(historyKey, JSON.stringify(next));
      } catch {
        // ignore
      }
      return next;
    });
  };

  const applyTemplate = (id: string) => {
    setTemplateId(id);
    const t = TEMPLATES.find((x) => x.id === id);
    if (!t) return;
    setOperation(t.operation);
    setDatabase(t.database);
    setCollection(t.collection);
    if (t.filter) setFilter(t.filter);
    if (t.document) setDocument(t.document);
    if (t.documents) setDocuments(t.documents);
    if (t.update) setUpdate(t.update);
    if (t.projection) setProjection(t.projection);
    if (t.sort) setSort(t.sort);
    if (t.pipeline) setPipeline(t.pipeline);
    if (t.indexKeys) setIndexKeys(t.indexKeys);
    if (t.indexOptions) setIndexOptions(t.indexOptions);
    if (typeof t.limit === 'number') setLimit(t.limit);
    if (typeof t.skip === 'number') setSkip(t.skip);
  };

  const runOperation = async () => {
    const destructive = operation === 'deleteMany' || operation === 'deleteOne';
    if (destructive && confirmText !== 'DELETE') {
      toast.error("Type DELETE in confirmation field to run delete operation.");
      return;
    }
    setRunning(true);
    setResult(null);
    try {
      const payload: Record<string, any> = { operation, database, collection };
      let parsedFilter: any = undefined;
      if (show.filter) {
        parsedFilter = safeJsonParse(filter, 'Filter');
        payload.filter = parsedFilter;
      }
      if (show.document) payload.document = safeJsonParse(document, 'Document');
      if (show.documents) payload.documents = safeJsonParse(documents, 'Documents');
      if (show.update) payload.update = safeJsonParse(update, 'Update');
      if (show.projection) payload.projection = safeJsonParse(projection, 'Projection');
      if (show.sort) payload.sort = safeJsonParse(sort, 'Sort');
      if (show.pipeline) payload.pipeline = safeJsonParse(pipeline, 'Pipeline');
      if (show.index) {
        payload.index_keys = safeJsonParse(indexKeys, 'Index keys');
        payload.index_options = safeJsonParse(indexOptions, 'Index options') || {};
      }
      if (show.pagination) {
        payload.limit = limit;
        payload.skip = skip;
      }
      if ((operation === 'deleteMany' || operation === 'updateMany') && (!parsedFilter || Object.keys(parsedFilter).length === 0)) {
        throw new Error(`${operation} requires a non-empty filter ({} is blocked by safety guardrail).`);
      }

      const res = await fetch(`/api/clusters/${clusterId}/mongodb/operation`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.error?.message || data?.detail || 'MongoDB operation failed');
      }
      setResult(data);
      setExecutionContext(data?.execution_context || null);
      appendHistory({
        ts: new Date().toISOString(),
        operation,
        database,
        collection,
        ok: true,
        summary: 'Completed',
      });
      toast.success(`MongoDB ${operation} executed`);
      loadServerHistory();
    } catch (error: any) {
      appendHistory({
        ts: new Date().toISOString(),
        operation,
        database,
        collection,
        ok: false,
        summary: error?.message || 'Failed',
      });
      toast.error(error?.message || 'Failed to run MongoDB operation');
    } finally {
      setRunning(false);
    }
  };

  const testAuthProfile = async () => {
    setAuthTesting(true);
    try {
      const res = await fetch(`/api/clusters/${clusterId}/mongodb/operation/test-auth`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data?.error?.message || data?.detail || 'Auth profile test failed');
      }
      toast.success('MongoDB auth profile is valid.');
      if (data?.execution_context) {
        setExecutionContext(data.execution_context);
      }
    } catch (error: any) {
      toast.error(error?.message || 'Auth profile test failed');
    } finally {
      setAuthTesting(false);
    }
  };

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <h3 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">MongoDB Data Operations</h3>
      <div className="mb-4 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-3 text-xs text-emerald-800 dark:border-emerald-900/40 dark:bg-emerald-950/30 dark:text-emerald-300">
        <div className="mb-1 inline-flex items-center gap-1.5 font-semibold">
          <ShieldCheck className="h-3.5 w-3.5" />
          Execution Profile
        </div>
        {contextLoading ? (
          <div>Loading operation context...</div>
        ) : (
          <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">Cluster</span>
              <p className="font-semibold">{operationContext?.cluster_name || clusterId}</p>
            </div>
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">Engine</span>
              <p className="font-semibold">{operationContext?.engine || 'mongodb'}</p>
            </div>
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">Primary target</span>
              <p className="font-semibold">
                {operationContext?.target_host || 'unknown'}:{operationContext?.target_port || 'unknown'}
              </p>
            </div>
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">SSH user</span>
              <p className="font-semibold">{operationContext?.ssh_user || 'unknown'}</p>
            </div>
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">MongoDB user</span>
              <p className="font-semibold">{operationContext?.mongodb_user || 'admin'}</p>
            </div>
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">Auth DB</span>
              <p className="font-semibold">{operationContext?.auth_db || 'admin'}</p>
            </div>
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">Auth mode</span>
              <p className="font-semibold">
                {operationContext?.auth_enabled ? 'Username/Password' : 'Local shell (no explicit credential)'}
              </p>
            </div>
            <div className="rounded border border-emerald-200/70 bg-white/60 px-2.5 py-2 dark:border-emerald-800/50 dark:bg-emerald-950/10">
              <span className="text-[11px] uppercase tracking-wide">Credential source</span>
              <p className="font-semibold">{operationContext?.credential_source || 'not_detected'}</p>
            </div>
          </div>
        )}
      </div>
      <div className="mb-4 rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-800 dark:border-blue-900/40 dark:bg-blue-950/30 dark:text-blue-300">
        Scope: this operation will target <span className="font-semibold">{database}.{collection}</span> on the current MongoDB cluster.
      </div>
      <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-2">
        <select
          value={templateId}
          onChange={(e) => applyTemplate(e.target.value)}
          className="rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
        >
          <option value="">Select template (optional)</option>
          {TEMPLATES.map((t) => (
            <option key={t.id} value={t.id}>
              {t.label}
            </option>
          ))}
        </select>
        <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900/40 dark:bg-amber-950/30 dark:text-amber-300">
          <AlertTriangle className="mr-1 inline h-3.5 w-3.5" />
          Operations run on MongoDB primary via backend automation.
        </div>
      </div>
      <div className="mb-4">
        <button
          type="button"
          onClick={testAuthProfile}
          disabled={authTesting}
          className="inline-flex items-center gap-2 rounded-md border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-800 hover:bg-emerald-100 disabled:opacity-60 dark:border-emerald-900/40 dark:bg-emerald-950/30 dark:text-emerald-300"
        >
          {authTesting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}
          Test Auth Profile
        </button>
      </div>
      <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
        <p className="mb-3 text-sm font-medium text-gray-800 dark:text-neutral-200">Operation Builder</p>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
            Database
            <input
              value={database}
              onChange={(e) => setDatabase(e.target.value)}
              placeholder="Database"
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
          </label>
          <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
            Collection
            <input
              value={collection}
              onChange={(e) => setCollection(e.target.value)}
              placeholder="Collection"
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            />
          </label>
          <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
            Operation
            <select
              value={operation}
              onChange={(e) => setOperation(e.target.value as MongoOp)}
              className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
            >
              <option value="insertOne">insertOne</option>
              <option value="insertMany">insertMany</option>
              <option value="find">find</option>
              <option value="findOne">findOne</option>
              <option value="updateOne">updateOne</option>
              <option value="updateMany">updateMany</option>
              <option value="deleteOne">deleteOne</option>
              <option value="deleteMany">deleteMany</option>
              <option value="aggregate">aggregate</option>
              <option value="createIndex">createIndex</option>
              <option value="listIndexes">listIndexes</option>
            </select>
          </label>
        </div>

        <div className="mt-4 space-y-3">
          {show.filter && (
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Filter (JSON)
              <textarea value={filter} onChange={(e) => setFilter(e.target.value)} rows={3} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
            </label>
          )}
          {show.document && (
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Document (JSON)
              <textarea value={document} onChange={(e) => setDocument(e.target.value)} rows={4} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
            </label>
          )}
          {show.documents && (
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Documents (JSON array)
              <textarea value={documents} onChange={(e) => setDocuments(e.target.value)} rows={4} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
            </label>
          )}
          {show.update && (
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Update expression (JSON)
              <textarea value={update} onChange={(e) => setUpdate(e.target.value)} rows={4} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
            </label>
          )}
          {show.projection && (
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Projection (JSON)
              <textarea value={projection} onChange={(e) => setProjection(e.target.value)} rows={2} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
            </label>
          )}
          {show.sort && (
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Sort (JSON)
              <textarea value={sort} onChange={(e) => setSort(e.target.value)} rows={2} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
            </label>
          )}
          {show.pipeline && (
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Aggregation pipeline (JSON array)
              <textarea value={pipeline} onChange={(e) => setPipeline(e.target.value)} rows={5} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
            </label>
          )}
          {show.index && (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
                Index keys (JSON)
                <textarea value={indexKeys} onChange={(e) => setIndexKeys(e.target.value)} rows={3} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
              </label>
              <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
                Index options (JSON)
                <textarea value={indexOptions} onChange={(e) => setIndexOptions(e.target.value)} rows={3} className="mt-1 w-full rounded-md border border-gray-300 p-2 text-xs font-mono dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
              </label>
            </div>
          )}
          {show.pagination && (
            <div className="grid grid-cols-2 gap-3">
              <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
                Limit
                <input type="number" value={limit} onChange={(e) => setLimit(Number(e.target.value) || 20)} className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
              </label>
              <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
                Skip
                <input type="number" value={skip} onChange={(e) => setSkip(Number(e.target.value) || 0)} className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white" />
              </label>
            </div>
          )}
        </div>
      </div>

      <div className="mt-4">
        {(operation === 'deleteMany' || operation === 'deleteOne') && (
          <div className="mb-3 rounded-md border border-red-200 bg-red-50 p-3 text-xs dark:border-red-900/40 dark:bg-red-950/30">
            <p className="mb-2 font-medium text-red-700 dark:text-red-300">
              Destructive operation detected. Type <code>DELETE</code> to confirm.
            </p>
            <input
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder="Type DELETE"
              className="w-full rounded-md border border-red-300 px-2 py-1.5 text-xs dark:border-red-800 dark:bg-neutral-900 dark:text-white"
            />
          </div>
        )}
        <button
          type="button"
          onClick={runOperation}
          disabled={running}
          className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
        >
          {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          Run Operation
        </button>
      </div>

      {result && (
        <div className="mt-4">
          {executionContext && (
            <div className="mb-3 rounded-md border border-gray-200 bg-gray-50 p-3 text-xs text-gray-700 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
              Executed on primary <span className="font-semibold">{executionContext.target_host}:{executionContext.target_port}</span> via SSH user{' '}
              <span className="font-semibold">{executionContext.ssh_user || 'unknown'}</span>. Auth mode:{" "}
              <span className="font-semibold">{executionContext.mongo_auth_mode || 'unknown'}</span>.
            </div>
          )}
          <p className="mb-2 text-sm font-medium text-gray-700 dark:text-neutral-300">Result</p>
          <pre className="max-h-80 overflow-auto rounded-md border border-gray-200 bg-gray-50 p-3 text-xs dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-200">
            {JSON.stringify(result.result ?? result, null, 2)}
          </pre>
        </div>
      )}
      {history.length > 0 && (
        <div className="mt-4 rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
          <div className="mb-2 flex items-center gap-2 text-sm font-medium text-gray-700 dark:text-neutral-300">
            <History className="h-4 w-4" />
            Recent Operations
          </div>
          <div className="max-h-52 overflow-auto rounded-md border border-gray-200 dark:border-neutral-700">
            {history.map((h, idx) => (
              <div
                key={`${h.ts}-${idx}`}
                className="flex items-center justify-between gap-3 border-b border-gray-100 px-3 py-2 text-xs last:border-b-0 dark:border-neutral-800"
              >
                <div className="text-gray-700 dark:text-neutral-300">
                  <span className="font-semibold">{operationLabel(h.operation)}</span> {h.database}.{h.collection}
                </div>
                <div className={h.ok ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}>
                  {h.ok ? 'OK' : 'FAILED'}
                </div>
                <div className="text-gray-500 dark:text-neutral-500">
                  {new Date(h.ts).toLocaleTimeString()}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="mt-4 rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
        <div className="mb-2 flex items-center justify-between gap-2 text-sm font-medium text-gray-700 dark:text-neutral-300">
          <div className="inline-flex items-center gap-2">
            <History className="h-4 w-4" />
            Server Audit History
          </div>
          <button
            type="button"
            onClick={loadServerHistory}
            className="rounded-md border border-gray-300 px-2 py-1 text-xs hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
          >
            Refresh
          </button>
        </div>
        <div className="max-h-56 overflow-auto rounded-md border border-gray-200 dark:border-neutral-700">
          {serverHistoryLoading ? (
            <div className="px-3 py-2 text-xs text-gray-500 dark:text-neutral-400">Loading server audit history...</div>
          ) : serverHistory.length === 0 ? (
            <div className="px-3 py-2 text-xs text-gray-500 dark:text-neutral-400">No server-side operation audit yet.</div>
          ) : (
            serverHistory.map((h) => (
              <div
                key={h.id}
                className="grid grid-cols-1 gap-1 border-b border-gray-100 px-3 py-2 text-xs last:border-b-0 dark:border-neutral-800 md:grid-cols-4"
              >
                <div className="text-gray-700 dark:text-neutral-300">
                  <span className="font-semibold">{operationLabel(h.details?.operation || 'find')}</span>{' '}
                  {h.details?.database}.{h.details?.collection}
                </div>
                <div className={h.status === 'success' ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}>
                  {h.status.toUpperCase()}
                </div>
                <div className="text-gray-500 dark:text-neutral-500">
                  {(h.username || h.user_email || h.user_id || 'system') as string}
                </div>
                <div className="text-gray-500 dark:text-neutral-500">
                  {h.timestamp ? new Date(h.timestamp).toLocaleString() : 'unknown time'}
                </div>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
