"""Translate psql client commands (\\dt, \\d, \\l, ...) into catalog queries."""

from dataclasses import dataclass, field
import re
from typing import List, Optional


class PsqlMetaError(ValueError):
    pass


@dataclass
class PsqlMeta:
    action: str
    command: str
    notice: str
    sql: str = ""
    params: List[object] = field(default_factory=list)
    database: Optional[str] = None
    columns: Optional[List[str]] = None
    rows: Optional[List[dict]] = None


_META_RE = re.compile(
    r"^\\(?P<cmd>dt|dv|di|dm|ds|dn|df|du|dg|d|l|list|c|\?)(?P<flags>[S+]*)\s*(?P<arg>.*?)\s*$",
    re.IGNORECASE,
)
_PATTERN_RE = re.compile(r"^[A-Za-z0-9_.*?]+(?:\.[A-Za-z0-9_.*?]+)?$")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_HELP = [
    ("\\d [pattern]", "List tables, views, and sequences, or describe one relation"),
    ("\\dt [pattern]", "List tables"),
    ("\\dv [pattern]", "List views"),
    ("\\dm [pattern]", "List materialized views"),
    ("\\di [pattern]", "List indexes"),
    ("\\ds [pattern]", "List sequences"),
    ("\\dn [pattern]", "List schemas"),
    ("\\du", "List roles"),
    ("\\df [pattern]", "List functions"),
    ("\\l", "List databases"),
    ("\\c name", "Switch the selected database"),
    ("\\?", "Show these commands"),
    ("modifiers", "Add + for sizes, S to include system catalogs. Example: \\dt+"),
]


def resolve_psql_meta(sql: str) -> Optional[PsqlMeta]:
    """Return a catalog query for one psql command, or None when the text is SQL."""
    lines = []
    for line in sql.strip().splitlines():
        piece = line.strip()
        if not piece or piece.startswith("--"):
            continue
        lines.append(piece.rstrip(";").strip())
    if not lines or not any(line.startswith("\\") for line in lines):
        return None
    if len(lines) != 1:
        raise PsqlMetaError("Run one psql \\ command at a time, for example \\dt.")
    return _parse(lines[0])


def _parse(text: str) -> PsqlMeta:
    match = _META_RE.match(text)
    if not match:
        raise PsqlMetaError(
            "Unknown psql command. Supported: \\d, \\dt, \\dv, \\dm, \\di, \\ds, \\dn, \\du, \\df, \\l, \\c, \\?."
        )
    command = match.group("cmd").lower()
    if command == "list":
        command = "l"
    flags = match.group("flags").upper()
    arg = match.group("arg").strip()
    include_system = "S" in flags
    with_size = "+" in flags
    label = "\\" + command + flags

    if command == "?":
        if arg:
            raise PsqlMetaError("\\? does not take an argument.")
        return PsqlMeta(
            action="help",
            command="\\?",
            notice="psql commands supported by this editor.",
            columns=["command", "description"],
            rows=[{"command": item[0], "description": item[1]} for item in _HELP],
        )

    if command == "c":
        if not _IDENT_RE.match(arg):
            raise PsqlMetaError("Usage: \\c database_name")
        return PsqlMeta(
            action="connect",
            command="\\c",
            notice=f"Selected database {arg}.",
            database=arg,
            columns=["database"],
            rows=[{"database": arg}],
        )

    if command in ("du", "dg"):
        if arg:
            raise PsqlMetaError("\\du does not take a filter in this editor.")
        return PsqlMeta(
            action="sql",
            command=label,
            notice=f"Ran psql {label} as a catalog query.",
            sql=_ROLES_SQL.format(where="" if include_system else "WHERE r.rolname !~ '^pg_'"),
            params=[],
        )

    if command == "l":
        size_sql = ", pg_size_pretty(pg_database_size(d.datname)) AS size" if with_size else ""
        return PsqlMeta(
            action="sql",
            command=label,
            notice=f"Ran psql {label} as a catalog query.",
            sql=_DATABASES_SQL.format(size=size_sql),
            params=[],
        )

    schema, name = _split_pattern(arg)
    params: List[object] = []
    schema_sql = _match_clause("n.nspname", schema, params)
    name_sql = _match_clause("c.relname", name, params)

    if command == "dn":
        params = []
        schema_sql = _match_clause("n.nspname", name or schema, params)
        return PsqlMeta(
            action="sql",
            command=label,
            notice=f"Ran psql {label} as a catalog query.",
            sql=_SCHEMAS_SQL.format(schema=schema_sql, system="" if include_system else _HIDE_SYSTEM_NS),
            params=params,
        )

    if command == "df":
        params = []
        func_schema = _match_clause("n.nspname", schema, params)
        func_name = _match_clause("p.proname", name, params)
        return PsqlMeta(
            action="sql",
            command=label,
            notice=f"Ran psql {label} as a catalog query.",
            sql=_FUNCTIONS_SQL.format(
                schema=func_schema,
                name=func_name,
                system="" if include_system else _HIDE_SYSTEM_NS,
            ),
            params=params,
        )

    if command == "d" and arg and "*" not in arg and "?" not in arg:
        return PsqlMeta(
            action="sql",
            command=label,
            notice=f"Ran psql {label} as a catalog query.",
            sql=_DESCRIBE_SQL.format(schema=schema_sql, name=name_sql),
            params=params,
        )

    kinds = {
        "d": ["r", "p", "v", "m", "S", "f"],
        "dt": ["r", "p"],
        "dv": ["v"],
        "dm": ["m"],
        "di": ["i"],
        "ds": ["S"],
    }[command]
    params.append(kinds)
    size_sql = ", pg_size_pretty(pg_total_relation_size(c.oid)) AS size" if with_size else ""
    hide_partitions = "" if command == "di" else "AND NOT c.relispartition"
    system_sql = "" if include_system else _HIDE_SYSTEM_NS
    return PsqlMeta(
        action="sql",
        command=label,
        notice=f"Ran psql {label} as a catalog query.",
        sql=_RELATIONS_SQL.format(
            size=size_sql,
            schema=schema_sql,
            name=name_sql,
            partitions=hide_partitions,
            system=system_sql,
        ),
        params=params,
    )


