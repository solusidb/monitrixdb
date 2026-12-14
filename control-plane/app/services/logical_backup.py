"""Logical SQL backups for an imported database.

A backup is a full plain SQL file, optionally gzip-compressed, uploaded to S3.
It can cover whole databases or selected tables. The source database is not modified.
Point-in-time recovery for Aurora is the continuous backup controlled by retention,
not a second pass over changed tables.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TABLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$")
_BUCKET = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_PREFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_-]{0,180}$")
_SKIP_DATABASES = {"template0", "template1", "rdsadmin"}
_SKIP_SCHEMAS = {"pg_catalog", "information_schema", "pg_toast"}


def quote_ident(value: str) -> str:
    if not _IDENT.match(value):
        raise ValueError(f"Unsupported identifier {value}.")
    return f'"{value}"'


def valid_database(value: str) -> str:
    text = (value or "").strip()
    if not _IDENT.match(text) or text in _SKIP_DATABASES:
        raise ValueError(f"Database {text or '(empty)'} cannot be backed up.")
    return text


def valid_table(value: str) -> str:
    text = (value or "").strip()
    if not _TABLE.match(text):
        raise ValueError("A table must look like schema.name.")
    schema, name = text.split(".", 1)
    if schema in _SKIP_SCHEMAS:
        raise ValueError(f"{text} is a system table and is not backed up.")
    return f"{schema}.{name}"


def valid_bucket(value: str) -> str:
    text = (value or "").strip()
    if not _BUCKET.match(text) or ".." in text:
        raise ValueError("S3 bucket name is not valid.")
    return text


def valid_prefix(value: Optional[str]) -> str:
    text = (value or "dbone/logical").strip().strip("/")
    if not text or not _PREFIX.match(text) or ".." in text:
        raise ValueError("S3 prefix may use letters, numbers, slashes, and hyphens.")
    return text


def list_targets(cluster: Any, database: Optional[str] = None) -> Dict[str, Any]:
    """Databases and user tables. Read-only."""
    conn = _connect(cluster, "postgres")
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT datname AS name
                FROM pg_database
                WHERE datallowconn
                  AND datname <> ALL(%s)
                ORDER BY 1
                """,
                (list(_SKIP_DATABASES),),
            )
            databases = [row["name"] for row in cur.fetchall()]
    finally:
        conn.close()
    tables: List[Dict[str, str]] = []
    chosen = valid_database(database) if database else None
    if chosen:
        table_conn = _connect(cluster, chosen)
        try:
            tables = _user_tables(table_conn)
        finally:
            table_conn.close()
    return {"databases": databases, "database": chosen, "tables": tables}


