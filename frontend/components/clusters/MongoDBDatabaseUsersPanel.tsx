"use client";

import { useMemo, useState } from "react";
import { Database, Loader2, ShieldCheck, UserPlus } from "lucide-react";
import { toast } from "react-toastify";

interface MongoDBDatabaseUsersPanelProps {
  clusterId: string;
}

type MongoResult = {
  operation?: string;
  database?: string;
  result?: any;
  error?: { message?: string };
};

export function MongoDBDatabaseUsersPanel({ clusterId }: MongoDBDatabaseUsersPanelProps) {
  const [databaseName, setDatabaseName] = useState("appdb");
  const [initialCollection, setInitialCollection] = useState("bootstrap");
  const [creatingDatabase, setCreatingDatabase] = useState(false);

  const [userDb, setUserDb] = useState("admin");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("readWrite");
  const [roleDb, setRoleDb] = useState("appdb");
  const [creatingUser, setCreatingUser] = useState(false);

  const [listingDatabases, setListingDatabases] = useState(false);
  const [databaseList, setDatabaseList] = useState<string[]>([]);
  const [lastResult, setLastResult] = useState<MongoResult | null>(null);

  const canCreateDatabase = useMemo(
    () => databaseName.trim().length > 0 && initialCollection.trim().length > 0,
    [databaseName, initialCollection]
  );
  const canCreateUser = useMemo(
    () =>
      userDb.trim().length > 0 &&
      username.trim().length > 0 &&
      password.trim().length > 0 &&
      role.trim().length > 0 &&
      roleDb.trim().length > 0,
    [userDb, username, password, role, roleDb]
  );

  const executeOperation = async (payload: Record<string, any>) => {
    const res = await fetch(`/api/clusters/${clusterId}/mongodb/operation`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      cache: "no-store",
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data?.error?.message || data?.detail || "MongoDB operation failed");
    }
    return data;
  };

  const handleCreateDatabase = async () => {
    if (!canCreateDatabase) return;
    setCreatingDatabase(true);
    try {
      const data = await executeOperation({
        operation: "createCollection",
        database: databaseName.trim(),
        collection: initialCollection.trim(),
      });
      setLastResult(data);
      toast.success(`Database ${databaseName.trim()} is ready.`);
    } catch (error: any) {
      toast.error(error?.message || "Failed to create database");
    } finally {
      setCreatingDatabase(false);
    }
  };

  const handleCreateUser = async () => {
    if (!canCreateUser) return;
    setCreatingUser(true);
    try {
      const data = await executeOperation({
        operation: "createUser",
        database: userDb.trim(),
        document: {
          user: username.trim(),
          pwd: password,
          roles: [{ role: role.trim(), db: roleDb.trim() }],
        },
      });
      setLastResult(data);
      toast.success(`User ${username.trim()} created successfully.`);
      setPassword("");
    } catch (error: any) {
      toast.error(error?.message || "Failed to create user");
    } finally {
      setCreatingUser(false);
    }
  };

  const handleRefreshDatabases = async () => {
    setListingDatabases(true);
    try {
      const data = await executeOperation({
        operation: "listDatabases",
        database: "admin",
      });
      const names = Array.isArray(data?.result?.databases)
        ? data.result.databases.map((x: any) => String(x?.name)).filter(Boolean)
        : [];
      setDatabaseList(names);
      setLastResult(data);
    } catch (error: any) {
      toast.error(error?.message || "Failed to list databases");
    } finally {
      setListingDatabases(false);
    }
  };

  return (
    <div className="rounded-xl border border-gray-200 bg-white p-6 dark:border-neutral-800 dark:bg-neutral-900">
      <div className="mb-5">
        <h3 className="text-lg font-semibold text-gray-900 dark:text-white">MongoDB Database & Users</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-neutral-400">
          Create databases and users directly from this panel with backend automation.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
          <div className="mb-3 flex items-center gap-2">
            <Database className="h-4 w-4 text-blue-600 dark:text-blue-400" />
            <p className="text-sm font-semibold text-gray-900 dark:text-white">Create Database</p>
          </div>
          <div className="space-y-3">
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Database name
              <input
                value={databaseName}
                onChange={(e) => setDatabaseName(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                placeholder="appdb"
              />
            </label>
            <label className="block text-xs font-medium text-gray-600 dark:text-neutral-400">
              Initial collection
              <input
                value={initialCollection}
                onChange={(e) => setInitialCollection(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                placeholder="bootstrap"
              />
            </label>
            <button
              type="button"
              onClick={handleCreateDatabase}
              disabled={!canCreateDatabase || creatingDatabase}
              className="inline-flex items-center gap-2 rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-60"
            >
              {creatingDatabase ? <Loader2 className="h-4 w-4 animate-spin" /> : <Database className="h-4 w-4" />}
              Create Database
            </button>
          </div>
        </div>

        <div className="rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
          <div className="mb-3 flex items-center gap-2">
            <UserPlus className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
            <p className="text-sm font-semibold text-gray-900 dark:text-white">Create User</p>
          </div>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
              User database
              <input
                value={userDb}
                onChange={(e) => setUserDb(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                placeholder="admin"
              />
            </label>
            <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
              Username
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                placeholder="app_user"
              />
            </label>
            <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
              Password
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                placeholder="********"
              />
            </label>
            <label className="text-xs font-medium text-gray-600 dark:text-neutral-400">
              Role
              <select
                value={role}
                onChange={(e) => setRole(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
              >
                <option value="readWrite">readWrite</option>
                <option value="read">read</option>
                <option value="dbAdmin">dbAdmin</option>
                <option value="userAdmin">userAdmin</option>
                <option value="root">root</option>
              </select>
            </label>
            <label className="text-xs font-medium text-gray-600 dark:text-neutral-400 md:col-span-2">
              Role database
              <input
                value={roleDb}
                onChange={(e) => setRoleDb(e.target.value)}
                className="mt-1 w-full rounded-md border border-gray-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800 dark:text-white"
                placeholder="appdb"
              />
            </label>
          </div>
          <button
            type="button"
            onClick={handleCreateUser}
            disabled={!canCreateUser || creatingUser}
            className="mt-3 inline-flex items-center gap-2 rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
          >
            {creatingUser ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
            Create User
          </button>
        </div>
      </div>

      <div className="mt-4 rounded-lg border border-gray-200 p-4 dark:border-neutral-800">
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm font-semibold text-gray-900 dark:text-white">Databases</p>
          <button
            type="button"
            onClick={handleRefreshDatabases}
            disabled={listingDatabases}
            className="inline-flex items-center gap-2 rounded-md border border-gray-300 px-3 py-1.5 text-xs hover:bg-gray-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
          >
            {listingDatabases ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
            Refresh
          </button>
        </div>
        <div className="mt-2 flex flex-wrap gap-2">
          {databaseList.length ? (
            databaseList.map((db) => (
              <span
                key={db}
                className="rounded-full bg-gray-100 px-2.5 py-1 text-xs font-medium text-gray-700 dark:bg-neutral-800 dark:text-neutral-200"
              >
                {db}
              </span>
            ))
          ) : (
            <p className="text-xs text-gray-500 dark:text-neutral-400">
              No database list loaded yet. Click Refresh.
            </p>
          )}
        </div>
      </div>

      {lastResult && (
        <div className="mt-4 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-neutral-800 dark:bg-neutral-800/40">
          <p className="mb-2 text-sm font-semibold text-gray-900 dark:text-white">Last Operation Result</p>
          <pre className="max-h-72 overflow-auto rounded bg-white p-3 text-xs dark:bg-neutral-900 dark:text-neutral-200">
            {JSON.stringify(lastResult.result ?? lastResult, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}

