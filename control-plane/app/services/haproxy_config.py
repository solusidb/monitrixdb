"""
HAProxy config management helpers: resolve LB host, SSH read/write/reload,
and best-practice config templates for Galera/MySQL and PostgreSQL.
"""
from __future__ import annotations

import base64
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

HAPROXY_CFG_PATH = "/etc/haproxy/haproxy.cfg"


def resolve_haproxy_host(cluster: Any, nodes: Optional[List[Any]] = None) -> Optional[str]:
    """Pick HAProxy host IP from endpoints, labels, or node role."""
    endpoints = cluster.endpoints if isinstance(getattr(cluster, "endpoints", None), dict) else {}
    labels = cluster.labels if isinstance(getattr(cluster, "labels", None), dict) else {}

    for key in ("load_balancer", "external_lb", "internal_lb", "haproxy"):
        ep = endpoints.get(key)
        if isinstance(ep, str) and ep.strip():
            return ep.split(":")[0].strip()

    for key in ("haproxy", "load_balancer"):
        info = labels.get(key)
        if isinstance(info, dict):
            ip = info.get("node_ip") or info.get("ip")
            if ip:
                return str(ip).strip()
            ep = info.get("endpoint")
            if isinstance(ep, str) and ep.strip():
                return ep.split(":")[0].strip()

    for node in nodes or []:
        role = (getattr(node, "role", None) or "").lower()
        if role in ("haproxy", "load_balancer") and getattr(node, "ip", None):
            return node.ip

    return None


def _cluster_db_backends(cluster: Any, nodes: List[Any]) -> Tuple[str, List[str], int]:
    """Return (engine_kind, backend host:port list, listen_port)."""
    engine = (getattr(cluster, "engine", None) or "").lower()
    topology = (getattr(cluster, "topology", None) or "").lower()
    is_mysql = engine in ("mysql", "mariadb", "percona") or topology in ("galera", "group_replication")
    port = 3306 if is_mysql else 5432
    kind = "galera" if topology == "galera" else ("mysql" if is_mysql else "postgresql")

    backends: List[str] = []
    for node in nodes or []:
        role = (getattr(node, "role", None) or "").lower()
        if role in ("haproxy", "load_balancer", "pgbouncer", "pooler", "proxysql", "etcd", "sentinel"):
            continue
        ip = getattr(node, "ip", None) or getattr(node, "hostname", None)
        if not ip:
            continue
        nport = port
        labels = getattr(node, "labels", None) or {}
        if isinstance(labels, dict):
            raw = labels.get("mysql_port") or labels.get("port") or labels.get("server_port") or labels.get("postgresql_port")
            try:
                if raw is not None:
                    nport = int(raw)
            except (TypeError, ValueError):
                pass
        backends.append(f"{ip}:{nport}")

    # Dedupe preserve order
    seen = set()
    ordered = []
    for b in backends:
        if b not in seen:
            seen.add(b)
            ordered.append(b)
    return kind, ordered, port