def dump_sql_file(
    cluster: Any,
    database: str,
    tables: Sequence[str],
    mode: str,
    manifest: Dict[str, Dict[str, Any]],
    destination: str,
) -> Dict[str, Any]:
    """Write one database to a SQL file. Returns the new manifest and counts."""
    database = valid_database(database)
    selected = [valid_table(item) for item in tables]
    conn = _connect(cluster, database)
    included: List[str] = []
    skipped: List[str] = []
    next_manifest: Dict[str, Dict[str, Any]] = {}
    try:
        conn.autocommit = False
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SET statement_timeout = 0")
        available = {item["name"]: item for item in _user_tables(conn)}
        extensions = _extensions(conn)
        if selected:
            missing = [item for item in selected if item not in available]
            if missing:
                raise ValueError(f"These objects are not in {database}: {', '.join(missing)}.")
            chosen = selected
        else:
            chosen = sorted(available)
        stats = _table_stats(conn)
        fingerprints = _fingerprints(conn, [name for name in chosen if available[name]["kind"] in ("table", "partitioned table")])
        incremental = mode == "incremental" and bool(manifest)
        planned = []
        for name in chosen:
            info = available[name]
            schema, relname = name.split(".", 1)
            current = {
                "kind": info["kind"],
                "fingerprint": fingerprints.get(name) or _definition_fingerprint(conn, schema, relname, info["kind"]),
                "n_tup_ins": int((stats.get(name) or {}).get("n_tup_ins") or 0),
                "n_tup_upd": int((stats.get(name) or {}).get("n_tup_upd") or 0),
                "n_tup_del": int((stats.get(name) or {}).get("n_tup_del") or 0),
            }
            previous = manifest.get(name) or {}
            changed = (
                not incremental
                or not previous
                or previous.get("fingerprint") != current["fingerprint"]
                or any(previous.get(key) != current[key] for key in ("n_tup_ins", "n_tup_upd", "n_tup_del"))
            )
            next_manifest[name] = {**current, "included": changed}
            planned.append((name, info["kind"], schema, relname, changed))
        for extension in extensions:
            key = f"extension:{extension}"
            changed = not incremental or key not in manifest
            next_manifest[key] = {"kind": "extension", "included": changed}
            if changed:
                included.append(key)
        with open(destination, "wb") as handle:
            _write(
                handle,
                f"-- Logical SQL backup of {database}\n"
                f"-- Mode: {'incremental' if incremental else 'full'}\n"
                "-- Replaying this file drops and recreates the objects written below.\n\n",
            )
            for extension in extensions:
                if not next_manifest[f"extension:{extension}"]["included"]:
                    _write(handle, f"-- unchanged extension {extension}\n")
                    continue
                _write(handle, f"CREATE EXTENSION IF NOT EXISTS {quote_ident(extension)};\n")
            if extensions:
                _write(handle, "\n")
            for name, kind, schema, relname, changed in planned:
                if not changed:
                    skipped.append(name)
                    _write(handle, f"-- unchanged {kind} {name}\n")
                    continue
                included.append(name)
                if kind in ("table", "partitioned table"):
                    _write_table(handle, conn, schema, relname)
                elif kind == "view":
                    _write_view(handle, conn, schema, relname, False)
                elif kind == "materialized view":
                    _write_view(handle, conn, schema, relname, True)
                elif kind == "sequence":
                    _write_sequence(handle, conn, schema, relname)
            if not included and not skipped:
                _write(handle, "-- No user tables, views, sequences, or extensions in this database.\n")
        conn.rollback()
    finally:
        conn.close()
    return {
        "database": database,
        "manifest": next_manifest,
        "included": included,
        "skipped": skipped,
        "incremental": mode == "incremental" and bool(manifest),
    }


def upload_file(cluster: Any, path: str, bucket: str, key: str) -> None:
    secret = _secret(cluster)
    region = _region(cluster)
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    client = boto3.client(
        "s3",
        aws_access_key_id=secret["aws_access_key_id"],
        aws_secret_access_key=secret["aws_secret_access_key"],
        region_name=region,
    )
    try:
        client.upload_file(path, bucket, key)
    except (ClientError, BotoCoreError) as exc:
        code = ""
        response = getattr(exc, "response", None)
        if isinstance(response, dict):
            code = str((response.get("Error") or {}).get("Code") or "")
        if code in ("AccessDenied", "AccessDeniedException", "UnauthorizedOperation"):
            raise ValueError("The access key cannot write to S3. Add s3:PutObject on this bucket. The database was not changed.") from exc
        raise ValueError("The SQL file could not be uploaded to S3. The database was not changed.") from exc


def apply_retention(cluster: Any, bucket: str, prefix: str, database: str, retention_days: int) -> int:
    """Delete this backup prefix's SQL objects older than the retention. Nothing else in the bucket."""
    if retention_days < 1:
        return 0
    secret = _secret(cluster)
    region = _region(cluster)
    import boto3

    client = boto3.client(
        "s3",
        aws_access_key_id=secret["aws_access_key_id"],
        aws_secret_access_key=secret["aws_secret_access_key"],
        region_name=region,
    )
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    base = f"{prefix.strip('/')}/{cluster.id}/{database}/"
    removed = 0
    token = None
    while True:
        kwargs: Dict[str, Any] = {"Bucket": bucket, "Prefix": base}
        if token:
            kwargs["ContinuationToken"] = token
        page = client.list_objects_v2(**kwargs)
        for item in page.get("Contents") or []:
            name = str(item.get("Key") or "")
            modified = item.get("LastModified")
            if not name.endswith((".sql", ".sql.gz")):
                continue
            if modified is not None and modified < cutoff:
                client.delete_object(Bucket=bucket, Key=name)
                removed += 1
        if not page.get("IsTruncated"):
            break
        token = page.get("NextContinuationToken")
    return removed