def _split_pattern(arg: str) -> tuple:
    if not arg:
        return None, None
    if not _PATTERN_RE.match(arg):
        raise PsqlMetaError("Use a name like public.idris or a pattern like public.*.")
    if "." in arg:
        schema, name = arg.split(".", 1)
        return schema, name
    return None, arg


def _match_clause(column: str, token: Optional[str], params: List[object]) -> str:
    if token is None or token == "*":
        return "TRUE"
    if "*" in token or "?" in token:
        params.append(token.replace("*", "%").replace("?", "_"))
        return f"{column} LIKE %s"
    params.append(token)
    return f"{column} = %s"


_HIDE_SYSTEM_NS = "AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')"

_RELATIONS_SQL = """
SELECT n.nspname AS schema,
       c.relname AS name,
       CASE c.relkind
           WHEN 'r' THEN 'table'
           WHEN 'p' THEN 'partitioned table'
           WHEN 'v' THEN 'view'
           WHEN 'm' THEN 'materialized view'
           WHEN 'i' THEN 'index'
           WHEN 'S' THEN 'sequence'
           WHEN 'f' THEN 'foreign table'
           ELSE c.relkind::text
       END AS type,
       pg_get_userbyid(c.relowner) AS owner
       {size}
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
WHERE {schema}
  AND {name}
  {partitions}
  {system}
  AND c.relkind = ANY(%s)
ORDER BY 1, 2
"""

_DESCRIBE_SQL = """
SELECT n.nspname AS schema,
       c.relname AS relation,
       a.attnum AS position,
       a.attname AS column,
       pg_catalog.format_type(a.atttypid, a.atttypmod) AS type,
       CASE WHEN a.attnotnull THEN 'NO' ELSE 'YES' END AS nullable,
       pg_get_expr(ad.adbin, ad.adrelid) AS default
FROM pg_catalog.pg_attribute a
JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_catalog.pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
WHERE a.attnum > 0
  AND NOT a.attisdropped
  AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
  AND {schema}
  AND {name}
ORDER BY n.nspname, c.relname, a.attnum
"""

_SCHEMAS_SQL = """
SELECT n.nspname AS schema,
       pg_get_userbyid(n.nspowner) AS owner
FROM pg_catalog.pg_namespace n
WHERE {schema}
  {system}
ORDER BY 1
"""

_ROLES_SQL = """
SELECT r.rolname AS role,
       r.rolcanlogin AS login,
       r.rolsuper AS superuser,
       r.rolcreatedb AS create_db,
       array_to_string(ARRAY(
           SELECT b.rolname
           FROM pg_catalog.pg_auth_members m
           JOIN pg_catalog.pg_roles b ON b.oid = m.roleid
           WHERE m.member = r.oid
           ORDER BY b.rolname
       ), ', ') AS member_of
FROM pg_catalog.pg_roles r
{where}
ORDER BY 1
"""

_FUNCTIONS_SQL = """
SELECT n.nspname AS schema,
       p.proname AS name,
       pg_get_function_identity_arguments(p.oid) AS arguments,
       pg_catalog.format_type(p.prorettype, NULL) AS return_type
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE {schema}
  AND {name}
  {system}
ORDER BY 1, 2
"""

_DATABASES_SQL = """
SELECT d.datname AS name,
       pg_get_userbyid(d.datdba) AS owner,
       pg_encoding_to_char(d.encoding) AS encoding
       {size}
FROM pg_catalog.pg_database d
WHERE d.datallowconn
ORDER BY 1
"""