def build_best_practice_config(
    kind: str,
    backends: List[str],
    listen_port: Optional[int] = None,
    stats_port: int = 8404,
) -> Dict[str, Any]:
    """
    Build a recommended haproxy.cfg for the cluster type.
    kind: galera | mysql | postgresql
    """
    if kind in ("galera", "mysql"):
        port = listen_port or 3306
        # leastconn is preferred for long-lived MySQL sessions
        server_lines = []
        for i, be in enumerate(backends or ["127.0.0.1:3306"], start=1):
            server_lines.append(
                f"    server mysql{i} {be} check inter 3s fall 3 rise 2 on-marked-down shutdown-sessions maxconn 500"
            )
        servers = "\n".join(server_lines) if server_lines else "    server placeholder 127.0.0.1:3306 check disabled"
        content = f"""# dbOne recommended HAProxy config — MySQL / MariaDB / Galera
# Generated best-practice template. Review before apply.
# Notes:
#   - TCP mode (MySQL protocol is not HTTP)
#   - leastconn balances long-lived DB sessions better than roundrobin
#   - Long client/server timeouts for queries / dumps
#   - TCP keepalives reduce silent disconnects through middleboxes
#   - Stats on :{stats_port}/stats (restrict in production)

global
    log /dev/log local0
    log /dev/log local1 notice
    chroot /var/lib/haproxy
    stats socket /run/haproxy/admin.sock mode 660 level admin expose-fd listeners
    stats timeout 30s
    user haproxy
    group haproxy
    daemon
    maxconn 4096

defaults
    log global
    mode tcp
    option tcplog
    option dontlognull
    option clitcpka
    option srvtcpka
    option log-health-checks
    timeout connect 5s
    timeout client  1h
    timeout server  1h
    timeout check   5s
    retries 3

frontend mysql_frontend
    bind *:{port}
    mode tcp
    maxconn 2048
    default_backend mysql_backend

backend mysql_backend
    mode tcp
    balance leastconn
    option tcp-check
    default-server inter 3s fall 3 rise 2 on-marked-down shutdown-sessions
{servers}

listen stats
    mode http
    bind *:{stats_port}
    stats enable
    stats uri /stats
    stats refresh 10s
    stats admin if TRUE
    stats show-legends
"""
        notes = [
            "TCP mode + leastconn for MySQL/Galera session longevity",
            "timeout client/server 1h for long queries and logical dumps",
            "tcp-check every 3s; mark down after 3 failures",
            "Prefer ProxySQL later if you need query routing / pooling",
            f"Stats UI: http://<lb-ip>:{stats_port}/stats — lock down in production",
        ]
        title = "Galera / MySQL best practice (TCP + leastconn)"
    else:
        port = listen_port or 5432
        server_lines = []
        for i, be in enumerate(backends or ["127.0.0.1:5432"], start=1):
            host = be.split(":")[0]
            sport = be.split(":")[1] if ":" in be else "5432"
            # Patroni REST health on 8008 when available
            server_lines.append(
                f"    server pg{i} {host}:{sport} check port 8008 inter 3s fall 3 rise 2 on-marked-down shutdown-sessions"
            )
        servers = "\n".join(server_lines)
        content = f"""# dbOne recommended HAProxy config — PostgreSQL (Patroni)
# Primary via Patroni /primary; replicas via /replica on REST :8008

global
    log /dev/log local0
    log /dev/log local1 notice
    chroot /var/lib/haproxy
    stats socket /run/haproxy/admin.sock mode 660 level admin expose-fd listeners
    stats timeout 30s
    user haproxy
    group haproxy
    daemon
    maxconn 4096

defaults
    log global
    mode tcp
    option tcplog
    option dontlognull
    option clitcpka
    option srvtcpka
    option log-health-checks
    timeout connect 5s
    timeout client  1h
    timeout server  1h
    timeout check   5s

frontend pg_primary_frontend
    bind *:{port}
    mode tcp
    default_backend pg_primary_backend

backend pg_primary_backend
    mode tcp
    option httpchk GET /primary
    http-check expect status 200
    default-server inter 3s fall 3 rise 2 on-marked-down shutdown-sessions
{servers}

frontend pg_readonly_frontend
    bind *:{port + 1}
    mode tcp
    default_backend pg_replica_backend

backend pg_replica_backend
    mode tcp
    balance roundrobin
    option httpchk GET /replica
    http-check expect status 200
    default-server inter 3s fall 3 rise 2 on-marked-down shutdown-sessions
{servers}

listen stats
    mode http
    bind *:{stats_port}
    stats enable
    stats uri /stats
    stats refresh 10s
    stats admin if TRUE
"""
        notes = [
            "Primary listen on 5432 using Patroni GET /primary",
            "Read-only listen on 5433 using Patroni GET /replica",
            "Requires Patroni REST API on port 8008",
            f"Stats UI: http://<lb-ip>:{stats_port}/stats",
        ]
        title = "PostgreSQL / Patroni best practice (primary + replica)"

    return {
        "id": f"best-practice-{kind}",
        "title": title,
        "kind": kind,
        "content": content.strip() + "\n",
        "notes": notes,
        "listen_port": port if kind != "postgresql" else port,
        "stats_port": stats_port,
        "backends": backends,
    }


def ssh_connect(ssh_config: Dict[str, Any], host: str):
    import paramiko

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    kwargs: Dict[str, Any] = {
        "hostname": host,
        "username": ssh_config.get("user") or "ubuntu",
        "timeout": 15,
        "port": int(ssh_config.get("port") or 22),
        "allow_agent": False,
        "look_for_keys": False,
    }
    if ssh_config.get("key_path"):
        kwargs["key_filename"] = ssh_config["key_path"]
    elif ssh_config.get("password"):
        kwargs["password"] = ssh_config["password"]
    else:
        kwargs["look_for_keys"] = True
    client.connect(**kwargs)
    return client