def previous_manifest(session: Any, cluster_id: str, database: str, tables: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    from app.models import BackupRun

    rows = (
        session.query(BackupRun)
        .filter(BackupRun.cluster_id == cluster_id, BackupRun.status == "succeeded")
        .order_by(BackupRun.completed_at.desc())
        .limit(40)
        .all()
    )
    wanted = sorted(valid_table(item) for item in tables)
    for row in rows:
        meta = row.meta_data if isinstance(row.meta_data, dict) else {}
        if meta.get("kind") != "logical_sql" or meta.get("database") != database:
            continue
        if sorted(meta.get("scope_tables") or []) != wanted:
            continue
        manifest = meta.get("manifest")
        if isinstance(manifest, dict):
            return manifest
    return {}


def _connect(cluster: Any, database: str):
    from app.services.connection_manager import get_cluster_connection_string, open_postgres

    nodes = list(getattr(cluster, "nodes", None) or [])
    primary = next(
        (node for node in nodes if (getattr(node, "role", "") or "").lower() in ("primary", "master", "writer", "leader")),
        nodes[0] if nodes else None,
    )
    conn_string = get_cluster_connection_string(cluster, primary, database, None)
    if not conn_string:
        raise ValueError("The database password stored for this cluster could not be read.")
    return open_postgres(conn_string, dbname=database, connect_timeout=15)


def _secret(cluster: Any) -> Dict[str, Any]:
    from app.services.cloud_host_metrics import _api_secret

    secret = _api_secret(cluster)
    if not secret:
        raise ValueError("CloudWatch key was not included when this cluster was imported.")
    return secret


def _region(cluster: Any) -> str:
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}
    region = str(labels.get("region") or "").strip()
    if region:
        return region
    nodes = list(getattr(cluster, "nodes", None) or [])
    for node in nodes:
        host = str(getattr(node, "hostname", None) or "")
        match = re.search(r"\.([a-z]{2}-[a-z]+-\d)\.rds\.amazonaws\.com", host)
        if match:
            return match.group(1)
    raise ValueError("The AWS region for this cluster is not known.")


def _user_tables(conn) -> List[Dict[str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT n.nspname AS schema, c.relname AS name, c.relkind::text AS kind
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S')
              AND NOT c.relispartition
              AND n.nspname <> ALL(%s)
            ORDER BY 1, 2
            """,
            (list(_SKIP_SCHEMAS),),
        )
        kinds = {"r": "table", "p": "partitioned table", "v": "view", "m": "materialized view", "S": "sequence"}
        return [
            {
                "schema": row["schema"],
                "name": f"{row['schema']}.{row['name']}",
                "kind": kinds.get(row["kind"], row["kind"]),
            }
            for row in cur.fetchall()
        ]


def _table_stats(conn) -> Dict[str, Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT schemaname, relname, n_tup_ins, n_tup_upd, n_tup_del
            FROM pg_stat_user_tables
            """
        )
        return {
            f"{row['schemaname']}.{row['relname']}": row
            for row in cur.fetchall()
        }


def _fingerprints(conn, tables: Iterable[str]) -> Dict[str, str]:
    found: Dict[str, str] = {}
    with conn.cursor() as cur:
        for item in tables:
            schema, name = item.split(".", 1)
            cur.execute(
                """
                SELECT md5(string_agg(
                    a.attname || ':' || pg_catalog.format_type(a.atttypid, a.atttypmod) || ':' || a.attnotnull::text,
                    ',' ORDER BY a.attnum
                )) AS fingerprint
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = %s AND c.relname = %s
                  AND a.attnum > 0 AND NOT a.attisdropped
                """,
                (schema, name),
            )
            row = cur.fetchone()
            found[item] = (row or {}).get("fingerprint") or ""
    return found


def _extensions(conn) -> List[str]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT extname
            FROM pg_extension
            WHERE extname <> 'plpgsql'
            ORDER BY 1
            """
        )
        return [row["extname"] for row in cur.fetchall()]


def _definition_fingerprint(conn, schema: str, name: str, kind: str) -> str:
    with conn.cursor() as cur:
        if kind in ("view", "materialized view"):
            cur.execute("SELECT md5(pg_get_viewdef(%s::regclass, true)) AS fingerprint", (f"{schema}.{name}",))
        elif kind == "sequence":
            cur.execute(
                """
                SELECT md5(concat_ws(':', increment_by, min_value, max_value, start_value, cache_size, cycle, last_value)) AS fingerprint
                FROM pg_sequences
                WHERE schemaname = %s AND sequencename = %s
                """,
                (schema, name),
            )
        else:
            return ""
        row = cur.fetchone() or {}
        return row.get("fingerprint") or ""


def _write(handle, text: str) -> None:
    handle.write(text.encode("utf-8"))


def _write_view(handle, conn, schema: str, name: str, materialized: bool) -> None:
    qualified = f"{quote_ident(schema)}.{quote_ident(name)}"
    with conn.cursor() as cur:
        cur.execute("SELECT pg_get_viewdef(%s::regclass, true) AS definition", (f"{schema}.{name}",))
        definition = (cur.fetchone() or {}).get("definition") or ""
    kind = "MATERIALIZED VIEW" if materialized else "VIEW"
    _write(handle, f"DROP {kind} IF EXISTS {qualified};\n")
    _write(handle, f"CREATE {kind} {qualified} AS\n{definition.strip()};\n\n")


def _write_sequence(handle, conn, schema: str, name: str) -> None:
    qualified = f"{quote_ident(schema)}.{quote_ident(name)}"
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT increment_by, min_value, max_value, start_value, cache_size, cycle, last_value
            FROM pg_sequences
            WHERE schemaname = %s AND sequencename = %s
            """,
            (schema, name),
        )
        row = cur.fetchone()
    if not row:
        return
    cycle = "CYCLE" if row.get("cycle") else "NO CYCLE"
    _write(
        handle,
        f"DROP SEQUENCE IF EXISTS {qualified};\n"
        f"CREATE SEQUENCE {qualified} INCREMENT {int(row['increment_by'])} "
        f"MINVALUE {int(row['min_value'])} MAXVALUE {int(row['max_value'])} "
        f"START {int(row['start_value'])} CACHE {int(row['cache_size'])} {cycle};\n",
    )
    if row.get("last_value") is not None:
        literal = qualified.replace("'", "''")
        _write(handle, f"SELECT setval('{literal}', {int(row['last_value'])}, true);\n")
    _write(handle, "\n")


def _write_table(handle, conn, schema: str, table: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.attname AS name,
                   pg_catalog.format_type(a.atttypid, a.atttypmod) AS type,
                   a.attnotnull AS not_null,
                   a.attgenerated AS generated,
                   pg_get_expr(ad.adbin, ad.adrelid) AS default_expr
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
            WHERE n.nspname = %s AND c.relname = %s
              AND a.attnum > 0 AND NOT a.attisdropped
            ORDER BY a.attnum
            """,
            (schema, table),
        )
        columns = list(cur.fetchall())
        cur.execute(
            """
            SELECT pg_get_constraintdef(con.oid) AS definition
            FROM pg_constraint con
            JOIN pg_class c ON c.oid = con.conrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE con.contype = 'p'
              AND n.nspname = %s AND c.relname = %s
            """,
            (schema, table),
        )
        primary = [row["definition"] for row in cur.fetchall() if row.get("definition")]
        cur.execute(
            """
            SELECT pg_get_indexdef(i.indexrelid) AS definition
            FROM pg_index i
            JOIN pg_class c ON c.oid = i.indrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE NOT i.indisprimary
              AND n.nspname = %s AND c.relname = %s
            ORDER BY i.indexrelid
            """,
            (schema, table),
        )
        indexes = [row["definition"] for row in cur.fetchall() if row.get("definition")]
    qualified = f"{quote_ident(schema)}.{quote_ident(table)}"
    body = []
    data_columns = []
    for column in columns:
        if column.get("generated"):
            continue
        piece = f"    {quote_ident(column['name'])} {column['type']}"
        if column.get("default_expr"):
            piece += f" DEFAULT {column['default_expr']}"
        if column.get("not_null"):
            piece += " NOT NULL"
        body.append(piece)
        data_columns.append(column["name"])
    for definition in primary:
        body.append(f"    {definition}")
    _write(handle, f"DROP TABLE IF EXISTS {qualified};\nCREATE TABLE {qualified} (\n" + ",\n".join(body) + "\n);\n")
    if data_columns:
        from psycopg import sql

        listed = ", ".join(quote_ident(item) for item in data_columns)
        _write(handle, f"COPY {qualified} ({listed}) FROM stdin;\n")
        copy_sql = sql.SQL("COPY {}.{} ({}) TO STDOUT").format(
            sql.Identifier(schema),
            sql.Identifier(table),
            sql.SQL(", ").join(sql.Identifier(item) for item in data_columns),
        )
        ended_with_newline = True
        with conn.cursor() as cur:
            with cur.copy(copy_sql) as source:
                for chunk in source:
                    if not chunk:
                        continue
                    data = bytes(chunk)
                    handle.write(data)
                    ended_with_newline = data.endswith(b"\n")
        if not ended_with_newline:
            handle.write(b"\n")
        handle.write(b"\\.\n")
    for definition in indexes:
        text = definition.strip()
        if not text.endswith(";"):
            text += ";"
        _write(handle, text + "\n")
    _write(handle, "\n")


def compress_file(path: str) -> str:
    target = path + ".gz"
    with open(path, "rb") as source, gzip.open(target, "wb", compresslevel=6) as output:
        shutil.copyfileobj(source, output)
    os.remove(path)
    return target


def file_sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def temporary_directory():
    return tempfile.TemporaryDirectory(prefix="dbone-logical-")


def execute_logical_backup(session: Any, cluster: Any, spec: Dict[str, Any], plan_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Dump the requested databases and upload each SQL file to S3."""
    from app.models import BackupRun

    databases = [valid_database(item) for item in spec.get("databases") or []]
    if not databases:
        raise ValueError("Choose at least one database.")
    tables = [valid_table(item) for item in spec.get("tables") or []]
    mode = str(spec.get("mode") or "full")
    if mode == "incremental":
        raise ValueError(
            "SQL backup is a full logical export. Incremental recovery is the Aurora continuous backup: keep a retention period, then restore to a point in time."
        )
    if mode != "full":
        raise ValueError("Mode must be full.")
    bucket = valid_bucket(str(spec.get("s3_bucket") or ""))
    prefix = valid_prefix(spec.get("s3_prefix"))
    compress = bool(spec.get("compress", True))
    retention_days = int(spec.get("retention_days") or 7)
    if retention_days < 1 or retention_days > 3650:
        raise ValueError("Retention must be from 1 to 3650 days.")
    results = []
    for database in databases:
        manifest = {} if mode == "full" else previous_manifest(session, str(cluster.id), database, tables)
        run = BackupRun(
            cluster_id=cluster.id,
            plan_id=plan_id,
            status="running",
            meta_data={"kind": "logical_sql", "database": database, "mode": mode, "scope_tables": tables},
        )
        session.add(run)
        session.commit()
        session.refresh(run)
        try:
            with temporary_directory() as directory:
                raw_path = os.path.join(directory, f"{database}.sql")
                outcome = dump_sql_file(cluster, database, tables, mode, manifest, raw_path)
                path = compress_file(raw_path) if compress else raw_path
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                extension = "sql.gz" if compress else "sql"
                key = f"{prefix}/{cluster.id}/{database}/{stamp}-{outcome['incremental'] and 'incremental' or 'full'}.{extension}"
                upload_file(cluster, path, bucket, key)
                removed = 0
                try:
                    removed = apply_retention(cluster, bucket, prefix, database, retention_days)
                except Exception:
                    removed = 0
                checksum = file_sha256(path)
                size = os.path.getsize(path)
            run.status = "succeeded"
            run.completed_at = datetime.now(timezone.utc)
            run.artifact_uri = f"s3://{bucket}/{key}"
            run.checksum = checksum
            run.size_bytes = size
            run.meta_data = {
                "kind": "logical_sql",
                "database": database,
                "mode": "incremental" if outcome["incremental"] else "full",
                "scope_tables": tables,
                "included": outcome["included"],
                "skipped": outcome["skipped"],
                "manifest": outcome["manifest"],
                "compressed": compress,
                "retention_deleted": removed,
            }
            session.commit()
            results.append({
                "run_id": str(run.id),
                "database": database,
                "status": "succeeded",
                "artifact_uri": run.artifact_uri,
                "size_bytes": size,
                "included": outcome["included"],
                "skipped": outcome["skipped"],
                "compressed": compress,
            })
        except Exception as exc:
            session.rollback()
            failed = session.query(BackupRun).filter(BackupRun.id == run.id).one_or_none()
            if failed is not None:
                failed.status = "failed"
                failed.completed_at = datetime.now(timezone.utc)
                failed.meta_data = {
                    "kind": "logical_sql",
                    "database": database,
                    "mode": mode,
                    "scope_tables": tables,
                    "error": str(exc)[:500],
                }
                session.commit()
            raise
    return results