def ssh_run(client, command: str, timeout: int = 30) -> Tuple[int, str, str]:
    _, stdout, stderr = client.exec_command(command, timeout=timeout)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    code = stdout.channel.recv_exit_status()
    return code, out, err


def read_haproxy_config(client) -> Dict[str, Any]:
    code, out, err = ssh_run(client, f"sudo cat {HAPROXY_CFG_PATH}")
    if code != 0:
        raise RuntimeError(err.strip() or out.strip() or f"Failed to read {HAPROXY_CFG_PATH}")
    status_code, status_out, _ = ssh_run(client, "systemctl is-active haproxy 2>/dev/null || echo unknown")
    active = (status_out or "").strip()
    vcode, version_out, _ = ssh_run(client, "haproxy -v 2>&1 | head -1")
    return {
        "path": HAPROXY_CFG_PATH,
        "content": out,
        "service_active": active,
        "version": (version_out or "").strip() if vcode == 0 else None,
    }


def validate_haproxy_config(client, content: str) -> Dict[str, Any]:
    b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
    tmp = f"/tmp/haproxy.cfg.validate.{int(time.time())}"
    cmd = (
        f"echo '{b64}' | base64 -d > {tmp} && "
        f"haproxy -c -f {tmp}; rc=$?; rm -f {tmp}; exit $rc"
    )
    code, out, err = ssh_run(client, cmd, timeout=30)
    return {
        "ok": code == 0,
        "exit_code": code,
        "stdout": out.strip(),
        "stderr": err.strip(),
        "message": (out or err).strip() or ("Configuration valid" if code == 0 else "Validation failed"),
    }


def write_haproxy_config(client, content: str, reload: bool = True) -> Dict[str, Any]:
    # Validate first
    validation = validate_haproxy_config(client, content)
    if not validation["ok"]:
        return {
            "success": False,
            "validated": False,
            "error": validation["message"],
            "validation": validation,
        }

    b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
    stamp = int(time.time())
    tmp = f"/tmp/haproxy.cfg.new.{stamp}"
    bak = f"{HAPROXY_CFG_PATH}.bak.{stamp}"
    cmd = (
        f"echo '{b64}' | base64 -d > {tmp} && "
        f"sudo cp {HAPROXY_CFG_PATH} {bak} && "
        f"sudo mv {tmp} {HAPROXY_CFG_PATH} && "
        f"sudo chmod 644 {HAPROXY_CFG_PATH}"
    )
    code, out, err = ssh_run(client, cmd, timeout=30)
    if code != 0:
        return {
            "success": False,
            "validated": True,
            "error": err.strip() or out.strip() or "Failed to write config",
            "validation": validation,
        }

    reload_result = None
    if reload:
        rcode, rout, rerr = ssh_run(
            client,
            "sudo systemctl reload haproxy || sudo systemctl restart haproxy",
            timeout=30,
        )
        reload_result = {
            "ok": rcode == 0,
            "stdout": rout.strip(),
            "stderr": rerr.strip(),
        }
        if rcode != 0:
            # attempt restore
            ssh_run(client, f"sudo cp {bak} {HAPROXY_CFG_PATH} && sudo systemctl reload haproxy", timeout=30)
            return {
                "success": False,
                "validated": True,
                "written": True,
                "backup": bak,
                "error": rerr.strip() or rout.strip() or "Reload failed; previous config restored",
                "reload": reload_result,
                "validation": validation,
            }

    return {
        "success": True,
        "validated": True,
        "written": True,
        "backup": bak,
        "path": HAPROXY_CFG_PATH,
        "reloaded": bool(reload and reload_result and reload_result["ok"]),
        "reload": reload_result,
        "validation": validation,
    }


def reload_haproxy(client) -> Dict[str, Any]:
    code, out, err = ssh_run(client, "sudo systemctl reload haproxy || sudo systemctl restart haproxy", timeout=30)
    return {
        "ok": code == 0,
        "stdout": out.strip(),
        "stderr": err.strip(),
        "message": "HAProxy reloaded" if code == 0 else (err.strip() or out.strip() or "Reload failed"),
    }
